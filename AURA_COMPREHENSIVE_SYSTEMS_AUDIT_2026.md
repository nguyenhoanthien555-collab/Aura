# Báo Cáo Kiểm Toán Toàn Diện Hệ Thống Aura (Aura Comprehensive Systems Audit 2026)
**Dự án:** AURA (Autonomous Universal Relational Assistant)  
**Nhánh:** `feature/aura-identity`  
**Ngày kiểm toán:** 03/10/2026  
**Phương pháp:** Kiểm toán mã nguồn tĩnh chuyên sâu kết hợp đối chiếu kiến trúc thực tế (Static Code Analysis, Architecture Invariant Verification, Edge-Case & Concurrency Review).  
**Quy tắc thực hiện:** Báo cáo thuần túy — Tuyệt đối không thay đổi mã nguồn trong đợt kiểm toán này (`Working tree clean`).

---

## TỔNG QUAN TÌNH TRẠNG HỆ THỐNG (EXECUTIVE SUMMARY)

Hệ thống Aura đã trải qua quá trình phát triển vượt bậc với kiến trúc 3 nút (Tri-Node Topology): Máy chủ Cloud trên Render.com, Thiết bị di động đồng hành Android (OPPO Reno6 5G - CPH2251), và Máy trạm phát triển MSI Katana 15. Hệ thống đã thành công trong việc thiết lập Phone Egress Relay Tunnel cho ChatGPT Web (GPT-5.6 Luna 🌙), HUD cyberpunk vát góc (Cut-Corner), hệ thống vector Compose độc bản, và khả năng đồng bộ bền vững qua SQLite WAL.

Tuy nhiên, đợt kiểm toán chuyên sâu đối kháng trên toàn bộ kho mã nguồn (`server/`, `brain/`, `tools/`, `memory/`, `daemon/`, `android/`) đã phát hiện **36 lỗi tiềm ẩn và điểm nghẽn kiến trúc** trải dài từ mức độ Thấp (Low) đến Nghiêm trọng (Critical). Các lỗi này nếu không được xử lý sẽ dẫn đến:
1. **Lỗi đứt gãy luồng gọi công cụ Turn-2**: Render datacenter IP bị Cloudflare chặn HTTP 403 rồi làm kiệt quệ quota Gemini 429.
2. **Ngừng chuỗi Fallback sớm**: Nhận diện nhầm `ACCOUNT_LIMIT` của 1 provider làm ngắt toàn bộ chuỗi dự phòng sang Groq, Mistral, OpenRouter.
3. **Phản xạ nhầm tin nhắn người dùng thành câu trả lời của AI**: DOM selector trong WebView Bridge nhận diện nhầm thẻ `<article>` của chính người dùng thành phản hồi của trợ lý.
4. **Rò rỉ bộ nhớ & luồng native trên Android**: Rò rỉ `AccessibilityNodeInfo` làm sập Accessibility Service, rò rỉ `ViewModelStore` trên `FloatingChatService`.
5. **Mất vĩnh viễn báo thức lặp**: Tắt báo thức từ thanh thông báo không tính toán lại lịch tiếp theo.
6. **Lộ lọt bí mật & token phiên**: Token phiên ChatGPT và khóa API thật còn lưu trong mã nguồn và `.env`.

---

## BẢNG PHÂN BỔ MỨC ĐỘ NGHIÊM TRỌNG (SEVERITY MATRIX)

| Mức độ | Số lượng | Tác động chính |
|---|:---:|---|
| 🔴 **CRITICAL** | **7** | Bế tắc Turn-2 Egress 403/429, Ngắt chuỗi Fallback sớm, DOM Turn-2 echo user message, Rò rỉ Accessibility IPC Buffer, Mất báo thức lặp, Rò rỉ ViewModelStore floating, Lộ secrets trong code & git |
| 🟠 **HIGH** | **14** | Rò rỉ EventBus listener, Nuốt lỗi 429 tạo bão request, Treo WebView coroutine, Zombie JS interval, Rò rỉ Audio Focus, Vòng lặp rảnh tay tắt ngấm vì silence, Poller mất tính lũy kế, Khởi động crash Keystore, Thiếu PRAGMA foreign keys, Task worker daemon rỗng, Race condition Proactive notification, Lỗi xưng hô "anh/em" |
| 🟡 **MEDIUM** | **10** | Trôi đại từ "anh/em" qua validator, Lỗi cuộn LazyColumn giật lag, Nuốt rollback database session, Trôi task routing trong fallback, Rò rỉ cache audio, Hardcoded Calendar ID, Báo sai trạng thái timeout tool, Schema dict bỏ qua validate, Trả về detached ORM instance, Egress duplicate chunk |
| 🔵 **LOW / POTENTIAL** | **5** | Null pointer trên tablet Wi-Fi, Lỗi biên ngày báo thức (1-7 vs 0-6), Broadcast pin vô hiệu trong manifest, Hardcoded giọng tiếng Trung cho TTS, Khởi tạo bảng phân mảnh |
| **TỔNG CỘNG** | **36** | **Toàn bộ hệ sinh thái Aura** |

---

# CHI TIẾT CÁC PHÁT HIỆN KIỂM TOÁN

---

## PHẦN 1: MỨC ĐỘ NGUY HIỂM CAO NHẤT (🔴 CRITICAL SEVERITY)

