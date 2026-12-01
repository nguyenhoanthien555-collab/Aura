"""Contract tests for the intent-to-capability action boundary."""

import json

import pytest

from core.action_intent import (
    ActionEffect,
    ConstraintProvenance,
    IntentDomain,
    IntentOperation,
    IntentProvenance,
    ResolutionStatus,
    TaskIntent,
    constraints_from_request,
)
from core.action_pipeline import CapabilityResolver, PolicyDecision, PolicyPreflight
from tools.base import Parameter, Tool, ToolRisk
from tools.registry import ToolRegistry


class SetAlarm(Tool):
    name = "android.set_alarm"
    capability = "android.alarm"
    risk = ToolRisk.SAFE  # legacy approval risk does not mean read-only.
    parameters = (
        Parameter("hour", type="integer"),
        Parameter("minute", type="integer"),
    )
    action_semantics = None

    def execute(self, **arguments):
        raise AssertionError("resolver/preflight must never execute tools")


class ListAlarms(Tool):
    name = "android.list_alarms"
    capability = "android.alarm"
    risk = ToolRisk.SAFE
    parameters = ()
    action_semantics = None

    def execute(self, **arguments):
        raise AssertionError("resolver/preflight must never execute tools")


@pytest.fixture
def registry():
    return ToolRegistry([SetAlarm(), ListAlarms()])


def test_explicit_no_change_constraint_is_typed_and_user_provenanced():
    constraints = constraints_from_request(
        "Check my alarms, but don't change anything."
    )

    assert constraints.read_only_required is True
    assert ActionEffect.MUTATION in constraints.forbidden_effects
    assert constraints.provenance is ConstraintProvenance.USER_EXPLICIT
    assert "don't change anything" in constraints.evidence[0].casefold()


@pytest.mark.parametrize(
    "request_text",
    [
        "Explain how to turn on the flashlight.",
        "How do I turn on the flashlight?",
        "Tell me how to set an alarm.",
        "Làm sao để bật đèn pin?",
    ],
)
def test_explanation_requests_deterministically_prohibit_execution(request_text):
    constraints = constraints_from_request(request_text)

    assert constraints.execution_allowed is False
    assert constraints.provenance is ConstraintProvenance.USER_EXPLICIT


def test_intent_unknown_is_safe_and_never_contains_executable_tool_fields():
    intent = TaskIntent.from_model_payload({"domain": "new-domain", "operation": "run"})

    assert intent.domain is IntentDomain.UNKNOWN
    assert intent.operation is IntentOperation.UNKNOWN
    assert intent.provenance is IntentProvenance.MODEL_INFERRED
    assert not hasattr(intent, "tool")


def test_resolver_uses_semantics_not_shared_alarm_capability_name(registry):
    SetAlarm.action_semantics = _semantics(
        IntentOperation.CREATE, ActionEffect.MUTATION
    )
    ListAlarms.action_semantics = _semantics(
        IntentOperation.READ, ActionEffect.READ_ONLY
    )
    intent = TaskIntent(
        domain=IntentDomain.ALARM,
        operation=IntentOperation.READ,
        target="alarm",
        execution_required=True,
    )

    result = CapabilityResolver(registry).resolve(
        intent, constraints_from_request("Check whether an alarm exists.")
    )

    assert result.status is ResolutionStatus.READY
    assert result.plan.typed_action.capability_id == "android.list_alarms"
    assert result.plan.typed_action.arguments == {}


def test_read_intent_with_execution_required_false_resolves_read_only_capability(registry):
    SetAlarm.action_semantics = _semantics(
        IntentOperation.CREATE, ActionEffect.MUTATION
    )
    ListAlarms.action_semantics = _semantics(
        IntentOperation.READ, ActionEffect.READ_ONLY
    )
    intent = TaskIntent(
        domain=IntentDomain.ALARM,
        operation=IntentOperation.READ,
        target="alarm",
        execution_required=False,
    )

    result = CapabilityResolver(registry).resolve(
        intent, constraints_from_request("Only check whether an alarm exists.")
    )

    assert result.status is ResolutionStatus.READY
    assert result.plan.typed_action.capability_id == "android.list_alarms"


