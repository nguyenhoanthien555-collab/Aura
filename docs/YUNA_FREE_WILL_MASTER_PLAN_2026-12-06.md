# Kế hoạch nâng cấp toàn diện YUNA v2.2 — 100% Rust-First Free-Will Embodied Companion & Shared `GLM-4-9B-0414-abliterated` Blueprint

Ngày: 2026-12-06 (Phiên bản v2.2 — **100% Rust-First** tối ưu cho **Gemini 4 Hydrogen**)  
Phạm vi: Toàn bộ hệ sinh thái trong Rust workspace [Cargo.toml](../Cargo.toml) (`edition = "2024"`, 10 workspace crates + [rust/mobile-rs/Cargo.toml](../rust/mobile-rs/Cargo.toml) + Tauri v2 Desktop Host), phục vụ cả `D:\YUNA` lẫn `D:\YUNA-VTuber`.  
Tài liệu liên quan: [Kế hoạch nâng cấp hệ thống (05/12/2026)](YUNA_SYSTEM_UPGRADE_PLAN_2026-12-05.md) · [Kế hoạch trải nghiệm di động (03/12/2026)](YUNA_EXPERIENCE_UPGRADE_PLAN_2026-12-03.md)

## Chốt Quyết Định Kỹ Thuật (Locked Decisions — v2.2)

1. **Model Local Chính (Đã chốt)**: **`GLM-4-9B-0414-abliterated` (`Q4_K_M`)**
   - Nguồn khuyến nghị: `mradermacher/GLM-4-9B-0414-abliterated-i1-GGUF` → `GLM-4-9B-0414-abliterated.i1-Q4_K_M.gguf` (~6.17 GB).
   - Dự phòng cùng họ khi bật game nặng / Warudo / TikTok LIVE Studio (`free VRAM < 6,700 MiB`): `GLM-4-9B-0414-abliterated.i1-IQ4_XS.gguf` (~5.31 GB) — **cấm tuyệt đối** để `llama-server` tràn lớp sang 15.7 GB RAM hệ thống.
2. **Shared Local Gateway (Đã chốt)**: `C:\llama-cuda\llama-server.exe` (`version: 0.2.0-dev build 10615`, CUDA) do binary Rust trong `yuna-transport` quản lý vòng đời tại `http://127.0.0.1:8088/v1` với `--alias glm-4-9b-0414-abliterated`, phục vụ **cùng lúc** cả `D:\YUNA` và `D:\YUNA-VTuber` (chỉ nạp 1 bản trong VRAM).
3. **Nguyên tắc 100% Rust-First (Bắt buộc cho Gemini 4 Hydrogen)**:
   - Toàn bộ thành phần mới có thể viết bằng Rust **phải được viết 100% bằng Rust** trực tiếp trong workspace [Cargo.toml](../Cargo.toml) (`edition = "2024"`, `resolver = "3"`): LLM Gateway Supervisor, GBNF Tool Envelope, PAD Emotion + Drives, Priority Impulse Arbiter, Inner Monologue Heartbeat Loop, Autonomy Dial `L0–L4` + Global Kill-Switch, Bi-Temporal Graph + Letta Core Memory + `yuna_diary`, `VedalAI/neuro-sdk` WebSocket Server + Mock Game Client, Screen/WASAPI Audio Stimulus Observer, Full-Duplex Voice Silero VAD / WebRTC AEC / Clause TTS Client, Tauri v2 Desktop Host, và Android Native Audio/VAD bridge trong `rust/mobile-rs`.
   - **Ranh giới ngoài Rust (chỉ giữ nơi nền tảng hệ điều hành/trình duyệt bắt buộc)**:
     1. `web-studio/` & `desktop-stage/` WebView canvas: lớp React/TypeScript/WebGL mỏng chỉ để render giao diện PRISMA v3.0, Live2D Cubism 5 và `@pixiv/three-vrm` (toàn bộ state, WS, Win32 click-through, hotkey nằm ở Rust Tauri v2 & Axum `yuna-transport`).
     2. `android/`: Kotlin Jetpack Compose chỉ lo UI/Activity lifecycle, đẩy xử lý audio/VAD/native sang `rust/mobile-rs` (`16 KB ELF aligned`).
     3. `D:\YUNA-VTuber\vtuber\conversation.py`: patch tối giản (~10 dòng) để gửi `response_format: REPLY_SCHEMA` sang cổng `:8088` do Rust quản lý.
     4. Thin PyO3 / FastAPI shims: chỉ giữ khi cần tương thích ngược với bộ kiểm thử hoặc route Python hiện hữu.

