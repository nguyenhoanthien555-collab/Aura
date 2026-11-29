from types import SimpleNamespace
import threading

from agent.safety_gate import ActionSafetyGate, SafetyVerdict, RiskCategory
from agent.swarm.coordinator import AuraSwarmCoordinator, MissionState, SubMission
from agent.swarm.live_voice_bridge import LiveVoiceBridge, BridgeStatus
from voice.duplex.barge_in import InterruptionEvent
from voice.duplex.live_orchestrator import TurnlessLiveOrchestrator
from scripts.verify_phase17_voice_world_model_live import run_phase17_verification


class BlockingCoordinator:
    def __init__(self):
        self.created = []
        self.started = threading.Event()
        self.release = threading.Event()

    def create_mission_from_plan(self, goal, plan):
        mission = SimpleNamespace(mission_id="swarm-1", status="PENDING")
        self.created.append(mission)
        return mission

    def execute_mission(self, mission):
        mission.status = "RUNNING"
        self.started.set()
        assert self.release.wait(2)
        return mission

    def halt_mission(self, mission_id, reason):
        assert mission_id == "swarm-1"
        self.created[0].status = "HALTED"
        self.release.set()


def test_voice_dispatches_and_barge_in_cancels_the_bound_mission():
    coordinator = BlockingCoordinator()
    bridge = LiveVoiceBridge(swarm_coordinator=coordinator)
    record = bridge.delegate_voice_goal("Inspect settings")
    try:
        assert coordinator.started.wait(1)
        assert record.swarm_mission_id == "swarm-1"
        bridge.on_voice_barge_in(InterruptionEvent(
            event_id="cut", timestamp=0, user_speech_duration_ms=80, cut_latency_ms=1,
        ))
        assert coordinator.created[0].status == "HALTED"
        assert record.status == BridgeStatus.HALTED_BY_USER
    finally:
        coordinator.release.set()


def test_hazardous_voice_goal_cannot_dispatch_before_confirmation():
    coordinator = BlockingCoordinator()
    bridge = LiveVoiceBridge(swarm_coordinator=coordinator)
    record = bridge.delegate_voice_goal("factory reset")
    assert record.status == BridgeStatus.AWAITING_VOICE_HITL
    assert coordinator.created == []
    bridge.resolve_voice_hitl(record.mission_id, False)
    assert coordinator.created == []


def test_bridge_preserves_orchestrator_interruption_history():
    orchestrator = TurnlessLiveOrchestrator()
    bridge = LiveVoiceBridge(orchestrator=orchestrator)
    orchestrator.speak_response("Original response")
    orchestrator.barge_in.on_interrupted_hook(InterruptionEvent(
        event_id="cut", timestamp=0, user_speech_duration_ms=80, cut_latency_ms=1,
    ))
    assert orchestrator.dialogue_history[0].was_interrupted is True


def test_world_model_network_hazard_reaches_the_runtime_safety_gate():
    gate = ActionSafetyGate()
    result = gate.evaluate_android_snapshot({}, "android.tap", {"label": "turn off wifi"})
    assert result.verdict == SafetyVerdict.REQUIRE_CONFIRMATION
    assert result.category == RiskCategory.NETWORK_ISOLATION
    assert result.details["hazard"]["is_hazard"] is True
    credential = gate.evaluate_android_snapshot({}, "android.tap", {"label": "show seed phrase"})
    assert credential.verdict == SafetyVerdict.BLOCK


def test_missing_or_silent_workers_cannot_complete_a_mission():
    coordinator = AuraSwarmCoordinator()
    sub = SubMission("sub", "missing", {})
    mission = MissionState("m", "test", stages=[[sub]])
    assert coordinator.execute_mission(mission, timeout_s=0).status == "FAILED"
    assert sub.status == "FAILED"
    coordinator.workers["silent"] = SimpleNamespace(role="DESKTOP_SPECIALIST")
    silent = SubMission("silent-sub", "silent", {})
    mission = MissionState("m2", "test", stages=[[silent]])
    assert coordinator.execute_mission(mission, timeout_s=0).status == "FAILED"
    assert "Timed out" in silent.error


def test_validation_does_not_promote_synthetic_audio_to_hardware_proof(tmp_path):
    report = run_phase17_verification(tmp_path / "report.json")
    assert report["logic_validation"]["status"] == "PASS"
    assert report["hardware_acceptance"]["status"] == "NOT_VERIFIED"
    assert report["logic_validation"]["control_path_elapsed_ms"] >= 80


def test_world_model_hazard_stops_runtime_before_executor(monkeypatch):
    from unittest.mock import MagicMock
    from agent.computer_use_runtime import ComputerUseRuntime, RunStatus
    from tests.test_safety_gate import DummyTool
    from tools.base import ToolRisk
    from tools.registry import ToolRegistry

    registry = ToolRegistry()
    registry.register(DummyTool(name="click_mouse", risk=ToolRisk.DANGEROUS))
    llm = MagicMock()
    llm.generate_with_tools.return_value = SimpleNamespace(
        wants_tools=True, text="", tool_calls=[SimpleNamespace(
            call_id="network", name="click_mouse",
            arguments={"x": 100, "y": 100, "label": "turn off wifi"},
        )],
    )
    runtime = ComputerUseRuntime(
        llm=llm, registry=registry, safety_gate=ActionSafetyGate(), enable_hud=False,
        capture_func=lambda: ("dGVzdA==", "image/jpeg", 1920, 1080),
    )
    executor = MagicMock()
    monkeypatch.setattr(runtime.executor, "execute", executor)
    run = runtime.start_run("Inspect network")
    directive = runtime.advance(run)
    assert directive.kind == "pause_confirmation"
    assert run.status == RunStatus.PAUSED_CONFIRMATION
    assert run.pending_confirmation["category"] == "network_isolation"
    executor.assert_not_called()


def test_swipe_is_not_misclassified_as_wipe():
    from agent.cognitive.world_model import HazardClassifier
    assert HazardClassifier().assess_action("", "android.swipe").is_hazard is False
    assert HazardClassifier().assess_action("wipe data", "android.tap").is_hazard is True
