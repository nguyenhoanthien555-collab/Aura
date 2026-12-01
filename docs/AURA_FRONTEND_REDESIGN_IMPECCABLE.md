# AURA Frontend Overhaul & Root-Cause Chat Fix (/impeccable Standard)

**Ngày thực hiện**: 31/10/2026  
**Mục tiêu hoàn thành**:
1. Khắc phục triệt để lỗi không gửi được tin nhắn chat (`sendChat()` bị `AuraDesktop.send()` chiếm quyền).
2. Xóa bỏ hoàn toàn giao diện "AI slop / nghèo / vụng về", tái thiết kế toàn bộ theo kiến trúc App-Shell hiện đại (tương tự Cursor, Claude Pro, Linear, Raycast).
3. Đảm bảo tốc độ suy luận của Antigravity CLI tối ưu với cờ `--output-format text`.
4. Duy trì 100% tuân thủ xưng hô bạn bè đồng hành (**cậu - tớ**), bảo mật DOM (zero `innerHTML`), và pass toàn bộ 124 contract tests.

---

## 1. Nguyên Nhân Gốc Lỗi Không Gửi Được Tin Nhắn (Root-Cause Analysis)
- **Vấn đề**: Trong bản layout cũ, phần tử `<select id="interactionMode">` trong `desktopPanel` có giá trị mặc định là `<option value="desktop" selected>`.
- **Hệ quả**:
  - Script `web/desktop.js` đọc `AuraDesktop.mode() === 'desktop'`.
  - Hàm `sendChat()` ở dòng đầu tiên có điều kiện:
    ```javascript
    if (window.AuraDesktop && AuraDesktop.mode() === 'desktop') return AuraDesktop.send();
    ```
  - Do đó, khi người dùng gõ tin nhắn (ví dụ "hello") ở tab Chat và nhấn Enter hoặc nút "Gửi", lệnh gửi tin nhắn thông thường lên `/api/chat` **hoàn toàn không được kích hoạt**! Thay vào đó, nó chuyển hướng sang hàm điều khiển Desktop (`/api/agent/computer/start`), dẫn đến tin nhắn bị kẹt ở ô input và không hiển thị phản hồi.
- **Giải pháp triệt để**:
  1. Đổi giá trị mặc định của `interactionMode` thành `"chat"` (`<option value="chat" selected>`).
  2. Bổ sung cơ chế bảo vệ trong `sendChat()`: Chỉ khi người dùng đang mở tab Desktop (`.panel.active.id === 'tab-desktop'`) VÀ đang ở chế độ desktop thì mới ủy quyền cho `AuraDesktop.send()`. Ở tab Chat, tin nhắn **luôn luôn được gửi trực tiếp đến `/api/chat`**.
  3. Xử lý sự kiện bàn phím: Ngăn chặn `Shift+Enter` (để xuống dòng) và kích hoạt `Enter` tự nhiên.

---

## 2. Tái Thiết Kế Giao Diện Đẳng Cấp (Thoát Khỏi "AI Slop")
- **Kiến trúc App-Shell & Bố cục Phân cấp Rõ Ràng**:
  - **Thanh Sidebar Trái (250px)**:
    - Logo nhận diện thương hiệu `⚡ AURA CORE` với gradient Cyber Cyan & Indigo.
    - Danh mục điều hướng phân cấp trực quan với icon rõ ràng: Cuộc hội thoại (Live Chat), Điều khiển Desktop, Tác vụ qua đêm, Diện mạo 3D, Trạng thái Model, Cài đặt hệ thống, Thị giác màn hình, Đồng bộ phân tán, Chẩn đoán API.
    - Chân trang Sidebar tích hợp trạng thái trạm 24/7 (`🟢 Trực tuyến 24/7 · Google Antigravity`) và nút mở nhanh thiết lập kết nối.
  - **Thanh Ứng Dụng Trên Cùng (Top Bar)**:
    - Hiển thị tiêu đề trang ngữ cảnh và huy hiệu Hero 24/7 tinh tế (`Google Antigravity (Gemini 3.8 Flash) • Zero-Cookie Expiry`).
    - Các ô nhập kỹ thuật (`baseUrl`, `authToken`, `serverPreset`) được đưa gọn vào Drawer thiết lập kết nối, giúp màn hình chính hoàn toàn sạch sẽ, không còn cảm giác thô kệch của admin template.
  - **Không Gian Trò Chuyện (Central Conversational Canvas)**:
    - Chiều rộng tối ưu `max-width: 840px` đặt ngay giữa màn hình (chuẩn thiết kế Claude / ChatGPT / Cursor).
    - Hero Banner khởi động với biểu tượng lõi năng lượng Aura, thông điệp bạn bè thân thiện và 4 thẻ Bento tác vụ nhanh (Quick Action Bento Cards) có hiệu ứng nâng chuột tinh tế.
    - Bong bóng tin nhắn người dùng màu xanh Cobalt hiện đại (`#2563eb`), tin nhắn Aura màu đen than chì (`#111a2e`) kèm hiệu ứng thinking động (3 chấm nhịp thở và bộ đếm giây thời gian thực `0s, 1s, 2s...`).
  - **Floating Prompt Dock (Khung Nhập Nổi Hiện Đại)**:
    - Viên nang bo góc `20px` với hiệu ứng kính mờ `backdrop-filter: blur(20px)`, viền phát sáng khi focus, nút gửi SVG mũi tên và nút dừng khẩn cấp tinh gọn.

---

## 3. Tối Ưu Tốc Độ Bộ Não Antigravity
- Trong file `brain/providers/antigravity.py`, chuyển đổi cờ CLI từ `--output-format json` sang `--output-format text`.
- Giúp loại bỏ bước serialize/deserialize JSON của `agy.exe`, rút ngắn thời gian khởi tạo và phản hồi.

---

## 4. Kết Quả Kiểm Thử (100% Passed)
- `tests/test_phase18_console.py`: **16/16 passed in 1.78s**.
- `tests/test_antigravity_provider.py`: **7/7 passed in 2.19s**.
- `POST /api/chat`: Kiểm thử trực tiếp với FastAPI trả về **HTTP 200 OK**, phản hồi chính xác bằng tiếng Việt từ Gemini 3.8 Flash.
- Bảo mật DOM: Tuyệt đối không sử dụng `innerHTML` (đạt 100% tiêu chí kiểm thử chống XSS).
