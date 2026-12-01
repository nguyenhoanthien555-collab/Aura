"""
Tests for the device-driven agent step endpoint (PARTS 7, 13, 31).

The endpoint is the wire contract of the migration, so the tests pin the
contract itself: ids validated at the boundary, sessions isolated,
observations recorded per run, tool reports folded before reasoning, and
the response always carrying a run snapshot.
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from brain.native_fc import ModelTurn, ToolCallRequest
from core.observations import ObservationStore
from core.action_intent import (
    ActionEffect,
    CapabilitySemantics,
    IntentDomain,
    IntentOperation,
)
from core.action_pipeline import ActionDecisionPipeline
from server.routes.agent import (
    configure_agent_runtime,
    router as agent_router,
)
from tools.base import Parameter, Tool, ToolRisk, ToolResult
from tools.executor import ToolExecutor, ToolPolicy
from tools.outcome import SideEffect, ToolStatus
from tools.registry import ToolRegistry


class StubLLM:
    """Semantic JSON fixture plus optional forbidden raw tool output."""

    def __init__(self):
        self.semantic_prompts = []
        self.requests = []
        self.emit_raw_tool = False

    def generate(self, prompt):
        self.semantic_prompts.append(prompt)
        return (
            '{"steps":[{"intent":{"domain":"device","operation":"read",'
            '"target":"echo","requested_arguments":{"text":"route-test"},'
            '"execution_required":true,"ambiguous":false,'
            '"missing_information":[]}}],"references":[],"clarification":null}'
        )

    def generate_with_tools(self, system, messages, tools):
        self.requests.append({
            "system": system,
            "messages": [dict(m) for m in messages],
            "tools": tools,
        })
        if self.emit_raw_tool:
            return ModelTurn(tool_calls=(
                ToolCallRequest(
                    call_id="model-invented-call",
                    name="test.forged",
                    arguments={"text": "must-not-run"},
                ),
            ))
        return ModelTurn(text="Echo completed.")


class RouteEchoTool(Tool):
    name = "test.echo"
    capability = "test.echo"
    description = "Test-only read-only echo capability."
    risk = ToolRisk.SAFE
    side_effect = SideEffect.READ_ONLY
    action_semantics = CapabilitySemantics(
        domain=IntentDomain.DEVICE,
        operation=IntentOperation.READ,
        effect=ActionEffect.READ_ONLY,
        target="echo",
        argument_bindings=(("text", "text"),),
    )
    parameters = (Parameter("text", type="string", required=True),)

    def __init__(self):
        super().__init__()
        self.calls = []

    def execute(self, text=""):
        self.calls.append(text)
        return ToolResult(
            ok=True,
            tool=self.name,
            output=f"echo:{text}",
            data={"echo": text},
            status=ToolStatus.SUCCESS.value,
            side_effect=SideEffect.READ_ONLY.value,
        )


@pytest.fixture()
def client(monkeypatch):
    """A fresh typed inline runtime with an inert test capability."""

    from agent.runtime import AgentRuntime

    tool = RouteEchoTool()
    registry = ToolRegistry([tool])
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset({tool.name}),
            auto_approve=frozenset({ToolRisk.SAFE}),
        ),
    )
    llm = StubLLM()

    runtime = AgentRuntime(
        llm=llm,
        executor=executor,
        registry=registry,
        observations=ObservationStore(clock=lambda: 1000.0),
        system_prompt="typed route test",
        action_decision=ActionDecisionPipeline(
            registry,
            executor,
            availability=lambda _name: True,
        ),
        deferred=False,
        max_steps=10,
    )
    monkeypatch.setattr(runtime, "_persist_run", lambda _run: None)

    configure_agent_runtime(runtime)

    app = FastAPI()
    app.include_router(agent_router)

    from server.auth import verify_token

    app.dependency_overrides[verify_token] = lambda: "test"

    with TestClient(app) as test_client:
        yield test_client, runtime, tool

    configure_agent_runtime(None)


def test_first_step_uses_typed_tool_executor_and_returns_final(client):

    test_client, runtime, tool = client

    response = test_client.post("/api/agent/step", json={
        "session_id": "session_test00000020",
        "goal": "echo route-test",
        "observations": [
            {"kind": "accessibility_tree", "source": "device",
             "data": {"package": "com.android.launcher", "nodes": {}}},
        ],
    })

    assert response.status_code == 200
    body = response.json()

    assert body["run_id"].startswith("run_")
    assert body["task_id"].startswith("task_")
    assert body["status"] == "completed"
    assert body["directive"]["type"] == "final"
    assert body["tool_call_count"] == 1
    assert tool.calls == ["route-test"]


def test_a_goal_is_required_to_start_a_run(client):

    test_client, _, _ = client

    response = test_client.post("/api/agent/step", json={
        "session_id": "session_test00000021",
    })

    assert response.status_code == 422


def test_malformed_run_ids_are_rejected_at_the_boundary(client):

    test_client, runtime, _ = client

    # Mint a real run so the id-format check (not 404) is what fires.
    runtime.start_run("x", "session_test00000022")

    response = test_client.post("/api/agent/step", json={
        "session_id": "session_test00000022",
        "run_id": "../../../etc/passwd",
    })

    assert response.status_code == 422


def test_a_session_cannot_drive_another_sessions_run(client):
    """
    The structural stale-state guard: replaying one task's run id from
    another session is forbidden, not merely ignored.
    """

    test_client, runtime, _ = client

    run = runtime.start_run("task A", "session_owner")

    response = test_client.post("/api/agent/step", json={
        "session_id": "session_attacker",
        "run_id": run.run_id,
        "goal": "task B",
    })

    assert response.status_code == 403


def test_unknown_run_id_is_a_404_not_a_crash(client):

    test_client, _, _ = client

    response = test_client.post("/api/agent/step", json={
        "session_id": "session_test00000023",
        "run_id": "run_abcdef0123456789",
    })

    assert response.status_code == 404


def test_device_results_are_folded_before_the_next_model_round(client):
    """A model-authored executable tool call after typed execution is refused."""

    test_client, runtime, tool = client
    runtime.llm.emit_raw_tool = True

    body = test_client.post("/api/agent/step", json={
        "session_id": "session_test00000024",
        "goal": "echo route-test",
    }).json()

    assert body["status"] == "failed"
    assert body["directive"]["type"] == "final"
    assert "No additional action ran" in body["directive"]["text"]
    assert tool.calls == ["route-test"]
    assert runtime.executor.history == [("test.echo", True)]


def test_observations_sent_with_a_step_are_recorded_for_that_run(client):

    test_client, runtime, _ = client

    run = runtime.start_run("observe", "session_test00000025")

    test_client.post("/api/agent/step", json={
        "session_id": "session_test00000025",
        "run_id": run.run_id,
        "observations": [
            {
                "kind": "screenshot",
                "source": "device-screen",
                "data": {"reference": "frame-42"},
            },
        ],
    })

    history = runtime.observations.history(run_id=run.run_id)

    assert len(history) == 1
    assert history[0].kind == "screenshot"
    assert history[0].observation_id.startswith("obs_")


def test_no_executable_catalogue_is_offered_to_the_model(client):

    test_client, runtime, _ = client

    test_client.post("/api/agent/step", json={
        "session_id": "session_test00000026",
        "goal": "echo route-test",
    })

    tools = runtime.llm.requests[0]["tools"]
    assert tools == []


def test_tool_results_without_pending_calls_are_a_conflict(client):
    """Replaying stale envelopes against a fresh run must not fold."""

    test_client, runtime, _ = client

    runtime.start_run("fresh task", "session_test00000027")

    response = test_client.post("/api/agent/step", json={
        "session_id": "session_test00000027",
        "run_id": runtime.get_run(
            [r for r in ()] or list(runtime._runs)[0]
        ).run_id,
        "tool_results": [
            {
                "tool_call_id": "call_forged00000001",
                "tool": "android.tap",
                "arguments": {},
                "ok": True,
            }
        ],
    })

    # The run's last message is the goal, not a tool_calls request, so
    # there is nothing these results can be paired with.
    assert response.status_code == 409


def test_agent_routes_reject_deferred_raw_tool_runtime():
    from agent.runtime import AgentRuntime

    registry = ToolRegistry([RouteEchoTool()])
    runtime = AgentRuntime(
        llm=StubLLM(),
        registry=registry,
        deferred=True,
    )

    with pytest.raises(ValueError, match="Deferred raw tool-call runtimes"):
        configure_agent_runtime(runtime)


def test_resume_acknowledges_only_explicit_user_mediated_return(client, monkeypatch):
    from types import SimpleNamespace

    from agent.task_runtime import TaskStatus
    from server.routes import agent as agent_routes

    test_client, _, _ = client

    class WaitingRuntime:
        def __init__(self, recovery_state):
            self.task = SimpleNamespace(
                status=TaskStatus.WAITING.value,
                recovery_state=recovery_state,
            )
            self.acknowledged = []
            self.executions = []

        def resume_task(self, task_id):
            return self.task, []

        def acknowledge_user_mediated_step(self, task_id):
            self.acknowledged.append(task_id)
            self.task.status = TaskStatus.RUNNING.value
            self.task.recovery_state = None
            return self.task

        def execute_compound_task_async(self, task_id, executor):
            self.executions.append((task_id, executor))

    waiting_for_user = WaitingRuntime("WAITING_FOR_USER")
    monkeypatch.setattr(agent_routes, "get_task_runtime", lambda: waiting_for_user)
    executor = object()
    monkeypatch.setattr(agent_routes, "_get_task_executor", lambda: executor)

    response = test_client.post("/api/agent/tasks/task_user_return/resume")

    assert response.status_code == 200
    assert response.json() == {
        "resumed": True,
        "task_id": "task_user_return",
        "status": TaskStatus.RUNNING.value,
    }
    assert waiting_for_user.acknowledged == ["task_user_return"]
    assert waiting_for_user.executions == [("task_user_return", executor)]


def test_resume_does_not_acknowledge_clarification_wait(client, monkeypatch):
    from types import SimpleNamespace

    from agent.task_runtime import TaskStatus
    from server.routes import agent as agent_routes

    test_client, _, _ = client

    class ClarificationRuntime:
        def __init__(self):
            self.task = SimpleNamespace(
                status=TaskStatus.WAITING.value,
                recovery_state="WAITING_FOR_CLARIFICATION",
            )
            self.acknowledged = []

        def resume_task(self, task_id):
            return self.task, []

        def acknowledge_user_mediated_step(self, task_id):
            self.acknowledged.append(task_id)
            return self.task

    waiting_for_clarification = ClarificationRuntime()
    monkeypatch.setattr(
        agent_routes,
        "get_task_runtime",
        lambda: waiting_for_clarification,
    )

    response = test_client.post("/api/agent/tasks/task_clarify/resume")

    assert response.status_code == 200
    assert response.json() == {
        "resumed": False,
        "task_id": "task_clarify",
        "status": TaskStatus.WAITING.value,
    }
    assert waiting_for_clarification.acknowledged == []
