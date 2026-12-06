# AURA ULTIMATE MASTER PLAN: THE OMNI-COMPANION ARCHITECTURE (2026 - 2027)
**Chiến Lược Tiến Hóa Toàn Diện: Trợ Lý Trí Tuệ Tự Hành Đa Nền Tảng (Autonomous Cross-Device AI Companion)**

- **Mã kế hoạch**: `AURA-MASTER-PLAN-OMEGA`
- **Phiên bản kiến trúc**: `v2.0-Continuous-Evolution`
- **Tác giả lập đề án**: Antigravity (Google DeepMind Advanced Agentic Coding)
- **Tôn chỉ nhân cách cốt lõi**: **Strict Peer Companion ("cậu - tớ")** — Chân thành, sắc sảo, tự chủ, không robot, không sáo rỗng, không lãng mạn hóa ("anti-AI-slop").

---

## 1. TẦM NHÌN TỔNG THỂ (THE OMNI-COMPANION VISION)

Mục tiêu tối thượng của **AURA** không chỉ dừng lại ở một chatbot hay một script tự động hóa, mà trở thành **một thực thể trí tuệ cá nhân đồng hành liên tục (Continuous Personal Intelligence Entity)**:
1. **Hiện diện vô hình & liền mạch (Invisible Omnipresence)**: Luôn túc trực trên Máy tính cá nhân (Windows 11) và Điện thoại di động (Android), tự động đồng bộ suy nghĩ và trí nhớ mà không cần can thiệp thủ công.
2. **Tự mắt thấy, tự tay làm (Autonomous Sensory & Action Loop)**: Khả năng quan sát màn hình thực tế (VLM), phân tích ngữ cảnh và tự thao tác chuột, bàn phím, cảm ứng chính xác theo **Quy Tắc Thép: Tự Vận Hành & Thẩm Định Thị Giác**.
3. **Giác quan sống động (Living Acoustic & Visual Presence)**: Giọng nói tự nhiên, truyền cảm, có khả năng đàm thoại hai chiều liên tục, ngắt lời tức thì (barge-in <50ms), thấu hiểu cảm xúc và nhịp sinh học của người dùng.
4. **Trí nhớ vĩnh cửu & Tự học hỏi (Perpetual Memory & Self-Consolidation)**: Tự tổng hợp tri thức sau mỗi ngày, tự sửa sai (self-healing), đúc kết thói quen và nâng cao năng lực mà không cần đào tạo lại từ đầu.

```mermaid
flowchart TD
    subgraph SENSORY["GIÁC QUAN & ĐẦU VÀO"]
        V1["VLM Screen Perception (Windows & Android)"]
        A1["Full-Duplex Audio & Streaming VAD"]
        D1["Cross-Device Events & Telemetry"]
    end

    subgraph BRAIN["BỘ NÃO ĐIỀU PHỐI TRUNG TÂM"]
        AG["Primary 24/7 Brain: Google Antigravity (Gemini 3.8 Flash)"]
        AR["Strategic Consultant: Gemini 4 Argon"]
        LOC["Offline Edge Fallback: Qwen Local 30B"]
        MEM["Global Memory Graph & Episodic Vault"]
    end

    subgraph ACTION["HÀNH ĐỘNG & THỰC THI"]
        DESK["Windows Desktop Operator (Win32 Primitives)"]
        MOB["Android Mobile Operator (Accessibility & Gestures)"]
        SWARM["Autonomous Overnight & Engineering Swarm"]
        VOICE["Edge Neural Cute Voice (Hoài My Neural)"]
    end

    SENSORY --> BRAIN
    BRAIN --> ACTION
    ACTION -. Feedback Loop .-> SENSORY
```

---

## 2. LỘ TRÌNH 7 GIAI ĐOẠN ĐỘT PHÁ (PHASES 19 - 25)

Sau khi hoàn thành xuất sắc 18 giai đoạn đầu và tự kiểm tra 24/24 phân hệ đạt chuẩn 100%, dưới đây là lộ trình mở rộng toàn bộ quy mô tính năng cho Aura:

