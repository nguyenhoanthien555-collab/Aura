# Aura AgentJev Recovery Lifecycle — Forensic ADR

**Date:** 2026-10-04
**Status:** ARCHITECTURE GAP — owner decision required
**Scope:** Repository/runtime forensics and implementation plan only. No product code or tests changed.

## Decision

The current AgentJev execution path has no proven Aura-owned logical-action lifecycle that carries action identity, recovery progression, and an authoritative bounded budget across separate AgentJev decisions and Android dispatches. Classify this result as **C — Architecture Gap** and stop before product implementation.

This is a forensic classification, not an owner decision to create a new state store. In particular, the earlier selected “Android Device Action State” does not exist in the repository as a durable cross-dispatch abstraction: the Android service has a local counter for one dispatch. CognitiveState, AgentRuntime, and TaskRuntime each own useful but different state; none is currently wired into the AgentJev action lifecycle with the required semantics.

## Evidence

| Concept | Current Aura representation | Lifetime / persistence | Authority and evidence |
|---|---|---|---|
| Logical run | AgentJev mints task_id and run_id at the start of every coordinate call. AgentRuntime separately models AgentRun with run_id/task_id. | AgentJev IDs are returned but not persisted by its coordinator. AgentRun is persisted to SQLite. | AgentJev: agent/jev/coordinator.py:69-83. AgentRun: agent/runtime.py:108-162, 296-324, 339-432. |
| Logical action | No stable logical_action_id in the AgentJev contract. CandidateBuilder emits cand_0 for its current candidate list and a separate hash of tool plus canonical arguments. | Candidate identity is proposal-local; the idempotency hash does not represent an action lifecycle. | agent/jev/candidate.py:229-243, 326-346; agent/jev/models.py:123-147. |
| Existing action state | CognitiveState keys ActionRecord by (kind, target), counts beginnings, bounds retry, and scopes recovery to the exact key. | Mutable in-memory object; its module explicitly says it writes nothing to disk. Not wired to AgentJevCoordinator. | core/cognitive.py:35-83, 113-143, 256-305, 591-699, 712-752. |
| Recovery step | Android executeActionWithRecovery repeats the same AgentAction inside a single service dispatch. AgentJev has no recovery-candidate source or decision loop. | Local counter resets on the next dispatch; maxAttempts is 2. | android/app/src/main/java/com/aura/companion/accessibility/AuraAccessibilityService.kt:552-668; agent/jev/coordinator.py:255-408. |
| TaskRuntime step | TaskRuntime stores task_id, step_id, step attempt, retry policy, recovery_strategy, status, result, and evidence. It retries the fixed step tool and arguments through ToolExecutor. | SQLite-backed; can survive process restarts and supports task cancellation. A timeout_seconds field and bounds exist, but enforcement as a durable logical-action deadline was not established in the inspected execution path. | agent/task_runtime.py:43-108, 469-476, 1598-1671, 1960-2044, 2599-2623, 3156-3168, 3388-3447; memory/models.py:284-325. |
| Tool invocation | DeviceGateway mints invocation_id and accepts optional run_id, tool_call_id, task_id, and step_id. The durable InvocationLedger records invocation_id/run_id/tool_call_id, request hash, status, result, and evidence hash. | Gateway queue/results are process memory; invocation ledger is durable and protects invocation replay/crash windows. | server/device_gateway.py:34-62, 78-115, 120-197, 346-409; core/sync/invocation_ledger.py:29-47, 91-117, 185-225; memory/models.py:602-619. |
| AgentJev invocation identity propagation | AgentJev generates task_id/run_id for its response, but _execute_candidate calls its configured executor directly. The Android bridge scope carries only run_id, tool_call_id, and timeout; the only caller found that binds that scope is the separate /api/device/invoke route. | The AgentJev result IDs are not proven to reach its Android GatewayDeviceBridge invocation. DeviceGateway's optional task_id/step_id are not supplied by this scope. | agent/jev/coordinator.py:429-542, 591-629; tools/providers/android_bridge.py:657-731; server/routes/device.py:100-101, 218-241; CodeGraph caller trace: _execute_scoped has only invoke as caller. |
| Provider/internal retry | TaskRuntime has a persisted step attempt loop. Android has its local service attempt loop. Gateway timeout is per invocation. No shared provider-retry identity/counter was found on the AgentJev path. Poller caches completed reports so failed result delivery does not re-execute the invocation. | Distinct, lower-level mechanisms; none represents a cross-decision logical action budget. | agent/task_runtime.py:3388-3447; Android service: 552-668; server/device_gateway.py:174-197; Android poller: DeviceInvocationPoller.kt:112-177. |
| Observation | Observations have obs_ identifiers; Android report includes observation_id and observation payload. AgentRun separately has observation accounting fields. | Per observation/report; no JEV action observation budget. | core/ids.py:4-18, 54-63; android/app/src/main/java/com/aura/companion/accessibility/AgentToolProtocol.kt:45-65; agent/runtime.py:141-145. |
| Verification | Android service returns Verified/Unverified/Failed/Blocked; dispatcher maps that to ToolResultReport postcondition/observation. ToolResult derives success from status and carries evidence. AgentJev coordinator derives verified from evidence, not JEV confidence. | Outcome/evidence follows the invocation; it does not own recovery budget. | AuraAccessibilityService.kt:653-668; DeviceToolDispatcher.kt:721-787; tools/base.py:76-96, 125-141; agent/jev/coordinator.py:513-542. |
| Cancellation / deadline | AgentRuntime has run cancellation and terminal stop reasons. TaskRuntime has durable cancel_task and per-step timeout_seconds. DeviceGateway has cancel_run and per-call timeout. AgentJev's cancel action only cancels a pending confirmation; no durable in-flight logical-action cancel is exposed. | Owners are separate and not joined to a JEV action lifecycle. No overall durable JEV action deadline found. | agent/runtime.py:53-76, 613-631; agent/task_runtime.py:84-108, 2599-2623; server/device_gateway.py:120-197, 199-227; agent/jev/coordinator.py:90-165. |
| Termination | AgentJev returns one decision/execution result. Android stops its local retry loop at two attempts. AgentRun and TaskRuntime have independent terminal states. | No JEV recovery loop exists yet, so its cross-decision bound and termination cannot be proven. | agent/jev/coordinator.py:255-408; AuraAccessibilityService.kt:552-668; agent/runtime.py:53-76; agent/task_runtime.py:43-81. |

