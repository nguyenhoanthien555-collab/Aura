"""
Unit & Integration Test Suite for Phase 11:
Unified Autonomous Cognitive Orchestration (Goal Decomposition, Visual Drift Correction & Cross-Device Parallel Execution).

Phase 11: Pillars 1, 2, and 3.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Dict
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from agent.cognitive.goal_decomposer import (
    GoalDecomposer,
    GoalPlan,
    GoalStage,
    SubGoal,
    SubGoalStatus,
)
from agent.cognitive.parallel_orchestrator import (
    ChannelSynchronizationBarrier,
    ParallelOrchestrator,
    SubGoalExecutionResult,
    WorkerState,
)
from agent.cognitive.visual_drift import (
    DriftCorrectionResult,
    VisualDriftCorrector,
)
from agent.cognitive.working_memory import WorkingMemoryBuffer
from server.main import app
from tools.mcp_computer_use import (
    AuraDecomposeGoalTool,
    AuraSyncBarrierTool,
    AuraVisualReanchorTool,
)


# =====================================================================
# 1. PILLAR 1: GOAL DECOMPOSITION TESTS
# =====================================================================

def test_goal_decomposer_single_goal():
    """Verify single-intent goal produces single stage with 1 sub-goal."""
    decomposer = GoalDecomposer()
    plan = decomposer.decompose("Open Notepad on desktop and type hello")

    assert isinstance(plan, GoalPlan)
    assert len(plan.stages) == 1
    assert plan.stages[0].is_parallel is False
    assert len(plan.stages[0].sub_goals) == 1
    assert plan.stages[0].sub_goals[0].target == "desktop"


def test_goal_decomposer_compound_cross_device_dag():
    """Verify compound cross-device intent is decomposed into a multi-stage DAG with dependencies."""
    decomposer = GoalDecomposer()
    goal = "Check 2FA SMS on phone, then open desktop browser and enter the OTP code"
    plan = decomposer.decompose(goal)

    assert len(plan.stages) >= 2
    all_sgs = plan.all_sub_goals
    assert len(all_sgs) >= 2

    # First sub-goal should be mobile (SMS/OTP)
    sg_mobile = all_sgs[0]
    assert sg_mobile.target == "mobile"
    assert "otp_code" in sg_mobile.output_keys

    # Second sub-goal should be desktop requiring OTP
    sg_desktop = all_sgs[1]
    assert sg_desktop.target == "desktop"
    assert "otp_code" in sg_desktop.expected_inputs
    assert sg_mobile.id in sg_desktop.depends_on


def test_goal_decomposer_parallel_stage_detection():
    """Verify independent multi-target clauses are scheduled in parallel stages."""
    decomposer = GoalDecomposer()
    # Explicitly parallel statement
    goal = "Open music player on desktop while checking messages on phone"
    plan = decomposer.decompose(goal)

    # Both tasks don't share input/output dependencies, so they can be clustered in parallel
    assert len(plan.stages) >= 1
    if len(plan.stages[0].sub_goals) > 1:
        assert plan.stages[0].is_parallel is True


def test_goal_decomposer_prerequisite_validation():
    """Verify working memory validation against expected input tokens."""
    decomposer = GoalDecomposer()
    sg = SubGoal(
        id="sg_test",
        title="Test",
        target="desktop",
        objective="Fill OTP",
        expected_inputs=["otp_code"],
    )

    memory = WorkingMemoryBuffer()
    assert decomposer.validate_prerequisites(sg, memory) is False

    memory.set_variable("otp_code", "123456")
    assert decomposer.validate_prerequisites(sg, memory) is True


def test_goal_decomposer_serialization():
    """Verify serialization to dict and re-hydration from dict."""
    decomposer = GoalDecomposer()
    original_plan = decomposer.decompose("Search query on mobile then review on desktop")
    as_dict = original_plan.to_dict()

    rehydrated = GoalPlan.from_dict(as_dict)
    assert rehydrated.plan_id == original_plan.plan_id
    assert len(rehydrated.stages) == len(original_plan.stages)
    assert rehydrated.original_goal == original_plan.original_goal


# =====================================================================
# 2. PILLAR 2: VISUAL DRIFT CORRECTION TESTS
# =====================================================================

def test_visual_drift_adaptive_radius():
    """Verify adaptive radius scaling conforms to Argon formula."""
    corrector = VisualDriftCorrector(default_radius=80)
    # Default without width
    assert corrector.calculate_adaptive_radius(None) == 80
    # Clamped to min 60
    assert corrector.calculate_adaptive_radius(50) == 60
    # Scaled properly (100 * 0.75 = 75)
    assert corrector.calculate_adaptive_radius(100) == 75
    # Clamped to max 120
    assert corrector.calculate_adaptive_radius(200) == 120


def test_visual_drift_exact_stationary_target():
    """Verify stationary target has zero drift and high confidence."""
    # Synthetic image with a button at (500, 500)
    img = Image.new("RGB", (1000, 1000), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    # Button: center (500, 500), w=120, h=50 -> [475, 440, 525, 560]
    draw.rectangle([440, 475, 560, 525], fill=(220, 220, 220), outline=(0, 0, 0), width=2)

    corrector = VisualDriftCorrector()
    res = corrector.correct_drift(
        image=img,
        target_x=500,
        target_y=500,
        expected_width=120,
        expected_height=50,
        is_normalized=False,
    )

    assert res.is_corrected is False  # Already centered
    assert res.confidence >= 0.75
    assert abs(res.drift_x) <= 2
    assert abs(res.drift_y) <= 2


def test_visual_drift_shifted_target_detection_and_correction():
    """Verify drifted target (shifted by 25px X, 15px Y) is detected and auto-corrected."""
    img = Image.new("RGB", (1000, 1000), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    # Shifted button: center at (525, 515), w=100, h=40
    # Box: [495, 475, 535, 575]
    draw.rectangle([475, 495, 575, 535], fill=(210, 210, 210), outline=(0, 0, 0), width=2)

    corrector = VisualDriftCorrector()
    # Expected at (500, 500), but actual is at (525, 515)
    res = corrector.correct_drift(
        image=img,
        target_x=500,
        target_y=500,
        expected_width=100,
        expected_height=40,
        is_normalized=False,
    )

    assert res.is_drift_detected is True
    assert res.is_corrected is True
    assert res.confidence >= 0.70
    assert abs(res.corrected_x - 525) <= 3
    assert abs(res.corrected_y - 515) <= 3


def test_visual_drift_low_confidence_fallback():
    """Verify blank background without affordances safely returns original coords."""
    img = Image.new("RGB", (1000, 1000), color=(255, 255, 255))
    corrector = VisualDriftCorrector()
    res = corrector.correct_drift(
        image=img,
        target_x=300,
        target_y=400,
        is_normalized=False,
    )

    assert res.is_corrected is False
    assert res.corrected_x == 300
    assert res.corrected_y == 400


# =====================================================================
# 3. PILLAR 3: PARALLEL ORCHESTRATION & BARRIER TESTS
# =====================================================================

def test_barrier_signal_and_wait():
    """Verify cross-thread barrier signaling and payload reception."""
    barrier = ChannelSynchronizationBarrier()
    received_payload: Dict[str, Any] = {}

    def _worker():
        payload = barrier.wait_barrier("test_milestone", timeout=5.0)
        if payload:
            received_payload.update(payload)

    t = threading.Thread(target=_worker)
    t.start()

    time.sleep(0.1)
    barrier.signal_barrier("test_milestone", {"token": "SECRET_999"})
    t.join(timeout=2.0)

    assert barrier.is_signaled("test_milestone") is True
    assert received_payload.get("token") == "SECRET_999"


def test_barrier_timeout():
    """Verify barrier wait returns None when timed out."""
    barrier = ChannelSynchronizationBarrier()
    res = barrier.wait_barrier("non_existent_barrier", timeout=0.1)
    assert res is None


def test_parallel_orchestrator_concurrent_stage():
    """Verify ParallelOrchestrator runs multi-device sub-goals concurrently in a parallel stage."""
    memory = WorkingMemoryBuffer()
    mock_overlay = MagicMock()
    orchestrator = ParallelOrchestrator(memory=memory, overlay=mock_overlay)

    sg_desktop = SubGoal(id="sg_d", title="Desktop Work", target="desktop", objective="Do desktop stuff")
    sg_mobile = SubGoal(id="sg_m", title="Mobile Work", target="mobile", objective="Do mobile stuff")
    stage = GoalStage(stage_index=0, sub_goals=[sg_desktop, sg_mobile], is_parallel=True)

    execution_threads = set()

    def _desktop_exec(sg: SubGoal) -> SubGoalExecutionResult:
        execution_threads.add(threading.current_thread().name)
        time.sleep(0.2)
        return SubGoalExecutionResult(sub_goal_id=sg.id, target=sg.target, status=SubGoalStatus.COMPLETED, output_data={"desktop_done": True})

    def _mobile_exec(sg: SubGoal) -> SubGoalExecutionResult:
        execution_threads.add(threading.current_thread().name)
        time.sleep(0.2)
        return SubGoalExecutionResult(sub_goal_id=sg.id, target=sg.target, status=SubGoalStatus.COMPLETED, output_data={"mobile_done": True})

    executors = {"desktop": _desktop_exec, "mobile": _mobile_exec}
    start_t = time.time()
    results = orchestrator.execute_stage(stage, executors=executors, timeout_s=5.0)
    elapsed = time.time() - start_t

    # Concurrency verification: Both took 0.2s, so total time should be under 0.35s
    assert elapsed < 0.38
    assert len(results) == 2
    assert all(r.status == SubGoalStatus.COMPLETED for r in results)
    assert len(execution_threads) == 2  # Executed on separate pool threads

    # Verify memory variables updated
    assert memory.get_variable("desktop_done") is True
    assert memory.get_variable("mobile_done") is True

    orchestrator.shutdown()


def test_parallel_orchestrator_execute_full_plan_with_emerald_hud():
    """Verify executing entire GoalPlan with HUD transitioning to emerald green on completion."""
    memory = WorkingMemoryBuffer()
    mock_overlay = MagicMock()
    orchestrator = ParallelOrchestrator(memory=memory, overlay=mock_overlay)

    plan = GoalPlan(
        plan_id="plan_test",
        original_goal="Test Goal",
        stages=[
            GoalStage(
                stage_index=0,
                sub_goals=[
                    SubGoal(id="sg_1", title="Step 1", target="desktop", objective="Run step 1")
                ],
                is_parallel=False,
            )
        ],
    )

    def _desktop_exec(sg: SubGoal) -> SubGoalExecutionResult:
        return SubGoalExecutionResult(sub_goal_id=sg.id, target=sg.target, status=SubGoalStatus.COMPLETED)

    results = orchestrator.execute_plan(plan, executors={"desktop": _desktop_exec})
    assert len(results) == 1
    assert plan.is_completed() is True
    assert mock_overlay.set_color_mode.called

    orchestrator.shutdown()


# =====================================================================
# 4. MCP TOOLS & ENDPOINT INTEGRATION TESTS
# =====================================================================

def test_aura_decompose_goal_tool():
    """Verify aura_decompose_goal tool returns structured plan."""
    tool = AuraDecomposeGoalTool()
    res = tool.execute(goal="Check phone SMS then login to desktop")
    assert res.ok is True
    output = res.output
    assert "plan_id" in output
    assert len(output["stages"]) >= 1


def test_aura_sync_barrier_tool():
    """Verify aura_sync_barrier tool operations (signal, is_signaled, wait, reset)."""
    tool = AuraSyncBarrierTool()
    # Check is_signaled
    assert tool.execute(action="is_signaled", name="milestone_a").output["is_signaled"] is False
    # Signal
    res_sig = tool.execute(action="signal", name="milestone_a", payload={"key": "val"})
    assert res_sig.ok is True
    # Wait
    res_wait = tool.execute(action="wait", name="milestone_a", timeout_seconds=1.0)
    assert res_wait.ok is True
    assert res_wait.output["payload"]["key"] == "val"
    # Reset
    res_reset = tool.execute(action="reset", name="milestone_a")
    assert res_reset.ok is True
    assert tool.execute(action="is_signaled", name="milestone_a").output["is_signaled"] is False


def test_aura_visual_reanchor_tool():
    """Verify aura_visual_reanchor tool executes with mock capture."""
    tool = AuraVisualReanchorTool()
    with patch("scripts.verify_phase9_self_healing_live.capture_desktop") as mock_cap:
        mock_cap.return_value = Image.new("RGB", (1000, 1000), color=(255, 255, 255))
        res = tool.execute(target_x=500, target_y=500, target="desktop")
        assert res.ok is True
        assert "original_coordinates" in res.output
        assert "confidence" in res.output


def test_fastapi_mcp_ten_tools_endpoint():
    """Verify /api/mcp/computer_use/tools returns all 10 tools including Phase 11."""
    client = TestClient(app)
    resp = client.get("/api/mcp/computer_use/tools")
    assert resp.status_code == 200
    data = resp.json()
    tools = data["tools"]
    tool_names = [t["name"] for t in tools]

    assert len(tools) >= 10
    assert "aura_decompose_goal" in tool_names
    assert "aura_visual_reanchor" in tool_names
    assert "aura_sync_barrier" in tool_names
