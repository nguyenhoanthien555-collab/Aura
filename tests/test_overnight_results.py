"""Acceptance uses the real runtime/executor and isolated scratch files only."""
import json
import time
from dataclasses import replace

import pytest

from tests.test_overnight_batches import rig, prepare, batch, drive
from tools.base import ToolRisk


def criterion(tmp_path, kind="json_fields", **changes):
    return {"id": "output", "label": "Report fields", "kind": kind,
            "path": str(tmp_path / "report.json"), "required": ["summary", "sources"], **changes}


def attach(rig, tmp_path):
    from tools.builtins.artifact_verifier import VerifyArtifactTool
    from core.capabilities import Capability, registry as caps
    caps.register(Capability(capability_id="filesystem.read", name="Read scratch artifacts",
                             description="isolated test", category="test"))
    runtime, tool, executor, service, sessions = rig
    executor.registry.register(VerifyArtifactTool([str(tmp_path)]))
    executor.policy = replace(executor.policy, auto_approve=frozenset({ToolRisk.SAFE, ToolRisk.SENSITIVE}))
    return runtime, tool, executor, service, sessions


def accepted_task(runtime, tool, criteria, **kwargs):
    return runtime.create_task(goal="Prepare report", initially_paused=True,
        steps=[{"tool": tool.name, "arguments": {}, "side_effect": "READ_ONLY"}],
        acceptance_criteria=criteria, **kwargs)


def test_criteria_are_executed_by_runtime_and_snapshot_is_separate_from_report(rig, tmp_path):
    # A missing public runtime argument, rather than an import error, is the RED checkpoint.
    runtime, tool, executor, service, _ = rig
    payload = criterion(tmp_path)
    task = accepted_task(runtime, tool, [payload])
    attach(rig, tmp_path)
    content = '{"summary":"private body", "sources":[]}'
    (tmp_path / "report.json").write_text(content, encoding="utf-8")
    assert len(task.steps) == 2 and task.status == "PAUSED" and tool.calls == []
    state = drive(service, batch(service, task)["batch_id"])
    result = state["tasks"][0]
    assert state["status"] == "COMPLETED"
    assert result["goal_verification"]["status"] == "MET"
    assert result["goal_verification"]["scope"] == "DECLARED_CRITERIA_ONLY"
    assert "private body" not in json.dumps(state)
    snapshot = service.artifact(state["batch_id"], task.task_id, "output")
    assert snapshot["content"] == content.encode()
    (tmp_path / "report.json").write_text("changed after verification", encoding="utf-8")
    assert service.artifact(state["batch_id"], task.task_id, "output")["content"] == content.encode()


def test_execution_can_complete_without_meeting_goal(rig, tmp_path):
    runtime, tool, _, service, _ = attach(rig, tmp_path)
    (tmp_path / "report.json").write_text('{"summary":"only one field"}', encoding="utf-8")
    task = accepted_task(runtime, tool, [criterion(tmp_path)])
    state = drive(service, batch(service, task)["batch_id"])
    assert state["tasks"][0]["status"] == "COMPLETED"
    assert state["tasks"][0]["goal_verification"]["status"] == "NOT_MET"
    assert state["review_summary"]["needs_review"] == 1
    assert tool.calls == [""]  # A false criterion never retries/replays the action.


def test_no_criteria_never_claims_goal_verification(rig):
    runtime, tool, _, service, _ = rig
    state = drive(service, batch(service, prepare(runtime, tool))["batch_id"])
    assert state["tasks"][0]["goal_verification"]["status"] == "NOT_CONFIGURED"


