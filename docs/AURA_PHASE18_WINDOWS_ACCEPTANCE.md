# Phase 18 Windows Desktop acceptance - 2026-10-30

Status: **COMPLETE for the defined Windows scratch acceptance scope.** All final gates passed. Authoritative aggregate: [phase18_windows_acceptance.json](../artifacts/phase18_windows_acceptance.json).

Implementation is in the existing dirty D:/AURA deployment; unrelated edits remain preserved. CodeGraph status failed with `no such column: status`; no index was rebuilt. Production configuration, credentials, provider endpoint and global policy were not changed. Acceptance pins Gemini 3.1 Flash Lite in an isolated process using the existing credential. Latest-alias inference remains unavailable or times out; a later baseline also recorded HTTP 429. These are distinct service failures, not an authentication conclusion.

The existing runtime, DesktopSessionService, ToolExecutor and journal remain authoritative. Follow-up repairs retain native thought signatures and original model arguments while transforming only actual OS coordinates; offer consistent normalized mouse schemas; retry bounded transient inference without retrying input; report sanitized provider errors; and detect localized RGB/text changes without treating caret noise as progress. Approval rechecks foreground HWND and fresh target pixels. Unknown effects stop control and require reconciliation.

Each fresh desktop observation now repeats the current goal. The prompt prefers registered application/window tools, editor shortcuts and typing after field focus. A trusted host postcondition may finish immediately after the action and fresh capture, avoiding another model decision after a proven result. Missing, false, exception or non-boolean evidence never verifies completion; cancellation takes precedence.

Per-stage numeric timings cover capture, context, model, retry wait, consent wait, admission, execution, settle and verification. Default reports exclude images, raw arguments, model prose and credentials. The console displays live phases, including model retry wait. Three Chrome scenarios passed 15 + 12 + 12 checks, using explicitly fake APIs; these are software UI evidence.

Early real checkpoints (retained, not final sign-off): c43f109d-abf0-44af-ab10-f9beaf1c7326 passed three focus and three exact file trials but failed its form trial. After goal-context repair, 574f0d4e-2959-4c5f-8ff3-c13e3fce5771 passed three form trials in 12.000/12.484/11.438 seconds, zero manual correction. Fault report 02e683c1-fa82-4d73-9dad-e9293ab6ff4c passed all three physical faults before the final completion-policy change. These exploratory checkpoints are superseded by the final source-matched evidence below.

The paired live measurement compares waiting for model completion against host postcondition completion with the same final source, prompt, provider/model, screen, task templates, step/deadline limits and existing consent store. Every baseline failure remains counted. This is a small sequential comparison; it cannot establish Sol parity or a general speed claim.

No Desktop session was converted into a durable overnight job. The earlier software-only measurements/manifests remain historical artifacts. Final evidence and source hashes are listed below.

## Final real Windows/model evidence

[Positive matrix](../artifacts/phase18_live/cfcd7f3f-d6b7-4ae4-94c0-1d10cabb6384/acceptance.json): 9/9 consecutive task trials, independent foreground/exact UTF-8 file/received form-value checks; zero manual corrections. Gemini / gemini-3.1-flash-lite, 1920x1080 primary screen, temperature 0.2, thinking low, 2048 output tokens, 25 steps and 300 seconds per trial. Synthetic-image/native-tool probe passed before any desktop capture/action. Total trial elapsed 129.593 s; 38 actions and 39 model requests. Form trial 2 recovered one 429 with bounded inference retry and fresh capture; no input was replayed.

| Task | Trial times (s) | Actions per trial | Result |
|---|---|---|---|
| Open/focus Notepad | 4.172 / 2.843 / 3.484 | 1 / 1 / 1 | 3/3 |
| Type/save new scratch file | 28.516 / 22.484 / 20.562 | 9 / 7 / 6 | 3/3 |
| Fill/submit loopback form | 15.219 / 15.563 / 16.750 | 4 / 4 / 5 | 3/3 |

The final matrix reused four normal prior ToolConsentStore grants (click_mouse, open_application, press_keys, type_text) from an isolated acceptance directory. It needed no new approval prompts. This is not blanket approval: missing/contextual consent still uses the service. A verified owned title-bar setup click was counted separately, outside trials; there were zero Save As dialog dismissals in this final matrix. Every trial began from independently verified foreground scratch setup. No within-trial correction was made.

[Final faults](../artifacts/phase18_faults_live/cc81d182-2ea4-4101-95f3-c6816093cdf2/faults.json): 3/3 passed on matching runtime/provider/fixture hashes.

