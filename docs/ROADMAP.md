# Roadmap

> **Current delivery tracker:** AgentJev phase status, next actions, blockers,
> and rollout gates are maintained in [`.Codex/roadmap.md`](../.Codex/roadmap.md).
> This document below records Aura's broader historical product roadmap; its
> older phase list is not the current AgentJev rollout status.

Where Aura has been and where she is going. Sections are numbered as they
were specified in the original brief; the numbering is kept even where the
work landed out of order, because the tests and commit messages reference
it.

The latest Phase 7 acceptance evidence is recorded at the end of this
document. Older statements below that say semantic-to-device E2E or a current
full Python run was unavailable are historical and superseded by that update.

## Done

### Foundation

Message architecture, dependency injection, protocol boundaries, the
composition root, path independence, and the test harness. Everything
later sections build on.

Key outcome: `memory.models.Message` (ORM) and `brain.message.Message`
(pipeline) are separated by `brain/adapters.py`, so memory can change its
schema without touching the brain.

### Section 1 — Expression system

`avatar/expression.py`. Mood-driven expression selection and
expression-to-sprite mapping, wired into the avatar state machine.

### Section 2 — Mood system

`brain/mood.py`. Conversation mood tracked from events, feeding both
expression choice and reply style. The third and least permanent of the
three personality layers.

### Section 3 — Streaming responses

`brain/streaming.py`, plus `chat_stream()` and `sentences()` on
`ConversationManager`. Fragments for a UI, whole sentences for a voice.

Two consequences were made visible in the events rather than hidden: the
style filter runs over a whole reply so fragments stream unstyled and
`StreamFinishedEvent.text` carries the styled version; and a provider
failure mid-stream raises without saving the partial reply, because a half
turn in history is indistinguishable from a real one on the next prompt.

### Section 4 — Avatar backend abstractions

`avatar/backends.py`, `avatar/animation.py`. A backend protocol so Live2D
and VRM can arrive later without touching the controller. Tkinter is the
implemented backend; the others are stubs.

### Section 5 — Edge TTS improvements

`voice/tts/providers/edge.py` and its supporting modules: `pacing.py`
(natural rhythm at commas and periods), `audio.py` (format
normalization), `streaming.py` (chunk-by-chunk synthesis), `values.py`
(one SSML-shaped scale shared by every provider).

Cancellation with process cleanup, separate synthesis and playback
timeouts.

### Section 6 — Memory improvements

`memory/profile.py` (durable facts), `memory/retrieval.py` (keyword recall
over older transcript), `memory/companion.py` (session context: projects,
goals, preferences, coding style, highlights), `memory/knowledge.py`
(composition).

Durable sources are queried before session ones: who the user is outranks
what this session happens to contain.

### Section 7 — Tool framework decoupling

Tools became structural — `name`, `description`, `risk`, `execute`, no
base class. `tools/timeout.py` bounds the wait rather than the tool: a
hung call is abandoned, not killed, because killing a thread mid-write
leaves locks held and files half written.

Two-lock permission model, risk levels, auto-approval by level, injected
confirmation handler.

### Section 8 — Plugin system

`plugins/base.py`, `manager.py`, `discovery.py`, `factory.py`, and
`builtins/session_stats.py` as the worked example.

A plugin receives the bus and the tool *registry*, never the executor: it
may add a capability, and it may not decide whether that capability is
permitted. Its tool still has to be named in `tools.allowed`.

### Section 9 — Character consistency

`brain/consistency.py`. Prompt construction only — nothing inspects a
reply, matches a pattern, or rewrites a word.

`CharacterAnchor` reads one number (messages in the prompt) and returns a
guard placed after the transcript, where recency makes it stick. Three
tiers: silent below 6 messages, identity + drift from 6, contradiction
clause from 20. The section grows once, not twice.

### Section 10 — Animation events

