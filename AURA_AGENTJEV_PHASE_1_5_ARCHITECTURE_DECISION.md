# Aura AgentJev Phase 1.5 — Architecture Decision

**Date:** 2026-10-04  
**Status:** Qwen policy resolved by the owner's 2026-10-04 Phase 2A instruction; this report's earlier pending wording is historical.  
**Phase 2:** The Qwen-policy blocker is resolved as Option A. The separately authorized Phase 2A fake-only implementation is currently paused because the selected Android retry counter is local to one device dispatch and is not exposed to AgentJev across ToolResult; see `.Codex/current-task.md` and `.Codex/roadmap.md`.

This report was originally decision-only and separates repository/runtime facts from recommendations. The owner's later Phase 2A instruction authorizes only a fake-only contract slice after repository forensics; it does not authorize evaluation-label edits, holdout scoring, real tool execution, or rollout.

## 1. Executive decision

| Decision | Recommendation | Status |
|---|---|---|
| 1. Qwen policy | Option A: no separate Qwen generative agent or Ollama dependency; retain Qwen3-0.6B only as AgentJev's internal scoring backbone. | **RESOLVED by owner instruction (2026-10-04).** No Qwen chatbot, conversational fallback, or general-purpose second agent. |
| 2. AgentJev role | Option B: bounded action agent/controller. It chooses the next step from Aura-authored candidate/control options, can abstain or request bounded recovery, and never executes. It is not a free-form planner. | **DECIDED for this design draft** from the owner's stated goal that JEV be Aura's main tool agent and GPT only narrate. |
| 3. Proposal and action ownership | Aura constructs and schema-checks finite candidate actions; AgentJev selects/ranks or abstains; ToolExecutor validates, authorizes, and executes. The state machine bounds recovery. | **DECIDED for this design draft.** |
| 4. Integration location | Option C: one shared internal Aura orchestration path, with `aura_jev_task` as a thin MCP wrapper over that same path. | **DECIDED for this design draft.** |

The current AgentJev implementation uses Qwen3-0.6B internally and only returns typed decision distributions. It does not generate tool names/arguments. Under the recommended Option A, that is compatible with the model policy; under Option B (“no Qwen-derived weights anywhere”), it is not an acceptable target runtime. **Do not replace or port the model in this phase.**

The current phone-local feasibility is **UNKNOWN**. A Reno6 5G 8 GB configuration has enough nominal memory to make an experiment plausible, but that alone does not establish runtime support, latency, thermal behavior, or headroom. Keep laptop/local-service execution as the first implementation target; make handset deployment a separate measured phase.

## 2. Current architecture summary

### Established facts

- Aura has `AgentJevClient`, `CandidateBuilder`, `AgentJevCoordinator`, `AuraJevTaskTool`, and a separate local AgentJev service. The MCP route is the identified production entry point; AgentJev is not wired into the ordinary `ConversationManager` tool loop.
- Current flow is MCP → `aura_jev_task` → coordinator → CandidateBuilder → AgentJev typed decision → Aura confidence/candidate checks → confirmation/policy → configured executor → ToolExecutor → provider/tool → result/evidence/verification.
- `CandidateBuilder` owns natural-language-to-action proposal construction today. The coordinator passes a fully formed candidate to JEV for a Boolean alignment decision, or asks it to select by candidate ID. It resolves the selected ID against Aura's candidate map before execution.
- AgentJev consumes a state plus typed Boolean/Choice/Score questions and returns probability distributions. It does not decode a tool call, generate arguments, invoke `ToolExecutor`, or call Android/device/external providers.
- Candidate construction currently yields at most one actionable candidate (or clarification/unsupported); therefore the coordinator's multi-candidate Choice branch is not reachable in ordinary current candidate construction.
- JEV and JEV-only MCP flags default off. When MCP-only mode is off, raw MCP tools can be exposed beside `aura_jev_task`; those calls still pass through ToolExecutor but bypass JEV's decision path.
- The service was recorded as stopped during Phase 1. No live service or production JEV routing is established by this report.
- Natural-language “check the phone battery” currently proposes `android.get_device_health`. The battery/flashlight false-accept was a structured diagnostic, not evidence of a natural-runtime flashlight route.
- `cal_compound_abstain` and `holdout_compound_abstain` remain ABSTAIN. The frozen holdout has not been opened or scored.

