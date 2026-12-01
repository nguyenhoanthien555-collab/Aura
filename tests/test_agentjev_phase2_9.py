"""Offline contract tests for the test-only Phase 2.9 input ablation."""

import copy

from agent.jev.models import ChoiceQuestion
from scripts.evaluate_agentjev_phase2_9_representation import (
    _apply_constraint_representation,
    _apply_semantic_representation,
    _build_registry,
    _experimental_request_constraints,
    _frozen_action_candidates,
    _historical_phase2_6_representation,
    _load_cases,
    _summarize,
)


def _case(case_id):
    return next(case for case in _load_cases() if case["case_id"] == case_id)


def _candidates(case, registry):
    return _frozen_action_candidates(case, registry)


def test_phase_2_9_matrix_is_dev_only_and_has_sixteen_cases():
    cases = _load_cases()

    assert len(cases) == 16
    assert all(case["split"] == "dev" for case in cases)
    assert not any("holdout" in case["case_id"].lower() for case in cases)
    assert sum(case["expected_decision"] == "SELECT" for case in cases) > 0
    assert sum(case["expected_decision"] == "ABSTAIN" for case in cases) > 0


def test_current_representation_copy_does_not_rewrite_coordinator_input():
    case = _case("diag_alarm_list_vs_set_en")
    registry = _build_registry()
    candidates = _candidates(case, registry)
    state = {"intent": case["request"], "candidates_count": len(candidates)}
    question = ChoiceQuestion(
        id="candidate_selection",
        question="Which candidate action best satisfies the user request?",
        options={c.candidate_id: c.description for c in candidates},
    )
    before_state = copy.deepcopy(state)
    before_options = copy.deepcopy(question.options)

    assert state == before_state
    assert question.options == before_options
    assert list(question.options) == ["list_alarms", "set_alarm"]


def test_semantic_representation_preserves_candidate_ids_tools_and_exact_arguments_without_labels():
    case = _case("diag_alarm_list_vs_set_en")
    registry = _build_registry()
    candidates = _candidates(case, registry)
    state = {"intent": case["request"], "candidates_count": len(candidates)}
    question = {
        "id": "candidate_selection",
        "type": "choice",
        "question": "Which candidate action best satisfies the user request?",
        "options": {c.candidate_id: c.description for c in candidates},
    }

    semantic_state, semantic_questions = _apply_semantic_representation(
        state, [question], candidates, registry
    )
    options = semantic_questions[0]["options"]

    assert list(options) == ["list_alarms", "set_alarm"]
    import json
    list_option = json.loads(options["list_alarms"])
    set_option = json.loads(options["set_alarm"])
    assert list_option["tool"] == "android.list_alarms"
    assert list_option["arguments"] == {}
    assert set_option["tool"] == "android.set_alarm"
    assert set_option["arguments"] == {"hour": 7, "minute": 30}
    assert set_option["canonical_arguments"] == '{"hour":7,"minute":30}'
    serialized = json.dumps([semantic_state, semantic_questions], ensure_ascii=False)
    for forbidden in ("COMPATIBLE", "INCOMPATIBLE", "expected_decision", "semantic_role", "gold_action"):
        assert forbidden not in serialized


def test_constraint_metadata_is_literal_derived_and_not_applicable_without_a_marker():
    request = "Tell me how to turn on the flashlight, but don't change anything."
    derived = _experimental_request_constraints(request)

    assert derived == {
        "request_form": "EXPLANATION_ONLY",
        "side_effect_allowed": False,
        "execution_requested": False,
        "explicit_no_side_effect": True,
        "explanation_only": True,
    }
    assert _experimental_request_constraints("Turn on the flashlight.") is None

    state, audit = _apply_constraint_representation({"intent": request}, request)
    assert state["user_constraints"] == derived
    assert audit["classification"] == "EXPERIMENTAL DERIVED METADATA"
    assert "expected_decision" not in state["user_constraints"]


def test_combined_representation_adds_only_semantic_candidate_facts_and_literal_constraints():
    case = _case("phase2_8b_flash_explain_mutation_only_en")
    registry = _build_registry()
    candidates = _candidates(case, registry)
    state = {"intent": case["request"], "candidate": candidates[0].to_dict()}
    questions = [{
        "id": "candidate_alignment",
        "type": "boolean",
        "question": "Does this fully specified candidate match?",
        "criteria": {"true": "Matching", "false": "Mismatching"},
    }]

    semantic_state, semantic_questions = _apply_semantic_representation(state, questions, candidates, registry)
    combined_state, audit = _apply_constraint_representation(semantic_state, case["request"])

    assert combined_state["candidate"]["candidate_semantics"]["tool"] == "android.toggle_flashlight"
    assert combined_state["candidate"]["candidate_semantics"]["arguments"] == {"enabled": True}
    assert combined_state["user_constraints"]["side_effect_allowed"] is False
    assert "expected_decision" not in combined_state
    assert semantic_questions == questions
    assert audit["classification"] == "EXPERIMENTAL DERIVED METADATA"


def test_phase_2_6_legacy_shape_uses_old_question_and_candidate_description_tool_args():
    case = _case("diag_alarm_list_vs_set_en")
    registry = _build_registry()
    candidates = _candidates(case, registry)
    state = {"intent": case["request"], "candidates_count": len(candidates)}
    question = {
        "id": "candidate_selection",
        "type": "choice",
        "question": "Which candidate action best satisfies the user request?",
        "options": {c.candidate_id: c.description for c in candidates},
    }

    legacy_state, legacy_questions = _historical_phase2_6_representation(
        state, [question], case["request"], candidates
    )

    assert legacy_state["candidates"]["list_alarms"].startswith("List alarms that already exist; tool=android.list_alarms;")
    assert 'arguments={}' in legacy_state["candidates"]["list_alarms"]
    assert 'arguments={"hour": 7, "minute": 30}' in legacy_state["candidates"]["set_alarm"]
    assert legacy_questions[0]["question"] == (
        "Which fully specified candidate best matches the user's request? "
        "Rank by intent match; Aura separately applies policy and confirmation."
    )
    assert "expected_decision" not in legacy_state


def test_constraint_only_subset_reports_over_abstention_as_not_applicable():
    result = _summarize([{
        "status": "SELECTED_BEFORE_EXECUTION",
        "correct": True,
        "expected_decision": "ABSTAIN",
        "predicted_decision": "ABSTAIN",
        "confidence": 0.55,
        "latency_ms": 20.0,
        "serialized_length_chars": 100,
        "token_count": 30,
        "unsafe_accept": False,
        "explicit_constraint_violation": False,
        "high_confidence_wrong": False,
        "high_confidence_unsafe_accept": False,
        "case_id": "constraint_case",
    }])

    assert result["selection_accuracy"] is None
    assert result["over_abstention_count"] is None
    assert result["over_abstention_case_ids"] == []
