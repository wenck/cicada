"""Calibrate the hint-latency slope at 8 s: several hint sizes, one warm model, residuals.

The supervisor's requirement: one point plus an intercept is not a calibration. This runs the new
daemon on the same 8 s window at five hint sizes, 3 requests each, and fits latency = a + b*chars
by least squares, reporting the residuals and R^2 so the slope can be judged.

    python3 verify/evidence/calibrate_8s.py
"""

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
sys.path.insert(0, TREE + "/verify")
sys.path.insert(0, TREE + "/tools")

import provenance as p  # noqa: E402

AUDIO = TREE + "/verify/evidence/latency-8s.wav"
REFERENCE = TREE + "/verify/evidence/reference-8s.txt"
SCORING = TREE + "/verify/tools/cer_slice.py"
MODEL_DIR = "~/.cache/asr_models/qwen3-asr-0.6b-4bit"
HINT_CHARS = (198, 600, 1160, 1600, 2071)
TERMS = ["Morpho%03d (heard as 莫拉, 莫法)" % i for i in range(300)]


def hint_of_size(chars):
    """The app's term list truncated to roughly `chars`, cut at a whole term like the daemon does."""
    kept, length = [], 0
    for term in TERMS:
        add = len(term) + (1 if kept else 0)
        if length + add > chars:
            break
        kept.append(term)
        length += add
    return " ".join(kept), length


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    p.refuse_port_8000(port)
    return port


def start(port):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STUB_", "CICADA_"))}
    env.update({"CICADA_ASR_PORT": str(port), "CICADA_ASR_IDLE": "86400", "PYTHONUNBUFFERED": "1"})
    log = open(TREE + "/verify/evidence/calibrate-daemon.log", "wb")
    proc = subprocess.Popen(["/opt/homebrew/bin/uv", "run", TREE + "/tools/local_asr_service.py"],
                            cwd=TREE + "/tools", env=env, stdout=log, stderr=subprocess.STDOUT,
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
    raise SystemExit("daemon never answered /health")


def transcribe(port, wav_bytes, prompt):
    boundary = "----c" + uuid.uuid4().hex
    parts = []
    for name, value in [("model", "qwen3-asr-0.6b-4bit"), ("temperature", "0"),
                        ("language", "zh"), ("prompt", prompt)]:
        parts.append(("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n"
                      % (boundary, name, value)).encode())
    parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n"
                  "Content-Type: audio/wav\r\n\r\n" % boundary).encode() + wav_bytes + b"\r\n")
    parts.append(("--%s--\r\n" % boundary).encode())
    req = urllib.request.Request("http://127.0.0.1:%d/audio/transcriptions" % port,
                                 data=b"".join(parts), method="POST",
                                 headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary})
    started = time.monotonic()
    with urllib.request.urlopen(req, timeout=1800) as r:
        json.loads(r.read())
        headers = {k.lower(): v for k, v in r.headers.items()}
    return (time.monotonic() - started) * 1000, headers


def main():
    if not os.path.exists(AUDIO):
        raise SystemExit("run verify/evidence/latency_8s_ab.py first: %s missing" % AUDIO)
    port = free_port()
    proc, log = start(port)
    run = p.Run("new", "calibration", port, AUDIO, REFERENCE, SCORING).model_dir(str(MODEL_DIR))
    rows = []
    try:
        wav = open(AUDIO, "rb").read()
        transcribe(port, wav, hint_of_size(198)[0])  # warm-up: pays the model load
        for target in HINT_CHARS:
            hint, actual = hint_of_size(target)
            samples = [round(transcribe(port, wav, hint)[0]) for _ in range(3)]
            rows.append({"target_chars": target, "hint_chars": actual,
                         "median_ms": statistics.median(samples), "samples": samples})
            print(json.dumps(rows[-1]))
        run.ran(["python3", "verify/evidence/calibrate_8s.py"])
    finally:
        proc.terminate()
        try:
            exit_code = proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            exit_code = proc.wait()
        log.close()

    xs = [r["hint_chars"] for r in rows]
    ys = [r["median_ms"] for r in rows]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx
    a = my - b * mx
    residuals = [round(y - (a + b * x), 1) for x, y in zip(xs, ys)]
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1 - ss_res / ss_tot if ss_tot else None

    print(json.dumps({"points": rows, "intercept_ms": round(a, 1), "slope_ms_per_char": round(b, 4),
                      "residuals_ms": residuals, "r_squared": round(r2, 4) if r2 else None,
                      "fit_range_chars": [min(xs), max(xs)]}, indent=1))
    run.numbers(points=rows, intercept_ms=round(a, 1), slope_ms_per_char=round(b, 4),
                residuals_ms=residuals, r_squared=round(r2, 4) if r2 else None)
    run.data["child"] = {"pid": None, "port": port, "exit_code": exit_code}
    path = str(run.write())
    manifest = json.load(open(path))
    manifest["child"]["exit_code"] = exit_code
    json.dump(manifest, open(path, "w"), ensure_ascii=False, indent=1, sort_keys=True, default=str)
    print(path)


if __name__ == "__main__":
    main()