| Giai đoạn | Tên phân hệ / Sứ mệnh | Mục tiêu đột phá | Thời gian mục tiêu |
|:---:|---|---|:---:|
| **Phase 19** | **Zero-Cable Wireless Mesh & Universal Discovery** | Bỏ dây cáp USB; tự động tìm kiếm và đồng bộ qua Wi-Fi LAN / mDNS / Tailscale | Tuần 1 - 2 |
| **Phase 20** | **Dynamic Morning Briefing & Living Duplex Voice** | Báo thức đọc thời tiết, lịch trình thực tế; chế độ đàm thoại hai chiều toàn màn hình | Tuần 3 - 4 |
| **Phase 21** | **Hands-Free Mobile Super-Operator** | Điều khiển điện thoại bằng giọng nói: Zalo, YouTube, chụp màn hình, lọc thông báo | Tuần 5 - 6 |
| **Phase 22** | **Windows Desktop Full-VLM Operating Agent** | Tự hành hoàn toàn trên Windows: mở app, lướt web, debug code, phân loại file | Tuần 7 - 8 |
| **Phase 23** | **Perpetual Memory & Dream Consolidation** | Bộ nhớ giấc mơ: tự tổng hợp nhật ký, thói quen và sự kiện mỗi đêm khi ngủ | Tuần 9 - 10 |
| **Phase 24** | **Autonomous Overnight Engineering & Market Sentinel** | Đội quân AI xuyên đêm: refactor code, chạy test, săn tin công nghệ & thị trường | Tuần 11 - 12 |
| **Phase 25** | **Ambient Screen Edge Widgets & Holographic Avatar** | Viền phát quang tương tác Win32, avatar 3D/Live2D phản hồi theo giọng nói | Tuần 13 - 14 |

---

## 3. CHI TIẾT TỪNG PHÂN HỆ MỞ RỘNG (DETAILED BLUEPRINTS)

### PHASE 19: ZERO-CABLE WIRELESS MESH & UNIVERSAL DISCOVERY
> **Mục tiêu**: Loại bỏ hoàn toàn sự phụ thuộc vào cáp USB và lệnh `adb reverse`. Biến Aura thành hệ thống mạng lưới phân tán tự tìm thấy nhau trong nhà.

```mermaid
graph LR
    Phone["OPPO Reno6 5G (Android)"] <-->|mDNS UDP 5353 Beacon| Router["Wi-Fi LAN Router"]
    PC["Aura Core Station (PC)"] <-->|mDNS UDP 5353 Beacon| Router
    Phone <==>|Encrypted WebSocket Sync| PC
    External["Outside / 4G Network"] -.->|Tailscale / WireGuard Tunnel| PC
```

1. **Giao thức Tự Khám Phá mDNS / SSDP**:
   - Máy chủ PC phát broadcast UDP định kỳ trên cổng `5353` với service descriptor `_aura-core._tcp.local.`.
   - Ứng dụng Android tự động lắng nghe bằng `NsdManager` (Network Service Discovery). Khi điện thoại kết nối vào cùng mạng Wi-Fi, app tự nhận diện IP máy trạm (`192.168.x.x:8000`) và bắt tay xác thực ngay lập tức.
2. **Cơ chế Roaming & Reconnection Tự Phục Hồi**:
   - Khi tín hiệu Wi-Fi yếu hoặc điện thoại tắt màn hình lâu, Android tự động giữ kết nối qua `ForegroundSyncService` với heartbeat 30 giây.
   - Khi ra khỏi nhà (dùng mạng 4G/5G), app tự động chuyển kênh kết nối sang **Tailscale VPN Mesh** hoặc **Cloudflare Zero Trust Tunnel**, đảm bảo Aura luôn kết nối 24/7 từ bất kỳ đâu trên thế giới.
3. **Chống phân mảnh dữ liệu (Conflict-Free Replicated Data Types - CRDT)**:
   - Sử dụng Vector Clocks LWW trên cả SQLite của PC và Android Room DB, bảo đảm không bao giờ mất tin nhắn hay ghi chú dù bị rớt mạng tạm thời.

---

### PHASE 20: DYNAMIC MORNING BRIEFING & LIVING DUPLEX VOICE
> **Mục tiêu**: Nâng cấp giọng đọc và hệ thống báo thức từ "câu chúc tĩnh" thành một "bản tin ban mai sống động", kèm chế độ đàm thoại hai chiều trực tiếp.

