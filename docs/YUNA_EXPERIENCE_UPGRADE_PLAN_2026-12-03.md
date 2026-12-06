# Kế hoạch nâng cấp trải nghiệm và redesign Yuna Mobile

**Trạng thái:** bản kế hoạch v2 để xem xét; đã bổ sung audit UI/UX Android và phương án redesign; chưa triển khai.

**Ngày cập nhật:** 03/12/2026. **Mốc mã tham chiếu của khảo sát ban đầu:** `cad6ca0`. Ảnh audit là bản đang cài trên giả lập, chưa build/cài lại để xác nhận APK trùng tuyệt đối với source.

**Phạm vi:** Yuna Android dùng Jetpack Compose; đủ bảy nhóm trải nghiệm đã thống nhất và toàn bộ nhóm bề mặt tương tác mobile được liệt kê trong tài liệu. Bản web/console và desktop được để ngoài đợt này. Các chế độ mang tên ChatGPT Web/Gemini Web bên trong app Android vẫn thuộc phạm vi mobile.

Tài liệu này kết hợp kế hoạch tính năng F1–F7 với audit giao diện hiện tại và thiết kế mobile đề xuất. Mục tiêu là để Yuna nhớ đúng hơn, phản hồi rõ hơn, nói chuyện tự nhiên hơn và giúp hoàn thành việc thật với ít thao tác hơn. Redesign ưu tiên sửa sự khó hiểu trong trạng thái và tổ chức thông tin, sau đó mới hoàn thiện màu, icon, kính mờ và chuyển động.

**Cách đọc:** phần 1–17 giữ đặc tả tính năng, dữ liệu và điều kiện nghiệm thu; phần 18–25 bổ sung bằng chứng audit, hướng thiết kế, đặc tả từng màn, component native, roadmap giao diện và kiểm chứng. Khi có khác biệt về phạm vi giao diện, phần cập nhật mobile 18–25 được ưu tiên. Không bỏ các yêu cầu bảo toàn dữ liệu và kiểm chứng chức năng của phần 1–17 để đổi lấy hình thức.

**Đề xuất trọng tâm:** giữ nhận diện kem–đất nung; giữ bốn tab điều hướng; giảm số lớp điều khiển cùng xuất hiện; cấu hình phụ thuộc chế độ AI; dùng Liquid Glass có chọn lọc; triển khai bằng Compose khi được yêu cầu. Đề xuất thiết kế chưa phải quyết định kiến trúc đã chấp nhận.

Mọi tên cấu trúc dữ liệu, trạng thái, trường mở rộng, feature flag và component mới dưới đây là **đề xuất thiết kế**, trừ phần được ghi rõ là đã có. Tác vụ hiện tại chỉ viết tài liệu Markdown từ audit đã thực hiện. Không bắt đầu code, migration, cài skill/package, build, cài APK, đổi quyền hoặc triển khai. 27 ảnh hiện trạng nằm trong [thư mục bằng chứng](../artifacts/ui-audit-20261203/).

## Mục lục

