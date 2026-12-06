# AURA — báo cáo triển khai tiếp nối, 2026-11-03

Nguồn làm việc: **D:/AURA**, branch `feature/phase-17-omni-voice-world-model`.
Đầu vào là báo cáo comprehensive và master plan do chủ dự án chỉ định. Run này
tiếp tục checkpoint trước, giữ các thay đổi sẵn có và không reset repository.

**Python diện rộng đã xanh: 4.979 passed, 4 skipped, 10 deselected.**
Phần kiểm thử thiết bị/tài khoản ngoài chưa đủ để nghiệm thu toàn bộ master plan.
Không dùng các bằng chứng OPPO cũ để chứng nhận APK mới. Các khả năng có giới hạn
hoặc cần bật quyền được ghi rõ dưới đây.

## Phạm vi đã triển khai

| Phase | Code hiện tại | Giới hạn nghiệm thu |
| --- | --- | --- |
| 19 — Wireless | Core mDNS tùy chọn, Android NSD, pairing, token riêng theo endpoint, HTTPS roaming giữa hai endpoint đã xác minh cùng Core ID; foreground heartbeat, network reconnect, WorkManager và durable sync hiện có. | Máy chủ mới cần pairing. Chưa có account VPN/TLS deployment hay thử LAN/4G/Doze trên điện thoại thật. Không bảo đảm kết nối 24/7. |
| 20 — Voice/briefing | Weather/AQI/calendar/priorities/news có source/status; prefetch trước báo thức; private POST TTS. Thêm Vosk Việt đóng gói, microphone foreground service bật bằng thao tác người dùng, cửa sổ nghe hữu hạn, ưu tiên nhường mic cho giao diện foreground. AEC/NS chỉ bật khi phần cứng hỗ trợ. Google/Outlook có PKCE loopback connector và refresh token mã hóa. | Vosk đã chạy native offline trên emulator; chưa đo độ chính xác nhận tên gọi, pin, echo hay barge-in dưới 50ms trên máy thật. Hoài My hiện lỗi từ dịch vụ ngoài. Prefetch là best effort. Chưa có tài khoản calendar thật được cấp quyền. |
| 21 — Mobile | Notification content mặc định tắt, cần quyền OS và opt-in. Draft/send qua RemoteInput cho package Zalo/Messenger/SMS được hỗ trợ; ràng buộc đúng người nhận, nội dung, revision và fingerprint; gửi một lần, không retry khi kết quả chưa rõ. Đã kiểm tra PendingIntent/RemoteInput native bằng ứng dụng fixture không có mạng. Đọc tin bằng giọng Việt offline qua tai nghe ngoài, phát muted đến khi xác nhận route. Đọc khi khóa máy là opt-in riêng. | Fixture không phải Zalo thật; chưa gửi tin thật hay kiểm tra từng phiên bản app. `submitted` không xác nhận người nhận bên ngoài đã nhận tin. Chưa thử tai nghe/Bluetooth/âm thanh vật lý. TTS offline phải có sẵn trên thiết bị. |
| 22 — Desktop | Recipe quan sát lỗi lập trình, nghiên cứu browser và file hygiene dùng DesktopSession hiện có. Preview phân loại tệp; apply/restore bằng exclusive Windows rename, không ghi đè/xóa, có undo manifest. Có thể chuẩn bị task để xếp lịch qua bộ điều phối hiện tại. Model ảnh Antigravity đã qua probe ảnh tổng hợp thật. | Recipe là mục tiêu có hướng dẫn cho runtime hiện có. Chưa nghiệm thu đủ các tác vụ VS Code/browser/Downloads bằng input và postcondition thực trên desktop cho source mới. Probe ảnh không chứng minh điều khiển desktop hoàn tất. Không dọn tệp của chủ dự án trong run này. |
| 23 — Memory | Digest theo ngày/fingerprint/provenance, graph retry và tentative UserModel hiện có. Thêm semantic selector từ hội thoại người dùng: chỉ chấp nhận trích đoạn nguyên văn gắn source ID; không nhận executable plans. Batch được cache bền vững, không xóa nguồn; ưu tiên/plans có confidence và hạn dùng. Tác vụ đêm mặc định chỉ chạy khi nguồn điện phù hợp và người dùng đã idle. | Semantic mode phải opt-in. Tối đa 400 tin/ngày và 2.000 ký tự/tin; báo `truncated` khi vượt giới hạn. Không gọi đây là ghi nhớ toàn bộ không giới hạn hoặc hiểu đúng mọi sở thích. Chưa có thử nghiệm nhiều đêm với dữ liệu người dùng thật. |
| 24 — Engineering/sentinel | Model tạo source-data JSON trong danh sách tệp cho phép; host kiểm tra scope/hash, hiển thị bản vá, sao lưu trước khi ghi; pytest/coverage/benchmark dùng named commands. Live scratch job với model thật đã tạo test, áp dụng sau duyệt, chạy pytest và không replay sau restart. HN/GitHub recent AI/arXiv và X read-only tùy chọn lưu snapshot có link nguồn. | Apply và lệnh kiểm tra vẫn cần review của TaskRuntime; không tuyên bố tự sửa mã không cần duyệt suốt đêm. Chưa chạy soak qua đêm thật. X mặc định tắt, cần bearer và quyền API của chủ tài khoản. GitHub là recent AI repositories, không giả danh Trending. |
| 25 — Ambient/avatar | HUD/Pomodoro/CPU và GPU/VRAM tùy khả dụng. Browser orb/3D avatar nhận RMS và ước lượng pitch từ PCM đang phát, ngừng khi đóng call; kiểm tra silence/220Hz/440Hz và render thực. | Ước lượng fundamental không phải đồng bộ ngữ điệu chính xác 100%. Không suy ra độ trễ âm thanh vật lý hay hiệu năng GPU điện thoại từ kiểm tra browser. |