`avatar/animation.py`. `AnimationDirector` subscribes to conversation
facts and derives the finer-grained cues a face wants:
`ThinkingStarted/Finished`, `TypingStarted/Finished`,
`SpeechStarted/Finished`, `BlinkEvent`.

The derived events are siblings of the domain events under `Event`, not
subclasses, because the bus delivers to base classes and a director
publishing a subclass of what it listens for would recurse. Every pair is
edge triggered, so a renderer never sees a finish without its start.

The avatar derives its own display state from conversation facts, so
there is exactly one owner of that state.

### Section 12 — Documentation

`README.md`, `docs/ARCHITECTURE.md`, `docs/IMPLEMENTATION_STATUS.md`,
`docs/DEVELOPER_GUIDE.md`, this file. The stale `SPRINT_4_SUMMARY.md` was
removed — its accurate content is folded into ARCHITECTURE.md, and its
"tests not yet run" section had been superseded.

### Section 11 — Testing

Done. `.venv/Scripts/python.exe -m pytest -q` reports **3840+ passed** as
of the Master Upgrade sweep across 40+ test modules. The opt-in Gemini
integration test is excluded by default in `pytest.ini` with `-m "not
integration"` so the hermetic test suite needs no API keys.

The Android Companion suite (`cd android && ./gradlew :app:testDebugUnitTest`)
reports **451 passed, 0 failures** across 22 test classes.

### Section 13 — Android Companion Native Task Tools & 24/7 Proactive Intelligence

- **Native Android Task Tools**: DeviceTaskDispatcher executes SMS, Calendar,
  and Contacts directives with postcondition verification and live permission
  auditing in the Hub UI (`android/app/.../accessibility/DeviceTaskDispatcher.kt`).
- **24/7 Proactive Outbox**: `AuraDaemon` in `daemon/supervisor.py` feeds
  evaluated proactive recommendations directly to `NotificationOutbox` for
  delivery to connected clients.
- **Hybrid Semantic Memory**: `HybridConversationRetriever` in `memory/retrieval.py`
  blends lexical token matching and dense vector similarity via Reciprocal Rank
  Fusion (RRF) with graceful degradation to lexical search.

## Not started

### Cleanup

Deliberately last, because removing code before the tests run means
removing it without knowing what depended on it.

Known items:

- ~~A top-level `tts/` package alongside the live `voice/tts/`.~~ Removed
  in Phase 7 after confirming zero importers.
- Unused imports across modules touched by Sections 1–10.
- `main.py` is the original text harness and overlaps `launcher.py`.
  Decide whether it is still worth keeping as the minimal path.

### Future work

Not specified in the current brief, listed so the shape of the system can
accommodate them:

- Live2D and VRM backends behind the existing `avatar/backends.py`
  protocol
- Persistent companion memory (currently session-only, resets on restart)
- Multi-user support, which the current single-SQLite-session design does
  not accommodate

Two entries that were here have since been built: a mobile front end over
`AuraRuntime` (`server/` plus the Kotlin app in `android/`), and retry and
graceful degradation on provider failure (`brain/providers/fallback.py`,
driven by `llm.fallback_providers`).

## Known limitations

Honest list, re-checked against the code:

1. One conversation thread per session. No parallel conversations within
   a session.
2. SQLite memory. Concurrent `ChatEngine` instances share the database
   file with separate sessions.
3. Companion memory is in-memory and resets on restart. `memory/companion.py`
   holds Protocols plus an in-memory implementation and no schema — the
   durable half is `memory/profile.py` (SQLite `UserFact`).
4. Recall is lexical by default; semantic and hybrid recall are opt-in.
   `KeywordRetriever` provides lexical search. When configured with an
   embedding provider (such as `GeminiEmbeddingProvider`), `HybridConversationRetriever`
   and `HybridRetriever` fuse lexical and semantic rankings via RRF.
5. Multi-user is not supported. Server sessions isolate conversation
   *state*, not identity; the profile store is one person's.