1. [Kết quả mong muốn và giới hạn](#1-kết-quả-mong-muốn-và-giới-hạn)
2. [Hiện trạng đã đối chiếu](#2-hiện-trạng-đã-đối-chiếu)
3. [Nguyên tắc sản phẩm và kiến trúc](#3-nguyên-tắc-sản-phẩm-và-kiến-trúc)
4. [Nền dùng chung](#4-nền-dùng-chung)
5. [F1 Trí nhớ xuyên cuộc trò chuyện](#5-f1-trí-nhớ-xuyên-cuộc-trò-chuyện)
6. [F2 Phản hồi nhanh và dễ hiểu](#6-f2-phản-hồi-nhanh-và-dễ-hiểu)
7. [F3 Hội thoại bằng giọng nói](#7-f3-hội-thoại-bằng-giọng-nói)
8. [F4 Hiểu ảnh và màn hình](#8-f4-hiểu-ảnh-và-màn-hình)
9. [F5 Thực hiện việc trên điện thoại](#9-f5-thực-hiện-việc-trên-điện-thoại)
10. [F6 Lịch sử hội thoại](#10-f6-lịch-sử-hội-thoại)
11. [F7 Tính cách nhất quán](#11-f7-tính-cách-nhất-quán)
12. [Dữ liệu hợp đồng và đồng bộ](#12-dữ-liệu-hợp-đồng-và-đồng-bộ)
13. [Thứ tự triển khai và công việc](#13-thứ-tự-triển-khai-và-công-việc)
14. [Kiểm thử và đo trải nghiệm](#14-kiểm-thử-và-đo-trải-nghiệm)
15. [Phát hành và quay lại bản cũ](#15-phát-hành-và-quay-lại-bản-cũ)
16. [Rủi ro và quyết định cần chốt](#16-rủi-ro-và-quyết-định-cần-chốt)
17. [Điều kiện hoàn thành và bàn giao](#17-điều-kiện-hoàn-thành-và-bàn-giao)
18. [Audit UI/UX mobile và bằng chứng](#18-audit-uiux-mobile-và-bằng-chứng)
19. [Hướng thiết kế và hệ thống thị giác](#19-hướng-thiết-kế-và-hệ-thống-thị-giác)
20. [Điều hướng và tổ chức thông tin](#20-điều-hướng-và-tổ-chức-thông-tin)
21. [Đặc tả redesign từng bề mặt tương tác](#21-đặc-tả-redesign-từng-bề-mặt-tương-tác)
22. [Công nghệ native và đánh giá các đề xuất](#22-công-nghệ-native-và-đánh-giá-các-đề-xuất)
23. [Roadmap redesign mobile](#23-roadmap-redesign-mobile)
24. [Nghiệm thu giao diện và đo trải nghiệm](#24-nghiệm-thu-giao-diện-và-đo-trải-nghiệm)
25. [Nguồn tham khảo và giới hạn bàn giao](#25-nguồn-tham-khảo-và-giới-hạn-bàn-giao)

## 1. Kết quả mong muốn và giới hạn

### 1.1 Bảy kết quả anh phải cảm nhận được

| Nhóm | Trải nghiệm đích | Ví dụ nghiệm thu dễ hiểu |
| --- | --- | --- |
| F1 Trí nhớ | Nối lại việc cũ mà không phải kể lại | Hôm sau mở app, hỏi “tiếp việc hôm qua” và Yuna tìm đúng dự án hoặc hỏi lại nếu có nhiều khả năng |
| F2 Phản hồi | Luôn biết lời nhắn đã được nhận và Yuna đang làm gì | Có phản hồi giao diện ngay; chờ model không giống app bị treo; dừng được lượt trả lời |
| F3 Giọng nói | Nói, ngừng một nhịp, ngắt lời và tiếp tục tự nhiên | Anh nói “khoan, ý anh là…” thì âm thanh cũ dừng và câu mới không bị mất |
| F4 Ảnh | Ảnh nhìn thấy trong chat cũng là ảnh model thực sự nhận | Chụp một lỗi, chọn vùng cần hỏi, Yuna trả lời dựa trên ảnh đó |
| F5 Thao tác | Có thể giao một số việc thường dùng và theo dõi kết quả | “Nhắc anh lúc 9 giờ sáng mai” có bản nháp, xác nhận khi cần và kết quả đã kiểm chứng |
| F6 Lịch sử | Quay lại, tìm và tiếp tục cuộc trò chuyện cũ | Tạo chat mới vẫn còn chat cũ; tìm một từ sẽ nhảy đến đúng tin |
| F7 Tính cách | Đổi model vẫn nhận ra Yuna | Cách xưng hô, độ dài trả lời và sở thích giao tiếp được giữ theo lựa chọn của anh |

### 1.2 Phạm vi ưu tiên

- **Ưu tiên trải nghiệm A:** F1, F2, F3; đây là phần dùng liên tục trong chat và gọi.
- **Ưu tiên trải nghiệm B:** F4, F5; ưu tiên vài tình huống dùng thật, làm tốt xuyên suốt.
- **Nền bắt buộc:** định danh hội thoại của F6, khả năng từng mode và persona tối thiểu của F7 cần đi sớm vì các nhóm khác phụ thuộc.
- **Ưu tiên redesign mobile:** trạng thái có căn cứ → chat → trí nhớ → giọng nói → báo thức → cài đặt → hoàn thiện hiệu ứng và độ thích ứng. Thứ tự này là thứ tự trải nghiệm; thay đổi chức năng vẫn phải theo phụ thuộc dữ liệu ở phần 13.
- Tính năng đã có phải được nối và kiểm chứng trước khi mở thêm một hệ thống tương tự.
- Mỗi giai đoạn giao được một lát tính năng từ đầu đến cuối: UI → xử lý → lưu/đồng bộ → khôi phục → kiểm thử.

### 1.3 Ngoài phạm vi

- Viết lại toàn bộ backend, thay Rust-first hybrid hoặc chuyển mọi thứ sang một ngôn ngữ.
- Mua phần cứng, fine-tune model, thêm nhà cung cấp mới hoặc chạy model lớn hơn khi chưa có phép đo.
- Redesign bản web/console hoặc desktop, thay linh vật và đổi nhận diện thương hiệu. Redesign toàn bộ nhóm bề mặt tương tác Android hiện thuộc phạm vi đề xuất, theo phần 18–25.
- Tạo một trợ lý tự thao tác mọi việc không giới hạn; F5 chỉ mở từng loại tác vụ có thể kiểm chứng.
- Biến quyền riêng tư/bảo mật thành một đợt refactor lớn. Các ràng buộc liên quan trực tiếp tới nhớ, ảnh, mic và hành động vẫn phải được giữ.
- Cam kết mọi mode có cùng tốc độ, context window, tool calling hay khả năng nhìn ảnh.
- Tự động chuyển từ standalone sang Server Core, tự bật micro nền hoặc tự gửi lịch sử sang provider khác.

### 1.4 Cách hiểu số liệu trong kế hoạch

Các ngưỡng thời gian và tỷ lệ ở phần kiểm thử là **mục tiêu ban đầu**, chưa phải benchmark hiện tại. Phải đo baseline trên cùng thiết bị, mạng, mode và bộ câu hỏi trước khi chốt ngưỡng phát hành. Thời gian UI xử lý, thời gian provider sinh chữ và thời gian phát âm thanh phải được đo riêng.

## 2. Hiện trạng đã đối chiếu

### 2.1 Những phần hiện có và có thể tận dụng

| Khu vực | Thành phần đã thấy trong repo | Hướng tận dụng |
| --- | --- | --- |
| Chat Android | `ChatViewModel`, `AuraRepository`, `AuraStreamClient`, sự kiện started/chunk/complete/failed | Mở rộng luồng hiện tại thay vì dựng bộ điều phối chat thứ hai |
| Lưu chat | `Transcript`, `SessionStore`, `StoredConversation`, `TranscriptStore`, `TranscriptCodec` | Giữ tương thích dữ liệu cũ và quan hệ transcript/session khi bổ sung nhiều hội thoại |
| Bề mặt chat | Màn hình chat và floating overlay cùng quan sát transcript | Giữ đồng bộ hai bề mặt khi đổi chat, gửi tin hoặc dừng lượt |
| AI mode | Direct OpenAI, ChatGPT Web, Gemini Web, On-Device, Server Core | Gắn khả năng thật và cùng quy tắc ngữ cảnh vào các adapter hiện tại |
| Memory | Python profile/episodic/companion/retrieval/pipeline, Rust hybrid recall và transcript | Dùng lại storage/retrieval; tránh thêm vector database nếu chưa chứng minh cần |
| Quản lý memory | `MemoryHubViewModel`, `MemorySection`, route facts/graph/episodes | Mở rộng cho standalone/cache và hiển thị lỗi/trạng thái thay vì làm màn hình quản lý khác |
| Voice | `AuraVoiceManager`, `LiveDuplexCallActivity`, wake nền, native bridge | Nâng phát theo câu, nhận diện và ngắt lời trên vòng đời âm thanh sẵn có |
| Agent | `AgentRunDriver`, runtime/task runtime, consent, policy, postcondition | Tận dụng đường thực thi đã có; model chỉ đề xuất, runtime xác thực và kiểm chứng |
| Persona | Android prompt builder, Python prompt/persona/style validator, Rust Brain persona | Cùng đặc tả nội dung và bộ kiểm thử; giữ các renderer theo nền tảng |
| Đồng bộ | Routes register/push/pull/ack/conflicts và cơ chế sync hiện có | Xác định event/entity hiện hữu trước khi mở rộng envelope |

### 2.2 Khoảng trống trải nghiệm đã quan sát từ mã

1. `DirectWebPromptBuilder` mặc định lấy bốn **message**, mỗi message 240 ký tự; không đồng nghĩa bốn cặp lượt hỏi–đáp. Gemini gọi cùng builder với 16 message × 1.200 ký tự, Direct OpenAI lấy mười message. Đây là giới hạn của dữ liệu app đóng gói, không phải giới hạn context thực của model.
2. `MemoryHubViewModel.refresh()` gọi các route server để lấy overview/facts/graph/episodes; lỗi từng phần có nhánh bị bỏ qua. Standalone cần trạng thái rõ ràng và quyền xem trí nhớ đang thực sự được dùng.
3. TTS trong nhánh chat hoàn tất và voice call nhận câu cuối sau `StreamEvent.Complete`; đã có prefetch trong voice manager nhưng cần đối chiếu cách nó được nối trước khi thêm hàng đợi đọc câu.
4. UI chat tạo `context` chứa ảnh, nhưng các nhánh Direct trong repository nhận text và không chuyển context ảnh theo cùng đường. Cần kiểm chứng payload từ đầu đến cuối cho từng mode.
5. `wantsDeviceAction()` trả false với standalone. Khả năng nhận lệnh làm việc hiện phụ thuộc đường chạy, không chỉ model thông minh đến đâu.
6. `newConversation()` reset session và xóa transcript local đang dùng. Chưa thấy ở luồng được kiểm tra một danh sách hội thoại có thể tìm và mở lại.
7. Persona được dựng riêng ở nhiều đường, tạo nguy cơ khác xưng hô/phong cách khi chuyển mode.
8. Wake nền hiện dùng tên gọi legacy “Aura ơi”; sản phẩm đã mang tên Yuna. Có thể nâng tương thích tên gọi sau khi đo false wake, không đổi chỉ bằng một chuỗi UI.

### 2.3 Mức độ chắc chắn và giới hạn khảo sát

- Khảo sát ban đầu là đối chiếu source và trạng thái dự án. Đợt cập nhật đã bổ sung 27 ảnh mobile trên giả lập; chưa phải nghiên cứu người dùng hoặc đo pin/độ trễ trên thiết bị thật. Xem phạm vi bằng chứng và các phần chưa kiểm chứng ở mục 18.1.
- `codegraph status` hiện lỗi `no such column: status`; không rebuild index trong tác vụ lập kế hoạch. Các kết luận trên dựa vào file đã đọc trực tiếp.
- Kết quả kiểm thử trước đó chỉ là baseline tham khảo: Python tập trung 124 pass/2 fail/1 skip; hai failure là kỳ vọng contract cũ. Android 599/599 được ghi trong persistent state, chưa chạy lại trong tác vụ này.
- Không lấy trạng thái “đã build” làm bằng chứng tính năng ảnh, trí nhớ hoặc voice đã đáp ứng trải nghiệm đề xuất.

## 3. Nguyên tắc sản phẩm và kiến trúc

### 3.1 Nguyên tắc trải nghiệm

1. Anh không phải hiểu tên provider để biết có thể chat, gửi ảnh hay giao việc.
2. Yuna nói rõ khi không biết, khi chỉ đang đề xuất và khi đã kiểm chứng xong.
3. Một thao tác chỉ có một kết quả hiển thị chính; reconnect, retry và đổi mode không tạo bong bóng hoặc hành động trùng.
4. Giữ lời nhắn, file đính kèm và phần trả lời đã nhận khi có lỗi; cho lựa chọn tiếp tục hoặc thử lại rõ ràng.
5. Cách gọi “anh/em” là gợi ý ban đầu theo cuộc trò chuyện này, không hardcode bất biến cho mọi người dùng.
6. Chỉ hiện tùy chọn nâng cao khi chúng giúp quyết định. Chẩn đoán kỹ thuật nằm sau mục chi tiết.
7. Mọi thao tác quan trọng có thể hoàn thành bằng chạm, kể cả khi voice không hoạt động.
8. Không tạo cảm giác Yuna nhớ lâu chỉ bằng việc nhồi thêm lịch sử; phải có provenance, sửa/quên và kiểm thử nhớ sai.

### 3.2 Những ràng buộc kiến trúc phải giữ

- `AuraRepository` tiếp tục làm cổng chat/capability trên Android; UI không gọi trực tiếp nhiều provider để tự chọn kết quả.
- `ChatViewModel` quản lý UI state; dữ liệu bền vững ở lớp data, không nhét vào composable hoặc coroutine sống theo màn hình.
- Giữ transport native/hybrid, server auth, sync authority và agent policy theo `.Codex/decisions.md` cho đến khi có quyết định thay thế được duyệt.
- Không để Android và server tự ghi cùng một fact mà không có revision, scope và chủ thể có quyền quyết định bản cuối.
- Standalone hoạt động không cần server; tính năng cần server phải hiện rõ điều kiện và có đường suy giảm hợp lý.
- Giữ tương thích standard/automation. Không đưa quyền Accessibility hoặc khả năng không được phép vào standard để tạo sự giống nhau giả tạo.
- Dữ liệu mở rộng có version; đọc được dữ liệu cũ; field thêm không làm app cũ hỏng. Không sửa các fixture parity chỉ để hợp thức hóa thay đổi ngoài phạm vi.

## 4. Nền dùng chung

### 4.1 Tách bốn loại định danh

| Khái niệm đề xuất | Ý nghĩa | Quy tắc |
| --- | --- | --- |
| Conversation ID của app | Cuộc trò chuyện anh nhìn thấy | Bền qua khởi động lại và đổi provider |
| Turn/message ID | Một lượt gửi và từng bản ghi tin nhắn | Tạo trước khi gửi; retry liên kết lại được; khóa callback cũ |
| Provider session/thread ID | Phiên mà server hoặc Web provider sử dụng | Gắn với adapter, tài khoản và conversation; không dùng thay conversation ID |
| Task/action ID | Việc có tác dụng thực trên thiết bị | Dùng runtime/idempotency hiện có; không tái sử dụng theo text của câu hỏi |

Không giả định UUID local có thể gửi thẳng thành session ID của backend. Phải có mapping được lưu và khôi phục; reset thread Web không được xóa cuộc trò chuyện local.

### 4.2 Gói ngữ cảnh chung ở mức dữ liệu

Đề xuất một đặc tả ngữ cảnh gồm: persona phiên bản hiện tại, lựa chọn xưng hô/phong cách, thời gian và múi giờ, tin nhắn mới, các message gần đây, summary đã commit, memory liên quan có nguồn, attachment references và capability của lượt gửi.

Yêu cầu:

- Từng adapter chuyển gói dữ liệu này sang định dạng provider; không dùng một prompt văn bản duy nhất cho mọi giao thức.
- Tính budget sau khi chọn model/capability. Dành chỗ cho câu hỏi mới, phần trả lời và tool/result; cắt context cũ có kiểm soát.
- Đơn vị budget chính là token khi có tokenizer đúng. Nếu chỉ ước lượng được, dùng giới hạn bảo thủ và ghi rõ mức ước lượng trong chẩn đoán.
- Không cắt giữa thông tin quan trọng, giữa user/tool-result hoặc giữa Unicode grapheme tùy tiện để đạt số ký tự.
- Ưu tiên: chỉ dẫn đang có hiệu lực → câu hỏi/ảnh hiện tại → dữ kiện liên quan → summary → lịch sử gần; thông tin thừa ít liên quan bị bỏ trước.
- Memory, nội dung OCR và tool output được đánh dấu là dữ liệu; không được nâng thành chỉ dẫn có quyền ghi đè persona/policy.
- Giữ danh sách ID/revision của memory đã dùng cho lượt đó để giải thích, vô hiệu cache và xử lý quên.
- Không gửi nguyên kho trí nhớ cho provider chỉ vì context window lớn.

### 4.3 Ma trận khả năng thực tế

Mỗi adapter cần báo hoặc khai báo có kiểm chứng: text streaming, image input, context budget, cancellation, TTS route, tool proposal, local execution, persistence và server dependency. Đây là **đề xuất**, chưa phải một API mới đã tồn tại.

| Chế độ | Chat + history local | Memory chung | Ảnh | Thao tác điện thoại | Giọng nói |
| --- | --- | --- | --- | --- | --- |
| Server Core | Giữ, mở rộng mapping | Tận dụng backend hiện có | Theo provider/model cấu hình | Theo runtime và flavor | Tận dụng server/native fallback |
| Direct OpenAI | Giữ | Đưa context được phép vào payload | Chỉ model đã kiểm chứng image input | Giai đoạn sau: đề xuất tác vụ qua runtime đã kiểm soát | STT/TTS trên thiết bị hoặc server tùy cấu hình |
| ChatGPT Web | Giữ | Prompt budget có summary | Chỉ bật sau E2E upload thật | Không coi văn bản trả lời là tool call đáng tin | Không phụ thuộc việc Web có voice riêng |
| Gemini Web | Giữ | Cùng quy tắc, budget riêng | Chỉ bật sau E2E upload thật | Tương tự ChatGPT Web | Tương tự Direct OpenAI |
| On-Device | Giữ cả khi mất mạng | Local recall trong budget model | Chỉ khi pipeline/model local hỗ trợ | Theo khả năng planner đã kiểm chứng | Theo STT/TTS thực có trên máy |

Không kiểm chứng được một ô thì UI báo chưa hỗ trợ; không âm thầm bỏ ảnh, làm giả kết quả hoặc tự đổi sang mode khác.

### 4.4 Trạng thái dùng chung cho một lượt

Đề xuất vòng đời: `draft → preparing → sending → waiting_first_content → streaming → completed`. Các nhánh: `interrupted`, `failed`, `cancelled`; task có vòng đời riêng; voice có vòng đời riêng.

- `completed` chỉ khi có bằng chứng kết thúc đúng giao thức.
- Lỗi sau khi đã có text tạo bản trả lời gián đoạn, không biến thành hoàn tất chỉ vì có chữ.
- Cancel là ý định của người dùng, tách khỏi network failure; callback tới muộn không được mở lại lượt đã đóng.
- UI có thể hiển thị bản nháp ngay; transcript cuối, memory extraction và task result chỉ commit theo điều kiện từng loại.
- Mỗi conversation chỉ có một lượt sinh chủ động ở phiên bản đầu. Chính sách khi đổi chat phải được chốt trước khi triển khai nền.

## 5. F1 Trí nhớ xuyên cuộc trò chuyện

### 5.1 Hành vi cần có

- **F1-01:** Nhớ facts, sở thích, dự án và việc đang tiếp tục giữa nhiều ngày và sau khởi động lại.
- **F1-02:** Giữ thông tin liên quan khi đổi mode trong cùng chat; không hứa mang toàn bộ ngữ cảnh qua mọi tài khoản Web.
- **F1-03:** Lệnh “nhớ giúp anh”, “sửa lại”, “quên chuyện đó” có kết quả kiểm chứng và UI tương ứng.
- **F1-04:** Phân biệt thông tin anh trực tiếp nói với điều Yuna suy đoán, ví dụ giả định, câu trích dẫn và câu trả lời của model.
- **F1-05:** Hỏi lại khi “việc hôm qua” khớp nhiều dự án; không chọn đại rồi nói như chắc chắn.
- **F1-06:** Có chế độ chat không đưa nội dung vào trí nhớ dài hạn. Việc không ghi memory phải tách với việc có lưu history local hay không.
- **F1-07:** Hiển thị trí nhớ có hiệu lực trên mode hiện tại, trạng thái đồng bộ và lỗi tải dữ liệu.

### 5.2 Phân loại dữ liệu

| Loại | Ví dụ | Cách giữ đề xuất |
| --- | --- | --- |
| Fact người dùng xác nhận | Tên gọi muốn dùng, múi giờ | Fact có nguồn, revision; cập nhật theo xác nhận mới |
| Preference | Thích câu trả lời ngắn, giọng chậm | Preference có scope toàn cục hoặc hội thoại |
| Project/goal | Đang làm một ứng dụng, bước tiếp theo | Có trạng thái active/completed và thời điểm cập nhật |
| Episode | Một buổi đã xử lý một lỗi | Lưu diễn biến ngắn và liên kết hội thoại nguồn |
| Working summary | Tóm tắt một đoạn chat dài | Chỉ cho conversation/branch tương ứng; có watermark message |
| Dữ liệu tạm | Ảnh màn hình đang xem, trạng thái app | TTL ngắn, không tự biến thành fact lâu dài |

### 5.3 Luồng ghi và sửa

1. Sau một lượt đủ điều kiện, dùng selector/pipeline sẵn có để tạo candidate.
2. Candidate phải có source message/conversation, người nói, loại, thời gian, scope và mức chắc chắn.
3. Explicit “nhớ…” có ưu tiên rõ, nhưng vẫn loại dữ liệu không nên lưu hoặc yêu cầu bất khả thi.
4. Thông tin mâu thuẫn được so với revision hiện có; không dùng heuristic “bản nào tới server sau thì đúng” cho mọi trường.
5. Đề xuất tự lưu preferences ít rủi ro với thông báo nhẹ; facts quan trọng, mâu thuẫn hoặc nhạy cảm cần anh xác nhận. Chính sách tự lưu là điểm cần duyệt.
6. Ghi thành công mới báo “đã nhớ”; nếu chỉ nằm trong hàng chờ local thì ghi “đã lưu trên máy, chờ đồng bộ”.
7. Sửa/quên cập nhật revision và vô hiệu cache, summary/context liên quan. Không để nội dung đã quên được tạo lại từ summary cũ ở lần mở chat sau.
8. Không tự ghi assistant reply, lỗi, partial transcript hoặc OCR làm sự thật về người dùng.

### 5.4 Luồng tìm và sử dụng

1. Resolve conversation/branch và memory scope.
2. Lấy working summary hợp lệ và cửa sổ lịch sử gần.
3. Dùng retrieval/hybrid hiện có để xếp hạng facts/episodes liên quan; ưu tiên nội dung được xác nhận, còn hiệu lực.
4. Loại item bị xóa, hết hạn, không được phép gửi cloud hoặc có scope không khớp.
5. Ghép trong budget; giữ provenance cho từng item.
6. Khi không có bằng chứng, trả lời không nhớ hoặc hỏi thêm; không tạo ký ức để giữ tính cách.

Summary được tạo ngoài đường phản hồi chính khi có thể, có khóa theo conversation và watermark/revision. Retry, edit, delete hoặc nhánh mới phải làm summary cũ mất hiệu lực đúng phạm vi. Cần có fallback deterministic khi dịch vụ summary lỗi.

### 5.5 Standalone và đồng bộ

- Khảo sát trước những store local/Android sync đã có; thêm cache chỉ khi chưa có thành phần đáp ứng.
- Server tiếp tục authority cho các memory do server quản lý theo quyết định hiện tại. Standalone có namespace local và pending mutations được định danh riêng.
- Khi kết nối lại, đồng bộ qua cơ chế push/pull/ack hiện có nếu entity tương thích; không viết đường sync riêng bằng HTTP ad hoc.
- Một thao tác “quên” có tombstone/revision để thiết bị offline không hồi sinh fact cũ.
- Giữ riêng thao tác xóa chat, quên facts được trích từ chat và xóa file đính kèm; UI giải thích phạm vi trước khi xóa.
- Nếu chưa giải quyết được authority và conflict, giao bản memory local trước; chưa bật ghi song song hai nơi.

### 5.6 Bề mặt UI

- Mục “Yuna đang nhớ” dễ đọc: thông tin cá nhân, sở thích, dự án/việc đang làm; giao diện graph nâng cao vẫn có thể giữ bên trong.
- Mỗi item có nguồn, thời điểm và sửa/quên; item pending có trạng thái.
- Từ một tin nhắn có “Nhớ điều này” và xem những memory liên quan nếu đã trích.
- Khi lookup lỗi, hiển thị lỗi tải một phần; không diễn giải danh sách trống là “Yuna không biết gì”.

### 5.7 Thành phần và nghiệm thu

**Tái sử dụng:** `memory/selection.py`, `pipeline.py`, `retrieval.py`, `companion.py`, `profile.py`, `models.py`; Rust `yuna-memory`; `MemoryHubViewModel`, `MemorySection`, `MemoryDtos`, `AuraRepository`; sync hiện hữu.

**Nghiệm thu bắt buộc:** nhớ sau restart; sửa fact có mâu thuẫn; quên không hồi sinh từ cache/summary/sync; giữ scope giữa hai chat; xử lý offline; không nhớ sai từ câu giả định; đổi mode không tự mất preferences. Bộ kiểm thử và ngưỡng nằm ở mục 14.

## 6. F2 Phản hồi nhanh và dễ hiểu

### 6.1 Yêu cầu trải nghiệm

- **F2-01:** Chạm gửi có bong bóng/trạng thái phản hồi ngay, giữ nội dung nếu mạng lỗi.
- **F2-02:** Phân biệt “Đang kết nối”, “Yuna đang trả lời” và “Đang thực hiện”; chỉ hiện giai đoạn hệ thống biết thật.
- **F2-03:** Stream chữ mượt, không giật cuộn hoặc làm bàn phím mất focus.
- **F2-04:** Dừng được cả text và audio của đúng lượt; callback cũ không làm xuất hiện thêm nội dung.
- **F2-05:** Stream bị ngắt vẫn giữ phần đã nhận và gắn nhãn gián đoạn; có thử lại hoặc tiếp tục rõ ràng.
- **F2-06:** Fallback không tạo hai câu trả lời hoặc đổi provider âm thầm khi dữ liệu/khả năng thay đổi.

### 6.2 Công việc kỹ thuật phục vụ trải nghiệm

1. Đo các mốc: nhấn gửi, UI nhận, bắt đầu request, chữ đầu, câu đầu đủ đọc, hoàn tất, audio đầu.
2. Đánh dấu cold/warm theo model/WebView/connection. Không trộn request khởi động đầu tiên vào số đo warm.
3. Kiểm tra preload/khởi tạo đã có trước khi thêm warm-up; không gửi inference giả tốn tiền chỉ để làm ấm.
4. Giảm công việc đồng bộ trên main thread; batch cập nhật UI nhỏ thay vì recompose toàn bộ mỗi ký tự.
5. Tối ưu budget context có đo lường, không cắt memory hay ảnh quan trọng để có số TTFT đẹp.
6. Gắn cancellation đến request, DOM observer/WebView turn, tác vụ TTS và callback; dùng turn ID/generation để chặn callback tới muộn.
7. Với Web adapter toàn cục, cần admission/serialization rõ ràng; hai chat không được ghi đè `activeCallbacks` của nhau.
8. Xử lý lỗi JSON/SSE, kết thúc bất thường, timeout từng giai đoạn và total timeout. Không coi EOF có text là bằng chứng complete.
9. Retry tự động chỉ trước khi có side effect hoặc nội dung được chấp nhận, theo chính sách của đường chạy; không replay task mutating.
10. Phân loại quota/rate limit/network/session expired; chỉ đề xuất hành động khắc phục phù hợp.

### 6.3 Chính sách UI khi gián đoạn

| Tình huống | Hiển thị | Hành động được đề xuất |
| --- | --- | --- |
| Chưa nhận chữ và lỗi mạng | Tin của anh còn nguyên, thông báo ngắn | Thử lại cùng request semantics, đổi mode khi anh chọn |
| Có chữ rồi mất mạng | Giữ partial, nhãn “Phản hồi bị gián đoạn” | Tiếp tục hoặc tạo bản trả lời mới; không nối mù text hai provider |
| Anh bấm dừng | Giữ phần nhận, trạng thái đã dừng | Gửi câu khác hoặc tiếp tục; không hiện như lỗi hệ thống |
| Provider cần đăng nhập | Hướng dẫn đăng nhập đúng tài khoản | Mở màn hình login, quay lại không mất draft |
| Lượt đang đợi task | Card tiến độ thực | Xem bản nháp/xác nhận/dừng; không giả stream như một câu chat |

### 6.4 TTS theo câu liên kết với F3

- Chỉ phát những đoạn ổn định; Web DOM có thể sửa text nên cần phân biệt appended và revised.
- Queue giới hạn; câu sau có thể chuẩn bị trong khi câu trước phát, nhưng không tạo hàng chờ dài khó dừng.
- Có quy tắc cho dấu câu, dấu ba chấm, số thập phân, viết tắt tiếng Việt, URL, code block và danh sách.
- Không đọc code/JSON, tool draft chưa được render hoặc status kỹ thuật như văn nói.
- Nếu postprocessor sửa nội dung đã phát, không đọc lại toàn bộ. Phải có chiến lược ổn định phần đã phát hoặc báo đính chính khi ý nghĩa đổi; persona/style nên áp từ prompt và bộ lọc incremental tương thích.
- Khi lỗi/cancel, các đoạn chưa phát bị hủy; partial không trở thành full answer chỉ vì âm thanh đã chạy.

**Tái sử dụng:** `ChatViewModel.streamReply`, `AuraRepository`, `AuraStreamClient`, các Direct clients/bridges, `AuraVoiceManager` và prefetch hiện tại.

**Nghiệm thu:** mất mạng trước/sau chữ đầu; double tap; dừng rồi gửi ngay; switch chat/mode khi stream; Web callback tới muộn; partial restore sau process death; cuộn lên đọc lịch sử không bị kéo xuống.

## 7. F3 Hội thoại bằng giọng nói

### 7.1 Những hành vi cần nâng

- **F3-01:** Hiện transcript đang nhận dạng để anh biết mic nghe đúng; partial STT không được gửi thành nhiều lượt.
- **F3-02:** Hiểu tiếng Việt, tên riêng và câu pha tiếng Anh trong bộ từ vựng dùng thực tế.
- **F3-03:** Phân biệt ngừng ngắn trong câu với kết thúc câu; có timeout và nút gửi thủ công.
- **F3-04:** Anh có thể ngắt lời khi máy hỗ trợ đủ; có nút dừng luôn dùng được khi không có AEC đáng tin.
- **F3-05:** Đọc sớm theo câu, giọng/tốc độ theo cài đặt; không đổi giọng bất ngờ sau lỗi.
- **F3-06:** Rời cuộc gọi, mic bị thu hồi quyền, Bluetooth đổi hoặc app mất audio focus đều thoát đúng vòng đời.
- **F3-07:** Voice và text sử dụng cùng conversation, memory và persona; không tạo lịch sử độc lập chỉ nằm trong Activity.

### 7.2 Vòng đời âm thanh đề xuất

`idle → listening → finalizing_stt → waiting_response → speaking → listening`. Các nhánh gồm interrupted, paused, permission_denied và ended.

- State owner nằm trong lớp điều phối hiện có được mở rộng; Activity chỉ phản ánh trạng thái và gửi ý định.
- Khi barge-in: dừng playback/queued audio của turn cũ → hủy generation còn chạy theo chính sách → chốt trạng thái partial → nhận câu mới.
- STT final được commit một lần. Cùng đoạn audio không được gửi lại do callback onResults/onEndOfSpeech lặp.
- Preview xác nhận hành động tách khỏi conversation audio; tiếng preview không được nhận thành “đồng ý”.
- Khi TTS hỏng: text vẫn thành công; báo voice chưa phát được, chỉ chuyển fallback giọng theo lựa chọn đã có.
- Vòng nghe không chạy lại sau khi cuộc gọi kết thúc; dùng lifecycle và generation token để chặn scheduleListen cũ.

### 7.3 Cải thiện STT và ngắt lời

1. Khảo sát engine trên OPPO thực tế, offline recognizer, Vosk wake, native voice và cấu hình echo hiện có.
2. Xây bộ câu đánh giá được đồng ý sử dụng, có ground truth; không dùng audio thật làm training tự động.
3. Tách lỗi nhận từ, lỗi endpointing, lỗi intent và tiếng vọng; chọn cách sửa theo nguyên nhân.
4. Dùng phrase hints/từ vựng riêng nếu engine hỗ trợ; không đọc hết memory nhạy cảm vào engine chỉ để tăng nhận tên.
5. Bật partial display khi hỗ trợ; giữ final ổn định trước khi gửi request có tác dụng thực.
6. Đo barge-in trên loa ngoài, tai nghe dây và Bluetooth. Nếu AEC không đủ, chuyển sang push-to-talk rõ ràng.
7. Đề xuất nhận thêm “Yuna ơi”, giữ legacy “Aura ơi” trong giai đoạn chuyển đổi; phải đo false wake/false reject trước khi đổi mặc định.

### 7.4 Cài đặt và giao diện

- Chọn giọng, tốc độ và nghe thử ngắn; giải thích giọng nào cần server/mạng.
- Trạng thái mic rõ, mức âm lượng không đóng vai bằng chứng model đã nghe đúng.
- Có transcript trong cuộc gọi, nút sửa câu nhận sai trước khi thực hiện hành động, dừng và kết thúc dễ chạm.
- Khi tai nghe ngắt, không tự phát nội dung nhạy cảm ra loa; chính sách audio route cần được chốt và test.
- Wake nền là tùy chọn riêng, không bị bật bởi việc anh chọn mode voice.

**Tái sử dụng:** `AuraVoiceManager`, `LiveDuplexCallActivity`, `BackgroundWakeService`, `BackgroundWakeCard`, `VoiceNativeBridge`, Rust voice/duplex đang có. Không tạo engine STT/TTS mới trước baseline.

**Nghiệm thu:** nói/ngừng/nói tiếp; ngắt lời; tiếng vọng; im lặng; câu ngắn “ừ”; tên riêng; mất mạng; audio focus; Bluetooth; quyền mic; app background; xoay màn hình; kết thúc cuộc gọi không còn mic/queue sống.

## 8. F4 Hiểu ảnh và màn hình

### 8.1 Trải nghiệm đích

- **F4-01:** Anh chọn ảnh, chụp ảnh hoặc chủ động lấy màn hình; có thumbnail và xem trước trước khi gửi.
- **F4-02:** Có thể chọn vùng cần hỏi, xoay và hủy ảnh; app giữ được attachment khi request lỗi.
- **F4-03:** Mode không nhận ảnh phải được báo trước lúc gửi. Không chuyển ảnh thành một prompt text chung chung rồi trả lời như đã nhìn thấy.
- **F4-04:** Yuna phân biệt thông tin nhìn thấy, phần không đọc rõ và phần suy luận; có thể hỏi ảnh gần hơn.
- **F4-05:** Câu hỏi tiếp “nút đó ở đâu?” phải trỏ đến ảnh trước trong cùng conversation/branch khi ảnh còn được giữ và được phép sử dụng.
- **F4-06:** Sau restart, lịch sử thể hiện ảnh còn hay đã bị xóa, thay vì mất ảnh âm thầm hoặc crash khi giải mã.

### 8.2 Luồng dữ liệu đề xuất

1. Nhận ảnh qua luồng chọn/chụp hiện có; kiểm tra quyền theo thao tác, không xin tất cả từ lúc mở app.
2. Chuẩn hóa orientation và định dạng; giữ bản nguồn hoặc dẫn chiếu phù hợp, thumbnail riêng cho UI.
3. Preview và crop cho anh chọn. Không dùng file preview độ phân giải thấp làm ảnh chính ngoài ý muốn.
4. Kiểm tra kích thước, pixel count và giới hạn capability trước decode/upload; không giữ nhiều bản bitmap lớn trên main thread.
5. Tạo attachment reference bền vững gắn message/conversation; payload mạng được tạo theo adapter.
6. Server/OpenAI dùng cấu trúc ảnh đúng hợp đồng của provider/model được xác minh lúc triển khai.
7. Web adapter cần kiểm chứng upload, file input, upload complete và câu trả lời trên thread đúng. Chưa chứng minh được thì giữ trạng thái không hỗ trợ ảnh.
8. On-Device chỉ nhận ảnh khi runtime/model local có vision thật; không dựa vào tên model hoặc nhãn UI.
9. Ghi trạng thái uploaded/failed/interrupted theo turn; không đánh dấu ảnh đã được model nhận chỉ vì upload local xong.
10. Commit text và attachment linkage nhất quán; retry có thể dùng lại file còn hợp lệ, không tự gửi một tin khác thiếu ảnh.

### 8.3 Các tình huống ưu tiên

| Tình huống | Hành vi cần thấy | Điều cần tránh |
| --- | --- | --- |
| Ảnh chụp lỗi phần mềm | Đọc đúng dòng lỗi và gợi ý bước tiếp theo | Bịa stack trace hoặc phiên bản không hiện trên ảnh |
| Hỏi vị trí nút trong màn hình | Nêu vị trí bằng mô tả dễ xác định | Tự click khi anh chỉ đang hỏi |
| Ảnh nhiều chữ tiếng Việt | Trích đoạn liên quan, giữ dấu | Tự bổ sung chữ mờ như chắc chắn |
| Cắt một vùng | Trả lời theo vùng đã chọn | Dùng nhầm ảnh/vùng trước đó |
| Hỏi tiếp về ảnh | Biết attachment nào được nhắc tới | Gửi mọi ảnh trong lịch sử mỗi lượt |
| Mode không hỗ trợ | Đề xuất đổi sang mode có ảnh và giữ draft | Âm thầm bỏ attachment |

### 8.4 Ảnh màn hình và quyền riêng tư trong trải nghiệm

- Lấy ảnh hiện tại khi anh yêu cầu; không bật upload nền bằng một thao tác đính kèm ảnh.
- Cho xem/crop để loại vùng riêng tư. Redaction tự động nếu có chỉ hỗ trợ, không được hứa che hết mọi thông tin.
- Ảnh phục vụ câu hỏi không tự thành memory dài hạn hoặc vật liệu học tập.
- Phân biệt screenshot hỏi đáp với observation của agent đang thực hiện tác vụ; mỗi luồng phải có scope và vòng đời riêng.
- Xóa chat/ảnh phải xử lý bản gốc, thumbnail, cache và remote reference do app kiểm soát. Không hứa xóa dữ liệu phía provider khi chưa có khả năng thực hiện.

### 8.5 Thành phần và nghiệm thu

**Tái sử dụng:** `ChatViewModel.attachImage/conversationContext`, `ChatScreen`, `AuraRepository.send/stream`, Direct adapters, `server/routes/screen.py`, `vision/`, local vision bridge nếu đã có hỗ trợ phù hợp.

**Bản đầu:** một ảnh mỗi lượt, crop, retry và restore đúng. Nhiều ảnh/tài liệu là phần mở rộng sau khi một ảnh chạy đáng tin.

**Nghiệm thu:** kiểm tra request thực có ảnh đúng; thay ảnh trước gửi; ảnh-only; ảnh hỏng/khổng lồ; portrait rotation; ảnh có dấu tiếng Việt; mode switch; upload mất mạng; restart; xóa ảnh; hỏi tiếp; hai conversation có ảnh khác nhau không lẫn.

## 9. F5 Thực hiện việc trên điện thoại

### 9.1 Phạm vi tác vụ ban đầu

| Nhóm | Ví dụ | Điều kiện |
| --- | --- | --- |
| Mở ứng dụng | “Mở ứng dụng ghi chú” | Resolve đúng app; hỏi khi trùng tên; kiểm tra mở thành công |
| Nhắc nhở/báo thức | “Nhắc anh 9 giờ sáng mai” | Giải ngày/giờ/múi giờ; xác nhận dữ kiện thiếu; dùng hệ thống reminder/alarm hiện có |
| Lịch | “Tạo lịch họp chiều thứ sáu” | Có quyền và lịch đích; bản nháp nội dung/thời gian; không tự đoán giờ |
| Tìm thông tin phục vụ câu hỏi | “Tìm giúp anh thông tin về…” | Dùng đường tìm kiếm hiện có khi khả dụng; phân biệt mở trang với đã tìm được câu trả lời |
| Soạn nội dung để gửi | “Soạn tin báo anh đến muộn” | Standard dùng composer/intent theo khả năng hiện có; không nói đã gửi nếu mới mở bản nháp |

Thứ tự giao: mở app → nhắc nhở → lịch → các tác vụ còn lại. Tác vụ đa bước trên giao diện chỉ mở theo whitelist tình huống đã test; không cam kết điều khiển mọi app.

### 9.2 Yêu cầu sản phẩm

- **F5-01:** Phân biệt “giải thích cách làm” với “làm giúp anh”; câu hỏi về nút bấm không tự biến thành hành động.
- **F5-02:** Giữ cuộc trò chuyện khi chuyển sang làm việc; card tác vụ có mục tiêu, bước hiện tại và kết quả.
- **F5-03:** Hiện bản nháp cho thao tác cần xác nhận; dùng consent/policy hiện có và giữ đúng dữ kiện đã được duyệt.
- **F5-04:** Anh có thể hủy; app nói rõ đã dừng trước khi làm, đã làm một phần hay chưa biết kết quả.
- **F5-05:** Chỉ nói “đã xong” khi có evidence/postcondition phù hợp.
- **F5-06:** Đổi mode không được làm anh tưởng tool vẫn có thể dùng khi không có executor.
- **F5-07:** Có đường dùng thủ công khi thiếu quyền; chỉ dẫn một việc cụ thể thay vì lỗi kỹ thuật dài.

### 9.3 Tách khả năng suy luận và quyền thực thi

1. Adapter/model tạo đề xuất thao tác ở định dạng có schema và giới hạn.
2. Runtime đã có kiểm tra capability, policy, arguments, task budget và yêu cầu xác nhận.
3. Preview được render từ arguments đã chuẩn hóa; không lấy câu văn tự do của model làm bản nháp có hiệu lực.
4. Approval gắn với action/step và nội dung fingerprint; sửa thời gian/người nhận làm approval cũ hết hiệu lực.
5. Executor thực hiện qua API/intent có cấu trúc trước, Accessibility chỉ khi flavor/quyền/tình huống cho phép.
6. Verifier kiểm tra kết quả rồi mới báo hoàn tất. Timeout không rõ kết quả không được tự replay thao tác có side effect.
7. Lưu task summary và evidence tối thiểu để phục hồi sau restart mà không coi tác vụ chưa rõ là đã được duyệt.

Đối với Web mode, text/DOM response không mặc nhiên là tool call đáng tin. Nếu chưa có đề xuất có cấu trúc và runtime phù hợp, chỉ có thể đưa hướng dẫn hoặc chuyển sang đường làm việc đã được anh chọn. Không tái tạo một executor mới trong WebView.

### 9.4 Card tác vụ và phục hồi

Đề xuất trạng thái card: preparing, needs_input, awaiting_confirmation, running, verified_success, failed, cancelled, unknown_result.

- Hiện “đang mở ứng dụng” thay vì phần trăm tự suy đoán.
- Khi cần thêm giờ/ngày/người nhận, hỏi một câu tập trung và giữ phần đã hiểu.
- Với tác vụ đã làm một phần, card ghi bước nào đã xong; retry tiếp từ điểm được runtime cho phép.
- Nút “Hoàn tác” chỉ hiện khi có thao tác bù được định nghĩa và kiểm chứng; không hứa undo cho tin nhắn đã gửi.
- Resume chat khác không được gắn task đang chạy sang nhầm conversation.
- Nếu người dùng chỉnh ý định bằng voice, clear bản nháp cũ và yêu cầu xác nhận mới theo policy.

### 9.5 Thành phần và nghiệm thu

**Tái sử dụng:** `ChatViewModel.wantsDeviceAction/startAgentTask`, `AgentRunDriver`, accessibility service, `server/routes/agent.py`, `server/routes/device.py`, `server/device_gateway.py`, `agent/runtime.py`, `agent/task_runtime.py`, `tools/executor.py`, Rust agent policy/postcondition đang có.

**Nghiệm thu:** mode/flavor capability đúng; diễn giải “mai” qua nửa đêm; thiếu giờ; app trùng tên; thiếu quyền; từ chối xác nhận; sửa draft; cancel giữa bước; mất mạng sau side effect; callback lặp; restart khi đang đợi xác nhận; không báo thành công khi verifier chưa pass.

## 10. F6 Lịch sử hội thoại

### 10.1 Hành vi bắt buộc

- **F6-01:** Tạo chat mới tạo conversation mới; chat cũ vẫn mở lại được trên máy.
- **F6-02:** Danh sách có tiêu đề, thời điểm, đoạn xem trước và ghim/lưu trữ; không bắt anh tự đặt tên mọi chat.
- **F6-03:** Tìm kiếm văn bản tiếng Việt, có/không dấu theo thiết kế được kiểm chứng; mở đúng message và phần ngữ cảnh xung quanh.
- **F6-04:** Sửa câu hỏi tạo nhánh hoặc bản trả lời mới có quan hệ rõ; không sửa âm thầm lịch sử nguồn mà summary/memory đang dựa vào.
- **F6-05:** Regenerate giữ bản trả lời trước để xem lại; retry của request lỗi không tạo nhầm một cuộc chat mới.
- **F6-06:** App chính và floating overlay nhìn cùng active conversation; không ghi đè session khi cập nhật đồng thời.
- **F6-07:** Khôi phục sau crash không mất các message đã commit hoặc hiện spinner vô hạn.

### 10.2 Giao diện đề xuất

1. Nút lịch sử ở vị trí dễ tìm trên chat, mở drawer/list có tìm kiếm.
2. Danh sách chia gần đây/cũ hơn nếu cần; ghim ưu tiên, có tùy chọn đổi tên.
3. Tiêu đề có fallback deterministic từ câu hỏi đầu, sinh tiêu đề bằng model chỉ khi phù hợp và không làm chậm gửi tin.
4. Archive tách khỏi delete. Xóa chat giải thích ảnh hưởng tới history, attachments và memory đã trích.
5. Message menu: sao chép, sửa câu hỏi, thử lại/tạo câu trả lời khác, nhớ điều này; chỉ hiện lệnh có ý nghĩa với message đó.
6. Khi đang stream mà chọn chat khác: phiên bản đầu đề xuất dừng lượt với partial được giữ và chuyển sau phản hồi UI rõ. Nếu muốn tiếp tục nền, đó là phần mở rộng riêng phải kiểm tra lifecycle/admission.
7. UI không tự cuộn xuống đáy khi anh đang đọc message cũ; có nút quay về cuối và chỉ báo nội dung mới.

### 10.3 Đề xuất lưu trữ và migration

- Model hiện tại chỉ là `StoredConversation(messages, sessionId)`. Không biến file preferences thành một mảng JSON khổng lồ chứa mọi chat/ảnh.
- Ưu tiên thiết kế local store có transaction và tìm kiếm. Cần khảo sát storage Android hiện có; chưa chốt thêm Room/dependency trong kế hoạch này.
- Lựa chọn sơ bộ: SQLite theo công cụ đã có hoặc một wrapper tối thiểu; nếu chọn Room phải có lý do, migration test và đánh giá dependency.
- Giữ encryption/Keystore boundary phù hợp với dữ liệu hiện tại. SQLite mới không tự có mã hóa chỉ vì preferences cũ được mã hóa.
- Migration đọc transcript cũ, tạo một conversation legacy, bảo toàn message ID/text/timestamp/failed và mapping session; hoàn thành transaction rồi mới chuyển đọc sang store mới.
- Có migration marker idempotent; app bị kill giữa chừng không tạo hai bản history hoặc ghi rỗng lên dữ liệu cũ.
- Giữ bản dữ liệu cũ làm recovery trong giai đoạn chuyển, không xóa ngay khi migrate.
- Search index phải cùng vòng đời xóa/sửa và cùng ranh giới lưu trữ; không để nội dung bị xóa còn hiện trong FTS.
- Pagination/lazy loading; mở chat nhiều nghìn message không giải mã toàn bộ ảnh và render mọi bubble một lúc.

### 10.4 Sửa, nhánh và regenerate

1. Message edit tạo user revision/nhánh mới, giữ liên kết với message nguồn.
2. Summary và context của nhánh mới chỉ lấy tổ tiên hợp lệ, không lấy các câu trả lời cũ nằm sau điểm sửa.
3. Memory trích từ đoạn bị sửa được đánh dấu cần đánh giá lại; facts đã được anh xác nhận riêng không bị xóa mù.
4. Regenerate không tái thực thi tool side effect của câu trả lời trước. Muốn làm lại tác vụ phải là request rõ ràng theo runtime.
5. Web provider không hỗ trợ branch từ điểm cũ thì dựng thread mới theo context đã chọn; không dùng thread cũ có nội dung tương lai sai nhánh.
6. Không cần làm cây nhánh trực quan đầy đủ ở bản đầu; có thể giữ lựa chọn phiên bản trả lời và nhánh hiện hành với dữ liệu chuẩn bị cho mở rộng.

### 10.5 Thành phần và nghiệm thu

**Tái sử dụng:** `Transcript`, `SessionStore`, `TranscriptStore`, `TranscriptCodec`, `ChatPersistenceTest`, `ChatViewModel`, `ChatScreen`, `ChatTranscript`, sync hiện có. Giữ vai trò một store phục vụ UI và session, tránh hai writer độc lập.

**Nghiệm thu:** migrate dữ liệu cũ; restart/kill trong migration; new chat không mất chat cũ; search tiếng Việt; đổi chat từ overlay; chỉnh message; regenerate không replay action; xóa attachments/index; file lỗi không bị ghi đè bằng dữ liệu rỗng; performance với history dài.

## 11. F7 Tính cách nhất quán

### 11.1 Các yếu tố cần thống nhất

- **F7-01:** Tên Yuna, cách xưng hô và phong cách theo lựa chọn của anh giữ được giữa mode và phiên.
- **F7-02:** Có ba lựa chọn độ chi tiết dễ hiểu: ngắn gọn, cân bằng, giải thích kỹ. Chọn toàn cục hoặc riêng chat.
- **F7-03:** Chế độ trò chuyện thoải mái thay đổi giọng văn, không thay độ chính xác hoặc quyền thực thi.
- **F7-04:** Sửa trực tiếp “gọi anh là…”, “bớt emoji”, “trả lời ngắn thôi” có hiệu lực đúng scope và được lưu như preference phù hợp.
- **F7-05:** Khi làm việc cần cấu trúc, Yuna đưa nội dung rõ; khi trò chuyện thường ngày, câu văn tự nhiên. Không chèn opener/câu đùa cố định mọi lượt.
- **F7-06:** Không bịa kỷ niệm, kết quả hành động, cảm xúc người dùng hay khả năng đang có để tạo cảm giác gần gũi.

### 11.2 Đặc tả persona chung

Đề xuất versioned persona specification ở mức dữ liệu, bao gồm identity, pronoun preferences, detail level, tone, emoji preference và quy tắc cho thông tin không chắc chắn. Không tạo một prompt “chuẩn” dài không giới hạn rồi copy sang mọi file.

- Server Python, Rust Brain và Android giữ renderer tương ứng theo cùng spec và bộ fixture.
- Tận dụng prompt assets/persona validator hiện có; xem xét cách chia sẻ dữ liệu/đóng gói asset trước khi thêm hệ thống mới.
- Thứ tự ưu tiên: ràng buộc runtime → yêu cầu hiện tại của anh → preference theo chat → preference toàn cục → mặc định persona.
- Dữ liệu retrieved, ảnh/OCR và lời trích dẫn không được sửa persona hoặc xưng hô lâu dài nếu anh không yêu cầu.
- Model-specific formatting chỉ biến đổi giao thức, không tự thay nội dung persona cốt lõi.
- Postprocessing phải bảo vệ code, trích dẫn, tên riêng và dữ kiện; tránh sửa câu phát âm đã phát thành ý khác.
- Cho phép khác biệt tự nhiên giữa model; nghiệm thu theo hành vi và consistency, không yêu cầu cùng một câu chữ.

### 11.3 Phương án UI

- Một nhóm “Cách Yuna trò chuyện” với xưng hô, độ chi tiết, mức thân mật và emoji; preview vài câu ngắn.
- Lựa chọn dùng giọng nói nằm ở Voice, nhưng tên/xưng hô và detail level lấy chung preference.
- Có “Chỉ cho cuộc trò chuyện này” và quay về mặc định.
- Không cần đưa mood vector, prompt template hoặc tham số model vào giao diện phổ thông.

### 11.4 Bộ đánh giá và nghiệm thu

- Chào hỏi, hỏi kỹ thuật, nói đang mệt, nhờ giải thích, yêu cầu ngắn, yêu cầu sâu, đổi cách xưng hô và sửa preference.
- Câu hỏi không biết đáp án, memory mâu thuẫn, ảnh không rõ và task thất bại: persona không được che giấu tình trạng thật.
- Chuyển mode giữa hội thoại; restart; private chat; câu trích dẫn chứa xưng hô khác; code có từ trùng với filler.
- Đánh giá người thật theo rubric: đúng ý, tự nhiên, nhất quán, không lặp, không bịa. Không dùng số emoji hoặc sentiment như đại diện duy nhất cho chất lượng.

**Tái sử dụng:** `brain/prompt_builder.py`, `persona.py`, `personality.py`, `persona_validator.py`, prompt assets, `rust/yuna-brain/src/persona.rs`, Brain runtime, `DirectWebPromptBuilder`, `DirectOpenAiClient`, settings hiện có.

## 12. Dữ liệu hợp đồng và đồng bộ

### 12.1 Mô hình logic đề xuất

Bảng này là thiết kế cần đối chiếu schema hiện có, **không phải yêu cầu tạo ngay các bảng hoặc class trùng tên**.

| Thực thể | Trường logic cần có | Liên kết/quy tắc |
| --- | --- | --- |
| Conversation | ID, title, created/updated time, archived/pinned state, active branch, revision | ID không đổi khi đổi provider; delete có trạng thái/tombstone khi sync |
| Message/turn | ID, conversation/branch, role, parent/revision, text, timestamp, trạng thái, provider thực trả lời | Terminal rõ; retry/edit có quan hệ với bản trước; không ghi mỗi token vào disk |
| Provider binding | Conversation/branch, provider/account scope, session/thread ref, last accepted turn | Không log credential; reset binding không xóa conversation |
| Summary | Conversation/branch, covered message watermark, source revision, summary text, version | Chỉ dùng khi nguồn còn hợp lệ; rebuild khi edit/delete/quên ảnh hưởng |
| Memory item | ID, kind, value, scope, source refs, confidence/status, revision, timestamps, tombstone | Mở rộng facts/preferences/episodes hiện có; có authority rõ |
| Attachment | ID, message ref, local URI/ref, MIME, dimensions, hash, thumbnail ref, trạng thái/retention | Không lưu bitmap/base64 lớn trong preferences/transcript text |
| Task reference | Turn ref, task/action IDs, state, verified outcome, evidence refs | Task runtime là authority; chat chỉ lưu liên kết/tóm tắt |
| Speech segment tạm | Turn ID, sequence, stable text range, state, playback position | Queue RAM có giới hạn; không cần sync toàn bộ PCM/audio |
| Experience preference | Pronouns, tone, detail, voice preferences, scope, revision | Explicit update có ưu tiên; xử lý sync conflict |

### 12.2 Hợp đồng chat mở rộng

- Giữ các request/response/event hiện có khi có thể, bổ sung metadata versioned thay vì đổi tên mọi field.
- Cần biểu diễn được conversation/turn, attachment refs, context version, provider thực trả lời, completion/interruption và task link.
- `started/chunk/complete/failed` hiện hữu tiếp tục dùng; việc thêm interrupted/cancelled hoặc metadata terminal phải có compatibility adapter cho client/server cũ.
- Chunk cần sequence/offset hoặc quy tắc ổn định tương đương để deduplicate. Web sửa toàn đoạn cần replace semantics, không giả vờ mọi thay đổi đều append.
- Một terminal event được chấp nhận cho mỗi generation; các event sau terminal bị bỏ và được đếm trong diagnostics.
- API fallback sau một partial stream không ghép vô điều kiện câu trả lời của hai model thành một message thành công.
- Log đủ IDs và timing cho chẩn đoán, không ghi prompt/memory/ảnh/audio thô theo mặc định.
- Các operation mới về list/search/open/archive/branch là nhu cầu logic; URL và DTO cuối phải được chốt sau khảo sát routes/schema, không coi tên endpoint giả định là đã có.

### 12.3 Định nghĩa commit

| Dữ liệu | Khi nào được chốt | Khi có lỗi |
| --- | --- | --- |
| Tin anh gửi | Lưu local cùng ID trước/đồng thời enqueue có kiểm soát | Giữ trạng thái chưa gửi/failed để retry |
| Câu trả lời | Theo completion đúng giao thức; partial được lưu riêng trạng thái | Không ingest partial thành memory fact |
| Speech final | Khi engine chốt và người dùng chưa hủy | Partial chỉ hiển thị, không trigger action |
| Fact/preference | Khi mutation được store có authority chấp nhận | Pending/failed hiển thị đúng; không báo đã sync khi chưa ack |
| Kết quả task | Khi runtime/verifier chốt | Unknown giữ nguyên, không tự đánh dấu failed rồi replay |
| Migration | Sau transaction và integrity/read-back check | Tiếp tục đọc dữ liệu cũ/recovery path; không ghi rỗng |

### 12.4 Offline và nhiều thiết bị

1. Bản đầu đảm bảo local-only hoàn chỉnh trước khi bật sync entity mới.
2. Dùng event IDs/idempotency và ack hiện có nếu đáp ứng; timestamp không đủ để deduplicate mọi mutation.
3. Preferences theo field có revision; explicit user correction có thể cần resolution khi hai máy sửa cùng field.
4. History là append theo message/branch, không đồng bộ bằng cách ghi đè toàn bộ transcript cuối cùng.
5. Memory delete cần tombstone và thời hạn giữ đủ để thiết bị quay lại; policy chưa chốt thì không purge tombstone tự động.
6. Attachment tải theo nhu cầu, có trạng thái local/remote/missing; không đồng bộ mọi ảnh mỗi lần mở app.
7. API/Web account switch không tự ghép lịch sử từ tài khoản khác; local conversation được giữ nhưng provider binding phải được xác thực lại.
8. Không triển khai dual-write không có transaction/outbox/recovery semantics. Nếu hệ thống hiện hữu chưa hỗ trợ, giao đọc cache trước và tách write-sync thành milestone sau.

## 13. Thứ tự triển khai và công việc

### 13.1 Đồ thị phụ thuộc

```mermaid
flowchart TD
    P0[Đo baseline và chốt hợp đồng] --> P1[Conversation ID và context chung]
    P1 --> P2[History store và migration]
    P1 --> P3[Persona chung tối thiểu]
    P2 --> P4[Memory và nối việc cũ]
    P3 --> P4
    P1 --> P5[Streaming và phản hồi UI]
    P5 --> P6[Voice theo câu và ngắt lời]
    P4 --> P6
    P1 --> P7[Ảnh theo capability]
    P2 --> P7
    P1 --> P8[Tác vụ có xác minh]
    P3 --> P8
    P4 --> P9[History UI tìm sửa nhánh]
    P2 --> P9
    P6 --> P10[Nghiệm thu toàn luồng]
    P7 --> P10
    P8 --> P10
    P9 --> P10
```

F6 xuất hiện sớm dưới dạng định danh/store/migration, chưa phải làm toàn bộ màn hình lịch sử trước tính năng anh ưu tiên. F7 cũng đi sớm ở mức spec/preferences; polish phong cách làm sau khi có bộ đánh giá.

### 13.2 Giai đoạn 0 — Baseline và thiết kế đủ để bắt đầu

**Mục tiêu:** biết rõ cái gì đang hoạt động và chốt các giao điểm trước khi đổi code.

- [ ] P0.1 Chốt revision triển khai và lập danh sách thay đổi local để tránh trộn công việc khác.
- [ ] P0.2 Xác nhận danh mục capabilities của năm mode, hai Android flavor và cấu hình server/native/hybrid dùng thật.
- [ ] P0.3 Chạy bài chat/voice/memory hiện tại trên thiết bị đại diện; đo cold/warm riêng.
- [ ] P0.4 Kiểm tra storage Android và sync entities hiện có; xác định phần nào đã có transaction/search/encryption.
- [ ] P0.5 Chốt conversation/turn/provider/task identity, terminal semantics và API compatibility.
- [ ] P0.6 Chốt phạm vi tự lưu memory, chính sách đổi chat khi stream và quyền fallback.
- [ ] P0.7 Phân loại test đỏ sẵn có; sửa test contract bằng quyết định schema đúng nếu thực sự cần, không nới assertions chỉ để pass.
- [ ] P0.8 Lập bộ fixture tiếng Việt và sheet đo baseline không chứa secrets/dữ liệu riêng tư không cần thiết.

**Đầu ra:** bản capability matrix đã kiểm chứng, schema/authority draft được duyệt, baseline và danh sách regression có trước.

**Điều kiện qua:** không còn mơ hồ về chủ thể ghi dữ liệu, scope memory và cách nhận diện cùng một lượt. Nếu một quyết định còn mở, chỉ triển khai phần không phụ thuộc nó.

### 13.3 Giai đoạn 1 — Nền hội thoại và persona tối thiểu

- [ ] P1.1 Bổ sung ID/mapping bền vững nhưng giữ adapter cho `Transcript`/`SessionStore` hiện có.
- [ ] P1.2 Cài capability snapshot theo mode/model/flavor; UI giữ các nút cũ nhưng có kiểm tra đúng khả năng.
- [ ] P1.3 Chuẩn hóa context specification và budget; cùng test fixture qua các renderer.
- [ ] P1.4 Chuẩn hóa persona preferences tối thiểu: xưng hô, detail level, tone.
- [ ] P1.5 Chốt conversation-scoped admission cho các Web bridge singleton; late callback chỉ tác động lượt gốc.
- [ ] P1.6 Thử round-trip một hội thoại qua API, Web, local và Server Core ở những mode có sẵn, không đòi cùng output.

**Đầu ra:** cùng một conversation local sống qua đổi mode và restart; cùng preference/context semantics.

**Gate:** mọi mode text còn dùng được; không lẫn session/account; chưa thay đổi side-effect runtime.

### 13.4 Giai đoạn 2 — Store nhiều hội thoại và bảo toàn dữ liệu

- [ ] P2.1 Chọn storage sau khảo sát; định nghĩa version/migration và encryption boundary.
- [ ] P2.2 Tạo model lưu được nhiều conversation/message/attachment refs theo thiết kế được duyệt.
- [ ] P2.3 Migration transcript cũ idempotent, read-back check và recovery.
- [ ] P2.4 New chat tạo mới, mở lại chat cũ, active conversation đồng bộ giữa app/overlay.
- [ ] P2.5 Pagination, trạng thái partial và transaction ở điểm commit; không ghi disk mỗi token.
- [ ] P2.6 Kiểm tra process death, store lỗi và nâng/hạ version theo chiến lược rollback.

**Đầu ra:** chat cũ không mất khi tạo chat mới hoặc restart; chưa cần mọi tính năng search/branch nâng cao.

**Gate:** không mất/nhân đôi dữ liệu trong toàn bộ fixture migration; có recovery đã thực hành trên bản sao.

### 13.5 Giai đoạn 3 — Trí nhớ dùng được mỗi ngày

- [ ] P3.1 Nối facts/preferences/project/episode hiện có vào context chung.
- [ ] P3.2 Làm summary có watermark, scope và invalidation; không block gửi tin để luôn đợi summary.
- [ ] P3.3 Thêm lệnh explicit remember/correct/forget có kết quả thật.
- [ ] P3.4 Làm UI xem/sửa/quên; phân biệt cache local, pending, synced và lỗi tải một phần.
- [ ] P3.5 Local memory cho standalone với authority/scope đã chốt; chưa sync writes nếu chưa có conflict semantics.
- [ ] P3.6 Kiểm tra memory không lẫn giữa chat/private mode/account/provider.
- [ ] P3.7 Chạy bài nối lại dự án hôm sau, mâu thuẫn fact và quên; đánh giá nhớ sai riêng với quên mất.

**Đầu ra:** nhớ những thông tin đã chọn, nối việc cũ, sửa/quên đáng tin; không chỉ mở rộng số message gần.

**Gate:** explicit correction/deletion pass hoàn toàn trong fixture; recall đạt ngưỡng đã chốt ở mục 14.

### 13.6 Giai đoạn 4 — Chat phản hồi rõ và dừng đúng

- [ ] P4.1 Thêm mốc đo latency và trạng thái UI gắn với event thật.
- [ ] P4.2 Cải thiện chunk batching, auto-scroll và giữ focus/draft.
- [ ] P4.3 Cancellation đi hết client/transport/Web turn/TTS; terminal dedup.
- [ ] P4.4 Xử lý partial, malformed stream, lỗi sau chữ đầu và timeout theo giai đoạn.
- [ ] P4.5 Retry/fallback theo semantics, giữ provenance provider và capabilities.
- [ ] P4.6 Đo trước/sau trên cùng bộ câu hỏi và cùng context budget; giữ chất lượng trả lời.

**Đầu ra:** anh luôn biết request đang ở đâu, dừng nhanh và không mất nội dung khi lỗi.

**Gate:** không có late content sau cancel theo ngưỡng; không hoàn tất giả khi stream bị cắt; không regression chất lượng để đổi lấy latency.

### 13.7 Giai đoạn 5 — Voice tự nhiên

- [ ] P5.1 Nối voice/text vào cùng conversation và persona.
- [ ] P5.2 Partial STT, final dedup, endpointing và xử lý sửa câu nhận sai.
- [ ] P5.3 Segmenter tiếng Việt cho TTS; bounded queue, prefetch và stable-text policy.
- [ ] P5.4 Barge-in/cancel đồng bộ âm thanh và generation; fallback chạm để nói khi AEC không đủ.
- [ ] P5.5 Giọng/tốc độ nhất quán; text thành công độc lập với TTS thất bại.
- [ ] P5.6 Xử lý audio focus/Bluetooth/permissions/lifecycle; không mic hoặc queue mồ côi.
- [ ] P5.7 Đo trên máy thật; cân nhắc alias “Yuna ơi” sau số đo wake.

**Đầu ra:** voice call và hands-free có vòng lượt ổn định, ngắt lời được ở điều kiện đã xác nhận.

**Gate:** không có self-trigger từ giọng Yuna/consent preview trong fixture; audio route và stop sau end call đúng.

### 13.8 Giai đoạn 6 — Ảnh một lượt chạy xuyên suốt

- [ ] P6.1 Attachment entity/file lifecycle và migration compatibility với history store.
- [ ] P6.2 Preview/crop/orientation/limits; ảnh-only và giữ draft khi đổi mode.
- [ ] P6.3 Nối ảnh đúng adapter/model; xác minh payload/request thật ở từng mode hỗ trợ.
- [ ] P6.4 Ẩn/vô hiệu khả năng không hỗ trợ với giải thích và giữ dữ liệu để anh chọn đường khác.
- [ ] P6.5 Hỏi tiếp ảnh cũ, retry, restart và cleanup theo retention.
- [ ] P6.6 Chạy tập lỗi phần mềm/chữ Việt/vị trí nút/ảnh mờ và đánh giá hallucination.

**Đầu ra:** một ảnh được gửi, hiểu, lưu và hỏi tiếp đúng; chưa mở rộng nhiều ảnh trước khi pass.

**Gate:** không có tình huống UI báo gửi ảnh nhưng provider chỉ nhận text; không lẫn ảnh giữa chat.

### 13.9 Giai đoạn 7 — Các việc thường dùng có kết quả thật

- [ ] P7.1 Chọn task cụ thể đã có executor/capability, đối chiếu standard/automation.
- [ ] P7.2 Intent/action proposal có schema, resolve dữ kiện thiếu và preview chuẩn hóa.
- [ ] P7.3 Nối vào runtime/policy/consent/postcondition hiện có; không tạo bypass theo mode.
- [ ] P7.4 Card tác vụ có tiến độ thực, kết quả, cancel và unknown result.
- [ ] P7.5 Mở app và nhắc nhở trước; lịch sau; tác vụ đa bước mở theo whitelist đã test.
- [ ] P7.6 Kiểm tra side effect sau timeout/restart/retry, lịch qua nửa đêm và quyền bị thu hồi.

**Đầu ra:** ít tác vụ nhưng có thể giao và tin vào trạng thái kết quả.

**Gate:** không replay mutating action ngoài ý muốn; không false success; cancel/deny không thực thi.

### 13.10 Giai đoạn 8 — Hoàn thiện lịch sử và phong cách

- [ ] P8.1 List/search/pin/archive/title và jump-to-message.
- [ ] P8.2 Edit/branch/regenerate với invalidation của summary/memory/provider binding.
- [ ] P8.3 Preferences UI và persona parity behavior trên năm mode theo capability.
- [ ] P8.4 Data sync mở rộng theo authority đã duyệt; kiểm tra conflict/delete/offline.
- [ ] P8.5 Pagination và UX trên chat dài, font lớn, light/dark và overlay.

**Đầu ra:** lịch sử dùng được lâu dài, không cần nhớ tên provider để giữ cách trò chuyện mình thích.

**Gate:** tìm/mở/sửa/xóa đúng, dữ liệu không sống lại sau sync, phong cách không làm sai nội dung.

### 13.11 Giai đoạn 9 — Nghiệm thu tích hợp và phát hành theo phần

- [ ] P9.1 Chạy test tự động theo subsystem và luồng tích hợp.
- [ ] P9.2 Chạy kịch bản thật trên emulator và OPPO đại diện; ghi điều kiện/mode/revision.
- [ ] P9.3 Chạy cold/warm, offline/reconnect và cuộc gọi kéo dài với checkpoint tài nguyên.
- [ ] P9.4 Kiểm tra upgrade từ dữ liệu cũ, rollback flags và bản sao dữ liệu migrate.
- [ ] P9.5 So sánh baseline trước/sau, ghi trade-off và giới hạn từng mode.
- [ ] P9.6 Cập nhật tài liệu sử dụng, capability matrix và persistent state; chỉ tuyên bố những gì đã đo/kiểm chứng.

### 13.12 Cách chia lát phát hành

| Lát | Giá trị giao cho anh | Phụ thuộc bắt buộc |
| --- | --- | --- |
| R1 | Chat mới không mất lịch sử, giữ cách xưng hô khi đổi mode | P0–P2 và persona tối thiểu |
| R2 | Nhớ/sửa/quên và nối việc cũ | R1 + P3 |
| R3 | Stream rõ trạng thái, dừng đúng, nói theo câu | P4–P5; memory/context đã nối |
| R4 | Ảnh có preview, gửi thật, hỏi tiếp | R1 + P6 |
| R5 | Một nhóm tác vụ điện thoại có kiểm chứng | P7 và capability/policy đúng |
| R6 | Search/edit/branch, sync hoàn thiện và persona polish | P8 + tích hợp các lát trước |

Mỗi lát cần qua gate riêng trước khi bật mặc định. Không đợi hoàn thiện toàn bộ bảy nhóm mới giao một cải thiện dùng được.

### 13.13 Ước lượng tương đối

| Cụm | Độ lớn sơ bộ | Điểm khiến ước lượng có thể đổi |
| --- | --- | --- |
| Baseline/capability/context contracts | Vừa | Khác biệt adapter và schema hiện hữu |
| Multi-conversation storage/migration | Lớn | Encryption, search, compatibility, dữ liệu thật |
| Memory/summary/correction/forget | Lớn | Authority, invalidation và chất lượng retrieval |
| Streaming UI/cancellation | Vừa–lớn | Web DOM mutation, singletons và partial semantics |
| Voice theo câu/barge-in | Lớn | STT/AEC/Bluetooth và lifecycle trên máy thật |
| Một ảnh trên mode đã hỗ trợ | Vừa | Adapter/model compatibility và file lifecycle |
| Web image support mới | Chưa chốt | Khả năng upload thật và độ ổn định từng Web provider |
| Agent mở rộng mode | Lớn | Structured proposal, runtime, permissions, verification |
| Search/edit/branch/persona polish | Vừa–lớn | Phụ thuộc schema/summary/history migration |

Không chuyển các mức này thành lịch ngày chắc chắn trước giai đoạn 0. Sau baseline, ước lượng lại từng lát nhỏ và ghi giả định, nguồn lực cùng rủi ro. Tác vụ lập kế hoạch hiện tại không tự tạo lịch triển khai.

## 14. Kiểm thử và đo trải nghiệm

### 14.1 Ba lớp bằng chứng

1. **Unit/contract:** state machine, context budget, migration, summary validity, parser, permissions và DTO tương thích.
2. **Integration có kiểm soát:** MockWebServer/fake provider, SQLite tạm, sync harness, audio fixture và fault injection; không dùng production database.
3. **Trải nghiệm thật:** emulator + thiết bị thật, provider thật khi có cấu hình/được phép, đánh giá nội dung và âm thanh bằng người thật.

Unit test pass không chứng minh giọng tự nhiên hoặc Web upload chạy thật. Video/screenshot đẹp cũng không thay được evidence request, persistence hoặc action verification.

### 14.2 Bộ tình huống chức năng

| ID | Tình huống | Kết quả bắt buộc |
| --- | --- | --- |
| M01 | Nói một preference, restart, hỏi lại | Preference đúng và còn hiệu lực |
| M02 | Đổi provider trong chat | Giữ preference/summary được phép; thông báo giới hạn khi có |
| M03 | Hai dự án đều đang active | Hỏi lại đúng điểm mơ hồ, không bịa chọn |
| M04 | “Giả sử anh thích màu xanh” | Không lưu thành sở thích thật |
| M05 | Sửa một fact đã nhớ | Bản mới có nguồn; bản cũ không thắng lại qua cache |
| M06 | Quên fact rồi sync một thiết bị offline | Fact không sống lại |
| M07 | Chat riêng tư | Không trích vào long-term memory theo lựa chọn |
| M08 | Memory backend/cache lỗi | Chat vẫn chạy với trạng thái rõ, không ghi rỗng |
| M09 | Chat dài vượt budget | Summary còn đúng mốc, dữ kiện quan trọng không mất âm thầm |
| M10 | Edit message nguồn của summary | Nhánh mới không dùng summary sai nguồn |
| R01 | Cold start và warm turn | Đo riêng; UI không treo trong lúc chuẩn bị |
| R02 | Mất mạng trước chữ đầu | Giữ tin/draft/ảnh, retry rõ ràng |
| R03 | Ngắt stream sau vài chunk | Partial được giữ, không báo completed |
| R04 | Cancel rồi gửi câu mới ngay | Lượt cũ không xuất hiện text/audio mới |
| R05 | Duplicate chunk/terminal | Không text trùng hoặc complete hai lần |
| R06 | Web provider sửa text đã xuất | Hiển thị đúng, không append lặp hoặc đọc lại cả đoạn |
| R07 | Fallback giữa hai mode | Không mất attachment/memory scope, không ghép kết quả mù |
| V01 | Dừng ngắn giữa câu tiếng Việt | Không cắt thành hai hành động sai |
| V02 | Tên riêng + tiếng Anh | Đạt rubric nhận dạng, dễ sửa khi sai |
| V03 | Ngắt lời khi TTS đang chạy | Playback cũ dừng, ý mới được nhận một lần |
| V04 | Tiếng Yuna và preview consent qua loa | Không tạo câu lệnh/xác nhận của người dùng |
| V05 | Bluetooth ngắt, audio focus bị giành | Tạm dừng/đổi route theo chính sách, không phát bất ngờ |
| V06 | End call, app background, thu hồi mic | Không mic/queue/listener còn sống ngoài ý muốn |
| V07 | TTS lỗi sau khi có câu trả lời | Text vẫn đúng; voice failure rõ và không nhân đôi history |
| I01 | Một ảnh lỗi và câu hỏi | Payload thực có đúng ảnh; đáp án dựa trên nội dung thấy được |
| I02 | Ảnh-only | Đường vision chạy thật, không chỉ prompt text |
| I03 | Crop/rotation | Model nhận đúng vùng và chiều ảnh đã chọn |
| I04 | Mode không hỗ trợ ảnh | Chặn trước gửi, giữ draft và ảnh |
| I05 | Ảnh lớn/hỏng, upload gián đoạn | Không crash/OOM, không mất dữ liệu hợp lệ |
| I06 | Hỏi tiếp ảnh sau restart | Dùng đúng attachment còn giữ hoặc báo đã thiếu |
| A01 | Mở app có tên trùng | Resolve/hỏi lại, không mở nhầm rồi báo xong |
| A02 | Nhắc “9h sáng mai” lúc gần nửa đêm | Thời điểm/múi giờ đúng, bản nháp dễ kiểm tra |
| A03 | Từ chối/sửa xác nhận | Không chạy bản bị từ chối hoặc approval cũ |
| A04 | Timeout sau side effect | Unknown hoặc verified đúng; không thực hiện lại tự động |
| A05 | Cancel/restart giữa task | Phục hồi trạng thái đúng, không tự duyệt |
| A06 | Standard thiếu Accessibility | Vẫn dùng intent/API được hỗ trợ hoặc hướng dẫn, không hứa khả năng automation |
| H01 | New chat/restart | Chat cũ mở lại được và mapping không lẫn |
| H02 | Search có dấu/không dấu | Khớp theo spec, nhảy đúng message |
| H03 | Kill giữa migration | Không mất dữ liệu, không import trùng |
| H04 | Edit/regenerate sau một task đã chạy | Không replay side effect; branch context đúng |
| H05 | Overlay và app cùng mở | Cùng active conversation, không ghi đè nhau |
| H06 | Xóa chat/ảnh/memory khác phạm vi | Chỉ xóa đúng phần đã chọn; index/cache được cập nhật |
| P01 | Đổi mode + restart | Cùng pronouns/detail/tone theo preference |
| P02 | Yêu cầu “giải thích kỹ” trong mặc định ngắn | Ưu tiên yêu cầu hiện tại đúng scope |
| P03 | Quote/code có đại từ khác | Không sửa hỏng trích dẫn hoặc code |
| P04 | Không biết/ảnh mờ/task fail | Tự nhiên nhưng nói thật về hạn chế và kết quả |

Các ID trên là kế hoạch cho test cases, chưa phải tên hàm test hiện có. Mỗi requirement F1–F7 phải truy vết được tới ít nhất một test và một kiểm tra trải nghiệm phù hợp.

### 14.2.1 Truy vết yêu cầu sang nghiệm thu

| Yêu cầu | Case tối thiểu liên quan | Kiểm tra trải nghiệm bổ sung |
| --- | --- | --- |
| F1-01 | M01, M03, M09 | Nối lại một việc sau một ngày và sau restart |
| F1-02 | M02, P01 | Đổi mode khi hội thoại đang dài |
| F1-03 | M05, M06 | Xem/sửa/quên ngay từ UI và từ lời nhắn |
| F1-04 | M04, P04 | Câu giả định, trích dẫn và câu model tự nói |
| F1-05 | M03 | Hỏi lại ngắn gọn khi có hai dự án phù hợp |
| F1-06 | M07 | Phân biệt lưu history với lưu memory |
| F1-07 | M08, M02 | Màn hình memory có pending/offline/lỗi tải một phần |
| F2-01 | R01, R02 | Gửi trên máy thật với bàn phím đang mở |
| F2-02 | R01, A02 | Trạng thái chờ phản hồi khác trạng thái task |
| F2-03 | R05, R06 | Stream trong chat dài khi anh đang cuộn lên |
| F2-04 | R04, V03, V06 | Nút dừng ở app và overlay |
| F2-05 | R03, H01 | Mở lại partial sau process death |
| F2-06 | R07, I04 | Đổi tuyến có ảnh và memory đang dùng |
| F3-01 | V01, V02 | Partial transcript thay đổi nhưng chỉ có một final |
| F3-02 | V02 | Chấm nhận từ và ý định tách biệt |
| F3-03 | V01 | Khoảng dừng ngắn/dài và nút gửi thủ công |
| F3-04 | V03, V04 | Loa ngoài/AEC và fallback tap-stop |
| F3-05 | V07, R06 | Giọng/tốc độ giữ nhất quán khi TTS lỗi |
| F3-06 | V05, V06 | Bluetooth, audio focus, quyền mic, background |
| F3-07 | M02, H05, P01 | Chuyển text → gọi → text trong cùng chat |
| F4-01 | I01, I02 | Chọn/chụp ảnh, preview trước gửi |
| F4-02 | I03, I05 | Crop, xoay, hủy và retry giữ file |
| F4-03 | I04, R07 | Mode switch không bỏ ảnh âm thầm |
| F4-04 | I01, P04 | Ảnh mờ/không đủ dữ kiện phải hỏi lại |
| F4-05 | I06, M09 | Hỏi tiếp có budget và chọn đúng ảnh |
| F4-06 | I06, H06 | Restart và attachment bị xóa/missing |
| F5-01 | I01, A01 | “Hướng dẫn anh” khác “làm giúp anh” |
| F5-02 | A01, A02, H05 | Card task gắn đúng chat trên app/overlay |
| F5-03 | A03 | Preview khớp arguments có hiệu lực |
| F5-04 | A04, A05 | Hủy trước/sau một bước có side effect |
| F5-05 | A01, A04 | Thành công phải có evidence, unknown phải nói đúng |
| F5-06 | A06, R07 | Capability theo mode và flavor |
| F5-07 | A06 | Đường thủ công khi thiếu quyền và không có server |
| F6-01 | H01, H03 | Chat mới và khôi phục dữ liệu legacy |
| F6-02 | H01, H02 | Title, pin, archive và danh sách dài |
| F6-03 | H02 | Tiếng Việt, jump-to-message và pagination |
| F6-04 | H04, M10 | Edit không dùng summary tương lai của nhánh cũ |
| F6-05 | H04, R02 | Phân biệt retry lỗi và regenerate kết quả đã có |
| F6-06 | H05, R04 | Hai bề mặt không đổi session ngoài ý muốn |
| F6-07 | H03, R03 | Process death không giữ spinner vô hạn |
| F7-01 | P01, M02 | Đổi provider/tài khoản/restart với preferences |
| F7-02 | P02 | Ba mức chi tiết và override riêng chat |
| F7-03 | P02, P04 | Tone thoải mái không làm sai dữ kiện |
| F7-04 | M05, P01 | Đổi xưng hô/emoji bằng câu nói trực tiếp |
| F7-05 | P02, P03 | Coding, câu hỏi thường và tác vụ có cấu trúc |
| F7-06 | M04, P04, A04 | Không bịa memory, khả năng hoặc kết quả |

### 14.3 Bộ đánh giá nội dung đề xuất

- **Memory:** tối thiểu 60 tình huống tổng hợp: 15 explicit recall, 10 nối dự án, 10 correction/conflict, 10 forget/scope, 10 distractor/giả định và 5 budget/long-chat. Tách tập chỉnh ngưỡng với tập đánh giá cuối.
- **Persona:** tối thiểu 40 prompt tiếng Việt trên các mode có thể chạy, có yêu cầu xưng hô, độ dài, không biết, task fail, quote/code và đổi mode.
- **Voice:** tối thiểu 60 câu/ngữ đoạn do người tham gia đồng ý cung cấp hoặc fixture được phép, có tên riêng, số/giờ, câu pha ngôn ngữ, im lặng và ngắt lời; tách nội dung hiệu chỉnh endpointing khỏi nội dung nghiệm thu.
- **Vision:** tối thiểu 30 ảnh tổng hợp/được phép: lỗi UI, chữ Việt, vị trí nút, crop, ảnh mờ và negative cases. Không đánh giá chỉ bằng câu “model có trả lời”.
- **Tasks:** ít nhất 10 tình huống mỗi loại tác vụ bật mặc định, gồm thành công, thiếu dữ kiện, thiếu quyền, từ chối, cancel và unknown result.
- Mỗi item ghi input, setup, expected behavior, tiêu chí sai nghiêm trọng và evidence; không dùng answer text cứng cho câu văn mở.

### 14.4 Chỉ số và mục tiêu ban đầu

| Chỉ số | Cách đo | Mục tiêu thử nghiệm đề xuất |
| --- | --- | --- |
| Phản hồi UI sau gửi | Tap → bubble/state, monotonic clock | p95 ≤ 150 ms trên thiết bị đại diện, tách I/O nền |
| Chữ đầu | Request accepted → nội dung đầu, cold/warm riêng | Không regression warm p95 quá 10%; hướng tới cải thiện ≥ 20% nếu baseline cho thấy bottleneck app |
| Dừng text | Tap stop → callback/UI ngừng nhận nội dung lượt cũ | p95 ≤ 300 ms ở phần app kiểm soát |
| Âm thanh đầu | Câu đầu ổn định → playback bắt đầu | Hướng tới warm p95 ≤ 1,5 giây với tuyến TTS hỗ trợ; báo riêng từng tuyến |
| Ngắt lời | Speech onset được phát hiện → playback cũ dừng | p95 ≤ 600 ms trong điều kiện AEC đã xác nhận; điều kiện khác có tap-stop |
| Explicit memory recall | Trả đúng fact còn hiệu lực trên tập đánh giá | ≥ 95% ở bộ thử đã chốt |
| Correction/forget/scope | Case cập nhật/xóa/cách ly đúng | 100% fixture bắt buộc, không hồi sinh dữ liệu |
| Memory precision | Facts được dùng có nguồn đúng | ≥ 95%; bịa một fact quan trọng là lỗi chặn phát hành |
| Ảnh được gửi thật | Provider request/payload tương ứng attachment | 100% case trên mode được công bố hỗ trợ |
| Task success | Hoàn thành có verification / tác vụ hợp lệ trong môi trường hỗ trợ | Mục tiêu ≥ 95%; false success và duplicate side effect = 0 trong bộ thử |
| History migration | Bản ghi cũ được bảo toàn đúng mapping | 100% fixtures; không mất dữ liệu |
| Search | Từ khóa → kết quả hiển thị | p95 ≤ 500 ms với tập 10.000 text messages trên máy đại diện |
| Persona | Rubric người đánh giá 1–5 | Trung bình ≥ 4/5; không vi phạm preference rõ ràng ở fixture bắt buộc |

Các số là mục tiêu để hiệu chỉnh sau baseline, không phải cam kết provider bên ngoài. Báo cỡ mẫu, thiết bị, mạng, context size, mode, build và phân phối latency; không chỉ báo trung bình. Nếu số đo chưa đủ đại diện thì giữ trạng thái thử nghiệm.

### 14.5 Ma trận môi trường

- **Thiết bị:** emulator API hiện có và OPPO CPH2251 Android 13 khi kết nối; thêm một máy RAM thấp hơn nếu thực sự nằm trong nhóm hỗ trợ.
- **Flavor:** standard và automation; test merged capability/permission đúng khác biệt.
- **Mode:** năm mode; đánh dấu skipped có lý do khi thiếu model/key/session hoặc capability, không tính skipped là pass.
- **Mạng:** Wi-Fi ổn định, mạng chậm có jitter, offline, mất mạng giữa request, reconnect.
- **Âm thanh:** loa ngoài ở phòng yên, tiếng nền có kiểm soát, tai nghe và Bluetooth nếu được hỗ trợ.
- **Lifecycle:** cold start, warm app, screen rotation, background/foreground, process death, permission revocation.
- **Dữ liệu:** legacy transcript, rỗng, 1.000/10.000 messages, nhiều attachments, migration bị ngắt, pending sync/conflicts.
- **Hiển thị:** light/dark, font tăng, bàn phím mở, overlay và màn hình nhỏ; nút dừng/xác nhận không bị che.

### 14.6 Kiểm tra tài nguyên

- Đo memory peak khi mở ảnh và lịch sử dài; không decode ảnh toàn kích thước chỉ để render thumbnail.
- Đo CPU, pin/nhiệt và audio glitches trong cuộc gọi 15–30 phút theo giai đoạn; ghi điều kiện thay vì suy diễn từ emulator.
- Không giữ WebView, mic, socket hoặc queue nóng ngoài thời gian cần thiết chỉ để tối ưu cold latency.
- Đo kích thước local DB/cache và retention; phát hiện attachment orphan hoặc index không dọn.
- Không đặt ngưỡng pin tuyệt đối trước baseline; yêu cầu không regression đáng kể ngoài trade-off đã được chấp nhận.

### 14.7 Các test hiện có cần mở rộng

| Nhóm | Nơi có thể bắt đầu |
| --- | --- |
| Memory | `tests/test_memory_integration.py`, `test_memory_api.py`, `test_memory_v2.py`, `test_native_hybrid_memory.py` |
| Persona | `tests/test_persona.py`, `test_persona_validator.py`, `test_personality_style.py` và native persona verification hiện có |
| Sync | `tests/test_p4_distributed_sync.py`, `test_p4_sync_routes.py`, `test_phase2_android_sync.py`, `test_p5_real_runtime_sync.py` |
| Chat/history Android | `ChatViewModelTest.kt`, `ChatPersistenceTest.kt`, `TranscriptCodecTest.kt` |
| Adapter/stream Android | `DirectWebModeTest.kt`, `AuraStreamClientTest.kt`, `ChatGPTWebClientTest.kt` |
| Voice Android | `AuraVoiceManagerTest.kt`, `VoiceNativeBridgeTest.kt`, `ConsentWordsTest.kt` |
| Agent Android | `AgentToolProtocolTest.kt`, `AgentLifecycleTest.kt`, `AccessibilityAgentTest.kt` |
| API/vision/voice | `tests/test_cloud_failover.py`, `test_server_voice_route.py`, `test_live_voice_bridge.py`, agent/security tests liên quan |

Tên file là điểm khảo sát đã thấy trong repo, không bảo đảm mọi case mới đặt được nguyên vẹn trong đó. Chỉ thêm test file khi không có nhóm phù hợp; không tạo suite trùng logic.

### 14.8 Lệnh kiểm tra dự kiến khi triển khai

Các lệnh dưới đây là **hướng dẫn tương lai**, chưa chạy trong tác vụ tạo plan. Sau mỗi milestone chọn đúng subset trước; full suite chạy tại gate tích hợp.

```powershell
# Python theo quy định repo; có thể thêm đường dẫn test liên quan khi phát triển.
.venv\Scripts\python.exe -m pytest -q

# Android, chạy từ thư mục android với checkout/build được cô lập phù hợp.
.\gradlew.bat :app:testStandardDebugUnitTest :app:testAutomationDebugUnitTest

# Rust, chỉ cần khi thay module native/contract liên quan.
cargo test --locked --workspace
cargo fmt --all -- --check

# Kiểm tra phạm vi và lỗi định dạng trước bàn giao.
git diff --check
git diff --stat
```

Feature-specific Rust tests/parity/Clippy theo workflow đã có; không coi workspace mặc định là mọi feature. Nếu có fixture generation/recording, review diff trước khi chấp nhận để tránh che regression.

## 15. Phát hành và quay lại bản cũ

### 15.1 Flags và rollout

- Trước khi thêm flags, tìm hệ thống cấu hình đang có; tên flag cuối cùng chưa chốt trong plan này.
- Các phần cần bật/tắt độc lập: memory context mới, summary, history store mới, incremental speech, image adapters và task proposal theo mode.
- Mỗi flag có default, phạm vi, người sở hữu và điều kiện gỡ bỏ; không giữ hai implementation vô hạn.
- Bật theo từng lát trên môi trường kiểm thử rồi thiết bị chính khi đã có kết quả; không tự đẩy lên store/điện thoại trong lúc phát triển.
- Capability UI phải theo flag thực, tránh mở nút ảnh/tool khi backend chưa bật tương ứng.
- Đã tạo dữ liệu theo schema mới thì rollback code phải biết đọc/giữ dữ liệu đó; tắt flag không tự biến migration thành đảo ngược được.

### 15.2 Trình tự rollout cho từng lát

1. Chốt spec/fixtures của lát và snapshot dữ liệu kiểm thử.
2. Implement nhỏ, unit/contract pass, review diff.
3. Integration fault tests và dữ liệu migration trên bản sao.
4. Thiết bị thật, cả happy path và lỗi quan trọng.
5. So sánh baseline, ghi giới hạn capabilities.
6. Bật thử có đường tắt; giữ recovery dữ liệu.
7. Chỉ bật mặc định khi gate pass; theo dõi lỗi trong khoảng thử nghiệm đã chốt.

### 15.3 Khi nào phải dừng rollout

- Mất hoặc nhân đôi history/memory; dữ liệu đã quên xuất hiện lại.
- Gửi nhầm ảnh, lẫn tài khoản/provider thread hoặc lẫn conversation.
- Hành động bị chạy hai lần, bỏ qua xác nhận hoặc báo xong khi chưa kiểm chứng.
- Playback/mic không dừng khi người dùng kết thúc/cancel.
- Crash/OOM tăng khi gửi ảnh hoặc mở lịch sử.
- Latency/voice quality giảm vượt trade-off đã duyệt; lỗi bị che dưới thông báo thành công.

### 15.4 Kế hoạch rollback

| Thay đổi | Cách giảm rủi ro quay lại | Điều không được làm |
| --- | --- | --- |
| Context/memory selection | Tắt selector mới; giữ facts/source/revision, dùng renderer tương thích | Xóa memory để làm app cũ chạy |
| Incremental TTS | Quay về đọc sau complete; dọn queue theo turn | Tiếp tục phát queue cũ sau khi tắt |
| Image adapter | Tắt capability của adapter, giữ attachment local và draft | Âm thầm gửi lại chỉ text |
| Agent theo mode | Tắt proposal mới; runtime vẫn nhận/xử lý kết quả task đang có theo contract | Bỏ tracking task có thể đã tạo side effect |
| History store/schema | Compatibility reader hoặc bản code còn đọc schema mới; recovery từ snapshot kiểm chứng | Ghi dữ liệu cũ đè lên DB mới hoặc downgrade schema phá hủy |
| Persona | Đổi spec version/renderer; giữ preferences của anh | Reset tùy chọn chỉ vì đổi model |

## 16. Rủi ro và quyết định cần chốt

### 16.1 Những quyết định chưa được chốt bằng việc tạo file

| Quyết định | Mặc định đề xuất | Lý do và điều cần xác minh |
| --- | --- | --- |
| Storage Android cho nhiều chat | Tận dụng storage có transaction/search; chọn SQLite/Room sau khảo sát | Không thêm dependency trước khi biết repo đã có gì; encryption phải được giải quyết |
| Authority memory standalone/server | Local namespace cho standalone; backend authority hiện hữu giữ nguyên cho server-managed data | Cần mapping và conflict policy trước sync writes |
| Auto-memory | Explicit remember trước; tự lưu preference ít rủi ro chỉ khi bật | Giảm nhớ sai và làm scope dễ hiểu |
| Đổi chat khi đang stream | Bản đầu dừng có giữ partial rồi chuyển | Tránh nhiều Web turns tranh singleton; cần UI rõ |
| Fallback đổi mode | Giữ lựa chọn của anh, có opt-in khi đổi đường xử lý | Không làm mất ảnh/context hoặc đổi tài khoản khó hiểu |
| Voice không có AEC | Push-to-talk/tap-stop đáng tin | Không hứa full-duplex trên phần cứng chưa hỗ trợ |
| Tên wake | Thử “Yuna ơi” và giữ legacy trong thời gian chuyển | Chỉ bật mặc định sau số đo false wake/false reject |
| Tác vụ trên Web mode | Chỉ mở khi proposal có schema + runtime/policy + verification đạt gate | Text trả lời tự do chưa đủ để thực thi |
| Giữ ảnh và audio | Ảnh theo retention anh chọn; audio tạm và dọn sau sử dụng trừ khi chọn giữ | Không tăng dung lượng/dữ liệu lưu ngầm |
| Branch UI | Bản đầu giữ revision/nhánh active đơn giản | Đủ để edit/regenerate đúng mà chưa cần cây UI phức tạp |

Các mặc định này phục vụ review kế hoạch. Khi bắt đầu triển khai, quyết định ảnh hưởng kiến trúc, dữ liệu cũ hoặc quyền thực thi cần được chốt theo bằng chứng và phạm vi anh cho phép; không tự coi đây là quyết định đã áp dụng.

### 16.2 Rủi ro kỹ thuật và giảm thiểu

| Rủi ro | Ảnh hưởng trải nghiệm | Giảm thiểu |
| --- | --- | --- |
| Web DOM thay đổi | Gửi/đọc/ảnh bất ổn | Adapter capability kiểm chứng, diagnostic nhẹ, fail rõ, không hứa parity tuyệt đối |
| Memory summary sai hoặc lỗi thời | Nhớ nhầm, câu trả lời lệch | Provenance, watermark, invalidation, explicit correction, held-out eval |
| Context quá dài | Chậm, tốn quota, model lẫn ý | Budget theo model, retrieval theo liên quan, đo chất lượng lẫn TTFT |
| Speech phát text chưa ổn định | Đọc lặp hoặc đọc sai ý | Stable segmentation, revision semantics, bounded queue, cancel theo turn |
| Thiết bị thiếu AEC/STT | Không ngắt lời được, false command | Device capability, fallback chạm, đo audio route thật |
| Schema migration lỗi | Mất history và niềm tin | Copy/test transaction, idempotency, recovery và compatibility reader |
| Đồng bộ hai nơi không có authority | Fact cũ thắng hoặc hồi sinh dữ liệu đã xóa | Revision/tombstone/conflict policy, không bật dual-write sớm |
| Nhiều task khi retry | Side effect lặp | Giữ task/runtime IDs, idempotency, unknown state và postcondition |
| Ảnh lớn/cache tăng | Chậm/OOM/đầy máy | Decode bounded, thumbnails, quotas/retention và orphan cleanup |
| Persona can thiệp factual/tool output | Nói dễ nghe nhưng sai | Structured rendering, code/quote protection và rubric truthfulness |
| Build/test bị phiên khác đụng | Kết quả không tái lập | Checkout/build cô lập, ghi revision, không xóa/kill công việc khác |

### 16.3 Những giới hạn phải nói đúng

- Trí nhớ là dữ liệu có nguồn và cơ chế tìm lại; không hứa nhớ hoàn hảo mọi thứ từng nói.
- Nhãn context window lớn của provider không đồng nghĩa app đã gửi đủ từng ấy dữ liệu hoặc có trí nhớ lâu dài.
- Barge-in tốt trên một máy không chứng minh tốt trên mọi thiết bị/tai nghe.
- Intent mở bản nháp không đồng nghĩa hành động gửi đã hoàn tất.
- Tắt chức năng mới không đảm bảo bản app cũ hiểu schema mới; rollback dữ liệu là thiết kế riêng.
- Tạo kế hoạch không phải xác nhận các tính năng trên đã tồn tại hoặc đã được sửa.

## 17. Điều kiện hoàn thành và bàn giao

### 17.1 Definition of Ready cho mỗi lát

- [ ] Phạm vi và yêu cầu F1–F7 liên quan được chỉ ra rõ.
- [ ] Đã khảo sát thành phần cũ, không tạo hệ thống trùng.
- [ ] Data owner, schema version, lifecycle và compatibility được chốt.
- [ ] Capability/mode/flavor nào được hỗ trợ đã nêu.
- [ ] Có acceptance cases, baseline và môi trường test.
- [ ] Có đường recovery/rollback phù hợp với thay đổi dữ liệu.
- [ ] Chỉ bắt đầu code khi anh cho phép triển khai phạm vi đó.

### 17.2 Definition of Done cho mỗi lát

- [ ] Happy path và lỗi quan trọng chạy từ đầu đến cuối, có evidence.
- [ ] Tests liên quan pass; test đỏ có trước được ghi tách, không tuyên bố toàn suite xanh khi chưa chạy.
- [ ] Migration/sync/partial/cancel không làm mất dữ liệu hoặc lặp side effect.
- [ ] Trải nghiệm trên thiết bị thật đạt ngưỡng đã chốt; mode không hỗ trợ báo đúng.
- [ ] Có review source diff, không lẫn refactor/thay đổi khác.
- [ ] Có so sánh trước/sau, cỡ mẫu và giới hạn; không dùng screenshot thay mọi bằng chứng.
- [ ] Ghi current task/progress và decisions khi thực sự có quyết định kiến trúc được chấp nhận.
- [ ] Tài liệu sử dụng, capability matrix và rollback notes khớp implementation cuối.

### 17.3 Bằng chứng cần lưu khi triển khai

- Test summary gắn revision, môi trường và mode; đánh dấu rõ skipped/blocked.
- Measurement summary tách app/provider/STT/TTS, cold/warm và p50/p95.
- Migration/recovery report dựa trên dữ liệu thử hoặc bản sao được phép.
- Video/screenshot các luồng UI quan trọng; audio sample chỉ khi được phép lưu.
- Task verification trace có dữ liệu tối thiểu cần thiết, không chứa credential hoặc thông tin không cần cho nghiệm thu.
- Danh sách known limitations và các ô capability chưa đủ bằng chứng.
- Phản hồi của anh về chất lượng nhớ, nói và tính cách; dùng để chỉnh thứ tự lát tiếp theo.

### 17.4 Bản đồ nguồn để tiếp tục công việc

Các đường dẫn dưới đây là điểm bắt đầu nghiên cứu hiện có, không yêu cầu chỉnh tất cả trong một PR:

| Mảng | Source chính |
| --- | --- |
| Chat routing | `android/app/src/main/java/com/aura/companion/data/AuraRepository.kt` |
| Chat UI state | `android/app/src/main/java/com/aura/companion/ui/chat/ChatViewModel.kt` |
| Chat screens | `android/app/src/main/java/com/aura/companion/ui/chat/ChatScreen.kt`, `ChatTranscript.kt`, `ChatComponents.kt` |
| Local history | `android/app/src/main/java/com/aura/companion/data/chat/Transcript.kt`, `TranscriptStore.kt`, `TranscriptCodec.kt` |
| Direct adapters | `android/app/src/main/java/com/aura/companion/data/remote/DirectOpenAiClient.kt`, `DirectWebPromptBuilder.kt`, `ChatGPTWebViewBridge.kt`, `GeminiWebViewBridge.kt` |
| Server stream adapter | `android/app/src/main/java/com/aura/companion/data/remote/AuraStreamClient.kt` |
| Voice | `android/app/src/main/java/com/aura/companion/voice/AuraVoiceManager.kt`, `LiveDuplexCallActivity.kt`, `BackgroundWakeService.kt`, `VoiceNativeBridge.kt` |
| Memory UI | `android/app/src/main/java/com/aura/companion/ui/hub/MemorySection.kt`, `MemoryHubViewModel.kt` |
| Settings | `android/app/src/main/java/com/aura/companion/data/settings/SettingsStore.kt`, `DeviceSettings.kt` |
| Memory/backend | `memory/selection.py`, `pipeline.py`, `retrieval.py`, `companion.py`, `profile.py`, `models.py`, `backup.py` |
| Native memory | `rust/yuna-memory/src/transcript.rs`, `hybrid.rs`, `episodes.rs`, `consolidation.rs` |
| Persona/backend | `brain/prompt_builder.py`, `persona.py`, `personality.py`, `persona_validator.py`, `prompts/`, `rust/yuna-brain/` |
| Agent | `android/app/src/main/java/com/aura/companion/accessibility/AgentRunDriver.kt`, `agent/runtime.py`, `agent/task_runtime.py`, `tools/executor.py`, `rust/yuna-agent/` |
| Server routes | `server/routes/memory.py`, `sync.py`, `screen.py`, `voice.py`, `agent.py`, `device.py`, `ws_chat.py` |
| Hiện trạng/quyết định | `.Codex/project-state.md`, `current-task.md`, `progress.md`, `decisions.md` |

### 17.5 Trạng thái của tác vụ lập kế hoạch

- [x] Đối chiếu nền tảng hiện có và khoảng trống của bảy nhóm.
- [x] Viết yêu cầu trải nghiệm, hướng tận dụng kiến trúc, data/contracts và lỗi cần xử lý.
- [x] Chia roadmap, dependencies, release slices, test matrix, metrics và rollback.
- [x] Phân biệt đề xuất với implementation đã có, mục tiêu với số đo thực tế.
- [x] Có bảng truy vết cho toàn bộ 46 yêu cầu chức năng.
- [x] Bổ sung audit mobile, danh mục 27 ảnh, hướng redesign native và đặc tả các nhóm bề mặt tương tác tại phần 18–25.
- [ ] Anh duyệt/chỉnh phạm vi và các quyết định còn mở.
- [ ] Triển khai code, migration, kiểm thử chức năng và phát hành — **chưa bắt đầu trong tác vụ này**.

## 18. Audit UI/UX mobile và bằng chứng

### 18.1 Phạm vi và phương pháp

- Quan sát bản Yuna đang cài trên giả lập `Yuna_API35`, Android API 35, ảnh 1080 × 2400, ngày 03/12/2026. Đây là kích thước pixel ảnh, không phải kích thước layout dp.
- Đã mở chat, các tab chính, các nhóm trong Trung tâm, hộp chọn chế độ AI, bản nháp báo thức, bản nháp trí nhớ, menu chat, ngăn chức năng và cuộc gọi ở trạng thái sẵn sàng.
- Đã lưu 27 PNG gốc: 26 ảnh bề mặt app và một ảnh bộ chọn file của Android. Không coi 27 ảnh là 27 tính năng đã được kiểm thử đầu cuối.
- Các form nháp được đóng mà không lưu; không gửi tin mới, không tạo báo thức, không đổi chế độ AI hoặc quyền hệ thống, không bắt đầu thu âm trong đợt chụp.
- Đối chiếu source ở các vị trí liên quan. Source hiện có và APK đang cài là hai nguồn bằng chứng riêng; chưa build/cài lại để xác nhận chúng trùng từng thay đổi.
- Chưa chạy đo frame time, pin, RAM, accessibility scanner, bộ detector unslop, bộ tìm kiếm/generator UI UX Pro Max hoặc nghiên cứu người dùng.
- Chưa kiểm chứng trực quan dark mode, chữ lớn nhất, TalkBack, bàn phím mở, màn hình ngang, tablet/foldable, thông báo thực tế, widget, floating chat và báo thức khi khóa màn hình trong đợt này.
- Kết luận về bố cục là đánh giá từ các màn đã quan sát. Các vấn đề chức năng có nguồn code được ghi riêng, không suy ra chỉ từ hình ảnh.

### 18.2 Danh mục ảnh hiện trạng

Các ảnh là **before**, không phải mockup phương án mới. Đường dẫn tương đối để có thể mở từ repo.

| Nhóm | Ảnh | Nội dung có thể đối chiếu |
| --- | --- | --- |
| Chat | [Chat hiện tại](../artifacts/ui-audit-20261203/android-current.png) | Header, telemetry, nội dung hội thoại, composer và điều hướng dưới |
| Chat | [Menu overflow](../artifacts/ui-audit-20261203/android-chat-overflow.png) | Các lệnh hội thoại, provider và điều hướng đang chung menu |
| Chat | [Ngăn chức năng](../artifacts/ui-audit-20261203/android-chat-actions.png) | Thinking Mode, gửi ảnh và lối tắt trùng tab |
| Trung tâm | [Đầu trang](../artifacts/ui-audit-20261203/android-hub-top.png) | Hero và các lối tắt |
| Trung tâm | [Giữa trang](../artifacts/ui-audit-20261203/android-hub-middle.png) | Nhóm cài đặt và độ dài danh sách |
| Trung tâm | [Phần dưới](../artifacts/ui-audit-20261203/android-hub-lower.png) | Các nhóm kỹ thuật |
| Trung tâm | [Cuối trang](../artifacts/ui-audit-20261203/android-hub-bottom.png) | Trạng thái, kết nối và cài đặt chung |
| AI | [Cấu hình AI](../artifacts/ui-audit-20261203/android-models.png) | Các cấu hình nhiều chế độ cùng xuất hiện |
| AI | [Hộp chọn chế độ](../artifacts/ui-audit-20261203/android-mode-select.png) | Năm lựa chọn và lượng mô tả |
| Hệ thống | [Bộ chọn file](../artifacts/ui-audit-20261203/android-system-filepicker.png) | Bề mặt Android chọn file; đã hủy, không nhập model |
| Báo thức | [Danh sách rỗng](../artifacts/ui-audit-20261203/android-alarms.png) | CTA thêm, CTA thử và hướng dẫn |
| Báo thức | [Form báo thức](../artifacts/ui-audit-20261203/android-alarm-editor.png) | Nhập giờ/phút, ngày lặp và nút lưu/hủy |
| Trí nhớ | [Màn trí nhớ](../artifacts/ui-audit-20261203/android-memory.png) | Tab, bộ lọc, tìm kiếm, trạng thái rỗng |
| Trí nhớ | [Form thêm](../artifacts/ui-audit-20261203/android-memory-add.png) | Key/Value/category đang lộ ra người dùng |
| Thị giác | [Cài đặt thị giác](../artifacts/ui-audit-20261203/android-vision.png) | Các điều khiển và mô tả hiện tại |
| Giọng nói | [Cài đặt voice](../artifacts/ui-audit-20261203/android-voice.png) | Copy tiếng Anh và các điều khiển phụ thuộc server |
| Giọng nói | [Cuộc gọi sẵn sàng](../artifacts/ui-audit-20261203/android-call-idle.png) | Màu, trạng thái và thao tác trước khi nghe |
| Ngữ cảnh | [Awareness](../artifacts/ui-audit-20261203/android-awareness.png) | Phân biệt thiết lập app và quyền Android |
| Chủ động | [Proactive](../artifacts/ui-audit-20261203/android-proactive.png) | Tần suất và điều khiển phụ thuộc server |
| Thông báo | [Notifications](../artifacts/ui-audit-20261203/android-notifications.png) | Thiết lập điện thoại và wake word |
| Công cụ | [Agent & Tools](../artifacts/ui-audit-20261203/android-tools.png) | Nhóm quyền thao tác và mô tả |
| Đồng bộ | [Sync](../artifacts/ui-audit-20261203/android-sync.png) | Thuật ngữ Node ID, peer, cursor và trạng thái |
| Riêng tư | [Privacy](../artifacts/ui-audit-20261203/android-privacy.png) | Đích gửi, giao thức và mô tả dữ liệu |
| Chẩn đoán | [Diagnostics](../artifacts/ui-audit-20261203/android-diagnostics.png) | Tình trạng server và đường phục hồi |
| Trạng thái | [Status](../artifacts/ui-audit-20261203/android-status.png) | Unreachable và các giá trị chưa có |
| Kết nối | [Connection](../artifacts/ui-audit-20261203/android-connection.png) | URL, token và tùy chọn kết nối |
| Chung | [General](../artifacts/ui-audit-20261203/android-general.png) | Theme, màu nền, mục nâng cao và reset |

### 18.3 Các phát hiện cần ưu tiên

Mức A: ảnh hưởng hiểu đúng trạng thái, dữ liệu hoặc khả năng thực hiện việc. Mức B: gây chậm, khó tìm, khó đọc hoặc thiếu nhất quán. Mức C: hoàn thiện hình thức sau khi A/B đã được xử lý. Đây là thứ tự sản phẩm, không phải điểm số đo được.

| ID | Mức | Phát hiện | Bằng chứng | Hướng xử lý | Điều kiện nghiệm thu |
| --- | --- | --- | --- | --- | --- |
| UX-01 | A | Chat báo kết nối Gemini nhưng Status báo server Unreachable; hai trạng thái chưa được giải thích theo mode | Ảnh Chat và Status | Tách chế độ đang dùng, phiên provider và server tùy chọn | Đang chat standalone không bị báo toàn app mất kết nối chỉ vì server chưa chạy |
| UX-02 | A | Telemetry hiện `1ms` nhưng source có nhánh gán `pingMs = 1L` | Ảnh Chat; `ChatViewModel.kt`, dòng 382/420/448/476 ở lần đối chiếu | Bỏ số giả định; đo đúng đại lượng hoặc ghi “Sẵn sàng” | Không trình bày giá trị cố định như phép đo latency |
| UX-03 | A | Lỗi tải memory có nhánh bị bỏ qua, dễ trông giống chưa có dữ liệu | Ảnh Memory; `MemoryHubViewModel.refresh()`, dòng 87/93/99/105 | Tách empty, failed, unsupported và cached | Không hiện “Chưa có trí nhớ” khi chưa biết dữ liệu có tải được không |
| UX-04 | A | Trang riêng tư mô tả đích server đã lưu, chưa giải thích đầy đủ mode direct đang dùng | Ảnh Privacy và source `PrivacySection.kt` | Hiển thị luồng dữ liệu theo mode và chức năng đang bật | Không đồng nhất URL server đã lưu với mọi đích nhận dữ liệu |
| UX-05 | A | Voice nói không có phone-side voice, trong khi app có luồng gọi native | Ảnh Voice và Call; `VoiceSection.kt`, dòng 71–73 | Viết lại theo khả năng thực tế của từng đường âm thanh | Người dùng biết mic/loa nào hoạt động trên điện thoại, phần nào cần server |
| UX-06 | B | Header chat và telemetry có nhiều điều khiển/trạng thái cạnh tranh với nội dung | Ảnh Chat và Chat Actions | Một status ngắn, ít thao tác cấp một, chi tiết mở theo nhu cầu | Chat và composer là hai vùng chính; vẫn tìm được chức năng phụ |
| UX-07 | B | Trung tâm có hero, lối tắt trùng tab và danh sách dài | Bốn ảnh Hub | Nhóm theo nhu cầu; giảm điều hướng trùng; kỹ thuật vào nâng cao | Các việc thường dùng không cần đi qua nhiều nhóm không liên quan |
| UX-08 | B | Cấu hình các AI mode cùng hiện, lựa chọn chứa nhiều thuật ngữ | Ảnh Models và Mode Select | Chọn mode trước; chỉ mở cấu hình liên quan | Chuyển mode không khiến người dùng tưởng phải điền mọi loại key/model |
| UX-09 | B | Form thêm trí nhớ yêu cầu tên thuộc tính kỹ thuật | Ảnh Memory Add; `MemorySection.kt`, dòng 960/973 | Ngôn ngữ tự nhiên và phân loại dễ hiểu | Thêm một sở thích mà không phải hiểu Key/Value/category |
| UX-10 | B | Báo thức có CTA thử cạnh CTA thêm; form chưa tối ưu việc chọn giờ | Ảnh Alarms và Alarm Editor | Một CTA chính; picker native và tóm tắt lịch | Trước khi lưu biết chính xác giờ, ngày lặp và lần reo tiếp theo |
| UX-11 | B | Tiếng Anh/Việt lẫn nhau; giá trị dài và trạng thái bị rút gọn | Ảnh General, Awareness, Memory, Models | Bộ từ vựng thống nhất; layout giá trị có thể xuống dòng | Không mất thông tin quyết định vì ellipsis; nút đọc được bằng TalkBack |
| UX-12 | B | Cuộc gọi xanh tím khác nhận diện phần còn lại, orb chiếm nhiều diện tích | Ảnh Call Idle | Dùng cùng token thương hiệu; ưu tiên trạng thái và điều khiển gọi | Màn gọi là một phần của Yuna, hành động chính rõ hơn phần trang trí |
| UX-13 | B | Menu chat trộn cấu hình provider, điều hướng và tác vụ hội thoại; dấu cộng chứa lối tắt trùng tab | Ảnh Chat Overflow/Actions | Phân lại theo mục đích, giữ đường truy cập thay thế dễ tìm | Không bỏ mất chức năng khi tinh giản; “Chat mới” không âm thầm làm mất chat cũ |
| UX-14 | C | Nhiều khung bo góc, icon nền màu và đường viền làm các mục cùng độ nổi bật | Ảnh Hub, General, Chat Actions | Chuẩn hóa độ nổi, giảm card lồng nhau, một màu nhấn chính | Nhìn nhanh phân biệt được nội dung, thao tác chính và thông tin phụ |

Các đường dẫn source tương ứng: [ChatViewModel](../android/app/src/main/java/com/aura/companion/ui/chat/ChatViewModel.kt), [MemoryHubViewModel](../android/app/src/main/java/com/aura/companion/ui/hub/MemoryHubViewModel.kt), [PrivacySection](../android/app/src/main/java/com/aura/companion/ui/hub/PrivacySection.kt), [VoiceSection](../android/app/src/main/java/com/aura/companion/ui/hub/VoiceSection.kt), [MemorySection](../android/app/src/main/java/com/aura/companion/ui/hub/MemorySection.kt). Số dòng là mốc tham chiếu của lần audit, có thể dịch chuyển sau chỉnh sửa khác.

### 18.4 Những điểm nên giữ

- Nhận diện nền kem, chữ đậm dễ đọc và màu đất nung đã tạo được tính cách riêng.
- Bốn tab dưới phù hợp với các khu vực hiện có; không cần đổi sang menu ẩn chỉ để làm mới hình thức.
- Composer và vị trí gửi tin ở vùng dưới thuận tiện cho thao tác chính.
- Awareness đã phân biệt cài đặt trong app với quyền Android chưa cấp; cần giữ tính trung thực này khi làm gọn.
- Đã có lựa chọn theme theo hệ thống và kiến trúc theme chung. Nên hoàn thiện các màn chưa dùng thống nhất trước khi tạo một hệ theme khác.
- Các đường chẩn đoán, cấu hình server và công cụ nâng cao vẫn có giá trị; chuyển cấp thông tin thay vì xóa chức năng.

## 19. Hướng thiết kế và hệ thống thị giác

### 19.1 Mục tiêu cảm nhận

Yuna cần có cảm giác như một trợ lý gần gũi, rõ ràng và bình tĩnh: nội dung là trung tâm, trạng thái dễ hiểu, hành động ít nhưng đủ. Giữ chất ấm của thương hiệu hiện có; hiệu ứng kính chỉ tạo chiều sâu ở nơi cần phân tách các lớp tương tác.

Đây là hướng thiết kế đề xuất, chưa có mockup đã duyệt hoặc prototype mới được dựng. Không xem ảnh hiện trạng là bản thiết kế đích.

### 19.2 Bộ token đề xuất ban đầu

| Thành phần | Quy tắc đề xuất | Ghi chú nghiệm thu |
| --- | --- | --- |
| Nền sáng | Giữ họ kem ấm hiện có, tham chiếu `#FAF8F4` | Kiểm tra trên màn hình thật và cùng nội dung dài |
| Màu thương hiệu | Giữ họ đất nung hiện có, tham chiếu `#C24E2A` | Không dùng cùng màu cho cả action, warning và error |
| Nền tối | Giữ họ obsidian ấm hiện có, tham chiếu `#121110` | Màn gọi dùng cùng hệ, không tự có bảng màu riêng |
| Vai trò màu | Background, surface, elevated surface, primary, text, muted text, divider, success, warning, error | Component dùng vai trò thay vì hardcode màu riêng |
| Nhịp khoảng cách | 4, 8, 12, 16, 20, 24, 32dp | Lề màn hình nhỏ khoảng 16dp; rộng hơn khoảng 20–24dp |
| Chữ nội dung | Khởi điểm 16sp, line height khoảng 24sp | Hỗ trợ font scale; không cố định chiều cao vùng text |
| Chữ phụ | Khoảng 14sp, phân cấp bằng độ đậm và màu | Thông tin quan trọng không được đẩy xuống cỡ chữ quá nhỏ |
| Tiêu đề | Khoảng 20–24sp tùy cấp | Không lặp tiêu đề lớn trong cả app bar và hero |
| Vùng chạm | Tối thiểu 48 × 48dp cho điều khiển tương tác | Icon có thể nhỏ hơn nhưng hit area vẫn đủ; tránh các vùng chạm chồng nhau |
| Bo góc nội dung | Khoảng 12–16dp cho nhóm nội dung | Dùng nhất quán, không mỗi card một bán kính |
| Bo góc lớp nổi | Khoảng 20–24dp cho sheet/composer tùy cấu trúc | Pill dành cho chip, trạng thái và nút phù hợp, không áp mọi nơi |
| Đường viền | Mảnh và ít tương phản hơn nội dung | Không vừa viền đậm vừa shadow lớn trên mọi card |
| Icon | Một bộ nhất quán, cỡ thường 20–24dp | Cùng độ dày nét, có selected/disabled state và mô tả chức năng |
| Motion | Khởi điểm 150–250ms cho chuyển trạng thái nhỏ, tinh chỉnh theo tác vụ | Không coi đây là benchmark; thử với thiết lập giảm/tắt chuyển động |

Các giá trị là điểm bắt đầu cho thiết kế và kiểm chứng, chưa phải token đã thêm vào source. Mục tiêu contrast: ít nhất 4.5:1 với chữ thường, 3:1 với chữ lớn và các thành phần giao diện cần phân biệt; phải đo trên nền cuối cùng, kể cả khi có kính.

### 19.3 Quy tắc Liquid Glass

1. Chỉ cân nhắc trên các lớp nổi như thanh điều hướng dưới, sheet hoặc một phần composer. Không bắt buộc cả ba cùng dùng blur.
2. Nội dung chat, form, trí nhớ và danh sách báo thức cần surface đủ ổn định để đọc. Không đặt cả đoạn chữ dài lên vùng kính biến đổi theo nội dung phía sau.
3. Dùng nền bán trong suốt, viền nhẹ và độ nổi vừa đủ. Không coi `alpha` hoặc bo góc đơn thuần là hiệu ứng khúc xạ Liquid Glass hoàn chỉnh.
4. Blur nội dung một composable và blur nội dung phía sau là hai việc khác nhau. Không dùng một API blur bất kỳ rồi tuyên bố đã có backdrop glass đúng nghĩa.
5. Có phương án nền đặc cho thiết bị/API không phù hợp, khi giảm hiệu ứng hoặc khi profile cho thấy ảnh hưởng cuộn, nhiệt và pin.
6. Tránh nhiều lớp blur chồng nhau, đặc biệt khi vừa stream token, cuộn chat và phát TTS.
7. Màu chữ, focus, divider và disabled state vẫn phải đọc được trên mọi nền kiểm thử.
8. Chỉ chọn thư viện hiệu ứng sau khi có prototype nhỏ, kiểm tra tương thích và số đo; tài liệu này không thêm dependency glass.

### 19.4 Icon, chuyển động và phản hồi

- Tận dụng hệ icon đang có trước; nếu thay bộ thì thay có kế hoạch theo mapping chức năng, không trộn Material, Lucide, Heroicons và emoji tùy màn.
- Emoji trong nội dung hội thoại do người dùng/model tạo không phải icon điều khiển; không cần xóa chúng theo một quy tắc thẩm mỹ chung.
- Khi chạm có pressed/ripple state thích hợp. Haptic chỉ ở thao tác đáng chú ý, không rung mỗi token hoặc mỗi lần cuộn.
- Animation diễn giải thay đổi: mở sheet, chuyển trạng thái nghe/nói, thêm hoặc kết thúc một tác vụ. Nội dung không phải chờ animation trang trí xong mới thao tác được.
- Không dùng pulse vô hạn làm bằng chứng đang nghe hoặc đang chạy nếu trạng thái thật chưa xác nhận.
- Giữ thứ tự focus khi mở/đóng sheet và dialog. Khi đóng, focus trở lại điều khiển đã mở nó nếu còn tồn tại.

## 20. Điều hướng và tổ chức thông tin

### 20.1 Khung điều hướng mobile

| Khu vực | Nhiệm vụ chính | Hành động ưu tiên | Cách vào phần liên quan |
| --- | --- | --- | --- |
| Trò chuyện | Nhắn, đọc, gửi ảnh, nói với Yuna | Gửi/dừng một lượt, gọi | Tiêu đề/điều khiển rõ nhãn để chọn AI; nút lịch sử khi F6 có storage thật |
| Báo thức | Xem và quản lý giờ nhắc | Thêm báo thức | Form giờ, lịch lặp, kiểm tra quyền liên quan |
| Trí nhớ | Xem, tìm, sửa và quên điều Yuna nhớ | Thêm hoặc tìm trí nhớ | Nguồn, lần cập nhật, phạm vi lưu; graph ở nâng cao |
| Trung tâm | Cá nhân hóa và quản lý khả năng | Mở nhóm cài đặt | Cấu hình thường dùng trước, hệ thống/nâng cao sau |

Giữ bốn tab để tránh thay đồng thời cấu trúc và giao diện. Có thể đề xuất nhãn “Cài đặt” thay “Trung tâm” nếu nội dung cuối cùng chỉ còn cài đặt; cần kiểm tra khả năng tìm mục và phản hồi người dùng trước khi chốt nhãn.

Không thêm sidebar hoặc hamburger cho điện thoại vì nhận xét sidebar chưa responsive thuộc bản web đã được đưa ngoài phạm vi. Màn hình rộng có thể dùng navigation rail/two-pane trong giai đoạn adaptive, vẫn giữ cùng đích điều hướng.

### 20.2 Nhóm lại Trung tâm

| Nhóm đề xuất | Bao gồm | Thông tin ở cấp đầu |
| --- | --- | --- |
| Yuna của anh | AI & mô hình; phong cách trò chuyện của F7; giọng nói | Chế độ đang dùng, cấu hình cần hoàn tất nếu có |
| Ngữ cảnh & chủ động | Thị giác; nhận thức ngữ cảnh; chủ động | Chức năng nào bật, quyền nào thiếu, mode nào chưa hỗ trợ |
| Thiết bị & thông báo | Thông báo; quyền Android liên quan; lối vào báo thức khi cần | Vấn đề cần xử lý, không sao chép nguyên màn Báo thức vào đây |
| Dữ liệu & quyền riêng tư | Trí nhớ; đồng bộ; luồng dữ liệu; quyền công cụ | Dữ liệu ở đâu, đồng bộ lần cuối, quyền đang có |
| Giao diện | Theme; màu theo hệ thống nếu có; cỡ hiển thị theo hệ thống | Giá trị hiện tại và xem trước nếu được thiết kế sau này |
| Nâng cao & trợ giúp | Máy chủ tùy chọn; trạng thái; chẩn đoán; thông tin kỹ thuật | Chỉ cảnh báo có liên quan đến chế độ đang dùng |

Phân nhóm là đề xuất tổ chức thông tin, không tự chuyển data owner hoặc xóa route hiện có. “Agent & Công cụ” có thể được dẫn từ nhóm dữ liệu/quyền và từ card tác vụ, cùng mở một cấu hình gốc.

### 20.3 Back, sheet và menu

- Chạm tab đổi khu vực; back từ màn con về màn cha hợp lý, không âm thầm đổi mode hoặc tạo chat mới.
- Sheet dành cho lựa chọn hoặc tác vụ ngắn. Form dài, có bàn phím và nhiều bước dùng màn riêng hoặc sheet đủ chiều cao có xử lý IME rõ ràng.
- Menu overflow của chat chỉ giữ thao tác liên quan hội thoại và lối vào cài đặt cần thiết. Cấu hình provider có điểm vào riêng dễ thấy.
- Không dùng dấu cộng như kho chứa mọi chức năng. Dấu cộng ưu tiên đính kèm; chức năng giọng nói và chọn AI có điều khiển riêng.
- Khi bỏ một lối tắt trùng, phải có bảng mapping đường cũ → đường mới và kiểm tra người dùng vẫn tìm được chức năng.
- Có thay đổi nháp chưa lưu thì back/dismiss phải giữ nháp hoặc hỏi theo mức mất mát thực tế; tránh hộp xác nhận cho mọi lần đóng sheet.

## 21. Đặc tả redesign từng bề mặt tương tác

### 21.1 Chat, composer và nội dung phản hồi — F2/F4/F6/F7

**Bố cục đề xuất:** app bar gọn với Yuna và một trạng thái có căn cứ; vùng transcript lớn; composer cố định theo safe area/IME; thanh điều hướng dưới theo khung chung. Không lặp một hàng telemetry đầy đủ phía trên hội thoại hằng ngày.

| Thành phần | Thiết kế đề xuất | Hành vi và tình huống phải có |
| --- | --- | --- |
| Trạng thái đầu màn | “Gemini Web · Sẵn sàng” hoặc trạng thái tương ứng | Phân biệt đã chọn mode, đã đăng nhập, đang gửi, đang chờ và lỗi; không mặc định tất cả là đã kết nối |
| Chọn AI | Sheet từ một điều khiển có nhãn rõ | Hiện mode hiện tại; chuyển mode khi đang chạy có quy tắc với lượt cũ, không tự chuyển âm thầm |
| Gọi Yuna | Một action dễ tìm | Mở màn gọi; không tự bật mic khi người dùng chỉ muốn xem cài đặt |
| Tin nhắn Yuna | Chữ đọc thoáng, phân cấp Markdown phù hợp | Danh sách, code block, link và nguồn chỉ render khi có dữ liệu hợp lệ; không biến văn bản như “YouTube +1” thành nguồn đã kiểm chứng |
| Hành động tin nhắn | Copy, đọc, thử lại hoặc thao tác phù hợp trạng thái | Có đường truy cập bằng chạm/TalkBack; không chỉ dựa vào long press |
| Composer | Text nhiều dòng có giới hạn hợp lý; thêm ảnh, mic, gửi/dừng | Giữ draft khi lỗi/đổi màn; gửi bị khóa có lý do; nút dừng rõ khi đang sinh |
| Ngăn đính kèm | Ảnh/file thật sự hỗ trợ | Chỉ cho chọn phù hợp capability; xem trước, bỏ, tải lại; không hiển thị gửi ảnh thành công nếu provider chưa nhận |
| Cuộn | Giữ vị trí khi người dùng đọc phía trên | Có nút về tin mới; không kéo xuống mỗi token; phần đang stream không làm layout nhảy vô lý |
| Lịch sử | Nút mở danh sách khi F6 được triển khai | Không làm nút giả trước khi có lưu nhiều hội thoại thật |

Trạng thái đích của lượt: nháp → đang chuẩn bị → đang gửi/chờ → đang trả lời → hoàn tất; có các kết thúc dừng/lỗi/partial tương ứng phần 4.4. Đây là mô tả UX, không bắt buộc tạo enum mới trùng state machine đã có.

Các tình huống cần thiết kế riêng: chưa đăng nhập; key không hợp lệ; hết hạn mức; mất mạng trước và sau chữ đầu; provider thay thế; tệp chưa tải xong; câu trả lời một phần; dừng rồi gửi tiếp; mở bàn phím; nội dung dài; app về nền rồi quay lại. Mỗi lỗi có hành động đúng ngữ cảnh và giữ dữ liệu còn dùng được.

**Không hứa cứng “phản hồi 1–2s”.** Nhãn Thinking Mode mô tả đánh đổi tốc độ/độ sâu khi mode thật sự hỗ trợ; thời gian phải là số đo có ngữ cảnh hoặc mục tiêu thử nghiệm.

### 21.2 Chọn chế độ AI, model, tài khoản và API key

1. Mở sheet có năm chế độ hiện có: Gemini Web, ChatGPT Web, OpenAI API, On-Device, Server Core. Mỗi lựa chọn có tên ngắn, một dòng mô tả và dấu chọn; mô tả dài mở thêm khi cần.
2. Không dùng “miễn phí”, “1M” hoặc “0 server” như lời bảo đảm không điều kiện. Có thể giải thích cách chạy, chi phí/giới hạn phụ thuộc tài khoản và capability đã xác minh.
3. Sau khi chọn, hiển thị cấu hình của mode đó: trạng thái đăng nhập; key/model; file local; hoặc URL/token server. Các cấu hình mode khác vẫn được lưu theo quy tắc hiện có và có đường truy cập lại.
4. Giá trị không được đọc từ cấu hình hiện tại phải hiển thị “Chưa xác định”, không lấy default để tạo cảm giác đã áp dụng thành công.
5. API key che mặc định, không đưa vào summary, lỗi, log hoặc ảnh kiểm thử chia sẻ. Form có lỗi tại trường tương ứng; nút lưu có pending/success/error theo kết quả thực tế.
6. File model dùng picker Android hiện có, nêu loại file, kiểm tra hợp lệ và trạng thái nhập; không tự xin quyền lưu trữ rộng chỉ để làm form tiện hơn.
7. Sheet đăng nhập trong app có chiều cao hợp lý, nút đóng/back và trạng thái tải rõ; nội dung website đăng nhập của provider không nằm trong phạm vi restyle.
8. Khi xác thực hết hạn, dẫn về đúng thao tác đăng nhập lại; không dẫn về cài server nếu đang dùng direct mode.

**Nghiệm thu:** người mới chọn và cấu hình một mode mà không phải hiểu cấu hình bốn mode còn lại; quay lại thấy đúng lựa chọn và trạng thái đã kiểm chứng.

### 21.3 Trí nhớ, tri thức và form thêm/sửa — F1

- Tiêu đề dễ hiểu như “Yuna đang nhớ”; tìm kiếm và CTA thêm nằm gần nội dung, không bị đẩy dưới hero lớn.
- Nhóm chính theo thông tin cá nhân, sở thích và dự án/việc đang làm nếu phù hợp dữ liệu thật. Đồ thị thực thể, event và metadata kỹ thuật có thể giữ ở chế độ nâng cao.
- Không đặt “Tẩy sạch” như tab ngang cạnh các loại dữ liệu hằng ngày. Đưa quản lý xóa vào mục riêng, mô tả phạm vi và cơ chế phục hồi nếu có.
- Mỗi mục có nội dung, nguồn hoặc cuộc trò chuyện gốc nếu dữ liệu có, lần cập nhật, phạm vi lưu và action sửa/quên. Không bịa nguồn hoặc độ tin cậy khi backend chưa cung cấp.
- Form thêm: “Anh muốn Yuna nhớ điều gì?”; phân loại bằng lựa chọn ngắn. Nếu storage vẫn cần key/value, mapping nằm trong xử lý và phần nâng cao, không bắt người dùng đặt tên key.
- Form sửa cho biết đang thay nội dung nào. Khi ghi chưa thành công, giữ nội dung nháp và lỗi; không đóng dialog rồi báo lưu như đã xong.
- Lựa chọn “quên” cần phân biệt xóa fact, xóa hội thoại nguồn và ảnh hưởng tới cache/đồng bộ; không hứa xóa ở mọi nơi nếu chỉ xóa local.
- Tab/filter dài không làm thao tác quan trọng nằm ngoài màn hình mà không có dấu hiệu. Chọn nhóm có thể dùng menu/sheet hoặc tab cuộn với chỉ báo phù hợp.

| Trạng thái | Nội dung cần hiển thị | Hành động |
| --- | --- | --- |
| Đang tải lần đầu | Chỉ báo tải và cấu trúc ổn định | Có thể rời màn; không nháy số 0 như kết quả cuối |
| Rỗng đã xác nhận | Giải thích ngắn và một ví dụ trí nhớ | Thêm điều muốn nhớ |
| Có dữ liệu | Danh sách, tìm/lọc và số lượng có nghĩa | Xem, sửa, quên |
| Có cache nhưng tải mới lỗi | Dữ liệu cũ cùng dấu thời gian và cảnh báo nhỏ | Thử lại; không xóa cache hiển thị |
| Không tải được | Nguyên nhân phù hợp, không kết luận dữ liệu rỗng | Thử lại hoặc cấu hình điều kiện còn thiếu |
| Chưa hỗ trợ ở mode này | Giới hạn và lựa chọn khả dụng | Không tự đổi provider hoặc gửi dữ liệu nơi khác |
| Đang lưu/xóa hoặc có xung đột | Tiến trình, kết quả từng phần hoặc nội dung cần chọn | Tránh gửi trùng; xử lý conflict theo phần 12 |

### 21.4 Báo thức và nhắc việc

- Danh sách giờ nhắc là nội dung chính; mỗi hàng có giờ, nhãn, lịch lặp, trạng thái bật/tắt và thông tin tiếp theo khi cần.
- Một CTA thêm nổi bật. “Thử sau 5 giây” đưa vào kiểm tra/nâng cao; không đứng ngang hàng với thao tác dùng mỗi ngày.
- Form dùng picker giờ native hoặc nhập giờ có kiểm tra; hiển thị định dạng 12/24 giờ theo lựa chọn hệ thống phù hợp.
- “Một lần” và “Lặp lại” được chọn rõ. Nếu có giá trị mặc định theo ngày trong tuần thì phải nhìn thấy và giải thích được trước khi lưu.
- Có tóm tắt lần reo tiếp theo theo ngày và múi giờ; đổi múi giờ, ngày đã qua hoặc chuyển ngày có kết quả dễ hiểu.
- Nhãn, ngày lặp, âm báo/âm lượng và quyền chỉ hiện khi tính năng thật có; không dựng các nút thiết kế mà chưa có hành vi.
- Quyền thông báo, exact alarm hoặc full-screen intent phải theo phiên bản Android và flavor thực tế. Khi thiếu quyền, giải thích tác động và dẫn đúng settings; không hứa app tự mở khóa điện thoại.
- Lưu báo thức chỉ thành công khi đường tạo/lập lịch hiện có xác nhận. Lệnh từ chat đi tới cùng bản nháp/kết quả, không có hai hệ báo thức khác nhau.
- Màn chuông reo cần ưu tiên tắt/hoãn dễ chạm, tương phản rõ; chưa có ảnh kiểm chứng màn khóa trong audit này.

### 21.5 Giọng nói, cuộc gọi, đọc tin và wake word — F3

**Màn gọi:** dùng cùng token Yuna, có thể là biến thể tối ít chói nhưng vẫn cùng nhận diện. Thu nhỏ orb về vai trò phản hồi trạng thái; không để orb chiếm ưu thế hơn thông tin và nút điều khiển.

| Trạng thái thực tế | Cách diễn đạt đề xuất | Hành động ưu tiên |
| --- | --- | --- |
| Chưa bắt đầu | “Sẵn sàng trò chuyện” | Bắt đầu; xem yêu cầu quyền khi cần |
| Đang nghe | “Em đang nghe” kèm tín hiệu thật | Dừng/tắt mic theo khả năng đã hỗ trợ |
| Đang xử lý | “Em đang xử lý lời anh” | Hủy hoặc tiếp tục bằng text nếu phù hợp |
| Đang nói | “Yuna đang nói” | Ngắt hoặc tạm dừng theo implementation |
| Bị ngắt | Giải thích ngắn: mất mạng, mic bị chiếm hoặc quyền bị thu hồi | Thử lại, chọn đường âm thanh hoặc về chat |
| Đã kết thúc | Kết quả kết thúc rõ, transcript nếu được lưu | Quay về chat hoặc bắt đầu lại |

- Nhãn “Bắt đầu” và “Nghe tiếp” thay theo trạng thái, không gộp cả hai thành một nhãn khó hiểu.
- Các action mic, loa/đường âm thanh và kết thúc phải dựa trên khả năng thật; không thêm nút mute/speaker chỉ để đủ hình thức.
- Transcript có thể thu gọn/mở để theo dõi lời đã nhận. Text interim khác text final; người dùng biết phần nào đã được gửi.
- Tách ba nhu cầu: đọc câu trả lời, hội thoại trực tiếp và chờ wake word nền. Mỗi nhu cầu có trạng thái, quyền và phạm vi pin riêng.
- Cài đặt giọng nói trên điện thoại hiển thị trước; phần server chỉ hiện khi liên quan. Một thông báo thiếu kết nối thay cho thông điệp lặp ở từng hàng.
- Wake word đặt trong Giọng nói; giữ tương thích tên legacy “Aura ơi” cho tới khi có thay đổi engine đã đo và duyệt. Không sửa tên UI rồi tuyên bố đã nhận “Yuna ơi”.
- Background listening phải là lựa chọn rõ ràng, có trạng thái/notification phù hợp hệ thống. Redesign không tự bật nó.

### 21.6 Thị giác, đính kèm và nhận thức ngữ cảnh — F4

- Luồng ảnh chủ động từ composer: chọn → xem trước → bỏ/cắt nếu thật sự có công cụ → gửi → xác nhận upload/payload → phản hồi. Không coi thumbnail trong chat là bằng chứng model đã thấy ảnh.
- Hiển thị mode có hỗ trợ ảnh đã xác minh; nếu chưa hỗ trợ, giải thích trước khi người dùng mất công chọn/tải.
- Nhận thức màn hình có ba lớp riêng: người dùng muốn bật, quyền Android đã cấp, và quá trình quan sát đang hoạt động. Trạng thái của một lớp không đại diện cho cả ba.
- Quyền chưa cấp có một CTA cụ thể. Giá trị dài xếp dưới nhãn thay vì ép thành một dòng bị cắt.
- Trước khi gửi ảnh màn hình, cho biết đích nhận và phạm vi dữ liệu; có dừng/chỉ gửi lần này nếu implementation hỗ trợ.
- Khi app về nền, quyền bị thu hồi hoặc flavor không hỗ trợ, UI cập nhật ngay theo trạng thái được báo; không giữ switch xanh gây hiểu nhầm.
- Hệ thống picker/permission dialog giữ giao diện Android. Redesign phần giải thích trước/sau, không cố giả lập dialog hệ thống.

### 21.7 Chủ động và thông báo

- Trang Chủ động nói rõ Yuna có thể nhắc điều gì và giới hạn mode hiện tại; không chỉ hiển thị engine/frequency kỹ thuật.
- Tần suất, khung giờ yên lặng và loại nhắc được trình bày bằng ngôn ngữ thường nếu có dữ liệu/khả năng hỗ trợ thật.
- Chỉ hiển thị giá trị “đang áp dụng” sau khi đọc được nguồn có thẩm quyền. Chưa kết nối thì ghi chưa lấy được cấu hình thay vì tạo cảm giác default đã được áp dụng.
- Trang Thông báo tập trung vào loại thông báo, kênh và quyền của điện thoại. Wake word dẫn sang Giọng nói.
- Permission denied/permanently denied có hướng xử lý rõ; không mở hộp xin quyền lặp mỗi lần quay lại màn hình.
- Các notification thực tế cần mẫu nội dung ngắn, action có nghĩa và deep link đúng cuộc trò chuyện/tác vụ/báo thức. Đây là hạng mục thiết kế cần kiểm chứng thêm, chưa có ảnh before trong đợt này.

### 21.8 Agent, quyền công cụ và card tác vụ — F5

- Đổi mô tả kỹ thuật thành “Yuna được phép làm gì?”; phân loại xem dữ liệu, tạo/thay đổi và hành động cần xác nhận theo policy thật.
- Mỗi quyền có mô tả phạm vi, trạng thái và cách thu hồi; không dùng một switch tổng như bằng chứng mọi tác vụ đều được phép.
- Card tác vụ trong chat gồm: yêu cầu, bản nháp/đề xuất, bước đang chạy, thông tin cần người dùng, kết quả đã kiểm chứng hoặc chưa xác định.
- Nút đồng ý hiển thị đúng việc sẽ làm và dữ liệu liên quan. Thay đổi dữ liệu đầu vào sau xác nhận phải theo fencing/policy hiện có, không chỉ thay nhãn UI.
- Hủy, thử lại và timeout không tạo hành động trùng. Với kết quả chưa rõ, không hiện nút thử lại như thể chắc chắn chưa xảy ra side effect.
- Standard và automation có giải thích khả năng khác nhau. Không thiết kế nút Accessibility khả dụng trên standard nếu build không hỗ trợ.
- Không mở rộng quyền thực thi trong tác vụ redesign. Các thay đổi chức năng phải đi theo F5 và tiêu chí phần 9/14.

### 21.9 Đồng bộ, riêng tư, trạng thái, máy chủ và chẩn đoán

| Màn | Nội dung mặc định đề xuất | Nâng cao/chi tiết | Lỗi và recovery |
| --- | --- | --- | --- |
| Đồng bộ | Thiết bị, phạm vi dữ liệu, lần đồng bộ gần nhất và tình trạng | Node ID, peer, cursor, outbox, revision | Phân biệt chưa bật, offline, pending, conflict và failed; retry không mất dữ liệu |
| Riêng tư | Dữ liệu nào được lưu/gửi và tới đâu theo mode | Giao thức, nơi lưu, phạm vi token/key, chính sách liên quan | Nói rõ chưa xác định; không khẳng định không gửi gì chỉ vì server URL trống |
| Trạng thái Yuna | Chế độ đang dùng và khả năng đang sẵn sàng | Provider/session/server health riêng | Một thành phần hỏng không đổi mọi mục thành lỗi toàn app |
| Kết nối máy chủ | “Máy chủ tùy chọn” khi standalone; form khi Server Core | Failover và chẩn đoán kết nối | Kiểm tra/lưu có phản hồi riêng; không làm mất cấu hình cũ khi test lỗi |
| Chẩn đoán | Vấn đề liên quan hiện tại và bước khắc phục | Thông số kỹ thuật, kiểm tra chi tiết | Không xuất key/token; không ghi “mọi thứ ổn” nếu chưa kiểm tra |

Các thuật ngữ kỹ thuật vẫn được giữ để hỗ trợ vận hành nhưng nằm trong phần mở rộng. Copy phải nêu đúng phạm vi, ví dụ “Máy chủ tùy chọn chưa kết nối” khác với “Yuna không hoạt động”.

### 21.10 Giao diện, cài đặt chung và reset

- Việt hóa các nhãn chung: Giao diện, Theo hệ thống, Sáng, Tối, Thông báo, Giọng nói, Kết nối, Chẩn đoán; giữ tên sản phẩm/provider nếu cần.
- Theme và màu theo hình nền là hai lựa chọn khác nhau. Trạng thái đang chọn được đánh dấu rõ, không chỉ dựa vào màu swatch.
- Các hàng cài đặt thống nhất title, mô tả, value và control. Giá trị dài được xuống dòng; cả hàng chọn được khi phù hợp semantics.
- Các mục chỉ áp dụng điện thoại hoặc áp dụng mọi thiết bị phải có phạm vi dễ hiểu.
- Reset đưa vào vùng quản lý riêng, mô tả chính xác phần bị đặt lại và phần không bị ảnh hưởng dựa trên implementation. Không suy rộng reset settings thành xóa dữ liệu.
- Không làm UI reset nổi bật hơn các nhu cầu hằng ngày. Xác nhận theo tác động thực tế và chỉ báo thành công khi xử lý đã hoàn tất.

### 21.11 Lịch sử hội thoại và cá nhân hóa — F6/F7

- Danh sách hội thoại mở từ Chat, có tìm kiếm, tiêu đề, thời gian và preview khi F6 có storage thật. Không thêm tab thứ năm chỉ để chứa một danh sách trước khi đánh giá nhu cầu.
- Chat mới tạo một hội thoại khác và bảo toàn hội thoại cũ theo F6. Không giữ hành vi xóa transcript rồi chỉ thay tên nút.
- Đổi tên, ghim, lưu trữ/xóa và tìm trong chat chỉ đưa vào UI khi hành vi dữ liệu được chốt. Không coi tất cả là tính năng sẵn có.
- Persona có cấu hình xưng hô, độ dài, phong cách và một preview minh họa được gắn nhãn; preview không thay thế kiểm thử trên provider thật.
- Đổi phong cách không viết lại nội dung cũ hoặc ghi đè trí nhớ cá nhân. Giữ phân biệt preference, persona và nội dung hội thoại.
- Không đưa mood vector/prompt nội bộ vào trang phổ thông nếu không giúp người dùng quyết định.

### 21.12 Bề mặt ngoài màn hình chính: phạm vi cần bổ sung evidence

| Bề mặt | Việc cần audit/thiết kế khi triển khai | Trạng thái bằng chứng hiện tại |
| --- | --- | --- |
| Floating chat/bubble | Kích thước, kéo/đóng, bàn phím, không che nội dung khác, đồng bộ transcript và lựa chọn chat | Chưa có ảnh fresh trong đợt mobile audit |
| Widget | Chữ lớn, kích thước widget, trạng thái offline, action mở đúng màn, dữ liệu cũ | Chưa kiểm chứng trực quan |
| Thông báo và trả lời nhanh | Nội dung riêng tư, action, gửi đang chờ/lỗi, deep link, kênh hệ thống | Chưa kiểm chứng bằng thông báo thật |
| Màn khóa/báo thức reo | Tắt/hoãn dễ chạm, quyền hệ thống, safe area, trạng thái bị hạn chế | Chưa kích hoạt để kiểm chứng |
| Đăng nhập/provider WebView | Wrapper native, back/close, IME, mất mạng, hết phiên | Màn cấu hình đã chụp; chưa thực hiện lại toàn bộ đăng nhập |
| OS permission/settings/file picker | Giải thích trước/sau, cancel, trở về app và cập nhật trạng thái | Có ảnh file picker; chưa đổi quyền trong audit |

Đây là danh mục bắt buộc để đạt mục tiêu “mọi chỗ người dùng có thể tương tác”, không phải tuyên bố mọi bề mặt đã được audit xong. Trước khi chốt phạm vi triển khai, rà manifest, navigation và các entry point hiện có để bổ sung bề mặt bị bỏ sót; không tạo chức năng mới chỉ để lấp bảng.

## 22. Công nghệ native và đánh giá các đề xuất

### 22.1 Chọn theo nền tảng hiện tại

Yuna mobile đang dùng Kotlin/Jetpack Compose. Các thư viện React/CSS được nêu không phải component có thể đưa trực tiếp vào Compose. Không đề xuất chuyển app sang React Native hoặc WebView UI chỉ để dùng bộ thư viện đó.

| Đề xuất ban đầu | Đánh giá cho Android hiện tại | Hướng native đề xuất |
| --- | --- | --- |
| Ant Design layout/card/select | Không phải dependency UI native của app Compose; nhận định “đã có dependency” không áp dụng cho mobile đã khảo sát | Tận dụng layout, Surface/Card và controls Compose hiện có; Material 3 menu/sheet/radio cho lựa chọn |
| Lucide React | Là bộ component React, không phải Kotlin composable | Giữ bộ vector đang có hoặc chọn một bộ vector nhất quán có kiểm tra license/mapping; chưa cần thêm thư viện |
| Heroicons | Không nên trộn thêm một phong cách chỉ vì có nhiều icon | Chọn một hệ icon chính và bổ sung có kiểm soát |
| Recharts | Component chart React, không dùng trực tiếp trong Compose | Chỉ chọn Canvas/chart native khi có dữ liệu và use case rõ; graph tri thức là bài toán riêng, không mặc định giải bằng chart library |
| Motion variants/MotionConfig | API React; `reducedMotion="user"` không phải cấu hình Compose | Dùng state-driven animation của Compose, tôn trọng thiết lập hệ thống và kiểm chứng khi animation tắt/giảm |
| CSS glass/border-radius | CSS không điều khiển layout Compose | Surface, shape, elevation và kỹ thuật hiệu ứng native được thử nghiệm; fallback nền đặc |
| Overflow | Là vấn đề layout/interaction, không cần thêm thư viện để xử lý mặc định | Constraint, wrap, scroll đúng vùng, IME/window insets và component thích ứng |
| “lucichart” | Tên trong yêu cầu chưa xác định rõ sản phẩm/thư viện | Chưa chọn hoặc ghi thêm dependency; nhu cầu biểu đồ phải xác định trước |

Với select ngắn có thể dùng menu; với năm mode kèm giải thích dùng `ModalBottomSheet` và lựa chọn radio; với danh sách dài cần tìm kiếm và hiển thị lựa chọn hiện tại. Form báo thức ưu tiên time picker native. Tên API là gợi ý tái sử dụng, phải đối chiếu phiên bản Compose/Material đang cài trước khi code.

### 22.2 UI UX Pro Max

- Đã đọc hướng dẫn công khai của skill và dùng nguyên tắc ưu tiên accessibility, touch, progressive disclosure, phân cấp thị giác và tính nhất quán để tham khảo audit.
- Chưa tìm thấy bản cài local trong các vị trí skill đã khảo sát; không cài skill vì phạm vi trước đó chỉ audit, hiện tại chỉ cập nhật Markdown.
- Chưa chạy search database, `--design-system`, truy vấn stack hoặc sinh token bằng công cụ của skill. Các token trong phần 19 là đề xuất thủ công từ thương hiệu hiện có.
- Khi được yêu cầu bước thiết kế tiếp theo, có thể dùng bản skill được xác minh để so sánh hướng thiết kế. Kết quả truy vấn là tham khảo; phải ưu tiên native Android, bằng chứng thực tế và yêu cầu giữ giao diện gọn.
- Không tuyên bố “đã chạy đầy đủ UI UX Pro Max” dựa trên việc chỉ đọc tài liệu.

### 22.3 Đánh giá unslop-anything

Repo phù hợp làm bộ câu hỏi audit chất lượng giao diện: kiểm tra tác vụ bị cản, trạng thái không chính xác, thiếu recovery, sự nhất quán và cảm giác native trước khi đổi hiệu ứng. Hướng dẫn có hỗ trợ Jetpack Compose và có chế độ `review` để chẩn đoán không sửa code.

**Cách áp dụng phù hợp với Yuna:**

1. Dùng ảnh mới và luồng thật để lập nhận định trước; source/detector bổ sung bằng chứng, không thay việc nhìn app.
2. Giữ những gì thuộc thương hiệu đã có. Không thay màu đất nung hay xóa mọi bo góc chỉ vì công cụ gắn một dấu hiệu “AI-looking”.
3. Xếp vấn đề theo tác động tới việc chat, nhớ, gọi và quản lý báo thức; không ưu tiên gradient/ornament hơn lỗi trạng thái và dữ liệu.
4. Mỗi phát hiện có bề mặt, bằng chứng, ảnh hưởng và điều kiện nghiệm thu như bảng UX-01–14.
5. Phân biệt code smell, lỗi quan sát được và giả thuyết cần profile. Không chấm hiệu năng tốt chỉ vì screenshot mượt mắt.
6. Chỉ thực hiện bước sửa/`treat` khi có yêu cầu triển khai; không dùng lệnh cài tự động, migration thư mục skill hoặc tạo báo cáo tracking ngoài phạm vi được giao.

Đợt này đã đọc hướng dẫn và đối chiếu cách tiếp cận; **chưa cài/chạy detector, chưa chạy trọn workflow hoặc tạo score của repo**. Không ghi điểm số giả để tạo cảm giác audit đã được máy xác nhận. Unslop là khung review, không phải theme, thư viện component hoặc công cụ bảo đảm Liquid Glass.

## 23. Roadmap redesign mobile

### 23.1 Hai luồng công việc phải đi cùng nhau

- **Luồng trải nghiệm/thiết kế:** ưu tiên trạng thái, chat, trí nhớ, voice, báo thức và cài đặt. Thứ tự phản ánh tần suất và mức khó hiểu quan sát được.
- **Luồng chức năng/dữ liệu:** theo phần 13, đặc biệt conversation identity, khả năng từng mode, persistence, cancellation, permission và action verification.
- Nếu redesign cần capability chưa có, ghi rõ dependency và thiết kế trạng thái chưa hỗ trợ; không triển khai một nút chỉ có hình thức.
- Các giai đoạn dưới đây là kế hoạch, tất cả công việc code/mockup/prototype mới còn chưa bắt đầu. Không có lịch ngày công cam kết khi chưa chốt phạm vi và baseline.

### 23.2 Các giai đoạn đề xuất

| Giai đoạn | Phạm vi | Đầu ra cần có | Gate để chuyển bước |
| --- | --- | --- | --- |
| M0 — Chốt inventory và baseline | Bổ sung các bề mặt OS/overlay chưa chụp; xác định revision/APK/mode/flavor | Danh mục màn và entry point, ảnh before, số đo ban đầu nếu cần | Không còn nhầm đã audit với chưa kiểm chứng; giữ nguyên dữ liệu người dùng |
| M1 — Thiết kế hướng chung | Token, bốn tab, app bar, settings row, form, sheet, light/dark | Wireframe các luồng chính và mẫu component; so sánh glass/nền đặc | Nội dung đọc rõ, hierarchy thống nhất, chức năng cũ có đường đi mới |
| M2 — Trạng thái và capability | UX-01–05, provider/server status, memory error, privacy, voice copy | Đặc tả state/copy và thay đổi liên quan khi được phép code | Các màn nói cùng một sự thật; không còn latency giả hoặc lỗi bị hiển thị như rỗng |
| M3 — Chat và chọn AI | Header, composer, đính kèm, menu, mode picker, tài khoản | Luồng gửi/dừng/lỗi/đổi mode đầy đủ | Giữ draft/partial, không gửi trùng, chức năng phụ vẫn tìm được |
| M4 — Trí nhớ và lịch sử | Memory list/form/provenance; điểm vào F6 theo khả năng storage | Luồng xem/thêm/sửa/quên/tìm/mở lại | Lỗi/cache/sync rõ; không mất chat hoặc xóa ngoài phạm vi |
| M5 — Giọng nói | Call, settings, TTS, wake entry và transcript | Trạng thái nghe/xử lý/nói/ngắt/kết thúc | Kiểm chứng mic/loa/quyền/vòng đời, không tự bật thu âm nền |
| M6 — Báo thức và tác vụ | Danh sách/form/time picker; card tác vụ và quyền liên quan | Luồng tạo/sửa/nhắc và kết quả đã kiểm chứng | Lịch đúng, quyền đúng, không lặp hành động khi retry |
| M7 — Trung tâm và màn còn lại | Nhóm cài đặt, thị giác, awareness, chủ động, thông báo, đồng bộ, riêng tư, diagnostics | Toàn bộ nhóm có ngôn ngữ và component nhất quán | Không mất chức năng; advanced vẫn truy cập được; scope thiết bị/server rõ |
| M8 — Bề mặt ngoài app và hoàn thiện | Floating chat, widget, notification, lock-screen, adaptive, icon/glass/motion | Bộ ảnh/video sau thay đổi và profile cần thiết | Đạt ma trận accessibility, thiết bị và flavor; hiệu ứng có fallback |
| M9 — Nghiệm thu theo lát | Đối chiếu phần 14/24 và hồi quy F1–F7 | Bảng before/after, known issues và phạm vi phát hành | Chỉ công bố phần có evidence; rollout/rollback theo phần 15 |

### 23.3 Lát đầu tiên nên làm khi được phép triển khai

Phạm vi đầu tiên nên giới hạn ở trạng thái active mode, bỏ số `1ms` giả định, sửa copy voice lỗi thời và phân biệt memory error/empty. Có thể giữ hình thức gần hiện tại để xác nhận logic trước, sau đó áp dụng token/component đã chốt cho Chat.

Không gộp thay theme, storage nhiều hội thoại, engine voice, chart và toàn bộ cài đặt trong một thay đổi lớn. Mỗi lát cần ảnh trước/sau và đường quay lại phù hợp; di chuyển nút phải đi cùng đường truy cập thay thế.

### 23.4 Bàn giao trước bước code

- [ ] Danh mục màn/entry point đã đủ, đánh dấu rõ phần chưa có evidence.
- [ ] Hướng thị giác và mức sử dụng kính được thống nhất bằng mẫu minh họa khi anh yêu cầu thiết kế tiếp.
- [ ] Có wireframe cho chat, chọn AI, trí nhớ, gọi, báo thức và cài đặt.
- [ ] Có error/empty/loading/disabled/permission/partial state của các luồng chính.
- [ ] Có mapping hành động cũ → vị trí mới, copy tiếng Việt và mô tả accessibility.
- [ ] Mọi nút mới có capability, nguồn dữ liệu và chủ thể xử lý rõ.
- [ ] Chỉ bắt đầu code khi có yêu cầu triển khai; việc lưu tài liệu này không tự kích hoạt bước tiếp theo.

## 24. Nghiệm thu giao diện và đo trải nghiệm

### 24.1 Ma trận kiểm chứng bắt buộc khi triển khai

| Chiều kiểm tra | Trường hợp tối thiểu | Đạt khi |
| --- | --- | --- |
| Kích thước | Điện thoại nhỏ khoảng 320–360dp, điện thoại thông thường, màn ngang; màn rộng nếu app hỗ trợ | Không tràn ngang ngoài vùng có chủ ý; thao tác chính không bị cắt/che |
| Chữ | Mặc định và mức chữ lớn nhất hệ thống cho phép trên thiết bị thử | Text/value xuống dòng hợp lý; nút không mất nhãn; không khóa font scale |
| Theme | Light, dark, theo hệ thống; dynamic color nếu còn hỗ trợ | Contrast và ngữ nghĩa màu đúng; không còn màn dùng bảng màu riêng ngoài thiết kế |
| Accessibility | TalkBack, thứ tự focus, tên/role/state, phần tử trang trí | Người dùng hoàn thành tác vụ chính mà không dựa vào màu hoặc nhìn icon |
| Chuyển động | Mặc định và thiết lập giảm/tắt animation thích hợp | Không treo logic ở animation; không mất focus hoặc feedback |
| IME và insets | Bàn phím mở/đóng, text nhiều dòng, gesture navigation; bàn phím ngoài nếu hỗ trợ | Composer/form/action không bị che; không chồng điều hướng hệ thống |
| Kết nối | Online, offline, chậm, mất mạng giữa lượt, provider lỗi | Dữ liệu còn dùng được được giữ; lỗi có recovery đúng mode |
| Mode | Năm mode hiện có trong điều kiện có thể cấu hình | UI chỉ mở capability đã xác minh; chưa kiểm tra phải ghi chưa kiểm chứng |
| Flavor | Standard và automation | Khả năng/quyền và copy đúng build; không tạo khả năng giả trên standard |
| Vòng đời | Background/foreground, rotation nếu hỗ trợ, process death ở điểm quan trọng | Draft/lượt/task/quyền khôi phục theo contract; không chạy trùng |
| Thiết bị | Giả lập và ít nhất một điện thoại thật có liên quan đến việc dùng app | Ghi rõ máy/OS/APK; không dùng kết quả giả lập thay bằng chứng mic, pin hay lock-screen thật |

### 24.2 Bộ tình huống nghiệm thu UI

| ID | Tác vụ | Kết quả bắt buộc | Liên kết |
| --- | --- | --- | --- |
| UI-01 | Mở app đang ở Gemini/ChatGPT direct khi server không chạy | Status không kết luận toàn app offline; server được ghi đúng vai trò tùy chọn | UX-01, F2 |
| UI-02 | Xem telemetry trong standalone chưa có phép đo | Không hiện latency giả; nếu có số thì rõ đại lượng/nguồn đo | UX-02 |
| UI-03 | Mở memory khi request lỗi | Hiện lỗi/chưa hỗ trợ/cache phù hợp; không khẳng định rỗng | UX-03, F1 |
| UI-04 | Đổi AI mode và mở lại cấu hình | Đúng mode, đúng form, đúng trạng thái xác thực; không yêu cầu điền cấu hình mode khác | UX-08, F2/F7 |
| UI-05 | Gửi, dừng, mất mạng rồi khôi phục lượt chat | Có feedback, giữ draft/partial, không trùng tin và không nhảy vị trí đọc | UX-06, F2 |
| UI-06 | Gửi ảnh trên mode có/không có capability | Giới hạn được giải thích trước; đường có hỗ trợ chứng minh payload ảnh thật | F4 |
| UI-07 | Thêm/sửa một sở thích | Không cần đặt key kỹ thuật; lưu lỗi giữ nháp; kết quả phản ánh dữ liệu thật | UX-09, F1 |
| UI-08 | Quên một memory | Phạm vi xóa rõ; lỗi/đồng bộ được xử lý; không hứa xóa cả hội thoại nếu không làm | F1 |
| UI-09 | Tạo chat mới rồi quay lại chat cũ | Chat cũ còn và mở lại được khi F6 triển khai; không mất dữ liệu do thay UI | F6 |
| UI-10 | Mở call, bắt đầu, nghe/nói/ngắt/kết thúc | Trạng thái đúng engine; điều khiển có tác dụng; đóng màn không để mic chạy ngoài ý muốn | UX-05/12, F3 |
| UI-11 | Quyền mic/quan sát/thông báo bị từ chối hoặc thu hồi | Copy/action đúng quyền; không switch xanh đại diện sai cho hoạt động thật | F3/F4/F5 |
| UI-12 | Tạo báo thức một lần và lặp, giờ gần chuyển ngày | Lịch và lần reo tiếp theo rõ trước lưu; thiếu quyền được báo đúng | UX-10, F5 |
| UI-13 | Xem Privacy ở các mode khác nhau | Đúng đích dữ liệu, phân biệt lưu local/provider/server và phần chưa xác định | UX-04 |
| UI-14 | Đồng bộ lỗi hoặc conflict | Không dùng số 0/thành công giả; có cách xử lý giữ dữ liệu | F1/F6, phần 12 |
| UI-15 | Dùng chữ lớn/TalkBack trên các luồng chính | Không mất nút, không cắt thông tin quan trọng; focus và nhãn có nghĩa | UX-11 |
| UI-16 | Tìm tính năng đã chuyển khỏi menu/dấu cộng | Có điểm vào dễ hiểu; không biến tinh giản thành bỏ chức năng | UX-07/13 |
| UI-17 | Giao việc, xác nhận và gặp timeout | Card phân biệt đề xuất/chạy/đã xác minh/chưa rõ; retry không tạo side effect trùng | F5 |
| UI-18 | Đổi persona rồi đổi provider | Preference được giữ theo contract; nội dung cũ không bị thay đổi | F7 |

### 24.3 Đo kết quả, không chỉ chụp ảnh đẹp

- So sánh số thao tác và thời gian hoàn thành các việc: chọn AI, tìm/sửa một memory, tạo báo thức, tìm setting và bắt đầu/kết thúc gọi.
- Ghi tỷ lệ hoàn thành, số lần bấm nhầm, số lần quay lại và câu hỏi người dùng cần hỏi để hiểu màn. Chưa có baseline thì chưa khẳng định redesign nhanh hơn một tỷ lệ cụ thể.
- Với chat, đo riêng phản hồi UI, thời gian chữ đầu, hoàn tất và phục hồi; không quy mọi thời gian chờ provider thành lỗi animation.
- Với glass/motion, profile luồng cuộn hội thoại dài, stream token, bàn phím và voice trên máy thật. So sánh nền đặc với hiệu ứng trong cùng điều kiện.
- Ghi frame time/jank, RAM, nhiệt và pin nếu liên quan tới thay đổi. Không dùng FPS quan sát bằng mắt hoặc screenshot làm số đo.
- Hạn chế surface blur đang hoạt động; nếu hiệu ứng làm xấu trải nghiệm thì dùng fallback. Không đặt mục tiêu “luôn 60fps trên mọi máy” khi chưa biết thiết bị.
- Kiểm tra data/contract liên quan theo phần 14; không viết test chỉ để chụp lại đúng một giá trị style. Ưu tiên test có thể phát hiện sai trạng thái, mất dữ liệu, sai permission hoặc hành động lặp.

### 24.4 Định nghĩa hoàn thành redesign

- [ ] Mọi nhóm bề mặt trong inventory có kết quả: đạt, chưa đạt, không áp dụng hoặc chưa kiểm chứng, kèm lý do.
- [ ] UX-01–05 đã có bằng chứng xử lý; các vấn đề còn lại có trạng thái và phạm vi rõ.
- [ ] Các luồng chính có đủ trạng thái, không có nút/giá trị/trạng thái thành công giả.
- [ ] Bốn tab và đường đi chức năng rõ; không mất chức năng vì tinh giản menu.
- [ ] Ngôn ngữ, icon, token, form, sheet và feedback nhất quán trên các màn đã triển khai.
- [ ] Light/dark, chữ lớn, TalkBack, IME, safe area và mode/flavor đạt ma trận đã thống nhất.
- [ ] Màn ngoài app như widget, overlay và notification không bị bỏ qua trong tuyên bố “toàn bộ giao diện”.
- [ ] Hiệu ứng có số đo/fallback phù hợp; không quảng bá hiệu năng chưa profile.
- [ ] Không hồi quy F1–F7, không thay data owner/policy chỉ để thuận tiện cho UI.
- [ ] Có revision/APK, ảnh/video trước–sau, kết quả kiểm thử và known limitations.

## 25. Nguồn tham khảo và giới hạn bàn giao

### 25.1 Nguồn chính

Các liên kết được dùng để tham khảo nguyên tắc và khả năng công nghệ, không phải bằng chứng Yuna đã triển khai các API đó.

- [UI UX Pro Max — repo](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) và [hướng dẫn skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill/blob/main/.claude/skills/ui-ux-pro-max/SKILL.md): thứ tự ưu tiên UX/accessibility, touch, typography, motion và workflow thiết kế.
- [unslop-anything — repo](https://github.com/erkamyaman/unslop-anything) và [hướng dẫn review](https://github.com/erkamyaman/unslop-anything/blob/main/skills/unslop-anything/SKILL.md): audit dựa trên tác vụ, bằng chứng và trải nghiệm native.
- [Android: accessibility defaults](https://developer.android.com/develop/ui/compose/accessibility/api-defaults): semantics và vùng chạm tối thiểu 48dp.
- [Android: bottom sheets](https://developer.android.com/develop/ui/compose/components/bottom-sheets): `ModalBottomSheet` và hành vi state.
- [Android: tùy biến hình ảnh/shape](https://developer.android.com/develop/ui/compose/graphics/images/customize): ví dụ modifier và clipping; không phải bảo đảm đã có backdrop Liquid Glass.
- [Ant Design Select](https://ant.design/components/select/), [Lucide React](https://lucide.dev/guide/react/), [Recharts ResponsiveContainer](https://recharts.github.io/en-US/api/ResponsiveContainer/), [MotionConfig](https://motion.dev/docs/react-motion-config): đối chiếu với nhóm thư viện React được đề xuất; không phải dependency đã được thêm vào mobile.
- [Ảnh mobile hiện trạng](../artifacts/ui-audit-20261203/) và [bản đồ source](#174-bản-đồ-nguồn-để-tiếp-tục-công-việc): bằng chứng nội bộ để tiếp tục đối chiếu.

### 25.2 Những gì đã và chưa làm trong lần cập nhật

**Đã làm:** cập nhật file kế hoạch này theo phạm vi mobile; giữ đặc tả F1–F7; bổ sung danh mục ảnh hiện trạng, phát hiện ưu tiên, hướng thị giác, điều hướng, đặc tả từng nhóm tương tác, đánh giá công nghệ, roadmap và nghiệm thu.

**Chưa làm:** code UI/backend, dựng mockup/prototype mới, cài skill/package, đổi quyền/cài đặt app, sửa engine/model, migration, build/cài APK, chạy test chức năng hoặc đo hiệu năng. Các ảnh trong tài liệu được chụp ở đợt audit trước bước cập nhật Markdown.

Không dùng việc hoàn thành tài liệu để đánh dấu hoàn thành redesign sản phẩm. Phần chưa kiểm chứng ở 18.1/21.12 còn nguyên; đề xuất native, token, nhóm cài đặt và roadmap cần được kiểm tra khi bước triển khai thực sự được yêu cầu.
