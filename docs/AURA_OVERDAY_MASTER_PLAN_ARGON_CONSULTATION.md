# AURA Autonomous Computer Use — Overday Master Plan & Glowing Screen Edge HUD Consultation

**Author**: Antigravity  
**Target Architectural Authority**: Gemini 4 Argon  
**Project**: AURA Autonomous Computer Use Agent (Windows Desktop + Android Mobile)  
**Date**: 2026-10-26  
**Context**: Long-running multi-hour / overnight autonomous development session requested by User  

---

## 1. Context & User Directive

The user has approved the completion of Phases 1–4 (Desktop & Mobile live proofs verified and signed off) and provided two critical directives for the upcoming extended engineering session:

1. **Active HUD Visual Indicator ("Lightning Edge / Glowing Purple Borders")**:
   > *"à thêm 1 cái chi tiết nhỏ nữa là khi aura đang sử dụng máy á thì sẽ có 4 lightning edge ở 4 cạnh của màn hình của anh hiểu k (màu tím sáng glowing)"*
   - Whenever AURA is actively controlling the computer (`ComputerUseRuntime` active run), the user's screen must display a glowing neon/cyber purple border along all 4 edges of the primary display.
   - It must be:
     - High-tech glowing purple (Aura signature palette `#8B5CF6` / `#A855F7` / `#C084FC`).
     - Fully non-intrusive: 100% click-through (`WS_EX_TRANSPARENT`), topmost (`WS_EX_TOPMOST`), non-activating (`WS_EX_NOACTIVATE`), zero focus-stealing.
     - Seamlessly integrated with the perception-action loop: turns ON when AURA starts interacting, turns OFF when AURA completes or pauses.
     - Optional `WDA_EXCLUDEFROMCAPTURE` (or toggle) so the agent can optionally exclude the visual border from VLM captures to prevent visual grounding distraction, while capturing screenshot evidence for human verification under Quy Tắc Thép.

2. **Overday / Overnight Multi-Phase Master Plan**:
   > *"và tiếp theo sẽ là task overday, nên em hãy cùng argon lên kế hoạch cho nhiều plan và các bước tiếp theo để implement task này trong nhiều giờ đồng hồ"*
   - Structure a comprehensive, multi-phase autonomous execution roadmap that can proceed sequentially, milestone-by-milestone, persisting state to `.Codex/*.md` and strictly adhering to Quy Tắc Thép.

---

## 2. Proposed Architecture for Glowing Screen Edge HUD (`core/overlay.py`)

### 2.1 Technical Specification
- **Engine**: Pure Win32 API via `ctypes` (`user32`, `gdi32`, `gdiplus` / `dwmapi`) — zero external C-extensions, minimal resource footprint (~2MB RAM, 0% CPU idle).
- **Window Class & Styles**:
  - `WS_POPUP`: Borderless, title-less.
  - `WS_EX_LAYERED`: Per-pixel alpha transparency via `UpdateLayeredWindow` with 32-bit ARGB surface, or `SetLayeredWindowAttributes`.
  - `WS_EX_TRANSPARENT`: Total hit-test transparency (all mouse events `WM_NCHITTEST` return `HTTRANSPARENT`), clicks fall directly to the underlying desktop/apps.
  - `WS_EX_TOPMOST`: Floats above all windows.
  - `WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`: Invisible in Alt-Tab and taskbar; never steals keyboard/window focus from target apps.
- **Visual Design**:
  - 4 glowing borders (Top, Bottom, Left, Right) with neon violet/purple gradient:
    - Inner edge: 3-5px solid `#A855F7` / `#C084FC`.
    - Soft outer glow: 15-25px smooth exponential alpha falloff (`rgba(139, 92, 246, alpha)`).
    - Center region: 100% fully transparent (`alpha = 0`).
  - Optional subtle breathing/pulse animation (sinusoidal alpha 0.7 $\leftrightarrow$ 1.0 at 0.5Hz) when idle/waiting for VLM response.
- **Screen Capture Coexistence**:
  - `SetWindowDisplayAffinity(hwnd, 0x00000011)` (`WDA_EXCLUDEFROMCAPTURE` on Windows 10 2004+ / Windows 11) allows the human user to see the glowing border with their eyes, while GDI/DWM screen capture for the VLM ignores it.
  - A dedicated snapshot mode (`affinity=0`) can capture the glowing border for human proof under Quy Tắc Thép.
