"""Fake-device integration through the real coordinator, ToolExecutor and gateway."""

import threading
import time
from dataclasses import replace

from agent.jev.coordinator import AgentJevCoordinator
from agent.jev.adapter import AgentJevClient
from agent.jev.models import ChoiceAnswer, JevDecision, JevTaskStatus
from core.capabilities import registry as cap_reg
from core.capabilities.models import Capability, CapabilityState
from server.device_gateway import DeviceGateway, configure_device_gateway
from tools.base import ToolRisk
from tools.executor import ToolExecutor, ToolPolicy
from tools.providers.android_bridge import GatewayDeviceBridge
from tools.providers.android_provider import AndroidProvider
from tools.registry import ToolRegistry


def _next_invocation(gateway, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        invocation = gateway.poll()
        if invocation is not None:
            return invocation
        time.sleep(0.01)
    return None


def _lifecycle_snapshot(invocation, *, status, attempts, recoveries, observations, calls, version):
    context = invocation.action_context
    return {
        "logical_run_id": context["logical_run_id"],
        "logical_action_id": context["logical_action_id"],
        "recovery_step_id": context.get("recovery_step_id"),
        "tool_call_id": invocation.tool_call_id,
        "invocation_id": invocation.invocation_id,
        "candidate_set_hash": context["candidate_set_hash"],
        "candidate_id": context["candidate_id"],
        "status": status,
        "logical_action_attempts": attempts,
        "max_logical_action_attempts": 2,
        "recovery_steps": recoveries,
        "max_recovery_steps": 2,
        "observation_count": observations,
        "max_observations": 3,
        "tool_invocations": calls,
        "max_tool_invocations": 8,
        "recovery_budget_remaining": 2 - recoveries,
        "cancelled": False,
        "stale": False,
        "terminal": status == "SUCCEEDED",
        "state_version": version,
        "verification_status": "VERIFIED" if status == "SUCCEEDED" else "NOT_REQUESTED",
    }


class _DeterministicAgentJevClient(AgentJevClient):
    """TEST ONLY: choose only IDs in Aura-authored bounded candidate sets."""

    def __init__(self):
        self.calls = []

    def evaluate(self, *, state, questions):
        self.calls.append((state, questions))
        question = questions[0]

        if question.id == "candidate_selection":
            bounded_ids = set(question.options)
            assert bounded_ids == {"cand_0", "cand_1"}
            return JevDecision(answers={"candidate_selection": ChoiceAnswer(
                id="candidate_selection", value="cand_0", top_probability=0.99,
                margin=0.98, probabilities={"cand_0": 0.99, "cand_1": 0.01},
            )}, latency_ms=1)

        if question.id == "recovery_selection":
            bounded_ids = set(question.options)
            assert "recovery_0" in bounded_ids
            return JevDecision(answers={"recovery_selection": ChoiceAnswer(
                id="recovery_selection", value="recovery_0", top_probability=0.98,
                margin=0.90,
                probabilities={candidate_id: (0.98 if candidate_id == "recovery_0" else 0.02)
                               for candidate_id in bounded_ids},
            )}, latency_ms=1)

        raise AssertionError(f"unexpected AgentJev question in deterministic fixture: {question.id}")


def test_real_coordinator_executor_and_gateway_keep_one_action_through_fake_recovery(monkeypatch):
    gateway = DeviceGateway()
    gateway._require_heartbeat = False
    configure_device_gateway(gateway)
    monkeypatch.setattr(
        "server.tool_consent.get_consent_store",
        lambda: type("NoConsent", (), {"is_approved": lambda self, name: False})(),
    )

    registry = ToolRegistry()
    provider = AndroidProvider(GatewayDeviceBridge())
    assert provider.register_into(registry) > 0
    assert all(registry.has(name) for name in ("android.tap", "android.find_node", "android.get_ui_tree"))

    for tool in registry.all():
        capability = getattr(tool, "capability", None)
        if capability:
            cap_reg.register(Capability(
                capability,
                capability,
                "fake integration capability",
                "android",
                availability_state=CapabilityState.AVAILABLE,
            ))

    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset(registry.names()),
            auto_approve=frozenset({ToolRisk.SAFE}),
        ),
    )
    jev = _DeterministicAgentJevClient()
    coordinator = AgentJevCoordinator(
        client=jev,
        registry=registry,
        executor=executor,
        confidence_threshold=0.60,
        margin_threshold=0.10,
    )

    # TEST ONLY: the production CandidateBuilder returns one structured
    # candidate for this request. Add a second, schema-validated read option
    # so the real coordinator exercises its candidate-ID ChoiceQuestion path.
    real_build_candidates = coordinator.candidate_builder.build_candidates

    def build_gate_a_candidates(*, intent, parameters=None, task_id=""):
        candidates, clarification = real_build_candidates(
            intent=intent, parameters=parameters, task_id=task_id,
        )
        if len(candidates) == 1 and candidates[0].candidate_id == "cand_0":
            observation = coordinator.candidate_builder._materialize_candidate(
                "android.get_ui_tree", {}, "Observe the current UI before tapping",
            )
            assert observation is not None
            candidates = [*candidates, replace(observation, candidate_id="cand_1")]
        return candidates, clarification

    monkeypatch.setattr(
        coordinator.candidate_builder, "build_candidates", build_gate_a_candidates,
    )

    calls = []
    worker_errors = []

    def fake_android_poller():
        try:
            for call_index in range(1, 4):
                invocation = _next_invocation(gateway)
                assert invocation is not None, "the gateway never queued the expected invocation"
                context = invocation.action_context
                assert context is not None
                assert invocation.to_dict()["action_context"] == context
                calls.append(invocation)
                if call_index == 1:
                    report = {
                        "ok": False,
                        "run_id": invocation.run_id,
                        "tool_call_id": invocation.tool_call_id,
                        "invocation_id": invocation.invocation_id,
                        "tool": invocation.tool,
                        "error": {"code": "NODE_NOT_FOUND", "message": "Settings node not found"},
                        "action_lifecycle": _lifecycle_snapshot(
                            invocation, status="RECOVERY_ALLOWED", attempts=1, recoveries=0,
                            observations=0, calls=1, version=3,
                        ),
                    }
                    assert invocation.tool == "android.tap"
                elif call_index == 2:
                    report = {
                        "ok": True,
                        "run_id": invocation.run_id,
                        "tool_call_id": invocation.tool_call_id,
                        "invocation_id": invocation.invocation_id,
                        "tool": invocation.tool,
                        "result": {"nodes": [{"text": "Settings"}]},
                        "observation_id": "obs_recovery_00000001",
                        "action_lifecycle": _lifecycle_snapshot(
                            invocation, status="RECOVERY_ALLOWED", attempts=1, recoveries=1,
                            observations=1, calls=2, version=6,
                        ),
                    }
                    assert invocation.tool in ("android.find_node", "android.get_ui_tree")
                else:
                    report = {
                        "ok": True,
                        "run_id": invocation.run_id,
                        "tool_call_id": invocation.tool_call_id,
                        "invocation_id": invocation.invocation_id,
                        "tool": invocation.tool,
                        "result": {"tapped": True},
                        "observation_id": "obs_verified_00000001",
                        "postcondition": {"verified": True, "detail": "Settings opened"},
                        "action_lifecycle": _lifecycle_snapshot(
                            invocation, status="SUCCEEDED", attempts=2, recoveries=1,
                            observations=1, calls=3, version=9,
                        ),
                    }
                    assert invocation.tool == "android.tap"
                gateway.complete(invocation.invocation_id, report)
        except Exception as exc:
            worker_errors.append(exc)

    pending = coordinator.coordinate(
        "Tap the Settings button",
        parameters={"tool": "android.tap", "arguments": {"text": "Settings"}},
    )
    assert pending.status == JevTaskStatus.PENDING_CONFIRMATION.value, (
        f"local AgentJev did not accept the initial candidate: {pending!r}; "
        f"decisions={getattr(jev, 'calls', [])!r}"
    )
    worker = threading.Thread(target=fake_android_poller, daemon=True)
    worker.start()
    try:
        result = coordinator.coordinate(
            "",
            session_id=pending.session_id,
            confirmation_id=pending.confirmation_id,
            action="confirm",
        )
    finally:
        worker.join(timeout=8)
        configure_device_gateway(None)

    assert not worker.is_alive()
    assert worker_errors == []
    assert result.status == JevTaskStatus.SUCCESS.value
    assert result.verified is True
    assert result.action_lifecycle["status"] == "SUCCEEDED"
    assert result.logical_action_id == calls[0].action_context["logical_action_id"]
    assert [call.tool for call in calls] == ["android.tap", calls[1].tool, "android.tap"]
    assert len({call.invocation_id for call in calls}) == 3
    assert len({call.tool_call_id for call in calls}) == 3
    assert all(call.action_context["logical_action_id"] == result.logical_action_id for call in calls)
    assert calls[0].action_context["candidate_id"] == "cand_0"
    assert calls[1].action_context["candidate_id"] == "recovery_0"
    assert calls[0].action_context["kind"] == "ACTION"
    assert calls[1].action_context["kind"] == "RECOVERY"
    assert calls[1].action_context["counts_as_observation"] is True
    assert calls[1].action_context["recovery_step_id"]
    assert calls[2].action_context["recovery_step_id"] is None
    assert calls[0].action_context["candidate_set_hash"] != calls[1].action_context["candidate_set_hash"]
    assert calls[0].action_context["expected_state_version"] == 0
    assert calls[1].action_context["expected_state_version"] == 3
    assert calls[2].action_context["expected_state_version"] == 6
    assert len(jev.calls) == 2
    assert set(jev.calls[0][1][0].options) == {"cand_0", "cand_1"}
    assert jev.calls[0][1][0].id == "candidate_selection"
    assert jev.calls[1][0]["logical_action_id"] == result.logical_action_id
    assert any(
        candidate["candidate_id"] == "recovery_0"
        for candidate in jev.calls[1][0]["candidates"]
    )
