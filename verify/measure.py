"""Produce one side of an A/B measurement, as a manifest. The only source of numbers in verify/.

Two kinds:
  cer       one slice of a recorded meeting through the daemon, scored with probe.py's `distance`
  contract  /health latency while an inference is in flight, and RSS after POST /unload

Both start the side's daemon themselves, on a free port, with the real model. One model at a time:
the gate runs the two sides in sequence, never together.

    python3 verify/measure.py cer --side old
    python3 verify/measure.py contract --side new

Everything the manifest needs (commit, hashes, model dir, commands) is recorded by provenance.Run.
"""

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import harness as h
import provenance as p

SESSION = Path(os.environ.get(
    "VERIFY_SESSION",
    "/Users/wendic/Library/Application Support/LiveSubs/Sessions/20261119-141142"))
# The window the original 11.0% was measured on: minutes 3 to 6 of the meeting.
SLICE_START = float(os.environ.get("VERIFY_SLICE_START", "180"))
SLICE_SECONDS = float(os.environ.get("VERIFY_SLICE_SECONDS", "180"))
MODEL_DIR = Path(os.path.expanduser("~/.cache/asr_models/qwen3-asr-0.6b-4bit"))
SCORING = HERE / "tools" / "cer_slice.py"
PROMPT = HERE / "evidence" / "prompt300.txt"
REFERENCE = HERE / "evidence" / "reference-20261119-141142-180s.txt"
AUDIO = HERE / "evidence" / "slice-20261119-141142-180s.wav"


def wait_health(base_url, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(base_url + "/health", timeout=2) as r:
                if r.status == 200:
                    return json.loads(r.read())
        except Exception:
            time.sleep(0.5)
    raise SystemExit(f"daemon at {base_url} did not answer /health within {timeout}s")


def listening_pid(port):
    """The process that owns the socket: the Python daemon, not the `uv run` wrapper.

    `proc.pid` from Popen is `uv run`, which holds no model and stays around 9 MB. Measuring it
    reported "a 675 MB model loaded in a 9 MB process", which is how this was caught.
    """
    r = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"],
                       capture_output=True, text=True)
    pids = [int(x) for x in r.stdout.split() if x.strip().isdigit()]
    return pids[0] if pids else None


def footprint_kb(pid):
    """Resident and physical footprint of `pid` in KB, from `ps` and `footprint`."""
    out = {"rss_kb": None, "phys_footprint_kb": None}
    r = subprocess.run(["ps", "-o", "rss=", "-p", str(pid)], capture_output=True, text=True)
    try:
        out["rss_kb"] = int(r.stdout.strip())
    except ValueError:
        pass
    f = subprocess.run(["footprint", "-p", str(pid)], capture_output=True, text=True)
    for line in f.stdout.splitlines():
        if "phys_footprint" in line and ":" in line:
            try:
                # "phys_footprint: 859 MB" or a byte count
                value = line.split(":", 1)[1].strip()
                num = float(value.split()[0])
                unit = value.split()[1].lower() if len(value.split()) > 1 else "b"
                factor = {"b": 1 / 1024, "kb": 1, "mb": 1024, "gb": 1024 * 1024}.get(unit, 1 / 1024)
                out["phys_footprint_kb"] = int(num * factor)
            except (ValueError, IndexError):
                pass
            break
    return out


def daemon_for(side, port):
    """Start the side's daemon with the real model stack (no stubs) and return the process."""
    tree = p.OLD_TREE if side == "old" else p.NEW_TREE
    entry = tree / "tools" / "local_asr_service.py"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STUB_", "CICADA_"))}
    env.update({"CICADA_ASR_PORT": str(port), "CICADA_ASR_IDLE": "86400", "PYTHONUNBUFFERED": "1"})
    log = HERE / "evidence" / f"daemon-{side}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    f = open(log, "wb")
    proc = subprocess.Popen(["/opt/homebrew/bin/uv", "run", str(entry)],
                            cwd=str(tree / "tools"), env=env, stdout=f, stderr=subprocess.STDOUT)
    return proc, log


