# Aura + AgentJev Delivery Roadmap

**Status date:** 2026-10-04

**Scope:** AgentJev as Aura's decision/routing component for a deliberately supported set of tool tasks. Aura remains the authority for identity, policy, confirmation, execution, and evidence. This is the active delivery tracker; [`AURA_AGENTJEV_TOOL_EXECUTION_MASTER_PLAN.md`](../AURA_AGENTJEV_TOOL_EXECUTION_MASTER_PLAN.md) remains the detailed specification, and [`docs/ROADMAP.md`](../docs/ROADMAP.md) remains the broader historical product roadmap.

## At a glance

**Current gate: Phase 1 evaluation is in progress and has not passed.** The local service and integration exist, but the Aura-specific corpus is a 20-case draft, only dev and calibration were scored, and one diagnostic case accepted a mismatched high-impact candidate at the current 0.60 threshold. Do not enable Aura's JEV routing or treat a JEV score as authorization.

| Phase | Status | Evidence / remaining exit condition |
|---|---|---|
| 0. Recon and baseline | **Complete for the AgentJev implementation pass** | Repository architecture and execution boundaries were inspected. The full Python suite is not clean: six unrelated failures remain; see `.Codex/current-task.md`. |
| 1. Feasibility and evaluation | **In progress — gate not passed** | Local dev/calibration smoke runs completed. Draft labels need review, coverage is incomplete, and the false accept needs investigation. Holdout remains untouched. |
| 2. Adapter and lifecycle | **Implemented, acceptance incomplete** | Adapter/coordinator exist; targeted JEV/MCP/settings-fixture suite now passes 65 tests. Finish the contract/lifecycle audit against the master plan before calling this phase accepted. |
| 3. Candidate/action boundary | **Partially implemented** | Deterministic supported-intent builder and live registry/schema checks exist. Compound and ambiguous requests clarify. A complete immutable action envelope and loop/dedup bounds are not yet demonstrated. |
| 4. Execution, confirmation, evidence | **Partially implemented; rollout blocker** | Dispatch uses Aura's configured ToolExecutors and policy gates. Durable decision-to-action ledger linkage, authenticated-user-bound/durable confirmation, side-effect deduplication, and queued/in-flight cancellation remain open. |
| 5. ChatGPT/MCP boundary | **Partially implemented; connector unverified** | Unified `aura_jev_task` path and JEV-only bypass protections exist. Real connector/transport compatibility and end-to-end identity scoping have not been proven. |
| 6. Tests and threat cases | **In progress** | Focused suite is green. Draft evaluation lacks stale/contradictory observations and live timeout/offline/over-context measurements; six unrelated full-suite failures remain recorded. |
| 7. Windows operations | **Partially verified** | One Windows laptop with RTX 4060 Laptop GPU/CUDA 12.4 ran the service. Reproducibility and resource support beyond this machine remain unverified. |
| Rollout | **Not started — gated** | Feature flags remain off. No Aura tools were called during the local evaluation. |

## What is true right now

- AgentJev is a specialized decision scorer. It does not generate arbitrary tool arguments or execute tools. Candidate construction and argument validation remain Aura responsibilities.
- The service is running separately at `127.0.0.1:8149` on the owner's laptop (listener PID `23208`). Keep it loopback-only. `agentjev.enabled=False` and `AURA_MCP_JEV_ONLY=False`.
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
