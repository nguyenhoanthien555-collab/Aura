"""Recovery acceptance: isolated SQLite, explicit crash windows and no real device input."""
import json
import threading
import time
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from agent.task_runtime import TaskRuntime, TaskStatus, StepStatus
from core.capabilities import registry as caps, Capability
from memory.sqlite import init_task_tables
from tools.base import Tool, ToolResult, ToolRisk, Parameter
from tools.executor import ToolExecutor, ToolPolicy
from tools.outcome import SideEffect, ToolStatus
from tools.registry import ToolRegistry


class RecoveryTool(Tool):
    capability = "test.echo"
    risk = ToolRisk.SAFE
    parameters = (Parameter(name="value", type="string", required=False),)

    def __init__(self, name="test.recovery", side_effect=SideEffect.NON_IDEMPOTENT, verdict=True):
        self.name = name
        self.side_effect = side_effect
        self.verdict = verdict
        self.calls = []
        self.probes = []
        self.callback = None
        super().__init__()

    def execute(self, value=""):
        self.calls.append((value, time.time()))
        if self.callback:
            return self.callback()
        return ToolResult(ok=True, output=value, data={"value": value}, tool=self.name,
                          side_effect=self.side_effect.value)

    def verify(self, value=""):
        self.probes.append(value)
        return self.verdict


@pytest.fixture
def setup_runtime(tmp_path):
    caps.register(Capability(capability_id="test.echo", name="Recovery test", description="Test", category="test"))
    engine = create_engine(f"sqlite:///{tmp_path / 'recovery.db'}", connect_args={"check_same_thread": False})
    init_task_tables(bind=engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    runtime = TaskRuntime(session_factory=sessions)
    def make(*tools):
        return ToolExecutor(registry=ToolRegistry(list(tools)), policy=ToolPolicy(
            enabled=True, allow_all=True, auto_approve=frozenset({ToolRisk.SAFE}),
        ))
    yield runtime, sessions, make
    engine.dispose()


def create(runtime, tool, **overrides):
    step = dict(name="operation", tool=tool.name, arguments={"value": "bound"},
                side_effect=tool.side_effect.value, retry_policy={"max_attempts": 2, "backoff": 0})
    step.update(overrides)
    task = runtime.create_task(goal="Recovery acceptance", steps=[step])
    return task, runtime.list_steps(task.task_id)[0]


@pytest.mark.parametrize("state", [StepStatus.RUNNING.value, StepStatus.VERIFYING.value])
def test_interrupted_mutation_verified_without_replay(setup_runtime, state):
    runtime, sessions, make = setup_runtime
    tool = RecoveryTool()
    task, step = create(runtime, tool)
    runtime.update_step(step.step_id, state, attempt=1)
    runtime.update_task_status(task.task_id, TaskStatus.RUNNING.value)
    restarted = TaskRuntime(session_factory=sessions)
    assert restarted.recover_task(task.task_id, make(tool)).status == TaskStatus.COMPLETED.value
    assert tool.calls == []
    assert tool.probes == ["bound"]
    assert restarted.get_step(step.step_id).attempt == 1


@pytest.mark.parametrize("verdict", [None, "yes", ToolResult(ok=False, status="UNKNOWN"), ToolResult(ok=False, error="observer unavailable")])
def test_inconclusive_probe_never_becomes_completion(setup_runtime, verdict):
    runtime, sessions, make = setup_runtime
    tool = RecoveryTool(verdict=verdict)
    task, step = create(runtime, tool)
    runtime.update_step(step.step_id, StepStatus.VERIFYING.value, attempt=1)
    runtime.update_task_status(task.task_id, TaskStatus.VERIFYING.value)
    restored = TaskRuntime(session_factory=sessions)
    assert restored.recover_task(task.task_id, make(tool)).status == TaskStatus.UNKNOWN.value
    restored.recover_task(task.task_id, make(tool))
    assert len(tool.probes) == 1
    assert tool.calls == []


def test_probe_uses_completed_dependency_arguments(setup_runtime):
    runtime, sessions, make = setup_runtime
    source = RecoveryTool(name="source", side_effect=SideEffect.READ_ONLY)
    target = RecoveryTool()
    task = runtime.create_task(goal="Bound dependency", steps=[
        dict(step_id="source-step", name="source", tool=source.name, side_effect=source.side_effect.value),
        dict(step_id="target-step", name="target", tool=target.name, side_effect=target.side_effect.value,
             arguments={"value": "${step_0.value}"}, depends_on=["source-step"]),
    ])
    runtime.update_step("source-step", StepStatus.COMPLETED.value, result={"ok": True, "data": {"value": "observed"}})
    runtime.update_step("target-step", StepStatus.RUNNING.value, attempt=1)
    runtime.update_task_status(task.task_id, TaskStatus.RUNNING.value)
    assert TaskRuntime(session_factory=sessions).recover_task(task.task_id, make(source, target)).status == "COMPLETED"
    assert target.probes == ["observed"]
    assert source.calls == target.calls == []


def test_user_handoff_survives_restart_without_reexecution(setup_runtime):
    runtime, sessions, make = setup_runtime
    tool = RecoveryTool()
    task, step = create(runtime, tool)
    runtime.update_step(step.step_id, "WAITING", result={"user_action_required": True})
    runtime.update_task_status(task.task_id, "WAITING", recovery_state="WAITING_FOR_USER", current_step_id=step.step_id)
    restarted = TaskRuntime(session_factory=sessions)
    assert restarted.recover_task(task.task_id, make(tool)).status == "WAITING"
    assert restarted.get_step(step.step_id).status == "WAITING"
    assert tool.calls == tool.probes == []


@pytest.mark.parametrize("control", ["pause", "cancel"])
def test_control_during_retry_prevents_another_dispatch(setup_runtime, control):
    runtime, sessions, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY, verdict=None)
    task, step = create(runtime, tool)
    def stop():
        if control == "pause":
            runtime.pause_task(task.task_id)
        else:
            runtime.cancel_task(task.task_id)
        return ToolResult(ok=False, status="FAILED", error="transient", side_effect=SideEffect.READ_ONLY.value)
    tool.callback = stop
    result = runtime.execute_compound_task(task.task_id, make(tool))
    assert result.status == ("PAUSED" if control == "pause" else "CANCELLED")
    assert len(tool.calls) == 1
    assert runtime.get_step(step.step_id).attempt == 1


