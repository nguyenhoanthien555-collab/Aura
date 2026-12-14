# Yuna VTuber Studio

## Dùng khi lên sóng

1. Chạy `START_YUNA.bat`, vào Studio và chọn kiểu hiển thị ở bảng **Dedicated Stage Window**. Chọn **2.5D Anime** để giảm tải GPU hoặc **3D VRM** để dùng mô hình 3D.
2. Chọn nền, khung hình và 30 hoặc 60 FPS. Studio ghi nhớ các lựa chọn này cùng tùy chọn **Always on Top** trong trình duyệt hiện tại. Cửa sổ mở riêng và nút **Go Live** dùng chung cấu hình. Nếu cửa sổ đã mở, mở lại để áp dụng cấu hình mới.
3. Kiểm tra cử động bằng bảng **Biểu cảm** dưới hình Yuna. Nút **Test Voice** gửi nhịp khẩu hình mẫu. Muốn kiểm tra chất lượng giọng nói, hãy thử riêng đường âm thanh TTS.
4. Với OBS, dùng **Copy Link** cho Browser Source. Giữ kín đường dẫn nếu Studio đang dùng token. Với TikTok Live Studio, chụp cửa sổ **YUNA Live Stage**. Nếu nền trong suốt thành màu đen, chọn nền xanh hoặc hồng rồi dùng Chroma Key tương ứng.
5. Dùng **Save VRAM** để tạm dừng bản xem trước trong Studio. Sân khấu riêng vẫn hoạt động.

## Biểu cảm

Phím tắt hoạt động trên tab Studio có bảng biểu cảm khi cửa sổ đang được chọn. Dùng hàng số phía trên bàn phím. Khi con trỏ ở ô nhập liệu, hãy dùng các nút trên bảng.

| Phím | Tác dụng |
| --- | --- |
| Alt + 1 | Cười và hơi nghiêng đầu |
| Alt + 2 | Nháy một mắt |
| Alt + 3 | Ngạc nhiên, ngẩng đầu và tròn môi |
| Alt + 4 | Gật đầu hai nhịp |
| Alt + 5 | Ngại, cúi đầu và nhìn xuống |
| Alt + 0 | Bỏ biểu cảm đang diễn, giữ nguyên thoại và tracking |

Các biểu cảm tự kết thúc. Khi Yuna nói trong trạng thái vui, trêu đùa hoặc tò mò, Yuna có thể cười, nháy mắt hoặc gật đầu. Phản ứng tự động cách nhau ít nhất 6 giây và nhường cho tracking webcam hoặc lệnh thủ công.

## Khẩu hình và xử lý sự cố

- Dữ liệu âm lượng thực được ưu tiên. Nếu chỉ có lời thoại dạng chữ, Studio ước lượng năm dáng miệng theo nguyên âm tiếng Việt, gồm cả dấu thanh. Đây là ước lượng theo âm tiết. Mốc phát âm thực tế phụ thuộc giọng TTS.
- **Stop / Barge-In** ngắt lời và dừng khẩu hình của câu hiện tại. Biểu cảm thủ công và tracking vẫn hoạt động.
- **Ctrl + Shift + Y** bật hoặc tắt dừng khẩn cấp trong Studio. Khi dừng, Yuna nhắm mắt, khép miệng và bỏ biểu cảm đang phát. Lệnh biểu cảm bị khóa cho đến khi tiếp tục.
- Nếu sân khấu 3D mất WebGL hoặc không tải được mô hình VRM, cửa sổ đầu ra chuyển sang 2.5D và giữ nền đã chọn. Sau khi khắc phục, tải lại cửa sổ để thử 3D.
- Chỉ các cửa sổ đang kết nối với cùng máy chủ mới nhận lệnh. Khi mất kết nối, kiểm tra trạng thái Studio và quyền truy cập. Nếu vừa cập nhật phần mềm, chạy lại cả máy chủ và giao diện cùng phiên bản.

## Tích hợp

Gửi `POST /api/avatar/cue` với JSON `{"cue":"wink"}` và thông tin xác thực như các lệnh Studio khác. Các giá trị được hỗ trợ gồm `smile`, `wink`, `surprise`, `nod`, `shy` và `reset`. Trường `receivers` là số kết nối đang nghe sự kiện, có thể bao gồm chính Studio. Lệnh không được lưu để phát lại khi kết nối lại.

Luồng `/api/brain/mind-stream` phát `avatar_cue`, `stop_speech` và `kill_switch` cùng với sự kiện âm thanh hiện có. Yêu cầu Go Live chấp nhận trường `stage` tùy chọn có cùng cấu trúc với lệnh mở cửa sổ. Các ứng dụng cũ bỏ qua trường này vẫn dùng cấu hình mặc định 2D, trong suốt, chân dung, 30 FPS.

## Các nâng cấp tiếp theo

Đây là các đề xuất để chọn cho những phiên bản sau. Thứ tự ưu tiên dựa trên ảnh hưởng khi đang phát trực tiếp.

| Ưu tiên | Hạng mục | Cách kiểm chứng |
| --- | --- | --- |
| Cao | Đồng bộ miệng với thời điểm loa thực sự phát tiếng, có thanh chỉnh trễ theo thiết bị | Quay lại tiếng và hình cùng lúc, so sánh đầu câu, cuối câu và lúc ngắt lời |
| Cao | Cảnh báo mất tín hiệu webcam, âm thanh hoặc luồng sự kiện ngay trong Studio | Rút từng thiết bị, xác nhận cảnh báo không lọt vào hình phát và tự hết khi kết nối lại |
| Cao | Hồ sơ riêng cho OBS ngang, TikTok dọc và lúc chơi osu! | Đổi hồ sơ, kiểm tra vị trí đầu, vai, vùng chat và tải GPU |
| Cao | Phím biểu cảm toàn hệ thống khi cửa sổ trò chơi đang được chọn | Kiểm tra xung đột phím với osu!, OBS và phím dừng khẩn cấp |
| Vừa | Gắn cử chỉ với mốc combo, kết thúc bài, quà và tin nhắn đầu tiên | Phát lại chuỗi sự kiện đông người, giới hạn tần suất và kiểm tra ưu tiên lệnh tay |
| Vừa | Bổ sung tư thế vai, tay và động tác chào cho VRM | Kiểm tra giới hạn khớp, xuyên áo và tóc ở nhiều góc quay |
| Vừa | Thêm dáng lông mày, mắt cười và miệng buồn cho bộ hình 2.5D | So sánh biểu cảm ở góc nghiêng lớn, lúc chớp mắt và đang nói |
| Vừa | Phụ đề tiếng Việt tùy chọn cho lời đã phát | Thử câu dài, từ chuyên biệt osu!, ngắt lời và ẩn phụ đề khi dừng khẩn cấp |
| Sau | Đo tải CPU, GPU và độ trễ khi chạy đồng thời trò chơi, TTS và phần mềm phát | So sánh 2.5D và 3D trên cùng bài nhạc, cùng cảnh và cùng cấu hình máy |
| Sau | Kịch bản thử dài và phát lại sự kiện không cần lên sóng | Xác nhận không tăng bộ nhớ kéo dài, không phát trùng lời sau mất mạng |
