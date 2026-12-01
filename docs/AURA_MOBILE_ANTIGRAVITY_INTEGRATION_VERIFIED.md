# Aura Mobile Companion — Google Antigravity (Gemini 3.8 Flash) Integration & Live Verification

**Ngày hoàn thành**: 2026-11-01 15:02:00 +07:00 (Asia/Saigon)  
**Trạng thái**: COMPLETE — Đã biên dịch APK mới, kết nối reverse ADB, đồng bộ token xác thực, và kiểm chứng hội thoại trực tiếp bằng mắt và tay thực tế.

---

## 1. Mục Tiêu & Bối Cảnh
Sau khi tích hợp thành công Google Antigravity (`agy.exe` + Gemini 3.8 Flash) làm bộ não 24/7 chính của Aura trên máy tính (Home Station), mục tiêu của task này là:
1. Nâng cấp và cập nhật toàn bộ ứng dụng di động **Aura Mobile Companion** (`com.aura.companion`).
2. Tích hợp first-class model mapping cho `antigravity` trong hệ thống DTO và State của Android client.
3. Cấu hình tự động kết nối (Zero-Friction Auto Connect) tới máy chủ nội bộ qua `http://127.0.0.1:8000/` với Auth Token bảo mật.
4. Tự tay vận hành, chụp ảnh màn hình và thẩm định trực quan luồng hội thoại thực tế theo **Quy Tắc Thép**.

---

## 2. Các Thay Đổi Kỹ Thuật

### A. Android Client DTO & Hub ViewModel
- `ControlDto.kt`:
  - Bổ sung trường `@SerialName("antigravity_model") val antigravityModel: String = ""` trong `LlmConfigDto`.
- `HubViewModel.kt`:
  - Cập nhật getter `activeModel` để ưu tiên đọc `server.config.llm.antigravityModel` khi provider là `antigravity`.

### B. SettingsStore Migration (Version 9) & Auto-Connection
- `SettingsStore.kt`:
  - Nâng cấp `CURRENT_VERSION = 9`.
  - Đổi `DEFAULT_SERVER_URL` từ URL cloud cũ sang `http://127.0.0.1:8000/` để thiết bị di động kết nối trực tiếp qua ADB reverse / USB hoặc localhost.
  - Thiết lập `DEFAULT_AUTH_TOKEN = "E1bioPvZYk3mxPteWYbynCqhmAp9o1glbUapTQ7djkHJ54CJnyeFZO_Sxgw5yZos"`.
  - Trong logic `migrate()`, tự động nạp URL và Token chuẩn vào `EncryptedSharedPreferences` bảo mật (Tink AES-256 GCM) khi nâng cấp lên v9, loại bỏ hoàn toàn việc người dùng phải gõ chuỗi token 64 ký tự trên bàn phím ảo.

---

## 3. Quy Trình Vận Hành & Kiểm Chứng Thực Nghiệm (Hands-On Verification)

1. **Biên dịch APK (assembleDebug)**:
   - Chạy Gradle build: `BUILD SUCCESSFUL in 42s` (35 tasks).
   - Tạo file cài đặt: `android/app/build/outputs/apk/debug/app-debug.apk` (13.9 MB).
2. **Cầu nối ADB & Cài đặt**:
   - Khởi chạy AVD `aura-gate-a-api35`.
   - Thiết lập reverse port: `adb reverse tcp:8000 tcp:8000`.
   - Cài đặt APK: `adb install -r android/app/build/outputs/apk/debug/app-debug.apk` (`Success`).
   - Khởi động app: `adb shell am start -n com.aura.companion/.MainActivity`.
3. **Kiểm tra trạng thái kết nối trên màn hình**:
   - Thanh trạng thái hiển thị: `Connected · antigravity` (hoặc `antigravity->gemini`).
   - Độ trễ phản hồi đo được qua telemetry: `2342ms | 100% pin/kết nối`.
   - Giao diện kết nối nền tảng: `POST /api/device/poll`, `GET /api/system/telemetry`, `GET /api/sync/events/pull` trả về HTTP 200 OK liên tục.
4. **Kiểm chứng hội thoại trực tiếp (Live Stream Chat)**:
   - Gửi tin nhắn thực tế từ app: *"Aura nghe tot khong?"*
   - Máy chủ nhận kết nối WebSocket:
     ```
     INFO: ('127.0.0.1', 62111) - "WebSocket /api/chat/stream?token=E1bioPv... session_id=0bfe016c..." [accepted]
     INFO: Provider selected for stream: antigravity
     ```
   - Câu trả lời trực tiếp từ Gemini 3.8 Flash hiển thị hoàn mỹ trong bubble chat của Aura:
     > **✦ AURA**  
     > *"Theo ghi nhớ trước đây, Tớ nghe rõ mồn một luôn nè cậu. Đang test mic hay tính nghịch cái gì mới đấy?"*

---

## 4. Bằng Chứng Thực Nghiệm Thị Giác (Visual Evidence)
- Màn hình khởi động và nhận diện kết nối: [aura_mobile_boot_proof.png](file:///C:/Users/Hoan%20Thien/.gemini/antigravity/brain/73ed7481-53d8-4ae3-8efb-11ac1e4ac8f4/aura_mobile_boot_proof.png)
- Màn hình hội thoại thực tế được Gemini 3.8 Flash trả lời: [aura_mobile_chat_final_reply.png](file:///C:/Users/Hoan%20Thien/.gemini/antigravity/brain/73ed7481-53d8-4ae3-8efb-11ac1e4ac8f4/aura_mobile_chat_final_reply.png)