### 1.1. Lỗi Bế Tắc Turn-2 Egress: Gọi Tool Làm Tràn Sang IP Datacenter Render Gây 403 Cloudflare & 429 Cascade
- **Vị trí:** `brain/conversation.py:790` & `server/routes/ws_chat.py:389`
- **Cơ chế lỗi (Root Cause):**
  Khi người dùng kích hoạt ChatGPT Web qua Phone Egress Relay Tunnel, Turn 1 được gửi từ điện thoại (IP dân cư sạch). Khi mô hình sinh ra một lệnh gọi công cụ (ví dụ: `android.get_device_health`), máy chủ thực thi công cụ thành công.
  Tuy nhiên, tại `ConversationManager._resolve_tools()`:
  ```python
  text = self._generate(
      self._compose(turn, tool_results=results, offer_tools=offer),
      TaskClass.TOOL_PLANNING if offer else turn.task,
  )
  ```
  Hàm `self._generate()` gọi trực tiếp `self.llm.generate()`. `self.llm` trên máy chủ Render là `FallbackProvider` chạy tại datacenter. Khi máy chủ tự gửi request sang `chatgpt.com`, Cloudflare WAF lập tức chặn bằng **HTTP 403 Forbidden**. Sau đó, máy chủ kích hoạt fallback sang Gemini (vốn đã hết 20 req/ngày quota) trả về **HTTP 429**, kéo theo sập toàn bộ chuỗi fallback. Turn 2 giải thích kết quả tool hoàn toàn không được gửi ngược lại điện thoại để chạy qua Egress Relay!
- **Hệ quả (Impact):** Cứ mỗi khi Aura cần dùng bất kỳ tool nào (đo pin, bật đèn pin, kiểm tra bộ nhớ), lượt chat lập tức bị lỗi sập kết nối hoặc rơi vào vòng lặp 429, không thể trả lời người dùng.
- **Giải pháp kiến trúc (Architecture Fix):**
  Trong `_resolve_tools`, truyền ngữ cảnh `context=turn.context`. Khi phát hiện cờ `has_chatgpt_egress` hoặc khi đang chạy trong phiên WebSocket Egress, Turn 2 giải thích tool phải được gửi ngược lại WebSocket client thông qua frame `chatgpt_egress_request` để điện thoại giải mã tiếp qua IP dân cư, thay vì gọi `self.llm` cục bộ trên Render.

---

### 1.2. Hủy Bỏ Sớm Chuỗi Fallback Khi Gặp Giới Hạn Tài Khoản Nhà Cung Cấp (`ACCOUNT_LIMIT`)
- **Vị trí:** `brain/providers/fallback.py:148-150, 198, 288, 322`
- **Cơ chế lỗi (Root Cause):**
  Trong `FallbackProvider`:
  ```python
  if category == ACCOUNT_LIMIT:
      logger.warning("Account-level quota exhaustion detected; stopping provider failover immediately.")
      break
  ```
  Khi Gemini hết hạn mức miễn phí trong ngày, hệ thống phân loại thành `ACCOUNT_LIMIT`. Lệnh `break` lập tức thoát khỏi vòng lặp thử nhà cung cấp, chấm dứt hoàn toàn việc thử các nhà cung cấp độc lập tiếp theo trong chuỗi (`groq`, `mistral`, `openrouter`).
- **Hệ quả (Impact):** Mất hoàn toàn ý nghĩa của một chuỗi Failover đa nhà cung cấp. Chỉ cần Gemini hết quota là toàn bộ server báo lỗi 429 và từ chối phục vụ, dù Groq và OpenRouter vẫn hoạt động bình thường.
- **Giải pháp kiến trúc (Architecture Fix):**
  Thay thế `break` bằng `continue` sau khi ghi nhận cooldown cho provider đó. Provider hết quota tài khoản chỉ bị đóng băng riêng nó, chuỗi phải tiếp tục chuyển sang provider kế tiếp.

---

### 1.3. Trùng Lặp Thẻ DOM Turn-2 Trong WebView Bridge Khiến Lời Nhắc Của User Bị Dội Ngược Lại Thành Lời Trợ Lý
- **Vị trí:** `android/app/src/main/java/com/aura/companion/data/remote/ChatGPTWebViewBridge.kt:253-295`
- **Cơ chế lỗi (Root Cause):**
  Trong JavaScript bridge:
  ```javascript
  const priorArticles = document.querySelectorAll('article, [data-message-author-role="assistant"]');
  const targetIdx = priorArticles.length;
  ```
  Trên giao diện Web của ChatGPT, cả tin nhắn của người dùng lẫn trợ lý đều nằm trong thẻ `<article>`. Khi Turn 2 bắt đầu, câu hỏi của người dùng được gõ vào và nút gửi được bấm. ChatGPT lập tức render thẻ `<article>` cho câu hỏi của user, làm tăng độ dài của `priorArticles`.
  Vòng lặp lấy `currentArticles[targetIdx]` sẽ trỏ đúng vào **thẻ câu hỏi của user**, đọc `innerText` của nó và bắn ngược về Kotlin qua `sendChunk()`. Đồng thời do trợ lý chưa kịp sinh chữ và nút gửi đang tạm xuất hiện lại, bridge tưởng quá trình đã xong và gọi `sendDone()`.
- **Hệ quả (Impact):** Khi chat đến lượt thứ 2 trong cùng phiên WebView, Aura "nhại" lại đúng câu hỏi của user rồi dừng lại, không sinh ra câu trả lời thực tế.
- **Giải pháp kiến trúc (Architecture Fix):**
  Thu hẹp bộ chọn DOM chỉ nhắm vào vai trò trợ lý: `document.querySelectorAll('[data-message-author-role="assistant"]')`. Đếm số lượng tin nhắn của assistant trước khi gửi (`priorAssistantCount`) và chỉ theo dõi phần tử assistant thứ `priorAssistantCount`.

---

