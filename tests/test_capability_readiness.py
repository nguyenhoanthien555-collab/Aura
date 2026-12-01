from core.action_intent import (
    ActionEffect,
    CapabilitySemantics,
    ConstraintSet,
    IntentDomain,
    IntentOperation,
    TaskIntent,
    TypedPlan,
)
from core.capabilities.readiness import (
    CapabilityDependency,
    CapabilityExecutionMode,
    CapabilityReadiness,
    CapabilityReadinessState,
    DependencyKind,
    DeviceCapabilityContext,
    evaluate_readiness,
)
from core.action_pipeline import ActionDecisionPipeline, PolicyDecision
from tools.base import Tool, ToolRisk
from tools.outcome import SideEffect
from tools.registry import ToolRegistry


def test_readiness_distinguishes_permission_role_special_access_and_platform():
    cases = [
        (
            CapabilityDependency(DependencyKind.PERMISSION, "contacts"),
            DeviceCapabilityContext(permissions={"contacts": False}),
            CapabilityReadinessState.MISSING_PERMISSION,
        ),
        (
            CapabilityDependency(DependencyKind.ROLE, "dialer"),
            DeviceCapabilityContext(roles={"dialer": False}),
            CapabilityReadinessState.MISSING_ROLE,
        ),
        (
            CapabilityDependency(DependencyKind.SPECIAL_ACCESS, "notification_listener"),
            DeviceCapabilityContext(special_access={"notification_listener": False}),
            CapabilityReadinessState.MISSING_SPECIAL_ACCESS,
        ),
        (
            CapabilityDependency(
                DependencyKind.PERMISSION, "bluetooth_connect", minimum_api_level=31,
            ),
            DeviceCapabilityContext(api_level=30, permissions={"bluetooth_connect": False}),
            CapabilityReadinessState.AVAILABLE,
        ),
        (
            CapabilityDependency(DependencyKind.API_LEVEL, "android", minimum_api_level=31),
            DeviceCapabilityContext(api_level=30),
            CapabilityReadinessState.UNSUPPORTED_PLATFORM,
        ),
    ]
    for dependency, context, expected in cases:
        assert evaluate_readiness([dependency], context).state is expected


def test_unknown_is_not_treated_as_false_and_user_mediated_is_first_class():
    unknown = evaluate_readiness(
        [CapabilityDependency(DependencyKind.PERMISSION, "contacts")],
        DeviceCapabilityContext(),
    )
    mediated = evaluate_readiness(
        [],
        DeviceCapabilityContext(api_level=35),
        execution_mode=CapabilityExecutionMode.USER_MEDIATED,
    )
    assert unknown.state is CapabilityReadinessState.UNKNOWN
    assert unknown.unknown_dependencies == ("contacts",)
    assert mediated.state is CapabilityReadinessState.USER_MEDIATED


def test_context_and_dependency_serialization_preserve_unknown_values():
    context = DeviceCapabilityContext(
        api_level=35,
        permissions={"permission.granted": True, "permission.unknown": None},
        special_access={"notification_listener": False},
        foreground=None,
    )
    dependency = CapabilityDependency(
        DependencyKind.PERMISSION, "permission.granted", minimum_api_level=31,
    )
    assert DeviceCapabilityContext.from_dict(context.as_dict()) == context
    assert CapabilityDependency.from_dict(dependency.as_dict()) == dependency


class _WifiEnable(Tool):
    name = "android.wifi.request_enable"
    description = "Ask the Android system to enable Wi-Fi through user interaction."
    risk = ToolRisk.SAFE
    capability = name
    action_semantics = CapabilitySemantics(
        IntentDomain.WIFI,
        IntentOperation.ENABLE,
        ActionEffect.MUTATION,
        target="wifi",
    )
    side_effect = SideEffect.MUTATING
    capability_execution_mode = CapabilityExecutionMode.USER_MEDIATED
    parameters = ()

    def execute(self, **arguments):
        raise AssertionError("readiness-blocked calls must not reach ToolExecutor")