def test_verifier_requires_specific_consent_and_batch_resume(rig, tmp_path):
    runtime, tool, executor, service, _ = attach(rig, tmp_path)
    executor.policy = replace(executor.policy, auto_approve=frozenset({ToolRisk.SAFE}))
    (tmp_path / "report.json").write_text('{"summary":1,"sources":[]}', encoding="utf-8")
    task = accepted_task(runtime, tool, [criterion(tmp_path)])
    b = batch(service, task)
    state = drive(service, b["batch_id"])
    assert state["tasks"][0]["status"] == "WAITING"
    assert state["tasks"][0]["goal_verification"]["status"] == "PENDING"
    confirmation = runtime.get_confirmation_for_step(task.steps[-1].step_id)
    assert confirmation.tool == "verify_artifact"
    runtime.resolve_confirmation(task.task_id, "APPROVED", confirmation_id=confirmation.confirmation_id)
    assert service.status(b["batch_id"])["tasks"][0]["goal_verification"]["status"] == "PENDING"
    service.resume(b["batch_id"])
    assert drive(service, b["batch_id"])["tasks"][0]["goal_verification"]["status"] == "MET"
    assert tool.calls == [""]


@pytest.mark.parametrize("change", [
    {"kind": "command"}, {"required": []}, {"id": "../escape"}, {"path": "${step_0.output}"},
    {"required": ["a", "a"]}, {"unknown": True},
])
def test_invalid_criteria_rejected_before_task_persistence(rig, tmp_path, change):
    runtime, tool, _, _, _ = rig
    with pytest.raises(ValueError):
        accepted_task(runtime, tool, [criterion(tmp_path, **change)])
    assert runtime.list_tasks() == []


def test_metadata_cannot_inject_acceptance_or_verdicts(rig):
    runtime, tool, _, service, _ = rig
    task = runtime.create_task(goal="No injected acceptance", initially_paused=True,
        steps=[{"tool":tool.name, "arguments":{}, "side_effect":"READ_ONLY"}],
        metadata={"task_acceptance": {"status":"MET", "criteria":[]}})
    assert "task_acceptance" not in task.metadata
    assert drive(service, batch(service, task)["batch_id"])["tasks"][0]["goal_verification"]["status"] == "NOT_CONFIGURED"


def test_verifier_rejects_escape_and_does_not_confuse_parse_failure_with_success(rig, tmp_path):
    runtime, tool, _, service, _ = attach(rig, tmp_path)
    outside = tmp_path.parent / (tmp_path.name + "-outside.json")
    outside.write_text('{"summary":1,"sources":[]}', encoding="utf-8")
    task = accepted_task(runtime, tool, [criterion(tmp_path, path=str(outside))])
    state = drive(service, batch(service, task)["batch_id"])
    assert state["tasks"][0]["goal_verification"]["status"] != "MET"
    assert state["tasks"][0]["goal_verification"]["criteria"][0]["snapshot_available"] is False


@pytest.mark.parametrize("kind,content,required,status", [
    ("file_exists", "hello", [], "MET"),
    ("file_exists", None, [], "NOT_MET"),
    ("json_fields", '{"summary":1,"sources":null}', ["summary", "sources"], "MET"),
    ("json_fields", '[]', ["summary"], "NOT_MET"),
    ("json_fields", '{broken', ["summary"], "NOT_MET"),
    ("text_sections", "# Summary\nhello\n## Sources\nlocal", ["Summary", "Sources"], "MET"),
    ("text_sections", "Summary and Sources are mentioned", ["Summary", "Sources"], "NOT_MET"),
    ("text_sections", "```md\n# Summary\n```", ["Summary"], "NOT_MET"),
    ("json_fields", "x" * 100001, ["summary"], "INCONCLUSIVE"),
], ids=["exists", "missing", "json-fields", "json-array", "invalid-json", "headings", "mentions-only", "code-fence", "oversized"])
def test_bounded_deterministic_verifier(rig, tmp_path, kind, content, required, status):
    runtime, tool, _, service, _ = attach(rig, tmp_path)
    if content is not None:
        (tmp_path / "report.json").write_text(content, encoding="utf-8")
    task = accepted_task(runtime, tool, [criterion(tmp_path, kind, required=required)])
    state = drive(service, batch(service, task)["batch_id"])
    assert state["tasks"][0]["goal_verification"]["status"] == status


