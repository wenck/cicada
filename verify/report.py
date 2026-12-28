"""Turn a pytest log into a claim report, and refuse to write an inconsistent one.

A report that says "1 passed" beside a tail reading "1 passed, 3 errors" is worse than no report:
it was produced by reading only the `passed` count out of a mixed summary line, and it certified a
run that had errors. This writer parses every count, derives `ok` from all of them, and refuses to
write when the numbers and the summary line disagree.
"""

import datetime
import json
import re
import sys

COUNT = re.compile(r"(\d+) (passed|failed|error|errors|skipped)")


def summarise(text):
    """All counts pytest reported, from every summary line (there can be more than one)."""
    counts = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    for n, word in COUNT.findall(text):
        key = "errors" if word.startswith("error") else word
        counts[key] = max(counts[key], int(n))
    # A summary line is the last line that names an outcome.
    summary = next((line.strip() for line in reversed(text.splitlines())
                    if COUNT.search(line) and " in " in line), "")
    return counts, summary


def build(log, suite, produced_by):
    text = open(log, encoding="utf-8", errors="replace").read()
    counts, summary = summarise(text)
    # The summary line and the parsed counts must agree: a mismatch means the log was truncated or
    # the parser missed a form, and either way the report would be misleading.
    for n, word in COUNT.findall(summary):
        key = "errors" if word.startswith("error") else word
        if counts[key] != int(n):
            raise SystemExit(f"refusing to write {log}: summary says {n} {word}, parsed "
                             f"{counts[key]}")
    ok = counts["passed"] > 0 and not counts["failed"] and not counts["errors"]
    return {
        "suite": suite,
        "produced_by": produced_by,
        "log": log,
        "passed": counts["passed"],
        "failed": counts["failed"],
        "errors": counts["errors"],
        "skipped": counts["skipped"],
        "ok": ok,
        "summary": summary,
        "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }


def main(argv):
    log, out, suite = argv[1], argv[2], argv[3]
    report = build(log, suite, "verify/report.py")
    json.dump(report, open(out, "w"), indent=1)
    print(json.dumps(report, indent=1))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