## Các ranh giới thực thi

- Mọi đường inference Antigravity chạy trong thư mục tạm riêng, không tự duyệt
  command/write/browser/MCP. Text inference không được đọc file. Image inference
  chỉ cho phép đọc những ảnh inline do caller cung cấp trong thư mục tạm đó.
  Tool calls trả về là đề xuất để Aura ToolExecutor kiểm tra và thực thi.
- Không chấp nhận executable plan thô từ model vào TaskRuntime. Các test runtime
  cũ được chuyển sang fixture do test host tự khai báo; test từ chối raw model
  plan vẫn kiểm tra không gọi model và không lưu task trước khi từ chối.
- CLI stream hiện được buffer thành một phản hồi qua iterator. Prompt lớn đi
  qua NDJSON stdin để không vượt giới hạn command line Windows.
- Công việc chuẩn bị chưa bắt đầu đếm ngân sách. Deadline được lưu một lần ở
  lần dispatch đầu tiên và không được kéo dài bởi resume/restart. Các lệnh xác
  minh engineering phải có working directory đúng project root đã chọn.
- Notification draft chỉ giữ trong RAM và hết hạn. Nếu chủ động đọc nội dung
  qua Core, task history/InvocationLedger hiện có có thể lưu kết quả; UI có nói rõ.
- Không coi timeout, mất kết nối, notification gửi được vào PendingIntent hay
  model tự nói “xong” là bằng chứng hoàn tất hành động bên ngoài.

## Bằng chứng hiện có