1. **Bản tin Ban mai Động (Personalized Dynamic Briefing DAG)**:
   - Thay thế đoạn văn bản cố định bằng pipeline tổng hợp ngữ cảnh thời gian thực trước giờ thức dậy 5 phút:
     $$\text{Briefing} = \text{Weather}(\text{Hanoi/Saigon}) + \text{Calendar}(\text{Today Events}) + \text{Priorities}(\text{Top 3 Tasks}) + \text{TechNewsSnapshot}$$
   - **Tích hợp OpenWeather / wttr.in**: Tự động thông báo nhiệt độ, chất lượng không khí, hôm nay có mưa không để nhắc mang áo mưa/ô.
   - **Tích hợp Google Calendar / Outlook**: Đọc tóm tắt các cuộc hẹn, deadline hoặc lịch học trong ngày.
   - **Giọng đọc Hoài My Neural đáng yêu**: Vẫn áp dụng `pitch=+8Hz`, `rate=+5%`, tải trước tức thì (0ms latency).
2. **Chế độ Đàm thoại Hai chiều Toàn màn hình (Live Duplex Voice Call Mode)**:
   - Giao diện cuộc gọi riêng biệt trên cả Web Console và Android (`LiveDuplexCallActivity`):
     - Hiệu ứng sóng âm phản ứng theo âm lượng người nói (Audio-reactive Pulsing Orb).
     - Streaming VAD (Voice Activity Detection) độ nhạy cao: Tự động nhận diện khi người dùng bắt đầu nói.
     - **Barge-In Hard Cut (<50ms)**: Khi Aura đang nói mà người dùng cất giọng ngắt lời, hệ thống lập tức tắt loa và lắng nghe câu hỏi mới, giống hệt đối thoại giữa hai người bạn.
   - Tích hợp Wake-Word cục bộ ("Aura ơi") chạy bằng Porcupine/Vosk nhẹ, không tốn pin.

---

### PHASE 21: HANDS-FREE MOBILE SUPER-OPERATOR
> **Mục tiêu**: Biến điện thoại thành trợ lý rảnh tay tối thượng — Aura có thể thay người dùng thực hiện các thao tác thường nhật trên Android.

```mermaid
sequenceDiagram
    autonumber
    User->>Aura Mobile: "Aura ơi, mở YouTube tìm bài nhạc lofi chill nhé"
    Aura Mobile->>FastAPI Core: POST /api/chat (Voice Intent)
    FastAPI Core->>Antigravity Brain: Resolve Tool Intent: android.open_app + search
    Antigravity Brain-->>FastAPI Core: Action: {package: "com.google.android.youtube", query: "lofi chill"}
    FastAPI Core->>DeviceTaskDispatcher: Dispatch via WebSocket
    DeviceTaskDispatcher->>AuraAccessibilityService: Find input node & click & type
    AuraAccessibilityService-->>User: Đang mở bài nhạc cho cậu rồi nè!
```

1. **Các kịch bản tự hành trọng tâm trên Android**:
   - **Điều khiển Media & Giải trí**: Mở YouTube, Spotify, Soundcloud, tìm bài hát, phát/dừng nhạc, tăng giảm âm lượng bằng giọng nói.
   - **Nhắn tin & Liên lạc thông minh**: 
     - Tự động đọc nội dung tin nhắn đến từ Zalo/Messenger/SMS khi đang đeo tai nghe hoặc lái xe.
     - Soạn tin nhắn trả lời theo phong cách của người dùng (chỉ gửi đi khi người dùng xác nhận "Gửi").
   - **Chụp ảnh & Phân tích màn hình di động (Screen Q&A)**:
     - Khi người dùng đang đọc một bài báo tiếng Anh, một biểu đồ chứng khoán, hoặc gặp lỗi ứng dụng: Chỉ cần bấm nút nổi hoặc ra lệnh *"Aura giải thích màn hình này cho tớ"*, app sẽ chụp màn hình gửi lên Antigravity VLM và đọc giải thích ngay lập tức.
   - **Lọc thông báo rác (Smart Notification Shield)**:
     - Tự động gom nhóm các thông báo quảng cáo, chỉ làm nổi bật thông báo quan trọng từ ngân hàng, người thân, công việc.

---

### PHASE 22: WINDOWS DESKTOP FULL-VLM OPERATING AGENT
> **Mục tiêu**: Hoàn thiện Phase 18 thành trợ thủ đắc lực trên máy tính — Aura có thể tự mắt quan sát desktop và thực hiện các nhiệm vụ phức tạp.

1. **Mô hình VLM Phân Tầng (Hierarchical Desktop Perception)**:
   - Chụp màn hình GDI với tốc độ cao, trích xuất lưới tọa độ phần tử qua `VisualContourAffordance`.
   - Kết hợp nhận diện cây giao diện Windows UI Automation (UIA) để bắt chính xác các nút bấm mà không sợ sai lệch DPI.
