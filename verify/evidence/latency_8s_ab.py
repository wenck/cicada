"""The latency question at the segment length the app really uses: 8 s, old vs new.

Fair by construction:
- same 8 s audio window for both sides (the canonical slice's first 8 s)
- each side gets the hint IT would really send: the old daemon's own 200-char cut of the
  300-term list, and the new daemon's 8 s adaptive budget of the same list
- no /health prober running during the request on either side (that inflated the earlier A/B)
- one child process per side, ephemeral port, sequential (never two models at once)
- both through verify/provenance.py, and the script refuses to print a delta if the two
  daemon hashes match

Reports total request latency (median of 3 after a warm-up) and CER, with edit distance and
reference length, so the ratio can be judged rather than taken on trust.

    python3 verify/evidence/latency_8s_ab.py
"""

import hashlib
import importlib.util
import json
import os
import socket
import statistics
import subprocess
import sys
import time
import urllib.request
import uuid
import wave

TREE = "/Users/wendic/cicada-refactor"
OLD_TREE = "/tmp/cicada-baseline-741236e"
sys.path.insert(0, TREE + "/verify")
sys.path.insert(0, TREE + "/tools")

import provenance as p  # noqa: E402
from asr_service import vocabulary  # noqa: E402

SESSION = os.path.expanduser("~/Library/Application Support/LiveSubs/Sessions/20261119-141142")
SLICE_START = 180.0
SEGMENT = 8.0
AUDIO = TREE + "/verify/evidence/latency-8s.wav"
REFERENCE = TREE + "/verify/evidence/reference-8s.txt"
SCORING = TREE + "/verify/tools/cer_slice.py"
MODEL_DIR = "~/.cache/asr_models/qwen3-asr-0.6b-4bit"
TERMS = ["Morpho%03d (heard as 莫拉, 莫法)" % i for i in range(300)]
FULL_PROMPT = "\n".join(TERMS)


def old_hint(prompt):
    """Exactly what 741236e does: flatten separators, cut at 200 chars at a space."""
    import re
    cleaned = re.sub(r"[,，、;；\n\r\t]+", " ", prompt)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > 200:
        cut = cleaned.rfind(" ", 0, 200)
        cleaned = cleaned[: cut if cut > 0 else 200].rstrip()
    return cleaned


def prepare_inputs():
    """The 8 s window and its reference, so both sides score identical bytes."""
    if not os.path.exists(AUDIO):
        with wave.open(TREE + "/verify/evidence/slice-20261119-141142-180s.wav") as w:
            params = w.getparams()
            frames = w.readframes(int(SEGMENT * w.getframerate()))
        with wave.open(AUDIO, "wb") as o:
            o.setparams(params)
            o.writeframes(frames)
    if not os.path.exists(REFERENCE):
        record = json.load(open(os.path.join(SESSION, "session.json"), encoding="utf-8"))
        lines = [l for l in record["lines"] if SLICE_START <= l["t"] < SLICE_START + SEGMENT]
        open(REFERENCE, "w", encoding="utf-8").write("".join(l["src"] for l in lines).strip() + "\n")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p.refuse_port_8000(port)
    return port


def start(tree, port):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STUB_", "CICADA_"))}
    env.update({"CICADA_ASR_PORT": str(port), "CICADA_ASR_IDLE": "86400", "PYTHONUNBUFFERED": "1"})
    log_path = TREE + "/verify/evidence/latency-daemon-%s.log" % os.path.basename(tree)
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


def transcribe(port, wav_bytes, prompt):
    boundary = "----c" + uuid.uuid4().hex
    parts = []
    for name, value in [("model", "qwen3-asr-0.6b-4bit"), ("temperature", "0"),
                        ("language", "zh"), ("prompt", prompt)]:
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, name, value)).encode())
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"clip.wav\"\r\n"
                  "Content-Type: audio/wav\r\n\r\n" % boundary).encode() + wav_bytes + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode())
    req = urllib.request.Request("http://127.0.0.1:%d/audio/transcriptions" % port,
                                 data=b"".join(parts), method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=1800) as r:
        body = json.loads(r.read())
        headers = {k.lower(): v for k, v in r.headers.items()}
    return (time.monotonic() - started) * 1000, body, headers


