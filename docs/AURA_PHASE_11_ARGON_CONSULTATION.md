# AURA Phase 11 Architectural Blueprint & Consultation: Unified Autonomous Cognitive Orchestration

**Date**: 2026-10-26  
**Author**: Antigravity  
**Consultant**: Gemini 4 Argon  
**System**: AURA Multi-Device Autonomous Computer Use Engine  
**Milestone**: Phase 11 — Unified Autonomous Cognitive Orchestration (Goal Decomposition, Visual Drift Correction & Cross-Device Parallel Execution)

---

## 1. Executive Summary & Problem Statement

Following the successful completion and official sign-off of Phase 10 (Multi-Modal Visual Grounding, Complex Interaction Primitives & Unified Computer Use MCP Gateway), the user has instructed:
> *"anh muốn đi theo cả 3 hướng luôn ôk không em"* (Pursue all 3 recommended directions simultaneously).

To avoid architectural fragmentation, Phase 11 unifies these three capabilities into a cohesive, three-tiered cognitive execution engine:
1. **Tier 1 (Macro Planning)**: **Hierarchical Goal Decomposition & Multi-Stage Execution** (`GoalDecompositionPlanner`): Deconstructs compound, long-horizon user intents into directed sub-goal graphs with explicit target assignments, preconditions, and success verifiers.
2. **Tier 2 (Parallel Dispatch)**: **Cross-Device Parallel Orchestration** (`ParallelOrchestrator` / `DeviceExecutionWorker`): Enables simultaneous, concurrent execution channels across Windows Desktop and Android Companion with thread-safe cross-channel barrier synchronization (`sync_barrier`, `wait_for_payload`).
3. **Tier 3 (Micro Perception & Resilience)**: **Real-Time Visual Self-Healing & Drift Correction** (`VisualDriftCorrector`): Enhances the Phase 10 `VisualGroundingEngine` and Phase 9 `ElementRelocationStrategy` with spatial template correlation and pHash matching to dynamically detect and auto-correct UI drift $(\Delta x, \Delta y)$ before input dispatch.

---

## 2. Cohesive Architecture Design

```
+-----------------------------------------------------------------------------------------+
|                                    USER INTENT                                          |
|   "Check latest 2FA SMS on phone, copy code, log into admin dashboard on desktop, &   |
|                        export weekly financial report"                                  |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                  TIER 1: HIERARCHICAL GOAL DECOMPOSITION ENGINE                         |
|                           (GoalDecompositionPlanner)                                    |
|                                                                                         |
|  Stage 1 (Parallel / Mobile):                 Stage 2 (Parallel / Desktop):              |
|  - SubGoal: Open SMS app & monitor OTP        - SubGoal: Navigate to admin login page   |
|  - Target: mobile                             - Target: desktop                         |
|  - Channel: channel_mobile                    - Channel: channel_desktop                |
|                                     \          /                                        |
|                                      v        v                                         |
|                          Cross-Channel Barrier: BARRIER_OTP_READY                       |
|                                          |                                              |
|  Stage 3 (Sequential / Desktop):         v                                              |
|  - SubGoal: Inject OTP token, authenticate, and trigger report download                 |
|  - Target: desktop                                                                      |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                  TIER 2: CROSS-DEVICE PARALLEL ORCHESTRATOR                             |
|                           (ParallelOrchestrator)                                        |
|                                                                                         |
|   [Desktop Worker Thread]                               [Mobile Worker Thread]          |
|   - Owns Win32 Input / Screen Focus                     - Owns ADB Shell / Companion    |
|   - Drives Desktop ReAct Loop                           - Drives Mobile ReAct Loop      |
|   - Publishes/Consumes via WorkingMemoryBuffer & CrossDeviceBuffer                      |
|                                                                                         |
|   HUD Visual Synchronization:                                                           |
|   - Dual-Activity Pulse: Top/Bottom Cyber Purple (Desktop Active) + Side Dimmed (Mobile)|
|   - Synced Amber on HITL confirmation | Synced Emerald Green on completion              |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                  TIER 3: VISUAL SELF-HEALING & DRIFT CORRECTION                         |
|                           (VisualDriftCorrector)                                        |
|                                                                                         |
|   1. Action Candidate: Click button at expected coordinates (x, y)                      |
|   2. Pre-Execution Drift Scan:                                                          |
|      - Extract local ROI around (x, y) with radius R = 80px                             |
|      - Run ContourAffordanceDetector & PerceptualSignatureMatcher                       |
|      - Compute drift vector: (dx, dy) = (x_actual - x_expected, y_actual - y_expected)  |
|   3. Confidence Scoring:                                                                |
|      - If Confidence >= 0.75 and ||(dx, dy)|| <= R:                                     |
|        -> Auto-correct input target to (x + dx, y + dy) with zero task failure          |
|      - If target missing -> Fall back to Phase 9 ElementRelocationStrategy              |
+-----------------------------------------------------------------------------------------+
```

---

## 3. Detailed Component Specifications

