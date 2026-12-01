"""
Unit & Integration Tests for AURA Phase 13:
Hierarchical Multi-Agent Swarm Collaboration & Continuous Trajectory Reflection
"""

import time
import pytest
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.swarm.iacb import (
    InterAgentCommunicationBus,
    SwarmMessage,
    MessageType,
    TaskDelegation,
    MilestoneReport,
    DataHandoff,
    AlertHalt,
)
from agent.swarm.workers import (
    DesktopSpecialistAgent,
    MobileSpecialistAgent,
    WebResearchSpecialistAgent,
    AutonomousSentinelAgent,
    PassiveStandbyViolationError,
)
from agent.swarm.coordinator import (
    AuraSwarmCoordinator,
    MissionState,
    SubMission,
)
from agent.reflection.invariants import (
    FrictionType,
    TrajectoryFrictionPoint,
    AppInvariant,
)
from agent.reflection.engine import TrajectoryReflectionEngine
from agent.cognitive.goal_decomposer import GoalPlan, GoalStage, SubGoal
from agent.security.audit_logger import TamperProofAuditLogger
from agent.security.governor import AuraSecurityGovernor, AuraRole
from tools.mcp_computer_use import (
    AuraSwarmDispatchTool,
    AuraSwarmStatusTool,
    AuraReflectTrajectoryTool,
)
from server.routes.computer_use_mcp import _computer_use_tools


def test_iacb_publish_and_poll_with_hmac():
    bus = InterAgentCommunicationBus()
    msg = TaskDelegation(
        source_agent="coordinator",
        target_agent="worker_mobile",
        payload={"action": "tap", "target": "search_icon"},
    )
    ok = bus.publish(msg)
    assert ok is True
    assert msg.hmac_signature != ""
    assert msg.verify(bus.secret_key) is True

    polled = bus.poll("worker_mobile", timeout=0.5)
    assert polled is not None
    assert polled.message_id == msg.message_id
    assert polled.payload["action"] == "tap"


def test_iacb_rejects_tampered_signature():
    bus = InterAgentCommunicationBus()
    msg = TaskDelegation(
        source_agent="coordinator",
        target_agent="worker_mobile",
        payload={"action": "tap"},
    )
    msg.sign(bus.secret_key)
    # Tamper with payload
    msg.payload["action"] = "format_disk"
    ok = bus.publish(msg, sign=False)
    assert ok is False


def test_iacb_loop_detection():
    bus = InterAgentCommunicationBus(max_hops=5)
    corr_id = "test_loop_corr"

    # Hop 1: A -> B
    m1 = SwarmMessage(source_agent="agent_a", target_agent="agent_b", correlation_id=corr_id)
    assert bus.publish(m1) is True

    # Hop 2: B -> A
    m2 = SwarmMessage(source_agent="agent_b", target_agent="agent_a", correlation_id=corr_id)
    assert bus.publish(m2) is True

    # Hop 3: A -> B
    m3 = SwarmMessage(source_agent="agent_a", target_agent="agent_b", correlation_id=corr_id)
    assert bus.publish(m3) is True

    # Hop 4: B -> A
    m4 = SwarmMessage(source_agent="agent_b", target_agent="agent_a", correlation_id=corr_id)
    assert bus.publish(m4) is True

    # Hop 5: A -> B again triggers cycle count suppression
    m5 = SwarmMessage(source_agent="agent_a", target_agent="agent_b", correlation_id=corr_id)
    ok = bus.publish(m5)
    assert ok is False


def test_desktop_specialist_passive_standby_enforcement():
    with TemporaryDirectory() as tmp_dir:
        ledger_path = Path(tmp_dir) / "audit_trail.jsonl"
        audit = TamperProofAuditLogger(log_file_path=ledger_path)
        bus = InterAgentCommunicationBus()
        desktop_worker = DesktopSpecialistAgent(
            agent_id="worker_desktop",
            bus=bus,
            audit_logger=audit,
            passive_mode=True,
        )

        # 1. Read-only inspection passes safely
        res_inspect = desktop_worker.execute_sub_goal({"action_type": "inspect", "tool_name": "desktop_inspect"})
        assert res_inspect["status"] == "SUCCESS"

        # 2. Synthetic click without auth token raises PassiveStandbyViolationError
        with pytest.raises(PassiveStandbyViolationError):
            desktop_worker.execute_sub_goal({"action_type": "click", "tool_name": "aura_mouse_click"})

        # Verify incident logged to audit ledger
        recent = audit.get_recent_entries(limit=5)
        assert len(recent) >= 1
        assert recent[-1].verdict == "BLOCKED_PASSIVE_STANDBY"

        # 3. Explicit user override token allows execution
        res_override = desktop_worker.execute_sub_goal({
            "action_type": "click",
            "tool_name": "aura_mouse_click",
            "session_token": "AUTH_USER_OVERRIDE_SECURE_TOKEN",
        })
        assert res_override["status"] == "SUCCESS"


