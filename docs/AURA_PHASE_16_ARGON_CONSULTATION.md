# AURA Phase 16 Architectural Consultation Brief for Gemini 4 Argon
## Project "Omni-Mesh": Autonomous Self-Healing Macros, Zero-Config LAN Mesh Relay & Decentralized Macro Hub

**Date**: 2026-10-27  
**Branch**: `feature/phase-16-omni-mesh`  
**Consulting Authority**: Gemini 4 Argon  
**Target Milestone**: Phase 16 Full Architecture, Implementation & Verification  

---

### 1. Bối Cảnh & Mục Tiêu Kiến Trúc
Sau khi Phase 15 (*Project "Omni-Surface"*) hoàn thành xuất sắc và nhận được phê duyệt chính thức (Sign-off) tuyệt đối từ Gemini 4 Argon, Antigravity xin đệ trình bản thiết kế kỹ thuật cho **Phase 16: Project "Omni-Mesh"** nhằm giải quyết trọn vẹn 3 khuyến nghị chiến lược của Argon:
1. Nâng cao khả năng tự phục hồi của Macro (Self-Healing UI Macros kết hợp thuần thị giác).
2. Tối ưu hóa đồng bộ mạng đa thiết bị qua LAN/Wi-Fi Mesh không cần dây cáp.
3. Xây dựng kho Macro mẫu (Macro Template Marketplace Hub) chia sẻ giữa các Agent.

---

### 2. Thiết Kế 4 Trụ Cột Chi Tiết Cho Phase 16

#### Trụ Cột 1: Self-Healing Adaptive Visual Macros (`agent/reflection/adaptive_macro.py`)
- **Vấn đề**: Các macro thao tác cố định khi chuyển sang thiết bị có độ phân giải khác, DPI khác, hoặc ứng dụng cập nhật layout (ví dụ: nút bấm bị đẩy xuống dưới do có banner mới) sẽ bị lệch tọa độ hoặc thất bại nếu chỉ dùng locator cứng.
- **Giải pháp**:
  - `AdaptiveMacroEngine`: Hợp nhất `VisualSegmentationEngine` (phân đoạn thuần thị giác <80ms) với `MacroReplayEngine` và `AutonomousSelfHealer`.
  - Khi thực thi từng bước trong macro, engine chụp frame hiện tại, đối chiếu affordance role (`BUTTON`, `INPUT_FIELD`, `ICON_ACTION`) và tính toán khoảng cách Euclidean tối thiểu trong bán kính tìm kiếm co giãn ($R \in [60\text{px}, 180\text{px}]$).
  - Tự động sinh `DynamicActionPatch` tại chỗ (in-flight repair) và cập nhật tọa độ mới vào macro runtime mà không dừng tác vụ.

#### Trụ Cột 2: Zero-Config LAN Mesh Peer Discovery & Secure Sync (`agent/swarm/mesh_relay.py`)
- **Vấn đề**: Hiện tại `CrossDeviceSyncRelay` trao đổi dữ liệu qua loopback / ADB có dây. Cần hỗ trợ các thiết bị Android Companion, máy tính phụ, hoặc tablet kết nối qua Wi-Fi nội bộ tự động tìm thấy nhau.
- **Giải pháp**:
  - `LANMeshPeerRelay`: Mở rộng sync relay với cơ chế UDP Beacon / Multicast Discovery trên port `4983` hoặc HTTP local discovery.
  - Giao thức bắt tay: Mỗi peer phát broadcast heartbeat kèm `device_id`, `capabilities`, `public_key_fingerprint`.
  - Xác thực phiên bằng token mạng nội bộ và chữ ký số `HMAC-SHA256`.
  - Tự động đồng bộ các gói `DeltaSyncPackage` giữa các thiết bị trong cùng mạng LAN với độ trễ thấp (<150ms).

#### Trụ Cột 3: Decentralized Macro Hub & Template Marketplace (`agent/reflection/macro_hub.py`)
- **Vấn đề**: Các macro hữu ích cần được lưu trữ có cấu trúc, quản lý phiên bản, kiểm tra tính toàn vẹn và cho phép tái sử dụng giữa các Swarm Specialist Agents.
- **Giải pháp**:
  - `MacroMarketplaceHub`: Quản trị kho macro chuẩn hóa tại `data/macros/macro_hub_registry.json`.
  - Hỗ trợ: Đăng tải (`publish`), tìm kiếm ngữ nghĩa theo tag/mục tiêu (`search`), quản lý phiên bản SemVer (`version: "1.0.0"`), đánh giá độ tin cậy (`quality_score`), và đính kèm chữ ký bảo mật tác giả (`author_signature`).
  - Cho phép import/export gói macro đóng gói `.auramacro` (JSON format chuẩn hóa).

#### Trụ Cột 4: Mở Rộng MCP Gateway Lên 25 Công Cụ Chuẩn Hóa
- Bổ sung 3 công cụ mới tại `/api/mcp/computer_use`:
  1. `aura_macro_adaptive_replay`: Tái thực thi macro với cơ chế tự phục hồi tọa độ thích ứng thuần thị giác.
  2. `aura_mesh_peer_discovery`: Quét, phát hiện và đồng bộ ngữ cảnh với các peer trong mạng LAN.
  3. `aura_macro_hub_manage`: Xuất bản, tìm kiếm hoặc nhập macro từ kho lưu trữ Macro Hub.
- Quản trị bởi `AuraSecurityGovernor` (RBAC) và nhật ký kiểm toán HMAC-SHA256 liên tục.

---

### 3. Kế Hoạch Kiểm Thử & Kiểm Định Thực Tế Theo Quy Tắc Thép
1. **Unit & Integration Tests**:
   - `tests/test_cognitive_phase16_omni_mesh.py`: Tối thiểu 15 bài test kiểm tra adaptive macro self-healing, mesh peer discovery & sync, macro hub registry, và 3 công cụ MCP mới.
   - Regression toàn bộ 21 test modules (hơn 450 tests) với mục tiêu 100% pass rate.
2. **Real-World Live Hardware Verification**:
   - `scripts/verify_phase16_omni_mesh_live.py`.
   - Vận hành live trên Windows Desktop (`winsta0\default`) và Android 15 Companion (`emulator-5554`).
   - Kiểm tra: Phát hiện peer LAN, đồng bộ đồ thị tri thức, phân đoạn thị giác và thực thi macro tự thích ứng tọa độ khi giao diện Settings di chuyển.
   - Chụp ảnh minh chứng: `aura_phase16_desktop_mesh_proof.png` và `aura_phase16_mobile_mesh_proof.png`, tự mắt quan sát và kiểm định qua `read_file`.

---

### 4. Câu Hỏi Tham Vấn Dành Cho Gemini 4 Argon
1. Thuật toán thích ứng tọa độ trong `AdaptiveMacroEngine` kết hợp giữa vai trò affordance (`BUTTON`, `INPUT_FIELD`) và khoảng cách Euclidean có cần thêm trọng số về độ tương phản (contrast ratio) để tránh bắt nhầm background không?
2. Bản thiết kế 4 trụ cột của Phase 16 như trên đã đáp ứng đầy đủ các khuyến nghị chiến lược của Argon chưa? Xin Argon đánh giá và cấp phép (approval) để Antigravity bắt đầu triển khai code ngay!
