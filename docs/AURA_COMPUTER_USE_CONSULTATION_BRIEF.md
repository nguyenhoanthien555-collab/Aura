# HỒ SƠ THAM VẤN KIẾN TRÚC: NÂNG CẤP AURA THÀNH COMPUTER USE AGENT (LAPTOP & MOBILE)

## 1. MỤC TIÊU DỰ ÁN
Chuyển hóa và nâng cấp trợ lý ảo AURA thành một hệ thống AI có khả năng **Computer Use toàn diện**, tương tự như cách Anthropic Claude Computer Use, OpenAI Operator, và Codex điều khiển và tương tác trực tiếp với máy tính (Laptop Windows) và điện thoại di động (Android Companion). Hệ thống có thể tự nhìn màn hình, suy luận, di chuyển chuột, click, kéo thả, cuộn chuột, gõ văn bản, bấm phím tắt, điều khiển ứng dụng và thao tác trên cả 2 nền tảng:
1. **Laptop / Desktop (Windows OS)**: Điều khiển GUI, quản trị cửa sổ, bàn phím, chuột, nhận thức thị giác màn hình theo thời gian thực (multimodal visual grounding).
2. **Mobile (Android OS)**: Điều khiển thông qua `AuraAccessibilityService`, chạm (tap), vuốt (swipe/scroll), gõ chữ, phím điều hướng hệ thống (Back, Home, Recents), đọc UI hierarchy tree và chụp màn hình thiết bị.

---

## 2. HIỆN TRẠNG KIẾN TRÚC CỦA AURA (REPOSITORY FILE TREE & CAPABILITIES)

### 2.1. Cây thư mục dự án (Repository Tree)
```text
D:/AURA/
├── .Codex/                     # Trạng thái dự án, roadmap, task queue persistent
│   ├── project-state.md
│   ├── current-task.md
│   ├── progress.md
│   └── decisions.md
├── agent/                      # Runtime & logic điều phối tác vụ
│   ├── runtime.py              # AgentRuntime điều phối vòng đời agent
│   ├── task_runtime.py         # TaskRuntime thực thi chuỗi task tuần tự
│   ├── autonomy_guard.py       # Giới hạn an toàn tự trị
│   └── jev/                    # Phân hệ JEV candidate & coordinator
├── android/                    # Android Companion App (Kotlin, Gradle, API 35)
│   └── app/src/main/java/com/aura/companion/
│       ├── accessibility/      # AuraAccessibilityService, AppInventory, ToolDispatcher
│       ├── gateway/            # DeviceInvocationPoller, GatewayClient
│       └── ...
├── artifacts/                  # Báo cáo, log, datasets, benchmark
├── brain/                      # LLM Engine & Providers
│   ├── chat_engine.py          # Quản lý luồng hội thoại
│   ├── model_router.py         # Điều hướng mô hình
│   ├── tool_calling.py         # Function calling & tool parsing
│   ├── providers/              # Gemini, Claude, OpenAI, DeepSeek, Qwen, Ollama, ChatGPT Web
│   └── verify/                 # Thẩm định chống ảo giác (hallucination detection)
├── core/                       # Kiến trúc cốt lõi
│   ├── action_pipeline.py      # Pipeline thực thi hành động
│   ├── action_intent.py        # Phân loại ý định hành động
│   ├── capabilities/           # Capability Registry, Discovery, Readiness, Models
│   └── sync/                   # Đồng bộ đa thiết bị, Outbox/Inbox, Conflict resolution
├── data/                       # CSDL cục bộ (backups, screenshots, semantic sqlite)
├── launcher/                   # CLI launcher & background services
├── memory/                     # Semantic, episodic, sqlite, knowledge graph, reflection
├── proactive/                  # Module kích hoạt chủ động (goals, policies)
├── server/                     # FastAPI backend & WebSocket gateway
│   └── routes/                 # chat, agent, screen, device, capabilities, mcp, ws_chat
├── tools/                      # Hệ thống công cụ
│   ├── base.py                 # Tool base class, ToolResult, ToolRisk, SideEffect
│   ├── registry.py             # ToolRegistry
│   ├── executor.py             # ToolExecutor (chính sách phê duyệt & an toàn)
│   ├── builtins/
│   │   ├── desktop.py          # list_windows, focus_window, open_url, clipboard
│   │   ├── input.py            # move_mouse, click_mouse, type_text, press_keys
│   │   ├── screen.py           # take_screenshot (GDI & mss)
│   │   ├── commands.py         # run_command (PowerShell/CMD an toàn)
│   │   ├── filesystem.py       # read_file, write_file, list_dir
│   │   └── web.py              # fetch_url, web search
│   └── providers/              # android_provider.py, android_bridge.py
├── vision/                     # Xử lý hình ảnh màn hình
│   ├── capture.py              # Chụp màn hình (Windows GDI, Pillow)
│   ├── processor.py            # Tiền xử lý ảnh (downscale, compress, crop)
│   └── cloud_processor.py      # Gửi ảnh cho Vision LLM phân tích
└── voice/                      # STT (Whisper) & TTS (Edge, SAPI, pyttsx)
```

