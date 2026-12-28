"""Context-size sweep on the adaptive budget: 4/10/25/40/60/80/150/300 terms x 8 s and 30 s.

Writes a provenance manifest through verify/provenance.py and prints the table.
Usage: python3 verify/evidence/sweep_adaptive.py [--side new]
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request
import uuid
import wave

sys.path.insert(0, "/Users/wendic/cicada-refactor/verify")
sys.path.insert(0, "/Users/wendic/cicada-refactor/tools")

import provenance as p  # noqa: E402
from asr_service import vocabulary  # noqa: E402

TREE = "/Users/wendic/cicada-refactor"
SLICE = os.path.join(TREE, "verify/evidence/slice-20261119-141142-180s.wav")
REFERENCE = os.path.join(TREE, "verify/evidence/reference-20261119-141142-180s.txt")
SCORING = os.path.join(TREE, "verify/tools/cer_slice.py")
MODEL_DIR = "~/.cache/asr_models/qwen3-asr-0.6b-4bit"
COUNTS = (4, 10, 25, 40, 60, 80, 150, 300)
SESSION = os.path.expanduser("~/Library/Application Support/LiveSubs/Sessions/20261119-141142")
SLICE_START = 180


def segment_wav(seconds):
    """The canonical slice's first `seconds`, 16 kHz mono, so CER scores the same speech."""
    path = os.path.join(TREE, "verify/evidence", f"sweep-segment-{seconds}s.wav")
    if not os.path.exists(path):
        with wave.open(SLICE) as w:
            frames = w.readframes(int(seconds * w.getframerate()))
            params = w.getparams()
        with wave.open(path, "wb") as o:
            o.setparams(params)
            o.writeframes(frames)
    return path


def prompt_for(count):
    terms = ["Morpho%03d (heard as 莫拉, 莫法)" % i for i in range(count)]
    return "\n".join(terms)


def post(port, wav_bytes, prompt):
    base = "http://127.0.0.1:%d" % port
    boundary = "----c" + uuid.uuid4().hex
    parts = []
    for name, value in [("model", "qwen3-asr-0.6b-4bit"), ("temperature", "0"), ("prompt", prompt)]:
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, name, value)).encode())
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n"
                  "Content-Type: audio/wav\r\n\r\n" % boundary).encode() + wav_bytes + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode())
    req = urllib.request.Request(base + "/audio/transcriptions", data=b"".join(parts), method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=1800) as r:
        body = json.loads(r.read())
        headers = {k.lower(): v for k, v in r.headers.items()}
    return (time.monotonic() - started) * 1000, body, headers


def wait_health(port, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/health" % port, timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            pass
        time.sleep(0.5)
    raise SystemExit("daemon did not answer /health")


def cer_of(text, seconds):
    """CER with the canonical metric (cer_slice's exec'd probe.py distance) on this window."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("cer_slice", SCORING)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ref, _ = mod.reference(SESSION, SLICE_START, seconds)
    return round(mod.distance(text, ref), 4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", choices=["new", "old"], default="new")
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args()

    tree = p.NEW_TREE if a.side == "new" else p.OLD_TREE
    port = a.port or 0
    import socket
    if not port:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
    p.refuse_port_8000(port)

    env = {k: v for k, v in os.environ.items() if not k.startswith(("STUB_", "CICADA_"))}
    env.update({"CICADA_ASR_PORT": str(port), "CICADA_ASR_IDLE": "86400", "PYTHONUNBUFFERED": "1"})
    log_path = os.path.join(TREE, "verify/evidence", f"sweep-daemon-{a.side}.log")
    log = open(log_path, "wb")
    proc = subprocess.Popen(["/opt/homebrew/bin/uv", "run", str(tree / "tools" / "local_asr_service.py")],
                            cwd=str(tree / "tools"), env=env, stdout=log, stderr=subprocess.STDOUT)
    run = p.Run(a.side, "sweep", port, segment_wav(8), REFERENCE, SCORING).model_dir(MODEL_DIR)
    rows = []
    try:
        wait_health(port)
        # Warm the model so each row measures inference, not the first load.
        post(port, open(segment_wav(8), "rb").read(), prompt_for(4))
        for seconds in (8, 30):
            wav_path = segment_wav(seconds)
            wav_bytes = open(wav_path, "rb").read()
            for count in COUNTS:
                prompt = prompt_for(count)
                timings = []
                body = None
                headers = None
                for _ in range(2):
                    ms, body, headers = post(port, wav_bytes, prompt)
                    timings.append(ms)
                row = {
                    "segment_s": seconds,
                    "terms": count,
                    "hint_chars": len(prompt),
                    "budget": vocabulary.budget_for(seconds),
                    "offered": int(headers["x-cicada-vocabulary-offered"]),
                    "used": int(headers["x-cicada-vocabulary-used"]),
                    "ms_median": round(statistics.median(timings)),
                    "est_hint_ms": round(vocabulary.hint_ms(vocabulary.budget_for(seconds))),
                    "share": round(vocabulary.hint_ms(vocabulary.budget_for(seconds)) / (seconds * 1000), 3),
                    "cer": cer_of(body.get("text", ""), seconds),
                }
                rows.append(row)
                print(json.dumps(row))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()

    out = os.path.join(TREE, "verify/evidence", f"sweep-{a.side}.json")
    with open(out, "w") as f:
        json.dump(rows, f, indent=1)
    run.ran(["python3", "verify/evidence/sweep_adaptive.py", "--side", a.side, "--port", str(port)])
    run.numbers(sweep_rows=len(rows), port=port)
    run.transcript_text(json.dumps(rows, indent=1), "sweep.json")
    print(run.write())
    print(out)


if __name__ == "__main__":
    main()
