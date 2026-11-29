import asyncio
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from agent.task_runtime import TaskRuntime, TaskStatus, StepStatus
from core.action_intent import (
    ActionEffect,
    CapabilitySemantics,
    IntentDomain,
    IntentOperation,
)
from core.action_pipeline import ActionDecisionPipeline
from core.capabilities.readiness import CapabilityExecutionMode
from memory.models import DurableStepRecord, DurableTaskRecord
from memory.sqlite import init_task_tables
from tools.base import Parameter, Tool, ToolResult, ToolRisk
from tools.executor import ToolExecutor, ToolPolicy
from tools.outcome import SideEffect, ToolStatus
from tools.registry import ToolRegistry


class SemanticTool(Tool):
    risk = ToolRisk.SAFE
    parameters = (Parameter(name="value", type="string", required=True),)
    side_effect = SideEffect.READ_ONLY
    action_semantics = CapabilitySemantics(
        domain=IntentDomain.MEMORY,
        operation=IntentOperation.READ,
        effect=ActionEffect.READ_ONLY,
        argument_bindings=(("value", "value"),),
    )

    def __init__(self, name="test.semantic", *, status=ToolStatus.SUCCESS.value):
        self.name = name
        self.capability = "test.echo"
        self.status = status
        self.calls = []
        super().__init__()

    def execute(self, value=""):
        self.calls.append(value)
        return ToolResult(
            ok=self.status == ToolStatus.SUCCESS.value,
            output=value,
            data={"value": value},
            tool=self.name,
            status=self.status,
            side_effect=self.side_effect.value,
        )


class WifiEnableRequestTool(Tool):
    name = "test.wifi_enable_request"
    capability = "test.echo"
    risk = ToolRisk.SAFE
    side_effect = SideEffect.NON_IDEMPOTENT
    parameters = ()
    capability_execution_mode = CapabilityExecutionMode.USER_MEDIATED
    action_semantics = CapabilitySemantics(
        domain=IntentDomain.WIFI,
        operation=IntentOperation.ENABLE,
        effect=ActionEffect.MUTATION,
    )

    def __init__(self):
        self.calls = 0
        super().__init__()

    def execute(self):
        self.calls += 1
        return ToolResult(
            ok=True, data={"ok": True, "result": {"user_action_required": True, "panel_opened": True}},
            tool=self.name, side_effect=self.side_effect.value,
        )


class WifiStateTool(Tool):
    name = "test.wifi_state"
    capability = "test.echo"
    risk = ToolRisk.SAFE
    side_effect = SideEffect.READ_ONLY
    parameters = ()
    action_semantics = CapabilitySemantics(
        domain=IntentDomain.WIFI,
        operation=IntentOperation.READ,
        effect=ActionEffect.READ_ONLY,
    )

    def __init__(self, enabled=False):
        self.enabled = enabled
        self.calls = 0
        super().__init__()

    def execute(self):
        self.calls += 1
        return ToolResult(ok=True, data={"enabled": self.enabled}, tool=self.name)


class OpenDiscordTool(Tool):
    name = "test.open_discord"
    capability = "test.echo"
    risk = ToolRisk.SAFE
    side_effect = SideEffect.NON_IDEMPOTENT
    parameters = ()
    action_semantics = CapabilitySemantics(
        domain=IntentDomain.APP,
        operation=IntentOperation.OPEN,
        target="app",
        effect=ActionEffect.NAVIGATION,
    )

    def __init__(self):
        self.calls = 0
        super().__init__()

    def execute(self):
        self.calls += 1
        return ToolResult(ok=True, data={"foreground_package": "com.discord"}, tool=self.name)


class MutateTool(Tool):
    name = "test.create_alarm"
    capability = "test.dangerous_op"
    risk = ToolRisk.DANGEROUS
    side_effect = SideEffect.NON_IDEMPOTENT
    parameters = (Parameter(name="time", type="string", required=True),)
    action_semantics = CapabilitySemantics(
        domain=IntentDomain.ALARM,
        operation=IntentOperation.CREATE,
        effect=ActionEffect.MUTATION,
        argument_bindings=(("time", "time"),),
    )

    def __init__(self):
        self.calls = []
        super().__init__()

    def execute(self, time=""):
        self.calls.append(time)
        return ToolResult(ok=True, data={"time": time}, tool=self.name)