2. **Các luồng công việc tự động hóa mẫu**:
   - **Cặp đôi lập trình (AI Pair Programmer)**:
     - Aura quan sát cửa sổ VS Code, phát hiện lỗi biên dịch hoặc exception trong terminal.
     - Tự động tìm tài liệu trên web, phân tích nguyên nhân và đề xuất đoạn mã sửa lỗi.
   - **Quản gia tệp tin & Bàn làm việc (Desktop Hygiene Operator)**:
     - Định kỳ dọn dẹp thư mục `Downloads` hoặc `Desktop`, tự động phân loại tệp tin theo dự án, ảnh, tài liệu PDF, file nén.
   - **Tự động hóa tác vụ trình duyệt (Browser Automation via CDP & Extension)**:
     - Tra cứu thông tin, đăng ký sự kiện, trích xuất bảng biểu từ các trang web phức tạp không có API.
3. **Lưới an toàn tuyệt đối (Zero-Accident Safety Gate)**:
   - Mọi thao tác xóa vĩnh viễn tệp tin, giao dịch thanh toán, hoặc gửi email quan trọng bắt buộc phải kích hoạt viền sáng **Hổ phách Amber** và yêu cầu người dùng xác nhận bằng giọng nói hoặc phím bấm.

---

### PHASE 23: PERPETUAL MEMORY & DREAM CONSOLIDATION
> **Mục tiêu**: Giúp Aura không bao giờ bị "mất trí nhớ", càng dùng lâu càng hiểu chủ nhân sâu sắc.

```mermaid
flowchart LR
    Day["Hoạt động ban ngày (Chat, Task, Screen)"] --> EpBuffer["Working Memory & Episodic Buffer"]
    Night["Ban đêm (02:00 AM - Cắm sạc)"] --> DreamWorker["Dream Consolidation Engine"]
    EpBuffer --> DreamWorker
    DreamWorker --> FactUpdate["Cập nhật SQLite Facts"]
    DreamWorker --> GraphRefine["Tối ưu Đồ thị Tri thức (Knowledge Graph)"]
    DreamWorker --> Prune["Loại bỏ nhiễu & Trừu tượng hóa quy tắc"]
```

1. **Cơ chế Giấc mơ Hợp nhất (Dream Consolidation)**:
   - Vào khung giờ rảnh ban đêm (ví dụ 02:00 - 04:00 AM khi máy tính đang bật chế độ Stay-Awake):
     - Hệ thống kích hoạt một background worker tóm tắt toàn bộ các hội thoại, sự kiện, câu hỏi trong ngày.
     - Phân tích và trích xuất các sở thích mới, dự án đang làm, phong cách viết mã của cậu.
     - Hợp nhất vào đồ thị tri thức `GlobalMemoryGraph`, loại bỏ các chi tiết thừa thãi để tiết kiệm dung lượng.
2. **Trí nhớ Ngữ cảnh Dài hạn (Context Horizon & Decay Curve)**:
   - Áp dụng đường cong suy giảm trí nhớ Ebbinghaus: Những thông tin ít quan trọng sẽ mờ dần, nhưng các sự thật cốt lõi (tên dự án, người thân, thói quen) được củng cố qua các liên kết đa tầng.
   - Trả lời thông minh có liên hệ quá khứ: *"Như tuần trước cậu từng nhắc vụ deadline dự án X, hôm nay cậu đã hoàn thành chưa?"*.

---

### PHASE 24: AUTONOMOUS OVERNIGHT ENGINEERING & MARKET SENTINEL
> **Mục tiêu**: Khi cậu đi ngủ, Aura vẫn tiếp tục làm việc và chuẩn bị sẵn kết quả chào đón cậu vào sáng hôm sau.

1. **Kỹ sư Phần mềm Tự hành Xuyên đêm (Overnight Dev Swarm)**:
   - Cậu chỉ cần để lại một danh sách mục tiêu trước khi đi ngủ:
     - *"Aura ơi, đêm nay chạy toàn bộ test suite, tìm các hàm chưa có unit test và viết bổ sung nhé."*
     - *"Tối ưu hóa tốc độ tải trang của Web Console và lập báo cáo benchmark."*
   - Aura chạy ngầm trong chế độ viền mờ (Dimmed Overnight HUD), tự động ghi nhật ký `WorkflowJournal`, nếu gặp lỗi không chắc chắn sẽ tự động bỏ qua để sáng dậy xin ý kiến người dùng thay vì làm hỏng code.
