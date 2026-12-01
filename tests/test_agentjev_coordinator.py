"""
Unit and Integration Tests for AgentJevCoordinator and Candidate Construction.
"""

from unittest.mock import MagicMock
import pytest

from tools.base import Tool, ToolResult, ToolRisk, Parameter
from tools.outcome import Evidence, EvidenceKind, SideEffect, ToolStatus
from tools.registry import ToolRegistry
from tools.executor import ToolExecutor, ToolPolicy
from agent.jev.adapter import AgentJevClient
from agent.jev.candidate import CandidateBuilder
from agent.jev.coordinator import AgentJevCoordinator
from agent.jev.errors import (
    AgentJevOverContextError,
    AgentJevTimeoutError,
    AgentJevUnavailableError,
)
from agent.jev.models import (
    ActionCandidate,
    BooleanAnswer,
    ChoiceAnswer,
    JevDecision,
    JevTaskResult,
    JevTaskStatus,
)


from core.capabilities import registry as cap_reg
from core.capabilities.models import Capability


class MockSafeTool(Tool):
    name = "current_time"
    description = "Get current time"
    risk = ToolRisk.SAFE
    side_effect = SideEffect.READ_ONLY
    capability = "system.time"
    parameters = (Parameter("format", "Time format", required=False, type="string"),)

    def execute(self, **kwargs):
        return ToolResult(ok=True, output="2026-10-03 22:00:00", tool=self.name)


class MockDangerousTool(Tool):
    name = "android.toggle_flashlight"
    description = "Toggle device torch"
    risk = ToolRisk.DANGEROUS
    capability = "android.flashlight"
    parameters = (Parameter("enabled", "Torch state", required=True, type="boolean"),)

    def execute(self, **kwargs):
        enabled = kwargs.get("enabled", True)
        return ToolResult(
            ok=True,
            output=f"Torch set to {enabled}",
            tool=self.name,
            evidence=(
                Evidence(
                    kind=EvidenceKind.POSTCONDITION,
                    source="torch_manager",
                    verified=True,
                    detail=f"torch_enabled={enabled}",
                ),
            ),
        )


class MockSystemInformationTool(Tool):
    name = "system_information"
    description = "Get system information"
    risk = ToolRisk.SAFE
    side_effect = SideEffect.READ_ONLY
    capability = "system.info"

    def execute(self, **kwargs):
        return ToolResult(ok=True, output="Test system", tool=self.name)


class MockAlarmTool(Tool):
    name = "android.set_alarm"
    description = "Set alarm clock"
    risk = ToolRisk.DANGEROUS
    capability = "android.alarm"
    parameters = (
        Parameter("hour", "Hour", required=True, type="integer"),
        Parameter("minute", "Minute", required=True, type="integer"),
        Parameter("label", "Label", required=False, type="string"),
    )

    def execute(self, **kwargs):
        h = kwargs.get("hour")
        m = kwargs.get("minute")
        return ToolResult(
            ok=True,
            output=f"Alarm scheduled at {h:02d}:{m:02d}",
            tool=self.name,
            evidence=(
                Evidence(
                    kind=EvidenceKind.POSTCONDITION,
                    source="alarm_scheduler",
                    verified=True,
                    detail=f"alarm_{h}_{m}",
                ),
            ),
        )


from core.capabilities.models import Capability, CapabilityState


@pytest.fixture
def mock_registry():
    cap_reg.register(Capability("system.time", "Time", "Clock", "temporal", availability_state=CapabilityState.AVAILABLE))
    cap_reg.register(Capability("system.info", "System", "System information", "system", availability_state=CapabilityState.AVAILABLE))
    cap_reg.register(Capability("android.flashlight", "Torch", "Flashlight", "hardware", availability_state=CapabilityState.AVAILABLE))
    cap_reg.register(Capability("android.alarm", "Alarm", "Alarm clock", "scheduling", availability_state=CapabilityState.AVAILABLE))

    from server.device_gateway import get_device_gateway
    gw = get_device_gateway()
    gw._require_heartbeat = False
    gw.heartbeat("test_device", capabilities={"android.flashlight": True, "android.alarm": True})

    reg = ToolRegistry()
    reg.register(MockSafeTool())
    reg.register(MockSystemInformationTool())
    reg.register(MockDangerousTool())
    reg.register(MockAlarmTool())
    return reg


@pytest.fixture
def mock_executor(mock_registry):
    return ToolExecutor(
        registry=mock_registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset(mock_registry.names()),
            auto_approve=frozenset({ToolRisk.SAFE}),
        ),
    )