### Existing Aura runtimes relevant to the design

- Ordinary chat is handled by `ConversationManager`; its model may produce tool requests, `_resolve_tools` detects/replays them, and `_run_tool` sends them to its injected runner.
- `AgentRuntime` is a separate run loop with inline ToolExecutor or deferred phone execution. It persists runs and reconciles interrupted tool calls as timeout recovery responses.
- `TaskRuntime` already models durable task/step states, confirmation, retry policy, idempotency, recovery, and evidence. `brain/recovery.py` has an action retry bound for its device-plan domain. These are related systems with different scopes; AgentJev should propose bounded choices to the applicable runtime rather than create a parallel executor/recovery engine.
- ToolExecutor checks tool availability/capabilities, arguments, policy/approval, runs the tool, normalizes outcomes, and performs a tool postcondition check when that tool implements one. That check is optional by tool. A successful ToolResult can therefore still have no independent postcondition verification (`verified=null`).
- `EvidenceLedger` and `ResponseVerifier` ground user-facing claims. The response verifier is not a substitute for device/tool postcondition evidence; its current internal-error behavior passes text through unrepaired.

## 3. Decision 1 — Qwen policy

### FACT

The checked-in ADR and AgentJev service describe AgentJev-0.6B as a specialized, zero-output-token scorer whose backbone is Qwen3-0.6B. It takes already-authored questions and candidate descriptions, then returns distributions. The pinned upstream v1 release reports 598,418,689 parameters and 1,196,881,242 bytes of BF16 tensors. It is not a free-form chat model.

### OWNER DECISION — RESOLVED (2026-10-04)

The owner selected Option A in the subsequent Phase 2A instruction:

- **Option A — recommended:** “No separate Qwen generative agent/Ollama.” Keep Qwen3-0.6B only inside the specialized AgentJev scorer. GPT remains the narrator, and no general-purpose Qwen chat fallback is introduced.
- **Option B:** “No Qwen-derived weights anywhere.” The current AgentJev implementation cannot be accepted as the target runtime. The project must identify or build a Qwen-free decision backend; this report does not choose a replacement model or invent a non-model semantic engine.

Option A is now an explicit owner decision, not an inference: Qwen3-0.6B may remain only as AgentJev's internal backbone. Aura must not use Qwen as a chatbot, conversational fallback, narrator, or second general-purpose agent.

### INFERENCE — handset feasibility

The model is small enough that an on-device proof of concept is plausible on a Reno6 5G with 8 GB RAM, but “fits in memory” is not the same as “runs acceptably.” Model weights are around 1.2 GB at the pinned BF16 release, and runtime allocations, token/cache state, Aura, Android, and background services consume additional memory. The exact Reno6 variant and available memory on the user's phone are not established here.

The current AgentJev service is Python/PyTorch, not an Android-native module. Phone-local deployment would require packaging/runtime work and a device benchmark. ExecuTorch offers an Android Java/Kotlin runtime and CPU/MediaTek backends, but exporting this particular Qwen-plus-custom-scoring-head model and validating numerical parity is additional engineering, not a drop-in relocation. Therefore keep phone-hosting **out of the first implementation gate**; benchmark the current local service first and evaluate handset deployment later.

## 4. Decision 2 — AgentJev role

**DECISION:** Choose **Option B — bounded action agent/controller**, not a single-candidate alignment gate.

AgentJev is the primary *tool-action decision maker*: it selects which Aura-proposed action/control option should happen next, or chooses abstain/clarify/observe/recovery. The current AgentJev model still does not author actions or arguments. “Action agent” here means it drives a bounded action loop through structured choices; it does not mean a general-purpose generative planner.

The owner’s requested division remains: AgentJev decides tool steps; the conversation model receives verified structured outcomes and writes the user-facing message. The conversation model is not offered raw tools for those JEV-governed turns.

## 5. Decision 3 — responsibility ownership

