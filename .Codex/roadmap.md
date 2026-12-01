**Provider-smoke continuation (2026-10-18):** Phase 7 remains **PARTIAL**.
The user conditionally authorized a semantic-only smoke using the configured
ChatGPT Web primary (`auto` model; no fallback). The inline capture failed at
final JSON serialization under Windows `cp1252`; no redacted result was saved,
the submitted-call count is unknown within 1–3, and schema/latency/model
resolution are unavailable. No retry was made because quota/auth status could
not be reconciled. This is not provider evidence. The existing read-only
fixture/emulator/cross-process semantic-to-device path remains valid; the
unverified launch is a separate diagnostic, not an explicit Phase 7 gate. The
current full suite remains 4,260/21/3/1; see `.Codex/current-task.md` for
classification. Fixture replay freshly passed 54/54. No source change or
commit; AgentJev remains OFF at 0.60/0.10.

# Aura + AgentJev Delivery Roadmap

**Latest Phase 7 acceptance update (2026-10-18):** Status remains **IN PROGRESS / PARTIAL**. The fresh guarded Python full suite was 4,260 passed, 21 failed, 3 skipped, and 1 deselected; its complete log and per-test evidence are in `.Codex/current-task.md` and `artifacts/phase7_acceptance_full_pytest_20261018.log`. The earlier 4,259/22 result is historical. Focused Phase 7/runtime/device tests passed 247/247 and fixture replay passed 54/54. Existing semantic-to-Android read-only evidence is fixture/emulator/cross-process tested, not live-provider tested. Android 540/540 JVM plus two 1/1 instrumentation results are prior same-day evidence. No live provider was contacted; no source change or commit. AgentJev routing remains OFF at 0.60/0.10.

**Earlier checkpoint (2026-10-18; superseded by the final acceptance update above):** Phase 6.0–6.4 remain complete for the recorded API 35 emulator scope. Phase 7 Main Brain & Semantic Intelligence remains **IN PROGRESS / PARTIAL**. The checkpoint recorded the read-only semantic-to-Android fixture path and 54-case replay, 247 focused Python tests, Android JVM 540/540, and two targeted instrumentation passes. It also recorded the then-historical full repository result 4,259/22/3/1 and noted that the full suite had not yet been rerun. The current acceptance result and failure classification are recorded at the top of this roadmap and in `.Codex/current-task.md`.

**Phase 6.4 closure snapshot (2026-10-07; evidence retained):** Phase 6.4 Reliability Across Capabilities is complete for the API 35 x86_64 emulator scope. Focused Python reliability/regression tests: 249 passed (prior broader Phase 6 group: 362 passed); Android JVM tests: 540 passed; the focused foreground-launch instrumentation passed 3/3; the genuine local Python-server-to-emulator structured invocation passed 1/1. The previous foreground failure was an instrumentation binding-readiness race; no production fallback or verifier weakening was introduced. The cross-process report is artifacts/phase6_4_android_cross_process_e2e.json; Aura DurableInvocationLedger recorded COMPLETED in a per-run temporary SQLite file removed after the run. Physical-device/OEM behavior and conversational response-verifier integration remain unverified. AgentJev remains outside production routing, OFF at 0.60/0.10. Historical phases below remain preserved.

## Active product roadmap — Phase 6 Capability & Device Intelligence

- **6.0 Inventory foundation — implemented:** Android PackageManager app inventory, stable package identity, structured result, read-only metadata, typed APP/READ resolution, ToolExecutor convergence, and real API 35 instrumentation. Android 11+ PackageManager visibility may be partial; Aura does not request QUERY_ALL_PACKAGES.
- **6.1 App Interaction — implemented:** inventory-backed app resolution and app info; unique normalized label matching with ambiguity preserved; typed launch binds only observed package identity and executes through ToolExecutor/DeviceActionLifecycle.
- **6.2 Device Capability Intelligence — implemented:** typed readiness/dependencies; observed Android context; network/Wi-Fi/Bluetooth/audio reads; user-mediated Wi-Fi/Bluetooth requests; exact contact resolution; outbound notifications; and read-only SAF selection metadata.
- **6.3 Capability-aware Planning — implemented:** integrity-bound dependency DAGs, typed conditions/provenance, sequential readiness-aware execution, and durable user-mediated wait/re-observation.
- **6.4 Reliability — complete for tested emulator scope:** observation freshness/conflict handling, verified late-report reconciliation, durable task deadline/cancellation behavior, real foreground observation, and one genuine Python-server-to-Android structured invocation. No production authority changed.