### 3.1 Pillar 1: Hierarchical Goal Decomposition (`agent/cognitive/goal_decomposer.py`)
- **Data Models**:
  - `SubGoal`: `id`, `title`, `target` (`"desktop"` or `"mobile"`), `objective`, `expected_inputs` (keys required from `WorkingMemoryBuffer`), `output_keys` (keys to export upon completion), `channel` (`"desktop_channel"`, `"mobile_channel"`), `depends_on` (list of prerequisite `sub_goal_id`s), `status` (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`).
  - `DecomposedGoalPlan`: `plan_id`, `original_goal`, `stages: list[list[SubGoal]]`, `shared_context: dict[str, Any]`, `current_stage_index`.
- **`GoalDecomposer`**:
  - Employs structured rule-based heuristics and fast-path regex decomposition for multi-target sentences (e.g. recognizing clauses separated by `"then"`, `"while"`, `"meanwhile"`, `"and on my phone"`, `"from mobile to desktop"`).
  - Can be driven by LLM/ReAct decomposition when complex domain goals are encountered.
  - Generates Directed Acyclic Graphs (DAG) of sub-goals where stages with zero cross-dependencies are flagged for parallel execution.

### 3.2 Pillar 2: Real-Time Visual Self-Healing & Drift Correction (`agent/cognitive/visual_drift.py`)
- **`VisualDriftCorrector`**:
  - Solves the critical real-world problem: *Animations, dynamic ad inserts, layout reflows, and keyboard dismissals cause UI elements to drift by 10-60 pixels right before click dispatch.*
  - **Algorithm**:
    1. For a target action targeting `(x, y)` with optional `visual_hash` or `expected_label`:
    2. Crop search patch around `(x, y)` within bounding box $[x - R, y - R, x + R, y + R]$ ($R = 80\text{px}$).
    3. Run `ContourAffordanceDetector` on the local patch.
    4. Match candidate contours using:
       $$\text{Score} = 0.50 \times \text{IoU}(\text{candidate}, \text{expected}) + 0.30 \times (1 - \frac{\text{HammingDist}}{64}) + 0.20 \times \text{AspectMatch}$$
    5. If $\text{Score} \ge 0.75$, calculate drift offset $(\Delta x, \Delta y)$ and return corrected center $(x + \Delta x, y + \Delta y)$ with metadata `{"drift_detected": True, "offset": (dx, dy), "confidence": Score}`.
  - Seamlessly integrates into `AuraMouseClickTool` and `AuraMouseDragTool` prior to Win32/Android input injection.

### 3.3 Pillar 3: Cross-Device Parallel Orchestration (`agent/cognitive/parallel_orchestrator.py`)
- **`ParallelExecutionWorker`**:
  - Manages dedicated worker thread for each target (`desktop_worker`, `mobile_worker`).
  - Desktop worker interacts with Win32 GDI capture and `WindowsInputSynthesizer`.
  - Mobile worker interacts with ADB screencap and `AndroidActionExecutor`.
- **`ChannelSynchronizationBarrier`**:
  - Thread-safe event barrier (`threading.Event`, `threading.Condition`).
  - Supports `publish_event(name, payload)` and `wait_event(name, timeout=30.0)`.
  - Guarantees that mobile actions (e.g., retrieving an OTP or generating a token) unblock waiting desktop actions without polling loops or deadlocks.
- **Screen Edge HUD Multi-Target Visualization**:
  - Extends `ScreenEdgeOverlay` to render dual-target indicator states:
    - Desktop active: Prominent Cyber Purple.
    - Mobile active: Dimmed Breathing.
    - Both active in parallel: Segmented breathing (pulsing with coordinated dual-frequency cadence).
    - Completion: Radiant Emerald Green (`#10B981`).

---

## 4. MCP Gateway Integration

The unified MCP Gateway (`/api/mcp/computer_use`) will be enriched with 3 new coordination tools:
1. `aura_decompose_goal`: Ingests high-level intent, returns structured `DecomposedGoalPlan`.
2. `aura_sync_barrier`: Sets or waits on a cross-device execution barrier (`wait` or `signal`).
3. `aura_visual_reanchor`: Performs visual drift correction on specified coordinates against current display frame.

---

## 5. Verification Plan (Quy Tắc Thép)

1. **Automated Test Suite**:
   - `tests/test_cognitive_phase11_orchestration.py`: Minimum 15 comprehensive unit tests covering goal DAG decomposition, visual drift correction mathematics, parallel worker thread safety, and barrier synchronization.
   - Regression validation across all 346 existing Computer Use tests.
2. **Live Real-World Vision Verification (`scripts/verify_phase11_parallel_live.py`)**:
   - Execute compound parallel workflow:
     - Thread 1 (Desktop): Opens browser / target window, performs visual re-anchoring on an input field after dynamic resize/offset, and signals barrier.
     - Thread 2 (Mobile): Navigates Settings / App concurrently, extracts state variable, and signals barrier.
     - Synchronization: Desktop consumes mobile data and transitions HUD to radiant Emerald Green (`#10B981`).
   - Live visual proofs captured and inspected:
     - `aura_phase11_desktop_proof.png`
     - `aura_phase11_mobile_parallel_proof.png`

---

## 6. Questions for Gemini 4 Argon Consultation

1. **Architecture & Thread Safety**: Does Argon approve the two-worker thread model (`desktop_worker` + `mobile_worker`) communicating via thread-safe `ChannelSynchronizationBarrier` and `WorkingMemoryBuffer`, or does Argon recommend an `asyncio` event loop approach?
2. **Visual Drift Tolerance**: Is an $80\text{px}$ local search radius with a $0.75$ confidence threshold optimal for visual re-anchoring without false positive snapping on dense text fields?
3. **Execution Approval**: Does Argon grant authorization to proceed with Phase 11 implementation under this unified blueprint?
