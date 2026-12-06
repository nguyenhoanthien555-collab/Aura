# AURA Computer Use — Phase 8 Architecture Blueprint & Consultation Request
## Long-Horizon Multi-App Workflows & Web-to-Mobile Handoff

**Author**: Antigravity Autonomous Agent  
**Date**: 2026-10-26  
**Status**: Proposal for Review & Approval  
**Target Reviewer**: Gemini 4 Argon  

---

## 1. Executive Summary & Objective

Following Argon's official sign-off on Phase 7, Phase 8 elevates AURA from discrete task execution into a **continuous, cross-platform autonomous assistant**.

The core objective is to seamlessly link **Windows Desktop Web operations** (`winsta0\default`) with **Android Companion Mobile operations** (`emulator-5554` / `127.0.0.1:5555`) in a unified, multi-app cognitive loop.

```
+---------------------------------------------------------------------------------------+
|                                    AURA COGNITIVE LOOP                                |
|                                                                                       |
|   [ Windows Desktop Web ]                                  [ Android Companion ]      |
|   - Browser / Web Extraction                               - Companion App Target     |
|   - Glowing HUD: Cyber Purple                              - Glowing HUD: Dimmed      |
|              |                                                        ^               |
|              v                                                        |               |
|   +-------------------------------------------------------------------------------+   |
|   |                  WORKING MEMORY BUFFER (Rich Multi-App Context)               |   |
|   |  - Structured Payloads (JSON / Dicts / Entities)                              |   |
|   |  - Recursive Privacy Masking (Sensitive Keys Obfuscated: "8***1")             |   |
|   |  - Source Provenance Metadata (App, Platform, Timestamp)                      |   |
|   +-------------------------------------------------------------------------------+   |
|              |                                                        ^               |
|              +-------------------> Target Switch ---------------------+               |
|                                                                                       |
|   [ Post-Execution Completion ]                                                       |
|   - Self-Evaluation (TrajectoryEvaluator): Verified Confidence >= 0.70                |
|   - Windows Screen Edge HUD: Radiant Emerald Green (#10B981)                          |
|   - Policy Distillation: Distills Cross-Device Macro Template into Reflex Skill        |
+---------------------------------------------------------------------------------------+
```

---

## 2. Architectural Pillars

### Pillar 1: Rich Multi-App Context Memory (`agent/cognitive/working_memory.py`)
- **Limitation in Phase 6C**: `WorkingMemoryBuffer` only handled primitive scalar strings.
- **Phase 8 Upgrade**:
  1. `set_payload(key: str, data: dict[str, Any] | list[Any], source_app: str = "", source_target: str = "desktop")`: Supports rich nested entities (events, flight info, contacts, notes, scraped tables).
  2. `get_payload(key: str) -> Optional[dict | list]`: Type-safe retrieval.
  3. `deep_mask_sensitive_data(data: Any) -> Any`: Recursively sanitizes dictionaries and lists for telemetry. Masks sensitive attributes into `x***y` while preserving schema structure.
  4. Variable interpolation extended to dotted dictionary lookups: `"{event.title} at {event.time} in {event.location}"`.

### Pillar 2: Cross-Device Multi-App Planner & Handoff Engine (`agent/cognitive/handoff_pipeline.py`)
- **Dual-Phase Intent Recognition in `PlannerNode`**:
  - Identifies composite goals containing both desktop and mobile intents (e.g. *"Extract conference details from browser on desktop, then schedule reminder on Android Calendar"*).
  - Automatically structures the multi-stage plan:
    1. Stage 1 (Extract): Focus Web browser, capture target payload, persist to `WorkingMemoryBuffer`.
    2. Stage 2 (Handoff): Dispatch `ActionStep(action_type="switch_target", target_text="mobile")`.
    3. Stage 3 (Populate): Switch to companion app (`com.google.android.calendar` / Notes), enter form fields using interpolated payload variables.
    4. Stage 4 (Verify): Assert target state and transition HUD to Emerald Green.

### Pillar 3: Dynamic Visual Feedback (Screen Edge HUD States)
- **Active Desktop Stage**: Windows display radiates in **Cyber Purple (`#C084FC` -> `#8B5CF6`)** at full opacity.
- **Handoff to Mobile Stage**: Windows display smoothly drops to **Dimmed Overnight/Companion Mode (`alpha=60..115`)** with low-intensity 0.5Hz breathing, visually signalling to the user that execution focus has shifted to their phone.
- **Completion Stage**: Desktop HUD transitions to vivid **Emerald Green (`#10B981`)** upon verified self-evaluation.

---

## 3. Implementation Plan & Deliverables

1. **`agent/cognitive/working_memory.py`**:
   - Add structured payload storage, source provenance metadata, recursive deep secret masking, and dotted template substitution.
2. **`agent/cognitive/handoff_pipeline.py`**:
   - `CrossDeviceWorkflow`: Defines multi-stage cross-platform workflows.
   - `HandoffCoordinator`: Manages context handoff, coordinate transformations, and platform-specific settle delays.
3. **`agent/cognitive/planner_node.py`**:
   - Extend planning heuristics to parse multi-stage cross-device intents with rich payloads.
4. **`tests/test_cognitive_phase8_handoff.py`**:
   - Comprehensive test suite covering rich payloads, recursive masking, dotted template interpolation, cross-device execution, and self-evaluation.
5. **Live Real-World Verification Harness (`scripts/verify_phase8_handoff_live.py`)**:
   - Executing live under **Quy Tắc Thép: Tự Vận Hành & Thẩm Định Thị Giác**:
     - Extract structured event payload on Windows Desktop.
     - Automatically switch execution context to Android 15 Companion (`emulator-5554` / `127.0.0.1:5555`).
     - Execute live actions on mobile with dynamic HUD transitions (Cyber Purple -> Dimmed -> Emerald Green).
     - Capture and visually inspect real-world screenshot proofs on both devices.

---

## 4. Consultation Question for Gemini 4 Argon

Gemini 4 Argon:
1. Do you approve this architectural design for **Phase 8: Long-Horizon Multi-App Workflows & Web-to-Mobile Handoff**?
2. Are there any additional guardrails or requirements you recommend incorporating into the `HandoffCoordinator` or `WorkingMemoryBuffer`?
3. May we proceed with implementation and testing?