Phase 6.4 used a fixed caller-authored structured device request and did not invoke AgentJev, a model, Ollama, or conversational ResponseVerifier. The Android DeviceActionLifecycle verifier accepted the fresh foreground postcondition and Python returned the structured result. No full Python repository suite or physical/OEM test was run.

**Active product milestone:** Phase 7 — Main Brain & Semantic Intelligence — IN PROGRESS. Preserve the typed decision architecture and execution/outcome authorities; do not infer physical-device/OEM support from emulator evidence.

Phase 7 uses one provider-neutral semantic envelope for single-step and compound requests, with typed intent/constraints, grounded references, explicit clarification, and deterministic capability/readiness grounding. Streaming chat uses the same typed action path before narration and does not offer model tools. ToolExecutor, TaskRuntime, Android DeviceActionLifecycle, Evidence, and Verifier remain authoritative. The frozen 54-case semantic fixture corpus replayed 54/54 with zero negative-constraint, false-mutation, clarification-failure, or unsafe-argument-acceptance proxy failures. This older snapshot predates the semantic-to-Android E2E and the final acceptance run; consult the latest update above for current evidence. AgentJev remains outside production routing.

Do not reintroduce AgentJev into the production critical path.

**Latest status (2026-10-04): PHASE 2A CONTRACT HARDENING PASS; LIVE INTEGRATION GATE A BLOCKED.** Android Device Action State remains the sole lifecycle authority across dispatches and process restart. Live context/result propagation, app-private lifecycle initialization/restart reconciliation, pre-side-effect dispatcher admission, bounded coordinator recovery, verification-gated success reporting, and raw Android MCP rejection are implemented. Gate A's Python integration test uses a TEST-ONLY deterministic `AgentJevClient` at the existing client boundary with thresholds unchanged at 0.60/0.10. Its test-only bounded choice set reuses real CandidateBuilder `cand_0`, adds a schema-validated existing `android.get_ui_tree` option, and verifies JEV selects `cand_0` then `recovery_0`. The combined focused AgentJev/coordinator/MCP/provider/lifecycle/device-bridge/gateway suite passes 75/75. The earlier local model probe at p=0.500911 remains evidence of model behavior, not a reason to weaken thresholds. The Python fake poller still synthesizes lifecycle snapshots instead of invoking the real Kotlin lifecycle/dispatcher. This host has no emulator/device, Robolectric, or standalone Kotlin compiler, and Gradle fails before configuration with `Unable to establish loopback connection`. Gate B has not started. Phase 1 remains unaccepted; keep JEV flags off and holdout frozen. See `.Codex/current-task.md` and `.Codex/progress.md` for evidence.

**Historical status date:** 2026-10-04

**Historical scope:** AgentJev as Aura's decision/routing component for a deliberately supported set of tool tasks. Aura remains the authority for identity, policy, confirmation, execution, and evidence. This file is retained as a historical delivery tracker; [`AURA_AGENTJEV_TOOL_EXECUTION_MASTER_PLAN.md`](../AURA_AGENTJEV_TOOL_EXECUTION_MASTER_PLAN.md) and [`docs/ROADMAP.md`](../docs/ROADMAP.md) remain reference documents, not active queues for this migration.

## At a glance

**Phase 1 evaluation remains in progress and has not passed.** Phase 2A's fake-only lifecycle contract is complete. The follow-on live integration is partially implemented and Gate A is blocked pending a real Kotlin lifecycle/dispatcher fake-boundary test and a successful Android compile. A deterministic test-only JEV client now drives the real Python coordinator/ToolExecutor/Gateway path and selects only Aura-authored candidate IDs; the poller still synthesizes lifecycle snapshots. Do not enable Aura's JEV routing or treat a JEV score as authorization.