def test_retry_budget_remains_exhausted_across_restart(setup_runtime):
    runtime, sessions, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY)
    task, step = create(runtime, tool)
    runtime.update_step(step.step_id, "PENDING", attempt=2)
    runtime.update_task_status(task.task_id, "RUNNING")
    result = TaskRuntime(session_factory=sessions).recover_task(task.task_id, make(tool))
    assert result.status == "FAILED"
    assert tool.calls == []
    assert runtime.get_step(step.step_id).result["error_code"] == "RETRY_BUDGET_EXHAUSTED"


def test_persisted_backoff_is_honored_after_restart(setup_runtime):
    runtime, sessions, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY)
    task, step = create(runtime, tool)
    due = time.time() + .12
    runtime.update_step(step.step_id, "PENDING", attempt=1, result={"retry_not_before": due})
    runtime.update_task_status(task.task_id, "RUNNING")
    assert TaskRuntime(session_factory=sessions).recover_task(task.task_id, make(tool)).status == "COMPLETED"
    assert tool.calls[0][1] >= due
    assert runtime.get_step(step.step_id).attempt == 2


def test_per_task_recovery_never_dispatches_unrelated_work(setup_runtime):
    runtime, _, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY)
    first, _ = create(runtime, tool)
    other, _ = create(runtime, tool)
    assert runtime.recover_task(first.task_id, make(tool)).status == "COMPLETED"
    assert runtime.get_task(other.task_id).status == "PENDING"
    assert len(tool.calls) == 1


