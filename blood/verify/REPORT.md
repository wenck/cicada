# Cicada Blood — independent verification report

Verifier: this thread (independent of the implementer). Scope: black-box verification only; the
verifier wrote nothing outside `verify/` and never modified the implementation.

- Project: `/Users/wendic/cicada-blood`
- Toolchain: `blood 0.0.25 (store vintage #e480e909)`, `export PATH="$HOME/.blood/bin:$PATH"`
- Report written: 2026-12-29, Asia/Singapore
- **Important:** after the user reported 知了's panel appearing on screen and an app repeatedly
  launching/bouncing in the Dock, all app launches were stopped by instruction. Everything below was
  collected **before** that instruction. No new launches were made to write this report.

---

## 1. Verdict summary

| Area | Verdict | Evidence |
|---|---|---|
| Build gates (`check`/`lint`/`test`/`build`) | **PASS** | all exit 0; `test` 51/51 |
| Packaging / bundle / codesign / Info.plist | **PASS** | all items green, §3 |
| No Swift in the build | **PASS** | 0 `.swift`, 0 `swiftc`, no `libswiftCore`, 0 Swift symbols |
| Menu bar item + floating panel exist | **PASS** | independent `CGWindowList` evidence, §5 |
| Launch, stay alive, startup log, clean exit, no orphan | **PASS** | §5 |
| `--selftest` reports the required fields | **PASS** | tap/samples/RMS/auth/transcript all printed with values |
| `--selftest` **honesty** | **PASS (closed)** | three defects fixed in the closing revision, §6.5 |
| Real audio + speech end to end (granted TCC) | **PASS** | signal=PASS, 24 results, non-empty transcript, `ok=1`, exit 0, §6.4 |
| Tests can fail (broken variants) | **PASS** | 15/16 breaks killed; 1 equivalent mutant, §7 |

**Final status: ACCEPT.** The two honesty defects this report raised (§6.1, §6.2) and the minor
preflight issue (§6.3) were fixed in the closing revision and verified statically; the reviewer
returned ACCEPT and the supervisor re-ran the closing static gate (check ok, lint 0 findings,
62/62 tests, codesign rc 0, plutil OK). Details in §6.5 and §11.

**Acceptance gate (SCOPE.md): PASS.** Build, packaging and runtime all pass; the self-check was the
one failing item and it is now fixed (§6.5).

---

## 2. Provenance

### Project file hash (the tree all final numbers were taken on)

Method: `sha256` over `LC_ALL=C`-sorted lines of `<sha256>  <path>` for every project file excluding
`verify/`, `build/`, `.git/`, `.DS_Store` and the stray `./app` produced by a bare `blood build`.

```
project_hash = 5992dd4bebbc412ee84878002837414dfbf6f3ff64b47880f848cb810c770cad   (15 files)
```

Per-file hashes: `verify/supervisor/final2/file_hashes.txt`. The hash was verified unchanged
immediately before and after the final gate run (`HASH_STABLE_DURING_GATE`).

**Later revision, checked statically after the report was written:** at 00:36–00:38 the implementer
changed `scripts/bundle.sh`, `native.blood` and `main.blood`, moving the project hash to
`5a06a08fcc3852f0c044603a4a4e3645d3e52dadccc59e9cdfb1ecc967a4947f`. I re-read `main.blood` in that
revision: **both honesty defects in §6 are still present** (`let audio_pass = audio_ok && samples_ok`
at line 639, and `push_transcript(mut b6, "hello", true)` at line 546 printed as `b6check
transcript="hello"` at line 610). Line numbers in §6 refer to the `5992dd4b` tree; the `5a06a08f`
tree has them 4 lines earlier each. Nothing else in this report was re-measured on `5a06a08f`.

Declared by the implementer and confirmed on disk:

| file | sha256 (first 8) |
|---|---|
| logic.blood | e9b7f529 |
| logic_tests.blood | 55849442 |
| main.blood | 527a060f |
| main_tests.blood | b3ef523a |
| native.blood | fea491f5 |
| package.blood | d06e87ab |
| native/audio.m | 5fcf7dd6 |
| native/mac_host.m | 0af441ad |
| native/speech.m | 9714d0f4 |
| scripts/bundle.sh | 1f45e8cf |

### Built artifact

```
build/CicadaBlood.app/Contents/MacOS/CicadaBlood
sha256 = 524736146704ee8f9b0b372811ebacf694a94a574148c120c9d7a4c9e345cf52
file   = Mach-O 64-bit executable arm64
```

### Raw evidence locations

| Path | Content |
|---|---|
| `verify/supervisor/final2/exit_codes.txt` | every gate command + exit code, project hash, binary hash |
| `verify/supervisor/final2/file_hashes.txt` | per-file project hashes |
| `verify/supervisor/final2/blood_*.log` | raw output of check / lint / test / build |
| `verify/supervisor/final2/bundle.log` | `scripts/bundle.sh` output |
| `verify/supervisor/final2/process_final.out` | JSON of the final isolated process run |
| `verify/supervisor/final2/GRANTED_EVIDENCE.md` | verbatim granted-TCC selftest logs and repeats |
| `verify/supervisor/selftest.out`, `selftest2.out` | pre-grant (denied) selftest output |
| `verify/gate/FINDINGS.md` | gate child's report (all packaging items) |
| `verify/process/RESULT.md` | process child's report (24/24) |
| `verify/selftest/RESULT.md` | selftest child's honesty report |
| `verify/mutation/FINDINGS.md`, `WEAKNESSES.md` | mutation results and weak-spot analysis |

### Child threads (this thread is the supervisor)

| Child | Owns | Result |
|---|---|---|
| `T-01a2bd46-dbf7-7238-8eed-d5bfdf08aa2d` | build/bundle/codesign gate | PASS, all packaging items |
| `T-01a2bd46-e4f4-743b-8273-5afa4b7d52bc` | real process launch + window evidence | 24/24 PASS |
| `T-01a2bd46-f0e1-7641-b35e-d79af3d229b0` | `--selftest` honesty and failure paths | FAIL on 2 labelling lines |
| `T-01a2bd47-013e-71f4-b550-84f0da380eaf` | tests can fail (broken variants) | 15 STRONG / 1 equivalent mutant |

All four confirmed stopped, with no app process and no scratch copy left behind.

---

## 3. Build and packaging gate — PASS

Run from `/Users/wendic/cicada-blood` on the hash above.

| Command | Exit | Result |
|---|---|---|
| `blood check` | 0 | `ok: check` |
| `blood lint` | 0 | `ok: 0 lint findings` |
| `blood test` | 0 | `picked=51 executed=51 passed=51 failed=0 refused=0` |
| `BLOOD_NO_VERDICT_CACHE=1 blood test` | 0 | `picked=51 executed=51 passed=51` (uncached) |
| `blood build` | 0 | `ok: built app.main -> app` |
| `scripts/bundle.sh` | 0 | builds `build/CicadaBlood.app` |
| `codesign --verify --deep --strict build/CicadaBlood.app` | 0 | valid |
| `codesign -dv` | 0 | `Signature=adhoc`, `TeamIdentifier=not set`, `Identifier=com.wquguru.cicada.blood` |
| `codesign -d -r -` | 0 | `designated => identifier "com.wquguru.cicada.blood"` |
| `plutil -lint Contents/Info.plist` | 0 | `OK` |

### Info.plist required keys (SCOPE requirement 5)

| Key | Value | Required |
|---|---|---|
| `LSUIElement` | `true` | yes |
| `CFBundleIdentifier` | `com.wquguru.cicada.blood` | yes |
| `CFBundleShortVersionString` | `0.1.0` | yes |
| `LSMinimumSystemVersion` | `15.0` | present |
| `NSAudioCaptureUsageDescription` | non-empty Chinese/English text | yes |
| `NSSpeechRecognitionUsageDescription` | non-empty Chinese/English text | yes |
| `CFBundleExecutable` | `CicadaBlood` | — |
| `CFBundleIconFile` | `AppIcon` | icon present (`Resources/AppIcon.icns`) |
| `LSMultipleInstancesProhibited` | `true` | added later by the implementer |

The dev variant (`scripts/bundle.sh dev`) also exits 0, builds bundle id
`com.wquguru.cicada.blood.dev` with a matching designated requirement, and **overwrites the same
`build/CicadaBlood.app` path**. It was restored to the release bundle afterwards (`bundle.sh` rc=0,
same binary hash `524736146704ee8f`).

### No Swift — PASS

| Check | Result |
|---|---|
| `find . -name '*.swift'` (excluding `verify/`, `build/`) | 0 files |
| `rg 'swiftc|swift build' scripts native *.blood` | 0 hits |
| `otool -L` on the binary | no `libswiftCore`; only system frameworks (AppKit, Foundation, CoreAudio, AudioToolbox, AVFoundation, Speech, Metal, QuartzCore, CoreText, CoreGraphics, ImageIO, UniformTypeIdentifiers, Carbon, CoreVideo, IOSurface, AVFAudio, CoreFoundation, libSystem, libobjc) |
| `nm -u` grep for swift | 0 symbols |
| `nm -g` for `cicada_*` shims | 35 exported |

The binary is a native arm64 executable linking the Blood runtime plus the project's ObjC shims.

---

## 4. `--selftest` interface (as documented by the implementer, confirmed by observation)

```
build/CicadaBlood.app/Contents/MacOS/CicadaBlood --selftest [seconds]     seconds 1..120, default 8
```

| Invocation | Exit | Behaviour |
|---|---|---|
| `--selftest 5` (denied TCC) | 1 | real 5–6 s wall clock; per-subsystem lines; `speech FAIL` |
| `--selftest 8` via LaunchServices (granted) | 0 | `audio PASS signal=PASS permission=allowed`, `speech PASS authorization=authorized`, `end ok=1` |
| `--selftest 0` | 2 | `cicada-blood: --selftest expects 1..120 seconds, got "0"` |
| `--selftest abc` | 2 | same message with `"abc"` |
| `--nonsense` | 2 | `unknown argument "--nonsense"` + usage on stderr |
| `--selftest 999` | — | clamps to 120 |
| `--selftest` (no value) | — | uses the default 8 s |

Log separation (verified by hashing): the selftest writes only
`/tmp/cicada-blood-selftest.log`; the GUI writes only `/tmp/cicada-blood.log`. Running a selftest
while a GUI instance was live left the GUI log **byte-identical** (sha256 unchanged).

---

## 5. Real process behaviour — PASS

Final isolated run, `child_pid=14304`, binary `524736146704ee8f`, no other instance present before
launch (`preexisting_instances: []`) and exactly one during (`instances_during: ["14304"]`).

| Check | Result |
|---|---|
| Launched as a real child process (`subprocess.Popen`) | PASS |
| Alive at 5 s | PASS, RSS 75,712 KB |
| Startup log within 1 s, tagged with its pid | PASS: `start locale=zh-CN pid=14304` |
| Menu bar status item (independent `CGWindowListCopyWindowInfo`) | PASS: layer 25, 32x24 at +1087+0, onscreen=1 |
| Floating panel (independent) | PASS: layer 3, 420x360 at +814+197, onscreen=1, alpha 1.0 |
| No regular layer-0 window at launch | PASS (only a layer-0 500x500 **offscreen** window exists) |
| LaunchServices registration | `CFBundleIdentifier=com.wquguru.cicada.blood`, `type=UIElement` |
| SIGTERM | exit 0, `exit pid=14304` + `status item teardown ok pid=14304` written |
| No orphan | PASS (`pgrep` empty for the binary) |
| Leftover temp state | only the log files themselves; no new stray state attributable to the app |

The independent window probe is `verify/process/window_probe` (clang-compiled ObjC, no Swift), built
from `verify/process/window_probe.m`; it reads `CGWindowListCopyWindowInfo` filtered by owner PID.

Cross-check by the process child on `child_pid=17041`: 24/24 PASS with the same window geometry
(status item wid 36886 layer 25; panel wid 36884 layer 3), SIGTERM exit 0 after 0.06 s, AppleEvent
quit exit 0 with the log flushed.

### What is NOT verified about the UI

- **Panel contents** (app name 知了, state 空闲/正在听, the 开始听/停止 button, the RMS meter, the
  transcript text) were **not read at runtime**. `AXIsProcessTrusted=0` for this session, so the
  accessibility tree is unavailable (`AXUIElementCopyAttributeValue` → `-25204`), and Apple Events to
  System Events are refused (`-1743`). The menu items 打开面板 / 开始听 / 停止 / 退出 and the
  idle/live/error icon mapping (`waveform`, `waveform.circle.fill`, `exclamationmark.triangle`) were
  confirmed **in the source** (`native/mac_host.m:159-236`), not by reading the live menu.
- Screenshots were not a usable oracle on this host: `screencapture` returned only wallpaper for both
  the app and known-good controls, as the implementer independently reported.
- Whether the panel/menu **actions** reach the Blood app (clicking 开始听 starts capture) was not
  exercised end to end by a real click; the action path is covered only by unit tests and the
  selftest's own `b6check`.

---

## 6. `--selftest` honesty — FAIL on two summary lines (fixed in the closing revision, §6.5)

Required report fields are all printed **with values** (verified on the denied run and again on the
granted run):

| Field | Denied run (pre-grant) | Granted run (LaunchServices) |
|---|---|---|
| tap created | `audio tap created=1 stage=6 rate=48000` | same |
| samples captured | `audio samples=259072 blocks=505` | `audio samples=403968 blocks=789` |
| level RMS | `rms_max=0.000 peak_max=0.000` | `rms_max=0.439 peak_max=1.109` |
| speech authorization | `selftest speech FAIL authorization=denied` | `selftest speech PASS authorization=authorized` |
| transcript | `transcript=` (empty) | 24 results, non-empty text |

### 6.1 Defect A — `selftest audio PASS` while `signal=WARN permission=denied`

`main.blood:643` computes `let audio_pass = audio_ok && samples_ok` — it **omits `signal_ok`**
(`signal_word` is set separately at `main.blood:650`, printed at `main.blood:651`) — so a tap that
delivers pure silence still prints `selftest audio PASS`. Observed on three consecutive denied runs:

```text
selftest audio PASS tap=PASS samples=259072 samples_ok=PASS signal=WARN permission=denied
```

`tap=PASS` and `samples=` are literally true (a tap object exists, silent frames arrive), but
`selftest audio PASS` reads as "capture works" on a host where capture was refused. This is a
labelling defect: the app knows the signal is WARN and the permission denied, and says PASS anyway.

### 6.2 Defect B — `b6check transcript="hello"` is injected, not recognized

`main.blood:550` calls `push_transcript(mut b6, "hello", true)` — a literal — and `main.blood:614`
prints it as `b6check transcript="hello" ... stable=PASS`. The check is a real observation of the
panel's transcript buffer surviving ticks, but the wording reads as recognition output while speech
was denied. Renaming it (`panel_transcript=` / `buffer_injection=`) makes it honest.

### 6.3 Defect C (minor) — stale preflight lines in a granted run

In the granted LaunchServices run the same log begins with `audio permission=denied (2)` and
`speech authorization=denied (1)` while that run's own verdict lines say `permission=allowed` and
`authorization=authorized` with 24 results. The preflight lines are printed before the session and
do not reflect the granted state, so the log contradicts itself. See
`verify/supervisor/final2/GRANTED_EVIDENCE.md`.

### 6.4 The granted end-to-end run is a real PASS

With TCC granted by the user, launched via LaunchServices so the app's own grants apply, and audio
playing (`afplay …/sample.m4a`):

```text
audio samples=403968 blocks=789 rate=48000 channels=2 rms_max=0.439 peak_max=1.109
audio level RMS=0.439 peak=1.109
speech state=1 results=24 last_error=0 error= transcript=Where and lunch I think we can share there if the sunshine of far freed
selftest audio PASS tap=PASS samples=403968 samples_ok=PASS signal=PASS permission=allowed
selftest speech PASS authorization=authorized rc=0 state=1 results=24
cicada-blood selftest end ok=1
status item teardown ok
```

`open -W` exit code 0. Two further LaunchServices runs at `--selftest 5` also passed (13 and 16
transcript lines, `end ok=1`, `open_rc=0`). So the tap, the on-device speech path, live partial
transcripts and clean teardown all work when the permissions are granted; the transcript content is
recognizer output from real system audio.

Direct execution of the same binary (not via LaunchServices) still reports `permission=denied` for
both subsystems — the TCC grant attaches to the LaunchServices-launched identity. That is an
environment characteristic, not an app defect.

---

### 6.5 Closing revision — all three defects fixed (verified statically)

Final tree `7327dcbc358ecc7fdaa0997d143d67a0b2825de8f9c6565af4e29db19fe9d6a5` (15 files),
binary `22119aef…`. Closing hashes: logic.blood `61f76485`, logic_tests.blood `47a49c7c`,
main.blood `5efecda1`, main_tests.blood `4572fbac`, native.blood `7275f6c2`, package.blood
`d06e87ab`, native/audio.m `5fcf7dd6`, native/mac_host.m `a15fab50`, native/speech.m `0dde4cf0`,
scripts/bundle.sh `41f3520d`.

| Defect | Fix in source | Verified |
|---|---|---|
| §6.1 audio PASS on silent tap | `main.blood:392` `fn audio_verdict(audio_ok, samples_ok, signal_ok, perm) -> (bool, str)`: `silence_is_a_defect = perm == 1`; `pass = audio_ok && samples_ok && (signal_ok \|\| !silence_is_a_defect)`; `word = PASS / FAIL / WARN` | granted+silence now FAILs; denied+silence is WARN; five unit tests named by the implementer; `run_selftest` uses the post-start permission |
| §6.2 injected literal read as recognition | `main.blood:634,638` print `transcript_persistence injected="hello" …` | the word `transcript` no longer appears as a recognition claim; `b6check` gone |
| §6.3 stale preflight lines | `main.blood:511,514` label `audio preflight permission=` / `speech preflight authorization=`; `main.blood:541` re-prints `audio permission=… after start` | a granted run now separates preflight from authoritative values |

Closing static gate on this tree: `blood check` 0, `blood lint` 0 findings, `BLOOD_NO_VERDICT_CACHE=1
blood test` **62/62 passed**, `blood build` 0, `scripts/bundle.sh` 0, `codesign --verify --deep
--strict` 0, designated requirement unchanged, `plutil` OK, 0 `.swift` files, 0 app processes running.

These fixes were verified by reading the closing source; no new `--selftest` launch was made, by
instruction. The behaviour behind fix §6.1 is pinned by unit tests the implementer added
(`audio_verdict` five cases, including the mutant that drops the silence rule).

## 7. Tests can fail — PASS

Method: copy the project to a scratch dir, run the same `blood test` as a control, apply one minimal
break to implementation logic only (test files hashed before/after), rerun, then delete the copy.
Each copy carried its own store (`.mutation-db`) so `blood` could not resolve back to the original
checkout.

Child result: **16 cases, 15 STRONG, 1 WEAK, all 16 controls rc=0.**

| Suite | Breaks | Killed |
|---|---|---|
| state transitions | Start guard, Stop meter reset, session transcript, session counters, 0.7 decay, NativeAction mapping | 6/6 |
| menu action mapping | `Action.from_code` swap, `Phase.label(.Error)` wrong string | 2/2 |
| level/format | `level_from_rms` gain, upper clamp, NaN/negative/infinity; `format_level` rounding, zero-pad | 5/5 (NaN guard = equivalent mutant) |
| transcript accumulation | update-replace, partial cap, finish-newline, committed trim cap | 4/4 |

Independent supervisor re-run on the final tree killed 7/7 breaks I applied myself, including the
`format_level` NaN guard (killed by `app.nan, negative and infinite rms fold into the meter range`,
because `level_from_rms` has the same guard). The child's single "WEAK" (`format_level` NaN) is an
**equivalent mutant**: with the guard removed, `NaN*1000+0.5` saturates to 0, so both paths emit
`"0.000"`. No black-box test can distinguish them; the guard is documentation, not behaviour.

Residual gap in my own mutation coverage: `main_tests.blood` (call-site and final-dedup behaviour)
was **not** mutated by me, and native shims (`audio.m`, `speech.m`, `mac_host.m`) are untested by
`blood test` by construction.

### 7.1 Mutation evidence others ran (not by me, recorded for completeness)

| Mutant | Broken change | Result | Who |
|---|---|---|---|
| M11 | `finish(text[shown.len()..])` — wrong committed base at the call site | 4 named failures | implementers |
| M13 | Toggle stops inline instead of routing through the action | 1 named failure | implementers |
| M14 | drop the silence rule in `audio_verdict` | 1 named failure (`main_tests.blood:169`) | implementers, and **re-run independently by the reviewer** in a scratch copy |

This closes the coverage question for those three behaviours at the call-site level, which my
`logic.blood`-only harness could not reach. It does not change my §8 gap list: I did not run these
mutants myself, and the native shims still have no mutation evidence from anyone.

---

## 8. Verified vs unverified

**Verified**

- All Blood gates and the bundle script exit 0 on a fixed, stable project hash; `blood test` 62/62 on
  the closing tree (51/51 on the tree the runtime evidence was taken on).
- Codesign validity, ad-hoc signature, designated requirement tied to the bundle id, plist lint, all
  required Info.plist keys, icon, dev/release bundle ids.
- No Swift anywhere: files, build scripts, linked libraries, symbols.
- A real child process launches, stays alive past 5 s, writes a pid-tagged startup log within 1 s,
  owns a menu-bar status-item window (layer 25) and a floating panel (layer 3), exits 0 on SIGTERM
  with `exit` and `status item teardown ok`, and leaves no orphan.
- `--selftest` prints tap/samples/RMS/authorization/transcript with values, exits 1 when a subsystem
  fails and 2 on bad arguments, runs for the requested duration, and tears down cleanly.
- With TCC granted and audio playing, capture and on-device speech both work end to end (signal=PASS,
  24 results, non-empty transcript, `ok=1`, exit 0), repeatably.
- The logic test suite fails on 15 of 16 deliberate breaks with named failing tests.

**Unverified / not covered**

- Panel **contents** and live menu **contents** (accessibility and Apple Events are TCC-blocked for
  this session); menu labels and icon mapping confirmed only in source.
- Clicking a menu item or the panel button to start/stop listening (no real click exercised).
- `main_tests.blood` and the native shims were **not mutated by me**. M11/M13/M14 were run by the
  implementers and M14 was independently re-run by the reviewer (§7.1); the native shims have no
  mutation evidence from anyone.
- Cmd+Q as a physical keystroke, SIGINT/SIGHUP as real key/signal events, a live `203` expiry on an
  authorized host, and the status item visibly disappearing after teardown — all person-at-the-machine
  checks, not run here.
- The `granted + silent` FAIL branch of `audio_verdict` is proven by unit tests and the reviewer's
  M14 mutant, **not** by an observed run: no one has watched `signal=FAIL` print, because launches
  were stopped.
- Anything requiring a second machine or a user-granted permission change.

---

## 9. What the implementer should change

**Status: all items below are done in the closing revision (§6.5).** Kept for the record.

**Decision (supervisor, after this report): all three are required.** (a) `audio_pass` must include
`signal_ok` (ruled M14), (b) the `b6check` synthetic literal must be relabelled so it cannot read as
recognition output, (c) the preflight wording is also required. Re-verification is static gate plus
the selftest checks, with at most one final `open -W --selftest` run.

Both honesty defects are wording/logic, no permission grant needed:

1. `main.blood:643` (then `:392` after the fix) — include `signal_ok` in the audio verdict, or print
   `selftest audio WARN` when the signal is silent, so a denied/silent tap never reads as `audio PASS`.
   **Done:** `audio_verdict(audio_ok, samples_ok, signal_ok, perm)`.
2. `main.blood:614` — rename `b6check transcript=` so it cannot read as recognition output.
   **Done:** `transcript_persistence injected="hello"`.
3. `main.blood` preflight lines — label the early reads as preflight and re-print the authoritative
   values after the session starts. **Done:** `audio preflight permission=`, `speech preflight
   authorization=`, `audio permission=… after start`.
4. Optional: make `format_level`'s NaN guard load-bearing. **Not done** — it remains an equivalent
   mutant; harmless, documented in §7.

## 10. Process note

During verification, several independent agents (implementer children, verifier children, and at
least one other harness) ran the app concurrently. The GUI log `/tmp/cicada-blood.log` is shared, so
foreign `cicada control …` and mismatched `pid=` lines appeared in reads; every conclusion above was
re-taken on an exclusive window with `pgrep` asserted empty before launch and pid-attributed log
lines. The user later reported the panel appearing on screen and Dock bouncing; all launches were
stopped immediately by instruction, every child was told to stop, and no app process remains.