---

## 1. Tổng hợp nghiên cứu GitHub & Diễn đàn (Neuro-sama & Hệ sinh thái mở 2025–2026)

Đối chiếu kiến trúc từ **Vedal987 / Neuro-sama**, repo chính thức **`VedalAI/neuro-sdk`** (`Govorunb/gary`, Randy/Tony), **`moeru-ai/airi`**, **`Open-LLM-VTuber`**, **`yuri-os/YuriOS`**, **`Rukafuu/LiraVtuber`**, **`Alradyin/wallie-V2`**, **`Project Glitch`**, **`Letta/MemGPT`**, **`Zep/Graphiti`**, **`LiveKit/Pipecat`**, **`VieNeu-TTS`** với hiện trạng mã nguồn `D:\YUNA`:

| Trụ cột | Neuro-sama & Cộng đồng Top GitHub làm thế nào? | Thực trạng YUNA hiện tại & Nơi nâng cấp Rust |
| :--- | :--- | :--- |
| **1. Dòng ý thức & Tự quyết (Agency)** | Không chờ người dùng hỏi. Dùng **Tick Loop / Inner Monologue** (`YuriOS`, `Project Glitch`) + **Drives** (*Boredom, Curiosity, Energy*) + **PAD Emotion** (*Pleasure–Arousal–Dominance*). AI tự suy nghĩ thầm và *tự quyết* có nên lên tiếng, ngắt lời hay làm việc khác không. | [proactive/engine.py](../proactive/engine.py), [daemon/supervisor.py](../daemon/supervisor.py) chỉ có tick kéo 60s; [brain/mood.py](../brain/mood.py) giữ enum tĩnh. **Nâng cấp thẳng vào Rust `yuna-brain` + `yuna-autonomy`**. |
| **2. Giao tiếp Game & Thế giới (`Neuro-SDK`)** | `VedalAI/neuro-sdk` chuẩn hóa WebSocket: `actions/register`, `context` (`silent: true`), `actions/force`, `action`, `action/result` để chơi *Minecraft, Buckshot Roulette, Inscryption, Among Us...* | Đã có [rust/yuna-world/src/lib.rs](../rust/yuna-world/src/lib.rs) (VMC/Warudo), nhưng **chưa có Neuro-SDK Server**. **Xây 100% bằng Rust trong `yuna-world` + Axum `/ws/neuro`**. |
| **3. Thoại Full-Duplex `< 450ms`** | **WebRTC AEC** (khử vang loa, không cần tai nghe) + **Silero VAD** + **Semantic Turn Detection** (`LiveKit`/`Pipecat`) + **Streaming TTS cảm xúc** (**VieNeu-TTS v3/v4** hoặc **Gemini Live S2S**). | [voice/duplex/live_orchestrator.py](../voice/duplex/live_orchestrator.py) dùng VAD năng lượng; Android còn vướng lỗi `SpeechRecognizer` mã 11. **Nâng cấp `rust/yuna-voice` + `rust/mobile-rs`**. |
| **4. Trí nhớ tự biên tập & Bi-Temporal** | **Letta (MemGPT)** (AI tự sửa Core Memory) + **Zep/Graphiti** (đồ thị **lưỡng thời gian** `valid_from` / `valid_to` / `invalidated_at`) + **Reflection Sleep Cycle**. | [memory/graph.py](../memory/graph.py) lưu triple tĩnh; [memory/dream.py](../memory/dream.py) chỉ ghép trích đoạn thô. **Xây engine SQLx mới trong `rust/yuna-memory` + tool trong `rust/yuna-agent`**. |
| **5. Tính cách & Kiểm soát lời nói** | Dùng model ít kiểm duyệt / fine-tune trọng số kết hợp **2 tầng Filter** (GBNF schema / filter nhanh + cho AI tự "chữa cháy" đúng vai nhân vật). | Phụ thuộc prompt ([prompts/personality.md](../prompts/personality.md), [prompts/system.md](../prompts/system.md) còn xen chữ `Aura`). Chốt **`GLM-4-9B-0414-abliterated`** + GBNF Rust wrapper. |
| **6. Cơ thể số & Frontend sống động** | `Project AIRI` & `Open-LLM-VTuber` dùng **Tauri v2 / WebView2 trong suốt + Click-Through** chạy **Live2D Cubism 5 / VRM 3D** 60fps, lip-sync phoneme/RMS, gaze tracking + **Mind Studio**. | Bị phân mảnh: [aura_web_ui.html](../aura_web_ui.html) (2.086 dòng), [avatar/desktop_pet.py](../avatar/desktop_pet.py), [web/mascot_3d.html](../web/mascot_3d.html). **Gom về `desktop-stage/` (Tauri v2 Rust) + `web-studio/` nhúng thẳng vào `yuna-transport`**. |

