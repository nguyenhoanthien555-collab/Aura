> Latest implementation and source-bound verification: [continuation report, 2026-11-03](AURA_MASTER_PLAN_CONTINUATION_2026_11_03.md). Earlier device/voice acceptance below does not certify the new APK.

# AURA — Implementation checkpoint, 2026-11-03

Đầu vào: `AURA_COMPREHENSIVE_PROJECT_REPORT_2026.md` và
`AURA_ULTIMATE_MASTER_PLAN_2026.md`. Nguồn được sửa: **D:/AURA**, branch
`feature/phase-17-omni-voice-world-model`.

**Chưa hoàn thành toàn bộ master plan.** Run này triển khai các phần dưới đây,
build APK và kiểm thử tích hợp. Những phần chưa có implementation đầy đủ được
ghi riêng với những phần đã có code nhưng chưa nghiệm thu trên thiết bị/tài khoản.
Không lấy bằng chứng thiết bị cũ làm nghiệm thu cho source mới.

## Phạm vi theo phase

| Phase | Đã triển khai hoặc tái sử dụng | Chưa hoàn tất / chưa nghiệm thu |
| --- | --- | --- |
| 19 — Wireless | Core mDNS tùy chọn; Android NSD scan; chọn máy chủ; không phát token qua beacon. Foreground sync có heartbeat, network reconnect, Android 15 timeout và WorkManager fallback. Giữ outbox/inbox bền vững, mutex và vector-clock sync hiện có; tách cursor theo server. Hai profile HTTPS xác thực cùng Core ID mới được roaming; token riêng theo endpoint. | Chưa triển khai Tailscale/Cloudflare account hoặc TLS cho LAN. Pairing máy chủ mới vẫn cần chọn và nhập token. Không tự chuyển credential sang IP trong beacon chưa tin cậy. Chưa có thử nghiệm LAN/VPN/Doze trên OPPO; không có bảo đảm kết nối 24/7. |
| 20 — Briefing/voice | Tổng hợp weather, AQI mô hình, calendar, top 3 companion goals, HN; source/status rõ ràng; cache theo ngày. Google/Outlook adapter dùng private access token. WorkManager prefetch trước báo thức 5 phút; cache audio có SHA-256, kiểm tra server/expiry. Native fullscreen call dùng stream có consent; web call, hard stop/cancel và orb theo audio. Wake phrase foreground qua on-device recognizer nếu thiết bị hỗ trợ. POST TTS tránh đưa nội dung riêng tư vào URL. | Chưa có Calendar account và refresh-token OAuth UX. Prefetch là best effort, không cam kết 0ms. Chưa có wake engine Vosk/Porcupine nền luôn bật, acoustic echo cancellation hay số đo barge-in <50ms. Probe Hoài My cuối trả NoAudioReceived; xem mục giọng nói. |
| 21 — Mobile | Tái sử dụng typed app/media/volume/screen tools và Accessibility dispatcher. Notification listener phân loại locally, chỉ giữ ID băm/priority có giới hạn; không lưu nội dung. SMS có consent mới cho từng nội dung/người nhận; bỏ qua stored grant/auto-approve đối với send_sms. Native call chỉ nhận đúng “Gửi”/“Hủy” sau preview; chat có preview cuộn và nút Gửi. Timeout/disconnect không duyệt. | Chưa có luồng đọc tin Zalo/Messenger khi đeo tai nghe/lái xe và draft-confirm-send riêng cho hai app đó. Chưa gửi SMS thật hay chạy YouTube/Spotify/screen Q&A với VLM trên điện thoại trong run này. Không coi parser/loopback test là bằng chứng gửi tin thật. |
| 22 — Desktop | Giữ ComputerUseRuntime, desktop sessions, VLM/UIA/native input, shared ToolExecutor, consent/UNKNOWN/reconciliation của Phase 18. Chạy hồi quy liên quan, giữ native-history và no-replay boundaries. HUD Win32 được thử trên cửa sổ do run sở hữu. | Không thêm executor hay khởi chạy business pilot. Chưa nghiệm thu các mục tiêu VS Code/browser/Downloads bằng live model trên source mới; chưa thêm lịch dọn file tự động hay recipe chuyên biệt cho các luồng này. |
| 23 — Dream memory | Digest bền vững theo ngày/fingerprint; nguồn user episodes và provenance; giữ nguyên episode gốc. Pending trước graph write, retry sau lỗi, kiểm tra graph write thành công. Liên kết SQL graph hiện có. Preference/project/plan đưa vào UserModel ở trạng thái tentative, có confidence/expiry, không ghi đè fact đã xác nhận. Scheduler 02–04h khi idle; giữ recency decay hiện có. | Digest có giới hạn dữ liệu và tổng hợp trích đoạn; chưa phải học toàn bộ hội thoại bằng semantic model hay self-healing tự viết luật. Chưa có soak test nhiều đêm, điều kiện máy cắm sạc hoặc đánh giá chất lượng recall dài hạn. |
| 24 — Overnight/sentinel | Recipe test+coverage/lint+test/benchmark dùng named command đã cấu hình, dependency rõ, budget hữu hạn, mỗi bước một attempt, tạo ở PAUSED. Đi qua TaskRuntime/ToolExecutor hiện có. Console chuẩn bị recipe rồi dùng lịch batch cũ. Sentinel lưu snapshot HN/GitHub recent AI repos/arXiv, mỗi nguồn có status và link; Console xem snapshot. | Chưa có swarm tự viết unit test, refactor hay tối ưu code độc lập. Không bật lại raw model executable planning đã bị vô hiệu hóa. Chưa chạy một job engineering qua đêm trên repo thực hoặc full-night soak. GitHub recent repos không được quảng bá là GitHub Trending; chưa có Twitter/market feed cá nhân hóa. |
| 25 — Ambient | Optional CPU/GPU/VRAM HUD trên ScreenEdgeOverlay hiện có; thiếu dữ liệu trả null/n-a. Pomodoro theo monotonic clock phía Core; web countdown. Orb và avatar 3D hiện có nhận amplitude thật từ browser analyser. Native call có RMS orb. Overlay create/show/widget/close smoke thành công. | Chưa đo pitch/prosody sync 100%, pin/hiệu năng/khả năng đọc HUD trên các DPI. Native orb dùng RMS nhận diện, không có bộ phân tích pitch giọng Hoài My. Ambient mặc định tắt; chưa có nghiệm thu toàn ngày trên desktop. |

