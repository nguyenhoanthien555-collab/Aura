# YUNA Audit & Inventory (Phase 0 Audit)

**Audit Date**: 2026-11-22  
**Auditor**: Antigravity Autonomous Agent  
**Authoritative Input Plan**: `c:\Users\Hoan Thien\Downloads\YUNA_ARGON_AGY_PANGOLIN_UNIFIED_PLAN.md`  

---

## 1. YUNA Repository Architecture (`d:\YUNA`)

### 1.1. Android Client Package
- **Root Path**: `d:\YUNA\android\app\src\main\java\com\aura\companion`
- **Application ID / Package**: `com.aura.companion` (`AuraApplication.kt`, `MainActivity.kt`)
- **Key Subpackages**:
  - `data/remote`: `AuraApi.kt`, `ApiFactory.kt`, `AuraStreamClient.kt`, `SyncDto.kt`, `Dto.kt`, `ControlDto.kt`, `ChatGPTWebClient.kt`
  - `data/settings`: `SettingsStore.kt`, `SettingsProvider.kt`, `DeviceSettings.kt`
  - `data/local`: `LocalLlmManager.kt`, `DeviceTelemetry.kt`
  - `sync`: `SyncClient.kt`, `EventInbox.kt`, `EventOutbox.kt`, `CursorStore.kt`, `CanonicalJson.kt`, `ForegroundSyncService.kt`
  - `ui/hub`: `HubScreen.kt`, `HubViewModel.kt`, `ConnectionSection.kt`, `ModelsSection.kt`
  - `ui/chat`: `ChatScreen.kt`, `ChatViewModel.kt`, `ChatComponents.kt`
  - `ui/settings`: `SettingsScreen.kt`, `SettingsViewModel.kt`
  - `voice`: `AuraVoiceManager.kt`
  - `accessibility`: `AuraAccessibilityService.kt`, `AuraActionExecutor.kt`

### 1.2. Server Routes & Backend (`d:\YUNA\server`)
- **FastAPI Framework**: `server/main.py` (version 0.2.0, lifespan management, LAN discovery, companion maintenance)
- **Active Routes**:
  - `server/routes/health.py`: `/api/health` (authenticated), `/api/ready` (readiness probe)
  - `server/routes/sync.py`: `/api/sync/identity`, `/api/sync/register`, `/api/sync/events/push`, `/api/sync/events/pull`, `/api/sync/events/ack`, `/api/sync/status`, `/api/sync/conflicts`
  - `server/routes/device.py`: `/api/device/poll`, `/api/device/results`, `/api/device/invoke`
  - `server/routes/capabilities.py`: `/api/capabilities`, `/api/capabilities/gap`, `/api/capabilities/synthesize`
  - `server/routes/chat.py` & `ws_chat.py`: `/api/chat`, `/api/chat/stream` (WebSocket)
  - `server/routes/settings.py`: `/api/settings`
  - `server/routes/computer_use_mcp.py` & `mcp.py`: `/api/mcp/computer_use` (25 standard tools)

### 1.3. Native Rust Crates (11 Crates in `d:\YUNA\rust`)
1. `rust/builtins-rs`: Session stats & duration formatting
2. `rust/sync-rs`: Canonical deterministic JSON & SHA-256 payload hashing
3. `rust/duplex-rs`: Streaming audio VAD (RMS dBFS + ZCR) & thread-safe `AudioRingBuffer`
4. `rust/semantic-rs`: SIMD AVX/SSE cosine similarity, float32 codec, Top-K KNN search
5. `rust/coordinates-rs`: Physical and normalized screen coordinate transforms
6. `rust/mobile-rs`: Android JNI NDK library for companion sync and audio energy
7. `rust/tts-rs`: Edge-TTS audio player construction and pitch/volume arithmetic
8. `rust/ids-rs`: SplitMix64 atomic PRNG for 16-hex character ID minting
9. `rust/vision-rs`: 64-bit pHash, Hamming distance (POPCNT), IoU, Sobel edge affordance segmentation
10. `rust/streaming-rs`: Zero-latency token streaming sentence aggregator & markdown code fence machine
11. `rust/temporal-rs`: Timezone canonicalization and fast ISO timestamp parsing