def test_manual_review_is_durable_idempotent_and_does_not_change_verification(rig, tmp_path):
    runtime, tool, _, service, sessions = attach(rig, tmp_path)
    (tmp_path / "report.json").write_text("{}", encoding="utf-8")
    task = accepted_task(runtime, tool, [criterion(tmp_path)])
    b = batch(service, task)
    drive(service, b["batch_id"])
    payload = {"client_request_id":"review-once", "decision":"ACCEPTED", "note":"Reviewed by owner"}
    first = service.review(b["batch_id"], task.task_id, **payload)
    assert service.review(b["batch_id"], task.task_id, **payload) == first
    from agent.overnight import OvernightConflict, OvernightBatchService
    with pytest.raises(OvernightConflict):
        service.review(b["batch_id"], task.task_id, **{**payload,"decision":"NEEDS_CHANGES"})
    assert runtime.get_task(task.task_id).status == "COMPLETED"
    service.shutdown()
    fresh = OvernightBatchService(runtime, service.executor)
    try:
        state = fresh.status(b["batch_id"])
        assert state["tasks"][0]["operator_review"] == first
        assert state["tasks"][0]["goal_verification"]["status"] == "NOT_MET"
    finally:
        fresh.shutdown()


def test_review_refuses_unknown_and_active_workers(rig, tmp_path, monkeypatch):
    runtime, tool, _, service, _ = rig
    task = prepare(runtime, tool)
    b = batch(service, task)
    from agent.overnight import OvernightConflict
    with pytest.raises(OvernightConflict):
        service.review(b["batch_id"], task.task_id, client_request_id="too-early", decision="ACCEPTED")
    drive(service, b["batch_id"])
    monkeypatch.setattr(service, "worker_active", lambda _: True)
    with pytest.raises(OvernightConflict):
        service.review(b["batch_id"], task.task_id, client_request_id="active", decision="ACCEPTED")
    monkeypatch.setattr(service, "worker_active", lambda _: False)
    runtime.update_step(task.steps[0].step_id, "UNKNOWN")
    runtime.update_task_status(task.task_id, "UNKNOWN")
    with pytest.raises(OvernightConflict):
        service.review(b["batch_id"], task.task_id, client_request_id="unknown", decision="ACCEPTED")


def test_typed_plan_keeps_its_integrity_with_explicit_acceptance_steps(rig, tmp_path):
    from core.action_pipeline import ActionDecisionPipeline
    from core.capabilities import Capability, registry as caps
    from tests.test_typed_task_runtime import SemanticTool, PlanLLM, _step
    runtime, _, executor, service, _ = attach(rig, tmp_path)
    caps.register(Capability(capability_id="test.echo", name="Typed scratch", description="test", category="test"))
    tool = SemanticTool()
    executor.registry.register(tool)
    (tmp_path / "report.json").write_text('{"summary":1,"sources":[]}', encoding="utf-8")
    goal = "Read report input"
    resolution = ActionDecisionPipeline(executor.registry, executor=executor).prepare_task_plan(
        goal, PlanLLM({"steps": [_step("input")]}), task_id="typed_acceptance")
    assert resolution.plan is not None
    task = runtime.create_typed_task(goal=goal, session_id="test", task_id="typed_acceptance",
        typed_plan=resolution.plan, initially_paused=True, acceptance_criteria=[criterion(tmp_path)])
    state = drive(service, batch(service, task)["batch_id"])
    assert state["tasks"][0]["goal_verification"]["status"] == "MET"
    assert tool.calls == ["input"]