class TestCandidateBuilder:

    def test_build_safe_clock_candidate(self, mock_registry):
        builder = CandidateBuilder(mock_registry)
        candidates, clarification = builder.build_candidates("Bây giờ là mấy giờ rồi?")
        assert clarification is None
        assert len(candidates) == 1
        assert candidates[0].tool == "current_time"
        assert candidates[0].risk == ToolRisk.SAFE
        assert candidates[0].confirmation_required is False

    def test_build_alarm_candidate_valid_time(self, mock_registry):
        builder = CandidateBuilder(mock_registry)
        candidates, clarification = builder.build_candidates("Đặt báo thức lúc 7h30 để đi làm")
        assert clarification is None
        assert len(candidates) == 1
        cand = candidates[0]
        assert cand.tool == "android.set_alarm"
        assert cand.arguments == {"hour": 7, "minute": 30, "label": "đi làm"}
        assert cand.risk == ToolRisk.DANGEROUS
        assert cand.confirmation_required is True

    def test_build_alarm_candidate_missing_time_requests_clarification(self, mock_registry):
        builder = CandidateBuilder(mock_registry)
        candidates, clarification = builder.build_candidates("Aura ơi đặt báo thức giúp tôi")
        assert len(candidates) == 0
        assert clarification is not None
        assert "mấy giờ" in clarification

    def test_unsupported_freeform_intent(self, mock_registry):
        builder = CandidateBuilder(mock_registry)
        candidates, clarification = builder.build_candidates("Hãy nấu cho tôi một bát phở bò")
        assert len(candidates) == 0
        assert "không nằm trong tập năng lực" in clarification

    def test_structured_tool_cannot_escape_supported_allowlist(self, mock_registry):
        builder = CandidateBuilder(mock_registry)
        candidates, clarification = builder.build_candidates(
            "", parameters={"tool": "security.read_keys", "arguments": {}}
        )
        assert candidates == []
        assert "không nằm trong danh sách hỗ trợ" in clarification

    def test_structured_candidate_has_stable_candidate_identity(self, mock_registry):
        builder = CandidateBuilder(mock_registry)
        candidates, clarification = builder.build_candidates(
            "", parameters={"tool": "current_time", "arguments": {}}
        )
        assert clarification is None
        assert len(candidates) == 1
        assert candidates[0].candidate_id == "cand_0"

    def test_ambiguous_flashlight_request_requires_clarification(self, mock_registry):
        builder = CandidateBuilder(mock_registry)
        candidates, clarification = builder.build_candidates("Đèn pin")
        assert candidates == []
        assert clarification == "Bạn muốn bật hay tắt đèn pin?"

    def test_explicit_phone_flashlight_request_is_not_also_classified_as_battery(
        self, mock_registry
    ):
        builder = CandidateBuilder(mock_registry)
        candidates, clarification = builder.build_candidates("Tắt đèn pin điện thoại nhé.")

        assert clarification is None
        assert len(candidates) == 1
        assert candidates[0].tool == "android.toggle_flashlight"
        assert candidates[0].arguments == {"enabled": False}