## Kiểm thử và bằng chứng

| Kiểm tra | Kết quả | Bằng chứng |
| --- | --- | --- |
| Nhóm Python cuối cho chức năng mới + server/tools/overnight/consent | **279 passed** | [JUnit](../artifacts/masterplan_focused_final_junit.xml), [log](../artifacts/masterplan_focused_final.log) |
| Python typed semantics, Android capabilities, named commands | **200 passed** | [JUnit](../artifacts/masterplan_related_final_junit.xml) |
| Android `testDebugUnitTest assembleDebug` | **567 tests, 0 failures/errors/skips; build successful** | [summary](../artifacts/masterplan_android_unit_summary.json), [build log](../artifacts/masterplan_android_final_build.log) |
| Browser độc lập, viewport 1280 và 390 | **26 checks passed** | [JSON](../artifacts/masterplan_browser.json), [390px screenshot](../artifacts/masterplan_browser_390.png) |
| Android 15 emulator riêng | Cài APK, mở call từ chat, kiểm tra 6 điều kiện UI, kết thúc về chat | [JSON](../artifacts/masterplan_android_emulator.json), [call screenshot](../artifacts/masterplan_android_call_final.png) |
| Win32 overlay do run sở hữu | Create/show/update/close thành công; không inject OS input | [JSON](../artifacts/masterplan_overlay_native_smoke.json) |
| APK secret regression scan | Không tìm thấy hai credential mặc định cũ trong APK mới | [JSON + APK SHA-256](../artifacts/masterplan_apk_credential_scan.json) |
| Public-source probe | Open-Meteo weather/AQI và 5 HN titles có dữ liệu; Calendar not_configured | [JSON](../artifacts/masterplan_public_sources_live.json) |

Emulator `aura-masterplan-smoke-20261102` là AVD tạo riêng cho QA. Đã dừng sau
kiểm tra; không sửa/xóa AVD có sẵn. Không có physical Android được kết nối.
Browser dùng fixture server và Chrome profile riêng, không dùng model hoặc micro
thật. Test named commands chạy process nhỏ trong pytest temp directory, xác nhận
thứ tự, chờ consent từng bước và không replay sau khi tạo runtime mới; không phải
nghiệm thu một job engineering thực.

### Hồi quy rộng chưa xanh

Lần chạy rộng trước những sửa đổi cuối: **4902 passed, 23 failed, 4 skipped,
10 deselected**, 22 phút. Nhóm Windows backend vật lý và integration mặc định
không thuộc lần chạy này. [JUnit](../artifacts/masterplan_final_junit.xml).

Trong 23 failures, 21 trùng lỗi đã tái hiện trên snapshot trước run sau khi sửa
fixture cũ. Các nhóm còn tồn tại: character consistency, diagnostics chain label,
account rate-limit failover, hai interruption contracts, sáu synthesis tests,
chín legacy raw-plan tests và một migration test. Không bật lại raw executable
planning để làm xanh những tests đã lỗi thời. Bằng chứng counterfactual:
[baseline failures](../artifacts/masterplan_baseline_all_failures.json).

Hai failure còn lại về native-history và timing đã pass khi chạy riêng trên
source cuối: [2 passed](../artifacts/masterplan_context_sensitive_rerun_junit.xml).
Điều đó chưa chứng minh nguyên nhân failure trong full suite. Không ghi full
suite là xanh và không gắn kết quả full suite cũ với toàn bộ source cuối.