---

## 2. Kiến trúc mục tiêu: YUNA v2.2 "100% Rust-First Free-Will Companion"

```mermaid
flowchart TB
    subgraph SENSORY["1. Kênh Cảm Giác Rust Native (Stimulus Bus)"]
        S1["yuna-voice / mobile-rs (WebRTC AEC + Silero VAD + STT)"]
        S2["yuna-world Screen Observer + Vision VLM"]
        S3["yuna-world Neuro-SDK WS + Social Bridges"]
        S4["Phone Telemetry + temporal-rs Circadian Clock"]
    end

    subgraph MIND["2. Hệ Thần Kinh Tự Chủ 100% Rust (Cargo Workspace)"]
        Q["yuna-autonomy::arbiter (Priority Impulse Queue + Suppression)"]
        PAD["yuna-brain::emotion_pad (PAD 3-Axis + 4 Drives)"]
        S1F["yuna-transport::glm4_envelope -> GLM-4-9B-0414-abliterated :8088"]
        S2D["yuna-autonomy::inner_mind + planner (System 2 Deep Mind)"]
        MEM["yuna-memory (SQLx Bi-Temporal Graph + Letta Core + yuna_diary)"]
        DIAL["yuna-agent::autonomy_dial (L0..L4 + Global Kill-Switch <5ms)"]
    end

    subgraph BODY["3. Thực Thi & Cơ Thể Số (Embodied Output)"]
        V["yuna-voice::tts_client (VieNeu-TTS / F5-TTS / Gemini Live)"]
        W["yuna-world (Neuro-SDK / VMC / Warudo) + yuna-agent Tools"]
        FE1["desktop-stage/ (Tauri v2 Rust Host + Thin Live2D/VRM Canvas)"]
        FE2["web-studio/ (PRISMA v3.0 served by yuna-transport /studio)"]
        FE3["android/ (Compose UI + rust/mobile-rs 16KB ELF)"]
    end

    SENSORY --> Q
    Q <--> PAD
    Q --> S1F & S2D
    S1F & S2D <--> MEM
    S1F & S2D --> DIAL
    DIAL --> V & W
    V & PAD --> FE1 & FE2 & FE3
    W --> FE2
```

---

## 3. 8 "Bẫy Chết Người" Đã Rà Trước & Luật Bất Biến Cho Gemini 4 Hydrogen

Phần này liệt kê **8 bẫy kỹ thuật thật** đã rà từ phần cứng, Rust workspace và mã nguồn `D:\YUNA` + `D:\YUNA-VTuber`. **Gemini 4 Hydrogen bắt buộc tuân thủ 100% trước khi sửa bất kỳ file nào**:

1. **Bẫy 1 — Tràn VRAM 8 GB với `GLM-4-9B-0414-abliterated (Q4_K_M)` (~6.17 GB)**
   - **Sự thật phần cứng**: Máy có `NVIDIA GeForce RTX 4060 Laptop GPU` (**8,188 MiB VRAM**, trống `~6,424 MiB` lúc idle), RAM hệ thống **15.7 GB** (chỉ còn `~2.5 GB` trống khi làm việc). Nếu tràn dù chỉ 1–2 layer sang RAM sẽ tụt xuống `3–8 tok/s` và giật máy.
   - **Luật bắt buộc**: Launcher Rust luôn gọi preflight `nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits` trước khi spawn `llama-server.exe`. Khởi chạy `Q4_K_M` với `-ngl 99 -fa on -ctk q8_0 -ctv q8_0 -c 8192 -b 1024 -ub 512` (giảm `-c 4096` nếu VRAM trống `< 6,500 MiB`). Khi chạy chung Warudo / TikTok LIVE Studio / Game (`free VRAM < 6,700 MiB`), **chuyển sang file cùng họ `GLM-4-9B-0414-abliterated.i1-IQ4_XS.gguf` (~5.31 GB)** cho Profile Stream — cấm hạ `-ngl` để offload sang RAM.

2. **Bẫy 2 — Thiếu cờ `--alias` làm `ReplyEngine.probe()` của `D:\YUNA-VTuber` báo lỗi**
   - **Nguyên nhân trong code**: `D:\YUNA-VTuber\vtuber\conversation.py` (`ReplyEngine.probe()`, dòng 187) kiểm tra khớp chuỗi chính xác `row.get('id') == self.model` từ `GET /v1/models`. Nếu không truyền `--alias`, `llama-server.exe` trả về đường dẫn file `.gguf` dài, làm VTuber kẹt ở `health = 'error'`.
   - **Luật bắt buộc**: Mọi lệnh chạy `llama-server.exe` bắt buộc truyền `--alias glm-4-9b-0414-abliterated` (và gắn Windows Job Object trong Rust để tự dọn tiến trình con nếu launcher thoát).

3. **Bẫy 3 — `GLM-4-9B-0414` rơi vào `Chat format: Generic` khi gọi Tool trên `llama-server`**
   - **Nguyên nhân đã biết với `llama.cpp`**: Một số GGUF của dòng `GLM-4-9B-0414` khi chạy với `--jinja` có thể bị `llama-server` nhận diện là `Chat format: Generic` hoặc xuất tool call thành plain text thay vì mảng OpenAI `tool_calls[]`, gây lặp vô hạn.
   - **Giải pháp Rust 0% lỗi cho Hydrogen**: Bước `S0.2` phải kiểm tra ngay log khởi động của `llama-server` và chạy bài test gọi tool thật. Nếu `tool_calls[]` không được parse tự động, **tuyệt đối không sửa C++ `llama.cpp`** — chỉ cần bật **GBNF JSON-Schema Union Envelope** (`response_format: {"type": "json_schema", ...}` ép `decision: "reply" | "call_tool"`) ngay trong `rust/yuna-transport/src/glm4_envelope.rs`. GBNF ép ở tầng token sampling nên đạt **100% JSON hợp lệ** trên cả `D:\YUNA` lẫn `REPLY_SCHEMA` của `D:\YUNA-VTuber`.

4. **Bẫy 4 — Vỡ kiểm thử đối xứng Provider trong [brain/router.py](../brain/router.py)**
   - **Nguyên nhân trong code**: `tests/test_provider_resolution.py` (dòng 89–92 của [brain/router.py](../brain/router.py)) ép đối xứng 1–1 giữa `PROVIDER_KEYS` / `KEYLESS_PROVIDERS` và `HTTP_CHAT_PROVIDERS`.
   - **Luật bắt buộc**: Phía Rust dùng `--provider local --local-port 8088 --local-model glm-4-9b-0414-abliterated` trong [scripts/run_yuna_rust.py](../scripts/run_yuna_rust.py); phía Python fallback dùng slot `custom` có sẵn (`CUSTOM_BASE_URL=http://127.0.0.1:8088/v1`, `CUSTOM_API_KEY=local`, `llm.custom_model: glm-4-9b-0414-abliterated` trong [config.yaml](../config.yaml)). Nếu bắt buộc thêm provider mới ở Python, phải khai báo đủ cả 2 bảng và chạy `pytest tests/test_provider_resolution.py` ngay.