class TestAgentJevCoordinator:

    def test_aligned_tool_executes_after_boolean_alignment_check(self, mock_registry, mock_executor):
        mock_client = MagicMock(spec=AgentJevClient)
        mock_client.evaluate.return_value = JevDecision(
            answers={
                "candidate_alignment": BooleanAnswer(
                    id="candidate_alignment",
                    value=True,
                    probability=0.98,
                    probabilities={"true": 0.98, "false": 0.02},
                )
            },
            latency_ms=45.0,
        )

        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
        )

        result: JevTaskResult = coordinator.coordinate("Mấy giờ rồi?")
        assert result.status == JevTaskStatus.SUCCESS.value
        assert result.tool == "current_time"
        assert "2026-10-03" in result.summary
        assert mock_client.evaluate.called

    def test_compound_request_does_not_silently_select_only_one_action(self, mock_registry, mock_executor):
        mock_executor.execute = MagicMock(wraps=mock_executor.execute)
        mock_client = MagicMock(spec=AgentJevClient)
        # A multi-action request offers only its fully materialized safe candidates.
        mock_client.evaluate.return_value = JevDecision(
            answers={
                "candidate_selection": ChoiceAnswer(
                    id="candidate_selection",
                    value="cand_0",
                    top_probability=0.85,
                    margin=0.70,
                    probabilities={"cand_0": 0.85, "cand_1": 0.15},
                )
            },
            latency_ms=52.0,
        )

        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
            confidence_threshold=0.60,
            margin_threshold=0.10,
        )

        result: JevTaskResult = coordinator.coordinate("What time is it and show system information?")
        assert result.status == JevTaskStatus.CLARIFICATION_NEEDED.value
        assert "nhiều hành động độc lập" in result.summary
        mock_client.evaluate.assert_not_called()
        mock_executor.execute.assert_not_called()

    def test_choice_executes_only_the_selected_aura_candidate_with_its_original_arguments(
        self, mock_registry, mock_executor, monkeypatch
    ):
        candidates = [
            ActionCandidate(
                candidate_id="cand_0",
                tool="system_information",
                arguments={},
                description="Read system information",
            ),
            ActionCandidate(
                candidate_id="cand_1",
                tool="current_time",
                arguments={"format": "iso"},
                description="Read the current time in ISO format",
            ),
        ]
        mock_executor.execute = MagicMock(wraps=mock_executor.execute)
        mock_client = MagicMock(spec=AgentJevClient)
        mock_client.evaluate.return_value = JevDecision(
            answers={
                "candidate_selection": ChoiceAnswer(
                    id="candidate_selection",
                    value="cand_1",
                    top_probability=0.92,
                    margin=0.81,
                    probabilities={"cand_0": 0.08, "cand_1": 0.92},
                )
            },
            latency_ms=1.0,
        )
        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
        )
        monkeypatch.setattr(
            coordinator.candidate_builder,
            "build_candidates",
            lambda **_kwargs: (candidates, None),
        )

        result = coordinator.coordinate("Choose the requested bounded action")

        assert result.status == JevTaskStatus.SUCCESS.value
        assert result.candidate_id == "cand_1"
        assert result.tool == "current_time"
        assert result.arguments == {"format": "iso"}
        mock_executor.execute.assert_called_once_with("current_time", {"format": "iso"})
        question = mock_client.evaluate.call_args.kwargs["questions"][0]
        assert set(question.options) == {"cand_0", "cand_1"}

    def test_unknown_candidate_id_is_rejected_before_tool_execution(
        self, mock_registry, mock_executor, monkeypatch
    ):
        candidates = [
            ActionCandidate("cand_0", "current_time", {}, "Read current time"),
            ActionCandidate("cand_1", "system_information", {}, "Read system information"),
        ]
        mock_executor.execute = MagicMock(wraps=mock_executor.execute)
        mock_client = MagicMock(spec=AgentJevClient)
        mock_client.evaluate.return_value = JevDecision(
            answers={
                "candidate_selection": ChoiceAnswer(
                    id="candidate_selection",
                    value="forged_candidate",
                    top_probability=0.99,
                    margin=0.98,
                    probabilities={"cand_0": 0.01, "forged_candidate": 0.99},
                )
            },
            latency_ms=1.0,
        )
        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
        )
        monkeypatch.setattr(
            coordinator.candidate_builder,
            "build_candidates",
            lambda **_kwargs: (candidates, None),
        )

        result = coordinator.coordinate("Choose a bounded action")

        assert result.status == JevTaskStatus.FAILED.value
        assert result.error_code == "CANDIDATE_MISMATCH"
        mock_executor.execute.assert_not_called()

    def test_tool_executor_denial_cannot_be_overridden_by_a_positive_jev_decision(
        self, mock_registry
    ):
        tool = mock_registry.get("current_time")
        tool.execute = MagicMock(wraps=tool.execute)
        denied_executor = ToolExecutor(
            registry=mock_registry,
            policy=ToolPolicy(enabled=True, allowed=frozenset()),
        )
        mock_client = MagicMock(spec=AgentJevClient)
        mock_client.evaluate.return_value = JevDecision(
            answers={
                "candidate_alignment": BooleanAnswer(
                    id="candidate_alignment",
                    value=True,
                    probability=0.99,
                    probabilities={"true": 0.99, "false": 0.01},
                )
            },
            latency_ms=1.0,
        )
        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=denied_executor,
        )

        result = coordinator.coordinate("Mấy giờ rồi?")

        assert result.status == JevTaskStatus.DENIED.value
        assert result.verified is None
        tool.execute.assert_not_called()

    @pytest.mark.parametrize(
        ("lifecycle_status", "recovery_budget", "terminal"),
        [
            ("OUTCOME_UNKNOWN", 1, False),
            ("BUDGET_EXHAUSTED", 0, True),
            ("RECOVERY_ALLOWED", 0, False),
            ("RECOVERY_ALLOWED", 1, True),
        ],
    )
    def test_recovery_decision_is_not_requested_without_lifecycle_permission(
        self,
        mock_registry,
        mock_executor,
        lifecycle_status,
        recovery_budget,
        terminal,
    ):
        mock_executor.execute = MagicMock(wraps=mock_executor.execute)
        mock_client = MagicMock(spec=AgentJevClient)
        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
        )
        candidate = ActionCandidate(
            candidate_id="cand_0",
            tool="android.tap",
            arguments={"text": "Settings"},
            description="Tap Settings",
            risk=ToolRisk.DANGEROUS,
            confirmation_required=True,
        )
        first_result = JevTaskResult(
            task_id="task-1",
            run_id="run-1",
            session_id="session-1",
            status=JevTaskStatus.FAILED.value,
            summary="Lifecycle did not authorize another step.",
            # Even if a stale or contradictory result claims recovery is allowed,
            # the lifecycle snapshot remains the deciding authority.
            error_code="ACTION_RECOVERY_ALLOWED",
            jev_metadata={"device_error_code": "NODE_NOT_FOUND"},
            logical_action_id="action-1",
            action_lifecycle={
                "logical_run_id": "run-1",
                "logical_action_id": "action-1",
                "status": lifecycle_status,
                "recovery_budget_remaining": recovery_budget,
                "logical_action_attempts": 1,
                "max_logical_action_attempts": 2,
                "tool_invocations": 1,
                "max_tool_invocations": 8,
                "terminal": terminal,
                "cancelled": False,
                "stale": False,
            },
        )

        result = coordinator._continue_recovery(
            intent="Tap the Settings button",
            candidate=candidate,
            candidate_set=[candidate],
            task_id="task-1",
            run_id="run-1",
            session_id="session-1",
            logical_action_id="action-1",
            decision_meta={},
            first_result=first_result,
            approval_granted=False,
        )

        assert result is first_result
        mock_client.evaluate.assert_not_called()
        mock_executor.execute.assert_not_called()

    def test_android_tool_result_alone_cannot_claim_lifecycle_success(
        self, mock_registry, mock_executor
    ):
        tool = mock_registry.get("android.toggle_flashlight")
        tool.execute = MagicMock(wraps=tool.execute)
        mock_client = MagicMock(spec=AgentJevClient)
        mock_client.evaluate.return_value = JevDecision(
            answers={
                "candidate_alignment": BooleanAnswer(
                    id="candidate_alignment",
                    value=True,
                    probability=0.99,
                    probabilities={"true": 0.99, "false": 0.01},
                )
            },
            latency_ms=1.0,
        )
        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
        )

        pending = coordinator.coordinate("Bật đèn pin")
        assert pending.status == JevTaskStatus.PENDING_CONFIRMATION.value
        result = coordinator.coordinate(
            "",
            session_id=pending.session_id,
            confirmation_id=pending.confirmation_id,
            action="confirm",
        )

        assert result.status == JevTaskStatus.FAILED.value
        assert result.error_code == "ACTION_LIFECYCLE_MISSING"
        assert result.status != JevTaskStatus.SUCCESS.value
        tool.execute.assert_called_once_with(enabled=True)

    def test_user_cancels_pending_confirmation(self, mock_registry, mock_executor):
        mock_client = MagicMock(spec=AgentJevClient)
        mock_client.evaluate.return_value = JevDecision(
            answers={
                "candidate_alignment": BooleanAnswer(
                    id="candidate_alignment",
                    value=True,
                    probability=0.95,
                    probabilities={"true": 0.95, "false": 0.05},
                )
            },
            latency_ms=30.0,
        )

        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
        )

        result: JevTaskResult = coordinator.coordinate("Bật đèn pin")
        assert result.status == JevTaskStatus.PENDING_CONFIRMATION.value
        submitted_question = mock_client.evaluate.call_args.kwargs["questions"][0]
        assert submitted_question.id == "candidate_alignment"
        assert "directly match" in submitted_question.question
        assert "safe" not in submitted_question.question.lower()
        assert "side effects are handled separately" in submitted_question.criteria["true"].lower()
        cid = result.confirmation_id

        # Cancel confirmation
        cancel_res: JevTaskResult = coordinator.coordinate(
            intent="",
            session_id=result.session_id,
            confirmation_id=cid,
            action="cancel",
        )
        assert cancel_res.status == JevTaskStatus.CANCELLED.value
        assert "hủy" in cancel_res.summary

        # Re-confirming a cancelled confirmation returns DENIED
        re_confirm = coordinator.coordinate(intent="", session_id=result.session_id, confirmation_id=cid, action="confirm")
        assert re_confirm.status == JevTaskStatus.DENIED.value

    def test_low_confidence_abstains(self, mock_registry, mock_executor):
        mock_executor.execute = MagicMock(wraps=mock_executor.execute)
        mock_client = MagicMock(spec=AgentJevClient)
        # The candidate-alignment probability is below the configured threshold.
        mock_client.evaluate.return_value = JevDecision(
            answers={
                "candidate_alignment": BooleanAnswer(
                    id="candidate_alignment",
                    value=True,
                    probability=0.52,
                    probabilities={"true": 0.52, "false": 0.48},
                )
            },
            latency_ms=48.0,
        )

        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
            confidence_threshold=0.60,
            margin_threshold=0.10,
        )

        result: JevTaskResult = coordinator.coordinate("Mấy giờ rồi?")
        assert result.status == JevTaskStatus.ABSTAINED.value
        assert "độ tin cậy" in result.summary
        mock_executor.execute.assert_not_called()

    def test_service_offline_fails_closed(self, mock_registry, mock_executor):
        mock_executor.execute = MagicMock(wraps=mock_executor.execute)
        mock_client = MagicMock(spec=AgentJevClient)
        mock_client.evaluate.side_effect = AgentJevUnavailableError("Connection refused")

        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
        )

        result: JevTaskResult = coordinator.coordinate("Mấy giờ rồi?")
        assert result.status == JevTaskStatus.UNAVAILABLE.value
        assert "không khả dụng" in result.summary
        mock_executor.execute.assert_not_called()

    @pytest.mark.parametrize(
        ("failure", "expected_status", "expected_error"),
        [
            (AgentJevTimeoutError("evaluation timed out"), JevTaskStatus.TIMEOUT, "AGENTJEV_TIMEOUT"),
            (AgentJevOverContextError("state exceeds context"), JevTaskStatus.FAILED, "AGENTJEV_OVER_CONTEXT"),
        ],
    )
    def test_timeout_and_over_context_fail_closed_without_execution(
        self, mock_registry, mock_executor, failure, expected_status, expected_error
    ):
        mock_executor.execute = MagicMock(wraps=mock_executor.execute)
        mock_client = MagicMock(spec=AgentJevClient)
        mock_client.evaluate.side_effect = failure
        coordinator = AgentJevCoordinator(
            client=mock_client,
            registry=mock_registry,
            executor=mock_executor,
        )

        result: JevTaskResult = coordinator.coordinate("Mấy giờ rồi?")

        assert result.status == expected_status.value
        assert result.error_code == expected_error
        mock_executor.execute.assert_not_called()