| Kiểm tra | Kết quả / artifact |
| --- | --- |
| Python diện rộng | 4.979 passed, 4 skipped, 10 deselected, 804,08 giây: [JUnit](../artifacts/continuation_full_verified_junit.xml), [log](../artifacts/continuation_full_verified_regression.log). Chạy `pytest -q -k 'not TestTheWindowsBackend'`; integration theo cấu hình pytest mặc định không chạy. |
| Android unit | 579 passed, không failure: [verification](../artifacts/continuation_android_verified.json). |
| Android native offline | 2 passed trên emulator API35 ở airplane mode: [log](../artifacts/continuation_wake_native.log). Load Vosk thật, decode silence, bật/nhường/tắt microphone service. |
| Android native RemoteInput | 1 passed: [JSON](../artifacts/notification_remoteinput_native.json), [log](../artifacts/notification_remoteinput_native.log). Receiver của fixture nhận đúng body một lần; replay và quyền content bị thu hồi đều bị chặn. Không có tin nhắn bên ngoài. Fixture được gỡ và emulator do script sở hữu được tắt sau kiểm tra. |
| QA ownership guard | 2 passed bổ sung sau full-suite: [JUnit](../artifacts/notification_qa_ownership_junit.xml). Cổng trỏ sang AVD khác phải bị từ chối trước thao tác tiếp theo. Không cộng hai test này vào số full-suite 4.979 ở trên. |
| Browser | 42 checks tại 1280/390px: [JSON](../artifacts/masterplan_browser.json). Gồm form chuẩn bị task không tự schedule, nội dung/link an toàn và avatar render theo audio features. |
| Live engineering | [JSON](../artifacts/engineering_live_acceptance.json): model thật, dự án scratch riêng, exact patch/command review, pytest thật, restart không replay. Lượt cuối 97,15 giây. |
| Live isolated image inference | [JSON](../artifacts/antigravity_isolated_image_probe.json): đọc đúng marker trong ảnh tổng hợp, chỉ đề xuất tool report; không dispatch input. |
| Desktop model connection | [probe](../artifacts/phase18_live_acceptance.json): Antigravity qua probe native image/tool của DesktopConnection, không phải các positive desktop trials. |
| Large-prompt inference | [JSON](../artifacts/antigravity_stdin_live.json): prompt qua NDJSON stdin, 9,27 giây, không host actions. |
| Live CLI permission canary | [JSON](../artifacts/antigravity_normal_path_canary.json): model thật báo bị chặn, file canary riêng không được tạo; áp dụng trên đường generate thông thường của source mới. |
| Core integration | 133 passed ở checkpoint: [JUnit](../artifacts/continuation_core_junit.xml). Đây là nhóm chọn lọc, không thay thế full-suite. |
| Capability isolation | Reproducer đỏ rồi sửa fixture: [regression](../artifacts/capability_isolation_regression.log). Snapshot/restore cả capabilities, permission checks/grants và health callbacks giữa các test. |
| APK credential scan | [JSON](../artifacts/continuation_apk_credential_scan.json): không tìm thấy hai credential mặc định cũ trong APK mới; không công bố giá trị cũ. |
| Hoài My/Nam Minh | [probe](../artifacts/continuation_live_tts.json): cả hai lỗi `NoAudioReceived`; Aria tiếng Anh trả audio. Không thay giọng Việt bằng tiếng Anh một cách im lặng. |

Lượt diện rộng trước đó có 6 failure do capability/health state rò giữa các test;
đã giữ [kết quả lỗi](../artifacts/continuation_full_junit.xml), thêm reproducer và
chạy lại toàn bộ sau khi sửa fixture. Không mở lại quyền thực thi model plan để
làm xanh suite. Bốn bài skipped có lý do môi trường: điều kiện Python 3.14,
quyền tạo symlink Windows, đường uptime fallback không được chọn khi có psutil,
và DPI thread đã ở chế độ per-monitor. Mười bài deselected thuộc
`TestTheWindowsBackend`, không phải các test lỗi bị loại tùy ý.

Manifest và hash source: [verification manifest](../artifacts/continuation_verification_manifest.json).
Thay đổi so với hai baseline riêng: [source delta](../artifacts/continuation_source_delta.json),
chỉ tên file/hash, không xuất nội dung credential lịch sử. Không có source file
nào của hai baseline bị xóa trong phạm vi manifest. Run giữ nguyên config quyền
của chủ dự án; preset bên dưới là ví dụ để chủ dự án chọn phạm vi, không tự bật
quyền đọc/ghi toàn bộ D:/AURA cho model.

### Sự cố dọn emulator

Sau khi helper QA đã kết thúc, cổng 5580 được một AVD khác sử dụng lại. Agent đã
gửi nhầm lệnh dừng tới phiên `aura-gate-a-api35` ở cổng này. Sau đó xác minh AVD
`aura-gate-a-api35` đã chạy lại tại 5554 và `sys.boot_completed=1`; không khởi tạo
thêm phiên hoặc gửi tiếp lệnh dừng. Không khẳng định giữ nguyên trạng thái tạm
của phiên bị dừng. Đã thêm kiểm tra lại danh tính AVD trước mỗi thao tác của
helper và hai test hồi quy. [Biên bản](../artifacts/continuation_emulator_cleanup_incident.json).

## Cấu hình và sử dụng

APK debug: [app-debug.apk](../android/app/build/outputs/apk/debug/app-debug.apk).
SHA-256: `135d4afdfad795ec74a03b3fdc0d98ad73d4e02eb6a661f14dfe868b888c0763`.
Dung lượng: 91.019.160 bytes; bao gồm Vosk Việt và thư viện native. Đây là debug build.