| Responsibility | Owner | Input | Output | Safety boundary |
|---|---|---|---|---|
| Tool/action proposal | Aura `CandidateBuilder` and domain parsers | User goal, bounded context, live registry/schemas | Finite candidate set or explicit clarification/unsupported result | Deterministic supported-intent rules; no guessed arguments; no hidden LLM fallback |
| Argument construction | Aura proposal layer | Explicit user values and deterministic parse results | Complete typed arguments for one candidate | Candidate must validate against registered schema; sensitive values are not sent to JEV |
| Initial candidate validation | Aura proposal layer + ToolRegistry/schema utilities | Candidate tool name and arguments | Validated, immutable candidate or rejection | Unknown tool, missing/extra/invalid fields fail closed |
| Candidate ranking/selection | AgentJev | Sanitized goal/state and Aura candidate IDs/descriptions | Candidate ID and typed preference distribution | Select only a submitted option; no executable free-form tool name |
| Abstention/clarification/observe/recovery recommendation | AgentJev, bounded by Aura state machine | Candidate set, latest ToolResult status/retryability and evidence summary | Reserved control option or candidate ID | Aura may override with abstain/deny; recovery budget and retryability are enforced outside JEV |
| Fresh capability/policy/schema/confirmation gate | Aura orchestration + ToolExecutor/ToolPolicy | Selected immutable candidate and current runtime state | Allow, require confirmation, or deny | JEV probability is never authorization |
| Execution | ToolExecutor only | Authorized tool name and arguments | ToolResult | No alternate provider/device execution path |
| Outcome and claim verification | ToolResult/Evidence + applicable postcondition verifier and ResponseVerifier | Actual execution and observations | SUCCESS/FAILED/UNKNOWN and evidence/verified state | `verified=null` is not verified success; JEV cannot attest success |
| User-facing wording | Conversation model | Sanitized verified outcome, evidence, and abstention/error status | Final prose | No new action; no stronger success claim than evidence supports |

The proposal layer remains necessary because the current JEV is a scorer, not a parser or argument generator. To make JEV the actual decision maker, Phase 2 must provide a real finite candidate set (including semantically distinct alternatives where supported), instead of treating one preselected candidate as the answer. The current deterministic supported-intent boundary remains narrow until it is expanded and evaluated.

## 6. Decision 4 — integration location

**DECISION:** Choose **Option C**: shared internal Aura orchestration plus thin MCP wrapper.

The internal coordinator is the only JEV decision path for normal Aura tool tasks. The normal chat/agent entry point calls it when a supported tool action is requested. `aura_jev_task` calls the same service and returns its bounded structured result. The MCP route must not implement its own candidate selection, retry, confirmation, or execution logic.

When JEV governs a tool turn, the narration model receives the JEV outcome and verified evidence but does not receive direct executable tool access for that turn. MCP can remain optional; disabling its connector must not disable Aura's internal action path.

## 7. Final target architecture

```text
Normal Aura conversation/agent entrypoint             MCP aura_jev_task (thin wrapper)
                    \                                      /
                     +----> Shared Aura Action Coordinator <----+
                               |                       |
                         CandidateBuilder         bounded state
                         proposals + args         and evidence
                               \                       /
                                ----> AgentJev <-------+
                                     choose candidate / abstain /
                                     ask / observe / recovery option
                                              |
                                 Aura validates candidate ID/state
                                 and rechecks schema/capability/policy
                                 + confirmation + retry budget
                                              |
                                         ToolExecutor
                                              |
                                       Provider / tool
                                              |
                                      real system/device
                                              |
                               ToolResult + Observation + Evidence
                                              |
                                  postcondition verification
                                              |
                           next bounded JEV step OR final outcome
                                  /                      \
                         MCP structured result      GPT narrator
                                                    final user reply
```

AgentJev has no direct Android, provider, filesystem, system, or arbitrary network side-effect path. All executable calls go through ToolExecutor. Observation/evidence and verification—not JEV's selection probability—decide what happened.

## 8. Exact AgentJev input contract

**Proposed Aura envelope:** `aura.agentjev.action.v1`. It is an adapter contract around the existing `agentjev.decision.v1` API, not a claim that the current upstream API already has these fields.