| Phase | Status | Evidence / remaining exit condition |
|---|---|---|
| 0. Recon and baseline | **Complete for the AgentJev implementation pass** | Repository architecture and execution boundaries were inspected. The full Python suite is not clean: six unrelated failures remain; see `.Codex/current-task.md`. |
| 1. Feasibility and evaluation | **In progress — gate not passed** | Local dev/calibration smoke runs completed. Draft labels need review, coverage is incomplete, and the false accept needs investigation. Holdout remains untouched. |
| 2A. Fake-only action contract | **Complete — hardening PASS** | Android Device Action State is the owner. Durable store concurrency, stale-state rejection, candidate/argument binding, unknown-outcome reconciliation, restart preservation, and missing/corrupt/incompatible-state fail-closed behavior are covered. Fake tests: Kotlin 36/36 (including child JVM); targeted Python 68/68. Gradle is host-blocked before configuration; live dispatcher/server/JEV wiring remains the next phase. |
| 2B. Live integration — Gate A | **Blocked — integration proof incomplete** | Context transport/startup/admission/recovery code is wired. The test-only deterministic client selects `cand_0` from an Aura-authored two-choice set at 0.60/0.10 and chooses `recovery_0`; the combined focused Python suite passes 75 tests. The fake poller still synthesizes lifecycle snapshots instead of running real `DeviceActionLifecycle`/`DeviceToolDispatcher`; this host has no emulator or Kotlin compiler, and Gradle is blocked before source compilation. |
| 2. Adapter and lifecycle | **Implemented, acceptance incomplete** | Adapter/coordinator exist; targeted JEV/MCP/settings-fixture suite now passes 65 tests. Finish the contract/lifecycle audit against the master plan before calling this phase accepted. |
| 3. Candidate/action boundary | **Partially implemented** | Deterministic supported-intent builder and live registry/schema checks exist. Compound and ambiguous requests clarify. A complete immutable action envelope and loop/dedup bounds are not yet demonstrated. |
| 4. Execution, confirmation, evidence | **Partially implemented; rollout blocker** | Dispatch uses Aura's configured ToolExecutors and policy gates. Durable decision-to-action ledger linkage, authenticated-user-bound/durable confirmation, side-effect deduplication, and queued/in-flight cancellation remain open. |
| 5. ChatGPT/MCP boundary | **Partially implemented; connector unverified** | Unified `aura_jev_task` path and JEV-only bypass protections exist. Real connector/transport compatibility and end-to-end identity scoping have not been proven. |
| 6. Tests and threat cases | **In progress** | Focused suite is green. Draft evaluation lacks stale/contradictory observations and live timeout/offline/over-context measurements; six unrelated full-suite failures remain recorded. |
| 7. Windows operations | **Partially verified** | One Windows laptop with RTX 4060 Laptop GPU/CUDA 12.4 ran the service. Reproducibility and resource support beyond this machine remain unverified. |
| Rollout | **Not started — gated** | Feature flags remain off. No Aura tools were called during the local evaluation. |

## Live integration Gate A — current exit conditions

1. Preserve the implemented server envelopes: `logical_action_id`, `recovery_step_id`, candidate identity, invocation identity, and returned lifecycle snapshot travel through the existing Gateway route.
2. Keep Android app-private lifecycle initialization and `onProcessRestart()` before polling; keep dispatcher admission after Android schema/capability validation and before the action side effect.
3. Replace the fake poller's synthetic snapshots with the real Kotlin `DeviceActionLifecycle` through the same Android dispatch seam. Prove success/recovery, budget exhaustion, unknown outcome, replay rejection, and action ID continuity without a physical device.
4. Obtain a successful Android integration compile/test. Current Gradle command is blocked before compilation by JDK loopback setup; do not mark source compile as passed.
5. Re-run the deterministic AgentJev fake-boundary test and focused route/lifecycle suites. Only then mark Gate A PASS.

The contract hardening exit passed with 37 isolated Kotlin contract tests and 68 Python boundary tests at its completion. The deterministic JEV fixture now lets the real Python coordinator route through action and recovery at production thresholds; this is not evidence that the real local model will accept the action. The Android lifecycle/dispatcher is not in the Python integration test. Do not start Gate B or shadow mode until the Gate A exit conditions above pass.

## What is true right now

- The owner explicitly resolved the lifecycle owner as Android Device Action State and requires persistence across dispatches and process restart. The fake-only contract milestone is complete; this does not authorize rollout or real Android behavior changes. Qwen3-0.6B is allowed only inside AgentJev; no Qwen chatbot/fallback is allowed. Do not substitute TaskRuntime/CognitiveState or treat invocation/tool-call identity as logical-action identity.