Mở phần thông báo trong app để cấp Notification Listener, bật content opt-in
nếu cần, rồi bật riêng đọc tin qua tai nghe hoặc wake offline. Wake không tự
khởi động sau boot. Cài giọng tiếng Việt offline trong TTS của hệ điều hành để
dùng readout; thiếu giọng thì dừng và báo trạng thái. Nhận tên “Aura” phụ thuộc
model; có hỗ trợ biến thể phát âm “âu ra ơi”, chưa có số đo accuracy thực tế.

Calendar cần một desktop OAuth client do chủ tài khoản đăng ký. Đặt các biến
trong môi trường hoặc `.env` riêng, không đưa token vào APK/repository:

```text
AURA_SERVER_CALENDAR_PROVIDER=google
AURA_SERVER_CALENDAR_CLIENT_ID=<desktop-client-id>
AURA_SERVER_CALENDAR_CLIENT_SECRET=<nếu provider yêu cầu>
AURA_SECRET_KEY=<khóa mã hóa local ổn định>
```

Chạy `.\.venv\Scripts\python.exe scripts/connect_calendar.py` từ D:/AURA,
đăng nhập trong browser, rồi restart Core đang chạy để nạp thông tin mới.
Đổi provider sang `outlook` cho Microsoft. Token xoay vòng được lưu trong
CredentialStore mã hóa hiện có, không được trả về Console.

Engineering được bật theo writable roots và named commands của chủ dự án,
không tự mở quyền toàn bộ filesystem. Có [preset ví dụ](masterplan-project-tools.example.yaml)
chỉ cho phép sửa `tests/`; cần merge phần tương ứng vào cấu hình hiện tại.
Console → overnight → form engineering: chọn source/destination/mục tiêu,
chuẩn bị task PAUSED, rồi chọn task vào batch. Khi có đề xuất, đọc bản vá và
duyệt riêng thao tác apply/lệnh test. `optimize` cần `project_benchmark` đã cấu
hình; không tự chế benchmark để báo hoàn tất.

File hygiene cần các tool `desktop.plan_file_organization`,
`desktop.apply_file_organization`, `desktop.restore_file_organization` trong
allowlist, cùng root đọc/ghi cho đúng thư mục cần sắp xếp. Chọn thư mục tệp cá
nhân dự định tổ chức; không dùng thư mục source dự án làm Downloads. Apply lưu
manifest `.aura-hygiene/<id>.json`, restore từ đúng manifest và từ chối nếu đã
có tệp mới trùng tên hoặc bytes bị sửa.

Các tùy chọn mới khác được liệt kê trong [.env.example](../.env.example):
semantic dream mặc định tắt; AC gate mặc định bật; X mặc định tắt và không gọi
API nếu chưa có opt-in/bearer. Không thay đổi account, mua API hay triển khai
VPN cho chủ dự án trong run này.

## Tham chiếu kỹ thuật

Luồng Android dựa trên [RemoteInput](https://developer.android.com/reference/android/app/RemoteInput),
[MediaPlayer](https://developer.android.com/reference/android/media/MediaPlayer),
[TTS](https://developer.android.com/reference/android/speech/tts/TextToSpeech) và
[hạn chế khởi động foreground service](https://developer.android.com/develop/background-work/services/fgs/restrictions-bg-start).

Model Việt từ [Vosk official](https://alphacephei.com/vosk/models), archive SHA-256
`efe5c8494212110471a79befc48c79da679e5b1fc52a4ffb500222ff86d622e5`;
thư viện theo [Android demo upstream](https://github.com/alphacep/vosk-android-demo/blob/master/app/build.gradle),
có NOTICE và Apache-2.0 license trong assets.

OAuth đối chiếu [Google](https://developers.google.com/identity/protocols/oauth2/native-app)
và [Microsoft](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow).
CLI đối chiếu [permissions](https://antigravity.google/docs/permissions?tab=cli)
và [headless/NDJSON](https://antigravity.google/docs/cli/headless/).
X adapter theo [sample chính thức](https://github.com/xdevplatform/samples/blob/main/python/posts/search_recent.py).
Lỗi TTS tương tự có báo cáo upstream [#473](https://github.com/rany2/edge-tts/issues/473)
và [#512](https://github.com/rany2/edge-tts/issues/512); đây là đối chiếu triệu chứng,
không chứng minh nguyên nhân duy nhất của lỗi trên máy này.