def test_typed_resolver_blocks_missing_permission_and_preserves_mediated_plan():
    tool = _WifiEnable()
    registry = ToolRegistry([tool])
    intent = TaskIntent(
        domain=IntentDomain.WIFI,
        operation=IntentOperation.ENABLE,
        target="wifi",
        execution_required=True,
    )
    constraints = ConstraintSet()
    blocked = CapabilityReadiness(
        CapabilityReadinessState.MISSING_PERMISSION,
        "BLUETOOTH_CONNECT is missing",
        missing_dependencies=("android.permission.BLUETOOTH_CONNECT",),
        execution_mode=CapabilityExecutionMode.USER_MEDIATED,
    )
    pipeline = ActionDecisionPipeline(
        registry,
        availability=lambda _name: True,
        readiness=lambda _name: blocked,
    )
    resolution = pipeline.resolver.resolve(intent, constraints)
    assert resolution.status.value == "policy_blocked"
    assert resolution.code == "CAPABILITY_MISSING_PERMISSION"

    ready = CapabilityReadiness(
        CapabilityReadinessState.USER_MEDIATED,
        execution_mode=CapabilityExecutionMode.USER_MEDIATED,
    )
    pipeline = ActionDecisionPipeline(
        registry,
        availability=lambda _name: True,
        readiness=lambda _name: ready,
    )
    resolution = pipeline.resolver.resolve(intent, constraints)
    assert resolution.plan is not None
    typed = resolution.plan.typed_action
    assert typed.readiness_state == "USER_MEDIATED"
    assert typed.capability_execution_mode == "USER_MEDIATED"
    assert typed.is_intact()
    result = pipeline.preflight.evaluate(
        resolution.plan, intent, constraints, executor=None,
    )
    assert result.decision is PolicyDecision.ALLOW


def test_typed_plan_reads_legacy_schema_and_round_trips_new_readiness_fields():
    from core.action_intent import IntentProvenance

    intent = TaskIntent(
        domain=IntentDomain.WIFI,
        operation=IntentOperation.READ,
        target="wifi",
        execution_required=True,
    )
    constraints = ConstraintSet()
    plan = TypedPlan.create(
        capability_id="android.wifi.observe",
        capability_version="1",
        semantics_fingerprint="fingerprint",
        arguments={},
        intent=intent,
        constraints=constraints,
        execution_mode="read_only",
        verification_required=False,
        readiness_state="AVAILABLE",
        required_dependencies=("permission:android.permission.ACCESS_WIFI_STATE",),
        capability_execution_mode="READ_ONLY",
    )
    restored = TypedPlan.from_serialized(plan.as_dict())
    assert restored == plan
    assert restored.is_intact()

    legacy = {
        "capability_id": "legacy.tool",
        "capability_version": "1",
        "semantics_fingerprint": "legacy-fingerprint",
        "arguments": {},
        "argument_provenance": {},
        "intent_fingerprint": intent.fingerprint(),
        "constraint_fingerprint": constraints.fingerprint(),
        "execution_mode": "read_only",
        "verification_required": False,
        "plan_id": "legacy-plan-id",
    }
    # Rebuild a valid version-1 identity using the previous stable schema.
    legacy_identity = {
        "capability_id": legacy["capability_id"],
        "capability_version": legacy["capability_version"],
        "semantics_fingerprint": legacy["semantics_fingerprint"],
        "arguments": {},
        "intent": legacy["intent_fingerprint"],
        "constraints": legacy["constraint_fingerprint"],
        "execution_mode": "read_only",
        "verification_required": False,
        "argument_provenance": {},
    }
    import hashlib
    import json

    legacy["plan_id"] = hashlib.sha256(
        json.dumps(legacy_identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    parsed = TypedPlan.from_serialized(legacy)
    assert parsed.schema_version == 1
    assert parsed.is_intact()
    assert parsed.as_dict() == legacy
