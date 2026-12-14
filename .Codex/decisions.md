# Architectural decisions

## 2026-12-14 23:09 — Operator UI boundaries

Use two primary views and native dialogs for access, autonomy and conversation. Retain the stream draft while switching views but unmount the hidden preview and its shortcut listeners. Keep face tracking in the shared provider. Read the stage status from the existing live-status response. Restrict preview scenery to the operator view so it cannot change OBS output. Removing diagnostic or memory screens from navigation does not change the underlying services.

## 2026-12-14 22:51 — osu! takeover and clock selection

Prefer the tosu audio timestamp only during gameplay. For automatic takeover without a clock, require a freshly observed transition from idle to a playable window title and reuse the 1,450 ms lead-in estimate. The window title alone cannot locate a player mid-song. A positive Audio Offset delays input on both clocks. Plan slider arc lengths once per live segment, then dispatch cursor and key events through the same actuator interface for real playback and deterministic tests. Report unavailable game scores separately in Studio.


## 2026-12-14 22:19 — VTuber stage synchronization

Use the authenticated mind SSE connection for transient avatar cues, speech interruption and the existing kill-switch watch. Only live speech events animate dialogue so a reconnect cannot replay the last snapshot's text. Manual cues take priority over automatic reactions. The stage shell owns one stream and the background while swapping renderers. Store display preferences locally and pass a typed optional stage request to Go Live, preserving defaults for existing clients.


## 2026-12-06 16:45 — YUNA v2.2 Rust-First Free-Will Architecture & Shared GLM-4 Gateway

- **Clean `Melvin56` vs corrupted `DevQuasar` GGUF**: Switched `GLM-4-9B-0414-abliterated` downloads strictly to `Melvin56/GLM-4-9B-0414-abliterated-GGUF` (`Q4_K_M` / `Q4_K_S`) after verifying DevQuasar's export degenerated on 2k-token VTuber prompts; enforce GBNF JSON-Schema envelopes (`glm4_envelope.rs` / `REPLY_SCHEMA`) because `llama-server` reports `Chat format: Generic`.
- **Hybrid Bridge `/api/memory/graph` Coexistence**: Keep native Rust bi-temporal graph always accessible at `/api/memory/temporal-graph`, and mount `/api/memory/graph` natively only when `ChatBridge::handles_memory_graph()` is false so Axum never panics on overlapping bridge routes.
- **Same-Tick Arbiter Cooldown Boundary**: In `InnerMindEngine::resolve_intent`, a `MindIntent::Speak` derived from a `claimed_impulse` already popped by `AttentionArbiter::evaluate_next` in the same tick bypasses re-checking `global_cooldown` against the dispatch timestamp `evaluate_next` just recorded milliseconds earlier.
- **Standalone `desktop-stage/src-tauri` Cargo Package**: Declared an empty `[workspace]` table inside `desktop-stage/src-tauri/Cargo.toml` so Tauri v2 desktop dependencies stay decoupled from root `D:\YUNA\Cargo.toml` (`--locked --offline` workspace verification unaffected), and use a space-free `CARGO_TARGET_DIR` for GNU `windres` resource compilation on Windows.

## 2026-12-05 — Android release identity and voice recovery

- Keep `com.aura.companion` for existing installs and build the registered `com.hoanthien.yuna.companion` on request using `-Paura.registeredPackage=true`. Both use the same namespace and release key. Gradle generates literal target package names in the shortcut XML from each variant's application ID.
- Build all native Android targets with 16 KiB ELF alignment on API 36. Keep native library extraction for GGML backend discovery and verify ELF headers in CI.
- Scope voice transcripts to the captured conversation and branch, and append responses only when their user message is present. Retry the Android recognizer after a service disconnect before speech. An on-device request stays on-device.

## 2026-12-05 — Chat turn destination and recovery

- Capture the conversation, server or direct provider, session and fallback choice once. Bind terminal replies to that conversation. Retry WebSocket as REST only when the chat frame has yet to be sent.
- Web fallback is an explicit setting for text. Each attachment keeps its destination key in the additive SQLite schema. Implicit recall requires that the original message is present in the active branch and the destination matches. Older attachments remain readable for deliberate retry.
- Keep latency percentiles in process memory per mode and stage. Voice uses speech-recognition and playback callbacks. Rollout decisions use measured parity and device results.

## 2026-12-05 — Android Web image attachments

- `AuraRepository` receives the current image and MIME from the existing turn context. The direct Web adapters build a browser `File` on their own HTTPS origin and submit only after the composer confirms the attachment and the send button is ready.
- ChatGPT Web can recover the completed public assistant text of an image turn from the same-origin response opened by its composer. The observer reads a bounded copy of the response and binds completion to the active turn. A confirmed submission can also reopen its conversation URL in read-only mode to recover the reply.
- Upload and composer polling use the active turn's timer. Stopping the turn clears the timer. A failed turn can reuse its persisted attachment and message ID.
- A local conversation switch opens a fresh Web composer. Web follow-ups use the provider thread context. Uploads from the local attachment store require an explicit attachment or retry.
- OpenAI API fallback to ChatGPT Web remains limited to text turns. An image turn follows its selected destination.

## 2026-12-03 — Yuna Android Multi-Conversation SQLite Store, Mode Capability Matrix & Unified Context Contract (Plan v2 R1)

- **Conversation vs Provider Session Separation**: Separate stable local `conversationId` from per-mode provider bindings `(conversationId, modeId) -> providerSessionId` inside `SqliteConversationStore` (`provider_bindings`), fixing the cross-mode overwrite where `Direct Web`/`Gemini Web` overwrote Server Core's `sessionId`.
- **Single Source of Truth for Context & Capabilities**: Centralize mode capabilities in `ModeCapabilities.forMode(modeId, automationEnabled)` and prompt assembly in `SharedContextBuilder` (strict priority order: persona & truthfulness -> current message -> DATA-tagged confirmed memories -> DATA-tagged working summary -> recent non-failed history, UTF-16 surrogate-safe truncation), shared across `DirectOpenAiClient`, `DirectWebPromptBuilder`, and Server Core `persona_*` metadata.
- **Zero Silent Multimodal Loss**: Non-vision modes reject image attachments before network/DOM dispatch while preserving draft text and attachment in `ChatUiState`, and `OpenAI 429 -> ChatGPT Web` fallback never runs when an image payload is present.
- **Idempotent Legacy Migration**: `SqliteConversationStore` migrates legacy `TranscriptStore` once inside a transaction with read-back verification (`meta.legacy_migrated_v1`) while keeping `EncryptedSharedPreferences` intact as a read-only backup.

## 2026-12-01 — Native Rust Agent Approval Fencing, Memory Consolidation, Duplex Echo Gating & Opt-In Yuna Identity

- **Agent (`yuna-agent`)**: Enforce all 5 closed-by-default `ToolPolicy` gates in Rust, bind every durable approval in SQLite to `(task_id, step_id, SHA-256 canonical fingerprint)` with atomic one-use consumption (`consumed = 0 -> 1`), require verified `Postcondition` evidence for mutating tools, fail closed to `UNKNOWN` on ambiguous non-idempotent timeouts, and keep startup recovery strictly non-approving for sensitive/dangerous steps.
- **Memory & Autonomy**: Keep episodic consolidation/decay atomic inside one SQLite transaction preserving core memories (`importance >= 0.70`) and FTS5 trigger consistency; persist active autonomy goals and post-tick reflections in dedicated SQLite tables so multi-day goal continuity survives restarts.
- **Voice & World**: Suppress speaker-to-mic bleed in `DuplexController` via an adaptive reference-envelope margin (`max(base_threshold, playback_envelope * echo_margin_ratio)`) before triggering 2-frame (40 ms) barge-in; coordinate VMC expressions and iFacialMocap lip-sync in `WarudoSceneController` on IPv4 loopback.
- **Identity Normalization**: Gate `Aura -> Yuna` prompt normalization behind explicit `YUNA_BRAIN_IDENTITY=Yuna` so existing Aura Python-oracle parity suites remain 100% deterministic until final legacy retirement.

## 2026-12-01 — Unified provider-independent Brain & Hybrid Rust-First Runtime

Compose per-turn everyday Brain state (`yuna-brain`: static assets, configured persona, explicit mood, current time, SQLx episodic memory recall, current app, character consistency anchor, response style) ONCE inside `Transport` (`NativeBrain`) into `Turn.system_prompt_override`, so Local, LocalFallback, Gemini, and Groq all receive the exact same character and register without provider-specific drift. Post-process completed replies in exact Python order (`style_reply` then `validator::validate`) and track per-session openers inside `SessionTurns` to guarantee zero cross-session leakage. Expose `YUNA_TRANSPORT_HYBRID=1` to merge `ChatBridge::android_routes()` with the native Rust chat/Brain/Memory router on one listener, enabling immediate real-world Rust-first operation while Agent/Tool execution and remaining Android/FastAPI authorities are migrated incrementally.

## 2026-12-01 — Derive native persona per turn

Resolve the native local persona from the accepted turn and completed session history. Reuse that history on local fallback and hold no mutable cross-session persona. Version the original prompt language and cue tables in prompts/native-persona.json, with Python-oracle CI for state and rendered output. Keep the path opt-in until configured persona, mood and reply validation contracts are covered.

## 2026-12-01 — Native Brain asset composition

Use yuna-brain to compose static system.md and personality.md through the existing native provider prompt setting. Preserve precomposed file semantics and compare directory composition with Python PromptBuilder. Keep one loaded prompt snapshot for a provider and its local fallback. Per-turn persona and context remain separate migration steps. Preserve the supplied prompt text, which currently names Aura, pending the identity cleanup phase.

## 2026-11-30 — Hosted Gemini boundary

- Gemini uses one fixed verified HTTPS host and a sensitive key header distinct from the transport bearer. Only explicit historic text and opt-in validated current images may be sent. Preserve a terminal blocked outcome and never invoke fallback for it.

## 2026-11-30 — Report model stages independently

- Keep first-chunk, completion, prefill and generation metrics separate. Emit only the numeric llama.cpp timing fields after a valid native stream terminator. Evaluate disk-backed prompt cache using the static synthetic prefix only.

## 2026-11-30 — Keep device long polls independently bounded

- Device polls have their own admission, allowing results and agent steps to proceed when polls are waiting. The Rust bridge sends no extra upstream retries and relays only the Android routes in its allowlist.

## 2026-11-30 — Keep the current sync authority

- Rust relays the exact Android sync write operations while FastAPI owns authorization, event hash validation, idempotency and conflict resolution. Limits apply to the relay and it does not automatically replay writes.

## 2026-11-30 — Native transcript acceptance boundary

- Opt-in native SQLite mode serializes transcript snapshots and writes in the same runtime. A current turn is accepted after generation ends, both rows commit before terminal success, and persistence failure uses the existing chat error. The mutable preview uses a dedicated copy.

## 2026-11-30 — Preserve shared Python transaction ownership

- The existing Python transcript and profile repository share a SQLAlchemy session. The SQLx transcript writer is an atomic exchange primitive for the native completion path. The caller owns ordering, acceptance and retry policy.

## 2026-11-30 — Keep notification routing opt-in

- The loopback notification relay is independently enabled, preserves FastAPI authorization, forwards only the three existing endpoints and never automatically retries them.

## 2026-11-30 — Separate simulated state storage