6. Primary development and testing on Windows.
7. Desktop actions require the desktop. The server process can only run
   tools inside its own container — a cloud deployment cannot touch the
   user's PC, and is built to say so rather than claim success.

## Phase 6 — Capability & Device Intelligence

The current product phase starts with capability inventory, then expands
device interaction on top of the frozen TaskIntent → capability resolution →
typed plan → policy preflight → ToolExecutor architecture.

### 6.0 Capability Inventory & Discovery Foundation — implemented

- `android.list_apps` reads package/application metadata through Android
  `PackageManager` APIs and returns structured, deterministically ordered
  entries.
- Package name is the machine identity; visible application label is
  presentation metadata. Launchability, enabled state, system-app status, and
  version name remain separate optional fields.
- Android 11+ package visibility may produce a partial inventory. Results
  explicitly identify the visibility scope and completeness so Aura does not
  claim to have found every installed application when the platform did not
  expose them.
- The read-only capability uses existing ToolExecutor and result/evidence
  machinery. It does not fabricate a mutating Android lifecycle action.
- Focused Python policy/routing tests and API 35 PackageManager plus
  service-bound poller/dispatcher instrumentation passed. Cross-process
  Python-server/emulator execution remains unverified.

### 6.1 App Interaction — implemented

- `android.app_resolve` and `android.app_info` are read-only registered
  capabilities backed by a fresh PackageManager inventory. Package name is
  stable identity; labels are presentation/reference metadata. Matching uses
  exact package identity first, then a unique exact normalized label; duplicate
  labels are returned as ambiguous and no fuzzy alias guessing is used.
- Natural-language APP/OPEN preserves a human reference from the request,
  resolves it through the shared ToolExecutor, and places only the observed
  package identity into the typed launch plan. The Android dispatcher rechecks
  visibility, enabled state, and launchability before starting the package's
  Android launch intent.
- App launch uses existing ToolExecutor policy and Android DeviceActionLifecycle
  admission. Aura's accessibility service verifies the target package in the
  foreground before returning verified postcondition evidence. Read operations
  produce observations without a synthetic mutation lifecycle.
- API 30+ package visibility remains partial. A miss is reported as
  `NOT_FOUND_WITHIN_VISIBLE_INVENTORY`, not proof of uninstall. Python and
  API 35 emulator suites passed; the Python-server-to-emulator cross-process
  chain remains unverified.

### 6.2 Device Capability Intelligence — implemented

- The existing capability registry carries typed dependencies and execution
  modes. Deterministic readiness distinguishes `AVAILABLE`,
  `MISSING_PERMISSION`, `MISSING_ROLE`, `MISSING_SPECIAL_ACCESS`,
  `USER_MEDIATED`, `UNSUPPORTED_PLATFORM`, `HARDWARE_UNAVAILABLE`,
  `TEMPORARILY_UNAVAILABLE`, `BLOCKED_BY_POLICY`, `NOT_IMPLEMENTED`, and
  `UNKNOWN`. Missing or unknown device facts are not silently treated as
  false.
- Typed capability resolution and policy preflight preserve readiness,
  dependency requirements, and `READ_ONLY` / `DIRECT` / `USER_MEDIATED` mode.
  Blocked readiness fails before execution. ToolExecutor remains the execution
  authority; Android DeviceActionLifecycle remains the lifecycle authority for
  mutating Android work.
- Android reports observed API/device metadata, permission grants, selected
  hardware features and services, connectivity and validated-network state,
  Wi-Fi/Bluetooth state when accessible, foreground/accessibility service
  state, and background restriction when available. Unobserved roles and
  NotificationListener access remain unknown.
- Read-only observations include existing battery/device health plus network,
  Wi-Fi, Bluetooth, and audio state. Wi-Fi/Bluetooth enable requests use
  Android system UI and report `USER_ACTION_REQUIRED` until a later observation
  confirms the state. Contact resolution uses exact normalized observed names
  and reports ambiguity instead of guessing.
