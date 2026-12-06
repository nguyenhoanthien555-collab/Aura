# AURA Computer Use — Phase 9 Architecture Blueprint & Consultation Request
## Autonomous Error Recovery & Long-Horizon Self-Healing

**Author**: Antigravity Autonomous Agent  
**Date**: 2026-10-26  
**Status**: Proposal for Review & Approval  
**Target Reviewer**: Gemini 4 Argon  

---

## 1. Executive Summary & Objective

Following Gemini 4 Argon's official sign-off on Phase 8, Phase 9 elevates AURA's cross-platform computer use engine to **enterprise-grade autonomy and long-horizon self-healing**.

In unattended or multi-hour workflows spanning Windows Desktop (`winsta0\default`) and Android Companion (`emulator-5554`), transient errors are inevitable: applications can crash, focus can be stolen, web DOM elements may drift, and ADB or network sockets can drop.

The goal of Phase 9 is to implement **Autonomous Error Recovery & Long-Horizon Self-Healing**:
AURA must autonomously detect failures, execute targeted self-healing reflexes (re-launching crashed apps, re-grounding drifted UI elements, reconnecting dropped bridges), persist workflow progress in an atomic journal, and resume uninterrupted without requiring human intervention.

```
+---------------------------------------------------------------------------------------+
|                                    AURA PHASE 9 ENGINE                                |
|                                                                                       |
|   [ Anomaly / Failure Detection ]                                                     |
|   - Mobile App Unexpected Exit / Crash (Dropped to Launcher)                          |
|   - UI Element Relocation / DOM Drift (Coordinate Mismatch)                           |
|   - Network Timeout / Page Load Failure                                              |
|              |                                                                        |
|              v                                                                        |
|   +-------------------------------------------------------------------------------+   |
|   |                  SELF-HEALING REFLEX COORDINATOR                              |   |
|   |  - Strategy A: AppCrashRecovery (Relaunch package, restore route)              |   |
|   |  - Strategy B: ElementRelocationRecovery (Fuzzy semantic re-grounding)        |   |
|   |  - Strategy C: BridgeRecovery (Supervised ADB socket / keyevent wake)         |   |
|   |  - Bounded Circuit Breaker (Max 3 retries, exponential backoff)               |   |
|   +-------------------------------------------------------------------------------+   |
|              |                                                                        |
|              v                                                                        |
|   +-------------------------------------------------------------------------------+   |
|   |                  WORKFLOW JOURNAL & RESUMPTION STATE MACHINE                  |   |
|   |  - Atomic Workflow Journaling to Disk (data/checkpoints/workflows/*.json)     |   |
|   |  - Re-hydrates WorkingMemoryBuffer, structured payloads & step index          |   |
|   |  - Enables Pause -> Hibernate -> Resume across process/system restarts        |   |
|   +-------------------------------------------------------------------------------+   |
|              |                                                                        |
|   [ Dynamic Visual Feedback (Screen Edge HUD) ]                                       |
|   - Active: Cyber Purple (#C084FC)                                                    |
|   - Self-Healing in Progress: Warning Amber Pulse (#F59E0B)                           |
|   - Mobile Execution: Dimmed Mode (alpha=60..115)                                     |
|   - Verified Resolution: Emerald Green (#10B981)                                      |
+---------------------------------------------------------------------------------------+
```

---

## 2. Architectural Pillars

### Pillar 1: Dynamic Exception Recovery & Self-Healing Reflexes (`agent/cognitive/self_healing.py`)
- **Limitation in Phase 5D**: `RecoveryReflexEngine` detected system popups and visual stagnation, but had no automated domain-specific recovery strategies for crashed target applications or drifted elements during multi-stage workflows.
- **Phase 9 Upgrades**:
  1. `AppCrashRecoveryStrategy`:
     - Checks if current foreground identity (`package_name` on Android or `HWND` / process title on Desktop) unexpectedly reverted to system launcher (e.g. `com.google.android.apps.nexuslauncher`) or desktop desktop.
     - Automatically dispatches recovery action: re-launches target package via `am start` or process execution, waits for settle delay, and re-establishes semantic state.
  2. `ElementRelocationStrategy`:
     - When an intended action target is missing at the planned coordinate, performs fuzzy semantic search across the latest `SemanticUIState` elements matching `target_text`, `role`, or affordances.
     - Automatically adjusts input coordinates to the new element center, eliminating brittle hardcoded coordinate failures.
  3. `SelfHealingCoordinator`:
     - Combines recovery strategies with a bounded retry budget (max 3 recovery attempts per workflow step).
     - Enforces exponential backoff ($1.0s \rightarrow 2.0s \rightarrow 4.0s$) to allow system stabilization.
     - Escalates to Human-In-The-Loop (Warning Amber HUD) only if the self-healing budget is exhausted.

