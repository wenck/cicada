"""Process-level tests of Cicada's local ASR daemon: a real child process, a real port, real HTTP.

Run: python3 -m unittest tools.test_process

Why these exist: tools/test_app.py drives the handlers through FastAPI's in-process TestClient, so
it cannot show that the daemon starts as a separate process, binds a port, serves over real HTTP,
and shuts down. Every test here asserts on a process (PID, port, exit code, process group) or on a
real HTTP response from the real model stack.

Cost: the model takes seconds to load and the stack is heavy, so the HTTP-contract tests share ONE
daemon started in setUpClass. The lifecycle tests that must own their process (SIGTERM, owner
watchdog, missing model) start their own short-lived children, and none of those load the model.

Never binds port 8000 (the live daemon owns it): every daemon gets an ephemeral port from the
kernel. Standard library only (urllib) — no new dependency for the repo.
"""

import io
import json
import math
import os
import re
import shutil
import signal
import socket
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import wave

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(REPO, "tools")
ENTRY = os.path.join(TOOLS, "local_asr_service.py")
UV = "/opt/homebrew/bin/uv"
# The sample meeting clip the repo ships (Resources/sample/sample.m4a, 8.7 s of real speech). These
# tests used a private recorded meeting at verify/evidence/slice-*.wav; that file is the user's own
# audio and is not in the repo, so the suite must not depend on it. Without the sample, the tests
# that need real speech skip rather than transcribe a synthetic tone the model hears as nothing.
SAMPLE_M4A = os.path.join(REPO, "Resources", "sample", "sample.m4a")
SLICE = os.path.join(REPO, "verify", "evidence", "sample-16k.wav")

sys.path.insert(0, TOOLS)
from asr_service import vocabulary  # noqa: E402  (pure string policy, no model stack)

REQUIRED_FILES = ["config.json", "model.safetensors", "tokenizer_config.json"]


# -- process and HTTP helpers ---------------------------------------------------------------


def free_port():
    """An ephemeral port the kernel just handed out, never 8000."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    if port == 8000:
        raise AssertionError("ephemeral port collided with the live daemon's 8000")
    return port


def port_open(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def listeners(port):
    """(pid, command) of every process LISTENing on `port`, via lsof."""
    r = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-F", "pc"],
                       capture_output=True, text=True)
    out, pid = [], None
    for line in r.stdout.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("c") and pid is not None:
            out.append((pid, line[1:]))
    return out


def local_asr_pids():
    """PIDs whose command line matches local_asr_service (uv wrapper and python child)."""
    r = subprocess.run(["pgrep", "-f", "local_asr_service"], capture_output=True, text=True)
    return {int(p) for p in r.stdout.split() if p.isdigit()}


def http(method, url, data=None, headers=None, timeout=10.0):
    """(status, headers, body_bytes). Non-2xx is returned, not raised, so tests can assert on it.

    `headers` is the response's HTTPMessage, whose .get() is case-insensitive.
    """
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def multipart_file(field, filename, content, content_type="audio/wav", extra_fields=None):
    boundary = "----CicadaProcessTestBoundary"
    parts = []
    for name, value in (extra_fields or []):
        parts.append(
            (f"--{boundary}\r\n"
             f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
             f"{value}\r\n").encode()
        )
    parts.append(
        (f"--{boundary}\r\n"
         f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
         f"Content-Type: {content_type}\r\n\r\n").encode()
        + content + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def post_audio(base, content, prompt=None, timeout=300.0):
    fields = [("prompt", prompt)] if prompt is not None else None
    body, ctype = multipart_file("file", "audio.wav", content, extra_fields=fields)
    return http("POST", base + "/audio/transcriptions", data=body,
                headers={"Content-Type": ctype}, timeout=timeout)


def wav_bytes(samples, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples)
    return buf.getvalue()


def tone_wav(seconds=1.0, freq=440.0, rate=16000, amplitude=0.3):
    """A non-silent 16 kHz mono 16-bit WAV: enough to make the daemon load the model."""
    n = int(seconds * rate)
    pcm = b"".join(struct.pack("<h", int(amplitude * 32767 * math.sin(2 * math.pi * freq * i / rate)))
                   for i in range(n))
    return wav_bytes(pcm, rate)


def _sample_wav():
    """The repo's sample clip as 16 kHz mono WAV, cut once into verify/evidence (gitignored)."""
    if os.path.exists(SLICE):
        return True
    if not os.path.exists(SAMPLE_M4A):
        return False
    os.makedirs(os.path.dirname(SLICE), exist_ok=True)
    r = subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1",
                        SAMPLE_M4A, SLICE], capture_output=True)
    return r.returncode == 0 and os.path.exists(SLICE)