def test_recovery_does_not_probe_or_replay_a_live_worker(setup_runtime):
    runtime, _, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY, verdict=None)
    task, _ = create(runtime, tool)
    started, release = threading.Event(), threading.Event()
    def block():
        started.set()
        assert release.wait(3)
        return ToolResult(ok=True, output="done")
    tool.callback = block
    worker = runtime.execute_compound_task_async(task.task_id, make(tool))
    try:
        assert started.wait(1)
        assert runtime.recover_task(task.task_id, make(tool)).status == "RUNNING"
        assert runtime.recovery_status(task.task_id)["next_action"] == "WAIT_FOR_ACTIVE_WORKER"
        assert tool.probes == []
        assert len(tool.calls) == 1
    finally:
        release.set()
        worker.join(3)


def test_recovery_inspection_redacts_payloads(setup_runtime):
    runtime, _, _ = setup_runtime
    tool = RecoveryTool()
    task, step = create(runtime, tool, arguments={"value": "secret-sentinel"})
    runtime.update_step(step.step_id, "UNKNOWN", result={"password": "secret-sentinel"})
    snapshot = runtime.recovery_status(task.task_id)
    assert snapshot["next_action"] == "RECONCILE_WITH_EVIDENCE"
    assert "secret-sentinel" not in json.dumps(snapshot)


def test_false_probe_terminates_without_replaying_mutation(setup_runtime):
    runtime, sessions, make = setup_runtime
    tool = RecoveryTool(verdict=False)
    task, step = create(runtime, tool)
    runtime.update_step(step.step_id, "RUNNING", attempt=1)
    runtime.update_task_status(task.task_id, "RUNNING")
    assert TaskRuntime(session_factory=sessions).recover_task(task.task_id, make(tool)).status == "FAILED"
    assert tool.calls == []


def test_explicit_pause_is_not_resumed_by_recovery(setup_runtime):
    runtime, _, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY)
    task, _ = create(runtime, tool)
    runtime.pause_task(task.task_id)
    assert runtime.recover_task(task.task_id, make(tool)).status == "PAUSED"
    assert tool.calls == []


def test_pending_confirmation_survives_recovery(setup_runtime):
    runtime, sessions, make = setup_runtime
    tool = RecoveryTool()
    task, step = create(runtime, tool)
    runtime.create_confirmation_request(task.task_id, step.step_id, tool.name, arguments=step.arguments)
    runtime.update_step(step.step_id, "WAITING")
    runtime.update_task_status(task.task_id, "WAITING", recovery_state="WAITING_FOR_CONFIRMATION")
    assert TaskRuntime(session_factory=sessions).recover_task(task.task_id, make(tool)).status == "WAITING"
    assert tool.calls == []


def test_bad_retry_schedule_fails_closed(setup_runtime):
    runtime, _, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY)
    task, step = create(runtime, tool)
    runtime.update_step(step.step_id, "PENDING", result={"retry_not_before": "not-a-timestamp"})
    assert runtime.execute_compound_task(task.task_id, make(tool)).status == "UNKNOWN"
    assert tool.calls == []


def test_deadline_during_backoff_blocks_retry(setup_runtime):
    runtime, _, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY)
    task = runtime.create_task(goal="Bounded task", deadline_at=time.time() + .12, steps=[dict(
        name="read", tool=tool.name, side_effect="READ_ONLY", retry_policy={"max_attempts": 2, "backoff": .5},
    )])
    tool.callback = lambda: ToolResult(ok=False, status="FAILED", error="transient", side_effect="READ_ONLY")
    assert runtime.execute_compound_task(task.task_id, make(tool)).status == "FAILED"
    assert runtime.get_task(task.task_id).recovery_state == "DEADLINE_EXPIRED"
    assert len(tool.calls) == 1


def test_step_timeout_does_not_replay_inflight_mutation(setup_runtime):
    runtime, _, make = setup_runtime
    tool = RecoveryTool(verdict=None)
    task, step = create(runtime, tool, timeout_seconds=1)
    release = threading.Event()
    tool.callback = lambda: (release.wait(3) and ToolResult(ok=True, output="late"))
    try:
        result = runtime.execute_compound_task(task.task_id, make(tool))
        assert result.status == "UNKNOWN"
        assert len(tool.calls) == 1
        assert runtime.get_step(step.step_id).attempt == 1
    finally:
        release.set()