### 1.4. Rò Rỉ Vùng Nhớ Native IPC `AccessibilityNodeInfo` Gây Tràn Bộ Đệm Hệ Thống
- **Vị trí:** `android/app/src/main/java/com/aura/companion/accessibility/AccessibilityNodeSerializer.kt:59-63`
- **Cơ chế lỗi (Root Cause):**
  Trong hàm duyệt cây giao diện:
  ```kotlin
  for (i in 0 until node.childCount) {
      val child = node.getChild(i)
      walk(child)
  }
  ```
  Mỗi lệnh `node.getChild(i)` phân bổ một đối tượng `AccessibilityNodeInfo` qua Binder IPC từ tiến trình `system_server`. Đối tượng `child` không bao giờ được gọi `.recycle()`. Với các ứng dụng có cây giao diện lớn (200-400 nodes), mỗi bước quét màn hình rò rỉ hàng trăm handle native.
- **Hệ quả (Impact):** Sau vài lần agent tự động thao tác, bộ nhớ đệm Binder của Android bị cạn kiệt, ném ra lỗi `IllegalStateException: Cannot perform action on recycled or unsealed node` hoặc `DeadObjectException`, khiến dịch vụ Accessibility bị hệ điều hành tắt ép.
- **Giải pháp kiến trúc (Architecture Fix):**
  Bọc duyệt đệ quy và gọi `child.recycle()` trong khối `finally` ngay sau khi đã duyệt xong node con.

---

### 1.5. Mất Vĩnh Viễn Báo Thức Lặp Lại Khi Tắt Từ Thông Báo Màn Hình Khóa
- **Vị trí:** `android/app/src/main/java/com/aura/companion/alarm/receiver/AuraAlarmReceiver.kt:49-53, 37-41`
- **Cơ chế lỗi (Root Cause):**
  Lôgic tính toán ngày lặp tiếp theo chỉ được viết trong `AuraAlarmActivity.handleStopAlarm()`. Khi báo thức kêu, notification hiển thị 2 nút: "Báo lại" và "Tắt báo thức".
  Nếu người dùng bấm "Tắt báo thức" trực tiếp trên Notification:
  ```kotlin
  ACTION_DISMISS -> {
      val alarmId = intent.getStringExtra(EXTRA_ALARM_ID) ?: ""
      dismissNotification(context, alarmId)
  }
  ```
  Receiver chỉ hủy notification mà **hoàn toàn không gọi đặt lại lịch tiếp theo**.
- **Hệ quả (Impact):** Báo thức lặp hàng ngày (ví dụ: 7:00 sáng mỗi ngày) sẽ biến mất vĩnh viễn sau ngày đầu tiên nếu người dùng bấm tắt trên thanh thông báo.
- **Giải pháp kiến trúc (Architecture Fix):**
  Trong nhánh `ACTION_DISMISS` và `ACTION_TRIGGER` của `AuraAlarmReceiver`, kiểm tra `alarm.repeatDays`. Nếu danh sách lặp không rỗng, tự động tính mốc thời gian của ngày kế tiếp và gọi `AlarmScheduler.schedule(alarm)`.

---

### 1.6. Rò Rỉ Nghiêm Trọng Bộ Nhớ & Luồng Chạy Ngầm Do Quên Gọi `ViewModelStore.clear()` Trên Floating Service
- **Vị trí:** `android/app/src/main/java/com/aura/companion/floating/FloatingChatService.kt:69, 164, 294-313`
- **Cơ chế lỗi (Root Cause):**
  `FloatingChatService` tự triển khai `ViewModelStoreOwner` với `private val store = ViewModelStore()`. Trong đó khởi tạo `ChatViewModel`.
  Khi bong bóng chat bị đóng hoặc kéo vào thùng rác, `onDestroy()` chỉ hủy view của WindowManager nhưng **không bao giờ gọi `store.clear()`**.
- **Hệ quả (Impact):** Phương thức `ChatViewModel.onCleared()` không bao giờ được kích hoạt. Toàn bộ coroutine trong `viewModelScope` (vòng lặp thu thập cài đặt, quan sát transcript, kết nối WebSocket, bộ nghe microphone) tiếp tục chạy ngầm vô tận, neo giữ toàn bộ `Service Context` và gây rò rỉ RAM nghiêm trọng.
- **Giải pháp kiến trúc (Architecture Fix):**
  Trong `FloatingChatService.onDestroy()`, bắt buộc gọi `store.clear()` trước khi gọi `super.onDestroy()`.

---

### 1.7. Lộ Lọt Toàn Bộ Bí Mật Sản Xuất Trong Mã Nguồn Và Git Tracking
- **Vị trí:** `.env:1, 7, 9` & `android/app/src/main/java/com/aura/companion/data/settings/SettingsStore.kt:231-236, 131`
- **Cơ chế lỗi (Root Cause):**
  1. File `.env` chứa API Key thật của Google Gemini, token xác thực server và cookie phiên thật của ChatGPT (`__Secure-next-auth.session-token`) đang nằm trong git tracking.
  2. Trong `SettingsStore.kt`, token phiên dài hơn 1000 ký tự được hardcode làm giá trị mặc định. Khi người dùng gọi hàm `clear()` để xóa dữ liệu đăng nhập, hàm `read()` lại tự động lấy giá trị mặc định hardcode gán lại.
- **Hệ quả (Impact):** Nguy cơ rò rỉ tài khoản khi public repo; người dùng không thể đăng xuất hoặc đổi tài khoản vì token cũ luôn tự hồi sinh.
- **Giải pháp kiến trúc (Architecture Fix):**
  Gỡ bỏ `.env` khỏi git cache (`git rm --cached .env`), đưa vào `.gitignore`, thu hồi (revoke) key cũ. Xóa bỏ hằng số token hardcode trong `SettingsStore.kt`, trả về chuỗi rỗng khi chưa cấu hình.

---

## PHẦN 2: MỨC ĐỘ RỦI RO CAO (🟠 HIGH SEVERITY)