## Why the existing candidates are not selected automatically

1. **Android-local counter:** matches the device's current one-dispatch execution behavior, but has no stable cross-dispatch action identity, durable lifecycle, or report field. Carrying its count alone would still reset the counter on a new dispatch.
2. **CognitiveState:** has the clearest in-memory action semantics: identity, beginning count, retry gate, and action-scoped recovery. Its own contract says it is not persisted, and repository call-graph evidence does not connect it to AgentJevCoordinator.
3. **AgentRuntime:** durable run state, cancellation, and bounded run termination exist, but no action_id or per-action recovery budget exists; AgentJev MCP goes through AuraJevTaskTool/AgentJevCoordinator instead.
4. **TaskRuntime:** the strongest existing durable task/step store, but its current retry loop repeats one fixed step tool and arguments. Its step identity is not yet a proven logical-action identity spanning recovery operations, and the AgentJev path does not create/load the durable task or carry task_id/step_id through its Android scope. Adopting it would be an architecture choice, not a missing-field-only patch.
5. **InvocationLedger:** protects execution/replay identity and ambiguous crash windows. It has no logical action identity or recovery budget; do not merge those responsibilities into it.

## Identity and counter distinctions

- task_id: user-request/task identity; AgentJev currently mints a fresh one per coordinator call.
- run_id: one execution/run identity; AgentJev returns one per coordinator call. It is not a logical action identity.
- logical_action_id: absent from the current AgentJev/device result contract.
- step_id: durable TaskRuntime checkpoint identity in a separate execution path; not proven to be the AgentJev logical action identity.
- candidate_id: proposal-local selection label; currently cand_0 is reused by each single-candidate set. No candidate-set hash is carried.
- tool_call_id: invocation/replay identity, not action identity.
- invocation_id: one device-gateway dispatch identity.
- provider retry identity: no shared identity found.
- observation_id: one observation identity; not an action attempt.
- Android attempt: local to executeActionWithRecovery; 1 then at most 2 inside one dispatch.
- DurableStep.attempt: TaskRuntime's per-step ToolExecutor attempt count.
- CognitiveState ActionRecord.attempts: in-memory beginnings for (kind, target), not durable and not JEV-wired.

These counters have different scopes and must not be added together.

## Tool and verification boundaries

AgentJev's selected candidate goes through its configured executor and then ToolExecutor; the coordinator does not invoke Android directly. The Android app executes through DeviceToolDispatcher and AccessibilityService. ToolResult, Evidence, and postcondition verification remain the outcome authorities. The safety invariant remains AgentJev decision → Aura validation → ToolExecutor → policy/capability/confirmation → provider/device → evidence/verification.

There is also a conditional MCP exposure gap: when JEV-only mode is false, server/routes/mcp.py exposes raw Android/runtime tools; when JEV is also enabled, it exposes them alongside aura_jev_task. execute_mcp_tool dispatches android.* directly through the device ToolExecutor in that mode. JEV-only mode closes that route by exposing only aura_jev_task (or no tools if JEV is disabled). If product policy requires all MCP actions to be JEV-governed, the JEV-only mode must be enabled and verified before rollout.

## External research mapping

The following are **source-derived facts** from official documentation checked on 2026-10-04:

- **OpenAI Agents:** the docs distinguish application-managed history, persistent sessions, and server-managed conversation state; they also say approval pauses and cancelled mid-turn work can resume from saved run state rather than becoming a fresh turn. [Running agents](https://developers.openai.com/api/docs/guides/agents/running-agents)
- **Temporal:** the docs distinguish Workflow Task failures from Workflow Execution failures. A retried Workflow Execution starts a new Run with the same Workflow ID and a separate event history; task failures continue the same history. [Tasks](https://docs.temporal.io/tasks)
- **Google ADK:** agent state changes are represented as event state deltas applied by `SessionService.append_event`; the selected session service determines where session state lives. The docs show an in-memory service as an example, so the abstraction alone does not imply durable persistence. [State and events](https://adk.dev/sessions/state/)
- **LangGraph:** checkpointer snapshots are scoped to one thread, while a Store is application-defined cross-thread key/value state; in-memory checkpointers are lost on process restart. [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)
- **AutoGen:** agents/teams expose save/load state; termination conditions are explicit predicates that can stop a run, and the docs warn that runs otherwise can continue forever. [Managing state](https://microsoft.github.io/autogen/dev/user-guide/agentchat-user-guide/tutorial/state.html), [Termination](https://microsoft.github.io/autogen/0.4.8/user-guide/agentchat-user-guide/tutorial/termination.html)
- **Anthropic:** its guidance says agent steps should use environmental ground truth, may pause for human judgement, and commonly need explicit stopping conditions such as a maximum iteration count; it recommends sandbox testing and guardrails for autonomous agents. [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents)

**Inference for Aura:** durable lifecycle state, invocation replay protection, provider retry counts, and AgentJev's selection decision are different responsibilities and need separate identities/budgets. These external patterns reinforce that principle; none identifies an Aura owner or authorizes changing one. The owner comparison below remains based on Aura repository evidence, not framework analogies.

## Owner decision required before implementation

Please choose one of the following:

1. **Promote TaskRuntime as the canonical JEV logical-task/action owner.** Define whether a task_id represents the user run and how a stable logical_action_id relates to step_id and recovery-step records; integrate AgentJev decisions into that runtime without allowing JEV to mutate the budget. This reuses the strongest existing durable store, but requires reconciling its fixed-step retry semantics with bounded recovery choices.
2. **Promote AgentRuntime as the canonical JEV run owner.** Add action lifecycle semantics to its persisted run model and integrate the JEV MCP/coordinator path. This is closer to the run/cancellation boundary but expands AgentRuntime beyond its current run-level counters.
3. **Specify another existing state owner** with evidence and identity mapping. Do not choose Android's local counter or InvocationLedger as a cross-dispatch lifecycle owner without a design for stable action identity and durable budget.

After the owner decision, the implementation plan is:

1. Write the selected identity/budget/termination contract and mapping of run, action, recovery step, invocation, provider retry, observation, and verification.
2. Add only the necessary propagation/state transition at the chosen owner seam; keep AgentJev read-only over bounded state and Aura-authored candidates.
3. Use fake tools and a fake executor only. Prove attempt 1 → recovery → attempt 2 → STOP, stale-action rejection, distinct observation/provider retries, cancellation, and restart/resume as required.
4. Verify ToolExecutor, policy gates, invocation replay, and verification remain authoritative.
5. Only after those checks pass, consider dry-run/shadow mode. No real Android side effects or frozen holdout execution in this phase.

## Safety status

- No product code changed; no tests, live AgentJev service, device dispatch, or Android side effects were run.
- No production traffic or credentials were touched.
- No evaluation labels or frozen holdout cases were changed or run.
- No Qwen chatbot/fallback was introduced.
- No ToolExecutor bypass was added.
- No new lifecycle store or recovery engine was implemented.
- No unbounded JEV recovery loop was introduced.

## Stage 1 — Identity lifecycle: create, store, propagate, end

### AgentJev request/response and candidate contract

`AgentJevClient.evaluate()` serializes a sanitized `state` plus typed Aura-authored `questions` and POSTs them to the configured `/api/evaluate` endpoint. The client bounds request concurrency and timeout, validates the API version and response shape, and requires exactly one result containing typed answers. For a choice response, the selected string must be one of the IDs in the submitted options. The adapter does not accept arbitrary tool names or execution arguments back as a generated tool call. Aura's coordinator retains the `ActionCandidate` and dispatches that exact Aura-built tool/arguments only after its own checks. (`agent/jev/adapter.py:161-222,233-263,266-320`; `agent/jev/candidate.py:37-46,89-113,226-243`; `agent/jev/coordinator.py:255-408,429-542`.)

The candidate schema contains `candidate_id`, `tool`, `arguments`, risk/confirmation/postcondition metadata, and an idempotency key; it has no candidate-set hash. The JEV result schema carries `task_id`, `run_id`, selected candidate/tool/arguments, evidence, `verified`, side effect, retryable, and confirmation/error metadata. It has no logical-action identity, recovery-step identity, or remaining budget. (`agent/jev/models.py:123-208`.) `NODE_NOT_FOUND` recovery candidates are not currently produced by CandidateBuilder or fed into a subsequent JEV recovery decision.

The repository contract establishes the adapter protocol and the owner-approved role of Qwen3-0.6B as an internal JEV scorer, but it does not by itself prove which weights/model are loaded by a currently running service. No service health/inference call was made in this forensic phase, so live model identity remains unverified. The endpoint/timeout are transport configuration, not an action lifecycle deadline.

| Identity/state | Created by | Stored by | Propagated through | End / reset behavior | Source evidence |
|---|---|---|---|---|---|
| AgentJev task/run | `AgentJevCoordinator.coordinate()` creates a task and run ID for each coordinator call. | Returned in `JevTaskResult`; no coordinator persistence found. | Result metadata; `_execute_candidate()` sends tool and args to its configured executor but does not bind the JEV run into `device_call_scope`. | Request/result lifetime; a later recovery call receives fresh IDs. | `agent/jev/coordinator.py:69-83,429-542`; `core/ids.py:46-75`. |
| Normal AgentRuntime run/task | `AgentRuntime.start_run()` creates IDs when a normal device-agent run begins. | `AgentRunRecord` in SQLite; `_load_run()` reconstructs its run-level state. | `/api/agent/step` request/snapshot and Android `AgentRunDriver`; tool exchanges return by tool-call ID. | Terminal run remains represented in SQLite; active runs can be restored/listed as interrupted. No logical-action row exists inside that record. | `agent/runtime.py:296-432,441-480,613-631,723-877`; `memory/models.py` AgentRunRecord; `server/routes/agent.py:181-230`; `AgentRunDriver.kt:41-115`. |
| Cognitive session/action | `CognitiveStore.for_session()` creates one `CognitiveState` per session; action identity is only `(kind,target)`. | Python dicts under a lock. The module says state does not write to disk; `forget`, `clear`, or idle sweep removes it. | Selected brain/planner/recovery/task-graph code, not the AgentJev coordinator. | Process restart loses it; idle expiry or explicit removal also drops it. There is no generated stable `logical_action_id`. | `core/cognitive.py:35-83,256-305,596-724,829-999`; CodeGraph callers of `CognitiveStore`/`for_session`; no AgentJev caller. |
| Durable task/step | `TaskRuntime.create_task()` creates/reuses `task_id`; `add_step()` assigns each durable `step_id`. | `DurableTaskRecord` and step records in SQLite; result, evidence, status, and attempt are persisted. | TaskRuntime's own executor loop. AgentJev coordinator/Android scope do not load or pass these IDs. | Cancellation is persisted; no deletion/retention behavior was established in this forensic slice. Restart reloads task/step records. | `agent/task_runtime.py:1598-1671,1685-1710,1960-2044,2599-2623,3388-3467`; `memory/models.py:284-325`. |
| Logical action / recovery step | No `logical_action_id` or `recovery_step_id` exists in the AgentJev contract. Android's `attempt` is initialized inside each service dispatch. | Android counter is stack-local; TaskRuntime stores a fixed step attempt, not a sequence of alternate recovery choices. | Android report contains no cross-dispatch action identity/attempt state; `ToolResult` cannot restore it. | Android counter ends with the dispatch and resets on a later dispatch. No proof exists for `attempt 1 → recovery → attempt 2 → STOP` across dispatches. | `AuraAccessibilityService.kt:552-668`; `AgentToolProtocol.kt:45-65`; `DeviceToolDispatcher.kt:705-788`; `tools/base.py:76-233`. |
| Candidate identity/set | CandidateBuilder assigns `cand_{idx}` within one built set; candidate idempotency key hashes tool plus canonical args. | In the transient candidate/result object. No candidate-set hash is defined or persisted. | Candidate ID is offered to AgentJev as a bounded option, and selected candidate is revalidated/executed within the same call. | IDs may be reused on a later set; key identifies tool+args, not the logical action or set generation. | `agent/jev/candidate.py:37-46,89-113,226-243,326-346`; `agent/jev/models.py:123-147`; `agent/jev/coordinator.py:170-243,255-408`. |
| Tool call / invocation | A tool-call ID is assigned by the caller/runtime; DeviceGateway creates `invocation_id` on submission. | Gateway pending queue/results are process memory; `DurableInvocationLedger` stores invocation/replay facts in SQLite. | Android invocation DTO → poller → dispatcher → result DTO → Gateway → bridge/ToolResult. | Poller holds completed result in RAM until result delivery is acknowledged; ledger lifecycle is invocation-scoped. Neither owns a logical action budget. | `core/ids.py:4-18,46-75`; `server/device_gateway.py:34-62,78-115,120-197,346-459`; `core/sync/invocation_ledger.py:29-225`; `DeviceInvocationPoller.kt:34-45,112-177`. |
| Provider/internal retry | No shared retry identity found. | Local to each mechanism: Android dispatch counter, TaskRuntime step attempt, or transport timeout. | Not represented as a stable cross-layer identity in `ToolResult`. | Each lower layer ends with its request/step; counts are not interchangeable with logical attempts. | `agent/task_runtime.py:3388-3447`; `AuraAccessibilityService.kt:552-668`; `server/device_gateway.py:174-197`; `DeviceInvocationPoller.kt:112-177`. |
| Observation | `obs_` ID is created for a measurement/report. | Carried in observation/result payload; AgentRun also tracks run-level observed counts. | Device report → DTO → gateway → ToolResult/Evidence, where supplied. | Observation identity belongs to that reading. There is no JEV logical-action observation budget. | `core/ids.py:4-18,54-63`; `AgentToolProtocol.kt:45-65`; `agent/runtime.py:141-145`; `DeviceInvocationPoller.kt:140-155`. |
| Verification | Device dispatcher/service reports outcome and postcondition; `ToolResult` converts status/evidence; coordinator derives `verified` from evidence. | Result/evidence is associated with invocation/result; it does not act as lifecycle budget state. | Device report → normalized ToolResult → JevTaskResult; confidence is not used as verification. | Verification ends as the strongest evidence attached to that execution. Downstream narrator integration was not fully traced here. | `AuraAccessibilityService.kt:653-668`; `DeviceToolDispatcher.kt:721-787`; `tools/base.py:76-233`; `agent/jev/coordinator.py:513-542`. |

### Entry paths and direct-execution boundary

- **AgentJev MCP path:** `server/routes/mcp.py` invokes the thin `AuraJevTaskTool`, which gets `AgentJevCoordinator`; the coordinator builds Aura candidates and uses its configured ToolExecutor/router. AgentJev itself has no Android/provider call path. (`server/routes/mcp.py:164-210`; `agent/jev/coordinator.py:548-729`.)
- **Normal device-agent path:** `/api/agent/step` uses `AgentRuntime`; the Android `AgentRunDriver` submits tool calls to the device dispatcher and folds reports back to the server for the next run step. This is a separate run-level loop and is not the AgentJev MCP recovery lifecycle. (`server/routes/agent.py:181-230,257-285`; `agent/runtime.py:723-877`; `AgentRunDriver.kt:41-115`.)
- **Conversation/MCP exposure:** MCP exposes only `aura_jev_task` when JEV-only mode is enabled. With that mode disabled, raw Android/runtime tools remain exposed and Android MCP calls use the device ToolExecutor directly. This conditional path must be resolved before asserting global JEV governance. (`server/routes/mcp.py:75-161,164-210`.)
- **Bridge correlation:** `GatewayDeviceBridge` reads `device_call_scope=(run_id, tool_call_id, timeout_s)`. The only caller found binding that scope is the separate `/api/device/invoke` route; AgentJev's coordinator doesn't establish it. Gateway supports optional task/step fields, but this AgentJev bridge scope does not supply them. (`tools/providers/android_bridge.py:657-731`; `server/routes/device.py:100-101,218-241`; `server/device_gateway.py:34-62`.)

### Stage 2 — Existing-owner comparison matrix

| Requirement | CognitiveState / CognitiveStore | AgentRuntime / AgentRun | TaskRuntime / DurableTask | Forensic conclusion |
|---|---|---|---|---|
| Semantic action identity | ActionRecord keyed by `(kind,target)`; no stable generated ID. | Run/task/goal identities only; no per-action record. | Stable step ID with tool/args; semantics are a planned fixed step, not a logical action spanning different recovery candidates. | None already models a JEV logical action across recovery dispatches. |
| Attempt/recovery budget | Counts action beginnings; `should_retry(limit=...)`; scoped `enter_recovery`. | Run-level rounds/tool-call/failure/verification counters and max step/stop conditions. | Persisted step attempt/retry policy; current loop retries the same `step.tool` and resolved args. | CognitiveState matches in-memory semantics; TaskRuntime matches persistence; neither has the full required contract. |
| Persistence / restart | In-memory only; idle sweep/forget/clear; lost on process restart. | Run state persisted and loaded from SQLite; interrupted-run handling exists. | Task and steps/results/attempts persisted in SQLite and reloadable. | TaskRuntime strongest for durable task/action-like progress; AgentRuntime strongest for run resumption. |
| Cancellation | State can reset/forget, but no durable cancellation protocol for JEV actions. | `cancel(run_id)` marks the run stopped at a runtime boundary; run terminal status persists. | `cancel_task(task_id)` persists cancellation and settles pending steps/confirmations. | Both durable runtimes own separate cancellation scopes; neither is wired to current JEV action dispatch. |
| Deadline / timeout | No action deadline. | Run has bounded step/verification ceilings, but no durable overall action deadline was established. | JEV client has a transport timeout (default 5 s); Android bridge/Gateway use per-invocation timeouts; TaskRuntime step has `timeout_seconds`, but enforcement as a durable logical-action deadline was not established. | Only local operation timeouts are proven on the JEV path; no persistent JEV action deadline exists. |
| Termination | Retry limit and completed-action guard exist in-memory. | Explicit terminal run states/stop reasons and bounded rounds/failures/verification. | Explicit task/step terminal statuses and step retry budget. | No JEV recovery loop currently exists; do not infer a future loop's boundedness from these unrelated counters. |
| Idempotency / duplicate protection | Not durable; success guard is action-key scoped only in memory. | Run/tool-call tracking; no evidence that it replaces InvocationLedger. | Step has idempotent metadata; retryability is checked, but the JEV call path is separate. | Keep InvocationLedger as invocation replay authority; none of these is interchangeable with it. |
| JEV integration | Not supplied to `AgentJevCoordinator`; no JEV call sites found. | AgentJev MCP tool bypasses AgentRuntime and reaches the coordinator directly. | AgentJev does not create/load DurableTask or pass step identity through its Android bridge scope. | All three require explicit integration; it must be an owner decision. |
| ToolExecutor integration | Not an executor and does not gate dispatch. | Normal AgentRuntime executes through configured ToolExecutor. | TaskRuntime executes fixed step through its supplied ToolExecutor. | Both runtimes can preserve the ToolExecutor boundary if integrated; CognitiveState cannot serve as an executor boundary. |
| Alternate recovery candidates | Recovery flag permits reopening a keyed action, but no Aura candidate-set/selection integration. | No per-action alternate-candidate contract. | `recovery_strategy` exists as step metadata, but execution retry loop replays the fixed step tool/args. | No existing owner currently supports JEV selecting a different Aura-authored recovery candidate under a shared action budget. |

## Facts, implications, recommendation, owner decision

### Facts from this repository

1. The owner previously selected “Android Device Action State” as the attempt authority. The inspected implementation is only an Android-service-local counter with `maxAttempts = 2`; it does not survive a dispatch boundary or process restart and is absent from ToolResultReport.
2. `CognitiveStore` is production-shaped session memory, but it is an in-memory map and does not persist. It is not called by AgentJevCoordinator.
3. `AgentRuntime` is a persistent run owner, not an action/recovery owner. AgentJev MCP does not enter it.
4. `TaskRuntime` is the strongest existing durable step lifecycle and executes via ToolExecutor, but it does not currently allow a recovery decision to select an alternate candidate while retaining one action budget. AgentJev does not enter it.
5. InvocationLedger is durable invocation/replay state, not logical-action lifecycle. ToolResult reports invocation outcome/evidence, not action budget state.
6. There is no `logical_action_id`, `recovery_step_id`, candidate-set hash, durable JEV action deadline, or JEV recovery loop in the current contract.

### Architectural implications (inference)

- Adding attempt fields to a report would improve observability for one dispatch but cannot prevent the next dispatch from reinitializing a local counter.
- Reusing `tool_call_id`, `invocation_id`, or `step_id` as `logical_action_id` would conflate distinct identity domains without evidence or a contract.
- Choosing TaskRuntime would require a deliberate owner-level decision and a bounded recovery-selection contract within its existing persistence model; it is not just copying a missing field.
- Choosing AgentRuntime would add per-action lifecycle ownership to a currently run-level object and connect the independent MCP JEV route to it.
- Preserving Android as owner would require an explicit durable identity/state integration; the present Android-local counter is insufficient. This would be a real architecture/runtime change, even if the counter remains on-device.

### Recommendation (not an owner decision)

Keep Gate A closed until the persistence boundary for the previously selected Android Device Action State is explicit. Do not silently substitute TaskRuntime. The repository only contains a dispatch-local counter, not a cross-dispatch Device Action State abstraction. TaskRuntime is the closest existing durable step store, but its fixed-step retry behavior is a material gap; AgentRuntime is a plausible run owner but lacks action state. Neither is established by current code.

### Exact decision required from Thiện

The owner has already selected **Android Device Action State** and excluded TaskRuntime as the authority. Do not ask the owner to repeat that selection. The current source, however, contains only a dispatch-local counter rather than a cross-dispatch state abstraction. Resolve this implementation boundary before creating the contract:

1. Is extending the selected Android action-state authority with stable `logical_action_id` and authoritative cross-dispatch recovery state an approved continuation of the existing decision, or would adding a persistent backing store count as a new lifecycle owner that requires a separate decision?
2. Must that state survive Android process death, or is its required lifetime only the active server/device recovery sequence? Cross-dispatch and cross-process resume are separate guarantees.

If the existing Android authority can be extended without changing ownership, proceed with that one owner and a minimum contract; keep ToolExecutor mandatory and use fake-only execution. If adding the required state boundary would create a new owner or split authority, stop for an explicit owner decision. Do not substitute TaskRuntime, AgentRuntime, or an invocation ledger silently.

## Gate A result

**BLOCKED — the state-boundary decision is required.** Stage 1–2.5 forensics are complete. The owner selection remains Android Device Action State, but Stage 3 contract design and Stage 4–6 work are not started because the repository exposes only a local counter and does not establish whether a durable cross-dispatch backing is an extension of that owner or a new lifecycle authority. See the exact decision above.

## Stage 2.5 re-forensics addendum — 2026-10-04

The current source and runtime wiring were rechecked before considering contract implementation:

- `DeviceToolDispatcher.kt:71-153` defines a `FileInvocationLedger` that reloads and writes a bounded report cache. This corrects any broad reading that Android has no file-backed invocation cache.
- The actual `AuraAccessibilityService` wiring at `AuraAccessibilityService.kt:61-68` and `204-220` constructs `AccessibilityToolDispatcher(this)` without supplying a ledger. `DeviceToolDispatcher.kt:155-159` defaults that parameter to `InMemoryInvocationLedger()`. A repository search found the `FileInvocationLedger` declaration but no construction/injection site.
- Both Android ledger variants are keyed by `toolCallId` and cache `ToolResultReport`; the file variant is capped at 256 records. They protect invocation replay, not a logical action's recovery budget. The separate server `InvocationLedger` is also invocation-scoped.
- The wire result (`AgentToolProtocol.kt:45-65`, `Dto.kt:227-243`) carries invocation/tool outcome, postcondition, and observation evidence, but no `logical_action_id`, recovery step, or action budget. `DeviceInvocationPoller.kt:112-177` caches completed result reports by invocation ID only until delivery acknowledgement.
- `get_device_registry()` builds the Android tools with `GatewayDeviceBridge` (`server/routes/agent.py:63-91`); `get_jev_coordinator()` gives them to the configured `ToolExecutor`, and `ConfiguredExecutorRouter.execute()` calls that executor directly (`agent/jev/coordinator.py:565-604`). That JEV path does not bind `device_call_scope`. `GatewayDeviceBridge.invoke()` reads the contextvar and submits its values (`tools/providers/android_bridge.py:671-673,707-729`); the default is empty run/tool-call IDs. The separate `/api/device/invoke` path binds the scope in `_execute_scoped()` (`server/routes/device.py:218-241`), but the JEV MCP coordinator does not call that route. Therefore JEV's coordinator-generated task/run IDs are not propagated to its Android gateway invocation.

**Revised facts; same architecture outcome.** The presence of a file-backed invocation cache does not close the lifecycle gap. The selected Android action-state authority remains only a dispatch-local retry counter (`AuraAccessibilityService.kt:552-668`); no stable action ID or authoritative attempt state crosses the `ToolResult` boundary and back into a later dispatch. JEV's generated task/run IDs also do not currently reach the Android Gateway invocation. Making the state cross dispatches requires an explicit action identity propagation and state-carrying/persistence boundary. A report-only field, `toolCallId`, or either InvocationLedger is insufficient.

**Decision status:** C — Architecture Gap remains. No product code or tests were changed/run. The earlier Android owner selection is preserved; the unresolved architecture point is whether the current dispatch-local Android action state may be extended into an authoritative cross-dispatch store and, if so, whether it must survive Android process restart. Until that boundary is explicit, do not create a parallel state store, repurpose an invocation ledger, or implement a fake lifecycle that implies an unapproved production owner.

## Owner decision addendum — 2026-10-04 — Gate A resolved; fake contract complete

### Phase result

**READY FOR NEXT INTEGRATION PHASE.** Thiện explicitly resolved the former Gate A questions: Android Device Action State remains the logical device-action lifecycle authority, and the same action identity, budget, recovery progression, cancellation/terminal state, and stale state must survive dispatch boundaries and Android process restart. This decision supersedes the earlier Gate A stop above. It does not move ownership to TaskRuntime, AgentRuntime, CognitiveState, or InvocationLedger, and it does not authorize real side effects.

### External architecture patterns (research input, not Aura owner decisions)

| System | Source-derived pattern | Aura inference |
|---|---|---|
| OpenAI Agents | `RunState` is a serializable pause/resume boundary; pending batches are reconciled before continuing and tools are not rerun just because the model run resumes. | Persist exact execution identity/results and fail closed on ambiguous history; an agent's resumable run still does not automatically own Android action budgets. |
| Temporal | Workflow state is reconstructed from recorded history; side-effecting Activities record results and are not simply re-executed during workflow replay. | Process restart must restore lifecycle state and avoid blindly repeating an unknown Android mutation. Aura's file snapshot is a smaller contract, not equivalent to Temporal's event-history engine. |
| Google ADK | Session contains chronological events and session-local state; in-memory services explicitly lose this state on process restart, while persistent service backends can retain it. | Keep the logical action state in a durable owner; don't mistake conversation/session memory for a persistent side-effect budget. |
| LangGraph | Checkpoints persist a thread's graph state for continuity/fault tolerance; stores represent application-defined data with broader scope. | Distinguish a run/session checkpoint from the Android action record whose retry budget must survive dispatches. |
| AutoGen | Agent/team state has explicit save/load contracts, and termination conditions bound runs and can be composed. | Resume state and termination budgets must be explicit; AgentJev remains a selector while Android owns the action budget per Thiện's decision. |
| Anthropic | The source distinguishes predefined workflows from dynamically directed agents, recommends simple designs, environment ground truth, explicit stop conditions, and sandboxed testing/guardrails. | Use a bounded selection loop around Aura-authored candidates and verify from device evidence; keep this milestone fake-only. |

These are source-derived framework patterns and engineering guidance. The choice of Android Device Action State as the owner is Thiện's explicit Aura-specific decision, not a conclusion inferred from any external framework.

Primary references: [OpenAI Agents RunState](https://openai.github.io/openai-agents-python/ref/run_state/), [Temporal Workflows](https://docs.temporal.io/workflows), [Google ADK sessions/state](https://google.github.io/adk-docs/sessions/), [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [AutoGen state](https://microsoft.github.io/autogen/dev/user-guide/agentchat-user-guide/tutorial/state.html) and [termination](https://microsoft.github.io/autogen/0.4.8/user-guide/agentchat-user-guide/tutorial/termination.html), and [Anthropic agent/workflow design](https://www.anthropic.com/engineering/building-effective-agents).

### Chosen contract and state carrier

The sole owner record is `DeviceActionState`, keyed by `logical_action_id` and bound to `logical_run_id`. `DeviceActionStateStore` is its atomic persistence port. `FileDeviceActionStateStore` serializes state transitions to a versioned JSON snapshot under a process lock and OS file lock, fsyncs the file, then atomically replaces the snapshot. Unreadable or unwritable state fails closed; it is never interpreted as an empty budget. `InMemoryDeviceActionStateStore` is available for fake tests.

The persistent record carries action status, action/recovery/observation/tool-invocation budgets and counters, cancellation/stale/deadline/verification state, candidate-set/candidate identity, and the invocation history needed for replay rejection and result correlation. `ToolResultReport.action_lifecycle` and the Android/Python DTO additions are bounded carriers across result boundaries. The snapshot is a report of Android-owned state; the recovery selector cannot edit it or author limits.

### Identity and budget model

| Identity / counter | Contract meaning | Owner and budget effect |
|---|---|---|
| `logical_run_id` | Outer Aura request/run scope | Stored with action; not an action counter |
| `logical_action_id` | Stable user objective across initial action, recovery, and retry | Minted once by Android Device Action State; never derived from a tool/invocation ID |
| `recovery_step_id` | One Aura-authored bounded recovery step for the same action | Unique within the logical action; increments only recovery-step count |
| `tool_call_id` | One runtime/model tool request and replay correlation | Stored per dispatch; not a logical action identity or attempt budget |
| `invocation_id` | One concrete gateway/device execution | Stored before dispatch; duplicate execution identity is rejected |
| provider retry | Transport/provider retry below the Android logical-action boundary | Not counted as another logical attempt, recovery step, observation, or tool invocation |
| `observation_id` | One recorded observation/evidence item | Observation counter increments on observation dispatch; verifier must reference latest recorded evidence from this action |
| logical action attempt | One attempt to perform the user objective | Incremented on `ACTION` admission only |
| recovery step | Bounded support action for that objective | Incremented on `RECOVERY` admission only |
| tool invocation | One admitted action, recovery, or observation dispatch | Incremented on every admitted device invocation |

Budgets are separate: maximum logical-action attempts, recovery steps, observations, tool invocations, plus an optional wall-clock deadline. Limits are supplied when the owner creates the action and persisted with it. AgentJev cannot author, increment, reset, or override them. Admission atomically checks the relevant limit and persists the started invocation before any caller can cross into ToolExecutor/Android.

### State and restart semantics

| Current state/event | Next state / rule |
|---|---|
| New action | `READY`, counters zero, persisted limits and stable action ID |
| Admitted ACTION / RECOVERY / OBSERVATION | `IN_FLIGHT`, invocation identity and consumed budget durably recorded first |
| Retryable ACTION or completed recovery | `RECOVERY_ALLOWED`, unless a terminal limit is reached |
| Successful ACTION | `AWAITING_VERIFICATION`; execution success alone is not final success |
| Verified latest recorded observation | `SUCCEEDED` |
| Verifier says not verified | `RECOVERY_ALLOWED` only while action/tool budgets permit |
| Interrupted `IN_FLIGHT` found at process start | Exact active invocation becomes `OUTCOME_UNKNOWN`; no mutating replay is allowed |
| Unknown invocation | Only a bounded observation may be dispatched; a same-action verifier decision must reconcile before further action/recovery |
| Deadline, cancellation, stale state, terminal failure, exhausted action/tool budget | Durable terminal state; no later dispatch is admitted |

Process restart never mints a new action ID or resets any counter. A result is accepted only when run, action, recovery-step, tool-call, invocation, candidate-set, and candidate identities match the persisted invocation. Repeated identical results are idempotent; conflicting/stale results are rejected. A late result after restart may reconcile only the exact still-unknown invocation; once verification resolves it, later contradictory results are stale. A verification verdict must identify the latest recorded observation in the same action.

The state machine does not claim policy authority, execute tools, or create evidence/verifier truth. ToolExecutor remains the required policy/capability/authorization/confirmation/execution gate. ToolResult/Evidence and the existing verifier remain the outcome authorities. JEV remains a bounded selector over Aura-authored candidates and may abstain, clarify, or request observation; it has no direct Android/provider execution path and no lifecycle-state mutation method.

### Fake implementation and verification

Changed/added for this phase:

- `android/app/src/main/java/com/aura/companion/accessibility/DeviceActionLifecycle.kt` — Android-owned lifecycle state machine, store port, in-memory fake, durable file store, result/restart/verification transitions.
- `android/app/src/main/java/com/aura/companion/accessibility/AgentToolProtocol.kt` — optional action context on tool directive and lifecycle snapshot on result report.
- `android/app/src/main/java/com/aura/companion/data/remote/Dto.kt` — bounded action context/snapshot and ToolResult/poll transport models.
- `android/app/src/main/java/com/aura/companion/accessibility/AgentRunDriver.kt` and `DeviceInvocationPoller.kt` — map optional context/snapshot through existing Android envelopes; dispatcher execution behavior remains unchanged.
- `server/routes/agent.py` and `tests/test_agent_action_lifecycle_contract.py` — preserve the optional lifecycle snapshot in `ToolResultIn`.
- `android/app/src/test/java/com/aura/companion/accessibility/DeviceActionLifecycleTest.kt` — 23 fake-only tests, including required restart cases A–G, a child-JVM process-boundary restart probe, bounded `attempt 1 → recovery → attempt 2 → STOP`, exact identity correlation, stale/duplicate handling, cancellation/deadline, invalid observation rejection, tampered-budget detection, and execution/verification separation.

Verification: direct cached Kotlin compiler plus JUnit **23 passed**, including an actual separate-JVM reload of an in-flight persisted invocation as `OUTCOME_UNKNOWN`; targeted Python contract/agent route/protocol/device bridge tests **68 passed**. Standard Gradle Android tasks could not start: the host JDK's `Pipe.open()` failed with `Unable to establish loopback connection` before Gradle task configuration. This is a build-runner limitation; the isolated changed Kotlin contract and tests compiled and ran successfully.

### Integration readiness and remaining work

The contract is implemented and fake-tested, but it is **not yet wired into live execution**. The next integration phase must:

1. Inject the store from app-private Android storage and run startup restart reconciliation before device polling/governed dispatch; decide record retention/schema migration operationally.
2. Add server-side action context to the actual queued `PendingInvocation`/poll/result flow; current server `DeviceGateway.submit()` creates invocation IDs and `PendingInvocation.to_dict()` does not yet carry `action_context`.
3. Bind the shared Aura action coordinator to the Device Action State owner, start one logical action for the objective, revalidate Aura-authored candidate-set identity, and call lifecycle admission before ToolExecutor. Preserve all existing ToolExecutor gates.
4. Connect bounded AgentJev candidate selection to the state snapshot while rejecting JEV unavailability, malformed/stale choices, budget exhaustion, cancellation, and no-candidate/abstain outcomes.
5. Prove end-to-end fake recovery/resume and result delivery. Only then enter app dry-run/shadow mode; no live side-effect action is authorized by this phase.

No real Android dispatch, physical phone interaction, production provider/JEV request, credential change, holdout run/label edit, APK build/install, or feature-flag change occurred. The remaining MCP raw-tool/JEV-only policy gap and Phase 1 evaluation acceptance remain separate rollout gates.

## Contract hardening addendum — 2026-10-04

**Result: PASS for the fake-only contract-hardening phase.** No lifecycle ownership changed and no live execution path was wired.

- `FileDeviceActionStateStore` protects the complete read → transition → persist transaction with the existing per-path process lock and OS file lock. The optional expected-state-version compare rejects a stale candidate decision inside that same serialized transaction. Atomic replacement remains the durable write mechanism.
- The persisted candidate-set binding includes step kind, recovery-step identity, prepared state version, candidate ID, exact tool, and SHA-256 of canonical arguments. `beginInvocation()` validates that binding before admitting an invocation; `recordResult()` requires the result digest to match the already admitted invocation. The wire snapshot includes bounded candidate identities/digests without raw args.
- A sibling `.initialized` marker contains no action state and is not a second lifecycle authority. Once a store write has begun, missing snapshot data at that path is treated as lost/corrupt state and fails closed instead of silently restoring an empty budget.
- External observation/verifier reconciliation remains necessary for `OUTCOME_UNKNOWN`. Verified success reconciles to success, verified non-completion permits bounded recovery, and ambiguity remains unknown with mutations denied.
- Fake recovery proof preserves `logical_action_id=action_001` across initial `NODE_NOT_FOUND`, recovery steps, subsequent action attempt, observation, and external verification. Restart tests preserve budget/identity/terminal/unknown state; candidate drift and result-argument drift are rejected without state mutation.
- Verification: cached Kotlin compiler + JUnit **36 passed**; targeted Python route/protocol/device bridge suite **68 passed**; `git diff --check` passed. The focused Gradle task could not start because host JDK setup failed with `Unable to establish loopback connection`; Android Gradle tests are therefore **blocked/unverified**, not passed.

The next integration phase remains separate: inject the store into app-private Android startup, propagate lifecycle context/results through actual server/device envelopes, enforce lifecycle admission before live ToolExecutor/device dispatch, and connect bounded AgentJev recovery. No real device/AgentJev/provider traffic or holdout changes are authorized by this addendum.
