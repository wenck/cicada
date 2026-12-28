"""The daemon as the .app ships it: built from a fresh copy, run out of Contents/Resources.

(c) Bundling. A build from a fresh archive must produce an .app whose Contents/Resources holds the
    entry point and every module it imports, and that copy must serve the contract when it runs on
    its own: started with cwd elsewhere and PYTHONPATH empty, so nothing can fall back to the source
    tree. This is the failure the split could introduce: `local_asr_service.py` alone in Resources
    would exit on `import asr_service` while the source tree still works.

(d) The cache fallback. `scriptPath` prefers the bundle and falls back to
    ~/.cache/asr_models/local_asr_service.py, which on a machine that upgraded is a stale copy from
    before the split (the one here, from Nov 20, has no --required-files). A script that cannot
    answer the manifest must not be reported complete.

Run: pytest verify/test_bundle.py -s        (needs swift; the build runs once per session)
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness as h

APP = Path("/tmp/cicada-verify/Cicada.app")


def fresh_archive(dest: Path) -> Path:
    """A copy of the refactor tree with no .git, no build output and no verify/: a fresh clone."""
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    subprocess.run([
        "rsync", "-a",
        # A fresh clone has none of these. .build carries a compiled PCH whose module cache path
        # is absolute, so copying it breaks `swift build` in the copy ("PCH was compiled with
        # module cache path ... but the path is currently ...").
        "--exclude", ".git", "--exclude", ".build", "--exclude", ".swiftpm",
        "--exclude", "build", "--exclude", "verify",
        "--exclude", ".venv", "--exclude", "__pycache__", "--exclude", "*.pyc",
        str(h.REFACTOR) + "/", str(dest) + "/",
    ], check=True)
    return dest


@pytest.fixture(scope="session")
def built_app():
    """Build the .app once from a fresh archive and return its path."""
    if os.environ.get("VERIFY_SKIP_BUILD") == "1":
        if not APP.exists():
            pytest.skip("VERIFY_SKIP_BUILD=1 and no app at " + str(APP))
        return APP
    src = fresh_archive(Path("/tmp/cicada-verify/bundle-src"))
    log = Path("/tmp/cicada-verify/build.log")
    with open(log, "wb") as f:
        r = subprocess.run(["./scripts/build.sh"], cwd=src, stdout=f, stderr=subprocess.STDOUT)
    assert r.returncode == 0, f"build failed, see {log}:\n{log.read_text(errors='replace')[-3000:]}"
    app = src / "build" / "Cicada.app"
    assert app.is_dir(), app
    if APP.exists():
        shutil.rmtree(APP)
    shutil.copytree(app, APP, symlinks=True)
    return APP


def resources(app: Path) -> Path:
    return app / "Contents" / "Resources"


def test_the_bundle_holds_the_entry_point_and_every_module(built_app):
    """(c) The app ships the daemon's modules beside the entry point, and only source files."""
    res = resources(built_app)
    entry = res / "local_asr_service.py"
    assert entry.is_file(), f"no bundled daemon script in {res}"
    text = entry.read_text(encoding="utf-8")
    assert "asr_service" in text, "the bundled script is not the split entry point"

    pkg = res / "asr_service"
    assert pkg.is_dir(), f"no asr_service package beside the script in {res}"
    shipped = {p.name for p in pkg.iterdir()}
    # What the entry point imports, directly or through the package, must all be there.
    for name in ("__init__.py", "app.py", "model_manager.py", "vocabulary.py",
                 "model_files.py", "language.py", "owners.py"):
        assert name in shipped, f"{name} missing from the bundle: {sorted(shipped)}"
    assert "__pycache__" not in shipped, "bytecode leaked into the bundle"
    # No source tree can be reached from the bundle.
    assert not (res / "tools").exists()


def test_the_app_tells_python_not_to_write_bytecode_into_the_bundle():
    """The app's launch() must set PYTHONDONTWRITEBYTECODE, or running it breaks its signature.

    Checked on the source, not on my test's environment: the test below launches the daemon
    itself, so without this assertion it would pass even if the app forgot the flag.
    """
    swift = (h.REFACTOR / "Sources/Cicada/LocalASRService.swift").read_text(encoding="utf-8")
    launch = swift[swift.index("private func launch(port: Int)"):]
    launch = launch[: launch.index("\n    }\n")]
    assert "PYTHONDONTWRITEBYTECODE" in launch, (
        "LocalASRService.launch() does not set PYTHONDONTWRITEBYTECODE: running the daemon writes "
        "__pycache__ into Contents/Resources and invalidates the .app's code signature")