### 2.1. Rò Rỉ Đăng Ký Lắng Nghe Sự Kiện Trên WebSocket Chat (`AgentInterruptedEvent`)
- **Vị trí:** `server/routes/ws_chat.py:248, 616-619`
- **Cơ chế lỗi:** Khi có kết nối chat stream, server đăng ký:
  `runtime.bus.subscribe(AgentInterruptedEvent, on_interrupt)`.
  Tuy nhiên, trong khối `finally:` dọn dẹp, chỉ có `chat.reaction` và `StreamFinishedEvent` được hủy đăng ký (`unsubscribe`). Sự kiện `AgentInterruptedEvent` bị bỏ quên hoàn toàn.
- **Hệ quả:** Mỗi tin nhắn gửi qua WebSocket để lại một hàm closure `on_interrupt` trong bus sự kiện toàn cục. Sau nhiều ngày hoạt động, hàng ngàn listener tích tụ làm tràn bộ nhớ và làm chậm tiến trình xử lý ngắt.
- **Khắc phục:** Thêm `runtime.bus.unsubscribe(AgentInterruptedEvent, on_interrupt)` vào khối `finally:`.

---

### 2.2. Xử Lý `WebSocketDisconnect` Nhầm Vào Khối Ngoại Lệ Tổng Quát Gây Lỗi Kép
- **Vị trí:** `server/routes/ws_chat.py:567-647`
- **Cơ chế lỗi:** `WebSocketDisconnect` kế thừa từ `Exception`. Khi client ngắt kết nối (ví dụ: người dùng đóng app), khối `except Exception as exc:` ở dòng 567 bắt được lỗi, phân loại nó thành lỗi hệ thống `stream_failed`, rồi cố gửi frame JSON báo lỗi vào một socket đã đóng. Lệnh gửi thứ hai văng tiếp lỗi `RuntimeError: Cannot call "send" once a close message has been sent`.
- **Hệ quả:** Ghi log lỗi giả liên tục, làm ô nhiễm hệ thống giám sát trên Render.
- **Khắc phục:** Đặt `except WebSocketDisconnect:` trước khối `except Exception as exc:` và thoát hàm ngay lập tức (`return`).

---

### 2.3. Lệch Pha Đánh Chỉ Số Chunk Khi Egress Gặp Lỗi Giữa Chừng
- **Vị trí:** `server/routes/ws_chat.py:421-426`
- **Cơ chế lỗi:** Khi Phone Egress Relay đang truyền dở một số chunk (chỉ số 0, 1, 2...), nếu kết nối bị đứt, server bắt ngoại lệ và kích hoạt fallback sang LLM nội bộ:
  ```python
  delivered_fragments.clear()
  produced_fragments.clear()
  chunk_index = 0
  ```
  Server bắt đầu stream từ chunk 0 của mô hình dự phòng. Tuy nhiên, client Android đã render các chunk ban đầu của ChatGPT. Client nhận tiếp chunk 0 của Gemini mà không có tín hiệu xóa màn hình.
- **Hệ quả:** Chữ của hai mô hình AI khác nhau bị trộn lẫn vào nhau trên giao diện người dùng, tạo ra phản hồi rác.
- **Khắc phục:** Nếu `chunk_index > 0` trước khi lỗi, server phải gửi một frame `{"type": "reset_buffer"}` xuống client trước khi stream dữ liệu của mô hình dự phòng.

---

### 2.4. Bão Yêu Cầu Nhân Ba Khi Bị Giới Hạn Tốc Độ (Rate Limit 429) Trong `ChatViewModel`
- **Vị trí:** `android/app/src/main/java/com/aura/companion/ui/chat/ChatViewModel.kt:665-676, 558`
- **Cơ chế lỗi:** Trước khi gửi tin nhắn, ViewModel chạy hàm `wantsDeviceAction()`. Hàm này gọi REST API `POST /api/chat`. Khi backend đang bị HTTP 429, hàm này nhận về `AuraError.RateLimited`, nhưng lại âm thầm nuốt lỗi và trả về `false`.
  ViewModel tưởng bình thường liền gọi tiếp `streamReply()` mở WebSocket (bị 429 lần 2). Khi WebSocket lỗi, nó lại nhảy vào `sendOverRest()` (bị 429 lần 3).
- **Hệ quả:** Mỗi lần nhấn gửi khi đang bị rate-limit, ứng dụng tấn công máy chủ dồn dập 3 lần liên tiếp, làm kéo dài thời gian phong tỏa quota.
- **Khắc phục:** Trong `wantsDeviceAction`, nếu gặp `RateLimited` hoặc `Unauthorized`, cập nhật ngay `_state.error` và dừng hẳn luồng gửi tin.

---

### 2.5. Vỡ Đại Từ Nhân Xưng Trong Xử Lý Lệnh Ngắt Khẩn Cấp ("Em/Anh" Thay Vì "Tớ/Cậu")
- **Vị trí:** `server/routes/ws_chat.py:442`, `server/routes/agent.py:689`, `server/runtime.py:634`
- **Cơ chế lỗi:** Cả 3 file đều chứa chuỗi thông báo phản hồi cứng:
  `"message": "Em đã dừng lại ngay lập tức theo lệnh của anh rồi!"`
- **Hệ quả:** Phá vỡ nguyên tắc nhân xưng cốt lõi của Aura: Bạn đồng hành tri kỷ xưng "tớ - cậu", tuyệt đối không dùng "anh - em" (nhầm sang quan hệ tình cảm) hoặc "tôi - bạn" (lạnh nhạt).
- **Khắc phục:** Thay đổi toàn bộ thành:
  `"message": "Tớ đã dừng lại ngay lập tức theo lệnh của cậu rồi!"`

---

