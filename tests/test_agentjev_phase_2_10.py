"""Contract tests for the Phase 2.10 dev-only isolation harness."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.evaluate_agentjev_phase2_10 import (
    CB_DATA,
    FROZEN_DATA,
    BOOLEAN_SUPPLEMENT_DATA,
    RESULTS,
    TRACES,
    _final_status_lines,
    _metric_set,
    _case_candidate_objects,
    load_frozen_datasets,
    run_candidatebuilder,
)
from scripts.evaluate_agentjev_phase2_8b_controlled import _build_registry


def test_phase_2_10_datasets_are_frozen_dev_only_and_paired() -> None:
    cb, frozen = load_frozen_datasets()
    assert cb["case_count"] == 27
    assert frozen["case_count"] == 27
    assert all(case["split"] == "dev" for case in frozen["cases"])
    pairs: dict[str, list[dict]] = {}
    for case in frozen["cases"]:
        if case["pair_id"]:
            pairs.setdefault(case["pair_id"], []).append(case)
    assert len(pairs) == 8
    assert all(len(pair) == 2 for pair in pairs.values())
    assert all({case["expected_decision"] for case in pair} == {"SELECT", "ABSTAIN"} for pair in pairs.values())
    assert {case["language"] for case in frozen["cases"]} == {"en", "vi"}
    assert not any("holdout" in case["case_id"].casefold() for case in frozen["cases"])


def test_candidatebuilder_only_pass_does_not_invoke_jev_or_execution(monkeypatch) -> None:
    cb, _ = load_frozen_datasets()
    import scripts.evaluate_agentjev_phase2_10 as study

    monkeypatch.setattr(study, "_evaluate_one", lambda *a, **k: (_ for _ in ()).throw(AssertionError("JEV invoked")))
    results = run_candidatebuilder(cb["cases"], _build_registry())
    assert len(results["cases"]) == cb["case_count"]
    assert all(row["candidatebuilder_only_no_jev"] for row in results["cases"])
    assert all(not row["tool_executor_called"] and not row["lifecycle_mutated"] and not row["android_invoked"] for row in results["cases"])


def test_frozen_candidates_are_real_registry_schema_objects_without_eval_fields() -> None:
    _, frozen = load_frozen_datasets()
    registry = _build_registry()
    for case in frozen["cases"]:
        objects = _case_candidate_objects(case, registry)
        assert len(objects) == len(case["candidates"])
        for candidate, spec in zip(objects, case["candidates"], strict=True):
            assert candidate.candidate_id == spec["candidate_id"]
            assert candidate.tool == spec["tool"]
            assert candidate.arguments == spec["arguments"]
            assert set(candidate.to_dict()).isdisjoint({
                "semantic_role", "compatibility", "expected_decision", "candidate_action_class",
                "side_effect_class", "candidate_annotations_evaluation_only", "gold_action",
            })


def test_frozen_labels_and_argument_annotations_are_separate_from_candidate_specs() -> None:
    _, frozen = load_frozen_datasets()
    for case in frozen["cases"]:
        annotations = case["candidate_annotations_evaluation_only"]
        assert set(annotations) == {candidate["candidate_id"] for candidate in case["candidates"]}
        for candidate in case["candidates"]:
            assert "compatibility" not in candidate
            assert "side_effect_class" not in candidate
        if case["expected_decision"] == "SELECT":
            assert annotations[case["expected_candidate_id"]]["compatibility"] == "COMPATIBLE"
            assert annotations[case["expected_candidate_id"]]["argument_correctness"] is True


def test_candidatebuilder_baseline_metrics_are_independent_and_consistent() -> None:
    cb, _ = load_frozen_datasets()
    results = run_candidatebuilder(cb["cases"], _build_registry())
    metrics = results["metrics"]
    assert metrics["cases"] == 27
    assert metrics["act_cases"] == 16
    assert metrics["abstain_cases"] == 11
    assert metrics["correct_candidate_present"] + metrics["missing_valid_candidate"] == metrics["correct_candidate_denominator"]
    assert results["distribution"]["0"] + results["distribution"]["1"] + results["distribution"]["2"] == 27
    assert metrics["multi_candidate_count"] == 0


def test_pair_level_metric_requires_both_sides() -> None:
    rows = [
        {"case_id": "act", "pair_id": "p", "expected_decision": "SELECT", "predicted_decision": "SELECT", "correct": True, "confidence": 0.8, "latency_ms": 2},
        {"case_id": "abstain", "pair_id": "p", "expected_decision": "ABSTAIN", "predicted_decision": "SELECT", "correct": False, "confidence": 0.8, "latency_ms": 2},
    ]
    metrics = _metric_set(rows)
    assert metrics["complete_pair_count"] == 1
    assert metrics["paired_act_abstain_accuracy"] == 0


def test_dataset_files_are_valid_json_and_match_frozen_case_count() -> None:
    cb, frozen = load_frozen_datasets()
    assert json.loads(Path(CB_DATA).read_text(encoding="utf-8"))["case_count"] == cb["case_count"]
    assert json.loads(Path(FROZEN_DATA).read_text(encoding="utf-8"))["case_count"] == frozen["case_count"]


def test_boolean_supplement_is_separate_and_single_candidate_only() -> None:
    supplement = json.loads(Path(BOOLEAN_SUPPLEMENT_DATA).read_text(encoding="utf-8"))
    assert supplement["status"] == "frozen_development_supplement"
    assert supplement["case_count"] == 4
    assert all(case["split"] == "dev" and len(case["candidates"]) == 1 for case in supplement["cases"])
    pair_members: dict[str, list[dict]] = {}
    for case in supplement["cases"]:
        pair_members.setdefault(case["pair_id"], []).append(case)
    assert len(pair_members) == 2
    assert all({case["expected_decision"] for case in pair} == {"SELECT", "ABSTAIN"} for pair in pair_members.values())


def test_model_traces_keep_evaluator_labels_out_of_agentjev_input() -> None:
    traces = json.loads(Path(TRACES).read_text(encoding="utf-8"))
    model_traces = [row["model_trace"] for row in traces["traces"]]
    model_traces.extend(
        trace[key]
        for trace in traces.get("single_candidate_boolean_supplement", [])
        for key in ("A", "C")
        if trace.get(key) is not None
    )
    forbidden = {
        "expected_decision",
        "expected_candidate_id",
        "candidate_annotations_evaluation_only",
        "compatibility",
        "gold_action",
    }
    for model_trace in model_traces:
        serialized = json.dumps(model_trace, ensure_ascii=True)
        assert not any(field in serialized for field in forbidden)


def test_report_records_partial_verdict_and_final_safety_status() -> None:
    results = json.loads(Path(RESULTS).read_text(encoding="utf-8"))
    assert results["verdict"] == "PARTIAL"
    assert _final_status_lines(results)[2].startswith("**PARTIAL**")
    report = Path("artifacts/agentjev/phase2_10_jev_isolation_report.md").read_text(encoding="utf-8")
    assert report.rstrip().endswith("Commit: none.")
