"""No daemon may outlive the step that started it.

A leaked child is invisible until it answers for something else: a stray on the fixed port 8000 can
serve a later measurement and make it look like the live daemon's, and a stray on an ephemeral port
means a suite's cleanup did not run. gate.sh snapshots before its first step and checks after every
step, naming the step so the culprit is identified rather than guessed.

    python3 verify/leaks.py baseline <file>
    python3 verify/leaks.py check <file> --step "2/6 bundle from a fresh archive"

A process already running when the gate starts is the baseline, not a leak: the user's own Cicada
app may legitimately hold 8000 before and throughout. Only what appears during the gate counts.
"""

import argparse
import datetime
import json
import os
import subprocess
import sys

FIXED_PORT = 8000
# A real daemon is one of exactly two shapes:
#   /opt/homebrew/bin/uv run ... <script>/local_asr_service.py
#   .../bin/python ... <script>/local_asr_service.py
# Matching the bare substring caught unrelated shells whose command line merely *mentioned* the
# script (a monitoring loop grepping for it), which is a false leak and worse than no check.
import re as _re

DAEMON_PATTERNS = (
    # `uv run ... local_asr_service.py`
    _re.compile(r"^\S*uv\s+run\b.*(?:^|\s)\S*local_asr_service\.py(?:\s|$)"),
    # Any Python interpreter exec'ing the script: .../bin/python, Python.app/Contents/MacOS/Python,
    # python3.15, or a bare name. The interpreter is the token before the script.
    _re.compile(r"^(?:\S*/)?(?:python[\d.]*|Python)\s+\S*local_asr_service\.py(?:\s|$)"),
    _re.compile(r"^\S*/MacOS/Python\s+\S*local_asr_service\.py(?:\s|$)"),
)
# This checker's own command line, and the shell that invoked it, must not match.
SELF_MARK = "leaks.py"


def is_daemon(cmd):
    return any(p.search(cmd) for p in DAEMON_PATTERNS)


def ps_table():
    r = subprocess.run(["ps", "-eo", "pid=,ppid=,command="], capture_output=True, text=True)
    rows = []
    for line in r.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3:
            continue
        pid, ppid, cmd = parts
        if not pid.isdigit():
            continue
        rows.append((int(pid), int(ppid) if ppid.isdigit() else 0, cmd))
    return rows


def ancestors(pid):
    """This process and every ancestor: a check must never report the shell running it."""
    table = {p: pp for p, pp, _ in ps_table()}
    out, cur = set(), pid
    while cur and cur not in out:
        out.add(cur)
        cur = table.get(cur, 0)
    return out


def daemons():
    """Live ASR daemon processes as {pid: command}, excluding this checker and its parents."""
    skip = ancestors(os.getpid())
    found = {}
    for pid, _, cmd in ps_table():
        if pid in skip:
            continue
        if SELF_MARK in cmd:
            continue
        if is_daemon(cmd):
            found[pid] = cmd.strip()
    return found


def listeners(port):
    """Processes listening on `port` as {pid: command}."""
    r = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-F", "pc"],
                       capture_output=True, text=True)
    out, pid = {}, None
    for line in r.stdout.splitlines():
        if line.startswith("p"):
            pid = int(line[1:])
        elif line.startswith("c") and pid is not None:
            out[pid] = line[1:]
    return out


def snapshot():
    return {
        "at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "daemons": daemons(),
        "fixed_port": listeners(FIXED_PORT),
    }


def cmd_baseline(path):
    snap = snapshot()
    with open(path, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=1, sort_keys=True)
    if snap["fixed_port"]:
        owners = ", ".join(f"pid {p} ({c})" for p, c in snap["fixed_port"].items())
        print(f"note: port {FIXED_PORT} already has a listener before the gate: {owners}")
    if snap["daemons"]:
        print(f"note: {len(snap['daemons'])} daemon process(es) already running before the gate")
    return 0


def cmd_check(path, step):
    try:
        base = json.load(open(path, encoding="utf-8"))
    except FileNotFoundError:
        print(f"leaks: no baseline at {path}; run `leaks.py baseline` first", file=sys.stderr)
        return 2
    now = snapshot()
    base_daemons = {int(k): v for k, v in base.get("daemons", {}).items()}
    base_port = {int(k): v for k, v in base.get("fixed_port", {}).items()}

    new_daemons = {p: c for p, c in now["daemons"].items() if p not in base_daemons}
    new_port = {p: c for p, c in now["fixed_port"].items() if p not in base_port}

    if not new_daemons and not new_port:
        return 0

    print(f"LEAK after {step!r}: a process started by this step is still running.", file=sys.stderr)
    for pid, cmd in sorted(new_daemons.items()):
        print(f"  daemon  pid {pid}: {cmd}", file=sys.stderr)
    for pid, cmd in sorted(new_port.items()):
        print(f"  port {FIXED_PORT}  pid {pid}: {cmd}", file=sys.stderr)
        print(f"          a listener on {FIXED_PORT} can answer for the live daemon; "
              f"later measurements would be attributed to the wrong process", file=sys.stderr)
    print(f"  The step that was running: {step}", file=sys.stderr)
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Session-scoped leak check for the verify gate.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("baseline")
    b.add_argument("path")
    c = sub.add_parser("check")
    c.add_argument("path")
    c.add_argument("--step", default="unknown step")
    a = ap.parse_args(argv)
    if a.cmd == "baseline":
        return cmd_baseline(a.path)
    return cmd_check(a.path, a.step)


if __name__ == "__main__":
    sys.exit(main())
