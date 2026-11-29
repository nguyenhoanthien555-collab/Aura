"""Typed semantic records used at Aura's action boundary.

These records describe user intent and registered capability semantics. They
contain no provider or execution code.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

try:
    import sync_rs as _rust_sync
except ImportError:
    _rust_sync = None


class IntentDomain(str, Enum):
    ALARM = "alarm"
    APP = "app"
    SCREEN = "screen"
    FLASHLIGHT = "flashlight"
    MESSAGING = "messaging"
    CALENDAR = "calendar"
    CONTACT = "contact"
    DEVICE = "device"
    NETWORK = "network"
    WIFI = "wifi"
    BLUETOOTH = "bluetooth"
    AUDIO = "audio"
    MEDIA = "media"
    NOTIFICATION = "notification"
    FILE = "file"
    MEMORY = "memory"
    UNKNOWN = "unknown"


class IntentOperation(str, Enum):
    READ = "read"
    RESOLVE = "resolve"
    INFO = "info"
    EXPLAIN = "explain"
    CREATE = "create"
    CHANGE = "change"
    ENABLE = "enable"
    DISABLE = "disable"
    NAVIGATE = "navigate"
    OPEN = "open"
    TAP = "tap"
    TYPE = "type"
    CALL = "call"
    COMPOSE = "compose"
    SEND = "send"
    DELETE = "delete"
    UNKNOWN = "unknown"


class ActionEffect(str, Enum):
    """Semantic effects, distinct from tools.outcome.SideEffect retry policy."""

    READ_ONLY = "read_only"
    NAVIGATION = "navigation"
    UI_INTERACTION = "ui_interaction"
    MUTATION = "mutation"
    COMMUNICATION = "communication"
    EXTERNAL_SIDE_EFFECT = "external_side_effect"
    UNKNOWN = "unknown"


class IntentProvenance(str, Enum):
    MODEL_INFERRED = "model_inferred"
    USER_EXPLICIT = "user_explicit"
    EXTERNAL_REQUEST = "external_request"
    SYSTEM_DEFAULT = "system_default"
    OBSERVED_RUNTIME = "observed_runtime"
    OBSERVED_STEP_OUTPUT = "observed_step_output"


class SemanticProvenance(str, Enum):
    MODEL_INFERRED = "model_inferred"
    USER_REQUEST = "user_request"
    CONVERSATION_CONTEXT = "conversation_context"
    OBSERVED_RUNTIME = "observed_runtime"


class SemanticReferenceKind(str, Enum):
    APP = "app"
    CONTACT = "contact"
    FILE = "file"
    RESOURCE = "resource"
    DEVICE = "device"
    MEDIA = "media"
    OTHER = "other"


class ReferenceResolutionState(str, Enum):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    MISSING = "missing"
    UNAVAILABLE = "unavailable"
    STALE = "stale"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class SemanticReference:
    """A user-facing reference, separate from any observed runtime identity."""

    kind: SemanticReferenceKind
    text: str
    resolution: ReferenceResolutionState = ReferenceResolutionState.UNKNOWN
    provenance: SemanticProvenance = SemanticProvenance.MODEL_INFERRED


@dataclass(frozen=True)
class ClarificationRequirement:
    """A question that must be answered before an ambiguous request can run."""

    code: str
    question: str


class ConstraintProvenance(str, Enum):
    USER_EXPLICIT = "user_explicit"
    MODEL_INFERRED = "model_inferred"
    DETERMINISTIC_POLICY = "deterministic_policy"
    SYSTEM_DEFAULT = "system_default"


class ResolutionStatus(str, Enum):
    READY = "ready"
    CLARIFY = "clarify"
    UNSUPPORTED = "unsupported"
    POLICY_BLOCKED = "policy_blocked"
    NO_COMPATIBLE_CAPABILITY = "no_compatible_capability"
    AMBIGUOUS = "ambiguous"


@dataclass(frozen=True)
class TaskIntent:
    """Semantic request IR; never an executable tool call."""

    domain: IntentDomain = IntentDomain.UNKNOWN
    operation: IntentOperation = IntentOperation.UNKNOWN
    target: str = ""
    requested_arguments: dict[str, Any] = field(default_factory=dict)
    execution_required: bool | None = None
    ambiguous: bool = False
    missing_information: tuple[str, ...] = ()
    provenance: IntentProvenance = IntentProvenance.MODEL_INFERRED

    @classmethod
    def from_model_payload(cls, payload: Any) -> "TaskIntent":
        if not isinstance(payload, dict):
            raise ValueError("semantic intent must be a JSON object")
        forbidden = {
            "tool", "tool_name", "function", "function_call", "capability_id",
            "candidate_id", "selected_candidate_id", "arguments",
        }
        if forbidden.intersection(payload):
            raise ValueError("semantic intent must not contain executable tool fields")
        allowed = {
            "domain", "operation", "target", "requested_arguments",
            "execution_required", "ambiguous", "missing_information",
        }
        if set(payload) - allowed:
            raise ValueError("semantic intent contains unsupported fields")

        def enum_or_unknown(enum_type, value):
            try:
                return enum_type(str(value).strip().casefold())
            except (TypeError, ValueError):
                return enum_type.UNKNOWN

        arguments = payload.get("requested_arguments", {})
        if not isinstance(arguments, dict) or not all(isinstance(k, str) for k in arguments):
            raise ValueError("requested_arguments must be an object with string keys")
        if not _is_json_value(arguments):
            raise ValueError("requested_arguments must contain JSON values only")
        execution_required = payload.get("execution_required")
        if execution_required is not None and not isinstance(execution_required, bool):
            raise ValueError("execution_required must be true, false, or null")
        ambiguous = payload.get("ambiguous", False)
        if not isinstance(ambiguous, bool):
            raise ValueError("ambiguous must be boolean")
        missing = payload.get("missing_information", ())
        if not isinstance(missing, (list, tuple)) or not all(isinstance(x, str) for x in missing):
            raise ValueError("missing_information must be a list of strings")
        target = payload.get("target", "")
        if not isinstance(target, str):
            raise ValueError("target must be a string")

        return cls(
            domain=enum_or_unknown(IntentDomain, payload.get("domain")),
            operation=enum_or_unknown(IntentOperation, payload.get("operation")),
            target=target.strip(),
            requested_arguments=dict(arguments),
            execution_required=execution_required,
            ambiguous=ambiguous,
            missing_information=tuple(missing),
            provenance=IntentProvenance.MODEL_INFERRED,
        )

    def fingerprint(self) -> str:
        return _fingerprint({
            "domain": self.domain.value,
            "operation": self.operation.value,
            "target": self.target,
            "requested_arguments": self.requested_arguments,
            "execution_required": self.execution_required,
            "ambiguous": self.ambiguous,
            "missing_information": self.missing_information,
            "provenance": self.provenance.value,
        })

    def as_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain.value,
            "operation": self.operation.value,
            "target": self.target,
            "requested_arguments": self.requested_arguments,
            "execution_required": self.execution_required,
            "ambiguous": self.ambiguous,
            "missing_information": list(self.missing_information),
            "provenance": self.provenance.value,
        }

    @classmethod
    def from_serialized(cls, payload: Any) -> "TaskIntent":
        """Restore a persisted intent, rejecting unknown or executable fields."""
        if not isinstance(payload, dict):
            raise ValueError("persisted intent must be a JSON object")
        allowed = {
            "domain", "operation", "target", "requested_arguments",
            "execution_required", "ambiguous", "missing_information", "provenance",
        }
        if set(payload) != allowed:
            raise ValueError("persisted intent has an unsupported schema")
        model_payload = {key: payload[key] for key in allowed if key != "provenance"}
        intent = cls.from_model_payload(model_payload)
        try:
            domain = IntentDomain(str(payload["domain"]))
            operation = IntentOperation(str(payload["operation"]))
            provenance = IntentProvenance(str(payload["provenance"]))
        except (TypeError, ValueError) as error:
            raise ValueError("persisted intent contains an unknown enum value") from error
        if domain is IntentDomain.UNKNOWN or operation is IntentOperation.UNKNOWN:
            raise ValueError("persisted executable intent cannot be unknown")
        return cls(
            domain=domain,
            operation=operation,
            target=intent.target,
            requested_arguments=intent.requested_arguments,
            execution_required=intent.execution_required,
            ambiguous=intent.ambiguous,
            missing_information=intent.missing_information,
            provenance=provenance,
        )


@dataclass(frozen=True)
class ConstraintSet:
    """Deterministically enforceable limits derived from the request."""

    execution_allowed: bool | None = None
    read_only_required: bool = False
    forbidden_operations: frozenset[IntentOperation] = frozenset()
    forbidden_effects: frozenset[ActionEffect] = frozenset()
    requires_confirmation: bool = False
    provenance: ConstraintProvenance = ConstraintProvenance.SYSTEM_DEFAULT
    evidence: tuple[str, ...] = ()

    def fingerprint(self) -> str:
        return _fingerprint({
            "execution_allowed": self.execution_allowed,
            "read_only_required": self.read_only_required,
            "forbidden_operations": sorted(x.value for x in self.forbidden_operations),
            "forbidden_effects": sorted(x.value for x in self.forbidden_effects),
            "requires_confirmation": self.requires_confirmation,
            "provenance": self.provenance.value,
            "evidence": self.evidence,
        })

    def as_dict(self) -> dict[str, Any]:
        return {
            "execution_allowed": self.execution_allowed,
            "read_only_required": self.read_only_required,
            "forbidden_operations": sorted(value.value for value in self.forbidden_operations),
            "forbidden_effects": sorted(value.value for value in self.forbidden_effects),
            "requires_confirmation": self.requires_confirmation,
            "provenance": self.provenance.value,
            "evidence": list(self.evidence),
        }

    @classmethod
    def from_serialized(cls, payload: Any) -> "ConstraintSet":
        if not isinstance(payload, dict):
            raise ValueError("persisted constraints must be a JSON object")
        allowed = {
            "execution_allowed", "read_only_required", "forbidden_operations",
            "forbidden_effects", "requires_confirmation", "provenance", "evidence",
        }
        if set(payload) != allowed:
            raise ValueError("persisted constraints have an unsupported schema")
        execution_allowed = payload["execution_allowed"]
        if execution_allowed is not None and not isinstance(execution_allowed, bool):
            raise ValueError("persisted execution_allowed must be boolean or null")
        for name in ("read_only_required", "requires_confirmation"):
            if not isinstance(payload[name], bool):
                raise ValueError(f"persisted {name} must be boolean")
        operations = payload["forbidden_operations"]
        effects = payload["forbidden_effects"]
        evidence = payload["evidence"]
        if (
            not isinstance(operations, list)
            or not all(isinstance(value, str) for value in operations)
            or not isinstance(effects, list)
            or not all(isinstance(value, str) for value in effects)
            or not isinstance(evidence, list)
            or not all(isinstance(value, str) for value in evidence)
        ):
            raise ValueError("persisted constraint lists are malformed")
        try:
            return cls(
                execution_allowed=execution_allowed,
                read_only_required=payload["read_only_required"],
                forbidden_operations=frozenset(IntentOperation(value) for value in operations),
                forbidden_effects=frozenset(ActionEffect(value) for value in effects),
                requires_confirmation=payload["requires_confirmation"],
                provenance=ConstraintProvenance(payload["provenance"]),
                evidence=tuple(evidence),
            )
        except (TypeError, ValueError) as error:
            raise ValueError("persisted constraints contain an unknown enum value") from error


@dataclass(frozen=True)
class CapabilitySemantics:
    """Authoritative semantic declaration attached to a registered tool."""

    domain: IntentDomain
    operation: IntentOperation
    effect: ActionEffect
    target: str = ""
    target_argument: str = ""
    operation_aliases: tuple[IntentOperation, ...] = ()
    operation_argument_values: tuple[tuple[IntentOperation, str, Any], ...] = ()
    # Map request-level argument names to registered tool schema keys.
    argument_bindings: tuple[tuple[str, str], ...] = ()
    confirmation_required: bool = False
    verification_required: bool = False
    semantic_version: str = "1"

    def supports_operation(self, operation: IntentOperation) -> bool:
        return operation is self.operation or operation in self.operation_aliases

    def values_for_operation(self, operation: IntentOperation) -> dict[str, Any]:
        return {
            name: value
            for bound_operation, name, value in self.operation_argument_values
            if bound_operation is operation
        }

    def as_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain.value,
            "operation": self.operation.value,
            "effect": self.effect.value,
            "target": self.target,
            "target_argument": self.target_argument,
            "operation_aliases": sorted(x.value for x in self.operation_aliases),
            "operation_argument_values": [
                [operation.value, name, value]
                for operation, name, value in self.operation_argument_values
            ],
            "argument_bindings": [list(x) for x in self.argument_bindings],
            "confirmation_required": self.confirmation_required,
            "verification_required": self.verification_required,
            "semantic_version": self.semantic_version,
        }


@dataclass(frozen=True)
class TypedPlan:
    """One capability-bound action, tied to its semantic contract."""

    capability_id: str
    capability_version: str
    semantics_fingerprint: str
    arguments: dict[str, Any]
    argument_provenance: dict[str, IntentProvenance]
    intent_fingerprint: str
    constraint_fingerprint: str
    execution_mode: str
    verification_required: bool
    plan_id: str
    # Schema 1 is the persisted format used before capability readiness was
    # added. It remains readable without changing its integrity identity.
    schema_version: int = 2
    readiness_state: str = "UNKNOWN"
    readiness_reason: str = ""
    required_dependencies: tuple[str, ...] = ()
    capability_execution_mode: str = "DIRECT"

    @classmethod
    def create(
        cls, *, capability_id: str, capability_version: str,
        semantics_fingerprint: str, arguments: dict[str, Any],
        intent: TaskIntent, constraints: ConstraintSet, execution_mode: str,
        verification_required: bool,
        readiness_state: str = "UNKNOWN",
        readiness_reason: str = "",
        required_dependencies: tuple[str, ...] = (),
        capability_execution_mode: str = "DIRECT",
        argument_provenance: dict[str, IntentProvenance] | None = None,
    ) -> "TypedPlan":
        provenance = {
            key: (argument_provenance or {}).get(key, intent.provenance)
            for key in arguments
        }
        if argument_provenance is not None and set(argument_provenance) != set(arguments):
            raise ValueError("typed action provenance must describe every argument exactly once")
        identity = {
            "capability_id": capability_id,
            "capability_version": str(capability_version),
            "semantics_fingerprint": semantics_fingerprint,
            "arguments": arguments,
            "intent": intent.fingerprint(),
            "constraints": constraints.fingerprint(),
            "execution_mode": execution_mode,
            "verification_required": verification_required,
            "argument_provenance": {key: value.value for key, value in provenance.items()},
            "schema_version": 2,
            "readiness_state": readiness_state,
            "readiness_reason": readiness_reason,
            "required_dependencies": list(required_dependencies),
            "capability_execution_mode": capability_execution_mode,
        }
        return cls(
            capability_id=capability_id,
            capability_version=str(capability_version),
            semantics_fingerprint=semantics_fingerprint,
            arguments=dict(arguments),
            argument_provenance=provenance,
            intent_fingerprint=intent.fingerprint(),
            constraint_fingerprint=constraints.fingerprint(),
            execution_mode=execution_mode,
            verification_required=verification_required,
            plan_id=_fingerprint(identity),
            schema_version=2,
            readiness_state=readiness_state,
            readiness_reason=readiness_reason,
            required_dependencies=tuple(required_dependencies),
            capability_execution_mode=capability_execution_mode,
        )

    def is_intact(self) -> bool:
        identity = {
            "capability_id": self.capability_id,
            "capability_version": self.capability_version,
            "semantics_fingerprint": self.semantics_fingerprint,
            "arguments": self.arguments,
            "intent": self.intent_fingerprint,
            "constraints": self.constraint_fingerprint,
            "execution_mode": self.execution_mode,
            "verification_required": self.verification_required,
            "argument_provenance": {
                key: value.value for key, value in self.argument_provenance.items()
            },
        }
        if self.schema_version == 2:
            identity.update({
                "schema_version": 2,
                "readiness_state": self.readiness_state,
                "readiness_reason": self.readiness_reason,
                "required_dependencies": list(self.required_dependencies),
                "capability_execution_mode": self.capability_execution_mode,
            })
        elif self.schema_version != 1:
            return False
        return _fingerprint(identity) == self.plan_id

    def as_dict(self) -> dict[str, Any]:
        payload = {
            "capability_id": self.capability_id,
            "capability_version": self.capability_version,
            "semantics_fingerprint": self.semantics_fingerprint,
            "arguments": self.arguments,
            "argument_provenance": {
                key: value.value for key, value in self.argument_provenance.items()
            },
            "intent_fingerprint": self.intent_fingerprint,
            "constraint_fingerprint": self.constraint_fingerprint,
            "execution_mode": self.execution_mode,
            "verification_required": self.verification_required,
            "plan_id": self.plan_id,
        }
        if self.schema_version == 2:
            payload.update({
                "schema_version": 2,
                "readiness_state": self.readiness_state,
                "readiness_reason": self.readiness_reason,
                "required_dependencies": list(self.required_dependencies),
                "capability_execution_mode": self.capability_execution_mode,
            })
        return payload

    @classmethod
    def from_serialized(cls, payload: Any) -> "TypedPlan":
        if not isinstance(payload, dict):
            raise ValueError("persisted typed action must be a JSON object")
        legacy_allowed = {
            "capability_id", "capability_version", "semantics_fingerprint", "arguments",
            "argument_provenance", "intent_fingerprint", "constraint_fingerprint",
            "execution_mode", "verification_required", "plan_id",
        }
        current_allowed = legacy_allowed | {
            "schema_version", "readiness_state", "readiness_reason",
            "required_dependencies", "capability_execution_mode",
        }
        if set(payload) not in (legacy_allowed, current_allowed):
            raise ValueError("persisted typed action has an unsupported schema")
        schema_version = 1 if set(payload) == legacy_allowed else payload["schema_version"]
        if schema_version not in (1, 2):
            raise ValueError("persisted typed action schema version is unsupported")
        if schema_version == 1 and set(payload) != legacy_allowed:
            raise ValueError("persisted typed action has an unsupported schema")
        if schema_version == 2 and set(payload) != current_allowed:
            raise ValueError("persisted typed action has an unsupported schema")
        if not isinstance(payload["arguments"], dict) or not _is_json_value(payload["arguments"]):
            raise ValueError("persisted typed action arguments are malformed")
        provenance = payload["argument_provenance"]
        if not isinstance(provenance, dict) or set(provenance) != set(payload["arguments"]):
            raise ValueError("persisted typed action provenance is malformed")
        try:
            parsed_provenance = {
                key: IntentProvenance(value) for key, value in provenance.items()
            }
        except (TypeError, ValueError) as error:
            raise ValueError("persisted typed action has unknown provenance") from error
        if not isinstance(payload["verification_required"], bool):
            raise ValueError("persisted verification_required must be boolean")
        string_fields = legacy_allowed - {"arguments", "argument_provenance", "verification_required"}
        if not all(isinstance(payload[field], str) and payload[field] for field in string_fields):
            raise ValueError("persisted typed action has missing identity fields")
        readiness_state = payload.get("readiness_state", "UNKNOWN")
        readiness_reason = payload.get("readiness_reason", "")
        dependencies = payload.get("required_dependencies", [])
        capability_execution_mode = payload.get("capability_execution_mode", "DIRECT")
        if (
            not isinstance(readiness_state, str) or not readiness_state
            or not isinstance(readiness_reason, str)
            or not isinstance(capability_execution_mode, str) or not capability_execution_mode
            or not isinstance(dependencies, list)
            or not all(isinstance(item, str) and item for item in dependencies)
            or len(set(dependencies)) != len(dependencies)
        ):
            raise ValueError("persisted capability readiness metadata is malformed")
        result = cls(
            capability_id=payload["capability_id"],
            capability_version=payload["capability_version"],
            semantics_fingerprint=payload["semantics_fingerprint"],
            arguments=dict(payload["arguments"]),
            argument_provenance=parsed_provenance,
            intent_fingerprint=payload["intent_fingerprint"],
            constraint_fingerprint=payload["constraint_fingerprint"],
            execution_mode=payload["execution_mode"],
            verification_required=payload["verification_required"],
            plan_id=payload["plan_id"],
            schema_version=schema_version,
            readiness_state=readiness_state,
            readiness_reason=readiness_reason,
            required_dependencies=tuple(dependencies),
            capability_execution_mode=capability_execution_mode,
        )
        if not result.is_intact():
            raise ValueError("persisted typed action integrity check failed")
        return result


def constraints_from_request(request: str) -> ConstraintSet:
    """Extract a narrow set of explicit English/Vietnamese safety constraints.

    This is not a general language parser. Unrecognized wording stays
    unconstrained and is never represented as user authorization.
    """

    text = (request or "").casefold()
    evidence: list[str] = []
    execution_allowed: bool | None = None
    read_only = False
    forbidden_effects: set[ActionEffect] = set()
    forbidden_operations: set[IntentOperation] = set()
    requires_confirmation = False

    no_execution = (
        "don't do it", "do not do it", "don't actually do it", "do not execute",
        "don't execute", "don't perform", "do not perform", "without doing it",
        "đừng thực hiện", "không thực hiện", "không thao tác",
        "đừng thao tác", "không cần thao tác",
    )
    explain_only = (
        "just explain", "only explain", "just tell me how", "tell me how",
        "explain how", "how do i", "how can i", "how can you",
        "chỉ giải thích", "chỉ hướng dẫn", "hướng dẫn cách", "làm sao để",
        "cách nào để",
    )
    read_only_phrases = (
        "only check", "just check", "only inspect", "just inspect", "only read",
        "don't change anything", "do not change anything", "don't do anything",
        "do not do anything", "no side effects",
        "don't modify anything", "do not modify anything", "only view",
        "only observe", "observe only", "chỉ xem", "chỉ kiểm tra", "chỉ quan sát",
        "đừng làm gì", "không làm gì", "đừng thay đổi gì", "không thay đổi gì",
        "không chỉnh sửa", "đừng chỉnh sửa", "không làm thay đổi",
    )
    if _matched_phrase(text, no_execution):
        evidence.append(_matched_phrase(text, no_execution))
        execution_allowed = False
    elif _matched_phrase(text, explain_only):
        phrase = _matched_phrase(text, explain_only)
        evidence.append(phrase)
        execution_allowed = False

    if _matched_phrase(text, read_only_phrases):
        evidence.append(_matched_phrase(text, read_only_phrases))
        read_only = True
        forbidden_effects.update({
            ActionEffect.MUTATION, ActionEffect.COMMUNICATION,
            ActionEffect.EXTERNAL_SIDE_EFFECT, ActionEffect.UI_INTERACTION,
            ActionEffect.NAVIGATION,
        })

    operation_phrases = {
        IntentOperation.CREATE: ("don't create", "do not create", "đừng tạo", "không tạo", "don't set the alarm", "do not set the alarm", "đừng đặt báo thức", "không đặt báo thức"),
        IntentOperation.CHANGE: ("don't change", "do not change", "đừng đổi", "không đổi"),
        IntentOperation.ENABLE: ("don't turn on", "do not turn on", "đừng bật", "không bật"),
        IntentOperation.DISABLE: ("don't turn off", "do not turn off", "đừng tắt", "không tắt"),
        IntentOperation.OPEN: ("don't launch", "do not launch", "don't open", "do not open", "đừng mở", "không mở"),
        IntentOperation.CALL: ("don't call", "do not call", "đừng gọi", "không gọi"),
        IntentOperation.COMPOSE: ("don't draft", "do not draft", "đừng soạn", "không soạn"),
        IntentOperation.SEND: (
            "don't send", "do not send", "don't send it yet", "do not send it yet",
            "chưa gửi", "chưa cần gửi", "đừng gửi", "không gửi",
        ),
        IntentOperation.DELETE: ("don't delete", "do not delete", "đừng xóa", "không xóa"),
    }
    for operation, phrases in operation_phrases.items():
        phrase = _matched_phrase(text, phrases)
        if phrase:
            evidence.append(phrase)
            forbidden_operations.add(operation)
            if operation in {
                IntentOperation.CREATE, IntentOperation.CHANGE,
                IntentOperation.ENABLE, IntentOperation.DISABLE,
                IntentOperation.DELETE, IntentOperation.COMPOSE,
            }:
                forbidden_effects.add(ActionEffect.MUTATION)
            if operation in {IntentOperation.CALL, IntentOperation.SEND}:
                forbidden_effects.add(ActionEffect.COMMUNICATION)

    draft_only_phrases = (
        "only draft", "just draft", "draft only", "only compose", "compose only",
        "chỉ soạn", "chỉ viết nháp", "soạn nháp", "soạn tin nháp",
    )
    if _matched_phrase(text, draft_only_phrases):
        evidence.append(_matched_phrase(text, draft_only_phrases))
        forbidden_operations.add(IntentOperation.SEND)
        forbidden_effects.add(ActionEffect.COMMUNICATION)

    confirm_phrases = (
        "ask me before", "ask before doing", "confirm before",
        "hỏi tôi trước", "xác nhận trước",
    )
    if _matched_phrase(text, confirm_phrases):
        evidence.append(_matched_phrase(text, confirm_phrases))
        requires_confirmation = True

    provenance = (
        ConstraintProvenance.USER_EXPLICIT
        if evidence else ConstraintProvenance.SYSTEM_DEFAULT
    )
    return ConstraintSet(
        execution_allowed=execution_allowed,
        read_only_required=read_only,
        forbidden_operations=frozenset(forbidden_operations),
        forbidden_effects=frozenset(forbidden_effects),
        requires_confirmation=requires_confirmation,
        provenance=provenance,
        evidence=tuple(dict.fromkeys(evidence)),
    )


def interpret_request(llm, request: str) -> TaskIntent:
    """Compatibility projection from the shared Main Brain semantic envelope."""
    from core.action_pipeline import interpret_semantic_request

    semantic = interpret_semantic_request(llm, request)
    if semantic.clarification is not None or len(semantic.actions) != 1:
        raise ValueError("the semantic request does not project to one unambiguous intent")
    return semantic.actions[0].intent


def _matched_phrase(text: str, phrases: tuple[str, ...]) -> str:
    return next((phrase for phrase in phrases if phrase in text), "")


def _fingerprint(value: Any) -> str:
    if _rust_sync is not None and isinstance(value, (dict, list)):
        try:
            return _rust_sync.compute_payload_hash(value)
        except Exception:
            pass

    encoded = json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _is_json_value(value: Any) -> bool:
    if value is None or isinstance(value, (str, bool, int, float)):
        return True
    if isinstance(value, list):
        return all(_is_json_value(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _is_json_value(item) for key, item in value.items())
    return False