class ReadAlarmTool(Tool):
    name = "test.list_alarms"
    capability = "test.echo"
    risk = ToolRisk.SAFE
    side_effect = SideEffect.READ_ONLY
    parameters = (Parameter(name="time", type="string", required=False),)
    action_semantics = CapabilitySemantics(
        domain=IntentDomain.ALARM,
        operation=IntentOperation.READ,
        effect=ActionEffect.READ_ONLY,
        argument_bindings=(("time", "time"),),
    )

    def __init__(self):
        self.calls = []
        super().__init__()

    def execute(self, time=""):
        self.calls.append(time)
        return ToolResult(ok=True, data={"time": time}, tool=self.name)


class IntegerSourceTool(Tool):
    name = "test.integer_source"
    capability = "test.echo"
    risk = ToolRisk.SAFE
    side_effect = SideEffect.READ_ONLY
    parameters = ()

    def execute(self):
        return ToolResult(ok=True, data={"result": 42}, tool=self.name)


class IntegerSinkTool(Tool):
    name = "test.integer_sink"
    capability = "test.echo"
    risk = ToolRisk.SAFE
    side_effect = SideEffect.READ_ONLY
    parameters = (Parameter(name="value", type="integer", required=True),)

    def __init__(self):
        self.calls = []
        super().__init__()

    def execute(self, value):
        self.calls.append(value)
        return ToolResult(ok=True, data={"value": value}, tool=self.name)


class PlanLLM:
    def __init__(self, payload):
        self.payload = payload
        self.prompts = []

    def generate(self, prompt):
        self.prompts.append(prompt)
        return json.dumps(_semantic_envelope(self.payload))


class SequencePlanLLM:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.prompts = []

    def generate(self, prompt):
        self.prompts.append(prompt)
        return json.dumps(_semantic_envelope(self.payloads.pop(0)))


def _semantic_envelope(payload):
    if isinstance(payload, dict) and set(payload) == {"steps"}:
        return {"steps": payload["steps"], "references": [], "clarification": None}
    return payload


def _step(value, *, operation="read", domain="memory", depends_on=None):
    step = {
        "intent": {
            "domain": domain,
            "operation": operation,
            "target": "",
            "requested_arguments": {"value": value} if value is not None else {},
            "execution_required": True,
            "ambiguous": False,
            "missing_information": [],
        }
    }
    if depends_on is not None:
        step["depends_on"] = depends_on
    return step


def _runtime(tmp_path, registry):
    engine = create_engine(f"sqlite:///{tmp_path / 'typed_tasks.db'}")
    init_task_tables(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    runtime = TaskRuntime(session_factory=factory)
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset(registry.names()),
            auto_approve=frozenset({ToolRisk.SAFE, ToolRisk.SENSITIVE}),
        ),
    )
    return runtime, executor, factory


def _registry(*tools):
    registry = ToolRegistry()
    for tool in tools:
        registry.register(tool)
    return registry


def test_main_llm_produces_semantic_steps_with_deterministic_dependencies(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(enabled=True, allowed=frozenset(registry.names())),
    )
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    llm = PlanLLM({"steps": [_step("first"), _step("second")]})

    resolution = pipeline.prepare_task_plan("read first then second", llm, task_id="task_fixture")

    assert resolution.status.value == "ready", resolution
    assert len(resolution.plan.steps) == 2
    first, second = resolution.plan.steps
    assert first.step_id != second.step_id
    assert first.depends_on == ()
    assert second.depends_on == (first.step_id,)
    assert all(step.typed_action.capability_id == tool.name for step in resolution.plan.steps)
    assert "test.semantic" not in llm.prompts[0]
    assert "tool catalogue" not in llm.prompts[0].casefold()
    assert "semantic plan" in llm.prompts[0].casefold()
    assert not tool.calls


def test_missing_semantic_argument_clarifies_without_creating_executable_plan():
    mutate = MutateTool()
    registry = _registry(mutate)
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(enabled=True, allowed=frozenset(registry.names())),
    )
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    llm = PlanLLM({"steps": [_step(None, operation="create", domain="alarm")]})

    resolution = pipeline.prepare_task_plan("set an alarm", llm, task_id="task_missing")

    assert resolution.status.value == "clarify"
    assert resolution.plan is None
    assert resolution.clarification
    assert not mutate.calls


