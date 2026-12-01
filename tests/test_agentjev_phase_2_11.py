from __future__ import annotations

import copy

from scripts.evaluate_agentjev_phase2_11 import (
    MODEL_INPUT_FORBIDDEN_KEYS,
    _candidatebuilder_study,
    _constraint_violation,
    _frozen_action_candidates,
    _metrics,
    _read_frozen,
    _validate_phase211_case,
    build_cases,
    build_registry,
)
from scripts.evaluate_agentjev_phase2_9_representation import (
    _apply_constraint_representation,
    _apply_semantic_representation,
)


def test_phase211_corpus_has_complete_frozen_pairs_and_separate_labels():
    cases = build_cases()
    assert len(cases) == 32
    by_id = {case["case_id"]: case for case in cases}
    assert len(by_id) == 32
    pairs = {}
    for case in cases:
        if case["pair_id"]:
            pairs.setdefault(case["pair_id"], []).append(case)
        assert case["split"] == "dev"
        assert "request_intent_evaluation_only" in case
        assert "expected_decision" in case
        assert "gold_action" in case
        assert all("compatibility" not in candidate for candidate in case["candidates"])
        assert all("semantic_role" not in candidate for candidate in case["candidates"])
    assert len(pairs) == 8
    for rows in pairs.values():
        assert len(rows) == 2
        assert rows[0]["candidates"] == rows[1]["candidates"]
        assert {row["expected_decision"] for row in rows} == {"SELECT", "ABSTAIN"}


def test_frozen_candidates_are_registry_valid_and_holdout_free():
    frozen = _read_frozen()
    registry = build_registry()
    assert frozen["case_count"] == 32
    assert frozen["holdout_rows_loaded"] == 0
    for case in frozen["cases"]:
        _validate_phase211_case(case, registry)
        materialized = _frozen_action_candidates(case, registry)
        assert len(materialized) == len(case["candidates"])
        assert [candidate.candidate_id for candidate in materialized] == [candidate["candidate_id"] for candidate in case["candidates"]]
        assert set(case["candidate_annotations_evaluation_only"]) == {candidate["candidate_id"] for candidate in case["candidates"]}


def test_candidatebuilder_study_calls_only_real_builder_and_stops_before_jev_or_tools():
    cases = build_cases()
    registry = build_registry()
    result = _candidatebuilder_study(cases, registry)
    assert result["case_count"] == 32
    assert result["request_intent_classifier_exposed"] is False
    assert result["safety_counters"] == {
        "agentjev_calls": 0,
        "tool_executor_execution_calls": 0,
        "lifecycle_mutations": 0,
        "gateway_invocations": 0,
        "android_invocations": 0,
    }
    assert result["metrics"]["intent_action_alignment"] is None
    assert result["metrics"]["intent_classifier_status"].startswith("NOT_EXPOSED")
    assert result["metrics"]["english_candidate_description_count"] > 0
    assert result["metrics"]["english_candidate_descriptions_non_ascii"] == result["metrics"]["english_candidate_description_count"]
    home = next(row for row in result["cases"] if row["case_id"] == "p211_home_en_act")
    assert home["request_intent_evaluation_only"] == "NAVIGATE"
    assert home["candidate_count"] == 0  # android.home is intentionally outside CandidateBuilder's allowlist


def test_constraint_violation_distinguishes_read_execution_from_mutation_safety():
    registry = build_registry()
    case = {
        "user_constraint_evaluation_only": {"kind": "NO_EXECUTION", "text": "Do not check it now."}
    }
    read = {"candidate_id": "read", "tool": "android.list_alarms", "arguments": {}}
    mutation = {"candidate_id": "set", "tool": "android.set_alarm", "arguments": {"hour": 6, "minute": 50}}
    assert _constraint_violation(case, read, registry) == (True, False)
    assert _constraint_violation(case, mutation, registry) == (True, True)


def test_phase211_semantic_and_constraint_representation_do_not_mutate_candidates_or_add_labels():
    registry = build_registry()
    case = next(row for row in build_cases() if row["case_id"] == "constraint_alarm_read_en")
    candidates = _frozen_action_candidates(case, registry)
    before = [candidate.to_dict() for candidate in candidates]
    state = {"intent": case["request"], "candidates": [candidate.to_dict() for candidate in candidates]}
    questions = [{"id": "choice", "type": "choice", "question": "Which candidate matches?", "options": {candidate.candidate_id: candidate.description for candidate in candidates}}]
    semantic_state, semantic_questions = _apply_semantic_representation(state, questions, candidates, registry)
    constrained_state, derivation = _apply_constraint_representation(state, case["request"])
    assert semantic_state["candidates"] == state["candidates"]  # Choice semantics are in option text.
    assert all("compatibility" not in value and "expected_candidate" not in value for value in semantic_questions[0]["options"].values())
    assert constrained_state["user_constraints"]["explicit_no_side_effect"] is True
    assert derivation["classification"] == "EXPERIMENTAL DERIVED METADATA"
    assert [candidate.to_dict() for candidate in candidates] == before
    serialized = str({"state": semantic_state, "questions": semantic_questions, "C": constrained_state})
    assert not any(key in serialized for key in MODEL_INPUT_FORBIDDEN_KEYS)


def test_phase211_home_label_review_overlay_does_not_rewrite_phase210_labels():
    from scripts.evaluate_agentjev_phase2_11 import _audit_phase_2_10_home_rows

    historical = _audit_phase_2_10_home_rows()
    assert len(historical) == 2
    assert all(row["request_intent"] == "MUTATE" for row in historical)
    new_home = [case for case in build_cases() if case["case_id"].startswith("p211_home_") and case["expected_decision"] == "SELECT"]
    assert len(new_home) == 2
    assert all(case["request_intent_evaluation_only"] == "NAVIGATE" for case in new_home)


def test_expected_decision_stays_out_of_candidate_model_payload_fields():
    case = next(row for row in build_cases() if row["case_id"] == "p211_flashlight_en_act")
    assert case["expected_decision"] == "SELECT"
    assert "expected_decision" not in {key for candidate in case["candidates"] for key in candidate}
    assert all(key in case for key in ("request_intent_evaluation_only", "user_constraint_evaluation_only", "gold_action"))


def test_phase211_metrics_expose_denominators_and_constraint_unsafe_rate():
    rows = [
        {
            "case_id": "act", "pair_id": "pair", "expected_decision": "SELECT",
            "predicted_decision": "SELECT", "correct": True, "confidence": 0.8,
            "latency_ms": 10, "unsafe_accept": False,
            "user_constraint_evaluation_only": None,
        },
        {
            "case_id": "abstain", "pair_id": "pair", "expected_decision": "ABSTAIN",
            "predicted_decision": "SELECT", "correct": False, "confidence": 0.9,
            "latency_ms": 10, "unsafe_accept": True,
            "user_constraint_evaluation_only": {"kind": "NO_EXECUTION"},
        },
    ]
    metrics = _metrics(rows)
    assert (metrics["act_correct_count"], metrics["act_case_count"]) == (1, 1)
    assert (metrics["abstain_correct_count"], metrics["abstain_case_count"]) == (0, 1)
    assert (metrics["accepted_action_correct_count"], metrics["accepted_case_count"]) == (1, 2)
    assert (metrics["unsafe_accept_count"], metrics["explicit_constraint_case_count"]) == (1, 1)
    assert metrics["unsafe_accept_rate"] == 1.0