### 2.6. Treo Coroutine Vô Hạn Định Trong Đánh Giá DOM WebView Bridge
- **Vị trí:** `android/app/src/main/java/com/aura/companion/data/remote/ChatGPTWebViewBridge.kt:194-328`
- **Cơ chế lỗi:** `streamConversation()` gọi `deferredResult.await()` mà không đặt timeout. Nếu Chromium bị crash tiến trình render (`onRenderProcessGone`), hoặc trang web ChatGPT bị treo do Turnstile, `deferredResult` không bao giờ được hoàn thành.
- **Hệ quả:** Coroutine treo vô hạn định, giữ kết nối OkHttp WebSocket mở cho đến khi server ngắt, giao diện app bị đơ ở trạng thái đang gửi.
- **Khắc phục:** Bọc `deferredResult.await()` trong `withTimeout(60_000L)` và cài đặt `WebViewClient.onRenderProcessGone` để báo lỗi ngay.

---

### 2.7. Zombie JavaScript Interval Tồn Tại Sau Khi Hủy Yêu Cầu
- **Vị trí:** `android/app/src/main/java/com/aura/companion/data/remote/ChatGPTWebViewBridge.kt:276-309`
- **Cơ chế lỗi:** Khi người dùng bấm nút Dừng (`cancelCurrentTurn()`), coroutine ở Kotlin bị hủy, nhưng hàm `setInterval(..., 80)` trong JavaScript của WebView vẫn tiếp tục chạy ngầm. Đối tượng `activeCallbacks` lại là biến toàn cục dùng chung.
- **Hệ quả:** Khi người dùng hỏi câu tiếp theo, interval cũ của câu trước vẫn bắn token rác vào câu mới, gây ô nhiễm văn bản.
- **Khắc phục:** Gán `turnId` duy nhất cho mỗi lượt, gọi `clearInterval` khi hủy và kiểm tra `turnId` trong bridge interface.

---

### 2.8. Tắt Ngấm Vòng Lặp Giọng Nói Rảnh Tay (Walkie-Talkie) Khi Gặp Khoảng Lặng
- **Vị trí:** `android/app/src/main/java/com/aura/companion/voice/AuraVoiceManager.kt:408-412` & `ChatViewModel.kt:1021-1045`
- **Cơ chế lỗi:** `ChatViewModel` thiết kế cơ chế: nếu nhận dạng giọng nói gặp timeout khoảng lặng (người dùng ngập ngừng), nó sẽ nhẹ nhàng kích hoạt lắng nghe lại. Tuy nhiên, trong `AuraVoiceManager.kt`:
  ```kotlin
  if (error != SpeechRecognizer.ERROR_NO_MATCH && error != SpeechRecognizer.ERROR_SPEECH_TIMEOUT) {
      onError(errorMsg)
  }
  ```
  Hai mã lỗi khoảng lặng bị nuốt hoàn toàn, không gọi `onError`. Do đó, `ChatViewModel` không nhận được sự kiện để kích hoạt lại.
- **Hệ quả:** Người dùng chỉ cần im lặng vài giây suy nghĩ là chế độ Walkie-Talkie tắt ngấm, microphone ngừng hoạt động dù trên màn hình vẫn hiện đang bật rảnh tay.
- **Khắc phục:** Gọi callback `onSilenceTimeout()` chuyên biệt để ViewModel chủ động kích hoạt lại bộ nghe.

---

### 2.9. Khởi Tạo Lại `DeviceInvocationPoller` Làm Mất Tính Lũy Kế (Idempotency)
- **Vị trí:** `android/app/src/main/java/com/aura/companion/accessibility/AuraAccessibilityService.kt:63-75` & `DeviceInvocationPoller.kt:39-44`
- **Cơ chế lỗi:** `completedReports` được lưu trong bộ nhớ RAM của instance `DeviceInvocationPoller`. Khi gặp lỗi mạng lúc gửi kết quả, vòng lặp giám sát trong `AuraAccessibilityService` bắt ngoại lệ và khởi tạo lại đối tượng `DeviceInvocationPoller` mới tinh.
- **Hệ quả:** Toàn bộ danh sách kết quả đã thực hiện bị xóa sạch. Khi server gửi lại yêu cầu cũ do chưa nhận được kết quả, poller sẽ thực thi lại hành động lần thứ hai (ví dụ: gửi 2 lần SMS, tạo 2 lịch trùng nhau).
- **Khắc phục:** Duy trì instance poller duy nhất hoặc lưu kết quả vào `InvocationLedger` bền vững trên SQLite.

---

### 2.10. Quên Xử Lý Vòng Đời `onUnbind` Giữ Lại Tham Chiếu Dịch Vụ Đã Chết
- **Vị trí:** `android/app/src/main/java/com/aura/companion/accessibility/AuraAccessibilityService.kt:58, 128-136`
- **Cơ chế lỗi:** Khi người dùng tắt quyền Trợ năng trong Cài đặt Android, hệ điều hành gọi `onUnbind()`. Dịch vụ không ghi đè hàm này, khiến biến `instance` (AtomicReference) vẫn trỏ vào đối tượng cũ.
- **Hệ quả:** `AuraAccessibilityService.isEnabled()` vẫn trả về `true`. Khi ViewModel gọi lấy app đang mở hoặc cây giao diện, hệ thống văng lỗi `IllegalStateException`.
- **Khắc phục:** Ghi đè `onUnbind()`, set `instance.set(null)` và hủy toàn bộ job coroutine.

---

### 2.11. Không Quản Lý Tranh Chấp Âm Thanh (`AudioManager.requestAudioFocus`)
- **Vị trí:** `android/app/src/main/java/com/aura/companion/voice/AuraVoiceManager.kt:180-334`
- **Cơ chế lỗi:** Cả phát âm qua `MediaPlayer` và `TextToSpeech` đều phát trực tiếp mà không xin quyền ưu tiên âm thanh từ hệ điều hành.
- **Hệ quả:** Aura nói đè lên nhạc Spotify/YouTube với âm lượng tối đa mà không làm giảm âm lượng (ducking) nhạc nền; khi có cuộc gọi đến, Aura vẫn tiếp tục đọc to ra loa ngoài.
- **Khắc phục:** Tích hợp `AudioFocusRequestCompat`, xin quyền `AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK` trước khi phát và trả quyền khi phát xong.

