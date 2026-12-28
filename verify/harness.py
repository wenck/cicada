"""Shared plumbing for the verification suites: start a daemon on an ephemeral port, talk HTTP.

The daemon is the real one (entry point, FastAPI app, audio decode, threading and locks). Only the
model stack is stubbed: `stubs/mlx_qwen3_asr` and `stubs/mlx` are put first on PYTHONPATH, so the
daemon runs its real code against a deterministic engine that can be slow, can fail on load or on
inference, and can report what it was asked to transcribe. That keeps the suite independent of
675 MB of weights and of MLX/Metal, while every layer the contract lives in is the shipped one.

No test here binds a fixed port, copies weights, or talks to the live daemon on 8000.
"""

import dataclasses
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
STUBS = HERE / "stubs"
REFACTOR = Path(os.environ.get("VERIFY_REFACTOR", "/Users/wendic/cicada-refactor"))
BASELINE = Path(os.environ.get("VERIFY_BASELINE", "/tmp/cicada-baseline"))

TARGETS = {
    # The pre-refactor tree, exported read-only from cicada-src at 741236e.
    "baseline": BASELINE,
    "new": REFACTOR,
}

TARGET = os.environ.get("VERIFY_TARGET", "new")
if TARGET not in TARGETS:
    raise RuntimeError(f"VERIFY_TARGET must be one of {sorted(TARGETS)}, not {TARGET!r}")


def repo() -> Path:
    return TARGETS[TARGET]


def tools_dir() -> Path:
    return repo() / "tools"


def model_files() -> list:
    return ["config.json", "model.safetensors", "tokenizer_config.json"]


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wav_bytes(seconds=0.5, freq=440.0, amplitude=0.2, sample_rate=16000, silence=False) -> bytes:
    n = int(seconds * sample_rate)
    if silence:
        samples = np.zeros(n, dtype=np.float32)
    else:
        t = np.arange(n) / sample_rate
        samples = (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)
    import io

    with io.BytesIO() as bio:
        sf.write(bio, samples, sample_rate, format="WAV", subtype="PCM_16")
        return bio.getvalue()


@dataclasses.dataclass
class Daemon:
    base_url: str
    port: int
    proc: subprocess.Popen
    home: Path
    out_path: Path
    err_path: Path
    env: dict

    def text(self) -> str:
        return _read(self.out_path) + _read(self.err_path)

    def stderr(self) -> str:
        return _read(self.err_path)

    def listening_pid(self):
        """The process on this port, or None. Catches an orphan after the child is gone."""
        r = subprocess.run(["lsof", "-nP", f"-iTCP:{self.port}", "-sTCP:LISTEN", "-t"],
                           capture_output=True, text=True)
        pids = [int(x) for x in r.stdout.split() if x.strip().isdigit()]
        return pids[0] if pids else None

    def stop(self, allow=(-15, 0, 143)):
        """Terminate and prove it: a real exit code, and nothing left on the port.

        Returns the exit code. -15 is SIGTERM and 0 a clean self-exit. 143 is 128+15: a `uv run`
        wrapper reports the signal as a shell exit status rather than as -15, and the daemon behind
        it did receive SIGTERM. Anything else is a failure the caller would otherwise never see, and
        a surviving listener is an orphan.
        """
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=10)
        code = self.proc.returncode
        if code not in allow:
            raise AssertionError(f"daemon on port {self.port} exited {code}, expected one of {allow}:\n"
                                 + self.text()[-2000:])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.listening_pid() is not None:
            time.sleep(0.05)
        orphan = self.listening_pid()
        if orphan is not None:
            raise AssertionError(f"orphan pid {orphan} still listens on port {self.port} after exit "
                                 f"{code}")
        return code


def _read(path: Path) -> str:
    try:
        return path.read_text(errors="replace")
    except FileNotFoundError:
        return ""


def make_home(root: Path, present=None) -> Path:
    """A fake HOME whose model directory holds `present` of the required files.

    Empty placeholder files, not weight copies: nothing here is ever loaded.
    """
    home = root / "home"
    model = home / ".cache" / "asr_models" / "qwen3-asr-0.6b-4bit"
    model.mkdir(parents=True, exist_ok=True)
    for name in (model_files() if present is None else present):
        (model / name).write_bytes(b"")
    return home


def start_daemon(tmp: Path, stub_env=None, present=None, timeout=25.0, target=None) -> Daemon:
    """Start the target tree's daemon on a free port and wait until /health answers.

    `target` picks the tree explicitly ("baseline" or "new"); the default is VERIFY_TARGET.
    """
    tools = (TARGETS[target] if target else repo()) / "tools"
    home = make_home(tmp, present)
    out_path, err_path = tmp / "daemon.out", tmp / "daemon.err"
    last = None
    for _ in range(3):
        port = free_port()
        env = {
            k: v for k, v in os.environ.items()
            if not k.startswith(("STUB_", "CICADA_"))
        }
        env.update({
            "HOME": str(home),
            "PYTHONPATH": os.pathsep.join([str(STUBS), str(tools)]),
            "PYTHONUNBUFFERED": "1",
            "CICADA_ASR_PORT": str(port),
            "CICADA_ASR_IDLE": "3600",  # never let the idle watcher unload under a test
        })
        env.update(stub_env or {})
        entry = tools / "local_asr_service.py"
        with open(out_path, "wb") as out, open(err_path, "wb") as err:
            proc = subprocess.Popen(
                [sys.executable, str(entry)], env=env, stdout=out, stderr=err, cwd=str(tools)
            )
        daemon = Daemon(f"http://127.0.0.1:{port}", port, proc, home, out_path, err_path, env)
        if _wait_ready(daemon, timeout):
            return daemon
        last = daemon
        daemon.stop()
        if "address already in use" not in daemon.text().lower():
            break
    raise RuntimeError(f"daemon did not become ready:\n{last.text() if last else ''}")


def _wait_ready(daemon: Daemon, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if daemon.proc.poll() is not None:
            return False
        try:
            r = httpx.get(daemon.base_url + "/health", timeout=0.5)
            if r.status_code == 200:
                return True
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    return False


def health(base_url, timeout=2.0) -> dict:
    r = httpx.get(base_url + "/health", timeout=timeout)
    r.raise_for_status()
    return r.json()


def transcribe(base_url, wav, prompt=None, language=None, timeout=60.0, path="/audio/transcriptions"):
    data = {}
    if prompt is not None:
        data["prompt"] = prompt
    if language is not None:
        data["language"] = language
    return httpx.post(
        base_url + path,
        files={"file": ("clip.wav", wav, "audio/wav")},
        data=data,
        timeout=timeout,
    )


def wait_for_lines(path: Path, prefix: str, count=1, timeout=10.0) -> int:
    """Wait until `path` holds at least `count` lines starting with `prefix`; return how many."""
    deadline = time.monotonic() + timeout
    seen = 0
    while time.monotonic() < deadline:
        seen = sum(1 for line in _read(path).splitlines() if line.startswith(prefix))
        if seen >= count:
            return seen
        time.sleep(0.01)
    raise AssertionError(f"waited {timeout}s for {count} {prefix!r} marks, saw {seen}:\n{_read(path)}")


def marks(path: Path):
    """(kind, wall-clock) for each line the stub engine wrote."""
    out = []
    for line in _read(path).splitlines():
        parts = line.split()
        if len(parts) == 2:
            out.append((parts[0], float(parts[1])))
    return out


def records(path: Path) -> list:
    import json

    out = []
    for line in _read(path).splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out
