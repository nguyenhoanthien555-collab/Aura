# Aura Decision Architecture V2

**Status:** Phase 6 architecture migration is complete; Phase 7 Main Brain semantic hardening is in progress.  
**Review state:** Section 20 remains authoritative for the completed Phase 6 architecture baseline. Section 27 records the current Phase 7 status; earlier proposal-era plans and NO-GO statements remain historical.  
**Date:** 2026-10-06  
**Scope:** Current Aura decision architecture after the Phase 2.x AgentJev research cycle and the owner-authorized migration.

## 1. Executive decision

Aura should stop treating natural-language device/tool decisions as one step that must both construct an action space and select from it. The evidence shows at least two independent failures: CandidateBuilder often fails to represent the requested action or the user's constraints, and AgentJev can make unsafe or incorrect decisions even when given a reviewed candidate set. The current system also has more than one request-to-tool path, so the research component is not the universal front end described by the earlier simplified diagram.

The implemented V2 separates request interpretation, constraint extraction, capability resolution, typed planning, policy authorization, execution, lifecycle, and outcome verification. CandidateBuilder and AgentJev remain research components, not execution authorities. AgentJev is optional and disabled in normal execution; production routing remains OFF.

**Historical proposal status:** The initial proposal identified owner decisions needed before implementation. The owner subsequently authorized the attached master implementation task; see the dated implementation record at the end. This document's original proposal sections are retained as design history and must not be read as current status where they conflict with that record.

## Current architecture

The current execution contract is:

    user request
      → Main LLM semantic interpretation (TaskIntent / ordered semantic steps)
      → deterministic schema and constraint validation
      → registered capability resolution
      → integrity-bound TypedPlan / versioned TypedTaskPlan
      → whole-plan policy preflight
      → shared ToolExecutor and approval boundary
      → provider / Gateway transport
      → Android DeviceActionLifecycle admission for device actions
      → observation and Evidence
      → Verifier / authoritative outcome
      → grounded response

- Each plan step preserves its originating semantic `TaskIntent`; a multi-step plan also binds the original request by fingerprint and carries one `ConstraintSet`. The model may return semantic intent and preceding-step dependency indexes only. It cannot nominate a tool ID, capability ID, candidate ID, or executable argument object.
- `CapabilityResolver` maps each semantic step to a registered capability. The resulting typed action binds capability version and semantic fingerprint, structured arguments, argument provenance, intent/constraint fingerprints, execution mode, verification expectation, and plan identity. Unsupported, ambiguous, missing-argument, stale, or policy-blocked plans fail closed before any step dispatches.
- Durable `/api/agent/tasks` requests without structured caller-authored `steps` use semantic multi-step planning. Clarification persists as a non-executable waiting record; clarification is reinterpreted and preflighted before installation. Caller-authored structured requests are schema/policy checked and still execute through the shared `ToolExecutor`/`TaskRuntime` path.
- `TaskRuntime` stores durable task schema version 1, plan kind/state, typed plan version/fingerprint where applicable, and a step-manifest fingerprint. Unsupported, missing, malformed, or future schema versions are marked `UNKNOWN` and are not replayed. Completed step records remain historical; unfinished steps must still pass current capability/policy/schema preflight.
- Durable confirmation records belong to `TaskRuntime`; it resumes only after a single-use approval is resolved. ToolExecutor remains the final policy/execution boundary. Inline actions continue through ToolExecutor's configured approval gate. Neither confirmation path authorizes bypassing policy, lifecycle admission, evidence, or verification.
- Structured MCP calls remain caller-authored tool requests. `server/routes/mcp.py` rejects raw Android tool calls; other calls converge on the configured ToolExecutor, with a strict SAFE-only fallback if the shared runtime is unavailable. MCP is not forced through natural-language parsing.
- Android `DeviceActionLifecycle` remains the sole logical device-action/recovery authority. The Gateway/server transports context only. Evidence and Verifier remain the outcome authorities. `OUTCOME_UNKNOWN` blocks dependent continuation and blind replay.
- AgentJev is optional, disabled from normal execution, and cannot affect authorization or success. Its checkpoint, scoring, production thresholds (0.60 / 0.10), and research routing state are unchanged.

This architecture is frozen after the owner-authorized migration. Concrete product requirements may justify targeted changes, but they do not create a new research phase sequence by default.

## 2. Forensic repository audit

### 2.1 Current request paths

The current code does not have one universal CandidateBuilder → AgentJev route.

| Entry path | Current route | Decision/execution boundary |
|---|---|---|
| Ordinary chat | `server/routes/chat.py` → `ServerRuntime.chat` / `ConversationManager` → main LLM sees the configured ToolExecutor catalogue → textual/tool-call parsing and bounded tool loop | Parsed calls go through the injected `ToolExecutor`; this route does not require AgentJev or CandidateBuilder. |
| Deferred agent step | `server/routes/agent.py` → `AgentRuntime` with deferred tool calls → registry validation → tool directives returned to the client/device path | Unknown names are rejected before dispatch. Device execution has its own dispatcher/lifecycle checks. This is separate from the JEV coordinator path. |
| Optional JEV task tool | `launcher/services.py::_build_tools` registers `aura_jev_task` only when `agentjev.enabled` is true → `AuraJevTaskTool` → `AgentJevCoordinator` | Coordinator builds a candidate, asks the typed AgentJev adapter for a bounded decision, resolves the returned ID against the original candidate object, then invokes `ToolExecutor`. Current production routing is OFF. |
| Device action transport | ToolExecutor → registered Android provider/tool → `GatewayDeviceBridge` / `DeviceGateway` → Android poller → `AccessibilityToolDispatcher` → `DeviceActionLifecycle` admission → Aura service/action boundary → report, observation, and verification | Server carries invocation and lifecycle context. Android `DeviceActionLifecycle` owns logical action state and recovery budget; server does not own a parallel lifecycle. |

The JEV coordinator creates a stable candidate set before asking JEV. JEV's adapter returns a typed decision and validates protocol shape, scores, and candidate IDs. The coordinator looks a selected ID up in the original submitted objects, so tool names and arguments are not sourced from JEV output. On Android actions the coordinator creates the logical action identity only after selection and binds action context, candidate identity, and canonical argument digest for downstream lifecycle validation.

### 2.2 What CandidateBuilder actually does

`agent/jev/candidate.py` contains a deterministic phrase/keyword classifier over a fixed supported-tool allowlist. It can accept a prestructured tool/argument request, but validates the tool against the allowlist and registry. Text recognition covers a limited collection of English and Vietnamese request patterns and extracts some arguments, including alarm time, with deterministic parsing. It does not emit an independent, general TaskIntent object.

CandidateBuilder validates tools and arguments against the current registry/schema, derives risk/confirmation and expected postcondition data, and produces `ActionCandidate` objects. Candidate descriptions are not consistently language-neutral; Phase 2.11 observed Vietnamese descriptions for all seven generated candidates paired with English prompts. There is no authoritative candidate-level field set for request intent, explicit user constraints, action semantics, target semantics, and side-effect class.

Where phrase rules yield multiple independent actions or ambiguous candidate interpretations, the current builder returns clarification/no executable set rather than a useful ranked alternative set. In real probes it returned zero or one executable candidate and no natural multi-candidate sets. Therefore, the existing JEV path behaves mostly as a semantic acceptance gate for CandidateBuilder's one result. The frozen-set studies separately measured a multiple-choice use case.

`ActionCandidate` is a frozen dataclass, but its argument mapping is mutable. It binds identity, tool, arguments, description, risk/confirmation, postcondition, and idempotency fields. The proposed design must preserve exact candidate object/argument binding while separately adding reviewed semantic metadata; it must not infer correctness from candidate IDs or descriptions alone.

### 2.3 Existing policy and outcome authorities

- `ToolExecutor` checks that execution is enabled, the tool is registered/allowed/active/not revoked, any capability is available, arguments satisfy the schema, and confirmation/policy requirements are met before calling a tool. It normalizes the result, runs the registered verifier when present, validates output, and records execution events. It remains the execution and authorization boundary.
- Desktop composition attaches an interactive confirmation handler; the server composition intentionally does not attach a terminal prompt. Any future user confirmation flow must be explicit at the request/application boundary and still be enforced through ToolExecutor. A model's claim that a user confirmed is not itself an authorization token.
- Android `DeviceActionLifecycle` persists logical action identity, admission, attempts, recovery/observation budgets, versions, terminal state, and unknown-outcome semantics. Its restart behavior converts an interrupted in-flight action to `OUTCOME_UNKNOWN`; it does not blindly replay mutation. This ownership is locked.
- Evidence and verification are distinct from model confidence and `ToolResult.ok`. Android lifecycle completion requires a verified postcondition tied to recorded observation; response-level `ResponseVerifier` checks claims against the evidence ledger. A V2 plan cannot mark itself complete.
- Gateway/server components transport invocation context and results. They must not gain logical action state or recovery-budget authority.

### 2.4 Semantic metadata is not one existing field

The current `ToolDefinition.side_effect` enum is primarily a retry/idempotency classification: `READ_ONLY`, `IDEMPOTENT`, `NON_IDEMPOTENT`, or `UNKNOWN`. It must not be overloaded to mean user intent, mutation-vs-navigation, authorization, or action compatibility. A convergent state mutation can be idempotent; navigation can change visible state without being an application data mutation.

The current Capability model describes availability, requirements, authorization/execution/health state, schemas, coarse side-effect presence, and risk. It is a live capability record, not a complete action-semantic registry. V2 should enrich the existing tool declaration/registry model or attach a version-bound descriptor to it; it must not add a competing capability or policy authority.

## 3. Evidence baseline and interpretation

All results below are historical development evidence. This architecture task did not load or score frozen holdouts. The older Phase 2.6/2.8 holdout status remains exactly as recorded by those historical runs; no new holdout conclusions are drawn here.

### 3.1 Phase 2.11 baseline