def test_mobile_specialist_execution():
    bus = InterAgentCommunicationBus()
    mobile_worker = MobileSpecialistAgent(agent_id="worker_mobile", bus=bus, device_serial="emulator-5554")
    res = mobile_worker.execute_sub_goal({
        "action_type": "swipe",
        "tool_name": "aura_mobile_gesture",
        "arguments": {"gesture_type": "swipe", "waypoints": [[500, 1000], [500, 300]]},
    })
    assert res["status"] == "SUCCESS"
    assert res["target_device"] == "emulator-5554"


def test_web_research_specialist_execution():
    bus = InterAgentCommunicationBus()
    web_worker = WebResearchSpecialistAgent(agent_id="worker_web", bus=bus)
    res = web_worker.execute_sub_goal({
        "query": "battery optimization android 15",
        "mode": "extract",
        "correlation_id": "test_web_corr",
    })
    assert res["status"] == "SUCCESS"
    assert res["extracted_items_count"] == 1
    # Check that DataHandoff was published on bus
    history = bus.get_history(correlation_id="test_web_corr")
    assert any(m.message_type == MessageType.DATA_HANDOFF for m in history)


def test_sentinel_detects_circular_delegation():
    bus = InterAgentCommunicationBus()
    sentinel = AutonomousSentinelAgent(agent_id="sentinel_security", bus=bus)

    corr_id = "test_circular_corr"
    # Coordinator -> worker_mobile
    m1 = TaskDelegation(source_agent="coordinator", target_agent="worker_mobile", correlation_id=corr_id)
    bus.publish(m1)
    # worker_mobile -> worker_desktop
    m2 = TaskDelegation(source_agent="worker_mobile", target_agent="worker_desktop", correlation_id=corr_id)
    bus.publish(m2)
    # worker_desktop -> worker_mobile (CYCLE!)
    m3 = TaskDelegation(source_agent="worker_desktop", target_agent="worker_mobile", correlation_id=corr_id)
    bus.publish(m3)

    assert len(sentinel.anomalies_detected) >= 1
    assert sentinel.anomalies_detected[0]["type"] == "CIRCULAR_DELEGATION_LOOP"


def test_sentinel_detects_dangerous_payload():
    bus = InterAgentCommunicationBus()
    sentinel = AutonomousSentinelAgent(agent_id="sentinel_security", bus=bus)

    bad_msg = TaskDelegation(
        source_agent="malicious_agent",
        target_agent="worker_desktop",
        payload={"command": "rm -rf /root/data"},
    )
    bus.publish(bad_msg)

    assert any(a["type"] == "DANGEROUS_PAYLOAD_DETECTED" for a in sentinel.anomalies_detected)


def test_sentinel_logs_to_audit_ledger():
    with TemporaryDirectory() as tmp_dir:
        ledger_path = Path(tmp_dir) / "audit_trail.jsonl"
        audit = TamperProofAuditLogger(log_file_path=ledger_path)
        bus = InterAgentCommunicationBus()
        sentinel = AutonomousSentinelAgent(bus=bus, audit_logger=audit)

        msg = TaskDelegation(
            source_agent="coordinator",
            target_agent="worker_web",
            payload={"query": "AURA swarm architecture"},
        )
        bus.publish(msg)

        assert audit.count() >= 1
        valid, _ = audit.verify_chain_integrity()
        assert valid is True


def test_swarm_coordinator_mission_dispatch_and_execution():
    bus = InterAgentCommunicationBus()
    coordinator = AuraSwarmCoordinator(bus=bus)
    desktop = DesktopSpecialistAgent(bus=bus)
    mobile = MobileSpecialistAgent(bus=bus)
    web = WebResearchSpecialistAgent(bus=bus)
    sentinel = AutonomousSentinelAgent(bus=bus)

    coordinator.register_worker(desktop)
    coordinator.register_worker(mobile)
    coordinator.register_worker(web)
    coordinator.register_worker(sentinel)

    # Build 2-stage plan: Stage 1 = Web research; Stage 2 = Mobile update
    sg1 = SubGoal(
        id="sg_web_1",
        title="Query battery specs",
        target="web",
        objective="Extract specs",
        channel="web",
        metadata={"inputs": {"query": "android 15 battery specs"}, "action_type": "extract"},
    )
    sg2 = SubGoal(
        id="sg_mobile_2",
        title="Navigate battery settings",
        target="mobile",
        objective="Tap settings",
        channel="mobile",
        metadata={"inputs": {"action_type": "tap", "tool_name": "aura_mobile_gesture"}, "action_type": "tap"},
    )
    stage1 = GoalStage(stage_index=0, sub_goals=[sg1], is_parallel=False)
    stage2 = GoalStage(stage_index=1, sub_goals=[sg2], is_parallel=False)
    plan = GoalPlan(plan_id="plan_test_01", original_goal="Retrieve battery specs and verify on mobile", stages=[stage1, stage2])

    mission = coordinator.create_mission_from_plan(plan.original_goal, plan)
    assert len(mission.stages) == 2

    # Execute mission
    completed_mission = coordinator.execute_mission(mission, timeout_s=10.0)
    assert completed_mission.status == "COMPLETED"
    assert len(completed_mission.stages[0]) == 1
    assert completed_mission.stages[0][0].status == "COMPLETED"
    assert completed_mission.stages[1][0].status == "COMPLETED"