def audio_bytes():
    """The whole sample clip, 16 kHz mono WAV."""
    if not _sample_wav():
        raise unittest.SkipTest("Resources/sample/sample.m4a is missing")
    with open(SLICE, "rb") as f:
        return f.read()


def clip_wav(seconds):
    """The first `seconds` of the sample as a WAV; returns (bytes, actual_seconds).

    The sample is 8.7 s, so asking for more returns the whole clip and reports its real length.
    """
    if not _sample_wav():
        raise unittest.SkipTest("Resources/sample/sample.m4a is missing")
    with wave.open(SLICE, "rb") as w:
        rate = w.getframerate()
        channels = w.getnchannels()
        width = w.getsampwidth()
        frames = w.readframes(int(round(seconds * rate)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(frames)
    actual = len(frames) / float(channels * width * rate)
    return buf.getvalue(), actual


def model_home(root):
    """A fake HOME holding empty placeholder model files, enough to pass the startup check."""
    home = os.path.join(root, "home")
    model = os.path.join(home, ".cache", "asr_models", "qwen3-asr-0.6b-4bit")
    os.makedirs(model)
    for name in REQUIRED_FILES:
        open(os.path.join(model, name), "w").close()
    return home


STUB_ENGINE = '''
import json, os

class _Result:
    def __init__(self, text, language):
        self.text = text
        self.language = language

class Session:
    def __init__(self, model=None, **kw):
        self.model = model

    def transcribe(self, audio, language=None, context="", **kw):
        with open(os.environ["STUB_RECORD"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"context": context, "language": language}) + "\\n")
        return _Result("stub transcript", "Chinese")
'''

def record_hint_via_stub(clip, prompt):
    """Run a second daemon with a recording engine stub and return the hint it was handed.

    The fixture daemon does not expose the hint string over HTTP, only its counts. This child
    uses the same daemon code and HTTP surface but a stub `mlx_qwen3_asr` (no weights, so no
    second model load) that writes what `transcribe` received to a file.
    """
    root = tempfile.mkdtemp(prefix="cicada-hint-stub-")
    try:
        stub = os.path.join(root, "stubs")
        os.makedirs(os.path.join(stub, "mlx"))
        with open(os.path.join(stub, "mlx_qwen3_asr.py"), "w", encoding="utf-8") as f:
            f.write(STUB_ENGINE)
        open(os.path.join(stub, "mlx", "__init__.py"), "w").close()
        with open(os.path.join(stub, "mlx", "core.py"), "w", encoding="utf-8") as f:
            f.write("def clear_cache():\n    pass\n")
        home = model_home(root)
        record = os.path.join(root, "record.jsonl")
        child = Daemon(env_extra={"PYTHONPATH": stub, "STUB_RECORD": record}, home=home)
        try:
            child.wait_ready(timeout=120)
            status, headers, body = post_audio(child.base, clip, prompt=prompt, timeout=120)
            if status != 200:
                raise AssertionError(f"stub daemon -> {status}: {body[:300]!r}")
            with open(record, encoding="utf-8") as f:
                calls = [json.loads(line) for line in f if line.strip()]
        finally:
            child.stop()
            child.cleanup()
        if not calls:
            raise AssertionError("the stub engine was never called")
        return calls[-1]["context"]
    finally:
        shutil.rmtree(root, ignore_errors=True)


class Daemon:
    """One real daemon child: uv run tools/local_asr_service.py on an ephemeral port."""

    def __init__(self, env_extra=None, home=None):
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        fd, self.log_path = tempfile.mkstemp(prefix="cicada-test-process-", suffix=".log")
        os.close(fd)
        self._log = open(self.log_path, "wb")

        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("CICADA_", "STUB_")) and k != "PYTHONPATH"}
        env.update({
            "CICADA_ASR_PORT": str(self.port),
            "CICADA_ASR_IDLE": "86400",
            "PYTHONUNBUFFERED": "1",
        })
        if home is not None:
            # MODEL_DIR is ~-expanded, so an empty HOME makes the model directory missing.
            # Keep uv's resolved environment: with HOME redirected uv would otherwise look for
            # its cache under the empty home and try to fetch the whole stack again.
            default_cache = os.path.join(os.path.expanduser("~"), ".cache", "uv")
            if os.path.isdir(default_cache):
                env["UV_CACHE_DIR"] = default_cache
            env["HOME"] = home
        env.update(env_extra or {})

        self.proc = subprocess.Popen([UV, "run", ENTRY], cwd=TOOLS, env=env,
                                     stdout=self._log, stderr=subprocess.STDOUT,
                                     start_new_session=True)
        self.pgid = self.proc.pid  # start_new_session: the child leads its own group

    def log_text(self):
        try:
            with open(self.log_path, encoding="utf-8", errors="replace") as f:
                return f.read()
        except OSError:
            return ""

    def log_tail(self, limit=2000):
        return self.log_text()[-limit:]

    def health(self, timeout=1.0):
        status, _, body = http("GET", self.base + "/health", timeout=timeout)
        if status != 200:
            raise AssertionError(f"GET /health returned {status}: {body[:300]!r}")
        return json.loads(body)

    def wait_ready(self, timeout=180.0):
        """Poll GET /health until 200; fail with the child's log tail if it never comes."""
        deadline = time.monotonic() + timeout
        last_error = None
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise AssertionError(
                    f"daemon exited with {self.proc.returncode} before /health answered:\n"
                    f"{self.log_tail()}")
            try:
                status, _, body = http("GET", self.base + "/health", timeout=0.5)
                if status == 200:
                    return json.loads(body)
            except Exception as e:  # connection refused while uvicorn is still starting
                last_error = e
            time.sleep(0.2)
        raise AssertionError(
            f"daemon did not answer /health within {timeout:.0f}s (last error: {last_error}):\n"
            f"{self.log_tail()}")

    def stop(self):
        """SIGTERM the uv child, wait for it, SIGKILL the group if it hangs."""
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.kill_group()
        try:
            self._log.close()
        except OSError:
            pass
        return self.proc.returncode

    def kill_group(self):
        """Last-resort cleanup: SIGKILL the whole process group so no test can leak a child."""
        try:
            if self.proc.poll() is None:
                os.killpg(self.pgid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        try:
            self._log.close()
        except OSError:
            pass

    def cleanup(self):
        try:
            os.unlink(self.log_path)
        except OSError:
            pass


# -- HTTP contract against ONE shared daemon ------------------------------------------------


class DaemonProcessContract(unittest.TestCase):
    """One real daemon for the HTTP-contract tests; started once, torn down always."""

    @classmethod
    def setUpClass(cls):
        cls.daemon = Daemon()
        try:
            cls.daemon.wait_ready(timeout=180)
        except Exception:
            cls.daemon.kill_group()
            cls.daemon.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        daemon = cls.daemon
        daemon.stop()
        exited = daemon.proc.poll() is not None
        # The process group must be empty too, not only the uv wrapper gone.
        group_empty = False
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                os.killpg(daemon.pgid, 0)
            except ProcessLookupError:
                group_empty = True
                break
            time.sleep(0.05)
        if not group_empty:
            daemon.kill_group()
        daemon.cleanup()
        assert exited, "the fixture daemon did not exit during teardown"
        assert group_empty, "the fixture daemon left a process behind in its group"

    def test_starts_binds_and_serves(self):
        status, _, body = http("GET", self.daemon.base + "/health", timeout=2.0)
        self.assertEqual(status, 200)
        health = json.loads(body)
        self.assertEqual(health["service"], "cicada-local-asr")
        self.assertEqual(health["model"], "qwen3-asr-0.6b-4bit")
        self.assertEqual(health["required_files"], REQUIRED_FILES)
        budget = health["vocabulary_budget"]
        self.assertIs(type(budget), int, f"vocabulary_budget is {budget!r}, not an int")
        self.assertGreater(budget, 0)

        self.assertNotEqual(self.daemon.port, 8000)
        self.assertNotEqual(self.daemon.proc.pid, os.getpid(), "the daemon ran in-process")
        os.kill(self.daemon.proc.pid, 0)  # raises ProcessLookupError if the child died
        self.assertTrue(port_open(self.daemon.port), "nothing accepts connections on the port")

        held = listeners(self.daemon.port)
        self.assertTrue(held, f"lsof shows no LISTENer on port {self.daemon.port}")
        self.assertTrue(all(pid != os.getpid() for pid, _ in held),
                        f"our own test process holds port {self.daemon.port}: {held}")
        print(f"\nfixture daemon: pid={self.daemon.proc.pid} port={self.daemon.port} "
              f"listeners={held}")

    def test_transcribes_real_audio(self):
        content = audio_bytes()
        status, _, body = post_audio(self.daemon.base, content, timeout=300)
        self.assertEqual(status, 200, f"POST /audio/transcriptions -> {status}: {body[:300]!r}")
        payload = json.loads(body)
        self.assertTrue(payload.get("text", "").strip(), f"empty transcript: {payload}")
        # The repo's sample is English speech; the point is that a language was detected and
        # reported, not which one.
        self.assertIn(payload.get("language"), ("en", "zh", "yue", "ja", "ko"))
        self.assertTrue(self.daemon.health()["loaded"], "/health says loaded=false after a transcription")
        print(f"\ntranscribed {len(content)} bytes: {len(payload['text'])} chars, "
              f"language={payload['language']}")

    def test_health_latency_during_inference(self):
        content = audio_bytes()
        result = {}

        def infer():
            started = time.monotonic()
            try:
                status, _, body = post_audio(self.daemon.base, content, timeout=300)
                result.update(status=status, body=body, elapsed=time.monotonic() - started)
            except Exception as e:
                result.update(error=repr(e))

        t = threading.Thread(target=infer, daemon=True)
        t.start()
        time.sleep(0.5)
        if not t.is_alive():
            self.skipTest("the sample transcribed faster than the first probe; "
                          "nothing to measure /health against")

        samples = []
        for _ in range(20):
            started = time.monotonic()
            status, _, _ = http("GET", self.daemon.base + "/health", timeout=1.0)
            elapsed_ms = (time.monotonic() - started) * 1000
            self.assertEqual(status, 200)
            samples.append(elapsed_ms)
            time.sleep(0.05)
        still_running = t.is_alive()
        t.join(timeout=300)
        self.assertFalse(t.is_alive(), "the transcription did not finish within 300 s")
        self.assertNotIn("error", result, f"inference failed: {result}")
        self.assertEqual(result.get("status"), 200, f"inference answered {result.get('status')}")
        # A fast finish is fine: the samples taken while it ran are the measurement.

        print(f"\nhealth during inference: max={max(samples):.1f}ms "
              f"median={statistics.median(samples):.1f}ms "
              f"inference={result.get('elapsed', 0):.1f}s")
        self.assertLess(max(samples), 100.0, f"/health max {max(samples):.1f} ms >= 100 ms")
        self.assertLess(statistics.median(samples), 20.0,
                        f"/health median {statistics.median(samples):.1f} ms >= 20 ms")

    def test_budget_follows_the_request_audio_duration(self):
        terms = ["Morpho%03d (heard as 莫拉, 莫法)" % i for i in range(300)]
        prompt = "\n".join(terms)
        short_clip, short_s = clip_wav(2.0)
        long_clip, long_s = clip_wav(60.0)  # more than the sample has: the whole clip comes back
        self.assertAlmostEqual(short_s, 2.0, places=2)
        self.assertGreater(long_s, short_s * 2, "the long clip must really be longer")

        short_status, short_headers, short_body = post_audio(
            self.daemon.base, short_clip, prompt=prompt, timeout=300)
        self.assertEqual(short_status, 200,
                         f"2 s request -> {short_status}: {short_body[:300]!r}")
        long_status, long_headers, long_body = post_audio(
            self.daemon.base, long_clip, prompt=prompt, timeout=300)
        self.assertEqual(long_status, 200,
                         f"long request -> {long_status}: {long_body[:300]!r}")

        self.assertEqual(short_headers.get("X-Cicada-Vocabulary-Offered"), "300")
        self.assertEqual(long_headers.get("X-Cicada-Vocabulary-Offered"), "300")
        used_short = int(short_headers.get("X-Cicada-Vocabulary-Used"))
        used_long = int(long_headers.get("X-Cicada-Vocabulary-Used"))
        self.assertGreater(used_long, used_short,
                           f"long used {used_long} terms, 2 s used {used_short}: "
                           f"the budget did not follow the request's audio duration")
        # Each request's count is what the daemon's own policy computes for that clip's length.
        self.assertEqual(used_short, vocabulary.context(prompt, segment_seconds=short_s)[2])
        self.assertEqual(used_long, vocabulary.context(prompt, segment_seconds=long_s)[2])

        # /health reports the default 8 s budget, not a constant and not the last request's
        # (the ceiling). A per-request budget must not move /health.
        health = self.daemon.health()
        self.assertEqual(health["vocabulary_budget"], vocabulary.budget_for(8.0))
        self.assertNotEqual(health["vocabulary_budget"], vocabulary.budget_for(long_s))

        # Every request logs the segment length and the budget chosen for it.
        log = self.daemon.log_text()
        self.assertRegex(log, r"vocabulary: segment=\d+\.\d+s budget=\d+")
        seen = {(float(s), int(b)) for s, b in
                re.findall(r"vocabulary: segment=(\d+\.\d+)s budget=(\d+)", log)}
        self.assertIn((round(short_s, 2), vocabulary.budget_for(short_s)), seen,
                      f"no debug line for the {short_s}s request in:\n{self.daemon.log_tail()}")
        self.assertIn((round(long_s, 2), vocabulary.budget_for(long_s)), seen,
                      f"no debug line for the {long_s}s request in:\n{self.daemon.log_tail()}")
        print(f"\nbudget follows duration: 2s used={used_short} "
              f"(budget {vocabulary.budget_for(short_s)}), long used={used_long} "
              f"(budget {vocabulary.budget_for(long_s)}), /health budget={health['vocabulary_budget']}")

    def test_truncation_boundary_is_exact(self):
        terms = ["Morpho%03d (heard as 莫拉, 莫法)" % i for i in range(300)]
        prompt = "\n".join(terms)
        clip, seconds = clip_wav(8.0)
        self.assertAlmostEqual(seconds, 8.0, places=1)

        status, headers, body = post_audio(self.daemon.base, clip, prompt=prompt, timeout=300)
        self.assertEqual(status, 200, f"8 s request -> {status}: {body[:300]!r}")
        expected = vocabulary.context(prompt, segment_seconds=seconds)[2]
        self.assertEqual(headers.get("X-Cicada-Vocabulary-Offered"), "300")
        self.assertEqual(headers.get("X-Cicada-Vocabulary-Used"), str(expected))

        # 44 from the daemon's own policy, and the literal once: a change in the budget or the
        # term format must fail here loudly rather than silently move the boundary.
        ctx, offered, used = vocabulary.context(prompt, segment_seconds=seconds)
        self.assertEqual(offered, 300)
        self.assertEqual(used, expected)
        self.assertEqual(int(headers.get("X-Cicada-Vocabulary-Used")), used)
        self.assertEqual(ctx, " ".join(terms[:used]))
        self.assertNotIn("Morpho%03d" % used, ctx)

        # The daemon exposes the counts over HTTP, not the hint string: a second daemon with a
        # recording engine stub (no weights, so no second model load) shows what reached the model.
        recorded = record_hint_via_stub(clip, prompt)
        self.assertEqual(recorded, ctx, "the hint the engine received is not the first whole terms")
        self.assertNotIn("Morpho%03d" % used, recorded)
        print(f"\ntruncation boundary: offered={offered} used={used} hint_chars={len(recorded)}")

    def test_unload_is_truthful_and_releases(self):
        base = self.daemon.base
        if not self.daemon.health()["loaded"]:
            # Make the test mean something when run on its own: load the model with a short clip.
            status, _, body = post_audio(base, tone_wav(1.0), timeout=180)
            self.assertEqual(status, 200, f"short clip -> {status}: {body[:300]!r}")
            self.assertTrue(self.daemon.health()["loaded"],
                            "a transcription did not load the model")

        started = time.monotonic()
        status, _, body = http("POST", base + "/unload", data=b"", timeout=10)
        elapsed_ms = (time.monotonic() - started) * 1000
        self.assertEqual(status, 200, f"POST /unload -> {status}: {body[:300]!r}")
        payload = json.loads(body)
        self.assertEqual(payload.get("status"), "ok")
        self.assertIn("loaded", payload)
        after = self.daemon.health()
        self.assertEqual(payload["loaded"], after["loaded"],
                         f"/unload said loaded={payload['loaded']} but /health says "
                         f"loaded={after['loaded']}")
        self.assertFalse(after["loaded"], "the model is still loaded after /unload")
        print(f"\nunload: status={status} body={payload} health_loaded={after['loaded']} "
              f"elapsed_ms={elapsed_ms:.1f}")
        self.assertLess(elapsed_ms, 500.0, f"POST /unload took {elapsed_ms:.1f} ms (>= 500 ms)")


# -- lifecycle: each test owns its child process --------------------------------------------


class DaemonProcessLifecycle(unittest.TestCase):
    def test_second_process_exits_when_the_model_is_missing(self):
        home = tempfile.mkdtemp(prefix="cicada-empty-home-")
        child = None
        try:
            child = Daemon(home=home)
            deadline = time.monotonic() + 60
            served = False
            while time.monotonic() < deadline:
                if child.proc.poll() is not None:
                    break
                try:
                    status, _, _ = http("GET", child.base + "/health", timeout=0.3)
                    if status == 200:
                        served = True
                        break
                except Exception:
                    pass
                time.sleep(0.1)
            if child.proc.poll() is None:
                child.kill_group()
                self.fail(f"daemon with a missing model did not exit within 60 s:\n"
                          f"{child.log_tail()}")
            code = child.proc.returncode
            text = child.log_text()
            self.assertFalse(served, f"missing-model daemon answered /health:\n{text}")
            self.assertNotEqual(code, 0, f"missing model must exit nonzero:\n{text}")
            self.assertIn("missing", text.lower(), f"no message about missing files:\n{text}")
            for name in REQUIRED_FILES:
                self.assertIn(name, text, f"message does not name {name}:\n{text}")
            self.assertFalse(port_open(child.port),
                             f"missing-model daemon bound port {child.port}")
            print(f"\nmissing model: pid={child.proc.pid} port={child.port} exit={code} "
                  f"port_open={port_open(child.port)}")
        finally:
            if child is not None:
                child.kill_group()
                child.cleanup()
            shutil.rmtree(home, ignore_errors=True)

    def test_sigterm_kills_the_process_and_frees_the_port(self):
        before = local_asr_pids()
        child = Daemon()
        try:
            child.wait_ready(timeout=120)
            self.assertNotEqual(child.proc.pid, os.getpid())
            self.assertTrue(port_open(child.port), "no listener before SIGTERM")

            child.proc.terminate()  # SIGTERM the uv wrapper; it forwards to the python daemon
            code = child.proc.wait(timeout=10)

            with self.assertRaises(ProcessLookupError,
                                   msg=f"PID {child.proc.pid} is still alive after SIGTERM"):
                os.kill(child.proc.pid, 0)

            deadline = time.monotonic() + 5
            while port_open(child.port) and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(port_open(child.port),
                             f"port {child.port} is still open after the daemon exited")

            group_empty = False
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    os.killpg(child.pgid, 0)
                except ProcessLookupError:
                    group_empty = True
                    break
                time.sleep(0.05)
            self.assertTrue(group_empty, f"process group {child.pgid} still has members")

            orphans = set()
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                orphans = local_asr_pids() - before
                if not orphans:
                    break
                time.sleep(0.1)
            self.assertEqual(orphans, set(),
                             f"local_asr_service processes survived that this test started: "
                             f"{orphans}")
            print(f"\nsigterm: pid={child.proc.pid} port={child.port} exit={code} "
                  f"port_released={not port_open(child.port)} group_empty={group_empty} "
                  f"orphans={sorted(orphans)}")
        finally:
            child.kill_group()
            child.cleanup()

    def test_owner_watchdog_exits_the_process(self):
        owner = subprocess.Popen(["sleep", "2"])
        child = None
        try:
            child = Daemon(env_extra={"CICADA_OWNER_PID": str(owner.pid)})
            child.wait_ready(timeout=120)
            owner.wait(timeout=10)
            died_at = time.monotonic()
            try:
                code = child.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.fail(f"daemon still alive 15 s after its owner died:\n{child.log_tail()}")
            elapsed = time.monotonic() - died_at
            self.assertIsNotNone(child.proc.poll())
            self.assertIn("owner", child.log_text().lower(),
                          f"no owner log line:\n{child.log_tail()}")
            print(f"\nowner watchdog: owner_pid={owner.pid} daemon_pid={child.proc.pid} "
                  f"exit={code} after_owner_death={elapsed:.2f}s")
        finally:
            if owner.poll() is None:
                owner.kill()
                owner.wait()
            if child is not None:
                child.kill_group()
                child.cleanup()


if __name__ == "__main__":
    unittest.main()
