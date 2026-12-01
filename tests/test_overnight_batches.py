"""Real SQLite + existing executor; no model, OS input or live user jobs."""
import threading
import time

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from agent.overnight import OvernightBatchService, OvernightConflict, admission
from agent.task_runtime import TaskRuntime
from core.capabilities import Capability, registry as caps
from memory.models import OvernightBatchRecord
from memory.sqlite import init_task_tables
from tools.base import Parameter, Tool, ToolResult, ToolRisk
from tools.executor import ToolExecutor, ToolPolicy
from tools.outcome import SideEffect
from tools.registry import ToolRegistry


class NightTool(Tool):
    name = "test.night"
    capability = "test.overnight"
    parameters = (Parameter(name="value", type="string", required=False),)
    side_effect = SideEffect.READ_ONLY
    risk = ToolRisk.SAFE

    def __init__(self):
        self.calls = []
        self.callback = None
        super().__init__()

    def execute(self, value=""):
        self.calls.append(value)
        if self.callback:
            return self.callback(value)
        return ToolResult(ok=True, output=value, tool=self.name, side_effect=self.side_effect.value)


@pytest.fixture
def rig(tmp_path):
    caps.register(Capability(capability_id="test.overnight", name="Night", description="test", category="test"))
    engine = create_engine(f"sqlite:///{tmp_path / 'night.db'}", connect_args={"check_same_thread": False})
    init_task_tables(bind=engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    runtime = TaskRuntime(session_factory=sessions)
    tool = NightTool()
    executor = ToolExecutor(registry=ToolRegistry([tool]), policy=ToolPolicy(
        enabled=True, allow_all=True, auto_approve=frozenset({ToolRisk.SAFE}),
    ))
    service = OvernightBatchService(runtime, executor)
    yield runtime, tool, executor, service, sessions
    service.shutdown()
    for worker in list(runtime.workers._workers.values()):
        if getattr(worker, "thread", None):
            worker.thread.join(timeout=2)
    engine.dispose()


def prepare(runtime, tool, value="job", **overrides):
    step = dict(tool=tool.name, name="work", arguments={"value": value}, side_effect=tool.side_effect.value,
                timeout_seconds=1, retry_policy={"max_attempts": 2, "backoff": 0})
    step.update(overrides)
    return runtime.create_task(goal=f"Prepared {value}", initially_paused=True, steps=[step])


def batch(service, *tasks, **kwargs):
    window = {"not_before": time.time() - 1, "ends_at": time.time() + 120}
    window.update(kwargs)
    return service.create([t.task_id for t in tasks], client_request_id="request", **window)


def drive(service, batch_id, timeout=4):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        service.tick()
        state = service.status(batch_id)
        if state["status"] not in {"RUNNING", "SCHEDULED", "PAUSING", "CANCELLING"} and not state["worker_active"]:
            return state
        time.sleep(.01)
    raise AssertionError(service.status(batch_id))


def test_prepared_creation_is_paused_before_initial_insert(rig):
    runtime, tool, executor, _, _ = rig
    task = prepare(runtime, tool)
    assert task.status == "PAUSED"
    assert runtime.run_all_ready_steps(executor) == 0
    assert runtime.execute_compound_task(task.task_id, executor).status == "PAUSED"
    assert tool.calls == []


def test_schedule_direct_daemon_and_recovery_cannot_bypass(rig):
    runtime, tool, executor, service, _ = rig
    task = prepare(runtime, tool)
    b = batch(service, task, not_before=time.time()+30)
    runtime.resume_task(task.task_id)  # even an explicit task-only resume cannot admit it
    runtime.execute_compound_task(task.task_id, executor, interactive=False)
    runtime.resume_all_active(executor)
    assert runtime.run_all_ready_steps(executor) == 0
    service.tick()
    assert not admission(runtime, task.task_id)
    assert service.status(b["batch_id"])["status"] == "SCHEDULED"
    assert tool.calls == []


def test_jobs_run_sequentially_and_completion_is_not_goal_verification(rig):
    runtime, tool, _, service, _ = rig
    tasks = [prepare(runtime, tool, str(i)) for i in range(3)]
    b = batch(service, *tasks)
    result = drive(service, b["batch_id"])
    assert result["status"] == "COMPLETED"
    assert tool.calls == ["0", "1", "2"]
    assert {t["outcome"] for t in result["tasks"]} == {"EXECUTION_COMPLETED_UNVERIFIED"}
    for _ in range(3):
        service.tick()
    assert len(tool.calls) == 3


def test_blocked_job_keeps_confirmation_and_next_independent_job_runs(rig):
    runtime, tool, executor, service, _ = rig
    dangerous = NightTool()
    dangerous.name, dangerous.risk = "test.confirm", ToolRisk.DANGEROUS
    executor.registry.register(dangerous)
    first, second = prepare(runtime, dangerous), prepare(runtime, tool, "next")
    b = batch(service, first, second)
    result = drive(service, b["batch_id"])
    assert result["status"] == "NEEDS_ATTENTION"
    assert [t["disposition"] for t in result["tasks"]] == ["BLOCKED", "COMPLETED"]
    assert dangerous.calls == [] and tool.calls == ["next"]
    confirmation = runtime.get_confirmation_for_step(first.steps[0].step_id)
    assert confirmation.status == "PENDING"


def test_unknown_stops_whole_batch(rig):
    runtime, tool, _, service, _ = rig
    tool.callback = lambda _: ToolResult(ok=False, status="UNKNOWN", tool=tool.name)
    b = batch(service, prepare(runtime, tool, "unknown"), prepare(runtime, tool, "not-run"))
    result = drive(service, b["batch_id"])
    assert result["status"] == "NEEDS_ATTENTION"
    assert result["reason"] == "EXECUTION_OUTCOME_UNKNOWN"
    assert tool.calls == ["unknown"]
    with pytest.raises(OvernightConflict, match="reconciliation"):
        service.resume(b["batch_id"])


def test_timeout_readonly_is_not_retried_or_followed(rig):
    runtime, tool, _, service, _ = rig
    finished = threading.Event()
    def slow(_):
        time.sleep(1.15)
        finished.set()
        return ToolResult(ok=True, tool=tool.name)
    tool.callback = slow
    b = batch(service, prepare(runtime, tool, "timeout"), prepare(runtime, tool, "not-run"))
    result = drive(service, b["batch_id"])
    assert result["status"] == "NEEDS_ATTENTION"
    assert result["tasks"][0]["status"] == "UNKNOWN"
    assert tool.calls == ["timeout"]
    assert finished.wait(2)
    service.tick()
    assert tool.calls == ["timeout"]


def test_pause_during_retry_prevents_next_dispatch(rig):
    runtime, tool, _, service, _ = rig
    attempted = threading.Event()
    def fail(_):
        attempted.set()
        return ToolResult(ok=False, status="TRANSIENT_FAILURE", side_effect="READ_ONLY", tool=tool.name)
    tool.callback = fail
    task = prepare(runtime, tool, retry_policy={"max_attempts": 3, "backoff": .5})
    b = batch(service, task)
    service.tick()
    assert attempted.wait(2)
    service.pause(b["batch_id"])
    result = drive(service, b["batch_id"])
    assert result["status"] == "PAUSED"
    time.sleep(.55)
    assert tool.calls == ["job"]


def test_pause_inflight_does_not_claim_stopped(rig):
    runtime, tool, _, service, _ = rig
    entered, release = threading.Event(), threading.Event()
    def hold(_):
        entered.set()
        release.wait(2)
        return ToolResult(ok=True, tool=tool.name)
    tool.callback = hold
    b = batch(service, prepare(runtime, tool, "inflight"), prepare(runtime, tool, "next"))
    service.tick()
    assert entered.wait(2)
    stopped = service.pause(b["batch_id"])
    assert stopped["status"] == "PAUSING" and not stopped["stopped"]
    release.set()
    result = drive(service, b["batch_id"])
    assert result["status"] == "PAUSED" and result["stopped"]
    assert tool.calls == ["inflight"]


def test_expired_window_cannot_dispatch_even_without_daemon_tick(rig):
    runtime, tool, executor, service, sessions = rig
    task = prepare(runtime, tool)
    b = batch(service, task)
    with sessions() as session:
        row = session.get(OvernightBatchRecord, b["batch_id"])
        row.status, row.active_task_id, row.ends_at = "RUNNING", task.task_id, time.time()-1
        session.commit()
    runtime.resume_task(task.task_id)
    runtime.execute_compound_task(task.task_id, executor)
    service.tick()
    assert service.status(b["batch_id"])["status"] == "EXPIRED"
    assert tool.calls == []


def test_cancel_is_scoped_and_idempotent(rig):
    runtime, tool, _, service, _ = rig
    member, unrelated = prepare(runtime, tool), prepare(runtime, tool, "unrelated")
    b = batch(service, member)
    assert service.pause(b["batch_id"], cancel=True)["status"] == "CANCELLED"
    assert service.pause(b["batch_id"], cancel=True)["status"] == "CANCELLED"
    assert runtime.get_task(member.task_id).status == "CANCELLED"
    assert runtime.get_task(unrelated.task_id).status == "PAUSED"


def test_request_id_replay_returns_same_batch_but_conflicting_payload_fails(rig):
    runtime, tool, _, service, _ = rig
    task = prepare(runtime, tool)
    start, end = time.time()-1, time.time()+120
    first = batch(service, task, not_before=start, ends_at=end)
    second = batch(service, task, not_before=start, ends_at=end)
    assert first["batch_id"] == second["batch_id"]
    with pytest.raises(OvernightConflict):
        batch(service, task, not_before=start, ends_at=end+1)
    assert len(service.list()) == 1


@pytest.mark.parametrize("start,end", [(1,1),(2,1),(1,43202),(True,20),(float('nan'),20),(1,float('inf')),
                                       (10**1000,10**1000+1),(0,10**1000)])
def test_invalid_windows_rejected(rig, start, end):
    runtime, tool, _, service, _ = rig
    with pytest.raises(ValueError):
        batch(service, prepare(runtime, tool), not_before=start, ends_at=end)


def test_restart_marks_effect_unknown_and_never_replays(rig):
    runtime, tool, executor, service, sessions = rig
    task = prepare(runtime, tool)
    b = batch(service, task)
    runtime.update_step(task.steps[0].step_id, "RUNNING", attempt=1)
    runtime.update_task_status(task.task_id, "RUNNING")
    with sessions() as session:
        row = session.get(OvernightBatchRecord, b["batch_id"])
        row.status, row.active_task_id = "RUNNING", task.task_id
        session.commit()
    fresh_runtime = TaskRuntime(session_factory=sessions)
    assert not admission(fresh_runtime, task.task_id)
    fresh_runtime.resume_all_active(executor)
    restarted = OvernightBatchService(fresh_runtime, executor)
    assert restarted.status(b["batch_id"])["status"] == "NEEDS_ATTENTION"
    assert fresh_runtime.get_task(task.task_id).status == "UNKNOWN"
    assert fresh_runtime.get_step(task.steps[0].step_id).status == "UNKNOWN"
    restarted.tick()
    assert tool.calls == []
    restarted.shutdown()


def test_shutdown_revokes_admission_and_requires_explicit_resume(rig):
    runtime, tool, executor, service, sessions = rig
    task = prepare(runtime, tool)
    b = batch(service, task)
    service.shutdown()
    runtime.resume_task(task.task_id)
    runtime.execute_compound_task(task.task_id, executor)
    assert tool.calls == []
    fresh = TaskRuntime(session_factory=sessions)
    restarted = OvernightBatchService(fresh, executor)
    restarted.tick()
    assert restarted.status(b["batch_id"])["status"] == "PAUSED"
    restarted.resume(b["batch_id"])
    assert drive(restarted, b["batch_id"])["status"] == "COMPLETED"
    assert tool.calls == ["job"]
    restarted.shutdown()


def test_persistence_admission_failure_prevents_tool_dispatch(rig, monkeypatch):
    runtime, tool, executor, service, _ = rig
    task = prepare(runtime, tool)
    batch(service, task)
    runtime.resume_task(task.task_id)
    import agent.overnight as module
    def broken(*_):
        raise OSError("disk unavailable")
    monkeypatch.setattr(module, "admission", broken)
    runtime.execute_compound_task(task.task_id, executor)
    assert tool.calls == []


def test_approval_waits_for_explicit_batch_resume(rig):
    runtime, tool, executor, service, _ = rig
    tool.risk = ToolRisk.DANGEROUS
    task = prepare(runtime, tool)
    b = batch(service, task)
    drive(service, b["batch_id"])
    conf = runtime.get_confirmation_for_step(task.steps[0].step_id)
    runtime.resolve_confirmation(task.task_id, "APPROVED", confirmation_id=conf.confirmation_id)
    runtime.execute_compound_task(task.task_id, executor, interactive=False)
    assert tool.calls == []
    service.resume(b["batch_id"])
    assert drive(service, b["batch_id"])["status"] == "COMPLETED"
    assert tool.calls == ["job"]


def test_restart_invalidates_approval_and_requests_fresh_consent(rig):
    runtime, tool, executor, service, sessions = rig
    tool.risk = ToolRisk.DANGEROUS
    task = prepare(runtime, tool)
    b = batch(service, task)
    drive(service, b["batch_id"])
    old = runtime.get_confirmation_for_step(task.steps[0].step_id)
    runtime.resolve_confirmation(task.task_id, "APPROVED", confirmation_id=old.confirmation_id)
    fresh_runtime = TaskRuntime(session_factory=sessions)
    fresh = OvernightBatchService(fresh_runtime, executor)
    with pytest.raises(ValueError, match="INVALIDATED"):
        fresh_runtime.resolve_confirmation(task.task_id, "APPROVED", confirmation_id=old.confirmation_id)
    fresh.resume(b["batch_id"])
    assert drive(fresh, b["batch_id"])["status"] == "NEEDS_ATTENTION"
    new = fresh_runtime.get_confirmation_for_step(task.steps[0].step_id)
    assert new.confirmation_id != old.confirmation_id
    assert new.status == "PENDING" and tool.calls == []
    fresh_runtime.resolve_confirmation(task.task_id, "APPROVED", confirmation_id=new.confirmation_id)
    fresh.resume(b["batch_id"])
    assert drive(fresh, b["batch_id"])["status"] == "COMPLETED"
    assert tool.calls == ["job"]
    fresh.shutdown()


def test_pause_after_completed_step_does_not_replay_it(rig):
    runtime, tool, _, service, _ = rig
    entered, release = threading.Event(), threading.Event()
    def hold(_):
        entered.set(); release.wait(2)
        return ToolResult(ok=True, tool=tool.name)
    tool.callback = hold
    b = batch(service, prepare(runtime, tool, "first"), prepare(runtime, tool, "second"))
    service.tick()
    assert entered.wait(2)
    service.pause(b["batch_id"])
    release.set()
    assert drive(service, b["batch_id"])["status"] == "PAUSED"
    tool.callback = None
    service.resume(b["batch_id"])
    assert drive(service, b["batch_id"])["status"] == "COMPLETED"
    assert tool.calls == ["first", "second"]


def test_daemon_tick_drives_batch_using_existing_worker(rig):
    from daemon.supervisor import AuraDaemon
    runtime, tool, executor, service, _ = rig
    b = batch(service, prepare(runtime, tool))
    daemon = AuraDaemon(task_runtime=runtime, tool_executor=executor, overnight_service=service,
                        backup_interval=0, prune_interval=0)
    daemon.step_once()
    end = time.monotonic()+3
    while time.monotonic()<end and service.status(b["batch_id"])["status"] != "COMPLETED":
        daemon.step_once(); time.sleep(.01)
    assert service.status(b["batch_id"])["status"] == "COMPLETED"
    assert tool.calls == ["job"]


def test_api_auth_deferred_preparation_idempotency_and_reports(rig, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from server.config import settings
    from server.routes import agent, overnight
    runtime, tool, executor, service, _ = rig
    monkeypatch.setattr(settings, "auth_token", "test-night-token")
    monkeypatch.setattr(agent, "get_task_runtime", lambda: runtime)
    monkeypatch.setattr(agent, "_get_task_executor", lambda: executor)
    monkeypatch.setattr(overnight, "get_service", lambda: service)
    monkeypatch.setattr("server.runtime.get_runtime", lambda: SimpleNamespace(daemon=SimpleNamespace(is_running=True)))
    app = FastAPI(); app.include_router(agent.router); app.include_router(overnight.router)
    auth = {"Authorization": "Bearer test-night-token"}
    with TestClient(app) as client:
        response = client.post("/api/agent/tasks", headers=auth, json={
            "goal": "Prepared through API", "defer_execution": True, "run_async": False,
            "steps": [{"tool": tool.name, "arguments": {"value": "private-input"}}],
        })
        assert response.status_code == 200, response.text
        task_id = response.json()["task_id"]
        assert response.json()["status"] == "PAUSED" and tool.calls == []
        assert client.get("/api/agent/overnight/prepared", headers=auth).json()["tasks"][0]["task_id"] == task_id
        payload = {"task_ids": [task_id], "client_request_id": "api-request", "not_before": time.time(), "ends_at": time.time()+60}
        first = client.post("/api/agent/overnight/batches", headers=auth, json=payload)
        assert first.status_code == 200, first.text
        batch_id = first.json()["batch_id"]
        assert client.post("/api/agent/overnight/batches", headers=auth, json=payload).json()["batch_id"] == batch_id
        paths = [("GET", "/readiness"), ("GET", "/prepared"), ("GET", "/batches"), ("POST", "/batches"),
                 ("GET", f"/batches/{batch_id}"), ("GET", f"/batches/{batch_id}/report"),
                 *[("POST", f"/batches/{batch_id}/{action}") for action in ("pause", "resume", "cancel")]]
        for method, path in paths:
            assert client.request(method, "/api/agent/overnight"+path, json=payload if path=="/batches" else None).status_code == 401
        report = client.get(f"/api/agent/overnight/batches/{batch_id}/report", headers=auth)
        assert report.status_code == 200 and "private-input" not in report.text
        assert client.post("/api/agent/overnight/batches", headers=auth, json={**payload, "title": "different"}).status_code == 409
        assert client.get("/api/agent/overnight/batches/absent", headers=auth).status_code == 404
        assert client.post(f"/api/agent/overnight/batches/{batch_id}/pause", headers=auth).json()["stopped"]
        assert client.post(f"/api/agent/overnight/batches/{batch_id}/cancel", headers=auth).json()["status"] == "CANCELLED"


def test_api_refuses_scheduling_without_daemon(rig, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    from server.config import settings
    from server.routes import overnight
    _, _, _, service, _ = rig
    monkeypatch.setattr(settings, "auth_token", "test-night-token")
    monkeypatch.setattr(overnight, "get_service", lambda: service)
    monkeypatch.setattr("server.runtime.get_runtime", lambda: SimpleNamespace(daemon=None))
    app=FastAPI(); app.include_router(overnight.router)
    with TestClient(app, headers={"Authorization":"Bearer test-night-token"}) as client:
        assert client.get("/api/agent/overnight/readiness").json()["ready"] is False
        assert client.post("/api/agent/overnight/batches", json={
            "task_ids":["example"], "client_request_id":"no-scheduler", "not_before":1, "ends_at":2,
        }).status_code == 503
        service.shutdown()
        monkeypatch.setattr("server.runtime.get_runtime",lambda:SimpleNamespace(daemon=SimpleNamespace(is_running=True)))
        assert client.get("/api/agent/overnight/readiness").json()["reason"]=="COORDINATOR_CLOSED"


def test_public_console_asset_has_no_credential_or_html_sinks():
    from pathlib import Path
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from server.routes.console import router
    source=Path("web/overnight.js").read_text(encoding="utf-8")
    assert "innerHTML" not in source and "eval(" not in source
    assert "Authorization" not in source  # existing apiReq owns auth
    app=FastAPI(); app.include_router(router)
    with TestClient(app) as client:
        assert client.get("/console/assets/overnight.js").status_code == 200
        assert client.get("/console/assets/overnight.py").status_code == 404


def test_failed_admission_commit_never_starts_worker(rig, monkeypatch):
    runtime, tool, _, service, sessions = rig
    b=batch(service, prepare(runtime, tool))
    original=sessions.class_.commit
    def fail_admit(session):
        if any(isinstance(row,OvernightBatchRecord) and row.status=="RUNNING" for row in session.dirty):
            raise OSError("simulated disk error before admission commit")
        return original(session)
    with monkeypatch.context() as patch:
        patch.setattr(sessions.class_,"commit",fail_admit)
        with pytest.raises(OSError): service.tick()
    assert tool.calls==[]
    assert service.status(b["batch_id"])["status"]=="SCHEDULED"
    assert drive(service,b["batch_id"])["status"]=="COMPLETED"
    assert tool.calls==["job"]


def test_revoked_tool_policy_blocks_dispatch(rig):
    runtime,tool,executor,service,_=rig
    b=batch(service,prepare(runtime,tool))
    executor.policy=ToolPolicy(enabled=False,allow_all=False)
    state=drive(service,b["batch_id"])
    assert state["status"]=="NEEDS_ATTENTION"
    assert state["tasks"][0]["status"]=="UNKNOWN"
    assert tool.calls==[]


def test_missing_tool_does_not_trigger_synthesis(rig):
    from types import SimpleNamespace
    runtime,tool,executor,service,_=rig
    b=batch(service,prepare(runtime,tool))
    def forbidden(*args,**kwargs): raise AssertionError("overnight must not synthesize tools")
    runtime.synthesis_engine=SimpleNamespace(recover=forbidden,synthesize=forbidden)
    executor.registry=ToolRegistry([])
    state=drive(service,b["batch_id"])
    assert state["status"]=="NEEDS_ATTENTION"
    assert state["tasks"][0]["status"]=="UNKNOWN"
    assert tool.calls==[]


def test_cancel_inflight_preserves_uncertainty_and_blocks_next_job(rig):
    runtime,tool,_,service,_=rig
    entered,release=threading.Event(),threading.Event()
    def hold(_):
        entered.set();release.wait(2)
        return ToolResult(ok=True,tool=tool.name)
    tool.callback=hold
    b=batch(service,prepare(runtime,tool,"inflight"),prepare(runtime,tool,"next"))
    service.tick();assert entered.wait(2)
    state=service.pause(b["batch_id"],cancel=True)
    assert state["status"]=="CANCELLING" and not state["stopped"]
    release.set();state=drive(service,b["batch_id"])
    assert state["status"]=="CANCELLED" and state["effect_uncertain"]
    assert not state["stopped"] and tool.calls==["inflight"]


def test_timed_out_executor_thread_remains_visible_and_blocks_new_batch(rig):
    runtime,tool,_,service,_=rig
    entered,release=threading.Event(),threading.Event()
    def hold(_):
        entered.set();release.wait(4)
        return ToolResult(ok=True,tool=tool.name)
    tool.callback=hold
    task=prepare(runtime,tool,"timeout")
    b=batch(service,task)
    service.tick();assert entered.wait(2)
    time.sleep(1.1);service.tick()
    state=service.status(b["batch_id"])
    assert state["status"]=="NEEDS_ATTENTION" and state["worker_active"] and not state["stopped"]
    assert service.pause(b["batch_id"],cancel=True)["status"]=="CANCELLING"
    release.set();state=drive(service,b["batch_id"])
    assert state["status"]=="CANCELLED" and state["effect_uncertain"]
    new=prepare(runtime,tool,"new")
    with pytest.raises(OvernightConflict,match="unresolved effect"):
        service.create([new.task_id],client_request_id="new",not_before=time.time(),ends_at=time.time()+60)
    assert tool.calls==["timeout"]


def test_duplicate_executor_does_not_hold_execution_lock_while_waiting_for_database(rig, monkeypatch):
    from memory.sqlite import db_lock
    runtime,tool,executor,_,_=rig
    task=prepare(runtime,tool)
    runtime._active_executions.add(task.task_id)
    original=runtime.get_task
    waiting=threading.Event()
    def get_task(task_id):
        waiting.set()
        return original(task_id)
    monkeypatch.setattr(runtime,"get_task",get_task)
    thread=threading.Thread(target=lambda:runtime.execute_compound_task(task.task_id,executor))
    try:
        with db_lock:
            thread.start();assert waiting.wait(2)
            acquired=runtime._execution_lock.acquire(timeout=.2)
            if acquired: runtime._execution_lock.release()
        thread.join(2)
        assert acquired, "duplicate caller inverted SQLite/execution lock order"
        assert not thread.is_alive() and tool.calls==[]
    finally:
        runtime._active_executions.discard(task.task_id)
        thread.join(2)


def test_stopping_daemon_revokes_batch_admission(rig):
    from daemon.supervisor import AuraDaemon
    runtime,tool,executor,service,_=rig
    task=prepare(runtime,tool)
    b=batch(service,task)
    daemon=AuraDaemon(task_runtime=runtime,tool_executor=executor,overnight_service=service)
    daemon.stop()
    assert service._closed and service.status(b["batch_id"])["status"]=="PAUSED"
    runtime.resume_task(task.task_id)
    runtime.execute_compound_task(task.task_id,executor)
    assert tool.calls==[]


def test_emergency_disk_error_revokes_admission_in_memory(rig, monkeypatch):
    runtime,tool,executor,service,_=rig
    task=prepare(runtime,tool)
    batch(service,task)
    with monkeypatch.context() as patch:
        def broken(*args,**kwargs): raise OSError("simulated disk error")
        patch.setattr(service,"list",broken)
        with pytest.raises(OSError): service.interrupt()
    assert service._closed and not admission(runtime,task.task_id)
    runtime.resume_task(task.task_id)
    runtime.execute_compound_task(task.task_id,executor)
    assert tool.calls==[]


def test_server_stops_daemon_even_when_overnight_persistence_fails():
    from types import SimpleNamespace
    from unittest.mock import Mock
    from server.runtime import ServerRuntime
    runtime=object.__new__(ServerRuntime)
    runtime.overnight_service=SimpleNamespace(shutdown=Mock(side_effect=OSError("disk")))
    daemon=SimpleNamespace(stop=Mock())
    runtime.daemon=daemon
    runtime._desktop_session=None
    runtime.started=True
    runtime.services=SimpleNamespace(plugins=None,stt=None)
    runtime.stop()
    daemon.stop.assert_called_once()
    assert runtime.started is False