def prepare_slice():
    """Cut the reference and the audio once, so both sides score the same bytes."""
    REFERENCE.parent.mkdir(parents=True, exist_ok=True)
    if not REFERENCE.exists():
        import wave
        import json as js
        record = js.load(open(SESSION / "session.json", encoding="utf-8"))
        lines = [l for l in record["lines"] if SLICE_START <= l["t"] < SLICE_START + SLICE_SECONDS]
        REFERENCE.write_text("".join(l["src"] for l in lines).strip() + "\n", encoding="utf-8")
    if not AUDIO.exists():
        subprocess.run(["afconvert", str(SESSION / "system.m4a"), str(AUDIO),
                        "-f", "WAVE", "-d", "LEI16@16000", "-c", "1",
                        "--offset", str(int(SLICE_START * 16000))], check=True)
        import wave
        with wave.open(str(AUDIO)) as w:
            frames = w.readframes(int(SLICE_SECONDS * 16000))
            params = w.getparams()
        with wave.open(str(AUDIO), "wb") as w:
            w.setparams(params)
            w.writeframes(frames)


def stop_and_record(run, proc, port):
    """Stop the daemon, then put its exit code, the listening PID and the orphan check in the run."""
    daemon_pid = listening_pid(port)
    if proc.poll() is None:
        proc.terminate()
    try:
        exit_code = proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
        exit_code = proc.wait(timeout=10)
    deadline = time.time() + 5
    while time.time() < deadline and listening_pid(port):
        time.sleep(0.1)
    run.numbers(wrapper_exit_code=exit_code, wrapper_pid=proc.pid,
                daemon_pid=daemon_pid, orphan_after_exit=listening_pid(port) is not None)
    return exit_code


def measure_cer(side, port):
    prepare_slice()
    proc, log = daemon_for(side, port)
    run = p.Run(side, "cer", port, AUDIO, REFERENCE, SCORING).model_dir(MODEL_DIR)
    env = dict(os.environ)
    if PROMPT.exists():
        # Both sides get the same vocabulary bytes, so the hint path is exercised identically.
        env["VERIFY_PROMPT"] = str(PROMPT)
        run.data["prompt"] = {"path": str(PROMPT), "sha256": p.sha256_file(PROMPT)}
    try:
        wait_health(f"http://127.0.0.1:{port}")
        out = subprocess.run([sys.executable, str(SCORING), f"http://127.0.0.1:{port}",
                              str(SESSION), str(SLICE_START), str(SLICE_SECONDS),
                              str(HERE / "evidence" / f"cer-{side}")],
                             capture_output=True, text=True, timeout=1800, env=env)
        run.ran([sys.executable, str(SCORING), f"http://127.0.0.1:{port}", str(SESSION),
                 str(SLICE_START), str(SLICE_SECONDS), str(HERE / "evidence" / f"cer-{side}")])
        if PROMPT.exists():
            run.data["commands"][-1] += f"  # VERIFY_PROMPT={PROMPT}"
        if out.returncode != 0:
            print(out.stdout, out.stderr, file=sys.stderr)
            raise SystemExit(f"scoring failed for the {side} side")
        result = json.loads(out.stdout.splitlines()[0])
        run.numbers(cer=result["cer"], reference_chars=result["reference_chars"],
                    heard_chars=result["heard_chars"], reference_lines=result["reference_lines"],
                    edit_distance=result.get("edit_distance"),
                    reference_units=result.get("reference_units"),
                    vocabulary_offered=result.get("vocabulary_offered"),
                    vocabulary_used=result.get("vocabulary_used"))
        run.data["scoring_output"] = str(HERE / "evidence" / f"cer-{side}.json")
        run.transcript_text((HERE / "evidence" / f"cer-{side}.txt").read_text(encoding="utf-8"))
        run.numbers(transcript_md5_from_scoring=result["heard_md5"])
    finally:
        stop_and_record(run, proc, port)
    # Written only now: the manifest must carry the exit code and the orphan check, which the
    # finally above produces. Writing inside the try dropped both.
    return run.write()


