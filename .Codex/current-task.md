# Current Task — Streamlined Yuna Studio — 2026-12-14 23:09

- Completed the two-tab Vietnamese operator UI. Sân khấu puts the avatar, expression pad and stage controls first. The osu! tab pairs song search with the queue and results. See [operator guide](../docs/YUNA_VTUBER_STUDIO.md).
- Verified the production build, 52 Vitest cases, 216 Python avatar and input tests, isolated Chrome interactions, 11 viewport widths, 2.5D and VRM stages, and failover.
- No real broadcast, camera hardware or game control used. Local osu! preflight reported a Bancho session or saved login. Guest/offline is required for live gameplay. No credentials, game settings or memory records were changed.

# Current Task — osu!lazer offline gameplay — 2026-12-14 22:51

- Completed beatmap matching, takeover timing, live movement and tap ordering, pause/seek/exit handling and Studio score display. See [operator instructions](../docs/YUNA_VTUBER_STUDIO.md).
- Verified 57 world library tests, 9 transport osu tests, local replay benchmark, 190 Python input tests, 49 Vitest tests, Studio build, transport release build, and Chrome checks against the isolated release server with mocked score reports.
- Pending field validation only. No physical gameplay, score, audio or hardware latency measurement. With no tosu, arm at selection before starting the map and keep the intro. One old cached file remains unavailable.

# Current Task — Yuna VTuber controls and live stage continuity — 2026-12-14 22:19

- Implemented the Studio expression pad (Alt+1..5 and Alt+0), authenticated cue relay, live kill/reset and speech interruption. Both renderers share speech playback and automatic reactions. 2.5D supports independent eyes. VRM output falls back to 2.5D on WebGL or model failure.
- Go Live and manual stage launch share the saved configuration. See [Vietnamese operator guide](../docs/YUNA_VTUBER_STUDIO.md).
- Verified 49 Vitest, 12 Rust wave2 integration tests, 26 Python avatar tests, production Studio build and offline Rust release build. Chrome checks on the isolated release binary covered live cues, speech interruption, kill/reset, stage fallback and stored settings.
- Remaining coverage includes physical webcam, real TTS timing, full Go Live with osu! and capture inside OBS or TikTok. No external broadcast was started.

# Current Task — Multi-Signal Landmark+Blendshape Face Tracker Precision & Real-Degree Telemetry — COMPLETE & VERIFIED (2026-12-14 09:26)

- **Diagnosed Accuracy Issues**:
  - `extractHeadPoseFromMatrix` did not orthonormalize MediaPipe 4×4 rotation columns or account for camera distance `tz`; `roll` sign was inverted in both mirror and direct modes; `OneEuroFilter` ran on normalized clipped values with wall-clock `Date.now()`; Studio HUD multiplied clipped `[-1, 1]` values by hardcoded `* 38 / * 28 / * 30` instead of reporting true physical angles.
  - Mouth/blink/gaze relied on raw blendshapes only (`jawOpen` phantom drift when lips were shut, `eyeLookDown` leakage into `eyeBlink`, no iris landmark fusion, uncalibrated resting smile/blink/jaw offsets, `320×180` stretched mesh overlay on `640×480` camera, immediate mid-pose freeze on face loss).
- **Fixes Implemented**:
  - **Types ([yuna.ts](../web-studio/src/types/yuna.ts))**: Extended `TrackingCalibration` with optional neutral baselines (`blinkLeft/Right`, `jawOpen`, `smile`, `gazeX/Y`, `earLeft/Right`) and added `TrackingTelemetry`.
  - **Pose Math, Landmark Fusion & Median Calibration ([faceTracking.ts](../web-studio/src/utils/faceTracking.ts), [faceTracking.test.ts](../web-studio/src/utils/faceTracking.test.ts))**: Added column orthonormalization, depth-invariant `#168/#1/#33/#263` face center (+ `tz`-scaled fallback), corrected `rollSign = mirror ? 1 : -1`, raw-radian filtering before `headSensitivity`, true `yawDeg/pitchDeg/rollDeg` telemetry, `mouthClose` + `#13/#14` inner-lip gap zeroing (`< 0.018 -> 0`), `eyeLookDown` blink compensation + geometric EAR (`33,133,159,145,158,153` / `362,263,386,374,385,380`) + deadzone (`< 0.08 -> 0`), `#468/#473` iris gaze fusion (ignoring winking closed eyes), baseline-subtracted smile with deadzone, and outlier-resistant `computeMedianCalibration`.
  - **Runtime & UI ([useFaceTracking.tsx](../web-studio/src/hooks/useFaceTracking.tsx), [CameraTrackerPanel.tsx](../web-studio/src/components/CameraTrackerPanel.tsx))**: Monotonic `performance.now()` filter timestamps (`frame.ts = Date.now()`), `500ms` settle + 10-frame median auto-calibration, instant + 6-frame median manual **`Căn Giữa`** (`Đã căn giữa` flash), **`ĐANG CĂN CHUẨN...`** badge, true degree HUD, `overlay.width/height` synced 1:1 to `video.videoWidth/Height` with aqua iris dots, and `180ms` hold + `400ms` graceful neutral decay on face loss.
- **Verified**:
  - `pnpm --dir D:\YUNA\web-studio test -- --run`: `38/38` passed (`faceTracking.test.ts` 10, `rig25d.test.ts` 7, `lipSync.test.ts` 5, `client.test.ts` 16).
  - `pnpm --dir D:\YUNA\web-studio run build`: clean (`tsc -b && vite build`, `431ms`, live-served immediately by running `yuna-transport.exe` on `:8012`).
  - **Chrome CDP Audit**: `draw_to_raf_ratio = 1.0` (`55 draws / 55 rAF`), `overflow_x = false`, `stage_fps_value = "60"`, smooth mouth diffs (`[4.085, 6.851, 8.236, 7.352, 10.774, 10.413, 8.943]`), `stage_3d.trackingActive = "true"` (`47.42%` `a=0`), `0` console errors / exceptions ([studio_camera_tracking.png](../web-studio/screenshots/studio_camera_tracking.png), [stage_tracking_2d.png](../web-studio/screenshots/stage_tracking_2d.png)).
  - **Real Hardware Webcam Check**: Auto-selected `Integrated Camera (30c9:0042)` (`640×480`, `mean=111.66`, `maxLum=245`, `hasBlackWarning=false`, `hasErrorBanner=false`, `trackingLive=true`; `faceLocked=false` only because no user sat in front of the camera during automated check).

---

# Previous Task — Full-Frame 2.5D Rig Reconstruction, Live2D Anime Mouth & Centered 3D Framing — COMPLETE & VERIFIED (2026-12-14 08:36)

- **Visual Defects Caught by Full-Frame Audit**:
  - **2.5D hair/headphone/neck seams**: Legacy `hair_back.png` left a giant U-hole and exposed transparent gaps at `±12°` tilt; `body_neck.png` lost cool-grey metallic headphone bevel highlights `(67, 70, 87)` to `is_purple` and carried slight neck stripes/notches; `head_clean.png` inherited 1px jaw whiskers, comb slashes, and dark headphone-rim slivers.
  - **Blurry mouth crossfade & eye-mask/blink artifacts**: Crossfading `mouth_mid.png`/`mouth_open.png` produced double-outline blur; grayscale L-mode `eye_mask_left/right.png` (`alpha=255` everywhere) bypassed `destination-in` clipping; partial-blink skin overlay and iris scaling produced double-eyelash/crescent artifacts.
  - **Off-center 3D VRM portrait framing**: Cumulative yaw + `leanX` pushed Yuna's face toward the viewport edge in `720×1080` portrait mode.
- **Fixes Implemented**:
  - **Pristine 3-Layer 2.5D Rig ([body_neck.png](../web-studio/public/avatar-2d/rig/body_neck.png), [hair_back.png](../web-studio/public/avatar-2d/rig/hair_back.png), [head_clean.png](../web-studio/public/avatar-2d/rig/head_clean.png))**: Rebuilt from `idle.png` with protected cool-grey headphone bevels + interior hole close + Gaussian-smoothed barcode-free extended neck (`x=338..425`), harmonically inpainted mouthless `head_clean.png` (whisker/comb/rim clean), and a continuous anime-outlined bob-hair `hair_back.png` curtain (`y_bot=562+4*t²`, face-zone excluded, `0` interior holes at `±12°` tilt).
  - **Continuous 60 FPS Live2D Bezier Mouth, Crisp 2-State Blink & Synced Rig ([Yuna2DAvatar.tsx](../web-studio/src/components/Yuna2DAvatar.tsx), [rig25d.ts](../web-studio/src/utils/rig25d.ts), [rig25d.test.ts](../web-studio/src/utils/rig25d.test.ts))**: Replaced PNG oval mouth blend with C0-continuous `drawAnimeMouth()`, added `createAlphaMaskCanvas()` for true RGBA iris clipping, switched to crisp 2-state anime blink (`smoothBlink >= 0.45`), synchronized `1.0×` `bodyOffsetX/Y`, coupled `hair_back` lag (`0.5× X`, `0.45× deg`), removed asymmetric `skewY25d`, and tightened anatomical bounds (`rollDeg ±12.5°`, `bodyRollDeg ±5.2°`, `hairLagX ±4.5px`, `hairLagDeg ±3.0°`, `bodyOffsetX ±36px`, `bodyOffsetY ±18px`).
  - **Centered 3D VRM Framing ([vrmLookDev.ts](../web-studio/src/utils/vrmLookDev.ts))**: Balanced `applyTrackedVrmPose` (`leanX * 0.042`, `leanY * 0.025`, toned head/neck/chest/spine gains) so Yuna stays centered inside the `720×1080` portrait stage.
- **Verified**:
  - `rebuild_rig_layers.py`: `Tilt L (-12deg)` interior holes `0`, `Tilt R (+12deg)` interior holes `0`.
  - `pnpm --dir D:\YUNA\web-studio test -- --run`: `35/35` passed; `pnpm --dir D:\YUNA\web-studio run build`: clean (`tsc -b && vite build`, `4.61s`).
  - **Chrome CDP Full-Frame Audit**: `draw_to_raf_ratio = 1.0` (`58 draws / 58 rAF` in `1.0s`), `overflow_x = false`, `stage_fps_value = "60"`, smooth continuous mouth diffs (`[2.594, 5.117, 8.101, 8.403, 2.717, 11.328, 9.835]`), `stage_3d.trackingActive = "true"` (`47.42%` `a=0`), `right_zero_alpha_pct = 41.48%`, `left_zero_alpha_pct = 42.42%`, `0` console errors / exceptions ([stage_tracking_2d.png](../web-studio/screenshots/stage_tracking_2d.png), [stage_tracking_2d_right.png](../web-studio/screenshots/stage_tracking_2d_right.png), [stage_tracking_2d_left.png](../web-studio/screenshots/stage_tracking_2d_left.png), [stage_tracking_3d.png](../web-studio/screenshots/stage_tracking_3d.png), [studio_camera_tracking.png](../web-studio/screenshots/studio_camera_tracking.png)).
  - **Real Hardware Webcam Check**: Auto-selected `Integrated Camera (30c9:0042)` (`640×480`, `mean=117.16`, `maxLum=221`, `hasBlackWarning=false`, `hasErrorBanner=false`, `trackingLive=true`). Note: `faceLocked=false` only because no user sat in front of the camera during the automated run.

---

# Previous Task — Responsive 60 FPS 2.5D/3D Head Tracking & Continuous Mouth Morphing — COMPLETE & VERIFIED (2026-12-13 17:04)

- **Diagnosed Root Causes**:
  - **Stiff head/body motion**: [faceTracking.ts](../web-studio/src/utils/faceTracking.ts) normalized normal webcam turns over wide radian divisors (`0.65 / 0.50 / 0.52`), lacked initial auto-recentering for below-eye laptop webcams (`pitch ~ -0.30`, `y ~ +0.72`), and [Yuna2DAvatar.tsx](../web-studio/src/components/Yuna2DAvatar.tsx) / [rig25d.ts](../web-studio/src/utils/rig25d.ts) constrained tracking to tiny displacements (`6.2px` yaw, `5.0px` pitch, `6.8°` roll, ignored `head.y`).
  - **Choppy, stepped mouth & sub-60 FPS render**: Studio stage and 2.5D stage defaulted to `30 FPS`, [Yuna2DAvatar.tsx](../web-studio/src/components/Yuna2DAvatar.tsx) skipped vsync frames near `1000/60`, and switched only between 3 discrete mouth sprites with an `85ms` minimum hold time. At wider tilts (`±16°`), legacy cutout scraps/scars in `head_clean.png`, `body_neck.png`, and `hair_back.png` also became visible around the neck and headphone arch.
- **Fixes Implemented**:
  - **Responsive Pose & Snappy One-Euro Filter ([faceTracking.ts](../web-studio/src/utils/faceTracking.ts), [faceTracking.test.ts](../web-studio/src/utils/faceTracking.test.ts), [CameraTrackerPanel.tsx](../web-studio/src/components/CameraTrackerPanel.tsx))**: Tightened divisors (`0.36` yaw / `0.28` pitch / `0.30` roll, `1.6x` X/Y translation), raised defaults (`headSensitivity: 1.25`, `smoothing: 0.40`, `1.8x` faster eye/mouth filter cutoffs), widened Studio sensitivity slider (`0.6x–2.4x`), and boosted jaw responsiveness.
  - **Auto-Recenter, Single Publisher WS & 60 Hz Capture ([useFaceTracking.tsx](../web-studio/src/hooks/useFaceTracking.tsx))**: Added 6-frame automatic neutral calibration on initial face lock, ensured `openPubWs()` closes stale publisher sockets, switched worker ticker to `16ms` with adaptive GPU/CPU cooldown (`2ms` vs `10ms`), and deduped redundant video frames.
  - **Expressive 2.5D Rig & Cutout Polish ([rig25d.ts](../web-studio/src/utils/rig25d.ts), [rig25d.test.ts](../web-studio/src/utils/rig25d.test.ts), `web-studio/public/avatar-2d/rig/{head_clean,body_neck,hair_back}.png`)**: Added `bodyY` spring + `bodyOffsetY` (`±26px`), widened `bodyOffsetX` (`±44px`), `rollDeg` (`±16°`), `bodyRollDeg` (`±6.8°`), `hairLagX` (`±11px`), and faster tracking springs; cleaned disconnected scraps from `head_clean.png`, extended seamless neck column (`y=452..485`) + healed baked chin V-scar/hair whiskers on `body_neck.png`, and reshaped `hair_back.png` into a compact feathered behind-neck shadow.
  - **True 60 FPS Continuous Mouth Morph & 3D Range ([Yuna2DAvatar.tsx](../web-studio/src/components/Yuna2DAvatar.tsx), [vrmLookDev.ts](../web-studio/src/utils/vrmLookDev.ts), [StudioMindView.tsx](../web-studio/src/views/StudioMindView.tsx), [TransparentStageView.tsx](../web-studio/src/views/TransparentStageView.tsx), [TransparentStage3DView.tsx](../web-studio/src/views/TransparentStage3DView.tsx))**: Defaulted Studio & stage FPS to `60`, bypassed frame-skipping throttle at `effectiveFps >= 60`, added continuous 60 FPS `smoothMouthOpen`/`smoothMouthWidth`/`smoothBlink` with opaque-core elliptical skin concealer + fast `HEAD_RECT` blit (`4.5×` smaller area), and boosted 3D VRM head/neck/chest/spine/lean amplitudes + expression interpolation.
- **Verified**:
  - `pnpm --dir D:\YUNA\web-studio test -- --run`: `35/35` passed (`faceTracking.test.ts` 7, `rig25d.test.ts` 7, `lipSync.test.ts` 5, `client.test.ts` 16).
  - `pnpm --dir D:\YUNA\web-studio run build`: clean (`tsc -b && vite build`).
  - **Chrome CDP 60 FPS, Mouth Sweep & Seam Audit**: `draw_to_raf_ratio = 1.0` (`42 draws / 42 rAF` in `1.0s`), continuous mouth sweep `[0.0 -> 0.16 -> 0.32 -> 0.52 -> 0.78]` verified distinct at every step (`mean_diff`: `24.072`, `9.416`, `4.016`, `5.798`), `0` console/page errors, `stage_3d.trackingActive = "true"`, inspected close-up crops confirming clean neck/chin/mouth seams ([stage_tracking_2d_right.png](../web-studio/screenshots/stage_tracking_2d_right.png), [stage_tracking_2d_left.png](../web-studio/screenshots/stage_tracking_2d_left.png), [stage_tracking_2d.png](../web-studio/screenshots/stage_tracking_2d.png), [stage_tracking_3d.png](../web-studio/screenshots/stage_tracking_3d.png), [studio_camera_tracking.png](../web-studio/screenshots/studio_camera_tracking.png)).
  - **Real Hardware Webcam Check**: Auto-selected `Integrated Camera (30c9:0042)` (`640×480`, `mean=140.52`, `hasBlackWarning=false`, `faceLocked=true`).

---

# Previous Task — Physical Webcam Auto-Selection & Preview Lifecycle Fix — COMPLETE & VERIFIED (2026-12-13 16:31)

- **Diagnosed Root Cause**:
  - Live Chrome + DirectShow probing on host Windows confirmed `videoinput` index `0` is `"OPPO Reno6 5G (Windows Virtual Camera)"` (`mean=0.00` black frames / `NotReadableError: Device in use`), while physical `"Integrated Camera (30c9:0042)"` sits at index `1` (`640×480`, live sensor frames `mean=139–181`). Initial `start()` with `selectedDeviceId === ''` opened index `0` without switching, hid `captureVideoRef` off-viewport (`left: -9999, opacity: 0`), and could unmount preview video during `loadingModel -> running`.
- **Fixes Implemented ([faceTracking.ts](../web-studio/src/utils/faceTracking.ts), [faceTracking.test.ts](../web-studio/src/utils/faceTracking.test.ts), [useFaceTracking.tsx](../web-studio/src/hooks/useFaceTracking.tsx), [CameraTrackerPanel.tsx](../web-studio/src/components/CameraTrackerPanel.tsx))**:
  - Added `isVirtualCameraLabel()` + `pickPreferredCamera()` skipping virtual cameras (`OPPO ... Virtual Camera`, `WarudoCam`, `OBS Virtual Camera`, etc.) in favor of physical cameras unless explicitly selected.
  - Added `openBestCameraStream()` with `OverconstrainedError` fallback, `NotReadableError`/`AbortError` multi-device recovery, and automatic post-open upgrade from virtual to physical camera.
  - Fixed `loadingModel -> running` batched state transition, moved `captureVideoRef` inside viewport (`right: 0, bottom: 0, opacity: 0.001`), preferred active `previewVideoRef`, added `10ms` post-inference cooldown + `isProcessingRef` guard for CPU-fallback responsiveness, and added a `16×12` brightness probe (`800ms` interval, `2.5s` threshold) powering `blackFrameWarning`.
  - Enabled hot-switching cameras while running and added **"Chuyển sang Camera thật"** quick-fix button + live resolution readout (`MIRROR · 640×480`) in `CameraTrackerPanel.tsx`.
- **Verified**:
  - `pnpm --dir D:\YUNA\web-studio test -- --run`: `34/34` passed (`faceTracking.test.ts` 6, `rig25d.test.ts` 7, `lipSync.test.ts` 5, `client.test.ts` 16).
  - `pnpm --dir D:\YUNA\web-studio run build`: clean (`tsc -b && vite build`).
  - **Real Hardware Verification (`Integrated Camera (30c9:0042)`, no fake camera flag)**: Started from pre-permission state (`"Camera mặc định"`), automatically skipped `OPPO Reno6 5G (Windows Virtual Camera)`, connected `Integrated Camera (30c9:0042)` at `640×480` (`mean=139.06`, `maxLum=243`, `hasBlackWarning=false`, `faceLocked=true`).
  - **Chrome CDP Visual Suite**: `0` console/page errors; [studio_camera_tracking.png](../web-studio/screenshots/studio_camera_tracking.png), [stage_tracking_2d.png](../web-studio/screenshots/stage_tracking_2d.png) (`40.89%` `a=0`), [stage_tracking_3d.png](../web-studio/screenshots/stage_tracking_3d.png) (`47.16%` `a=0`).

---

# Previous Task — Real-Time Webcam Face Tracking for 2.5D Anime & 3D VRM Streaming — COMPLETE & VERIFIED (2026-12-13 16:12)

- **Rust Lock-Free Relay (`rust/yuna-transport/src/tracking_routes.rs`, `lib.rs`, `tests/wave2_mind_neuro.rs`)**:
  - Built `TrackingHub` backed by `tokio::sync::watch::channel<FaceTrackingFrame>` (latest-frame-wins, `#![forbid(unsafe_code)]`, finite float clamping, atomic publisher/subscriber counters, automatic `{ active: false }` broadcast when the last publisher disconnects).
  - Registered `/ws/tracking` (`role=publisher|subscriber|both`), `GET /api/tracking/status`, and `POST /api/tracking/frame`.
- **Local Offline-Safe MediaPipe & Signal Processing (`web-studio/scripts/sync-mediapipe.mjs`, `src/utils/faceTracking.ts`, `src/hooks/useFaceTracking.tsx`, `src/api/client.ts`, `src/types/yuna.ts`)**:
  - Added `@mediapipe/tasks-vision` v1.4.0 and `sync-mediapipe.mjs` populating `public/mediapipe/{wasm/*,face_landmarker.task}` (gitignored; bundled automatically into `dist/mediapipe/`).
  - Implemented row/column-major 4×4 matrix Euler extraction, mirror symmetry + blink swap, recenter calibration, ARKit blendshape-to-vowel mapping + optional mic RMS assist, `OneEuroFilter` + `TrackingFilterBank`, GPU/CPU delegate fallback, and background-tab anti-throttle (`requestVideoFrameCallback` + 30 Hz Blob Web Worker).
- **Unified `2.5D Anime` + `3D VRM` Avatar Tracking & PRISMA Studio UI (`rig25d.ts`, `Yuna2DAvatar.tsx`, `vrmLookDev.ts`, `TransparentStageView.tsx`, `TransparentStage3DView.tsx`, `YunaCompanionAura.tsx`, `CameraTrackerPanel.tsx`, `StudioMindView.tsx`, `App.tsx`, `prisma.css`)**:
  - Wired `2.5D Anime` (`trackingMode` spring physics, `bodyOffsetX` lean, blink hysteresis, mouth open, smile blush) and `3D VRM` (`applyTrackedVrmPose` driving `spine/chest/neck/head/leftEye/rightEye` + independent `blinkLeft/blinkRight` + `aa/ih/ou/ee/oh` + `happy/surprised/angry/sad`).
  - Added `FaceTrackingProvider` (`CAM LIVE` pill across tabs) and **Theo Dõi Camera (Stream Avatar Yuna)** panel above **Cửa sổ Yuna riêng (Share TikTok)** with live preview, optional lavender face mesh overlay, sensitivity/smoothing sliders, recenter, and `Stage Sync` counter.
- **Verified**:
  - `cargo clippy --locked --offline --workspace --all-targets -- -D warnings`: `0` warnings.
  - `cargo test --locked --offline --workspace --quiet`: `251` passed, `0` failed, `5` ignored (including `tracking_routes::tests` + `tracking_ws_relay_status_and_publisher_disconnect_reset`).
  - `pnpm --dir D:\YUNA\web-studio test -- --run`: `33/33` passed (`faceTracking.test.ts`, `rig25d.test.ts`, `lipSync.test.ts`, `client.test.ts`).
  - `pnpm --dir D:\YUNA\web-studio run build`: clean (`dist/mediapipe/` present); rebuilt `target/release/yuna-transport.exe`.
  - **Real `yuna-transport.exe` + Chrome CDP Verification**: `0` console/page errors; verified `/studio` MediaPipe TFLite XNNPACK load (`studio_camera_tracking.png`), 2.5D stage tracking (`40.58%` pure `a=0`, `talk_open`, [stage_tracking_2d.png](../web-studio/screenshots/stage_tracking_2d.png)), and 3D VRM stage tracking (`46.96%` pure `a=0`, wink/smile/head-turn, [stage_tracking_3d.png](../web-studio/screenshots/stage_tracking_3d.png)).

---

# Previous Task — Real Closed-Loop `osu!lazer` Gameplay Engine & 1-Click Live Stream Studio — COMPLETE & VERIFIED (2026-12-11 00:32)