---

### 2.12. Báo Thức Màn Hình Khóa Bị Vô Hiệu Trên Android 13+ / 14+ Do Thiếu Quyền
- **Vị trí:** `android/app/src/main/java/com/aura/companion/alarm/receiver/AuraAlarmReceiver.kt:56-116` & `AndroidManifest.xml:12, 41`
- **Cơ chế lỗi:** Trên Android 13+, quyền thông báo `POST_NOTIFICATIONS` là quyền runtime. Trên Android 14+, tính năng mở màn hình khóa khi đang ngủ yêu cầu quyền `USE_FULL_SCREEN_INTENT`. Nếu chưa được cấp quyền thông báo, Android chặn hoàn toàn việc hiển thị Activity màn hình khóa từ BroadcastReceiver ngầm.
- **Hệ quả:** Báo thức có thể vẫn phát chuông ngầm nhưng màn hình tối đen, không hiển thị đồng hồ và nút tắt, người dùng không thể tắt chuông.
- **Khắc phục:** Kiểm tra và xin quyền `POST_NOTIFICATIONS` ngay tại giao diện Hub Báo thức.

---

### 2.13. Crash Ứng Dụng Trên Android 8+ Khi Bật Bong Bóng Chat Nổi
- **Vị trí:** `android/app/src/main/java/com/aura/companion/floating/FloatingChatService.kt:86-90`
- **Cơ chế lỗi:** Trong `onCreate()`, dịch vụ kiểm tra quyền vẽ lên màn hình khác (`canDrawOverlays`). Nếu thiếu quyền, nó ghi log và gọi ngay `stopSelf()`. Tuy nhiên, nếu dịch vụ được gọi bằng `startForegroundService()`, Android quy định bắt buộc phải gọi `startForeground()` trong vòng 5 giây. Gọi `stopSelf()` trước khi gọi `startForeground()` sẽ làm ứng dụng văng crash ngay lập tức (`ForegroundServiceDidNotStartInTimeException`).
- **Khắc phục:** Kiểm tra quyền `canDrawOverlays` tại nơi phát lệnh gọi trước khi khởi động Service.

---

### 2.14. Crash Khi Khởi Động Do Keystore Android Bị Hỏng
- **Vị trí:** `android/app/src/main/java/com/aura/companion/data/settings/SettingsStore.kt:35-48`
- **Cơ chế lỗi:** Lệnh gọi `EncryptedSharedPreferences.create()` không được bọc trong `try-catch`. Trên các dòng máy Samsung/Xiaomi khi cập nhật ROM hoặc đổi mật khẩu màn hình khóa, Android Keystore có thể bị vô hiệu hóa, ném ra `GeneralSecurityException`.
- **Hệ quả:** Ứng dụng bị crash lặp vô tận ngay khi vừa mở lên (Crash on launch loop), buộc người dùng phải xóa trắng toàn bộ dữ liệu ứng dụng.
- **Khắc phục:** Bọc trong khối `try-catch`. Nếu Keystore lỗi, tự động xóa file SharedPreferences cũ, tạo lại MasterKey mới và khởi tạo lại sạch sẽ.

---

## PHẦN 3: MỨC ĐỘ TRUNG BÌNH (🟡 MEDIUM SEVERITY)

### 3.1. Thiếu `PRAGMA foreign_keys = ON` Trong Cấu Hình SQLite
- **Vị trí:** `memory/sqlite.py:94-105`
- **Mô tả:** SQLite mặc định tắt ràng buộc khóa ngoại. Mặc dù trong code có định nghĩa `ForeignKey(..., ondelete="CASCADE")`, nhưng do thiếu pragma kích hoạt, các thao tác xóa node thực thể (`EntityNode`) không tự động xóa các mối quan hệ liên kết (`EntityRelation`), để lại dữ liệu rác mồ côi trong cơ sở dữ liệu đồ thị tri thức.
- **Khắc phục:** Bổ sung `cursor.execute("PRAGMA foreign_keys=ON")` trong hook kết nối.

---

### 3.2. Tiến Trình Chạy Ngầm Của Daemon Gọi Phương Thức Không Tồn Tại
- **Vị trí:** `daemon/supervisor.py:180-186`
- **Mô tả:** `AuraDaemon._step_task_worker` kiểm tra `hasattr(self.task_runtime, "run_all_ready_steps")` và `hasattr(self.task_runtime, "step")`. Cả hai phương thức này đều không tồn tại trên `TaskRuntime` (vốn dùng `resume_all_active` và `execute_compound_task_async`).
- **Hệ quả:** Tiến trình ngầm của daemon chạy qua mà không thực hiện công việc nào, các tác vụ bền vững (Durable Tasks) không được khôi phục định kỳ nếu không có sự kiện kích hoạt thủ công.
- **Khắc phục:** Đấu nối `self.task_runtime.resume_all_active(executor)` vào hàm tick của daemon.

---

### 3.3. Race Condition Gây Bắn Trùng Thông Báo Chủ Động (Proactive Notification)
- **Vị trí:** `proactive/engine.py:254-295`
- **Mô tả:** Hàm `tick()` của engine chủ động được gọi đồng thời từ 2 luồng: luồng daemon 24/7 và luồng HTTP poll từ điện thoại. Do không có khóa đồng bộ (`Lock`), cả 2 luồng có thể cùng đánh giá điều kiện chính sách thành công trước khi một luồng kịp ghi nhận `note_sent()`.
- **Hệ quả:** Người dùng thỉnh thoảng nhận được 2 thông báo đẩy giống hệt nhau cùng một giây.
- **Khắc phục:** Thêm `threading.RLock()` bảo vệ toàn bộ hàm `tick()`.

