"""Contract measurement with the REAL listening PID: latency during inference, unload, memory."""
import json, os, socket, statistics, subprocess, sys, threading, time, urllib.request, uuid, wave

TREE = "/Users/wendic/cicada-refactor"
sys.path.insert(0, TREE + "/verify")
import provenance as p

CLIP = TREE + "/verify/evidence/contract-clip.wav"
PORT_SOCK = socket.socket(); PORT_SOCK.bind(("127.0.0.1", 0)); PORT = PORT_SOCK.getsockname()[1]; PORT_SOCK.close()
assert PORT != 8000

env = {k: v for k, v in os.environ.items() if not k.startswith(("STUB_", "CICADA_"))}
env.update({"CICADA_ASR_PORT": str(PORT), "CICADA_ASR_IDLE": "86400", "PYTHONUNBUFFERED": "1"})
log_path = TREE + "/verify/evidence/contract-real.log"
log = open(log_path, "wb")
proc = subprocess.Popen(["/opt/homebrew/bin/uv", "run", TREE + "/tools/local_asr_service.py"],
                        cwd=TREE + "/tools", env=env, stdout=log, stderr=subprocess.STDOUT,
                        start_new_session=True)
base = "http://127.0.0.1:%d" % PORT

def health():
    t0 = time.monotonic()
    with urllib.request.urlopen(base + "/health", timeout=5) as r:
        json.load(r)
    return (time.monotonic() - t0) * 1000

def listen_pid():
    out = subprocess.run(["lsof", "-nP", "-iTCP:%d" % PORT, "-sTCP:LISTEN", "-t"],
                         capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None

def footprint(pid):
    out = subprocess.run(["footprint", "-p", str(pid)], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if "phys_footprint:" in line:
            return line.split(":", 1)[1].strip()
    return None

def post(path, body=b"", headers=None):
    req = urllib.request.Request(base + path, data=body, method="POST", headers=headers or {})
    t0 = time.monotonic()
    with urllib.request.urlopen(req, timeout=1800) as r:
        return (time.monotonic() - t0) * 1000, r.status, r.read(), {k.lower(): v for k, v in r.headers.items()}

# readiness
deadline = time.monotonic() + 180
while time.monotonic() < deadline:
    try:
        health(); break
    except Exception:
        time.sleep(0.5)
pid = listen_pid()
assert pid, "no listening process"

wav = open(CLIP, "rb").read()
b = "----c" + uuid.uuid4().hex
parts = [("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (b, n, v)).encode()
         for n, v in [("model", "qwen3-asr-0.6b-4bit"), ("temperature", "0")]]
parts.append(("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\nContent-Type: audio/wav\r\n\r\n" % b).encode() + wav + b"\r\n")
parts.append(("--%s--\r\n" % b).encode())
body = b"".join(parts)
ctype = {"Content-Type": "multipart/form-data; boundary=%s" % b}

# warm the model (first request pays the load)
post("/audio/transcriptions", body, ctype)
loaded_fp = footprint(pid)

result = {}
def infer():
    started = time.monotonic()
    ms, status, payload, headers = post("/audio/transcriptions", body, ctype)
    result.update(seconds=time.monotonic() - started, status=status,
                  text_chars=len(json.loads(payload).get("text", "")))
t = threading.Thread(target=infer); t.start()
time.sleep(1.0)
samples = []
for _ in range(20):
    samples.append(health()); time.sleep(0.05)
t.join(1800)

unload_ms, unload_status, unload_body, _ = post("/unload")
time.sleep(5)
idle_fp = footprint(pid)
loaded_after = json.loads(urllib.request.urlopen(base + "/health", timeout=5).read())["loaded"]

proc.terminate()
try:
    exit_code = proc.wait(timeout=15)
except subprocess.TimeoutExpired:
    proc.kill(); exit_code = proc.wait()

run = p.Run("new", "contract", PORT, CLIP, TREE + "/verify/evidence/reference-20261119-141142-180s.txt",
            TREE + "/verify/tools/cer_slice.py").model_dir("~/.cache/asr_models/qwen3-asr-0.6b-4bit")
run.data["child"] = {"pid": pid, "wrapper_pid": proc.pid, "port": PORT, "exit_code": exit_code}
run.ran(["python3", "verify/evidence/contract_real.py"])
run.numbers(health_ms_max=round(max(samples), 2), health_ms_median=round(statistics.median(samples), 2),
            health_samples=[round(s, 2) for s in samples],
            inference_seconds=round(result["seconds"], 2), unload_ms=round(unload_ms, 2),
            unload_status=unload_status, loaded_after_unload=loaded_after,
            footprint_loaded=loaded_fp, footprint_idle=idle_fp,
            rss_before_unload_kb=None, rss_after_unload_kb=None)
run.transcript_text(json.dumps({"unload_body": json.loads(unload_body), "health_ms": [round(s, 2) for s in samples]}, indent=1), "contract.json")
print(json.dumps({"pid": pid, "port": PORT, "exit_code": exit_code,
                  "inference_s": round(result["seconds"], 2), "text_chars": result["text_chars"],
                  "health_median_ms": round(statistics.median(samples), 2), "health_max_ms": round(max(samples), 2),
                  "unload_ms": round(unload_ms, 2), "unload": json.loads(unload_body),
                  "footprint_loaded": loaded_fp, "footprint_idle": idle_fp,
                  "loaded_after_unload": loaded_after}, indent=1))
print(run.write())