- The optional simulated routine uses the existing application clock and a dedicated SQLite identity. Its transitions do not modify the outbox schema, decision ledger or production memory.

## 2026-11-30 — Durable proactive commit boundary

- Keep policy decisions and older ledger entries in the existing Python policy. In shared SQLx mode persist the new send receipt and the delivery with the scheduler lease before announcing the event. Suppress poll-driven duplicate evaluations and duplicate bus enqueue in this mode.

## 2026-11-30 — Android read compatibility

- Route only named Android GET operations through the optional local front end. Reuse upstream authentication and preserve the encoded query. Bound each response and separate admission from chat and probes.

## 2026-11-30 — Standalone readiness

- Keep health authentication aligned with chat. Probe local model health alongside its configured fallback, with separate bounded admission and timeout. Hosted readiness is construction-only and never bills an inference request.

## 2026-11-30 — Local startup prefill

- Explicit warm-up sends only the selected static system text plus a synthetic user message. It runs once against the local primary provider before serving, with one generated token and a bounded deadline. The measured cost moves to startup.

## 2026-11-30 — Runtime latency priority

- Measure first chunk and complete requests through the same model, input, sampling and client path. Use native model prefix reuse for local inference. Keep editable prompts intact, and distinguish warmed metrics from first use and loaded-host results.

## 2026-11-30 — Warudo expression lifecycle

- The existing expression director owns policy. Sample its current expression through the desktop renderer lifecycle and send only explicitly mapped local VMC channels. Audio mouth packets retain their distinct iFacialMocap route.

## 2026-11-30 — Voice interruption boundary

- The Windows CPAL option detects acoustic onset only during an existing capture request. Reuse the event bus and current TTS/provider cancellation. Echo cancellation and continuously armed duplex still require separate acceptance.

## 2026-11-30 — Hybrid memory runtime boundary

- Opt-in SQLx queries use the SQLite file bound to the active Python session. The reader requires an existing index, uses read-only access, and applies the existing scope, token filtering and embedding provider policy. Migration remains separate from runtime startup.

## 2026-11-30 — Hosted transport data boundary

- Groq is an explicit authenticated mode, with a fixed HTTPS origin, disabled redirects and a dedicated provider key. Send only the new text and optional explicitly selected system prompt. Keep local transcript import exclusive to native loopback inference.

## 2026-11-30 — Mobile notification delivery

- Use one opt-in store for explicit claim and acknowledgement plus the legacy one-shot poll. A stable notification ID is reused after lease expiry. Android acknowledges after posting and suppresses repeat alerts while that ID is active. An already dismissed notification can be displayed again if its acknowledgement was lost.

## 2026-11-30 — Health transport capacity

- Bridge only named routes. Reserve health and readiness capacity so chat cannot exhaust it, and preserve FastAPI's authentication boundary and readiness status.

## 2026-11-30 — Recovery authorization

- Startup recovery must not treat a server launch as fresh approval. Use the durable confirmation already scoped to a specific invocation and preserve safe auto-approval.

## 2026-11-30 — Streaming voice runtime ownership

- Reuse the same TTS provider and one bounded speech queue. The runtime owns subscription teardown. Keep sentence streaming opt-in because audio may start before final reply assembly.

## 2026-11-30 — Native history trimming

- Preserve the system identity and current user turn. Count llama.cpp text tokens with generation template and special tokens, then drop complete oldest exchanges within the same turn deadline.

## 2026-11-30 — Native vision inputs

- Pass validated inline image data only. Reject mismatched media, enforce decoded size and pixel limits, and keep binary media out of retained conversation history.

## 2026-11-30 — Legacy transcript import into native context

- Require a transport token and explicitly configured database path.
  Resolve the authorized session before reading, retain whole bounded
  exchanges, and open the old SQLite store read-only.


## 2026-11-30 — Native local model failover

- Use one shared turn deadline and retry only before nonempty output.
  Pass the same typed user/system/history messages and report the
  actual provider. Keep input/context errors authoritative.


## 2026-11-30 — Durable confirmation fencing

- Keep existing fingerprint and one-use SQLite record. Pass the
  matching approval into the individual executor call so concurrent
  workers keep their own consent decisions and full capability gates.


## 2026-11-30 — Warudo expression scope

- Map existing expression choices to exact model blendshape names.
  Bundle complete owned values and apply, with revision fencing.


## 2026-11-30 — Lip synchronization

- Derive bounded 20 ms RMS levels from the decoded clip. Start the
  renderer timeline from the first WASAPI estimated audible frame,
  and isolate UDP from the real-time callback.


## 2026-11-30 — Warudo mouth protocol

- Target the configured scene's iFacialMocap receiver and match the
  established Python byte contract. Coalesce mouth frames and reject
  obsolete sequence numbers using one active turn identifier.


## 2026-11-30 — Voice streaming ownership

- Attach a turn ID to the existing stream events. Keep one
  speaker queue and reject stale events before aggregation.


## 2026-11-30 — Native Edge MP3 player

- Use the existing AudioPlayer seam and decode finalized Edge MP3
  clips locally with only the MP3 codec enabled. Apply file and PCM
  limits and the existing timeout. Preserve opt-in fallback.


## 2026-11-30 — Audio runtime boundaries

- Allow CPAL only for configured default-device 16 kHz mono capture.
  Keep Whisper and Edge provider behavior. Use per-clip cancellation
  and the device playback timestamp when draining WASAPI buffers.


## 2026-11-30 — Native capture boundary

- Keep capture bounded to 30 seconds and match the existing 16 kHz
  mono PCM16 contract. Stage Windows WASAPI behind a feature and keep
  audio providers independent of device I/O.


## 2026-11-30 — Native cadence in Python

- Use PyO3 only for the durable schedule boundary. Release the GIL
  during SQLx operations. Preserve existing policy and send ledger
  ownership and fall back to the in-process cadence on startup if
  the optional wheel or dedicated database is unavailable.


## 2026-11-30 — Recurring policy lease

- Persist cadence and pending due time and fence completion by lease.
  Advance from completion time so downtime never replays a backlog.
  Keep the existing task execution and proactive policy authorities.


## 2026-11-30 — Notification delivery semantics

- Store one stable notification ID per idempotency key. Lease delivery
  to the eligible claimant and accept an acknowledgement only with
  that claim token. Retries may deliver the same stable ID again.
  Retain deduplication for 24 hours after delivery expiry.


## 2026-11-30 — Proactive scheduler ownership

- Keep ProactiveEngine as the policy authority. The running daemon owns
  cadence and the event bus owns delivery. Polling covers a stopped
  daemon, and the direct outbox remains a fallback for busless engines.


## 2026-11-30 — Rust hybrid episodic scoring

- Preserve the embedding-space metadata and existing SQLite value
  format. Use weighted reciprocal rank fusion with default weight 0.5,
  bounded candidate counts and deterministic provenance tie-breaks.
  Give the available ranking full weight when only one path has hits.


## 2026-11-30 — SQLite memory migration

- Use an online SQLite backup for rehearsal and compare legacy schema
  plus typed row digests. Track additive Rust schema in the SQLx ledger
  and preserve SQLite user_version for the existing application.
- Index episodic content with FTS5 external content and maintain it using
  legacy SQLite write triggers. Return the source, importance, confidence
  and timestamp from the original row without reinterpreting provenance.


## 2026-11-30 — Native turn history

- The admitted active lease can commit only a successful complete
  reply. Keep at most eight full exchanges and 16 KiB per session over
  64 completed sessions. The native preview starts with empty history
  after each restart and FastAPI keeps its existing persistence.


## 2026-11-30 — Loopback chat bridge

- Keep the Python chat routes authoritative and forward only those two
  routes via an explicitly configured loopback port. Preserve the client's
  auth input and the upstream result. Disable adaptive fallback and retry.
- Measure the bridge hop and maintain the direct FastAPI production default.
  Dropping a relay cannot undo synchronous Python work that already started.

## 2026-11-30 — Chat transport preview

- Verify the two text chat routes on loopback with a deterministic provider
  and an oracle captured from the existing FastAPI routes. Keep provider,
  memory, agent, Android and production startup integration for later work.
- Poll provider fragments directly from the socket write path to apply
  backpressure. Share a bounded admission semaphore across REST and WebSocket;
  dropping a turn drops its provider stream and releases its capacity.

## 2026-11-30 — Rust foundation rollout

- Begin with the three existing optional native hooks. The other local crates
  retain their standalone layout. Keep the production startup and Python callers
  on their current paths while validating wheels in isolated environments.
- Preserve existing canonical bytes across the sync upgrade. Keep Python's JSON
  serialization for values whose exact Python representation the Rust path
  cannot guarantee. Gate activation on separate native and fallback checks.

## 2026-10-30 — Measure and optimize the existing Desktop loop
- Keep execution volatile and journal reporting-only. No second executor, provider fallback, replay or overnight Desktop job.
- Numeric stage aggregates are bounded and survive reporting checkpoints; active phase is process-local and becomes interrupted_unknown after restart. Totals are stage measurements, not a replacement for end-to-end elapsed time.
- Continue actual capture before planning and after actions/confirmation. Reduce model context to the current Desktop image and reuse JPEG encoding only for a new immutable frame with identical dimensions and bytes; cache one frame in memory.
- Unknown/timed-out tool effects stop Desktop execution and block new tasks in the same live service. Read-only reconciliation does not certify a surviving tool helper has stopped; stop/restart that executor before new control.
- Scratch acceptance reads existing settings/keys and isolates mutable data/consent/logs. Approval uses the ordinary bounded service confirmation; no blanket callback or production grants. Export operational counts/timings only by default.

## 2026-10-29 — Explicit artifact criteria and independent operator review
- Owner approved Overnight Results & Morning Review. Reuse ordinary TaskRuntime steps for read-only verification; do not create a second runner or call tools from status/report endpoints.
- Explicit criteria are bound to the existing sealed manifest. Typed plan integrity continues to cover original semantic steps; generated verifier steps are independently bound to the server-authored contract and checked against the shared executor.
- Distinguish execution outcome, declared-criteria verdict and manual acceptance. A human decision never changes verifier evidence or schedules remediation. Manual evidence settlement cannot fabricate an automatic artifact verdict.
- Store bounded observed artifact bytes in existing runtime step results, not live file URLs. Snapshot downloads read only persisted evidence and validate its digest. Report exports omit bytes/raw inputs/results.
- Add only append-only operator review storage; retain existing SQLite backup and single-process model. Actor is authenticated_operator because the existing bearer flow does not identify individual people.

## 2026-10-28 — Persona & Identity Boundary: Strict Friend / AI Companion (NOT Lovers) and Vietnamese Pronoun Standard

- **Relationship Boundary Established**:
  - Aura is explicitly a close friend, trusted teammate, and technical AI companion—**NOT a romantic partner / lover**.
  - Absolute prohibition on romantification, flirting, coy behavior, or lover-coding. Interactions are peer-to-peer, collaborative, supportive, and focused on building software and computer use tasks together.
- **Vietnamese Pronoun Standard**:
  - The form of address is strictly **cậu - tớ** (peer-to-peer equal friend).
  - Explicitly forbid the use of 'anh - em' in conversational turns or system narration, which introduces romantic or hierarchical undertones contrary to the companion charter.