### Giọng nói: chưa nghiệm thu end-to-end

Giữ cả kết quả thất bại lẫn thành công. Probe trực tiếp trước đó có audio tiếng
Việt 11,664/22,032 bytes; probe POST cuối trả **500/NoAudioReceived**, và probe
trực tiếp cuối với Hoài My cũng lỗi trong khi Aria tiếng Anh có 11,520 bytes.
Chưa xác định nguyên nhân và chưa đo loa thật/barge-in/echo:
[probe trước](../artifacts/masterplan_voice_unicode_probe.json),
[POST cuối](../artifacts/masterplan_voice_endpoint_final_live.json),
[so sánh voice cuối](../artifacts/masterplan_edge_final_probe.json).

Android giữ fallback TextToSpeech của thiết bị khi cloud speech lỗi. Fallback
phụ thuộc engine/ngôn ngữ đã có trên thiết bị. Web hiển thị lỗi voice và giữ
nội dung trả lời. Đây không phải bằng chứng giọng Hoài My hoạt động ổn định.

## Artifact và cấu hình

APK: [app-debug.apk](../android/app/build/outputs/apk/debug/app-debug.apk).
SHA-256: `649c66f01dd5d93975070c30698560c03ccbddd1a874b541252ad37b0f593f47`.
Đây là debug build, không phải bản phát hành production.

Các biến cấu hình mới dùng prefix `AURA_SERVER_`; cần restart server để áp dụng:

| Biến | Mặc định / cách dùng |
| --- | --- |
| `DISCOVERY_ENABLED`, `DISCOVERY_ADDRESS` | false / rỗng; optional dependency trong `requirements-lan.txt`; chỉ quảng bá khi server có auth và địa chỉ IPv4 LAN hợp lệ |
| `BRIEFING_CITY`, `BRIEFING_TIMEZONE` | rỗng / Asia/Ho_Chi_Minh; không tự đoán thành phố người dùng |
| `BRIEFING_NEWS_ENABLED` | true |
| `CALENDAR_PROVIDER`, `CALENDAR_ID`, `CALENDAR_ACCESS_TOKEN` | none / primary / rỗng; provider google hoặc outlook, access token chỉ trong private environment |
| `DREAM_ENABLED`, `SENTINEL_ENABLED` | true; có thể tắt tác vụ nền bằng false |
| `AMBIENT_ENABLED` | false; bật để có native HUD |

Ví dụ tên đầy đủ: `AURA_SERVER_BRIEFING_CITY`. Bảng không chứa credential thật.
Không đổi provider/model hiện có và không ghi token tài khoản vào APK. Phát hiện
hai credential cũ hardcode trong SettingsStore và loại bỏ khỏi source; encrypted
preferences trên thiết bị đã cài trước đó được giữ nguyên. Không tự revoke phiên
đăng nhập, thay token production hay mở public endpoint.

Trên Android: Connection có scan LAN, profile HTTPS fallback đã kiểm tra cùng
Core ID, và nút bật/tắt foreground sync. Notifications có lối mở quyền OS cho
listener. Chat có nút Gọi Aura. Alarm tự lên lịch prefetch cho alarm được đặt.
Console có Bản tin/Tin công nghệ/Gọi Aura/Pomodoro và recipe ở Tasks Overnight.

Không tự cấu hình command dự án tùy ý: recipe chỉ chạy các tên `project_tests`,
`project_coverage`, `project_lint`, `project_benchmark` đã khai báo trong
`tools.commands`. Task mới được chuẩn bị ở PAUSED và dùng batch/consent hiện có.

## Bảo toàn workspace và phần còn mở

Giữ nguyên các thay đổi có trước, không reset/clean/commit repository, không chạy
dọn Downloads/Desktop, không gửi tin nhắn thật. Có baseline source ngoài repo
trước sửa; artifact [source delta](../artifacts/masterplan_source_delta.json)
chỉ chứa path/hash, không chứa secret hoặc nội dung diff cũ. Runtime data không
thuộc source baseline nên không được gán là source mới của run.
Hash source/fixtures cuối và APK được ghi trong
[verification manifest](../artifacts/masterplan_verification_manifest.json).

CodeGraph status lỗi legacy schema `no such column: status`; không rebuild index.
Đã dùng explore/node hiện có để điều hướng source. Persistent checkpoint ở
`.Codex/master-plan-run.md` giữ các yêu cầu còn mở.

Việc còn lại gồm cả implementation (Zalo/Messenger, background wake, autonomous
test authoring/refactor, workflow recipes) và nghiệm thu phụ thuộc môi trường
(VPN/TLS, Calendar account, giọng Hoài My, physical latency, live VLM desktop,
nhiều đêm vận hành). Vì thế báo cáo này là checkpoint có bằng chứng, không phải
chứng nhận hoàn thành 7/7 phase hay 100% toàn bộ master plan.