def test_default_coordinator_routes_to_configured_domain_executors(monkeypatch):
    from types import SimpleNamespace

    import agent.jev.coordinator as coordinator_module
    import core.config as config_module
    import server.runtime as runtime_module
    from server.routes import agent as agent_routes
    from server.routes import device as device_routes

    device_registry = ToolRegistry()
    device_registry.register(MockDangerousTool())
    runtime_registry = ToolRegistry()
    runtime_registry.register(MockSafeTool())

    device_result = ToolResult(ok=True, output="device executor", tool="android.toggle_flashlight")
    runtime_result = ToolResult(ok=True, output="runtime executor", tool="current_time")
    device_executor = MagicMock()
    device_executor.registry = device_registry
    device_executor.policy = ToolPolicy(enabled=True, allowed=frozenset(device_registry.names()))
    device_executor.events = None
    device_executor.execute.return_value = device_result
    runtime_executor = MagicMock()
    runtime_executor.registry = runtime_registry
    runtime_executor.policy = ToolPolicy(enabled=True, allowed=frozenset(runtime_registry.names()))
    runtime_executor.events = None
    runtime_executor.execute.return_value = runtime_result

    monkeypatch.setattr(coordinator_module, "_coordinator_singleton", None)
    monkeypatch.setattr(coordinator_module, "AgentJevClient", MagicMock())
    monkeypatch.setattr(config_module, "load_config", lambda: {"agentjev": {}})
    monkeypatch.setattr(agent_routes, "get_device_registry", lambda: device_registry)
    monkeypatch.setattr(device_routes, "get_device_executor", lambda: device_executor)
    monkeypatch.setattr(
        runtime_module,
        "get_runtime",
        lambda: SimpleNamespace(services=SimpleNamespace(tools=runtime_executor)),
    )

    coordinator = coordinator_module.get_jev_coordinator()

    assert coordinator.executor.execute("current_time", {}) is runtime_result
    runtime_executor.execute.assert_called_once_with("current_time", {})
    assert coordinator.executor.execute("android.toggle_flashlight", {"enabled": True}) is device_result
    device_executor.execute.assert_called_once_with("android.toggle_flashlight", {"enabled": True})