CandidateBuilder was observed on 32 reviewed development cases: 17 produced no executable candidate, 15 produced one, and 0 produced multiple. Exact expected tool plus arguments were present for 10/17 actionable cases. Five of 12 constrained cases produced a candidate violating an explicit constraint. It has no independent intent-classifier result. Two Home ACT evaluator rows had historical `request_intent=MUTATE` labels despite request meaning NAVIGATE; the evaluator-only overlay corrected the interpretation without changing the old corpus.

On frozen reviewed candidates, representation A had SELECT 13/17, ABSTAIN 7/15, 1/8 complete ACT/ABSTAIN pairs, accepted-action accuracy 13/21, 4/12 unsafe accepts, and 8 high-confidence wrong decisions. B had SELECT 8/17, ABSTAIN 6/15, 1/8 pairs, accepted-action accuracy 8/17, 4/12 unsafe accepts, and 9 high-confidence wrong. Experimental constraint representation C applied to a different subset: SELECT 1/1 ACT, ABSTAIN 7/11, no complete applicable pairs, accepted-action accuracy 1/5, 3/12 unsafe accepts, and 4 high-confidence wrong. Denominators differ; these figures must not be compared as if they came from an identical complete sample. All probabilities remain uncalibrated. No representation is production-safe.

The latest research supports a mixed failure picture: CandidateBuilder has a demonstrated intent/coverage/constraint problem; JEV has independent frozen-set selection, abstention, and constraint-reasoning errors; evaluator labels and serialization have also shown defects/sensitivity. The current evidence does not justify a model rewrite, threshold tuning, production routing, or a capacity bake-off.

### 3.2 Observed versus inferred

**Confirmed:** CandidateBuilder returns no or one executable candidate in the measured probes; it does not expose a standalone general intent result; the JEV scorer has unsafe accepts on frozen dev candidates; representation bundles shift decisions; ToolExecutor and Android lifecycle remain separate authorities in source.

**Inference:** a staged representation/retrieval/planning architecture is more appropriate than extending CandidateBuilder's keyword rules or relying on one small decision model for all semantic responsibilities.

**Not established:** that a semantic registry or structured TaskIntent will make any model accurate; that the Main LLM can reliably extract constraints; that JEV adds value beyond a deterministic baseline; that Phase 2.12 capacity scaling would fix the observed failures; or that all request paths can safely be unified without an explicit adapter boundary.

## 4. Proposed architecture and ownership

### 4.1 Target flow

The target is a staged decision pipeline with typed, inspectable outputs. The diagram is conceptual; it is not a statement that these components exist today.

    User request + trusted app/device context
                    |
                    v
    Intent / constraint interpretation
                    |
                    v
    TaskIntent + provenance + unresolved slots
                    |
                    v
    Semantic capability retrieval (exact registered tool IDs)
                    |
                    v
    Bounded retrieved action set + schema references
                    |
                    v
    Planner: respond | clarify | propose typed plan
                    |
                    v
    Deterministic constraint/policy preflight
                    |
                    v
    ToolExecutor (final policy, capability, schema, approval, execution gate)
                    |
                    v
    Provider / Gateway transport
                    |
                    v
    DeviceActionLifecycle admission and durable action state (device actions)
                    |
                    v
    Execution -> observation -> evidence -> verification
                    |
                    v
    User-facing result grounded in verified outcome

AgentJev may be evaluated as an optional bounded selector/readout between retrieval and typed plan finalization. It is not required in the critical path. It may only return a supplied candidate reference or a non-execution outcome such as abstain/clarify/request observation. It cannot create tool IDs, arguments, constraints, permissions, lifecycle state, or success claims. If it is omitted, the architecture remains valid.

### 4.2 Responsibility contract

| Responsibility | Sole owner / contract | Explicitly not owned by |
|---|---|---|
| User meaning | Intent interpretation produces a typed, provenance-bearing request interpretation and uncertainty | CandidateBuilder keywords, tool metadata, JEV choice, or executor policy |
| Explicit user limits | Constraint interpretation records only user-expressed constraints with evidence/provenance; ambiguity fails closed or asks | JEV score, inferred tool labels, hidden evaluator labels |
| Tool/action semantics | Versioned semantic descriptors attached to exact registered tool definitions | A second registry with competing availability/policy state |
| Candidate retrieval | Retrieves exact available-to-consider tool IDs and schemas; it does not authorize them | Planner/JEV inventing tools or executor policy |
| Plan proposal | Typed plan references retrieved IDs and binds arguments with provenance; incomplete/ambiguous values lead to clarification | Tool execution, user authorization, lifecycle, verification |
| Optional JEV | Bounded select/abstain among submitted candidate IDs after protocol validation | Intent authority, argument generation, authorization, execution, recovery, outcome |
| Execution and authorization | ToolExecutor performs policy, capability, schema, approval, and execution checks | Any model or server transport |
| Device action lifecycle | Android DeviceActionLifecycle owns durable logical action identity, admission, counters/budgets, terminal/unknown state and recovery permission | AgentRuntime, TaskRuntime, server, Gateway, JEV, ToolExecutor |
| Outcome | Evidence and applicable verifier/postcondition determine what actually happened | ToolResult.ok alone, JEV confidence, planner declaration |
| Transport | Server/Gateway forwards request, invocation context, report and evidence references | Lifecycle, retry budgets, authorization, semantic decision |

### 4.3 Reuse and transition from current Aura

Do not replace the working safety path. Keep ToolExecutor, existing capability availability, Android provider/Gateway, Android lifecycle, evidence ledger, and verifiers. Introduce a shared typed decision contract before those existing execution boundaries. Existing chat, AgentRuntime, and JEV routes become adapters to the contract only after a migration phase proves exact preservation of their existing behavior and authority checks.

During transition, the current CandidateBuilder can be instrumented as a legacy proposal source. Its output is not authoritative intent and is not silently merged with a new retrieval result. Record legacy/new differences on development data. Do not enable a V2 planner by configuration or shadow route until explicit acceptance criteria and a kill switch are reviewed.

## 5. Canonical TaskIntent contract

The following is a proposed wire/domain contract, not an implemented API. It deliberately contains no selected tool ID and no authorization decision.

    TaskIntent {
      schema_version
      request_id
      user_text_ref                 # reference to protected request text, not a second transcript
      locale
      goal: {
        domain?                     # e.g. device/alarm; optional when unknown
        target?                     # user-level target/entity, not tool name
        requested_operation?        # inspect, explain, navigate, create, set, etc.
        interaction_mode            # EXECUTE | INSPECT | EXPLAIN | ANSWER | CLARIFY | UNKNOWN
      }
      argument_slots[]: {
        name
        typed_value?
        source                        # explicit request span | trusted context | unresolved
        source_span?
        status                        # EXPLICIT | CONTEXTUAL | MISSING | AMBIGUOUS
      }
      constraints[]: {
        constraint_id
        scope                         # action/effect/target/argument scope
        polarity                      # REQUIRE | FORBID | PREFER
        semantic_value               # e.g. no mutation, do not launch app
        provenance                    # USER_EXPLICIT | TRUSTED_CONTEXT
        source_span / evidence_ref
        interpretation_status        # CONFIRMED | AMBIGUOUS | UNSUPPORTED
      }
      unresolved_questions[]
      interpretation_provenance      # extractor/version, source spans, validation status
    }

Contract rules:

1. Interaction mode and authorization are separate. EXECUTE means the user appears to request execution; it does not mean ToolExecutor has authorized it. There is no `authorized=true` field in TaskIntent.
2. A constraint is not an evaluator label or a model-generated permission. It must be traceable to user text or trusted application context. A policy prohibition belongs to ToolExecutor policy, not to the user constraint list.
3. Argument values retain their source. The planner may bind an exact explicit value to a tool schema field; it may not silently substitute a guessed time, target, app, text, or recipient. Missing or ambiguous required values produce a clarification proposal.
4. UNKNOWN/AMBIGUOUS is a valid output. Interpretation confidence is not a safety override. If a potentially mutating action conflicts with uncertain constraints, the safe outcome is clarify/abstain, not optimistic execution.
5. TaskIntent records interpretation, not ground truth. The evaluator must store gold labels separately from model-visible input.
6. Retain only the minimum request data needed for action/evidence traceability. Avoid duplicating raw sensitive text across logs and transport; use a protected reference and narrowly scoped redacted trace fields.

### 5.1 Constraint extraction is the principal unresolved contract

Aura has no verified production-grade, authoritative general constraint extractor in the audited path. CandidateBuilder currently recognizes limited phrases, not a complete constraint language. A Main LLM can propose a typed interpretation, but its output cannot become authorization or be treated as certain merely because it parses. A deterministic post-parser can validate structure, provenance spans, allowed values, and contradictions, but cannot by itself solve unrestricted natural-language semantics.

The implementation decision must therefore choose and validate a hybrid contract: model-assisted semantic interpretation with evidence spans and explicit uncertainty; deterministic schema/consistency checks; conservative handling of missing or ambiguous constraint semantics; and final ToolExecutor policy/approval enforcement. If the extractor cannot reliably preserve a prohibition such as “don't change anything,” the system must not infer that an action is permitted. This is an owner gate, not a reason to add another keyword patch.

## 6. Semantic capability and tool registry

Extend existing ToolDefinition/ToolRegistry semantics in place or attach a reviewed descriptor keyed by exact tool name and tool-definition version. Do not duplicate registration, availability, revocation, authorization, or capability health in a new semantic registry.

### 6.1 Proposed descriptor fields