def measure_contract(side, port):
    """Health latency while an inference runs, then /unload's promptness and RSS."""
    proc, log = daemon_for(side, port)
    # Speech, not a tone: the daemon's silence gate and the model both need real audio. Taken from
    # the canonical slice so the clip is the meeting, not a synthetic waveform.
    wav = HERE / "evidence" / "contract-clip.wav"
    wav.parent.mkdir(parents=True, exist_ok=True)
    if not wav.exists():
        prepare_slice()
        import wave
        with wave.open(str(AUDIO)) as w:
            frames = w.readframes(int(30.0 * 16000))
            params = w.getparams()
        with wave.open(str(wav), "wb") as w:
            w.setparams(params)
            w.writeframes(frames)
    run = p.Run(side, "contract", port, wav, REFERENCE if REFERENCE.exists() else wav, SCORING)
    run.model_dir(MODEL_DIR)
    base = f"http://127.0.0.1:{port}"
    try:
        wait_health(base)
        pid = listening_pid(port)
        assert pid, f"nothing listens on port {port}"
        # Warm the model so the timing below measures inference, not the first load.
        warm = h.transcribe(base, wav.read_bytes(), timeout=900)
        assert warm.status_code == 200 and warm.json().get("text"), (
            f"the warm-up produced no text: {warm.status_code} {warm.text[:200]}")
        import threading
        result = {}

        def infer():
            started = time.monotonic()
            r = h.transcribe(base, wav.read_bytes(), timeout=900)
            result["infer_s"] = time.monotonic() - started
            result["infer_status"] = r.status_code

        t = threading.Thread(target=infer)
        t.start()
        time.sleep(1.0)  # the request is in the model by now
        samples = []
        for _ in range(20):
            started = time.monotonic()
            with urllib.request.urlopen(base + "/health", timeout=5) as r:
                assert r.status == 200
            samples.append((time.monotonic() - started) * 1000)
            time.sleep(0.05)
        run.ran(["python3", "-c", "20 sequential GET /health during one transcription"])
        t.join(timeout=1800)

        before = footprint_kb(pid)
        started = time.monotonic()
        req = urllib.request.Request(base + "/unload", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            unload_ms = (time.monotonic() - started) * 1000
            unload_status = r.status
        time.sleep(1.5)
        after = footprint_kb(pid)
        loaded = json.loads(urllib.request.urlopen(base + "/health", timeout=5).read())["loaded"]
        run.ran(["curl", "-X", "POST", base + "/unload"])
        run.numbers(health_ms_max=round(max(samples), 2),
                    health_ms_median=round(statistics.median(samples), 2),
                    health_samples=[round(s, 2) for s in samples],
                    inference_seconds=round(result.get("infer_s", 0), 2),
                    unload_ms=round(unload_ms, 2), unload_status=unload_status,
                    rss_after_unload_kb=after["rss_kb"], rss_before_unload_kb=before["rss_kb"],
                    phys_footprint_before_unload_kb=before["phys_footprint_kb"],
                    phys_footprint_after_unload_kb=after["phys_footprint_kb"],
                    loaded_after_unload=loaded,
                    daemon_pid=pid, wrapper_pid=proc.pid, port=port,
                    clip_is_speech=True, clip_seconds=30.0)
        run.transcript_text(json.dumps({"unload_status": unload_status,
                                        "loaded_after": loaded,
                                        "health_ms": [round(s, 2) for s in samples]}, indent=1),
                            "contract.json")
    finally:
        stop_and_record(run, proc, port)
    return run.write()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Measure one side; write a manifest.")
    ap.add_argument("kind", choices=["cer", "contract"])
    ap.add_argument("--side", choices=["old", "new"], required=True)
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args(argv)
    port = a.port or h.free_port()
    p.refuse_port_8000(port)
    if not p.port_is_free(port):
        raise SystemExit(f"port {port} is already in use")
    path = measure_cer(a.side, port) if a.kind == "cer" else measure_contract(a.side, port)
    print(path)


if __name__ == "__main__":
    main()
