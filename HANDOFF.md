# Local ASR daemon refactor — handoff

Everything below is **uncommitted** in `/Users/wendic/cicada-refactor` (branch `feat/chat-shape-asr`
at `741236e`). The original `/Users/wendic/cicada-src` was never modified and is still clean at
`741236e`.

To review:

```bash
cd /Users/wendic/cicada-refactor
git status
git diff --stat
git diff            # tracked files
git status --porcelain | awk '$1=="??"{print $2}'   # the new files (tools/asr_service/, tools/test_*.py, verify/)
```

## What changed

**The daemon was split by responsibility.** `tools/local_asr_service.py` is now a 69-line entry
shim; the code lives in `tools/asr_service/`: `app.py` (HTTP surface only), `model_manager.py`
(load / unload / status / infer behind one lock), `vocabulary.py` (the hint policy),
`model_files.py` (the one model-dir + required-file manifest), `language.py`, `owners.py`.
`scripts/build.sh` bundles the package (rsync, no bytecode) and `.gitignore` re-includes it.

**One vocabulary policy.** The app sends every term under a 32 KB payload bound
(`LingClient.vocabularyPrompt`); the daemon owns the only cap and truncates at whole terms, never
splitting one. A term too long for the budget is skipped, not allowed to discard the rest of the
list.

**The budget is adaptive to the segment length.** It is derived from a measured latency model so a
short segment never pays for a long list. `HINT_MS_PER_CHAR = 0.60` is the conservative slope and
backs only the 20%-of-segment guard; `HINT_MS_PER_CHAR_MEASURED = 0.288` (9-point calibration) sets
the actual budget. `HINT_LATENCY_SHARE = 0.1064`, `FLOOR = 400`, `CEILING = 5100`.

**Event-loop rule written down** at the top of `app.py`: anything that can block more than a few ms
is a plain `def` or explicitly offloaded; async handlers never take a lock. The comment states
plainly that this is a guard, not a fix for a defect present at `741236e`.

**Model lifecycle separated from HTTP.** `ModelManager` owns one lock across infer/unload; `status()`
reads a pointer without the lock; `POST /unload` answers immediately with the true state
(`{"status":"ok","loaded":…,"pending":…}`) instead of a constant `loaded:false`.

**Manifest deduplicated.** `--required-files` prints `{"dir": …, "files": [...]}` from
`model_files.py`; `LocalASRService` consumes it off the MainActor with a 2 s timeout and fails
closed. The duplicated path, the duplicated file list and the stale `~/.cache` fallback are gone.

## Deliberate behaviour change

A 300-term list no longer reaches the model whole. It contributes only what fits the segment
budget: **44 terms at 8 s, 182 at 30 s**. This is a measured trade, not silent truncation — the
daemon reports `X-Cicada-Vocabulary-Offered` / `X-Cicada-Vocabulary-Used` on every response and
logs `vocabulary: segment=…s budget=… offered=… used=…` per request. No term is ever split.

## Measured numbers

| What | Number | Manifest |
|---|---|---|
| 8 s latency, old vs new (quiet) | 270 → 544 ms, **delta 274 ms** (bar 300) | `runs/old-20261228T143302182444Z.json`, `runs/new-20261228T143304728132Z.json` |
| 8 s latency, confirmation (loaded machine) | 347 → 633 ms, delta 286 ms | `runs/old-20261228T151818997689Z.json`, `runs/new-20261228T151821755871Z.json` |
| Slope calibration, 9 points | a = 206.7 ms, b = 0.288 ms/char, max residual 15.1 ms | `runs/new-20261228T143154242668Z.json` |
| CER, canonical 180 s slice | **0.1058** | `runs/new-20261228T144245747235Z.json` |
| /health during real inference | median 2.9 ms, max 3.56 ms | `runs/new-20261228T141801Z.json` |
| /unload | 26–38 ms, truthful, `loaded:false` after | same |
| Memory, new side only | 961 MB loaded → 97 MB idle; 897 → 103 MB in the bundle run | `runs/new-20261228T141801Z.json`, bundle run |

The earlier CER `0.1072` is superseded pre-adaptive code and should not be quoted.

## Gates

```bash
scripts/test.sh                    # Python 52 unit + 9 real-process + Swift 371/54, exit 0
uv run --with pytest python3 verify/check_claims.py   # six claims, exit 0
```

The bundle was built and launched end to end: `scripts/build.sh` → 0 bytecode, `codesign --verify
--deep` OK; launch + one real request → still 0 bytecode, signature still OK; the daemon ran from
`build/Cicada.app/Contents/Resources/local_asr_service.py`; `/health` reported the Qwen model;
one 16 kHz transcription returned 300/44 terms; `/unload` 26 ms; 897 → 103 MB.

## Unverified

- **Memory A/B was never run.** The script exists (`verify/evidence/memory_ab.py`) but every attempt
  landed on a machine loaded to 3–5 by other agents. The old side has **no** memory measurement under
  this method — do not infer it. Only new-side figures exist (above).
- The real app UI was never driven against this daemon; all evidence is real HTTP with real weights.
- No commit was made, by instruction.
