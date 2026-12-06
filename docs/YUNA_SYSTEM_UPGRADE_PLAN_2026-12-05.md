# Kế hoạch nâng cấp hệ thống YUNA

Ngày 05/12/2026. Ưu tiên độ tin cậy khi gửi tin, khả năng khôi phục và ranh giới dữ liệu giữa các chế độ AI. Kế hoạch tiếp nối nền hội thoại SQLite, `ModeCapabilities`, `SharedContextBuilder` và PRISMA v3.0 của bản hiện tại. [Kế hoạch trải nghiệm 03/12](YUNA_EXPERIENCE_UPGRADE_PLAN_2026-12-03.md) · [Audit 03/12](AUDIT_2026-12-03.md)

| Ưu tiên | Hạng mục | Kết quả nghiệm thu |
| --- | --- | --- |
| P0 | Nghiệm thu gửi ảnh trên Gemini Web và ChatGPT Web | Hai phiên Web đăng nhập thực phân tích đúng nội dung của ảnh thử. Khi tải lỗi, tin nhắn vẫn giữ ảnh để thử lại. |
| P1 | Vòng đời lượt chat và đích gửi | Ứng dụng phân biệt lỗi đăng nhập, upload, hạn mức và mất kết nối. Chuyển nhà cung cấp cần lựa chọn rõ ràng. |
| P1 | Kiểm thử và phát hành Android | CI chạy unit test hai flavor và kiểm thử WebView cô lập. Mỗi APK thử nghiệm truy được về commit và kết quả nghiệm thu. |
| P2 | Hợp đồng đa phương thức và ngữ cảnh | Các adapter dùng cùng mô hình dữ liệu cho lượt gửi, ảnh, persona và trí nhớ. Việc thử lại giữ đúng ảnh và cuộc trò chuyện. |
| P3 | Độ trễ, thoại và chuyển đổi Rust | Phát hành từng thành phần dựa trên số đo và kiểm thử tương đương. Có đường quay lại cho mỗi lần chuyển. |

## P0 — Nghiệm thu ảnh trên hai chế độ Web