## 2026-10-26 — Computer Use Phase 11: Unified Autonomous Cognitive Orchestration (Goal Decomposition, Visual Drift Correction & Cross-Device Parallel Execution)

- **Hierarchical Goal Decomposition & Multi-Stage DAG**:
  - `GoalDecomposer`: Deconstructs complex compound natural language instructions into directed sub-goal graphs (`GoalPlan`), automatically detecting independent cross-device branches and flagging them for concurrent execution (`is_parallel=True`).
  - Prerequisite validation ensures required input variables exist in `WorkingMemoryBuffer` before dependent sub-goals are dispatched.
- **Real-Time Visual Self-Healing & Drift Correction**:
  - `VisualDriftCorrector`: Implements adaptive search radius scaling $R = \max(60, \min(120, \text{element\_width} \times 0.75))$ per Argon Recommendation 2.
  - Multi-factor scoring formula combining spatial proximity ($0.40$), size match ($0.30$), and aspect ratio match ($0.30$) (or with pHash signature).
  - Nearest Euclidean distance tie-breaking and sub-pixel quantization jitter suppression ($\ge 3.0\text{px}$ threshold).
- **Cross-Device Parallel Orchestration & Barrier Synchronization**:
  - `ChannelSynchronizationBarrier`: Condition-variable synchronization allowing concurrent desktop and mobile workers to signal milestones and unblock without busy polling.
  - `ParallelOrchestrator`: Dedicated worker thread pool executing multi-device sub-goals concurrently with synchronized Screen Edge HUD visual states (Cyber Purple, Dimmed Breathing, and Emerald Green on completion).
- **Unified MCP Gateway Expansion**:
  - Added 3 new tools (`aura_decompose_goal`, `aura_visual_reanchor`, `aura_sync_barrier`) to `/api/mcp/computer_use`, expanding the tool surface to 10 standardized MCP tools.
- **Review & Sign-Off**:
  - 17/17 Phase 11 unit tests passed; 363/363 full Computer Use suite passed (100%).
  - Live hardware verification passed under Quy Tắc Thép: `aura_phase11_mobile_parallel_proof.png`, `aura_phase11_desktop_proof.png`.
  - Officially approved and signed off by Gemini 4 Argon (`docs/AURA_PHASE_11_COMPLETION_REPORT.md`). Directives received for Phase 12.

## 2026-10-26 — Computer Use Phase 10: Multi-Modal Visual Grounding, Complex Interaction Primitives & Unified Computer Use MCP Gateway

- **Visual Grounding Pipeline**:
  - `ContourAffordanceDetector`: Pure PIL/NumPy gradient-based horizontal line segment detection and top/bottom pairing with IoU Non-Maximum Suppression (NMS), reliably locating button/input affordances without heavy neural models.
  - `PerceptualSignatureMatcher`: 64-bit perceptual hashing (`pHash`) with Hamming distance thresholding ($\le 10$) matching icons against a static UI signature library (`close_button`, `minimize_button`, `search_icon`, `chevron_right`, `chevron_down`, `back_arrow`).
  - `HybridPerceptionFusion`: IoU $> 0.70$ deduplication fusing accessibility tree nodes with visual contours, enabling full perception over non-standard / canvas UIs.
- **Complex Interaction Primitives & Key Release Atomicity**:
  - `DesktopGestureController`: Desktop modifier chords (`Ctrl`, `Alt`, `Shift`, `Win`) wrapped in `try...finally` with a reverse-order modifier release sweep, eliminating stuck modifier bugs.
  - Smooth cubic Bézier drag-and-drop with a 150ms destination dwell time before mouse release.
  - `MobileGestureController`: Synchronized 2-finger pinch-to-zoom (`dispatch_pinch`) in normalized coordinates; multi-waypoint swipe paths (`dispatch_multi_segment_swipe`).
- **Unified Computer Use MCP Gateway**:
  - `ConfirmationTokenStore`: Thread-safe store with strict 60s TTL for Human-In-The-Loop approval.
  - 7 Standard MCP Tools: `aura_see_screen`, `aura_mouse_click`, `aura_mouse_drag`, `aura_keyboard_type`, `aura_keyboard_hotkey`, `aura_mobile_gesture`, `aura_switch_target`.
  - Mounted at `/api/mcp/computer_use` supporting REST (`GET /tools`, `POST /call`, `POST /confirm`) and JSON-RPC 2.0 (`tools/list`, `tools/call`).
- **Review & Sign-Off**:
  - 19/19 Phase 10 unit tests passed; 346/346 full Computer Use suite passed (100%).
  - Live hardware verification passed under Quy Tắc Thép: `aura_phase10_mobile_gesture_proof.png`, `aura_phase10_desktop_mcp_proof.png`.
  - Officially approved and signed off by Gemini 4 Argon (`docs/AURA_PHASE_10_COMPLETION_REPORT.md`). Directives received for Phase 11.

## 2026-10-26 — Computer Use Phase 9: Autonomous Error Recovery & Long-Horizon Self-Healing Architecture

- **Dynamic Exception Recovery Strategy Pattern**:
  - `AppCrashRecoveryStrategy`: Recovers from unexpected foreground loss (e.g. dropping to Android Launcher `nexuslauncher`/`launcher3` or desktop root). Uses `am start -S` to clear broken backstacks and force a clean root activity launch.
  - `ElementRelocationStrategy`: Multi-tier token-overlap ($0.60$) and substring ($0.40$) fuzzy matching relocating target UI elements across `SemanticUIElement` sets during dynamic layout reflows or word insertions.
  - `PermissionPopupRecoveryStrategy`: Intercepts system permission popups (`com.google.android.permissioncontroller`) and safely dismisses them via `KEYCODE_BACK`.
  - `BridgeRecoveryStrategy`: Monitors ADB connection state and orchestrates reconnect / server restart sequences.
- **SelfHealingCoordinator & Screen Edge HUD Integration**:
  - Enforces bounded retry budgets (max 3), exponential backoff ($1.0s \rightarrow 1.5s \dots$), circuit breaker, and real-time Screen Edge HUD visual signals (Warning Amber `#F59E0B` pulse during recovery attempts, restoring to active cyber purple or dimmed mode upon resolution).
- **Workflow Journal & Resumption State Machine**:
  - `WorkflowJournal` provides thread-safe (`RLock`), atomic disk persistence (`.tmp` $\rightarrow$ `os.replace`) to `data/checkpoints/workflows/wf_{id}.json`.
  - `WorkflowLifecycleManager` manages `pause_workflow()`, `hibernate_workflow()`, and `resume_workflow()` with full `WorkingMemoryBuffer` state re-hydration.
- **Review & Sign-Off**:
  - 19/19 Phase 9 unit tests passed; 156/156 full Computer Use suite passed (100%).
  - Live hardware verification passed under Quy Tắc Thép: `aura_phase9_mobile_companion_proof.png`, `aura_phase9_desktop_hud_proof.png`.
  - Officially approved and signed off by Gemini 4 Argon (`docs/AURA_PHASE_9_COMPLETION_REPORT.md`). Authorized to proceed to Phase 10.

## 2026-10-18 — Provider smoke output capture failed closed

- Treat the current user instruction as authorization for one bounded
  semantic-only provider smoke, but do not claim provider validation: the
  diagnostic's final report failed under Windows `cp1252`, leaving submitted
  request count unknown within 1–3 and per-probe schema/latency results
  unavailable. It used only the configured ChatGPT Web primary (`auto`), no
  fallback, and generic requests; no credential or raw response was retained.
- Do not repeat calls while the possible quota/auth result is unknown. The
  next attempt must use UTF-8/ASCII-safe output capture and persist only
  normalized/redacted fields after the previous provider outcome is reconciled.
- Phase 7 remains PARTIAL. The controlled provider smoke is an explicit
  recorded closeout criterion; the earlier app-launch verification miss is
  separate and is not a mandatory gate. Preserve the read-only fixture/
  emulator/cross-process evidence. AgentJev routing remains OFF at 0.60/0.10;
  no authority or architecture changed; no commit.

## 2026-10-18 — Final Phase 7 acceptance evidence; no architecture change

- Keep the existing semantic, deterministic resolution, typed-plan, TaskRuntime, ToolExecutor, DeviceActionLifecycle, Evidence, and Verifier authorities unchanged. The acceptance review established no production defect requiring a source change.
- The current full-suite result is 4,260 passed / 21 failed / 3 skipped / 1 deselected under a local egress guard. See `.Codex/current-task.md` for individual classifications; do not conflate it with the historical 4,259 / 22 result.
- Preserve the read-only fixture/emulator/cross-process evidence, but do not claim live-provider or physical-device validation. Phase 7 remains PARTIAL pending live-provider evidence; the unrelated launch-verifier miss remains unreplayed and unresolved.
- Keep AgentJev production routing OFF and its thresholds at 0.60 / 0.10. No commit.

## 2026-10-18 — Phase 7 semantic-to-Android fixture E2E passes; phase remains open

- Keep the existing semantic contract, resolver/readiness, typed plan, TaskRuntime, ToolExecutor, Android poller/dispatcher, DeviceActionLifecycle, Evidence, and Verifier unchanged. The verified blocker was in the harness: the Phase 7 route performed an unnecessary setup launch, then its inventory assertion expected `android_package_manager` while the established Android contract is `android.package_manager`.
- For safe E2E use the existing harness with a deterministic semantic fixture and the read-only `android.list_apps` workflow. It now passes through `/api/agent/tasks` and a real API 35 emulator process boundary with fresh observation evidence. This is fixture/emulator/cross-process evidence, not live-provider, physical-device, or OEM evidence.
- The prior launch remains unreplayed. Its invocation result was recorded as `EXECUTION_SUCCEEDED`, but its requested foreground state was `NOT_VERIFIED`; `observation_count=0` reflected the observation-dispatch budget, not a missing post-action observation. The exact verifier miss is unresolved and must not be narrated as verified success.
- Keep AgentJev production routing OFF at unchanged 0.60/0.10. Do not call Gemini/provider. Phase 7 overall remains IN PROGRESS pending permitted provider evidence and remaining acceptance; no commit.

## 2026-10-18 — Phase 7 remains open after initial real-device attempt (superseded)

- Keep the existing Main Brain semantic envelope, deterministic capability/readiness resolution, typed plan, TaskRuntime, ToolExecutor, Android lifecycle, and evidence/verifier boundaries unchanged. The continuation found no justified production architecture change.
- Use the existing Phase 6.4 transport/service harness for semantic device validation. The fixture-backed attempt stopped at the controlled setup launch with `RECOVERY_ALLOWED` / `NOT_VERIFIED`, before submitting the semantic task; do not replay the action without lifecycle reconciliation. This is not semantic-to-device evidence.
- Keep AgentJev production routing OFF at 0.60/0.10. Do not call the configured Gemini provider while historical quota behavior remains 429; deterministic fixtures cover routine tests.
- Phase 7 stays IN PROGRESS until the current AVD launch-verifier blocker is resolved and one real semantic-to-device workflow completes. No commit.

## 2026-10-07 — Phase 7 semantic boundary remains additive to frozen execution authorities