def test_task_route_resolves_typed_clarification_then_waits_for_confirmation(tmp_path, monkeypatch):
    from server.routes.agent import (
        ClarifyTaskRequest,
        CreateTaskRequest,
        clarify_durable_task,
        configure_device_registry,
        configure_task_runtime,
        create_durable_task,
        get_intent_runtime,
    )

    mutate = MutateTool()
    registry = _registry(mutate)
    runtime, _, _ = _runtime(tmp_path, registry)
    for name in ("_device_registry", "_intent_runtime", "_agent_runtime", "_intent_executor", "_task_runtime_instance"):
        monkeypatch.setattr(f"server.routes.agent.{name}", None)
    configure_device_registry(registry)
    configure_task_runtime(runtime)
    llm = SequencePlanLLM([
        {"steps": [{"intent": {
            "domain": "alarm", "operation": "create", "target": "alarm",
            "requested_arguments": {}, "execution_required": True,
            "ambiguous": False, "missing_information": [],
        }}]},
        {"steps": [{"intent": {
            "domain": "alarm", "operation": "create", "target": "alarm",
            "requested_arguments": {"time": "06:50"}, "execution_required": True,
            "ambiguous": False, "missing_information": [],
        }}]},
    ])
    monkeypatch.setattr("server.routes.agent._resolve_llm", lambda: llm)

    pending = asyncio.run(create_durable_task(
        CreateTaskRequest(goal="Set an alarm"), token="test"
    ))

    assert pending["status"] == "WAITING_FOR_CLARIFICATION"
    assert pending["metadata"]["task_plan_kind"] == "typed_semantic"
    assert pending["steps"] == []
    assert mutate.calls == []

    # Exercise the route's normal continuation synchronously for deterministic
    # test observation. The real TaskRuntime still stops at dangerous-action
    # confirmation and never invokes the fake mutation tool.
    monkeypatch.setattr(
        runtime,
        "execute_compound_task_async",
        lambda task_id, executor: runtime.execute_compound_task(task_id, executor),
    )
    clarified = asyncio.run(clarify_durable_task(
        pending["task_id"],
        ClarifyTaskRequest(
            clarification_id=pending["clarification_id"],
            clarified_goal="Set an alarm for 06:50",
        ),
        token="test",
    ))

    persisted = runtime.get_task(pending["task_id"])
    route_runtime = get_intent_runtime()
    assert clarified["clarified"] is True
    assert persisted.metadata["task_schema_version"] == 1
    assert persisted.metadata["task_plan_kind"] == "typed_semantic"
    assert persisted.status == TaskStatus.WAITING.value
    assert runtime.list_steps(pending["task_id"])[0].arguments == {"time": "06:50"}
    assert runtime.get_pending_confirmation_for_task(pending["task_id"]) is not None
    assert route_runtime.action_decision.executor is route_runtime.executor
    assert ToolRisk.DANGEROUS not in route_runtime.executor.policy.auto_approve
    assert mutate.calls == []


@pytest.mark.asyncio
async def test_natural_language_tasks_use_typed_multistep_plan_and_shared_executor(tmp_path, monkeypatch):
    from server.routes.agent import (
        CreateTaskRequest,
        configure_device_registry,
        configure_task_runtime,
        create_durable_task,
        get_intent_runtime,
    )

    tool = SemanticTool()
    registry = _registry(tool)
    runtime, _, _ = _runtime(tmp_path, registry)
    for name in ("_device_registry", "_intent_runtime", "_agent_runtime", "_intent_executor", "_task_runtime_instance"):
        monkeypatch.setattr(f"server.routes.agent.{name}", None)
    configure_device_registry(registry)
    configure_task_runtime(runtime)
    llm = PlanLLM({"steps": [_step("first"), _step("second")]})
    monkeypatch.setattr("server.routes.agent._resolve_llm", lambda: llm)

    result = await create_durable_task(
        CreateTaskRequest(
            goal="Read the first and second values in order",
            session_id="typed-route",
            run_async=False,
        ),
        token="test",
    )

    route_runtime = get_intent_runtime()
    steps = runtime.list_steps(result["task_id"])
    assert result["status"] == TaskStatus.COMPLETED.value
    assert result["metadata"]["task_schema_version"] == 1
    assert result["metadata"]["task_plan_kind"] == "typed_semantic"
    assert result["metadata"]["task_plan_state"] == "ready"
    assert len(steps) == 2
    assert steps[1].depends_on == [steps[0].step_id]
    assert tool.calls == ["first", "second"]
    assert route_runtime.action_decision.executor is route_runtime.executor