### 1.4. P4 Distributed Sync Implementation
- **Core Engine**: `core/sync/engine.py`
- **Inbox / Outbox**: `core/sync/inbox.py`, `core/sync/outbox.py`
- **Conflict Management**: `core/sync/conflict.py` (quarantined conflict resolution)
- **Event Log & Models**: `core/sync/event_log.py`, `core/sync/models.py` (`SyncEvent`, `SyncNode`, `SyncNodeType`, `SyncState`)
- **Database / Schema**: `memory/sqlite.py` (`SyncEventRecord`, `SyncCursorRecord`, `SyncNodeRecord`, `SyncConflictRecord`)

---

## 2. ARGON-Share-Client Inventory (`E:\ARGON-Share-Client`)

- **Root Directory**: `E:\ARGON-Share-Client`
- **Key Components**:
  - `Start_Argon.bat`
  - `HUONG_DAN_CHO_KHACH_HANG.md`
  - `HYDROGEN-MIGRATION-PLAN.md` (Plan 2)
  - `argon_mcp/gemini-web-to-agy/`:
    - `src/argon_mcp_server.py`: Local MCP server bridging to Gemini Web session
    - `src/login_gemini.py`: Playwright / Chrome browser login
    - `src/account_store.py`: Multi-account DPAPI credential storage
    - `src/launcher.py`: System tray / Antigravity MCP registration
    - `src/local_web.py`: Web dashboard (port 4988)
    - `src/runtime_store.py`: SQLite task queue and history
    - `bin/gemini-api.exe`: Precompiled bridge binary (22MB)
    - `accounts/`, `.cookies/`, `.gemini_profiles/`: Windows-local browser sessions and DPAPI encrypted data

---

## 3. Google Antigravity & AI Upstream Audit

- **PC Local Antigravity CLI (`agy.exe`)**:
  - Found at: `C:\Users\Hoan Thien\.gemini\bin\agy.exe` (Version 1.5.9).
  - Wired into: `brain/providers/antigravity.py` and `brain/providers/antigravity_inference.py`.
  - Operational mode: Runs on local Windows host (`agy_pc`). Requires PC to be turned ON and user session active.
- **Managed Antigravity Agent Cloud (`agy_managed_cloud`)**:
  - Status: **BLOCKED: Missing server-side Managed Interactions API credentials / cloud deployment endpoint**.
  - Feasibility Note: When PC is turned off, an Android phone cannot call local `agy.exe`. Direct token extraction via QR was rightfully rejected in the Unified Plan due to Windows DPAPI / security constraints.
- **Gemini 4 Hydrogen Gateway (`gemini_hydrogen_cloud`)**:
  - Status: Cloudflare Worker TypeScript architecture planned in `services/yuna-gateway/`. Upstream uses Gemini Developer API with model `gemini-4-hydrogen`.
  - Policy Enforcement: Must only be used when `HYBRID_WITH_CONSENT` is explicitly activated by user. Never label Hydrogen responses as "Antigravity".

---

## 4. Discrepancies & Adjustments (Unified Plan vs Codebase)

1. **Sync Endpoints**:
   - Plan specifies: `/api/sync/push`, `/api/sync/pull`, `/api/sync/ack`.
   - Existing codebase has: `/api/sync/events/push`, `/api/sync/events/pull`, `/api/sync/events/ack`.
   - **Resolution**: Add explicit alias routes `/api/sync/push`, `/api/sync/pull`, `/api/sync/ack` in `server/routes/sync.py` to ensure 100% backward compatibility and plan conformity.
2. **Health Check Endpoint**:
   - Plan specifies: `GET /healthz`.
   - Existing codebase has: `GET /api/health`, `GET /api/ready`, `GET /`.
   - **Resolution**: Add `GET /healthz` endpoint on FastAPI root in `server/main.py`.
3. **Device Capabilities Endpoint**:
   - Plan specifies: `GET /api/device/capabilities`.
   - Existing codebase has: `GET /api/capabilities` (inventory) and `server/routes/device.py` (invocations).
   - **Resolution**: Expose `GET /api/device/capabilities` returning host instance id, server version, capabilities list, and last sync sequence.
4. **QR Code Pairing**:
   - Old plan proposed extracting Chrome cookies / DPAPI tokens via QR.
   - Unified plan strictly mandates **Device Pairing Invitation QR** (`yuna-pair-v1`) with ephemeral challenges and public key fingerprints. No Google tokens or DPAPI secrets are transferred.
