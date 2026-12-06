> Historical checkpoint. Continuing Windows acceptance and its current status are recorded in [AURA_PHASE18_WINDOWS_ACCEPTANCE.md](AURA_PHASE18_WINDOWS_ACCEPTANCE.md). Earlier blocked/zero-action counts below describe that checkpoint only.

# Phase 18 Windows Desktop follow-up — 2026-10-30

Status: **software implemented; physical acceptance BLOCKED. Phase 18 is not complete.**

Work was applied to the existing dirty deployment at `D:/AURA`, preserving the previous implementation and unrelated changes. Targeted pre-edit source/state copies are outside the repository at `%TEMP%/aura-phase18-b2327fbb-a03a-4a29-af1d-a2ad8cf89999`. CodeGraph status failed with `no such column: status`, without a recovery instruction; the index was not rebuilt.

## Live blocker and evidence

The existing Gemini configuration and credentials were used. The synthetic image/native-function probe made no desktop capture or application action. Interactive Windows was available.

| Probe | Outcome | Evidence |
|---|---|---|
| Original 2026-10-28 | HTTP 503 / provider_unavailable | `artifacts/phase18_live/378d19b7-3d55-40ef-96d7-2a8023a12d42/acceptance.json` |
| Follow-up before edits | timeout | `artifacts/phase18_live/ecedbe08-c4ae-43d7-9397-f374344a8d3f/acceptance.json` |
| Follow-up with measured diagnostics | timeout, 61,438 ms; Gemini / gemini-flash-latest | `artifacts/phase18_live/d87dbdb1-7a72-4d54-b772-9e560ae2e383/acceptance.json` |

Latest summary: `artifacts/phase18_live_acceptance.json`. Positive Windows attempts: **0 of 9**; completion rate is **unmeasured**, not 0%. Physical cancellation, screen drift before approval and server-crash scenarios are **NOT_RUN**. No provider, endpoint, credential or production permission was changed. Service recovery remains an external blocker; the implementation did not substitute a fake answer or another provider.

Errors now distinguish authentication, quota/rate limits, connection, timeout, unavailable service, model/endpoint not found, rejected requests, declared image/native-tool incompatibility, malformed responses, missing/wrong native calls and wrong visual markers. Public probe results include provider/model, elapsed milliseconds and numeric HTTP status where present. They exclude request bodies, exception messages, keys and endpoints. A contract failure does not by itself identify an unsupported capability.

## Implemented behavior

The existing ComputerUseRuntime owns bounded numeric stage telemetry: capture (including image encoding), context, model, confirmation wait, admission (including the pre-dispatch journal marker), execution, verification and settle. Status exposes the current phase even while the model is blocked. Completed metrics persist through the existing journal; a restarted active phase becomes interrupted_unknown, with no action replay. Metrics are aggregates, not an unbounded event/image log. Stage sums are not the end-to-end elapsed time.

Desktop requests retain only the newest screen image in model context. Actual capture still occurs before planning and after an action; confirmation still observes and checks drift before dispatch, then observes its result. A newly captured immutable RGB frame with identical dimensions/bytes reuses one cached JPEG; identical encoded pixels avoid another decode. Permission checks and capture run before any cache hit. Changed pixels and geometry invalidate reuse. No click sequence is planned against an old screen. The system prompt prefers registered application/window tools and keyboard shortcuts when appropriate.

The 350 ms default settle remains for ordinary actions. Cancellation now wakes that wait immediately. TIMEOUT/UNKNOWN executor results stop Desktop execution and block new tasks in that live service. An abandoned tool helper may remain alive: stop/restart the dedicated executor before new control, then inspect/reconcile. Read-only reconciliation does not prove that helper has stopped. Step ceilings, consent, policy, capture/cloud guards and pre-dispatch journal writes remain authoritative.

The console displays the current phase and measured durations, preserves cancellation-versus-driver-completion wording, and renders dynamic values as text. Approval wait polls status without overlapping requests. Terminal sessions stop polling.

The acceptance harness reads current settings and stored credentials, isolates mutable storage/log/consent paths before Aura imports, and uses the normal tool factory without starting the production runtime/daemon. It no longer contains a blanket GUI approval callback. Operator decisions use the ordinary bounded confirmation method; absent an interactive operator, a required confirmation records BLOCKED. Reports omit goals, raw arguments, model text and screenshots. File/foreground verification stays independent; the form verifier requires the exact parsed marker field. Failure records, approvals and all three unrun physical fault requirements remain explicit.

## Controlled before/after measurements

This is a **fake-provider software benchmark**, separate from live model/Windows acceptance. It reads preserved pre-edit sources for the baseline and runs the final implementation in a separate process. Both use the same 100x60 frame, one fake click, two model requests, zero settle, the same policy and five trials with an isolated in-memory database.

| Metric | Baseline | Follow-up |
|---|---:|---:|
| Completed trials | 5/5 | 5/5 |
| Recorded actions per trial | 1 | 1 |
| Real capture-function invocations per trial | 4 | 4 |
| Images per model request | 2 | 1 |
| Image URL payload across ten requests | 20,220 bytes | 10,110 bytes |
| Manual corrections/interventions | 0 | 0 |
| Median local elapsed | 1.746 ms | 2.162 ms |

The measured payload reduction is **50%**. Local elapsed increased by 0.416 ms in this small sample; instrumentation and process warm-up are included. **No speed improvement is established.** There is no paired live-model timing or Sol comparison. Pixel/permission regression tests separately show that identical frames reuse encoding while changed frames and revoked permissions remain effective.

Authoritative benchmark evidence: `artifacts/phase18_loop_baseline_isolated.json` and `artifacts/phase18_loop_after_final.json`. The earlier exploratory `phase18_loop_before.json` is a failed fake run (missing capability registration); `phase18_loop_before_verified.json` is superseded by the fully isolated baseline. The intermediate `phase18_loop_after.json` measured 1.836 ms. These failures/explorations were retained and are not included in the final comparison.

## Verification and remaining work

Expanded regression: **555 passed in 131.06 seconds** across 20 runtime/provider/consent/coordinates/recovery/console modules. After the final harness setup-failure reporting amendment: **125 passed in 8.08 seconds** across the five affected modules, including **27 new performance/safety cases**. These checkpoints overlap and must not be summed. Logs: `artifacts/phase18_performance_regression.log` and `artifacts/phase18_performance_final_focused.log`. No full-repository all-pass claim is made.

Chrome fake-API checks: 15 existing Desktop assertions and 11 new phase/timing assertions at 1280 px, plus the same 11 at 390 px. The dedicated console-only app does not instantiate Aura's runtime. Artifacts are `artifacts/phase18_performance_browser_*`; screenshots were visually inspected. These are software UI checks, not physical desktop acceptance.

Tests cover cancellation during a blocked model call and during settle, fresh pixels reaching the model, drift refusal, capture failure, privacy projection, error classification through wrapped exceptions, journal persistence/restart and unknown-effect admission. Existing child-process tests exit before/after a fake external effect and confirm no replay. They remain synthetic input evidence.

Before sign-off: restore the configured image/native-tool service; obtain three consecutive successes each for Notepad foreground, scratch file creation/save and loopback form submission; then record all three physical interruption cases. Preserve failed attempts and normal consent separately from corrections. Obtain paired real-model before/after measurements under identical conditions before making a speed or parity claim. Desktop has not been made an overnight durable job.
