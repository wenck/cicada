"""Memory, like for like: old 741236e vs new, four rows each, one tool, one clip, one model at a time.

Rows: idle after startup (before any load), loaded, after /unload, and peak during one transcription.
Tool: `footprint -p <listening pid>` for every number (phys_footprint and phys_footprint_peak).
Each side is its own child process on its own ephemeral port, run sequentially.

    python3 verify/evidence/memory_ab.py
"""

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

TREE = "/Users/wendic/cicada-refactor"
OLD_TREE = "/tmp/cicada-baseline-741236e"
sys.path.insert(0, TREE + "/verify")

import provenance as p  # noqa: E402

AUDIO = TREE + "/verify/evidence/latency-8s.wav"
REFERENCE = TREE + "/verify/evidence/reference-8s.txt"
SCORING = TREE + "/verify/tools/cer_slice.py"
MODEL_DIR = "~/.cache/asr_models/qwen3-asr-0.6b-4bit"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p.refuse_port_8000(port)
    return port


def start(tree, port):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STUB_", "CICADA_"))}
    env.update({"CICADA_ASR_PORT": str(port), "CICADA_ASR_IDLE": "86400", "PYTHONUNBUFFERED": "1"})
    log = open(TREE + "/verify/evidence/memory-daemon-%s.log" % os.path.basename(tree), "wb")
    proc = subprocess.Popen(["/opt/homebrew/bin/uv", "run", tree + "/tools/local_asr_service.py"],
                            cwd=tree + "/tools", env=env, stdout=log, stderr=subprocess.STDOUT,
                            start_new_session=True)
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=2) as r:
                if r.status == 200:
                    return proc, log
        except Exception:
            time.sleep(0.5)
    proc.kill()
    raise SystemExit("daemon from %s never answered /health" % tree)


def listening_pid(port):
    out = subprocess.run(["lsof", "-nP", "-iTCP:%d" % port, "-sTCP:LISTEN", "-t"],
                         capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def footprint(pid):
    """phys_footprint and phys_footprint_peak in KB, from the same tool for every row."""
    out = subprocess.run(["footprint", "-p", str(pid)], capture_output=True, text=True).stdout
    got = {}
    for line in out.splitlines():
        m = re.search(r"(phys_footprint(?:_peak)?):\s*([0-9.]+)\s*(KB|MB|GB)", line)
        if m:
            value = float(m.group(2)) * {"KB": 1, "MB": 1024, "GB": 1024 * 1024}[m.group(3)]
            got[m.group(1)] = round(value)
    return got


def transcribe(port, wav_bytes):
    boundary = "----c" + uuid.uuid4().hex
    parts = [("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, n, v)).encode()
             for n, v in [("model", "qwen3-asr-0.6b-4bit"), ("temperature", "0")]]
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n"
                  "Content-Type: audio/wav\r\n\r\n" % boundary).encode() + wav_bytes + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode())
    req = urllib.request.Request("http://127.0.0.1:%d/audio/transcriptions" % port,
                                 data=b"".join(parts), method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=1800) as r:
        body = json.loads(r.read())
    return (time.monotonic() - started) * 1000, body


def run_side(side, tree):
    port = free_port()
    proc, log = start(tree, port)
    run = p.Run(side, "memory", port, AUDIO, REFERENCE, SCORING).model_dir(str(MODEL_DIR))
    rows = {}
    try:
        pid = listening_pid(port)
        time.sleep(2)  # let startup settle before the first reading
        rows["idle_after_startup"] = footprint(pid)

        wav = open(AUDIO, "rb").read()
        transcribe(port, wav)  # the load + the transcription whose peak we want
        time.sleep(1)
        rows["after_load_and_transcribe"] = footprint(pid)
        rows["peak_during_transcription"] = {"phys_footprint_peak": rows["after_load_and_transcribe"].get("phys_footprint_peak")}

        unload_req = urllib.request.Request("http://127.0.0.1:%d/unload" % port, data=b"", method="POST")
        started = time.monotonic()
        with urllib.request.urlopen(unload_req, timeout=60) as r:
            unload_ms = (time.monotonic() - started) * 1000
            unload_body = json.loads(r.read())
        time.sleep(5)  # the supervisor asked how long after unload the reading is taken
        rows["after_unload"] = footprint(pid)
        rows["after_unload"]["measured_seconds_after_unload"] = 5
        rows["unload_ms"] = round(unload_ms)
        rows["unload_body"] = unload_body

        run.ran(["/opt/homebrew/bin/uv", "run", tree + "/tools/local_asr_service.py",
                 "# CICADA_ASR_PORT=%d, memory rows" % port])
        run.numbers(memory=rows)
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
    json.dump(manifest, open(path, "w"), ensure_ascii=False, indent=1, sort_keys=True, default=str)
    return path, manifest


def main():
    old_path, old = run_side("old", OLD_TREE)
    new_path, new = run_side("new", TREE)
    if old["daemon_sha256"] == new["daemon_sha256"]:
        raise SystemExit("VOID: both sides ran the same daemon")
    for side, m, path in (("old", old, old_path), ("new", new, new_path)):
        r = m["numbers"]["memory"]
        print(json.dumps({
            "side": side, "port": m["port"], "pid": m["child"]["pid"],
            "exit_code": m["child"]["exit_code"],
            "idle_after_startup_kb": r["idle_after_startup"].get("phys_footprint"),
            "loaded_kb": r["after_load_and_transcribe"].get("phys_footprint"),
            "peak_kb": r["after_load_and_transcribe"].get("phys_footprint_peak"),
            "after_unload_kb": r["after_unload"].get("phys_footprint"),
            "seconds_after_unload": r["after_unload"].get("measured_seconds_after_unload"),
            "unload_ms": r["unload_ms"],
            "manifest": path,
        }))


if __name__ == "__main__":
    main()
