"""The daemon's HTTP contract, asserted over a real child process on an ephemeral port.

Every test launches the target tree's daemon with harness.start_daemon (subprocess.Popen, stub
ASR engine first on PYTHONPATH), waits for /health, talks real HTTP, then stops it and asserts the
exit code is SIGTERM/0 and nothing is left listening. No fixed port, no weights, one model at a
time.

Contract proven here (the app relies on each point):
  /health and /     200, service == "cicada-local-asr", bool loaded, list owners
  /owner            POST adds a pid, DELETE removes it, both visible in /health
  /health latency   every one of 20 sequential calls answers under 100 ms during an inference
  /unload           prompt (< 1000 ms) while an inference is in flight, body {"status":"ok",
                    "loaded":false}, and a following /health says loaded == false
  500-on-error      a model failure is 500 with {"error": ...}; silent or empty audio is 200 {"text":""}
"""

import json
import os
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness as h
import provenance as p

RECORDED = {}


def note(test, **kw):
    RECORDED.setdefault(test, {}).update(kw)


@contextmanager
def running(tmp_path, test_name, stub_env=None):
    """A real daemon child on an ephemeral port; stop() proves the exit and port release."""
    d = h.start_daemon(tmp_path / test_name, stub_env=stub_env)
    try:
        assert d.proc.pid != os.getpid(), "the daemon ran in-process"
        assert d.port != 8000, "a test bound the live daemon's port 8000"
        note(test_name, pid=d.proc.pid, port=d.port, target=h.TARGET)
        yield d
    finally:
        code = d.stop()
        note(test_name, exit_code=code, port_free_after_exit=d.listening_pid() is None)


@pytest.fixture(scope="session", autouse=True)
def _provenance_manifest(tmp_path_factory):
    yield
    side = "new" if h.TARGET == "new" else "old"
    tmp = tmp_path_factory.mktemp("health-contract")
    clip = tmp / "clip.wav"
    clip.write_bytes(h.wav_bytes(0.3))
    port = next((v.get("port") for v in RECORDED.values() if v.get("port")), 0)
    try:
        run = p.Run(side, "health-contract", port or 0, clip, clip, Path(__file__))
        flat = {}
        for test, values in RECORDED.items():
            for k, v in values.items():
                flat[f"{test}__{k}"] = v
        run.numbers(**flat)
        run.transcript_text(json.dumps(RECORDED, indent=1, sort_keys=True) + "\n",
                            "health-contract.json")
        run.write()
    except Exception as e:  # never let an evidence write hide the test result
        print(f"provenance manifest not written: {e}", file=sys.stderr)


def test_health_and_root_report_service_loaded_and_owners(tmp_path):
    with running(tmp_path, "health_shape") as d:
        for path in ("/health", "/"):
            r = httpx.get(d.base_url + path, timeout=2)
            assert r.status_code == 200, f"GET {path} -> {r.status_code}"
            body = r.json()
            assert body.get("service") == "cicada-local-asr", f"GET {path}: {body}"
            assert isinstance(body.get("loaded"), bool), f"GET {path} loaded: {body}"
            assert isinstance(body.get("owners"), list), f"GET {path} owners: {body}"
            assert body["loaded"] is False, f"GET {path} before any request: {body}"

        r = h.transcribe(d.base_url, h.wav_bytes(0.3))
        assert r.status_code == 200, r.text[:300]
        assert r.json().get("text") == "stub transcript", r.text[:300]
        after = h.health(d.base_url)
        assert after["loaded"] is True, f"after a transcription: {after}"
        assert after["service"] == "cicada-local-asr"
        assert isinstance(after["owners"], list)
        note("health_shape", loaded_before=False, loaded_after=True)


def test_owner_post_adds_pid_and_delete_removes_it(tmp_path):
    pid = os.getpid()  # alive for the whole test, so the watchdog leaves it alone
    with running(tmp_path, "owners", stub_env={}) as d:
        r = httpx.post(d.base_url + "/owner", params={"pid": pid}, timeout=2)
        assert r.status_code == 200, r.text[:300]
        assert pid in r.json().get("owners", []), f"POST /owner body: {r.text[:300]}"
        assert pid in h.health(d.base_url)["owners"], "POST /owner not visible in /health"

        r = httpx.delete(d.base_url + "/owner", params={"pid": pid}, timeout=2)
        assert r.status_code == 200, r.text[:300]
        assert pid not in r.json().get("owners", []), f"DELETE /owner body: {r.text[:300]}"
        assert pid not in h.health(d.base_url)["owners"], "DELETE /owner not visible in /health"
        note("owners", pid_added_then_removed=pid)