- Chạy cùng một bộ ảnh mẫu trên cả hai dịch vụ. Dùng một ảnh có mã chữ hoặc chi tiết dễ đối chiếu để xác nhận mô hình thực sự đọc ảnh. Thử ảnh-only, ảnh kèm câu hỏi nhiều dòng, ảnh đã crop và lượt văn bản sau đó. Gemini Web yêu cầu phiên đăng nhập cho luồng tệp. Khả năng tải tệp của ChatGPT phụ thuộc phiên và hạn mức. [Gemini Apps Help](https://support.google.com/gemini/answer/14903178?co=GENIE.Platform%3DAndroid&hl=en) · [ChatGPT Image Inputs](https://help.openai.com/en/articles/8400551-chatgpt-image-inputs-faq)
- Kiểm tra mạng chậm, mất mạng trong lúc tải, hủy, thử lại và mở cuộc trò chuyện khác. Tiêu chí phát hành là không có lượt thiếu ảnh, trùng lượt hoặc lẫn dữ liệu trong ma trận này. Ghi phiên bản Android System WebView và flavor khi nghiệm thu.
- Khi DOM của nhà cung cấp thay đổi, báo rõ bước gặp lỗi và giữ ảnh để người dùng thử lại. Lưu một fixture đã bỏ dữ liệu cá nhân cho mỗi dạng composer đã xác minh để bắt lỗi trong lần cập nhật sau.

## P1 — Ổn định kết nối và phát hành

- Chuẩn hóa trạng thái lượt gửi từ `AuraRepository` đến `ChatViewModel`. Tách đang tải ảnh, đợi phản hồi, đang trả lời, gián đoạn và hoàn tất. Ràng buộc mỗi lượt với nhà cung cấp và cuộc trò chuyện đã chọn lúc gửi. Thử hủy trong lúc kết nối và trong lúc đọc stream. Chỉ ghi hoàn tất khi nhận dấu kết thúc hợp lệ từ transport.
- Thay nhận diện hết hạn mức theo chuỗi lỗi bằng mã lỗi có kiểu. Hiển thị đích nhận tin và ảnh ở composer. Khi người dùng bật fallback, hiện nhà cung cấp có thể nhận dữ liệu và giữ lựa chọn đó cùng lượt gửi. Nghiệm thu bằng lỗi 401, 429, hết quota, EOF giữa stream và đổi chế độ trong lúc gửi.
- Xác minh lại audit release về cấu hình API key, WebView debugging và log. Giới hạn log ở mã lỗi, tên nhà cung cấp và thời gian, dùng ảnh mẫu khi kiểm thử. Đồng thời đặt giới hạn tải ảnh tại Server Core trước khi đọc toàn bộ payload. [Audit bảo mật và upload](AUDIT_2026-12-03.md)
- Bổ sung job Android cho `testStandardDebugUnitTest`, `testAutomationDebugUnitTest` và bộ WebView trên API 35 cô lập mạng. Giữ kiểm thử Python và Rust hiện có trong CI. Chạy kiểm tra hai phiên Web thật trước bản phát hành ảnh đầu tiên và sau mỗi thay đổi adapter. [CI Python](../.github/workflows/tests.yml) · [CI Rust](../.github/workflows/rust-foundation.yml)

## P2 — Dùng chung dữ liệu lượt chat và ảnh

- Chuẩn hóa payload dùng chung với `conversationId`, mã lượt, đích gửi, văn bản, attachment ID, MIME và kết quả từng bước. Giữ binding phiên của từng provider trong SQLite. Dùng lại `AttachmentStore` để thử lại, sửa nhánh và tạo lại phản hồi với đúng tệp còn lưu. Bổ sung hỗ trợ nhiều ảnh sau khi vượt qua ma trận một ảnh và giới hạn bộ nhớ trên điện thoại.
- Mở rộng `ModeCapabilities` để phân biệt khả năng của adapter, khả năng của model và khả năng trong phiên đăng nhập hiện tại. Tái sử dụng `SharedContextBuilder` cho persona, tóm tắt và memory được phép gửi. Với ảnh tham chiếu lại, kiểm tra cuộc trò chuyện, nhánh và đích gửi trước khi đọc file.
- Nghiệm thu với lịch sử tạo từ bản cũ, khởi động lại, tệp bị mất, đổi provider và hai cuộc trò chuyện song song. So sánh câu trả lời trên cùng bộ câu hỏi tiếng Việt về trí nhớ, cách xưng hô và ảnh.

## P3 — Đo hiệu năng và mở rộng Rust theo từng thành phần

- Đo p50 và p95 từ lúc bấm gửi đến lúc tải xong, nhận token đầu và hoàn tất, theo từng chế độ. Với voice, đo từ lúc dứt lời đến lúc YUNA bắt đầu đọc và thời gian dừng phát khi người dùng ngắt lời. Dùng cùng bộ dữ liệu và thiết bị để so bản hiện tại với bản thử.
- Tận dụng kiểm thử tương đương Python và Rust đang có. Chuyển từng đường nóng theo số đo, ưu tiên đường gây chậm trên thiết bị thật. So kết quả hội thoại, bộ nhớ và lỗi khi ngắt mạng trước khi mở mặc định cho một thành phần. Giữ tùy chọn quay về backend trước đó trong giai đoạn phát hành thử.

Thứ tự triển khai đề xuất là nghiệm thu ảnh thật, đưa bộ hồi quy Android vào CI, rồi chuẩn hóa vòng đời lượt chat. Việc nâng cấp hợp đồng dữ liệu và chuyển thêm thành phần sang Rust đi sau khi nhóm đầu có số đo và tiêu chí kiểm tra ổn định.

## Kết quả triển khai

- Mỗi lượt giữ bản chụp của chế độ AI, đích gửi, cấu hình fallback và hội thoại. Việc thử lại qua REST chỉ tự xảy ra nếu WebSocket chưa chuyển lượt đi. Lỗi xác thực, hết hạn mức, giới hạn tốc độ và mất kết thúc stream có kiểu riêng.
- Cài đặt Quyền riêng tư có lựa chọn gửi văn bản sang ChatGPT Web. Mặc định tắt. Composer cho xem đích gửi chính và đích có thể nhận văn bản khi lựa chọn này được bật. Các lượt ảnh bám theo đích đã chọn.
- Dữ liệu lượt dùng chung mã yêu cầu, hội thoại, tin nhắn cục bộ và định danh ảnh. SQLite cập nhật thêm trường đích gửi cho ảnh. Thử lại, sửa nhánh và tạo lại phản hồi đọc đúng tệp còn lưu. Ảnh trong lịch sử cần cùng nhánh và cùng đích gửi để được tự tham chiếu.
- Bảng chẩn đoán Android hiển thị p50 và p95 theo chế độ cho đến 128 mẫu gần nhất của mỗi mốc. Thoại đo từ callback dứt lời đến callback bắt đầu phát và từ thao tác ngắt lời đến lệnh dừng của app. Âm thanh trên điện thoại thật vẫn cần nghiệm thu riêng.
- CI Android build hai flavor và chạy bộ fixture WebView cùng kiểm thử migration trên API 35 cô lập mạng. APK và báo cáo được lưu theo commit. [Workflow Android](../.github/workflows/android.yml)

### Số đo transport sau triển khai

Chạy 40 lượt mỗi tuyến trên Windows loopback bằng cùng dữ liệu mẫu. Đơn vị là mili giây, mỗi ô ghi p50 / p95. Các lượt kiểm tra cùng nội dung trả lời và dấu hoàn tất. [Benchmark transport](../scripts/benchmark_rust_chat_transport.py)

| Transport | REST | Phản hồi WS đầu tiên | Hoàn tất WS |
| --- | ---: | ---: | ---: |
| FastAPI | 0,856 / 1,116 | 0,631 / 1,118 | 1,202 / 2,068 |
| Rust qua FastAPI bridge | 1,711 / 2,345 | 0,910 / 1,159 | 1,486 / 1,783 |
| Rust trực tiếp | 0,601 / 0,812 | 0,280 / 0,753 | 0,428 / 0,920 |

### Kiểm chứng bản build

- Qua 642 kiểm thử Android JVM trên mỗi flavor Standard và Automation. Máy ảo `Yuna_API35` gắn với Orca qua 8 kiểm thử WebView và 1 kiểm thử migration SQLite. Bộ WebView dùng trang mô phỏng cô lập mạng để kiểm tra đính kèm, hủy, lỗi tải, nhận diện vùng trả lời cập nhật và đọc hoàn tất luồng ChatGPT.
- Qua 71 kiểm thử Python cho chat và Android, 31 kiểm thử Python với native wheel và 16 kiểm thử Rust transport. Hai APK release đã build và xác minh chữ ký v2/v3.
- Trên OPPO CPH2251 Android 13, Gemini Web trả đúng mã ảnh thử trong YUNA. Một mẫu ghi 2,927 giây đến khi ảnh sẵn sàng, 9,804 giây đến phản hồi đầu tiên và 11,591 giây đến hoàn tất. ChatGPT Web trả mã đúng trên trang nhà cung cấp dù WebView nền ban đầu bỏ sót câu trả lời. Bản cuối đọc được phản hồi ChatGPT Web hoàn tất từ luồng của chính lượt có ảnh. ADB ngắt trước bước đối chiếu mã hiển thị trên OPPO.
- Nghiệm thu còn mở gồm đo thoại thật và lần chạy workflow trên GitHub. Ca thử thoại trên OPPO dừng ở mã 11 của Android SpeechRecognizer. Mở Rust mặc định và mở rộng nhiều ảnh dựa trên kết quả nghiệm thu tương ứng. [Tài liệu Android SpeechRecognizer](https://developer.android.com/reference/android/speech/SpeechRecognizer#ERROR_SERVER_DISCONNECTED)

## Android 16 và bản phát hành 0.1.1

- Android Developer Console hiển thị `com.hoanthien.yuna.companion` đã đăng ký dưới tài khoản phân phối có giới hạn. Khóa đã xác minh trùng chứng chỉ ký APK và AAB. Cờ `-Paura.registeredPackage=true` chọn gói đã đăng ký. Build mặc định giữ `com.aura.companion` để cập nhật các bản đã cài bằng khóa tương ứng. Hai tên gói có dữ liệu cục bộ riêng. [Hướng dẫn build Android](ANDROID.md#signing-and-distribution)
- Các APK và AAB release nhắm API 36. Mỗi bản có 37 thư viện native đã qua kiểm tra ELF 16 KB cho arm64-v8a và x86_64. APK đã qua kiểm tra chữ ký v2/v3 và `zipalign`. `bundletool` xác nhận cấu trúc AAB và `PAGE_ALIGNMENT_16K`. [Hướng dẫn kiểm tra 16 KB của Android](https://developer.android.com/guide/practices/page-sizes)
- Qua 12 kiểm thử trên Orca Android 16 với trang 16 KB, 644 kiểm thử JVM cho mỗi flavor, 102 kiểm thử Python và 16 kiểm thử Rust transport. Bộ Orca kiểm tra WebView bằng trang mô phỏng, SQLite, shortcut và khởi tạo llama.cpp/Vosk.
- APK release `com.hoanthien.yuna.companion` đã cài và mở trên Orca Android 16 với trang 16 KB. Bốn shortcut đã đăng ký đúng đích `MainActivity` của gói cài đặt.
- Nhận diện giọng nói có thể thử kết nối lại khi Android ngắt dịch vụ trước khi nhận lời nói. Phản hồi thoại được lưu vào hội thoại và nhánh ban đầu nếu tin nhắn gốc vẫn còn. Ca thoại đầu cuối trên điện thoại vẫn chờ nghiệm thu.