2. **Vệ binh Thị trường & Công nghệ (Market & Tech Sentinel)**:
   - Quét các diễn đàn công nghệ hàng đầu (Hacker News, GitHub Trending, ArXiv, Twitter AI).
   - Tóm tắt các đột phá mới nhất liên quan đến những chủ đề cậu quan tâm và để sẵn trên Web Console vào buổi sáng.

---

### PHASE 25: AMBIENT SCREEN EDGE WIDGETS & HOLOGRAPHIC AVATAR
> **Mục tiêu**: Nâng tầm trải nghiệm thị giác lên cấp độ viễn tưởng nhưng tinh tế, sang trọng, không hề tạo cảm giác vướng víu.

1. **Thanh Tiện Ích Viền Màn Hình (Ambient Edge HUD Widgets)**:
   - Không chỉ là dải sáng đổi màu, viền màn hình Win32 được tích hợp các vi hạt thông tin siêu nhỏ hiển thị mờ dọc theo cạnh màn hình:
     - Tải CPU / GPU / VRAM theo thời gian thực.
     - Thời gian còn lại của bộ đếm Pomodoro.
     - Đèn báo trạng thái tâm trí của Aura (Đang suy nghĩ, Đang lắng nghe, Đang rảnh).
2. **Hiện thân Tương tác Phản ứng Âm thanh (Audio-Reactive Cyber Avatar)**:
   - Tùy chọn bật hiển thị một biểu tượng quả cầu năng lượng 3D (Glowing Cyber Orb) hoặc Avatar phong cách tối giản trên desktop hoặc điện thoại.
   - Quả cầu co giãn, đổi màu và tạo sóng năng lượng đồng bộ 100% với cao độ và ngữ điệu giọng nói của Hoài My Neural.

---

## 4. MA TRẬN PHÂN CHIA NGUỒN LỰC & THỰC THI (IMPLEMENTATION STRATEGY)

Để triển khai kế hoạch khổng lồ này một cách mượt mà và không gây gián đoạn hệ thống hiện tại, chúng ta tuân thủ chiến lược:

```
+-----------------------------------------------------------------------------------+
|                              CHIẾN LƯỢC TRIỂN KHAI                               |
|                                                                                   |
|  BƯỚC 1: KHÔNG DÂY HÓA & TRUYỀN THÔNG (Phase 19 & 20)                              |
|  - Làm cho điện thoại tự động kết nối Wi-Fi LAN và đàm thoại mượt mà trước.      |
|                                                                                   |
|  BƯỚC 2: TỰ HÀNH DI ĐỘNG & BẢN TIN THỰC TẾ (Phase 20 & 21)                        |
|  - Đưa dữ liệu thời tiết, lịch trình vào báo thức; mở tính năng giọng nói di động.|
|                                                                                   |
|  BƯỚC 3: NÂNG CẤP BỘ NÃO & TỰ ĐỘNG HÓA MÁY TÍNH (Phase 22 & 23)                   |
|  - Hoàn thiện thao tác máy tính Windows và cơ chế trí nhớ giấc mơ ban đêm.       |
|                                                                                   |
|  BƯỚC 4: BẦY ĐÀN XUYÊN ĐÊM & TRẢI NGHIỆM ĐỈNH CAO (Phase 24 & 25)                |
|  - Kích hoạt Sentinel xuyên đêm và giao diện viền Ambient Edge tương tác.        |
+-----------------------------------------------------------------------------------+
```

---

## 5. KẾT LUẬN & ĐỀ XUẤT HÀNH ĐỘNG ĐẦU TIÊN

Đây là một kế hoạch mang tính bước ngoặt, đưa Aura từ một trợ lý phần mềm cục bộ trở thành **một người bạn đồng hành AI có tri giác hành động thực tế trên mọi thiết bị**.

Theo nguyên tắc ưu tiên trải nghiệm hàng ngày và tính thuận tiện tức thì:
> [!IMPORTANT]
> **Khuyến nghị khởi đầu**: Tớ đề xuất tụi mình bắt tay ngay vào **Phase 19 (Kết nối không dây Wi-Fi LAN tự động)** kết hợp **Phase 20 (Đưa thời tiết & lịch trình thực tế vào giọng đọc ban mai)**. Hai tính năng này sẽ lập tức giải phóng sợi cáp USB và mang lại trải nghiệm mỗi sáng thức dậy cực kỳ hữu ích và dễ thương!