- **Root Causes Audited & Fixed Across Real `osu!lazer` Gameplay + Live Stream Orchestration**:
  - **Per-Monitor DPI Awareness v2, Hardware Scancodes & `osu!lazer` Playing-Title Recognition ([osu_state.rs](../rust/yuna-world/src/game_engine/osu_state.rs), [osu_input.rs](../rust/yuna-world/src/game_engine/osu_input.rs), [osu_actuator.rs](../rust/yuna-world/src/game_engine/osu_actuator.rs), [main.rs](../rust/yuna-transport/src/main.rs))**:
    - Enabled `SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)` on startup, upgraded `Z`/`X` actuation to hardware scancodes (`MapVirtualKeyW` + `KEYEVENTF_SCANCODE`), fixed virtual-desktop denominator `(vw-1)/(vh-1)`, added `Win32HighResTimer` (`timeBeginPeriod(1)` RAII), removed `Esc` from emergency stop (strictly `F9 || Ctrl+Shift+Y`), added `osu!.exe` + UIPI elevation mismatch inspection, and fixed `is_osu_window_title` to match `osu!lazer`'s single-space active gameplay title (`"osu! - Artist - Title [Diff]"`) alongside `parse_osu_playing_title`.
  - **Preflight Inspector, Safe Auto-Fix & 4-Corner Hardware Calibration ([osu_preflight.rs](../rust/yuna-world/src/game_engine/osu_preflight.rs))**:
    - Added `framework.ini` & `game.ini` inspection, `.yuna.bak`-backed safe fix (`CursorSensitivity = 1.0`, `WindowMode = Borderless`, `RawInput = 0`), and live 5-point (`center` + 4 corners) `SendInput` -> `GetCursorPos` verification (`0.0px` max error verified on real `1366x768` `osu!lazer`).
  - **Exact `osu!lazer` Playfield Math, MD5 Indexing & 500 Hz Decoupled Engine ([osu_beatmap.rs](../rust/yuna-world/src/game_engine/osu_beatmap.rs), [osu_library.rs](../rust/yuna-world/src/game_engine/osu_library.rs), [osu_player.rs](../rust/yuna-world/src/game_engine/osu_player.rs))**:
    - Implemented `OsuActiveMods` (`HR`/`EZ`/`DT`/`HT`) + `StackLeniency`, exact `+8.0 * scale` `osu!lazer` Y-offset, 3-point circumcircle `Perfect` & Catmull-Rom sliders, RFC 1321 MD5 index (`by_md5`) + `lazer_search_query()`, and `LiveTimelinePlan` + `run_live_playback_closed_loop` decoupling 500 Hz cursor tracking from chronological alternating `Z`/`X` key events (no tap-freeze on fast streams, pause/quick-retry/Bancho guards, real-time `on_event` emission).
  - **`tosu` WebSocket v2 + Pure-Rust Visual/Title Sync & Verified Scene Navigator ([osu_visual_sync.rs](../rust/yuna-world/src/game_engine/osu_visual_sync.rs), [osu_navigator.rs](../rust/yuna-world/src/game_engine/osu_navigator.rs), [osu_telemetry.rs](../rust/yuna-transport/src/osu_telemetry.rs))**:
    - Added `tosu` WebSocket v2 monitor (`ws://127.0.0.1:24050/websocket/v2`) with auto-spawn if `tosu.exe` exists, automatic fallback to pure-Rust Win32 GDI `160x90` ROI + `osu!lazer` playing-title parser (supporting Auto-Takeover even without `tosu.exe`), automatic offline `ACCOUNT` `LoginOverlay` dismissal, verified `SongSelect` hot-pink `< Back` ROI (`0.70` vs `0.00`), and strict transition gates forbidding blind menu play.
  - **Real Vietnamese TTS, Pure-Windows `winmm` Audio Output & 1-Click Live Stream Studio ([winmm_output.rs](../rust/yuna-voice/src/winmm_output.rs), [yuna_tts_server.py](../scripts/yuna_tts_server.py), [stream_director.rs](../rust/yuna-transport/src/stream_director.rs), [osu_service.rs](../rust/yuna-transport/src/osu_service.rs), [hybrid_routes.rs](../rust/yuna-transport/src/hybrid_routes.rs), [lib.rs](../rust/yuna-transport/src/lib.rs), [StudioMindView.tsx](../web-studio/src/views/StudioMindView.tsx), [OsuGameDeckView.tsx](../web-studio/src/views/OsuGameDeckView.tsx))**:
    - Unified `KillSwitch` across `MindHub` / `OsuSessionService` / `ConversationManager`, added pure-Windows `winmm` PCM16 speaker playback + local `edge-tts` (`vi-VN-HoaiMyNeural`) / SAPI5 worker (`:8089`) + 50 Hz RMS SSE lip-sync + live `GameSummaryEvent` & TikTok chat consumption (`StreamDirector`), built `/api/stream/{live-status,go-live,stop-live,profile}` & `/api/game/osu/{preflight,preflight/fix,calibrate}` with non-blocking `202` Live play, and shipped the **1-Click `BẮT ĐẦU LIVE CHƠI OSU!` Command Hero** + **4-Corner Calibration Panel** in PRISMA Studio.
- **Verified**:
  - `cargo clippy --locked --offline --workspace --all-targets -- -D warnings`: `0` warnings.
  - `cargo test --locked --offline --workspace --quiet`: `248` passed, `0` failed, `5` ignored (including new `one_click_live_status_profile_preflight_calibration_and_unified_kill_switch` integration test in [hybrid_brain.rs](../rust/yuna-transport/tests/hybrid_brain.rs)).
  - `pnpm --dir D:\YUNA\web-studio test -- --run`: `26/26` passed; `pnpm --dir D:\YUNA\web-studio run build`: clean.
  - Rebuilt release binaries (`target/release/yuna-transport.exe`, `target/release/yuna_launcher.exe`).
  - **Real Interactive Desktop (`winsta0\default`) Live Verification**: 1-click `POST /api/stream/go-live` launched real `osu!lazer`, `YUNA Live Stage` (2.5D No-BG), and `edge-tts+ffmpeg` Vietnamese greeting; 4-corner hardware cursor probe passed with **`0.0px` max error** across `1366x768`; Yuna dismissed `ACCOUNT` `LoginOverlay`, entered `Song Select`, searched `HAWAY REMIX Boss' Normal`, entered live gameplay (`osu! - Stingie - HAWAY REMIX [Boss' Normal]`), emitted **`4,483` real cursor moves & `13` `Z`/`X` hardware scancodes**, and visibly hit real notes achieving **`10x` combo & `7,243` real in-game score** (`keys_released_on_exit: true`, `zero_real_os_input: false`) before clean `F9` Soft-Stop outro.
  - **Optional Enhancement**: Dropping `tosu.exe` into `D:\YUNA\tools\tosu\tosu.exe` automatically upgrades Visual/Title Sync to `±2ms` `tosu` WebSocket v2 audio-clock PLL + live combo/HP HUD.

---

# Previous Task — Real-Time Live osu!lazer Focus, Client-Rect, Instant Library Cache & Resilient Auto-Play Fix — COMPLETE & VERIFIED (2026-12-08 18:45)

- **Root Causes Fixed ([osu_library.rs](../rust/yuna-world/src/game_engine/osu_library.rs), [osu_state.rs](../rust/yuna-world/src/game_engine/osu_state.rs), [osu_actuator.rs](../rust/yuna-world/src/game_engine/osu_actuator.rs), [osu_player.rs](../rust/yuna-world/src/game_engine/osu_player.rs), [osu_service.rs](../rust/yuna-transport/src/osu_service.rs), [OsuGameDeckView.tsx](../web-studio/src/views/OsuGameDeckView.tsx))**:
  - **Instant 3,047-Map Cache & Auto-Scan**: Pre-filtered `meta.len()` (`80..=1_048_576`) before reading files, added `data/osu_library_cache.json` disk cache (loads `3,047` real beatmaps instantly on boot), auto-scans on first `Live` activation when empty, and boosted `LocalFile` priority (`+2000`) over demo maps.
  - **Accurate Canvas Viewport & Reliable Focus**: Switched `Win32OsuWindowReader` to `GetClientRect` + `ClientToScreen` (removing `-8px` DWM frame & title bar offset) and upgraded `restore_and_focus_window` with `AttachThreadInput` + `BringWindowToTop` + `SetForegroundWindow` (+ `VK_MENU` fallback).
  - **Clean `osu!lazer` Song Search & Load Delay**: Added `Ctrl+A` → `Backspace` clear before typing title, `700ms` carousel filter wait before `Enter`, and `2.4–2.5s` default map-load delay.
  - **Resilient Auto-Play & Live UI Telemetry**: Auto-Play now pauses/retries every `3s` on transient `unfocus` instead of terminating silently, exposes `last_error` & `live_playing` in Studio with `3s` auto-polling, and immediately activates Live Auto-Play on toggle when `Guest / Offline` is checked.
- **Verified**: `cargo clippy --locked --offline --workspace --all-targets -- -D warnings` (`0` warnings), `cargo test --locked --offline --workspace --quiet` (`229` passed, `0` failed, `5` ignored), `pnpm --dir D:\YUNA\web-studio test` (`25/25`), `vite build` clean, release `yuna-transport.exe` restarted on `:8012` (`INSTANT_BOOT_CACHE library_count: 3047`), and Playwright E2E ([studio_osu_live_ready_7_8_star.png](../web-studio/screenshots/studio_osu_live_ready_7_8_star.png), `0` console/page errors).

---

# Previous Task — Live 7★–8★ Humanlike osu! Play, Mood Auto-Pick, F9 Graceful Outro & TikTok Live Chat Bridge — COMPLETE & VERIFIED (2026-12-08 03:20)

- **7★–8★ Humanlike Skill Engine, Star Rating & Win32 Live Primitives ([osu_beatmap.rs](../rust/yuna-world/src/game_engine/osu_beatmap.rs), [osu_library.rs](../rust/yuna-world/src/game_engine/osu_library.rs), [osu_player.rs](../rust/yuna-world/src/game_engine/osu_player.rs), [osu_state.rs](../rust/yuna-world/src/game_engine/osu_state.rs), [osu_actuator.rs](../rust/yuna-world/src/game_engine/osu_actuator.rs), [event_summarizer.rs](../rust/yuna-world/src/game_engine/event_summarizer.rs))**:
  - Added `estimate_star_rating()`, full DB scan (`max_files = 10_000`), `auto_pick_for_mood(...)`, `OsuSkillTier` (`casual_5_star`, `expert_7_to_8_star`, `challenge_8_plus`), humanized 7★–8★ stamina/variance + real HP drain (`Passed` / `ClutchPassed` + `ClutchSave` / `Failed` + `MapFailed`), minimized-window detection + `restore_and_focus_window`, `is_f9_pressed()`, `send_search_and_enter`, and `run_live_playback`.
- **Live Runner, Auto-Play Loop, Global F9 Soft-Stop Outro & TikTok API ([osu_service.rs](../rust/yuna-transport/src/osu_service.rs), [hybrid_routes.rs](../rust/yuna-transport/src/hybrid_routes.rs), [lib.rs](../rust/yuna-transport/src/lib.rs), [01-persona-voice.md](../Yuna-VTuber/.agents/rules/01-persona-voice.md))**:
  - Unlocked `OsuPlayMode::Live` (Guest/Offline gated) + guarded `Auto-Play` queue-to-mood loop + global `F9` Soft-Stop (`POST /api/game/osu/soft-stop`) keeping AGY ACP & TTS alive while broadcasting Vietnamese outro & lip-sync.
  - Added TikTok Live chat bridge endpoints (`GET /api/stream/tiktok/status`, `POST /api/stream/tiktok/{connect,disconnect}`).
- **TikTokLive Bridge & Studio UI ([tiktok_chat_bridge.py](../scripts/tiktok_chat_bridge.py), [OsuGameDeckView.tsx](../web-studio/src/views/OsuGameDeckView.tsx), [client.ts](../web-studio/src/api/client.ts), [yuna.ts](../web-studio/src/types/yuna.ts))**:
  - Installed `TikTokLive==7.0.1` + built proxy-bypassing `tiktok_chat_bridge.py` (`CommentEvent` & `GiftEvent` -> `/api/stream/chat/ingest`); added Skill Tier pills, `Chơi như người thật`, `Auto-Play theo Mood`, `F9 · Nghỉ Game & Chào Viewers` outro card, TikTok connect bar, star badges, and Pass/Clutch/Fail + Min HP telemetry.
- **Verified**: `cargo clippy --locked --offline --workspace --all-targets -- -D warnings` (`0` warnings), `cargo test --locked --offline --workspace --quiet` (`229` passed, `0` failed, `5` ignored), `pnpm --dir D:\YUNA\web-studio test` (`25/25`), `tsc -b && vite build` clean, `python scripts/tiktok_chat_bridge.py --username demo_test --dry-run` (`0`), release `yuna-transport.exe` + headless Chrome Playwright E2E ([studio_osu_live_ready_7_8_star.png](../web-studio/screenshots/studio_osu_live_ready_7_8_star.png), `0` console/page errors, `0` OS input).

---

# Previous Task — Mood & Queue-Aware osu! Song Duration Filter — COMPLETE & VERIFIED (2026-12-08 02:00)

- **Queue-First & Live Mood/PAD Song Filter ([osu_queue.rs](../rust/yuna-world/src/game_engine/osu_queue.rs), [osu_library.rs](../rust/yuna-world/src/game_engine/osu_library.rs), [mind_routes.rs](../rust/yuna-transport/src/mind_routes.rs), [brain_runtime.rs](../rust/yuna-transport/src/brain_runtime.rs), [osu_service.rs](../rust/yuna-transport/src/osu_service.rs), [hybrid_routes.rs](../rust/yuna-transport/src/hybrid_routes.rs), [lib.rs](../rust/yuna-transport/src/lib.rs))**:
  - Songs `<= 5:00` auto-accept; songs `>= 6:00` check viewer queue backlog first (`>= 3` pending declines politely with `queue_too_busy_for_long_song`), then weigh live `MindHub` Mood + PAD/Drives (`willingness_score`) to accept (`AcceptedAfterConsideration`), hesitate (`PendingReview` -> **`Duyệt Chơi`** / **`Từ Chối`**), or decline (`Declined`, with `force_accept` host override).
  - Added 5th built-in marathon test map `Endless Odyssey Marathon` (`6:30` / `390_000ms`), `POST /api/game/osu/queue/{id}/approve`, and `MindHub::set_mood_preset` synced from `POST /api/brain/mood`.
- **Web Studio UI ([OsuGameDeckView.tsx](../web-studio/src/views/OsuGameDeckView.tsx), [client.ts](../web-studio/src/api/client.ts), [yuna.ts](../web-studio/src/types/yuna.ts))**:
  - Added **Bộ lọc bài dài theo Mood Yuna** strip (`6` mood pills + `Pin xã giao %` + `Lọc theo Mood` toggle), polite decline alert with **`Vẫn thêm (Host duyệt)`**, and **`Yuna đang đắn đo`** review rows with **`Duyệt Chơi`**.
- **Verified**: `cargo clippy --locked --offline --workspace --all-targets -- -D warnings` (`0` warnings), `cargo test --locked --offline --workspace --quiet` (`219` passed, `0` failed, `5` ignored; including `osu_mood_and_queue_duration_filter_governs_long_songs` in `hybrid_brain.rs`), `pnpm --dir D:\YUNA\web-studio test` (`23/23`), `vite build` clean, release `yuna-transport.exe` + headless Chrome Playwright E2E ([studio_osu_mood_filter.png](../web-studio/screenshots/studio_osu_mood_filter.png), `0` console/page errors, `0` OS input).

---

# Previous Task — osu! Beatmap Auto-Download (.osz), Safe Extraction & In-Game `osu!lazer` Import — COMPLETE & VERIFIED (2026-12-08 01:25)

- **Download, Zip-Slip Verification, Extraction & `osu!lazer` Import ([osu_service.rs](../rust/yuna-transport/src/osu_service.rs), [hybrid_routes.rs](../rust/yuna-transport/src/hybrid_routes.rs), [tool_router.rs](../rust/yuna-agent/src/tool_router.rs))**:
  - Added `POST /api/game/osu/beatmap/download`, `POST /api/game/osu/open-in-game`, `osu.download_song` `[YUNA_ACTION]`, and `auto_download_enabled` viewer chat auto-download (`curl.exe` + `tar.exe` Zip-Slip check + `.osz` extraction + `osu!lazer` IPC `<file>.osz` / `osu://s/<set_id>` with strict `headless_dry_run` safety gate).
- **Web Studio UI ([OsuGameDeckView.tsx](../web-studio/src/views/OsuGameDeckView.tsx), [client.ts](../web-studio/src/api/client.ts), [yuna.ts](../web-studio/src/types/yuna.ts))**:
  - Added **`Tải & Nạp Game`**, **`Mở trong osu!`**, **`Tải & Nạp`** in queue, and **`Tự tải beatmap mới`**.
- **Verified**: `cargo clippy` (`0` warnings), `cargo test --workspace` (`217` passed, `0` failed, `5` ignored), `web-studio` (`22/22` Vitest + `vite build`), release `yuna-transport.exe` + local mock-mirror Playwright E2E ([studio_osu_download_import.png](../web-studio/screenshots/studio_osu_download_import.png), `100.0%` headless play on downloaded `"Idol"`, `0` errors).

---

# Previous Task — osu! Song Search, Viewer Request Queue & Redesigned Streamer Studio — COMPLETE & VERIFIED (2026-12-07 17:26)

- **Self-Search, Library Scanner & Viewer Queue ([osu_library.rs](../rust/yuna-world/src/game_engine/osu_library.rs), [osu_queue.rs](../rust/yuna-world/src/game_engine/osu_queue.rs), [osu_service.rs](../rust/yuna-transport/src/osu_service.rs))**:
  - Indexed `4` built-in practice beatmaps + recursive `.osu` & extensionless `osu!lazer` file scanner + optional `catboy.best` online mirror search + mood-aware `auto_pick`.
  - Auto-captures TikTok viewer `!req`/`!play`/`"chơi bài ..."` requests directly in `POST /api/stream/chat/ingest`, adds safe `[YUNA_ACTION]` tags `osu.search_song`/`osu.auto_pick`, and exposes 1-click `/api/game/osu/activate` & `/api/game/osu/play`.
- **Streamer Studio Redesign ([App.tsx](../web-studio/src/App.tsx), [StudioMindView.tsx](../web-studio/src/views/StudioMindView.tsx), [OsuGameDeckView.tsx](../web-studio/src/views/OsuGameDeckView.tsx))**:
  - Added 3-step Launch Bar on `Live Studio` (`Cửa sổ Yuna` -> `Chọn & Tìm Bài osu!` -> `Kích Hoạt Game`), promoted **Cửa sổ Yuna riêng (Share TikTok)** to top, and built the dedicated **`osu! & Chọn Bài`** tab.
- **Verified**: `cargo clippy` (`0` warnings), `cargo test --workspace` (`216` passed, `0` failed, `5` ignored), `web-studio` (`21/21` Vitest + `vite build`), release `yuna-transport.exe` + Chrome Playwright E2E (`0` errors, `studio_redesign_live.png` & `studio_redesign_osu_deck.png` visually audited).

---

# Previous Task — Deterministic Rust osu! Beatmap Engine, Headless Playtest Harness & Studio Controls — COMPLETE & VERIFIED (2026-12-07 17:00)

- **Headless-First osu! Setup (`rust/yuna-world/src/game_engine/`, `rust/yuna-transport/`, `web-studio/`)**:
  - Implemented `.osu` v12–v14 beatmap parser + `512x384` viewport transform ([osu_beatmap.rs](../rust/yuna-world/src/game_engine/osu_beatmap.rs)), headless `MockOsuActuator` + viewport-clamped `Win32OsuActuator` ([osu_actuator.rs](../rust/yuna-world/src/game_engine/osu_actuator.rs)), and `HeadlessOsuRunner` ([osu_player.rs](../rust/yuna-world/src/game_engine/osu_player.rs)) verifying cursor trajectories, alternating `Z`/`X` hits, safety guard faults, and `GameEventSummarizer` brain prompts without launching osu! or emitting OS input.
  - Added `OsuSessionService` ([osu_service.rs](../rust/yuna-transport/src/osu_service.rs)), authenticated endpoints (`GET /api/game/osu/status`, `POST /api/game/osu/{beatmap/load,simulate,stop}`, enhanced `/arm`), `hybrid_brain.rs` integration coverage (`16/16`), and the PRISMA Studio **osu! Gameplay Setup & Headless Test** panel in [NeuroTelemetryView.tsx](../web-studio/src/views/NeuroTelemetryView.tsx).
- **Verified**: `cargo clippy --locked --offline --workspace --all-targets -- -D warnings` (`0` warnings), `cargo test --workspace` (`210` passed, `0` failed, `5` ignored), `web-studio` (`20/20` Vitest + `vite build`), release `yuna-transport.exe` + headless Chrome Playwright E2E ([studio_osu_headless.png](../web-studio/screenshots/studio_osu_headless.png), `100.0%`, `0` OS input, `0` console errors).

---

# Previous Task — Natural Anime Mouth Pacing & Anti-Chatter Lip-Sync Smoother — COMPLETE & VERIFIED (2026-12-07 10:24)

- **Anti-Chatter Lip-Sync ([lipSync.ts](../web-studio/src/utils/lipSync.ts), [Yuna2DAvatar.tsx](../web-studio/src/components/Yuna2DAvatar.tsx), [lipSync.test.ts](../web-studio/src/utils/lipSync.test.ts))**: Added asymmetric RMS smoothing (`0.045s / 0.095s`), hysteresis bands, `85ms` minimum mouth-shape hold (`<= 12` shapes/sec), and Vietnamese syllable-paced cadence (`~200–240ms/syllable`).
- **Verified**: `pnpm --dir D:\YUNA\web-studio test` (`19/19` passed), `vite build` clean (`dist/`), and live Chrome CDP SSE check ([stage_smooth_speech.png](../web-studio/screenshots/stage_smooth_speech.png), `talk_open`, `0` errors).

---

# Previous Task — 2.5D Rig Smooth Breath Phase & Anti-Jitter Speech Physics — COMPLETE & VERIFIED (2026-12-07 10:14)

- **Physics Smoothness Fix ([rig25d.ts](../web-studio/src/utils/rig25d.ts), [rig25d.test.ts](../web-studio/src/utils/rig25d.test.ts))**: Eliminated speech-time torso snaps & twitchy rocking by integrating `breathPhase` monotonically, filtering `speechPresence`/`smoothedRms` asymmetrically, gentling speech nod/roll, and decoupling `bodyRoll` onto a calm grounded spring.
- **Verified**: `pnpm --dir D:\YUNA\web-studio test` (`18/18` passed), `vite build` clean (`dist/` updated), and live Chrome CDP transparent stage SSE lip-sync check ([stage_smooth_speech.png](../web-studio/screenshots/stage_smooth_speech.png), `talk_open`, `0` console errors).

---

# Previous Task — Dedicated Frameless No-BG `YUNA Live Stage` Window & Studio Window-Capture Launcher — COMPLETE & VERIFIED (2026-12-07 08:13)

- **Tauri v2 Frameless Window (`desktop-stage/src-tauri/`)**: Added loopback-validated `--url`, `--width`, `--height`, `--title` (`YUNA Live Stage`), `--always-on-top`, and tray toggle; rebuilt `yuna-desktop-stage.exe` (`--release`).
- **Transport Stage API (`rust/yuna-transport/src/stage_window.rs`, `hybrid_routes.rs`, `lib.rs`, `main.rs`, `bin/yuna_launcher.rs`)**: Added `GET /api/stage/status`, `POST /api/stage/launch`, `POST /api/stage/close` managing `yuna-desktop-stage.exe` cleanly (with Chrome/Edge `--app` fallback), plus `STOP_YUNA.bat` cleanup.
- **Yuna Studio UI/UX (`web-studio/src/views/StudioMindView.tsx`, `TransparentStageView.tsx`, `api/client.ts`, `types/yuna.ts`, `styles/prisma.css`)**: Replaced local-URL-first workflow with 1-click **`Mở Cửa Sổ Yuna`** / **`Đóng Cửa Sổ`** launching `YUNA Live Stage` (`2.5D Anime`, `No-BG` / `Chroma Magenta` / `Chroma Green`, `Portrait` / `Full Body`, `30` / `60 FPS`, `Always on Top`) ready for TikTok Live Studio Window Capture.
- **Verified**: `cargo clippy --locked --offline --workspace --all-targets -- -D warnings` (`0` warnings), `cargo test --locked --offline --workspace` (`199` passed, `0` failed, `5` ignored), `web-studio` (`17/17` Vitest + `vite build`), live `POST /api/stage/launch` -> `yuna-desktop-stage.exe` -> `POST /api/stage/close` + Chrome CDP visual verification ([studio_tiktok_window_launcher.png](../web-studio/screenshots/studio_tiktok_window_launcher.png), `0` console errors).

---

# Previous Task — Yuna Hybrid Brain (Cloud-First AGY ACP + Rust Runtime, Phases 0–7) — COMPLETE & VERIFIED (2026-12-07 07:35)

- **Cloud-First AGY ACP Brain ([Yuna-VTuber/GEMINI.md](../Yuna-VTuber/GEMINI.md), [rust/yuna-acp](../rust/yuna-acp/src/lib.rs), [acp_provider.rs](../rust/yuna-transport/src/acp_provider.rs), [yuna_launcher.rs](../rust/yuna-transport/src/bin/yuna_launcher.rs))**:
  - Audited `agy.exe` (`1.5.21`) ACP v1 capabilities (`loadSession`, `resume`, `close`, `list`, `image`, `session/set_model`), native OAuth login reuse, workspace rule loading, and Win32 subprocess compatibility.
  - Built `rust/yuna-acp` (`AgyBridge`, `SessionManager`, `AcpSessionStore`, `JobObject`, `AcpMetrics`), fixed dual camelCase/snake_case `AgentCapabilities` deserialization for `agy 1.5.21`, and switched `yuna_launcher.exe` default mode to `BrainMode::CloudAcp` (`0` local LLM started at boot).