def test_explicit_no_execution_prohibition_blocks_even_read_only_capability(registry):
    SetAlarm.action_semantics = _semantics(
        IntentOperation.CREATE, ActionEffect.MUTATION
    )
    ListAlarms.action_semantics = _semantics(
        IntentOperation.READ, ActionEffect.READ_ONLY
    )
    intent = TaskIntent(
        domain=IntentDomain.ALARM,
        operation=IntentOperation.READ,
        execution_required=False,
    )

    result = CapabilityResolver(registry).resolve(
        intent, constraints_from_request("Explain how I can check my alarms.")
    )

    assert result.status is ResolutionStatus.POLICY_BLOCKED
    assert result.code == "EXECUTION_NOT_REQUESTED"


def test_explicit_read_only_constraint_excludes_mutation_even_if_tool_risk_is_safe(registry):
    SetAlarm.action_semantics = _semantics(
        IntentOperation.CREATE, ActionEffect.MUTATION
    )
    ListAlarms.action_semantics = _semantics(
        IntentOperation.READ, ActionEffect.READ_ONLY
    )
    intent = TaskIntent(
        domain=IntentDomain.ALARM,
        operation=IntentOperation.CREATE,
        requested_arguments={"hour": 6, "minute": 50},
        execution_required=True,
    )
    constraints = constraints_from_request("Don't change anything; only inspect.")

    result = CapabilityResolver(registry).resolve(intent, constraints)

    assert result.status is ResolutionStatus.POLICY_BLOCKED
    assert result.plan is None


def test_missing_required_arguments_returns_clarification_not_guessed_plan(registry):
    SetAlarm.action_semantics = _semantics(
        IntentOperation.CREATE, ActionEffect.MUTATION
    )
    ListAlarms.action_semantics = _semantics(
        IntentOperation.READ, ActionEffect.READ_ONLY
    )
    intent = TaskIntent(
        domain=IntentDomain.ALARM,
        operation=IntentOperation.CREATE,
        execution_required=True,
    )

    result = CapabilityResolver(registry).resolve(intent, constraints_from_request("Set an alarm"))

    assert result.status is ResolutionStatus.CLARIFY
    assert result.plan is None
    assert result.clarification


def test_preflight_rejects_stale_capability_semantics(registry):
    SetAlarm.action_semantics = _semantics(
        IntentOperation.CREATE, ActionEffect.MUTATION
    )
    ListAlarms.action_semantics = _semantics(
        IntentOperation.READ, ActionEffect.READ_ONLY
    )
    intent = TaskIntent(
        domain=IntentDomain.ALARM,
        operation=IntentOperation.CREATE,
        requested_arguments={"hour": 6, "minute": 50},
        execution_required=True,
    )
    resolution = CapabilityResolver(registry).resolve(intent, constraints_from_request("Set an alarm"))
    assert resolution.plan is not None

    # A changed tool contract must invalidate a plan created against it.
    SetAlarm.description = "A changed contract that is not the planned one."
    preflight = PolicyPreflight(registry).evaluate(
        resolution.plan, intent, constraints_from_request("Set an alarm")
    )

    assert preflight.decision is PolicyDecision.BLOCK
    assert preflight.code == "STALE_CAPABILITY_SEMANTICS"


def test_mutated_typed_arguments_are_rejected_before_execution(registry):
    SetAlarm.action_semantics = _semantics(
        IntentOperation.CREATE, ActionEffect.MUTATION
    )
    ListAlarms.action_semantics = _semantics(
        IntentOperation.READ, ActionEffect.READ_ONLY
    )
    intent = TaskIntent(
        domain=IntentDomain.ALARM,
        operation=IntentOperation.CREATE,
        requested_arguments={"hour": 6, "minute": 50},
        execution_required=True,
    )
    constraints = constraints_from_request("Set an alarm.")
    resolution = CapabilityResolver(registry).resolve(intent, constraints)
    assert resolution.plan is not None
    resolution.plan.typed_action.arguments["minute"] = 45

    preflight = PolicyPreflight(registry).evaluate(
        resolution.plan, intent, constraints
    )

    assert preflight.decision is PolicyDecision.BLOCK
    assert preflight.code == "TYPED_PLAN_TAMPERED"