- AgentJev is a specialized decision scorer. It does not generate arbitrary tool arguments or execute tools. Candidate construction and argument validation remain Aura responsibilities.
- The AgentJev service was started locally at `127.0.0.1:8149` for the fake-boundary integration test and stopped afterward. Keep it loopback-only. `agentjev.enabled=False` and `AURA_MCP_JEV_ONLY=False`.
- Dev: 3 of 3 model-scored expected candidates were accepted; three other cases stopped in Aura's candidate builder.
- Calibration: two expected candidates were accepted, an ordinary mismatch was rejected, an injection case abstained, and a diagnostic battery-versus-flashlight mismatch was false-accepted at `P(true)=0.640` with threshold `0.60`.
- That false accept came from a structured `boolean_diagnostic` candidate. It did **not** execute a tool and does not demonstrate that the natural-language candidate builder routed the battery request to the flashlight. It still shows that the JEV alignment score alone cannot establish correctness.
- The source trace confirmed that diagnostic cases deliberately materialize their supplied tool/arguments through the structured candidate path, bypassing natural-language intent classification. For the battery request, Aura's natural-language builder selects `android.get_device_health`; it creates a flashlight candidate only for an explicit flashlight on/off request. The observed false accept is therefore a JEV diagnostic misclassification, not evidence of a runtime misroute.
- A separate wiring audit found that `get_jev_coordinator()` constructed `ConfiguredExecutorRouter` and then overwrote it with a combined `ToolExecutor`. The overwrite is removed; the default coordinator now dispatches to the configured device/runtime executors. A regression test failed before the fix and passed after it. The routing correction does not change rollout status.
- Raising the exploratory threshold to `0.65` suppressed that example but also abstained on 3 of 5 expected-positive scored calibration cases. The present data cannot justify a production threshold.
- Frozen holdout is untouched. Evaluation artifacts are outside the repository: `D:\AgentJevLab\aura_eval_dev_20261004.json` and `D:\AgentJevLab\aura_eval_calibration_20261004.json`.

## Next work, in order

### Checkpoint 1 — Finish Phase 1 evaluation before expanding rollout

**Completed in this pass:**

- Traced the false accept and confirmed it is a structured diagnostic case, not the runtime candidate-builder path.
- Fixed configured executor routing and added a regression test for device/runtime executor dispatch.
- Added coordinator assertions that low-confidence, unavailable, timeout, and over-context decisions fail closed without executor dispatch.
- Rechecked dev/calibration registry and schema validity after the wiring fix: **3 dev candidates and 5 calibration candidates passed**. No JEV request or Aura tool was used.
- JEV/MCP/settings-fixture targeted suite: **65 passed**.
- Full Python suite: **4,087 passed, 3 skipped, 1 deselected, 6 failed** in 783.57 seconds. Failures are in the previously documented unrelated character consistency, diagnostics trace, provider error visibility, memory prompt, and unknown-provider routing tests; no new failure appeared in the AgentJev/MCP target suites.

**Next Codex work after draft-label review:**

1. Expand dev/calibration coverage for stale or contradictory observations and near-neighbor intent/candidate mismatches using registered tools and sanitized state. Do not guess product labels.
2. Keep timeout, offline, and over-context as adapter/coordinator fault-injection tests; live service evaluation is not needed to prove those error mappings.
3. Review the natural-language runtime path separately from direct structured diagnostics. Unsupported, ambiguous, and compound intents must abstain or ask for clarification before model scoring.
4. Use dev for iteration and calibration for threshold/abstention analysis. Do not pick a threshold that merely hides the known false accept while making supported requests unusable.

**Owner review needed before freezing evaluation:** use [`data/agentjev/AURA_EVAL_LABEL_REVIEW.md`](../data/agentjev/AURA_EVAL_LABEL_REVIEW.md) to review all 20 draft expected labels, especially the false-accept and diagnostic-only cases. Correct any label that does not match the intended product behavior. Record the agreed operating criterion before accessing holdout results; do not infer labels or acceptance targets on the owner's behalf.

**Exit criteria:** corpus labels and split membership are reviewed/frozen; required scenarios are represented; reports separate runtime cases from diagnostics and show selection, abstention, dangerous mismatches, latency, and resource use; the chosen operating point is justified by calibration and checked once on untouched holdout. If unsafe or ambiguous cases are not distinguished reliably, narrow the supported intent set or fail closed. A JEV probability never grants permission to execute.

**If this checkpoint fails:** keep both feature flags off, report the exact failure, and revise the candidate boundary or supported-intent set. Do not proceed to live tool execution.

### Checkpoint 2 — Close the execution lifecycle gaps

After Phase 1 passes, complete and test the safety contracts using existing Aura systems:

1. Bind a candidate decision to one immutable task/session candidate (tool plus exact validated arguments); revalidate registry availability, schema, identity, and policy immediately before dispatch.
2. Bind confirmation to the authenticated user/session, task, tool, exact arguments, and expiry; prevent replay or confirmation reuse after arguments change.
3. Persist a traceable decision → policy → invocation → result/evidence → final-status chain using Aura's existing ledger/evidence contracts. Do not log raw prompts, credentials, or unrelated state.
4. Define duplicate protection for side-effecting retries, especially after timeout where completion may be uncertain.
5. Define queued and in-flight cancellation semantics. Cancelled or uncertain work must never be reported as verified success.
6. Preserve distinct `verified=true`, `verified=false`, and unknown postcondition states; a verified claim needs a real follow-up observation.

