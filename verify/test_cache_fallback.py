"""The ~/.cache fallback: a script that cannot answer `--required-files` must not be launched.

`LocalASRService.scriptPath` prefers the copy in the app bundle and falls back to
~/.cache/asr_models/local_asr_service.py. On a machine that upgraded from before the split, that
cache copy is the old single-file daemon: it has no `--required-files`, ignores argv entirely, and
its `__main__` binds a fixed port 8000. So this suite never runs the stale script's body: it runs
the app's own decision (compiled from the unchanged LocalASRService.swift) inside `sandbox-exec`
with `(deny network-bind)`, and reads what the app decided.

(d) is low priority: the check is here so a future "just launch it if the check fails" change is
caught, not because the current code is suspect.

Run: pytest verify/test_cache_fallback.py -s
"""

import json
import os
import time
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness as h

DRIVER_SRC = h.HERE / "swift" / "driver.swift"
SANDBOX_PROFILE = "(version 1)\n(allow default)\n(deny network-bind)\n"
CACHE_SCRIPT = Path.home() / ".cache" / "asr_models" / "local_asr_service.py"


@pytest.fixture(scope="session")
def driver():
    """Compile the driver with the shipped LocalASRService.swift and AIProviders.swift."""
    out = Path("/tmp/cicada-verify/swift/LocalASRDriver")
    if out.exists() and os.environ.get("VERIFY_SKIP_BUILD") == "1":
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([
        "swiftc", "-O", "-o", str(out), str(DRIVER_SRC),
        str(h.REFACTOR / "Sources/Cicada/LocalASRService.swift"),
        str(h.REFACTOR / "Sources/Cicada/AIProviders.swift"),
    ], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, f"driver did not compile:\n{r.stderr[-4000:]}"
    return out


def run_driver(driver, script_dir: Path, port: int) -> dict:
    """Run the driver with `script_dir` beside it, sandboxed so nothing can bind a port."""
    work = Path(tempfile.mkdtemp(prefix="cache-fallback-"))
    try:
        shutil.copy2(driver, work / driver.name)
        for item in script_dir.iterdir():
            target = work / item.name
            if item.is_dir():
                shutil.copytree(item, target)
            else:
                shutil.copy2(item, target)
        profile = work / "sb.sb"
        profile.write_text(SANDBOX_PROFILE, encoding="utf-8")
        # Output goes to files, not pipes: a launched daemon inherits the driver's stdout, and a
        # pipe would keep the parent waiting for EOF until that daemon exits.
        out, err = work / "driver.out", work / "driver.err"
        with open(out, "wb") as o, open(err, "wb") as e:
            r = subprocess.run(["sandbox-exec", "-f", str(profile), str(work / driver.name),
                                f"http://127.0.0.1:{port}"],
                               stdout=o, stderr=e, timeout=120, cwd=str(work))
        text = out.read_text(errors="replace")
        assert r.returncode == 0, f"driver failed:\n{text}\n{err.read_text(errors='replace')}"
        result = json.loads(text)
        # The driver tries to kill what it started, but `uv run` re-parents the daemon, so a
        # descendant walk from the driver misses it. Sweep by script path: everything still running
        # the script this run staged is ours, and nothing else can be.
        staged = str(work / "local_asr_service.py")
        leftover = []
        for line in subprocess.run(["ps", "-eo", "pid=,command="], capture_output=True,
                                   text=True).stdout.splitlines():
            parts = line.strip().split(None, 1)
            if len(parts) == 2 and staged in parts[1] and "ps -eo" not in parts[1]:
                leftover.append((int(parts[0]), parts[1]))
        for pid, _ in leftover:
            subprocess.run(["kill", "-TERM", str(pid)], capture_output=True)
        if leftover:
            time.sleep(0.5)
            for pid, _ in leftover:
                subprocess.run(["kill", "-KILL", str(pid)], capture_output=True)
        result["leftover_killed"] = [p for p, _ in leftover]
        return result
    finally:
        shutil.rmtree(work, ignore_errors=True)


def stale_script() -> str:
    """The real pre-split cache script when it is there, else an equivalent one.

    Equivalent means what makes it dangerous: argv ignored, a fixed port bound on run.
    """
    if CACHE_SCRIPT.exists() and "--required-files" not in CACHE_SCRIPT.read_text(errors="replace"):
        return CACHE_SCRIPT.read_text(encoding="utf-8")
    return (
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "if __name__ == '__main__':\n"
        "    import uvicorn\n"
        "    uvicorn.run(app, host='127.0.0.1', port=8000)\n"
    )


def test_a_stale_cache_script_is_refused_and_nothing_is_launched(driver):
    """(d) Exit 1 from --required-files: the app must log it and launch nothing."""
    tmp = Path(tempfile.mkdtemp(prefix="stale-script-"))
    try:
        (tmp / "local_asr_service.py").write_text(stale_script(), encoding="utf-8")
        result = run_driver(driver, tmp, h.free_port())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n(d) stale script: launched={result['launched']} log={result['log']}")
    assert result["launched"] is False, (
        "the app launched a daemon from a script that cannot report its required files:\n"
        + json.dumps(result, indent=2)
    )
    assert any("--required-files" in line for line in result["log"]), (
        "the refusal did not come from the manifest check:\n" + json.dumps(result, indent=2)
    )
    assert any("could not be verified" in line or "not launching" in line for line in result["log"]), (
        "no log line explains the refusal:\n" + json.dumps(result, indent=2)
    )
    assert not result["children"], (
        "the app started a child process for a stale script:\n" + json.dumps(result, indent=2)
    )


@pytest.mark.parametrize("answer", [
    'print("[]")',                       # an empty list
    'print("{\\"dir\\": \\"\\", \\"files\\": []}")',  # a manifest with nothing in it
    'print("not json")',                 # noise
    'import sys; sys.exit(0)',           # silence
])
def test_an_answer_that_proves_nothing_is_refused(driver, answer):
    """Exit 0 with no usable manifest is no proof: refuse rather than launch blind."""
    tmp = Path(tempfile.mkdtemp(prefix="empty-list-"))
    try:
        (tmp / "local_asr_service.py").write_text(answer + "\n", encoding="utf-8")
        result = run_driver(driver, tmp, h.free_port())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n(d) answer {answer!r}: launched={result['launched']} log={result['log']}")
    assert result["launched"] is False, json.dumps(result, indent=2)


def test_the_shipped_script_does_launch(driver):
    """Positive control: the same driver and sandbox launch the bundled script.

    Without this, a driver that never launches anything would pass the two tests above.
    """
    tmp = Path(tempfile.mkdtemp(prefix="shipped-script-"))
    try:
        res = h.REFACTOR / "tools"
        shutil.copy2(res / "local_asr_service.py", tmp / "local_asr_service.py")
        shutil.copytree(res / "asr_service", tmp / "asr_service",
                        ignore=shutil.ignore_patterns("__pycache__"))
        result = run_driver(driver, tmp, h.free_port())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n(d) shipped script: launched={result['launched']} log={result['log']}")
    assert result["launched"] is True, (
        "the shipped script was not launched: the refusal tests above prove nothing\n"
        + json.dumps(result, indent=2)
    )


def test_the_live_daemon_port_was_never_bound():
    """The whole suite ran under (deny network-bind); this records that 8000 stayed free."""
    r = subprocess.run(["lsof", "-nP", "-iTCP:8000", "-sTCP:LISTEN"], capture_output=True, text=True)
    assert not r.stdout.strip(), f"something is listening on 8000 after the suite:\n{r.stdout}"