def test_server_startup_reuses_task_runtime_executor_without_loading_an_llm(monkeypatch):
    from types import SimpleNamespace
    from server.runtime import ServerRuntime

    class TaskRuntimeProbe:
        def __init__(self):
            self.executor = None

        def resume_all_active(self, executor):
            self.executor = executor
            return []

    task_runtime = TaskRuntimeProbe()
    registry = object()
    executor = SimpleNamespace(registry=registry)
    monkeypatch.setattr("server.routes.agent.get_task_runtime", lambda: task_runtime)
    monkeypatch.setattr("server.routes.agent._get_task_executor", lambda: executor)
    monkeypatch.setattr(
        "server.routes.agent.get_intent_runtime",
        lambda: (_ for _ in ()).throw(AssertionError("startup must not initialize an LLM")),
    )

    runtime = object.__new__(ServerRuntime)
    runtime.config = {"app": {"name": "test"}, "server": {"daemon": {"enabled": False}}}
    runtime.started = False
    runtime.start_time = None
    runtime.services = SimpleNamespace(summary=lambda: "test services")
    runtime.start()

    assert task_runtime.executor is executor
    assert runtime.started is True


def test_entire_plan_constraint_preflight_blocks_before_any_step_runs():
    read = ReadAlarmTool()
    mutate = MutateTool()
    registry = _registry(read, mutate)
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(enabled=True, allowed=frozenset(registry.names())),
    )
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    payload = {
        "steps": [
            _step("06:50", domain="alarm"),
            _step("06:50", operation="create", domain="alarm"),
        ]
    }

    resolution = pipeline.prepare_task_plan(
        "check alarms at 06:50 but don't create an alarm", PlanLLM(payload), task_id="task_blocked"
    )

    assert resolution.status.value == "policy_blocked"
    assert resolution.plan is None
    assert not read.calls
    assert not mutate.calls


def test_plan_rejects_missing_dependency_and_executable_model_fields():
    tool = SemanticTool()
    registry = _registry(tool)
    pipeline = ActionDecisionPipeline(registry)

    with pytest.raises(ValueError, match="dependency"):
        pipeline.prepare_task_plan(
            "read first and second values",
            PlanLLM({"steps": [_step("first", depends_on=[2]), _step("second")]}),
            task_id="task_bad_dependency",
        )

    with pytest.raises(ValueError, match="semantic"):
        pipeline.prepare_task_plan(
            "read values",
            PlanLLM({"steps": [{"tool": "test.semantic", "arguments": {"value": "x"}}]}),
            task_id="task_raw_tool",
        )