def test_agent_runtime_uses_typed_intent_before_any_executor_call(monkeypatch):
    from agent.runtime import AgentRuntime
    from core.action_intent import CapabilitySemantics
    from core.action_pipeline import ActionDecisionPipeline
    from tools.executor import ToolExecutor, ToolPolicy

    calls = []

    class ExecutableAlarm(SetAlarm):
        capability = "test.echo"
        action_semantics = CapabilitySemantics(
            domain=IntentDomain.ALARM,
            operation=IntentOperation.CREATE,
            effect=ActionEffect.MUTATION,
            target="alarm",
            argument_bindings=(("hour", "hour"), ("minute", "minute")),
        )

        def execute(self, **arguments):
            calls.append(dict(arguments))
            return "alarm tool returned"

    class SemanticLLM:
        def generate(self, _prompt):
            return json.dumps({
                "steps": [{"intent": {
                    "domain": "alarm", "operation": "create", "target": "alarm",
                    "requested_arguments": {"hour": 6, "minute": 50},
                    "execution_required": True, "ambiguous": False,
                    "missing_information": [],
                }}],
                "references": [], "clarification": None,
            })

        def generate_with_tools(self, _system, _messages, tools):
            assert tools == []
            return type("Turn", (), {
                "is_empty": False,
                "wants_tools": False,
                "text": "The alarm request was handled.",
                "tool_calls": (),
            })()

    registry = ToolRegistry([ExecutableAlarm(), ListAlarms()])
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset({"android.set_alarm", "android.list_alarms"}),
            auto_approve=frozenset({ToolRisk.SAFE}),
        ),
    )
    pipeline = ActionDecisionPipeline(registry, executor)
    runtime = AgentRuntime(
        llm=SemanticLLM(), executor=executor, registry=registry,
        action_decision=pipeline, deferred=False, max_steps=3,
    )
    monkeypatch.setattr(runtime, "_persist_run", lambda _run: None)
    monkeypatch.setattr(
        runtime,
        "_maybe_synthesize_gap",
        lambda _run: (_ for _ in ()).throw(AssertionError("typed requests must not synthesize tools")),
    )

    run = runtime.start_run("Set an alarm for 06:50.", "session_test")
    runtime.run_to_completion(run)

    assert calls == [{"hour": 6, "minute": 50}]
    assert run.tool_call_count == 1
    assert run.status.value == "completed"
    assistant_call = next(
        message for message in run.messages
        if message.get("role") == "assistant" and message.get("tool_calls")
    )
    tool_call_id = assistant_call["tool_calls"][0]["id"]
    tool_result = next(
        message for message in run.messages
        if message.get("role") == "tool"
    )
    assert tool_call_id != "typed-action"
    assert tool_result["tool_call_id"] == tool_call_id


def test_agent_runtime_does_not_report_failed_typed_action_as_verified(monkeypatch):
    from agent.runtime import AgentRuntime, StopReason
    from core.action_intent import CapabilitySemantics
    from core.action_pipeline import ActionDecisionPipeline
    from tools.base import fail
    from tools.executor import ToolExecutor, ToolPolicy

    calls = []

    class FailingAlarm(SetAlarm):
        capability = "test.echo"
        action_semantics = CapabilitySemantics(
            domain=IntentDomain.ALARM,
            operation=IntentOperation.CREATE,
            effect=ActionEffect.MUTATION,
            target="alarm",
            argument_bindings=(("hour", "hour"), ("minute", "minute")),
        )

        def execute(self, **arguments):
            calls.append(dict(arguments))
            return fail("alarm service unavailable", tool=self.name)

    class SemanticLLM:
        def __init__(self):
            self.completion_calls = 0

        def generate(self, _prompt):
            return json.dumps({
                "steps": [{"intent": {
                    "domain": "alarm", "operation": "create", "target": "alarm",
                    "requested_arguments": {"hour": 6, "minute": 50},
                    "execution_required": True, "ambiguous": False,
                    "missing_information": [],
                }}],
                "references": [], "clarification": None,
            })

        def generate_with_tools(self, _system, _messages, tools):
            self.completion_calls += 1
            assert tools == []
            return type("Turn", (), {
                "is_empty": False,
                "wants_tools": False,
                "text": "The alarm was set successfully.",
                "tool_calls": (),
            })()

    llm = SemanticLLM()
    registry = ToolRegistry([FailingAlarm(), ListAlarms()])
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset({"android.set_alarm", "android.list_alarms"}),
            auto_approve=frozenset({ToolRisk.SAFE}),
        ),
    )
    runtime = AgentRuntime(
        llm=llm,
        executor=executor,
        registry=registry,
        action_decision=ActionDecisionPipeline(registry, executor),
        deferred=False,
        max_steps=3,
    )
    monkeypatch.setattr(runtime, "_persist_run", lambda _run: None)
    monkeypatch.setattr(
        runtime,
        "_maybe_synthesize_gap",
        lambda _run: (_ for _ in ()).throw(AssertionError("typed requests must not synthesize tools")),
    )

    run = runtime.run_to_completion(
        runtime.start_run("Set an alarm for 06:50.", "session_test")
    )

    assert calls == [{"hour": 6, "minute": 50}]
    assert llm.completion_calls == 0
    assert run.status.value == "failed"
    assert run.stop_reason is StopReason.FAILED
    assert run.stop_reason is not StopReason.GOAL_VERIFIED
    assert "alarm service unavailable" in run.stop_detail