- Outbound Aura notifications are separate from inbound notification reading.
  Posting checks notification permission/settings and verifies active-list
  presence where supported. Inbound notification observation remains
  `NOT_IMPLEMENTED` until Aura has a NotificationListenerService.
- `android.resource.select` opens the Storage Access Framework picker and
  retains only one explicitly selected URI grant descriptor. The flow requests
  read access, does not expose filesystem paths or read file contents, and
  preserves the prior selection if the picker is cancelled.
- Focused validation: Python **359 passed**; Android JVM **540 passed**;
  `compileDebugAndroidTestKotlin` and installation succeeded. Package/device
  context, SAF cancellation, and post-reboot app-launch instrumentation each
  passed **1/1** on the API 35 x86_64 AVD. A whole-class run had a separate
  local-chat test blocked by missing `phase3.baseUrl`; its app-launch case
  observed Google DocumentsUI instead of Aura, then passed in isolation after a
  clean emulator reboot (cause not isolated). Physical-device behavior
  and Python-server-to-emulator execution remain unverified.

### 6.3 Capability-aware Planning — implemented

- The existing semantic planning path now emits integrity-bound
  `TypedTaskPlan` schema v2 with validated dependency DAGs, bounded conditional
  branches, typed preconditions/postconditions, and stable topological order.
  Existing schema v1 plans remain readable; no second planner or plan store was
  added.
- Inter-step values use declared dependency outputs with explicit provenance.
  References are checked against the source step and target argument schema
  before dispatch, then ToolExecutor validates the substituted arguments again.
- False conditions skip a branch; unknown conditions and failed/unknown
  prerequisites fail closed. Postconditions require observed result data and
  do not assert verifier success by themselves.
- `USER_MEDIATED` capability results durably pause the task. Explicit resume
  acknowledges return from the system handoff, and dependent work proceeds
  only through the plan's subsequent observation/condition steps. A waiting
  task is not replayed after restart.
- Natural-language plans and caller-authored structured steps continue
  through the existing TaskRuntime and ToolExecutor. DeviceActionLifecycle,
  Evidence, and Verifier retain their existing authorities.
- Validation: focused Python regression batches **225 passed** and **132
  passed** (overlapping suites); Android JVM **540 passed**; test APK compiled
  and installed; the API 35 x86_64 emulator system-panel handoff and later
  Wi-Fi observation test passed **1/1**. The instrumented class and
  Python-server-to-emulator cross-process path were not run in full.

### Phase 6.4 — Reliability across capabilities — COMPLETE (API 35 emulator scope)

Phase 6.4 strengthens observation freshness/conflict handling, correlated
late-report reconciliation, and durable TaskRuntime deadlines/cancellation
using the existing authorities. An in-flight action cancelled after dispatch
remains unresolved until reconciliation; dependents do not execute, and late
verified evidence cannot turn the overall cancelled task into completion.

The prior app-launch timeout was an instrumentation readiness race: the
harness treated the enabled-service list as proof that asynchronous Android
binding and onServiceConnected() had completed. It now waits for Aura's
dynamically discovered component and the actual service instance. The real
accessibility event/root path observed Launcher → Aura MainActivity, emitted
a fresh post_action observation for com.aura.companion, and passed the
DeviceActionLifecycle postcondition verifier. Focused launch instrumentation
passed 3/3 consecutive runs; no ActivityManager fallback or production
observation change was made.