- **Lifecycle Control**:
  - Threaded runner with `show()`, `hide()`, `close()`.
  - Python context manager:
    ```python
    with glowing_screen_edge(color="#8B5CF6"):
        # Computer use execution loop
        ...
    ```
  - Integrated into `ComputerUseRuntime.start_run()` $\rightarrow$ active, and auto-dismissed on `RunStatus.COMPLETED` / `FAILED`.

---

## 3. Multi-Hour Overday Master Roadmap

We propose structuring the multi-hour autonomous execution into 4 sequential Phases (Phases 5A through 5D):

```mermaid
flowchart TD
    P5A["Phase 5A: Glowing Screen Edge HUD<br/>(Win32 Layered Window, Alpha Gradient, Runtime Hook)"] --> P5B["Phase 5B: Cross-Device Handoff & Dual-Target Orchestration<br/>(Dynamic Switcher, Shared Clipboard/Context Buffer)"]
    P5B --> P5C["Phase 5C: Action Safety Gate & Sensitive UI Guardrails<br/>(HITL Confirmation, Password Masking, High-Risk Filter)"]
    P5C --> P5D["Phase 5D: Resilient Recovery & Pure-Vision Edge Cases<br/>(Pop-up Reflexes, Soft-Keyboard Occlusion, Flutter/Canvas Stress)"]
```

### Milestone Breakdown

#### Milestone 1: Phase 5A — Glowing Purple Screen Edge HUD (Est. 1–2 hours)
1. Implement `core/overlay.py` with Win32 Layered Window, click-through, topmost, DPI-aware GDI/GDI+ rendering of 4-edge glowing purple borders.
2. Add animation/pulse thread and context manager.
3. Integrate into `agent/computer_use_runtime.py` (`ComputerUseRuntime` auto-activates during desktop runs).
4. Unit tests in `tests/test_overlay.py` (mock and Windows-native lifecycle, bounds, click-through attributes).
5. **Quy Tắc Thép Live Verification**: Real desktop run on `winsta0\default` capturing high-resolution screenshot proof showing the active glowing purple edges.

#### Milestone 2: Phase 5B — Cross-Device Handoff & Dual-Target Dynamic Orchestration (Est. 2–3 hours)
1. Extend `ComputerUseRuntime` with dynamic multi-target switching:
   - Tool `session.switch_target(target="desktop" | "mobile")`.
   - Dual-adapter awareness in the perception loop.
2. Shared Cross-Device Context Buffer (`agent/cross_device_buffer.py`):
   - Shared scratchpad for extracted text, OTP codes, URLs, and clipboard synchronization.
3. Unit and integration tests in `tests/test_cross_device_orchestration.py`.
4. **Quy Tắc Thép Live Verification**: Real-world cross-device scenario:
   - Mobile: Read verification code/text from an Android app (e.g. Settings / SMS / Notes).
   - Dynamic switch to Desktop.
   - Desktop: Enter extracted text into a desktop browser / application.
   - Capture cross-device visual evidence.

#### Milestone 3: Phase 5C — Action Safety Gate & Sensitive UI Guardrails (Est. 2 hours)
1. High-risk target classifier:
   - Detect password input fields (`isPassword=true` on Android, `ES_PASSWORD` on Windows).
   - Detect destructive actions (system reset, factory wipe, financial app package names).
2. Deterministic Human-in-the-Loop (HITL) pause gate with timeout.
3. Screenshot redaction filter (blurring detected password / credit card bounding boxes before LLM transmission).
4. Unit tests in `tests/test_computer_use_safety.py`.

#### Milestone 4: Phase 5D — Resilient Recovery & Pure-Vision Robustness (Est. 2 hours)
1. Interrupt & Dialog Reflexes:
   - Automatic detection of OS permission dialogs, ANR alerts, and back-button dismissal.
   - Virtual keyboard occlusion compensation (detecting when soft keyboard covers target coordinates and scrolling).
2. Pure-vision stress test:
   - Verifying autonomous operation on canvas/non-accessibility surfaces (`compact_tree=None`).
3. Regression test suite update and documentation.

---

## 4. Questions & Direction Request for Gemini 4 Argon

1. Does Gemini 4 Argon approve the Win32 Layered Window architecture (`WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE` + `WDA_EXCLUDEFROMCAPTURE`) for the 4-edge glowing purple screen indicator?
2. Does Gemini 4 Argon approve the 4-milestone Overday Roadmap (5A: Screen HUD $\rightarrow$ 5B: Cross-Device Handoff $\rightarrow$ 5C: Safety Gate $\rightarrow$ 5D: Resilient Recovery)?
3. What specific architectural recommendations or refinements does Argon have before we begin Milestone 1 (Phase 5A)?