@pytest.mark.parametrize("cancel", [False, True])
def test_worker_panic_preserves_unknown_effect_and_cancellation(setup_runtime, monkeypatch, cancel):
    runtime, _, make = setup_runtime
    tool = RecoveryTool()
    task, step = create(runtime, tool)
    def panic(*args, **kwargs):
        runtime.update_task_status(task.task_id, "RUNNING")
        runtime.update_step(step.step_id, "RUNNING", attempt=1)
        if cancel:
            runtime.cancel_task(task.task_id)
        raise RuntimeError("injected worker panic")
    monkeypatch.setattr(runtime, "_execute_compound_task_owned", panic)
    thread = runtime.execute_compound_task_async(task.task_id, make(tool))
    thread.join(3)
    assert not thread.is_alive()
    assert runtime.get_task(task.task_id).status == ("CANCELLED" if cancel else "UNKNOWN")
    assert runtime.get_step(step.step_id).status == "UNKNOWN"
    assert tool.calls == []


def test_required_verification_none_is_unknown_in_normal_execution(setup_runtime):
    runtime, _, make = setup_runtime
    tool = RecoveryTool(verdict=None)
    task, step = create(runtime, tool, verification_required=True)
    assert runtime.execute_compound_task(task.task_id, make(tool)).status == "UNKNOWN"
    assert runtime.get_step(step.step_id).status == "UNKNOWN"
    assert len(tool.calls) == 1


def test_recovery_api_uses_auth_and_targets_only_one_task(setup_runtime, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from server.routes import agent as routes
    from server.auth import settings
    runtime, _, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY)
    task, _ = create(runtime, tool)
    other, _ = create(runtime, tool)
    monkeypatch.setattr(routes, "_task_runtime_instance", runtime)
    monkeypatch.setattr(routes, "_get_task_executor", lambda: make(tool))
    monkeypatch.setattr(settings, "auth_token", "recovery-test-bearer")
    app = FastAPI()
    app.include_router(routes.router)
    client = TestClient(app)
    url = f"/api/agent/tasks/{task.task_id}"
    assert client.get(url + "/recovery").status_code == 401
    headers = {"Authorization": "Bearer recovery-test-bearer"}
    assert client.get(url + "/recovery", headers=headers).json()["next_action"] == "RECOVER"
    assert tool.calls == []
    response = client.post(url + "/recover", headers=headers)
    assert response.status_code == 200
    assert response.json()["status"] == "COMPLETED"
    assert runtime.get_task(other.task_id).status == "PENDING"
    assert client.get("/api/agent/tasks/missing/recovery", headers=headers).status_code == 404


@pytest.mark.parametrize("state", ["RUNNING", "VERIFYING"])
def test_real_child_process_exit_during_mutation_is_reconciled_without_replay(setup_runtime, tmp_path, state):
    import subprocess
    import sys
    from pathlib import Path
    runtime, sessions, make = setup_runtime
    marker = tmp_path / "effect.txt"
    db_url = str(sessions.kw["bind"].url)
    child = r'''
import os, sys
from pathlib import Path
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
import agent.task_runtime as module
from memory.sqlite import init_task_tables
engine = create_engine(sys.argv[1])
init_task_tables(bind=engine)
# TaskRuntime now initializes the injected database directly; no production-DB shim.
runtime = module.TaskRuntime(session_factory=sessionmaker(bind=engine))
task = runtime.create_task(task_id="crash-recovery", goal="Recover mutation", steps=[{
    "step_id": "crash-step", "name": "operation", "tool": "test.recovery",
    "arguments": {"value": "bound"}, "side_effect": "NON_IDEMPOTENT",
}])
Path(sys.argv[2]).write_text("1", encoding="utf-8")
runtime.update_step("crash-step", sys.argv[3], attempt=1)
runtime.update_task_status(task.task_id, "RUNNING")
os._exit(47)
'''
    completed = subprocess.run(
        [sys.executable, "-c", child, db_url, str(marker), state],
        cwd=str(Path(__file__).resolve().parents[1]), timeout=15, capture_output=True, text=True,
    )
    assert completed.returncode == 47, completed.stderr
    class MarkerTool(RecoveryTool):
        def verify(self, value=""):
            self.probes.append(value)
            return marker.read_text(encoding="utf-8") == "1"
    tool = MarkerTool()
    restarted = TaskRuntime(session_factory=sessions)
    assert restarted.recover_task("crash-recovery", make(tool)).status == "COMPLETED"
    assert tool.calls == []
    assert marker.read_text(encoding="utf-8") == "1"
    assert restarted.get_step("crash-step").attempt == 1


