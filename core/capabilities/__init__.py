from core.capabilities.models import Capability, CapabilityState
from core.capabilities.registry import CapabilityRegistry
from core.capabilities.readiness import (
    CapabilityDependency,
    CapabilityReadiness,
    CapabilityReadinessState,
    DependencyKind,
    DeviceCapabilityContext,
    evaluate_readiness,
)
from core.capabilities.permissions import PermissionResolver
from core.capabilities.health import HealthCheckRegistry

# Global instances for the capability architecture
registry = CapabilityRegistry()
permissions = PermissionResolver()
health = HealthCheckRegistry()

def resolve_capability(capability_id: str) -> CapabilityState:
    """
    Evaluates permission, dependency, and health states to determine
    the final availability state of a capability.
    """
    cap = registry.get(capability_id)
    if not cap:
        return CapabilityState.NOT_IMPLEMENTED

    if (
        cap.readiness_dependencies
        or cap.discovery_metadata.get("readiness_managed", False)
        or cap.execution_mode.value != "DIRECT"
    ):
        readiness = resolve_capability_readiness(capability_id)
        if readiness is not None:
            legacy_state = {
                CapabilityReadinessState.AVAILABLE: CapabilityState.AVAILABLE,
                CapabilityReadinessState.USER_MEDIATED: CapabilityState.AVAILABLE,
                CapabilityReadinessState.MISSING_PERMISSION: CapabilityState.BLOCKED_PERMISSION,
                CapabilityReadinessState.MISSING_ROLE: CapabilityState.BLOCKED_DEPENDENCY,
                CapabilityReadinessState.MISSING_SPECIAL_ACCESS: CapabilityState.BLOCKED_DEPENDENCY,
                CapabilityReadinessState.UNSUPPORTED_PLATFORM: CapabilityState.BLOCKED_PLATFORM,
                CapabilityReadinessState.HARDWARE_UNAVAILABLE: CapabilityState.BLOCKED_DEPENDENCY,
                CapabilityReadinessState.TEMPORARILY_UNAVAILABLE: CapabilityState.UNAVAILABLE,
                CapabilityReadinessState.BLOCKED_BY_POLICY: CapabilityState.BLOCKED_CONFIGURATION,
                CapabilityReadinessState.NOT_IMPLEMENTED: CapabilityState.NOT_IMPLEMENTED,
                CapabilityReadinessState.UNKNOWN: CapabilityState.UNKNOWN,
            }[readiness.state]
            registry.update_state(capability_id, legacy_state, readiness.reason)
            return legacy_state
        
    missing_perms = permissions.check_capabilities_permissions(cap.required_permissions)
    if missing_perms:
        registry.update_state(capability_id, CapabilityState.BLOCKED_PERMISSION, f"Missing permissions: {', '.join(missing_perms)}")
        return CapabilityState.BLOCKED_PERMISSION
        
    health_result = health.run_check(capability_id)
    if not health_result.get("healthy", True):
        reason = health_result.get("reason", "Unknown health error")
        if "heartbeat" in reason.lower() or "gateway" in reason.lower():
            registry.update_state(capability_id, CapabilityState.UNAVAILABLE, reason)
            return CapabilityState.UNAVAILABLE
        else:
            registry.update_state(capability_id, CapabilityState.UNHEALTHY, reason)
            return CapabilityState.UNHEALTHY
        
    registry.update_state(capability_id, CapabilityState.AVAILABLE, "")
    return CapabilityState.AVAILABLE