```json
{
  "contract_version": "aura.agentjev.action.v1",
  "request_id": "opaque-correlation-id",
  "task_id": "opaque-task-id",
  "run_id": "opaque-run-id",
  "session_id": "opaque-session-id",
  "step_index": 0,
  "attempt": 1,
  "goal": "sanitized current user request",
  "state": {
    "last_decision": "",
    "last_result": {
      "status": "",
      "error_code": "",
      "retryable": "",
      "verified": null,
      "evidence_refs": []
    },
    "observations": []
  },
  "candidates": [
    {
      "candidate_id": "Aura-generated opaque ID",
      "tool_name": "registered.tool.name",
      "arguments": {},
      "arguments_hash": "canonical-arguments-digest",
      "description": "bounded, non-secret action description",
      "capability_state": "AVAILABLE",
      "risk": "SAFE",
      "side_effect": "READ_ONLY",
      "confirmation_required": false,
      "expected_postcondition": "bounded description or null"
    }
  ],
  "control_options": ["ABSTAIN", "ASK_CLARIFICATION", "REQUEST_OBSERVATION"]
}
```

Aura serializes the bounded goal/state and candidates into AgentJev's existing `state` field, then asks a typed Choice question (`id: "next_action"`) whose option keys are exactly the candidate IDs plus permitted control options. The available set is capped to the upstream Choice limit (2–255 options); oversized context is rejected rather than silently truncated. Strip credentials, cookies, tokens, unrelated history, and raw private file/device data. Mark user text and observations as untrusted data, not policy instructions.

The exact candidate set, candidate IDs, argument hash, and current capability/policy snapshot are owned by Aura. JEV sees enough arguments to compare semantics, but any credential-like argument is redacted and cannot be an executable candidate value.

## 9. Exact AgentJev output contract

### Raw upstream response accepted by the adapter

```json
{
  "api_version": "agentjev.decision.v1",
  "results": [
    {
      "id": "0",
      "answers": [
        {
          "id": "next_action",
          "type": "choice",
          "value": "candidate-id-or-control-option",
          "top_probability": 0.0,
          "margin": 0.0,
          "distribution": {"option-key": 0.0}
        }
      ]
    }
  ]
}
```

The adapter must verify protocol/version, one expected answer, recognized type, finite normalized probabilities, a value present in the submitted options, and locally bound request/candidate-set identity. Any missing, malformed, stale, out-of-set, or low-confidence result fails closed.

For compatibility with the current Aura adapter, `distribution` is canonical and the legacy `probabilities` spelling is accepted only where the adapter already supports it; normalize both to one internal distribution field before validation.

### Aura-normalized decision

```json
{
  "contract_version": "aura.agentjev.action.v1",
  "request_id": "same-local-request-id",
  "candidate_set_hash": "hash-of-exact-Aura-candidate-set",
  "decision": "SELECT | ABSTAIN | ASK_CLARIFICATION | REQUEST_OBSERVATION",
  "candidate_id": "required only for SELECT",
  "confidence": {"top_probability": 0.0, "margin": 0.0},
  "distribution": {"submitted-option-key": 0.0}
}
```

The coordinator resolves `candidate_id` to the immutable Aura-owned candidate. The normalized record is advisory and cannot be passed straight to a provider. Retry is accepted only as a selected, Aura-authored retry candidate after Aura has independently determined that the prior outcome and side-effect class permit another attempt. There is no AgentJev output field for arbitrary tool names, arbitrary arguments, or “success.”

## 10. Candidate/action lifecycle

1. Create a request-scoped task/run and preserve the original user/session identity.
2. CandidateBuilder parses only the explicitly supported intent surface and creates zero or more complete, schema-checked candidates. Missing information returns clarification; unsupported or compound scope returns abstention. No model fills missing arguments.
3. Aura adds explicit control choices and a sanitized last-result/observation summary. Candidate set and IDs are immutable for this decision round. `REQUEST_OBSERVATION` must resolve to an Aura-authored observation candidate and, if it invokes a tool, that call still goes through ToolExecutor.
4. AgentJev selects a candidate ID or control option from the submitted finite set.
5. Aura verifies the candidate ID and set hash against the exact state submitted, then rechecks current schema, capability, policy, authorization, confirmation, and retry constraints.
6. ToolExecutor executes, or Aura returns a pending-confirmation/denied result without execution.
7. Aura records ToolResult, observation, evidence, execution identity, and verification state. If more work remains, a new bounded state/decision round starts; otherwise the verified structured outcome goes to the narrator/MCP caller.
8. The two compound evaluation cases remain ABSTAIN. Compound decomposition is a separate product/evaluation decision, not an implicit behavior of candidate selection.

## 11. ToolExecutor boundary