def test_pause_interrupts_persisted_backoff_promptly(setup_runtime):
    runtime, _, make = setup_runtime
    tool = RecoveryTool(side_effect=SideEffect.READ_ONLY, verdict=None)
    task, step = create(runtime, tool, retry_policy={"max_attempts": 2, "backoff": 5})
    tool.callback = lambda: ToolResult(ok=False, status="FAILED", error="retryable", side_effect="READ_ONLY")
    worker = runtime.execute_compound_task_async(task.task_id, make(tool))
    try:
        limit = time.monotonic() + 2
        while time.monotonic() < limit and not runtime.get_step(step.step_id).result.get("retry_not_before"):
            time.sleep(.01)
        assert runtime.get_step(step.step_id).result.get("retry_not_before")
        runtime.pause_task(task.task_id)
        worker.join(1)
        assert not worker.is_alive()
        assert runtime.get_task(task.task_id).status == "PAUSED"
        assert len(tool.calls) == 1
    finally:
        runtime.cancel_task(task.task_id)
        worker.join(2)


def test_evidence_settlement_can_resume_remaining_steps_without_replay(setup_runtime):
    runtime, _, make = setup_runtime
    mutation = RecoveryTool()
    followup = RecoveryTool(name="followup", side_effect=SideEffect.READ_ONLY)
    task = runtime.create_task(goal="Reconcile and continue", steps=[
        dict(step_id="mutation", name="mutation", tool=mutation.name, side_effect="NON_IDEMPOTENT"),
        dict(step_id="read", name="followup", tool=followup.name, side_effect="READ_ONLY",
             depends_on=["mutation"], arguments={"value": "${step_0.value}"}),
    ])
    runtime.update_step("mutation", "UNKNOWN", attempt=1)
    runtime.update_task_status(task.task_id, "UNKNOWN")
    runtime.settle_ambiguous_step(task.task_id, "mutation", True,
        result={"data": {"value": "verified-value"}},
        evidence=[{"kind": "OBSERVATION", "verified": True, "source": "test-observer", "reference": "observation-1"}])
    assert runtime.get_task(task.task_id).status == "READY"
    assert runtime.recover_task(task.task_id, make(mutation, followup)).status == "COMPLETED"
    assert mutation.calls == []
    assert followup.calls[0][0] == "verified-value"


@pytest.mark.parametrize("state", ["RUNNING", "VERIFYING", "UNKNOWN"])
def test_normal_dispatch_cannot_replay_an_unreconciled_step(setup_runtime, state):
    runtime, _, make = setup_runtime
    tool = RecoveryTool()
    task, step = create(runtime, tool)
    runtime.update_step(step.step_id, state, attempt=1)
    runtime.update_task_status(task.task_id, "READY")
    assert runtime.execute_compound_task(task.task_id, make(tool)).status == "UNKNOWN"
    assert tool.calls == []


@pytest.mark.parametrize("status", ["UNKNOWN", "COMPLETED", "FAILED", "CANCELLED"])
def test_late_worker_panic_cannot_overwrite_terminal_task(setup_runtime, status):
    runtime, _, _ = setup_runtime
    tool = RecoveryTool()
    task, _ = create(runtime, tool)
    runtime.update_task_status(task.task_id, status)
    runtime._record_worker_panic(task.task_id, "late worker exception")
    assert runtime.get_task(task.task_id).status == status
