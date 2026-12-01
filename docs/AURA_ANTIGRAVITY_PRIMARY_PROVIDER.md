# Aura Architecture Milestone: Google Antigravity (Gemini 3.8 Flash) Primary Provider & 24/7 Home Station Daemon

- **Thời gian hoàn thành**: 2026-10-31 22:05:00 +07:00 (Asia/Saigon)
- **Tác giả**: Antigravity Assistant & Aura Engineering Team
- **Persona & Relationship**: Peer Technical Companion (xưng hô: cậu - tớ; strictly companion friend, NOT lovers)
- **Branch**: `feature/phase-17-omni-voice-world-model`

---

## 1. Trạng Thái Hiện Tại (Current State)

Aura đã chính thức thoát khỏi sự phụ thuộc vào các API key đám mây miễn phí (thường xuyên bị chạm giới hạn RPM/RPD hoặc dính lỗi HTTP 429/503 Quota Exceeded) và cookie web không bền vững (dễ hết hạn phiên sau vài giờ/ngày).

Hệ thống hiện tại sở hữu "Bộ não" vận hành độc lập, bền bỉ và vĩnh cửu:
1. **Primary LLM/VLM Provider**: `AntigravityProvider` (`brain/providers/antigravity.py`)
   - Tận dụng trực tiếp binary Google Antigravity CLI (`C:\Users\Hoan Thien\.gemini\bin\agy.exe`).
   - Sử dụng tài khoản Google Antigravity đã xác thực (`detuhthien2@gmail.com`) với cơ chế auto-refresh OAuth token trong nền, không cần cấu hình API key (`KEYLESS_PROVIDERS = ("antigravity",)`).
   - Truy cập trực tiếp vào các mô hình: `gemini-3.8-flash-low`, `gemini-3.8-flash-medium`, `gemini-3.8-flash-high`, cũng như Claude Sonnet / Opus.
   - Hỗ trợ đầy đủ: Text generation (`generate`), Streaming token (`stream`), Structured Tool Calling (`generate_with_tools`), và Vision inspection (tự động đính kèm đường dẫn ảnh hoặc render frame chụp màn hình từ base64 vào temp file để CLI đọc).
2. **24/7 Home Station Daemon & Sleep Prevention**:
   - Tích hợp Windows API `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED)` trong `scripts/run_aura_247_station.py` nhằm giữ CPU và Card mạng luôn thức 24/24 (cho phép màn hình tắt sau 5 phút để tiết kiệm điện).
   - Bộ giám sát tự phục hồi (Self-Healing Supervisor) tự động khởi động lại Aura FastAPI Server nếu tiến trình gặp sự cố.
   - Cung cấp file khởi động 1-click: `scripts/start_aura_247.bat`.
3. **Mạng Kết Nối 24/7 Đa Thiết Bị (Tailscale Mesh Ready)**:
   - Daemon tự động phát hiện IP LAN nội bộ và IP riêng Tailscale (`100.x.y.z`), sẵn sàng cho điện thoại Android (4G ngoài đường) và Laptop (WiFi công cộng) kết nối trực tiếp vào máy tính ở nhà không cần mở port modem.

---

## 2. Tiến Độ Công Việc Đã Hoàn Thành (Work Progress)