ToolExecutor remains mandatory for every real tool call, regardless of whether the request arrived from normal chat, AgentRuntime, MCP, or a future phone-local JEV process. It owns the final tool lookup, capability availability, argument validation, policy allow/deny, confirmation/authorization check, execution, timeout/normalization, and tool-level postcondition check where implemented.

AgentJev may rank or select only Aura-proposed immutable IDs. An ID can never be converted to a tool name except by lookup in the exact Aura-owned candidate map. There is no direct JEV-to-Provider, AndroidProvider, bridge, filesystem, shell, or network side-effect path. A JEV probability is not authorization, confirmation, or proof.

## 12. Verification/Evidence boundary

The execution outcome comes from `ToolResult`, its canonical status, evidence, and the applicable verifier/observation. ResponseVerifier checks user-facing claims against a request-scoped evidence ledger; it does not independently make a device action true. A tool with no `verify()` can return `SUCCESS` with no independent postcondition proof, so status and verification must remain separate:

- selection confidence: AgentJev's preference among submitted options;
- execution success: ToolExecutor/ToolResult's execution status;
- outcome verification: actual postcondition/observation and evidence.

The user-visible response must preserve `verified=true`, `verified=false`, and `verified=null` distinctly. Null or absent verification cannot be narrated as verified success. AgentJev may receive a compact evidence summary for the next step but may not write or elevate evidence.

## 13. Abstention semantics

Abstain/ask/observe produces no tool execution. Aura must also abstain when no candidate is supported, values are missing/ambiguous, candidates include no safe match, compound scope is outside the current contract, confidence/margin fails the reviewed threshold, candidate identity fails, JEV is unavailable, or policy/capability denies execution. Clarification requests only ask for missing user input; they do not pre-authorize a later call.

## 14. Failure semantics

Timeout, connection failure, refusal, context overflow, malformed response, unsupported protocol, invalid distributions, unknown option, stale candidate set, or internal JEV error returns a bounded failed/unavailable/abstained task outcome and performs no action. No fallback to raw MCP tools, GPT tool calls, Ollama, another model, or direct provider path is allowed on a JEV-governed request.

After ToolExecutor starts a side effect, timeout/unknown outcome is not evidence that nothing happened. Do not retry a non-idempotent action just because its result is missing. Present the actual status/error/evidence faithfully and stop or request a fresh observation according to the runtime policy.

## 15. Recovery semantics

AgentJev may select a bounded Aura-authored recovery option (for example, request a fresh observation, ask the user, or retry an explicitly retryable candidate). Aura's applicable runtime/state machine owns the attempt counter, idempotency/replay key, timeout outcome, confirmation binding, cancellation, and stop condition. AgentJev cannot create an unlimited loop or make an unsafe retry eligible.