### 2.2. Những gì Aura ĐÃ CÓ:
1. **Windows Input (`tools/builtins/input.py`)**:
   - `move_mouse(x, y)`: Di chuyển con trỏ chuột đến tọa độ pixel cụ thể.
   - `click_mouse(x, y, button, double, window)`: Click chuột trái/phải/giữa hoặc double-click, có guard kiểm tra cửa sổ foreground.
   - `type_text(text, window)`: Gõ chuỗi ký tự Unicode vào cửa sổ foreground qua Windows `SendInput`.
   - `press_keys(keys, window)`: Nhấn tổ hợp phím (`ctrl+s`, `alt+f4`, `enter`, `tab`, v.v.).
2. **Windows Desktop & Windows (`tools/builtins/desktop.py`)**:
   - `list_windows`: Liệt kê tất cả cửa sổ đang mở kèm PID, tiêu đề, trạng thái active/minimized.
   - `focus_window(title, pid)`: Đưa cửa sổ mong muốn lên foreground có polling verify.
   - `open_url(url)`: Mở trình duyệt mặc định.
   - Clipboard read/write.
3. **Màn hình & Thị giác (`tools/builtins/screen.py` & `vision/`)**:
   - `take_screenshot`: Chụp toàn màn hình qua GDI hoặc MSS, trả về base64/file path.
4. **Android Integration (`android/` & `tools/providers/android_provider.py`)**:
   - Chạy dịch vụ `AuraAccessibilityService` trên Android (API 35 emulator & thiết bị thật).
   - Đã hỗ trợ: `android.list_apps`, `android.app_resolve`, `android.app_info`, `android.launch_app`.
   - Giám sát trạng thái thiết bị: pin, mạng, Wi-Fi, Bluetooth, Audio.
   - Cơ chế hàng đợi lệnh bền bỉ: `DeviceGateway`, `DeviceInvocationPoller`, `DurableInvocationLedger`.
5. **Cơ chế an toàn & Thực thi**:
   - `ToolExecutor` kiểm soát quyền thực thi, `ToolRisk.DANGEROUS`, xác thực người dùng, bảo vệ hành động đột biến.
   - `DeviceActionLifecycle` xác thực postcondition sau khi hành động hoàn tất trên Android.

---

## 3. KHOẢNG TRỐNG (GAPS) CẦN ĐẮP ĐỂ ĐẠT CHUẨN COMPUTER USE CỦA CHATGPT/CODEX/OPERATOR

### Khoảng trống 1: Thiếu Vòng Lặp Phản Hồi Thị Giác Tự Trị (Multimodal Vision-Action Loop)
- **Hiện tại**: Aura chạy theo dạng đơn lẻ (single-turn) hoặc plan tĩnh (`TypedTaskPlan` được sinh trước toàn bộ các bước rồi chạy tuần tự). Nếu cửa sổ thay đổi vị trí, pop-up hiện lên, hoặc trang web tải chậm, plan tĩnh sẽ bị vỡ.
- **ChatGPT Operator / Codex / Claude Computer Use**: Hoạt động theo vòng lặp tương tác phản hồi liên tục:
  $$\text{Task} \longrightarrow [\text{Screenshot}] \longrightarrow [\text{Vision LLM Reasoning}] \longrightarrow [\text{Emit Action: Click/Type/Scroll}] \longrightarrow [\text{Execute}] \longrightarrow [\text{New Screenshot}] \longrightarrow [\text{Verify & Adjust}] \longrightarrow \dots \longrightarrow \text{Done}$$