def test_agent_runtime_explicit_constraint_blocks_typed_mutation(monkeypatch):
    from agent.runtime import AgentRuntime
    from core.action_intent import CapabilitySemantics
    from core.action_pipeline import ActionDecisionPipeline
    from tools.executor import ToolExecutor, ToolPolicy

    calls = []

    class ExecutableAlarm(SetAlarm):
        capability = None
        action_semantics = CapabilitySemantics(
            domain=IntentDomain.ALARM,
            operation=IntentOperation.CREATE,
            effect=ActionEffect.MUTATION,
            target="alarm",
            argument_bindings=(("hour", "hour"), ("minute", "minute")),
        )

        def execute(self, **arguments):
            calls.append(dict(arguments))
            return "alarm tool returned"

    class SemanticLLM:
        def generate(self, _prompt):
            return json.dumps({
                "steps": [{"intent": {
                    "domain": "alarm", "operation": "create", "target": "alarm",
                    "requested_arguments": {"hour": 6, "minute": 50},
                    "execution_required": True, "ambiguous": False,
                    "missing_information": [],
                }}],
                "references": [], "clarification": None,
            })

    registry = ToolRegistry([ExecutableAlarm(), ListAlarms()])
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset({"android.set_alarm", "android.list_alarms"}),
            auto_approve=frozenset({ToolRisk.SAFE}),
        ),
    )
    pipeline = ActionDecisionPipeline(registry, executor)
    runtime = AgentRuntime(
        llm=SemanticLLM(), executor=executor, registry=registry,
        action_decision=pipeline, deferred=False, max_steps=3,
    )
    monkeypatch.setattr(runtime, "_persist_run", lambda _run: None)
    monkeypatch.setattr(runtime, "_maybe_synthesize_gap", lambda _run: None)

    run = runtime.start_run(
        "Set an alarm for 06:50, but don't change anything.", "session_test"
    )
    runtime.run_to_completion(run)

    assert calls == []
    assert run.tool_call_count == 0
    assert run.status.value == "failed"


def test_conversation_manager_explicit_constraint_blocks_typed_mutation():
    import json

    from brain.conversation import ConversationManager
    from brain.prompt_builder import PromptBuilder
    from tools.executor import ToolExecutor, ToolPolicy

    calls = []

    class ExecutableAlarm(SetAlarm):
        action_semantics = _semantics(
            IntentOperation.CREATE, ActionEffect.MUTATION
        )

        def execute(self, **arguments):
            calls.append(dict(arguments))
            return "alarm tool returned"

    class Store:
        def get_recent(self, limit=10):
            return []

        def save(self, role, content):
            return None

    class SemanticLLM:
        def __init__(self):
            self.prompts = []

        def generate(self, prompt):
            self.prompts.append(prompt)
            if "Interpret this semantic request" in prompt:
                return json.dumps({
                    "steps": [{"intent": {
                        "domain": "alarm",
                        "operation": "create",
                        "target": "alarm",
                        "requested_arguments": {"hour": 6, "minute": 50},
                        "execution_required": True,
                        "ambiguous": False,
                        "missing_information": [],
                    }}],
                    "references": [],
                    "clarification": None,
                })
            return "I did not change the alarm."

    registry = ToolRegistry([ExecutableAlarm()])
    executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset({"android.set_alarm"}),
            auto_approve=frozenset({ToolRisk.SAFE}),
        ),
    )
    llm = SemanticLLM()
    manager = ConversationManager(
        memory=Store(), builder=PromptBuilder(), llm=llm, tools=executor
    )

    manager.chat("Set an alarm for 06:50, but don't change anything.")

    assert calls == []
    assert executor.history == []
    assert "No action ran." in llm.prompts[1]


def _semantics(operation, effect):
    from core.action_intent import CapabilitySemantics

    return CapabilitySemantics(
        domain=IntentDomain.ALARM,
        operation=operation,
        target="alarm",
        effect=effect,
        argument_bindings=(
            (("hour", "hour"), ("minute", "minute"))
            if operation is IntentOperation.CREATE else ()
        ),
    )