One genuine cross-process run passed on the API 35 x86_64 AVD
aura-gate-a-api35 (emulator-5554). The fixed structured
android.launch_app(package=com.aura.companion) request traversed the existing
authenticated POST /api/device/invoke, shared ToolExecutor/AndroidProvider,
GatewayDeviceBridge/DeviceGateway, authenticated poll/results routes, real
system-bound service/poller/dispatcher, PackageManager, fresh Android
observation, DeviceActionLifecycle verification, and structured result
return. Gateway counts were 1 submitted / 1 completed / 0 pending; the real Aura
DurableInvocationLedger recorded COMPLETED in a per-run temporary SQLite file
removed after the test. Lifecycle was SUCCEEDED / VERIFIED; logical_action_id, tool_call_id, invocation_id,
candidate identity, and observation_id are preserved in
artifacts/phase6_4_android_cross_process_e2e.json. No AgentJev, LLM, Ollama,
or external inference ran. This was a structured device invocation, not a
conversational TaskRuntime/ResponseVerifier turn.

Validation: focused Python reliability/regression tests 249 passed;
Android JVM tests 540 passed with --rerun-tasks; Android test Kotlin
compilation and APK installation succeeded; foreground launch instrumentation
3/3 passed; cross-process instrumentation 1/1 passed. Python harness syntax
and git diff --check passed (line-ending notices only). Airplane mode remained
on during the run, Wi-Fi was restored to its original enabled state, and
accessibility settings were restored to disabled/null. The full Python
repository suite and physical-device/OEM behavior were not tested.

Phase 6.4 is COMPLETE for the tested emulator scope. Keep AgentJev routing
OFF and its thresholds at 0.60/0.10. ToolExecutor remains
execution/policy authority, Android DeviceActionLifecycle remains the sole
mutation lifecycle authority, and Evidence/Verifier remain outcome
authorities. No production source, holdout, checkpoint/threshold, or routing
behavior changed. No commit was made.

AgentJev remains optional research infrastructure, not part of the normal
production critical path. The later milestones extend beyond the 6.0 inventory
foundation and must continue to use the existing execution and outcome
authorities.

## Phase 7 — Main Brain & Semantic Intelligence — IN PROGRESS

One strict provider-neutral semantic envelope now serves single-step and
compound natural-language planning. It carries typed intents, explicit
references/provenance/resolution states, and first-class clarification;
grounding, constraints, capability/readiness resolution, preflight,
ToolExecutor, TaskRuntime, Android lifecycle, Evidence, and Verifier retain
their existing authorities. Follow-up context is limited to recent user
messages. Named SMS recipients require exact contact resolution and a unique
observed phone number; compose-only and observe-only constraints are
machine-checkable. AgentJev behavior and production routing did not change.

The original frozen corpus remains `data/semantic/aura_phase7_v1.json`
(`aura-phase7-semantic-v1`, SHA-256
`9dceb45babc47a5844eaef4c09a026dff8863184811bd2c19c505645a495a49a`). The
additive frozen v2 corpus has 41 cases and is bound to v1 by its parent hash;
the combined 54-case corpus SHA-256 is
`2f963becc94030cf3ad1ea938b041e03726d72bfa79ffc41fb8bc2df21c6560d`.
Fixture replay passed 54/54. Intent, constraint, reference, clarification,
argument, plan, condition, follow-up, and Vietnamese/English fixture metrics
were 1.0; negative-constraint, false-mutation, clarification-failure, and
unsafe-argument-acceptance proxies were 0.0. This is harness evidence, not
provider-quality evidence. The provider-only evaluator reports wrong
capability rate as not measured because capability selection remains
deterministic in the resolver/runtime.