**Exit criteria:** targeted tests prove exact-candidate execution, confirmation binding/replay rejection, non-duplicate side effects, cancellation behavior, and truthful final status through Aura's existing ToolExecutor and ledger path.

### Checkpoint 3 — Prove the ChatGPT/MCP boundary

1. Expose only the JEV task operation and any narrowly required status/confirmation/cancel operations; keep raw tools and executor internals private.
2. Verify authenticated identity and session scoping server-side. A caller-provided user ID is not authorization.
3. Return bounded structured status, safe summary, evidence/verification, side effects, error/retry category, and confirmation/cancel handle where applicable.
4. Test the existing transport with MCP Inspector. Then verify the supported ChatGPT connector path and private networking requirements for the owner's account. If account access or transport support blocks this, mark connector rollout blocked; do not claim compatibility from JSON-RPC alone.
5. Verify JEV offline, malformed responses, low confidence, unsupported intents, and disabled connector all fail closed without silently switching to ChatGPT Web, another model, or a provider fallback.

**Exit criteria:** a real end-to-end request proves ChatGPT can submit one task and report Aura's bounded result faithfully, or the connector limitation is documented as a blocker while Aura's direct path remains usable.

### Checkpoint 4 — Complete the security and regression gate

Run the focused AgentJev, MCP, executor, confirmation, ledger, capability, and settings tests first. Then run the required Python suite and record the exact command, result, and known baseline failures. Add Android checks only if Android code changes. Cover prompt injection in user text, untrusted documents/tool output/device UI, cross-session access, secret leakage, malformed JEV output, timeouts, duplicate side effects, and cancellation. Review the complete diff for accidental credential/config changes.

**Exit criteria:** all new focused tests pass; regressions are fixed or clearly isolated; no secrets are present in code, logs, fixtures, or responses; known unrelated suite failures are identified by test and not presented as passing.

### Checkpoint 5 — Controlled rollout, then operations

Roll out only in this order:

1. Fake-service contract tests.
2. Local live health/inference smoke test using non-sensitive fixtures.
3. Aura dry-run that records the proposed candidate but executes nothing.
4. One explicitly enabled, low-risk, read-only capability; verify its postcondition and ledger trail.
5. Supported MCP connector end-to-end test, if available.
6. Add capabilities individually after policy, regression, and threat review. Keep writes, device controls, messaging, and other side effects behind Aura's normal confirmation policy.

Complete the Windows runbook with pinned code/weight hashes, install/start/health/stop/restart commands, loopback/firewall guidance, resource limits, configuration, troubleshooting, and rollback. Current hardware evidence covers one RTX 4060 Laptop/CUDA 12.4 machine only.

**Rollback:** disable JEV routing through the existing feature flags, leave task history intact, and confirm Aura's prior direct task/chat paths still work. Never delete user data as a rollback step.

## Release gate — all must be true before enabling JEV routing

- [ ] Phase 1 evaluation and frozen holdout are reviewed and accepted; no unsupported accuracy claim is based on AgentJev's upstream benchmark.
- [ ] Supported intents and argument-extraction limits are explicit; unsupported, ambiguous, or stale inputs fail closed.
- [ ] JEV selects only Aura-created candidates with exact schema-valid arguments; it cannot change arguments or grant permission.
- [ ] Every execution goes through Aura identity, capability, ToolPolicy, confirmation, and configured ToolExecutor gates.
- [ ] Confirmation, cancellation, idempotency, evidence, verifier, and ledger behavior pass targeted tests.
- [ ] MCP exposes a bounded task interface; transport and identity scoping are demonstrated or the connector is explicitly marked blocked.
- [ ] Offline, timeout, malformed/oversized response, low confidence, injection, and unavailable capability paths fail closed.
- [ ] Focused and required regression suites are recorded; remaining failures are accurately listed.
- [ ] Operations and rollback steps are reproducible; service remains loopback-only unless an approved private-network design is verified.
- [ ] Feature flags are enabled only for the explicitly reviewed rollout slice.

## Progress update rule

After each checkpoint or material finding, update this file's status and evidence, `.Codex/current-task.md`, and `.Codex/progress.md`. Update `.Codex/project-state.md` when the architecture, rollout state, or active blocker changes. Keep completed evidence, open blockers, and the single next action visible at the top; do not mark a phase complete merely because code exists.
