# Yuna Rust-First Integration Map & Ownership Matrix

Last updated: 2026-12-01

## 1. Unified Runnable Entry Point

Run Yuna Rust-first through a single entry point (`scripts/run_yuna_rust.py`) backed by `yuna-transport.exe`:

```powershell
# Recommended Hybrid Production Candidate:
# Native Rust Brain + Memory + Chat + Health + Mood + 34 bridged Android/Agent routes on FastAPI (port 8000)
python -m scripts.run_yuna_rust --mode hybrid --port 8012 --upstream-port 8000 `
  --provider local --local-port 8088 --local-model qwen3-4b `
  --prompts-dir prompts --memory-db data/memory.db --token <TOKEN>

# Standalone Native Rust (no FastAPI required for everyday chat):
python -m scripts.run_yuna_rust --mode native --port 8012 `
  --provider gemini --gemini-model gemini-2.5-flash `
  --fallback-port 8088 --fallback-model qwen3-4b --prompts-dir prompts --token <TOKEN>
```

## 2. Live Subsystem Ownership (Rust Native vs Python)

| Subsystem / Route | Owner Today | Details |
|---|---|---|
| HTTP & WebSocket transport, auth, timeouts, cancellation, concurrency bounds | **Rust (`yuna-transport`)** | Axum + Tokio, session supersession, backpressure |
| `POST /api/chat`, `GET /api/chat/stream` | **Rust (`yuna-transport` + `yuna-brain`)** | Local OpenAI-compatible, Gemini, Groq, and Local Failover share ONE composed Brain prompt |
| `GET /api/health`, `GET /api/ready` | **Rust (`yuna-transport`)** | Bounded independent probe capacity, model `/health` + fallback readiness |
| `GET/POST /api/brain/mood`, `GET /api/brain/runtime` | **Rust (`yuna-transport` + `yuna-brain`)** | Explicit `MoodTracker` state and live runtime ownership inspection |
| Static personality assets (`system.md`, `personality.md`) | **Rust (`yuna-brain`)** | Editable Markdown assets loaded at startup (64 KiB cap) |
| Configured per-turn Persona (`pronoun_style`, `brainrot`/`humor` ceilings, context modes, addressing rules) | **Rust (`yuna-brain::persona`)** | 100% Python-oracle parity across all providers |
| Explicit Mood hints (`happy`, `curious`, `focused`, `teasing`, `sleepy`, `neutral`) | **Rust (`yuna-brain::mood`)** | Appends `ACCURACY` invariant clause |
| Character Consistency Anchor (`WHO YOU ARE` after 6 / 20 msgs) | **Rust (`yuna-brain::consistency`)** | Prevents robotic/formal drift and self-contradiction |
| Response Style (`RESPONSE STYLE` + opener variety + corporate filler stripper) | **Rust (`yuna-brain::style`)** | Protects fenced & inline code blocks, per-session opener ring |
| Persona Reply Validator (coarse pronouns, vocative/self guards, quotes, emoji collapse, address thinning) | **Rust (`yuna-brain::validator`)** | Runs after `style()` in exact Python order |
| Current Time (`CURRENT TIME`) & Foreground App (`CURRENT APP`) | **Rust (`yuna-brain::composer`)** | Zero-dep civil clock + Android `context.app`/`screen_note` |
| Episodic Memory Recall (`MEMORY`), Transcript Read/Write, Consolidation & Decay | **Rust (`yuna-memory` SQLx)** | FTS5 + vector hybrid recall (<3 ms), atomic pair writes, `consolidation.rs` dedup/decay/prune |
| Native Agent & Tool Execution (`/api/agent/tools*`, `/api/agent/tasks*`) | **Rust (`yuna-agent` + `yuna-transport`)** | 5-gate `ToolPolicy`, SHA-256 fingerprints, durable SQLite `TaskRuntime`, scoped one-use approvals, startup recovery (never auto-approves sensitive steps), postcondition verification, jailed builtins (`YUNA_AGENT_ENABLED=1`) |
| Autonomy Outbox, Scheduler, Goal Continuity & Reflection | **Rust (`yuna-autonomy` SQLx)** | Durable outbox, leased scheduler, cooldown transactions, `planner.rs` goal checkpoints & reflection store |
| Voice Capture, Playback, Continuous Duplex & Echo Suppression | **Rust (`yuna-voice`)** | CPAL/WASAPI, PCM16, MP3, `duplex.rs` reference-envelope echo gate & 40 ms barge-in (pending physical mic/speaker soak) |
| World / Warudo Expressions & Lip-Sync Scene Controller | **Rust (`yuna-world`)** | `vmc.rs` + `warudo.rs` + `scene.rs` coordinated VMC OSC & iFacialMocap controller (pending live Warudo scene run) |
| Identity Normalization (`Yuna`) | **Rust (`yuna-brain`)** | Opt-in `YUNA_BRAIN_IDENTITY=Yuna` (default preserves legacy `Aura` oracle parity) |
| Android 34 Compatibility Endpoints (Settings, Providers, Sync, Memory Writes, Notifications, Screen Upload, Device Accessibility Poll) | **Python FastAPI (bridged via `YUNA_TRANSPORT_HYBRID=1`)** | Mounted seamlessly on the same Rust listener for zero-downtime cutover |