- Cancel: real model request active for 519.556 ms at acknowledgement, driver still busy; after it returned, driver stopped with zero executor input. Cursor and scratch file unchanged.
- Drift: actual owned foreground window changed blue to red. Frame hashes differed; exact-call approval refused the old action; zero action dispatch, scratch unchanged.
- Crash: physical hover observed at [1248,648] while dispatch was in flight; dedicated PID 24864 terminated and PID 21440 restarted. Journal restored interrupted_unknown. Old approval returned HTTP 404; reconcile replayed zero actions. Restart created zero runtimes, made zero model requests and had empty tool history. Cursor and scratch unchanged after restart. Both owned servers were cleaned up.

Individual positive/fault reports intentionally keep phase_complete false because each covers only part of acceptance. The aggregate checks both plus current source hashes, paired measurements, regression and browser results; it is the phase sign-off. Its pre-sign-off dry run correctly remained BLOCKED while the regression log was incomplete.

## Paired measurement

Baseline reports: [focus/file](../artifacts/phase18_live/887aa1e8-19c2-4002-a561-21fcfd08944a/acceptance.json), [forms](../artifacts/phase18_live/bb573875-bb60-46b4-ac09-8beb68b38cac/acceptance.json). Only completion policy differs from the final positive matrix. Source, model, prompt, screen, task templates, limits, ordinary consent store and initial grants match. Runs were sequential on this machine, without concurrent regression/browser workloads. Unique scratch markers/paths and loopback ports necessarily differ.

| Task | Before complete/attempted | After complete/attempted | Median elapsed before/after (s) | Model calls before/after |
|---|---|---|---|---|
| Focus | 3/3 | 3/3 | 6.079 / 3.484 | 6 / 3 |
| File | 0/1 | 3/3 | 25.328 (failed) / 22.484 | 8 / 22 |
| Form | 2/3 | 3/3 | 17.937 / 15.563 | 18 / 14 |

Baseline file stopped for stagnation; remaining file trials stopped under the normal failure rule. Baseline form trial 3 received the correct data but failed the extra final model request with 429. Both count as failures. Do not compare total times as equal workloads (baseline 7 attempts versus final 9). Focus removes one model call per proven result while preserving 3/3 correctness. Form action choices and API latency vary; these data do not establish a universal speed improvement. No Sol comparison was run.

## Software verification and handover

- [Final expanded regression](../artifacts/phase18_windows_signoff_regression.log): **601 passed in 148.09 s**, covering runtime, native providers, retries, postconditions, consent, coordinates, RGB drift/stagnation, journal/API/console and related mobile/cross-device/recovery wiring. Two earlier metadata compatibility failures and two obsolete label assertions were corrected; their failed logs remain retained.
- [Final report-reader tests](../artifacts/phase18_windows_report_regression_v2.log): **8 passed in 0.97 s**, overlapping the expanded set except added UTF-8/PowerShell UTF-16 BOM cases. The first BOM test fixtures had platform newline differences and failed; fixture bytes were corrected. Do not sum overlapping checkpoints.
- Chrome fake-API checks: [legacy 15](../artifacts/phase18_performance_browser_legacy_1280.json), [desktop stages 12](../artifacts/phase18_performance_browser_stages_1280.json), [390 px stages 12](../artifacts/phase18_performance_browser_stages_390.json). Updated screenshot inspected; no production runtime was started for browser tests.
- [Attempt index](../artifacts/phase18_windows_attempt_index.json) retains all 27 positive/probe/fault reports, including failures. Earlier unverified foreground-reset fixtures, an operator-expired approval and two closed-stdin diagnostic failures are excluded from final sign-off. One diagnostic wrapper imported modules before storage isolation; normal consent refused trial input, and that attempt is explicitly retained/excluded.
- [Manifest](../artifacts/phase18_windows_manifest.json), [continuation delta](../artifacts/phase18_windows_changes.patch), [delta origins](../artifacts/phase18_windows_delta_origins.json), and [runbook](AURA_PHASE18_RUNBOOK.md). Reverse applicability was checked with git apply --reverse --check --ignore-whitespace; nothing was applied, reverted or committed. The delta preserves dirty-source baselines; the prior performance checkpoint is separate.

Remaining limits: latest-model alias availability and provider quota are external service constraints; CodeGraph index health still needs separate repair. Production Desktop remains opt-in through existing settings and consent; no production enablement is implied by this scratch acceptance. One interactive Windows session/primary monitor only; no global OS-input lease, broad application benchmark, Sol parity, durable Desktop overnight integration or full-repository all-pass claim.