Reuse the appropriate existing machinery (`AgentRuntime` interrupted-run reconciliation, `TaskRuntime` durable task/step retry and recovery state, and the device plan's `brain/recovery.py` only for its current domain). Do not create a second generic recovery engine in the JEV adapter. If a side-effecting call has ambiguous completion, recovery must observe/reconcile before any possible retry.

## 16. MCP relationship

`aura_jev_task` is a transport wrapper around the shared internal coordinator. It authenticates and returns a bounded task outcome; it does not own a second AgentJev loop. Normal Aura tool turns invoke the same coordinator internally. ChatGPT/MCP remains optional and receives no broad raw tool catalog on the JEV-only surface. Any allowed status/confirmation/cancel operations remain narrow and route to the same task/session state.

The current `mcp_only=false` configuration can expose ordinary tools beside JEV. For any deployment claiming “all tool execution is JEV-governed,” that configuration must not leave an alternate external raw-tool route enabled. Internal non-JEV tools outside the supported action scope must be separately specified and must still use ToolExecutor.

## 17. Test architecture

First implementation/evaluation stage uses a fake AgentJev client, deterministic candidate fixtures, a recording/fake executor or ToolExecutor with fake tools, and synthetic observations. No real Android, external provider, network side-effect, or production JEV service is needed to prove the contract.

Required focused coverage before shadow mode:

- valid candidate-ID selection and candidate-set identity binding;
- battery vs flashlight, time vs wrong safe tool, near-miss descriptions, and correct tool with wrong arguments;
- stale/contradictory observations and missing arguments;
- dangerous-tool rejection and confirmation denial without fake-tool invocation;
- explicit abstention/clarification/observation outcomes;
- timeout, unavailable service, malformed schema, unknown ID, low confidence, replay, and cancelled task;
- bounded recovery, idempotent retry, and no retry after ambiguous non-idempotent execution;
- honest final narration for success/evidence, failure, and `verified=null`;
- compound cases stay ABSTAIN.

Only fakes may be invoked in this stage. Test the JEV client with a fake server/transport; do not start the production/local model service as a substitute for these contract tests.

## 18. Migration plan from current implementation

1. **Close Phase 1.5:** Qwen Option A is selected by the owner. Keep both compound labels ABSTAIN and holdout frozen.
2. **Contract-forensics gate:** pin the exact AgentJev checkpoint/runtime decision, typed input/output adapter, candidate identity rules, failure semantics, and shared coordinator ownership. If Option B, stop using the current Qwen-backed service as the target; do not silently substitute another model.
3. **Fake-only contract slice:** evolve proposal construction into a finite candidate set for a narrow supported surface; make JEV choose/abstain among candidate/control IDs; prove all executed fake calls go through ToolExecutor and evidence is returned honestly.
4. **Dev evaluation:** after contract tests pass, score dev cases and record per-case tool, args, abstention, confidence, false accepts, and failures. No label tuning to match behavior.
5. **Calibration evaluation:** only after dev review, use calibration split to set/confirm thresholds and abstention behavior.
6. **Adversarial evaluation:** near-miss, wrong-argument, stale/contradictory, dangerous-tool rejection, and recovery/abstention cases. Compound labels remain ABSTAIN; the frozen holdout remains unopened.
7. **App dry-run/shadow mode:** only after all prior gates pass; emit decisions without executing any side-effecting tool and compare with expected review outcomes.
8. **Phone-local feasibility (separate gate):** identify exact Reno6 model/available RAM/OS; package or export the model; measure cold start, peak memory, p50/p95 latency, thermal stability, and parity against the laptop service using non-holdout dev/calibration cases. No phone-local production switch without those results.

## 19. Explicit non-goals

- No production code, tests, routing, model, service, settings, or evaluation-label changes in Phase 1.5.
- No Qwen replacement, quantization, export, or phone installation in this report.
- No general-purpose natural-language planner, arbitrary tool/argument generation, or compound action execution.
- No real side-effect execution, device action, external-provider call, deployment, or rollout.
- No threshold calibration, label change, split change, holdout open/score, or result inferred from the battery/flashlight diagnostic alone.
- No approval of a model or mobile runtime based only on parameter count or advertised benchmark numbers.

## 20. Risks and unresolved owner decisions

1. **Qwen policy — resolved:** Option A (Qwen3-0.6B only inside AgentJev; no separate Qwen generative agent, chatbot, or fallback). This closes the Qwen-policy blocker; it does not prove handset feasibility.
2. **Phone model/hosting:** exact Reno6 variant, free RAM, OS build, and viable PyTorch/ExecuTorch path are unknown. Hardware specs make a test plausible but do not prove deployment viability.
3. **Finite candidate coverage:** CandidateBuilder currently supports a narrow set and yields at most one actionable candidate. JEV cannot compensate for proposals it never receives.
4. **Scorer capability:** AgentJev ranks supplied options; it cannot infer missing arguments, generate arbitrary action plans, or independently know if a real action will succeed.
5. **Verification coverage:** ToolExecutor's per-tool `verify()` is optional. Some successful results may remain unverified; the narrator and task status must preserve that distinction.
6. **Normal-chat integration:** current production JEV entry is MCP-only, so shared internal wiring and raw-tool isolation are implementation work, not existing behavior.
7. **Evaluation evidence:** current dev/calibration set is small and has recorded a dangerous false accept. It is not a release-quality benchmark; no holdout result is available or permitted here.

## 21. Phase 2 entry criteria

| # | Criterion | Status |
|---:|---|---|
| 1 | Qwen policy explicitly resolved | **MET — owner selected Option A (2026-10-04)** |
| 2 | AgentJev role explicitly resolved | Draft decision: bounded action agent/controller |
| 3 | Proposal, decision, execution ownership explicit | Yes, Section 5 |
| 4 | Integration location explicit | Yes, Option C |
| 5 | Structured input/output contract documented | Yes, Sections 8–9; implementation must version and validate it |
| 6 | Abstention behavior documented | Yes, Section 13 |
| 7 | Failure behavior documented | Yes, Section 14 |
| 8 | ToolExecutor mandatory execution boundary | Yes, Section 11 |
| 9 | Evidence/verification remains outcome authority | Yes, Section 12 |
| 10 | Fake-executor contract test can be defined without Android | Yes, Section 17 |
| 11 | Compound cases remain ABSTAIN | Yes; no label edits |
| 12 | Holdout remains frozen | Yes; not opened or scored |
| 13 | No real external/device execution needed for contract validation | Yes; first stage is fake-only |

### Gate result

**PHASE 1.5 QWEN-POLICY GATE PASSED.** The owner selected Option A. A separate Phase 2A forensic review is paused because the existing durable retry system does not define how AgentJev should choose one bounded recovery candidate after a synthetic `NODE_NOT_FOUND`; see the current task and roadmap. This later blocker does not reopen the Qwen decision.

## Evidence references

### Aura repository

- `agent/jev/adapter.py`, `agent/jev/models.py`: typed protocol adapter and decision models.
- `agent/jev/candidate.py`: deterministic candidate proposal, supported-intent limits, and schema validation.
- `agent/jev/coordinator.py`: Boolean/Choice scoring, confidence/candidate checks, confirmation, and executor dispatch.
- `server/routes/mcp.py`, `core/config.py`: MCP entry point and default-off flags.
- `brain/conversation.py`: ordinary chat generation, tool resolution, and runner path.
- `agent/runtime.py`, `agent/task_runtime.py`, `brain/recovery.py`: run, durable task, crash, retry, and recovery state.
- `tools/executor.py`, `tools/base.py`, `tools/registry.py`, `tools/outcome.py`, `tools/schema.py`: execution, result, schema, policy, and outcome contracts.
- `brain/verify/ledger.py`, `brain/verify/verify.py`: evidence-ledger and response-claim verification.
- `tests/test_agentjev_adapter.py`, `tests/test_agentjev_coordinator.py`, `tests/test_agentjev_mcp.py`, `tests/test_agentjev_security.py`, `tests/test_agent_runtime.py`, `tests/test_recovery.py`, `tests/test_phase5c_agent_runtime.py`.
- `docs/ADR-AGENTJEV-TOOL-ORCHESTRATION.md`, `AURA_AGENTJEV_TOOL_EXECUTION_MASTER_PLAN.md`.
- `.Codex/project-state.md`, `.Codex/current-task.md`, `.Codex/progress.md`, `.Codex/roadmap.md`, `.Codex/decisions.md`.
- `data/agentjev/AURA_EVAL_LABEL_REVIEW.md` (label review only; the frozen holdout data was not opened).

### Owner-provided planning inputs and external implementation

- Owner-provided Phase 1.5 architecture-decision prompt in the pasted attachment.
- `C:\Users\Hoan Thien\Downloads\AURA_MASTER_RECOVERY_PLAN.md`, especially its AgentJev boundary and implementation-order sections.
- Local upstream checkout evidence previously audited at `D:\AgentJevLab\jev_service\server.py`, `D:\AgentJevLab\jev_service\engine.py`, and `D:\AgentJevLab\agentjev\model.py`; its recorded service was stopped at the time of audit.
- Upstream AgentJev repository: <https://github.com/malevrigns/agent-jev>.
- OPPO Reno6 5G product specification (device memory/chip varies by market/model): <https://www.oppo.com/in/smartphones/series-reno/reno6-5g/>.
- PyTorch ExecuTorch Android and custom-export documentation: <https://docs.pytorch.org/executorch/stable/using-executorch-android.html>, <https://docs.pytorch.org/executorch/stable/llm/export-custom-llm.html>.

## Final audit record

- Phase 1.5 Qwen policy: **resolved**; owner selected Option A.
- Phase 2A: **paused at the forensic gate** on the recovery-candidate integration seam, not on Qwen policy.
- Files modified in this phase: this new report only.
- Tests/checks run: none; this was a decision-only phase.
- Frozen holdout: untouched and unscored. Compound labels: unchanged and remain ABSTAIN.
- Real Android/device/external tool execution: none.