- One `steps`/`references`/`clarification` envelope is shared by single-action and compound semantic requests. Provider output is data only; strict parsing, user-text grounding, constraint extraction, capability/readiness resolution, typed plans, and whole-plan preflight remain deterministic.
- Ordinary and streaming chat share the same typed action-result path before narration. Streaming providers receive no tool catalogue; only the typed resolver path may dispatch through normal preflight and ToolExecutor. Raw model-emitted tool-shaped output is withheld and refused rather than executed or exposed.
- Prior context supplied to semantic interpretation is limited to recent user messages. Assistant text, tool output, memory, and observed device state are not conversational resolution authority. Model output cannot assert a reference as resolved or provide package/contact/resource runtime identities.
- APP/OPEN references bind only from the existing Android inventory ToolExecutor observation. A named outbound SMS recipient must pass the registered exact Android contact resolver and return one observed phone number; ambiguity, missing, stale, or unavailable states stop before `android.send_sms`. Explicitly supplied user phone literals remain eligible for normal ToolExecutor confirmation/policy.
- “Draft/compose only”, “chưa gửi”, and observe-only constraints are machine-checkable. Composition is distinct from SEND; a read-only “don’t do anything” request must not globally block safe observation.
- Preserve v1 as frozen; add a separate parent-hash-bound v2 corpus and report fixture replay separately from captured provider outputs. Fixture replay is harness verification only, never provider-quality evidence. Provider-only wrong-capability rate is explicitly N/A because deterministic resolution owns capability choice.
- Semantic interpretation and plan telemetry records provider/schema/validity/timing plus safe enums/counts, never raw requests, output, reference names, arguments, paths, or contact values. Fallback output still crosses the same semantic validator.
- Fresh caller-structured TaskRuntime execution may defer only absent-tool preflight to the existing synthesis gate via per-context state; persisted restart/confirmation validation remains fail-closed and the validator signature stays unchanged.
- Keep this phase IN PROGRESS pending a controlled real-provider smoke and a semantic-to-device workflow. The full Python suite after streaming convergence completed with 4,259 passed, 22 failed, 3 skipped, and 1 deselected. The attempted credential-cleared run still reached Gemini and got 429 in two tests; it is not provider smoke. No new planner/runtime/policy/capability registry/verifier is authorized; AgentJev corpus, threshold, checkpoint, route, and behavior are unchanged; no commit.

## 2026-10-06 — Phase 6.3 planning stays inside TypedTaskPlan and TaskRuntime

- Dependency ordering, conditions, and output provenance belong to the existing integrity-bound `TypedTaskPlan` and durable `TaskRuntime`; schema version 2 preserves version-1 reads. Steps remain sequential, bounded, and preflighted before execution. No parallel scheduler, second plan store, executor, or recovery authority is introduced.
- A false branch is skipped; missing/unknown prerequisites do not execute dependents. Step outputs are available only through declared dependency references and retain observed-output provenance; ToolExecutor revalidates substituted arguments.
- A `USER_MEDIATED` result pauses the durable task and is not goal success. Only an explicit resume acknowledges return from the system handoff; later observation and conditions determine whether dependents can proceed. Waiting handoffs are never replayed on reload.
- Read-only device state observations do not acquire mutation lifecycle state. ToolExecutor remains policy/execution authority, Android DeviceActionLifecycle remains the sole logical-action authority for Android mutations, and Evidence/Verifier remain outcome authorities.
- Phase 6.3 evidence is bounded: Python focused suites 225 + 132 passed (overlapping); Android JVM 540 passed; API 35 emulator system-panel/re-observation instrumentation 1/1 passed. No full cross-process Python-server/emulator or whole instrumentation-class claim is made.

## 2026-10-04 — AgentJev cross-dispatch lifecycle authority remains unresolved

- Forensic outcome is C for the current AgentJev path: there is no existing owner proven to carry logical action identity and a bounded recovery budget across dispatches.
- The earlier selected Android device action state resolves only to an AccessibilityService-local attempt counter; no durable cross-dispatch DeviceActionState abstraction was found.
- CognitiveState is an in-memory action-level candidate but is not connected to AgentJev. AgentRuntime is durable at run scope. TaskRuntime is durable at task/step scope but currently retries fixed step tool/arguments and is not connected to the JEV coordinator. InvocationLedger remains invocation replay/crash protection only.
- The owner selection is already Android Device Action State; this is not approval to silently switch to TaskRuntime or create a second lifecycle owner. Before product implementation, resolve whether persistent cross-dispatch state is an authorized extension of that same owner and whether Android process restart must be covered.
- Preserve Qwen3-0.6B as AgentJev-internal only, ToolExecutor as the execution boundary, verifier/evidence as outcome authority, fake-only first-stage execution, and frozen holdout.
- Gate A now includes the complete Stage 1 identity map and Stage 2 comparison matrix. The prior preference remains Android Device Action State; TaskRuntime was explicitly excluded as authority. The repository has only a dispatch-local Android counter, so that preference does not yet define cross-dispatch or process-restart persistence.
- Exact boundary pending: authorize or reject a durable cross-dispatch extension of the already selected Android state owner, and specify whether the limit survives Android process restart. Stage 3–6 stay stopped until this is resolved.
- Stage 2.5 recheck: Android `FileInvocationLedger` exists, but the actual service constructs `AccessibilityToolDispatcher` without injecting it; the constructor defaults to `InMemoryInvocationLedger`. Both variants are `toolCallId`-keyed invocation caches and cannot own a logical-action recovery budget. The prior Android owner preference is retained; the remaining question is whether extending that selected state with cross-dispatch persistence (and possibly process-restart survival) is authorized.

## 2026-10-03 verified audit fixes

- **Provider account quota failover**: `FallbackProvider` may continue to the next separately configured provider after an account/project quota failure. The exhausted provider receives its normal cooldown and diagnostic classification; account limits do not disable independent fallbacks.
- **Phone egress across tool rounds**: Initial and tool follow-up generations in a `chatgpt_web` conversation use the phone tunnel. `ConversationManager._resolve_tools` accepts an optional generator override while preserving turn task and context; both paths apply the same identity/response grounding.
- **Credential cleanup**: Settings version 7 removes legacy embedded auth/session credentials during migration and no longer reseeds or resurrects them. Rotated values must be re-entered by the owner; rotation itself is an external account operation.

## 2026-10-02 MCP Gateway & ChatGPT Main Brain Architecture

- **MCP Gateway Topology**: Aura Cloud serves as an MCP (Model Context Protocol 2024-11-05) Gateway exposing tools across PC, Workspace, Memory, and Android Companion via JSON-RPC 2.0 (`POST /api/mcp`) and Server-Sent Events (`GET /api/mcp/sse`).
- **Bridge Runner**: `scripts/run_mcp_bridge.py` operates as an STDIO adapter for clients requiring local subprocess pipes (Claude Desktop, Cursor, local Codex). It supports both in-process local execution and remote HTTP relay (`--remote https://aura-xwm4.onrender.com --token <TOKEN>`), preserving the 24/7 always-online Render deployment.
- **ChatGPT Main Brain Provider**: `ChatGPTProvider` inherits `OpenAICompatibleProvider` with default model `gpt-4o` and `max_completion_tokens`. It lives alongside `OpenAIProvider` without mutating existing configurations (`openai_model` remains `gpt-5.1` for backward compatibility, while `chatgpt_model` defaults to `gpt-4o`).
- **Tool Execution & Safety Gating**: All MCP tool invocations pass through `ToolExecutor` and respect `ToolPolicy` and `CapabilityRegistry`. Tool failure or refusal returns an MCP-compliant `isError: True` with structured status instead of unhandled HTTP 500, enabling LLM reasoners to inspect errors and recover gracefully.
- **Claim -> Evidence Verifier**: The `ResponseVerifier` and `EvidenceLedger` verify ChatGPT assertions against actual tool execution postconditions (`Evidence(kind=POSTCONDITION, verified=True)`). Claims without positive evidence are hedged as `INFERRED`; claims contradicted by failed tool executions are repaired.

## 2026-08-28 hybrid semantic memory (AURA 2.0 contract Phase 2)

- Semantic recall is added BESIDE the existing lexical retrieval, at the
  `Retriever` seam `memory/retrieval.py` already documents for exactly this
  purpose. `KeywordRetriever` and `RankedRetriever` are untouched; lexical
  retrieval remains the behavior when anything semantic fails or is off.
- The semantic half indexes EPISODIC memories only. Episodic rows carry the
  provenance fields the contract requires (source, importance, confidence,
  occurred_at, created_at, stable row id). The raw transcript stays
  lexical-only, as today.
- Storage is one new `SemanticVector` table in the existing SQLite database
  (memory_id, provider, model, dimensions, version, float32 vector BLOB).
  `create_all` is additive and idempotent, so no migration is needed and no
  destructive change occurs. No vector database, no numpy; vectors are
  stored via the stdlib `array` module and cosine similarity runs in
  process over the same bounded candidate pool the lexical ranker uses
  (`retrieval_scope`). Reasons: smallest reliable storage, Android/Render
  portability, offline operation, zero new dependencies.
- Embedding providers sit behind `memory/embeddings.py`:
  `HashingEmbeddingProvider` (LOCAL, deterministic n-gram feature hashing,
  stdlib only - honest n-gram generalization, NOT deep semantics),
  `OllamaEmbeddingProvider` (LOCAL), `RemoteEmbeddingProvider` (REMOTE,
  OpenAI-compatible). Provider metadata (provider, model, dimensions,
  version) is stored with every vector; vectors from incompatible
  metadata are never compared - they are stale, reported as such, and
  semantic retrieval is unavailable until reindex.
- PRIVACY BOUNDARY: a REMOTE provider refuses to embed unless
  `memory.semantic.allow_remote` is explicitly true. Fails closed.
  Diagnostics record ids, counts, latency and reasons - never memory
  content, never vectors, never credentials.
- Hybrid fusion is Reciprocal Rank Fusion (k=60): deterministic,
  scale-free, and it avoids inventing a score normalization across two
  different score spaces (lexical overlap vs cosine). The reranker is
  isolated behind a single method so a real reranker can replace it;
  confidence and importance act only as deterministic tie-breakers and
  can never reorder a fusion result into a contradiction override.
  Conflict handling is NOT bypassed: retrieval returns evidence lines;
  correction/confirmation remains the user model's job, unchanged.
- Degradation contract: provider unavailable/timeout/malformed/stale ->
  semantic mode returns nothing and the hybrid retriever degrades to
  lexical results with `last_mode` recording what happened; retrieval
  failures never raise out of memory. Deleted memories cannot be
  resurrected: semantic candidates are fetched by inner join to the live
  episodic row, so an orphaned vector is structurally unreturnable.
- Indexing never blocks persistence: `EpisodicStore.remember` commits
  first; embedding happens after, failure-tolerant, with statuses
  indexed / failed / skipped / stale observable via
  `SemanticIndexer.status()` and the Phase 1 diagnostics trace.
- Configuration lives in the existing `memory` section of
  `core/config.py` DEFAULT_CONFIG and `config.yaml`
  (`memory.semantic.*`). Default OFF. The phone's Control Hub ALLOWED
  settings allow-list is deliberately untouched; semantic settings are
  config-file scope for now. Startup NEVER fails because embeddings are
  unavailable: no provider -> lexical-only, exactly today's behavior.

### Amended 2026-08-29 (completing Phase 2)

