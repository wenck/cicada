"""Provenance for every number in verify/evidence: a run writes one manifest, nothing else.

A measurement that is not in a manifest does not exist. The manifest carries enough to redo the
run from the file (commit, hashes of the code, audio, reference and scoring script, port, exact
commands), and enough to refuse a comparison that would be meaningless (two sides that ran the
same code).

Layout: verify/evidence/runs/<side>-<utc>.json, and the transcript it names beside it.
"""

import datetime
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVIDENCE = HERE / "evidence"
RUNS = EVIDENCE / "runs"
SIDES = ("old", "new")

# The refactor tree and the pristine pre-refactor checkout, as verify/harness.py defines them.
NEW_TREE = Path(os.environ.get("VERIFY_REFACTOR", "/Users/wendic/cicada-refactor"))
OLD_TREE = Path(os.environ.get("VERIFY_OLD_TREE", "/tmp/cicada-baseline-741236e"))
OLD_COMMIT = "741236efcffb44cb022bdb3a414cfb32dcee841c"


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def git(tree, *args):
    r = subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def tree_identity(side):
    """Where the code came from: commit, and the entry file plus every module it imports.

    `daemon.sha256` is over the entry file and, for the split tree, the package beside it: a
    change to either side moves the hash, so two "different" sides can never share one.
    """
    tree = OLD_TREE if side == "old" else NEW_TREE
    entry = tree / "tools" / "local_asr_service.py"
    if not entry.is_file():
        raise SystemExit(f"no daemon at {entry}; the {side} tree is not checked out")
    files = [entry]
    pkg = tree / "tools" / "asr_service"
    if pkg.is_dir():
        files += sorted(p for p in pkg.rglob("*.py") if "__pycache__" not in p.parts)
    digest = hashlib.sha256()
    for f in files:
        digest.update(f.relative_to(tree).as_posix().encode())
        digest.update(b"\0")
        digest.update(sha256_file(f).encode())
        digest.update(b"\n")
    return {
        "side": side,
        "tree": str(tree),
        "commit": git(tree, "rev-parse", "HEAD"),
        "dirty": bool(git(tree, "status", "--porcelain", "--untracked-files=no")),
        "entry": str(entry.relative_to(tree)),
        "entry_sha256": sha256_file(entry),
        "daemon_sha256": digest.hexdigest(),
        "daemon_files": [str(f.relative_to(tree)) for f in files],
    }


def port_is_free(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def refuse_port_8000(port):
    if int(port) == 8000:
        raise SystemExit("port 8000 is the live daemon; every run must use an ephemeral port")


def utc():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def unique_stamp(side):
    """A run's name, never reused.

    Second resolution was not enough: two agents writing at the same second overwrote each
    other's manifest, which silently destroys evidence. The name now carries microseconds and is
    checked against existing files, so a collision can only ever add a suffix, never replace a run.
    """
    now = datetime.datetime.now(datetime.timezone.utc)
    base = f"{side}-{now.strftime('%Y%m%dT%H%M%S')}{now.microsecond:06d}Z"
    stamp, n = base, 1
    while any(RUNS.glob(f"{stamp}*")):
        n += 1
        stamp = f"{base}-{n}"
    return stamp


def command(argv):
    """A command line that can be pasted to redo the run."""
    return " ".join(argv)


class Run:
    """One measurement. Fill it in, then `write()`; the manifest is the only output that counts."""

    def __init__(self, side, kind, port, audio, reference, scoring):
        assert side in SIDES, side
        refuse_port_8000(port)
        self.side = side
        self.kind = kind
        self.data = {
            "side": side,
            "kind": kind,
            "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "finished_at": None,
            "port": int(port),
            "host": {"machine": platform.machine(), "system": platform.platform(),
                     "python": sys.version.split()[0]},
            "audio": {"path": str(audio), "sha256": sha256_file(audio)},
            "reference": {"path": str(reference), "sha256": sha256_file(reference)},
            "scoring": {"path": str(scoring), "sha256": sha256_file(scoring)},
            "commands": [],
            "transcript": None,
            "numbers": {},
            "model": None,
        }
        self.data.update(tree_identity(side))
        self.dir = RUNS
        self.dir.mkdir(parents=True, exist_ok=True)
        self.stamp = unique_stamp(side)

    def ran(self, argv):
        self.data["commands"].append(command(argv))
        return self

    def model_dir(self, path):
        p = Path(os.path.expanduser(str(path)))
        files = {}
        for name in ("config.json", "model.safetensors", "tokenizer_config.json"):
            f = p / name
            files[name] = {"exists": f.exists(),
                           "sha256": sha256_file(f) if f.exists() else None,
                           "size": f.stat().st_size if f.exists() else None}
        self.data["model"] = {"dir": str(p), "files": files}
        return self

    def transcript_text(self, text, name="transcript.txt"):
        path = self.dir / f"{self.stamp}-{name}"
        path.write_text(text, encoding="utf-8")
        self.data["transcript"] = {"path": str(path), "sha256": sha256_file(path),
                                   "chars": len(text)}
        return self

    def numbers(self, **kw):
        self.data["numbers"].update(kw)
        return self

    def write(self):
        self.data["finished_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        path = self.dir / f"{self.stamp}.json"
        if path.exists():
            raise SystemExit(f"refusing to overwrite an existing manifest: {path}")
        # The manifest cannot contain its own hash; instead the run is reproducible from it.
        path.write_text(json.dumps(self.data, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                        encoding="utf-8")
        print(path)
        return path


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def latest(side, kind=None):
    """The newest manifest for a side, optionally of one kind.

    Only manifests count: sidecar files (`<stamp>-transcript.txt`, `<stamp>-contract.json`) sit in
    the same directory and are not runs.
    """
    import re
    # Both name shapes: the old second-resolution stamp and the current microsecond one.
    pattern = re.compile(rf"^{re.escape(side)}-\d{{8}}T\d{{6}}(?:\d{{6}})?Z(?:-\d+)?\.json$")
    found = []
    for p in sorted(RUNS.iterdir()):
        if not pattern.match(p.name):
            continue
        m = load(p)
        if not isinstance(m, dict) or "side" not in m:
            continue
        if kind is None or m.get("kind") == kind:
            found.append((m.get("finished_at") or "", p, m))
    if not found:
        return None, None
    found.sort()
    return found[-1][1], found[-1][2]
