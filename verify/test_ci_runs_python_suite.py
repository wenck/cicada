"""CI must run the daemon's Python suite; a green run may not skip it.

The split added the daemon's unit tests (tools/test_*.py), which need numpy/fastapi, which bare
python3 lacks. `scripts/test.sh` therefore runs them through uv. If uv is absent it used to print a
skip and exit 0, so CI would go green with the daemon untested. These tests pin the contract:

  * static: no branch of scripts/test.sh may report success without running the Python suite, and
    both workflows that call it install uv first;
  * behavioural: run scripts/test.sh with a uv that fails, and it must fail. A skip path exits 0.

Run: pytest verify/test_ci_runs_python_suite.py -q
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness as h

REPO = h.repo()
TEST_SH = REPO / "scripts" / "test.sh"
WORKFLOWS = [REPO / ".github" / "workflows" / "build.yml",
             REPO / ".github" / "workflows" / "release.yml"]


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def shell_commands(script: str):
    """Every simple command line in a bash script, with comments and blanks removed."""
    lines = []
    for raw in script.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    return lines


def test_test_sh_has_no_success_path_that_skips_the_python_suite():
    """No branch of test.sh may report success without the Python suite having run.

    Judged by structure, not wording: a guard on uv that exits 0, or a suite line that is not
    reached unconditionally, is the bug. A guard that exits non-zero is correct and its message may
    say anything.
    """
    text = read(TEST_SH)
    # Either discovery or an explicit module list is fine; both are a real run of the suite.
    suite = re.search(r"^\s*(?:uv run|python3? -m unittest)\b.*$", text, re.M)
    assert suite, "test.sh does not run the Python suite at all"
    named = re.findall(r"tools\.test_\w+", text)
    assert named, ("test.sh names no daemon test modules and does not discover them: "
                   "the Python suite would not run")

    # The real-process suite may be skipped only for a stated, checkable reason. Find the `if`
    # whose body actually runs it, then require its condition to be the model check.
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if "tools.test_process" not in line:
            continue
        # Walk back to the nearest `if` that opens the block containing this line.
        guard = None
        for j in range(i, -1, -1):
            if lines[j].lstrip().startswith("if "):
                guard = lines[j]
                break
        assert guard is not None, "test_process runs with no guard"
        assert "asr_models" in guard, (
            f"the real-process suite is skipped behind a guard that is not the model check: {guard}")
        # A uv guard is fine only if every exit in it is non-zero.
    for guard in re.finditer(r"if\s+!?\s*command -v uv.*?\nfi\b", text, re.S):
        body = guard.group(0)
        exits = re.findall(r"\bexit\s+(\d+)", body)
        zero = [e for e in exits if e.strip() == "0"]
        assert not zero, f"the uv guard exits 0, skipping the suite:\n{body}"
        # A guard with no exit at all falls through: acceptable only if it then runs the suite,
        # which the check below covers by requiring the suite line outside any else.
    # An else branch that runs the suite's alternative and exits 0 is the skip path.
    for m in re.finditer(r"else\s*\n(.*?)\nfi\b", text, re.S):
        body = m.group(1)
        assert "unittest discover -s tools" not in body or "exit 0" not in body, (
            "test.sh's else branch skips the Python suite and succeeds"
        )


def test_both_workflows_install_uv_before_test_sh():
    """build.yml and release.yml (mac job) call scripts/test.sh: each must set uv up first."""
    for wf in WORKFLOWS:
        text = read(wf)
        if "scripts/test.sh" not in text:
            continue
        # Only the macOS jobs call it; find the setup-uv step and the test step in order.
        setup = [m.start() for m in re.finditer(r"astral-sh/setup-uv", text)]
        assert setup, f"{wf.name} runs scripts/test.sh without astral-sh/setup-uv"
        # The mac job's test step comes after a setup-uv step in the file.
        first_test = text.index("scripts/test.sh")
        assert any(pos < first_test for pos in setup), (
            f"{wf.name} runs scripts/test.sh before installing uv"
        )


def test_test_sh_fails_when_uv_is_broken():
    """Behavioural: a uv that cannot work must make test.sh fail, not skip to green.

    Runs in a copy of the repo's scripts with a fake uv on PATH that exits 1, and a fake swift that
    would succeed: if the Python suite were skipped, test.sh would reach swift and exit 0.
    """
    sandbox = Path(tempfile.mkdtemp(prefix="ci-contract-"))
    try:
        scripts = sandbox / "scripts"
        scripts.mkdir()
        shutil.copy2(TEST_SH, scripts / "test.sh")
        # The agent-doc check is not what this test is about; make it a no-op that succeeds.
        (scripts / "check-agents.py").write_text("pass\n", encoding="utf-8")
        (sandbox / "tools").mkdir()
        (sandbox / "tools" / "test_x.py").write_text("import unittest\n", encoding="utf-8")

        bin_dir = sandbox / "bin"
        bin_dir.mkdir()
        # A uv that is present (so any `command -v uv` guard passes) but cannot run.
        (bin_dir / "uv").write_text("#!/bin/sh\necho 'uv: broken' >&2\nexit 1\n", encoding="utf-8")
        (bin_dir / "uv").chmod(0o755)
        # A swift that would make the rest of test.sh succeed.
        (bin_dir / "swift").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (bin_dir / "swift").chmod(0o755)
        (bin_dir / "xcrun").write_text("#!/bin/sh\necho /usr/bin/swiftc\n", encoding="utf-8")
        (bin_dir / "xcrun").chmod(0o755)

        env = {k: v for k, v in os.environ.items() if k != "DEVELOPER_DIR"}
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        r = subprocess.run(["/bin/bash", str(scripts / "test.sh")],
                           cwd=str(sandbox), env=env, capture_output=True, text=True, timeout=120)
        print(f"\n(b) test.sh with a broken uv: exit={r.returncode}\n"
              f"    stdout tail: {r.stdout.strip().splitlines()[-3:]}\n"
              f"    stderr tail: {r.stderr.strip().splitlines()[-3:]}")
        assert r.returncode != 0, (
            "scripts/test.sh exited 0 with uv unable to run the Python suite: CI would report "
            f"green with the daemon untested.\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}"
        )
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def test_test_sh_fails_when_a_daemon_test_fails():
    """A failing tools/test_*.py must fail test.sh, not be swallowed by the wrapper."""
    sandbox = Path(tempfile.mkdtemp(prefix="ci-contract-fail-"))
    try:
        scripts = sandbox / "scripts"
        scripts.mkdir()
        shutil.copy2(TEST_SH, scripts / "test.sh")
        (scripts / "check-agents.py").write_text("pass\n", encoding="utf-8")
        (sandbox / "tools").mkdir()
        (sandbox / "tools" / "test_x.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n"
            "    def test_fails(self):\n        self.fail('deliberate')\n", encoding="utf-8")

        bin_dir = sandbox / "bin"
        bin_dir.mkdir()
        # A uv that runs the command it is given (the real one's contract for this purpose).
        (bin_dir / "uv").write_text(
            '#!/bin/sh\nwhile [ "$1" = "run" ] || [ "${1#--}" != "$1" ]; do shift; done\n'
            'exec "$@"\n', encoding="utf-8")
        (bin_dir / "uv").chmod(0o755)
        (bin_dir / "swift").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (bin_dir / "swift").chmod(0o755)
        (bin_dir / "xcrun").write_text("#!/bin/sh\necho /usr/bin/swiftc\n", encoding="utf-8")
        (bin_dir / "xcrun").chmod(0o755)

        env = {k: v for k, v in os.environ.items() if k != "DEVELOPER_DIR"}
        env["PATH"] = str(bin_dir) + os.pathsep + env.get("PATH", "")
        # The interpreter the wrapper would use: this venv has fastapi/numpy, unlike bare python3.
        env["PATH"] = str(bin_dir) + os.pathsep + str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
        r = subprocess.run(["/bin/bash", str(scripts / "test.sh")],
                           cwd=str(sandbox), env=env, capture_output=True, text=True, timeout=120)
        print(f"\n(b) test.sh with a failing daemon test: exit={r.returncode}")
        assert r.returncode != 0, (
            "scripts/test.sh exited 0 while tools/test_x.py failed:\n"
            f"stdout:\n{r.stdout}\nstderr:\n{r.stderr}"
        )
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)