5. **Bẫy 5 — Vỡ 1,000 test Python-Oracle Parity của `rust/yuna-brain` khi sửa chữ `"Aura"`**
   - **Nguyên nhân trong code**: Bộ kiểm thử `rust/yuna-brain` so sánh khớp từng byte giữa Python và Rust dựa trên nội dung [prompts/system.md](../prompts/system.md) & [prompts/personality.md](../prompts/personality.md).
   - **Luật bắt buộc**: Tuyệt đối **không xóa cứng chữ `"Aura"`** trong 2 file prompt gốc trước giai đoạn hợp nhất cuối; dùng cơ chế `YUNA_BRAIN_IDENTITY=Yuna` (`--identity Yuna` trong [scripts/run_yuna_rust.py](../scripts/run_yuna_rust.py)) đã được thiết kế sẵn.

6. **Bẫy 6 — Vỡ subscriber của `Mood` & Vỡ `user_version` của SQLite**
   - **Nguyên nhân trong code**: [rust/yuna-brain/src/mood.rs](../rust/yuna-brain/src/mood.rs) và [events/types.py](../events/types.py) định nghĩa enum `Mood` là hợp đồng dùng chung giữa brain, voice, avatar; [memory/models.py](../memory/models.py) và `yuna-memory` dùng `PRAGMA user_version` để bảo toàn migration.
   - **Luật bắt buộc**: Giữ nguyên enum `Mood` cũ; bộ `PAD + Drives` trong `rust/yuna-brain/src/emotion_pad.rs` tính toán liên tục rồi ánh xạ sang `Mood` qua `pad_to_mood()` và phát thêm event mới `AffectUpdatedEvent`. Mọi cột bi-temporal thêm vào SQLite trong `rust/yuna-memory/src/graph.rs` và [memory/graph.py](../memory/graph.py) phải dùng `ALTER TABLE ... ADD COLUMN` idempotent với `NULL`/default an toàn, **tuyệt đối không đụng `PRAGMA user_version`**.

7. **Bẫy 7 — Đập bỏ UI cũ quá sớm & Block AsyncIO / Tokio Executor**
   - **Luật bắt buộc** (theo [DO_NOT_BREAK.md](../DO_NOT_BREAK.md) và [ENGINEERING_PRINCIPLES.md](../ENGINEERING_PRINCIPLES.md)): Không xóa [aura_web_ui.html](../aura_web_ui.html) hoặc [avatar/desktop_pet.py](../avatar/desktop_pet.py) khi dựng `web-studio/` và `desktop-stage/` — luôn chạy song song qua route `/studio` hoặc feature flag đến khi nghiệm thu thực tế xong. Trong Rust Tokio, mọi thao tác Win32 blocking hoặc CPU nặng phải bọc trong `tokio::task::spawn_blocking`.

8. **Bẫy 8 — Rust Workspace `edition = "2024"`, `--locked`, Strict Clippy (`-D warnings`) & Tránh Bloat Compile-Time**
   - **Sự thật trong repo**: [Cargo.toml](../Cargo.toml) dùng `edition = "2024"`, `resolver = "3"`, `lto = true` và CI chạy `cargo clippy --locked --workspace --all-targets -- -D warnings`.
   - **Luật bắt buộc**:
     - Giữ **0 Clippy warnings** và không phá build của 10 workspace crates hiện tại sau mỗi sub-step.
     - Không kéo dependency nặng (như `ort` / WebRTC native C++ bindings) vào build mặc định ở `S0–S4`; đặt sau Cargo feature flag ở `S5` (ví dụ `voice-onnx`, `voice-aec`) để `cargo test --workspace` luôn biên dịch nhanh và sạch.
     - Khi thêm crate mới vào `Cargo.toml`, cập nhật `Cargo.lock` ngay trước khi chạy `--locked`.

---

## 4. Bảng Đường Đi Nước Bước Tối Ưu Nhất — 100% Rust-First (`S0 → S6` cho Gemini 4 Hydrogen)

Thứ tự dưới đây đi từ **lõi Rust ít phụ thuộc → tự chủ → trí nhớ → thế giới → thoại → giao diện**, mỗi lát cắt có file Rust đích rõ ràng và Gate Check bắt buộc phải xanh:

| Slice | Sub-step | Mục tiêu cụ thể (Rust-First) | Crate & File đích chính | Lệnh Gate Check bắt buộc XANH trước khi qua bước sau |
| :--- | :--- | :--- | :--- | :--- |
| **S0: Rust Local `GLM-4` Gateway (`:8088`)** | `S0.1` | Tạo `D:\YUNA\models\`, tải `GLM-4-9B-0414-abliterated.i1-Q4_K_M.gguf` (và `i1-IQ4_XS.gguf` dự phòng stream) | `D:\YUNA\models\*.gguf` | Kiểm tra file tồn tại, đúng cỡ (~6.17 GB / ~5.31 GB), `D:\` còn > 220 GB trống |
| | `S0.2` | Viết binary Rust quản lý `C:\llama-cuda\llama-server.exe` (preflight `nvidia-smi` VRAM, Windows Job Object chống orphan, `--alias`, probe `/v1/models`, đo TTFT/`tok/s`, test JSON Schema & Tool Calling) | `rust/yuna-transport/src/bin/yuna_llm.rs` | `cargo test -p yuna-transport`, `/v1/models` khớp `glm-4-9b-0414-abliterated`, 0 layer tràn RAM, in báo cáo TTFT/`tok/s` thực tế |
| | `S0.3` | Nâng cấp `local_provider.rs` + viết `glm4_envelope.rs` (GBNF `json_schema` Union `reply \| call_tool` tự kích hoạt nếu `llama-server` rơi về `Generic`); nối `D:\YUNA` vào `:8088` | [rust/yuna-transport/src/local_provider.rs](../rust/yuna-transport/src/local_provider.rs), `rust/yuna-transport/src/glm4_envelope.rs`, [config.yaml](../config.yaml), [scripts/run_yuna_rust.py](../scripts/run_yuna_rust.py) | `cargo clippy --workspace --all-targets -- -D warnings`, `pytest tests/test_provider_resolution.py` + smoke tool calling thật qua `yuna-transport` 100% pass |
| | `S0.4` | Patch tối giản `D:\YUNA-VTuber\vtuber\conversation.py` nối `:8088` kèm `response_format: REPLY_SCHEMA` | `D:\YUNA-VTuber\vtuber\conversation.py` | `ReplyEngine.probe() == 'ready'`, 20/20 lượt chat + teencode + injection test trả JSON hợp lệ, 0 rò `<think>` |
| **S1: Rust PAD & Attention Arbiter** | `S1.1` | Xây engine cảm xúc 3 trục `PAD` + 4 xung lực (`boredom`, `curiosity`, `social_energy`, `playfulness`) + `pad_to_mood() -> Mood` | `rust/yuna-brain/src/emotion_pad.rs`, [rust/yuna-brain/src/mood.rs](../rust/yuna-brain/src/mood.rs) | `cargo test -p yuna-brain` (kiểm tra decay, clamp `[-1,1]`, giữ 100% 1,000 test Python-Oracle parity) |
| | `S1.2` | Xây `Priority Impulse Queue` & `Attention Arbiter` (cửa sổ `SuppressionWindow` chống nói đè + quiet hours) và bridge PyO3 nếu cần | `rust/yuna-autonomy/src/arbiter.rs`, [rust/yuna-autonomy/src/python.rs](../rust/yuna-autonomy/src/python.rs) | `cargo test -p yuna-autonomy` + `pytest tests/test_proactive*.py` 100% pass |
| | `S1.3` | Đồng bộ event `AffectUpdatedEvent` sang Python bus mỏng nếu chạy hybrid mode | [events/types.py](../events/types.py), [brain/mood.py](../brain/mood.py) | Toàn bộ `cargo test --workspace` + test `brain/` xanh 100% |
| **S2: Rust Free-Will Core & Kill-Switch** | `S2.1` | Xây `AutonomyLevel` (`L0..L4`) + Global Kill-Switch (`Arc<AtomicBool>` + `watch` channel + Windows hotkey `Ctrl+Shift+Y`) trong policy Rust | `rust/yuna-agent/src/autonomy_dial.rs`, [rust/yuna-agent/src/policy.rs](../rust/yuna-agent/src/policy.rs) | `cargo test -p yuna-agent` + test ngắt Kill-Switch `< 5ms` pass |
| | `S2.2` | Xây Tokio Adaptive Heartbeat & `InnerMind` bằng Rust (Tier 0 0-token gate → Tier 1 gọi `:8088` với GBNF schema `{inner_thought, pad_delta, intent, spoken_text, tool_request}`, mặc định `L1`) | `rust/yuna-autonomy/src/inner_mind.rs` | `cargo test -p yuna-autonomy` (20 tick mock clock: tự suy nghĩ, biết `stay_silent` khi bị suppress) |
| | `S2.3` | Mount Axum native endpoints: `GET /api/brain/mind-state`, `GET /api/brain/mind-stream` (SSE), `POST /api/autonomy/level`, `POST /api/autonomy/kill` | `rust/yuna-transport/src/mind_routes.rs` | `cargo test -p yuna-transport` + test SSE stream & kill-switch HTTP `< 50ms` |
| **S3: Rust SQLx Bi-Temporal Memory & Diary** | `S3.1` | Xây Bi-Temporal Knowledge Graph bằng SQLx Rust (idempotent `ALTER TABLE` thêm `valid_from`, `valid_to`, `invalidated_at`, `supersedes_id`, giữ nguyên `PRAGMA user_version`) | `rust/yuna-memory/src/graph.rs`, [memory/models.py](../memory/models.py), [memory/graph.py](../memory/graph.py) | `cargo test -p yuna-memory` + migration DB cũ không mất dữ liệu + cập nhật sở thích mới tự đóng cạnh cũ |
| | `S3.2` | Xây Letta Core Memory Blocks + bộ lọc secret Rust + đăng ký builtin tool `memory_edit_block` ngay trong Rust agent | `rust/yuna-memory/src/core_blocks.rs`, [rust/yuna-agent/src/builtins.rs](../rust/yuna-agent/src/builtins.rs) | `cargo test -p yuna-memory -p yuna-agent` (chặn 100% `sk-`/password/OTP, bền vững qua restart) |
| | `S3.3` | Xây `yuna_diary` & Deep Reflection nối thẳng vào planner Rust | `rust/yuna-memory/src/diary.rs`, [rust/yuna-autonomy/src/planner.rs](../rust/yuna-autonomy/src/planner.rs) | `cargo test --workspace` + full suite `memory/` (298+ Python tests) pass 100%, 0 hồi quy |
| **S4: Rust `Neuro-SDK` & Stimulus Observers** | `S4.1` | Xây `VedalAI/neuro-sdk` protocol handler + Axum WebSocket `/ws/neuro` bằng Rust | `rust/yuna-world/src/neuro_sdk.rs`, `rust/yuna-transport/src/neuro_routes.rs` | `cargo test -p yuna-world -p yuna-transport` (đủ 6 lệnh: `startup`, `context (silent)`, `actions/register`, `actions/unregister`, `actions/force`, `action/result`) |
| | `S4.2` | Viết mock game client Rust & thử nghiệm nối 1 game thật | `rust/yuna-world/examples/mock_neuro_game.rs` | Mock game nhận `action` JSON hợp lệ `< 1.5s`, Kill-Switch ngắt phiên game tức thì |
| | `S4.3` | Xây Semantic Screen Watcher + WASAPI Audio Loopback bằng Rust đẩy `silent context` vào `ImpulseQueue` | `rust/yuna-world/src/screen_observer.rs`, `rust/yuna-voice/src/loopback.rs` | `cargo test -p yuna-world -p yuna-voice`, CPU observer `< 2%` |
| **S5: Rust Full-Duplex Voice `< 450ms`** | `S5.1` | Nâng cấp `yuna-voice` (`vad_silero.rs` + `aec.rs` sau Cargo feature flag `voice-onnx`/`voice-aec` + semantic end-of-turn) | `rust/yuna-voice/src/vad_silero.rs`, `rust/yuna-voice/src/aec.rs`, [rust/yuna-voice/src/duplex.rs](../rust/yuna-voice/src/duplex.rs) | `cargo test -p yuna-voice --all-features`: test wav giả lập ngắt lời `< 120ms`, không tự vọng tiếng loa |
| | `S5.2` | Xây `tts_client.rs` Rust streaming từng mệnh đề (gọi VieNeu-TTS / Gemini Live S2S) lấy pacing/pitch từ `PadState` | `rust/yuna-voice/src/tts_client.rs` | Đo TTFA thực tế `< 500ms` (mục tiêu `350–450ms`) trên máy |
| | `S5.3` | Mở rộng `rust/mobile-rs` (`16 KB ELF aligned` cho API 36) bọc audio/VAD/Sherpa-ONNX cho Android `AuraVoiceManager.kt` | [rust/mobile-rs/Cargo.toml](../rust/mobile-rs/Cargo.toml), `android/app/src/main/java/.../AuraVoiceManager.kt` | `cargo test` + kiểm tra 16 KB ELF + 644 JVM tests mỗi flavor + test voice thật hết mã 11 |
| **S6: Tauri v2 & PRISMA v3.0 Frontend** | `S6.1` | Dựng `web-studio/` (UI React+TS+Vite PRISMA v3.0 mỏng) build tĩnh và serve thẳng từ Axum `yuna-transport` tại `/studio` (giữ [aura_web_ui.html](../aura_web_ui.html) làm fallback) | `web-studio/`, `rust/yuna-transport/src/lib.rs` | Build sạch, kiểm tra `/studio`: Mind Stream SSE, PAD/Drives, Temporal Graph, Neuro-SDK Hub, Kill-Switch |
| | `S6.2` | Dựng `desktop-stage/` bằng **Tauri v2** (toàn bộ Win32 click-through, tray, hotkey, WS nằm ở Rust; WebView chỉ render Live2D Cubism 5 & `@pixiv/three-vrm`) | `desktop-stage/src-tauri/src/*.rs`, `desktop-stage/src/` | `cargo tauri build`, 60fps trên Windows Desktop, click xuyên vùng trong suốt, nghiệm thu ảnh + video thật theo Quy Tắc Thép |
| | `S6.3` | Nối Android `Hub`/`LiveDuplexCall` vào Rust `/api/brain/mind-state` & Remote Autonomy Dial | `android/app/src/...` | Pass 2 flavor unit test + instrumentation + screenshot thật trên thiết bị/emulator |

*(Hậu S6 — Tùy chọn: Thu log hội thoại đạt 👍 từ S0–S6 để fine-tune LoRA cho `GLM-4-9B-0414-abliterated` nhằm ghim cứng giọng Yuna `tớ – cậu` vào trọng số).*

---

## 5. Quy Trình Làm Việc Bắt Buộc Cho Gemini 4 Hydrogen Trên Mỗi Slice

Để giảm thiểu tối đa lỗi dây chuyền khi **Gemini 4 Hydrogen** thực thi:

1. **Đọc trước khi chạm**: Trước mỗi slice, chỉ đọc đúng các file thuộc slice đó + `.Codex/current-task.md` và `.Codex/progress.md`.
2. **Baseline trước khi sửa**: Chạy `cargo test --locked --workspace` (và `pytest` vùng liên quan) trước khi sửa dòng nào.
3. **1 Sub-step = 1 Lát cắt Rust khép kín**: Viết trọn vẹn 1 sub-step (`S0.1`, rồi `S0.2`...), chạy ngay `cargo test` + `cargo clippy --locked --workspace --all-targets -- -D warnings` và Gate Check của sub-step đó.
4. **Quy tắc dừng 2 lần (Fail-Fast)**: Nếu cùng 1 lỗi compile/test/VRAM xảy ra quá **2 lần** hoặc phát hiện giả định trong kế hoạch không khớp thực tế code, **dừng sửa ngay** và báo cáo nguyên nhân gốc thay vì vá chắp.
5. **Bằng chứng thực nghiệm (Quy Tắc Thép)**: Mọi thay đổi UI (`S6.1`, `S6.2`, `S6.3`) bắt buộc có screenshot / video `.mp4` kiểm tra bằng mắt thật; mọi thay đổi backend/LLM (`S0–S5`) bắt buộc có kết quả đo `tok/s`, VRAM, độ trễ hoặc `cargo test` / `pytest` thực chạy sau lần sửa cuối.
6. **Lưu vết sau mỗi Slice**: Cập nhật [progress.md](../.Codex/progress.md) và [current-task.md](../.Codex/current-task.md) ngay khi xong mỗi slice (`S0`, `S1`, ...).