def test_the_bundled_daemon_serves_from_resources_alone(built_app, tmp_path):
    """(c) Run the bundled copy with cwd elsewhere and no PYTHONPATH: it must answer the contract.

    The source tree is not on the path, so an import that only works there fails here.
    """
    res = resources(built_app)
    home = h.make_home(tmp_path)
    port = h.free_port()
    out, err = tmp_path / "out", tmp_path / "err"
    env = {
        k: v for k, v in os.environ.items() if k not in ("PYTHONPATH",) and not k.startswith(("STUB_", "CICADA_"))
    }
    # `uv run` installs the script's real dependencies, and an installed package can shadow a
    # PYTHONPATH entry. A sitecustomize in a shim directory is imported before anything else, so the
    # stub engine is what the daemon gets, deterministically. The bundle and its imports are still
    # the shipped ones: only mlx_qwen3_asr and mlx are replaced.
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "sitecustomize.py").write_text(
        f"import sys\nsys.path.insert(0, {str(h.STUBS)!r})\n", encoding="utf-8")
    env.update({
        "HOME": str(home),
        "PYTHONPATH": os.pathsep.join([str(shim)]),
        "PYTHONUNBUFFERED": "1",
        "CICADA_ASR_PORT": str(port),
        "CICADA_ASR_IDLE": "3600",
        # Exactly what LocalASRService.launch() sets, so this runs as the app runs it.
        "PYTHONDONTWRITEBYTECODE": "1",
    })
    with open(out, "wb") as o, open(err, "wb") as e:
        # The app's own invocation: `uv run <script>`, so uv resolves the script's PEP-723
        # dependencies. A bare interpreter has no uvicorn and is not how the app starts it.
        # --no-project: do not let uv adopt a pyproject.toml from the working directory; the
        # script's own PEP-723 block is the whole environment.
        proc = subprocess.Popen(["/opt/homebrew/bin/uv", "run", "--no-project",
                                 str(res / "local_asr_service.py")],
                                cwd=str(tmp_path), env=env, stdout=o, stderr=e)
    daemon = h.Daemon(f"http://127.0.0.1:{port}", port, proc, home, out, err, env)
    try:
        assert h._wait_ready(daemon, 20), (
            "the bundled daemon did not start; it cannot import its modules from Resources:\n"
            + daemon.text()
        )
        body = h.health(daemon.base_url)
        assert body["service"] == "cicada-local-asr" and body["status"] == "ok"
        assert body["required_files"] == h.model_files()

        r = h.transcribe(daemon.base_url, h.wav_bytes(0.3), prompt="Aave\nPendle")
        assert r.status_code == 200, (r.status_code, r.text)
        assert r.json()["text"] == "stub transcript"
    finally:
        daemon.stop()
    log = daemon.text()
    assert "Traceback" not in log, log
    assert "ModuleNotFoundError" not in log, log

    # A running app must not modify its own bundle. Python writes __pycache__ beside the modules
    # unless told not to, and a sealed resource added after signing makes the signature invalid.
    pyc = list(res.rglob("__pycache__")) + list(res.rglob("*.pyc"))
    if pyc:
        # A real defect, not a test artifact: Python writes bytecode beside the modules unless
        # PYTHONDONTWRITEBYTECODE is set, and an added sealed resource breaks the signature.
        # LocalASRService.launch() sets CICADA_ASR_PORT and CICADA_OWNER_PID but not that flag.
        pytest.fail(
            "running the bundled daemon wrote bytecode into the .app, which invalidates its code "
            f"signature: {[str(x.relative_to(res)) for x in pyc]}\n"
            "Fix: set PYTHONDONTWRITEBYTECODE=1 in LocalASRService.launch()'s environment.")
    verified = subprocess.run(["codesign", "--verify", "--deep", str(built_app)],
                              capture_output=True, text=True)
    assert verified.returncode == 0, (
        f"the .app's signature no longer verifies after running the daemon:\n{verified.stderr}")


def test_a_stale_fallback_script_is_not_treated_as_complete(built_app):
    """(d) The ~/.cache fallback predates the split; it must fail closed, not launch a stale daemon.

    The app asks its chosen script for `--required-files` and treats a `{dir, files}` answer as
    proof of a complete model. The stale script ignores argv, prints nothing and exits 0, so it
    answers nothing: the model must not be reported complete. (The app's own end-to-end decision is
    covered in verify/test_cache_fallback.py.)
    """
    stale = Path(tempfile.mkdtemp(prefix="stale-asr-")) / "local_asr_service.py"
    # The real stale copy when present, else an equivalent pre-split script.
    real = Path.home() / ".cache" / "asr_models" / "local_asr_service.py"
    if real.exists() and "--required-files" not in real.read_text(errors="replace"):
        shutil.copy2(real, stale)
        origin = str(real)
    else:
        stale.write_text(
            "import sys\n"
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "print('Starting Local ASR Server on http://127.0.0.1:8000 ...')\n",
            encoding="utf-8",
        )
        origin = "an equivalent pre-split script"

    # Exactly what LocalASRService.requiredModelFiles() does: run the script with the flag.
    r = subprocess.run([sys.executable, str(stale), "--required-files"],
                       capture_output=True, text=True, timeout=20)
    answered = []
    try:
        answered = json.loads(r.stdout) if r.stdout.strip() else []
    except json.JSONDecodeError:
        answered = []
    print(f"\n(d) {origin}: exit={r.returncode} stdout={r.stdout.strip()!r} "
          f"stderr={r.stderr.strip().splitlines()[-1:]!r}")

    assert not (isinstance(answered, list) and answered), (
        f"a stale script answered {answered!r}: the app would call the model complete and launch it"
    )
    assert r.returncode != 0, "a stale script exited 0, which reads as a successful check"

    # And the script the bundle ships does answer, so the check is not vacuous.
    good = subprocess.run([sys.executable, str(resources(built_app) / "local_asr_service.py"),
                           "--required-files"], capture_output=True, text=True, timeout=30,
                          env={**os.environ, "PYTHONPATH": ""})
    assert good.returncode == 0, good.stderr
    manifest = json.loads(good.stdout)
    assert manifest["files"] == h.model_files(), manifest
    assert manifest["dir"].endswith("qwen3-asr-0.6b-4bit"), manifest