- **Deterministic Tools, Warudo, osu!, Memory, Voice & On-Demand Local LLM**:
  - Implemented `tool_router.rs` (`[YUNA_ACTION]` parser + closed-by-default `ToolPolicy`/`KillSwitch`), `warudo_bridge.rs`, `game_engine/{osu_state,osu_input,event_summarizer}.rs`, `yuna-memory/src/manager.rs` (5-layer SQLite WAL `MemoryManager`), `yuna-voice/src/voice_engine.rs` (streaming clauses + 50 Hz RMS lip-sync + barge-in), `conversation_manager.rs`, `resource_manager.rs`, `local_inference.rs` (`OnDemandLocalLlm` unloaded at boot), `hybrid_routes.rs` (20 routes), and PRISMA Studio Hybrid Brain Telemetry (`StudioMindView.tsx`).
- **Verified**:
  - `cargo clippy --locked --offline --workspace --all-targets -- -D warnings`: `0` warnings; `cargo test --locked --offline --workspace`: `196` passed (`0` failed, `5` ignored); `--release` rebuilt (`yuna-transport.exe`, `yuna_launcher.exe`).
  - `pnpm --dir D:\YUNA\web-studio test`: `16/16` passed; `pnpm run build`: clean.
  - Live `yuna-transport.exe` + real `agy.exe acp` E2E: `local_llm = unloaded`, session `ae325657-92cd-4f2a-97c3-5ff0d289c817` persisted & resumed across restart (`PRISMA-707` recalled), `0` permission denials, Chrome CDP screenshots verified ([studio_hybrid_brain.png](../web-studio/screenshots/studio_hybrid_brain.png), [stage_hybrid_brain.png](../web-studio/screenshots/stage_hybrid_brain.png)). Full details in [YUNA_HYBRID_BRAIN_AUDIT_AND_STATUS.md](../docs/YUNA_HYBRID_BRAIN_AUDIT_AND_STATUS.md).

---

# Previous Task — Local GLM-4 Multi-Turn Memory, KV Cache, Role-Lock & CJK Sanitizer Calibration — COMPLETE & VERIFIED (2026-12-07 06:12)

- **Multi-Turn Memory, KV Cache & Penalties ([local_provider.rs](../rust/yuna-transport/src/local_provider.rs), [main.rs](../rust/yuna-transport/src/main.rs), [yuna_launcher.rs](../rust/yuna-transport/src/bin/yuna_launcher.rs))**:
  - Added `presence_penalty` & `frequency_penalty` to `SamplingConfig` and wired `YUNA_LOCAL_PROVIDER_HISTORY=1`, `YUNA_LOCAL_PROVIDER_CACHE_PROMPT=1`, `YUNA_LOCAL_PROVIDER_WARM_PREFIX=1`, `YUNA_LOCAL_PROVIDER_CONTEXT_WINDOW=2048`, `repeat_penalty=1.06`, `presence_penalty=0.05`, `frequency_penalty=0.05` in `yuna_launcher.rs`.
  - Tuned `D:\YUNA-VTuber\vtuber\conversation.py` shared `:8088` GLM-4 call (`temperature=0.48, top_p=0.85, min_p=0.08, repeat_penalty=1.08, cache_prompt=True`).
- **Role-Lock Prompt & CJK Leak Guard ([yuna-vtuber-vi.txt](../prompts/yuna-vtuber-vi.txt), [lib.rs](../rust/yuna-transport/src/lib.rs))**:
  - Locked explicit Yuna (`em`/`mình`) vs owner (`anh`) roles in `prompts/yuna-vtuber-vi.txt` (eliminating multi-turn role-swap and hallucinated off-screen life) and lowered `presence_penalty` (`0.18 -> 0.05`) so pronoun consistency holds across long sessions.
  - Added `sanitize_vietnamese_reply()` in `rust/yuna-transport/src/lib.rs` (+ unit test) to strip rare CJK ideograph leaks in Latin/Vietnamese replies and trim stray newlines without touching intentional Chinese text.
- **Verified**:
  - `cargo clippy --workspace --all-targets -- -D warnings`: `0 warnings`; `yuna-transport`: `62/62 passed`; `D:\YUNA-VTuber` `test_yuna_ai_startup.py`: `42/42 passed`; `--release` binaries rebuilt.
  - Live 11-turn multi-scenario benchmark via `yuna-transport.exe` + `yuna_llm.exe --ultra-light`: `avg_latency_s=1.25s` (`min=0.68s`), `cjk_leaks=0`, `emoji_hits=0`, `leading_newline_hits=0`, zero role-swap across all 11 turns.

---

# Previous Task — Organic 2.5D Human Breathing & GLM-4 Vietnamese Reply Quality Fix — COMPLETE & VERIFIED (2026-12-07 03:46)

- **Organic 2.5D Human Breathing & Idle Polish ([rig25d.ts](../web-studio/src/utils/rig25d.ts), [rig25d.test.ts](../web-studio/src/utils/rig25d.test.ts), [Yuna2DAvatar.tsx](../web-studio/src/components/Yuna2DAvatar.tsx))**:
  - Replaced symmetric sine breathing with an asymmetric resting human breathing curve (`humanBreathCurve`: ~40% smooth cubic inhale -> ~60% longer relaxed exhale, ~15 BPM), adding subtle chest `scaleX`/`scaleY` expansion, `0.28s` phase-lagged head float (`headBreathY`), gentle multi-harmonic idle drift, and occasional natural double-blinks (`16%` cadence).
- **Root-Cause Fix for Awkward Vietnamese LLM Replies ([yuna-vtuber-vi.txt](../prompts/yuna-vtuber-vi.txt), [native-persona.json](../prompts/native-persona.json), [persona.rs](../rust/yuna-brain/src/persona.rs), [validator.rs](../rust/yuna-brain/src/validator.rs), [style.rs](../rust/yuna-brain/src/style.rs), [local_provider.rs](../rust/yuna-transport/src/local_provider.rs), [main.rs](../rust/yuna-transport/src/main.rs), [lib.rs](../rust/yuna-transport/src/lib.rs), [yuna_launcher.rs](../rust/yuna-transport/src/bin/yuna_launcher.rs))**:
  - Diagnosed 3 root causes via live 8-turn `GLM-4-9B-0414-abliterated` testing: (1) hardcoded `temperature: 0` & `max_tokens: 128` in `local_provider.rs`, (2) missing `em_anh` pronoun mirroring in `native-persona.json` / `persona.rs` / `validator.rs`, and (3) `yuna-brain`'s English `native-persona.json` block overriding Vietnamese fluency + missing `YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE` in `yuna_launcher.rs`.
  - Added `SamplingConfig` (`temperature`, `top_p`, `min_p`, `repeat_penalty`, `max_tokens`) to `LocalProvider` while keeping `LocalProvider::new` defaults 100% compatible with existing fixture tests; authored pure Vietnamese [yuna-vtuber-vi.txt](../prompts/yuna-vtuber-vi.txt) (no CJK leakage, no CSKH boilerplate, accurate `osu!` slang, strict `em/anh` vs `mình/bạn` consistency); wired `YUNA_LOCAL_PROVIDER_SYSTEM_PROMPT_FILE` + `temp=0.45, top_p=0.85, min_p=0.08, repeat_penalty=1.08, max_tokens=220` in `yuna_launcher.rs`; trimmed stray leading/trailing newlines in `finalize_reply` and `style_reply`.
- **Verified**:
  - `cargo clippy --workspace --all-targets -- -D warnings`: `0 warnings`; `cargo test --workspace`: `151 passed; 0 failed; 5 ignored`; `yuna-transport` (`61/61`).
  - `pnpm --dir D:\YUNA\web-studio test`: `13/13 passed` (`rig25d.test.ts` 5, `lipSync.test.ts` 4, `client.test.ts` 4); `pnpm run build` clean (`Yuna2DAvatar` `10.23 kB` gzip `4.60 kB`).
  - Live 8-turn `GLM-4-9B` benchmark via `yuna-transport.exe` confirmed natural Vietnamese replies (`0.81–1.93s/turn`, consistent `em/anh` & `mình/bạn`, zero emojis/CSKH/mixed-pronoun awkwardness) + live Chrome CDP 2.5D verification (`0` console errors, `rgba(0, 0, 0, 0)`).

---

# Previous Task — Yuna 2.5D Live2D-Style Multi-Layer Rig (Head Parallax, Eye Gaze, Spring Physics) — COMPLETE & VERIFIED (2026-12-07 03:02)

- **Multi-Layer 2.5D Rig Decomposition (`web-studio/public/avatar-2d/rig/`)**:
  - Decomposed the approved 2D Anime Yuna into 10 clean, zero-halo, underlap-sealed transparent PNG layers + `rig_meta.json`: `hair_back.png`, `body_neck.png` (with seamless upward neck extension behind the chin + 2px anti-pinhole seam underlap), `head_clean.png` (full bob + shaded clean sclera), `iris_left.png`, `iris_right.png`, `eye_mask_left.png`, `eye_mask_right.png`, `blink_overlay.png`, `mouth_mid.png`, and `mouth_open.png`.
- **2.5D Spring Physics & Live2D-Style Canvas Renderer ([rig25d.ts](../web-studio/src/utils/rig25d.ts), [rig25d.test.ts](../web-studio/src/utils/rig25d.test.ts), [Yuna2DAvatar.tsx](../web-studio/src/components/Yuna2DAvatar.tsx), [StudioMindView.tsx](../web-studio/src/views/StudioMindView.tsx))**:
  - Implemented 2nd-order damped spring physics for head yaw/pitch/roll around the exact neck joint `(382, 512)`, 2.5D perspective foreshortening, trailing hair counter-parallax, breathing torso counter-sway, clipped iris eye-gaze saccades (plus Studio cursor tracking), speech-driven lively nodding, soft mood-driven cheek blush, real-time SSE RMS lip-sync, and `yuna_25d_pose` control hook.
  - Zero Three.js / WebGL loaded (`Yuna2DAvatar` chunk `9.87 kB` gzip `4.43 kB`, `< 45 MB VRAM`, pure `alpha=0` TikTok output).
- **Verified**:
  - `pnpm --dir D:\YUNA\web-studio test`: `12/12 passed` (`rig25d.test.ts`, `lipSync.test.ts`, `client.test.ts`); `pnpm run build` clean.
  - Live production E2E (`target/release/yuna-transport.exe` + Chrome CDP): verified 6 live 2.5D poses (`Idle`, `Look Left + Gaze L`, `Look Right + SSE Talk`, `Cute Tilt + Mid Talk`, `Blink + Gentle Nod`, `Excited Look Up`) with `rig_mode="2.5d"`, `stage_body_bg="rgba(0, 0, 0, 0)"` (`40.54%` pure `a=0`), `0` console errors, and spotless seam-free visual verification of [studio_transparent_stage.png](../web-studio/screenshots/studio_transparent_stage.png), `yuna_25d_live_6poses.png`, and [studio_mind.png](../web-studio/screenshots/studio_mind.png).

---

# Previous Task — Overnight Audit, Real-Time SSE Lip-Sync Bridge & Quiet-Hours Flake Fix — COMPLETE & VERIFIED (2026-12-06 23:57)

- **Real-Time RMS Lip-Sync SSE Broadcast (`rust/yuna-transport/src/mind_routes.rs`, `lib.rs`, `bin/yuna_launcher.rs`)**:
  - Added `LipSyncBroadcast` + `tokio::sync::broadcast` channel to `MindHub` and multiplexed `lip_sync` events alongside `mind_event` on `GET /api/brain/mind-stream` SSE via `tokio::select!`.
  - Automatically broadcasts real 50 Hz RMS lip-sync envelopes from `POST /api/voice/process-chunk` and `POST /api/voice/stitch-stream` (`broadcast_lip_sync` default `true`), plus added authenticated `POST /api/voice/lip-sync` for external TTS players and Studio 1-click voice testing.
  - Updated `yuna_launcher.rs` `TIKTOK_STAGE_URL` to `http://127.0.0.1:8012/studio?output=transparent&mode=2d&camera=portrait&fps=30` and rebuilt release binaries (`yuna-transport.exe`, `yuna_launcher.exe`).
- **Frontend SSE Lip-Sync, Syllable Cadence & Test Voice ([lipSync.ts](../web-studio/src/utils/lipSync.ts), [lipSync.test.ts](../web-studio/src/utils/lipSync.test.ts), [useMindStream.ts](../web-studio/src/hooks/useMindStream.ts), [Yuna2DAvatar.tsx](../web-studio/src/components/Yuna2DAvatar.tsx), [StudioMindView.tsx](../web-studio/src/views/StudioMindView.tsx), [client.ts](../web-studio/src/api/client.ts))**:
  - Wired `useMindStream.ts` to listen for SSE `lip_sync` events and dispatch `yuna_lip_sync` directly to both 2D and 3D stages so TikTok Live Studio Browser Source lip-syncs automatically over SSE.
  - Replaced `Math.sin` speech fallback in `Yuna2DAvatar.tsx` with deterministic Vietnamese/Latin vowel & punctuation syllable cadence (`buildSpeechCadenceFrames`), added `dataset.avatarSprite` telemetry, and added the **Test Voice** 1-click broadcast button in PRISMA Studio.
- **Quiet-Hours Test Flake Fix (`rust/yuna-transport/tests/wave2_mind_neuro.rs`)**:
  - Caught & fixed `mind_state_autonomy_tick_and_kill_switch_work` failing during `22:00–08:00` local quiet hours by passing deterministic daytime `now_ms: 1_765_000_000_000`; added `voice_lip_sync_broadcasts_over_mind_stream_sse_and_serves_2d_sprites`.
- **Verified**:
  - `cargo clippy --locked --offline --workspace --all-targets -- -D warnings`: `0 warnings`.
  - `cargo test --locked --offline --workspace --quiet`: `151 passed; 0 failed; 5 ignored`.
  - `cargo build --locked --offline --release -p yuna-transport`: `exit 0`; `yuna_launcher.exe --status` verified `mode=2d` URL.
  - `pnpm --dir D:\YUNA\web-studio test`: `8/8 passed` (`lipSync.test.ts` + `client.test.ts`); `pnpm run build`: clean.
  - `D:\YUNA-VTuber`: `pytest -q tests/test_yuna_ai_startup.py`: `42 passed`.
  - Live production E2E (`target/release/yuna-transport.exe` + Chrome CDP): verified `/studio/avatar-2d/idle.png` (`200`, `image/png`), `POST /api/voice/lip-sync` -> live SSE `lip_sync` transitioning `avatarSprite` from `idle` -> `talk_open` (`0` errors, `39.59%` pure `a=0`), and visually verified [studio_transparent_stage.png](../web-studio/screenshots/studio_transparent_stage.png), `studio_transparent_stage_talking.png`, and [studio_mind.png](../web-studio/screenshots/studio_mind.png).

---

# Previous Task — Ultra-Light 2D Anime Yuna Live Stage (Blink + RMS Lip-Sync) — COMPLETE & VERIFIED (2026-12-06 23:37)

- **User-Approved 2D Anime Yuna Redesign & Defringed Sprite Sheet (`web-studio/public/avatar-2d/`)**:
  - Built 5 pixel-aligned `768x1152` transparent (`alpha=0`) PNG sprites from the user-approved 2D Anime Yuna concept (muted lavender-violet wispy bob, emerald-teal eyes with left-eye beauty mark, ivory collar with aqua-star bow, midnight-navy dress, off-shoulder slate-lavender jacket, matte-dark neck headphones): `idle.png`, `blink.png`, `talk_mid.png`, `talk_open.png`, and `blink_talk.png`.
  - Flood-filled exterior white background, cleared trapped white pockets inside hair-tip loops (protecting eyes & collar), defringed 2px border halo against white, and composited feathered eye/mouth patches onto a single locked base canvas for zero-jitter sprite swaps.
- **Ultra-Light 2D Live Stage & Studio Selector ([Yuna2DAvatar.tsx](../web-studio/src/components/Yuna2DAvatar.tsx), [TransparentStageView.tsx](../web-studio/src/views/TransparentStageView.tsx), [TransparentStage3DView.tsx](../web-studio/src/views/TransparentStage3DView.tsx), [StudioMindView.tsx](../web-studio/src/views/StudioMindView.tsx), [prisma.css](../web-studio/src/styles/prisma.css))**:
  - Added `<Yuna2DAvatar>` with GPU-composited breathing/sway (`translate3d`, `scaleY`, `rotate` from bottom-center pivot), natural randomized blinking (`130ms` every `3.0–5.2s`), real RMS lip-sync via `window.postMessage({ type: 'yuna_lip_sync', frames, frameMs })`, `document.hidden` pause, and adaptive `20/30 FPS`.
  - Set `mode=2d` as the default for both TikTok Transparent Stage (`/studio?output=transparent&mode=2d&camera=portrait&fps=30`) and PRISMA Studio preview — zero Three.js/WebGL loaded in 2D mode (`< 40 MB VRAM`), while preserving `3D VRM` via lazy-loaded `TransparentStage3DView` (`?mode=3d` or Studio dropdown).
- **Verified**: `pnpm --dir D:\YUNA\web-studio test` (`4/4` passed), `pnpm --dir D:\YUNA\web-studio run build` clean (`TransparentStageView` `2.06 kB`, `Yuna2DAvatar` `3.32 kB`, Three.js `vrmLookDev` `771.91 kB` unreferenced in 2D mode); live Chrome CDP capture verified [studio_transparent_stage.png](../web-studio/screenshots/studio_transparent_stage.png) (`720x1080`, `39.6%` pure `a=0`, `0` errors) and [studio_mind.png](../web-studio/screenshots/studio_mind.png) (`0` errors, all 4 TikTok selectors & actions cleanly aligned).

---

# Previous Task — Canonical Yuna VRM Texture Upgrade & 3D Streamer Accessories — COMPLETE & VERIFIED (2026-12-06 23:18)

- **Upgraded Canonical `yuna.vrm` Textures (`D:\YUNA-VTuber\avatar\assets\aura_v0\yuna.vrm`, original safely backed up at `yuna-orig-backup.vrm`)**:
  - Repacked `yuna.vrm` (`15.02 MB`) with hand-crafted UV upgrades preserving 100% of Yuna's identity: soft peach-rose anime cheek blush, eyelid warmth, nose highlight & petal lip tint (`Face_00_SKIN`), layered jewel aqua-emerald + violet accent iris (`EyeIris`), multi-tone silky hair strands & subtle angel-ring sheen (`Hair_00_HAIR` / `HairBack`), and alpha-traced pearl-lavender V-neck piping + PRISMA crystal brooch + waist ribbon (`Tops_01_CLOTH`).
- **Bone-Attached 3D Streamer Accessories ([vrmLookDev.ts](../web-studio/src/utils/vrmLookDev.ts), [TransparentStageView.tsx](../web-studio/src/views/TransparentStageView.tsx), [YunaCompanionAura.tsx](../web-studio/src/components/YunaCompanionAura.tsx))**:
  - Added `attachYunaAccessories(vrm)` (zero extra textures/VRAM, optional `?acc=0` toggle): matte-obsidian & silver `osu!` gaming headphones with lavender LED rings mounted on `head` bone + velvet choker with faceted aqua-crystal pendant mounted on `neck` bone.
- **Verified**: `pnpm --dir D:\YUNA\web-studio test` (`4/4` passed), `vite build` clean; live Chrome WebGL CDP capture verified [studio_transparent_stage.png](../web-studio/screenshots/studio_transparent_stage.png) (`0` errors, clean `rgba(0, 0, 0, 0)` transparent background, zero clipping on headphones/choker) and [studio_mind.png](../web-studio/screenshots/studio_mind.png) (`0` errors).

---

# Previous Task — Natural VRM Look-Dev Correction & VTuber Bust Framing — COMPLETE & VERIFIED (2026-12-06 21:52)

- **Look-Dev Correction ([vrmLookDev.ts](../web-studio/src/utils/vrmLookDev.ts), [TransparentStageView.tsx](../web-studio/src/views/TransparentStageView.tsx), [YunaCompanionAura.tsx](../web-studio/src/components/YunaCompanionAura.tsx), [prisma.css](../web-studio/src/styles/prisma.css))**:
  - Removed the over-saturated purple/magenta cast and glowing plastic hair rim light from the previous pass; replaced with clean neutral warm studio lighting (`0xfffcf8` / `0xf2e6de`), natural warm cream skin (`1.01, 0.98, 0.96`), rich front/back hair shadow depth (`hairback` `0.62, 0.56, 0.74`), subtle rim (`FresnelPower = 7.5–12.0`), and removed CSS canvas `filter`.
  - Tightened `portrait` framing on `TransparentStageView` to a clean VTuber upper-bust shot (`z = max(1.06, 0.92 / aspect)`) and lowered idle `happy` (`0.04`) / `relaxed` (`0.08`) to keep lips natural.
- **Verified**: `pnpm --dir D:\YUNA\web-studio test` (`4/4` passed), `vite build` clean; live Chrome WebGL CDP capture verified [studio_transparent_stage.png](../web-studio/screenshots/studio_transparent_stage.png) (`48.6%` `a=0` transparent, `0.37%` edge AA, `0` errors) and [studio_mind.png](../web-studio/screenshots/studio_mind.png) (`0` errors).

---

# Previous Task — VRM Anime MToon Look-Dev, Rim Light & Natural Pose Upgrade — COMPLETE & VERIFIED (2026-12-06 21:45)

- **Shared Anime MToon Shader & 4-Point Studio Rig (`web-studio/src/utils/vrmLookDev.ts`)**:
  - Replaced cold grey `0x8b91ad` Hemisphere bounce with warm porcelain-peach ambient lift (`0xfff6fa` / `0xe4c2d6`), directional key light (`0xfff3ea`), lavender rim (`0xd4bcff`), and soft eye fill.
  - Applied per-material MToon tuning (`enhanceVrmLookDev`, zero extra textures or VRAM): balanced porcelain-peach skin (`color=(0.99,0.93,0.92)`, rose cel shade `(0.94,0.69,0.75)`, `shadingShiftFactor=0.38` on face to preserve nose/blush depth, plum-brown outlines), luminous amethyst hair rim highlights (`FresnelPower=3.8`), glowing teal `eyeiris` + crisp `eyehighlight` catchlights, and midnight-indigo fabric rim.
  - Added `applyNaturalIdlePose()` + subtle `3/4` yaw (`+0.075`) across both [TransparentStageView.tsx](../web-studio/src/views/TransparentStageView.tsx) and [YunaCompanionAura.tsx](../web-studio/src/components/YunaCompanionAura.tsx), plus CSS `saturate(1.08) contrast(1.03)` on `.transparent-stage-canvas` in [prisma.css](../web-studio/src/styles/prisma.css).
- **Verified Checks (after final calibration)**:
  - `pnpm --dir D:\YUNA\web-studio test`: `4 passed` (`vitest`); `pnpm --dir D:\YUNA\web-studio run build`: clean (`vrmLookDev` split chunk, `TransparentStageView` `4.89 kB`).
  - Live Chrome WebGL CDP capture + visual before/after refinement + RGBA check: [studio_transparent_stage.png](../web-studio/screenshots/studio_transparent_stage.png) (`720x1080`, `body_bg="rgba(0, 0, 0, 0)"`, `58.2%` `a=0` transparent, `0.31%` edge AA, `0` errors) & [studio_mind.png](../web-studio/screenshots/studio_mind.png) (`1440x900`, `0` errors).

---

# Previous Task — Ultra-Light Performance & Size Optimization Pack — COMPLETE & VERIFIED (2026-12-06 20:12)

- **LLM Ultra-Light Profile & Native Launcher (`yuna_llm.rs`, `yuna_launcher.rs`, Desktop `Yuna Studio.lnk`)**:
  - Added `--ultra-light` (`ctx=2048`, `kv=q4_0`, `b=256`, `ub=128`, `--no-mmap`, `--no-warmup`) + `--ngl <N>` pass-through across `yuna_llm.exe` and `yuna_launcher.exe` (made `--ultra-light` the default profile in `yuna_launcher.exe` and Desktop `Yuna Studio.lnk`), saving ~0.7–1.0 GB VRAM and avoiding double RAM mmap of GGUF files.
- **Rust Binary Size Trim (`Cargo.toml`)**:
  - Configured `[profile.release]` (`opt-level = "s"`, `lto = true`, `codegen-units = 1`, `strip = true`): shrunk `yuna-transport.exe` (`11.04 MB -> 5.69 MB`), `yuna_llm.exe` (`2.22 MB -> 1.26 MB`), and `yuna_launcher.exe` (`0.50 MB -> 0.35 MB`).
- **VRM ETag 304 + WebGL iGPU Offload + Code-Splitting (`mind_routes.rs`, `web-studio/`)**:
  - Added weak `ETag` (`W/"<len>-<mtime_nanos>"`) + `If-None-Match -> 304 Not Modified` to `GET /api/avatar/yuna.vrm`.
  - Switched `TransparentStageView.tsx` & `YunaCompanionAura.tsx` to `powerPreference: 'low-power'` + `preserveDrawingBuffer: false`, paused render loops on `document.hidden`, throttled idle VRM frames to `<= 18 FPS` (ramping to `30 FPS` on speech/blink), and split Studio routes via `React.lazy()` (`index.js` shrunk `1,062.46 kB -> 237.27 kB`, non-3D tabs avoid loading Three.js).
- **Anti-Stutter CPU Priority (`D:\YUNA-VTuber\scripts\yuna_tts_worker.py`)**:
  - Set `OMP_NUM_THREADS` / `ORT_NUM_THREADS` cap and Windows `BELOW_NORMAL_PRIORITY_CLASS` (`0x00004000`) so `osu!lazer` preempts CPU ONNX TTS synthesis cleanly.