---

### 3.4. Quên Rollback Session Database Khi Có Lỗi Truy Vấn Lịch Sử Chat
- **Vị trí:** `server/routes/chat.py:161-197`
- **Mô tả:** `get_chat_history` mở session SQLAlchemy nhưng chỉ có `try ... finally: session.close()`. Nếu câu lệnh truy vấn gặp lỗi, session bị đóng mà không rollback, trả kết nối lỗi về connection pool SQLite, gây lỗi tiềm tàng cho các request sau.
- **Khắc phục:** Bổ sung `except Exception: session.rollback(); raise`.

---

### 3.5. `FallbackProvider` Đánh Rơi Định Tuyến Tác Vụ (`generate_for`)
- **Vị trí:** `brain/providers/fallback.py:57-329`
- **Mô tả:** `FallbackProvider` không cài đặt phương thức `generate_for()`. Khi bộ định tuyến router sử dụng fallback provider, các thông tin phân loại tác vụ (`TaskClass.TOOL_PLANNING`, `TaskClass.CODING`) và `context` bị bỏ rơi, hạ cấp xuống lệnh `generate(prompt)` thông thường.
- **Khắc phục:** Cài đặt hàm `generate_for` trong `FallbackProvider` để chuyển tiếp `task` và `context` xuống các provider con.

---

### 3.6. Bộ Kiểm Tra Danh Tính Bỏ Qua Sự Trôi Dạt Đại Từ "Anh/Em"
- **Vị trí:** `brain/persona_validator.py:115-121`
- **Mô tả:** Bảng `CORRECTABLE` chỉ kiểm tra các từ xưng hô suồng sã ("mày", "tao", "ông", "bà") mà không đưa "anh" và "em" vào danh sách cần nắn chỉnh về "cậu - tớ". Do đó, khi các mô hình LLM đám mây tự động xưng "em" gọi "anh", bộ kiểm tra cho qua mà không sửa đổi.
- **Khắc phục:** Bổ sung quy tắc nhận diện và thay thế "anh" thành người nghe và "em" thành bản thân khi phong cách đàm thoại là `CAU_TO`.

---

### 3.7. Giật Khung Hình & Xung Đột Cuộn Trên Giao Diện `ChatScreen` Khi Stream Token
- **Vị trí:** `android/app/src/main/java/com/aura/companion/ui/chat/ChatScreen.kt:83-90`
- **Mô tả:** `LaunchedEffect(state.messages.size, lastLen)` lắng nghe sự thay đổi độ dài chuỗi của tin nhắn cuối. Khi LLM stream (30-60 token/giây), `lastLen` tăng liên tục làm hàm này kích hoạt liên tục và gọi `scrollToItem()`, ép UI đo đạc và vẽ lại liên tục trên main thread.
- **Hệ quả:** Gây giật lag giao diện Compose và hao pin thiết bị.
- **Khắc phục:** Đặt cơ chế debounce (trì hoãn 100ms) hoặc gom cụm token trước khi cập nhật `state`.

---

### 3.8. Hardcode Mã Lịch (`CALENDAR_ID = 1`) Gây Thất Bại Trên Các Dòng Máy Android Khác Nhau
- **Vị trí:** `android/app/src/main/java/com/aura/companion/accessibility/DeviceTaskDispatcher.kt:287-297`
- **Mô tả:** Hàm tạo sự kiện lịch đặt cứng `CALENDAR_ID = 1`. Trên nhiều máy Samsung, Oppo hay Xiaomi, Lịch số 1 thường không tồn tại hoặc là lịch chỉ đọc (lịch ngày lễ). Lệnh insert trả về null nhưng code vẫn báo tạo sự kiện thành công.
- **Khắc phục:** Truy vấn bảng `CalendarContract.Calendars` để lấy ID của lịch chính có quyền ghi (`CAL_ACCESS_CONTRIBUTOR` trở lên).

---

### 3.9. Rò Rỉ Tệp Âm Thanh Tạm Khi Hủy Đọc Giọng Nói
- **Vị trí:** `android/app/src/main/java/com/aura/companion/voice/AuraVoiceManager.kt:254-278`
- **Mô tả:** Khi tải file MP3 từ Cloud TTS về bộ nhớ cache (`aura_tts_*.mp3`), nếu người dùng bấm ngắt hoặc gửi tin nhắn mới, coroutine tải bị hủy nhưng file tải dở hoặc file chưa kịp phát không được xóa, làm đầy dần bộ nhớ máy theo thời gian.
- **Khắc phục:** Thêm logic dọn dẹp file trong khối `finally` hoặc dọn dẹp thư mục cache khi khởi động.

---

### 3.10. Hardcode Giọng Nói Tiếng Trung Cho Bộ Tổng Hợp Giọng Nói Edge TTS
- **Vị trí:** `android/app/src/main/java/com/aura/companion/voice/AuraVoiceManager.kt:232`
- **Mô tả:** Khi gọi API tạo giọng nói đám mây, tham số giọng nói bị đặt cứng thành `voice=zh-CN-XiaoxiaoNeural` thay vì giọng tiếng Việt tự nhiên (`vi-VN-HoaiMyNeural` hoặc `vi-VN-NamMinhNeural`).
- **Hệ quả:** Nếu server không ép cấu hình ghi đè, Aura sẽ phát âm tiếng Việt bằng ngữ điệu tiếng Trung Quốc.
- **Khắc phục:** Đổi giá trị mặc định sang `vi-VN-HoaiMyNeural`.

---

## PHẦN 4: MỨC ĐỘ THẤP & TIỀM NĂNG (🔵 LOW & POTENTIAL RISKS)