The Phase 7 semantic/action/runtime slice passed 276 before stream integration;
the post-change combined streaming/tool/machine-turn/Phase 4.5/typed-action
run passed 248. The
broader 362-test runtime, readiness, Android-provider, routing, and verifier
suite predates the latest streaming change. The Phase 5B4 missing-tool
regression is explained and narrowed: only a fresh structured execution may
pass an absent capability to the existing synthesis gate; persisted
restart/confirmation validation stays fail-closed. The complete Python run
is recorded below. The older
4,213-pass/59-failure full run and cached failure-only counts are historical,
not current acceptance evidence. `adb devices -l` is empty; Android emulator
and Ollama executables are unavailable, so provider smoke and semantic-to-real-
device E2E were not run. Phase 6.4's structured emulator workflow does not
substitute for semantic E2E. Streaming chat uses the same typed action path
before narration, offers no model tools, and withholds/refuses raw model tool
requests. The full Python run after that integration had 4,259 passed, 22 failed, 3 skipped, and 1 deselected.
Six Phase 5B3 synthesis cases and one Phase 5B6 compatibility case pass in
isolation but fail in full order; nine Phase 5B5 tests expect the disabled raw
model-generated executable-step planner. Two tests unexpectedly reached
Gemini and received HTTP 429 despite removing provider keys from the child
process; another failure is a real-screen screenshot comparison with 69%
sampled pixel agreement. Remaining failures are stale character-guard,
provider-chain diagnostic, and account-limit failover expectations. The Gemini
responses were not a controlled provider smoke. Phase 7 remains IN PROGRESS;
no commit was made.

### Continuation evidence — 2026-10-18

The emulator is now available, correcting the older environment snapshot
above. Fresh tests passed: 248 streaming/tool/runtime; 99 semantic/typed-task/
readiness/Android-inventory; 2 provider-isolated route tests; semantic fixture
replay 54/54 (`aura-phase7-semantic-v2`, SHA-256
`2f963becc94030cf3ad1ea938b041e03726d72bfa79ffc41fb8bc2df21c6560d`). The
full suite was not rerun; its historical 22 failures are triaged by ID in
`.Codex/current-task.md` (A=2 quota, B=0, C=8 order/screen variance candidates,
D=9 legacy raw-planner expectations, E=0 established Phase 7 regressions,
F=3 insufficient-evidence/unrelated failures). The original full output is not
available, so the historical classifications retain that limitation.

The reused Phase 6.4 harness attempted a fixture-backed natural-language
`/api/agent/tasks` workflow through TaskRuntime and the existing Android
poller, but stopped at its controlled `android.launch_app` setup request:
DeviceActionLifecycle returned `RECOVERY_ALLOWED` / `NOT_VERIFIED`, with no
post-action observation. The semantic task was never submitted; this attempt
is not semantic-to-device E2E. No replay was made. The harness restored Wi-Fi
and accessibility settings. Android compilation also remains blocked before
project configuration by a JDK 17.0.20 Gradle loopback-pipe error; JVM and
instrumentation results are not established in this continuation. No live
provider smoke was run, and Phase 7 remains IN PROGRESS.

### Continuation evidence — 2026-10-18 — semantic-to-emulator follow-up

The earlier statement above is superseded for the read-only semantic path. The
existing Phase 6.4 harness now passes a deterministic fixture request through
`/api/agent/tasks`, the canonical typed plan, TaskRuntime/ToolExecutor, the real
DeviceGateway, and the API 35 emulator's Android poller/dispatcher. The request
resolved to `android.list_apps`; a fresh PackageManager observation and
verified observation evidence returned through the existing path. Exactly one
gateway invocation completed, 110 visible packages were counted without
recording package details, and no Android mutation was dispatched. Artifact:
`artifacts/phase7_semantic_android_e2e.json`. This is fixture-tested,
emulator-tested, and cross-process-tested, not live-provider or physical-device
evidence.

The setup launch that previously failed `NOT_VERIFIED` was not replayed. Its
observation budget count of zero did not mean that its post-action observation
was absent: the lifecycle invocation had a recorded observation ID and
`counts_as_observation=false`. The exact foreground-verifier miss remains
unknown. The new read-only run avoided the unrelated setup mutation. Its first
attempt exposed only an assertion mismatch: the established Android inventory
source is `android.package_manager`, not `android_package_manager`. Correcting
that expected value, retaining the rest of the assertions, produced the pass.