- `memory.semantic.weight` is semantic's share of the fused score
  (lexical takes 1 - weight), clamped to [0, 1] rather than validated,
  because a bad config value must not be able to break recall. Default
  0.5 scales both halves equally and therefore orders results exactly
  as the unweighted RRF did - the knob ships without moving behaviour.
  It tilts fusion, it does not gate it: at weight 0.0 semantic
  candidates still appear, ranked behind every lexical hit.
- The reported `lexical_score` and `semantic_score` stay each
  retriever's OWN score (reciprocal rank, real cosine); the weight is
  applied only where they are combined. Provenance has to say what each
  half actually claimed, not what fusion did with it.
- The cosine floor belongs to the PROVIDER
  (`recommended_min_similarity`), not to `SemanticRetriever`, because
  the distribution of similarities is a property of the embedding
  space. Hashed n-grams collide and score arbitrary text well above
  zero; a trained model separates cleanly. One shared constant would be
  wrong for at least one provider. `memory.semantic.min_similarity`
  (default null = ask the provider) overrides it.
- The hashing provider declares 0.24, MEASURED as the knee of the
  benchmark sweep, not chosen: at 0.05 the hashing space returned 3.0
  memories for every query with no correct answer (lexical returns
  none); at 0.24 that drops to 1.0 while recall stays 0.708 vs
  lexical's 0.583; at 0.26 recall collapses to lexical's and semantic
  stops earning its place. Ollama and remote declare 0.05 explicitly
  labelled UNMEASURED - no model-backed provider has been benchmarked
  here, and inventing a floor would silently discard real recall.
- The sweep stays in `scripts/benchmark_semantic.py` rather than being
  deleted once a value was picked, so the number can be re-derived on a
  real corpus instead of trusted.
- Benchmark methodology, after the original was found to be measuring
  the wrong thing (it compared CORPUS positions against SQLite primary
  keys - every expected id was off by one): recall and precision average
  over the queries that HAVE a relevant memory, precision divides by
  results actually returned rather than by K, and the deliberately
  unanswerable queries are reported separately as `noise@K` instead of
  being averaged into the column that hid them.
- The new `memory.semantic` config block made the Android fixture
  `android/app/src/test/resources/live/settings.json` stale, which
  `tests/test_settings_fixture.py` catches by design. It was patched
  with exactly the semantic block; the regenerate-everything path also
  writes host-dependent values (an active provider chain, a masked API
  key, the local model name) into two sibling fixtures, so those were
  reverted. Safe because both the app and its tests parse with
  `ignoreUnknownKeys = true` - verified by forcing the Kotlin contract
  test to re-run rather than accepting an UP-TO-DATE pass.

## 2026-08-27 capability audit

- Keep the existing polling gateway and Android dispatcher as the transport/execution backend.
- Make each executable Android tool map to its own registered capability; do not use `dummy`, tool-name fallback, or coarse-only capability records.
- Device transport requests must pass through `ToolExecutor`; the Android dispatcher remains the final device-side executor and returns structured reports.
- Runtime Android permission/health state must come from a live device heartbeat rather than unconditional startup grants.
- A missing companion heartbeat is `UNAVAILABLE`, not a missing Android
  permission, because permission facts are unknowable until the companion
  reports them. A screen-capture user switch reported by a live companion is
  `BLOCKED_PERMISSION`.
- The HTTP harness mirrors the server capability endpoint before its local
  ToolExecutor gate; it must not invent device availability merely because a
  relay URL exists.
- The phone's accessibility permission is not changed by the audit. A missing
  AURA service entry in Android secure settings is a manual user action and
  must remain an explicit prerequisite for live heartbeat and execution.

## 2026-08-27 physical integration

- Use the bundled JDK 21 with explicit `TEMP`/`TMP=C:\\Windows\\Temp` for
  Gradle on this Windows desktop. The repository wrapper and Android build
  files remain unchanged; the default JDK 17/desktop environment reproduces
  the loopback `Invalid argument` failure.
- Device result reports may legitimately have no observation on an execution
  failure, so `observation_id` is optional at the HTTP boundary. Successful
  observation/action reports still carry authoritative observation IDs.
- The active screenshot path is `AgentRunDriver`/`AccessibilityToolDispatcher`
  plus `AccessibilityScreenshotCapture`; the old `AuraAccessibilityService`
  agent-step loop is disabled and must not be revived to satisfy old tests.
- Local physical testing may temporarily use the app's normal configured URL
  field, but the phone must be restored to the production URL before final
  verification; the token remains encrypted/masked.

## Ranking is separate from selection in SkillDiscovery

`discover()` ranks candidates and attaches live capability state; only
`select_best_executable()` decides executability, and it returns a candidate
only when its state is `AVAILABLE`. Keeping these separate is what lets the
runtime show the model an UNAVAILABLE capability *with its reason* (honest
evidence) without ever presenting it as callable.

## select_best_executable may fall through to a lower-scoring domain

Walking the ranked list means that when every Android candidate is
UNAVAILABLE, an unrelated but AVAILABLE capability further down can be
returned - observed: "What's the current app?" -> `system.time`, "Launch the
AURA companion app" -> `desktop.applications`.