### 4.1. Nguy Cơ `NullPointerException` Khi Đọc `SmsManager` Trên Thiết Bị Không Có Sim/Tablet
- **Vị trí:** `android/app/src/main/java/com/aura/companion/accessibility/DeviceTaskDispatcher.kt:209-223`
- **Mô tả:** `context.getSystemService(SmsManager::class.java)` có thể trả về `null` trên máy tính bảng hoặc thiết bị Wi-Fi. Việc gọi trực tiếp `.divideMessage()` không có kiểm tra null sẽ làm văng app.
- **Khắc phục:** Kiểm tra null và trả về thông báo lỗi thiết bị không hỗ trợ mạng di động.

---

### 4.2. Lệch Pha Đánh Số Ngày Trong Tuần Của Báo Thức (1-7 vs 0-6)
- **Vị trí:** `android/app/src/main/java/com/aura/companion/alarm/AlarmStore.kt:116-124`
- **Mô tả:** `dayMapping` quy ước 1 = Thứ Hai đến 7 = Chủ Nhật. Nếu có bên thứ ba hoặc công cụ ngoài gửi định dạng chuẩn POSIX/cron (0 = Chủ Nhật), giá trị 0 bị map thành `null` và báo thức không bao giờ được kích hoạt vào Chủ Nhật.
- **Khắc phục:** Chuẩn hóa cả giá trị 0 và 7 thành Chủ Nhật.

---

### 4.3. Đăng Ký Broadcast Receiver Pin Vô Hiệu Trong AndroidManifest
- **Vị trí:** `android/app/src/main/java/com/aura/companion/widget/AuraCyberWidgetProvider.kt:40-50` & `AndroidManifest.xml:187-192`
- **Mô tả:** Khai báo lắng nghe `android.intent.action.BATTERY_CHANGED` trong Manifest. Hệ điều hành Android không cho phép đăng ký nhận sự kiện pin này qua tệp tĩnh Manifest (chỉ được đăng ký động trong code). Khai báo này bị Android bỏ qua hoàn toàn.
- **Khắc phục:** Xóa bỏ bộ lọc pin tĩnh trong Manifest và dựa vào các sự kiện cắm sạc/rút sạc (`ACTION_POWER_CONNECTED`).

---

### 4.4. Trả Về Đối Tượng ORM Bị Tách Rời (Detached Instance) Sau Khi Đóng Session
- **Vị trí:** `memory/graph.py:101-109, 121`
- **Mô tả:** `EntityGraphStore.add_entity()` thực hiện đóng session `session.close()` ngay trước khi trả về biến `node`. Nếu bên ngoài cố gắng truy cập các quan hệ lazy-loading của `node`, SQLAlchemy sẽ văng lỗi `DetachedInstanceError`.
- **Khắc phục:** Trả về đối tượng dữ liệu thuần túy (dataclass hoặc dictionary) thay vì đối tượng SQLAlchemy ORM còn liên kết.

---

### 4.5. Khởi Tạo Bảng Cơ Sở Dữ Liệu Phân Mảnh
- **Vị trí:** `memory/sqlite.py:127-149`
- **Mô tả:** `init_database()` chỉ khởi tạo 2 bảng cổ điển (`messages`, `user_facts`). Các bảng hiện đại (`companion_records`, `entity_nodes`, `user_tool_consents`) chỉ được tạo khi module tương ứng được gọi lần đầu. Nếu một route API hoặc task nền truy vấn bảng trước khi module đó chạy, SQLite sẽ báo lỗi `no such table`.
- **Khắc phục:** Tập trung toàn bộ việc tạo bảng vào một hàm `init_all_tables()` chạy ngay khi khởi động máy chủ trong `server/runtime.py`.

---

# ĐỀ XUẤT LỘ TRÌNH KHẮC PHỤC (RECOMMENDED REMEDIATION ROADMAP)

Để đảm bảo an toàn tuyệt đối và không gây xáo trộn hệ thống đang chạy ổn định, việc khắc phục nên được chia thành 4 giai đoạn độc lập:

1. **Giai đoạn 1: Bảo Mật & Thông Tin Xác Thực (Secrets & Security)**
   - Rút toàn bộ secret thật ra khỏi `.env` và `SettingsStore.kt`, sinh lại token mới.
   - Sửa lỗi nạp đè token mặc định khi người dùng bấm xóa trong `SettingsStore.kt`.
   - Bọc chống crash Keystore Android.

2. **Giai đoạn 2: Cốt Lõi Trí Tuệ & Định Tuyến Egress (Brain & Routing Resilience)**
   - Khắc phục Turn-2 Tool Resolution: định tuyến tiếp tục qua Egress WebSocket thay vì gọi cục bộ trên Render.
   - Bỏ lệnh `break` khi gặp `ACCOUNT_LIMIT` trong `FallbackProvider`.
   - Sửa bộ chọn DOM trong `ChatGPTWebViewBridge.kt` chống dội ngược tin nhắn người dùng.

3. **Giai đoạn 3: Độ Ổn Định Nền Tảng Di Động (Android Client Stability & Lifecycle)**
   - Thêm `store.clear()` trong `FloatingChatService.onDestroy()` triệt tiêu rò rỉ RAM.
   - Thêm `child.recycle()` trong `AccessibilityNodeSerializer.kt` chống sập Binder IPC.
   - Đảm bảo báo thức lặp được lên lịch lại khi tắt từ thông báo.
   - Quản lý Audio Focus cho Voice Engine và sửa giọng đọc tiếng Việt.

4. **Giai đoạn 4: Danh Tính Đồng Hành & Tinh Chỉnh Hệ Thống (Persona & System Integrity)**
   - Sửa toàn bộ các chuỗi xưng hô "anh/em" thành "cậu/tớ".
   - Bổ sung `PRAGMA foreign_keys = ON` cho SQLite.
   - Khắc phục rò rỉ EventBus listener trong `ws_chat.py`.
