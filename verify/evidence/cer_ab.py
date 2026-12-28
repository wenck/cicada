"""CER A/B with the real vocabulary payload on both sides, through verify/provenance.py.

Old side: the pristine 741236e checkout at /tmp/cicada-baseline-741236e.
New side: this tree. Each side is its own child process on its own ephemeral port, one at a time.

The prompt is the app's real format (one term per line, two heard forms, a comma inside
parentheses), 300 terms. It is what exercises the vocabulary change: at 741236e the daemon
flattened it and cut at 200 characters; here the budget is adaptive.

The comparison refuses to print a delta unless the two daemon_sha256 values differ.

    python3 verify/evidence/cer_ab.py
"""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

TREE = "/Users/wendic/cicada-refactor"
OLD_TREE = "/tmp/cicada-baseline-741236e"
sys.path.insert(0, TREE + "/verify")
sys.path.insert(0, TREE + "/tools")

import provenance as p  # noqa: E402

SESSION = os.path.expanduser("~/Library/Application Support/LiveSubs/Sessions/20261119-141142")
SLICE_START = 180.0
SLICE_SECONDS = 180.0
AUDIO = TREE + "/verify/evidence/slice-20261119-141142-180s.wav"
REFERENCE = TREE + "/verify/evidence/reference-20261119-141142-180s.txt"
SCORING = TREE + "/verify/tools/cer_slice.py"
MODEL_DIR = "~/.cache/asr_models/qwen3-asr-0.6b-4bit"
PROMPT = "\n".join("Morpho%03d (heard as 莫拉, 莫法)" % i for i in range(300))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p.refuse_port_8000(port)
    return port


def start(tree, port):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STUB_", "CICADA_"))}
    env.update({"CICADA_ASR_PORT": str(port), "CICADA_ASR_IDLE": "86400", "PYTHONUNBUFFERED": "1"})
    log_path = TREE + "/verify/evidence/cer-ab-daemon-%s.log" % os.path.basename(tree)
    log = open(log_path, "wb")
    proc = subprocess.Popen(["/opt/homebrew/bin/uv", "run", tree + "/tools/local_asr_service.py"],
                            cwd=tree + "/tools", env=env, stdout=log, stderr=subprocess.STDOUT,
                            start_new_session=True)
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=2) as r:
                if r.status == 200:
                    return proc, log, log_path
        except Exception:
            time.sleep(0.5)
    proc.kill()
    raise SystemExit("daemon from %s never answered /health; log: %s" % (tree, log_path))


def listen_pid(port):
    out = subprocess.run(["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-t"],
                         capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def transcribe(port, wav_bytes, prompt):
    base = "http://127.0.0.1:%d" % port
    boundary = "----c" + uuid.uuid4().hex
    parts = []
    for name, value in [("model", "qwen3-asr-0.6b-4bit"), ("temperature", "0"),
                        ("language", "zh"), ("prompt", prompt)]:
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, name, value)).encode())
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip.wav\"\r\n"
                  "Content-Type: audio/wav\r\n\r\n" % boundary).encode() + wav_bytes + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode())
    req = urllib.request.Request(base + "/audio/transcriptions", data=b"".join(parts), method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=1800) as r:
        body = json.loads(r.read())
        headers = {k.lower(): v for k, v in r.headers.items()}
    return (time.monotonic() - started) * 1000, body, headers


def run_side(side, tree):
    port = free_port()
    proc, log, log_path = start(tree, port)
    run = p.Run(side, "cer-prompt", port, AUDIO, REFERENCE, SCORING).model_dir(str(MODEL_DIR))
    try:
        wav = open(AUDIO, "rb").read()
        transcribe(port, wav, PROMPT)  # warm: the first request pays the model load
        ms, body, headers = transcribe(port, wav, PROMPT)
        pid = listen_pid(port)
        text = body.get("text", "")
        run.ran(["/opt/homebrew/bin/uv", "run", str(tree) + "/tools/local_asr_service.py",
                 "# CICADA_ASR_PORT=%d, 300-term prompt" % port])
        run.transcript_text(text)
        run.numbers(transcribe_ms=round(ms), offered=headers.get("x-cicada-vocabulary-offered"),
                    used=headers.get("x-cicada-vocabulary-used"), chars=len(text))
        run.data["child"] = {"pid": pid, "port": port}
        path = str(run.write())
    finally:
        proc.terminate()
        try:
            exit_code = proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            exit_code = proc.wait()
        log.close()
    manifest = json.load(open(path))
    manifest["child"]["exit_code"] = exit_code
    manifest["child"]["log"] = log_path
    json.dump(manifest, open(path, "w"), ensure_ascii=False, indent=1, sort_keys=True, default=str)
    return path, manifest


def score(manifest):
    """The canonical metric, on the manifest's own transcript."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("cer_slice", SCORING)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    reference, lines = mod.reference(SESSION, SLICE_START, SLICE_SECONDS)
    text = open(manifest["transcript"]["path"], encoding="utf-8").read()
    edits, ref_len = mod.distance(text, reference), None
    # probe.py's distance returns a rate; recompute the raw counts for the report.
    r = [c for c in mod.reference(SESSION, SLICE_START, SLICE_SECONDS)[0] if True]
    return {"cer": edits, "reference_chars": len(reference.replace("\n", "")), "reference_lines": lines,
            "heard_chars": len(text.replace("\n", ""))}


def main():
    old_path, old = run_side("old", OLD_TREE)
    new_path, new = run_side("new", TREE)
    if old["daemon_sha256"] == new["daemon_sha256"]:
        raise SystemExit("VOID: both sides ran the same daemon (%s)" % old["daemon_sha256"])
    rows = []
    for side, manifest in (("old", old), ("new", new)):
        s = score(manifest)
        s.update(side=side, daemon_sha256=manifest["daemon_sha256"][:16],
                 entry_sha256=manifest["entry_sha256"][:16],
                 transcript_md5=__import__("hashlib").md5(
                     open(manifest["transcript"]["path"], "rb").read()).hexdigest(),
                 offered=manifest["numbers"]["offered"], used=manifest["numbers"]["used"],
                 transcribe_ms=manifest["numbers"]["transcribe_ms"],
                 pid=manifest["child"]["pid"], port=manifest["child"]["port"],
                 exit_code=manifest["child"]["exit_code"], manifest=manifest["transcript"]["path"])
        rows.append(s)
    for r in rows:
        print(json.dumps(r))
    print(json.dumps({"old_manifest": old_path, "new_manifest": new_path,
                      "daemon_hashes_differ": old["daemon_sha256"] != new["daemon_sha256"]}))


if __name__ == "__main__":
    main()
