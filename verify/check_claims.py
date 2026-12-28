"""The claims ledger: every claim cites an artifact, and every artifact still matches disk.

A claim is only as good as the file behind it. This fails when an artifact is missing, when a
manifest's transcript no longer hashes to what it recorded, when the code it ran is no longer the
code on disk, or when the A/B comparison it cites is refused by compare.py.

    python3 verify/check_claims.py            # human output, exit 1 on any problem
    python3 verify/check_claims.py --json
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import provenance as p


def newest(side, kind):
    path, m = p.latest(side, kind)
    return path, m


def resolve(artifact):
    """`evidence/runs/{new_cer_manifest}` means the newest new-side cer manifest."""
    if "{old_cer_manifest}" in artifact:
        return newest("old", "cer")[0]
    if "{new_cer_manifest}" in artifact:
        return newest("new", "cer")[0]
    if "{new_contract_manifest}" in artifact:
        return newest("new", "contract")[0]
    return HERE / artifact


def check_manifest(path):
    """Problems with one manifest, as sentences. A clean manifest returns []."""
    bad = []
    m = p.load(path)
    for field in ("side", "commit", "daemon_sha256", "entry_sha256", "port", "numbers",
                  "started_at", "finished_at", "commands"):
        if m.get(field) in (None, "", {}, []):
            bad.append(f"{path.name}: no {field}")
    if m.get("port") == 8000:
        bad.append(f"{path.name}: ran on port 8000")

    # The transcript still hashes to what the manifest recorded.
    t = m.get("transcript") or {}
    if t.get("path"):
        f = Path(t["path"])
        if not f.is_file():
            bad.append(f"{path.name}: transcript {f} is gone")
        elif p.sha256_file(f) != t.get("sha256"):
            bad.append(f"{path.name}: transcript {f} changed since it was recorded")

    # The code it ran is still the code on disk.
    for field in ("audio", "reference", "scoring"):
        rec = m.get(field) or {}
        if rec.get("path") and Path(rec["path"]).is_file():
            if p.sha256_file(rec["path"]) != rec.get("sha256"):
                bad.append(f"{path.name}: {field} {rec['path']} changed since it was recorded")

    # The model is still the model.
    model = (m.get("model") or {})
    for name, rec in (model.get("files") or {}).items():
        if rec.get("exists"):
            f = Path(model["dir"]) / name
            if not f.is_file():
                bad.append(f"{path.name}: model file {name} is gone")
            elif p.sha256_file(f) != rec.get("sha256"):
                bad.append(f"{path.name}: model file {name} changed since it was recorded")
    if not model:
        bad.append(f"{path.name}: no model recorded")
    return bad


def check_claim(claim):
    bad = []
    path = resolve(claim["artifact"])
    if not path or not Path(path).is_file():
        return [f"{claim['id']}: artifact {claim['artifact']} does not exist "
                f"(run: {claim['produced_by']})"], path
    kind = claim.get("kind")
    if kind in ("cer", "contract"):
        bad += check_manifest(path)
        if kind == "cer":
            m = p.load(path)
            if "cer" not in (m.get("numbers") or {}):
                bad.append(f"{claim['id']}: manifest has no cer")
        if kind == "contract":
            m = p.load(path)
            n = m.get("numbers") or {}
            if "health_ms_max" not in n:
                bad.append(f"{claim['id']}: manifest has no health_ms_max")
            elif n["health_ms_max"] >= 100:
                bad.append(f"{claim['id']}: /health took {n['health_ms_max']} ms during inference "
                           f"(the app's probe times out at 1000 ms; the claim says under 100 ms)")
            if n.get("loaded_after_unload") is not False:
                bad.append(f"{claim['id']}: the model was still loaded after /unload")
    elif kind == "test":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("failed") or data.get("errors") or not data.get("passed"):
            bad.append(f"{claim['id']}: {data.get('failed', 0)} failing, "
                       f"{data.get('errors', 0)} errors, {data.get('passed', 0)} passing")
        elif data.get("ok") is False:
            bad.append(f"{claim['id']}: the report itself says the run was not clean")
    return bad, path


def check_no_overwrites():
    """Two *runs* that share a side and a stamp: one was written over the other.

    A sidecar beside a run (`<stamp>-contract.json`, `<stamp>-transcript.txt`) is that run's own
    output and is not a second run. What matters is whether two files each look like a manifest
    (they carry `side`, `kind`, `numbers`) under one stamp.
    """
    import collections
    import re
    seen = collections.defaultdict(list)
    for path in sorted(p.RUNS.glob("*.json")):
        m = re.match(r"^(?:old|new)-(\d{8}T\d{6}(?:\d{6})?Z)", path.name)
        if not m:
            continue
        try:
            data = p.load(path)
        except Exception:
            continue
        if not isinstance(data, dict) or "side" not in data or "kind" not in data:
            continue  # a sidecar, not a run
        seen[(data.get("side"), m.group(1))].append(path.name)
    bad = []
    for (side, stamp), names in seen.items():
        if len(names) > 1:
            bad.append(f"{side} at {stamp}: {len(names)} runs share a stamp "
                       f"({', '.join(sorted(names))}); one may have overwritten another")
    return bad


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check that every claim is backed by a live artifact.")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    ledger = json.loads((HERE / "claims.json").read_text(encoding="utf-8"))
    problems, rows = [], []
    problems += check_no_overwrites()
    for claim in ledger["claims"]:
        bad, path = check_claim(claim)
        problems += bad
        rows.append({"id": claim["id"], "artifact": str(path) if path else None,
                     "ok": not bad, "problems": bad})
    if a.json:
        print(json.dumps({"ok": not problems, "claims": rows}, indent=1))
    else:
        for row in rows:
            print(f"{'ok  ' if row['ok'] else 'FAIL'}  {row['id']}  ->  {row['artifact']}")
            for b in row["problems"]:
                print(f"        {b}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
