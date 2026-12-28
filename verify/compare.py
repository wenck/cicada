"""Compare two measurement manifests, or refuse to.

A comparison is only meaningful when the two runs differ in the code and agree on everything else:
the same audio, the same reference, the same scoring script. This refuses the case that produced
three bad rounds of reporting: the same daemon (or the same transcript) standing in for both sides.

    python3 verify/compare.py <old manifest> <new manifest>
    python3 verify/compare.py --latest            # newest manifest for each side

Exit 0 and print the delta table only when every check passes. Exit 2 with the reasons otherwise.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import provenance as p


class Refused(Exception):
    pass


def check(old, new):
    """Every reason this pair cannot be compared, as a list of human sentences."""
    bad = []

    if old.get("side") != "old":
        bad.append(f"first manifest is side {old.get('side')!r}, not 'old'")
    if new.get("side") != "new":
        bad.append(f"second manifest is side {new.get('side')!r}, not 'new'")

    # The commit is a label; the daemon hash below is the proof. When the refactor is uncommitted
    # both sides read the same base commit, so equality here is only a warning, not a refusal.
    same_commit = old.get("commit") and old.get("commit") == new.get("commit")
    for m, name in ((old, "old"), (new, "new")):
        if m.get("dirty"):
            # A dirty tree is fine, but the manifest must say so and the daemon hash is what counts.
            pass

    # The code itself must differ, not just the commit label: a hand-edited commit field would
    # otherwise pass.
    if old.get("daemon_sha256") == new.get("daemon_sha256"):
        bad.append("both manifests ran the same daemon files (daemon_sha256 is equal): "
                   "the 'old' side is the refactored code")
    if old.get("entry_sha256") == new.get("entry_sha256") and old.get("side") == "old":
        bad.append("both manifests ran the same entry file (entry_sha256 is equal)")

    for field in ("audio", "reference", "scoring"):
        a, b = (old.get(field) or {}).get("sha256"), (new.get(field) or {}).get("sha256")
        if not a or not b:
            bad.append(f"{field}.sha256 missing from a manifest")
        elif a != b:
            bad.append(f"{field} differs between the runs ({a[:12]} vs {b[:12]}): "
                       f"the two numbers measure different {field}")

    for m, name in ((old, "old"), (new, "new")):
        if not (m.get("transcript") or {}).get("sha256"):
            bad.append(f"the {name} manifest has no transcript hash")
        if not m.get("numbers"):
            bad.append(f"the {name} manifest has no numbers")
        if m.get("port") == 8000:
            bad.append(f"the {name} run used port 8000, the live daemon")

    # Same bytes from two different daemons is a result, not a defect: a refactor that preserves
    # output exactly is the best possible outcome. What must never happen is one *file* serving as
    # both sides' evidence. So compare the files, not just their hashes.
    o, n = old.get("transcript") or {}, new.get("transcript") or {}
    if o.get("path") and n.get("path"):
        try:
            if Path(o["path"]).resolve() == Path(n["path"]).resolve():
                bad.append(f"both manifests name the same transcript file ({o['path']}): one output "
                           f"is standing in for both sides")
        except OSError:
            bad.append(f"a transcript path does not resolve: {o['path']} / {n['path']}")
    elif o.get("sha256") == n.get("sha256") and o.get("sha256"):
        bad.append("both manifests give the same transcript hash but name no file, so it cannot be "
                   "checked that they are two runs")
    return bad


def table(old, new):
    """The delta, side by side, for the numbers both manifests share."""
    keys = sorted(set(old.get("numbers", {})) & set(new.get("numbers", {})))
    width = max([len(k) for k in keys] + [10])
    lines = [f"{'metric'.ljust(width)}  {'old':>14}  {'new':>14}  {'delta':>12}",
             f"{'-' * width}  {'-' * 14}  {'-' * 14}  {'-' * 12}"]
    for k in keys:
        a, b = old["numbers"][k], new["numbers"][k]
        try:
            d = b - a
            delta = f"{d:+.4f}"
        except TypeError:
            delta = "n/a"
        lines.append(f"{k.ljust(width)}  {a!r:>14}  {b!r:>14}  {delta:>12}")
    return "\n".join(lines)


def describe(m):
    return (f"{m.get('side')}: commit {str(m.get('commit'))[:7]} "
            f"daemon {str(m.get('daemon_sha256'))[:12]} "
            f"transcript {str((m.get('transcript') or {}).get('sha256'))[:12]} "
            f"port {m.get('port')}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Compare two measurement manifests, or refuse to.")
    ap.add_argument("old", nargs="?")
    ap.add_argument("new", nargs="?")
    ap.add_argument("--latest", action="store_true",
                    help="use the newest manifest for each side")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    a = ap.parse_args(argv)

    if a.latest:
        # A CER comparison wants CER runs: the evidence directory also holds sweeps and contract
        # runs, and picking the newest file of any kind would compare the wrong things.
        old_path, old = p.latest("old", "cer")
        new_path, new = p.latest("new", "cer")
        if not old or not new:
            print("REFUSED: no manifest for one side; run verify/measure.py first", file=sys.stderr)
            return 2
    else:
        if not a.old or not a.new:
            ap.error("two manifests, or --latest")
        old_path, new_path = a.old, a.new
        old, new = p.load(old_path), p.load(new_path)

    bad = check(old, new)
    if bad:
        print("REFUSED: these two runs are not a before/after comparison.", file=sys.stderr)
        for reason in bad:
            print(f"  - {reason}", file=sys.stderr)
        print(f"\n  old: {describe(old)}\n  new: {describe(new)}", file=sys.stderr)
        return 2

    if a.json:
        print(json.dumps({"old": str(old_path), "new": str(new_path),
                          "old_numbers": old["numbers"], "new_numbers": new["numbers"],
                          "delta": {k: new["numbers"][k] - old["numbers"][k]
                                    for k in set(old["numbers"]) & set(new["numbers"])}},
                         indent=1, sort_keys=True))
        return 0

    print(f"old: {describe(old)}\n     {old_path}")
    print(f"new: {describe(new)}\n     {new_path}")
    same = (old.get("transcript") or {}).get("sha256") == (new.get("transcript") or {}).get("sha256")
    if old.get("commit") and old.get("commit") == new.get("commit"):
        print(f"note: both sides share base commit {str(new.get('commit'))[:7]} (the refactor is "
              f"uncommitted); identity is the daemon hash, which differs")
    print(f"\naudio {old['audio']['sha256'][:12]}  reference {old['reference']['sha256'][:12]}  "
          f"scoring {old['scoring']['sha256'][:12]}  (identical on both sides)")
    print("transcripts: " + ("byte-identical (the refactor preserved output exactly)"
                             if same else "different, as expected") + "\n")
    print(table(old, new))
    return 0


if __name__ == "__main__":
    sys.exit(main())