### Khoảng trống 2: Chuẩn Hóa Tọa Độ & Tỉ Lệ Co Giãn Màn Hình (Coordinate Scaling & DPI Handling)
- Vision model (Gemini 2.5 / Claude / GPT-4o) nhận ảnh đã resize (ví dụ chuẩn hóa 1000x1000 hoặc max 1920x1080).
- Laptop của người dùng thường bật Windows Display Scaling (125%, 150%, hoặc màn hình 2K/4K đa màn hình).
- Cần thuật toán ánh xạ tọa độ 2 chiều (Bidirectional Coordinate Translation) giữa tọa độ model nhìn thấy và tọa độ vật lý Windows `user32.SetCursorPos` / `SendInput`.

### Khoảng trống 3: Bổ Sung Các Thao Tác Chuột & Cử Chỉ Còn Thiếu
- **Windows**:
  - `mouse_drag(start_x, start_y, end_x, end_y)` (kéo thả tệp tin, bôi đen văn bản, trượt thanh cuộn).
  - `mouse_scroll(clicks, direction, x, y)` (cuộn trang web, cuộn tài liệu lên/xuống).
  - `mouse_hover(x, y)` (hover chuột để bung menu drop-down).
- **Android**:
  - `android.tap(x, y)`: Chạm cảm ứng vào tọa độ thông qua `AccessibilityService.dispatchGesture`.
  - `android.swipe(x1, y1, x2, y2, duration)`: Vuốt màn hình (cuộn feed, mở thanh thông báo, vuốt trang).
  - `android.press_key(key)`: Bấm Back, Home, Recents, Volume, Power qua Accessibility Global Actions.
  - `android.take_screenshot`: Chụp màn hình điện thoại gửi về Agent.
  - `android.get_ui_hierarchy`: Trích xuất cây UI Node XML/JSON (chứa resource-id, text, content-desc, bounds) để định vị nút bấm chính xác 100% không phụ thuộc hoàn toàn vào pixel vision.

### Khoảng trống 4: Cơ Chế Nhận Diện & Định Vị Phần Tử Giao Diện (Visual & Semantic UI Grounding)
- Kết hợp cả 2 phương pháp:
  1. **Semantic Accessibility Tree** (UI Automation trên Windows & AccessibilityNodeInfo trên Android): Cực kỳ chính xác, lấy được ID/Text/Bounding Box trực tiếp từ OS.
  2. **Multimodal Vision Grounding** (Gemini/Claude): Phát hiện các icon, canvas, video player, game, hoặc nút vẽ tùy biến không có accessibility tag.

---

## 4. CÂU HỎI THAM VẤN CHUYÊN GIA DÀNH CHO GEMINI 4 ARGON

Kính gửi Argon, xin bạn phân tích chuyên sâu và tư vấn kiến trúc cho các vấn đề sau:

1. **Kiến Trúc Vòng Lặp Computer Use (Autonomous Vision-Action Loop Engine)**:
   - Nên thiết kế `ComputerUseRuntime` như thế nào trong Aura để tương thích mượt mà với `agent/runtime.py`, `brain/chat_engine.py`, và `tools/executor.py` mà không phá vỡ các chốt chặn an toàn hiện có?
   - Cần cấu trúc Prompt & Message Format (Chat history + Screenshot images) như thế nào để mô hình suy luận tốt nhất, tránh bị tràn ngữ cảnh (context blowout) khi phải chụp ảnh màn hình liên tục sau mỗi bước?

2. **Chiến Lược Ánh Xạ Tọa Độ & Đa Màn Hình (Coordinate System & Multi-Display Scaling)**:
   - Nên chọn hệ quy chiếu nào cho Vision LLM? (Hệ quy chiếu chuẩn 1000x1000 như Anthropic/OpenAI hay hệ tọa độ pixel thực tế có downscale)?
   - Xử lý vấn đề Windows High-DPI Display Scaling (125%, 150%) và đa màn hình như thế nào để con trỏ chuột luôn click trúng 100%?

3. **Thiết Kế Bộ Công Cụ Mở Rộng Cho Desktop & Android**:
   - Thiết kế signature và nguyên lý thực thi cho các tool mới: `mouse_drag`, `mouse_scroll`, `android.dispatch_gesture`, `android.take_screenshot`, `android.ui_tree`.
   - Có nên kết hợp Windows UI Automation API (`pywinauto` hoặc `ctypes` UIAutomationCore) song song với Vision thuần túy không?

4. **Lộ Trình Triển Khai (Phased Implementation Roadmap)**:
   - Hãy đề xuất lộ trình từng bước (Phase) cụ thể, có kiểm thử và thẩm định thị giác thực tế, để đưa Aura từ trạng thái hiện tại lên Computer Use hoàn chỉnh.