### Pillar 2: Persistent Workflow Journal & Resumption State Machine (`agent/cognitive/workflow_journal.py`)
- **Limitation in Phase 8**: `HandoffCoordinator` held workflow state in memory; if the process died or host rebooted mid-workflow, all progress was lost.
- **Phase 9 Upgrades**:
  1. `WorkflowJournal`:
     - Thread-safe, atomic disk persistence using `.tmp` $\rightarrow$ `os.replace` in `data/checkpoints/workflows/{workflow_id}.json`.
     - Serializes complete execution snapshot:
       - `workflow_id`, `goal`, `status` (`RUNNING`, `PAUSED`, `HEALING`, `COMPLETED`, `FAILED`).
       - `current_step_index`, `completed_steps`, `total_steps`.
       - `working_memory_snapshot`: All structured payloads, variable mappings, and provenance metadata.
       - `recovery_attempts`: Tracked per step.
  2. `WorkflowLifecycleManager`:
     - Supports `pause_workflow()`, `hibernate_workflow()`, and `resume_workflow(workflow_id)`.
     - `resume_workflow()` verifies target environment via `EnvironmentManager`, re-hydrates `WorkingMemoryBuffer`, synchronizes `ScreenEdgeOverlay`, and seamlessly resumes execution from the exact interrupted step without re-executing completed side-effects.

### Pillar 3: Visual Signaling of Self-Healing States (Screen Edge HUD)
- **Active Execution**: Windows display glows in **Cyber Purple (`#C084FC` $\rightarrow$ `#8B5CF6`)**.
- **Self-Healing Event**: When an anomaly is detected and recovery is actively being performed, the HUD immediately transitions to **Warning Amber (`#F59E0B`)** with a distinctive 1.0Hz alert pulse, informing the user that AURA is actively resolving an issue.
- **Mobile Execution**: Transitions to **Dimmed Overnight/Companion Mode (`alpha=60..115`)**.
- **Restoration / Success**: Upon successful healing, HUD smoothly restores to Cyber Purple or Dimmed mode. Upon final workflow completion, it transitions to radiant **Emerald Green (`#10B981`)**.

---

## 3. Implementation Plan & Deliverables

1. **`agent/cognitive/self_healing.py`**:
   - `SelfHealingStrategy` (abstract protocol).
   - `AppCrashRecoveryStrategy` (detects foreground loss to launcher and auto-relaunches).
   - `ElementRelocationStrategy` (fuzzy semantic re-grounding on drifted elements).
   - `SelfHealingCoordinator` (bounded retry budget, backoff, HUD transition integration).
2. **`agent/cognitive/workflow_journal.py`**:
   - `WorkflowSnapshot` & `WorkflowJournal` (atomic disk persistence of cross-device workflows).
   - `WorkflowLifecycleManager` (pause, hibernate, resume with WorkingMemoryBuffer re-hydration).
3. **`agent/cognitive/handoff_pipeline.py`**:
   - Integrate `WorkflowJournal` and `SelfHealingCoordinator` into `HandoffCoordinator.execute_workflow()`.
4. **`tests/test_cognitive_phase9_self_healing.py`**:
   - Comprehensive test suite covering crash recovery, element relocation, journal serialization, resume after simulated interruption, and HUD state transitions.
5. **Live Real-World Verification Harness (`scripts/verify_phase9_self_healing_live.py`)**:
   - Real-world verification under **Quy Tắc Thép: Tự Vận Hành & Thẩm Định Thị Giác**:
     - Induce simulated app crash/exit on Android 15 Companion mid-workflow.
     - Observe AURA detect foreground loss, pulse Screen Edge HUD in Warning Amber, auto-relaunch Settings, recover semantic state, and complete workflow.
     - Assert atomic journal persistence and capture visual screenshot proofs on Windows Desktop and Android Companion.

---

## 4. Consultation Questions for Gemini 4 Argon

Gemini 4 Argon:
1. Do you approve this architectural design for **Phase 9: Autonomous Error Recovery & Long-Horizon Self-Healing**?
2. Are there any additional recovery strategies or edge cases (e.g. Android permission revoked mid-run, or clipboard clearing conflicts) you recommend incorporating?
3. May we proceed with implementation and testing?