- **Verified Checks (after final edits)**:
  - `cargo clippy --locked --offline --workspace --all-targets -- -D warnings`: `0 warnings`.
  - `cargo test --locked --offline --workspace --quiet`: `150 passed; 0 failed; 5 ignored` (added `ultra_light_tuning_uses_2048_ctx_q4_kv_and_no_mmap`, `yuna_launcher` `--ultra-light`/`--ngl` tests, and `304 Not Modified` VRM test).
  - `cargo build --locked --offline --release -p yuna-transport`: `exit 0`; `.\target\release\yuna_launcher.exe --status`: `exit 0`.
  - `pnpm --dir D:\YUNA\web-studio test`: `4 passed`; `pnpm --dir D:\YUNA\web-studio run build`: clean split assets.
  - `D:\YUNA-VTuber`: `py_compile` clean + `pytest -q tests/test_yuna_ai_startup.py`: `42 passed`.
  - Live Chrome WebGL CDP capture + RGBA check: [studio_transparent_stage.png](../web-studio/screenshots/studio_transparent_stage.png) (`58.3%` pure `a=0`, `0.32%` edge AA, `0` errors) & [studio_mind.png](../web-studio/screenshots/studio_mind.png) (`0` errors).

---

# Previous Task — Full Pure-Rust Hot-Path Port (Audio DSP, Fillers, Chat Queue, Native Launcher) — COMPLETE & VERIFIED (2026-12-06 19:18)

- **Pure-Rust Audio DSP, Crossfade Stitcher & Real RMS Lip-Sync (`rust/yuna-voice/src/audio_dsp.rs`, `filler_bank.rs`)**:
  - Replaced per-clause `ffmpeg.exe` process spawns with pure-Rust RIFF/WAVE PCM16 & Float32 codec, silence-edge trimming (`trim_silence_edges`), 2nd-order 180 Hz low-shelf warmth biquad (`apply_warmth_low_shelf`), soft-knee `tanh` peak limiter (`apply_gain_and_soft_limiter`), equal-power cosine/sine crossfade stitcher (`stitch_clauses`), and 50 Hz (`20 ms`) RMS lip-sync envelope extractor (`compute_lip_sync_envelope`).
  - Added pre-cached zero-latency Vietnamese backchannel selector (`FillerBank` for `OsuMiss`, `OsuCombo`, `Thinking`, `GiftThanks`, `ChatGreeting`) backed by optional WAV files in `data/fillers/`.
- **Pure-Rust Viewer Chat Queue & Burst Coalescer (`rust/yuna-autonomy/src/chat_queue.rs`)**:
  - Ported TikTok/live viewer queue into pure Rust (`ViewerChatQueue`, `fold_vietnamese`) with bounded dedup/cooldown maps (`4,000` keys), `8s` gift rollups, `2s` identical-reaction burst coalescing across viewers, question/`@yuna` priority scoring, and `6s` focus-mode (`osu!`) stale-comment shedding.
- **Transport API & Native Rust Launcher (`rust/yuna-transport/`)**:
  - Exposed 8 new routes in `mind_routes.rs` & `lib.rs` (`/api/voice/process-chunk`, `/api/voice/stitch-stream` with 8 MiB route limit, `/api/voice/fillers`, `/api/voice/fillers/next`, `/api/stream/chat/{ingest,pop,stats,clear}`).
  - Built zero-shell `yuna_launcher.exe` (`src/bin/yuna_launcher.rs`) probing `:8088/health` & `:8012/api/health` over `TcpStream` (`--stream-profile`, `--full-vram`, `--no-browser`, `--stage`, `--status`, `--stop`), wired to [START_YUNA.bat](../START_YUNA.bat), [STOP_YUNA.bat](../STOP_YUNA.bat), and Desktop `Yuna Studio.lnk` / `Yuna - Stop.lnk`.
  - Updated `D:\YUNA-VTuber\scripts\yuna_tts_worker.py` (`_render_clause_fast`) to delegate DSP + RMS extraction to Rust `:8012/api/voice/process-chunk` (with pure NumPy fallback, zero `ffmpeg.exe` spawn when `pitch=0, speed=1`) and wired `yuna_lip_sync` frames into [TransparentStageView.tsx](../web-studio/src/views/TransparentStageView.tsx).
- **What Remains Outside Rust (By Necessity)**:
  - Neural VieNeu ONNX TTS inference (`D:\YUNA-VTuber\scripts\yuna_tts_worker.py`, CPU ONNX = 0 MiB VRAM), `llama-server.exe` CUDA C++ inference (managed by Rust `yuna_llm.exe`), and Three.js `@pixiv/three-vrm` WebGL rendering (`web-studio/`).
- **Verified Checks (after final edits)**:
  - `cargo clippy --locked --offline --workspace --all-targets -- -D warnings`: `0 warnings`.
  - `cargo test --locked --offline --workspace --quiet`: `148 passed; 0 failed; 5 ignored`.
  - `cargo build --locked --offline --release -p yuna-transport`: `exit 0` (`yuna-transport.exe`, `yuna_llm.exe`, `yuna_launcher.exe`); `.\target\release\yuna_launcher.exe --status` -> `exit 0` JSON.
  - `pnpm --dir D:\YUNA\web-studio test`: `4 passed`; `pnpm --dir D:\YUNA\web-studio run build`: clean.
  - `D:\YUNA-VTuber`: `py_compile` clean + `pytest -q tests/test_yuna_ai_startup.py`: `42 passed`.
  - Live Chrome WebGL CDP captures verified: [studio_transparent_stage.png](../web-studio/screenshots/studio_transparent_stage.png) (`720x1080`, `body_bg="rgba(0, 0, 0, 0)"`, `0` errors) & [studio_mind.png](../web-studio/screenshots/studio_mind.png) (`1440x900`, `0` errors).

---

# Previous Task — Option 1: RTX 4060 8 GB Stream-Safe Profile, TikTok No-BG VRM Stage & Chunked Streaming TTS — COMPLETE & VERIFIED (2026-12-06 19:00)

- **Stream-Safe Shared LLM & VRAM Profile (`yuna_llm.rs`, `START_YUNA.bat`, `D:\YUNA-VTuber\scripts\start_yuna.ps1`)**:
  - Added `--stream-profile` / `--full-vram` flags + `select_stream_tuning()` in `rust/yuna-transport/src/bin/yuna_llm.rs` (constraining KV cache to `q4_0`, context to `4096`, `--batch-size 512`, `--ubatch-size 256` when streaming or free VRAM `< 6200` MiB unless `--full-vram`).
  - `START_YUNA.bat` defaults `LLM_ARGS=--stream-profile` and prints the live TikTok No-BG Browser Source link.
  - Updated `D:\YUNA-VTuber\scripts\start_yuna.ps1` to attach to shared `:8088` `yuna_llm.exe --stream-profile` instead of loading a second local model (0 extra VRAM, `NO_PROXY=127.0.0.1,localhost`).
- **TikTok Live Studio Transparent VRM Stage & Low-VRAM Controls (`web-studio/`)**:
  - Added [TransparentStageView.tsx](../web-studio/src/views/TransparentStageView.tsx) rendered on `/studio?output=transparent|chroma-green|chroma-magenta&camera=portrait|full&fps=30|60` (`alpha: true`, `setClearColor(0x000000, 0)`, `background-image: none !important`, `pixelRatio=1`, throttled FPS, live SSE mood/blink/lip-sync).
  - Added `previewPaused` WebGL unmount toggle (`Save VRAM / Resume 3D`) in [YunaCompanionAura.tsx](../web-studio/src/components/YunaCompanionAura.tsx) + compact **TikTok Live Studio Output** control panel in [StudioMindView.tsx](../web-studio/src/views/StudioMindView.tsx).
- **Chunked Streaming TTS (`mind_routes.rs`, `D:\YUNA-VTuber\scripts\yuna_tts_worker.py`)**:
  - Added `POST /api/voice/plan-clauses` in `yuna-transport` backed by `yuna_voice::tts_client::ClauseSegmenter` + live PAD affect state (`pause_ms`, `crossfade_ms`).
  - Added `POST /speak-stream` (NDJSON streamed clause WAVs with `_split_streaming_clauses`, `_trim_silence_edges`, `_clause_pause_ms`, 20 ms crossfade metadata) in `yuna_tts_worker.py`.
