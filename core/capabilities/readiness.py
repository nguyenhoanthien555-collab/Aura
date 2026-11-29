"""Typed device/runtime readiness facts for the existing capability registry.

Readiness describes whether a registered capability can be used in the
current runtime. It is descriptive input to the existing resolver and
preflight; it does not authorize execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class CapabilityReadinessState(str, Enum):
    AVAILABLE = "AVAILABLE"
    MISSING_PERMISSION = "MISSING_PERMISSION"
    MISSING_ROLE = "MISSING_ROLE"
    MISSING_SPECIAL_ACCESS = "MISSING_SPECIAL_ACCESS"
    USER_MEDIATED = "USER_MEDIATED"
    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"
    HARDWARE_UNAVAILABLE = "HARDWARE_UNAVAILABLE"
    TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
    BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"
    NOT_IMPLEMENTED = "NOT_IMPLEMENTED"
    UNKNOWN = "UNKNOWN"


class CapabilityExecutionMode(str, Enum):
    READ_ONLY = "READ_ONLY"
    DIRECT = "DIRECT"
    USER_MEDIATED = "USER_MEDIATED"


class DependencyKind(str, Enum):
    API_LEVEL = "api_level"
    PERMISSION = "permission"
    ROLE = "role"
    SPECIAL_ACCESS = "special_access"
    FEATURE = "feature"
    SERVICE = "service"
    RUNTIME_STATE = "runtime_state"
    POLICY = "policy"


@dataclass(frozen=True)
class CapabilityDependency:
    kind: DependencyKind
    key: str
    required_value: bool | str = True
    minimum_api_level: int | None = None
    maximum_api_level: int | None = None

    def __post_init__(self) -> None:
        if not self.key.strip():
            raise ValueError("capability dependency key must be non-empty")
        if self.minimum_api_level is not None and self.minimum_api_level < 1:
            raise ValueError("minimum API level must be positive")
        if self.maximum_api_level is not None and self.maximum_api_level < 1:
            raise ValueError("maximum API level must be positive")
        if (
            self.minimum_api_level is not None
            and self.maximum_api_level is not None
            and self.minimum_api_level > self.maximum_api_level
        ):
            raise ValueError("minimum API level cannot exceed maximum API level")

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind.value,
            "key": self.key,
            "required_value": self.required_value,
            "minimum_api_level": self.minimum_api_level,
            "maximum_api_level": self.maximum_api_level,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "CapabilityDependency":
        if not isinstance(value, dict) or set(value) != {
            "kind", "key", "required_value", "minimum_api_level", "maximum_api_level",
        }:
            raise ValueError("capability dependency has an unsupported schema")
        if not isinstance(value["key"], str) or not value["key"].strip():
            raise ValueError("capability dependency key must be non-empty")
        required = value["required_value"]
        if not isinstance(required, (bool, str)):
            raise ValueError("capability dependency required value must be boolean or string")
        try:
            kind = DependencyKind(value["kind"])
        except (TypeError, ValueError) as error:
            raise ValueError("capability dependency kind is unknown") from error
        return cls(
            kind=kind,
            key=value["key"],
            required_value=required,
            minimum_api_level=_optional_positive_int(value["minimum_api_level"]),
            maximum_api_level=_optional_positive_int(value["maximum_api_level"]),
        )


@dataclass(frozen=True)
class DeviceCapabilityContext:
    """Observed context. Missing map entries and ``None`` both mean UNKNOWN."""

    api_level: int | None = None
    manufacturer: str | None = None
    model: str | None = None
    permissions: Mapping[str, bool | None] = field(default_factory=dict)
    roles: Mapping[str, bool | None] = field(default_factory=dict)
    special_access: Mapping[str, bool | None] = field(default_factory=dict)
    features: Mapping[str, bool | None] = field(default_factory=dict)
    services: Mapping[str, bool | None] = field(default_factory=dict)
    runtime_states: Mapping[str, bool | str | None] = field(default_factory=dict)
    foreground: bool | None = None
    accessibility_service_connected: bool | None = None
    background_restricted: bool | None = None

    def __post_init__(self) -> None:
        if self.api_level is not None and self.api_level < 1:
            raise ValueError("Android API level must be positive")

    def as_dict(self) -> dict[str, Any]:
        return {
            "api_level": self.api_level,
            "manufacturer": self.manufacturer,
            "model": self.model,
            "permissions": dict(self.permissions),
            "roles": dict(self.roles),
            "special_access": dict(self.special_access),
            "features": dict(self.features),
            "services": dict(self.services),
            "runtime_states": dict(self.runtime_states),
            "foreground": self.foreground,
            "accessibility_service_connected": self.accessibility_service_connected,
            "background_restricted": self.background_restricted,
        }

    @classmethod
    def from_dict(cls, value: Any) -> "DeviceCapabilityContext":
        if not isinstance(value, dict):
            raise ValueError("device capability context must be an object")
        allowed = {
            "api_level", "manufacturer", "model", "permissions", "roles",
            "special_access", "features", "services", "runtime_states",
            "foreground", "accessibility_service_connected", "background_restricted",
        }
        if set(value) - allowed:
            raise ValueError("device capability context has unsupported fields")
        maps = {}
        for name in ("permissions", "roles", "special_access", "features", "services", "runtime_states"):
            raw = value.get(name, {})
            if not isinstance(raw, dict) or not all(isinstance(key, str) for key in raw):
                raise ValueError(f"device context {name} must be a string-keyed object")
            for item in raw.values():
                if item is not None and not isinstance(item, (bool, str)):
                    raise ValueError(f"device context {name} values must be boolean, string, or unknown")
            maps[name] = dict(raw)
        api_level = value.get("api_level")
        if api_level is not None and (type(api_level) is not int or api_level < 1):
            raise ValueError("device context api_level must be a positive integer or unknown")
        for name in ("manufacturer", "model"):
            if value.get(name) is not None and not isinstance(value[name], str):
                raise ValueError(f"device context {name} must be text or unknown")
        bool_fields = ("foreground", "accessibility_service_connected", "background_restricted")
        if any(value.get(name) is not None and not isinstance(value[name], bool) for name in bool_fields):
            raise ValueError("device context state values must be boolean or unknown")
        return cls(
            api_level=api_level,
            manufacturer=value.get("manufacturer"),
            model=value.get("model"),
            **maps,
            foreground=value.get("foreground"),
            accessibility_service_connected=value.get("accessibility_service_connected"),
            background_restricted=value.get("background_restricted"),
        )


@dataclass(frozen=True)
class CapabilityReadiness:
    state: CapabilityReadinessState
    reason: str = ""
    missing_dependencies: tuple[str, ...] = ()
    unknown_dependencies: tuple[str, ...] = ()
    execution_mode: CapabilityExecutionMode = CapabilityExecutionMode.DIRECT

    def as_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "reason": self.reason,
            "missing_dependencies": list(self.missing_dependencies),
            "unknown_dependencies": list(self.unknown_dependencies),
            "execution_mode": self.execution_mode.value,
        }


def evaluate_readiness(
    dependencies: tuple[CapabilityDependency, ...] | list[CapabilityDependency],
    context: DeviceCapabilityContext | None,
    *,
    execution_mode: CapabilityExecutionMode = CapabilityExecutionMode.DIRECT,
    implemented: bool = True,
) -> CapabilityReadiness:
    if not implemented:
        return CapabilityReadiness(
            CapabilityReadinessState.NOT_IMPLEMENTED,
            "the capability has no executable implementation",
            execution_mode=execution_mode,
        )

    if context is None and dependencies:
        return CapabilityReadiness(
            CapabilityReadinessState.UNKNOWN,
            "device context has not reported the capability dependencies",
            unknown_dependencies=tuple(sorted({item.key for item in dependencies})),
            execution_mode=execution_mode,
        )
    context = context or DeviceCapabilityContext()

    missing: list[tuple[CapabilityReadinessState, str]] = []
    unknown: list[str] = []
    for dependency in dependencies:
        if (
            dependency.kind is not DependencyKind.API_LEVEL
            and (
                dependency.minimum_api_level is not None
                or dependency.maximum_api_level is not None
            )
        ):
            if context.api_level is None:
                unknown.append("android_api_level")
                continue
            if (
                dependency.minimum_api_level is not None
                and context.api_level < dependency.minimum_api_level
            ) or (
                dependency.maximum_api_level is not None
                and context.api_level > dependency.maximum_api_level
            ):
                # This dependency is conditional on an API range; outside
                # that range it does not apply. A capability-wide API
                # restriction is expressed with an API_LEVEL dependency.
                continue
        if dependency.kind is DependencyKind.API_LEVEL:
            observed = context.api_level
            if observed is None:
                unknown.append(dependency.key)
            elif (
                dependency.minimum_api_level is not None
                and observed < dependency.minimum_api_level
            ) or (
                dependency.maximum_api_level is not None
                and observed > dependency.maximum_api_level
            ):
                missing.append((CapabilityReadinessState.UNSUPPORTED_PLATFORM, dependency.key))
            continue

        observed = _dependency_value(context, dependency)
        if observed is None:
            unknown.append(dependency.key)
        elif observed != dependency.required_value:
            state = {
                DependencyKind.PERMISSION: CapabilityReadinessState.MISSING_PERMISSION,
                DependencyKind.ROLE: CapabilityReadinessState.MISSING_ROLE,
                DependencyKind.SPECIAL_ACCESS: CapabilityReadinessState.MISSING_SPECIAL_ACCESS,
                DependencyKind.FEATURE: CapabilityReadinessState.HARDWARE_UNAVAILABLE,
                DependencyKind.SERVICE: CapabilityReadinessState.TEMPORARILY_UNAVAILABLE,
                DependencyKind.RUNTIME_STATE: CapabilityReadinessState.TEMPORARILY_UNAVAILABLE,
                DependencyKind.POLICY: CapabilityReadinessState.BLOCKED_BY_POLICY,
            }[dependency.kind]
            missing.append((state, dependency.key))

    if missing:
        priority = {
            CapabilityReadinessState.UNSUPPORTED_PLATFORM: 0,
            CapabilityReadinessState.MISSING_PERMISSION: 1,
            CapabilityReadinessState.MISSING_ROLE: 2,
            CapabilityReadinessState.MISSING_SPECIAL_ACCESS: 3,
            CapabilityReadinessState.HARDWARE_UNAVAILABLE: 4,
            CapabilityReadinessState.BLOCKED_BY_POLICY: 5,
            CapabilityReadinessState.TEMPORARILY_UNAVAILABLE: 6,
        }
        state = min((item[0] for item in missing), key=priority.__getitem__)
        names = tuple(sorted({name for _, name in missing}))
        reason = f"capability dependencies are not satisfied: {', '.join(names)}"
        return CapabilityReadiness(
            state, reason, names, tuple(sorted(set(unknown))), execution_mode,
        )
    if unknown:
        unknown_names = tuple(sorted(set(unknown)))
        return CapabilityReadiness(
            CapabilityReadinessState.UNKNOWN,
            f"capability dependencies are unknown: {', '.join(unknown_names)}",
            unknown_dependencies=unknown_names,
            execution_mode=execution_mode,
        )
    state = (
        CapabilityReadinessState.USER_MEDIATED
        if execution_mode is CapabilityExecutionMode.USER_MEDIATED
        else CapabilityReadinessState.AVAILABLE
    )
    return CapabilityReadiness(state, execution_mode=execution_mode)


def _dependency_value(
    context: DeviceCapabilityContext, dependency: CapabilityDependency,
) -> bool | str | None:
    maps = {
        DependencyKind.PERMISSION: context.permissions,
        DependencyKind.ROLE: context.roles,
        DependencyKind.SPECIAL_ACCESS: context.special_access,
        DependencyKind.FEATURE: context.features,
        DependencyKind.SERVICE: context.services,
        DependencyKind.RUNTIME_STATE: context.runtime_states,
        DependencyKind.POLICY: context.runtime_states,
    }
    if dependency.kind in maps:
        return maps[dependency.kind].get(dependency.key)
    if dependency.kind is DependencyKind.API_LEVEL:
        return context.api_level
    return None


def _optional_positive_int(value: Any) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 1:
        raise ValueError("API level must be a positive integer or null")
    return value