def listen_pid(port):
    out = subprocess.run(["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-t"],
                         capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def score(text):
    spec = importlib.util.spec_from_file_location("cer_slice", SCORING)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    reference, lines = mod.reference(SESSION, SLICE_START, SEGMENT)
    return {"cer": round(mod.distance(text, reference), 4), "reference_chars": len(reference),
            "reference_lines": lines, "heard_chars": len(text)}


def run_side(side, tree, hint):
    port = free_port()
    proc, log, log_path = start(tree, port)
    run = p.Run(side, "latency-8s", port, AUDIO, REFERENCE, SCORING).model_dir(str(MODEL_DIR))
    try:
        wav = open(AUDIO, "rb").read()
        transcribe(port, wav, hint)  # warm-up: the first request pays the model load
        samples, body, headers = [], None, None
        for _ in range(3):
            ms, body, headers = transcribe(port, wav, hint)
            samples.append(round(ms))
        text = body.get("text", "")
        run.ran(["/opt/homebrew/bin/uv", "run", tree + "/tools/local_asr_service.py",
                 "# CICADA_ASR_PORT=%d, %d-char hint, 8 s clip, 3 timed requests" % (port, len(hint))])
        run.transcript_text(text)
        run.numbers(ms_samples=samples, ms_median=statistics.median(samples),
                    ms_min=min(samples), ms_max=max(samples),
                    hint_chars=len(hint), offered=headers.get("x-cicada-vocabulary-offered"),
                    used=headers.get("x-cicada-vocabulary-used"), **score(text))
        run.data["child"] = {"pid": listen_pid(port), "port": port}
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


def main():
    prepare_inputs()
    # Both sides get the SAME prompt: the full 300-term list, exactly what the app sends. Each
    # daemon then applies its own policy (the old one cuts at 200 characters, the new one at its
    # adaptive budget). Sending a pre-truncated blob instead would hand the new daemon one giant
    # term and measure a 1-term hint, not the 41-term case that matters.
    old_hint_text = old_hint(FULL_PROMPT)          # what 741236e will actually use, for the report
    new_hint_text = vocabulary.context(FULL_PROMPT, segment_seconds=SEGMENT)[0]
    print(json.dumps({"prompt_chars": len(FULL_PROMPT), "prompt_terms": len(TERMS),
                      "old_will_use_chars": len(old_hint_text),
                      "new_will_use_chars": len(new_hint_text),
                      "new_budget": vocabulary.budget_for(SEGMENT)}))
    old_path, old = run_side("old", OLD_TREE, FULL_PROMPT)
    new_path, new = run_side("new", TREE, FULL_PROMPT)
    if old["daemon_sha256"] == new["daemon_sha256"]:
        raise SystemExit("VOID: both sides ran the same daemon")
    if old["audio"]["sha256"] != new["audio"]["sha256"]:
        raise SystemExit("VOID: the two sides did not score the same audio")
    delta = new["numbers"]["ms_median"] - old["numbers"]["ms_median"]
    print(json.dumps({
        "old": {k: old["numbers"][k] for k in ("ms_samples", "ms_median", "hint_chars", "cer",
                                               "reference_chars", "heard_chars")},
        "new": {k: new["numbers"][k] for k in ("ms_samples", "ms_median", "hint_chars", "cer",
                                               "reference_chars", "heard_chars", "offered", "used")},
        "delta_ms": round(delta),
        "bar_ms": 300,
        "within_bar": delta <= 300,
        "old_daemon_sha256": old["daemon_sha256"][:16],
        "new_daemon_sha256": new["daemon_sha256"][:16],
        "old_manifest": old_path, "new_manifest": new_path,
    }, indent=1))


if __name__ == "__main__":
    main()