Deliberately NOT changed. It is documented behaviour ("walks down the ranked
list"), it is called only from tests - the runtime uses `discover()` at
`agent/runtime.py:462` and `:572` - and the execution path is protected by
three independent layers: `_live_capability_context` states each capability's
live state and that only AVAILABLE ones may be called,
`_observation_gap_correction` filters strictly by AVAILABLE, and
`ToolExecutor` refuses a non-AVAILABLE capability with
`execution="not_attempted"`. Suppressing the fall-through would require
inventing a score-distance or domain-affinity threshold that no requirement
asks for. Revisit only if this helper is ever wired into the execution path.

## Session ids use core.ids, not raw uuid4

`/api/agent/intent` originally minted `session_{uuid4().hex[:12]}`, which is
12 hex characters and so fails the project contract
`^[a-z]+_[0-9a-f]{16}$` that `core/ids.py` enforces. `new_session_id()`
already existed; the raw uuid was a duplicated abstraction and is now removed.

## Evidence rule applied to scripts/aura_android.py

That CLI defaults to `--bridge loopback`, a deterministic in-process fake.
Output from a default invocation is NOT real-device evidence and must never be
reported as verification; only `--bridge http` reaches the phone.

## 2026-10-04 AgentJev Phase 2A owner decisions

- Qwen3-0.6B is allowed only as AgentJev's internal backbone. Aura must not use it as a chatbot, conversational model, fallback narrator, or second general-purpose agent.
- AgentJev is a bounded decision component: Aura/CandidateBuilder owns candidate construction and arguments; AgentJev may only select a submitted candidate or choose ABSTAIN, ASK_CLARIFICATION, or REQUEST_OBSERVATION.
- ToolExecutor remains the sole execution authority. ToolResult/Evidence and applicable verification remain the outcome authorities; confidence is not execution success or verification.
- Existing recovery/task machinery must be reused. Compound evaluation cases remain ABSTAIN. Holdout data remains frozen.
- Recovery attempt authority: owner selected Android device action state, not TaskRuntime. The current Android retry count (`maxAttempts = 2`) is local to one dispatch and is not exposed through ToolResult, so it cannot yet bound a later JEV decision. Do not substitute another counter or create a second one without an explicit integration contract.
- Owner requires state to survive action execution → ToolResult → recovery decision → next action and prove `attempt 1 → recovery → attempt 2 → STOP`; AgentJev cannot author or mutate state/limits. No second counter, parallel recovery engine, or real Android behavior change is allowed in Phase 2A.
- Forensic result: the first seam is `ExecutionResult` → `ToolResultReport`, but no existing Device Action State owner or stable action identity spans later dispatches. `toolCallId` is replay identity only; the existing invocation ledger is not an attempt-state store. A report-only extension cannot prevent the next dispatch from resetting its local counter. Therefore Phase 2A remains stopped under the owner's ambiguity condition until an existing cross-dispatch state owner and identity propagation path are identified; do not invent one.

## 2026-10-04 — Owner resolves lifecycle persistence boundary

**Decision by Thiện:** Android Device Action State remains the authority for logical device-action lifecycle. Extend this authority to persist one logical action across recovery dispatches and Android process restart. Do not transfer ownership to TaskRuntime, AgentRuntime, CognitiveState, or InvocationLedger; do not create a competing recovery authority.

- Persist `logical_action_id`, `logical_run_id`, lifecycle/terminal/cancellation/deadline/verification status, recovery budget/counters, observation budget/counter, tool invocation budget/counter, candidate identity, and invocation history before allowing continuation.
- Keep identity layers distinct: `logical_action_id` is the user-goal action; `recovery_step_id` identifies an Aura-authored bounded recovery; `tool_call_id` identifies a model/runtime tool request; `invocation_id` identifies one gateway/device execution; provider retries are lower-level and do not consume logical-action budgets; `observation_id` identifies recorded evidence.
- Android state may report its bounded snapshot through ToolResult but does not own JEV confidence, Aura authorization/policy, ToolExecutor gates, or evidence/verifier truth. AgentJev only selects supplied candidates, abstains, clarifies, or requests observation; it never authors or mutates state/limits.
- On process restart, preserve READY and terminal records; convert an interrupted in-flight execution to `OUTCOME_UNKNOWN`; never blindly replay a mutating invocation. Require fresh recorded observation evidence and verifier reconciliation before a same-action recovery/next action.
- Continue immediately with contract implementation and fake-only tests. No real Android, provider, AgentJev production traffic, credentials, frozen holdout, evaluation labels, or feature flags are in scope.

**Implementation result:** the fake-only Phase 2A contract is implemented in `DeviceActionLifecycle.kt`; `ToolResultReport` and DTOs carry optional action context/result snapshots. Kotlin fake tests pass 23/23, including a separate-JVM restart probe, and targeted Python boundary tests pass 68/68. Semantic validation rejects persisted counter/history mismatch; verification requires current recorded observation evidence. The store is not yet injected into live app startup/dispatch and the server/JEV invocation context is not yet connected. Phase 2A is ready for the next integration phase, not rollout.

## 2026-10-06 — Proposed Aura Decision Architecture V2 (pending owner review; not an adopted implementation decision)

- Documented a staged decision-front-end proposal in `docs/AURA_DECISION_ARCHITECTURE_V2.md`: typed request intent/constraints → semantic retrieval of exact registered tool IDs → typed plan → deterministic policy preflight → existing ToolExecutor → existing provider/Gateway/Android lifecycle → evidence and verification.
- Preserved current architecture authorities and Phase 2.x results. AgentJev remains optional, bounded, and disabled; no routing, model, checkpoint, threshold, ToolExecutor, lifecycle, verifier, Android, or holdout change is authorized by this proposal.
- **Implementation gate: NO-GO** pending owner decisions on constraint extraction/provenance/ambiguity, convergence of chat/deferred-agent/JEV request paths, semantic metadata source-of-truth, and server confirmation semantics. This entry is a proposal record, not a new approved architecture decision.

## 2026-10-06 — Owner-approved architecture migration completion and freeze

- The owner-authorized master completion task extends the typed intent/capability path to natural-language multi-step plans. The model supplies semantic TaskIntent steps and dependency indexes only; Aura resolves each step to a registered capability, validates typed arguments/constraints, and performs whole-plan preflight before execution.
- TypedTaskPlan and TaskRuntime records are schema-versioned and integrity-bound. Active legacy, malformed, incompatible, and future-version task records fail closed to `UNKNOWN` before dispatch; no raw model-planner plan is automatically migrated or replayed. Completed historical steps are not redispatched; remaining steps are revalidated against the current ToolExecutor registry/policy.
- Caller-authored structured task/MCP inputs remain structured and pass through ToolExecutor. Raw Android MCP stays rejected. Durable task confirmation remains single-use under TaskRuntime; ToolExecutor remains the final policy/execution boundary. Android DeviceActionLifecycle and Evidence/Verifier retain their existing authorities.
- AgentJev remains optional and disabled from normal execution. Production routing OFF; confidence/margin unchanged at 0.60/0.10; checkpoint and holdout unchanged. No Android mutation or commit.
- Focused validation for this closeout: 524 migration/recovery/integration tests passed plus 69 MCP/ToolExecutor framework tests. No full repository suite or fresh Android instrumentation was run. See `docs/AURA_DECISION_ARCHITECTURE_V2.md` section 20.

## 2026-10-06 — Phase 6.2 capability readiness boundary

- Capability readiness is descriptive dependency state carried by the existing capability resolver and typed plan; it is not another authorization/policy engine. Policy preflight blocks missing, unsupported, or unknown prerequisites before execution. ToolExecutor remains the final execution/policy authority.
- Read-only, direct, and user-mediated modes remain distinct. Opening Android system UI reports `USER_ACTION_REQUIRED`; state-changing success must come from a later observation/postcondition, not from launching the UI. Android DeviceActionLifecycle remains the sole logical-action lifecycle authority for mutations; observations do not fabricate mutation lifecycle state.
- Missing Android permission/role/special-access/runtime facts remain unknown unless a public API reports them. Inbound notification reading stays `NOT_IMPLEMENTED` without a listener service. SAF grants remain scoped to the user-selected URI; Phase 6.2 does not read its content.
- Phase 6.2 implementation and test status are recorded in `docs/AURA_DECISION_ARCHITECTURE_V2.md` section 24 and `.Codex/current-task.md`. AgentJev stays outside production routing; no checkpoint or threshold change.

## 2026-10-06 — Owner-approved typed single-action path implementation

- The owner's master implementation prompt authorizes a bounded Intent → Capability → Typed Plan migration and supersedes the preceding proposal's PLANNED/NO-GO status. Implement typed intent/constraint data and semantic capability resolution without replacing existing execution/lifecycle/outcome authorities.
- Natural-language model output must not be converted directly into executable tool names/arguments. Chat and inline AgentRuntime use the typed action decision pipeline and existing ToolExecutor. `/api/agent/intent` durable requests persist AgentRun state through the same runtime; deferred raw tool directives are rejected at the agent-route configuration boundary.
- `/api/agent/tasks` does not generate executable steps from natural-language goals using the legacy model planner. It accepts explicit structured steps through existing TaskRuntime/ToolExecutor, or rejects missing steps with `TYPED_INTENT_REQUIRED`. A typed multi-step plan contract and migration/review of pre-existing active TaskRuntime records remain follow-up work; do not re-enable the raw model-generated steps path.
- AgentJev remains disabled and research-only. Confidence/margin stay 0.60/0.10; checkpoint and holdouts unchanged. ToolExecutor, confirmation/approval, DeviceActionLifecycle, evidence and verifier authority are unchanged. No Android mutation or commit.

## 2026-10-06 — Phase 6.1 application identity and launch boundary

- An app's package name/application ID is its stable execution identity; a visible label is only a user-facing reference. Resolve exact package names first, otherwise accept only one exact label after Unicode NFC, case, and whitespace normalization. Multiple matches remain ambiguous; do not guess with fuzzy matching or a hardcoded alias table.
- `android.app_resolve` and `android.app_info` are read-only PackageManager observations. On API 30+, a missing match means not present in Aura's visible inventory, not proof that the application is uninstalled.
- Natural-language APP/OPEN must preserve a human app reference grounded in the user's request, resolve it through the existing ToolExecutor, and bind only the observed package into the typed launch plan. The Android dispatcher revalidates current PackageManager visibility/enablement/launchability before launch.
- `android.launch_app` remains a mutation through existing ToolExecutor and DeviceActionLifecycle admission. The existing foreground observation must identify the requested package before the report marks launch verified. No new app registry, policy/lifecycle/verifier authority, AgentJev route, or alias service is introduced.

### 2026-10-04 — Device Action Lifecycle contract hardening result

No ownership decision changed: Android Device Action State remains the sole logical-action lifecycle authority. Hardening serializes the complete file-store read/modify/write transaction under the existing per-path process lock and OS file lock; expected state versions reject stale decisions. Aura-authored candidate-set hashes bind candidate ID, tool name, and canonical-argument digest; the lifecycle validates those bindings before admission and validates the result digest before state mutation. Wire snapshots expose bounded candidate identities/digests, not raw arguments.

Unknown outcomes remain fail-closed until external observation/verifier reconciliation. A durable store-initialization marker causes a missing snapshot at a previously initialized path to fail closed; it is only a loss-detection marker, not an alternate lifecycle store or authority. Isolated Kotlin/JUnit **36 passed** and targeted Python **68 passed**. Gradle remains blocked before task configuration by host JDK loopback setup. No live execution path was wired.


## 2026-10-28 — Reuse runtime safety and separate protocol completion from physical evidence
World Model hazards feed ActionSafetyGate and the existing pause/confirm path rather than a parallel executor. Voice bridge uses coordinator mission IDs and cooperative cancellation. Simulated specialist results and synthetic audio timings cannot establish hardware acceptance; documentation and validation output must preserve that distinction. Resuming an already-started interrupted plan requires replanning to avoid replaying side effects.


## 2026-10-28 — Recovery phase uses existing durable authorities
TaskRuntime SQLite task/step records remain the recovery/checkpoint authority. Retry-not-before timestamps live in existing step result JSON; budgets remain existing persisted step attempts. No new lifecycle/store/schema/dependency is introduced. ToolExecutor still governs dispatch; Android DeviceActionLifecycle and InvocationLedger retain device/invocation identity ownership. Recovering one task cannot restart unrelated tasks. Missing/unknown postcondition results preserve UNKNOWN; explicit settlement can publish READY for remaining safe work. In-flight timeouts/panics/cancellations do not prove absence of effects. Supported deployment is one configured Aura server process; physical-device and multi-server lease acceptance are separate.


## 2026-10-28 — Desktop sessions reuse ComputerUseRuntime and shared execution
The owner requested desktop operation toward the experience of a frontier computer-use agent and authorized autonomous implementation. Expose an explicit bounded desktop session rather than replace the typed chat/task architecture. ComputerUseRuntime owns its observation/action loop; the server's ToolExecutor remains the final execution/policy boundary. Curated tool names and desktop-only target scope restrict this opt-in session. Reuse the existing vision lane/provider chain and local capture backend; never feed Android frames or placeholder screenshots to desktop actions. Model final text is not goal verification. Sessions are volatile and scoped to one server process; durable TaskRuntime and Swarm remain separate until an explicit integration preserves their lifecycle identities and unknown outcomes. No parity or real-device acceptance follows from fake tests.


## 2026-10-28 — Phase 18 desktop web and stop/reconcile boundaries
Owner approved Windows web + API vision + app/browser acceptance and stop/reconcile after crash. Reuse ComputerUseRuntime and the shared ToolExecutor; expose the existing vision lane through Settings, pin one tested concrete API provider, and enforce capture plus cloud opt-in before model transmission/dispatch. Normal chat remains separate. Executor consent and contextual SafetyGate confirmation share exact-call approval without widening global policy. WorkflowJournal stores report/idempotency/pre-dispatch markers, not images/raw inputs or a replayable desktop plan. Unfinished boot records become interrupted_unknown; only a host-trusted read-only verifier may settle goal verification.
The public console serves an exact file allowlist; no repository-wide HTTP server or embedded token. The existing matched token was rotated with private external backup and separate encryption secret. One server process and the primary monitor remain the deployment boundary. Phase completion requires live model/physical evidence; current Gemini HTTP 503 blocks sign-off despite passing software checks.

## 2026-10-28 — Overnight scheduling uses durable task authority
Owner authorized autonomous implementation. OvernightBatchService stores schedule/membership in two additive tables and admits only prepared inactive PAUSED jobs; TaskRuntime/ToolExecutor remain action/retry/evidence/consent authorities. One finite batch, independent ordered jobs, 50 members and a 12-hour maximum window. WAITING preserves HITL while other explicit independent jobs may proceed; UNKNOWN pauses all admission. Timeout helper threads remain visible until they actually exit. Cancel/expiry cannot erase uncertainty or allow another batch across unresolved effects. Startup does not replay members; interrupted dispatch markers become UNKNOWN and old approvals are invalidated. Console preparation is explicitly deferred at first insertion, not paused after racing the daemon. The old JSON/CognitiveLoop runner is experimental and not production scheduling. No recurring schedule, global OS-input lease, synthesized tools or raw LLM executable plans added. Phase 18 model/device acceptance is separate.

## 2026-10-30 - Phase 18 trusted post-action completion and inference retry
Reuse the existing host completion verifier after fresh post-action capture in Desktop mode. Exactly True can stop additional input; false,unknown,exceptions,cancellation and uncertain effects cannot. Other runtime targets retain opt-in/default behavior. Transient inference may retry within a bounded global budget, with fresh observation and cancelable backoff; OS actions are never retried/replayed. Preserve model-native signed calls/original normalized arguments in history while transforming only dispatch coordinates. Isolated acceptance consent may reuse actual normal prior grants, never synthesize blanket approval. Phase18 sign-off is limited to the measured single-session scratch model/Windows scope; production enablement and Desktop-to-overnight integration remain separate.


## 2026-10-30 - Computer Use scope correction and partial native input
Owner explicitly redirected work away from business pilots to Aura Computer Use code. Keep seven domain files in reversible external archival and preserve interrupted trial evidence; do not resume those runners. Reuse the existing executor/session UNKNOWN stop boundary: native SendInput short counts stop submission without legacy replay, and the actual shared input count check raises ToolExecutionUnknown. Backend unavailability before input remains an ordinary refusal. Observation compaction favors exact distinct embedded bundles within the existing configured budget, keeps newest observations, and never assumes mutable remote URLs are identical. Desktop's one-image budget, fresh capture, consent/admission, provider configuration and overnight separation remain unchanged. New verification is software-only; historical physical acceptance hashes are not repurposed as sign-off for this patch.

## 2026-11-03 - Master-plan extension keeps existing authorities
Discovery beacons never carry or authorize transfer of credentials. Automatic
roaming uses separately stored HTTPS profiles with the same authenticated Core
identity; it is not VPN provisioning. Durable sync, TaskRuntime, ToolExecutor,
DeviceActionLifecycle and SQL EntityGraphStore remain their existing authorities.
SMS requires an exact fresh decision through the shared executor, independent
of persistent tool grants. Consent transport and Android countdown deny on
timeout; speech preview runs without recognition to avoid self-approval. No
raw-model executable planner is re-enabled for legacy tests. Dream inferences
remain tentative/provenanced, source episodes preserved. Physical latency, real
accounts, live VLM tasks and stable Vietnamese speech require distinct evidence.

## 2026-11-03 - Continuation execution boundaries
- Every Antigravity inference path is isolated from project/global hooks and
  denies CLI host modifications/commands/browser/MCP. Text has no file read
  permission; image inference can read only supplied temporary images. Tool
  proposals return to existing Aura ToolExecutor. Large prompts use NDJSON stdin
  to avoid Windows command-line truncation. Streaming is currently buffered.
- Source authoring is strict JSON data in declared source/destination scope.
  Original hashes, durable backups and exact per-call review precede changes;
  named verification command cwd must match the selected project. Relative
  budgets activate once at first dispatch and never extend on resume.
- Calendar OAuth uses desktop loopback PKCE and one-use state; refresh credentials
  reuse encrypted CredentialStore service namespaces. No automatic account login.
- Semantic dream extraction is opt-in, exact user quotes only, tentative expiry,
  bounded/cached batches, no original deletion. Nightly work defaults to AC power.
- File organization uses exclusive Windows renames, no overwrite or deletion,
  per-call review and durable undo. Background preparation reuses TaskRuntime.
- Legacy tests migrate fixed caller-authored plans and current review/recovery
  contracts. Raw executable model plans remain rejected before model invocation.

2026-11-06T08:24:10.232294+00:00: Quarantined all50 curation0204 BEFORE active training after metadata-only provenance audit found3heldout-only fixture projections. No final-test MODEL outputs consulted. Preserved raw/standard/packed sources with hashes, no deletion, no pilot intersection, no active data change. Actual packer re-staging refused, builder quarantined-file guard tested,443tests pass2CPUskips; fresh default CLI validates10000 unchanged. Future fixture lookups TRAIN-only; independent literals205onward, IDs204reserved. Evidence D:\AURA-VTuber\yuna-training\audits\curation204-quarantine-v1.json

2026-11-06T08:47:30.152764+00:00: Language-context fix:5TDDfail reproduced;13new cases,99related and456full tests pass2CPUskips. BareYuna call and compound acknowledgments inherit same-viewer language; negated indirect requests no longer switch language. Actual own waiting followerv4 gracefully stopped via its stop.request,returncode1expected; preserved snapshot. Fresh language-v5 follower waiting,sourceSHAverified,wrapper22628; training dataSHAunchanged and training remains running. Global and separate973curation feature recompilation/immutable corpus rebuild next; no final-test MODEL outputs used.

2026-11-07T08:02:35.784342+00:00: Reuse ReplyEngine.viewer_prompt_context for the native viewer prefix in training inputs. Keep legacy author_sample and complete explicit synthetic histories unchanged: existing multi-viewer fixtures require the evidence, and removing it could invalidate gold. Add only versioned derived viewer memory and native field ordering, with original raw/gold/frozen artifacts preserved. This is prefix compatibility, not a claim all synthetic history equals private runtime scoping. Evidence D:\AURA-VTuber\yuna-training\audits\runtime-viewer-profile-v1\milestone-and-training-start.json

2026-11-07T08:33:28.109498+00:00: Fullnativev28 input compiler now requires clause-level direct preference assertions and explicit current-viewer pet ownership. Negative/metalinguistic or third-party statements stay verbatim in history, not promoted to compact claims. This is a feature-only derivative of fullcuratedv25, not new gold or manual literal approval.3095oldhashreviews rebound for2884TRAIN/VALrows; TEST750storedbytes unchanged,0modelqueries. Compile+actualtrainCLI CPU verified9250nativeencodes,TRAINmax2969/VAL2496,all400activepilot exact. Frozenv11run/data/controller remain untouched; own120output replay underlatestsource required after eval. Onlyfullv28 is futurecandidate,diagnosticv26/v27 retained. Fulltrain still blocked bypendingqualitygate,2969GPUresourceproof andserialsetup.

2026-11-07T09:38:54.826444+00:00: Rootv11completeREJECTED49base/46tuned,newcrit08/51. NewCPUcohortdiagnosisproveshistorypriorityselection:385/400history vsfull6669/8500;15firstvsfull1831,VAL31/100. Nextsame400/fresh100 cohortfirst86derivedfromfullTRAIN,preserve124mandatory/group-language-ACTIONcells/68skip/familycap/gold/VAL. No newGPUtrainyet,notprovensolequalitycause. D:\AURA-VTuber\yuna-training\audits\runtime-v11-cohort-firstturn-diagnosis-v1.json

2026-11-07T10:02:06.778226+00:00: STARTEDfirstturn400-v12 fresh100usingv12a(nativefullv29).86withoutprior/314historyfromfullTRAINratio,329retained+71reviewedfirstnew,all124mandatory/all75LIVE/all48recent/exactcells68skip preserved.3selectorchecks/native500max2522;ROOTall71rechecked. SourceEnglish-productionhintfix4RED/10newcases->637YunaGPU-idlePASS0skip;full9250onlyt7375/t7875TRAINhintschange,VALTESTbytesunchanged;latestv11own120results/80requests exact. Selectedv11core46vs49/newcrit08/51 staysREJECTED. NewmodelqualityPENDING. D:\AURA-VTuber\yuna-training\audits\firstturn-v12-start-milestone.json

2026-11-07T11:09:42.593161+00:00: OWNERrequestedsegmentedtrainingforLIVE,thenhold/explaincomparison. Cooperative stop.request completed50/100,cursor200. CPUverified504optimizerstates+Torch/CUDA/PythonRNG+adapter/data/config hashes;GPUfreed609MiB/8188/1percent. No trainerfailure orcompleted100; wrapperAssertionError intentionalpartialstoponly. NoLIVE/newmodelserverstarted. NOAUTORESUMEwhilehold; resumeSPEC ONLYarchived,source/data/RNGschedule100preserved. Currentpartial50notDEVreviewed; lastv11core46vs49stillrejected;verifiedcodefixesarenotnewLIVEevidence. D:\AURA-VTuber\yuna-training\audits\firstturn-v12-owner-pause-checkpoint-verification.json

2026-11-07T12:40:31.701000+00:00: Owner switches conversation runtime to9Router; keep selected voice local and Warudo avatar preference. Use external config/key, exact listed model and API preflight before backend restart. No local GPU fallback. Local grammar unchanged; remote JSONSchema and explicit complete-plaintext compatibility retain output guards. Separate from training acceptance; do not auto resume or reuse stale controller seals.

2026-11-07T13:39:17.888780+00:00: Owner authorizes faster same-clone TTS then isolated Aura persona. Use pinned local CUDAFP32 with original clone/FX,40percent allocator cap and startup CPUfallback; existing dependencies only. Windows pipe EOF must not block CRT during DLL initialization. Clone mobile persona/text into VTuber namespace and preserve original hashes; public adapter/context modes are independent of mobile private state. Old Qwen prompt/source seals remain archival, not authorization to resume.

2026-11-07T13:51:19.943088+00:00: osu pilot is separate from conversation/TTS/mobile persona. Start with owner-selected lazer map and read-only timing targets; no fabricated game connection or accuracy. Real-time controller/clock/feedback are separate future milestones; owner logout condition applies before input.

2026-11-07T13:58:14.071635+00:00: The offline trajectory uses abstract button masks and unstacked map coordinates. Keep it separate from OS input and API/TTS; generated paths provide no score/accuracy evidence. Catmull and overlapping holds explicitly fail the bounded pilot. Actual logout remains a precondition before future game input.

2026-11-07T14:07:33.784373+00:00: Preserve unstacked default; --motion --stacking opts into modern no-mod map processing. Measured transform requires three non-collinear stacked-object anchors in desktop physical pixels, rejects >2px residual/off-client points and any client-rectangle change. Never derive active gameplay calibration from song menu size. Keep utility validation distinct from live game testing.

2026-11-07T14:12:46.898722+00:00: Owner rejects a per-song manual calibration workflow as the intended product. Treat current map parser/planner as reusable baseline, not visual intelligence. Build explicit observation/control capability, viewport-level calibration, generic request-to-map resolution and real feedback; no per-song Qwen training. Do not activate rejected screenshot-fit candidates.

2026-11-07T14:19:03.567251+00:00: Owner prefers pure visual action selection over hybrid/map following. Keep map parser as offline test reference only. Use local latest-frame capture/perception/control independently from conversation API; benchmark tail latency and actual LIVE resource contention before claims. Zero delay and understanding every screen are not promised. No per-map calibration workflow.

2026-11-07T14:29:02.525775+00:00: Use an isolated CPU vision environment and screen-only observations. Ring coverage is not note probability; ring candidates are not a complete gameplay policy. Keep cached-image timing and synthetic tests distinct from live capture/action latency and held-out game quality. Do not reuse rejected screenshot calibration or source map timing for production actions.

2026-11-07T17:45:18.803684+00:00: Reject bright-only proposals as default because sparse held-out centre recall regressed. Retain original default and optional ALT research path. Unit timing fixes do not establish live accuracy; high actual-video forecast variation forbids control acceptance. Work next on ring association, with screen-only evidence and no runtime beatmap timing.

2026-11-07T18:05:16.312224+00:00: Keep competing radial peaks with temporal IDs rather than a brightness-only winner. Expose raw and maturity/noise-guarded estimates separately. Never equate fit residual or filtered forecast variation with true hit-time accuracy; report retained coverage. An unresolved nearer peak blocks a farther stable estimate. All outputs remain action_ready false pending actual state/order/slider/spinner and timing validation.


2026-11-07T19:18:57.595627+00:00: Screen-only gameplay stays separate from metadata lookup and conversation/voice. Use three bounded CPU perception tasks for one immutable frame, joined before the next; vectorized slider radial scoring preserves all13816 replay rows. Live observations retain DXGI QPC presentation times; never restamp buffered frames. Physical execution remains explicit opt-in and unqualified until observed Guest acceptance. Public context allowlists fresh geometric state and never invents hit/combo/accuracy. A resolved song is not an automatic selection/download. Do not treat remote9Router503 as successful generation or switch models silently.


2026-11-07T19:36:19.432807+00:00: Owner requests /plan capability review and prefers using the SAME ChatGPT/Codex account instead of failing9Router. Planning only this turn; no provider/auth/code changes or game/training start. Read current state and actual backend: AIerror, CUDAFP32 TTSready, stopped, no gameworker. CodexCLI0.167.0 loginstatus confirms ChatGPT authentication, NOT same account identity or Yuna entitlement/inference. Official OpenAI docs reviewed: app-server and SIWC plan usage exist subject to integration/account/workspace/scopes and successful completed inference; no token scraping/credential reuse shortcut. Plan saved docs/YUNA_CAPABILITY_ROADMAP.md. Proposed order P0 official direct account feasibility+provider adapter+bounded20turn verification; P1 stable30min rehearsal+newWarudo model integration; P2 actualGuest osu acceptance and songUIselection; P3 mic/interrupt; P4 persistent public viewer memory and entertainment. Preserve isolated AuraVTuberpersona, mobile source/memory, currentvoice and Qwenpause50. No claim of completed liveplay or AIprovider migration. Next implementation priority is P0; current turn delivered plan only.


## 2026-11-08T01:16:48.032861+00:00 - VTuber public memory and voice isolation

Keep CPU ASR in its own pinned environment and per-recording base-Python subprocess; no persistent microphone capture or GPU model. Only the local operator view may request the browser microphone consent prompt; never auto-grant. Public viewer memory is opt-in SQLite in VTuber state, keyed by stable TikTok IDs, with four allowlisted direct claims and field provenance. Only accepted trusted connector events persist; AI completion, simulation and operator speech cannot write profiles. Editing/forgetting invalidates volatile history, queue and prepared audio. Poll/quiz votes remain bounded and source-separated; reports contain observed backend counts, not inferred real gameplay or audience reach.


## 2026-11-08 - Explicit public continuation topics and scoped visual acting

Extend the existing per-viewer JSON claims with topic without schema migration. Learn it only from an explicit first-person wish to continue a topic; clear it on explicit completion. Deterministic recall separates viewer assertions from operator edits rather than attributing edits to the viewer. Avatar acting consumes only the existing fresh scoped osu summary; speech owns facial expressions, spinner candidates may trigger one brief surprised expression with a cooldown, never score/hit/win-loss claims. Saved Warudo configuration indicates missing named lip-sync nodes and possible ARKit-to-VRM mapping mismatch; preserve source scene until current in-app behavior can be observed.


## 2026-11-08T09:23:56.303923+00:00 ? Native osu diagnosis and verified stream core
- Preserve original camera timestamps: notify SafeExecutor before perception, reject cached/stale acquisitions, keep30ms actuation/hold guards. Do not hide a measured latency tail by restamping images.
- Preserve terminal executor failure reason across an in-flight apply; native testing exposed capture_stalled being overwritten as stopped. Regression fails before the fix and passes after.
- Keep the production640px detector: a faster3-screenshot320/480px benchmark does not establish unseen-game quality.
- Capri local C# and official Neuro SDK/AIRI support independent game control and conversation adapters. No Capri source/assets copied and no public Neuro osu architecture inferred.
- Separate livestream conversation/avatar readiness from experimental autonomous osu. Actual5min Warudo+WAV10/10 passed; owner microphone, policy review and real room/audience audio remain required.


## 2026-11-08T09:45:55.640411+00:00 ? Separate native held-key jitter from command freshness
Measured137-frame native capture trace showed a new10.132ms-old image already returned while the watchdog won the notification lock against the previous32ms-old image. Source delivery gap max28.810ms plus acquisition age max15.773ms explains why a30ms hold cutoff is too tight on this desktop. Supersedes the prior same-day decision keeping both budgets at30ms: LiveWorker now chooses50ms held-key capture expiry; original-time fresh-capture notification and EVERY new cursor/key command stay limited to30ms. SafeExecutor default remains30ms for existing callers. No stale new press, cached renewal, automatic rearm or emergency/focus/geometry relaxation. Six new regressions protect the boundary;42combined tests pass. Actual240-frame gameplay with192aimmoves and repeatedZXtransitions reached frame_limit with all keys released. Full120s/7200frame bounded Guest Normal NoFail trial is the next acceptance; do not infer all-map/skin or Neuro-level ability.


## 2026-11-08T09:56:23.384861+00:00 ? Verified first complete native Guest osu pilot
The50ms interim hold budget still expired at63percent/3951frames; actual source gap reached61.799ms and acquisition age21.662ms. Production hold expiry100ms supersedes50ms, while EVERY new command and fresh-capture notification stays30ms. Full100ms trial completed6106frames to the real result, B/126591/82.09percent/29miss, NoFail only, Guest, You Are Mine Normal. Warudo+Studio open but notOBS/concurrentTTSload. Release ZX verified, exact-map title invalidation stopped the worker before results. Promoted this title binding into product adapter/CLI: play must arm an open/paused song, menus/loading refuse, changed title invalidates and releases, no auto-rearm. Single-map/skin proof only; slider/spinner remain incomplete.424related broad tests passed after final guard. Owner heard Yuna reply; actual TikTok live/policy owner review remain separate gates.

## 2026-11-09 - Measured temporal policies and bounded map preparation
Baseline learned policy and forecast20/previous-key-corruption variants remain unqualified: Normal improved34.70 to79.14percent with forecast20, but Haru30.08percent and corrupted-context11.32percent fail skill requirements. Exact future action TARGETS never become future image/context INPUTS. No hidden replay/map clock in the live policy; sealed30map test remains closed.

Use current-worker HighQoS only, restore flags, and one OS-held input lease across output folders. New actions still30ms; existing holds100ms. A transient Windows heartbeat publication lock must not sleep in the input loop; skip that heartbeat, keep direct capture/scope watchdog authority, and retry final outcome publication only after releasing input.

Public fixed-origin bounded OSZ preparation is separate from gameplay. Owner-armed sessions download serially and import through the verified installed lazer IPC only between maps. Preserve the original archive, pass an expendable copy, never execute package contents. Stop/generation/expiry/request cancellation prevents subsequent import/launch. Legacy missing-ID files require exact public canonical MD5 and a persisted byte-SHA256 alias; never override a contradictory declared positive ID. Aliases are catalog metadata only. Source/config/every-gate binding is mandatory for release; no model was promoted.


## 2026-11-09 - Natural play and unlabelled learner recovery
Owner wants skilled nonperfect play with real Great/OK/Meh/Miss judgments, not a perfect Autoplay target for every note. Aggregate native counters describe main-hitobject outcomes only; they do not establish per-circle timing or human likeness. Improve current excess misses before qualifying a natural-style controller; retain the existing quality gates.

RecoveryObservations records current causal pixels and the exact prior executor context supplied to the model, separately from the proposed and confirmed post-action executor state. Buffer within an explicit peak-RAM budget, keep original timestamps, seal after release, and retain sparse original client images across the full clock-QA span. The observation schema is deliberately unlabelled and rejected as positive expert/training data. Independent clock validation and correction-label QA must precede any training; never reclassify learner mistakes as expert actions. The first ring-clock calibration failed max8.3ms QA (actual32.15ms), so no learner labels were emitted.


## 2026-11-09 - Continued vision training, resident RAM and measured candidate
Owner requested continued Yuna vision training; preserve the distinct Qwen checkpoint50 pause. A2048sample intervention showed previous XY is not an aim shortcut (aim head does not consume extra; keyF1 changed only.4220 to.4194), so reject XY-corruption training. Use the existing sequence-consistent photometric/flip augmentation as the third full variant on the same qualified20train8validation forecast20 dataset. Do not use unqualified learner observations or open sealed test data.

Actual mmap training grew resident RAM8.29GiB and left183MiB system available. Cooperatively checkpoint at6200; resume the SAME optimizer/RNG/config through a current-process-only verified2048MiB working-set cap. Keep resource policy/source separately from frozen learning identity; restore original limits on exit. Reports are reserved exclusively, held by their created handle, and must live outside a fresh trainer output to preserve its exclusive creation. Never modify other apps or global memory settings.

The10000step run selected5400: validation2048keyF1.48485, feedback.37919, nativeHaru54.99/54miss andNormal82.03/15miss GuestNF. Keep it shadow_only: limited development evidence, quality gates/stream load/natural-style acceptance still missing. Preserve original Haru result-reader failure and Normalv1 foreground refusal. Bounded3xOCR fallback requires an actual reobservation after4xfails; Guest and stable-result rules stay. Future native audits reuse the full runtime-source contract rather than a second partial file list.


## 2026-11-10 - Gameplay evidence, native-return guard and bounded sparse teacher data
Actually inspected official Neuro video excerpts and50ms frame sequence before further app edits, excluded reaction-only clip, distinguished2019 aim/Relax from tapping and private unknown implementation. Keep learned general visual policy; diagnose aim/tap separately, no manufactured misses. Real native SendInput call can return late; recheck scope/emergency/freshness AFTER return, honestly record possible delivery then release/disarm permanently. Record max call duration, never promise100ms physical release whileWindows call itself blocks. MIDI connect is correlation, not proven cause.

Add opt-in lossless frame storage with one8MiB decoded-pixel LRU and bounded zlib/index parser; keep default NPY and every old source. Archive old complete training import closure before changing loader/trainer; old photo5400 strict revalidation confirmed. New32step compressed smoke verifies resume/resource cleanup only, never skill promotion. Sparse new teachers still require FULL native Autoplay result, original QPC sidecar, independent clock/spatial holdouts; save at most30sec across3windows, flush/exclude cross-gap history and validate actual eligible samples/phase counts. Pilot3488frames all byte exact;~210MB total/map enables expanded data within disk. AT is teacher-only, MUST turn OFF before learner. Batch navigation OCR must observe tiny labels via actual scoped crops; never guess1match from ID/artwork. Old failed batch remains stopped; new root-authorized remainder starts only after fresh scope and diagnosed fix.


## 2026-11-12 ? Source-only request and subtitle repair
Keep local viewer song resolution separate from native execution. No fabricated fallback song or automatic Guest confirmation. Name-based default difficulty is limited to one title/artist/mapper and is not a skill estimate. Unresolved choices cannot spawn. Focus loss permanently disarms without a grace period; workers never repeatedly restore focus. Captions project public performance independently of VRM/audio health; output cannot persist operator settings. All repairs remain source-only until the owner requests deployment; no game/LIVE run in this audit.


## 2026-11-12 - Offline training completion and durable recovery
Treat worker publication failures separately from completed training. Reuse the
existing 10000-step checkpoint/evaluation only after archived source, stage hashes,
checkpoint/bundle and metric bindings agree. Windows atomic progress replacement
retries are bounded and keep the old complete file. Preserve incomplete stage and
pre-checkpoint directories as attempts; never weaken source identity to resume.
Select offline candidates separately from production promotion; do not infer game
accuracy, natural judgments or Galaxy pass from F1. Recovered old evaluations retain
their original timestamp and cannot create a fresh training reaction. Controller
may evolve while strict frozen training source stays unchanged. No game or app
restart/deployment in this code/offline task; original master plan remains open.


## 2026-11-12 - Approved learning controls, offline only
Compare checkpoints on identical frozen validation samples/evaluator. Different
training bundles require the same cohort/causal/pixel contract and hash-bound
original bundle proof that common evaluation maps were never train maps. Preserve
old source archives; verify each checkpoint against its own training source.
Tradeoffs/regressions are explicit, not automatic promotions. Actual candidate9200
is worse than previousphoto5400 on shared512-sample validation; keep default unchanged.
Adaptive jobs have new plan/source identity, train-only focus sampling, per-round
durable curriculum and bounded plateau stop. Reuse exact preprocessed bundle hash
when the input fingerprint is unchanged. Export selected candidate as shadow_only.
Difficulty history accepts only verified managed results, exact model/map and
deduped run IDs; explicit viewer choices survive model changes. Only automatic
pending choices are recalculated. Selection/rollback are owner-only and idle-only;
unqualified input requires explicit180s/21600frame research. Exact selected model
SHA is rechecked inside loader, before ORT/input. All release/source guards stay.
No game/input/capture/app restart/deployment or Qwen resume in this task.


## 2026-11-13 - Owner-authorized Studio deployment
Applied reviewed learning UI/backend and rebuilt native host, preserving owner
settings and original app backup. Use desktop-only compact operator layout; the
separate LIVE renderer retains avatar/captions. Explicit app-server patch allowlist
now includes installed0.167.2; unknown versions and all existing transport/tool
isolation guards remain unchanged. Verified actual inference warm-up plus native
read-only DOM/render QA; no game/train/broadcast or policy approval. New owner
authorization supersedes the previous source-only deployment deferral for this
update only. Full native skill/Galaxy acceptance remains pending.