def test_pause_revokes_verifier_admission_and_resume_does_not_replay_action(rig, tmp_path):
    from tools.base import ToolResult
    runtime, tool, _, service, _ = attach(rig, tmp_path)
    (tmp_path / "report.json").write_text('{"summary":1,"sources":[]}', encoding="utf-8")
    task = accepted_task(runtime, tool, [criterion(tmp_path)])
    b = batch(service, task)
    def pause(_):
        service.pause(b["batch_id"])
        return ToolResult(ok=True, tool=tool.name)
    tool.callback = pause
    state = drive(service, b["batch_id"])
    assert state["status"] == "PAUSED"
    assert runtime.get_step(task.steps[-1].step_id).attempt == 0
    service.resume(b["batch_id"])
    assert drive(service, b["batch_id"])["tasks"][0]["goal_verification"]["status"] == "MET"
    assert tool.calls == [""]


def test_snapshot_integrity_and_contract_tampering_fail_closed(rig, tmp_path):
    from memory.models import DurableTaskRecord
    runtime, tool, _, service, sessions = attach(rig, tmp_path)
    (tmp_path / "report.json").write_text('{"summary":1,"sources":[]}', encoding="utf-8")
    task = accepted_task(runtime, tool, [criterion(tmp_path)])
    b = batch(service, task)
    drive(service, b["batch_id"])
    step = runtime.get_step(task.steps[-1].step_id)
    result = step.result
    result["data"]["acceptance"]["snapshot"]["content_base64"] = "Y29ycnVwdA=="
    runtime.update_step(step.step_id, "COMPLETED", result=result)
    assert service.status(b["batch_id"])["tasks"][0]["goal_verification"]["status"] == "INCONCLUSIVE"
    from agent.overnight import OvernightConflict
    with pytest.raises(OvernightConflict):
        service.artifact(b["batch_id"], task.task_id, "output")
    with sessions() as session:
        row = session.get(DurableTaskRecord, task.task_id)
        metadata = json.loads(row.metadata_json)
        metadata["task_acceptance"]["criteria"][0]["required"] = ["different"]
        row.metadata_json = json.dumps(metadata)
        session.commit()
    assert service.status(b["batch_id"])["tasks"][0]["goal_verification"]["status"] == "INCONCLUSIVE"


def test_manual_settlement_cannot_inject_a_goal_verdict(rig, tmp_path):
    runtime, tool, _, service, _ = attach(rig, tmp_path)
    task = accepted_task(runtime, tool, [criterion(tmp_path)])
    b = batch(service, task)
    check = task.steps[-1]
    runtime.update_step(task.steps[0].step_id, "COMPLETED")
    runtime.update_step(check.step_id, "UNKNOWN")
    runtime.update_task_status(task.task_id, "UNKNOWN")
    runtime.settle_ambiguous_step(task.task_id, check.step_id, True,
        evidence=[{"kind":"POSTCONDITION", "verified":True,"source":"operator","reference":"inspection"}],
        result={"data":{"acceptance":{"status":"MET"}}})
    assert "acceptance" not in runtime.get_step(check.step_id).result["data"]
    assert service.status(b["batch_id"])["tasks"][0]["goal_verification"]["status"] == "INCONCLUSIVE"