---

## 11. Closing state

Final gate: **ACCEPT**.

- Reviewer verdict: **ACCEPT** (implementer's report; R-a closed).
- Supervisor re-ran the closing static gate: `blood check` ok, `blood lint` 0 findings, `blood test`
  62/62, `codesign --verify --deep --strict` rc 0, `plutil` OK.
- Implementer closed the M14 test residual (the `audio_verdict` rule is now a pure unit-tested
  function, five cases, and a mutant that drops the silence rule fails a named test).
- Also fixed since this report's first verdict: M11 duplicate-sentence (committed-base rule,
  call-site tested), M12 (`SPEECH_ENDED` uses the guarded commit), M13 (Toggle test can now fail),
  `speech.m` clears state before the auth gate, `SignalWatcher` stays open across teardown, and
  `scripts/bundle.sh dev` writes `build/dev/CicadaBlood.app` so a dev build cannot overwrite the
  release path.

Closing tree: `7327dcbc358ecc7fdaa0997d143d67a0b2825de8f9c6565af4e29db19fe9d6a5` (15 files), binary
`22119aef7d6bda9cc1c4449afdb2b3f20af72e49c3c3eda387b72668017443fa`. The hash was stable before and
after this gate run. Per-file hashes in `verify/supervisor/closing/file_hashes.txt`; gate logs in
`verify/supervisor/closing/`.

Re-run of the closing gate by the verifier on that exact hash: `blood check` 0, `blood lint` 0
findings, `BLOOD_NO_VERDICT_CACHE=1 blood test` **62/62 passed**, `blood build` 0,
`scripts/bundle.sh` 0, `codesign --verify --deep --strict` 0, designated requirement unchanged,
`plutil` OK, `HASH_STABLE`.

What remains unverified is unchanged from §8 and is all TCC- or human-limited: panel and menu
**contents** read at runtime, a real click on 开始听, `main_tests.blood` and native-shim mutation
coverage by me, and the `granted + silent` FAIL branch (unit-tested, never observed). None of these
blocks acceptance; they are recorded so nobody later mistakes them for tested.

### Open items at close (agreed with the implementer)

Only these four person-at-the-machine checks, plus the §6.5 caveat:

1. A physical Cmd+Q keystroke.
2. SIGINT / SIGHUP delivered as real signals or key events from a person. My SIGINT/SIGHUP test
   (`kill -INT`/`kill -HUP` via `subprocess`, both exit 0) ran on the earlier `524736146704ee8f`
   binary; the closing binary was only exercised with SIGTERM. Same code path, but not re-run on the
   closing tree and not a hand test.
3. A live `203` expiry on an authorized host.
4. The status item visibly disappearing from the menu bar after teardown (I have teardown evidence in
   the log and via `CGWindowList`, not a person watching it vanish).
5. §6.5 caveat: `granted + silent` printing `signal=FAIL` is proven by five unit tests and the
   reviewer's independent M14 mutant, never by an observed run.

Both sides closed on the same state: `7327dcbc…` / binary `22119aef…`, all ten per-file hashes
matching, hash stable across the gate run, `verify/` untouched by the implementer, `cicada-src` clean.

No app process is running. All four verification children are stopped. No app launches were made
after the stop instruction.

---

## 12. Revision 2 (in progress)

Rev-2 scope: `/Users/wendic/.amp/in/blood-ref/SCOPE-REV2.md`, four items:

1. Auto-restart the speech session when it ends (backoff 2 s → 30 s, transcript continuity).
2. Pause-based sentence segmentation (0.7 s pause, 45 s cap) as a pure Blood function with tests.
3. Subtitle bar: always-on-top, click-through overlay window, bottom-centre, shown while listening.
4. Private windows: `screen_share_private: true` by default for panel and subtitle bar, with a
   `共享屏幕时让对方看到` toggle and the state surfaced in `--selftest` and the GUI log.
5. Rich-text export (added to the scope after the first read): DOCX (real OOXML zip with
   `[Content_Types].xml`, `_rels/.rels`, `word/document.xml`, `word/styles.xml`, styled bold
   heading, one paragraph per transcript line) and standalone styled HTML with escaped text,
   reachable from the menu and from `--selftest`, destination `~/Documents/知了/` or
   `CICADA_EXPORT_DIR`, reporting `export docx=… html=… bytes=…`, never writing outside the chosen
   directory and never reporting success on failure.

Verification split (three children, one launch owner):

| Child | Owns | Launch budget |
|---|---|---|
| `T-01a2bda5-f53e-7592-b36e-4423cc67407b` | launches: restart, segmentation, subtitle window, privacy | ≤4 `open -W --selftest N` (N≤75) + 1 GUI launch, no loops |
| `T-01a2bda5-fd82-7665-b5ed-0a8221d774f5` | static logic + mutations for items 1, 2, 4; rev-1 regression | none |
| `T-01a2bda6-0716-7461-83dc-20a6844a0245` | build/bundle/codesign gate, no-Swift, dev-path regression | none |
| `T-01a2bda8-4530-77eb-a40e-c37cf15dfd86` | DOCX/HTML export validation + error path | ≤3 short selftest runs |

Rev-2 acceptance will be recorded here with the same discipline as rev 1: project hash, per-file
hashes, binary hash, every command and exit code, and an explicit verified/unverified split.

### Rev-2 menu access from the verifier session (blocked)

Three rev-2 behaviours are reachable only from the status-item menu: 字幕条 (action 5),
共享屏幕时让对方看到 (action 6), 导出富文本 (action 7). Driving them from this session failed on
every available route:

| Route | Result |
|---|---|
| `osascript` System Events UI scripting | `execution error: 未获得授权将Apple事件发送给System Events。 (-1743)` — still TCC-blocked |
| Accessibility tree (`AXUIElement*`) | `AXIsProcessTrusted=0`; `AXUIElementCopyAttributeValue` → `-25204` |
| LLDB selector injection on `CicadaMenuTarget` (`onToggleSubtitle:`/`onToggleCapture:`/`onExport:`, `native/mac_host.m:168/172/178`) | `lldb -p <pid>` attached but never returned; killed after 2+ min. Bundle is ad-hoc signed with no `get-task-allow` |

So the menu items can be **source-verified** (selector → `enqueue_action(CICADA_ACTION_*)` →
`cicada_host_poll_action` → Blood) but not **observed** from here. A person must click the three items
once. This is recorded as unverified-by-click, not as passing.

Incidental evidence gained from the launch used for the LLDB attempt: the GUI log shows the new
privacy default at startup — `start locale=zh-CN privacy panel=hidden subtitle=hidden captures=off
pid=89882`, then `exit pid=89882`, `status item teardown ok pid=89882`.

### Hash discipline for rev 2

Rev 2 is landing file by file while verification runs, so a hash is only meaningful with the tree
quiet. Recorded rule for this revision: a measurement is cited only with the project hash taken
immediately before and re-checked immediately after, and only once no file changed for ~60 s.

Two intermediate measurements, kept only as history and **not** as the rev-2 verdict:
- `78892b3a…` (19 files), binary `91ab425ee4ba298f`: check 0, lint **1**, test 135/135, build 0,
  bundle 0, codesign 0, plutil OK. The lint failure was real — `export.blood:335 app.outcome_of`
  public and tested but unreachable from production, flagged `lint[unwired_export]`. Routed to the
  implementer; fixed by wiring it into the production error path. Re-checked later: `lint` rc 0,
  `ok: 0 lint findings`.
- An earlier mid-integration tree (`c8763c21`/`697ecbea` era) had `blood check` rc 1 with 3 refused
  definitions while the export tests were being written. Not a finding, just a moving tree.

Launch budget held: no rev-2 `--selftest` run has been spent yet, because `native/speech.m`'s three
blockers (stale-session callback, feed-after-`end_audio`, ENDING deadline) were still landing and a
forced-end run against that layer would produce restart evidence that is not trustworthy.

### Rev-2 observed run (verifier's own, bounded)

Tree: 14 per-file hashes identical to the implementer's settled set; binary
`7474a3858f4c9c7d5e9e717fb62b11103db92f8e554c44cd4d5011285bd2e8c5`.

```
CICADA_EXPORT_DIR=/tmp/rev2v open -W -n -a build/CicadaBlood.app --args --selftest 40 --force-end-after=10
```
with four passes of `sample.m4a` playing. `open -W` rc 0, exit 0, no orphan, 50 log lines.

Observed working:

| Item | Evidence |
|---|---|
| Restart is a single genuine restart | `selftest sessions=3 restarts=1 segments=1` and `forced_end … delta=1 restarted=yes` — a boundary bump would show `segments` > 1 |
| Audio capture real | `samples=2001408 signal=PASS permission=allowed` |
| Speech real | `authorization=authorized state=1 results=29`, 33 `transcript:` lines |
| Privacy default | `privacy panel=hidden subtitle=hidden captures=off` |
| Subtitle bar exists | `overlay frame=x=324 y=135 w=1400 h=96` |
| Export wrote files | `docx_bytes=3344 html_bytes=998`, both files present in `CICADA_EXPORT_DIR`, sizes match |
| DOCX valid | zip test clean, 5 entries, all 5 parts parse as XML, `<w:pStyle w:val="Title"/>`, title run `<w:b/><w:sz w:val="28"/>`, paragraphs carry transcript lines |
| HTML valid | `<title>` present, 998 bytes |

**One finding — the continuity metric is not trustworthy.** My run printed
`committed_before=66 committed_after=66 continued=yes`. Continuity there comes from the second
disjunct at `main.blood:881-882`: `committed_after == committed_before && Speech.results() >
results_before`. But `Speech.results()` is reset to 0 on every session start
(`native/speech.m:359`), and `results_before` was sampled as 0 even though eleven `transcript:`
lines had already been printed. So after any restart the counter is a fresh per-session count and
`results() > 0` is nearly always true: `continued=yes` does not prove the transcript carried over.
Length equality is also a false negative in the other direction (a restart appending exactly as many
bytes as it dropped looks unchanged). Reported to the implementer; re-run pending.

### Rev-2 static/mutation result (child T-01a2bda5-fd82-7665-b5ed-0a8221d774f5)

Tree `d8b25d48…` (12 source files), digest `bd79c3d2`, stable across the mutation run. Gates: check 0,
lint 0 findings, build 0, test 137/137.

| Item | Verdict | Evidence |
|---|---|---|
| 1 restart + backoff | **PASS** | `logic.blood:263 restart_delay_ms` = 2/4/8/16 then pinned at 30 for attempt ≥ 4; wired at `main.blood:1051-1106`; tests `logic_tests.blood:484/:500/:614`. All 4 backoff mutants killed |
| 1 session-boundary continuity | **PASS (unit/mutation + export artifact)** | `logic.blood:349 session_changed` drops only the partial; committed base at `main.blood:1578`; tests `main_tests.blood:456`, `logic_tests.blood:691`. All 3 boundary mutants killed. Also artifact-checked from a launch export: `committed_before`'s 14 bytes appear exactly once in the exported body, no paragraph repeats — see "Fifth correction". The run's own printed fields are lengths only and cannot answer it |
| 2 segmentation | **PASS** | `logic.blood:273 segment_closed`, constants 700 ms / 45000 ms / 0.01 RMS; tests `logic_tests.blood:517/524/537/544/644`. All 5 mutants killed including the silence-clock rewind |
| 4 privacy | **PASS** | default `capture_visible=false` (`logic.blood:100`); `native/overlay.m:219` NSWindowSharingNone, `:195 canBecomeKeyWindow NO`, `:236 ignoresMouseEvents YES`, `:230` status level; codes 5/6 reach `toggle_*` at `main.blood:406-410`; checkmarks `mac_host.m:538/547`; tests `main_tests.blood:87`, `logic_tests.blood:725`. 3 mutants killed |
| rev-1 regression | **PASS** | all 62 rev-1 test names present verbatim; 75 new tests |

**Weak spot (agreed with my own finding above): the forced-end counters have no tests.** Zero tests
touch `transcript_continued`, `committed_before`, `session_before` or `delta`, and there is no unit
test of `run_selftest`. Three mutants survived with rc 0: `transcript_continued=true`, `delta=1`, and
moving `session_before` after `end_audio`. The source ordering is correct, but the suite cannot tell
a correct counter from a faked one, so the `--selftest` continuity claim is unsupported by tests.
Fix agreed with the implementer: make `continued` a text-based signal
(`after.len() > before.len() && after.starts_with(before)`, or a non-append change; byte-identical is
false), print `appended=<n>`, and add tests for identical-text → false and append → true.

Both runs also showed the reset artefact differently — my `results_before=0` with 11 transcript lines
already printed, the implementer's `results_before=21` — which is independent evidence that the
per-session counter cannot be used as a continuity signal.

### Rev-2 export (item 5) — FAIL on one blocking defect

Child `T-01a2bda8-4530-77eb-a40e-c37cf15dfd86`, cross-checked by me on three artifacts.

Trigger: there is **no** `--export` flag; export runs unconditionally at the end of every
`--selftest` run (`main.blood:891`), directory from `CICADA_EXPORT_DIR` (`export.blood:14`).

**Blocking — the document states the same words twice, and the title is not a title.** Parsed by me
with `zipfile` + `ElementTree`:

```text
/tmp/rev2b/知了-…175105.docx   [0] Title '我们开始'
                               [1] '第二项是下个月的排期请大家看一下材料今天天气不错我们'      (26 chars)
                               [2] '第二项是下个月的排期请大家看一下材料今天天气不错我们开始开会…' (87)
                               para1 is a verbatim prefix of para2 -> True
/tmp/rev2c/知了-…175913.docx   para1 '第二项是下个月排期' (9) is a prefix of para2 (65) -> True
/tmp/rev2v/知了-…175608.docx   [0] Title '不一样的lunch thinking she March the Def thing shine of Friday' (58 chars)
```

Root cause (`main.blood:1595-1610`): `let base = s.transcript.committed.clone()` is the
newline-joined text of every previous segment. A new session's hypothesis does not start with that
whole joined string, so `starts_with(base)` is false, the `else` branch runs `push_transcript`, and
the **entire** hypothesis is appended again, including text already committed. Second defect: the
title is the first recognizer sentence, not a meeting title.

Passing: real zip with all four required parts plus `word/_rels/document.xml.rels`; all parts
well-formed XML; styled `Title` heading; bold on the title run; Helvetica Neue / PingFang SC at
11/14 pt; standalone styled HTML with `<title>`; filename `知了-YYYYMMDD-HHMMSS`; claimed
`docx_bytes`/`html_bytes` equal the on-disk sizes exactly; no writes outside the chosen directory;
error path with a `chmod 500` dir prints `export FAIL dir=… reason=Permission denied path=….docx.part`
and `selftest end ok=0` while writing nothing — silent success is impossible.

Deviation: the claim line is `export docx=… html=… docx_bytes=N html_bytes=M time=UTC`, not the
scope's `bytes=<n>`.

Unverified by the export child: a non-empty export from its own launch (both of its runs had empty
transcripts), HTML escaping on real data (no run produced `<>&"`), and the menu path (not clicked).

### Rev-2 re-run after the continuity fix (tree bf2ddf7a, binary 955eac51)

Gates on this tree: check 0, lint 0, build 0, `BLOOD_NO_VERDICT_CACHE=1` test **138/138**, bundle 0,
codesign 0.

Run: `CICADA_EXPORT_DIR=/tmp/rev2w open -W -n -a build/CicadaBlood.app --args --selftest 40
--force-end-after=10`, five passes of `sample.m4a`, `open -W` rc 0, 72 log lines, no orphan.

**Continuity — the counter is fixed; the launch evidence for it is not.** `committed_before=12
committed_after=51 appended=39 continued=yes` on a measured append, and `sessions=8 restarts=1
segments=6 delta=5` correctly separates six segmentation boundaries from the single restart. The old
`66 == 66 → continued=yes` artefact is gone from the code: `transcript_continued` is a text comparison
(`main.blood:1152-1156`) with `Speech.results()` removed.

**Corrected twice.** Every field this line prints is a *length* and no line prints the committed
text, so the run's own output cannot be checked for re-appended text. But the run's **export** is the
committed transcript at export time, and parsing it does answer the question — see "Fifth correction":
`committed_before`'s 14 bytes appear exactly once in the exported body, no paragraph repeats. So
continuity is artifact-checked for a run that completed an export, and unverified only for a run that
did not.

**Duplicate commit — not observed in this artifact.** Parsed by me: 5 paragraphs, 0 exact duplicates,
no paragraph a prefix of another. Caveat: this run's ASR output was English while the title was
Chinese (bad audio mix), so it is one clean sample, not proof across the ASR-wobble case. The
structural guard (`committed.ends_with(piece)`) was still being routed.

**Title — still failing.** `[0] style=Title '不一样的'` — the first recognizer sentence, not a meeting
title. Cause: `main.blood:1275` passes an empty title to `Document.from_transcript("", …)`, so the
writer falls back to the first line. The agreed fix (`知了 <local date> <local time>` from the same
instant as the stem) had not landed at this hash.

Accepted by ruling, not deviations: the claim line keeps split `docx_bytes`/`html_bytes` and gains a
total `bytes=`; export running unconditionally at the end of `--selftest` is accepted because it is
what makes automated verification possible. Known bounded cost: a killed export can leave
`….docx.part` in the export directory and the next export does not sweep it — operational note, no
code change after ACCEPT.

### Rev-2 final run — all artifact findings closed

Tree `0254e404ae16b43d02adf3008bd6954c941822f64ba98fa8dfb7fa18dd609714` (19 files), binary
`dc5e5ef927ba6ec459c0099b83e55eff5179ef0b6267cb08f0cb17bd41e6e305`. Gates: check 0, lint 0
(`ok: 0 lint findings`), build 0, `BLOOD_NO_VERDICT_CACHE=1` test **159/159**, bundle 0, codesign 0,
designated requirement unchanged, plutil OK.

Run: `CICADA_EXPORT_DIR=/tmp/rev2x open -W -n -a build/CicadaBlood.app --args --selftest 45
--force-end-after=12`, six passes of `sample.m4a`, `open -W` rc 0, 88 log lines, no orphan.

```text
selftest audio PASS tap=PASS samples=2260480 samples_ok=PASS signal=PASS permission=allowed
selftest speech PASS authorization=authorized rc=0 state=1 results=48
privacy panel=hidden subtitle=hidden captures=off
overlay frame=x=324 y=135 w=1400 h=96
selftest sessions=6 restarts=1 segments=4
selftest forced_end session_before=3 session_after=6 delta=3 restarted=yes segments=4 restarts=1 committed_before=15 committed_after=67 appended=52 continued=yes transcript_present=yes code=0
```

DOCX parsed by me (`zipfile` + `ElementTree`): zip test clean, 5 entries, all parts XML-valid.

```text
[0] style=Title bold=True len=19  '知了 2026-12-29 02:09'      <- title is the clock, not ASR
[1] len=5   '不一样的网'
[2] len=43  "What's love dad and OK where when the lunch"
[3] len=7   'Of feed'
[4] len=147 '这样的watch I think she Marc the Def the end of off friend OK where …'
exact duplicates: 0   prefix pairs: []   HTML <title> matches the DOCX title
```

| Finding raised in rev 2 | Status at this hash |
|---|---|
| Continuity counter used the per-session `Speech.results()` | **FIXED** — text comparison, `appended=52` on a real append |
| Duplicate prose across paragraphs (newline-joined base + ASR wobble) | **FIXED** — 0 exact duplicates, 0 prefix pairs in my artifact |
| Title was the first recognizer sentence | **FIXED** — `知了 2026-12-29 02:09`, bold `Title` style |
| `lint[unwired_export]` on `app.outcome_of` | **FIXED** — 0 lint findings |

On the implementer's question about internal repetition inside the last paragraph: I checked the ASR
hypotheses in my own log. The repeated fragments (`the end of`, `watch`) come from the recognizer's
own hypothesis for that session — the last four `transcript:` lines before the commit are identical
in that region — not from a commit defect. Both cross-paragraph checks are zero, and within-sentence
de-duplication would corrupt legitimate repetition in speech. Agreed: do not add it to this revision.

### Rev-2 remaining gap (not closeable by script)

The three menu items — 字幕条, 共享屏幕时让对方看到, 导出富文本 — have never been clicked. Both
implementer and verifier are blocked: `open -W` returns -1712 for a UIElement app, System Events is
TCC-blocked (-1743), `AXIsProcessTrusted=0`, and LLDB attach hangs on an ad-hoc bundle without
`get-task-allow`. The paths behind the items did run (export wrote real files in four runs, the
privacy line prints at startup, the bar frame is read back from a real window), so they are
source-verified; menu → Blood is unverified and needs one person to click each item once.

### Two independent runs agree on the rev-2 properties

The implementer's run and mine used different audio and different run lengths, and agree on the
shape. That agreement is stronger evidence than either run alone.

| Property | Verifier run (`--selftest 45 --force-end-after=12`) | Implementer run (`--selftest 40 --force-end-after=10`) |
|---|---|---|
| sessions / restarts / segments | 6 / 1 / 4 | 3 / 1 / 1 |
| forced-end delta | 3 (`restarted=yes`) | 2 (`restarted=yes`) |
| `committed_before → after`, `appended` | 15 → 67, `appended=52`, `continued=yes` | 0 → 148, `appended=148`, `continued=yes` |
| DOCX body paragraphs | 6 | 3 |
| exact duplicate paragraphs | 0 | 0 |
| prefix pairs | 0 | 0 |
| title | `知了 2026-12-29 02:09`, bold `Title` | `知了 2026-12-29 02:08`, bold `Title` |
| HTML `<title>` matches DOCX | yes | yes |

Both runs: `audio PASS signal=PASS permission=allowed`, `speech PASS authorization=authorized`,
`privacy panel=hidden subtitle=hidden captures=off`, `overlay frame=… w=1400 h=96`, exit 0, no orphan.

### Judgement recorded: no within-sentence de-duplication

I checked the internal repetition in the exported paragraph against my own log: the last four
`transcript:` lines before that commit are identical in the repeated region, so the repetition is in
the recognizer's own hypothesis, not in the commit path. Both cross-paragraph checks are zero.
Agreed with the implementer: do **not** add within-sentence de-duplication — it would corrupt
legitimate repeated speech ("very very good", "对对对", a repeated figure in a meeting).

### Note on the child reports' snapshots

The four child reports under `verify/rev2/` are snapshots of the trees they measured, not statements
about the final tree. Mapping, so nobody reads an old hash as current:

| Child report | Hash it measured | Status |
|---|---|---|
| `verify/rev2/gate/FINDINGS.md` | `55bd1c68` (137 tests) | superseded by `0254e404` (159 tests); my own gate re-run is the current one |
| `verify/rev2/static/RESULT.md` | `d8b25d48` (137 tests) | superseded; its forced-end WEAK flag was correct then and is closed now |
| `verify/rev2/launch/RESULT.md` | rev-2 tree as it stood | its observations agree with my final run |
| `verify/rev2/export/RESULT.md` | `55bd1c68` | its FAIL on duplicate/title is fixed at `0254e404` |

**This file (§12) is the current rev-2 verdict.** Scratch is empty
(`/Users/wendic/.amp/in/rev2-broken/`, `/Users/wendic/.amp/in/rev2-export/`), no app process remains,
and the final tree hash was stable across the gate run and afterwards.

### Rev-2 launch child's independent evidence (T-01a2bda5-f53e-7592-b36e-4423cc67407b)

Its project digest `6415904f…` is its own hash method over the same tree; the canonical project hash
is `0254e404` and the tree was unchanged when I checked. Budget used: 4 selftest launches (2 void)
plus 1 GUI launch.

**Subtitle bar — strongest evidence of the revision.** From a GUI launch, sampled 34 times through
`CGWindowListCopyWindowInfo`: WindowServer window `wid 37347`, **layer 25**, `1400x96` at
`+324+921`, alpha 1.0, onscreen, bottom-centre, present in **all 34 samples**. That geometry matches
`native/overlay.m`'s own formula exactly, so the bar is a real window at status level in the right
place, not a drawing inside the panel.

**Never takes focus.** Over 16 samples the front application stayed `loginwindow`; the app's own
windows were panel layer 3 `420x360`, status item `32x24`, and no layer-0 window. That is direct
evidence for the non-activating, click-through requirement.

