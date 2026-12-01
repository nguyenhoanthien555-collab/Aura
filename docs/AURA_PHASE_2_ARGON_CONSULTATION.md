# BẢN THAM VẤN GEMINI 4 ARGON — PHASE 2: COMPUTER USE RUNTIME & MULTIMODAL PERCEPTION-ACTION LOOP

**Dự án**: AURA (Autonomous Universal Responsive Assistant)  
**Thời gian**: 2026-10-26  
**Mục tiêu**: Xây dựng `ComputerUseRuntime` và Vòng lặp Nhận thức - Hành động Tự trị (Autonomous Multimodal Perception-Action Loop) cho máy tính (Windows GUI) và chuẩn bị mở rộng Mobile.

---

## 1. Bối cảnh & Kết quả Phase 1 Đã Đạt Được
- **Phase 1 đã hoàn thành và đạt 100% tests (179/179 passed)**:
  - Khởi tạo DPI Awareness (`core/dpi.py`) với chuỗi fallback hoàn chỉnh (`PER_MONITOR_AWARE_V2` -> `Shcore` -> `System DPI`).
  - Mở rộng đầy đủ các thao tác chuột nâng cao: `drag_mouse` (nội suy chuyển động mượt mà, giải phóng chuột trong khối `finally` chống kẹt chuột), `scroll_mouse` (`WHEEL_DELTA = 120`, hỗ trợ 4 hướng lên/xuống/trái/phải), `hover_mouse` (dừng chờ hover).
  - Tích hợp bảo vệ cửa sổ foreground và kiểm tra hậu điều kiện (postcondition verification).

---

## 2. Các Vấn Đề Kiến Trúc Cần Tham Vấn Argon Cho Phase 2

### Câu hỏi 1: Kiến trúc của `ComputerUseRuntime`
Chúng ta nên thiết kế `ComputerUseRuntime` như thế nào trong cấu trúc hiện tại của AURA?
- **Phương án A**: Kế thừa trực tiếp `AgentRuntime` từ `agent/runtime.py`, ghi đè (override) `_model_round`, `advance`, `run_to_completion` để đưa màn hình (screenshot) và xử lý vòng lặp Computer Use.
- **Phương án B**: Tạo một runtime chuyên biệt `ComputerUseRuntime` độc lập hoặc composition chứa `AgentRuntime` bên trong, với interface rõ ràng và chuyên dụng cho visual execution.
*Theo Argon, phương án nào tối ưu, an toàn, ít gây regression nhất cho hệ thống AURA hiện tại?*

---

### Câu hỏi 2: Vòng lặp Nhận thức - Hành động (Perception-Action Loop)
Cơ chế chụp và nạp ảnh màn hình:
1. **Thời điểm chụp**: Chụp tự động trước mỗi lượt model (`round 0`, `round 1`...) để model luôn nhìn thấy trạng thái màn hình mới nhất trước khi ra quyết định, hay chỉ chụp khi model yêu cầu công cụ `take_screenshot`? (Theo chuẩn Anthropic Computer Use / OpenAI Operator, hệ thống tự động cung cấp ảnh chụp màn hình sau mỗi hành động).
2. **Settle time (Thời gian ổn định giao diện)**: Sau khi thực thi chuột/phím (click, drag, type), hệ thống nên chờ bao nhiêu ms (ví dụ 200ms - 500ms) trước khi chụp ảnh tiếp theo để đảm bảo UI Windows đã render xong animation?
3. **Độ phân giải & Tối ưu hóa ảnh**: Màn hình của người dùng có thể là 1080p, 2K, 4K. Chúng ta nên resize/scale ảnh chụp về kích thước tối ưu nào (ví dụ chiều dài tối đa 1280px hoặc 1024px) và nén JPEG/PNG chất lượng bao nhiêu để tiết kiệm token và băng thông?

---

### Câu hỏi 3: Hệ Tọa Độ Chuẩn Hóa 1000x1000 vs Pixel Tuyệt Đối
- Chuẩn của Anthropic / modern vision agents thường dùng tọa độ chuẩn hóa [0, 1000] x [0, 1000] hoặc pixel gốc của ảnh đã scale.
- Chúng ta nên thiết kế lớp chuyển đổi tọa độ `CoordinateTransformer` như thế nào để:
  - Nhận tọa độ normalized `(x_norm, y_norm)` từ model (0-1000) và quy đổi sang pixel thực tế trên màn hình theo `screen_width` và `screen_height` đã nhận diện từ DPI awareness.
  - Vẫn hỗ trợ tương thích ngược nếu model gửi tọa độ pixel thực tế.

---

### Câu hỏi 4: Quản Lý Lịch Sử Hình Ảnh (Sliding Window & Image History Compaction)
- Nếu một tác vụ gồm 10 bước click/type, mỗi bước 1 ảnh chụp màn hình sẽ làm phình to context window và tăng chi phí/độ trễ khủng khiếp.
- Cơ chế nào tối ưu nhất?
  - Giữ lại hình ảnh của **2 turns gần nhất** (turn hiện tại và turn trước đó để so sánh thay đổi).
  - Các turn cũ hơn: bóc tách / lược bỏ dữ liệu ảnh (base64 image), thay thế bằng bản tóm tắt text ngắn gọn: `"[Screenshot step {round}: Action {tool_name}({args}) -> Result: {status}]"`.
*Argon có khuyến nghị chi tiết gì về thuật toán compaction này trong `agent/` hoặc `brain/`?*

---

### Câu hỏi 5: Cơ Chế An Toàn (Safety & Emergency Stop)
Trong lúc agent đang tự động click chuột và gõ phím trên màn hình thật của người dùng:
- Cần có cơ chế ngắt khẩn cấp (Emergency Kill Switch) nào? (Ví dụ: kiểm tra nếu con trỏ chuột bị người dùng giật mạnh về góc màn hình PyAutoGUI style, hoặc phím Esc, hoặc giới hạn số bước lặp `max_steps`, phát hiện vòng lặp vô tận khi 3 ảnh liên tiếp giống hệt nhau mà action thất bại).

---

## 3. Đề Xuất Kế Hoạch Triển Khai Chi Tiết Phase 2
Nhờ Argon đề xuất và duyệt các bước triển khai chi tiết cho Phase 2:
- Bước 1: `CoordinateTransformer` trong `core/coordinates.py`.
- Bước 2: `ComputerUseRuntime` trong `agent/computer_use_runtime.py`.
- Bước 3: Cơ chế sliding window / image context manager.
- Bước 4: Viết unit tests & integration tests cho `ComputerUseRuntime`.

Xin mời Gemini 4 Argon phân tích sâu và cho chỉ đạo, các bước tối ưu nhất!