Fresh validation: semantic fixture replay **54/54**; focused Python action,
runtime, semantic, inventory, observation, lifecycle, verifier, bridge, provider,
and route tests **247 passed** on rerun. A first mixed run had one transient
`test_device_bridge` HTTP 504; the same test passed isolated, the module passed
8/8, and the exact group passed on rerun, so its cause is not established.
Android JVM tests **540/540** passed with Gradle 8.9/JDK 17.0.20 and
process-local `TEMP=TMP=C:\Windows\Temp`; PackageManager instrumentation and
the E2E instrumentation each passed **1/1**. The complete Python suite and live
provider smoke were not run. Keep Phase 7 IN PROGRESS overall; the live-provider
and old launch-verifier questions remain open. AgentJev stays outside
production routing at 0.60/0.10. No commit.
### Provider-smoke continuation — 2026-10-18 — PARTIAL

The Phase 7 closeout record explicitly requires a controlled real-provider
smoke in addition to the now-evidenced read-only semantic-to-Android workflow.
The user authorized a bounded semantic-only attempt using the configured
ChatGPT Web primary (`auto`; fallback disabled). It prepared three generic
probes for read-only app inventory, a prohibited Bluetooth enable with
explanation-only intent, and an ambiguous app reference. The final JSON
serialization failed under Windows `cp1252` because the prompts contain
Vietnamese text. No report was persisted; call count is unknown (1–3), and
schema outcomes, latency, transport, and resolved backend model are unknown.
No secrets/raw output were saved, and no retry was made because quota/auth
outcome cannot be inferred. This is not provider-to-semantic evidence.

The earlier app-launch `NOT_VERIFIED` result is not an explicit Phase 7
acceptance gate and remains unreplayed. The current full-suite result is
4,260 passed / 21 failed / 3 skipped / 1 deselected; classifications are
C=9 order/environment candidates and D=12 unrelated/stale-contract mismatches,
with no confirmed Phase 7 regression. Three D failures reproduced alone; see
`.Codex/current-task.md` for exact IDs and evidence. Semantic fixture replay
was freshly 54/54 at the frozen hash. Phase 7 remains **PARTIAL** until
provider evidence is safely captured; no source change or commit.

## Phase 7 final acceptance update — 2026-10-18

This update supersedes earlier statements in this roadmap that the full Python
suite had not been rerun. One guarded full run completed with **4,260 passed,
21 failed, 3 skipped, 1 deselected**; no live provider endpoint was contacted.
The detailed log is `artifacts/phase7_acceptance_full_pytest_20261018.log` and
the individual failure classifications are in `.Codex/current-task.md`. The
focused Phase 7/runtime/device group passed **247/247** and semantic fixture
replay passed **54/54**. The existing read-only semantic-to-Android proof is
fixture-tested, emulator-tested, and cross-process-tested, not live-provider
or physical-device evidence. Android JVM **540/540** and PackageManager and
cross-process instrumentation **1/1 each** are prior same-day results, not
rerun in this review. Gradle 8.9/JDK 17.0.20.8 required process-local
`TEMP=TMP=C:\Windows\Temp`. No source change or commit. Phase 7 remains
**PARTIAL** pending provider evidence; the separate unverified launch was not
replayed and its verifier miss remains unresolved.

### Latest provider-smoke continuation — 2026-10-18 — PARTIAL

The conditional, user-authorized ChatGPT Web semantic smoke is inconclusive:
configured model was `auto`, fallback was disabled, and final JSON capture
failed under Windows `cp1252` on Vietnamese text. The semantic `generate()`
attempt count cannot be recovered (1–3); actual HTTP request count, per-probe
schema results, latency, and resolved model identity are unknown. No raw
response or secret was retained, and no retry was made while quota/auth status
is unknown. This is not provider evidence. The fixture/emulator/cross-process
read-only path remains evidenced; the prior app-launch verifier miss is
separate and not an explicit Phase 7 gate. Full-suite status remains
4,260/21/3/1; fixture replay was freshly 54/54. Details and failure
classifications are in `.Codex/current-task.md`. No source change or commit.