def test_api_preparation_review_snapshot_auth_and_daemon_independence(rig, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from server.config import settings
    from server.routes import agent, overnight
    runtime, tool, executor, service, _ = attach(rig, tmp_path)
    monkeypatch.setattr(settings, "auth_token", "test-results-token")
    monkeypatch.setattr(agent, "get_task_runtime", lambda: runtime)
    monkeypatch.setattr(agent, "_get_task_executor", lambda: executor)
    monkeypatch.setattr(overnight, "get_service", lambda: service)
    running = SimpleNamespace(is_running=True)
    monkeypatch.setattr("server.runtime.get_runtime", lambda: SimpleNamespace(daemon=running))
    app = FastAPI(); app.include_router(agent.router); app.include_router(overnight.router)
    auth = {"Authorization":"Bearer test-results-token"}
    (tmp_path / "report.json").write_text('{"summary":"private body","sources":[]}', encoding="utf-8")
    with TestClient(app) as client:
        body = {"goal":"Report", "defer_execution":True, "steps":[{"tool":tool.name,"arguments":{}}],
                "acceptance_criteria":[criterion(tmp_path)]}
        assert client.post("/api/agent/tasks", json={**body,"defer_execution":False}, headers=auth).status_code == 422
        assert client.post("/api/agent/tasks", json={**body,"steps":[]}, headers=auth).status_code == 422
        assert runtime.list_tasks() == []
        task_response = client.post("/api/agent/tasks", json=body, headers=auth)
        assert task_response.status_code == 200, task_response.text
        task_id = task_response.json()["task_id"]
        b = service.create([task_id], client_request_id="api-results", not_before=time.time()-1, ends_at=time.time()+60)
        drive(service, b["batch_id"])
        running.is_running = False
        prefix = f"/api/agent/overnight/batches/{b['batch_id']}/tasks/{task_id}"
        payload = {"client_request_id":"api-review", "decision":"ACCEPTED", "actor":"forged"}
        assert client.post(prefix+"/review", json=payload, headers=auth).status_code == 422
        payload.pop("actor")
        for method, suffix in [("POST","/review"),("GET","/reviews"),("GET","/artifacts/output")]:
            assert client.request(method, prefix+suffix, json=payload if method=="POST" else None).status_code == 401
        reviewed = client.post(prefix+"/review", json=payload, headers=auth)
        assert reviewed.status_code == 200, reviewed.text
        assert reviewed.json()["actor"] == "authenticated_operator"
        assert client.post(prefix+"/review", json=payload, headers=auth).json() == reviewed.json()
        assert client.post(prefix+"/review", json={**payload,"note":"changed"}, headers=auth).status_code == 409
        assert len(client.get(prefix+"/reviews", headers=auth).json()["reviews"]) == 1
        snapshot = client.get(prefix+"/artifacts/output", headers=auth)
        assert snapshot.status_code == 200 and snapshot.headers["cache-control"] == "no-store"
        assert client.get(prefix+"/artifacts/absent", headers=auth).status_code == 404
        report = client.get(f"/api/agent/overnight/batches/{b['batch_id']}/report", headers=auth)
        assert report.json()["schema_version"] == 2
        assert "private body" not in report.text and "content_base64" not in report.text


def test_live_timeout_helper_blocks_settlement_even_after_runtime_worker_returns(rig):
    import threading
    from tools.base import ToolResult
    runtime, tool, _, service, _ = rig
    entered, release = threading.Event(), threading.Event()
    def delayed(_):
        entered.set(); release.wait(4)
        return ToolResult(ok=True, tool=tool.name)
    tool.callback = delayed
    task = prepare(runtime, tool, timeout_seconds=1)
    b = batch(service, task)
    try:
        service.tick(); assert entered.wait(2)
        end = time.monotonic() + 3
        while runtime.get_task(task.task_id).status != "UNKNOWN" and time.monotonic() < end:
            time.sleep(.01)
        assert service.worker_active(task.task_id)
        with pytest.raises(ValueError, match="active executor"):
            runtime.settle_ambiguous_step(task.task_id, task.steps[0].step_id, True,
                evidence=[{"kind":"OBSERVATION","source":"operator","reference":"inspection","verified":True}])
        assert runtime.get_step(task.steps[0].step_id).status == "UNKNOWN"
    finally:
        release.set()


def test_multiple_review_decisions_preserve_latest_order_and_prior_audit(rig):
    runtime, tool, _, service, _ = rig
    task = prepare(runtime, tool)
    b = batch(service, task)
    drive(service, b["batch_id"])
    first = service.review(b["batch_id"], task.task_id, client_request_id="first", decision="NEEDS_CHANGES")
    second = service.review(b["batch_id"], task.task_id, client_request_id="second", decision="ACCEPTED")
    assert service.reviews(b["batch_id"], task.task_id) == [second, first]
    assert service.status(b["batch_id"])["tasks"][0]["operator_review"] == second