def test_typed_plan_accepts_a_dag_and_persists_steps_in_stable_topological_order(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    _, executor, _ = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    payload = {
        "steps": [
            {**_step("last"), "depends_on": [2]},
            {**_step("root"), "depends_on": []},
            {**_step("middle"), "depends_on": [1]},
        ]
    }

    resolution = pipeline.prepare_task_plan(
        "read root, middle, and last values in dependency order", PlanLLM(payload), task_id="task_dag"
    )

    assert resolution.status.value == "ready", resolution
    assert [step.intent.requested_arguments["value"] for step in resolution.plan.steps] == [
        "root", "middle", "last",
    ]
    assert resolution.plan.steps[1].depends_on == (resolution.plan.steps[0].step_id,)
    assert resolution.plan.steps[2].depends_on == (resolution.plan.steps[1].step_id,)

    runtime, _, _ = _runtime(tmp_path, registry)
    task = runtime.create_typed_task(
        goal="read root, middle, and last values in dependency order", session_id="test",
        typed_plan=resolution.plan, task_id="task_dag",
    )
    result = runtime.execute_compound_task(task.task_id, executor)
    assert result.status == TaskStatus.COMPLETED.value
    assert tool.calls == ["root", "middle", "last"]


def test_typed_plan_rejects_dependency_cycles(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    _, executor, _ = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)

    with pytest.raises(ValueError, match="cycle"):
        pipeline.prepare_task_plan(
            "read first and second values",
            PlanLLM({"steps": [
                {**_step("first"), "depends_on": [1]},
                {**_step("second"), "depends_on": [0]},
            ]}),
            task_id="task_cycle",
        )


def test_typed_plan_carries_preconditions_and_observed_output_references(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    _, executor, _ = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    consumer = {
        "intent": {
            "domain": "memory",
            "operation": "read",
            "target": "",
            "requested_arguments": {
                "value": {"$step_output": {"step": 0, "path": ["data", "value"]}}
            },
            "execution_required": True,
            "ambiguous": False,
            "missing_information": [],
        },
        "depends_on": [0],
        "preconditions": [{
            "step": 0,
            "path": ["data", "value"],
            "operator": "eq",
            "value": "ready",
        }],
    }

    resolution = pipeline.prepare_task_plan(
        "read a value after it is ready",
        PlanLLM({"steps": [_step("ready"), consumer]}),
        task_id="task_typed_ref",
    )

    assert resolution.status.value == "ready"
    source, target = resolution.plan.steps
    assert target.depends_on == (source.step_id,)
    assert target.preconditions[0].source_step_id == source.step_id
    assert target.typed_action.arguments["value"] == {
        "$step_output": {"step_id": source.step_id, "path": ["data", "value"]}
    }
    assert target.typed_action.argument_provenance["value"].value == "observed_step_output"


def test_typed_plan_rejects_output_refs_and_conditions_without_declared_dependency(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    _, executor, _ = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    consumer = _step("consumer")
    consumer["intent"]["requested_arguments"]["value"] = {
        "$step_output": {"step": 0, "path": ["data", "value"]}
    }
    consumer["depends_on"] = []
    with pytest.raises(ValueError, match="declared dependency"):
        pipeline.prepare_task_plan(
            "read source and consumer values without declaring dependency",
            PlanLLM({"steps": [_step("source"), consumer]}),
            task_id="task_undeclared_ref",
        )

    consumer = _step("consumer")
    consumer["depends_on"] = []
    consumer["preconditions"] = [{
        "step": 0, "path": ["data", "value"], "operator": "exists",
    }]
    with pytest.raises(ValueError, match="declared dependency"):
        pipeline.prepare_task_plan(
            "read source and consumer values, condition without dependency",
            PlanLLM({"steps": [_step("source"), consumer]}),
            task_id="task_undeclared_condition",
        )


def test_typed_output_reference_resolves_from_durable_dependency_result(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    runtime, executor, _ = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    consumer = _step("ignored")
    consumer["intent"]["requested_arguments"]["value"] = {
        "$step_output": {"step": 0, "path": ["data", "value"]}
    }
    consumer["depends_on"] = [0]
    plan = pipeline.prepare_task_plan(
        "read observed-identity then pass the observed value",
        PlanLLM({"steps": [_step("observed-identity"), consumer]}),
        task_id="task_output_reference",
    ).plan
    assert plan is not None
    task = runtime.create_typed_task(
        goal="read observed-identity then pass the observed value", session_id="test",
        typed_plan=plan, task_id="task_output_reference",
    )

    result = runtime.execute_compound_task(task.task_id, executor)

    assert result.status == TaskStatus.COMPLETED.value
    assert tool.calls == ["observed-identity", "observed-identity"]


def test_false_precondition_blocks_dependent_step_before_dispatch(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    runtime, executor, _ = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    dependent = _step("should-not-run")
    dependent["depends_on"] = [0]
    dependent["preconditions"] = [{
        "step": 0, "path": ["data", "value"], "operator": "eq", "value": "ready",
    }]
    plan = pipeline.prepare_task_plan(
        "read not-ready then continue only if ready; the next value is should-not-run",
        PlanLLM({"steps": [_step("not-ready"), dependent]}),
        task_id="task_precondition_false",
    ).plan
    task = runtime.create_typed_task(
        goal="read not-ready then continue only if ready; the next value is should-not-run", session_id="test",
        typed_plan=plan, task_id="task_precondition_false",
    )

    result = runtime.execute_compound_task(task.task_id, executor)

    assert result.status == TaskStatus.FAILED.value
    assert tool.calls == ["not-ready"]
    assert runtime.get_step(plan.steps[1].step_id).result["execution"] == "not_attempted"


def test_run_if_false_skips_branch_deterministically(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    runtime, executor, _ = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    branch = _step("branch")
    branch["depends_on"] = [0]
    branch["run_if"] = {
        "step": 0, "path": ["data", "value"], "operator": "eq", "value": "go",
    }
    plan = pipeline.prepare_task_plan(
        "read stop and conditionally continue only if go; the next value is branch",
        PlanLLM({"steps": [_step("stop"), branch]}),
        task_id="task_branch",
    ).plan
    task = runtime.create_typed_task(
        goal="read stop and conditionally continue only if go; the next value is branch", session_id="test",
        typed_plan=plan, task_id="task_branch",
    )

    result = runtime.execute_compound_task(task.task_id, executor)

    assert result.status == TaskStatus.COMPLETED.value
    assert runtime.get_step(plan.steps[1].step_id).status == StepStatus.SKIPPED.value
    assert tool.calls == ["stop"]


def test_false_postcondition_fails_the_plan(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    runtime, executor, _ = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    step = _step("observed")
    step["postconditions"] = [{
        "step": "self", "path": ["data", "value"], "operator": "eq", "value": "expected",
    }]
    plan = pipeline.prepare_task_plan(
        "observe observed value expected", PlanLLM({"steps": [step]}), task_id="task_postcondition_unknown"
    ).plan
    task = runtime.create_typed_task(
        goal="observe observed value expected", session_id="test",
        typed_plan=plan, task_id="task_postcondition_unknown",
    )

    result = runtime.execute_compound_task(task.task_id, executor)

    assert result.status == TaskStatus.FAILED.value
    assert tool.calls == ["observed"]


def test_unknown_postcondition_stops_without_claiming_completion(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    runtime, executor, _ = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    step = _step("observed")
    step["postconditions"] = [{
        "step": "self", "path": ["data", "missing"], "operator": "eq", "value": "expected",
    }]
    plan = pipeline.prepare_task_plan(
        "observe observed required value expected", PlanLLM({"steps": [step]}), task_id="task_postcondition_unknown"
    ).plan
    task = runtime.create_typed_task(
        goal="observe observed required value expected", session_id="test",
        typed_plan=plan, task_id="task_postcondition_unknown",
    )

    result = runtime.execute_compound_task(task.task_id, executor)

    assert result.status == TaskStatus.UNKNOWN.value
    assert runtime.get_step(plan.steps[0].step_id).status == StepStatus.UNKNOWN.value
    assert tool.calls == ["observed"]


def test_user_mediated_step_waits_durably_then_requires_observation_before_navigation(tmp_path):
    request_wifi = WifiEnableRequestTool()
    observe_wifi = WifiStateTool(enabled=False)
    open_discord = OpenDiscordTool()
    registry = _registry(request_wifi, observe_wifi, open_discord)
    runtime, executor, factory = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    plan_payload = {"steps": [
        {"intent": {
            "domain": "wifi", "operation": "enable", "target": "",
            "requested_arguments": {}, "execution_required": True,
            "ambiguous": False, "missing_information": [],
        }, "depends_on": []},
        {"intent": {
            "domain": "wifi", "operation": "read", "target": "",
            "requested_arguments": {}, "execution_required": True,
            "ambiguous": False, "missing_information": [],
        }, "depends_on": [0], "postconditions": [{
            "step": "self", "path": ["data", "enabled"], "operator": "eq", "value": True,
        }]},
        {"intent": {
            "domain": "app", "operation": "open", "target": "Discord",
            "requested_arguments": {}, "execution_required": True,
            "ambiguous": False, "missing_information": [],
        }, "depends_on": [1], "preconditions": [{
            "step": 1, "path": ["data", "enabled"], "operator": "eq", "value": True,
        }]},
    ]}
    resolution = pipeline.prepare_task_plan(
        "enable Wi-Fi then open Discord", PlanLLM(plan_payload), task_id="task_user_mediated"
    )
    assert resolution.status.value == "ready", resolution
    plan = resolution.plan
    task = runtime.create_typed_task(
        goal="enable Wi-Fi then open Discord", session_id="test",
        typed_plan=plan, task_id="task_user_mediated",
    )

    waiting = runtime.execute_compound_task(task.task_id, executor)
    assert waiting.status == TaskStatus.WAITING.value
    assert waiting.recovery_state == "WAITING_FOR_USER"
    assert runtime.get_step(plan.steps[0].step_id).status == StepStatus.WAITING.value
    assert observe_wifi.calls == 0
    assert open_discord.calls == 0

    reloaded = TaskRuntime(session_factory=factory)
    assert reloaded.execute_compound_task(task.task_id, executor).status == TaskStatus.WAITING.value
    assert request_wifi.calls == 1
    reloaded.acknowledge_user_mediated_step(task.task_id)
    finished = reloaded.execute_compound_task(task.task_id, executor)

    assert finished.status == TaskStatus.FAILED.value
    assert request_wifi.calls == 1
    assert observe_wifi.calls == 1
    assert open_discord.calls == 0


def test_typed_task_executes_sequentially_through_task_runtime_and_survives_reload(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    runtime, executor, factory = _runtime(tmp_path, registry)
    pipeline = ActionDecisionPipeline(registry, executor=executor)
    plan = pipeline.prepare_task_plan(
        "read first then second", PlanLLM({"steps": [_step("first"), _step("second")]}),
        task_id="task_restartable",
    ).plan

    task = runtime.create_typed_task(
        goal="read first then second", session_id="test", typed_plan=plan,
        task_id="task_restartable",
    )
    reloaded = TaskRuntime(session_factory=factory)
    result = reloaded.execute_compound_task(task.task_id, executor)

    assert result.status == TaskStatus.COMPLETED.value
    assert tool.calls == ["first", "second"]
    assert result.metadata["task_schema_version"] == 1
    assert result.metadata["task_plan_kind"] == "typed_semantic"


def test_structured_result_reference_is_schema_checked_and_requires_declared_dependency(tmp_path):
    source = IntegerSourceTool()
    sink = IntegerSinkTool()
    registry = _registry(source, sink)
    runtime, executor, _ = _runtime(tmp_path, registry)
    raw_steps = [
        {"step_id": "source", "tool": source.name, "arguments": {}},
        {
            "step_id": "sink",
            "tool": sink.name,
            "arguments": {"value": "${step_0.result}"},
            "depends_on": ["source"],
        },
    ]

    normalized = runtime.preflight_caller_steps(raw_steps, executor, task_id="task_chain")
    assert normalized[1]["arguments"] == {"value": "${step_0.result}"}
    task = runtime.create_task(goal="read and pass the result", steps=normalized)
    completed = runtime.execute_compound_task(task.task_id, executor)

    assert completed.status == TaskStatus.COMPLETED.value
    assert sink.calls == [42]

    invalid_steps = [
        {"step_id": "source", "tool": source.name, "arguments": {}},
        {
            "step_id": "sink",
            "tool": sink.name,
            "arguments": {"value": "${step_0.result}"},
            "depends_on": [],
        },
    ]
    with pytest.raises(ValueError, match="declared preceding dependency"):
        runtime.preflight_caller_steps(invalid_steps, executor, task_id="task_unbound_ref")


def test_structured_caller_dag_executes_in_dependency_order(tmp_path):
    source = IntegerSourceTool()
    sink = IntegerSinkTool()
    registry = _registry(source, sink)
    runtime, executor, _ = _runtime(tmp_path, registry)
    caller_steps = [
        {
            "step_id": "sink", "tool": sink.name,
            "arguments": {"value": "${step_1.result}"},
            "depends_on": ["source"],
        },
        {"step_id": "source", "tool": source.name, "arguments": {}, "depends_on": []},
    ]

    normalized = runtime.preflight_caller_steps(caller_steps, executor, task_id="task_structured_dag")
    task = runtime.create_task(goal="read and pass a result", steps=normalized, task_id="task_structured_dag")
    result = runtime.execute_compound_task(task.task_id, executor)

    assert result.status == TaskStatus.COMPLETED.value
    assert sink.calls == [42]


def test_failed_step_never_runs_dependent_step(tmp_path):
    failed = SemanticTool(name="test.first", status=ToolStatus.FAILED.value)
    dependent = SemanticTool(name="test.second")
    # The semantic resolver chooses one registered capability per intent;
    # this test exercises TaskRuntime's persisted dependency gate directly.
    registry = _registry(failed, dependent)
    runtime, executor, _ = _runtime(tmp_path, registry)
    task = runtime.create_task(
        goal="two caller-authored checks",
        steps=[
            {"step_id": "step_first", "tool": failed.name, "arguments": {"value": "x"}, "side_effect": "READ_ONLY", "retry_policy": {"max_attempts": 1}},
            {"step_id": "step_second", "tool": dependent.name, "arguments": {"value": "y"}, "side_effect": "READ_ONLY", "depends_on": ["step_first"]},
        ],
    )

    result = runtime.execute_compound_task(task.task_id, executor)

    assert result.status in {TaskStatus.FAILED.value, TaskStatus.UNKNOWN.value}
    assert len(failed.calls) == 1
    assert dependent.calls == []


def test_unknown_outcome_stops_dependent_step_and_is_not_replayed(tmp_path):
    unknown = SemanticTool(name="test.first", status=ToolStatus.UNKNOWN.value)
    dependent = SemanticTool(name="test.second")
    registry = _registry(unknown, dependent)
    runtime, executor, _ = _runtime(tmp_path, registry)
    task = runtime.create_task(
        goal="two caller-authored checks",
        steps=[
            {"step_id": "step_first", "tool": unknown.name, "arguments": {"value": "x"}, "side_effect": "NON_IDEMPOTENT", "retry_policy": {"max_attempts": 3}},
            {"step_id": "step_second", "tool": dependent.name, "arguments": {"value": "y"}, "side_effect": "READ_ONLY", "depends_on": ["step_first"]},
        ],
    )

    result = runtime.execute_compound_task(task.task_id, executor)
    resumed = runtime.resume_all_active(executor)

    assert result.status == TaskStatus.UNKNOWN.value
    assert runtime.get_step("step_first").status == StepStatus.UNKNOWN.value
    assert dependent.calls == []
    assert not resumed
    assert unknown.calls == ["x"]


@pytest.mark.parametrize("schema_version", [None, 999])
def test_resume_blocks_legacy_or_future_schema_without_running_steps(tmp_path, schema_version):
    tool = SemanticTool()
    registry = _registry(tool)
    runtime, executor, factory = _runtime(tmp_path, registry)
    with factory() as session:
        metadata = {} if schema_version is None else {
            "task_schema_version": schema_version,
            "task_plan_kind": "typed_semantic",
        }
        record = DurableTaskRecord(
            task_id=f"task_schema_{schema_version}",
            session_id="test",
            goal="persisted task",
            status=TaskStatus.RUNNING.value,
            plan_json="{}",
            current_step_id="step_running",
            attempt=0,
            last_error="",
            recovery_state="",
            metadata_json=json.dumps(metadata),
        )
        session.add(record)
        session.add(DurableStepRecord(
            step_id="step_running",
            task_id=record.task_id,
            step_index=0,
            name="old step",
            tool=tool.name,
            arguments_json=json.dumps({"value": "must not run"}),
            status=StepStatus.RUNNING.value,
            side_effect=SideEffect.NON_IDEMPOTENT.value,
        ))
        session.commit()

    resumed = runtime.resume_all_active(executor)
    task = runtime.get_task(f"task_schema_{schema_version}")
    step = runtime.get_step("step_running")

    assert resumed
    assert task.status == TaskStatus.UNKNOWN.value
    assert step.status == StepStatus.UNKNOWN.value
    assert not tool.calls


def test_legacy_task_direct_resume_and_raw_planner_creation_fail_closed(tmp_path):
    tool = SemanticTool()
    registry = _registry(tool)
    runtime, executor, factory = _runtime(tmp_path, registry)
    with factory() as session:
        session.add(DurableTaskRecord(
            task_id="task_legacy", session_id="test", goal="old task",
            status=TaskStatus.PENDING.value, plan_json="{}", current_step_id="",
            attempt=0, last_error="", recovery_state="", metadata_json="{}",
        ))
        session.commit()

    task, _ = runtime.resume_task("task_legacy")
    assert task.status == TaskStatus.UNKNOWN.value
    with pytest.raises(ValueError, match="raw model-generated"):
        runtime.create_task(goal="open an app", llm=PlanLLM({"steps": []}))
    assert not tool.calls