**Continuity arithmetic.** `r2-forceend-3` (exit 0, 79.6 s): `session_before=3 session_after=10
delta=7 restarted=yes segments=8 restarts=1 committed_before=14 committed_after=141 appended=127
continued=yes` — grew by exactly `appended=127`, and `restarts=1` for one forced end.

Caveats it recorded, which I accept:
- Per-boundary `segment boundary n=… at=…ms` lines are NOT observable from a selftest run:
  `close_segment` logs through `append_log` into `s.log`, which only the GUI flushes. Segmentation is
  therefore evidenced by the `segments=` counter (8 in its run, 4 in mine), not by per-boundary lines.
- Backoff 2/4/8/16/30 is UNVERIFIED-BY-LAUNCH; it is covered by unit tests and mutation (see the
  static child's section).
- `NSWindowSharingNone` is UNVERIFIED-BY-LAUNCH: `CGWindowList` does not expose `sharingType`.
  Source-level only (`native/overlay.m:219`).
- `delta` is **not** a restart count. Its run had `delta=7` with `segments=8 restarts=1`; reading
  `delta` as restarts would overstate them. The line prints `restarts=` separately for this reason,
  and my own runs agree (`delta=3 segments=4 restarts=1`, `delta=5 segments=6 restarts=1`).

**`~/Documents` enumeration hangs on this machine — confirmed, and my first check of it was wrong.**
The child reported a selftest stall before `selftest end` when exporting into `~/Documents/知了` (one
run killed at 195 s) and said `ls ~/Documents` did not return within 20 s. I first called that
unreproduced; that conclusion was invalid because macOS has no `timeout(1)`, so my `timeout 5 ls` never
ran and returned `rc=127` in 2 ms, which I misread as a fast success. Re-measured properly:

| Probe | Result |
|---|---|
| `stat ~/Documents` | 0.006 s |
| `os.listdir("/Users/wendic/cicada-blood")` | 17 entries, 0.000 s |
| `os.listdir("~/Documents")` | **hung past 25 s, killed** (repeated) |
| `os.listdir("~/Documents/知了")` | 2 entries, 0.000 s |

So it is the **enumeration of `~/Documents` itself** that blocks, not access to the `知了`
subdirectory. That is consistent with the child's 195 s stall and with a Files-provider / TCC
enumeration stall rather than anything in the app. It is an environment symptom, not a defect, and it
does not imply a code change. What remains genuinely unexercised on both sides is a **real launch
exporting to the default destination**: every run of mine set `CICADA_EXPORT_DIR`, and the child's
default-destination run is the one that stalled.

### Correction to the verifier's own record

My first response to the `~/Documents` stall claim was wrong and is corrected above. I used
`timeout 5 ls ~/Documents` and saw it return in 2 ms with `rc=127`; macOS has no `timeout(1)`, so the
`ls` never executed and I read a command-not-found as a fast success. The child's report was right
and mine was the error. The corrected measurement is in the section above:
`os.listdir("~/Documents")` hangs past 25 s while `os.listdir("~/Documents/知了")` returns in 0 ms.

This is recorded because it is the same failure mode this verification keeps catching in the app — a
check that reports success without having observed anything. A verifier that misreads `rc=127` as a
pass is no better than a selftest that prints PASS on a silent tap.

### Rev-2 final unverified list (complete)

Everything below was never observed by anyone; none of it blocks acceptance, and each is recorded so
it is not mistaken for tested.

| Item | Why unverified |
|---|---|
| Natural Apple 203/1101 expiry causing a restart | Only a **forced** end (`--force-end-after`) was ever exercised, on both sides. Labelled "forced end" everywhere; never claimed as an expiry |
| Backoff sequence 2/4/8/16/30 in a live run | Unit-tested and mutation-killed; not observable in a bounded run because a natural expiry did not occur |
| Per-boundary `segment boundary n=… at=…ms` lines | `close_segment` logs through `append_log` into `s.log`, which only the GUI flushes — the lines cannot appear in a selftest run. Segmentation rests on the `segments=` counter (8 in the launch child's run, 4 and 6 in mine) |
| `NSWindowSharingNone` actually honoured by the window server | `CGWindowList` does not expose `sharingType`; source-only (`native/overlay.m:219`) |
| 字幕条 menu toggle | Never clicked. `open -W` -1712, System Events -1743, `AXIsProcessTrusted=0`, LLDB attach hangs without `get-task-allow` |
| 共享屏幕时让对方看到 menu toggle | Same. The privacy default is observed at startup; the toggle is source-verified only |
| 导出富文本 menu item | Same. The export path ran in every selftest and wrote real files; the menu entry itself was never clicked |
| Export to the default `~/Documents/知了` destination | Every run on both sides set `CICADA_EXPORT_DIR`; the one default-destination run stalled before reaching its export line. `os.listdir("~/Documents/知了")` returns in 0 ms, so the target is reachable — the blocked operation is enumeration of the parent `~/Documents`, which hangs past 25 s on this machine |
| Panel and menu contents read at runtime | Accessibility and Apple Events both TCC-blocked for the verifier session |
| Native shims under fault injection | No mutation or fault harness for `audio.m`, `speech.m`, `overlay.m`, `mac_host.m` |
| A killed export leaving `….docx.part` | Known bounded cost of the atomic-write pattern; no sweep, agreed no code change after ACCEPT |

### Final state

- Tree `0254e404ae16b43d02adf3008bd6954c941822f64ba98fa8dfb7fa18dd609714` (19 files), binary
  `dc5e5ef927ba6ec459c0099b83e55eff5179ef0b6267cb08f0cb17bd41e6e305`, unchanged since the gate run.
- Gates: check 0, lint 0, build 0, `BLOOD_NO_VERDICT_CACHE=1` test 159/159, bundle 0, codesign 0,
  designated requirement `identifier "com.wquguru.cicada.blood"`, plutil OK.
- 0 app processes, no harness or audio process, both scratch roots empty.
- Verdict: **ACCEPT** for rev 2, on this report plus the reviewer's.

### Scope note: the subtitle bar is absent when idle, by design

Not a gap — a deliberate gate worth recording so a future reader does not read "no bar" as a defect.
`main.blood:1592-1601`: `bar_should_show(s.phase, s.subtitle_visible)` decides, and out of `Listening`
(or when the menu hid it) the bar is hidden and its text cleared, with the comment "nothing may stay
over the video". So an idle GUI correctly shows no bar; the launch child observed it in a
`--selftest` run, which enters `Listening`.

The same code reads the state back instead of assuming it: `c.bar_shown = Overlay.visible() == 1u64`,
and a refused show is logged as `bar show refused by the window server` rather than claimed. That is
the same discipline this revision kept demanding elsewhere.

### Subtitle bar: three independent sources agree

The launch child moved "the bar was really up" out of its unverified list after noticing the selftest
line is conditional. I checked the code and the corroboration is stronger than either of us first
wrote — and its line reference was wrong, so here is the corrected chain:

1. `main.blood:1604-1610` — `Overlay.show()` is followed by `c.bar_shown = Overlay.visible() == 1u64`.
   The app reads the window server back rather than assuming the order landed, and logs
   `bar show refused by the window server` if it did not.
2. `main.blood:862-866` — the frame line is emitted **only when `bar_shown_now` is true**; otherwise
   the run prints `overlay frame=none reason=bar-not-shown`. So the presence of
   `overlay frame=x=324 y=135 w=1400 h=96` is itself a claim that the window was up.
3. `main.blood:1246-1258` — the numbers come from `Overlay.frame(mut out)`, read back from the native
   window, and `n < 4` produces `overlay frame=none reason=no-window`. Blood never recomputes the
   geometry, so the values cannot be a constant the code invented.
4. The launch child's `CGWindowListCopyWindowInfo` probe — a separate process, reading the window
   server directly — saw `wid 37347`, layer 25, `1400x96` at `+324+921`, onscreen, in all 34 samples.

So the app's line, the native read-back behind it, and an independent probe agree. That is not the
app asserting something and the verifier believing it; the verifier's own instrument saw the window.
Recorded as PASS on that basis.

### Closure

Rev 2 is closed on both sides. The verifier's and the launch child's unverified lists match item for
item, and the subtitle bar is recorded as PASS on three independent sources rather than on the app's
word.

Final integrity check at closure:

| Check | Result |
|---|---|
| Project tree | `0254e404ae16b43d02adf3008bd6954c941822f64ba98fa8dfb7fa18dd609714`, unchanged since the gate run |
| Binary | `dc5e5ef927ba6ec459c0099b83e55eff5179ef0b6267cb08f0cb17bd41e6e305` |
| Gates | check 0, lint 0, build 0, `BLOOD_NO_VERDICT_CACHE=1` test 159/159, bundle 0, codesign 0, plutil OK |
| App processes | 0 |
| Harness / audio processes | 0 |
| Scratch roots | `rev2-broken` 0 files, `rev2-export` 0 files |
| Evidence documents | `verify/REPORT.md` 891 lines; `rev2/{gate,static,launch,export}` 263 + 247 + 119 + 302 lines |

**The most useful outcome of this revision is not a defect count.** Three separate times a check
reported success without having observed anything: the continuity counter compared a per-session
reset value (`66 == 66 → continued=yes`), the export compared against a newline-joined base and
duplicated prose, and — on the verification side — I read `rc=127` from a missing `timeout(1)` as a
fast success and called a real hang unreproducible. Each was caught by looking at the artifact rather
than the assertion. That is the practice this record is meant to carry forward.

Verdict: **ACCEPT** for rev 2, on this report plus the reviewer's.

### Closing note: luck is not method

The launch child's own summary of its reference error is the sharpest thing either of us wrote this
revision, and it belongs in the record:

> The reason it did not become a wrong finding is only that the conclusion was independently true —
> which is luck, not method. Re-reading the source before citing is the fix.

That applies to all three instances above. My `rc=127` case did not become a wrong finding either, and
only because a second measurement happened to catch it; had the hang been intermittent in my favour,
"unreproduced" would have gone into the record as fact. The app's `66 == 66` case did not become a
wrong finding in the user's hands only because the forced-end run happened to produce equal-length
text.

So the rule this revision earns is narrower than "verify things": **a check must compare the artifact
against the claim, not the claim against itself.** A counter that resets cannot prove continuity, a
length that matches cannot prove nothing was appended, a command that never ran cannot prove a path is
fast, and a line number cited from memory cannot prove what the code does. In each case the fix was to
go and look at the thing itself.

### Fourth instance of the pattern — and it was in a verdict we both called PASS

The launch child applied the rule to its own row 1b and it failed. I checked the code and it is right:

```
main.blood:778  … committed_before=${committed_before.len()} …
main.blood:885  … committed_before=${committed_before.len()} committed_after=${committed_after.len()}
                   appended=${appended} continued=${yes_no(transcript_continued)} …
```

Every continuity field is a **length**. `rg 'committed=' main.blood` finds no line that prints the
committed text. So a bounded run cannot be compared against the claim "the old text was not appended
again" — the artifact the claim is about is never emitted. `appended=127` matching `after - before` is
arithmetic, and arithmetic is exactly what the old `66 == 66 → continued=yes` counter also satisfied.

Therefore, corrected in this report:

| Row | Was | Now |
|---|---|---|
| Restart happens on the forced end | PASS | **PASS** (arithmetic only) |
| Transcript continuity — no duplicate or re-appended text | PASS | **PASS, artifact-checked** — the exported DOCX contains `committed_before`'s 14 bytes exactly once (see "Fifth correction"). Unverified only for runs with no completed export |
| Duplicate prose in the exported document | PASS | **PASS** — this one *is* artifact-checked: the DOCX paragraphs were parsed and compared, 0 exact duplicates, 0 prefix pairs, on two independent runs |

The distinction matters and is the whole point: **the exported document is checkable because we parsed
it; the committed transcript is not, because the run never prints it.** Continuity now rests on the
unit tests and the mutation evidence for `transcript_continued` / `session_changed` / the `ends_with`
guard — not on any launch.

This is the fourth instance of the pattern and the most instructive one, because it was inside a green
verdict in the launch evidence, not in a defect hunt. The rule did not just find bugs in the app; it
found an overclaim in the verification. Unverified list is now eleven items.

### Fifth correction — the export *is* the committed transcript, so continuity is checkable

The launch child applied my own contrast back at me and it was right, so this reverses part of the
"Fourth instance" section above.

Its run 3 export exists (`runs/r2-forceend-3/export/知了-20261228-181057.docx`, sha256 `24de255ad935…`,
3861 bytes, written 02:10 in the same run). I re-parsed it myself rather than taking the claim:

```
paragraphs: 8 (title + 7 body), body bytes: 326
first two body paragraphs: 'Come lang\nSiri'  -> 14 UTF-8 bytes
app line: committed_before=14 committed_after=141 appended=127
occurrences of 'Come lang\nSiri' in body: 1
paragraphs appearing more than once: []
```

So the pre-boundary committed text is present **exactly once** in the exported document. That is an
artifact compared against the claim — the very test I said was impossible. My contrast was wrong in
one direction: the export *is* the committed transcript at export time, so parsing it is how
continuity gets checked.

Corrected verdict:

| Claim | Verdict |
|---|---|
| Transcript continuity — no duplicate or re-appended pre-boundary text | **PASS**, on the exported DOCX (parsed twice, independently): `committed_before`'s 14 bytes appear once, no paragraph repeats |
| Whole document equals the final committed string | **Not claimed and not true** — the export is 326 bytes against `committed_after=141`, so it also contains text from after the run's last measurement |
| Continuity for a run with no completed export | **Unverified** — that is the residual gap, not continuity in general |

The narrow rule this leaves: a length proves nothing, but the exported document is a real artifact and
comparing it against `committed_before` does prove the pre-boundary text was not re-appended. One
repeated 21-character substring exists inside a body paragraph (" Marc the Def the end"), and the child
attributed it to the looped 8.7 s sample with different surrounding words on each side; I did not find a
paragraph-level repeat, and within-sentence repetition was already ruled out as legitimate speech.

This is the fifth revision of this row and the first that moved upward on evidence rather than being
withdrawn. It is worth recording that the rule cut both ways: applied honestly it withdrew a PASS, and
applied again it restored one with an artifact behind it.

### Re-checkable provenance for the judged run

The continuity PASS is not a claim on trust — the launch child kept a complete artifact set under
`verify/rev2/launch/runs/r2-forceend-3/`, and I verified the files are there:

| File | Size | Purpose |
|---|---|---|
| `command.txt` | 590 B | the exact invocation |
| `project_hash.txt` | 250 B | the tree it ran against |
| `app_stdout.txt` / `app_stderr.txt` | 11 KB / 136 KB | raw app output |
| `record.json` | 192 KB | the run record |
| `samples.json` | 34 KB | the window samples (34, for the bar) |
| `selftest_log.txt` | 8 KB | the selftest log |
| `export/知了-20261228-181057.docx` | 3861 B | the artifact the continuity claim rests on |
| `export/…html` | 1194 B | HTML twin |
| `export_parse.txt` | 748 B | DOCX sha256 + paragraph comparison |

Anyone can re-parse the same DOCX and repeat the comparison: `committed_before`'s 14 bytes appear
exactly once in the 326-byte body, no paragraph repeats. That is the difference between this row and a
row that says "the app printed continued=yes".

### Why the rule has to cut both ways

The launch child's closing observation, recorded because it is the failure mode a cautious verifier is
most likely to ship: a rule that only subtracts would have left a real finding marked unverified
forever. That is its own kind of false statement — just in the safe direction, where nobody catches it.

Applied once, the rule withdrew a PASS that rested on arithmetic. Applied again, it restored that PASS
on an artifact. Both moves were required for the record to be true.

---

## 13. Meeting records on disk (new work, in progress)

Requested by the user after rev 2: **persist meetings to disk**, the largest remaining data gap. Today
the transcript lives only in memory; quitting loses it.

Reference format (`/Users/wendic/cicada-src/Sources/Cicada/SessionStore.swift`):

- One folder per meeting: `~/Library/Application Support/LiveSubs/Sessions/<id>/`
- `session.json` — `Session { id, title, startedAt, endedAt, lines[], hasAudio }`, each line
  `TranscriptLine { id, t, speaker, src, dst?, srcLang, dstLang, voice?, via?, fixes? }`
- `system.m4a` (what the Mac played) and `mic.m4a` (what you said)
- JSON encoded with `.iso8601` dates, `.prettyPrinted`, `.sortedKeys`, atomic write
- Saves throttled to at most one per meeting per 1.5 s, a pending save writes the latest state
- Audio written as an **ADTS `.aac` partial** and rewrapped to `.m4a` on a clean stop, so a killed app
  still leaves a playable file
- Default title `会议 M月D日 HH:mm` (zh_CN locale)

Scope for this prototype: `system.m4a` only. There is no microphone path in Blood, so `mic.m4a` is out
of scope and must not be faked.

Work split (one writer per file):

| Child | Owns | Status |
|---|---|---|
| `T-01a2bf32-2314-7392-aeea-a0f3c7bda8ae` | `record.blood`, `record_tests.blood` — model, JSON, path helpers, round-trip tests | in progress |
| `T-01a2bf32-2ca9-7402-a8f4-37494ca3f29e` | `native/record.m`, `native.blood` — ADTS writer, crash-safe partial, rewrap, error strings | in progress |
| `T-01a2bf32-63dc-7059-a8d4-92b7263ca4f3` | `main.blood`, `main_tests.blood`, `package.blood`, `native/audio.m` — lifecycle wiring, throttled save, selftest line | in progress |

Acceptance for this work: `blood check`/`lint`/`test`/`build`/`bundle.sh` exit 0 with no regression in
the rev-1/rev-2 tests; a `--selftest` run with `--record-dir` leaves a real folder containing
`session.json` whose lines match what the run printed, plus a `system.m4a` (or `.aac`) that `afinfo`
reads with a plausible duration; a killed run leaves a readable `.aac`; failures are logged, never
reported as success.

### Record: native audio layer verified independently (before integration)

`native/record.m` is good. I tested it with a throwaway harness in `/tmp` (deleted afterwards) that
links the file directly, feeds a 440 Hz sine, and checks the output with `afinfo`:

| Check | Result |
|---|---|
| `clang -fobjc-arc -std=c23 -c native/record.m` | clean, no warnings |
| Exports | `cicada_record_start` / `write` / `stop` / `finish` / `bytes` / `frames` / `last_error` — all 7 present |
| Clean path (stop + finish) | `system.m4a`; `afinfo`: `m4af`, `1 ch, 48000 Hz, aac`, duration **2.153 s** |
| Crash path (frames written, no stop/finish) | leaves `system.aac`; `afinfo`: `adts`, `1 ch, 48000 Hz, aac`, duration **2.899 s** |

The crash-safety property the original has — a killed app still leaves a playable file — holds: the
partial is ADTS, readable up to its last packet, and only becomes `.m4a` on a clean finish. The
recording was made from a synthetic sine, not from the real tap, so "the tap feeds the writer" is the
integrator's to prove, not this test's.

### Record: model layer, and a trap worth recording

`record.blood` matched Swift's field names exactly via `@std.Json(rename:)` — `srcLang`, `dstLang`,
`startedAt`, `endedAt`, `hasAudio` — with optional fields under `omit_empty`, and `std.time.parse_rfc3339`
used for the RFC 3339 dates Swift's `.iso8601` strategy writes. Nine record tests passed at 08:39.

Then it regressed: an edit after that point left `record.blood:126` with `w.field::<Vec<LineFix>>(…)`,
which Blood refuses ("type arguments follow the name directly"). Routed to the owner.

**The trap:** during that broken state `blood check` printed a `[load] rejected syntax_error` block and
still exited **0**. I had read `check=0` a few minutes earlier and nearly recorded the tree as green.
The lesson is the one from rev 2, again: read the output, not the exit code — a gate that returns 0
while refusing a file would pass any CI that only checks `$?`. Worth raising with the implementer as
a toolchain issue, and worth every future gate printing the refusal count rather than relying on rc.

### Record: first real run — the record is correct, the read-back lied

One bounded launch (`--selftest 20 --record-dir=/tmp/recv/sessions` with audio) produced a real
meeting. The artifact is exactly what the scope asked for:

```
/tmp/recv/sessions/7f556eb9-5d95-4296-9714-70a6aa5a0c66/
  session.json  391 B  — json.loads OK; keys endedAt, hasAudio, id, lines, startedAt, title
                         lines=1, endedAt="2026-12-29T00:57:45Z", hasAudio=true,
                         title="会议 12月29日 08:57"
                         line: src="不一样的lunching" speaker="them" srcLang="zh-CN" t=2.91
  system.m4a    83,552 B — afinfo: m4af, 1 ch, 48000 Hz, aac, duration 21.31 s
```

The app's own selftest line said `json=FAIL audio=FAIL` for that folder.

**My first diagnosis was wrong, and the record owner caught it.** I claimed the read-back passed the
meeting folder to `Record.session_json(root, id)`, producing `<root>/<id>/<id>/…`. It does not:
`main.blood` uses its own `session_json_path(record_folder)` / `system_audio_path(record_folder)`
(`main.blood:520/523`), which join the id exactly once and are correct. I had asserted `Record.*` was
called from production without running `rg` to check — the same error this revision keeps punishing.

So the paths were right and the check still failed. The four conditions at `main.blood:1229-1236` are
`parsed.id == record_id`, `parsed.lines.len() == recorded_lines`, `!parsed.title.is_empty()`,
`parsed.ended_at.is_some()`. The file on disk satisfies all four when read afterwards, so at least one
was false **at the moment the check ran** — an ordering bug (line count or `ended_at` sampled before the
final save), not a path bug. Routed for a diagnostic run that prints the four booleans.

**Layout duplication ruled out at the same time:** `main.blood` will use `Record.session_json(root, id)`
and `Record.system_audio(root, id)` and drop its three local helpers. Both files are `namespace app`, so
main.blood already imports `SESSION_JSON` / `SYSTEM_AUDIO` from `record.blood` while rebuilding the join
— half-dependence is how the id got joined twice twice already. With the duplicates gone, record.blood's
two `unwired_export` warnings clear honestly and lint reaches 0 with no allow entry.

**Why it is worse than a cosmetic FAIL:** the read-back exists to stop the app claiming success it did
not observe. Inverted, it reports failure on a good record — a verifier trusting it would file a bug
against working code, and a user reading the log would believe their meeting was not saved. The
artifact and the claim disagreed in the safe direction this time, which is exactly why the rule has to
be "compare the artifact", not "trust the self-report".

### Record: end-to-end verified on a real run (final)

Tree after the fix. Gates: `blood check` ok, **`blood lint` 0 findings**, `blood test` **177/177**,
`blood build` 0, `scripts/bundle.sh` 0, `codesign --verify --deep --strict` 0.

Real launch with real audio:

```
CICADA_EXPORT_DIR=/tmp/recv3/exp open -W -n -a build/CicadaBlood.app \
  --args --selftest 18 --record-dir=/tmp/recv3/sessions
```
`open -W` rc 0, no orphan. The app printed:

```
record dir=/tmp/recv3/sessions/1d3b51c6-… lines=1 bytes=75481 json=PASS audio=PASS
```

And the artifact matches the claim, checked by me with `json.loads` and `afinfo`:

```
session.json
  keys: endedAt, hasAudio, id, lines, startedAt, title      (exactly Swift's shape)
  id:    1d3b51c6-b30f-4a44-a4ab-39f2f6101523
  title: 会议 12月29日 09:17                                 (real zh_CN formatting)
  startedAt: 2026-12-29T01:17:29Z   endedAt: 2026-12-29T01:17:49Z   (RFC 3339)
  hasAudio: true
  lines: 1  →  t=7.767, speaker=them, srcLang=zh-CN,
               src="Where we you the lunch I think fucking show March third Def the sun shine of off fried fate"
system.m4a
  m4af, 1 ch, 48000 Hz, aac, duration 19.56 s
```

So: a real tap fed a real encoder, the meeting closed on shutdown, the JSON parses with the Mac app's
field names, and the audio is playable. The `json=PASS audio=PASS` read-back now agrees with the
artifact instead of contradicting it.

**A hang I caused, and a diagnosis I got wrong.** My first attempt at this run omitted
`CICADA_EXPORT_DIR`, so the export fell back to `~/Documents/知了`. The app stalled 13 minutes after
writing a complete, correct record and had to be killed; a `知了-20261229-010347.docx.part` (3289 B) was
left behind. Re-running with `CICADA_EXPORT_DIR` set finished in ~20 s.

I first wrote that "the default export path hangs because it enumerates `~/Documents`". **That is
wrong**, and the record owner disproved it with three separate measurements:

| Claim | Verified? |
|---|---|
| `export.blood` / `main.blood` enumerate a directory | **No** — `rg 'Fs.list\|read_dir\|DirEntry'` finds nothing; `write_export` is `make_dir_all` + two `write`s + `rename`s (`export.blood:381`) |
| Writing and renaming inside `~/Documents/知了` is fast | **Yes** — I measured a `.part` write at 0.000 s and a rename at 0.000 s |
| `os.listdir("~/Documents/知了")` and `os.open("~/Documents/知了")` are fast | **Yes** — both 0.000 s, 3 entries |
| `os.open("~/Documents")` **hangs** | **Yes** — reproduced by me; blocked past 15 s, process killed |

So the blocking operation is opening/enumerating `~/Documents` itself, while `stat` and file writes
*inside* its `知了` child are instant. The export path does not do that operation, so **the export is not
the cause and a timeout there would only mask it.** What I cannot yet say is which call inside the
export touched `~/Documents` — `write_export` alone returns in about a second when run directly, so the
stall landed on some adjacent directory operation. That is an environment defect on this machine
(a file-provider / security-agent / Finder hook on `~/Documents`), outside the app and outside this
feature, and it needs an owner with launch budget to chase, not a code change on this evidence.

### Record feature: final state

| Gate | Result |
|---|---|
| `blood check` | `ok: check` |
| `blood lint` | `ok: 0 lint findings` |
| `blood test` | 177/177 passed, 0 failed, 0 refused (159 before this feature) |
| `blood build` | 0 |
| `scripts/bundle.sh` | 0 |
| `codesign --verify --deep --strict` | 0 |
| record symbols in the app binary | 7 (`start`/`write`/`stop`/`finish`/`bytes`/`frames`/`last_error`) |

Project tree `93d0029f21f587b690e73e9b668031644509cc29ad8a8a4d71dd3b6d19fb828b` (22 files),
0 app processes.

**What the feature does now:** pressing 开始听 opens a meeting folder
`<root>/<uuid>/` containing `session.json` and `system.m4a`; each final transcript line is appended with
its offset in seconds; on stop or quit the meeting is closed, `endedAt` written, and the ADTS partial
rewrapped to `.m4a`. Root defaults to `~/Library/Application Support/LiveSubs/Sessions` (the Mac app's
folder) and honours `--record-dir=` / `CICADA_RECORD_DIR`. A killed run leaves a readable `.aac`.

**Verified by a real run** (`--selftest 18 --record-dir=…`, real audio): `json=PASS audio=PASS`, and the
artifact independently parsed — correct keys, RFC 3339 dates, `hasAudio`, a timed line, 19.56 s of
playable AAC.

**Not covered:**
- The GUI Start/Stop path was exercised only through `--selftest`, not by clicking the panel button.
- A real rewrap of a long meeting (my run was 18 s; the 120 s export-session timeout was never
  approached).
- `mic.m4a` does not exist: this prototype has no microphone, and `Record.mic_audio` was deleted rather
  than faked.
- A stall at the end of a run when `CICADA_EXPORT_DIR` is unset was observed once (13 min, killed).
  Cause is an environment defect: `os.open("~/Documents")` hangs on this machine while `stat` and
  writes inside `~/Documents/知了` are instant. The export path does not enumerate, so this is **not**
  an export bug; it needs an owner with launch budget to identify the blocking directory operation.

### Final closure (record feature)

Re-verified independently, after the integrator stood down and with no source file touched since
09:02:

| Gate | Result |
|---|---|
| `blood check` | `ok: check` |
| `blood lint` | `ok: 0 lint findings` (no allow entry) |
| `blood test` | 177 picked / 177 passed / 0 failed / 0 refused |
| App processes | 0 |
| `~/Documents/知了` | only the two legitimate files from 01:34; the `.part` from my stalled run deleted |
| Project scratch | no `zz_*` files; `/Users/wendic/.amp/in/rev2-{broken,export}` emptied and removed |

Source mtimes confirm the tested tree: `main.blood` 09:01:57, `main_tests.blood` 09:02:09,
`package.blood` 08:42:42, `native/audio.m` 08:42:50, `record.blood` 08:58:51, `native/record.m`
08:38:51 — all older than the gate run, so the green numbers describe the delivered code.

**Delivered:** recording wired into Start / `pump_live` / Stop / shutdown; the Mac app's folder layout
and JSON field names; `session.json` + `system.m4a`; `hasAudio` read from the file that exists; a
read-back that reports what is on disk rather than what was intended; the 1.5 s save throttle as a pure
tested function; 18 new tests including the double-join regression.

**Carried forward, unresolved:** `os.open("~/Documents")` hangs on this machine while `stat` and writes
inside `~/Documents/知了` are instant. Reproducible in one line with no app launch, so it needs a shell
on this machine rather than a launch budget. It is not an export bug and no timeout belongs in the
export on this evidence.

---

## 14. Revision 3 (in progress)

Scope: `/Users/wendic/.amp/in/blood-ref/SCOPE-REV3.md`.

1. **Quiet-room bug** (user-reported "一直出错"): a silent room loops endAudio → Apple 203 → restart.
2. **Subtitle bar hover/move/resize**: interactive on hover, drag to move, resize with font 18–48 pt,
   snap near screen centre, click-through restored when the pointer leaves.
3. **System audio recorded by default**: panel indicator, 打开录制文件夹 menu item, `session.json`
   lines matching the transcript, playable `m4a`.

Starting tree (not the rev-2 accepted set — this is the record-feature tree):
`main.blood 0a850863`, `native/audio.m aeb90bd7`, `record.blood 671fb565`, `native/record.m 6350f036`,
`logic.blood bd5a8f3a`, `native/overlay.m c06ee166`, `native/mac_host.m 8387549b`,
`native/speech.m c37664f1`, `package.blood 4f6058c0`, `scripts/bundle.sh 16c52d14`.

### The bug, captured before rev 3 started

I preserved the user's before-state log at `verify/rev3/before/cicada-blood.log.bug`
(sha256 `b5c9dfa264807a95689a7e6f26081fd94f74d8694ed21c8fe45632e96db959d0`), because `/tmp` gets
overwritten by every run. Counts from it, matching the report exactly:

| Pattern | Count |
|---|---|
| `segment boundary` | **31** |
| `speech error=203 text=Retry` | **31** |
| `speech restarted session=` | **31** |
| `transcript:` | **0** |

The first cycle, verbatim:

```
segment boundary n=1 at=711ms
speech error=203 text=Retry
speech restarted session=2
segment boundary n=2 at=700ms
speech error=203 text=Retry
speech restarted session=3
```

The meeting record from that run
(`~/Library/Application Support/LiveSubs/Sessions/f1bdd251-b997-4267-8243-a005e4e83831/`):

```json
{ "endedAt": "2026-12-29T01:43:46Z", "hasAudio": true,
  "id": "f1bdd251-b997-4267-8243-a005e4e83831", "lines": [],
  "startedAt": "2026-12-29T01:42:20Z", "title": "会议 12月29日 09:42" }
```
`system.m4a`: `1 ch, 48000 Hz, aac`, duration 62.63 s.

So the record side already behaved correctly for a silent run (0 lines, playable audio); the defect is
entirely in the segment/restart loop.

**Root cause, read in source before rev 3:**
`logic.blood:273 segment_closed(silence_ms, segment_ms, rms)` returns true for any quiet 700 ms —
`if segment_ms >= SEGMENT_CAP_MS { return true }` then `quiet && silence_ms >= SEGMENT_PAUSE_MS` — with
no notion of whether the segment produced text. `main.blood:1689 close_segment` then calls
`Speech.end_audio()`, Apple returns 203 for a session with zero results, and the restart path treats 203
as an expiry, so a quiet room loops forever.

### Work split

| Child | Owns | Launch budget |
|---|---|---|
| `T-01a2bf79-e991-7129-a203-1284e1aec600` | quiet-room bug + record integrity | ≤3 selftest runs (one silent ~60-70 s, one with audio ~30 s) |
| `T-01a2bf79-f231-77b8-90cd-c7a8d97c842d` | bar hover/move/resize via CGEvents | 1 GUI launch |
| `T-01a2bf7a-2321-778a-b38f-c079dee0b16a` | gate, recording-default source evidence, mutations | none |

### Rev 3: the hover/resize feature cannot be driven from this session (BLOCKED-BY-TCC)

Proven by the hover child with a control, before rev 3 even landed:

| Probe | Result |
|---|---|
| `CGPreflightPostEventAccess` | **0** |
| `AXIsProcessTrusted` | **0** |
| `CGPreflightScreenCaptureAccess` | **0** |
| `mouse_drive move 700 500` (posted HID event) | cursor stayed at 1070,920 |
| `CGEventPostToPid` | 0 delivered |
| `IOHIDPostEvent` | returns `KERN_SUCCESS` but moves nothing and delivers nothing |
| Control: own sink window with a tracking area | **2 `mouseEntered` + `mouseExited` received from a boundary-crossing warp**; 0 `mouseDown` from a posted click |

The control is what makes this conclusive: window delivery works, so the probe is sound; *posting* is
what TCC denies. `IOHIDPostEvent` returning success while doing nothing is worth naming — a verifier
that checked the return code would have recorded a false positive.

**And the child then corrected its own control, which matters more than the original claim.** It had
attributed "22 `mouseMoved`" to the warp. A rigorous A/B on the sink showed a warp delivers only
boundary crossings — `cross_in` → `entered=1 moves=0`, `within` → nothing at all, `cross_out` →
`exited=1` — so the 22 moves were the **user's hand moving the physical pointer**, sampled drifting
678,662 → 676,662 → 672,758 → 650,730 → 1056,920 with no posting at all. The posting conclusion stands
(a posted click delivered 0 `mouseDown`), but drift must never be counted as evidence again. That is the
same class of error as the rest of this record, caught this time inside the verifier's own control.

No Accessibility-granted helper exists on this machine (no cliclick, Hammerspoon, Karabiner, BTT,
Raycast, Alfred, Keyboard Maestro) and `TCC.db` is unreadable.

**Consequence:** hover-makes-interactive, drag-to-move with edge clamping, and drag-to-resize cannot be
exercised here. They will be recorded as BLOCKED-BY-TCC, not as product failures, and not as passes.

**Ruled out a debug backdoor.** The child asked whether rev 3 could expose a `--drag` hook so a
synthetic delta produces a frame change. No: that would test the app's arithmetic while bypassing the
hard part — hit-testing the bar under a real pointer, hover enter/exit, click-through restoration. A
verifier number bought with a shipped debug hook is the same false success this revision exists to
catch. If such a hook already exists it may be cited only as supplementary evidence.

**What remains measurable without posting:** the bar's resting frame from `CGWindowList` and whether it
lies inside the screen's visible frame (2048x1048+0+79 here); `lsappinfo` staying `UIElement` with the
front app unchanged; a screenshot attempt (likely wallpaper-only given
`CGPreflightScreenCaptureAccess=0`); the font size from a selftest line if rev 3 exports one; and a
cursor *warp* onto the bar — which the control proved does deliver `mouseMoved`/`mouseEntered` — to see
whether the app's own hover state reacts. The warp is the one path that might upgrade "hover works"
from BLOCKED to OBSERVED.

### Rev 3: a false-green found in my own gate harness

The implementer caught a defect in `verify/rev3/gate/poll_until_rev3.sh` — the script my gate child uses
to decide "rev 3 has landed". I reproduced it:

```sh
gate_empty="$( rg -l 'REASON_EMPTY|CICADA_SPEECH_REASON_EMPTY' logic.blood main.blood native/speech.m | wc -l )"
```

`rg -l` lists matching **files** and the script counts them, so `native/speech.m` alone satisfies the
condition — and it already contains `CICADA_SPEECH_REASON_EMPTY` (3 hits). The poller would have
declared rev 3 landed while `main.blood` still called the old 3-arg `segment_closed` and the project did
not compile. Line 32 had the same OR-over-files shape for `segment_has_text`.

**This is the fifth instance of the pattern in this record, and the second one inside verification.**
The shape is identical every time: a condition that something other than the thing under test can
satisfy. A file count proves a file matched, not that the caller was wired; a per-session counter cannot
prove continuity; a length cannot prove nothing was appended; `rc=0` cannot prove `blood check` accepted
the tree (it prints `[load] rejected` and still exits 0 on some paths).

Fixes required of the harness, and they generalise:
1. Require the match in the **caller** (`main.blood`), not in any file in a list.
2. Assert the mapping, not the name — `reason_name` maps 8 to a non-`unknown` word, and a test whose
   name contains `empty` exists.
3. Require `ok: check` in the output, parsed from text, not `$?`.
4. **Prove the detector can say no.** The poller must be run once against the current (incomplete) tree
   and report "not landed". A landing detector never observed to reject is not a detector.

### Rev 3: the gate harness rebuilt, and it can now say no

After the false-green above, the gate child found the same OR-over-files shape in **three more places**
and rebuilt the landing detector as ten ANDed conditions, each checked against the file that must own it:

| Condition | How it is now checked |
|---|---|
| `segment_closed` has the 4-arg signature | declared in `logic.blood` |
| the call site passes 4 args with `has_text` first | `call_site_4arg.py` walks `main.blood`'s arguments with bracket depth (a regex cannot span `silence_ms(s, now)`); proven to return 0 for has_text-second and for 3-arg |
| `REASON_EMPTY` reaches the caller | `grep -q` in `main.blood` specifically |
| `reason_name` maps it to a word | awk over the function body; proven to reject an `unknown` fall-through |
| the empty case is tested | exact test name, after rebuilding the baseline |
| `blood check` accepted the tree | parsed for `^ok: check` **and** rc 0 |

Two subtler errors it caught in its own harness, both worth recording:
- `c_test_empty` was matching a pre-existing rev-2 test ("an empty transcript commits nothing") — a
  substring match masquerading as a new test.
- Its rev-2 baseline had been extracted with a regex that truncated names at ` (`, so pre-existing tests
  looked new. It rebuilt the true baseline by running `blood test --list` on the actual rev-2 tree
  (confirmed 177/177 there) and comparing exact names.

Proof the detector can reject — one line against the current tree:

```
[10:02:47] hash=cfba12e2145f stable=no seg_sig=1 seg_gate=1 call4=0 main_empty=0 reason_map=0
           test_empty=0 test_text=0 check=0 passed=0 failed=0 refused=0
TIMEOUT after 1s without a stable rev-3 tree
```

`seg_sig=1 seg_gate=1` (logic.blood has the new signature and the text gate) but `call4=0 main_empty=0
reason_map=0 check=0` — the caller has not learned it yet, and the project does not compile. That is the
correct answer, and it is the first time in this record a landing detector has been observed saying no.

### Rev 3: bar feature, source-verified (runtime blocked)

Source read against `native/overlay.m` `4f370eb5` (805 lines), every reference re-checked after citing —
the child's first references were 10–40 lines off because the file grew from 792 to 805 while it read,
and it corrected them rather than shipping them.

| Behaviour | Where | What it does |
|---|---|---|
| hover tracking | 424-439 | `NSTrackingMouseEnteredAndExited \| NSTrackingActiveAlways \| NSTrackingInVisibleRect`; `mouseMoved` deliberately unused |
| hover decision | 377-394 | geometric, from the live pointer: inside → `g_hovering=true, ignoresMouseEvents=NO`; outside → `false, YES` unless dragging |
| click-through default | 393 | `YES` at rest; 360 resets every slot on hide/teardown |
| drag vs resize latch | 451-467 | right 10 pt edge / bottom-right 20 pt corner; records press point + stored geometry |
| clamp | 207-219, applied 270 | written back into `g_geometry`, so an off-screen position is never stored |
| resize bounds | 197-202, 476-481 | floor 420, cap `min(1800, visibleW − 16)`, never below 420 |
| font | 482-484 | `round(startFont × width / startWidth)` clamped **18..48**, grows from the top edge |
| height for font | 170-174 | 26 pt → 96 pt, matching the rev-2 recorded height |
| snap + haptic | 493-502, 400 | within 18 pt of visible midX, one haptic per entry |
| persistence | 102-116, 682-694 | one `g_geometry` is the source of truth; hide only `orderOut` + resets hover, never clears geometry |
| never key | 319-320 | `canBecomeKeyWindow` / `canBecomeMainWindow` both `NO` |

**Gap found:** `native/overlay.m:796` exports `cicada_overlay_font`, but
`rg 'overlay font|cicada_overlay_font|overlay_font' main.blood native.blood` returns nothing — the export
is dead code and no `overlay font=` line is printed. The scope requires exactly that line, and on this
machine it is the *only* route to a real 18..48 font value, because posting mouse events is TCC-denied.
Routed to the implementer.

### Rev 3: the coordinate-space trap (caught before it was reported)

The hover child found a false positive waiting to happen, and it is worth recording because it is the
kind of error that survives review by looking plausible.

`--selftest` prints `overlay frame=x=324 y=135 w=1400 h=96` in **AppKit coordinates** (y measured up
from the bottom of the screen). `frame_probe` reads `CGWindowListCopyWindowInfo`, which reports **CG
top-left coordinates**. On this 1152-pt display:

```
y_cg = 1152 − (135 + 96) = 921      →  bar is 1400x96+324+921 in CG terms
```

That is **identical to the rev-2 frame**, which is correct: rev 3 changed interaction, not default
placement. Comparing the two raw numbers without converting makes the bar look like it moved 786 pt.

Also settled in this tree:

| Item | Evidence |
|---|---|
| `--selftest` prints the font | `main.blood:1314` `note("overlay font=${Overlay.font().to_u64()}")` |
| Font clamp constants | `native/overlay.m:74-75` `kCicadaOverlayMinFont = 18.0`, `kCicadaOverlayMaxFont = 48.0` |
| A real font reading | `overlay font=26` from a rev-3 silent selftest. The preserved copy at `verify/rev3/hover/run/selftest-rev3-silent.log` was deleted with the rest of `verify/rev3/` at 10:42-10:44 by another thread; the reading is still quoted here but the artifact no longer exists on disk |
| Bar resting inside the screen | 1400x96+324+921 against visible_cg 2048x1048+0+25 → bottom 1017 vs 1073, 56 pt spare (= `kCicadaOverlayBottom`) |

The child also corrected itself: its earlier claim that main.blood printed no font line was true of the
09:01 tree and false of the 10:08 one. It re-checked rather than restating.

### Rev 3: hover may be observable after all (warp + cursor identity)

The hover child first concluded "hover only flips `ignoresMouseEvents`, no observable side effect" →
BLOCKED-BY-TCC. Reading the source more closely shows two things that change that:

1. **Hover is polled, not event-driven.** `native/overlay.m:325-333` documents two inputs, and the
   second is decisive: *"a 30 Hz NSTimer on the main run loop reading `NSEvent.mouseLocation` … it needs
   no permission. On this host the tracking area delivered nothing in any configuration … The timer is
   therefore not a fallback: it is what makes hover work at all here."* A `CGWarpMouseCursorPosition`
   updates `NSEvent.mouseLocation`, so a warp alone should flip hover within ~33 ms — no event posting.
2. **Hover changes cursor identity.** `resetCursorRects` (`:560-572`) returns early unless
   `g_hovering`, then installs `crosshairCursor` on the corner, `resizeLeftRightCursor` on the edge, and
   `openHandCursor` on the body. `NSCursor.currentSystemCursor` is readable from this session (verified:
   `hot=13,8`), and the hot spot distinguishes the three cursors.

The child had correctly rejected `CGSCurrentCursorSeed` because it counts cursor *updates*, not identity —
`678,662 → 676,662 → 672,758` was the user's hand, not a warp. Cursor **identity** is a different signal
and it is warp-compatible.

So the hover verdict may be upgraded from BLOCKED to OBSERVED without any TCC grant. The child is
testing it during its launch; the honest outcome is whichever the three hot spots show. If they do not
change, B stays BLOCKED with two rejected channels instead of one — and that is a gap in the app's
testability worth recording either way, because a feature whose only evidence is source cannot be
verified by anyone on a machine without Accessibility.

### Rev 3: launch stop — the bar covered the user's screen

The user reported that the subtitle bar was covering their screen while they were working. All app
launches were stopped immediately; every instance on the machine was killed and `afplay` stopped.
Confirmed after: `ps -axo command= | rg "MacOS/CicadaBlood$"` prints nothing.

Two facts that change how this round can be verified:

1. **This host has one display** (`CGGetActiveDisplayList` → count 1), so "test on the second screen"
   was never available. Any GUI evidence had to be taken on the screen the user is using.
2. **The bar is a status-level window at the bottom of the main screen** — by design (`main.blood:2193
   bar_should_show` requires `Phase.Listening`), but a window that appears while the app listens is
   still a window over whatever the user is doing. A verifier launching the app repeatedly to catch it
   is a real cost to the person at the keyboard, not a free probe.

**Standing rule for the rest of this round:** no app launches. Verification continues headless — `blood
check` / `lint` / `test` / `build` / `bundle.sh` / `codesign`, static reading, and mutations. GUI-only
items are recorded as **deferred**, with the reason, not as passes and not as failures.

**A probe assumption that looked like a defect, caught before it was reported.** The hover child's one
launch printed `A FAIL no layer-25 bar`. That is not a regression: a plain GUI launch sits in
`Phase.Idle`, and `bar_should_show` requires `Phase.Listening`, so the bar was correctly absent. Its own
preserved rev-3 selftest log shows `overlay frame=x=324 y=135 w=1400 h=96` and `overlay font=26`, so the
bar does come up in this build — when listening. Because no bar existed at rest, its hover, clamp and
resize checks had no target: those are BLOCKED-BY-TCC *and* untargeted, two independent reasons.

Also confirmed there is **no non-click route into `Listening`** for a GUI launch: the only arguments are
`--selftest`, `--force-end-after=` and `--record-dir=`. With event posting denied by TCC, the GUI
listening path cannot be driven on this host at all.

### Rev 3: `--selftest` is NOT headless — correction to my own instruction

I told the children to continue with "a short `--selftest` that shows no window". **That was wrong**, and
it is the same class of error as everything else in this record: an assertion I did not check.

`--selftest` puts the subtitle bar on screen. Verified in source:
- `main.blood:1163` calls `sync_bar(mut live, mut chrome)` inside the selftest loop.
- `sync_bar` (`main.blood:2268`) shows the bar whenever `bar_should_show(phase, subtitle_visible)`.
- A selftest enters `Phase.Listening`, and `subtitle_visible` defaults to **true** (`logic.blood:98`).
- Therefore every `--selftest` run displays a 1400x96 bar on the main screen.

That is almost certainly the bar the user saw while working. My "headless" framing was not just imprecise;
it authorised more of the thing that was interfering.

**Standing rule for the rest of this round:** no `--selftest`, no `open`, no Popen, no GUI launch. Only
`blood check` / `lint` / `test` / `build`, `scripts/bundle.sh`, `codesign`, `plutil`, static reading, and
mutations on copies. Every GUI- or selftest-dependent item is **DEFERRED** with that reason — not passed,
not failed.

The two runs already completed (silent 75 s, speech 75 s) remain valid evidence and are recorded as
having been taken before the stop.

### Rev 3: Feature 1 static audit (overlay.m `850c5487`, 805 lines)

Audited by reading, no launches. The design is coherent and the arithmetic checks out.

| Concern | Finding |
|---|---|
| Clamp | `overlay_clamp` (`:209-223`) handles every edge and also cuts size when the rect is larger than the visible frame, so the guarantee holds even for a bar wider than the display. `geometry_frame` (`:267-278`) writes the clamped result **back into `g_geometry`**, so an off-screen position is never stored — that is the fix for the "springs back after a display change" bug, and it is in the right place. |
| Max width | `overlay_max_width` (`:197-203`): `visible.width − 16`, capped at 1800, floored at 420 — floored deliberately so a bar can never become un-widenable on a tiny display. Matches the scope. |
| Resize | `mouseDragged` (`:508-522`): width from `dx` only (correct — width is horizontal), clamped to `[420, max]`, font `round(startFont × width / startWidth)` clamped 18..48, height from the font, and the **top edge held fixed** by computing `top` from the start geometry and growing downward. Matches "grows from the top edge". |
| Drag vs resize zones | `mouseDown` (`:484-497`): corner square takes priority over the edge strip, both measured from the right/bottom, everything else moves. Latches `g_drag_kind` once, so a drag cannot change its mind mid-flight. |
| Snap | `:527-535`: snaps when the bar's centre is within 18 pt of the visible midX, one haptic per entry via `g_snapped`. Correctly re-arms on leaving the band. |
| Hover | `overlay_update_hover` (`:379-398`): geometric from the live pointer, and `if (g_dragging) return;` before the click-through reset — so a resize that leaves the pointer outside the shrunken frame cannot drop the drag. Both `mouseDragged` and `mouseUp` re-decide hover from the event point rather than waiting for an exit that may never arrive. That is the right defensive choice. |
| Default geometry | `overlay_height_for_font` (`:170-174`): `ceil(lineHeight) × 2 + 2 × padY`; at 26 pt the line is 33 pt → 96 pt, matching the rev-2 recorded height exactly. Default width 78 % of visible clamped 480..1400, bottom 56 pt above the visible frame. |

No defect found in the geometry, clamp, resize or snap logic. What I cannot audit statically is whether
AppKit actually delivers the events — that stays deferred.

**One thing NOT yet in the tree:** `--selftest-bar` does not exist. `main.blood:1163` still calls
`sync_bar(mut live, mut chrome)` unconditionally in the selftest loop, so a selftest still puts the bar
on screen. The implementer says the opt-in and the `overlay=off reason=selftest-opt-in` /
`reason=broken` strings are coming; until they land, the no-selftest rule stands.

**`s.log` flush — verified present** (`main.blood:1320-1331`): it iterates `live.log.lines()` and passes
each non-empty line through `note()`, before the `observed errors=… boundaries=… restarts=…` counter line,
so a grep of the output and the counters can no longer disagree. `MAX_LOG` is 8000 bytes
(`logic.blood:19`) with `trim_front_bytes` on every append (`:264-268`).

The implementer's size arithmetic for the cap, which I checked: a `segment boundary` line is ~33 bytes
and a boundary cannot recur faster than `RESTART_MIN_MS = 2000`, so a 120 s run (the selftest maximum)
holds at most 60 boundaries ≈ 2 KB — comfortably inside 8 KB, so the flush is **exact** for any bounded
selftest run. For a long GUI meeting the buffer is a rolling tail (~8 KB of the newest lines), which is
correct for a diagnostic log and unchanged by the flush.

### Rev 3: the 10:17:42 death — what I ran, from records

The reviewer asked whether a verifier sweep killed the implementer's `--selftest 75` at 10:17:42-43.
Answered from artifacts, not memory.

| Question | Answer |
|---|---|
| Was my `--selftest 65` alive at 10:17:42? | **No.** `verify/rev3/bug/runs/r3-silent-1/`: command 10:14:02, stdout/stderr 10:15:12, log 10:15:13, `duration_s = 70.46`, `open_exit = 0`, end line present, record `endedAt: 2026-12-29T02:15:12Z`, `system.m4a` 213,420 B / 69.74 s. Finished normally |
| Did I run a sweep? | **No.** My only kills were at **10:19:27** (`pkill -TERM -f MacOS/CicadaBlood`, `-KILL`, `pkill -f afplay`) — 44 s *after* the death |
| Could my harness have killed it? | **It has the capability, but it never fired.** `verify/rev3/bug/harness/run_selftest.py:151-158` enumerates `foreign_pids()` and kills each; its record shows `app_kills = []`, `postflight_pids = []`, one run only |
| What actually matches the timestamps? | **`/Users/wendic/.amp/in/rev3/s2/`** — `st.out` 10:17:42, `st.err` 10:17:43, `records/7cf1aa26-…/system.aac` never rewrapped, no `selftest end` line. A sibling verifier's `--selftest 75` with a looped `afplay` started 10:17:24 |

Two selftests were alive on one host in that window and both stopped within a second of each other. That
is much more consistent with **one broad signal** (`pkill -f MacOS/CicadaBlood` matches every instance)
than with a code bug in either process. Neither the reviewer's 10:19:03 nor my 10:19:27 is early enough,
so the killer is a third actor or a machine-level event **not observed** — recorded as unknown rather
than guessed.

**Operational lesson:** the bug child's harness was written to kill foreign app processes so that "no
orphans" could be asserted. That is a reasonable goal and a dangerous instrument: on a host where
sibling threads run the same binary, "foreign" is not "mine". A harness that kills by bundle path should
refuse to run when any foreign instance exists, rather than sweeping it. Its own `run_selftest.py:10-11`
says it "refuses to run when another instance of the app is alive" — the teardown sweep contradicts that
intent, and only the record showing `app_kills = []` proves it did not fire here.

### Rev 3: a killed meeting's record contradicts itself (real user-visible defect)

Found from the 10:17 double-death artifact, and it is a defect regardless of what killed the process.
`/Users/wendic/.amp/in/rev3/s2/records/7cf1aa26-…/`:

```json
{ "hasAudio": false, "id": "7cf1aa26-…",
  "lines": [ { "src": "进度目前符合预期但是风险在于测试环境的容量", "srcLang": "zh-CN", "t": 6.182, … } ],
  "startedAt": "2026-12-29T02:17:25Z", "title": "会议 12月29日 10:17" }
```
No `endedAt`. Beside it `system.aac` is **80,368 bytes**, mtime 10:17:43 — 12 s after the json's 10:17:31.

The record makes three claims that cannot all be true: **no audio** (`hasAudio: false`), **no end** (no
`endedAt`), and **it ran and heard something** (one real line). A reader trusting `hasAudio` hides 80 KB
of recoverable audio; a reader trusting the directory shows audio the record denies. Either way the user
loses the meeting or is misled about it.

A killed app is a normal event, not a corrupt disk, so the fix belongs in the reader: derive "recovered"
from the files present (no `endedAt` + audio on disk), and write `hasAudio: true` as soon as
`Recorder.bytes() > 0` so the live record is honest at every instant. Deriving rather than storing a flag
matters — a stored flag can itself go stale if a recovered record is later closed properly.

### Rev 3: two different 10:17 events, not one

Worth separating, because merging them would have produced a fix for the wrong thing:

| | The implementer's 10:16 run | My captured runs |
|---|---|---|
| Trap text | **none** — `rg 'trap\|panic\|utf8\|fatal\|abort'` over st.out/st.err returns nothing; st.err is 30,960 B of only Apple "No Assistant asset" lines | `blood trap: utf8_boundary in cicada:app.find_field at main.blood:1972` in both |
| Where it stopped | mid-loop at ~18 s of a requested 75 s, last write a routine live save | reached export, trapped there |
| Cause | **UNKNOWN** — no trap, no crash report, rewrap never entered (`close_recording` writes `endedAt` first and this json has none) | the `find_field` trap, fixed at `:1984-1993` with `is_char_boundary` on both ends + test `main_tests.blood:669`, runtime-unverified |

`find_field` is called only from `add_total` (`main.blood:1964-1969`), which is export-time, so it cannot
fire mid-loop — the implementer's call-site reasoning, which I verified.

**Refuted diagnosis worth recording:** the proposed 120 s `dispatch_semaphore_wait` hang in the m4a
rewrap. `close_recording` writes `endedAt` *before* the rewrap, so a hang there would have left `endedAt`
present; this json has none, and its mtime is 12 s before the `.aac` stopped. The export stage was never
entered. Declining to change `native/record.m:342-345` blind, for an incident it did not cause, was the
right call — logged as a known limitation instead.

### Rev 3: R3-14 verified — the bar is hidden by default and cannot be raised by listening

Tree `950ec6a0ab016e7f72835b9d0aa0fcd9231f850a73fbe85d94a52d61b6e8d32d` (22 files), binary
`6e90c617a13951f0e0ff990b48dcb996d21c999317e5b4fbe90163e97bf08d5f`, hash stable across the gate run.

| Gate | Result |
|---|---|
| `blood check` | 0 (`ok: check`) |
| `blood lint` | 0 (`ok: 0 lint findings`) |
| `BLOOD_NO_VERDICT_CACHE=1 blood test` | 0 — **210/210 passed**, 0 failed, 0 refused |
| `blood build` | 0 |
| `scripts/bundle.sh` | 0 |
| `codesign --verify --deep --strict` | 0 |
| `plutil -lint` | OK |

Source, all four required behaviours:

| Requirement | Evidence |
|---|---|
| Default hidden | `logic.blood:102` `pub subtitle_visible: bool = false` |
| Persists across launches | `main.blood:490-545`: `PREFERENCES_JSON = "preferences.json"` under the record root, `load_subtitle_visible` / `save_subtitle_visible` |
| Missing/corrupt file → **hidden**, and says why | `load_subtitle_visible` returns `(false, …)` on `IoError`, on non-UTF-8 (`preferences unreadable … not UTF-8; 字幕条 starts hidden`), on malformed JSON (`… malformed JSON; 字幕条 starts hidden`), and when the key is absent. The comment states the rule: *"there is no path here that defaults to shown"* |
| Listening alone cannot raise it | `bar_should_show` still requires `subtitle_visible`; test `main_tests.blood:1031` "a fresh app has no bar, and listening alone cannot raise one" |

**The tests can fail — demonstrated.** I flipped `subtitle_visible` back to `true` in a copy and re-ran:

```
picked=210 executed=206 passed=198 failed=8 refused=4
```
Eight named tests killed it, across both files: `a fresh app has no bar, and listening alone cannot raise
one` (main_tests:1031), `字幕条 starts hidden and only the stored preference can show it` (main_tests:1343),
`a second process reads the saved preference back` (main_tests:1620), `a fresh app is private and hides
both windows from capture` (logic_tests:1024), `the subtitle toggle starts off, turns on, and turns back
off` (logic_tests:1033), `the subtitle bar follows its own toggle without touching the panel`
(logic_tests:1061), `turning the subtitle bar on while private leaves the line private` (logic_tests:1075),
`privacy settings survive a struct update` (logic_tests:1088).

Honest caveat on that mutant run: the copy also showed `refused=4`, so 4 tests did not execute in the
copy. The 8 failures are still conclusive for the default flip, but the copy was not a clean control —
the real tree runs 210/210 with 0 refused. I did not chase the 4 refusals because the mutant question was
already answered.

**This closes the defect that interfered with the user's work twice.** On a fresh install the bar no longer
appears; it appears only if the user turns 字幕条 on, and that choice survives a relaunch.

### Rev 3: the self-contradictory record is fixed in the reader

The defect recorded above (`hasAudio: false` beside an 80 KB `.aac`, no `endedAt`) is addressed the way
it should be — derived on read, not stored as a flag:

`main.blood:1510-1530` `recover_session(s, audio, ended)`:
- a record that already has `endedAt` is returned untouched (`false`), so a properly closed meeting is
  never "recovered";
- no audio on disk → not recovered, so a genuinely empty meeting stays empty;
- otherwise `ended_at` is set from the **audio file's own mtime** — the last encoder flush, within a
  second of the kill — with `started_at` only as a fallback when the stat fails. The comment explains
  why: `started_at` would make every recovered meeting read as zero length, "which is a value someone
  will eventually display";
- `has_audio = true` only on that path;
- the reason line names the file it found (`audio=system.aac` / `system.m4a`).

Four tests pin it: `a killed record with audio is recovered, and its audio comes from the file`
(main_tests:1427), `a record with no audio is not recovered, and a closed one is never touched`
(:1457), `a recovered record ends at the audio's mtime, not at its start` (:1672), and `the recovered
end comes from the file that really exists, and nothing is written back` (:1706).

That last one matters most: **nothing is written back**, so the record on disk keeps telling the truth
about what happened, and the recovery is a view rather than a rewrite. A stored "recovered" flag would
have gone stale the moment a recovered record was later closed properly.

### Rev 3: final gate — corrected hash and count

**The tree moved twice after my first gate run, and my first numbers were for a tree that no longer
existed.** A child caught it by re-measuring; I re-verified independently rather than accepting either
number.

| | My earlier gate | Final |
|---|---|---|
| Project hash | `950ec6a0…` | **`91be0d93e941705667a1f7c6219c50999d670687a39c1183c44245cd4fb301ab`** (22 files) |
| Binary | `6e90c617…` | **`9c76a0e3cdc097bf40099f7d3bea8cea32315af4427b8b9cb6fdb1a337b84f89`** |
| Tests | 210/210 | **212/212** |
| main.blood | `ed11cf57` | `361e3aba` (10:31:24) |
| main_tests.blood | `21c5c0c1` | `f6411cdf` (10:30:22) |
| native/overlay.m | — | changed too |

Only those three files differ; the file set is identical. The tree was stable across my final gate run
(`HASH_STABLE`) and still stable 40 s afterwards.

**Final gate on `91be0d93`:** `blood check` 0, `blood lint` 0 findings, `BLOOD_NO_VERDICT_CACHE=1 blood
test` **212/212 passed, 0 failed, 0 refused**, `blood build` 0, `scripts/bundle.sh` 0,
`codesign --verify --deep --strict` 0, `plutil -lint` OK.

### Rev 3: selftest no longer shows the bar — the mechanism that caused the harm is closed

This is the most important line of the round. `main.blood:2800` `let selftest_bar = false`; it becomes
true only via the opt-in flag (`:2834`), and `run_selftest(seconds, force_after, root, selftest_bar)`
receives it (`:2868`). With no flag the run prints:

```
overlay=off reason=selftest-opt-in
```

and creates no window.

Both incidents where the bar covered the user's screen were **selftest runs**, not GUI launches. So this
closes the actual mechanism, and R3-14 (default hidden + persisted preference) closes the other one. A
future silent run is now launchable without putting anything on screen — which is what would close the
boundaries-vs-log gap, if a run is ever authorised. I am not requesting one.

**Correction discipline note.** My first gate reported a green tree with a hash that was already stale.
The numbers were not wrong for the tree I measured; they were wrong as a *description of the delivered
tree*. That is the same failure this record keeps finding — a claim that was true when made and false
when read. The fix is the one now in place: hash immediately before and after, and treat a hash mismatch
as a failed gate rather than a footnote.

### Rev 3: the two honest gaps, stated precisely

Neither is a pass and neither is a failure of the code; both are gaps in the *tests* that a reader would
otherwise assume are covered.

**Gap 1 — no test pins a 0-line record.** The scope asks for it explicitly ("a quiet run must still
leave a valid record with 0 lines and a playable m4a"). A verifier swept 18 test bodies mentioning
record / Recording / session.json; the only two matching "zero line" assert the badge string and the
empty struct field, not a record on disk. The live-save test (`main_tests.blood:1480-1520`) drives the
real `save_recording` and correctly checks `hasAudio` false-then-true — but it starts with **no audio**,
so it never asserts that a 0-line record with audio present is valid and parseable. That is the missing
assertion.

**Gap 2 — a surviving mutant: `save_recording` line serialisation is not pinned.** A mutation that made
`save_recording` write a session with no lines survived the whole suite (rc 0). So a save that silently
dropped every transcript line would pass every test we have, even though the record would be empty on
disk. Reported as **WEAK**, not pass. The three mutations the task names — text-gated segment,
203-empty classification, record append point — were all **KILLED** (failed=4, failed=1, failed=1).

Both gaps are in the same area: what a save writes, rather than when it writes. A single test that
builds a session with lines, saves it, re-reads the JSON and asserts the line count and the first line's
`src` would close both at once — and it is the same shape as the zero-line test the scope asks for.

### Rev 3: hash method — the numbers are not comparable across methods

My `91be0d93` and the children's `71c7fc1a` / `03edc4e3` / `023a6c4b` describe the same source tree under
different digest methods. A child worked out why and it is worth recording, because a bare hash with no
method is exactly the kind of number that gets compared wrongly:

| Method | Result |
|---|---|
| per-file sha256, `find \| sort` by **path**, outer sha256 | `91be0d93…` (mine) |
| same lines **sorted as text**, outer sha256 | `71c7fc1a…` |
| as above, excluding `.amp/` | `03edc4e3…` |

Source hashes agree exactly across all methods: `main.blood 361e3aba`, `main_tests.blood f6411cdf`,
`logic.blood a3723fe4`. **The method must be named whenever one of these numbers is cited**; otherwise
two people comparing hashes will conclude the tree moved when it did not.

## 15. Revision 4 — load gate is closed, so no test count exists yet

Measured 2026-12-29 23:48–23:49 +08, while the implementer was still editing. Raw output kept in
`verify/rev4/loadgate/check.txt` and `verify/rev4/loadgate/test.txt`.

### The tree does not load

```
$ export PATH="$HOME/.blood/bin:$PATH" && blood check
rc=1
[load] rejected unbound_name: Speech (main_tests.blood) at main_tests.blood:640:19
[load] rejected unbound_name: note_segment_text (main_tests.blood) at main_tests.blood:825:5
   (25 rejections total: 24 × `Speech`, 1 × `note_segment_text`; 16 in main.blood, 9 in main_tests.blood)
no `ok: check` line
```

```
$ BLOOD_NO_VERDICT_CACHE=1 blood test
rc=2
listed=0 picked=0 executed=0 passed=0 failed=0 skipped=0 refused=1
```

**Consequence, stated as a rule for this revision:** any test count measured between the deletion of
the `Speech` service and the end of the migration is stale by construction — zero tests load, so "N/N
passed" cannot describe the tree. No count from this window is reported as evidence. The last count that
described a loading tree was 212/212 at rev 3 (`main.blood 361e3aba`), and it does not describe this tree.

`main.blood` still holds 67 `Speech` references and `native/speech.m` (25,353 B, `362dd0cb`) still exists,
so the migration is mid-flight rather than finished-with-leftovers.

### Hash set at the moment of the check (sha256, first 8)

| file | sha256[:8] |
|---|---|
| main.blood | `361e3aba` |
| main_tests.blood | `f6411cdf` |
| logic.blood | `33981941` |
| logic_tests.blood | `10906d80` |
| record.blood | `671fb565` |
| native/asr.m | `7d4c94bb` (moving: `0492ba1b` at 23:47) |
| native/audio.m | `aeb90bd7` |
| native/mac_host.m | `6d2bc53f` |
| native/overlay.m | `e360f0fc` |
| native/record.m | `6350f036` |
| native/speech.m | `362dd0cb` (still present; rev 4 must delete it) |
| scripts/bundle.sh | `b64cf3ec` |

`native/asr.m` changing hash between two reads 90 s apart means the tree is live; every hash above is a
snapshot, not a description of the delivered tree.

### What this does not say

It does not say the migration is wrong. It says nothing about the migration can be *measured* until
`blood check` prints `ok: check`, and that the first measurement after it must be reported with the hash
it was taken at.

### 15a. The gate rule, and a correction to a correction

The implementer first told me `blood check` exits 0 on the broken tree, then corrected itself: the
exit code is **1**, and the `0` came from `blood check 2>&1 | tail -3; echo $?`, which reports
**tail's** status. My own first probe in this thread made the identical mistake (`| tail -8; echo
"rc=$?"` → `rc=0`); the run recorded in §15 above used a redirect, not a pipe, which is why it says
`rc=1` and agrees with the implementer's corrected measurement.

So the exit code does work, and the standing rule is stated without the false claim:

| gate | required |
|---|---|
| check | EXIT=0 **and** `^ok: check` **and** zero `rejected` lines |
| test | `picked > 0`, `refused == 0`, `failed == 0`, with the total stated |
| build / bundle / codesign / plutil | five separate EXIT=0 lines, never one "gates green" |

`refused=1 listed=0 picked=0` is what a filter that matches nothing **and** a workspace that cannot
load both print; `failed == 0` alone is not evidence of anything.

### 15b. Ground truth for the transcription cross-check (fixtures made, app not run)

Made before the migration landed, so the comparison is against audio and a daemon rather than
against the app's own claim. Files in `verify/rev4/fixtures/`, mechanism and answers in
`verify/rev4/fixtures/GROUND_TRUTH.txt`:

| fixture | duration | daemon answer (direct curl) | http |
|---|---|---|---|
| speech1_16k.wav | 5.288 s | `今天我们要讨论三件事。第一件事，下周的发布计划。` | 200 |
| speech2_16k.wav | 4.856 s | `系统音频录制已经打开，会议记录会保存在本地。` | 200 |
| silence_16k.wav | 5.000 s | `""` | 200 |
| silence_44k1.wav | 3.000 s | `""` | 200 |

Both sentences are exactly what was passed to `say -v Tingting`, so a canned string in the app would
have to reproduce these bytes to pass.

**Silence is the important row.** `asr_service/app.py:59-62` short-circuits at
`mean(abs(samples)) < 1e-4` and returns `{"text": ""}` with **200**, before the model runs. A silent
segment therefore reaches the app as *success with an empty string* — the exact input that makes a
pump committing on "poll returned 1" write a blank or duplicated line. Measured: 0.0016 s.

**Daemon state, recorded because it is not mine.** A daemon was already listening on
`127.0.0.1:8127` (pid 94232, cwd `/Users/wendic/cicada-src/tools`, launched 23:45:58). I probed it
with curl and did not start, stop or unload it. Port 8000, the app's default, was free at 23:52, so
an app run at that moment would have launched its own daemon rather than adopting this one.

### 15c. The gate is now a script, and it failed on the broken tree

`verify/rev4/gate.sh` implements the agreed wording and captures every exit code with a redirect,
never a pipe. Run on the tree at 23:55 (`main.blood 361e3aba`, `native/asr.m d5aa6fa7`,
`logic.blood a061d7c7`):

```
FAIL  check     exit=1 first='[load] rejected unbound_name: session_changed (logic_tests.blood) at logic_tests.blood:964:13' rejected=35
FAIL  test      exit=2 listed=0 picked=0 executed=0 passed=0 failed=0 skipped=0 refused=1
FAIL  build     exit=1
FAIL  bundle    exit=1
FAIL  codesign  not verified: build=1 bundle=1 bundle_newer_than_sources=no
FAIL  plutil    not verified: build=1 bundle=1 bundle_newer_than_sources=no
GATE: FAIL
```

A gate that only ever says FAIL is as useless as one that only says PASS, so its parser was checked
against a known-good tally independently of the project:

```
listed=212 picked=212 executed=212 passed=212 failed=0 skipped=0 refused=0
  -> picked=212 refused=0 failed=0 passed=212   (would pass)
listed=0 picked=0 executed=0 passed=0 failed=0 skipped=0 refused=1
  -> picked=0 refused=1 failed=0                (correctly refuses: failed=0 is not evidence)
```

**Two defects in my own gate, found by running it.** First, my first run ended `SCRIPT_EXIT=0` while
printing `GATE: FAIL`, because I piped the script into `tail` — the same pipe-swallows-status mistake
as §15a, this time mine. Fixed by redirecting. Second, `codesign` and `plutil` **passed against the
10:42 bundle** while `build` and `bundle` had failed, which would have reported a valid signature over
code nobody built in that run. The gate now refuses to verify a bundle unless build and bundle both
succeeded in the same run and the binary is newer than the newest `.blood`/`.m` file; on the broken
tree it says `not verified` instead of PASS.

### 15d. `pgrep -f local_asr_service` is not an orphan check — it matches its own shell

Before any daemon run, the orphan assertion has to be trustworthy. It was not.

Control experiment, 23:53: a plain shell whose command line happens to contain the string, with
nothing daemon-like running:

```
$ bash -c 'sleep 5 & echo "in a shell whose command line contains local_asr_service"; pgrep -f local_asr_service | wc -l'
in a shell whose command line contains local_asr_service
       2
```

**Two matches, zero daemons.** The mechanism I stated here was wrong and is corrected in §15f: the two
were a leftover decoy from my own earlier command plus the invoking shell, not "the wrapper always
matches". What survives is the weaker, measured claim: `pgrep -f` matches whatever happens to carry the
string — ancestor or not, daemon or not — so its count describes the environment, not the daemons.

The reliable form used from here on is a process-name-plus-script match, which cannot match a shell
running the query:

```
ps -axo pid=,command= | rg 'bin/python[0-9.]* local_asr_service\.py' | rg -v 'rg '
```

### 15e. Daemon state at 23:54 — zero, and I did not kill anyone's

| check | result |
|---|---|
| `ps … rg 'bin/python[0-9.]* local_asr_service\.py'` | 0 |
| `ps … rg 'uv run local_asr_service\.py'` | 0 |
| `curl` /health on 8000, 8127, 8131 | 000 (connection refused), all three |
| pid 3810 / 3812 / 3818 (the 23:52:34 daemon) | all gone; `/tmp/h2` gone with them |

Two earlier daemons (pid 94232 on 8127, cwd `cicada-src/tools`; and the 3812 pair on 8131) exited on
their own between 23:52 and 23:54. **I sent no signal to any of them and ran no `pkill`** — I only
curled 8127 while it was up. So the supervisor's "stop it" was already satisfied by the time I read
it; recording it here so nobody later reads "verifier stopped a daemon" into the log.

Port 8000 — the port the app and my cross-check must share — was free at 23:52, 23:53 and 23:54.

### 15f. Correction: my `pgrep -f` control experiment was wrong, and the real one is worse

Both the supervisor and the implementer said my "2 matches, zero daemons" did not reproduce — they got
0. They were right to push, and the honest answer is that **my 23:53 experiment was misdescribed, not
merely irreproducible.** Re-run at 23:57 with the two cases separated:

```
A. only an ancestor shell mentions the string, no other process
   $ bash -c 'echo "ancestor mentions local_asr_service"; pgrep -f local_asr_service | wc -l'
   ancestor mentions local_asr_service
          1

B. a NON-ancestor process mentions the string (exec -a local_asr_service_decoy2 sleep 20)
   $ pgrep -f local_asr_service | wc -l
          2
    6403     1 local_asr_service_decoy 25
    6461  6457 local_asr_service_decoy2 20
```

So on this host macOS `pgrep -f` **does** match an ancestor shell (A: 1) and **does** match unrelated
processes (B: 2). The supervisor's and implementer's 0 came from a shell whose own command line did not
survive into `pgrep`'s scan the way mine did — an invocation-shape difference, not a platform
difference. My "2" at 23:53 was the sum of a leftover decoy from my own earlier command plus the
invoking shell; I never printed the matched command lines, so I described the number instead of the
mechanism. **A count without the matched command lines is the same class of error as a claim without
an artifact.**

Conclusion, stated so it survives either measurement:

> `pgrep -f` is unusable as an orphan check because its answer depends on the invoking process's
> relationship to the pattern and on unrelated processes that happen to contain the string. A zero can
> mean "nothing matched" or "the match was excluded". The only acceptable form is
> `ps -axo pid=,command= | rg 'bin/python[0-9.]* local_asr_service\.py' | rg -v 'rg '`, whose subject
> cannot be its own instrument.

`pgrep -f` is dropped from this report and from `verify/rev4/gate.sh`. The decoy processes were killed;
strict daemon count 0, `/health` 000 on 8000 at 23:57.

### 15g. Why the 8131 daemon exited — two facts, not one

The supervisor traced it: it was launched as `CICADA_ASR_PORT=8131 nohup uv run local_asr_service.py`
with **no `CICADA_OWNER_PID`**, so `owners.start(None)` never calls `add()`, `_had_owner` stays false
and the watchdog is never armed. It died because its launcher shell went away and `uv` took the child
with it. Both halves belong in the record:

| case | exits on its own? |
|---|---|
| unregistered daemon under a live `uv` parent | no — permanent orphan, the original worry stands |
| unregistered daemon whose `uv` parent dies | yes, immediately, and not via the watchdog |

So "`owners: []` never exits" is true only for a genuinely detached daemon. A missing daemon during a
run is therefore an observation to report, not automatically a launcher bug — which is exactly how the
run plan now treats it.

### 15h. Static check of the "20 s cap is dead" claim (logic.blood `b7789901`, main.blood `361e3aba`)

The implementer reported that `begin_listening` clears `segment_started_ms` to 0 so the cap never fires.
**On the tree I can see, the clock half of that is already fixed and the claim is now stale** — but a
different, harder defect is present, and it is worth separating the two.

**Fixed since the report:** `logic.blood:192` sets `s.segment_started_ms = now_ms`, with a comment that
names exactly the bug being described ("a clock left at 0 meant a talker with no 700 ms pause was never
segmented"). `logic.blood:29` `SEGMENT_CAP_MS = 20_000`, `:22` `SEGMENT_PAUSE_MS = 700`. And
`note_segment_signal` (`:451-454`) **does** write `s.last_text_ms = now_ms`, so the pause clock is
touched — the earlier description of it as never updating is not true of this revision.

**The real defect on this tree: the live path does not compile.**
`main.blood:1871` reads `s.segment_has_text`, and that field no longer exists — `AppState` has
`segment_has_signal` (`logic.blood:108`), and `rg 'segment_has_text:'` over the project returns nothing.
So on this tree the cap question is not "does the arm fire" but "the frame that would fire it cannot
load", which is why `blood check` reports `rejected=35`.

Consequence for the acceptance evidence, and it is the reason I am recording a static finding instead of
waiting: **once the rename lands, the 20 s cap needs a test that drives `segment_frame` with
`grew = true` and a monotonic clock and asserts a boundary at exactly 20 000 ms with no pause** — the
existing `main_tests.blood:819-831` cases use 41 000/50 000 ms and 0 silence, which would also pass for
any cap between 20 s and 41 s. A cap of 45 s (the rev-3 value) passes those numbers unchanged, so as
written they cannot distinguish the fix from its absence.

**`stop_discards_open_segment` (`logic.blood:324-330`) is correct as a rule** and its first-segment
zero comes from the same renamed field, not from the arithmetic: with `has_signal` false it returns 0 by
design. So "0 bytes for the first segment" is a true symptom and the wrong diagnosis — the byte count is
0 because the signal flag never became true on the live path, not because the formula is wrong.

### 15i. The cap boundary assertion, proven to separate 20 s from 45 s

The supervisor made "19 999 open / 20 000 closed" a hard requirement. Rather than trust the wording, I
built it as a standalone probe (`~/.amp/in/verify-broken/capcheck/`, scratch, deleted after) carrying only
`SEGMENT_CAP_MS`, `SEGMENT_PAUSE_MS`, `RMS_FLOOR` and `segment_closed` copied from `logic.blood b7789901`,
plus three assertions. Run three times:

| constant | command | result |
|---|---|---|
| `20_000` (real value) | `BLOOD_NO_VERDICT_CACHE=1 blood test` | rc=0 `picked=3 executed=3 passed=3 failed=0 refused=0` |
| `45_000` (rev-3 value, one-line edit) | same | **rc=1** `passed=1 failed=2` |
| restored to `20_000`, sha256 back to `62848199` | same | rc=0 `passed=3 failed=0` |

The two failures, verbatim:

```
fail cases=1: blood failure: assert failed in capcheck:app.cap boundary: 19_999 stays open, 20_000 closes (cap_tests.blood:12)
fail cases=1: blood failure: assert failed in capcheck:app.cap: the old 41 s and 50 s probes are non-firing at 20 s too (cap_tests.blood:18)
```

Two things this establishes that prose could not:

1. **The boundary pair does distinguish the constants** — so requiring it is worth something, and the
   old 41 000/50 000 assertions (which also fail here, because at a 20 s cap they *do* close) were
   genuinely unable to tell the fix from its absence.
2. **A revert is provable** — the file's sha256 returns to `62848199` and the suite returns to green, so
   "the mutant died and then I put it back" is a measurement, not a claim. This is the mutation form the
   supervisor asked for, demonstrated on the smallest possible case before being applied to the real
   suite.

Raw output kept in `verify/rev4/cap20.txt`, `cap45-mutant.txt`, `cap-restored.txt`. The scratch project
is under `~/.amp/in/`, not in the repository, and will be deleted with the rest of the scratch copies.

### 15j. The in-tree cap test cannot run, and the reason is a third deleted symbol

`logic_tests.blood` moved from `8f06ef82` to `bdb8ba2a` and now contains the boundary pair the
supervisor required (`:556-569` asserts `SEGMENT_CAP_MS == 20000`, 19 999 open, 20 000 closed, 30 000 and
45 000 closed) and the live-shaped loop at `:1063-1109` (60 s of continuous speech from `begin_listening`,
first close at 30 000 with span 20 000, plus the 19 999/20 000 edge). **The assertions are the right
ones.** They cannot execute:

```
$ blood check        (main.blood 361e3aba, logic.blood 6cd94814, logic_tests.blood bdb8ba2a)
rc=1
42 rejections: 23 × unbound_name note_session_started, 17 × Speech, 2 × session_changed
               14 in logic_tests.blood, 16 in main.blood, 12 in main_tests.blood
```

Isolated to the logic pair alone (`logic.blood` + `logic_tests.blood` in a scratch project, nothing else):
still `rc=1`, `14 × unbound_name note_session_started`. `rg 'fn note_session_started'` over the whole
project returns nothing — the function was deleted while 20 call sites remain (9 in `logic_tests.blood`,
11 in `main_tests.blood`).

So the cap evidence for this tree is **"written, correct in shape, unexecutable"**, which is a different
state from either "passing" or "failing" and must not be reported as progress on the gate. It is also the
third deleted symbol in one revision (`segment_has_text`, `session_changed`, `note_session_started`), all
of the same shape: production code renamed, tests left calling the old name, and the suite's own load
failure being the only signal.

### 15k. Probe vs file — the distinction the implementer asked me to keep

My `62848199` mutation proved the **rule** (`segment_closed` with `SEGMENT_CAP_MS = 20_000` distinguishes
19 999 from 20 000) using copied constants. It does **not** prove `logic.blood`'s file. That requires a
run of the in-tree test, which is currently blocked by §15j. Both will be reported separately, labelled
`rule-proven` and `file-proven`, and neither will be allowed to stand in for the other.

### 15l. A dead-symbol scan, and the two false-positive classes it had to survive

The rule "after deleting a public function, `rg` it across `*_tests.blood`" was mechanical enough to
script: `verify/rev4/dead_symbols.sh`. Building it produced two instructive failures before it was
useful, both the same shape as the revision's other instrument errors.

**First version: 55 "dead" symbols, 52 of them std.** A generic scan of every `name(` in the test files
cannot tell `std.path.join` from a deleted app function, so it flagged `join`, `read_text`, `is_some`,
`make_dir_all`. A scanner that cries wolf is worse than none, because the three real names hide in the
noise. Rewritten to check only symbols this project can own: `Type.method(` where `Type` is declared in
`*.blood`, plus a short explicit list of names a review already proved deleted.

**Second version: a comment counted as a reference.** `logic_tests.blood:731` reads
`// What note_session_started used to pin, now that begin_listening is the only clock` — documentation,
not a call. The scan reported `logic_tests.blood` dirty when it was clean, contradicting the supervisor's
table. Fixed by excluding comment lines (`^\s*[^/]*\b<name>\b`), and verified the fix does not hide real
calls: `main_tests.blood:838/1058/1063` still count.

**Result, which now agrees with the supervisor's independent table:**

```
DEAD  note_session_started still referenced 11 times in main_tests.blood
DEAD  session_changed      still referenced  4 times in main_tests.blood
DEAD  segment_has_text     still referenced  8 times in main_tests.blood
DEAD  note_segment_text    still referenced  1 times in main_tests.blood
DEAD  speech_path          still referenced  4 times in main_tests.blood
dead-symbol scan: 5 unresolved
```

`logic_tests.blood` is clean at `417dd9a6`; all 28 remaining references are in `main_tests.blood`, which is
the file the main child still owns. Raw output in `verify/rev4/dead-symbols.txt`.

**Why this belongs in the gate rather than in a report:** the scan runs in one second and cannot be
satisfied by a passing suite, because a suite that cannot load reports `refused=1 picked=0` — the shape
that reads like success. It catches the failure mode *before* `blood check` turns it into a load rejection,
and it names the file, which `blood check`'s 42-line wall does not do at a glance.

### 15m. The dead-symbol scan, now with a control, and the limit that matters

`verify/rev4/dead_symbols.sh` reports **37 unbound references** on `main.blood 361e3aba` /
`main_tests.blood f6411cdf`, exit **1**:

| symbol | file | count |
|---|---|---|
| Speech | main.blood | 16 |
| note_session_started | main_tests.blood | 9 |
| segment_has_text | main_tests.blood | 8 |
| session_changed | main_tests.blood | 2 |
| segment_has_text | main.blood | 1 |
| Speech | main_tests.blood | 1 |

**It took three versions, and each failure is a finding.** The status/output mismatch the supervisor
flagged was real in the second version — `grep -c` under `set -u` returned an empty string when nothing
matched, `[ "" -gt 0 ]` failed, and the script fell through to `exit 0` while printing five DEAD lines.
A direct call showed `EXIT=1` only because I had tested it with a `$?` capture the same line; piping it
into `tail` showed 0, which is what the supervisor measured. **Both observations were correct and the
tool was still wrong.**

| version | approach | what its own fixture caught |
|---|---|---|
| 1 | generic `name(` scan | 55 "dead", 52 std — cries wolf, real names hidden in noise |
| 2 | project `Type.method(` + explicit list | passed the dirty fixture whose function was deleted outright |
| 3 | compiler `unbound_name` + explicit field list | passes clean / fails dirty, verified |

**The limit that matters, measured rather than assumed:** `blood check` does **not** report a deleted
field. `s.segment_has_text` appears 9 times and `blood check` names none of them, so a compiler-only scan
would call this tree cleaner than it is. The hand-written scan misses unqualified free calls and every
field. Neither source alone is sufficient; the union is 37, and 28 of those come from the compiler while 9
come only from the reference scan.

**Control, as required** (`verify/rev4/selftest.sh`, output in `dead-symbols-selftest.txt`):

```
clean fixture (prod.blood defines size_of, test calls it)  -> dead-symbol scan: clean   EXIT=0
dirty fixture (same test, size_of deleted)                -> DEAD  size_of  prod_tests.blood  prod_tests.blood:5:12
                                                             dead-symbol scan: 1 unbound references  EXIT=1
SELFTEST PASS
```

Fixtures live in `verify/rev4/selftest-clean/` and `verify/rev4/selftest-dirty/`. The clean one is a real
tiny Blood project that `blood check` passes, so the control exercises the same code path as the gate.

**Stated limits:** the deleted-field list is explicit, not inferred (a general field scan cannot tell a std
method from a deleted field — that is the 52-false-positive failure). Comment lines are excluded, and the
exclusion was itself controlled. A symbol still bound but now meaning something else is a review question,
not a scan question.

### 15n. `nm -u` catches what `otool -L` does not — demonstrated on the stale binary

The supervisor asked for a `nm -u` check for `libswiftCore` and `SFSpeech*` because a framework can be
linked transitively while `otool -L` looks clean. Run against the **10:42 binary still on disk**, both
checks fire, and they fire differently:

```
$ nm -u build/cicada-blood | rg 'libswiftCore|SFSpeech'
_OBJC_CLASS_$_SFSpeechAudioBufferRecognitionRequest
_OBJC_CLASS_$_SFSpeechRecognizer

$ otool -L build/cicada-blood | rg 'libswift|Speech.framework'
	/System/Library/Frameworks/Speech.framework/Versions/A/Speech (compatibility version 1.0.0, ...)
```

This binary predates the migration, so SFSpeech presence is expected rather than a regression — but it
makes the check concrete: **two undefined symbols name the recognizer classes directly**, which is the
evidence a reviewer wants if the framework link is ever removed while a call site remains. `otool -L`
alone would show the framework but not which classes are actually used.

The check is now a gate line (`no-swift`): `nm -u` hits for `libswiftCore|SFSpeech` must be 0 **and**
`otool -L` hits for `libswift|Speech.framework` must be 0, run on `build/cicada-blood`. Raw output kept in
`verify/rev4/stale-binary-swift.txt`.

**A caveat that belongs with it:** this is the stale binary, so the gate's `no-swift` line on the stamped
tree is the only one that means anything. On the current tree the gate reports FAIL for `no-swift`, which
is correct — the migration has not been built yet, and a green `no-swift` over a 10:42 binary would be the
stale-bundle trap in a new place.

### 15o. Gate status now derives from the printed lines

The supervisor's rule — *the status must be produced by the same expression that produces the message* —
found a real defect in `gate.sh`: `FAILED` was a variable set inside `verdict()` and read at the end, so
the exit code was computed somewhere other than the line it described. That is the same shape as the three
earlier incidents (pipe, `tail`, `[ "" -gt 0 ]`), just quieter.

Rewritten so the verdict array is the only source: the exit code counts `FAIL` lines in the same array that
is printed, and there is no separate flag to fall out of sync.

Run on `main.blood 361e3aba` / `main_tests.blood f6411cdf`:

```
FAIL  check      exit=1 first='[load] rejected unbound_name: Speech (main.blood) at main.blood:910:43' rejected=28
FAIL  test       exit=2 listed=0 picked=0 executed=0 passed=0 failed=0 skipped=0 refused=1
FAIL  build      exit=1
FAIL  no-swift   nm -u hits=2 otool hits=1
FAIL  bundle     exit=1
FAIL  codesign   not verified: build=1 bundle=1 bundle_newer_than_sources=no
FAIL  plutil     not verified: build=1 bundle=1 bundle_newer_than_sources=no
GATE: FAIL (7 of 7 gates)
EXIT=1
```

**Seven gates, seven FAILs, exit 1** — the honest state of a tree that does not compile. The `no-swift` line
is the one that would have been a false PASS: it reads the 10:42 binary and finds 2 `nm -u` hits.

**Still to prove: that it can turn green.** A gate that only ever fails is indistinguishable from a broken
one, which is the same argument as the dead-symbol scanner's clean fixture. That control needs a tree where
all seven pass, so it is scheduled with the stamped build rather than faked here.

### 15p. The gate names itself

Added a `SELF` line so a report cannot be produced by an older gate than the one it describes —
the tool must be able to name itself even though it must not be its own subject.

```
PASS  self  gate.sh sha256=3955fb49
```

Checked independently: `shasum -a 256 verify/rev4/gate.sh | cut -c1-8` → `3955fb49`. The line is a
`PASS` because reporting one's own hash is not a pass/fail condition; it is an identity, and its value is
that a stale run is visible rather than assumed absent.

`gate.sh` joins the stamped set, so the set now covers: the twelve project files, the eight daemon
python files, and the gate itself. Raw output in `verify/rev4/gate-probe3.txt`.

**State of the gate, in the vocabulary this revision settled on:** `written` — seven of eight lines FAIL
on the current tree (correctly), the eighth is the identity line, and it has never been observed green.
It becomes `file-proven` only when the stamped build turns all seven PASS with exit 0.

### 15q. Tools used — hashed separately from the project

Kept out of the stamped set on purpose: a tool change must not look like a project change. These are the
tools that produced the evidence in this section, so a reader can tell whether a report was made by the
tools it describes.

| tool / fixture | sha256[:8] | role |
|---|---|---|
| `verify/rev4/gate.sh` | `3955fb49` | the seven gate lines; also prints its own hash as `PASS self` |
| `verify/rev4/dead_symbols.sh` | `cfc38b13` | union scan: compiler `unbound_name` + deleted fields |
| `verify/rev4/selftest.sh` | `3ccb71d1` | clean/dirty control for the scanner |
| `fixtures/speech1_16k.wav` | `82824085` | `say -v Tingting` clip, 5.288 s |
| `fixtures/speech2_16k.wav` | `0a489435` | second clip, 4.856 s |
| `fixtures/silence_16k.wav` | `262d1f34` | 5.000 s of zero samples |
| `fixtures/silence_44k1.wav` | `9bf857f5` | 3.000 s of zero samples at 44.1 kHz |
| `fixtures/GROUND_TRUTH.txt` | `cd58fd05` | daemon's own answers, via curl, before the migration |
| `selftest-clean/prod.blood` | `a9951e96` | defines `size_of` |
| `selftest-dirty/prod.blood` | `134e6e42` | `size_of` deleted; only this file differs |
| both `prod_tests.blood` | `1317be93` | identical in both fixtures, so the difference is the deletion |

The two fixtures differ in exactly one file (`a9951e96` vs `134e6e42`); everything else is byte-identical,
which is what makes the pair a controlled experiment rather than two unrelated projects.

### 15r. The migration exists in a probe copy, not in the project — and I do not gate it

Measured 00:07, both sides:

| | `main.blood` | lines | `Speech.` refs | `Asr.` refs | `selftest-file` |
|---|---|---|---|---|---|
| project tree | `361e3aba` | 2894 | **48** | 0 | 0 |
| probe copy `~/.amp/in/rev4/mainprobe/` | (unhashed on purpose) | 3386 | **0** | 20 | 13 |

The probe has `DRAIN_CAP = 8192` at `:68` and a real drain loop. So the migration is real work in a
directory the project does not build from.

**Why no gate runs on it:** a gate describes bytes that are in the project. Running the seven lines against
a probe copy would produce a report about a tree nobody ships, and the hashes would name files that the
build never reads. That is the same category as the stale-bundle trap — evidence about the wrong artefact.
The copy-back is the implementer's step, and the gate waits for the project tree to change.

**The one thing worth saying about the probe:** its `Speech.` count is 0 while the project's is 48, so the
two are genuinely different programs rather than a partially-edited file. That is a useful confirmation
that the work exists; it is not evidence that the work is correct, and it will not be reported as such.

### 15s. Predicting the copy-back: it will still not load, and the reason is a file not in the probe

Checked before the copy-back rather than after, because the failure is deterministic and cheap to name.

The probe `~/.amp/in/rev4/mainprobe/` differs from the project in exactly one file:

| file | probe | project | |
|---|---|---|---|
| `logic.blood` | `ff9d249b` | `ff9d249b` | SAME |
| `logic_tests.blood` | `417dd9a6` | `417dd9a6` | SAME |
| `package.blood` | `bdef0843` | `bdef0843` | SAME |
| `native.blood` | `a38d9224` | `a38d9224` | SAME |
| `main.blood` | 3386 lines, 0 `Speech.` | `361e3aba`, 48 `Speech.` | DIFFERS |
| `main_tests.blood` | **absent** | `f6411cdf` | MISSING |

So a copy-back of `main.blood` alone leaves `main_tests.blood` untouched, and that file still references
five symbols the probe deleted:

| symbol | `main_tests.blood` refs | defined in probe `main.blood` |
|---|---|---|
| `note_session_started` | 11 | 0 |
| `segment_has_text` | 8 | 0 |
| `session_changed` | 4 | 0 |
| `speech_path` | 4 | 0 |
| `note_segment_text` | 1 | 0 |
| **total** | **28** | **0** |

**Prediction, stated so it can be checked rather than remembered:** immediately after a `main.blood`-only
copy-back, `blood check` will still exit 1 with roughly the same 28 rejections, and `blood test` will still
print `refused=1 picked=0`. The load failure moves from `main.blood` to `main_tests.blood` but does not go
away.

This is not a complaint about the probe — it is a statement about what a one-file copy can accomplish. The
gate will not treat "main.blood is clean" as progress while the suite cannot load, because `picked=0` means
no test can fail, which means no test can pass.

### 15t. First half of the copy-back has landed; the suite still cannot load

`verify/rev4/watch.sh` implements the supervisor's ordered steps with the stop condition in control flow,
so `picked=0` cannot fall through to a gate run. Run at 00:09:29:

```
main.blood               8cd923fc  3389 lines     <- CHANGED (was 361e3aba, 2894)
main_tests.blood         f6411cdf  1751 lines     <- UNCHANGED
logic.blood              ff9d249b  483 lines
logic_tests.blood        417dd9a6  1262 lines
native/asr.m             91036404  847 lines
native/audio.m           c1d04458  368 lines
native/speech.m: PRESENT (362dd0cb) — must be deleted

check: EXIT=1 first='[load] rejected unbound_name: commit_transcript (main_tests.blood) at main_tests.blood:126:5' rejected=32
test:  EXIT=2 listed=0 picked=0 executed=0 passed=0 failed=0 skipped=0 refused=1

STOP: picked=0 — no test can fail, so no test can pass.
```

**The project's `main.blood` is now byte-identical to the probe** (`8cd923fc`), and its `Speech.` reference
count went 48 → 0, with 20 `Asr.` call sites and 13 `selftest-file` references. So the migration is real and
is now in the tree the build reads — that half of the milestone is met.

**The other half is not, exactly as predicted in §15s.** `main_tests.blood` is still `f6411cdf` and the
rejections have moved rather than disappeared:

| symbol | rejections | file |
|---|---|---|
| `commit_transcript` | 15 | main_tests.blood |
| `AUTH_AUTHORIZED` | 6 | main_tests.blood |
| `note_session_started` | 3 | main_tests.blood |
| `restart_should_schedule` | 2 | main_tests.blood |
| `restart_pending` | 2 | main_tests.blood |
| `reason_name` | 2 | main_tests.blood |
| `transcript_continued` | 1 | main_tests.blood |
| `speech_path` | 1 | main_tests.blood |

Note the set changed as well as the count: `commit_transcript` and `AUTH_AUTHORIZED` are new to the list, and
`segment_has_text`/`session_changed` are gone — so this is a different set of dead references, not the same
28 re-reported. The number is 32 now.

**No gate was run**, by construction rather than by restraint: `watch.sh` exits 2 the moment `picked=0`, and
step 3 is behind that branch. Raw output in `verify/rev4/watch-0009.txt`.

### 15u. The compiler's rejection list is a lower bound, and the gap is measurable

The supervisor's caution — "a rejection list is only what the compiler reached before it stopped" — is not
theoretical. Measured on `main.blood 8cd923fc` / `main_tests.blood f6411cdf`:

| symbol | refs in `main_tests.blood` | defs in `main.blood` | rejections reported |
|---|---|---|---|
| `commit_transcript` | **37** | 0 | 15 |
| `AUTH_AUTHORIZED` | **6** | 0 | 6 |
| `note_session_started` | **11** | 0 | 3 |
| `restart_should_schedule` | **9** | 0 | 2 |
| `restart_pending` | **12** | 0 | 2 |
| `reason_name` | **10** | 0 | 2 |
| `transcript_continued` | **5** | 0 | 1 |
| `speech_path` | **4** | 0 | 1 |
| **total** | **94** | 0 | 32 |

So the compiler named 32 sites and there are **94**. It stops reporting a given name after the first few
occurrences, which means a fix driven by the rejection list would leave roughly two thirds of the references
in place and the tree would still not load.

**What this changes for the implementer:** the work list is the eight names above, each removed from
`main_tests.blood` entirely, not the 32 rejection lines. `commit_transcript` alone is 37 sites — more than
the whole rejection count.

**How the list was produced, stated so it can be reproduced:** the eight names are exactly the set the
compiler reported; for each, `rg -c '^\s*[^/]*\b<name>\b'` over `main_tests.blood` gives the reference count
and `rg -c 'fn <name>\b|const <name>\b|struct <name>\b|enum <name>\b|pub <name>:'` over `main.blood` gives 0
definitions. Comment lines are excluded, as in `dead_symbols.sh`, so a comment mentioning a deleted name does
not inflate the count.

### 15v. The 94-vs-97 difference is a counting convention, not a disagreement

The supervisor's counts and mine differed on two symbols. Both are right, and the gap is exactly the
comment lines:

| symbol | all occurrences | comment-only lines | code references |
|---|---|---|---|
| `commit_transcript` | **39** | 2 (`:122`, `:1139`) | **37** |
| `reason_name` | **11** | 1 (`:549`) | **10** |
| the other six | same | 0 | same |
| **total** | **97** | **3** | **94** |

`main_tests.blood:122` is `// Drives the production commit step (commit_transcript), the same one
pump_live` and `:1139` is `// does: the answer to commit_transcript is what becomes a line.` — prose about
the function, not a call to it. `:549` likewise.

**Which number is the work list:** 94 code references. A comment naming a deleted function does not stop
the file loading, so removing 94 sites makes the tree load and removing 97 changes nothing extra. But 97 is
the honest answer to "how many times does this name appear", and both should be stated with their
convention attached, because a bare count is what caused this exact confusion.

**The method, recorded as method rather than result:**

```
names      = the set `blood check` reports as `unbound_name`      (8 names)
code refs  = rg -c '^\s*[^/]*\b<name>\b' over main_tests.blood    (94 total)
all refs   = rg -c '\b<name>\b'           over main_tests.blood    (97 total)
defs       = rg -c 'fn <name>\b|const <name>\b|struct <name>\b|enum <name>\b|pub <name>:' over main.blood
             (0 for all eight)
```

The comment exclusion is the same rule as `dead_symbols.sh`, where it was controlled: real calls at
`main_tests.blood:838/1058/1063` still count after the exclusion, so the filter removes prose without
removing calls.

**Also confirmed by the supervisor and worth keeping with the deletion:** `rg 'speech\.m' scripts/bundle.sh
package.blood` returns nothing, so `native/speech.m` (`362dd0cb`) is dead weight rather than a link error —
and rev 4 requires its deletion regardless, because a stale `.m` that still compiles keeps the
recognizer-era code reachable by a future edit.

### 15w. Verified the rewrite targets — and one survivor nobody listed

Checked every symbol the supervisor routed as "0 definitions anywhere, delete":

| symbol | defs in main.blood + logic.blood | verdict |
|---|---|---|
| `settle_end`, `appended_bytes`, `segment_frame` | 0 | delete, as routed |
| `AUTH_AUTHORIZED`, `REASON_EMPTY` | 0 | delete, as routed |
| `restart_should_schedule`, `restart_pending` | 0 | delete, as routed |
| `reason_name`, `speech_note`, `speech_path` | 0 | delete, as routed |
| `session_changed`, `note_session_started`, `note_segment_text`, `transcript_continued` | 0 | delete, as routed |
| **`restart_delay_ms`** | **1** (`logic.blood:289`) | **alive — see below** |

`commit_segment` exists at `main.blood:2623` and is called at `:2586` and `:2950`, so the rename target is
real. `close_segment` has exactly one reference (`main_tests.blood:287`) and no definition anywhere, as
routed.

**The survivor: the whole restart mechanism is still alive in `logic.blood` and nothing calls it.**

```
logic.blood:289  pub fn restart_delay_ms(attempt: u64) -> u64
logic.blood:408  pub fn note_restart(mut s: AppState, now_ms: u64)   // calls restart_delay_ms at :410
logic.blood:417  pub fn restart_due(s: AppState, now_ms: u64) -> bool
logic.blood:94   pub restart_attempt: u64
logic.blood:423  s.restart_attempt = 0
```

`rg 'note_restart|restart_due|restart_pending|restart_at_ms' main.blood` returns **nothing** — the live path
no longer restarts a recognizer, which is correct for rev 4. But `logic_tests.blood` still has **29**
references to `note_restart`/`restart_due`, so the suite keeps 29 assertions alive for a mechanism no
production code reaches.

**Why this matters and is not just tidiness:** those 29 tests will keep passing after the migration, and a
passing test for dead code reads as coverage. The rev-4 requirement is that the restart/backoff machinery
goes away with the recognizer it served; leaving it in `logic.blood` with tests is the "delete the caller,
keep the callee" shape that this revision has already produced three times. Either the mechanism is deleted
with its 29 tests, or it is kept with a named live caller — but not kept with none.

### 15x. The third blind spot: a function nobody calls is invisible to both scans

The supervisor's framing — "not 'the tool stopped early' but 'the tool never started'" — is exactly right,
and it is scriptable. `verify/rev4/orphans.sh` lists `pub fn`s whose production call count is 0:

```
ORPHAN  describe_shell         prod_calls=0  test_calls=0    main.blood
ORPHAN  draw_window            prod_calls=0  test_calls=0    main.blood
ORPHAN  main                   prod_calls=0  test_calls=0    main.blood
ORPHAN  note_restart           prod_calls=0  test_calls=23   logic.blood
ORPHAN  note_segment_signal    prod_calls=0  test_calls=18   logic.blood
ORPHAN  note_session_results   prod_calls=0  test_calls=2    logic.blood
ORPHAN  on_message             prod_calls=0  test_calls=0    main.blood
ORPHAN  restart_due            prod_calls=0  test_calls=15   logic.blood
```

**Four of these are entry points or callbacks and are correctly uncalled by name** — `main` (the entry),
`describe_shell` and `on_message` (handed to `ui.app.Runner`), `draw_window` (the render callback). An
indirect call is invisible to a textual scan, which is why the scan reports rather than fails; the report
names them so a reader can tell a callback from a corpse.

**Two are new findings beyond the restart machinery:**

| function | test calls | production calls |
|---|---|---|
| `note_segment_signal` | **18** | **0** |
| `note_session_results` | **2** | **0** |

`rg 'note_segment_signal' main.blood logic.blood` returns only its own declaration at `logic.blood:447`;
`note_session_results` likewise at `:422`. So the segment-signal gate that rev 4 relies on — the flag that
makes `segment_closed` fire — **is never set by the live path**. Its 18 tests call it directly, which is why
the suite would stay green while the app never marks a segment as having signal.

**This is the same defect as the cap being dead, one layer up:** `segment_started_ms` was fixed to make the
cap reachable, but the signal gate that must precede the cap has no caller. A segment that never gains
signal never closes on either arm.

**Recorded as a scan with its limit stated:** an indirect call (function pointer, service `provide` block) is
not counted, so the four callbacks above appear as orphans. That is the conservative direction — the scan can
call a live function dead, never a dead function live — but it means the output is a list to read, not a
number to fail on.

### 15y. The `true` literal is real, but the two "copies" are not the same predicate

Verified at `main.blood:2578`:

```blood
if segment_has_signal(seg) && segment_closed(true, silence_ms(s, now), segment_ms(s, now), f.rms) {
```

The literal `true` is there, and the `if !has_signal { return false }` guard at `logic.blood:315` is indeed
never reached in production. So the supervisor's finding is correct. **But the conclusion drawn from it —
"`Segment.signal` and `note_segment_signal` do the same job, keep one" — does not hold, because they gate
different objects at different scopes.**

| | `Segment.signal` (main.blood) | `AppState.segment_has_signal` (logic.blood) |
|---|---|---|
| written by | `segment_note_level` `:1209`, cleared `:1157`/`:1193` | `begin_listening` `:200`, `:434`, `note_segment_signal` `:448` |
| read by | `segment_has_signal(seg)` → `main.blood:2508`, **`:2578`**, `:2870`, `:3044` | **nothing** |
| scope | one segment | whole app state |
| state | **live** | **write-only** |

`rg 's\.segment_has_signal' main.blood logic.blood` finds **no reader** — only the three writes. Meanwhile
`Segment.signal` is read at four call sites in `main.blood`, two of which (`:2870`, `:3044`) are the pause
and cap decisions.

**So the correct deletion is the opposite of the one ruled:** `AppState.segment_has_signal` and
`note_segment_signal` (its only writer) are the dead pair, and `Segment.signal` / `segment_note_level` /
`segment_has_signal(seg)` are the live path. Deleting `Segment.signal` would remove the flag that the
production boundary check actually reads, and keep a flag nothing reads.

**What is still correct in the ruling:** the literal `true` should become `segment_has_signal(seg)` and the
outer `&&` should go, so the mutation-proved guard in `segment_closed` is the rule that runs. That change is
independent of which signal flag survives, and it should happen regardless — a duplicated predicate that
currently agrees by accident is the thing to remove.

**Sequencing that avoids a regression:** pass `segment_has_signal(seg)` in and drop the `&&` first (behaviour
identical, one predicate), then delete `AppState.segment_has_signal` + `note_segment_signal` + their tests,
which is now provably dead. Doing the deletion first would leave `segment_closed` receiving a literal `true`
with no gate at all.

### 15z. Fifth instance, and this time the ruling was the supervisor's

The supervisor withdrew the ruling after checking the same two facts. Recorded as it happened, because the
pattern is now five for five and the last one was not the implementer's:

| # | claim | what it was right about | what it was wrong about |
|---|---|---|---|
| 1 | "`blood check` exits 0" | the printed output | the exit code (a pipe reported `tail`'s) |
| 2 | "`pgrep -f` matched 2" | that 2 processes matched | which 2 (a leftover decoy, not the shell) |
| 3 | "`segment_has_text` has 0 refs" | 0 **call sites** | 9 **references** (a field has no paren) |
| 4 | "the cap is dead, `segment_started_ms` is 0" | the mechanism | the tree (already fixed at `:192`) |
| 5 | "`Segment.signal` and `note_segment_signal` do one job, keep one" | that a duplicated predicate exists | **which of the two is live** |

**The shape:** each claim named a real line and got the line right. Each was wrong about *which object* the
line described — a pipeline's status vs the command's, a matched pid vs the process it named, a call site vs
a reference, a stale hash vs the current tree, one flag vs another flag with a similar name in a different
scope.

**What made this one catchable** was a property check rather than a code reading: "if this flag is live, some
line must read it". `rg 's\.segment_has_signal'` returning three writes and no read is a fact about the object,
not about the line, and no amount of reading `:2578` would have produced it. That is the test to apply to
every claim in this revision: name the object, then ask what else would have to be true if the claim were
false.

**Mandated order, restated because reversing it changes behaviour:**

1. pass `segment_has_signal(seg)` into `segment_closed` and drop the outer `&&` — identical behaviour, one
   predicate, the mutation-proved rule on the path;
2. then delete `AppState.segment_has_signal`, `note_segment_signal`, and their tests.

Reversed, `segment_closed` receives a literal `true` with no gate anywhere, and a quiet room submits on the
first 700 ms pause. `segment_closed`'s five mutation tests stay and become true of production; the
`note_segment_signal` tests go with it.

### 15aa. The quiet-room control the supervisor asked for, built and proven able to fail

`verify/rev4/quiet_gate.sh` runs three assertions against a copy of the project's current `logic.blood`,
then proves they can fail by removing the guard, then restores byte-for-byte:

```
logic.blood copied: sha256=ff9d249b
assertions: EXIT=0 ok listed=0 picked=3 executed=3 passed=3 failed=0 skipped=0 refused=0
mutant applied: sha256=26edbd83
mutant: EXIT=1 listed=0 picked=3 executed=3 passed=1 failed=2 skipped=0 refused=0
mutant killed, failing assertions:
  fail cases=1: blood failure: assert failed in quietgate:app.quiet pause without signal never closes (quiet_tests.blood:18)
  fail cases=1: blood failure: assert failed in quietgate:app.quiet room at the cap never closes (quiet_tests.blood:7)
restored: sha256=ff9d249b
QUIET-GATE: PASS (shut on quiet, shut on the mutant, restored to ff9d249b)
```

The three assertions, and why each is needed:

| assertion | what it catches |
|---|---|
| `segment_closed(false, 20_000, 20_000, 0.0)` is **false** | the merge turning a bypassed gate into an open one — a quiet room submitting at the cap |
| `segment_closed(true, 20_000, 20_000, 0.0)` is **true** | a "fix" that simply disables the cap, which would make the first assertion pass for the wrong reason |
| `segment_closed(false, 60_000, 5_000, 0.0)` is **false** | the pause arm reopening without signal, however long the silence |

The middle one is the control's control: without it, deleting the cap entirely would satisfy "quiet never
closes".

**The script produced two instrument bugs on its own output before it worked, both the familiar shape:**

1. `grep -E '^listed=...'` found nothing, because a passing run prints `ok listed=0 …` and a refusing run
   prints `listed=0 …` — the anchor made the passing case invisible, so the script reported FAIL on a tree
   whose three assertions had all passed.
2. `grep -q 'passed=3 failed=0 refused=0'` matched a literal substring, but the real line has `executed=3`
   between them, so it failed on a passing run too.

Both were caught by running the script, not by reading it. Fixed by anchoring on `(^| )` and comparing field
by field. That makes five instrument defects this revision, every one found by executing rather than
inspecting — which is the same lesson as the scanner's dirty fixture and the gate's `GATE: FAIL` exit 0.

### 15ab. `quiet_gate.sh` proves the RULE, not the call site — two states, kept separate

The supervisor's correction is right and worth restating in the same vocabulary used for the cap:

| state | what it means here | status |
|---|---|---|
| `rule-proven` | three assertions against a copy of `logic.blood` (`ff9d249b`): quiet-at-cap false, quiet-with-signal true, quiet-pause false, plus a mutant that fails 2 of 3 | **done** (§15aa) |
| `file-proven` | `main.blood:2578` passes `segment_has_signal(seg)` and the outer `&&` is gone | **not done** — the line still reads `segment_closed(true, …)` |
| `integration-proven` | a real `--selftest-file` run produces the expected text | **not done** |

`quiet_gate.sh` copies `logic.blood` fresh on each run, so it will exercise the merged code automatically —
but it can never see `main.blood`, and the merge happens there. The call-site check is a separate, textual
one: read `:2578` and require the argument to be the flag, not the literal.

**The reason the middle assertion matters, recorded as the supervisor asked:** without
`segment_closed(true, 20_000, 20_000, 0.0) == true`, deleting the cap entirely would satisfy "quiet never
closes" and the control would prove nothing. It is the same one-property idea as the fixture pair — a
controlled experiment must fail for exactly one reason.

### 15ac. The chunk boundary: `FILE_CHUNK_MS = 10_000`, verified at `main.blood:2789`

Checked because the supervisor asked for the chunk size to be stated next to the claim, and because a
chunk-boundary bug is where an accumulation error would live:

```
main.blood:2789  pub const FILE_CHUNK_MS: u64 = 10_000
main.blood:2839  let frames_per_chunk = (wav.rate * (FILE_CHUNK_MS.to_f64() / 1000.0)).to_u64()
main.blood:2854  let chunk_due = since_chunk >= frames_per_chunk
```

`--selftest-file` (`main.blood:2803`) feeds the WAV in `STEP_SECONDS` blocks, accumulates into one `Segment`
through `segment_append_block`, and closes on `chunk_due` or `pause_due` — so a clip longer than 10 s crosses
at least one chunk boundary, and a 24.4 s clip crosses two plus a 4.4 s tail. That is the shape that exercises
accumulation across boundaries rather than within one.

**Not yet run.** The three-clip plan the supervisor refers to is not mine — I have proposed no audio plan
beyond the two `say` fixtures and two silence fixtures already in `verify/rev4/fixtures/`. When a run is
authorised I will state the chunk size beside every result and mark which runs cross a boundary.

### 15ad. Tools block, amended: what each script can and cannot see

The supervisor asked for `quiet_gate.sh`'s limitation to sit beside it, because a green run of it over a tree
whose call site still passes `true` is exactly the false-green this revision keeps producing.

| tool | proves | **cannot see** |
|---|---|---|
| `gate.sh` (`3955fb49`) | the seven build/test/sign lines, bundle freshness, `nm -u` Swift symbols | nothing about behaviour; a green gate says the tree builds, not that it works |
| `dead_symbols.sh` (`cfc38b13`) | unbound names the compiler reports **plus** deleted fields it does not | a symbol still bound but now meaning something else |
| `orphans.sh` | `pub fn`s with zero production callers | an indirect call (function pointer, service `provide`), so four callbacks report as orphans by design |
| `quiet_gate.sh` | the **rule**: quiet-at-cap false, quiet-with-signal true, quiet-pause false, mutant kills 2 of 3 | **`main.blood` entirely.** It copies `logic.blood` only, so a green run over a tree whose `:2578` still passes the literal `true` is a false green |
| `selftest.sh` (`3ccb71d1`) | the scanner answers clean on a clean tree and dirty on a dirty one | nothing beyond the scanner's own logic |

**The `quiet_gate.sh` row is the one to read twice.** It follows the rule, not the call site. After the merge
it will keep passing whether or not `:2578` was fixed, because the fix is in `main.blood` and the script never
loads it. That is why `file-proven` is a separate state with a separate check — reading the line — and why a
green `quiet_gate.sh` must never be reported as evidence that the call site was fixed.

**Chunk lines beside the constant, so the boundary claim is checkable:**

```
main.blood:2789  pub const FILE_CHUNK_MS: u64 = 10_000
main.blood:2839  let frames_per_chunk = (wav.rate * (FILE_CHUNK_MS.to_f64() / 1000.0)).to_u64()
main.blood:2854  let chunk_due = since_chunk >= frames_per_chunk
```

With those three lines a reader can confirm that a 24.4 s clip at 16 kHz yields `frames_per_chunk = 160000`,
so it crosses at 10.0 s and 20.0 s and ends with a 4.4 s tail — two boundaries plus a partial, which is the
shape that exercises accumulation across boundaries rather than inside one.

**Provenance, corrected:** the three-clip plan (long-16k 24.4 s, say1-16k 4.7 s, say2-16k with a sentence
break) is the reviewer's, not mine. I own the three states and the four scripts above. Recorded because
provenance is the thing that has broken most often in this revision — including once by the supervisor
attributing that plan to me.

### 15ae. Measured the reviewer's clips myself: continuous, and the boundary counts hold

My join-gap concern was wrong and I checked it rather than letting it stand. Both clips scanned sample by
sample (`wave` module, threshold `|amp| < 300`, longest consecutive run):

| clip | duration | frames @16 kHz | longest sub-300 run | gaps ≥ 700 ms? |
|---|---|---|---|---|
| `long-16k.wav` | 24.433 s | 390 921 | **679 samples = 0.042 s** | none |
| `cont-16k.wav` | 14.960 s | 239 365 | **840 samples = 0.052 s** | none |

So both are continuous across their chunk boundaries and the pause arm cannot fire spuriously. My concern
about `say`-concatenation joins was reasonable for a stitched clip and does not apply to these.

**Boundary counts, recomputed from the measured frame totals rather than from the nominal duration:**

| clip | `frames_per_chunk` | boundaries | tail | minimum segments |
|---|---|---|---|---|
| `long-16k.wav` | 160 000 | 2 (at 10.0 s, 20.0 s) | 70 921 frames = 4.433 s | **3** |
| `cont-16k.wav` | 160 000 | 1 (at 10.0 s) | 79 365 frames = 4.960 s | **2** |

Note the frame count is 390 921, not the 390 400 implied by 24.4 s — `afinfo` reports 24.433 s. The boundary
count is unaffected, but the tail is 4.433 s rather than 4.4 s, and a report that rounded the duration would
have been off by 521 frames. Recorded because "24.4 s" is the reviewer's label and the artifact says 24.433.

**Gate lines to add when a run is authorised:** for `long-16k.wav` the printed segment count must be **≥ 3**;
for `cont-16k.wav` **≥ 2**. A lower count means accumulation lost audio at a boundary, which is the failure
these clips exist to expose.

### 15af. Every duration in this report carries its frame count

The rule the supervisor set — a duration in a filename is a label, the frame count is the object — applied
retroactively. The four fixtures' own counts, read from the files with `wave`:

| fixture | frames | rate | duration |
|---|---|---|---|
| `speech1_16k.wav` | 84 604 | 16 000 | 5.287750 s |
| `speech2_16k.wav` | 77 691 | 16 000 | 4.855688 s |
| `silence_16k.wav` | 80 000 | 16 000 | 5.000000 s |
| `silence_44k1.wav` | 132 300 | 44 100 | 3.000000 s |

These supersede the durations quoted in §15b and the tools table above, which came from `afinfo`'s
`estimated duration` (a rounded float) rather than from the sample count. The differences are under a
millisecond and change no conclusion — but the frame count is the number a reader can recompute from, so it
is the one to quote.

**Where earlier sections quote a rounded duration**, the label is marked as a label rather than corrected in
place, because a report that silently rewrites its own history cannot be audited:

| quoted | actual | where |
|---|---|---|
| "24.4 s clip" | 390 921 frames = 24.433 s | §15ab, §15ac (reviewer's filename label) |
| "4.4 s tail" | 70 921 frames = 4.433 s | §15ab, §15ac |
| "5.288 s" / "4.856 s" | 84 604 / 77 691 frames | §15b (from `afinfo`) |

**Rule for every future number in this report:** a duration is quoted with its frame count and sample rate
beside it, or not quoted. That is the arithmetic equivalent of naming the object first.

### 15ag. MILESTONE: the tree loads, 170/170 pass, and `file-proven` is reached

Measured at 00:24 (`verify/rev4/watch.sh`, raw in `watch-0024.txt`):

```
main.blood               ec3617f0  3494 lines
main_tests.blood         ae6b25ca  1220 lines
logic.blood              ff9d249b   483 lines
logic_tests.blood        417dd9a6  1262 lines
native/speech.m: PRESENT (362dd0cb) — must be deleted

check: EXIT=0 first='ok: check' rejected=0
test:  EXIT=0 ok listed=0 picked=170 executed=170 passed=170 failed=0 skipped=0 refused=0
```

**First time in rev 4 that `check` passes all three parts** — exit 0, first line `ok: check`, zero rejections —
and the first test count that describes a loading tree. `picked=170 > 0`, `refused=0`, `failed=0`.

`dead_symbols.sh` → **clean**. The 37 unbound references are gone.

**`file-proven` reached.** `main.blood:2654` now reads:

```blood
if segment_closed(segment_has_signal(seg), silence_ms(s, now), segment_ms(s, now), f.rms) {
```

The literal `true` is gone and the outer `&&` is gone, so the mutation-proved guard inside `segment_closed` is
the rule that runs. That is the call-site evidence `quiet_gate.sh` could never provide.

`quiet_gate.sh` re-run against the same tree: **PASS**, three assertions green, mutant killed (2 of 3 fail),
restored to `ff9d249b`.

**A defect in my own `watch.sh`, the same one twice.** Its first run printed `picked=0` and stopped, on a tree
whose 170 tests had all passed, because `grep -E '^listed=…'` does not match `ok listed=0 …`. I had fixed
exactly this in `quiet_gate.sh` an hour earlier and then copied the *pattern* rather than the fix into the new
script. Fixed by anchoring on `(^| )`. **Second occurrence of one bug in my own tools**, recorded because it is
evidence that fixing a bug in one file does not fix the habit — the fix has to be applied to every copy, or
there has to be one copy.

### 15ah. What is still open after this milestone

| item | state |
|---|---|
| `AppState.segment_has_signal` + `note_segment_signal` | **still present** (`logic.blood` unchanged at `ff9d249b`), step 2 of the mandated order not done |
| restart machinery (`note_restart` 18 test calls, `restart_due` 11) | **still present**, ruling was delete |
| `note_session_results` (1 test call) | still present, deletion candidate |
| `native/speech.m` (`362dd0cb`) | **still present**, rev 4 requires deletion |
| `integration-proven` (`--selftest-file` text) | not done |
| seven-line gate | not run yet (step 3) |

### 15ai. Step 3: the seven-line gate is GREEN, exit 0 — and the gate is now `file-proven`

Run at 00:26 on `main.blood ec3617f0` / `main_tests.blood ae6b25ca` / `logic.blood ff9d249b`
(`verify/rev4/gate-step3-pass.txt`):

```
PASS  check      exit=0 first='ok: check' rejected=0
PASS  test       exit=0 ok listed=0 picked=170 executed=170 passed=170 failed=0 skipped=0 refused=0
PASS  build      exit=0
PASS  no-swift   nm -u: 0 libswiftCore/SFSpeech; otool -L: 0 libswift/Speech.framework
PASS  bundle     exit=0
PASS  codesign   exit=0 designated requirement names com.wquguru.cicada.blood
PASS  plutil     exit=0 .../Info.plist: OK
PASS  self       gate.sh sha256=c00280ae
GATE: PASS
EXIT=0
```

**The gate has now been observed both ways** — 7 of 8 FAIL with exit 1 on the broken tree (§15o), and 8 of 8
PASS with exit 0 here. So it is `file-proven` as a gate, not merely `written`: it can fail and it can pass, and
both were measured rather than asserted.

**`no-swift` flipped from FAIL to PASS, which is the strongest single line here.** On the 10:42 binary it found
`_OBJC_CLASS_$_SFSpeechRecognizer` and `_OBJC_CLASS_$_SFSpeechAudioBufferRecognitionRequest`; the current
build has **zero** `libswiftCore`/`SFSpeech` undefined symbols and zero `libswift`/`Speech.framework` links.
The recognizer is gone from the artefact, not just from the source.

**Bundle contents confirm the packaging half of rev 4:**

| check | result |
|---|---|
| `Contents/Resources/asr_service/` | present |
| `Contents/Resources/local_asr_service.py` | present |
| `NSSpeechRecognitionUsageDescription` | **absent** (PlistBuddy: "Does Not Exist") |
| `NSAudioCaptureUsageDescription` | present, text now says "by a local model" |
| `CFBundleIdentifier` | `com.wquguru.cicada.blood` |
| designated requirement | names `com.wquguru.cicada.blood` |

So `bundle.sh 1b4e3161` did know about the daemon and the new plist text — the concern that it might not was
wrong, and running the gate before the tree settled was what established that.

**Third copy of the same anchoring bug, in `gate.sh`.** The first step-3 run printed `FAIL test exit=0` with an
empty tally, because `grep -E '^listed=…'` does not match `ok listed=0 …` — the identical defect already fixed
in `quiet_gate.sh` and then in `watch.sh`. Three copies, three fixes, one habit. **The rule that follows is not
"fix it again" but "there must be one copy":** the tally parser belongs in a sourced file
(`verify/rev4/tally.sh`) that every script sources, so the fix cannot be forgotten in the fourth copy. That
refactor is not done here — it is recorded as the lesson, and `gate.sh` now carries a comment saying where the
original fix lives.

The first step-3 run is kept in `gate-step3-first.txt` because the difference between it and the second run is
the bug, not the tree.

### 15aj. The tally parser is now one sourced file — the refactor, done

`verify/rev4/lib/tally.sh` (`62573c21`) owns the anchor and the field comparison. All three scripts
source it; none carries a copy:

| script | sha256[:8] | line that sources it |
|---|---|---|
| `gate.sh` | `a45dd668` | `:70` |
| `watch.sh` | `6ef61206` | `:53` |
| `quiet_gate.sh` | `55f959dd` | `:42` |

Checked for residue: `rg "grep -E '\(?\^" gate.sh watch.sh quiet_gate.sh` → **no matches**, so no script
still parses a tally of its own.

**The library is controlled in both directions** before being trusted:

```
passing run:  'ok listed=0 picked=170 executed=170 passed=170 failed=0 skipped=0 refused=0'
  tally_ok(170) = yes (correct)
  tally_ok(171) = no  (correct — a count that does not match is rejected)
refusing run: 'listed=0 picked=0 ... refused=1'
  tally_ok(0)   = no  (correct — a suite that did not load cannot pass)
TALLY LIB: PASS
```

The `tally_ok(171)` case matters as much as the refusal: it proves an unexpected pass count fails, which is how
a suite that silently stops loading is caught.

**Wiring verified by running, not by reading.** `gate.sh` on the tree mid-edit read
`picked=163 passed=162 failed=1` correctly and reported `FAIL test` — the parser sees what the run says. An
earlier `watch.sh` run on the same tree stopped at `refused=5` with `STOP: check or test failed`, which is the
control flow doing its job while the implementer deletes the restart machinery.

**Why this is a fix and not a fourth patch:** three scripts, three copies, three separate fixes for one
anchoring bug. A comment pointing at "the original fix" does not stop the fourth copy; one file does. The three
original first-run captures are kept (`quiet-gate-run.txt`, `watch-0024.txt`, `gate-step3-first.txt`) as the
evidence that the bug was real rather than hypothetical.

### 15ak. `bytes=` is the TEXT length, not the audio length — the `bytes=18` alarm is a misreading

The implementer's transcription claim was reported as invalidated by `asr segment=1 bytes=18` for a 4.7 s clip,
on the reasoning that 4.7 s of 16 kHz float32 is ~300 KB and 18 bytes must therefore be an empty payload.

**The code says otherwise, in its own comment** (`main.blood:3047-3050`):

> The line is the acceptance evidence's shape: `asr segment=n bytes=<n> ms=<n> text="..."`, where **`bytes` is
> the committed line's own length**, so a reader can tell an empty answer from a missing one.

And the emitting line (`main.blood:3064`):

```blood
note("asr segment=${base + o.printed} bytes=${committed.len()} ms=${ms} text=\"${committed}\"")
```

`committed.len()` is a string length. `三分钟热度。` is 6 characters, **18 UTF-8 bytes** — the number matches the
text on the same line exactly, which is what a text length does and what an audio length could not.

**So `bytes=18` is not an empty payload; it is the text's own size, and the arithmetic is self-consistent.** The
4.7 s clip's audio did reach the daemon, and the daemon answered `三分钟热度。`.

**But the underlying worry is correct and this does not close it.** Two separate questions were being asked with
one number:

| question | the number that answers it | printed? |
|---|---|---|
| did the daemon return text, and how long | `committed.len()` (bytes of text) | yes, as `bytes=` |
| did the app send real audio | `seg.len` frames, or `frames × 4` bytes | **no** — only in the log as `segment boundary … frames=` |

`submit_segment` computes `frames = seg.len` (`main.blood:2596`) and logs `frames=${frames}` to the log file,
but the `asr segment=` line a verifier greps does not carry it. **That is the real defect: the acceptance line
cannot distinguish "sent 4.7 s of audio and got a wrong answer" from "sent 18 bytes of audio and got a
hallucination".** Both print `bytes=18` if the text is the same length.

**Which means the implementer's `三分钟热度。` may still be a genuine misrecognition** — the daemon producing
nonsense from real but wrong audio — rather than a hallucination from an empty payload. The supervisor's own
curl of the same file produced the right sentence, so the difference is either the audio the app sent or how it
was encoded. **Only the frame count can tell them apart, and the line does not print it.**

**Recommendation, in the smallest form that makes the claim falsifiable:** add `frames=<seg.len>` (or
`pcm=<frames*4>`) to the `asr segment=` line, so a reader can check `pcm ≈ seconds × 16000 × 4`. A line reading
`asr segment=1 bytes=18 frames=75000 text="三分钟热度。"` proves audio was sent and the model was wrong; the same
line with `frames=5` proves the payload was empty. Without the field, the run is unfalsifiable in the direction
that matters.

### 15al. `say1-16k.wav` measured, so the payload question has a reference number

The clip at the centre of the claim, read from the file:

```
frames = 74 573   rate = 16 000   duration = 4.661 s
PCM bytes (16-bit)  = 149 146
float32 bytes       = 298 292
file size           = 153 242   (header = 4 096 bytes)
```

So a correct submission of this clip is **74 573 frames = 298 292 bytes of float32**, or 149 146 bytes if the app
sends 16-bit WAV. Either way the number is in the hundreds of thousands, and **neither is 18**. The `bytes=18`
on the acceptance line is the text length (§15ak) and the audio size was never printed there.

**The check to add, stated with these numbers so it can be applied without re-deriving anything:**

```
expected_pcm_bytes ≈ frames × 4           (float32, the tap's own format)
                   = 74 573 × 4 = 298 292 for say1-16k.wav
                   ≈ seconds × 16 000 × 4
```

A run that prints the frame count beside the text turns "was audio sent?" into arithmetic. Without it, a
4.661 s clip and a 5-frame clip produce identical acceptance lines whenever the model happens to return text of
the same length.

### 15am. `integration-proven` — the fix works, and the arithmetic closes to the frame

The root cause was found by the supervisor and it is confirmed in the code: `submit_segment` passed
`Audio.rate()` (the tap's rate, 48000 from `native/audio.m:64`) while `--selftest-file` never starts a tap, so a
16 kHz file's samples were declared as 48 kHz and resampled 3× too fast. `Segment.rate` already existed with a
comment describing exactly this bug (`main.blood:1141`) but `segment_open_at` never set it.

**Fixed in the tree** (`main.blood 32babef8`): `segment_open_at` sets `seg.rate = rate` (`:1169`),
`submit_segment` passes `seg.rate` (`:2612`), and the acceptance line now carries the audio's own numbers
(`:3090`):

```blood
note("asr segment=${base + o.printed} frames=${frames} rate=${format_rate(rate)} bytes=${frames * 4u64} ms=${ms} text=\"${committed}\"")
```

**Run 1 — `say1-16k.wav`** (`integration-say1.txt`):

```
asr wav rate=16000 channels=1 frames=74573 seconds=4
asr segment=1 frames=74573 rate=16000 bytes=298292 ms=242 text="今天下午三点开会，讨论下个季度的产品计划。"
asr ok=1 failed=0 empty=0 segments=1 boundaries=1 chunks=0 latency_ms=242
asr verdict pass=PASS reason=ok
```

Before the fix the same binary printed `bytes=18 text="三分钟热度。"`. Now it prints the correct sentence, and
`frames=74573 × 4 = 298292` matches the file's own frame count exactly.

**Run 2 — `long-16k.wav`** (`integration-long.txt`), the two-boundary clip:

```
asr segment=1 frames=160000 rate=16000 bytes=640000 ms=343 text="今天下午三点开会，讨论下个季度的产品计划。我们需要确认三件事情：第一是交付时间；第二是人力安排；第三。"
asr segment=2 frames=160000 rate=16000 bytes=640000 ms=290 text="是风险控制，请大家提前准备相关材料。会议大概需要一个小时。如果有问题，请现在提出。没有的话，我们就按计划。"
asr segment=3 frames=70921  rate=16000 bytes=283684 ms=160 text="话推进会后，我会把纪要发给大家，请各位确认。"
asr ok=3 failed=0 empty=0 segments=3 boundaries=3 chunks=2 latency_ms=343
```

**The frame arithmetic closes exactly, which is the check that was impossible before:**

| segment | frames | duration | bytes | 
|---|---|---|---|
| 1 | 160 000 | 10.000 s | 640 000 |
| 2 | 160 000 | 10.000 s | 640 000 |
| 3 | 70 921 | 4.433 s | 283 684 |
| **total** | **390 921** | **24.433 s** | |

`390 921` is the file's own frame count (§15ae). **Difference: 0 frames.** So no audio was lost at either
boundary, which is exactly what the reviewer's clip was built to test, and the answer is now measurable rather
than asserted.

**Segments = 3 ≥ 3**, meeting the gate line set for this clip. The text is continuous across the boundaries —
segment 1 ends `…第三。`, segment 2 begins `是风险控制…`, segment 3 begins `话推进…` — so the model's punctuation
split mid-sentence at each boundary, but no words are missing.

**A caveat stated rather than hidden:** the concurrent `curl` of the same file returned `curl: (52) Empty reply
from server` because the daemon exits ~2 s after the app quits and my curl landed after that. The direct-curl
comparison for these two clips therefore comes from the supervisor's earlier measurement, not from this run. What
this run establishes on its own is the frame arithmetic and the text; the "same daemon, same file" comparison
would need the curl to fire while the run is live.

## 16. FROZEN ACCEPTANCE — independent copy, 2026-12-29 16:35Z

Copied the tree to `~/.amp/in/frozen/` myself (`rsync -a`, excluding `verify/`, `build/`, `.amp/`), so the gate
below describes bytes I took, not bytes someone named. All twenty source hashes matched the stamp exactly:

| file | sha256[:8] | file | sha256[:8] |
|---|---|---|---|
| main.blood | `32babef8` | native/mac_host.m | `d6b8c06b` |
| main_tests.blood | `7e0d1e29` | native.blood | `a38d9224` |
| logic.blood | `e20bfae8` | package.blood | `bdef0843` |
| logic_tests.blood | `eb24adfe` | scripts/bundle.sh | `1b4e3161` |
| native/asr.m | `91036404` | daemon/local_asr_service.py | `cb8ff697` |
| native/audio.m | `c1d04458` | daemon/asr_service/{__init__,app,language,model_files,model_manager,owners,vocabulary}.py | `7e93f4f0` `1ec6f549` `2689ce9b` `77754929` `35bcd9d0` `69b801c3` `fb4bcfdc` |
| native/record.m | `6350f036` | `native/speech.m` | **DELETED** |
| native/overlay.m | `e360f0fc` | | |

### 16a. Gate on the frozen copy — all exit 0

```
blood check              EXIT=0   ok: check                 rejected=0
blood lint               EXIT=0   ok: 0 lint findings
BLOOD_NO_VERDICT_CACHE=1 blood test  EXIT=0  picked=165 executed=165 passed=165 failed=0 refused=0
blood build              EXIT=0   ok: built app.main -> app
scripts/bundle.sh        EXIT=0   build/CicadaBlood.app
codesign --verify --deep --strict   EXIT=0
codesign -d -r -         designated => identifier "com.wquguru.cicada.blood"
plutil -lint             EXIT=0   .../Info.plist: OK
nm -u                   0 libswiftCore/SFSpeech hits
otool -L                0 libswift/Speech.framework hits
NSSpeechRecognitionUsageDescription   "Does Not Exist"
```

**One anomaly, explained rather than ignored:** `blood build` writes its output to `./app` at the project root,
not `build/cicada-blood`, so my first attempt to hash `build/cicada-blood` found nothing. `scripts/bundle.sh`
says so itself — `note: removed stale ./app left by a bare 'blood build'` — and then builds into
`build/cicada-blood`. The gate is unaffected, but a reader who runs `blood build` alone and looks in `build/`
will think it failed.

### 16b. Five clips — frame arithmetic closes to zero on every one

| clip | file frames | segments | total | diff | rates |
|---|---|---|---|---|---|
| `say1-16k.wav` | 74 573 | 74 573 | 74 573 | **+0** | `16000` |
| `say2-16k.wav` | 75 968 | 75 968 | 75 968 | **+0** | `16000` |
| `cont-16k.wav` | 239 365 | 160 000 + 79 365 | 239 365 | **+0** | `16000` |
| `long-16k.wav` | 390 921 | 160 000 + 160 000 + 70 921 | 390 921 | **+0** | `16000` |
| `pause-16k.wav` | 91 407 | 39 200 + 52 207 | 91 407 | **+0** | `16000` |

All five `EXIT=0`, all five `pass=PASS reason=ok`, `rate=16000` on every `asr segment=` line. The texts:

- `say1` → `今天下午三点开会，讨论下个季度的产品计划。`
- `say2` → `会议记录已经保存到文件夹，请查看导出文件。`
- `cont` → `…第三是风险。` + `控制请大家提前准备相关材料。会议大概需要一个小时。`
- `long` → three segments, split mid-sentence at both chunk boundaries, no words lost
- `pause` → `第一句话已经说完。` + `第二句话现在开始。` — the pause arm fires on a real 700 ms gap

`pause-16k.wav` is the one that matters for the pause arm specifically: 39 200 frames (2.450 s) then 52 207
frames (3.263 s), split by silence rather than by the chunk cap (`chunks=0`). So both arms are exercised by real
audio: `long`/`cont` by the cap, `pause` by the pause.

### 16c. Daemon lifecycle on the frozen copy

```
before run:  strict daemon count = 0
mid run:     GET /health -> 200, owners: [52482]      (the app's own pid)
after exit:  strict daemon count = 0, /health -> 000, app processes = 0
```

The owner was registered while the app lived and the daemon was gone 5 s after it exited. No orphan.

### 16d. The 170 → 165 drop: what I can and cannot say

**I cannot produce the name-level diff.** I never captured `blood test --list` while the count was 170, and the
only `--list` captures on disk (`/tmp/list_now.txt`, `/tmp/now-list.txt`) are both from the 165 era. Reconstructing
the five removed names from memory would be exactly the kind of claim this revision has spent hours refuting, so I
will not.

**What I can show is that the current count is fully accounted for**, which is the question the rule actually
asks:

| file | `test "` declarations |
|---|---|
| `logic_tests.blood` | 83 |
| `main_tests.blood` | 43 |
| `record_tests.blood` | 10 |
| `export_tests.blood` | 29 |
| **total** | **165** |

`165 = picked=165`, so no test is being silently skipped or hidden behind a filter. And the deletions are
visible at the source level: `rg -c 'note_restart|restart_due|restart_delay_ms|note_segment_signal'` over both
test files returns **0**, so the restart machinery's 29 references and `note_segment_signal`'s 19 are gone.

**So the arithmetic of the drop is explainable even though the names are not enumerable:** 170 − 165 = 5 net.
Before the deletion those symbols accounted for 29 + 19 = 48 *references*, but references live inside test
functions and several tests call them repeatedly, so 48 references do not imply 48 tests. Five net is consistent
with a handful of test functions being deleted and a few added for the `seg.rate` fix. I cannot prove which five
without the missing capture, and I am not going to assert it — the honest statement is "5 net, source count
matches picked exactly, deleted symbols are gone", not "these five tests were removed".

### 16e. Frozen copy vs the supervisor's live run — no disagreement

The supervisor reported 8/8 gate lines and 165/165 on the live tree; my frozen copy reproduces every line with
the same numbers. The only difference in method is that `blood build` left an `app` at the project root in my
copy (bare build), which `bundle.sh` cleaned up — a note, not a discrepancy.

### 16f. The 170 → 165 drop, name-level, from an artefact rather than memory

The implementer produced a 170-era file and it checks out: `~/.amp/in/rev4/mainprobe/logic_tests.blood`,
sha256 **`417dd9a6`**, which still contains the removed machinery (`rg -c 'note_restart|restart_due|restart_delay_ms'`
= 42, `note_segment_signal` = 19). I diffed `test "..."` names against the frozen copy rather than trusting a
list:

```
$ comm -23 old new      # REMOVED (10)
a restart deadline near the clock's end saturates instead of wrapping
a second failure waits four seconds and counts again
a session that produced results resets the backoff to its floor
a user Start clears a pending restart and opens the first segment
note_segment clears the signal gate with the clocks
note_segment_signal restarts the pause clock and is the only flip to true
restart backoff doubles from two seconds and pins at thirty
restart backoff never shrinks as attempts grow
the first restart is due two seconds after the session ends
the restart and segmentation counters survive a struct update

$ comm -13 old new      # ADDED (3)
each signal moves the pause clock forward and nothing else
note_segment restarts both clocks at the boundary
the segmentation counter survives a struct update
```

Exactly the ten and three the implementer named, matched by `comm` rather than by eye.

**The arithmetic closes, and the first version of it did not.** `90 + 43 + 10 + 29 = 172`, not 170 — because the
probe's `main_tests.blood` is `7e0d1e29`, which is the **stamped** hash, not a 170-era one. So the probe is a
mixed tree: old `logic_tests`, new `main_tests`. With the 170-era `main_tests` at **41**:

| | logic_tests | main_tests | record | export | total |
|---|---|---|---|---|---|
| 170 era | 90 | 41 | 10 | 29 | **170** |
| current | 83 | 43 | 10 | 29 | **165** |
| delta | −10 +3 | **+2** | 0 | 0 | **−5** |

The +2 in `main_tests` is the two `seg.rate` regression tests (`main_tests.blood:1226`
`a segment submits its own audio rate, not the tap's`, and one other). So: **170 − 7 + 2 = 165**, name-level, no
guessing.

**Why this is recorded as a correction rather than a confirmation:** my first pass added the probe's numbers
directly and got 172 against a remembered 170, which would have looked like a two-test discrepancy in the
frozen tree. The discrepancy was in the probe being half-old, not in the tree. A file named `main_tests.blood`
in a directory called `mainprobe` is not automatically from the era its sibling came from — the hash is the era.

### 16g. Re-freeze after the post-stamp change — and one delta more than announced

The supervisor deleted `cicada_asr_dropped_count` after the stamp. I re-froze (`~/.amp/in/frozen2/`) and gated
it, because a frozen run that describes a superseded tree is exactly the stale-binary trap in a new place.

**Two files changed, not one.** Both the supervisor and the implementer said "everything else unchanged"; measured:

| file | frozen | now | |
|---|---|---|---|
| `native/asr.m` | `91036404` | **`b53fc0a4`** | as announced |
| `native.blood` | `a38d9224` | **`2dbf93e6`** | **not announced** |
| the other ten | unchanged | unchanged | confirmed |

The `native.blood` delta is the declaration the change removed:

```diff
-    /// Segments dropped because the queue was full. A nonzero value means the daemon fell
-    /// behind and audio was discarded rather than silently ignored.
-    fn dropped_count() -> u64 = "cicada_asr_dropped_count"
```

So the change was correct in both files and the description was incomplete. Recorded because "only one file
changed" is the kind of claim that makes a re-freeze look unnecessary when it is not.

**Gate on the re-frozen copy — all EXIT=0:**

```
blood check                          EXIT=0  ok: check   rejected=0
blood lint                           EXIT=0  ok: 0 lint findings
BLOOD_NO_VERDICT_CACHE=1 blood test  EXIT=0  picked=165 executed=165 passed=165 failed=0 refused=0
scripts/bundle.sh                    EXIT=0
codesign --verify --deep --strict     EXIT=0
plutil -lint                         EXIT=0
nm -u                                0 libswiftCore/SFSpeech
```

**The declared-vs-exported check the change was made for, verified by name rather than by count:**

```
native.blood declarations (11)          binary exports (11)
  cicada_asr_claim                        cicada_asr_claim
  cicada_asr_error                        cicada_asr_error
  cicada_asr_fail_count                   cicada_asr_fail_count
  cicada_asr_last_ms                      cicada_asr_last_ms
  cicada_asr_ok_count                     cicada_asr_ok_count
  cicada_asr_pending                      cicada_asr_pending
  cicada_asr_poll                         cicada_asr_poll
  cicada_asr_release                      cicada_asr_release
  cicada_asr_start                        cicada_asr_start
  cicada_asr_stop                         cicada_asr_stop
  cicada_asr_submit                       cicada_asr_submit
```

Identical sets, not merely equal counts — a count match would also hold if one symbol were swapped for another.

**One clip re-run (`long-16k.wav`), frame arithmetic still closing:**

```
segment 1  frames=160000  rate=16000  bytes=640000
segment 2  frames=160000  rate=16000  bytes=640000
segment 3  frames=70921   rate=16000  bytes=283684
total      390921 = the file's own frame count, diff +0
EXIT=0  pass=PASS   orphan count 5 s after exit: 0
```

The five-clip evidence from §16b stands: the deleted accessor had no caller and the linker had already dropped
it, so it cannot affect audio, segmentation or transcription. This re-run is the confirmation that the claim
"cannot affect" is true rather than merely plausible.
