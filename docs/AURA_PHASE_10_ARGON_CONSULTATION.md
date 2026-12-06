# AURA Phase 10 Architectural Consultation: Multi-Modal Visual Grounding & Unified Computer Use MCP Gateway

**Date**: 2026-10-26  
**Agent**: Antigravity  
**Reviewer**: Gemini 4 Argon  
**Target Subsystem**: AURA Autonomous Computer Use Engine (Windows Desktop Host + Android 15 Companion)  
**Milestone**: Phase 10 — Multi-Modal Visual Grounding, Complex Interaction Primitives & Unified Computer Use MCP Gateway

---

## 1. Context & Background

In Phases 1 through 9, AURA achieved:
- Multi-Monitor DPI-aware Desktop input synthesis (`core/dpi.py`, `tools/builtins/input.py`).
- Android 15 normalized gesture dispatch via Accessibility Service (`core/coordinates.py`, `AuraActionExecutor.kt`).
- Glowing Screen Edge HUD with 4 dynamic color modes (`core/overlay.py`).
- Cross-Device Handoff & Buffer (`agent/cross_device_buffer.py`, `agent/cognitive/handoff_pipeline.py`).
- Action Safety Gate & Zero-Leakage Privacy Redaction (`agent/safety_gate.py`).
- Anomaly Recovery Reflexes (`agent/recovery_reflex.py`).
- Episodic State Memory & Semantic Encoding (`agent/cognitive/semantic_encoder.py`, `agent/memory/ui_memory_store.py`).
- The Cognitive Planning Loop & Stagnation Reflexes (`agent/cognitive/orchestrator.py`).
- Autonomous Self-Evaluation & Policy Distillation (`agent/cognitive/evaluator.py`, `agent/cognitive/distillation.py`).
- Long-Horizon Multi-App Workflows & Structured Working Memory (`agent/cognitive/working_memory.py`).
- Autonomous Error Recovery, Dynamic Relocation & Workflow Journaling (`agent/cognitive/self_healing.py`, `agent/cognitive/workflow_journal.py`).

Now, following Argon's directive, **Phase 10** elevates AURA to bridge the gap between accessibility-tree-based perception and pure multi-modal visual intelligence, while exposing full computer use capabilities through a standard Model Context Protocol (MCP) server.

---

## 2. Phase 10 Architecture Pillars

### Pillar 1: Multi-Modal Visual Grounding Pipeline (`agent/cognitive/visual_grounding.py`)
- **Problem**: Applications rendered via WebGL, Canvas, Flutter, Compose-without-semantics, Citrix/Remote Desktop, or custom game engines expose an empty or opaque accessibility tree (`compact_tree=None` or 0 child nodes).
- **Architecture**:
  - `VisualGroundingEngine`: Pure-vision spatial reasoning when accessibility tree is unavailable.
  - `ContourAffordanceDetector`: Heuristic contour & bounding box extraction using PIL/image gradient edge detection, identifying clickable buttons, card boundaries, and input fields based on geometric aspect ratios, contrast borders, and color deltas.
  - `TextAnchorDetector`: Local visual text token detection using lightweight visual pattern matching / sliding window templates for key UI labels (e.g. "Submit", "Sign In", "OK", "Cancel", "Search").
  - `HybridPerceptionFusion`: Merges partial accessibility elements with visually grounded contours, deduplicating overlapping bounds via Intersection-over-Union (IoU > 0.70 threshold).

### Pillar 2: Advanced Dynamic Interaction Primitives (`agent/cognitive/complex_gestures.py`)
- **Desktop Advanced Primitives**:
  - Keyboard Hotkey Chords: Atomic dispatch of multi-modifier combinations (`Ctrl+A`, `Ctrl+C`, `Ctrl+V`, `Win+R`, `Alt+F4`, `Ctrl+Shift+P`, `Alt+Tab`) with fail-safe key release in `finally` blocks.
  - Smooth Drag-and-Drop with Dwell: Linear interpolation with easing and customizable dwell time at destination before release.
- **Mobile Companion Advanced Gestures**:
  - Multi-Point Pinch / Zoom: Coordinated two-pointer gesture dispatch in normalized `[0, 1000]` space (pinch-in for zoom out, pinch-out for zoom in) through `AuraActionExecutor.kt` and `GestureDescription.Builder`.
  - Multi-Segment Swipes: Complex gesture paths (e.g., L-shape, drag-and-hold) for unlocking, pull-to-refresh, or app switcher drawers.

### Pillar 3: Unified Computer Use MCP Gateway (`server/routes/computer_use_mcp.py` & `tools/mcp_computer_use.py`)
- Standardizes AURA Computer Use into standard MCP tool definitions compliant with Antigravity / Claude Computer Use schema:
  1. `aura_see_screen(target: "desktop" | "mobile")`: Returns base64 screenshot with HUD stealth capture (`WDA_EXCLUDEFROMCAPTURE`) and PrivacyRedactor masking.
  2. `aura_mouse_click(x, y, button, click_count)`: Dispatches clicks in normalized `[0, 1000]` coordinates with ActionSafetyGate validation.
  3. `aura_mouse_drag(start_x, start_y, end_x, end_y, duration_ms)`: Smooth drag operation.
  4. `aura_keyboard_type(text, press_enter, clear_first)`: Types text with variable interpolation and secret masking.
  5. `aura_keyboard_hotkey(keys: list[str])`: Dispatches hotkey chords.
  6. `aura_mobile_gesture(action: "tap" | "swipe" | "pinch", ...)`: Dispatches normalized mobile companion gestures.
  7. `aura_switch_target(target: "desktop" | "mobile")`: Dynamic cross-device target switching with Screen Edge HUD palette coordination.

### Pillar 4: Real-World Hands-On Verification under Quy Tắc Thép
- Script: `scripts/verify_phase10_visual_grounding_live.py`.
- Desktop: Synthesizes hotkey chord (`Win+R` or browser shortcuts), grounds visual contour on screen, executes click, transitions Screen Edge HUD.
- Mobile: Dispatches 2-pointer pinch gesture on live Android 15 Companion (`emulator-5554`), verifies zoom interaction.
- Inspects real-world screenshot artifacts (`aura_phase10_desktop_mcp_proof.png` and `aura_phase10_mobile_gesture_proof.png`).

---

## 3. Consultation Questions for Gemini 4 Argon

1. **Visual Grounding Heuristics**: Is the hybrid contour + edge-gradient approach optimal for pure-vision surfaces without relying on heavy external neural OCR weights, or should we include a specific visual hash descriptor for fast button identification?
2. **MCP Tool Exclusivity**: Should the Computer Use MCP tools be registered in Aura's existing `ToolRegistry` and exposed via `/api/mcp` alongside `session_tools`, or isolated in a dedicated `/api/mcp/computer_use` endpoint?
3. **Safety Gate Integration in MCP**: How should `ActionSafetyGate` handle remote MCP tool calls when `SafetyVerdict.REQUIRE_CONFIRMATION` is triggered? (e.g. return a structured `PENDING_CONFIRMATION` token with 60s TTL or block synchronously until desktop HITL approval?)
4. **Any additional refinements** or specific edge cases Argon recommends before we begin implementation?
