"""Real child processes: start, assert over HTTP, SIGTERM, and prove nothing was left behind.

Which suites are real processes, and which are not:

  real child process   test_daemon_lifecycle.py (this file), test_bundle.py, measure.py,
                       test_cache_fallback.py (drives the Swift binary, which launches the daemon)
  in-process           test_vocabulary_delivery.py's `delivered()` helper and the property tests in
                       tools/test_vocabulary.py: pure string policy, no HTTP
  static               test_ci_runs_python_suite.py's structural checks (a subprocess there would
                       only test bash)
  in-process HTTP      the implementer's tools/test_app.py uses FastAPI's TestClient: no port, no
                       child. That is why this file exists: a TestClient cannot show that a daemon
                       survives SIGTERM, releases its port, or refuses to start on a broken model.

Every test here asserts on a process, not on a function: PID, port, exit code, and what is left
running afterwards.
"""

import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness as h
import provenance as p


def port_open(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def processes_for(port):
    """Every process still holding `port` open, as (pid, command)."""
    r = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-F", "pc"],
                       capture_output=True, text=True)
    out, pid = [], None
    for line in r.stdout.splitlines():
        if line.startswith("p"):
            pid = line[1:]
        elif line.startswith("c") and pid:
            out.append((int(pid), line[1:]))
    return out


def test_a_real_child_serves_then_exits_and_releases_its_port(tmp_path):
    """Start a child, use it over HTTP, SIGTERM it: it exits and the port is free again.

    The manifest records the PID, the port, the exit code and the times, so the run can be audited
    from the file rather than from this test's word.
    """
    daemon = h.start_daemon(tmp_path, stub_env={})
    pid, port = daemon.proc.pid, daemon.port
    started = time.time()
    assert pid != os.getpid(), "the daemon ran in-process"
    try:
        assert port_open(port), "no socket on the chosen port"
        body = h.health(daemon.base_url)
        assert body["service"] == "cicada-local-asr"
        assert h.transcribe(daemon.base_url, h.wav_bytes(0.3)).status_code == 200
        assert processes_for(port), f"nothing holds port {port}"

        daemon.proc.terminate()
        code = daemon.proc.wait(timeout=15)
    finally:
        if daemon.proc.poll() is None:
            daemon.proc.kill()
            daemon.proc.wait(timeout=10)
    finished = time.time()

    assert code == -15, f"SIGTERM exit code {code}, expected -15 (killed by SIGTERM)"
    deadline = time.time() + 5
    while port_open(port) and time.time() < deadline:
        time.sleep(0.05)
    assert not port_open(port), f"port {port} is still open after the daemon exited"
    assert not processes_for(port), f"a process still holds port {port}: {processes_for(port)}"

    print(f"\nreal child: pid={pid} port={port} exit={code} "
          f"lifetime={finished - started:.2f}s orphans={processes_for(port)}")
    clip = Path(tmp_path) / "clip.wav"
    clip.write_bytes(h.wav_bytes(0.3))
    run = p.Run("new", "lifecycle", port, clip, clip, Path(__file__)).ran(
        ["python3", "-m", "pytest", "verify/test_daemon_lifecycle.py::test_a_real_child_serves_then_exits_and_releases_its_port"])
    run.numbers(child_pid=pid, exit_code=code, port_released_after_exit=not port_open(port),
                orphans_after_exit=len(processes_for(port)),
                lifetime_seconds=round(finished - started, 2))
    run.transcript_text(f"pid={pid} port={port} exit={code}\n", "lifecycle.txt")
    run.write()


