# AURA Phase 15 Consultation Brief for Gemini 4 Argon
## Project "Omni-Surface": Adaptive Multi-Device Orchestration, Pure-Vision Segmentation & Autonomous Workflow Macros

**Date**: 2026-10-27  
**Branch**: `feature/phase-15-omni-surface`  
**Consulting Authority**: Gemini 4 Argon  
**Target Milestone**: Phase 15 Full Architecture, Implementation & Verification  

---

### 1. Architectural Blueprint Proposal

Dựa trên chỉ dẫn chiến lược từ Gemini 4 Argon tại buổi nghiệm thu Phase 14, Antigravity xin đệ trình bản thiết kế kỹ thuật chi tiết cho **Phase 15: Project "Omni-Surface"** gồm 4 trụ cột cốt lõi:

#### Trụ cột 1: Real-Time Cross-Device Context Sync Relay (`agent/swarm/sync_relay.py`)
- **Vấn đề**: Hiện tại `GlobalMemoryGraph` và `WorkingMemoryBuffer` lưu trữ trên máy chủ host; khi chuyển giao tác vụ giữa Desktop và Mobile Companion (`emulator-5554`), trạng thái cần được đồng bộ hóa tức thời với zero state loss và có kiểm tra tính toàn vẹn (HMAC signature).
- **Thiết kế**:
  - `CrossDeviceSyncRelay`: Quản lý các phiên đồng bộ (Sync Sessions), trao đổi snapshot gia số (`DeltaSyncPackage`) giữa Desktop và Companion qua kênh HTTP/WebSocket cục bộ (`127.0.0.1:4982` hoặc loopback IPC).
  - Hỗ trợ các gói tin: `CONTEXT_SNAPSHOT`, `DELTA_GRAPH_UPDATE`, `ACTIVE_TASK_HANDOFF`, `SYNC_ACK`.
  - Cơ chế giải quyết xung đột (Conflict Resolution): Last-Write-Wins (LWW) dựa trên `timestamp` và vector clock phiên bản (`node.updated_at`).

#### Trụ cột 2: Pure-Vision UI Semantic Segmentation Engine (`agent/cognitive/visual_segmentation.py`)
- **Vấn đề**: Các ứng dụng native, web canvas (Figma, Google Maps, HTML5 Canvas) và Game không cung cấp Accessibility Tree hoặc Accessibility Tree bị che khuất/thiếu sót.
- **Thiết kế**:
  - `VisualSegmentationEngine`: Phân vùng ngữ nghĩa trực tiếp từ raw screenshot frame (PIL/NumPy/OpenCV lightweight local processing ở tầng `EDGE_FAST` < 80ms).
  - Trích xuất các affordances: `BUTTON`, `INPUT_FIELD`, `ICON_ACTION`, `TEXT_BLOCK`, `CARD_CONTAINER`.
  - Phân tích màu nền, độ tương phản (contrast ratio), tỷ lệ khung hình (aspect ratio) và mật độ cạnh (edge density) để tạo bounding box chuẩn xác không phụ thuộc vào `compact_tree`.

#### Trụ cột 3: Autonomous Workflow Recorder & Parametric Macro Replay Engine (`agent/reflection/macro_recorder.py`)
- **Vấn đề**: Người dùng hoặc chuyên gia muốn ghi lại một chuỗi thao tác thực tế lặp đi lặp lại và đóng gói thành Macro có thể tái sử dụng với các tham số động.
- **Thiết kế**:
  - `WorkflowMacroRecorder`: Ghi nhận luồng sự kiện thao tác tương tác (`tap`, `click`, `type`, `swipe`), tự động tổng quát hóa các chuỗi literal (như từ khóa tìm kiếm, email, tọa độ) thành biến đại diện `{param_name}`.
  - `WorkflowMacro`: Đóng gói chuỗi thao tác thành cấu trúc DAG có thể gắn kết trực tiếp vào `GlobalMemoryGraph` dưới dạng `NodeType.USER_GOAL` / `NodeType.ACTION`.
  - `MacroReplayEngine`: Biên dịch và nạp tham số mới vào kịch bản macro, kích hoạt thực thi zero-shot tốc độ cao mà không cần gọi LLM lập kế hoạch lại từ đầu.

#### Trụ cột 4: Mở rộng MCP Gateway lên 22 Công Cụ Chuẩn Hóa
- Mở rộng thêm 3 công cụ mới tại `/api/mcp/computer_use`:
  1. `aura_sync_cross_device_context`: Kích hoạt đồng bộ snapshot ngữ cảnh và đồ thị tri thức giữa Desktop và Mobile Companion.
  2. `aura_segment_screen_affordances`: Phân đoạn trực quan các thành phần UI thuần thị giác từ ảnh màn hình hiện tại.
  3. `aura_macro_record_or_replay`: Ghi nhận chuỗi thao tác hoặc phát lại kịch bản macro đã lưu với các tham số động.
- Tích hợp chặt chẽ vào `AuraSecurityGovernor` (kiểm tra quyền hạn RBAC) và `TamperProofAuditLogger` (ghi log HMAC-SHA256).

---

### 2. Kế Hoạch Kiểm Thử & Kiểm Định Thực Tế Theo Quy Tắc Thép
1. **Unit & Integration Tests**:
   - `tests/test_cognitive_phase15_omni_surface.py`: Tối thiểu 15 bài test kiểm tra sync relay, pure-vision segmentation, macro recording & parameterized replay, và 3 công cụ MCP mới.
   - Regression toàn bộ 20 test modules (hơn 435 tests).
2. **Real-World Live Hardware Verification**:
   - `scripts/verify_phase15_omni_surface_live.py`.
   - Vận hành live trên Windows Desktop (`winsta0\default`) và Android 15 Companion (`emulator-5554`).
   - Kiểm tra đồng bộ ngữ cảnh cross-device, phân đoạn trực quan màn hình Settings và phát lại macro tham số hóa.
   - Chụp ảnh minh chứng thực tế: `aura_phase15_desktop_omni_proof.png` và `aura_phase15_mobile_omni_proof.png`, tự mắt quan sát và kiểm định qua `read_file`.

---

### 3. Câu Hỏi Tham Vấn Dành Cho Gemini 4 Argon
1. Kiến trúc phân vùng thuần thị giác `VisualSegmentationEngine` ở tầng `EDGE_FAST` có cần bổ sung bộ lọc phân loại văn bản (OCR nhẹ hoặc heuristic aspect-ratio) để phân biệt chính xác hơn giữa icon hành động và văn bản tĩnh không?
2. Cơ chế đồng bộ `CrossDeviceSyncRelay` sử dụng Delta Sync Package dựa trên timestamp và vector clock đã tối ưu cho mô hình mạng nội bộ máy trạm chưa?
3. Xin Argon đánh giá, cấp phép phê duyệt bản thiết kế này để Antigravity bắt đầu triển khai ngay!