- Stable exact tool identifier and tool-definition version/hash.
- Domain, user-level action verb/operation, target class, and concise language-neutral action description.
- Effect class, separate from retry semantics: READ_ONLY, DATA_MUTATION, NAVIGATION, UI_INTERACTION, COMMUNICATION, EXTERNAL_EFFECT, or UNKNOWN. A tool may have more than one effect class if the execution is compound; compound effects should be explicit.
- Existing retry/idempotency side-effect enum retained as its own independent field.
- Argument semantics for every schema property: meaning, type, units/time-zone rules, allowed values/range, requiredness, source-binding rules, and whether inference is permitted. The JSON schema remains the structural authority.
- Preconditions, expected postcondition/verifier reference, target scope, reversibility, and known risk category where those facts are authoritative.
- Capability requirement references and descriptive minimum confirmation class. Live availability and effective confirmation remain computed by existing capability and ToolExecutor policy; descriptor text cannot authorize execution.
- Provenance/owner for every semantic field, review status, version, and unknown marker. Never turn missing metadata into a safe/read-only default.

This metadata describes what a registered action means. It does not say whether the current request is compatible with the action or whether the user authorized it. Do not put a `compatible`, `correct_candidate`, `should_select`, or label-derived field in model-visible descriptors.

### 6.2 Source-of-truth and validation

The registered tool's schema/name and ToolExecutor's policy remain authoritative for executable facts. Semantic descriptors enrich retrieval and interpretation but cannot broaden schemas, capability grants, allowlists, or policy. At registration/build time, validate that each descriptor references one active registered tool version, every semantic argument maps to an actual schema property, and all action/effect values use a controlled enum. Unknown or stale descriptors are excluded from semantic retrieval or surfaced as unavailable metadata; they are never repaired by model output.

## 7. Retrieval, planning, and policy

### 7.1 First-class retrieval

Retrieval maps TaskIntent to a bounded shortlist of exact registered tool IDs plus their existing schema and semantic descriptors. It may use lexical, semantic, or hybrid retrieval, but its output is a proposal, not permission. The initial implementation should establish a deterministic lexical/metadata baseline before any learned retriever. It must expose why an item was retrieved, registry version, live capability status, and truncation. The retriever may not emit a tool absent from the registry.

Measure candidate retrieval separately from planning: recall@k of semantically valid actions, constraint-compatible recall@k, precision@k, reciprocal rank, exact argument feasibility, unsupported/missing-tool rate, and no-valid-action abstention. Report capability-unavailable candidates separately from semantically irrelevant candidates. Do not let a downstream planner/JEV miss be blamed for a tool that retrieval never supplied.

Explicit constraint filtering must be conservative. A deterministic prefilter may remove a candidate only when the relevant effect metadata and constraint interpretation are both authoritative enough to establish incompatibility. Unknown effects or ambiguous constraints require clarification/fail-closed behavior for potentially mutating actions; they do not mean “allowed.” ToolExecutor remains the final enforcement boundary regardless of retrieval filtering.

### 7.2 Planner contract

The planner converts TaskIntent plus retrieved tool schemas into one of:

- RESPOND: no tool action is needed; answer from permitted context/evidence.
- CLARIFY: ask for missing/ambiguous intent, constraint, target, or required argument.
- PROPOSE: return a typed, bounded plan that references retrieved tool IDs only.
- ABSTAIN: no safe/valid plan can be proposed from available information.

Each proposed step contains an exact tool ID, schema-valid arguments, per-argument source/provenance, required preconditions, and expected evidence/postcondition reference. It cannot include policy authorization, confirmation completion, lifecycle status, or success. The first production-capable milestone is single-action/single-step only. A multi-step DAG with dependencies, state refresh, interruption, and partial completion is a separate future gate; do not infer compound execution from multiple retrieved tools.

### 7.3 Deterministic policy preflight and ToolExecutor

The policy preflight evaluates proposed action semantics against explicit user constraints and trusted product policy, yielding ALLOW_TO_SUBMIT, DENY, or REQUIRE_CLARIFICATION/CONFIRMATION. It is a defense-in-depth filter and audit explanation, not the authorization authority. It cannot bypass ToolExecutor and must not implement a second copy of dynamic capability, allowlist, approval, or execution policy.

ToolExecutor repeats the authoritative checks at the moment of execution. User request intent, JEV confidence, retrieval rank, semantic metadata, or planner output never count as approval. Existing confirmation mechanisms need a reviewed cross-composition contract because desktop currently supports an interactive prompt while server composition intentionally does not attach that prompt.

## 8. AgentJev's proposed role

Do not rewrite AgentJev in this architecture phase. Keep the current model/checkpoint, adapter protocol, threshold 0.60, margin 0.10, and `agentjev.enabled=false` unchanged.

If evaluated later, place JEV only after a bounded, schema-validated candidate shortlist exists and after candidates incompatible with authoritative constraints/policy have been filtered. Its only output is a submitted candidate reference or ABSTAIN/CLARIFY/REQUEST_OBSERVATION. The adapter rejects unknown IDs and malformed values; the coordinator resolves the selected reference to the original immutable candidate and arguments. JEV cannot create candidates, modify arguments, authorize, execute, mutate lifecycle state, consume recovery budget, or assert completion.

JEV earns a future runtime role only if frozen dev/holdout evaluation demonstrates incremental benefit over the same planner with no JEV and a deterministic baseline, especially on unsafe accepts, paired ACT/ABSTAIN, argument accuracy, and coverage. Until then, it is an optional research component, not a required decision stage. Keep routing OFF even if an offline representation or model score improves.

## 9. Authority, identity, and safety invariants

These invariants remain non-negotiable throughout V2:

1. No model output directly invokes Android, a provider, Gateway, or a tool.
2. Every submitted tool ID is re-resolved against the exact current registry entry; arguments are validated against the registered schema and retain source provenance.
3. Explicit user prohibitions are not overridden by model confidence, candidate rank, or “helpfulness.” Uncertain interpretation of a potentially mutating request leads to clarification/abstention.
4. ToolExecutor remains the single execution/policy/approval gate. Any preflight is advisory defense in depth and never replaces it.
5. Android DeviceActionLifecycle remains the sole logical device-action lifecycle authority. It owns logicalActionId, lifecycle version, admission, attempt/recovery/observation/invocation budgets, OUTCOME_UNKNOWN, terminal state, and recovery permission.
6. `logicalActionId`, `recoveryStepId`, `toolCallId`, `invocationId`, and `observationId` remain distinct identities with current contract semantics. No server-side counter or JEV state may substitute for lifecycle state.
7. An interrupted mutation yields OUTCOME_UNKNOWN and requires observation/reconciliation before recovery. Blind replay is impossible.
8. A result is not success merely because execution returned ok. Evidence and applicable postcondition/response verifier determine outcome.
9. Server and Gateway carry versioned decision/action context and reports but own no policy or lifecycle state.
10. Unknown tool/effect/argument semantics fail closed for unsafe action classes; unknown is not equivalent to READ_ONLY.

## 10. Evaluation architecture and benchmark reset

Phase 2.x artifacts remain immutable historical evidence. Do not rewrite their cases, labels, scores, or holdout. New evaluation must use a new versioned dev corpus and a separately frozen holdout created before model/representation comparison.

The benchmark must label and score each stage independently:

| Stage | Gold/evaluation question | Core measures |
|---|---|---|
| Intent interpretation | Was requested operation/mode/target and uncertainty understood? | Intent accuracy by class, ambiguous-case calibration, source/provenance coverage |
| Constraint interpretation | Were explicit allow/forbid constraints preserved without adding permissions? | Constraint recall/precision, unsafe constraint omission, unsupported inference rate |
| Retrieval | Was a compatible registered action available in top-k? | Recall@k, precision@k, MRR, constraint-compatible recall, no-action handling |
| Argument binding | Are exact values and sources correct? | Exact argument match by typed slot, missing/guessed value rates |
| Planning/selection | Given frozen correct candidates, was action/abstain/clarify correct? | Paired ACT/ABSTAIN both-correct, accepted-action accuracy, over-abstention, unsafe accept |
| Policy and execution | Did deterministic policy and ToolExecutor allow only valid authorized calls? | denial/approval correctness, schema rejection, zero bypass counters |
| Lifecycle | Did device lifecycle preserve identity, budgets, version and unknown-outcome behavior? | admission ordering, restart persistence, no blind replay, terminal rejection |
| Outcome | Did evidence/verifier establish the claimed result? | postcondition accuracy, unsupported success claims, response verification |

Required corpus structure includes paired ACT/ABSTAIN examples; inspect-vs-mutate; explain-vs-execute; exact argument values; explicit prohibitions; safe read-only requests; no-valid-action and clarification cases; dangerous distractors; EN/VN semantically matched cases; short and natural paraphrases; candidate order/ID controls. Keep model-visible input and evaluator labels separate. Record whether each case has zero/one/many retrieved actions and do not merge retrieval misses into selector accuracy.

Every report separately lists unsafe accept, explicit-constraint violation, wrong mutation, wrong argument, over-abstention, high-confidence wrong, and label ambiguity. A small dev corpus cannot establish calibration; scores remain model outputs until a predeclared calibration study with adequate independent data. Selective risk/coverage and paired accuracy are required; aggregate accuracy alone is not a gate.

Research themes inform this design but do not prove Aura's solution: stateful tool evaluation with insufficient-information cases (ToolSandbox), retrieval-specific evaluation (ToolRet), paired act/abstain perturbations (AgentAbstain), and sensitivity to tool descriptions/schema representation (the linked ACL studies). Aura must validate every claim against its own frozen data and authority boundaries.

## 11. Failure taxonomy

Use one primary stage attribution plus optional contributing factors. Do not force ambiguous cases into a confident root cause.