- **Desktop Shortcuts (`C:\Users\Hoan Thien\Desktop\Yuna\`)**:
  - Re-pointed broken `D:\AURA-VTuber\...` links to `Yuna Studio.lnk` -> `D:\YUNA\START_YUNA.bat`, `Yuna - Stop.lnk` -> `D:\YUNA\STOP_YUNA.bat`, and `Yuna - Data.lnk` -> `D:\YUNA\data`.
- **Verified Checks (after final edits)**:
  - `cargo test --offline -p yuna-transport --quiet`: `55 passed; 0 failed`.
  - `cargo clippy --locked --offline --workspace --all-targets -- -D warnings`: `0 warnings`.
  - `cargo build --locked --offline --release -p yuna-transport`: `exit 0`.
  - `pnpm --dir D:\YUNA\web-studio test`: `4 passed` (`vitest`); `pnpm --dir D:\YUNA\web-studio run build`: clean (`dist/`).
  - Python (`D:\YUNA-VTuber`): `py_compile` clean + `pytest -q tests/test_yuna_ai_startup.py`: `42 passed`.
  - Live Chrome WebGL CDP capture + RGBA check: [studio_transparent_stage.png](../web-studio/screenshots/studio_transparent_stage.png) (`720x1080`, `vrmLoaded=true`, `body_bg="rgba(0, 0, 0, 0)"`, `0` console errors, `58.3%` pure transparent `a=0` + `41.4%` opaque `yuna.vrm` + `0.32%` edge AA) & [studio_mind.png](../web-studio/screenshots/studio_mind.png) (`1440x900`, `vrmLoaded=true`, `0` errors).

---

# Previous Task — YUNA v2.2 (100% Rust-First & Shared `GLM-4-9B-0414-abliterated`) — COMPLETE & VERIFIED (2026-12-06 16:45)

- **Master Plan Executed**: [YUNA v2.2 Free-Will Master Plan](../docs/YUNA_FREE_WILL_MASTER_PLAN_2026-12-06.md) (Slices `S0 → S6` across Wave 1, Wave 2, and Wave 3).
- **Commits Landed on Branch `feature/phase-17-omni-voice-world-model`**:
  - `379c890`: Wave 1 + Wave 2 Rust Core, Mind/Neuro/Studio Routes (`51` files).
  - `2223d54`: PRISMA v3.0 **Web Studio** (`web-studio/`, `25` files).
  - `48f94d6` + `2b1c780`: Tauri v2 **Desktop Stage** (`desktop-stage/`, `31` files + avatar polish).
  - `7f2c925`: Canonical VRoid model wiring (`16` files — deleted `desktop-stage/src/proceduralAvatar.ts` and SVG character bust in `web-studio`, wired `D:\YUNA-VTuber\avatar\assets\aura_v0\yuna.vrm` via `GET /api/avatar/yuna.vrm`, Tauri `load_default_vrm`, Vite `/yuna.vrm`, and Three.js `@pixiv/three-vrm` WebGL scenes across both `desktop-stage` and `web-studio`).
  - `android/` synced in-place (`MindDto`, `HubViewModel`, `AuraSection`, `LiveDuplexCallActivity`, `VoiceNativeBridge` / `AuraVoiceManager` VAD recovery hooks; pre-existing Android 16 / 0.1.1 owner changes untouched and left uncommitted as requested).
- **Verified Runtime & Test Gates (after final edits)**:
  - Rust workspace (`10` crates): `cargo test --locked --offline --workspace` -> `0` failed; `cargo clippy --locked --offline --workspace --all-targets -- -D warnings` -> `0` warnings; `yuna-transport` release binary built cleanly.
  - Desktop Stage Rust (`desktop-stage/src-tauri`): `cargo test --offline` -> `4` passed (`0` failed); `pnpm run build` -> `exit 0`.
  - Web Studio (`web-studio/`): `pnpm test` -> `4` passed (`vitest`); `pnpm run build` -> `dist/` built cleanly; live release HTTP E2E (`/studio`, `/api/brain/mind-state`, `/api/autonomy/level`, `/api/autonomy/kill`, `/api/world/neuro/status`) -> `200` OK across all endpoints.
  - Python regression (`tests/test_memory_integration.py`, `tests/test_persona.py`, `tests/test_provider_resolution.py`): `90` passed (`NO_PROXY=127.0.0.1,localhost`).
  - Android Gradle (`:app:testStandardDebugUnitTest`, `:app:testAutomationDebugUnitTest`): `BUILD SUCCESSFUL` (`655` tests/flavor verified in Wave 3).
  - Visual Audit Screenshots: [studio_mind.png](../web-studio/screenshots/studio_mind.png), [studio_autonomy.png](../web-studio/screenshots/studio_autonomy.png), [studio_memory.png](../web-studio/screenshots/studio_memory.png), [studio_neuro.png](../web-studio/screenshots/studio_neuro.png), [stage_overlay.png](../desktop-stage/screenshots/stage_overlay.png).
- **Open Optional / Hardware Items**:
  - Dedicated `--features cloud-providers` release build requires cached/online `hyper-tls v0.6.0` (skipped in strict `--offline` mode; default local release binary built cleanly).
  - Live desktop Tauri window launch (`cargo tauri dev`), physical Win32 `RegisterHotKey` press, physical microphone/VieNeu-TTS/Steam game integration remain optional runtime acceptance checks when running live desktop sessions.

---

# Previous Task — Kế hoạch YUNA v2.2 (100% Rust-First) & `GLM-4-9B-0414-abliterated` cho Gemini 4 Hydrogen (2026-12-06)

- **Bản kế hoạch chuẩn thực thi**: [Kế hoạch YUNA v2.2 Rust-First & Shared GLM-4](../docs/YUNA_FREE_WILL_MASTER_PLAN_2026-12-06.md) (chỉ tài liệu, chưa sửa code runtime hay tải model).
- **Quy tắc ngôn ngữ (Bắt buộc)**: Mọi thành phần mới có thể viết bằng Rust **phải viết 100% bằng Rust** trong workspace `Cargo.toml` (`edition = "2024"`, 10 workspace crates + `rust/mobile-rs` + Tauri v2 Desktop Host), giữ **0 Clippy warnings** (`-D warnings`). Chỉ giữ TypeScript/WebGL mỏng cho canvas render (`web-studio/`, `desktop-stage/`), Kotlin Compose cho UI Android, và patch tối giản `D:\YUNA-VTuber\vtuber\conversation.py`.
- **Model Local đã chốt**: **`GLM-4-9B-0414-abliterated` (`Q4_K_M`)** (`mradermacher/GLM-4-9B-0414-abliterated-i1-GGUF`, ~6.17 GB; dự phòng stream `i1-IQ4_XS`, ~5.31 GB) chạy trên `C:\llama-cuda\llama-server.exe` (`build 10615`, CUDA) tại `http://127.0.0.1:8088/v1` với `--alias glm-4-9b-0414-abliterated` do binary Rust `yuna-transport` quản lý, dùng chung cho `D:\YUNA` và `D:\YUNA-VTuber`.
- **Hành động kế tiếp cho Gemini 4 Hydrogen**: Đọc Mục 3 (8 Bẫy Chết Người) và Mục 4 (Bảng Rust-First `S0 → S6`) trong `docs/YUNA_FREE_WILL_MASTER_PLAN_2026-12-06.md`, rồi bắt đầu tuần tự từ **Slice S0 (`S0.1` → `S0.4`)**, chạy đủ `cargo test` + `cargo clippy` + Gate Check sau mỗi sub-step.

---

# Previous Task — Android Developer Console và nâng cấp Aura (2026-12-06)

- Android Developer Console hiển thị `com.hoanthien.yuna.companion` đã đăng ký dưới tài khoản phân phối có giới hạn. Khóa đã xác minh có SHA-256 trùng chứng chỉ ký APK/AAB release. Bản mặc định dùng `com.aura.companion` để cập nhật các cài đặt cũ. Bản gói đăng ký cài riêng và có dữ liệu cục bộ riêng.
- Hoàn tất API 36, AGP 8.10.1 và Gradle 8.11.1. APK và AAB 0.1.1 ở `android/app/build/outputs/registered/` và `android/app/build/outputs/legacy/`. Cả 37 thư viện native mỗi bản qua kiểm tra ELF 16 KB. APK qua `zipalign` và chữ ký v2/v3, AAB qua kiểm tra cấu trúc, chữ ký và `PAGE_ALIGNMENT_16K`.
- Qua 644 kiểm thử JVM mỗi flavor, 102 kiểm thử Python và 16 kiểm thử Rust transport. Orca Android 16 với trang 16 KB qua 12 kiểm thử WebView, SQLite, shortcut, llama.cpp và Vosk. APK ký của gói đăng ký cài và khởi động được trên cùng cấu hình Orca, với bốn shortcut trỏ đúng tên gói.
- Đã sửa hồi phục nhận diện khi dịch vụ ngắt trước lúc nhận giọng nói và ghi lịch sử thoại theo hội thoại, nhánh và tin nhắn gốc. Ca thoại đầu cuối trên OPPO và lần chạy CI GitHub vẫn chờ nghiệm thu.

## Trạng thái các giai đoạn đã triển khai

- P0 — Trên OPPO CPH2251 Android 13, Gemini Web đọc đúng mã trong ảnh PNG. Bản Automation Release cuối đọc được phản hồi ChatGPT Web hoàn tất từ luồng của trình soạn tin. ADB ngắt trước bước đối chiếu mã hiển thị trên OPPO. Máy ảo `Yuna_API35` gắn với Orca qua `9/9` kiểm thử WebView và SQLite, gồm ca so khớp toàn bộ câu trả lời ChatGPT khi trang chưa dựng vùng phản hồi.
- P1 — Đã triển khai lỗi có kiểu, hủy OkHttp, fallback có lựa chọn, bỏ API key cấu hình lúc build, giới hạn log và upload. `642/642` unit test qua cho mỗi flavor và `71/71` pytest qua cho chat/Android. Hai APK release đã build và xác minh chữ ký v2/v3. Workflow Android còn chờ lần chạy trên GitHub.
- P2 — Đã cố định đích và hội thoại theo lượt, truyền ID qua REST/WS trên FastAPI và Rust, dùng đúng ảnh khi thử lại, sửa nhánh và tạo lại. Kiểm thử migration SQLite v1 lên v2 qua trên Android API 35. Hỗ trợ nhiều ảnh đi sau nghiệm thu một ảnh.
- P3 — Đã đưa số đo theo giai đoạn chat và thoại vào bảng chẩn đoán. `16/16` kiểm thử Rust transport và `31/31` kiểm thử Python native wheel qua. Ca gọi trên OPPO dừng ở Android SpeechRecognizer mã 11 trước khi có văn bản hoặc phát âm thanh. Chưa có mẫu độ trễ thoại. Benchmark loopback 40 lượt mỗi tuyến có trong kế hoạch.

---

# Previous Task — Gửi ảnh qua Gemini Web và ChatGPT Web, kế hoạch nâng cấp Yuna (2026-12-05)

- Đã sửa `ModeCapabilities`, `AuraRepository` và hai WebView bridge để gửi ảnh từ composer. WebView đợi đính kèm sẵn sàng trước khi gửi. Thử lại dùng đúng ảnh đã lưu.
- Đã kiểm chứng `636/636` Android unit test trên mỗi flavor `standard` và `automation`, `5/5` test WebView trên máy ảo API 35 với trang mô phỏng và `22/22` pytest cho provider và sync Android. APK Standard Debug đã build và cài trên máy ảo thử nghiệm.
- [Kế hoạch nâng cấp hệ thống](../docs/YUNA_SYSTEM_UPGRADE_PLAN_2026-12-05.md) gồm nghiệm thu ảnh thật, độ tin cậy và CI, hợp đồng đa phương thức, hiệu năng và Rust.
- Nghiệm thu đầu cuối trên phiên đăng nhập thật của Gemini và ChatGPT còn mở. Máy ảo đã dùng dữ liệu kiểm thử riêng và cô lập mạng.

---

# Previous Task: Yuna PRISMA v3.0 Crystal Editorial UI/UX Redesign — COMPLETE, VERIFIED LIVE & PUSHED (2026-12-05 01:15)

Redesigned Yuna's Android UI/UX (especially Control Hub, Bottom Navigation Dock, Chat, Memory, Alarms, Live Call, Theme/Surfaces, Launcher Icon) and aligned Desktop Web Console (`aura_web_ui.html`, `web/companion.js`) to the owner's PRISMA v3.0 Crystal Editorial design language (`E:\Rhythm game (no name yet)\prisma`):

- **Design System & Visual Identity**:
  - Adaptive PRISMA Lavender Mist (Light `#F6F3FA` / `#8E70CE` / `#689CD0` / `#D28CB4`) + Midnight Aetheria Indigo (Dark `#1E1B29` / `#282436` / `#B79EEB` / `#8AB3DA` / `#D99BBE`) in `Color.kt`, `Theme.kt`, `AuraSurfaces.kt`, `res/values/colors.xml`.
  - New `YunaCrystalCrest.kt` geometric crystal emblem across TopAppBar, Hub Hero, Chat Empty State, and Live Voice Call.
- **Hub, Dock & Screen Decluttering**:
  - `HubScreen.kt`: Compact Sanctuary Hero (Crest + greeting + live status + 3-column hairline glance strip + focused `10dp` CTAs), top-bar `● HỆ THỐNG` pill removed, 6 noisy groups consolidated into 3 calm editorial groups + 1 collapsible `Hệ thống & Kết nối nâng cao` drawer.
  - `SettingsComponents.kt` & `AuraCyberDock.kt`: Zero nested bordered icon boxes, uppercase tracked micro-kickers, `14dp` hairline flat glass panels, grounded edge-to-edge frosted bottom dock.
  - `ChatScreen.kt`, `ChatComponents.kt`, `MemorySection.kt`, `AlarmSection.kt`, `GeneralSection.kt`, `AiModePickerSheet.kt`, `ConversationHistorySheet.kt`, `LiveDuplexCallActivity.kt`: unified `1dp` hairline headers, 3 single-line hairline chat starters, single-line Memory search + `+ Thêm` row, `10dp` buttons/tabs, `YunaCrystalCrest` live call orb.
  - `aura_web_ui.html`, `web/companion.js`: aligned Desktop Web Console tokens to Midnight Aetheria Indigo + Lavender/Sky/Sakura + `Manrope`.
- **Verification**:
  - **632/632** JVM unit tests pass on BOTH `standard` and `automation` (`0` failed/skipped).
  - Signed Release APKs (`app-automation-release.apk`, `app-standard-release.apk`) R8-minified, `lintVital` clean, `apksigner` verified (`v2 + v3`).
  - Live visual audit of 6 Light + Dark Release screenshots on `Yuna_API35` GPU emulator (`prisma_final_01`..`06`, `0` crashes), refined 3 micro-flaws caught in pass 1 (Memory search wrapping, Hub mist softness, Chat starter orphan word) and re-verified on signed Release APK.

---

# Previous Task: Full-Stack YUNA `EL4CTEO/fast-anything` v1.5.1 Optimization — COMPLETE & VERIFIED (8 Rust Ports Active, `657/657` Tests Pass) (2026-12-04 16:18)

Applied `fast-anything v1.5.1` across ALL pure-Python hot subsystems of Yuna (`agent/`, `brain/`, `memory/`, `vision/`), verified every port with full replay + held-out + edge-case equivalence (`3,995/3,995` cases, `0` mismatches), and ran 7-round rotated A/A benchmarking (`1.44s -> 1.19s`, `1.2×` end-to-end, `±2.2%` A/A noise):

- **All 8 Verified & Enabled Rust Ports (`fast-anything status`)**:
  - `agent.safety_gate.local_pixel_delta_rgb`: **122×** (`13.6ms -> 111.5µs`, `230/230`)
  - `brain.style._strip_closers`: **14×** (`9.5µs -> 664ns`, `720/720`)
  - `memory.embeddings.hash_embed_batch`: **11×** (`16.1ms -> 1.5ms`, `189/189`)
  - `brain.style._strip_openers`: **6.2×** (`3.8µs -> 613ns`, `720/720`)
  - `memory.embeddings.hash_embed_text`: **4.5×** (`119.8µs -> 26.7µs`, `784/784`)
  - `brain.persona.words_of`: **4.0×** (`6.4µs -> 1.6µs`, `728/728`)
  - `memory.retrieval.RankedRetriever._relevance`: **3.9×** (`8.6µs -> 2.2µs`, `784/784`)
  - `vision.capture._bgrx_to_rgb`: **3.7×** (`722.4µs -> 196.9µs`, `50/50`)
- **Verification**:
  - **657/657** pytest tests pass across all 24 `memory`/`semantic`/`hybrid`/`persona`/`style`/`vision`/`capture`/`safety` test suites (`16/16` `test_safety_gate.py` verified on live Windows desktop).
  - Verified 8/8 Rust active by default AND 8/8 clean Python fallback under `FAST_ANYTHING_DISABLE=1`.
  - Updated `.fast/report.md` & `.fast/report.svg`.
  - Note: Android `fast-anything scan --android com.aura.companion` (method ranking only) skipped because `adb.exe` was not found at local SDK path.

---

# Previous Task: `EL4CTEO/fast-anything` v1.5.1 Integration for YUNA — COMPLETE & VERIFIED (`298/298` Memory Tests, 3 Verified Rust Ports Active) (2026-12-04 15:30)

Built and installed `fast-anything v1.5.1` (`C:\Users\Hoan Thien\.cargo\bin\fast-anything.exe`), profiled Yuna's Python runtime with deterministic workload [`scripts/benchmark_yuna_hotpaths.py`](scripts/benchmark_yuna_hotpaths.py), and ported + mathematically verified + enabled the top 3 pure-Python hot functions in Yuna's memory engine:

- **Verified & Enabled Rust Ports (`fast-anything status`)**:
  - `memory.embeddings.hash_embed_batch`: **11×** faster per call (`16.1ms -> 1.5ms`), **189/189** replay cases exact match (multithreaded std-only RFC 7693 BLAKE2b-64).
  - `memory.embeddings.hash_embed_text`: **4.5×** faster per call (`119.8µs -> 26.7µs`), **784/784** replay cases exact match.
  - `memory.retrieval.RankedRetriever._relevance`: **3.9×** faster per call (`8.6µs -> 2.2µs`), **784/784** replay cases exact match (including Unicode `tokenize` + `STOPWORDS`).
- **Verification**:
  - `pytest` across all 13 memory/semantic/retrieval/episodic test files: **298/298 passed** (`0` failed) with Rust ports enabled.
  - Confirmed `FAST_ANYTHING_DISABLE=1` switches all 3 functions back to pure Python with identical output.
  - Ignored local `.fast/` workspace in `.gitignore` while keeping graceful `ImportError` fallback in `memory/retrieval.py` and `memory/embeddings.py`.
  - Generated `.fast/report.md` and `.fast/report.svg` via `fast-anything bench` & `fast-anything report`.

---

# Previous Task: Web Adapter Yuna Personality + TrustedHTML Multi-Line Bridge Fix — COMPLETE & VERIFIED LIVE (`632/632` Tests, Installed on OPPO `CPH2251`) (2026-12-03 18:30)

Fixed why **Gemini Web** and **ChatGPT Web** produced generic chatbot replies (and why ChatGPT Web leaked `"Thinking"` / Gemini Web hit `TrustedHTML` CSP), verified live on both adapters with `0` crashes, and installed the final signed APK onto physical OPPO `CPH2251` via Wireless Debugging (`192.168.100.4:45081`):

- **Key Fixes**:
  - `PersonaPreferences.kt`, `SharedContextBuilder.kt`, `YunaReplyStylizer.kt`, `AuraRepository.kt`: canonical `"tớ"`/`"cậu"` defaults, authentic `prompts/personality.md` identity + anti-chatbot rules + few-shot examples, end-of-prompt `[Nhắc giọng Yuna: ...]` recency anchor for Web UIs, and code-block-preserving `YunaReplyStylizer` (stripping corporate openers/closers & Gemini `+1` badges).
  - `GeminiWebViewBridge.kt`, `ChatGPTWebViewBridge.kt`: fixed `execCommand('insertText')` truncating multi-line prompts after the first `\n` via 3-stage length-verified (`hasFullPrompt >= 85%`) insertion (`ClipboardEvent('paste')` -> TrustedHTML-safe `createElement('p')` + `textContent` + `replaceChildren()` -> single-line fallback), eliminated `.innerHTML` (`TrustedHTML` CSP safe), and added `isThinkingPlaceholder` + prefix-safe streaming (`curText.startsWith(fullText)`).
  - `strings.xml`: updated `empty_body` to honestly reflect on-device conversation/memory storage across standalone modes.
- **Verification**:
  - `node --check`: both bridge JS scripts `RC=0`.
  - `:app:testStandardDebugUnitTest` & `:app:testAutomationDebugUnitTest`: **632/632** pass (`64` suites, `0` failed/skipped).
  - Python regression (`tests/test_memory_integration.py`, `tests/test_persona.py`): **63/63** pass.
  - Signed Release artifacts (`apksigner` verified `CN=Yuna Companion`, SHA-256 `dae21475...`):
    - `android/app/build/outputs/apk/automation/release/app-automation-release.apk` (`61,326,069` B)
    - `android/app/build/outputs/apk/standard/release/app-standard-release.apk` (`61,325,729` B)
    - `android/app/build/outputs/bundle/standardRelease/app-standard-release.aab` (`84,723,842` B)
  - Live visual verification (`persona_01_gemini_web.png` `10.0s`, `persona_02_chatgpt_web.png` `10.8s`, `0` crashes): authentic warm/witty Yuna `tớ – cậu` replies on both Gemini Web and ChatGPT Web; emulator shut down cleanly afterward; final signed APK installed onto OPPO `CPH2251`.

---

# Previous Task: Yuna Experience Upgrade Plan v2 (`docs/YUNA_EXPERIENCE_UPGRADE_PLAN_2026-12-03.md`) — COMPLETE & VERIFIED LIVE (`631/631` Tests, Signed APKs/AAB Ready) (2026-12-03 14:16)

All 6 release slices (**R1 -> R6**) covering Functional Pillars **F1–F7** and Mobile UI/UX Redesign **UX-01..UX-14** are implemented, unit-tested, signed, and visually verified live on `Yuna_API35` (Light + Dark Mode, `0` crashes):

- **Slices Committed**:
  - **R1 (`f60b1d4`)**: Multi-conversation SQLite WAL+FTS4 store + legacy migration, separated `(conversationId, modeId)` bindings, `ModeCapabilities`, `PersonaPreferences`, `SharedContextBuilder`, `ConversationHistorySheet`, `AiModePickerSheet`, `PersonaSection`, multimodal `image_url`, WebView turn mutex, Level-A UX-01/02/04/05/06/07/08.
  - **R2 (`ce30d3b`)**: Cross-conversation local memory (`MemoryCommandParser`), watermarked `WorkingSummaryBuilder`, Private Chat isolation, message-level `"Nhớ điều này"`, honest `MemoryLoadState` (UX-03), natural-language `"Yuna đang nhớ"` UI (UX-09).
  - **R3 (`cc41d05`)**: Vietnamese `SpeechSegmenter`, bounded sentence TTS queue + partial STT + final dedup + `voiceSpeechRate`, interrupted `"Tiếp tục"`/`"Thử lại"`, `AuraActionDrawer` cleanup (UX-13), redesigned `LiveDuplexCallActivity` unified with `ConversationStore` (UX-12, F3-07).
  - **R4 (`fa131a4`)**: Persistent `AttachmentStore` (EXIF + thumbnail + missing-file resilience + delete cleanup + follow-up vision reference), `ImagePreviewEditorDialog` (90° rotate + crop).
  - **R5 (`1e55ca1`)**: Verified phone action planner & executor (`LocalActionPlanner`, `LocalActionExecutor`, `LocalActionTaskCard`, SHA-256 fingerprint confirmation, disambiguation, anti-replay `UNKNOWN_RESULT`) + UX-10 `AlarmSection` with native Material 3 `TimePicker` & live next-ring summary.
  - **R6**: Edit-message branching + Regenerate assistant reply (`H04`/`F6-05`), single-shot `streamReply` fix, Android 14/15 `AlarmScheduler` `setAndAllowWhileIdle` fallback, `FloatingChatService` Warm Yuna tokens, `GeneralSection` & `ModelsSection` Vietnamese polish.
- **Verification**:
  - `:app:testStandardDebugUnitTest` & `:app:testAutomationDebugUnitTest`: **631/631** pass (`64` suites, `0` failed/skipped).
  - Python regression (`tests/test_memory_integration.py`, `tests/test_persona.py`): **63/63** pass.
  - Signed Release artifacts (`apksigner` verified `CN=Yuna Companion`, SHA-256 `dae21475...`):
    - `android/app/build/outputs/apk/automation/release/app-automation-release.apk` (`61,320,598` B)
    - `android/app/build/outputs/apk/standard/release/app-standard-release.apk` (`61,320,873` B)
    - `android/app/build/outputs/bundle/standardRelease/app-standard-release.aab` (`84,718,202` B)
  - Live `Yuna_API35` visual verification: 15 Light + Dark screenshots inspected via `read_file`, `0` `AndroidRuntime:E` crashes, emulator & `adb` cleanly shut down (`REMAINING_HEAVY=0`).
- **Remaining physical-hardware-only checks**: install signed `app-automation-release.apk` onto physical OPPO `CPH2251` when USB/Wi-Fi connected, and test live speaker/Bluetooth mic audio + lock-screen alarm bell on hardware.

---

# Previous Task: Mobile UI/UX Audit and Experience Plan v2 — Documentation Complete (2026-12-03)

The user asked to rewrite the existing Markdown plan after narrowing the audit/redesign scope to Android mobile. Updated `docs/YUNA_EXPERIENCE_UPGRADE_PLAN_2026-12-03.md` in place: preserved F1–F7 and added sections 18–25 for the audit, 27 existing screenshot links, 14 prioritized findings, visual tokens/Liquid Glass constraints, navigation, per-surface specifications, native Compose technology mapping, phased roadmap and acceptance matrix.

- Documentation only. No app/backend source, dependencies, permissions, build/install or runtime settings changed in this writing task.
- Existing evidence: `artifacts/ui-audit-20261203/android-*.png`; screenshots were taken during the preceding audit, not regenerated for the Markdown update.
- Validation: UTF-8, all 34 relative links and internal anchors resolve, all 27 Android PNGs are linked, code fences balanced. Functional tests and profiling were not run for this document-only change.
- UI UX Pro Max/unslop guidance was read remotely in the audit; neither generator/detector was installed or executed. Do not claim a complete tool-generated audit.
- Unverified: physical-device behavior, dark/large-font/TalkBack/IME, widget, floating overlay, actual notifications and lock-screen alarm. Screenshot APK/source parity has not been rebuilt/reverified.
- No implementation is authorized by completion of this document. Continue with the user's next instruction; do not resume older implementation tasks automatically.

---

# Previous Task: Full-Stack ChatGPT Web Upgrade + Direct Gemini Web (1M Context) Built & Signed (`599/599` Tests) (2026-12-03 08:12)

On 2026-12-03 07:43–08:12, diagnosed why logged-in `startup-v2` ChatGPT Web on physical OPPO (`Hey, emberr. Ready to dive in?`) inserted the prompt cleanly into ProseMirror without triggering submit, upgraded the entire WebView bridge stack, and added standalone **Direct Gemini Web (`direct_gemini_web` · `https://gemini.google.com/app` · 1M context · 0 Server / 0 Key)**:

- **Full-Stack ChatGPT Web Upgrade (`ChatGPTWebViewBridge.kt`, `MainActivity.kt`, `proguard-rules.pro`, `ChatComponents.kt`, `ChatScreen.kt`)**:
  1. **Window-Attached Invisible Host (`PassiveBridgeHostLayout`, `alpha = 0f` behind `ComposeView`)**: Replaced detached `WebView(applicationContext)` hosting with real `MainActivity` Window attachment (`attachToActivity` / `detachFromActivity`, `WeakReference<Activity>`, zero touch interception) so Chromium preserves `visibilityState == "visible"`, 60fps `requestAnimationFrame`, and React 19 / ProseMirror / Sentinel event handling.
  2. **Self-Verifying Multi-Stage Submit & React Fiber Fallback**: Added stale-draft clearing (`selectAll` + `delete`), prioritized `button#composer-submit-button` + rightmost non-excluded composer button, and 4-stage escalation when draft text remains unsent (`.click()` -> `PointerEvent/MouseEvent + form.requestSubmit()` -> `Enter + __reactProps$.onClick/onSubmit` -> Selection re-insert + submit).
  3. **Passive `window.fetch` HTTP Status Monitor (`401`/`403`/`429`)**: Fails fast in ~1s with clear Vietnamese guidance instead of waiting 36s for a DOM timeout.
  4. **Explicit R8 `@JavascriptInterface` Keep Rules & UI Polish**: Kept `AuraBridgeInterface` & `GeminiBridgeInterface` in `proguard-rules.pro`, added `maxLines = 1, TextOverflow.Ellipsis` to `ConnectionLabel` (fixing 3-line subtitle clipping), and surfaced `Mở ChatGPT Web` / `Mở Gemini Web` actions directly on `ErrorBanner`.
- **New Standalone Direct Gemini Web Mode (`GeminiWebViewBridge.kt`, `GeminiWebLoginDialog.kt`, `DirectWebPromptBuilder.kt`, `SettingsStore.kt`, `AuraRepository.kt`, `ChatViewModel.kt`, `HubViewModel.kt`, `HubOverview.kt`, `HubScreen.kt`, `ModelsSection.kt`, `AuraApplication.kt`, `MainActivity.kt`)**:
  - Built `GeminiWebViewBridge` targeting `https://gemini.google.com/app` (Angular/Quill `rich-textarea div.ql-editor`, `button.send-button`, `model-response message-content .markdown`, `model-thoughts` stripping, passive `StreamGenerate` HTTP error detection, prompt-anchored fallback) with expanded `16`-turn × `1200`-char history budget in `DirectWebPromptBuilder`.
  - Built `GeminiWebLoginDialog` (`Đăng nhập Google` + `Dùng ngay`) and wired **5 AI modes** in `AI & Mô hình` (`Gemini Web`, `ChatGPT Web`, `OpenAI API`, `On-Device`, `Server Core`) plus `⋮ → Mở Gemini Web (1M)` in `ChatScreen`.
- **Verification**:
  - `node --check` validated both generated bridge scripts (`NODE_JS_SYNTAX_OK_V2`, `NODE_GEMINI_JS_SYNTAX_OK`).
  - `:app:testStandardDebugUnitTest` & `:app:testAutomationDebugUnitTest`: **599/599** pass (`59` files, `0` failed, `0` skipped — includes new Gemini Web + ChatGPT React submit tests in `DirectWebModeTest.kt`).
  - Signed `app-automation-release.apk` (`61,172,486` B) verified via `apksigner` (`CN=Yuna Companion`, SHA-256 `dae21475...`).
  - **Live Runtime Verification on `Yuna_API35` (`emulator-5554`, signed `cad6ca0` APK, `0` crashes)**:
    - **ChatGPT Web (Window-attached `PassiveBridgeHostLayout` + `OpenAI 429` auto-fallback)**: confirmed `Attached bridge WebView to Activity window host`, single-line unclipped header (`rt_01_launch.png`), and **1,234-char** live Vietnamese reply in **12.3s** + clean `/uc/` pre-reset (`rt_02_chatgpt_reply.png`).
    - **Gemini Web (`1M Context`, Window-attached)**: confirmed unclipped `GeminiWebLoginDialog` loading `https://gemini.google.com/app` (`rt_03_gemini_dialog.png`), Turn 1 live reply (**218 chars in 6.3s**, `rt_04_gemini_reply.png`), and consecutive Turn 2 live reply (**~5s** with continuous context, `rt_05_gemini_turn2.png`), all with `0` `AndroidRuntime:E` crashes. Emulator & `adb` cleanly shut down afterward (`REMAINING_HEAVY=0`).

---

# Current Task: Direct ChatGPT Web Bridge Fixed & Auto-Fallback Verified Live on Orca (`598/598` Tests) (2026-12-03 00:27)

On 2026-12-02 23:30–2026-12-03 00:27, diagnosed and fixed why **Direct ChatGPT Web (`ChatGPTWebViewBridge.kt`)** stayed silent and timed out (`Timeout waiting for assistant response in DOM`), wired seamless automatic fallback from `OpenAI API` (`HTTP 429 insufficient_quota`) to `Direct ChatGPT Web`, and verified live multi-turn streaming end-to-end on the signed Release APK inside Orca Emulator (`emulator-5554`):

- **Root Causes Found Live on `emulator-5554` & Fixed (`ChatGPTWebViewBridge.kt`)**:
  1. **Cookie Banner Submit Collision**: `findSendButton()` used a single `querySelectorAll(..., form button[type="submit"])` in DOM document order, which clicked ChatGPT's cookie banner `Reject non-essential` submit button instead of the composer's `Send message` button. Fixed with priority-ordered lookup scoped to `composerEl.closest('form')` (plus global explicit Send selectors only).
  2. **2026 Mobile Web DOM Attributes (`unauth-mweb` StyleX)**: 2026 ChatGPT mobile web uses `<textarea id="mobile-composer-prompt">`, `data-message-role="assistant"` (replacing `data-message-author-role`), and `data-message-complete` rather than `<article>` / `.markdown.prose`. Added `[data-message-role="assistant"]`, `data-message-complete` instant completion, `textarea#mobile-composer-prompt` / `form textarea` composer lookup, clean DOM text walking (`extractCleanAssistantText`), and a prompt-anchored sibling fallback (`findPromptAnchoredAssistantNode`).
  3. **Hang & Multi-Turn Guest `/uc/` Reset**: Replaced `withTimeout(120_000L)` (which threw `TimeoutCancellationException` and froze `callbackFlow` on `Đang nghĩ...`) with `withTimeoutOrNull(90_000L)` + `try/finally { close() }`, added `onResume()`/`resumeTimers()`, waited for `isPageLoaded` before injecting JS, guarded against empty completion, and auto-reset unauthenticated `/uc/` threads back to `https://chatgpt.com/` after each turn (preserving conversation context via `DirectWebPromptBuilder`).
- **Automatic `OpenAI API -> ChatGPT Web` Fallback (`AuraRepository.kt`, `AuraApplication.kt`)**:
  - Primed `ChatGPTWebViewBridge` in `AuraApplication.onCreate()` for both `isDirectWeb` and `isDirectOpenAi`.
  - Wired `AuraRepository` (`streamDirectOpenAi` & `sendDirectOpenAi`) to automatically fall back to `Direct ChatGPT Web` (`provider = "chatgpt_web_fallback"`) when `api.openai.com` returns `429` / `insufficient_quota` / `hết credit`.
- **Verification**:
  - `:app:testStandardDebugUnitTest`: **598/598** pass (`59` files, `0` failed, `0` skipped); `:app:testAutomationDebugUnitTest`: **598/598** pass (`59` files, `0` failed, `0` skipped — includes new 2026 DOM selector + `429` auto-fallback tests in `DirectWebModeTest.kt`).
  - Signed Release artifacts verified via `apksigner` (`CN=Yuna Companion`, SHA-256 `dae21475...`): `app-automation-release.apk` (`61,154,855` B), `app-standard-release.apk` (`61,153,349` B), `app-standard-release.aab` (`84,297,636` B).
  - **Live Orca Emulator (`emulator-5554`, signed `app-automation-release.apk`)**: verified live streaming replies in both standalone `Direct Web` (`chatgpt_web_direct`: `emu_dw_reply_turn1.png`, `emu_dw_scrolled.png`) and automatic `OpenAI API 429 -> ChatGPT Web` fallback (`chatgpt_web_fallback`) across 2 turns (`73` chars + `204` chars, `emu_signed_turn1.png`, `emu_signed_turn2_retry.png`) with `0` `AndroidRuntime:E` crashes. Physical OPPO `IBCQMB4PTGNZJVTO` is currently detached (`adb devices` shows `emulator-5554` only), so `app-automation-release.apk` is ready for `adb install -r` once reconnected.

---

# Current Task: Standalone Direct OpenAI API Mode (`direct_openai` · `gpt-5-nano` · 0 Server) Built & Installed on OPPO `CPH2251` (2026-12-02 23:23)

On 2026-12-02 22:32–23:23, implemented standalone **Direct OpenAI API (`direct_openai`)** mode so Yuna Android calls `https://api.openai.com/v1/chat/completions` directly via SSE streaming with zero Render/PC server, full in-app API key + cheapest model management, and gitignored local pre-seeding:

- **Direct OpenAI Client & Secure Settings (`DirectOpenAiClient.kt`, `SettingsStore.kt`, `DeviceSettings.kt`, `build.gradle.kts`)**:
  - Created `DirectOpenAiClient.kt`: OkHttp SSE streaming client defaulting to OpenAI's lowest-cost model (`gpt-5-nano`), offering `CHEAPEST_MODELS` (`gpt-5-nano`, `gpt-5.4-nano`, `gpt-4o-mini`, `gpt-4.1-mini`, `gpt-5-mini`, `gpt-4o`), using `max_completion_tokens` (and omitting custom `temperature` on `gpt-5*`/reasoning models), and translating `401` / `429 insufficient_quota` / `404` into actionable Vietnamese errors.
  - Added `directOpenAiApiKey` (redacted in `toString()` and persisted in `EncryptedSharedPreferences`) and `directOpenAiModel` (`gpt-5-nano`), plus `isDirectOpenAi` inside `AuraSettings.isStandalone`.
  - Read optional `yuna.openai.default_key` from gitignored `android/local.properties` into `BuildConfig.DEFAULT_OPENAI_API_KEY` (`""` in clean repo/CI; `git grep` verified `0` leaked keys in tracked files), seeding version `10` installs into `direct_openai` + `gpt-5-nano` locally.
- **Repository, ViewModels & UI (`AuraRepository.kt`, `ChatViewModel.kt`, `HubViewModel.kt`, `HubOverview.kt`, `HubScreen.kt`, `ModelsSection.kt`, `ChatScreen.kt`, `DirectOpenAiKeyDialog.kt`)**:
  - Routed `direct_openai` in `AuraRepository.send()` / `stream()`, updated `ChatViewModel` (`OpenAI · gpt-5-nano`), `HubOverview`, and `HubScreen` (`● OpenAI • gpt-5-nano`).
  - Added `DirectOpenAiKeyDialog.kt` (masked key input with `Hiện`/`Ẩn` toggle + cheapest-first model selector), exposed in both **AI & Mô hình** (`Chế độ AI`, `OpenAI API Key (0 Server)`, `Model OpenAI trực tiếp`) and **ChatScreen** (`⋮ → Nhập OpenAI API Key` + `ErrorBanner` `"Đổi API Key"`).
- **Verification**:
  - `:app:testStandardDebugUnitTest`: **597/597** pass (`59` files, `0` failed, `0` skipped); `:app:testAutomationDebugUnitTest`: **597/597** pass (`59` files, `0` failed, `0` skipped — includes `MockWebServer` SSE + 429/401 + ViewModel tests in `DirectWebModeTest.kt`).
  - Signed Release builds (`apksigner` verified `CN=Yuna Companion`, SHA-256 `dae21475...`): `app-automation-release.apk` (`61,150,517` B), `app-standard-release.apk` (`61,149,771` B), `app-standard-release.aab` (`84,291,866` B).
  - Visually verified on `emulator-5554` (`emu_openai_chat.png`, `emu_openai_models_page.png`, `emu_openai_key_dialog.png`) and installed onto physical OPPO `CPH2251` (`IBCQMB4PTGNZJVTO`, `Success`, `0` runtime crashes).
  - **Operator billing note**: live API probe on the supplied key confirmed `GET /v1/models` (`200 OK`, `100` models including `gpt-5-nano`), while `POST /v1/chat/completions` returned `HTTP 429 insufficient_quota` (`You have no credits remaining`) — topping up credits at `platform.openai.com/settings/organization/billing` or pasting a funded key in `OpenAI API Key (0 Server)` immediately enables live replies.

---

# Current Task: ChatGPT `startup-v2` Black Screen (`height: 0`) & ProseMirror Bridge Fixed (`594/594` Tests) (2026-12-02 20:55)

On 2026-12-02 18:05–20:55, inspected the live authenticated `chatgpt.com` WebView on the owner's OPPO phone via `@webview_devtools_remote` CDP and fixed both root causes behind the post-login black screen and `NEEDS_WEB_LOGIN` error:

- **Fix #1 — Post-Login Black Screen (`html { height: 100% } -> 0px` Collapse in `ChatGptWebLoginDialog.kt` & `ChatGPTWebViewBridge.kt`)**:
  - Live CDP inspection showed authenticated `chatgpt.com` (`startup-v2`) had valid content (`"How can I help, emberr?"`, `467KB` HTML) inside `[container-type:size]` + `overflow: auto`, but Android `WebView` without `MATCH_PARENT` collapsed `html, body` to `height: 0px`, clipping everything to solid black (`rgb(0, 0, 0)`).
  - Restored `MATCH_PARENT` `layoutParams` inside `.clipToBounds()` + `zIndex(2f)` Header/Footer, injected `ENSURE_VIEWPORT_HEIGHT_JS` (`html, body { height: 100vh !important; min-height: 100vh !important; }` when `html` height `< 100px`) on `chatgpt.com` `onPageFinished`, and gave the off-screen `ChatGPTWebViewBridge` WebView an explicit `1080x1920` measure/layout pass (replacing its `0x0` viewport).
- **Fix #2 — Authenticated `startup-v2` ProseMirror Composer & `Send` Submit Button (`ChatGPTWebViewBridge.kt`)**:
  - Live CDP dry-run confirmed authenticated 2026 ChatGPT Web removed `#prompt-textarea` in favor of `div.ProseMirror[contenteditable="true"]` (`role="textbox"`, `aria-label="Ask ChatGPT"`) and enables `button[aria-label="Send"][type="submit"]` when text is inserted via `document.execCommand('insertText', ...)`.
  - Refactored DOM injection into testable `buildStreamConversationScript` supporting `#prompt-textarea` + `div.ProseMirror[contenteditable="true"]` + `[role="textbox"][contenteditable="true"]` + `textarea`, `execCommand('insertText')` with `innerHTML` fallback, retry loop + `Enter` fallback for `button[aria-label="Send"]` / `form button[type="submit"]`, assistant fallback selectors (`.markdown`), and `oai-sc=` / `oai-hlib=true` detection in `hasSessionCookies()`.
- **Verification**:
  - `:app:testStandardDebugUnitTest`: **594/594** pass (`59` files, `0` failed, `0` skipped); `:app:testAutomationDebugUnitTest`: **594/594** pass (`59` files, `0` failed, `0` skipped — includes new test in `DirectWebModeTest.kt`).
  - Rebuilt & signed (`apksigner` verified `CN=Yuna Companion`, SHA-256 `dae21475...`): `app-automation-release.apk` (`61,140,933` B), `app-standard-release.apk` (`61,139,736` B), `app-standard-release.aab` (`84,259,392` B).
  - Live `emulator-5554`: visually verified full `100vh` vertical centering, unclipped Header + Footer (`emu_vh_fix_live.png`), and `0` `AndroidRuntime:E` crashes. OPPO `IBCQMB4PTGNZJVTO` detached during build (`adb devices` currently shows only `emulator-5554`), so the latest signed APK awaits `adb install -r` when reconnected (existing login session cookies in Chromium `CookieManager` will remain preserved on `-r` upgrade!).

---

# Current Task: ChatGPT WebView Login Fixes Verified on `Yuna_API35` & Signed APKs Rebuilt (2026-12-02 17:36)

On 2026-12-02 16:29–17:36, diagnosed and fixed why ChatGPT Web login stalled/failed inside `ChatGptWebLoginDialog` on Android WebView:

- **Unified Browser User-Agent & Cookie Policy (`ChatGPTWebViewBridge.kt`, `ChatGptWebLoginDialog.kt`)**:
  - Added `sanitizeUserAgentForBrowser` / `resolveBrowserUserAgent` (stripping `; wv` and `Version/...` from Chromium's default UA) and shared `configureChatGptWebSettings` across both `ChatGptWebLoginDialog` and `ChatGPTWebViewBridge` so OAuth/ChatGPT do not reject `; wv)` or invalidate UA-bound session cookies.
  - Added `setSupportMultipleWindows(true)` + popup `WebView` overlay (`onCreateWindow` / `onCloseWindow`) preserving `window.opener` for OAuth flows, `shouldOverrideUrlLoading` with `intent://` `S.browser_fallback_url` decoding, touch-focus transfer for soft keyboard input, and `__Secure-authjs.session-token` alongside `__Secure-next-auth.session-token` in `extractSessionCookie` / `hasSessionCookies`.
- **Direct NextAuth Redirect Fallback & Layout Fix (`ChatGptWebLoginDialog.kt`)**:
  - Live `uiautomator` + screenshot diagnosis caught two real UI defects: (1) ChatGPT's mobile `"Log in"` bottom drawer stayed off-screen or stalled grayed-out inside `Dialog`, and (2) `DialogLayout` / `useWideViewPort` clipped the header/footer bounds inside `Dialog`.
  - Replaced `Scaffold` inside `Dialog` with a `Column` bounded by `rootView.getWindowVisibleDisplayFrame`, added `.clipToBounds()` + `zIndex` separation, `BackHandler` history navigation, OAuth/Turnstile hint banner, and a **`Mở trang login`** button (`buildDirectOpenAiLoginScript()` calling `/api/auth/csrf` -> `POST /api/auth/signin/openai`) to open `https://auth.openai.com/oauth/authorize` directly with valid PKCE cookies.
- **Verification**:
  - `:app:testStandardDebugUnitTest`: **593/593** pass (`59` files, `0` failed, `0` skipped); `:app:testAutomationDebugUnitTest`: **593/593** pass (`59` files, `0` failed, `0` skipped — includes 3 new tests in `DirectWebModeTest.kt`).
  - Rebuilt & verified via `apksigner` (`CN=Yuna Companion`, SHA-256 `dae21475...`): `app-automation-release.apk` (`61,139,970` bytes), `app-standard-release.apk` (`61,138,647` bytes), and `app-standard-release.aab` (`84,258,060` bytes).
  - Live `Yuna_API35` (`emulator-5554`): visually verified unclipped Header + Footer (`Mở trang login` & `Dùng ngay` cleanly above gesture bar) and verified tapping `Mở trang login` opens `https://auth.openai.com/oauth/authorize?...` cleanly (`0` `AndroidRuntime:E` crashes in `logcat`; OPPO `IBCQMB4PTGNZJVTO` was detached at handoff so the latest build awaits `adb install -r` when reconnected).

---

# Current Task: Claude-Inspired White-on-Orange Yuna Launcher Icon & Signed `AutomationRelease` Installed on OPPO `CPH2251` (2026-12-02 16:28)

On 2026-12-02 15:40–16:28, updated the Yuna Android launcher icon and deployed the signed `AutomationRelease` variant (`0.1.0-automation`) onto both Orca Emulator (`emulator-5554`) and physical phone `IBCQMB4PTGNZJVTO` (`CPH2251`, Android 13):

- **Refined Launcher Icon (`android/app/src/main/res/values/colors.xml`, `android/app/src/main/res/drawable/ic_launcher_foreground.xml`)**:
  - Updated `ic_launcher_background` to warm Claude-inspired terracotta orange (`#FFDF6D36`) and replaced the foreground vector with a smooth calligraphic white `#FFFFFFFF` **"Y"** monogram matching the owner's double-right-stroke sketch inside Android's `66dp` adaptive safe zone (`<group scaleX="0.73" scaleY="0.73" pivotX="54" pivotY="54" translateX="0.4" translateY="0.2">`) after visually catching upper-tip clipping on Pixel Launcher.
- **Transparent `AutomationRelease` Deployment (No Permission Obfuscation)**:
  - Preserved honest manifest declarations (`ScreenObservationService`, `AuraAccessibilityService`, `AuraNotificationListener`, `SYSTEM_ALERT_WINDOW`, Calendar, Contacts, `RECORD_AUDIO`) without hiding or spoofing permissions from Android OS or Play Protect (`standard` flavor continues to strip Accessibility cleanly for Play Store compliance).
- **Verification**:
  - `:app:testStandardDebugUnitTest`: **590/590** pass (`59` files, `0` failed, `0` skipped); `:app:testAutomationDebugUnitTest`: **590/590** pass (`59` files, `0` failed, `0` skipped).
  - Rebuilt & verified signatures via `apksigner` (`CN=Yuna Companion`, SHA-256 `dae214756777482cbe04d57c969e34635751199e630edf9da39f63eada46e51b`): `app-automation-release.apk` (`61,134,317` bytes), `app-standard-release.apk` (`61,133,548` bytes), and `app-standard-release.aab` (`84,238,812` bytes).
  - Visually verified the live adaptive launcher icon in `emulator-5554` App Drawer, active `Screen observation` / `Agent actions` settings in `AutomationRelease` (`emulator-5554`), and live `0.1.0-automation` launch on physical OPPO `CPH2251` (`IBCQMB4PTGNZJVTO`, `0` `AndroidRuntime:E` crashes in `logcat`).

**Remaining operator-side actions on `CPH2251`**:
- Grant Android Accessibility (`Screen reading` / `Agent actions`) explicitly in OPPO Settings when needed, and sign in via `Mở ChatGPT Web` (`Direct Web`) when connected to Wi-Fi/4G.

---

# Current Task: Standalone Direct ChatGPT WebView Mode (`0 Server / 0 Key / 0 Token`) Implemented & Orca-Tested (2026-12-02 00:37)

On 2026-12-01 23:53–2026-12-02 00:37, implemented Cách 2 (**Direct ChatGPT WebView** — zero Render server, zero API key, zero Access Token) in `D:\YUNA\android` and verified live on Orca Emulator (`emulator-5554`):

- **Direct Web Mode (`SettingsStore.kt`, `DirectWebPromptBuilder.kt`, `ChatGPTWebViewBridge.kt`, `AuraApplication.kt`)**:
  - Added `intelligenceMode = "direct_web"`, `isDirectWeb`, and `isStandalone` (`isOnDevice || isDirectWeb`), allowing `isConfigured = true` without server URL or auth token.
  - Added `DirectWebPromptBuilder.kt` to wrap standalone prompts with Yuna's Vietnamese persona, local time context, and up to 4 settled conversation turns.
  - Updated `ChatGPTWebViewBridge.kt` to work with persistent Chromium `CookieManager` cookies even when manual cookie string is empty, removed silent guest auto-click tricks, and surface `NEEDS_WEB_LOGIN:...` clearly when login or Cloudflare verification is needed.
- **Visible Login WebView & Unified Standalone Routing (`ChatGptWebLoginDialog.kt`, `AuraRepository.kt`, `ChatViewModel.kt`, `HubViewModel.kt`, `HubOverview.kt`, `HubScreen.kt`, `ModelsSection.kt`, `ChatScreen.kt`)**:
  - Created `ChatGptWebLoginDialog.kt` with a visible Chromium WebView (`https://chatgpt.com/`), TopAppBar `Xong` button, and shared `CookieManager` flush + session cookie extraction.
  - Wired `Direct Web` streaming and single-shot paths into `AuraRepository`, bypassed server `/api/telemetry`/`/api/health` calls and suppressed false `"Could not reach Yuna"` banners in `ChatViewModel`, `HubViewModel`, and `HubOverview`.
  - Upgraded `ModelsSection` with 3-way `Chế độ AI` selector (`Direct Web`, `On-Device`, `Server Core`) + `ChatGPT Web trực tiếp` launcher, and added `Mở ChatGPT Web` + contextual error action to `ChatScreen` / `ChatComponents`.
- **Verification**:
  - `:app:testStandardDebugUnitTest`: **590/590** tests pass (`59` files, `0` failed, `0` skipped — including 6 new tests in `DirectWebModeTest.kt`).
  - `:app:assembleStandardDebug`, `:app:assembleStandardRelease` & `:app:bundleStandardRelease` built & signed cleanly (`CN=Yuna Companion`).
  - Orca Emulator (`emulator-5554`): visually verified 3-way picker, `● Direct Web • 0 Server` Hub with zero red error banner, `Đã kết nối · chatgpt-web · 0 server` Chat header, and `ChatGptWebLoginDialog` with accessible `Xong` TopAppBar action (`0` crashes in `logcat`; note Orca VM lacks an external Internet route so live `chatgpt.com` round-trip requires testing on a phone with Wi-Fi/4G).

**Remaining operator-side verification**:
- Re-install updated `app-standard-release.apk` onto `CPH2251` (`IBCQMB4PTGNZJVTO`) over USB, sign in once via `Mở ChatGPT Web`, and verify live `chatgpt.com` reply over real Wi-Fi/4G.

---

On 2026-12-01 23:46–23:48, installed and verified the signed Play-Protect-hardened Release build (`app-standard-release.apk`) directly on the owner's physical Android 13 `arm64-v8a` phone (`IBCQMB4PTGNZJVTO`, model `CPH2251`) alongside Orca Emulator (`emulator-5554`):

- Installed `D:\YUNA\android\app\build\outputs\apk\standard\release\app-standard-release.apk` (`Success`), mapped `adb -s IBCQMB4PTGNZJVTO reverse tcp:8012 tcp:8012`, launched `com.aura.companion/.MainActivity` cleanly (`0` `FATAL EXCEPTION` entries in `logcat`), and verified live Obsidian Dark Mode rendering on the physical phone (`Vision` Hub screen).

**Remaining operator-side gates**:
- Test live chat/voice/alarm directly on the physical phone (`http://127.0.0.1:8012` via USB ADB reverse or HTTPS tunnel), live Warudo scene (port `39539`), live Gemini/Groq API verification, and Google Play Console Internal Testing upload (`app-standard-release.aab`).

---

On 2026-12-01 22:25–23:35, `D:\YUNA` (`feature/phase-17-omni-voice-world-model`) completed full Play Protect / Android security hardening (`Part A`) and Release signing + Play Console distribution setup (`Part B`):

- **High-Risk Permissions & Exported Components Removed (`Part A`)**:
  - Removed `SEND_SMS`, `READ_SMS`, `MANAGE_EXTERNAL_STORAGE`, and `USE_EXACT_ALARM` from `android/app/src/main/AndroidManifest.xml`.
  - Switched `android.send_sms` in `DeviceTaskDispatcher.kt` to open the user's system Messages app (`Intent.ACTION_SENDTO`, `status="composer_opened"`) with zero SMS permissions, updated `DevicePermissions.kt` / `DeviceCapabilityContext.kt` / `DeviceToolDispatcher.kt` / `ToolsSection.kt`, and added Storage Access Framework (`ActivityResultContracts.OpenDocument`) `.gguf` import in `ModelsSection.kt`.
  - Set `android:exported="false"` on `AuraAlarmActivity` and `AuraAlarmReceiver`, extracting a dedicated `AlarmBootReceiver` strictly for `BOOT_COMPLETED`.
  - Added `distribution` product flavors (`standard` vs `automation`) in `android/app/build.gradle.kts`: `standard` removes `ScreenObservationService` and `AuraAccessibilityService` via `android/app/src/standard/AndroidManifest.xml` (`tools:node="remove"`) and locks Accessibility UI controls cleanly (`BuildConfig.ENABLE_ACCESSIBILITY_AUTOMATION = false`).
- **Release Signing, R8 Optimization & Verification (`Part B`)**:
  - Updated `.gitignore` for `*.jks`, `*.keystore`, `android/keystore.properties`, generated persistent gitignored local keystore `android/yuna-release.jks` + `android/keystore.properties` (plus tracked `android/keystore.properties.example`), updated `android/app/proguard-rules.pro` (`tink`/`errorprone`, `vosk`/`jna`, manifest classes), and bumped Kotlin/Gradle heap in `android/gradle.properties`.
  - Verified `:app:testStandardDebugUnitTest` (**584/584**) and `:app:testAutomationDebugUnitTest` (**584/584**) pass (`0` failures, `0` errors, `0` skipped).
  - Built & verified signatures via `apksigner` (`CN=Yuna Companion`, SHA-256 `dae21475...`) for `app-standard-release.apk` (61,113,459 bytes), `app-standard-release.aab` (84,188,617 bytes), and `app-automation-release.apk` (61,114,535 bytes).
  - Installed and tested the signed `app-standard-release.apk` live on Orca Emulator (`Yuna_API35`) against `:8012` `yuna-transport.exe` + `Qwen3-4B`: verified Awareness (`Standard mode`), Models (`Chọn .gguf` SAF), Tools (`Composer Intent`), Connection (`Yuna 0.1.0 answered, running local-openai.`), and live Vietnamese chat with `0` `FATAL EXCEPTION` entries in `logcat`.

**Remaining operator-side hardware/cutover gates**:
- Upload `app-standard-release.aab` to Google Play Console Internal Testing (or distribute signed release APK via `adb install`), physical Android device test, live Warudo scene (port `39539`), physical mic/speaker duplex soak, credentialed live Gemini/Groq test, and production cutover.

---

# Current Task: Unified main repo `D:\YUNA` integrated & verified (ready for hardware acceptance & production cutover)

On 2026-12-01 20:11, `D:\YUNA` (`feature/phase-17-omni-voice-world-model`) safely checkpointed all clean owner source/test/doc work (`451cf2d`, backed up on `backup/pre-commit-9caf0eb` and `backup/owner-checkpoint-20261201`), merged the full 10-crate Rust-first stack (`codex/rust-brain-persona @ 0ca03d5`) at `27a9a5a`, upgraded `D:\YUNA\.venv` to the 6 hardened Rust wheels, fixed `interactive_confirmation=True` in `server/routes/agent.py::get_task_runtime()`, and aligned `rust/yuna-brain` default anchor/style wording (`Yuna (Aura)`) to match `D:\YUNA\brain/`.

**Direct verification inside `D:\YUNA`**:
- **111/111** Rust tests across all 10 crates + `cloud-providers` pass.
- **216/216** Python regression tests across all merged subsystems pass (1 skipped).
- **1,000/1,000** Python-oracle exact parity cases pass (272 full Brain + 728 persona; 1,000-turn in-process Brain benchmark: 174.37 ms Python vs 42.47 ms Rust = **4.11× speedup**).
- Release binary `D:\YUNA\target\release\yuna-transport.exe` + `scripts/run_yuna_rust.py --mode hybrid --enable-agent --identity Yuna` verified directly from `D:\YUNA`.

**Only remaining items require physical hardware / live credentials**:
- Physical Android ADB run, live Warudo scene run (port 39539), physical mic/speaker duplex soak, credentialed live Gemini/Groq check, and backed-up production traffic cutover.

---

# Current Task: Hardware-gated live acceptance & final owner-branch merge (Rust-first implementation complete at 0ca03d5)

`0ca03d5d687c011045c2b04add0f8982328fc814` on `codex/rust-brain-persona` (`test_tmp/yuna-rust-brain-persona-pr`) completes all code-level Rust-first roadmap items (Priorities 1–6) and packages verified Windows x64 candidate `test_tmp/yuna-windows-x64-0ca03d5.zip` (SHA-256 `44e3fc7a4c214702da79f081796622c4c599cb8e03a9bf36818d816f0e1eb473`):
1. **Unified Hybrid Runtime & Launcher**: `yuna-transport` (`YUNA_TRANSPORT_HYBRID=1`) + `scripts/run_yuna_rust.py` + `docs/INTEGRATION_MAP.md` (exact 29-file overlap audit against owner's 1,247 dirty files).
2. **Complete Everyday Native Brain (`yuna-brain`)**: static assets, configured persona (`pronoun_style`, `brainrot`/`humor` ceilings), explicit `Mood`, `CharacterAnchor` (6/20 thresholds), `AuraStyle` + per-session opener variety + filler filter, `persona_validator` (cached static Unicode word regexes), `CURRENT TIME` + `CURRENT APP` + `MEMORY` structured `PromptComposer`, plus opt-in `YUNA_BRAIN_IDENTITY=Yuna` normalization — shared identically across Local, LocalFallback, Gemini, and Groq.
3. **Native Agent & Durable Tool Execution (`yuna-agent`)**: 5-gate `ToolPolicy`, SHA-256 canonical invocation fingerprints, recursive secret redaction, durable SQLite `TaskRuntime`, scoped one-use approval records, startup recovery that never auto-approves sensitive/dangerous steps, postcondition verification, jailed workspace/memory/system builtins, wired into `/api/agent/tools*` & `/api/agent/tasks*`.
4. **Native Memory Consolidation & Autonomy Planner**: `yuna-memory::consolidation` (atomic episodic insert + dedup + decay + noise pruning preserving core memories with FTS5 sync) and `yuna-autonomy::planner` (durable goal continuity, 50-tick soak + restart verified, reflection store).
5. **Native Voice Duplex & Warudo Scene Controller**: `yuna-voice::duplex` (reference-envelope echo suppression + 40 ms barge-in state machine) and `yuna-world::scene` (coordinated VMC OSC + iFacialMocap UDP loopback controller).

**Remaining hardware/operator gates before retiring Python**:
- Connect physical Android device (ADB had 0 devices on 2026-12-01 19:22) and run live Warudo scene (port 39539 closed / Warudo not running on 2026-12-01 19:22).
- Run credentialed live Gemini/Groq inference check and physical mic/speaker duplex soak.
- Merge `codex/rust-brain-persona` (`0ca03d5`) with owner's dirty tree in `D:\YUNA` following `docs/INTEGRATION_MAP.md` (commit owner checkpoint first, then 3-way merge only the 7 Bucket C files) after backing up live production DB.

---

# Current Task: Port native Agent/Tool execution & finalize production cutover (after Unified Native Brain + Hybrid Runtime)

5900268 on `codex/rust-brain-persona` (`test_tmp/yuna-rust-brain-persona-pr`) completes Priorities 1 & 2 end-to-end:
- **Full everyday native Brain (`yuna-brain`)**: configured persona (`pronoun_style`, `brainrot`/`humor` ceilings, disabled mode), explicit `Mood` (`neutral`/`happy`/`curious`/`focused`/`teasing`/`sleepy` + `ACCURACY` clause), `CharacterAnchor` (`WHO YOU ARE` after 6 / 20 messages), `AuraStyle` (`RESPONSE STYLE` + per-session opener variety + code-protected corporate filler stripper), `persona_validator` (coarse pronouns, vocative/self guards, quotes/code protection, ZWJ-aware emoji run collapse, address thinning with cached static Unicode word regexes), `CURRENT TIME` + `CURRENT APP` + `MEMORY` structured `PromptComposer`.
- **Provider-uniform Brain + Native SQLx Memory + Hybrid Runtime (`yuna-transport`)**: Local, LocalFallback, Gemini, and Groq all consume one composed per-turn `Turn.system_prompt_override`; `yuna-memory::hybrid::HybridReader` recalls FTS5 episodic memories directly into `===== MEMORY =====` (with `Send` fix in `rust/yuna-memory/src/hybrid.rs`); `GET/POST /api/brain/mood` and `GET /api/brain/runtime` added; `YUNA_TRANSPORT_HYBRID=1` runs native Rust Chat/Brain/Memory/Health/Mood alongside all 34 bridged Android/FastAPI routes on one listener.
- **Unified launcher & integration audit**: `scripts/run_yuna_rust.py` (`--mode hybrid|native|bridge`) and `docs/INTEGRATION_MAP.md` (exact 29-file overlap classification against owner's 1,247 dirty files in `D:\YUNA`).
- **Verification**: 104 Rust tests + strict Clippy (with & without `cloud-providers`), 272/272 full Brain Python-oracle cases + 728/728 persona oracle cases (1,000/1,000 exact match), 12/12 REST/WS/Failover payload comparisons, 5/5 static asset checks, 6/6 Gemini config boundaries, 38/38 Android bridge auth + restart rehearsal. In-process Brain benchmark (2,000 turns): 346.74 ms Python vs 75.46 ms Rust (37.73 µs/turn, **4.60× faster**).

**Next priority (Priority 3)**:
1. Port Agent & Tool execution contract (`agent/runtime.py`, `agent/task_runtime.py`, `tools/executor.py`: permissions, durable approval scoping, side-effect verification, retry & recovery) into native Rust (`yuna-agent`) and connect tool calling into `yuna-transport` providers.
2. Complete remaining Memory consolidation/decay + Autonomy planner/reflection, physical Voice duplex/echo + Warudo live scene acceptance, then merge `codex/rust-brain-persona` with owner's working tree per `docs/INTEGRATION_MAP.md` for production cutover.

---

# Current Task: Complete configured persona and mood contracts

a4a0757 on codex/rust-brain-persona (test_tmp/yuna-rust-brain-persona-pr) completes default per-turn persona resolution and rendering on the opt-in native local provider. All 728 Python-oracle state/render cases, 12 exact model-payload comparisons across REST/WS and independent sessions with failover, 204 Python persona/validator/style tests, 97 Rust tests and both strict Clippy configurations passed. The packaged executable repeated the 12-turn check. The current ZIP is test_tmp/yuna-windows-x64-a4a0757.zip.

Continue with configured pronoun defaults and dial ceilings, then explicit mood state and hosted-provider integration. The default resolver's context-mode detection is separate from MoodTracker's explicit event state. Preserve existing Python configuration fallback behavior. Native reply validation, tools, context/memory composition and production cutover remain outstanding.

---

# Current Task: Verify native per-turn persona

Worktree test_tmp/yuna-rust-brain-persona-pr, branch codex/rust-brain-persona, based on cee56e1. Persona resolution and rendering are in yuna-brain/src/persona.rs, with language/cue tables in prompts/native-persona.json. All 692 seeded and curated Python-oracle cases match state and rendered text. This currently implements the default settings, with no configured pronoun/dial override.

Opt-in YUNA_LOCAL_PROVIDER_PERSONA=1 adds the per-turn paragraph on native local requests and is copied to local fallback. scripts/verify_native_persona_turns.py verifies complete Python model payloads over REST/WS and two sessions, both primary and fallback. Its first run passed generation but used the wrong REST provider field; corrected to existing provider_id. Full Rust regressions and rebuilt release are running before retrying the script. Check exec outputs before restarting.

Mood remains its existing explicit state/event source. Context-mode classification is part of persona and should not be reported as mood migration.

---

# Current Task: Extend native Brain context after static asset parity

cee56e1 on codex/rust-brain-personality-assets (test_tmp/yuna-rust-brain-personality-assets-pr) provides native static system/personality assembly through all native provider paths. All 97 Rust tests, both strict Clippy configurations, 122 Python prompt/style checks and five REST/WS Python-oracle cases passed. The extracted test_tmp/yuna-windows-x64-cee56e1.zip passed the oracle and full bridge restart rehearsal.

Next inspect Python PromptBuilder, manager and persona state for per-turn context composition and persona/mood integration. Keep identity and simulated state distinct, preserve explicit roles and fallback history, and compare payloads with Python. Native tool execution requires the existing consent and task recovery contracts.

---

# Current Task: Native static personality assets

Worktree test_tmp/yuna-rust-brain-personality-assets-pr, branch codex/rust-brain-personality-assets, based on d6c3ca9. New yuna-brain crate composes system.md and personality.md with Python PromptBuilder section ordering, Python whitespace and universal newline behavior, and a shared 64 KiB startup bound. Existing provider prompt-file settings also accept directories. Gemini local fallback shares the primary's loaded prompt snapshot.

Verify scripts/verify_native_personality_assets.py against the rebuilt release, including five asset cases over REST/WS and mutation after startup. The first pre-final build's smoke failed provider_unavailable. The fixture responds correctly to direct Python requests. Latest full Rust tests pass, including the new Gemini fallback fixture, and a fresh release build is in progress. Check the current exec sessions/results before rerunning. Preserve all current assets, including their existing Aura naming.

---

# Current Task: Remaining native runtime acceptance

The local stack now includes a3701f2 Memory hydration optimization, 9d853ee Android fixture correction and b149ae5 relocated subprocess recovery tests. All 95 Rust tests, 187 extracted-wheel Python contracts, 496 Android JVM tests, and the separate 35-test native recovery/Memory/Autonomy group passed in their recorded runs. The latest ZIP is test_tmp/yuna-windows-x64-a3701f2.zip and the latest branch is codex/rust-crash-parity-tests under test_tmp/yuna-rust-crash-parity-tests-pr.

The whole migration remains incomplete. FastAPI still supplies the production personality, planner, tool execution and other compatibility services. The standalone native provider rejects tool payloads. Remaining work includes native Brain/tool behavior parity, real hosted inference acceptance, continuous duplex voice and echo handling, the target Warudo scene, physical Android acceptance, and backed-up production cutover. ADB had no connected device and Warudo was absent on the last probe. Keep reviewing current implementation before advancing the next native subsystem, with the acceptance table in docs/BASELINE.md as reference.

The broad 4,142-pass run had 19 pre-existing failure IDs and the settings fixture discrepancy fixed later. Four of those baseline failures now pass after correcting child cwd. A complete broad rerun after the latest fixture changes has not been performed.

---

# Current Task: Recover agent crash-test parity in relocated checkouts

The a3701f2 ZIP and 9d853ee Android fixture correction passed their release gates, including 187 installed-wheel Python checks, 496 JVM tests, listener restart, durable notification recovery and read-only-source transcript rehearsal.

Four failures in the broader baseline run launch child Python processes with hardcoded cwd D:/AURA. The migration checkout is D:/YUNA/test_tmp/.... In codex/rust-crash-parity-tests, replace only those child working directories with the test file's repository root. Verify the real subprocess crash/restart and cross-process atomic confirmation cases against their disposable SQLite files, then run the full agent runtime test module.

---

# Current Task: Verify packaged Memory and Android streaming fixture

a3701f2 completes the measured winner-only episode hydration in SQLx. The rebuilt wheel passed 146 Python checks, with all 95 Rust tests passing. The refreshed Windows ZIP is test_tmp/yuna-windows-x64-a3701f2.zip. Finish its installed-wheel, listener restart, durable notification and Gemini configuration checks.

The full Android JVM run exposed a fixture that closed the stream before testing the send guard. codex/rust-android-stream-test at test_tmp/yuna-rust-android-stream-test-pr keeps that test socket open and waits for the actual streamed text while isSending is true. Verify the focused ViewModel class and the full JVM suite, then commit the fixture correction.

---

# Current Task: Profile hybrid retrieval with long episodes

41a19d6 completes the Windows listener rollback/restart rehearsal using the offline provider and a real local Qwen3. It fixes the Android settings-fixture discrepancy found by broad fallback regression and adds CI coverage. The standalone release artifact retains the code from 181706d because the subsequent commit modifies only verification, documentation and test data.

The SQLx semantic scan currently fetches full episode content from all vector candidates. Measure the established short-episode case and a reproducible long-episode case before attempting a winner-only content fetch. Preserve rank, provenance, time/category scope, and the SQLite snapshot. Keep the physical-device, hosted-provider, native tool, renderer, and production cutover gates outstanding.

---

# Current Task: Rehearse release listener rollback and recovery

The extracted 181706d Windows release passed 183 installed-wheel contracts, the 38-route FastAPI startup and real Qwen3 smokes, durable notifications, Gemini configuration, and readonly-source SQLite rehearsals. Verify that the existing FastAPI instance remains usable during a Rust listener stop and that the same client endpoint can reconnect when the Rust listener restarts. Exercise this on loopback from the ZIP and wire the check into Windows CI.

A broad fallback suite is running with package search isolated from the owner's older editable Rust extension. Its exact failed IDs will be compared with the baseline.

---

# Current Task: Rehearse the refreshed Windows release

181706d implements CPAL recording cancellation and playback device-failure propagation. All 95 Rust workspace tests and 155 Python Voice tests passed with the newly built wheel. A silent WASAPI playback probe completed and returned 36.31 ms after cancel. Desktop microphone input remained closed.

The Windows archive was packaged and verified at test_tmp/yuna-windows-x64-181706d.zip, with all seven file hashes checked. Verify the extracted bridge and six installed wheels, compare broad regression results with the pinned baseline, and keep progressing through remaining independent release gates.

---

# Current Task: Native Voice Device Failure Handling

5d09097 adds optional Gemini REST/SSE, secure fixed HTTPS key forwarding, opt-in image/history, bounded local fallback and safe blocked/EOF handling. The Windows release passed six CLI configuration rejections and the 38-route FastAPI smoke. All 91 Rust workspace tests and strict Clippy with and without hosted features passed. Credentialed hosted calls remain pending.

Review input and playback stream fault propagation. Verify that device failure wakes the waiting caller and playback/input does not report successful empty work or lose cancellation. Use synthetic fixtures and the current audio APIs.

---

# Current Task: Rust Gemini Provider and Local Fallback

The isolated codex/rust-native-gemini branch adds Gemini REST/SSE parsing, fixed HTTPS key routing, image validation and terminal safety handling. Verify hosted and no-hosted Rust builds, CLI configuration boundaries, the existing local/Groq regressions, and the released Windows bridge.

---

# Current Task: Windows Release Candidate and Remaining Live Gates

37abbc3 packaged the Windows x64 executable and six freshly built wheels. The verified local file is test_tmp/yuna-windows-x64-37abbc3.zip (SHA-256 fc48c848563041371f8f8699cc322d9029cb066ed2ca34bf32821c9bcec709c3). After extracting and installing into a separate venv, 178 Python contract tests and full FastAPI lifecycle and durable notification smokes passed. The integrity verifier rejected deliberately modified wheel data.

8bc5b52 adds repeat-one benchmark support and validates the exact extracted release bridge against a real local Qwen3 through the existing FastAPI Brain, with all 38 auth paths and selected authenticated endpoint results checked. Two exact-repeat runs returned matching text, median prefill 104.25x and 104.38x, and TTFT p95 130.97x and 128.48x. The varied-prompt result remains 44.06x median TTFT and 13.17x median complete reply. Recovery from a saved static prefix is benchmark-only.

The production release has not switched over. Remaining live gates include provider/tool native parity, continuous physical voice, the target Warudo renderer scene, and owner-branch deployment with real data backup. The isolated FastAPI bridge remains the candidate integration path.

---

# Current Task: Production Local Inference and Release Acceptance

ce9caff reports numeric Qwen3 stage timings and measured 44.06x median / 46.19x p95 user-visible first chunk speedup with equal reply digests across 24 turns per mode. Prefill was 51.05x median. A single identical-repeat sample reached 109.17x for prefill. The separate slot recovery run measured 5.10x from model readiness through first chunk including restore, using a disposable 787 MiB file.

Real FastAPI lifespan plus the Rust release passed 38 auth responses, readiness, Vietnamese chat, and authenticated reads. The discovered mock stdout encoding error was fixed by removing raw prompt logging. Database copy rehearsals verified 1,052 original rows, 29 tables, and 106 existing schema objects. 88 Rust tests, strict Clippy, 31 native Python checks and 3 isolated prompt/provider tests passed.

Remaining: release package validation and production native parity for hosted providers, tools, continuous voice and Warudo. Current deployment is untouched.

---

# Current Task: Production Local Inference Performance

d4d05d0 is the last verified Android bridge release. Measure same-input output parity while isolating model versus transport latency, and rehearse recovery of the static Qwen3 model prefix across process starts. Preserve all production settings during the experiment.

---

# Current Task: Native Backend Acceptance Gates

d4d05d0 exercised all 38 Android HTTP operations on one Windows release listener with every bridge option enabled. All matched FastAPI's authorization rejection status, body, and challenge. Reviewed routes outside the Android contract stayed closed. The authenticated flows and WebSocket are covered by the independent smoke tests.

Rust-direct production cutover still needs live hosted-provider and tool parity, deployment memory migration, continuous voice validation, and the target Warudo scene. The physical Android device was absent from ADB and Warudo was not running. Keep the tested FastAPI compatibility path available pending these checks.

---

# Current Task: Combined Android Bridge Rehearsal

25c10ff completes all 38 Android HTTP routes and the chat WebSocket in opt-in bridge mode. Windows release build, 88 Rust tests, strict Clippy, 145 focused Python tests and seven loopback smokes passed. The settings and provider regression suite also passed 222 tests on ae17733.

Exercise the complete route table concurrently in a single Rust listener against disposable FastAPI state. The Rust-native backend cutover still has separate provider, agent/persistence, voice, and renderer acceptance gates.

---

# Current Task: Android Screen and Device Transport

ae17733 adds five Android settings/provider operations with independent admission. The loopback fixture verified settings PATCH/reset, the offline provider probe and encrypted synthetic key management. The bridge matches 33 of 38 Android HTTP operations; 88 Rust tests and strict Clippy passed.

Relays for the last Android endpoints must preserve screen consent and multipart payloads, device long-poll duration, and existing agent authorization and run boundaries. Exercise them with synthetic requests and offline fixtures.

---

# Current Task: Android Settings and Provider Transport

fbe37ff verifies the eight Android memory mutations via FastAPI on disposable SQLite. All 28 currently configured bridge routes match the Android declarations. The integrated five smoke scripts, 88 Rust tests, strict Clippy and 11 focused Python memory tests passed.

Extend bounded opt-in transport for existing Android settings and provider operations. Preserve methods and provider name encoding, existing auth and secret masking. Use disposable settings and synthetic locally handled credential fixtures during verification.

---

# Current Task: Android Memory Transport

7861df1 adds four Android sync writes to the bounded opt-in bridge. FastAPI and SQLite passed registration, replay, pull and acknowledgement, conflict resolution, request-size and authentication smoke. 88 Rust tests, strict Clippy, and 36 Python sync tests passed. Optional route coverage is now 20 of 38 Android HTTP operations.

Inspect Android memory API write and delete contracts, and verify an optional relay on disposable app state with the existing FastAPI authorities.

---

# Current Task: Android Sync Transport

7a29e27 adds optional single-request llama.cpp token counting. The release build, 88 Rust tests, strict Clippy, and matched 24-turn real Qwen3 A/B passed. Token preflight dropped from 8.318 to 6.448 ms median. First-chunk median fell 35.742 to 33.948 ms and p95 rose 47.533 to 49.983 ms. Prefix caching remains the primary observed gain.

Extend the bounded loopback bridge to cover the four outstanding Android sync methods. Retain the current FastAPI auth, signature/replay handling, and conflict resolution with test state.

---

# Current Task: Direct Local Token Budget

c5b59cb documents the repeated Qwen3 improvement and that 22 Android operations remain direct. On codex/rust-direct-token-budget, add an opt-in exact token count via llama.cpp's input_tokens route. Existing preflight remains available for older servers and the current timeout, output reserve and complete-history trimming stay in force.

Run the native streaming A/B and exact count comparison on the same llama.cpp binary, model, prompt, and settings. Record deltas separately from prefix reuse.

---

# Current Task: Latest Release Benchmark and Remaining Cutover Gates

812fe0f wires the optional SQLx transcript writer into completion of native REST and WebSocket chat. The Windows release binary passed restart, explicit interruption, cross-transport supersession and failed-write rollback. An online backup rehearsal preserved the schema and 1,052 original rows, adding just the two synthetic rows. The release smoke also passed the notification restart contract.

The repeated Qwen3 release benchmark passed digest parity and measured 38.19x median and 32.74x p95 first-chunk improvement. All 38 Retrofit operations still match FastAPI. The optional Rust bridge carries 16 of them.

Full runtime cutover still requires native provider/tool parity, the remaining 22 Android operations, and hardware acceptance for voice and Warudo. Keep runtime switches opt-in while those checks are open.

---

# Current Task: Native Transcript Completion

bd4406b adds a session-scoped SQLx primitive for appending the user and assistant rows in a single SQLite statement. 87 Rust tests and strict Clippy passed. The 39-test integrated Python run passed on c0965de using the final memory wheel.

Keep the shared Python ORM transaction ownership. Connect the new writer only to explicit native turn completion after checking cancellation, per-session ordering and terminal failures.

---

# Current Task: Memory Write Compatibility

c0965de relays the existing Android notification APIs in optional bridge mode. Verified process restart, lease rejection and acknowledgement replay, and actual WorkManager delivery on the API 35 emulator. The app logged one active notification and SQLx stored the acknowledgement.

Inspect the existing Python repository write contract. Identify a focused optional SQLx writer that can participate in the same schema, preserve existing data and fallback semantics, and be validated on a database copy.

---

# Current Task: Android Notification Transport

690220f adds the opt-in simulated routine with a separate SQLite identity and authenticated diagnostics. Windows wheel, 86 Rust tests, strict Clippy and 11 focused Python tests passed. The missing-wheel run passed three tests and skipped five native cases before one further runtime test was added.

Allow the Rust loopback bridge to carry the existing Android notification claim, acknowledgement and legacy poll contracts. Preserve upstream authorization and durable scheduling. Verify the real FastAPI worker and the Rust bridge together on disposable state.

---

# Current Task: Simulated Daily Routine

a47467f adds the release gate matrix and verifies actual abrupt process exit after committing a proactive notification. The integrated wheel suite passed 101 tests.

Add a small durable simulated routine without offering external tools or making claims of real experience. Reuse the configured application clock, the daemon, and dedicated SQLx storage. Verify restart, daily rollover, and snapshot provenance.

---

# Current Task: Production Path Acceptance Boundaries

db068eb atomically commits an opted-in scheduled send, notification and cooldown history in one SQLite database. 84 Rust tests and strict Clippy passed. Python passed 162 selected tests and a separate 6-test schedule run that includes server configuration selection.

Use the verified stack to run an integrated release comparison and identify production rollout blockers. Review voice, world, and autonomous lifecycle dependencies before applying any real config changes.

---

# Current Task: Preserve Proactive Delivery Across Restart

c4bc8de adds 11 explicit authenticated Android read routes behind the loopback bridge option. 83 Rust tests, strict Clippy, release and both FastAPI smoke modes passed. Inventory matches all 38 Retrofit operations, with 25 remaining outside the bridge after enabling reads. Android hardware was not connected.

Trace send ledger and event publication ordering against the existing durable outbox and schedule. Address any genuine restart or storage failure gaps using the existing policy, retaining the legacy client contract.

---

# Current Task: Android Read-only Compatibility Routes

4f9958b provides native health and readiness. 82 Rust tests, strict Clippy, Windows release and FastAPI bridge smoke passed. A real Qwen3 fallback made readiness change 503 -> 200 -> 503 as it started and stopped, and served an authenticated chat. The broad Python run through 2a2e317 passed 4,132 with the exact baseline's 22 failures.

Use the Retrofit inventory to extend the bridge with explicitly approved read-only compatibility paths. Verify path parameters, query parameters, streaming/body bounds and upstream authentication. Keep mutation routes out of this slice.

---

# Current Task: Native Readiness After Performance Work

dd55f6a completes the performance checkpoint. Cache control and startup prefill have exact input or output checks on Qwen3 4B Vulkan. 81 Rust tests and strict Clippy passed. Vulkan median first chunk improved 39.63x and p95 129.14x in 24 varied turns per mode. Native startup prefill reduced first-turn median to 52.053 ms with startup increasing to 2425.488 ms. CUDA failed exact reply parity.

Resume native readiness on the performance branch. Expose Android-compatible authenticated health, and a bounded unauthenticated readiness check using local model /health with optional fallback. Keep model metadata and chat capacity out of the public probe.

---

# Current Task: Local Inference Performance

User reprioritized latency and requested a 100x improvement. ffed62e adds explicit prompt-prefix caching for both local Rust and loopback Custom providers and a matched A/B script. 80 Rust tests, strict Clippy and 72 selected Python tests passed. Initial Qwen3 4B Vulkan A/B of six prompts measured 40.19x lower median TTFT and 131.82x lower p95 TTFT while a broad Python regression was also running. Reply digests matched; the robust benchmark now compares input digests too.

Repeat under controlled load, compare CUDA if supported on the same GPU and publish separate TTFT and complete-response metrics. The native runtime readiness worktree branches from 2a2e317 and is paused with no source edits.

---

# Current Task: Native Runtime Readiness

2a2e317 connects desktop expressions to the optional Rust VMC adapter. 212 Python tests with the wheel, 61 focused fallback passes with one skip, 79 Rust workspace tests and strict Clippy passed. The UDP loopback p95 was 32.187 ms over 40 changes. Real Warudo rendering remains pending. A broad fallback regression is currently running in the world worktree.

Expose native liveness and readiness separately from the FastAPI bridge. Preserve Android health keys and auth. Test primary and fallback model readiness with a bounded local probe, and verify parity on a real local model.

---

# Current Task: Runtime Warudo Expression Adapter

bc4fc66 adds opt-in input activity during an explicitly opened Windows capture. 79 Rust tests, 210 Python tests with the wheel and 148 fallback tests with two expected skips passed. The synthetic input fixture reaches onset after two active 20 ms frames. The microphone was never opened during acceptance.

Connect the existing AvatarController expression output to the Rust VMC adapter behind an explicit desktop renderer choice. Keep Windows preview, localhost-only transport, bounded coalescing and lifecycle reset. Verify against an ephemeral VMC receiver before any real renderer run.

---

# Current Task: Voice Activity and Interruption

1592314 connects native read-only hybrid retrieval to the existing memory pipeline. 78 Rust tests, 145 native Python tests, and 144 fallback tests (one native test skipped) passed. Rehearsal preserved 1,052 rows across 29 tables. On the existing ten-query fixture, retrieval metrics matched and p95 measured 1.325 ms Python versus 0.392 ms with the native wheel.

Trace the normal capture and playback lifecycles. Connect speech activity to playback cancellation only when the existing opt-in voice configuration explicitly arms capture. Verify synthetic duplex and safe lifecycle without opening the owner's microphone.

---

# Current Task: Read-Only Hybrid Memory Runtime

d819b9d adds the explicitly selected Groq text preview. 78 Rust workspace tests, strict Clippy with and without the feature, Windows release and bridge smoke passed. Public Groq endpoint TLS verified (401 without credentials). The provider SSE contract used synthetic loopback data.

Expose the existing Rust FTS5 and cosine ranking through a read-only pool and integrate it at the existing Python memory ranking boundary. Use a migrated copy for verification, existing embedding-provider configuration, and retain fallback when the index or wheel is unavailable.

---

# Current Task: Native Hosted Provider Contract

9621012 wires optional SQLx notification claim and acknowledgement into FastAPI and Android. 77 Rust, 160 isolated Python and 496 Android JVM tests passed. Coverage includes reopening a pending lease, fencing stale acknowledgements and legacy interoperability. On-device display awaits a hardware run.

Add a native opt-in Groq text provider using the existing OpenAI-compatible SSE decoder. Verify the HTTPS configuration and text stream against synthetic fixtures without sending private content or using paid credentials.

---

# Current Task: Durable Notification Delivery

3f290fe verifies Rust bridge health and readiness against FastAPI. All 36 Retrofit routes match the 80-operation OpenAPI inventory. The bridge covers two Retrofit routes, the chat WebSocket and readiness. 77 Rust tests and strict Clippy passed.

Expose the existing SQLx notification outbox to FastAPI behind configuration. Preserve the legacy destructive poll API and add leased claim and acknowledgement for updated Android clients. Keep the existing policy as decision authority.

---

# Current Task: Android Health and Readiness Through Rust Bridge

d777b38 preserves confirmation for sensitive and dangerous work during server startup recovery. 52 selected tests passed. Safe synthetic fixture work ran, and the unconfirmed action waited for approval.

Add explicit FastAPI upstream health and readiness forwarding for Android connectivity checks. Preserve status, authentication and response schema. Check route inventory before broadening beyond these read-only probes.

---

# Current Task: Preserve Consent During Startup Recovery

dd55ed0 connects opt-in sentence streaming to desktop and FastAPI lifecycle. 271 focused Python tests passed. Local WASAPI plus synthetic synthesis emitted the first playback-timed frame before stream completion and produced exactly two clips for two sentences.

Check the startup-only execution policy. A previously unconfirmed sensitive or dangerous durable action should wait for approval after restart. Preserve safe work and valid stored confirmations.

---

# Current Task: Wire Streaming Voice at Runtime

9c5cfc6 adds opt-in llama.cpp template/tokenizer budgeting. 76 Rust tests, strict Clippy and the live Qwen3 fallback/legacy smoke passed at 256 tokens. Oversized old pairs are trimmed and oversized current inputs receive the existing context error.

Connect the existing correlated StreamingSpeaker to the runtime behind voice.tts.streaming, with early speech and no duplicate terminal speech. Test provider ordering and shutdown on the normal service entry points.

---

# Current Task: Native Text Context Budget

fc9aae4 adds opt-in JPEG/PNG vision. Real SmolVLM 256M Q8_0 on llama.cpp b12774 identified both synthetic colors and rejected MIME mismatch.

Use llama.cpp's chat template and tokenizer to measure text turns before inference. Trim only whole oldest exchanges, keep editable system identity and current input, and leave image budgeting to the multimodal provider.

---

# Current Task: Native Local Vision Contract

b602785 adds read-only legacy transcript SQLx parity. c12d5f1
connects it to the authenticated native context builder. All 74
Rust tests, strict Clippy and a live Qwen3 legacy/fallback smoke
passed. Rehearsal verified the SQLite fixture bytes stayed equal.
Broad fallback suite had 4122 passes and exactly the baseline's
22 failed IDs, with the two known collection errors excluded.

Implement opt-in local vision for typed inline JPEG/PNG data.
Verify both client routes against a fixture and real SmolVLM,
using generated images and no app screenshot.

---

# Current Task: Read Legacy Transcript Through SQLx

afbe80d adds timed native model failover before reply output. The
Qwen3 4B live proof passed both session-history directions through
the secondary endpoint. 71 native-feature Rust tests and Clippy
passed. 44b800f and d87a85e record the baseline and resource probe.

Implement a read-only Rust repository for existing session-scoped
messages. Handle pre-session schemas and verify ordering, isolation
and the exact Python contract against disposable fixtures.

---

# Current Task: Native Brain Provider Failover

b367756 scopes Agent approval to an exact durable invocation and
keeps existing confirmations authoritative on restart. 185 focused
Python consent, verification and recovery tests passed. The broad
fallback rerun is in test_tmp/yuna-rust-agent-regression.log.

Add opt-in secondary local inference for native text. Fail over only
before reply output, feed the same turn history, and surface the
provider/model actually used. Preserve cancellation and timeouts.

---

# Current Task: Scope Durable Agent Approval to One Invocation

b0e01b4 adds case-sensitive Warudo model expression mapping and
bundled VMC values. 70 native-feature Rust tests and strict Clippy
passed. Renderer integration remains a separate live acceptance gate.

Fix shared executor.confirm mutation in durable task dispatch. Keep
the existing fingerprint/consumption and capability/verification
gates, and ensure stored confirmations are respected after restart.

---

# Current Task: Model-Mapped Warudo Expression Preview

9b64954 connects Edge playback to a mouth envelope timed from WASAPI.
69 native-feature Rust tests, strict Clippy and 265 Python tests passed.
Real audio output and an ephemeral UDP receiver verified opening,
completion and a 25.68 ms close after an explicit interrupt.

Add model-mapped expression packets using Warudo's documented VMC
receiver. Keep the existing mouth-only scene and Python avatar state
authority. Review production readiness and Agent safety parity next.

---

# Current Task: Voice to World Playback Timing

7e1c5b5 adds the Rust Warudo mouth sender. 67 Rust workspace tests
and strict Clippy passed. Generated packets matched the existing
Python implementation on 225 amplitudes, and a loopback receiver
proved bounded coalescing and rejection of stale turn frames.

Connect an opt-in mouth envelope preview to the first WASAPI
audible timestamp, close on finish and cancellation, and verify
loopback timing. Warudo rendering still requires a real scene run.

---

# Current Task: Rust Warudo Mouth Adapter

946a14c correlates stream events and rejects stale audio fragments.
149 voice-cancellation, event and machine-turn tests passed. The
streaming speaker branch keeps existing startup and duplex behavior.

Warudo Steam build 24066794 is installed. The existing saved scene
and Python mouth bridge use iFacialMocap UDP at 127.0.0.1:49983.
Implement a bounded Rust adapter for that wire contract, compare
packets with Python, and exercise local ordering and coalescing.

---

# Current Task: Turn-Correlated Voice Streaming

2f54092 adds the opt-in native Edge MP3 player. 137 installed-wheel
Voice tests passed, plus 135 fallback tests with two expected skips.
A real silent MP3 completed over WASAPI and cancellation returned in
20.48 ms. Evidence: test_tmp/yuna-rust-wasapi-mp3-probe.json.

Keep existing StreamingSpeaker and ConversationManager. Correlate
stream events before queueing audio. Preserve the user's untracked
voice/duplex implementation. Inspect the installed Warudo interface
and build a model-mapped loopback adapter as an independent slice.

---

# Current Task: Connect Rust Playback to Existing Edge TTS

91bb40d adds the optional CPAL STT wheel and fallback. 50 native Voice/CLI
tests passed, and fallback passed 49 with one native-only skip. 73b792c
adds an acoustic energy gate and cancellable PCM playback. 65 Rust tests
and strict WASAPI/Python Clippy passed. The real output probe completed
silent playback and returned 17.27 ms after requesting interruption.

Add bounded MP3 decoding for Edge's existing temporary file output.
Keep the configured provider and the existing default player. Then
evaluate turn-correlated streaming cancellation and Worlds.

---

# Current Task: Opt-in CPAL Capture for Existing STT

5e17b5e adds bounded PCM conversion and WASAPI discovery and capture.
The real probe found default stereo 48 kHz float input and output.
62 Rust tests and strict Clippy passed. Synthetic conversion of one
second of audio had 0.429 ms p95. Device discovery did not open streams.

Expose capture through the existing optional PyO3/Maturin pattern.
Preserve microphone mock and sounddevice paths. Then implement and
test bounded audio activity and interruptible playback.

---

# Current Task: Rust Voice Capture Foundation

c07ddce integrates the optional Rust schedule wheel into AuraDaemon.
59 Rust tests and strict Clippy passed. The installed native wheel ran
164 focused Python tests. The fallback run passed 160 with 2 expected
native-only skips. Existing policy still owns notification decisions.

Start Phase 6 with bounded audio conversion, Windows CPAL default
device discovery and capture. Use the existing Whisper PCM contract.
Keep CPAL opt-in and use synthetic audio for deterministic tests.

---

# Current Task: Bridge Rust Proactive Scheduling to the Existing Policy

58c81d5 implements persistent proactive cadence, fenced claims, retry
backoff and atomic notification completion. 59 Rust tests and strict
Clippy passed. Version 1 outbox rows survived the additive upgrade.

Expose the schedule to the existing Python daemon in opt-in mode.
Preserve Python ProactiveEngine and its ledger as policy authority.
Keep lease/ack delivery behind its separate parity gate.

---

# Current Task: Rust Durable Proactive Schedule

add260b adds the SQLx notification outbox preview. 56 Rust tests and
strict Clippy passed, including subprocess exit and lease recovery,
cross-pool deduplication and failed-ack fencing. Synthetic durable
enqueue/claim/ack p95 was 4.708 ms over 100 release samples.

Next add persistent cadence and fenced claims for proactive ticks.
Reuse the Python policy and keep existing TaskRuntime responsible
for tasks and side effects. Validate restart and offline work locally.

---

# Current Task: Durable Rust Notification Outbox

d86ba02 fixes duplicate proactive delivery through daemon plus event bus.
Polling now evaluates policy only if the daemon is unavailable. The new
regressions failed before the fix and all 161 focused tests passed after.

Next implement a SQLx notification outbox preview with durable stable IDs,
exclusive timed claims and acknowledgements. Verify concurrency, expiry
and restart with synthetic data before wiring an API or Android.

---

# Current Task: Autonomy Delivery Parity and Durable Outbox

Rust hybrid recall is complete as an opt-in library preview at 5f1e50f.
50 Rust tests and strict Clippy passed. On the release fixture with
400 eligible stored vectors, 120 runs produced 1.384 ms median and
1.571 ms p95 for hybrid recall, excluding query embedding generation.

Use existing AuraDaemon and ProactiveEngine. Prove one notification
per decision through the server outbox and separate fallback polling
from daemon-owned scheduling. Rehearse a durable outbox independently.

---

# Current Task: Rust Hybrid Memory Retrieval

Read-only SQLx inventory bab9390 matched Python on the live SQLite store.
The FTS5 migration a8af1ac is verified against an online scratch snapshot.
Both runs preserved 1052 legacy rows, 29 tables and all 106 schema objects.
All 48 Rust tests and strict Clippy passed. Targeted Python Memory tests
had 158 passes and 2 failures, both reproduced at 447cd75.

Next combine the FTS5 rankings with existing stored episodic embeddings.
Keep provider execution separate and preserve category, future-date and
provenance rules. Production uses its current Python memory path.

---

# Current Task: Rust SQLite Memory Baseline

Native chat history is complete locally at 447cd75. 44 Rust tests,
strict Clippy, and the release build passed. Local Qwen3 4B recalled
synthetic history across both transport directions and isolated a
fresh session. Evidence: test_tmp/yuna-rust-native-history.json.

Begin Phase 4 with a read-only SQLx baseline against legacy memory.db.
Compare SQLite metadata, integrity results and aggregate counts with
Python. Then exercise the first schema migration on a scratch fixture.

---

# Current Task: Rust Brain Prompt and Session Cancellation

Opt-in typed native prompt commit 26267d9 and structured Python prompt
commit 4ed9e39 are complete locally. The Qwen3 4B six-prompt comparison
matched all reply digests with and without structured Python prompt roles.
Focused Python verification passed 126 tests. Broad fallback verification
passed 4105 tests, with the same 22 failing IDs as the baseline.

Commit 5e594b1 adds native per-session supersession across REST and WS.
All 42 Rust workspace tests and strict Clippy passed. FastAPI owns the
bridge's turn lifecycle.

Next add opt-in, bounded, in-memory native conversation history using
the same session registry. Only the active turn can commit a completed
reply, preserving a linear order across REST and WS.

---

# Current Task: Rust Local Provider and Brain Context Budget

Local commits 58a146b and 1fd53e9 add opt-in async SSE inference and
measure the actual provider payload. All 37 Rust and 118 focused Python
tests passed. The real Qwen3 4B model confirmed REST/WS reply parity
between FastAPI direct and Rust bridge over 12 turns per route. Native
text-only inference also works on the same weights.

Both Python chat routes use 6417 prompt tokens with this model and
1647 tokens of headroom after reserving 128 response tokens in an
8192-token context. Prompt cache brought warm direct WS first-chunk
latency down to ~35 ms in the repeated-prompt proof. A cold run with
the same benchmark revision is running for cross-run hash comparison.

Start Phase 3 with the provider message role boundary and opt-in trusted
system prompt file for the native text preview. Preserve the existing
Python prompt assets and application behavior.

---

# Current Task: Rust Chat Bridge to Python Brain

The loopback-only FastAPI chat bridge is complete locally on
codex/rust-chat-bridge at 7fef0b1. The two chat routes forward to
the existing FastAPI authority without replay or provider-side changes.
Production remains on its existing FastAPI entry point.

Verified the release executable against the real ConversationManager
with an in-memory transcript and fixed provider: two non-stream provider
calls (one failure), one stream, and two user plus two assistant saves.
All 31 workspace Rust tests and the 85 selected Python tests passed.
The loopback fixture measured median added latency of 0.152 ms REST
and 0.119 ms to the first WebSocket chunk, 120 turns per route.
Hosted CI, live external providers and cutover are pending.

---

# Current Task: Yuna Rust Chat Transport

Phase 2 starts with the previously approved fixture-backed REST and WebSocket
chat slice in the isolated local codex/rust-transport worktree based on 4d0a22a.
Build a loopback Axum/Tokio preview and compare Android-visible responses to
the existing FastAPI routes with the same fixed provider response.

The slice is complete locally at 4f2f409. The fixture matches both the
foundation FastAPI routes and the current Python worktree. All 27 Rust
workspace tests (12 transport) and 14 Android client JVM tests passed.
Cargo formatting, Clippy with warnings denied and the release build passed.

The release executable and the fixture-backed FastAPI server were each
exercised for 120 REST turns and 120 WebSocket turns on loopback. Rust
median was 0.355 ms for REST and 0.163 ms to the first WS chunk, compared
with 0.692 ms and 0.339 ms for the Python fixture. The numbers exclude
provider inference. Raw timings are in test_tmp/yuna-rust-transport-benchmark.json.

The preview still uses the deterministic provider. Live Brain/provider
integration and transport cutover are later checkpoints.

---

# Current Task: Yuna Rust Foundation

The first Rust-first change set is in progress. Use the existing streaming,
temporal and sync crates, preserve the application's Python entry points,
and verify clean wheel builds and both import paths before transport work.

Commit 4d0a22a is ready on the local codex/rust-foundation branch.
All three Windows release wheels build from its isolated worktree. Its
parity suite passed 147 tests in each mode. Cargo passed 15 unit tests
and the Android JVM suite passed all 493 tests. The 15 additional native
sync route/runtime tests passed.

The broader Python comparison finished with the same 22 failing test IDs
in both worktrees, 4,071 passing on 9caf0eb and 4,102 on 4d0a22a. Both runs
excluded the two test files whose imports are missing on 9caf0eb.

The foundation change set is complete locally. Wheels were installed only in
the verification environment. The local benchmark showed ~1.99x faster
sentence aggregation and ~1.63x faster plain JSON payload hashing, with
mixed results for other calls. The later transport phase remains separate.

---

# Current Task: YUNA Live Interactive Multi-Turn Conversation Verification

**Status**: 100% OPERATIONAL, TESTED LIVE & AUDITED (5/5 TURNS PASSED ON AGY_PC)  
**Authoritative Plan**: `c:\Users\Hoan Thien\Downloads\YUNA_ARGON_AGY_PANGOLIN_UNIFIED_PLAN.md`  
**Date**: 2026-11-22 20:22  
**Verification Mode**: Live Interactive Dialogue over FastAPI `/api/chat` Section 7.1 Contract  

## Key Fixes Applied:
1. **Yuna True Identity Alignment**:
   - Updated `prompts/personality.md`, `brain/style.py`, and `brain/consistency.py` with `Name: Yuna`. Yuna immediately acknowledges herself as Yuna when addressed, maintaining peer companion tone.
2. **Windows File Lock Resilience (`WinError 32`)**:
   - Added `ignore_cleanup_errors=True` to `tempfile.TemporaryDirectory` in `brain/providers/antigravity_inference.py`.

## 5-Turn Live Conversation Results (All via `agy_pc` on LAN):
- **Turn 1 (Greeting & Identity)**: User: *"Chào Yuna! Cậu có ở đó không đấy?"* -> Yuna: *"Tớ đây chứ đâu, Hoàn Thiện! Theo ghi nhớ trước đây, vẫn đang online cùng cậu trên con Katana 15 đây này. Hôm nay có gì hay muốn làm hay cần tớ xem cùng không?"*
- **Turn 2 (Banter & Celebration)**: User: *"Hôm nay tớ vừa tối ưu và chạy pass toàn bộ test rồi nè, cậu thấy tớ đỉnh chưa? (¬‿¬)"* -> Yuna: *"Toàn bộ test suite xanh mượt luôn á? Đỉnh thật sự đấy chứ, không uổng công ngồi cày cuốc. Thế là codebase ngon lành rồi, giờ tính deploy lên luôn hay cậu muốn quẩy tiếp tính năng gì mới nữa?"*
- **Turn 3 (Technical Consultation)**: Yuna accurately explains Python GIL bypass, zero GC overhead, sub-millisecond vector/entity search latency, and memory safety of 11 Rust crates.
- **Turn 4 (Empathy & Caring)**: Yuna detects fatigue and provides warm, comforting support: *"Gập máy lại nghỉ xíu đi cậu, cày cả ngày thế mắt nào chịu nổi. Test xanh hết rồi, máy móc cứ để đó không chạy mất được đâu..."*
- **Turn 5 (Farewell & Sleep)**: Yuna signs off warmly: *"Đi ngủ sớm cho hồi sức đi bro, cày cả ngày nay xứng đáng được nghỉ rồi. Chúc Hoàn Thiện ngủ ngon nhé, mai dậy lại chiến tiếp!"*

## Conversation Ecosystem Test Results:
1. **Persona & Provider Policy Engine (`core/ai_provider_policy.py`)**:
   - `YunaPersonaSpec`: Verified canonical "cậu - tớ", playful, warm, lightly teasing friend tone with zero corporate servile tone.
   - `AiProviderRouter`:
     - `STRICT_AGY` (PC online): routed to `agy_pc` via LAN (`source_verified=True`).
     - `STRICT_AGY` (PC offline): routed to `agy_managed_cloud` (`source_verified=True`).
     - `STRICT_AGY` (AGY down): fail-closed with `AgyUnavailableError` (zero silent fallback).
     - `HYBRID_WITH_CONSENT`: strictly blocked without explicit user consent (`ConsentRequiredError`).
     - Deduplication: verified replay drop via `register_dedupe_key`.

2. **Dynamic Pronouns, Register Continuity & Context Modes (`brain/persona.py`)**:
   - Pronoun detection: `CAU_TO`, `TUI_BRO`, `MINH_BAN`, and coarse pronouns ("tao/mày") sanitized to casual peer.
   - Conversational continuity: signal-free turns ("ok tiếp đi") preserve the established register.
   - Mirrored shift: user changing to "bro" immediately shifts assistant to `TUI_BRO`.
   - Context Mode classification: 6/6 modes verified (`DEBUGGING`, `TECHNICAL`, `SUPPORTIVE`, `EXCITED`, `SERIOUS`, `CASUAL`).

3. **Persona Output Validation & Subtractive Styler (`brain/persona_validator.py`, `brain/style.py`)**:
   - Subtractive filter `AuraStyle`: strips corporate openers ("Certainly!", "I'd be happy to help") and closers ("Let me know if you need anything else").
   - Persona Validator: corrects coarse address ("mày" -> "cậu", "tao" -> "tớ") and collapses excessive emoji spam to single seasoning.

4. **Multi-Turn Context Compaction (`brain/compaction.py`, `brain/conversation.py`)**:
   - Verified `/compact`: 20 turns compacted down to 7 turns with concise summary and prompt token release.

5. **Server REST Section 7.1 Contracts & Edge Cases (`server/routes/chat.py`, `server/models.py`)**:
   - Fixed payload validation bug in `server/models.py` by adding `field_validator` on `message` (rejecting empty string, oversized >10,000 chars, dicts missing `content`, and non-string/non-dict types with 422).
   - `POST /api/chat`: verified Section 7.1 structured message `{"role": "user", "content": "..."}` returning `provider_id="agy_pc"`, `transport_id="LAN"`, `source_verified=True`.
   - 54/54 server unit tests passing (100%).

6. **Streaming Sentence Aggregation & duplex-rs Lipsync (`brain/streaming.py`)**:
   - `SentenceAggregator`: verified token streaming sentence aggregation and punctuation boundary splitting.
   - `duplex_rs`: verified audio energy DSP and proportional mouth opening.

7. **Desktop Mascot Banter & Manga Speech Bubble (`avatar/speech_bubble.py`)**:
   - Verified all 11 context categories (`vscode`, `terminal_error`, `music`, `poke`, `pick_up`, `drop`, `late_night`, `morning`, `idle`, `mic_on`, `mic_off`).
   - Circadian rhythm adaptation: 2am late night drowsy warning vs 9am morning energy.
   - Manga speech bubble rendered with rounded corners and pointing tail.

8. **Mobile Companion Dialogue Screen & Vietnamese Typography (`core/mobile_sim.py`)**:
   - Renders 1080x2400 high-res dialogue view with Anthropic Claude aesthetic.
   - Vietnamese diacritics rendered without tofu (`▯`), including kaomoji `(¬‿¬)`.

9. **Quy Tắc Thép Proof Artifacts**:
   - Master 4K Panoramic Board: [yuna_full_conversation_test_board.png](file:///d:/YUNA/yuna_full_conversation_test_board.png)
   - Mobile Chat Viewport: [yuna_full_chat_test_viewport.png](file:///d:/YUNA/yuna_full_chat_test_viewport.png)
   - Desktop Bubble Frame: [yuna_full_chat_desktop_bubble.png](file:///d:/YUNA/yuna_full_chat_desktop_bubble.png)


## Verification Scope & Outcomes:
1. **Native Rust Engines**:
   - `duplex_rs`: Audio DSP, RMS energy, and VAD lipsync verified.
   - `coordinates_rs`: Screen-to-NDC coordinate normalization verified.
   - `temporal_rs`: Circadian time-of-day cycles (morning -> afternoon -> evening -> night) verified.
   - `semantic_rs`: Vector similarity & KNN retrieval verified.
   - `sync_rs`: Canonical JSON serialization determinism verified.
2. **AI Provider Policy**:
   - `STRICT_AGY` fail-closed (raises `AgyUnavailableError`, zero silent fallback).
   - `HYBRID_WITH_CONSENT` (mandates user consent, transparent provider labeling).
   - Persona spec verified ("cậu - tớ", playful, honest capability disclosure).
3. **Device Pairing Security**:
   - `yuna-pair-v1` ephemeral challenge QR, zero Google credentials/DPAPI, challenge-response HMAC-SHA256, anti-replay, cryptographic revocation.
4. **Cloudflare Gateway & Pangolin**:
   - Scoped port 8000 isolation, strict rejection of Argon ports (4980..4988).
   - Gateway `/healthz`, `/v1/models`, `/v1/chat/completions` (JSON & SSE), Managed Antigravity endpoints verified.
5. **Server REST Contracts**:
   - `GET /healthz`, `GET /api/device/capabilities`, `GET /api/sync/pull?cursor=0`, `POST /api/chat` Section 7.1 contract verified.
6. **Desktop AI Companion Mascot**:
   - Gravity free fall, taskbar floor collision, active window title bar collision & perching on VS Code, poke squish (0.72) and elastic spring recovery, screen watcher title inspection, and `duplex_rs` lipsync.
7. **Mobile Simulator Multi-Screen Surfaces**:
   - 4 full-resolution (1080x2400) screens rendered: Sanctuary Hub, Chat Dialogue with Vietnamese diacritics & kaomoji `(¬‿¬)`, Settings & Diagnostics, Live Call Voice Orb.
8. **Quy Tắc Thép Proof Artifacts**:
   - Master 4K Panoramic Proof Board: `yuna_full_test_06_master_panoramic_board.png`
   - Individual proof images synced to artifacts directory.  

## Swarm Verification Summary:
- **verifier-policy**: PASSED (15/15 tests in 1.57s).
  - Verified `STRICT_AGY` fail-closed, zero silent fallback, decoupled transport & provider.
  - Verified `yuna-pair-v1` challenge-response AES-256-GCM, zero extraction of Google desktop credentials/DPAPI in QR.
- **verifier-gateway**: PASSED (15/15 TS tests + 6/6 Python tests in 0.81s).
  - Verified Cloudflare Worker Gateway endpoints `/healthz`, `/v1/models`, `/v1/chat/completions` (JSON & SSE, 1MB limit, 429 Retry-After, secret redaction).
  - Verified Managed Antigravity endpoints `/v1/yuna/agent/interactions*` (returns BLOCKED when unprovisioned, continue endpoint with dual auth headers).
  - Verified Pangolin Zero-Trust tunnel & Newt connector (scoped to port 8000, rejects internal Argon ports).
- **verifier-runtime**: PASSED (28/28 pytest in 20.39s + `verify_unified_architecture_live.py` exit code 0).
  - Verified Section 7.1 Server REST contracts (`GET /api/sync/pull?cursor=...`, structured dict message and response metadata).
  - Verified Desktop Pet Companion Win32 physics, window perching, poke squish, music dance, and `duplex_rs` lipsync.
  - Audited 4 real-world visual proof images under Quy Tắc Thép.

## Final Metric:
- **Automated Tests**: 102/102 tests passed across Python & TypeScript.
- **Visual Proofs Audited**: 4/4 passed with 100% Vietnamese typography & true-friend persona fidelity.  

## Review & Audit Findings Fixed:
1. **Local PC Provider Routing Bug**:
   - `AiProviderRouter.resolve_provider`: When `pc_online=True` and `agy_pc_available=True` but neither `lan_connected=True` nor `pangolin_connected=True` was explicitly specified, `pc_transport` evaluated to `None`, mistakenly throwing `AgyUnavailableError`.
   - **Fix**: Defaulted direct reachable PC transport to `TransportMode.LAN` (or `request.preferred_transport`). Added regression test `test_strict_agy_pc_default_local_transport`.
2. **P4 Sync Ingress `cursor` Parameter**:
   - `GET /api/sync/pull`: Previously required `node_id` in query params and crashed with 422 when invoked via the Section 7.1 specification `GET /api/sync/pull?cursor=...`.
   - **Fix**: Supported `cursor` parameter alias mapped to sequence offset, and made `node_id` optional. Added integration test `test_sync_pull_with_cursor_param`.
3. **Unified Logical Chat Contract**:
   - `POST /api/chat`: Rejected structured dict messages `{"role": "user", "content": "..."}` with 422, and omitted Section 7.1 response metadata (`request_id`, `provider_id`, `source_verified`, `transport_id`).
   - **Fix**: Updated `server/models.py` (`ChatRequest` and `ChatResponse`) and `server/routes/chat.py` to accept structured messages and return Section 7.1 metadata. Added integration test `test_chat_unified_logical_contract`.
4. **Device Pairing REST Endpoints**:
   - `core/device_pairing.py` was previously unmounted in the FastAPI server.
   - **Fix**: Implemented `server/routes/pairing.py` and mounted `/api/device/pair/*` in `server/main.py`. Added comprehensive integration test `test_device_pairing_routes_integration`.
5. **Gateway Multi-Turn Interaction Continuation**:
   - `services/yuna-gateway`: Missing `POST /v1/yuna/agent/interactions/:id/continue` per Section 7.3.
   - **Fix**: Implemented continue endpoint with both `Authorization: Bearer` and `x-goog-api-key` headers. Added automated test (14/14 passed).
6. **Visual & Ergonomic Quality (Quy Tắc Thép)**:
   - Fixed text overflow `:800` on Settings diagnostic card.
   - Fixed missing Vietnamese diacritic glyph boxes (tofu) in Chat by routing through Unicode-complete font definitions (`Times New Roman` / `Segoe UI`) and kaomoji `(¬‿¬)`.
   - Generated and inspected real-world screenshots:
     - `d:/YUNA/yuna_unified_companion_proof.png`
     - `d:/YUNA/yuna_unified_chat_proof.png`
     - `d:/YUNA/yuna_unified_settings_proof.png`

## Verification Record:
- **Python Targeted Suite**: 87/87 passed (100% pass rate).
- **Gateway Suite**: 15/15 passed in 26ms (100% pass rate).
- **Total Automated Passing Tests**: **102 tests**.
- **Live Verification Script**: [scripts/verify_unified_architecture_live.py](file:///d:/YUNA/scripts/verify_unified_architecture_live.py) passed 100%.
- **Native Rust Crates**: `duplex_rs`, `coordinates_rs`, `temporal_rs`, `semantic_rs`, `sync_rs` verified intact.
- **Section 7.2 & 7.3 Adherence**: Verified 100% compliant and audited by verifier-gateway.

## Visual Proof Verification Artifacts (Quy Tắc Thép):
- **Live Conversation Master Proof Board (2560x1440)**: [yuna_live_conversation_proof_board.png](file:///d:/YUNA/yuna_live_conversation_proof_board.png)
  - View 1: Turns 1 & 2 (Greeting & Banter with Memory Recall of Hoàn Thiện & Katana 15)
  - View 2: Turns 3, 4 & 5 (Technical Explanation of 11 Rust Crates, Fatigue Empathy & Warm Farewell)
  - View 3: Desktop Companion Chibi Perched on VS Code with Manga Speech Bubble
  - View 4: REST Protocol Audit & Telemetry (`FastAPI /api/chat` Section 7.1 Real Run, 0% Corporate Boilerplate, 100% Vietnamese Typography)
- **Live Chat High-Res Mobile Viewport (1080x2400)**: [yuna_live_chat_proof_viewport.png](file:///d:/YUNA/yuna_live_chat_proof_viewport.png)
- **Architectural Multi-Tier Test Board (2560x1440)**: [yuna_full_conversation_test_board.png](file:///d:/YUNA/yuna_full_conversation_test_board.png)
- **Visual Inspection Audit**: 100% Passed. Zero tofu boxes (`▯`), zero missing glyphs, clean margins and typography (Times New Roman / Segoe UI), exact adherence to Quy Tắc Thép.


## 2026-12-03 ? Project audit and upgrade priorities

Audit only; no application source changed by this audit. Report: `docs/AUDIT_2026-12-03.md` (HEAD b8267e5 plus dirty working tree). Confirmed local default API key embedded in both existing release APK DEX files; no key value logged. Priorities: remove release key seeding, disable release WebView debugging, triage 11 pip-audit flagged packages, repair contract tests/Android CI, harden SSE cancellation and completion, bounded FastAPI upload, explicit Web fallback choice, consistent context/memory.

Verification: default Rust workspace 99 passed / 0 failed / 5 ignored; focused Python 124 passed / 2 failed / 1 skipped. Failures are stale expected route count and chat response keys, not demonstrated auth bypass or duplicate action execution. Broad Python run interrupted at ~29% with 9 failure markers; no complete-suite result. Android blocked by Kotlin build file lock, not a diagnosed source compile error. pip check passed. CodeGraph status fails with missing status column; no rebuild performed. Existing application changes preserved. Logs: `artifacts/audit_20261203_*`. No fixes implemented; pending upgrade work is listed in report.


## 2026-12-03 - Detailed experience upgrade plan (planning only)

User explicitly requested a detailed Markdown plan only. Created `docs/YUNA_EXPERIENCE_UPGRADE_PLAN_2026-12-03.md` against HEAD `cad6ca0`: all seven experience areas, existing architecture/reuse map, proposed data and adapter contracts, 10 phases, 63 work items, 46 mapped functional requirements and 46 acceptance scenarios, metrics, migration/sync strategy, rollout/rollback and unresolved decisions. Verified section links, referenced source paths, requirement/scenario traceability, Markdown fences and whitespace. CodeGraph status remains unusable (missing status column); no index rebuild.

No application source/config changes, dependency installation, builds, migrations, functional test runs or deployment performed for this planning task. Plan is a review draft, not implementation authorization. Next action: wait for the user to review or explicitly request implementation of a selected slice. Existing project architecture/status is unchanged.