def test_health_stays_under_100ms_during_inflight_inference(tmp_path):
    marker = tmp_path / "marker.txt"
    env = {"STUB_DELAY": "3", "STUB_MARKER": str(marker)}
    with running(tmp_path, "health_fast", stub_env=env) as d:
        warm = h.transcribe(d.base_url, h.wav_bytes(0.3), timeout=30)
        assert warm.status_code == 200, warm.text[:300]
        assert h.wait_for_lines(marker, "infer-start", count=1, timeout=5) >= 1

        result = {}

        def infer():
            started = time.monotonic()
            r = h.transcribe(d.base_url, h.wav_bytes(0.3), timeout=30)
            result["seconds"] = time.monotonic() - started
            result["status"] = r.status_code

        t = threading.Thread(target=infer, daemon=True)
        t.start()
        try:
            assert h.wait_for_lines(marker, "infer-start", count=2, timeout=10) >= 2, \
                "the second transcription never reached the model"
            samples = []
            for i in range(20):
                started = time.monotonic()
                r = httpx.get(d.base_url + "/health", timeout=2)
                elapsed = (time.monotonic() - started) * 1000
                samples.append(elapsed)
                assert r.status_code == 200, f"call {i}: {r.status_code}"
                assert r.json().get("loaded") is True, f"call {i}: {r.text[:200]}"
                assert elapsed < 100, f"/health call {i} took {elapsed:.1f} ms during inference"
        finally:
            t.join(timeout=30)
        assert result.get("status") == 200, f"the inference in flight failed: {result}"
        assert result.get("seconds", 0) >= 2.0, f"inference was not slow enough: {result}"
        note("health_fast", health_ms_max=round(max(samples), 2),
             health_ms_median=round(sorted(samples)[len(samples) // 2], 2),
             inference_seconds=round(result["seconds"], 2))


def test_unload_is_prompt_and_reports_unloaded_during_inflight_inference(tmp_path):
    marker = tmp_path / "marker.txt"
    env = {"STUB_DELAY": "5", "STUB_MARKER": str(marker)}
    with running(tmp_path, "unload", stub_env=env) as d:
        warm = h.transcribe(d.base_url, h.wav_bytes(0.3), timeout=30)
        assert warm.status_code == 200, warm.text[:300]
        assert h.wait_for_lines(marker, "infer-start", count=1, timeout=5) >= 1
        assert h.health(d.base_url)["loaded"] is True

        result = {}

        def infer():
            started = time.monotonic()
            r = h.transcribe(d.base_url, h.wav_bytes(0.3), timeout=30)
            result["seconds"] = time.monotonic() - started
            result["status"] = r.status_code

        t = threading.Thread(target=infer, daemon=True)
        t.start()
        try:
            assert h.wait_for_lines(marker, "infer-start", count=2, timeout=10) >= 2, \
                "the second transcription never reached the model"
            started = time.monotonic()
            r = httpx.post(d.base_url + "/unload", timeout=10)
            unload_ms = (time.monotonic() - started) * 1000
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            note("unload", unload_ms=round(unload_ms, 2), unload_status=r.status_code,
                 unload_body=body)
            assert unload_ms < 1000, (
                f"POST /unload took {unload_ms:.0f} ms with an inference in flight (limit 1000)")
            assert r.status_code == 200, r.text[:300]
            assert body.get("status") == "ok", f"POST /unload body: {body}"
            assert body.get("loaded") is False, (
                f"POST /unload with an inference in flight returned loaded={body.get('loaded')} "
                f"pending={body.get('pending')}; the contract expects loaded=False promptly")
            after = h.health(d.base_url)
            assert after["loaded"] is False, f"/health right after /unload: {after}"
        finally:
            t.join(timeout=30)
        # Once the in-flight request has finished the model must really be unloaded too.
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and h.health(d.base_url)["loaded"] is not False:
            time.sleep(0.05)
        assert h.health(d.base_url)["loaded"] is False, "/health still loaded after the inference ended"


def test_model_error_is_500_json_and_silence_is_200_empty(tmp_path):
    record = tmp_path / "record.jsonl"
    env = {"STUB_INFER_FAIL": "1", "STUB_RECORD": str(record)}
    with running(tmp_path, "errors", stub_env=env) as d:
        for label, wav in (("silent", h.wav_bytes(0.5, silence=True)), ("empty", b"")):
            r = h.transcribe(d.base_url, wav)
            assert r.status_code == 200, f"{label} WAV -> {r.status_code}: {r.text[:300]}"
            body = r.json()
            assert body.get("text") == "", f"{label} WAV body: {body}"
            assert "error" not in body, f"{label} WAV body: {body}"
        assert h.records(record) == [], f"silence/empty audio reached the model: {h.records(record)}"

        r = h.transcribe(d.base_url, h.wav_bytes(0.3))
        assert r.status_code == 500, f"failing inference -> {r.status_code}: {r.text[:300]}"
        assert r.headers.get("content-type", "").startswith("application/json"), \
            f"500 body is not JSON: {r.headers.get('content-type')}"
        body = r.json()
        assert isinstance(body, dict) and isinstance(body.get("error"), str) and body["error"], \
            f"500 body lacks a non-empty error key: {body}"
        assert len(h.records(record)) == 1, f"the failing transcription never reached the model"
        note("errors", infer_fail_status=r.status_code, silent_status=200, empty_status=200)