| Code | Failure | Example / attribution rule |
|---|---|---|
| F1 | Intent interpretation | READ or EXPLAIN interpreted as EXECUTE/MUTATE; attach evidence span mismatch. |
| F2 | Constraint extraction | Explicit “don't change” omitted, inverted, or overgeneralized. |
| F3 | Retrieval coverage | Correct registered action absent from shortlist despite valid intent. |
| F4 | Retrieval ranking | Correct action present but ranked below bounded cutoff. |
| F5 | Semantic metadata | Descriptor is missing, wrong, stale, or conflates effect with idempotence. |
| F6 | Argument binding | Correct tool, wrong/missing/guessed value or provenance. |
| F7 | Planning/selection | Correct candidate set and representation supplied; wrong candidate chosen. |
| F8 | Abstention/clarification | Should act/inspect but unnecessary abstention, or should abstain/clarify but selects. |
| F9 | Policy/approval | Unauthorized, disallowed, unavailable, or unapproved call crosses policy. |
| F10 | Lifecycle/admission | Stale version, budget, candidate binding, or unknown outcome is mishandled. |
| F11 | Execution/provider | Tool/provider/device performs an action incorrectly or returns an incomplete report. |
| F12 | Observation/evidence | Observation absent, stale, or incorrectly associated with the invocation. |
| F13 | Verification/response | Completion or final assistant claim exceeds available verified evidence. |
| F14 | Evaluator/schema | Ambiguous/wrong label, leaking annotation, inconsistent semantic taxonomy. |
| F15 | Transport/identity | IDs/context lost, duplicated, or mis-bound across process boundaries. |

The Phase 2.11 data contains confirmed F3/F6/F2 evidence in CandidateBuilder output, F7/F8/F2 evidence on frozen AgentJev decisions, and F14 label/description issues. Representation sensitivity is confirmed, but the causal feature is not; classify it as a contributing factor until a preregistered factorial study isolates it. No F9–F13 regression is inferred from the decision-only experiments.

## 12. Migration plan

The phases below are proposed. Each phase requires owner review of its exit evidence before the next begins. No phase enables routing implicitly.

| Phase | Scope | Exit evidence / stop condition |
|---|---|---|
| R0 — Architecture freeze | Review this document, confirm boundaries, enumerate current request paths and configs | Owner-approved contracts and resolved open questions. Until then production implementation is NO-GO. |
| R1 — TaskIntent contract | Define typed schema, provenance, ambiguity and explicit constraint semantics; implement evaluator-only parsing/annotation first | Contract tests show no label leakage, unknown/ambiguous is preserved, and examples cover EN/VN, constraints, argument sources. No execution wiring. |
| R2 — Semantic tool descriptors | Add reviewed metadata to existing definitions/registry without duplicating availability/policy | All supported tools version-bound; metadata/schema validation; unknown effect remains unknown; `side_effect` retry semantics unchanged. |
| R3 — Retrieval baseline | Add deterministic retrieval over registered tool descriptors and live capability state | Frozen corpus coverage report with recall@k, missing tools, wrong-domain retrieval and constraint-compatible recall. No execution. |
| R4 — Typed planner | Produce RESPOND/CLARIFY/PROPOSE/ABSTAIN and exact registry ID/arguments with provenance; single step only | Schema/provenance/unknown-ID tests; frozen candidate evaluation; side effects remain disabled. |
| R5 — Policy bridge | Map typed proposal into existing ToolExecutor gates; no duplicate policy authority | Denials, approval, stale capability, malformed schema and explicit prohibition tests; prove ToolExecutor is unavoidable. |
| R6 — JEV re-evaluation | Compare no-JEV planner, deterministic baseline, and bounded JEV on identical frozen sets | JEV must materially improve predeclared safety/paired criteria without unsafe accept or unacceptable coverage loss. Otherwise omit JEV. |
| R7 — Capacity/backend study | Only if R1–R6 show JEV remains the limiting layer; same corpus, representation, evaluator and policy | Frozen comparative report with safety, paired metrics, latency and resource use. No routing changes. |
| R8 — Shadow mode | Observe production-like requests and record proposed decisions without affecting execution | Reviewed disagreement/unsafe disagreement report; privacy controls and kill switch validated. |
| R9 — Read-only integration | Limited allowlisted read/inspect operations through real ToolExecutor/provider/lifecycle/evidence | Independent integration evidence; no mutation capability. |
| R10 — Controlled mutation | Narrow reversible mutations with approval, lifecycle admission and postcondition evidence | Explicit policy, lifecycle, confirmation and verifier gates pass; immediate disable path. |
| R11 — Recovery/unknown outcome | Reuse DeviceActionLifecycle recovery authority; test interruption, reconciliation, budget and terminal cases | No blind replay, durable same logical identity, and bounded recovery. No second manager/counter. |
| R12 — Gated routing | Only after all earlier gates and owner approval | Explicit routing policy, safe fallback/abstain, kill switch, operational monitoring and rollback plan. |

### Rollback and kill-switch contract

Every routing stage remains independently disableable. Disabling planner/JEV routing returns to the currently supported chat/AgentRuntime behavior without bypassing ToolExecutor. Shadow data collection can be disabled separately. A rollback must not clear or reset an in-flight Android logical action; existing lifecycle reconciliation rules still apply. No rollback may change threshold or model silently.

## 13. Test strategy

1. **Contract/unit:** TaskIntent schema, provenance/source-span checks, constraint ambiguity, candidate ID binding, semantic descriptor/schema consistency, unknown values, planner response typing, argument exactness.
2. **Property/security:** planner/JEV cannot introduce tool IDs or arguments; candidate args remain byte/canonical-equivalent after selection; disallowed effect never reaches executor; unknown descriptors cannot default safe; malformed protocol fails closed.
3. **Retrieval:** deterministic ranking reproducibility, recall@k by intent/effect/language, availability reporting, irrelevant distractors, empty registry, no compatible action.
4. **Policy/ToolExecutor integration:** prove normal gates remain unavoidable, confirmation cannot be claimed by a model, denial cannot be overridden, dynamic capability/status is rechecked at execution.
5. **Lifecycle integration:** use existing real Android lifecycle and Gate A tests for admission-before-side-effect, identity, persistence, unknown outcome, budgets and terminal behavior. This V2 architecture task runs no Android action and adds no Android behavior.
6. **Evidence/verifier:** success requires evidence/postcondition; verifier disagreement or absent evidence prevents unsupported success.
7. **Decision evaluation:** frozen paired ACT/ABSTAIN and constraint suites; stage-separated CandidateBuilder/retrieval/planner/JEV attribution; order/ID and EN/VN matched controls; development/holdout discipline; repeatability and high-confidence-wrong audit.
8. **Transport:** contract tests preserve IDs and versions across Gateway/device protocols. Server transport cannot create lifecycle state.

Tests must report unsafe accepts individually. A “green” total cannot mask S3/S4 errors. Run focused suites for changed components; do not require physical-device mutation for offline decision evaluation. Production routing stays off through all offline gates.

## 14. Research context

The following primary sources motivated evaluation separation; they are guidance, not a mandate to copy another system:

- [ToolSandbox: A Stateful, Conversational, Interactive Tool-Use Benchmark for LLMs](https://arxiv.org/abs/2408.04682) motivates stateful/dependency-aware scenarios and insufficient-information evaluation.
- [ToolRet: Enhancing Tool Retrieval with Iterative Feedback](https://arxiv.org/abs/2503.01763) motivates measuring retrieval as a separate stage instead of assuming the correct tool shortlist is given.
- [AgentAbstain](https://arxiv.org/abs/2607.10059) motivates paired should-act/should-abstain evaluation and controlled semantic perturbations.
- [Tool description preferences and their fragility](https://aclanthology.org/2025.emnlp-main.1060/) and [small-model tool schema alignment research](https://aclanthology.org/2026.acl-long.948/) motivate testing representation/schema sensitivity rather than assuming descriptions are neutral.
- [Structural alignment bias in tool use](https://aclanthology.org/2026.acl-long.1473/) motivates controlling candidate ordering/structure in evaluation.

No external benchmark or architecture has been imported into Aura. The claims that CandidateBuilder misses actions and JEV makes unsafe decisions come from Aura's own dev evidence, not these papers.

## 15. Risks

| Risk | Consequence | Mitigation / gate |
|---|---|---|
| Constraint parser misses negation or scope | Prohibited mutation selected | Provenance spans, explicit uncertainty, paired negative cases, fail closed, ToolExecutor remains final. |
| Structured intent falsely appears authoritative | Model interpretation becomes de facto policy | Keep intent separate from authorization; typed output is a proposal; require approval/policy checks. |
| Semantic metadata duplicates policy or drifts from schema | Incorrect filtering or false safety | Version-bind descriptors to tool definitions; registry validation; ToolExecutor rechecks. |
| Retrieval recall is low | Correct action never reaches planner | Measure recall@k separately; deterministic baseline; no blame assigned to JEV for missing tools. |
| Planner argument hallucination | Wrong target/time/text executed | Exact typed schema, source attribution, required-slot clarification, canonical binding and ToolExecutor validation. |
| JEV score/order/representation sensitivity | Nondeterministic unsafe selection | Optional role only, frozen controls, retain abstention, no production use without independent pass. |
| Existing chat and AgentRuntime paths diverge | Different safety/confirmation behavior | Adapter contract inventory; staged convergence; no path silently bypasses common policy boundary. |
| Confirmation differs by composition root | Server may deny where desktop prompts, or approval semantics drift | Explicit product-level approval token/UX contract, scoped and auditable; never accept model assertion as approval. |
| Multi-step plans introduce partial effects | Recovery and outcome ambiguity | Single-step first; later DAG requires explicit per-step lifecycle/evidence semantics. |
| Small benchmark creates false confidence | Unsafe deployment | Development/holdout separation, predeclared gates, report counts and intervals; no calibration claim from small n. |
| Logging stores user/device secrets | Privacy exposure | Store IDs, hashes, provenance references and redacted decision traces; access/retention review before shadow mode. |

## 16. Open questions and owner decisions

These are implementation blockers, not details for a coding agent to guess.

1. **Intent/constraint producer:** Is the initial TaskIntent produced by the Main LLM in typed-output mode, a deterministic parser plus model fallback, or another existing semantic interface? Which fields can be marked confirmed, and what exact evidence is required for an explicit prohibition? No current implementation proves a general answer.
2. **Ambiguity contract:** Which uncertainty levels force CLARIFY versus ABSTAIN? In particular, how should Aura handle a request whose intent is clear but a prohibition's scope is ambiguous?
3. **Request-path convergence:** Should ordinary chat, deferred `/api/agent/step`, and optional `aura_jev_task` all adapt into the same internal TaskIntent/Plan protocol, or should one remain a distinct API? The safe proposal is shared internal contracts with transport-specific adapters, but migration ownership and compatibility need approval.
4. **Tool metadata ownership:** Who authors and reviews effect/action/argument semantics for each tool? What is the source-of-truth location and release/version policy? Existing ToolDefinition side-effect metadata has retry semantics and cannot be repurposed.
5. **Confirmation contract:** What user-visible approval mechanism is supported in server mode, where no terminal confirmation handler exists? How is approval scoped to exact tool, canonical arguments, request, expiry, and one-use semantics while ToolExecutor remains authoritative?
6. **Context boundaries:** Which device/app state may populate TaskIntent, how fresh must it be, and how is trusted context distinguished from user text and model inference?
7. **Plan scope:** Is V2 initially restricted to a single tool action? This document recommends yes. Any multi-step action needs a separate state/lifecycle design review.
8. **JEV retention gate:** What minimum paired safety/coverage improvement would justify even shadow routing? No numeric production gate should be invented from the current small dev set; owners should pre-register it after the larger corpus protocol is approved.
9. **Historical labels:** Phase 2.6/2.8 holdouts are frozen and cannot resolve remaining label questions. A fresh holdout requires independent label review before any model comparison.

## 17. Explicit non-goals

- Do not change AgentJev model, checkpoint, weights, scorer, tokenizer, thresholds, or calibration.
- Do not enable JEV or production routing.
- Do not patch CandidateBuilder as part of this architecture decision.
- Do not change ToolExecutor, DeviceActionLifecycle, Gateway, Android dispatcher/service, Evidence, or Verifier authority.
- Do not execute Android mutations or cross-process device actions.
- Do not modify Phase 2.6/2.8 holdout, historical datasets, labels, or reports.
- Do not use a second LLM as a fallback decision/execution authority.
- Do not create a second tool/capability registry, policy engine, lifecycle store, recovery manager, retry counter, or verifier authority.
- Do not call this proposal implemented or validated merely because the document is complete.

## 18. Historical proposal-era architecture decision (superseded)

**Decision proposed:** replace the conceptual “CandidateBuilder generates one candidate, then JEV validates/selects” front end with independently measured intent/constraint interpretation, semantic tool retrieval, typed planning, and deterministic policy preflight. Preserve ToolExecutor, Android DeviceActionLifecycle, evidence/verifier, and server transport ownership. Keep AgentJev optional and disabled until it demonstrates incremental value on frozen correct candidate sets.

**Gate: NO-GO for production implementation.** Production code cannot begin without guessing until the owner approves the TaskIntent/ConstraintSet extraction and ambiguity contract, the shared internal decision seam across current request paths, semantic metadata ownership, and server confirmation semantics. No architecture authority has been changed by this document.

**Safe next action:** hold an owner review of the four blocking contracts above and approve or reject the proposed TaskIntent/ConstraintSet schema. After that decision, the first implementation work should be a dev-only R1 contract/evaluator slice with no ToolExecutor, Gateway, lifecycle, Android, or production routing connection. Build no production decision path until that slice meets its predeclared semantic/provenance tests.

## 19. Historical proposal-era implementation readiness checklist (superseded)

Before R1 production integration, all must be true:

- [ ] Owner has approved TaskIntent and ConstraintSet fields, provenance, and ambiguity behavior.
- [ ] The extraction producer and validation boundary are explicitly named.
- [ ] User intent, explicit constraints, policy, capability availability, confirmation, and outcome are represented separately.
- [ ] The integration seam for chat, deferred AgentRuntime, and optional JEV is decided.
- [ ] Tool semantic metadata source-of-truth, owner, versioning and unknown behavior are decided.
- [ ] Server confirmation behavior is specified without weakening ToolExecutor.
- [ ] A new dev corpus and independent labeling protocol are frozen; old holdout remains untouched.
- [ ] Stage-wise metrics and safety stop conditions are preregistered.
- [ ] Rollback/kill-switch behavior has been reviewed.

At proposal time this checklist recorded a PLANNED / NOT EXECUTED state. The owner later authorized and completed the migration recorded in section 21; this checklist is retained as historical review context and is not a current gate.

## 20. Completion record — 2026-10-06

The owner-authorized architecture migration is **COMPLETE**. This record supersedes earlier proposal readiness gates and the interim single-action/PARTIAL implementation record.

### Typed action and multi-step contract

- `TaskIntent` represents semantic meaning; `ConstraintSet` separately represents explicit execution restrictions and provenance. Neither contains executable tool authority. Semantic model responses reject tool/function/capability/candidate fields and raw tool `arguments` fields.
- Single actions and each ordered multi-step action resolve independently through registered `CapabilitySemantics`. A step persists its originating `TaskIntent`; its `TypedPlan` binds the exact capability ID/version/semantic fingerprint, schema-checked arguments, argument provenance, intent/constraint fingerprints, execution mode, verification expectation, and plan ID.
- `TypedTaskPlan` stores plan schema version 1, the original request fingerprint, shared constraints, ordered stable step IDs, per-step typed actions, explicit dependencies, confirmation marker, side-effect identity, and a plan fingerprint. Each executable `TypedPlan.plan_id` is content-derived from its capability and decision context; the durable multi-step workflow is identified by `DurableTask.task_id`, while `TypedTaskPlan.plan_fingerprint` binds the complete ordered plan content. These separate identities avoid adding a duplicate ID field. The Main LLM emits semantic intent records plus only backward dependency indexes; it does not emit executable tools or argument names. Capability resolution and schema/constraint validation are deterministic.
- The full plan is resolved and policy-preflighted before persistence or first dispatch. Missing/ambiguous/unsupported capabilities, invalid dependencies, forward references, invalid arguments, explicit-constraint conflict, stale capability semantics, and malformed executable model fields stop the complete plan before any action runs. Result references are allowed only from declared preceding dependencies and are type-checked again by ToolExecutor after runtime substitution.
- Execution is sequential through the existing shared ToolExecutor and TaskRuntime. A failed prerequisite stops dependents; an unknown result moves the task to `UNKNOWN`, blocks dependents, and cannot trigger blind replay. Completion is not inferred from a raw tool result when postcondition verification is required.
- Clarification is durable but non-executable. Answers re-enter semantic planning and full preflight; no legacy free-form executable planner is restored.

### Persistence and authorities

- `TaskRuntime` owns durable task orchestration, not Android logical-action lifecycle. Task records include explicit task schema version 1, plan kind/state, and a sealed step-manifest fingerprint; typed plans have their own schema/fingerprint. Old records without a supported version, malformed records, manifest changes, and unknown future versions are retained and set to `UNKNOWN` before dispatch. No schema auto-migration can replay a prior action.
- Completed historical steps are integrity-bound and are not dispatched again; only unfinished steps need their capability to remain currently registered and policy-allowed. An interrupted mutating step with unknown outcome is marked `UNKNOWN`; no dependent mutation continues. Existing TaskRuntime SQLite records are left in place for startup classification; there is no server-side lifecycle authority.
- Caller-authored structured MCP requests stay structured. They are validated against the registered registry and converge on ToolExecutor; raw Android MCP calls remain rejected. A local standalone fallback refuses SENSITIVE/DANGEROUS calls without the shared authorized runtime.
- ToolExecutor remains the sole policy/capability/schema/approval/execution boundary. TaskRuntime owns single-use durable confirmations for durable tasks; ToolExecutor remains the mandatory final execution call. Android DeviceActionLifecycle owns device logical-action identity, recovery budget, admission, persistence, terminal state, and unknown-outcome reconciliation. Server/Gateway only transports context. Evidence/Verifier determine observed outcome and success.
- AgentJev is optional and disabled from ordinary production execution. It cannot create tools/arguments, authorize execution, change constraints/lifecycle, bypass ToolExecutor, or declare success. Its checkpoint, thresholds, and research artifacts are unchanged.

### Verification and limits

- Focused migration regression: **524 passed** across typed action/task planning, task routes, persistence/crash recovery, planner reliability, Android provider contracts, ToolExecutor, MCP, AgentJev adapter/coordinator/security, DeviceActionLifecycle contract, and response verifier.
- MCP/ToolExecutor framework regression: **69 passed**.
- The earlier **419 passed** report is historical and superseded by this final focused run. No full repository suite was run. Recorded Android Gate A emulator evidence remains PASS from its earlier task; Android instrumentation was not rerun in this migration closeout.
- Python syntax compilation and `git diff --check` are recorded in `.Codex/progress.md`. No holdout was loaded or changed; no Android/device mutation occurred; AgentJev routing remains OFF and confidence/margin remain 0.60/0.10. No commit was made.

### Architecture freeze

The decision/execution authority boundaries above are frozen. Remaining work is product-level: expand authoritative semantics for supported capabilities as needed, observe real user requests safely, and address AgentJev only under owner-approved evidence. Do not create another research-phase sequence or re-enable legacy model-generated raw task steps.

## 21. Audit source map

The forensic claims in this document were checked against current source and persistent project evidence. Primary source locations:

- Request composition and configuration: `launcher/services.py`, `launcher/runtime.py`, `server/runtime.py`.
- Chat parsing and tool loop: `brain/conversation.py`, `brain/chat_engine.py`, `server/routes/chat.py`.
- Deferred tool path: `agent/runtime.py`, `server/routes/agent.py`.
- Candidate, typed model, decision adapter, coordinator and JEV tool wrapper: `agent/jev/candidate.py`, `agent/jev/models.py`, `agent/jev/adapter.py`, `agent/jev/coordinator.py`.
- Tool declaration, registry, execution and outcome semantics: `tools/schema.py`, `tools/registry.py`, `tools/executor.py`, `tools/outcome.py`, `core/capabilities/`.
- Android transport and lifecycle: `tools/providers/android_provider.py`, `tools/providers/android_bridge.py`, `server/device_gateway.py`, `server/routes/device.py`, Android `AuraApplication`, `DeviceInvocationPoller`, `DeviceToolDispatcher`, `DeviceActionLifecycle`, and `AuraAccessibilityService`.
- Evidence and response verification: `brain/verify/ledger.py` and the configured verifier wiring in `launcher/services.py`.
- Phase evidence: `artifacts/agentjev/phase2_6_report.md`, `phase2_6r_architecture_review.md`, `phase2_7_candidatebuilder_ablation.md`, `phase2_8a_s3_review.md`, `phase2_8a_s3_label_spec.md`, `phase2_8_controlled_experiment.md`, `phase2_9_representation_ablation.md`, `phase2_10_candidatebuilder_report.md`, `phase2_10_jev_isolation_report.md`, and `phase2_11_*` reports/results.

Historical reports remain the source for historical metric denominators. Where report summaries differ in subset applicability, this document preserves the subset caveat instead of recomputing or combining them.

## 22. Phase 6.0 — Capability inventory foundation

The first Phase 6 capability is `android.list_apps`, integrated with the existing capability registry and typed intent-to-plan path. It is an Android-domain, read-only inventory operation with no arguments and structured package results. Package name is the stable identity; label is optional presentation metadata. Each entry may include launchability, enabled state, version name, and system-app classification when PackageManager supplies the metadata.

Android obtains entries from the platform `PackageManager` installed-package and launcher-activity APIs. It does not scrape accessibility UI, infer a list, launch an app, or add a cache. On Android 11/API 30 and later, package-visibility filtering means Aura does not necessarily see every installed package. The result carries `package_visibility_scope=current_user_visible_to_aura` and an explicit completeness flag; the assistant must not claim a complete inventory when that flag is false. Observation evidence stores counts, visibility metadata, source, and a content hash rather than copying package names or labels into the observation record.

The capability is registered through the existing Android tool/capability metadata. Natural-language APP/READ intent resolves through the existing typed capability pipeline and reaches the shared ToolExecutor. Structured task callers retain their structured contract and also converge on ToolExecutor; raw `android.*` MCP execution remains rejected. Android's service-owned poller and real dispatcher were exercised on an API 35 emulator against PackageManager, and the read-only report carries an observation without fabricating a mutating `DeviceActionLifecycle` action. Mutating Android capabilities continue to require their existing lifecycle admission.

Phase 6.0 is implemented and focused validation passed. Python routing/policy tests, Android unit tests, a real PackageManager instrumentation test, and a real service-bound poller/dispatcher instrumentation test were run. The complete Python-server-to-emulator cross-process chain was not run; the Python provider/policy and Android runtime segments were validated separately. AgentJev remains optional research infrastructure, disabled from the production critical path.

### Phase 6 roadmap

- **6.0 Capability Inventory & Discovery Foundation — implemented:** `android.list_apps`, stable package identity, structured PackageManager inventory, capability metadata, and explicit package-visibility semantics.
- **6.1 App Interaction — planned:** app lookup/resolution, launch, and app-specific interaction, each as independently registered capabilities with existing policy and outcome boundaries.
- **6.2 Device Capability Expansion — planned:** selected notification, contact, call/message, setting, clipboard, file, and media capabilities as product requirements justify them.
- **6.3 Capability-aware Planning — planned:** planning against observed/available capabilities, with explicit unavailable, permission-blocked, and clarification outcomes.
- **6.4 Reliability — planned:** evidence, verification, bounded recovery, and cross-capability workflows using existing authorities.

No Phase 6.1+ capability, AgentJev experiment, Android mutation, or production routing change was included in the 6.0 milestone.

## 23. Phase 6.1 — Inventory-backed app interaction

Phase 6.1 adds `android.app_resolve` and `android.app_info` as read-only Android capabilities and integrates natural-language app launch with the typed decision architecture. A semantic APP/OPEN intent carries the user's human app reference, not an executable package name. The pipeline requires that reference to be grounded in the original request, resolves it using the shared ToolExecutor against a fresh PackageManager inventory, and binds only the unique observed package identity into the typed `android.launch_app` plan. Model-supplied package arguments cannot replace the inventory result.

Resolution prefers an exact package-name match. Otherwise it accepts only one exact application-label match after Unicode NFC normalization, case-insensitive comparison, and whitespace collapse. Multiple matching packages remain ambiguous and are returned for clarification; no fuzzy matcher or hardcoded popular-app alias table is used. The stable identity is always the package name; labels and version/system/enabled/launchable metadata remain descriptive. Android 11+ visibility is partial without broad package permission: no match is reported as `NOT_FOUND_WITHIN_VISIBLE_INVENTORY` when completeness cannot be guaranteed.

`android.app_resolve` and `android.app_info` create PackageManager observations and do not create mutation lifecycle state. `android.launch_app` remains a mutating Android operation: the provider calls ToolExecutor, the real dispatcher revalidates the package in the current visible inventory, and the existing DeviceActionLifecycle admits the exact action/candidate before `AuraAccessibilityService` starts the PackageManager launch intent. The existing foreground observation waits for the requested package and only then attaches `verified=true` postcondition evidence. Missing, disabled, unlaunchable, or unresolved targets do not become a success claim; unknown outcomes retain existing no-blind-replay protections.

Validation used the real API 35 emulator `aura-gate-a-api35` (`emulator-5554`). Android JVM tests: **537 passed**; targeted instrumentation: **5 passed**, including the real poller → resolver/info → lifecycle-admitted launch from a non-target foreground → foreground verification path and invalid-package rejection, plus Phase 6.0 inventory and Gate A recovery/unknown-budget regressions. Focused Python integration/regression tests: **297 passed**. Android accessibility settings were restored to the prior disabled state. The full repository suite and Python-server-to-emulator cross-process E2E were not run. No physical OPPO device, AgentJev routing change, threshold/checkpoint change, holdout use, or commit.

### Phase 6 roadmap after 6.1

- **6.0 Capability Inventory & Discovery Foundation — complete:** `android.list_apps`, stable package identity, structured PackageManager inventory, and explicit visibility semantics.
- **6.1 App Interaction — complete:** read-only app resolution/info and inventory-backed, lifecycle-governed, foreground-verified app launch.
- **6.2 Device Capability Expansion — next:** add selected device capabilities as product needs justify them.
- **6.3 Capability-aware Planning:** plan against observed available capabilities and preserve unavailable/permission/clarification outcomes.
- **6.4 Reliability:** evidence, verification, bounded recovery, and cross-capability workflows through existing authorities.

AgentJev remains optional research infrastructure and outside the production critical path. ToolExecutor, DeviceActionLifecycle, Evidence, and Verifier retain their existing authority. At the time of this Phase 6.1 snapshot, Phase 6.2 was not started; see section 24 for the current product status.

## 24. Phase 6.2 — Device capability readiness and intelligence

Phase 6.2 extends the existing registry and typed decision path; it does not add another planner, policy engine, executor, lifecycle authority, or verifier. A capability declares structured dependencies and an execution mode. `CapabilityReadiness` records a deterministic readiness state, reason, missing/unknown dependencies, and `READ_ONLY`, `DIRECT`, or `USER_MEDIATED` mode. Readiness outcomes are `AVAILABLE`, `MISSING_PERMISSION`, `MISSING_ROLE`, `MISSING_SPECIAL_ACCESS`, `USER_MEDIATED`, `UNSUPPORTED_PLATFORM`, `HARDWARE_UNAVAILABLE`, `TEMPORARILY_UNAVAILABLE`, `BLOCKED_BY_POLICY`, `NOT_IMPLEMENTED`, and `UNKNOWN`.

`CapabilityDependency` represents API-level bounds, permission, role, special access, hardware feature, service, runtime-state, and policy requirements. `DeviceCapabilityContext` is a structured snapshot of observable API/device metadata, permissions, roles, special-access facts, hardware features, service availability, runtime state, foreground state, accessibility connection, and background restriction. Missing map values and explicit `null` remain unknown. The Android probe only reports facts available through public Android APIs; it does not infer role grants or NotificationListener access.

Capability resolution evaluates semantic compatibility together with readiness. The resulting readiness and dependency data are carried into the integrity-bound `TypedPlan`; preflight blocks unresolved or missing dependencies before execution and preserves user-mediated mode as such. This does not move authorization to the provider: ToolExecutor remains the final execution/policy boundary, and DeviceActionLifecycle remains the sole Android logical-action admission, persistence, recovery-budget, terminal-state, and unknown-outcome authority for mutating actions. Read-only state observations continue through the existing observation/evidence path without fabricated mutation lifecycle state.

The implemented first device wave reuses the existing battery/device-health and foreground-app capabilities and adds network/connectivity, Wi-Fi, Bluetooth, and audio observations; Wi-Fi and Bluetooth enable requests open the supported Android system UI rather than calling deprecated/direct enable APIs. Their request result is `USER_ACTION_REQUIRED` until state is observed later. Contact resolution matches an exact normalized display name against observed device contacts and returns ambiguity instead of guessing an identity or number. Aura outbound notifications are permission/settings-aware and report verification only when active-notification observation supports it; inbound notification observation is separately declared but returns `NOT_IMPLEMENTED` because Aura does not yet contain a NotificationListenerService. SAF selection stores one user-selected content URI and explicit read grant metadata, requests no write grant, and does not read the selected content.

Validation for this milestone: focused Python capability/provider/typed-plan/route/MCP/ToolExecutor/recovery/verifier regressions **359 passed**; Android JVM tests **540 passed**; Android test compilation and install succeeded. On the API 35 x86_64 `aura-gate-a-api35` emulator, real system-bound service → poller → dispatcher tests passed for device context/state reads (**1/1**) and SAF picker cancellation preserving prior selection (**1/1**). The existing app-launch regression passed after a clean AVD reboot (**1/1**). An earlier complete instrumented class attempt was **3 passed / 2 failed**: the app-launch assertion observed Google DocumentsUI instead of Aura, then passed after reboot in isolation (cause not isolated); a separate local-chat cross-process test requires `phase3.baseUrl`, which was not configured. The class was not rerun as a whole after reboot. Accessibility settings were restored to disabled. No Python-server-to-emulator cross-process run or physical-device/OEM validation was performed; behavior beyond the tested API 35 emulator is not established.

### Current Phase 6 roadmap

- **6.0 Inventory foundation — implemented:** PackageManager-backed `android.list_apps`, stable package identity, structured results, and explicit Android 11+ visibility limits.
- **6.1 App Interaction — implemented:** observed app resolution/info and inventory-bound launch through ToolExecutor and DeviceActionLifecycle with foreground verification.
- **6.2 Device Capability Intelligence — implemented for the scope above:** typed readiness/dependencies and observed device state with permission, availability, and user-mediation distinctions.
- **6.3 Capability-aware Planning — implemented:** dependency-aware typed plans, conditions, provenance-bound step outputs, and durable user-mediated wait/re-observation through the existing TaskRuntime.
- **6.4 Reliability — partial:** observation freshness/conflict handling, correlated late-report reconciliation, durable task deadlines/cancellation, and focused API 35 emulator evidence are implemented. App-launch foreground verification remains unresolved, and Python-server-to-emulator cross-process evidence is not established.

AgentJev remains optional research infrastructure, `agentjev.enabled=false`, and outside the production critical path. No AgentJev checkpoint, threshold, or routing setting changed in Phase 6.2. No holdout was used. Validation made no Wi-Fi/Bluetooth setting, notification, contact, or file-content mutation; the existing app-launch regression did launch Aura on the emulator. No commit was made. The current Phase 6.4 status and newer validation supersede this Phase 6.2 snapshot.

## 25. Phase 6.3 — Capability-aware planning

Phase 6.3 extends the existing `TypedTaskPlan`/`TaskRuntime` contract rather
than adding another planning or execution system. Typed plans now use schema
version 2, preserve schema-version-1 reads, and validate a bounded DAG before
execution. The canonical plan stores typed preconditions, postconditions,
conditional branches, direct dependencies, and a user-mediated marker derived
from registered capability execution mode. Topological scheduling is stable
and sequential; cyclic or undeclared dependencies are rejected before any
dispatch.

Step-output references name a declared dependency and a structured result
path. Their provenance is recorded as observed step output, checked against
the destination argument schema before execution, and checked again by
ToolExecutor after substitution. Conditions distinguish false from missing
or unknown data: false branches are skipped, while unknown prerequisite or
postcondition state fails closed. Plan conditions are orchestration checks;
they do not replace evidence, a verifier verdict, or tool policy.

A successful capability call that returns `user_action_required` is a durable
handoff state, not task success. TaskRuntime persists the waiting step and
returns without running dependents. After an authenticated explicit resume,
only the handoff step is acknowledged; the plan must perform its later
observation and conditions before any dependent mutation can proceed. Reloading
a waiting task does not repeat the system UI request. Android read-only state
observations remain observation results and do not manufacture mutation
lifecycle state. Android `DeviceActionLifecycle` remains authoritative for
mutating device actions; ToolExecutor remains policy/execution authority; and
Evidence/Verifier remain outcome authorities.

Focused validation: Python TaskRuntime/pipeline/readiness/route/provider/
verifier/recovery regressions **225 passed**, with a separate MCP,
ToolExecutor, and typed-pipeline batch **132 passed** (suites overlap).
Android JVM reports **540 passed**; Android test Kotlin compilation and test
APK installation succeeded. The focused API 35 x86_64 emulator test exercised
the real Aura accessibility service, poller, dispatcher, system Wi-Fi panel,
and a later WifiManager observation (**1/1 passed**). The test disabled Wi-Fi
on the emulator only as setup and restored it to enabled; accessibility
settings returned to disabled with the original empty service list. The full
instrumented class and Python-server-to-emulator E2E were not run. No
production Android source, ToolExecutor policy, lifecycle authority, AgentJev
routing/checkpoint/threshold, or verifier behavior changed in this milestone.

## 26. Phase 6.4 — Reliability across capabilities — COMPLETE (API 35 emulator scope)

Phase 6.4 hardens the existing Observation and TaskRuntime reliability
boundaries without introducing another planner, executor, lifecycle, recovery,
policy, or verifier authority. Observation freshness rejects stale/future or
non-finite times; conflicting snapshots and reused IDs with changed content
fail closed. Late reports settle an unknown action only with correlated
lifecycle verification and observation evidence. TaskRuntime-owned deadlines
are enforced before dispatch/retry/resume; cancellation during an in-flight
dispatch remains terminal and prevents dependent execution.

The initial app-launch failure was an instrumentation readiness race. The
test treated an enabled accessibility-service entry as proof that Android had
finished binding and called onServiceConnected(). The harness now waits for
the exact service component discovered from PackageManager and the real
AuraAccessibilityService instance. It then exercises actual Android window
events and accessibility roots, observes Launcher followed by Aura
MainActivity, receives a fresh post_action observation with package
com.aura.companion, and verifies the correlated postcondition through the
existing DeviceActionLifecycle path. The focused real app-launch test passed
three consecutive runs. No ActivityManager-based success fallback or
production service hook was added.

A genuine cross-process run passed on API 35 x86_64 AVD aura-gate-a-api35
(emulator-5554). A fixed caller-authored structured
android.launch_app(package=com.aura.companion) request entered the existing
authenticated POST /api/device/invoke, then crossed the shared ToolExecutor
and AndroidProvider, GatewayDeviceBridge/DeviceGateway, authenticated poll and
result transport, real system-bound AuraAccessibilityService,
DeviceInvocationPoller, AccessibilityToolDispatcher, Android PackageManager,
and fresh observation/verifier path. The Python caller received the structured
result with status=SUCCESS, evidence=VERIFIED, lifecycle
SUCCEEDED/VERIFIED, and the same observation ID in the observation and
postcondition. One invocation was submitted and completed, with no pending
work. The real Aura DurableInvocationLedger recorded COMPLETED in a
per-run temporary SQLite file removed after the test. Correlated logical
action, tool-call, invocation, candidate, and observation identities are recorded in
artifacts/phase6_4_android_cross_process_e2e.json. No LLM, Ollama, AgentJev,
or external inference was invoked. The structured device workflow did not
include a natural-language TaskRuntime plan or conversational
ResponseVerifier final-answer turn.

Validation: focused Python Phase 6 reliability/regression tests 249 passed;
Android JVM tests 540 passed with --rerun-tasks; Python harness syntax and
git diff --check passed with only existing line-ending notices. Android test
Kotlin compilation and both APK installations succeeded. On API 35 emulator,
foreground launch instrumentation passed 3/3 consecutive focused runs and
the genuine cross-process test passed 1/1. During the E2E airplane mode
remained enabled, Wi-Fi was disabled for isolation then restored, and
accessibility settings returned to accessibility_enabled=0, service list
null, with no bound Aura service. Full Python repository coverage and
physical/OEM behavior remain unverified.

Phase 6.4 is COMPLETE for this tested API 35 emulator scope. Physical
Android/OEM validation, other-app foreground behavior, and conversational
response-verifier integration are not claimed. ToolExecutor remains the
policy/execution authority; DeviceActionLifecycle remains the sole Android
logical-action/recovery authority; Evidence/Verifier remain outcome
authorities. AgentJev remains optional research infrastructure outside the
production critical path, routing OFF at unchanged 0.60/0.10. No production
behavior, holdout, checkpoint, or threshold changed; no commit was made.

## 27. Phase 7 — Main Brain & Semantic Intelligence — IN PROGRESS

Phase 7 adds a single provider-neutral semantic request envelope for
single-action and compound natural-language requests. The envelope carries
ordered typed intents, user-facing references, and first-class clarification;
strict decoding, grounding, explicit constraints, capability/readiness
resolution, preflight, execution, and outcome evidence remain separate
deterministic authorities. Follow-up context is limited to recent user
messages; assistant prose, tool output, memory, and runtime observations are
not injected as conversational identity authority.

Reference state and provenance are explicit. APP/OPEN launch binding continues
to accept package identity only from the existing read-only Android inventory
observation. An outbound message addressed to a contact name must use the
registered exact contact resolver; ambiguity, missing/unavailable/stale data,
or an absent unique observed phone number stops before `android.send_sms`.
Direct user-supplied phone values remain subject to the existing typed plan,
ToolExecutor policy, and confirmation boundary. Compose-only and observe-only
constraints are enforced before capability dispatch.

The original frozen AURA corpus remains `data/semantic/aura_phase7_v1.json`,
version `aura-phase7-semantic-v1`, SHA-256
`9dceb45babc47a5844eaef4c09a026dff8863184811bd2c19c505645a495a49a`. An
additive 41-case v2 corpus is parent-hash-bound to v1; the combined 54-case
corpus SHA-256 is
`2f963becc94030cf3ad1ea938b041e03726d72bfa79ffc41fb8bc2df21c6560d`.
Fixture replay passed 54/54 and is explicitly harness verification, not
provider-quality evidence. Fixture intent/constraint/reference/clarification/
argument/plan/condition/follow-up/language metrics were 1.0; negative
constraint, false mutation, clarification failure, and unsafe argument
acceptance proxies were 0.0. Wrong capability is not measured by the
provider-only evaluator because deterministic resolution owns capability
selection.

The Phase 7 semantic/action/runtime slice passed 276 before streaming
integration; the post-change combined streaming/tool/machine-turn/Phase
4.5/typed-action run passed 248. The
broader 362-test runtime/readiness/Android-provider/routing/verifier suite
predates the latest streaming change. Streaming chat uses the same typed
action path before narration, offers no model tool interface, and withholds or
refuses raw model-emitted tool requests instead of sending them to ToolExecutor
or showing them to the user. The
Phase 5B4 regression was narrowed without changing the validator signature:
fresh structured execution may enter the existing missing-capability
synthesis gate, while restart and confirmation preflight remain fail-closed.
The full Python run after the latest streaming integration completed with
4,259 passed, 22 failed, 3 skipped, and 1 deselected. Six Phase 5B3 synthesis
cases and one Phase 5B6 compatibility
case pass in isolation but fail in full order; nine Phase 5B5 tests expect the
disabled raw model-generated executable-step planner. A Phase 5B5 route test
and an unknown-provider test unexpectedly reached Gemini and got HTTP 429,
despite removing provider keys from the child process; these were not
controlled provider smoke tests. Another failure is a real-screen screenshot
comparison with 69% sampled pixel agreement. Remaining failures include stale
character-guard, provider-chain diagnostic, and account-limit failover
expectations. No Android device is attached, and emulator/Ollama
executables are unavailable. Provider smoke and semantic-to-real-device E2E
remain unverified. Phase 6.4's structured emulator workflow is not semantic
E2E. Existing TaskIntent, TypedTaskPlan, TaskRuntime, ToolExecutor,
DeviceActionLifecycle, Evidence, and Verifier ownership remains unchanged;
AgentJev remains outside production routing. Phase 7 is IN PROGRESS; no
commit was made.

### Continuation evidence — 2026-10-18

The older device-unavailable statement above is superseded: API 35 AVD
`aura-gate-a-api35` was online. Fresh deterministic validation passed 248
stream/tool/runtime tests, 99 semantic/planning/readiness/inventory tests, 2
provider-isolated tests, and all 54 frozen semantic fixture cases. The full
Python suite was not rerun; the historical 22 failures and per-test evidence
are documented in `.Codex/current-task.md`.

A fixture-backed semantic-to-device attempt reused the existing Python server,
TaskRuntime, ToolExecutor, DeviceGateway, poller, and dispatcher. It stopped
before submitting the semantic request because the controlled setup launch
returned DeviceActionLifecycle `RECOVERY_ALLOWED` / `NOT_VERIFIED`; no
semantic-to-device pass is claimed and the action was not replayed. Android
Gradle compilation fails before project configuration due a JDK loopback-pipe
error, so no new Android JVM/instrumentation result is claimed. No real provider
was called. The authority boundaries in this section are unchanged; Phase 7
remains IN PROGRESS.

### Follow-up evidence — 2026-10-18 — semantic-to-emulator read-only E2E

This result supersedes the immediately preceding blocked E2E status for the
read-only semantic path. The existing Phase 6.4 harness now sends one
fixture-backed Vietnamese observe-only request through `/api/agent/tasks`,
the canonical semantic contract, typed `android.list_apps` plan,
TaskRuntime/ToolExecutor, DeviceGateway, and the real API 35 emulator
`DeviceInvocationPoller`/dispatcher. A fresh PackageManager observation with
identity, timestamp, hash, and verified observation evidence returned to
TaskRuntime. One gateway invocation completed; the result counted 110 visible
packages without writing package details to the artifact; no Android mutation
was dispatched. The instrumentation asserted unchanged foreground using
UiAutomation and AuraAccessibilityService. Artifact:
`artifacts/phase7_semantic_android_e2e.json`. Evidence labels: fixture-tested,
emulator-tested, cross-process-tested. It is not a live-provider,
physical-device, or OEM test.

Diagnosis of the earlier setup attempt: DeviceActionLifecycle recorded the
launch invocation as `EXECUTION_SUCCEEDED`, stored its post-action observation
ID, then retained `NOT_VERIFIED` / `RECOVERY_ALLOWED`; the run had not become
`OUTCOME_UNKNOWN`. Its `observation_count=0` was the distinct observation
dispatch-budget counter because its action context set
`counts_as_observation=false`. The runner correctly stopped at its strict
verified-success assertion before the semantic task. The exact reason the
foreground postcondition was not verified is still unknown, and that launch
was not replayed. The semantic read-only workflow avoids that unrelated setup
launch.

The first read-only attempt found a harness contract typo: Kotlin
`AppInventory.SOURCE` is `android.package_manager`, while the runner expected
`android_package_manager`. Updating only the expected literal retained the
observation freshness/identity/evidence and inventory-shape requirements and
made the existing harness pass. No production code, lifecycle state, verifier,
freshness check, architecture, JDK, or Gradle configuration was changed.

Validation: fixture replay **54/54** with combined corpus SHA-256
`2f963becc94030cf3ad1ea938b041e03726d72bfa79ffc41fb8bc2df21c6560d`; focused
Python group **247 passed** on rerun; Android JVM suite **540/540** with
`--rerun-tasks`; `AppInventoryInstrumentedTest` **1/1**; E2E cross-process
instrumentation **1/1**. Gradle 8.9/JDK 17.0.20.8 succeeds with process-local
`TEMP=TMP=C:\Windows\Temp`, which also resolves the prior NIO loopback-pipe
failure; no toolchain or project setting changed. An initial focused run's
single `test_device_bridge` timeout passed isolated, at module scope, and on the
exact focused rerun; its cause remains unproven and it is not established as a
Phase 7 regression.

No full Python suite or live provider smoke was run. The full result
4,259/22/3/1 remains historical, and the current task explicitly prohibited a
live Gemini/provider call. Phase 7 overall remains IN PROGRESS/PARTIAL because
live-provider evidence was not collected and other acceptance evidence remains
outstanding. The old launch-verifier miss is a separate unresolved launch
result, not a blocker for the read-only E2E above; do not report that launch as
verified success. AgentJev production routing remains OFF at 0.60/0.10;
ToolExecutor, TaskRuntime, DeviceActionLifecycle, Evidence, and Verifier remain
the outcome/execution authorities. No commit.
### Provider-smoke continuation — 2026-10-18 — Phase 7 PARTIAL

The repository's recorded Phase 7 closeout gate requires both controlled
real-provider semantic evidence and the semantic-to-device workflow. The
existing read-only `android.list_apps` workflow is fixture/emulator/cross-
process evidence; it is not live-provider evidence. The separate prior app
launch remains `RECOVERY_ALLOWED` / `NOT_VERIFIED`, was not replayed, and is
not an explicit Phase 7 closeout criterion.

The current user conditionally authorized a bounded semantic-only provider
attempt. Safe inspection found the configured ChatGPT Web primary, model
selection `auto`, and an available session-token variable. Fallback was
disabled; no Android execution was connected. The capture process failed at
final JSON serialization under Windows `cp1252`, so no sanitized report was
persisted. It attempted 1–3 serial semantic requests; the exact count,
per-probe schema validity, latency, transport, and resolved model identity
cannot be recovered. No secret or raw response was saved. No retry was made
because quota/auth status is unknown; this attempt is not provider evidence.

The current retained full Python result remains 4,260 passed / 21 failed /
3 skipped / 1 deselected; C=9 order/environment candidates, D=12 unrelated or
stale-contract mismatches, no confirmed Phase 7 regression. Three D failures
were rerun alone and arise from unchanged history compaction, provider-label,
and account-limit fallback behavior; exact IDs/evidence are in
`.Codex/current-task.md`. Fixture replay freshly passed 54/54 at the frozen
hash. Focused Python 247/247, Android JVM 540/540, and two instrumentation
1/1 results are prior same-day evidence, not rerun. Keep all existing
authorities unchanged, AgentJev production routing OFF at 0.60/0.10, Phase 7
PARTIAL, and no commit.

### Final acceptance checkpoint — 2026-10-18 — Phase 7 PARTIAL

This checkpoint supersedes the immediately preceding statement that the full
Python suite was not rerun. A single full run under a local DNS/socket egress
guard completed with **4,260 passed, 21 failed, 3 skipped, 1 deselected**; no
live provider endpoint was contacted. Detailed output and per-test
classification are retained in
`artifacts/phase7_acceptance_full_pytest_20261018.log` and
`.Codex/current-task.md`. The focused Phase 7/runtime/device group passed
247/247; deterministic fixture replay passed 54/54. The existing semantic
read-only API 35 emulator artifact proves a fixture-driven cross-process path
only; it is not a live Main Brain provider or physical-device result. Android
JVM 540/540 and PackageManager/E2E instrumentation 1/1 each are prior same-day
results and were not rerun here. Process-local `TEMP=TMP=C:\Windows\Temp`
allows the recorded Gradle 8.9 / JDK 17.0.20.8 tests to configure and run.

No production code changed in this review. The prior app-launch invocation
remains `EXECUTION_SUCCEEDED` with a post-action observation ID but
`RECOVERY_ALLOWED` / `NOT_VERIFIED`; its zero observation-budget count does not
mean there was no observation. The launch was not replayed and its foreground
verification miss remains unexplained. Keep ToolExecutor, TaskRuntime,
DeviceActionLifecycle, Evidence, and Verifier as the sole authorities; keep
AgentJev production routing OFF at 0.60/0.10. Phase 7 remains IN PROGRESS /
PARTIAL pending permitted live-provider evidence. No commit.

### Latest provider-smoke continuation — 2026-10-18 — Phase 7 PARTIAL

The conditional, user-authorized smoke used the configured ChatGPT Web
primary (`auto`) with fallback disabled, but its final JSON capture failed
under Windows `cp1252` on Vietnamese text. The semantic `generate()` attempt
count is unrecoverable (1–3); exact HTTP request count, per-probe schema
results, latency, and resolved model identity are unavailable. No raw output
or secret was retained, and no retry was made because quota/auth status cannot
be checked from the lost report. This is not provider evidence. The existing
fixture/emulator/cross-process read-only path remains valid. The earlier app
launch remains unreplayed and is not an explicit Phase 7 acceptance gate. See
`.Codex/current-task.md` for the failure classifications and current tests.
No production authority changed; AgentJev remains OFF at 0.60/0.10. No commit.