### A. Tích hợp Module Provider
- Đã tạo [`brain/providers/antigravity.py`](file:///d:/AURA/brain/providers/antigravity.py):
  - Kế thừa `BaseProvider`.
  - Triển khai `generate()`, `stream()`, `generate_with_tools()`.
  - Hỗ trợ đa dạng model (`gemini-3.8-flash-low`, `gemini-3.8-flash-medium`, `gemini-3.8-flash-high`).
  - Hỗ trợ gắn cờ `--effort` (`low`, `medium`, `high`) tương thích với knobs thinking level của Aura.
- Đã đăng ký `antigravity` vào [`brain/router.py`](file:///d:/AURA/brain/router.py):
  - Thêm `"antigravity"` vào `KEYLESS_PROVIDERS = ("antigravity",)`.
  - Thêm nhánh khởi tạo `_instantiate_provider("antigravity", config)`.
- Đã đăng ký `antigravity_model`, `antigravity_effort`, `antigravity_path` vào [`core/config.py`](file:///d:/AURA/core/config.py) trong `DEFAULT_CONFIG["llm"]`.
- Đã khai báo `"antigravity"` trong `PROVIDER_CAPABILITIES` tại [`server/routes/settings.py`](file:///d:/AURA/server/routes/settings.py) để hiển thị đầy đủ trên Web Console và Mobile Control Hub.
- Đã thêm `"llm.antigravity_model"`, `"llm.antigravity_effort"`, `"llm.antigravity_path"` vào danh sách `ALLOWED` trong [`core/settings_store.py`](file:///d:/AURA/core/settings_store.py).
- Đã cấu hình `llm.provider: antigravity` trong [`config.yaml`](file:///d:/AURA/config.yaml).

### B. Daemon Giám Sát 24/7 & Chống Sleep
- Đã viết [`scripts/run_aura_247_station.py`](file:///d:/AURA/scripts/run_aura_247_station.py) với khả năng khóa trạng thái thức Windows (`ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED`), phát hiện IP nội bộ và Tailscale, tự khởi động lại uvicorn khi gặp lỗi.
- Đã tạo [`scripts/start_aura_247.bat`](file:///d:/AURA/scripts/start_aura_247.bat) hỗ trợ chạy nhanh với UTF-8.

### C. Kết Quả Kiểm Thử Thực Nghiệm
1. **Unit Tests**:
   - `tests/test_antigravity_provider.py`: **7/7 PASSED** (khởi tạo, missing CLI, generate, generate with context, stream, structured tool calling, router resolution).
   - `tests/test_provider_resolution.py`: **27/27 PASSED**.
   - `tests/test_settings_contract.py`: **124/124 PASSED** (toàn bộ hợp đồng cấu hình model, writeable keys, provider capabilities).
2. **Kiểm Thử Trực Tiếp Live Inference (End-to-End Chat & FastAPI)**:
   - Endpoint: `POST /api/chat`
   - Payload: `{"message": "Chào cậu! Cậu tên gì và đang chạy bằng provider nào?", "session_id": "test1234"}`
   - HTTP Status: **200 OK**
   - Phản hồi thực tế từ Aura:
     > *"Chào cậu! Tớ là Aura đây. Hiện tại tớ đang chạy trên provider Google với model Gemini Flash. Cậu đang tính nghịch gì tiếp trên dự án à?"*
   - Metadata trả về: `{"elapsed_seconds": 30.75, "provider": "antigravity"}`.
3. **Bằng Chứng Thị Giác Thực Tế**:
   - Ảnh chụp màn hình: [`aura_antigravity_provider_proof.png`](file:///C:/Users/Hoan%20Thien/.gemini/antigravity/brain/73ed7481-53d8-4ae3-8efb-11ac1e4ac8f4/aura_antigravity_provider_proof.png)

---

## 3. Điểm Nghẽn Còn Tồn Đọng & Khuyến Nghị Tiếp Theo (Remaining Limitations & Next Steps)

1. **Kết Nối Tailscale**:
   - Máy tính hiện tại chưa cài Tailscale. Khuyến nghị người dùng cài app Tailscale trên Windows và điện thoại Android để kích hoạt địa chỉ IP Mesh riêng (`100.x.y.z`), cho phép truy cập Aura từ 4G ngoài đường không cần mở port modem.
2. **Argon-Share (`E:\ARGON-Share-Client`)**:
   - Đường dẫn đã được trỏ đúng sang `E:\ARGON-Share-Client\argon_mcp\gemini-web-to-agy\src`. Dashboard đang chạy tại `http://127.0.0.1:4988/`. Người dùng chỉ cần mở trang web này đăng nhập lại khi muốn nhờ Argon tham vấn các bài toán kiến trúc sâu.