## 3. Overlap Audit: Migration Branch (`codex/rust-brain-persona`) vs Owner Dirty Tree (`D:\YUNA`)

Out of **190 files** modified on the migration branch and **1,247 dirty files** in `D:\YUNA`:
- **161 files have ZERO conflict** and can merge cleanly.
- **29 overlapping files** fall into three exact buckets:

### Bucket A — Adopt Migration Branch Directly (10 files: identical or newer workspace/foundation)
- `.gitignore`, `Cargo.toml`, `Cargo.lock`, `.github/workflows/rust-foundation.yml`
- `brain/streaming.py`, `core/sync/invocation_ledger.py`, `core/sync/models.py`, `core/temporal.py`
- `scripts/benchmark_native_foundation.py`, `tests/test_native_foundation.py`

### Bucket B — Small Surgical Opt-in Hooks (12 files: 1–20 line additive hooks)
- `brain/providers/base.py`, `brain/router.py`, `core/config.py`, `core/observations.py`
- `avatar/controller.py`, `launcher/services.py`, `tools/executor.py`
- `daemon/supervisor.py`, `server/runtime.py`
- `android/app/src/main/java/com/aura/companion/data/remote/AuraApi.kt`
- `android/app/src/test/java/com/aura/companion/ui/chat/ChatViewModelTest.kt`
- `android/app/src/test/resources/live/settings.json`

### Bucket C — Careful 3-Way Merge Required (7 files: owner has major features alongside migration hooks)
- `agent/task_runtime.py` (owner +1,687/-216 vs migration scoped durable approval fix +15/-15)
- `android/app/src/main/java/com/aura/companion/data/AuraRepository.kt` (owner +673/-642 vs migration durable notification lease +40)
- `android/app/src/main/java/com/aura/companion/data/remote/Dto.kt` (owner +127 vs migration notification DTOs +14)
- `brain/conversation.py` (owner +232/-77 vs migration structured prompt +21/-10)
- `memory/semantic.py` (owner +65/-20 vs migration SQLx hybrid reader hook +69/-1)
- `tests/test_phase5b7_interactive_human.py`, `tests/test_phase5c_agent_runtime.py`

**Recommended merge order**:
1. Commit or stash the owner's current work in `D:\YUNA` onto a dedicated checkpoint branch (`owner/unified-pre-rust-merge`).
2. Merge `codex/rust-brain-persona` (with this unified Brain + Hybrid runtime commit) into an integration branch, taking Bucket A verbatim, re-applying Bucket B hooks, and 3-way merging only the 7 Bucket C files.
3. Run `scripts/run_yuna_rust.py --mode hybrid` against FastAPI + local Qwen3/Gemini to cut over traffic progressively without downtime.