def test_sigterm_is_graceful_and_sigkill_leaves_no_orphan(tmp_path):
    """What stopping the process really does, measured rather than assumed.

    SIGTERM is graceful: uvicorn finishes the request in flight, so a 30 s inference delays the
    exit. That is correct for a shutdown but useless as an orphan guard, so the guarantee tested
    here is SIGKILL: an abrupt stop leaves nothing holding the port. (SIGTERM's behaviour is
    recorded as a number in the manifest, not asserted, because its duration depends on the work.)
    """
    # Graceful: a short inference in flight delays the exit by about its remaining duration.
    daemon = h.start_daemon(tmp_path / "graceful", stub_env={"STUB_DELAY": "3"})
    port = daemon.port

    def request():
        try:
            h.transcribe(daemon.base_url, h.wav_bytes(0.5), timeout=60)
        except Exception:
            pass  # the process may die under it; that is the case being tested

    import threading
    threading.Thread(target=request, daemon=True).start()
    time.sleep(0.8)
    started = time.time()
    daemon.proc.terminate()
    term_code = daemon.proc.wait(timeout=30)
    term_seconds = time.time() - started
    assert term_code == -15
    assert not processes_for(port), f"orphan after SIGTERM: {processes_for(port)}"

    # Abrupt: a long inference in flight must not keep the process or the port alive.
    daemon = h.start_daemon(tmp_path / "abrupt", stub_env={"STUB_DELAY": "30"})
    pid, port = daemon.proc.pid, daemon.port
    threading.Thread(target=request, daemon=True).start()
    time.sleep(0.8)
    started = time.time()
    daemon.proc.kill()
    kill_code = daemon.proc.wait(timeout=10)
    kill_seconds = time.time() - started
    deadline = time.time() + 5
    while (port_open(port) or processes_for(port)) and time.time() < deadline:
        time.sleep(0.05)
    print(f"\nSIGTERM during inference: exit={term_code} after {term_seconds:.2f}s")
    print(f"SIGKILL during inference: pid={pid} port={port} exit={kill_code} "
          f"after {kill_seconds:.2f}s orphans={processes_for(port)}")
    assert kill_code == -9
    assert not processes_for(port), f"orphan after SIGKILL: {processes_for(port)}"
    assert not port_open(port), f"port {port} still open after SIGKILL"

    clip = tmp_path / "clip.wav"
    clip.write_bytes(h.wav_bytes(0.5))
    run = p.Run("new", "lifecycle", port, clip, clip, Path(__file__))
    run.numbers(sigterm_exit_code=term_code, sigterm_seconds=round(term_seconds, 2),
                sigkill_exit_code=kill_code, sigkill_seconds=round(kill_seconds, 2),
                orphans_after_sigkill=len(processes_for(port)), child_pid=pid)
    run.transcript_text(f"sigterm={term_code} in {term_seconds:.2f}s; "
                        f"sigkill={kill_code} in {kill_seconds:.2f}s\n", "lifecycle.txt")
    run.write()


def test_a_missing_model_directory_exits_nonzero_with_a_clear_message(tmp_path):
    """No model: refuse at startup, do not serve an endpoint that 500s every request."""
    home = tmp_path / "empty-home"
    (home / ".cache" / "asr_models").mkdir(parents=True)
    port = h.free_port()
    out, err = tmp_path / "out", tmp_path / "err"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("STUB_", "CICADA_"))}
    env.update({"HOME": str(home), "CICADA_ASR_PORT": str(port), "PYTHONUNBUFFERED": "1",
                "PYTHONPATH": os.pathsep.join([str(h.STUBS), str(h.tools_dir())])})
    with open(out, "wb") as o, open(err, "wb") as e:
        proc = subprocess.Popen([sys.executable, str(h.tools_dir() / "local_asr_service.py")],
                                env=env, stdout=o, stderr=e, cwd=str(h.tools_dir()))
        try:
            code = proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            pytest.fail("the daemon started and kept serving with no model directory")
    text = (out.read_text(errors="replace") + err.read_text(errors="replace"))
    print(f"\nmissing model: exit={code} port_open={port_open(port)}\n  says: {text.strip()[-300:]}")
    assert code not in (0, None), f"a missing model must be a nonzero exit, got {code}"
    assert not port_open(port), "it bound a port despite having no model"
    assert "model" in text.lower(), f"no clear message about the model:\n{text}"


def test_the_health_probe_of_a_dead_child_fails_rather_than_hanging(tmp_path):
    """After the child is gone, a client call must fail fast: no stale port, no hang."""
    daemon = h.start_daemon(tmp_path, stub_env={})
    port = daemon.port
    daemon.stop()
    import httpx
    started = time.time()
    with pytest.raises(httpx.HTTPError):
        httpx.get(f"http://127.0.0.1:{port}/health", timeout=2)
    assert time.time() - started < 3
