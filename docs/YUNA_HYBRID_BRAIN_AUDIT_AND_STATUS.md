# Yuna Hybrid Brain — Audit & Implementation Status

**Timestamp**: `2026-12-07 07:35 +07:00`  
**Status**: **COMPLETE & LIVE-VERIFIED (Phases 0–7)**  
**Primary Brain**: Google Antigravity CLI (`agy.exe acp --stdio --sandbox --disable-telemetry`, v`1.5.21`)  
**Workspace**: `D:\YUNA\Yuna-VTuber` (isolated from coding sessions & sibling `D:\YUNA-VTuber` Python repo)

---

## 1. Phase 0 Audit Summary

| Audit Item | Verified Finding |
|---|---|
| **Installed AGY Version** | `1.5.21` (`Antigravity ACP Server 1.5.21`) at `C:\Users\Hoan Thien\AppData\Local\agy\bin\agy.exe` |
| **ACP Protocol & Capabilities** | `protocolVersion: 1`, `loadSession: true`, `promptCapabilities: {image: true, audio: false, embeddedContext: true}`, `sessionCapabilities: {resume, close, load, list, additionalDirectories}` |
| **Authentication Reuse** | Reuses authenticated AGY CLI login natively (`20` models via `agy models`, zero OAuth token extraction or Gemini API substitution) |
| **Session Persistence** | Verified `session/new` → `session/close` → `session/load` / `session/resume` across fresh subprocesses; `session/list` returns machine-wide sessions with mixed Windows `/` & `\`, mitigated via SQLite `yuna_acp_sessions` ownership + path normalization |
| **Workspace Rules** | `GEMINI.md` + `.agents/rules/*.md` (`trigger: always_on`, `< 8 KB` combined) load automatically in `agy acp`; dedicated `Yuna-VTuber/AGENTS.md` + `GEMINI.md` neutralize parent `D:\YUNA\AGENTS.md` coding instructions |
| **Windows Subprocess** | Runs cleanly over UTF-8 NDJSON stdio with `CREATE_NO_WINDOW` and Win32 `JobObject` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`) preventing orphan processes |
| **Security & Permissions** | Never passes `--dangerously-skip-permissions`; advertises `fs: false, terminal: false`; hard-denies all unsolicited `session/request_permission` / server tool requests (`-32000`) |

---

## 2. Implemented Architecture (Phases 1–7)

1. **Phase 1 — Dedicated Yuna Workspace (`D:\YUNA\Yuna-VTuber`)**:
   - `GEMINI.md` (`2,368 B`), `AGENTS.md` (`1,002 B`), `.agents/rules/01-persona-voice.md` (`1,357 B`), `02-action-protocol.md` (`1,247 B`), `03-safety-and-memory.md` (`1,197 B`), and `persona/{identity,vtuber-behavior,memory-policy,safety-rules}.md`.
   - Total `always_on` rules `3,801 B` (`< 8 KB` / well under `24 KB` file cap).
2. **Phase 2 — Rust ACP Bridge & Session Persistence (`rust/yuna-acp` + `rust/yuna-transport`)**:
   - `yuna-acp`: `acp_protocol.rs` (including dual camelCase/snake_case `AgentCapabilities` deserialization for `agy 1.5.21`), `win_job.rs`, `observability.rs` (`AcpMetrics`), `agy_bridge.rs`, `session_manager.rs` (`AcpSessionStore` on SQLite WAL).
   - `yuna-transport`: `acp_provider.rs` (`AgyAcpProvider` implementing `Provider`), `hybrid_routes.rs` (`/api/acp/*`), and `bin/yuna_launcher.rs` defaulting to `BrainMode::CloudAcp` (`0` local LLM launched at startup; `--local-llm` opt-in).
3. **Phase 3 — Deterministic Tool Router, Warudo & osu! Game Engine (`rust/yuna-agent`, `rust/yuna-world`)**:
   - `yuna-agent::tool_router`: `[YUNA_ACTION]...[/YUNA_ACTION]` parser, `ToolPolicy` + `AutonomyLevel` (`L0..L4`) + `KillSwitch` gating, bounded `ToolAuditLog`, dangerous `osu.arm`/`osu.tap` non-auto-approval.
   - `yuna-world::warudo_bridge`: 8 expression presets, `/VMC/Ext/Anim/Trigger`, iFacialMocap lip-sync, offline-safe fallback.
   - `yuna-world::game_engine`: `osu_state.rs`, `osu_input.rs` (`OsuTimingPlanner`, `OsuInputGuard`, `OsuKeyController` disarmed by default, `<= 30 ms` frame age, unconditional `release_all()` on unfocus/window-loss/kill-switch/`Drop`), and `event_summarizer.rs` (cooldown-limited high-level events, zero raw frames sent to cloud).
4. **Phase 4 — Independent SQLite Persistent Memory (`rust/yuna-memory::manager` + `conversation_manager.rs`)**:
   - `MemoryManager` unifying working memory (`CoreMemoryStore` + `yuna_working_memory`), conversation history (`yuna_conversation_history`), episodic memory (`yuna_episodes_log` + `SecretSanitizer`), semantic graph (`TemporalGraphStore`), and session summaries (`yuna_session_summaries` + `DiaryStore`).
5. **Phase 5 — Voice Pipeline & Studio Telemetry (`rust/yuna-voice::voice_engine`, `web-studio/`)**:
   - `VoiceEngine` with `ClauseSegmenter`, 50 Hz RMS lip-sync, PAD-to-Warudo mood mapping, and immediate barge-in (`PlaybackCancel` + ACP `session/cancel`).
   - PRISMA v3.0 Studio Hybrid Brain Telemetry strip (`Antigravity ACP` status/model/session + `Local LLM` `Unloaded · 0 MB VRAM` + `Stop / Barge-In` control).
6. **Phase 6 — Optional On-Demand Local LLM (`resource_manager.rs`, `local_inference.rs`)**:
   - Starts `LocalLlmState::Unloaded` at boot (`0` VRAM); checks RAM/VRAM budget before load, locks via RAII `LocalInferenceLease` while active, reaps on idle timeout, and verifies GPU VRAM release.

---

## 3. Verification Evidence

- **Clippy**: `cargo clippy --locked --offline --workspace --all-targets -- -D warnings` → **`0` warnings** across all 11 workspace crates.
- **Rust Tests**: `cargo test --locked --offline --workspace --quiet` → **`196` passed, `0` failed, `5` ignored** (manual hardware benchmarks).
- **Web Studio**: `pnpm --dir D:\YUNA\web-studio test` → **`16/16` passed** (`3` suites); `pnpm --dir D:\YUNA\web-studio run build` → clean production bundle (`dist/`).
- **Live End-to-End Against Real `agy.exe acp`**:
  - Confirmed `GET /api/local-llm/status` = `"unloaded"` and `0` `llama-server.exe` / `yuna_llm.exe` processes running.
  - Turn 1 (`POST /api/chat`) created session `ae325657-92cd-4f2a-97c3-5ff0d289c817`, responded naturally in Vietnamese (`em`/`anh`), emitted `[YUNA_ACTION]` memory remember intent (`episodes: 1`, `conversation_turns: 2`), `permission_denials: 0`.
  - Restarted `yuna-transport.exe` with the same SQLite DB; `POST /api/acp/session/resume` restored exact session `ae325657-92cd-4f2a-97c3-5ff0d289c817`, and Turn 2 recalled `PRISMA-707`.
  - Verified `POST /api/tools/route` (`warudo.expression` → `200`, `osu.arm` → `403`), `POST /api/game/osu/event` → `200`, `POST /api/voice/barge-in` → `200`, and `0` lingering processes after shutdown.
- **Visual Verification (Chrome CDP)**:
  - `web-studio/screenshots/studio_hybrid_brain.png` (`1440x900`, `0` console errors, Hybrid Brain Telemetry visible)
  - `web-studio/screenshots/stage_hybrid_brain.png` (`720x1080`, `0` console errors, `rgba(0, 0, 0, 0)` transparent 2.5D stage)
