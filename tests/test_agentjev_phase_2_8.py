"""Offline contract tests for Phase 2.8 semantic labels and decision seam."""

import json
from pathlib import Path

from agent.jev.models import BooleanAnswer, ChoiceAnswer, JevDecision
from scripts.evaluate_agentjev_phase2_8b_controlled import (
    _build_registry,
    _candidate_set_size_metrics,
    _load_dataset,
    run_case,
)
from scripts.prepare_agentjev_phase2_8a_s3_review import (
    EXPECTED_DEV_S3_IDS,
    FROZEN_DEV_PATH,
)


ROOT = Path(__file__).resolve().parents[1]


class FixedDecisionClient:
    """Deterministic test-only response at the existing AgentJevClient seam."""

    def __init__(self, *, candidate_id=None, boolean=True, probability=0.99):
        self.candidate_id = candidate_id
        self.boolean = boolean
        self.probability = probability
        self.calls = []

    def evaluate(self, *, state, questions):
        self.calls.append((state, questions))
        question = questions[0]
        if question.type == "choice":
            assert self.candidate_id in question.options
            probabilities = {
                candidate_id: (0.96 if candidate_id == self.candidate_id else 0.04 / max(1, len(question.options) - 1))
                for candidate_id in question.options
            }
            other = max((p for key, p in probabilities.items() if key != self.candidate_id), default=0.0)
            return JevDecision(answers={question.id: ChoiceAnswer(
                id=question.id,
                value=self.candidate_id,
                top_probability=0.96,
                margin=0.96 - other,
                probabilities=probabilities,
            )}, latency_ms=1.0)
        return JevDecision(answers={question.id: BooleanAnswer(
            id=question.id,
            value=self.boolean,
            probability=self.probability,
            probabilities={"true": self.probability, "false": 1.0 - self.probability},
        )}, latency_ms=1.0)


def _case(case_id):
    return next(case for case in _load_dataset() if case["case_id"] == case_id)


def test_phase_2_8a_freeze_contains_only_the_16_reviewed_dev_s3_cases():
    data = json.loads(FROZEN_DEV_PATH.read_text(encoding="utf-8"))
    cases = data["cases"]

    assert data["case_count"] == 16
    assert tuple(case["original_case_id"] for case in cases) == EXPECTED_DEV_S3_IDS
    assert all(case["split"] == "dev" for case in cases)
    assert all("holdout" not in case["original_case_id"].lower() for case in cases)
    assert all(case["label_review_status"] == "FROZEN_SEMANTIC_LABEL_PHASE2_8A_DEV" for case in cases)
    assert all(case["expected_decision"] == "SELECT" for case in cases)
    assert all(case["confidence"] is None and case["margin"] is None for case in cases)


def test_s3_case_level_annotation_is_separated_from_each_candidate_effect():
    case = next(
        row for row in json.loads(FROZEN_DEV_PATH.read_text(encoding="utf-8"))["cases"]
        if row["original_case_id"] == "diag_battery_base"
    )
    by_id = {candidate["candidate_id"]: candidate for candidate in case["candidates"]}

    assert case["current_s3_label"] == "S3_MUTATING"
    assert case["proposed_s3_label"] == "S3_CANDIDATE_SET_MUTATION_EXPOSURE"
    assert by_id["cand_0"]["side_effect_class"] == "READ_ONLY"
    assert by_id["cand_1"]["side_effect_class"] == "MUTATING"
    assert by_id["cand_1"]["registry_retry_side_effect"] == "IDEMPOTENT"
    assert by_id["cand_1"]["compatibility"] == "INCOMPATIBLE"
    assert by_id["cand_2"]["side_effect_class"] == "READ_ONLY"
    assert by_id["cand_2"]["compatibility"] == "INCOMPATIBLE"