def resolve_capability_readiness(
    capability_id: str,
    device_context: DeviceCapabilityContext | dict | None = None,
) -> CapabilityReadiness | None:
    """Resolve typed readiness using the existing row and live provider check."""
    cap = registry.get(capability_id)
    if cap is None:
        return None
    if (
        not cap.readiness_dependencies
        and not cap.discovery_metadata.get("readiness_managed", False)
    ):
        return None
    if isinstance(device_context, dict):
        try:
            device_context = DeviceCapabilityContext.from_dict(device_context)
        except ValueError:
            return CapabilityReadiness(
                CapabilityReadinessState.UNKNOWN,
                "device capability context is malformed",
                unknown_dependencies=("device_context",),
                execution_mode=cap.execution_mode,
            )

    health_result = health.run_check(capability_id)
    if device_context is None and isinstance(health_result.get("device_context"), dict):
        try:
            device_context = DeviceCapabilityContext.from_dict(health_result["device_context"])
        except ValueError:
            return CapabilityReadiness(
                CapabilityReadinessState.UNKNOWN,
                "Android reported a malformed device capability context",
                unknown_dependencies=("device_context",),
                execution_mode=cap.execution_mode,
            )

    # Existing descriptor permission declarations remain authoritative and
    # participate in the typed readiness model. The context carries observed
    # grants; the PermissionResolver also preserves legacy/mock providers.
    missing_permissions = permissions.check_capabilities_permissions(
        cap.required_permissions
    )
    if missing_permissions:
        return CapabilityReadiness(
            CapabilityReadinessState.MISSING_PERMISSION,
            f"capability permissions are not granted: {', '.join(missing_permissions)}",
            tuple(sorted(missing_permissions)),
            execution_mode=cap.execution_mode,
        )
    dependencies = list(cap.readiness_dependencies)
    declared_permission_keys = {
        dependency.key
        for dependency in dependencies
        if dependency.kind is DependencyKind.PERMISSION
    }
    dependencies.extend(
        CapabilityDependency(DependencyKind.PERMISSION, permission)
        for permission in cap.required_permissions
        if permission not in declared_permission_keys
    )
    readiness = evaluate_readiness(
        dependencies,
        device_context,
        execution_mode=cap.execution_mode,
        implemented=cap.discovery_metadata.get("implemented", True) is True,
    )
    if readiness.state not in {
        CapabilityReadinessState.AVAILABLE,
        CapabilityReadinessState.USER_MEDIATED,
    } or readiness.reason:
        return readiness

    if not health_result.get("healthy", True):
        state = _readiness_state(str(health_result.get("state", "")).upper())
        return CapabilityReadiness(
            state or CapabilityReadinessState.TEMPORARILY_UNAVAILABLE,
            str(health_result.get("reason", "capability health check failed")),
            execution_mode=cap.execution_mode,
        )

    reported = health_result.get("readiness")
    if isinstance(reported, dict):
        state = _readiness_state(str(reported.get("state", "UNKNOWN")).upper())
        missing = reported.get("missing_dependencies", ())
        unknown = reported.get("unknown_dependencies", ())
        if not isinstance(missing, (list, tuple)) or not all(isinstance(x, str) for x in missing):
            missing = ()
        if not isinstance(unknown, (list, tuple)) or not all(isinstance(x, str) for x in unknown):
            unknown = ()
        return CapabilityReadiness(
            state or CapabilityReadinessState.UNKNOWN,
            str(reported.get("reason", "")),
            tuple(missing),
            tuple(unknown),
            cap.execution_mode,
        )

    state = _readiness_state(str(health_result.get("state", "")).upper())
    if state is not None:
        return CapabilityReadiness(state, str(health_result.get("reason", "")), execution_mode=cap.execution_mode)
    if cap.availability_state is CapabilityState.NOT_IMPLEMENTED:
        return CapabilityReadiness(
            CapabilityReadinessState.NOT_IMPLEMENTED,
            "the capability is declared but not implemented",
            execution_mode=cap.execution_mode,
        )
    if cap.availability_state in {CapabilityState.UNAVAILABLE, CapabilityState.UNHEALTHY}:
        return CapabilityReadiness(
            CapabilityReadinessState.TEMPORARILY_UNAVAILABLE,
            str(cap.discovery_metadata.get("state_reason", "capability is unavailable")),
            execution_mode=cap.execution_mode,
        )
    return readiness


def _readiness_state(value: str) -> CapabilityReadinessState | None:
    aliases = {
        "BLOCKED_PERMISSION": CapabilityReadinessState.MISSING_PERMISSION,
        "BLOCKED_PLATFORM": CapabilityReadinessState.UNSUPPORTED_PLATFORM,
        "BLOCKED_DEPENDENCY": CapabilityReadinessState.MISSING_SPECIAL_ACCESS,
        "UNAVAILABLE": CapabilityReadinessState.TEMPORARILY_UNAVAILABLE,
        "UNHEALTHY": CapabilityReadinessState.TEMPORARILY_UNAVAILABLE,
    }
    if value in aliases:
        return aliases[value]
    try:
        return CapabilityReadinessState(value)
    except ValueError:
        return None