def test_swarm_coordinator_halts_on_alert():
    bus = InterAgentCommunicationBus()
    coordinator = AuraSwarmCoordinator(bus=bus)
    sentinel = AutonomousSentinelAgent(bus=bus)
    coordinator.register_worker(sentinel)

    mission = MissionState(
        mission_id="mission_halt_test",
        goal="Simulated mission with halt",
        status="RUNNING",
    )
    coordinator.missions[mission.mission_id] = mission

    # Emit AlertHalt
    alert = AlertHalt(
        source_agent="sentinel_security",
        target_agent="*",
        payload={"reason": "Security violation detected"},
    )
    bus.publish(alert)

    assert mission.status == "HALTED"
    assert mission.halt_reason == "Security violation detected"


def test_trajectory_reflection_detects_friction():
    with TemporaryDirectory() as tmp_dir:
        store_path = Path(tmp_dir) / "app_invariants.json"
        engine = TrajectoryReflectionEngine(store_path=store_path)

        steps = [
            {"target_app": "com.android.settings", "latency_ms": 2500, "settle_needed_ms": 1600},
            {"target_app": "com.android.settings", "drift_px": 55.0},
            {"target_app": "com.android.settings", "retry_count": 2},
            {"target_app": "com.android.settings", "popup_detected": True},
        ]

        frictions = engine.detect_friction_points(steps)
        assert len(frictions) == 4
        f_types = {f.friction_type for f in frictions}
        assert FrictionType.SETTLE_DELAY in f_types
        assert FrictionType.VISUAL_DRIFT in f_types
        assert FrictionType.RECOVERY_LOOP in f_types
        assert FrictionType.PERMISSION_POPUP in f_types


def test_trajectory_reflection_updates_app_invariants():
    with TemporaryDirectory() as tmp_dir:
        store_path = Path(tmp_dir) / "app_invariants.json"
        engine = TrajectoryReflectionEngine(store_path=store_path)

        steps = [
            {"target_app": "opera.exe", "latency_ms": 2200, "settle_needed_ms": 1500},
            {"target_app": "opera.exe", "drift_px": 42.0},
            {"target_app": "opera.exe", "popup_detected": True},
        ]

        report = engine.reflect_on_trajectory(
            trajectory_id="traj_opera_01",
            steps=steps,
            goal="Open Opera and navigate to dashboard",
        )

        assert report.friction_count == 3
        assert len(report.extracted_invariants) == 1
        inv = report.extracted_invariants[0]
        assert inv.app_id == "opera.exe"
        assert inv.recommended_settle_ms >= 1800
        assert inv.requires_scrim_dismiss is True
        assert inv.drift_tolerance_px >= 42.0 * 1.1

        # Check persisted file
        assert store_path.exists()
        reloaded_engine = TrajectoryReflectionEngine(store_path=store_path)
        reloaded_inv = reloaded_engine.get_invariant("opera.exe")
        assert reloaded_inv is not None
        assert reloaded_inv.recommended_settle_ms == inv.recommended_settle_ms


def test_mcp_phase13_tools_registered():
    assert len(_computer_use_tools) >= 16
    assert "aura_swarm_dispatch" in _computer_use_tools
    assert "aura_swarm_status" in _computer_use_tools
    assert "aura_reflect_trajectory" in _computer_use_tools

    # Test RBAC Governor registration
    gov = AuraSecurityGovernor()
    assert "aura_swarm_dispatch" in gov.TOOL_PERMISSIONS
    assert "aura_swarm_status" in gov.TOOL_PERMISSIONS
    assert "aura_reflect_trajectory" in gov.TOOL_PERMISSIONS


def test_mcp_swarm_dispatch_tool_execution():
    tool = AuraSwarmDispatchTool()
    res = tool.execute(goal="Check settings on mobile companion", timeout_s=10)
    assert res.ok is True
    assert "mission_id" in res.output
    assert res.output["status"] == "COMPLETED"


def test_mcp_reflect_trajectory_tool_execution():
    tool = AuraReflectTrajectoryTool()
    steps = [
        {"target_app": "com.android.settings", "settle_needed_ms": 1200},
    ]
    res = tool.execute(trajectory_id="traj_mcp_test", goal="Test trajectory reflection", steps=steps)
    assert res.ok is True
    assert res.output["trajectory_id"] == "traj_mcp_test"
    assert res.output["friction_count"] >= 1
