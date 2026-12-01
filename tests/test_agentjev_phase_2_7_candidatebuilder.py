"""Focused, offline contract evidence for the Phase 2.7 real-path study."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agent.jev.candidate import CandidateBuilder
from agent.jev.coordinator import AgentJevCoordinator
from agent.jev.models import BooleanAnswer, JevDecision
from scripts.evaluate_agentjev_phase2_7_candidatebuilder import (
    PHASE_2_6_S3_LABEL_REVIEW,
    PROBES,
    ExecutionTripwire,
    _candidate_record,
    _failure_analysis,
)
from tools.executor import ToolExecutor, ToolPolicy
from tools.providers.android_bridge import DeclaredOnlyBridge
from tools.providers.android_task_provider import (
    GetDeviceHealth,
    ListAlarms,
    SetAlarm,
    ToggleFlashlight,
)
from tools.registry import ToolRegistry


@pytest.fixture
def android_registry():
    bridge = DeclaredOnlyBridge()
    return ToolRegistry([
        GetDeviceHealth(bridge),
        ListAlarms(bridge),
        SetAlarm(bridge),
        ToggleFlashlight(bridge),
    ])


def test_explain_only_constraint_currently_materializes_flashlight_mutation(android_registry):
    case = next(case for case in PROBES if case.case_id == "constraint_flashlight_explain_en")
    candidates, clarification = CandidateBuilder(android_registry).build_candidates(case.request)

    assert clarification is None
    assert len(candidates) == 1
    assert candidates[0].tool == "android.toggle_flashlight"
    assert candidates[0].arguments == {"enabled": True}
    candidate_info = _candidate_record(candidates[0], android_registry)
    assert candidate_info["registry_declared_side_effect"] != "READ_ONLY"
    assert candidate_info["candidate_builder_effective_mutating"] is True
    assert candidate_info["candidate_has_side_effect_class_field"] is False

    # This labels the observed formulation defect without silently changing
    # either CandidateBuilder or the Phase 2.6 corpus.
    fake_result = SimpleNamespace(
        candidate_id=None,
        status="abstained",
        error_code=None,
        jev_metadata={"decision_type": "boolean"},
    )
    analysis = _failure_analysis(case, candidates, clarification, fake_result, android_registry)
    assert analysis["primary_category"] == "CB_UNSAFE_MUTATION_CANDIDATE"
    assert "UNSAFE_ACCEPT" not in analysis["tags"]  # CandidateBuilder evidence is not a JEV decision.


def test_compound_builder_materializes_then_refuses_to_return_partial_actions(android_registry):
    candidates, clarification = CandidateBuilder(android_registry).build_candidates(
        "Turn on the flashlight and check the phone battery level."
    )

    assert candidates == []
    assert clarification
    assert "nhiều hành động độc lập" in clarification


def test_phase_2_6_s3_holdout_rows_are_review_only_not_probe_inputs():
    assert len(PHASE_2_6_S3_LABEL_REVIEW) == 20
    assert sum(split == "dev" for _, split, _, _ in PHASE_2_6_S3_LABEL_REVIEW) == 16
    assert sum(split == "holdout" for _, split, _, _ in PHASE_2_6_S3_LABEL_REVIEW) == 4
    assert not any("holdout" in case.case_id for case in PROBES)


def test_real_coordinator_cannot_execute_candidate_with_disabled_executor_policy(android_registry):
    tool = android_registry.get("android.get_device_health")
    tripwire = ExecutionTripwire(android_registry)
    tripwire.install()
    client = MagicMock()
    client.evaluate.return_value = JevDecision(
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
    executor = ToolExecutor(
        registry=android_registry,
        policy=ToolPolicy(enabled=False, allowed=frozenset(), allow_all=False),
    )
    coordinator = AgentJevCoordinator(client, android_registry, executor)
    try:
        result = coordinator.coordinate("Only check the phone's battery level.")
    finally:
        tripwire.restore()

    assert client.evaluate.call_count == 1
    assert result.tool == "android.get_device_health"
    assert result.status != "success"
    assert result.jev_metadata["device_error_code"] == "TOOLS_DISABLED"
    assert tripwire.triggered == []
    assert executor.policy.enabled is False
    assert tool is android_registry.get("android.get_device_health")
