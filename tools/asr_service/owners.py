"""Owner PIDs: the Cicada apps that want this service up.

The watchdog exits the process when every owner is gone, however it went away: a quit, SIGTERM,
kill -9 or a crash all end the owner PID. Started without an owner (run by hand) it never exits on
its own, and the process stays up between meetings so the next first request only pays a reload.
"""

import os
import sys
import threading

_owners = set()
_had_owner = False
_lock = threading.Lock()


def add(pid):
    global _had_owner
    with _lock:
        _owners.add(pid)
        _had_owner = True


def discard(pid):
    with _lock:
        _owners.discard(pid)


def current():
    # A snapshot: /health and /owner answer from it without holding the lock across a response.
    with _lock:
        return sorted(_owners)


def _alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _watch():
    while True:
        threading.Event().wait(2)
        with _lock:
            dead = [p for p in _owners if not _alive(p)]
            for p in dead:
                _owners.discard(p)
                print(f"owner {p} is gone", file=sys.stderr)
            empty_after_owner = _had_owner and not _owners
        if empty_after_owner:
            print("last owner gone, exiting", file=sys.stderr)
            os._exit(0)


def start(initial_pid=None):
    """Registers `initial_pid` (CICADA_OWNER_PID) and starts the watchdog thread."""
    if initial_pid:
        add(int(initial_pid))
    threading.Thread(target=_watch, daemon=True).start()
