# THAM VẤN CHUYÊN GIA: CÁC BƯỚC TRIỂN KHAI VÀ HƯỚNG ĐI TỐI ƯU CHO PHASE 1 (DPI AWARENESS & MOUSE PRIMITIVES)

Kính gửi Argon,

Chúng tôi chuẩn bị bắt tay vào thực hiện **Phase 1: Hiệu chuẩn hệ tọa độ DPI & Bổ sung các công cụ chuột còn thiếu (`mouse_drag`, `mouse_scroll`, `mouse_hover`)**.
Theo quy tắc nghiêm ngặt của hệ thống, trước khi chỉnh sửa bất kỳ dòng code nào, chúng tôi cần tham vấn bạn để có kế hoạch chi tiết từ A đến Z, xác định các bước làm tối ưu nhất và phòng ngừa mọi rủi ro tiềm ẩn.

---

### HIỆN TRẠNG KỸ THUẬT CỦA CÁC TỆP LIÊN QUAN

1. **`tools/builtins/input.py`**:
   - Giao diện `InputSynthesizer` (Protocol) hiện có:
     - `is_available()`, `bounds()`, `cursor()`, `move(x, y)`, `click(button, double)`, `write(text)`, `press(chord)`, `held(key)`
   - Lớp `WindowsInputSynthesizer`:
     - Sử dụng `ctypes.windll.user32.SendInput` và `SetCursorPos`.
     - Đã bọc cấu trúc `INPUT`, `MOUSEINPUT`, `KEYBDINPUT`.
     - Kích thước `sizeof(INPUT) == 40` trên 64-bit Windows.
     - Đã có kiểm tra `_guard(window)` để chỉ thao tác khi đúng cửa sổ mục tiêu ở foreground.
     - Đã có `MoveMouseTool` (`move_mouse`), `ClickMouseTool` (`click_mouse`), `TypeTextTool` (`type_text`), `PressKeysTool` (`press_keys`).
   - Lớp `MockInputSynthesizer`: Dùng cho unit tests.

2. **Khởi tạo & Đăng ký Tool (`tools/factory.py`)**:
   - Đang đăng ký:
     ```python
     tools.append(MoveMouseTool(synthesizer, windows))
     tools.append(ClickMouseTool(synthesizer, windows))
     tools.append(TypeTextTool(synthesizer, windows))
     tools.append(PressKeysTool(synthesizer, windows))
     ```
   - Tất cả tool thuộc nhóm input đều gắn `capability = "desktop.input"`, `risk = ToolRisk.DANGEROUS`.

3. **Chụp ảnh màn hình (`tools/builtins/screen.py` & `vision/capture.py`)**:
   - Sử dụng Windows GDI `BitBlt` hoặc `mss` để chụp ảnh màn hình.
   - Nếu chưa bật DPI Awareness, GDI/mss chụp theo pixel vật lý (physical pixels) trong khi Windows ảo hóa tọa độ theo logical pixels nếu Display Scaling khác 100% (125%, 150%).

---

### CÁC CÂU HỎI THAM VẤN CỤ THỂ CHO ARGON:

1. **DPI Awareness Optimization**:
   - Nên đặt lệnh kích hoạt DPI Awareness ở đâu trong vòng đời khởi động của AURA để có hiệu lực toàn diện nhất (trong `core/app.py`, `launcher/`, hay trực tiếp khi bind `user32` trong `input.py` và `capture.py`)?
   - Cú pháp Windows API an toàn nhất là gì (`SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4)` qua `user32`, hay fallback sang `shcore.SetProcessDpiAwareness(2)`) để không bị lỗi trên các phiên bản Windows khác nhau?

2. **Chi tiết thiết kế `mouse_drag`**:
   - Signature tool và parameters chuẩn (`start_x, start_y, end_x, end_y, duration_ms, button, window`).
   - Thuật toán nội suy chuyển động (Interpolation & Smoothing): Chia thành bao nhiêu bước (steps) và khoảng trễ `sleep` giữa các bước là bao nhiêu để thao tác kéo thả mượt mà, ứng dụng nhận diện được thao tác drag mà không làm đơ UI?
   - Cơ chế xác thực an toàn (Postcondition & Verification): Làm sao để kiểm tra chắc chắn chuột đã thả (không bị kẹt chuột trái sau khi drag) và con trỏ đã đến đích?

3. **Chi tiết thiết kế `mouse_scroll`**:
   - Cấu trúc cờ sự kiện Windows: `MOUSEEVENTF_WHEEL` (cuộn dọc) và `MOUSEEVENTF_HWHEEL` (cuộn ngang).
   - Quy đổi số `clicks` sang `mouseData` (Windows chuẩn: mỗi nấc bánh xe là `WHEEL_DELTA = 120`). Hướng cuộn "up" (dương) vs "down" (âm).
   - Có nên tự động di chuột đến `(x, y)` trước khi cuộn nếu tham số `(x, y)` được cung cấp?
   - Postcondition verification của scroll nên xác nhận những gì?

4. **Chi tiết thiết kế `mouse_hover`**:
   - `MoveMouseTool` hiện tại di chuột đến `(x, y)`. `mouse_hover` có nên kế thừa hoặc mở rộng `MoveMouseTool` kèm theo thời gian chờ hover (`hover_ms`) để trigger tooltip/menu trước khi trả về không?

5. **Kế hoạch triển khai từng bước (Step-by-step checklist)**:
   - Hãy liệt kê thứ tự các bước cần làm, danh sách các file cần chỉnh sửa/tạo mới, và phương pháp viết test (`tests/test_input.py`) để đảm bảo không gây hồi quy (regression) cho hệ thống AURA hiện tại.
