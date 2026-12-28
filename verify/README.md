# verify/ — evidence for the local ASR daemon refactor

Everything in this directory exists to make one sentence checkable: *the refactor changed the code
and the numbers below came from that code*. No number lives in prose. A number lives in a
provenance record, and the record names the code, the inputs and the command that produced it.

## The one rule

**Never compare two runs that share a daemon or entry-point hash.** If both sides ran the same code,
the "before/after" is one measurement printed twice. `compare.py` enforces this mechanically; it is
not a convention you have to remember.

Three rounds of this review went wrong because a transcript from the new daemon stood in for the
old side. The gate now refuses that instead of trusting the reporter.

## The gate

```bash
verify/gate.sh            # everything
verify/gate.sh --fast     # unit + contract suites + claims, no A/B and no build
verify/gate.sh --no-build # reuse the last bundle report
```

It runs, in order:

1. `tools/test_*.py` — the daemon's own unit tests.
2. `verify/` contract suites: vocabulary delivery, bundle from a fresh archive, CI contract,
   cache fallback, daemon lifecycle (real child processes).
3. `swift test`, through `scripts/test.sh` so the CLT framework flags are right.
4. `scripts/test.sh` — exactly what CI runs.
5. The A/B: `measure.py` for old, then new (one model at a time), then `compare.py --latest`.
6. The claims ledger (`check_claims.py`).

Exit is nonzero on any failure, any missing artifact, or any refused comparison. Logs and reports
land in `verify/evidence/`.

## How a number is produced

Only `measure.py` writes numbers.

```bash
python3 verify/measure.py cer      --side old|new   # accuracy on one slice of a recorded meeting
python3 verify/measure.py contract --side new       # /health latency in flight, RSS across /unload
```

Each run starts that side's daemon itself, on a free ephemeral port, with the real model, and writes
`verify/evidence/runs/<side>-<utc>.json` containing:

- `side`, `kind`, `commit`, `dirty`, `tree`
- `entry_sha256` and `daemon_sha256` (the entry file plus every module it imports)
- `model`: directory and a hash of each required file
- `audio`, `reference`, `scoring`, `prompt`: path and sha256 of every input
- `port`, `started_at`, `finished_at`, `commands` (pasteable)
- `transcript`: path and sha256 of what the daemon actually said
- `numbers`: `cer`, `edit_distance`, `reference_units`, `reference_chars`, `heard_chars`,
  `vocabulary_offered/used`; for `contract`: `health_ms_max/median`, `unload_ms`,
  `rss_before/after_unload_kb`, `phys_footprint_before/after_unload_kb`, `daemon_pid`,
  `wrapper_pid`, `loaded_after_unload`, `orphan_after_exit`

Two traps this records around:

- **The wrapper is not the daemon.** `Popen` returns `uv run`, which holds no model and sits at
  ~9 MB. `daemon_pid` is resolved with `lsof` on the port; RSS of the wrapper reported "a 675 MB
  model loaded in a 9 MB process".
- **A tone is not speech.** The contract clip is the first 30 s of the canonical slice, not a
  synthetic waveform; the record says `clip_is_speech`.

## How a comparison is judged

```bash
python3 verify/compare.py <old manifest> <new manifest>
python3 verify/compare.py --latest
```

It prints a delta table **only** when all of these hold, and exits 2 otherwise with the reasons:

| must differ | must be identical |
|---|---|
| `side` (`old` vs `new`) | `audio.sha256` |
| `daemon_sha256` | `reference.sha256` |
| `entry_sha256` | `scoring.sha256` |
| transcript **file** (not just bytes) | prompt bytes, when a prompt is used |

A shared commit is a *note*, not a refusal: while the refactor is uncommitted both sides read
`741236e`, and identity is the daemon hash.

Byte-identical transcripts from two different daemons are **accepted and labelled**: an
output-preserving refactor is the best possible result. What is refused is one transcript *file*
serving as both sides' evidence.

## The claims ledger

`claims.json` lists every completion claim with the artifact that backs it and the command that
produced it. `check_claims.py` fails when an artifact is missing, when a recorded transcript no
longer hashes to its file, when the code or model changed since the run, or when a `contract` claim
shows `/health` at 100 ms or more, or a model still loaded after `/unload`.

## Current accepted numbers

180–360 s of session `20261119-141142`, 16 kHz mono, 300-term prompt on both sides:

| side | daemon sha256 | transcript md5 | edit distance | ref units | CER |
|---|---|---|---|---|---|
| old (741236e) | `cc8d369fc20d…` | `a7299773c7ee…` | 81 | 737 | 10.99% |
| new | `9e8cfa366c24…` | `deb59ac91884…` | 79 | 737 | 10.72% |

Inputs identical on both sides: audio `bc472fa22172…`, reference `c3d4d2d54346…`, scoring
`b1fe9fcdce0d…`, prompt `4fbeb5863c7e…`.

Contract, new side: `/health` max 3.56 ms during inference; `/unload` 23 ms idle; 854 MB loaded →
102 MB after unload.

## The suites, and what each one proves

| suite | kind | new | baseline 741236e |
|---|---|---|---|
| `test_vocabulary_delivery.py` | real child daemon, real HTTP | 2 passed | 0/300 terms delivered vs 300/300 |
| `test_daemon_lifecycle.py` | real child process | 4 passed | — |
| `test_bundle.py` | build from a fresh archive, run from `Contents/Resources` | 3 passed | — |
| `test_ci_runs_python_suite.py` | static + bash contract | 4 passed | — |
| `test_cache_fallback.py` | real Swift binary, sandboxed, never runs the stale script | 7 passed | — |
| `test_health_contract.py` | real child daemon, real HTTP | 4 passed, 1 failed | 4 passed, 1 failed |
| `test_swift_prompt.py` | compiles the shipped Swift | 8 passed | 4 passed, 4 failed |

Weak tests — they pass on both trees, so they guard against regression but prove nothing about this
refactor: `test_health_contract.py` tests 1, 2, 3 and 5 (health shape, owner add/remove, /health
latency, 500-on-error); `test_swift_prompt.py`'s four behavioural tests (nil on empty, comma inside
parentheses, payload bound, whole-term truncation). Report them as guards, never as evidence.

The one failing test is a real semantic change, not a defect: `/unload` with an inference in flight
now answers at once with `loaded=true, pending=true` (baseline blocked 5062 ms, then said
`loaded=false`). No caller reads the body; see the caveat in `claims.json`.

## Known limits

- The model stack is real for `measure.py`; the pytest suites replace it with `verify/stubs/` so
  they run without weights. Tests that need real accuracy numbers use `measure.py`.
- `/unload` with an inference in flight answers at once with `loaded=true, pending=true` and
  releases when that request ends. The pre-refactor daemon blocked 5062 ms. No caller reads the
  body; see the caveat on `health-fast-during-inference` in `claims.json`.
- Port 8000 is refused everywhere. One model at a time.