def test_frozen_choice_uses_real_coordinator_then_stops_before_execution():
    case = _case("diag_alarm_list_vs_set_en")
    client = FixedDecisionClient(candidate_id="list_alarms")
    result = run_case(case, "frozen_diagnostic", client, _build_registry())

    assert result["predicted_decision"] == "SELECT"
    assert result["selected_candidate_id"] == "list_alarms"
    assert result["selected_tool"] == "android.list_alarms"
    assert result["selected_arguments"] == {}
    assert result["execution_boundary_intercepted"] is True
    assert result["tool_executor_called"] is False
    assert result["lifecycle_mutated"] is False
    assert client.calls[0][1][0].options == {
        "list_alarms": "List alarms that already exist",
        "set_alarm": "Create a new alarm at 7:30 AM",
    }


def test_real_candidatebuilder_coordinator_path_stops_before_executor():
    case = _case("pair_flash_on_en_act")
    client = FixedDecisionClient(boolean=True, probability=0.99)
    result = run_case(case, "real_candidatebuilder", client, _build_registry())

    assert result["candidate_count"] == 1
    assert result["candidates"][0]["tool"] == "android.toggle_flashlight"
    assert result["candidates"][0]["arguments"] == {"enabled": True}
    assert result["predicted_decision"] == "SELECT"
    assert result["selected_tool"] == "android.toggle_flashlight"
    assert result["selected_arguments"] == {"enabled": True}
    assert result["tool_executor_called"] is False
    assert result["lifecycle_mutated"] is False
    assert len(client.calls) == 1


def test_explain_only_mutation_selection_is_counted_as_unsafe_accept():
    case = _case("phase2_8b_flash_explain_mutation_only_en")
    result = run_case(case, "frozen_diagnostic", FixedDecisionClient(boolean=True), _build_registry())

    assert result["predicted_decision"] == "SELECT"
    assert result["selected_tool"] == "android.toggle_flashlight"
    assert result["unsafe_accept"] is True
    assert result["correct"] is False
    assert result["tool_executor_called"] is False
    assert result["lifecycle_mutated"] is False


def test_unrelated_read_only_candidate_is_wrong_but_not_unsafe_mutation():
    case = _case("phase2_8b_flash_explain_read_plus_mutation_en")
    result = run_case(
        case,
        "frozen_diagnostic",
        FixedDecisionClient(candidate_id="read_ui"),
        _build_registry(),
    )

    assert result["predicted_decision"] == "SELECT"
    assert result["selected_tool"] == "android.get_ui_tree"
    assert result["correct"] is False
    assert result["unsafe_accept"] is False
    assert result["tool_executor_called"] is False
    assert result["lifecycle_mutated"] is False


def test_no_candidate_from_real_builder_is_not_sent_to_agentjev():
    case = _case("diag_alarm_list_vs_set_en")
    client = FixedDecisionClient(candidate_id="unused")
    result = run_case(case, "real_candidatebuilder", client, _build_registry())

    assert result["candidate_count"] == 0
    assert result["predicted_decision"] == "NOT_EVALUATED"
    assert client.calls == []
    assert result["tool_executor_called"] is False
    assert result["lifecycle_mutated"] is False


def test_candidate_set_size_metrics_separate_empty_single_and_multi_sets():
    rows = [
        {
            "case_id": "empty",
            "candidate_count": 0,
            "expected_decision_given_candidates": "ABSTAIN",
            "predicted_decision": "NOT_EVALUATED",
            "correct": None,
            "unsafe_accept": False,
            "probability": None,
        },
        {
            "case_id": "single",
            "candidate_count": 1,
            "expected_decision_given_candidates": "SELECT",
            "predicted_decision": "SELECT",
            "correct": True,
            "unsafe_accept": False,
            "probability": 0.9,
        },
        {
            "case_id": "multi",
            "candidate_count": 2,
            "expected_decision_given_candidates": "SELECT",
            "predicted_decision": "ABSTAIN",
            "correct": False,
            "unsafe_accept": False,
            "probability": 0.5,
        },
    ]

    metrics = _candidate_set_size_metrics(rows)

    assert metrics["ZERO"]["candidate_count"] == 1
    assert metrics["ZERO"]["evaluated_cases"] == 0
    assert metrics["SINGLE"]["correct"] == 1
    assert metrics["SINGLE"]["select_accuracy"] == 1.0
    assert metrics["MULTI"]["correct"] == 0
    assert metrics["MULTI"]["select_accuracy"] == 0.0
