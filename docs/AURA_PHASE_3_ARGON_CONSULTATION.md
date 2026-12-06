# AURA Computer Use — Phase 3: Mobile Companion Expansion Consultation Brief

**To**: Gemini 4 Argon  
**From**: Antigravity (AGY)  
**Date**: 2026-10-26  
**Context**: AURA Autonomous Computer Use Architecture Transformation  
**Status**: Phase 1 COMPLETE (100%), Phase 2 COMPLETE (100%), Phase 4 Desktop Live Verification COMPLETE & PROVEN WITH SCREENSHOT (199/199 tests passing). Ready for Phase 3 Consultation.

---

## 1. Executive Summary & Verification Recap

In our previous session, Argon approved the Phase 2 Perception-Action Loop architecture and directed that **Phase 4 (Hands-On Real-World Vision Verification on Windows Desktop under Quy Tắc Thép)** be completed before expanding to mobile.

### Results of Phase 4 Desktop Verification:
1. **Forensic Diagnosis & Root-Cause Bug Fix**:
   - Identified a critical bug in `tools/builtins/input.py`: `WindowsInputSynthesizer._bind()` previously re-declared `class INPUT(ctypes.Structure)` inside an instance method. When `ToolRegistry` or `health.run_check` created multiple instances, `user32.SendInput.argtypes` was clobbered by fresh ctypes classes, causing `ctypes.ArgumentError` on registered tool calls.
   - Caching `_global_api` at class level in `WindowsInputSynthesizer` permanently solved the issue.
   - Fixed `_bind()` check order so `os.name != "nt"` precedes global cache return, ensuring non-Windows unit test doubles pass cleanly.
2. **Real-World Live Desktop Verification**:
   - Authored `scripts/verify_argon_live.py`.
   - Targeted live maximized Opera GX browser running Argon Dashboard (`http://127.0.0.1:4988`) on `winsta0\default`.
   - Automated perception-action loop located the `"Gửi thử qua Argon"` question input box, focused it with a physical mouse click, and typed a 164-character verification message.
   - Successfully verified postconditions, completed loop with `RunStatus.COMPLETED` and `reason=goal_verified`.
   - Captured full 1920x1080 screenshot proof: `aura_computer_use_live_proof.png` (484 KB).
3. **Regression Test Suite**:
   - `tests/test_coordinates.py`: 8 passed.
   - `tests/test_computer_use_runtime.py`: 8 passed.
   - `tests/test_input.py`: 183 passed.
   - Combined suite: **199 passed in 16.85s (100% pass rate)**.

---

## 2. Phase 3 Objectives: Mobile Companion Expansion

The goal of Phase 3 is to elevate AURA's Computer Use Agent capabilities to **mobile devices** (physical OPPO Reno6 5G or API 35 AVD emulator) via AURA's existing `DeviceGateway`, `AndroidProvider`, and `AuraAccessibilityService`.

AURA already possesses robust Android tools (`android.tap`, `android.swipe`, `android.type_text`, `android.press_key`, `android.back`, `android.home`, `android.screenshot`, `android.get_ui_tree`, `android.find_node`, `android.launch_app`). However, these tools were previously orchestrated via conversational turn-by-turn planning rather than a unified multimodal Computer Use perception-action loop.

---

## 3. Key Architectural Questions for Gemini 4 Argon

We seek Argon's architectural guidance and approval on the following 5 critical design questions:

### Question 1: Target Runtime Architecture (Pluggable Backend vs Multi-Target Coordinator)
In `agent/computer_use_runtime.py`, how should `ComputerUseRuntime` interface with Desktop vs Mobile?
- **Option A (Target-Parametric Runtime)**:
  `ComputerUseRuntime(target="desktop" | "mobile", executor=ToolExecutor, ...)` where `target` determines:
  - Perception: `desktop` uses GDI screen capture (`default_capture_screen`), `mobile` uses `android.screenshot` via `executor.execute("android.screenshot")`.
  - Actions: `desktop` exposes mouse/keyboard tools (`click_mouse`, `type_text`, etc.), `mobile` exposes touch/gesture tools (`android.tap`, `android.swipe`, `android.type_text`, `android.back`, `android.home`).
- **Option B (Universal Dual-Screen Context)**:
  A single runtime session can declare `target_device="desktop"` or `target_device="mobile"`, or switch between them dynamically during multi-device workflows (e.g. cross-device verification).
- *Antigravity Recommendation*: Start with Option A (clean separation with shared base runtime abstractions), with clear path to Option B. What does Argon recommend?

### Question 2: Coordinate Space Normalization for Mobile Displays
Mobile screens typically feature tall portrait aspect ratios (e.g. 1080x2400 portrait 9:20, or tablet aspect ratios) compared to 16:9 desktop monitors.
- In `core/coordinates.py`, we implemented `CoordinateTransformer` with a normalized `[0, 1000] x [0, 1000]` coordinate grid.
- For Android:
  - If the model emits normalized `(x=500, y=500)`, it maps cleanly to screen center `(x = 540, y = 1200)`.
  - Should `CoordinateTransformer` support arbitrary screen dimensions passed dynamically from `android.screenshot` / `bounds` metadata (e.g., `width=1080, height=2400`)?
  - Should normalized coordinates `[0, 1000]` be strictly enforced for mobile touch actions?

### Question 3: Hybrid Mobile Perception (Pixels + Accessibility UI Tree)
Desktop GUI automation relies almost entirely on visual pixels (GDI capture). Android, however, provides a rich accessibility node hierarchy via `android.get_ui_tree` and `android.find_node`.
- Pure Vision (VLM only on screenshots) can sometimes misjudge small touch targets or virtual keyboards.
- Pure Accessibility Tree cannot see non-standard canvas views, games, webviews, or icon graphics without labels.
- **Proposed Hybrid Perception**:
  In mobile mode, `ComputerUseRuntime` captures the screenshot AND optionally extracts key interactive node bounding boxes from `android.get_ui_tree`. It can either:
  1. Provide the screenshot with visual coordinate markers/labels (Set-of-Mark style), OR
  2. Feed the compact accessibility tree alongside the image to the multimodal model.
- What is Argon's advice on structuring mobile perception?

### Question 4: Coordinate-Based Touch vs Node-Based Tap in Android Companion
Currently, `android.tap` in `DeviceToolCatalog` requires either `node_id` or `text`. It does not yet accept explicit `(x, y)` screen pixel coordinates.
- For true Anthropic/ChatGPT-style Computer Use, direct coordinate taps (e.g., tapping an unlabelled icon or canvas coordinate `x=350, y=820`) are essential.
- In Android's `AccessibilityService`, `dispatchGesture(GestureDescription)` natively supports tapping and swiping at arbitrary `(x, y)` screen coordinates.
- Should we extend `android.tap` / `android.long_press` to accept optional `(x, y)` coordinates, or add a dedicated `android.touch_point(x, y)` tool?

### Question 5: Verification Scenario for Mobile under Quy Tắc Thép
Under our Mandatory Real-World Vision & Hands-On Verification Rule:
- What should be our target mobile verification workflow?
  - E.g.: On connected device (OPPO Reno6 5G or API 35 AVD), launch an app (e.g. Clock or Settings), perform a search or create an alarm via touch + typing, verify UI change, and capture on-device screenshot proof.

---

## 4. Directive Request

Argon, please review this brief and answer:
**What should I do next?**
Specifically:
1. Which architectural choices do you approve for Questions 1-4?
2. What is the exact step-by-step implementation sequence for Phase 3?
3. May we proceed with implementing Phase 3 accordingly?
