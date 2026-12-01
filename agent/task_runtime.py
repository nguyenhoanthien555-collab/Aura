"""
Durable task runtime for AURA 2.0 (Phase 5B).

Provides durable tasks, explicit step checkpoints, retry safety, compound task planning,
and execution that survive network drops, client disconnects, and process restarts.
"""

from dataclasses import dataclass, field
from datetime import datetime
from contextvars import ContextVar
from datetime import datetime
from enum import Enum
import hashlib
import json
import math
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    import sync_rs as _rust_sync
except ImportError:
    _rust_sync = None

from core.ids import (
    new_confirmation_id,
    new_clarification_id,
    new_step_id,
    new_task_id,
)
from core.logger import logger
from memory.models import (
    DurableConfirmationRecord,
    DurableClarificationRecord,
    DurableStepRecord,
    DurableTaskRecord,
    timestamp_now,
)
from memory.sqlite import SessionLocal, db_lock, init_task_tables
from tools.base import ToolResult
from tools.executor import ToolExecutor, current_confirm_callback
from tools.timeout import call_with_timeout, ToolTimeout
from tools.outcome import (
    EvidenceKind,
    SideEffect,
    TimeoutKind,
    ToolStatus,
    retryability_of,
)


class TaskStatus(str, Enum):
    """Authoritative task lifecycle states."""

    CREATED = "CREATED"
    PENDING = "PENDING"
    PLANNING = "PLANNING"
    READY = "READY"
    RUNNING = "RUNNING"
    WAITING = "WAITING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    CANCELLED = "CANCELLED"
    PAUSED = "PAUSED"
    RECOVERING = "RECOVERING"

    @property
    def is_terminal(self) -> bool:
        return self in (
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.UNKNOWN,
            TaskStatus.CANCELLED,
        )


class StepStatus(str, Enum):
    """Step execution status."""

    PENDING = "PENDING"
    WAITING = "WAITING"
    RUNNING = "RUNNING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    SKIPPED = "SKIPPED"
    CANCELLED = "CANCELLED"


TASK_SCHEMA_VERSION = 1
TASK_PLAN_KIND_TYPED = "typed_semantic"
TASK_PLAN_KIND_STRUCTURED = "caller_structured"
TASK_PLAN_STATE_BUILDING = "building"
TASK_PLAN_STATE_READY = "ready"
TASK_PLAN_STATE_CLARIFICATION = "awaiting_clarification"

_TASK_RESULT_REFERENCE = re.compile(r"\$\{([^}]+)\}")
_RESUME_ALL_ACTIVE_LOCK = threading.Lock()


def _dependency_reference_aliases(step: "DurableStep") -> set[str]:
    """Names exposed by TaskRuntime for a declared completed dependency."""
    aliases = {f"step_{step.step_index}", step.step_id}
    if step.name and "." not in step.name:
        aliases.add(step.name)
    return aliases


def _schema_placeholder_value(expected_type: Any) -> Any:
    """A type-correct sentinel used only while validating deferred step results."""
    type_name = str(expected_type).casefold()
    sentinels = {
        "string": "", "str": "", "integer": 0, "int": 0,
        "number": 0.0, "float": 0.0, "boolean": False, "bool": False,
        "object": {}, "dict": {}, "array": [], "list": [], "null": None,
    }
    if type_name not in sentinels:
        raise ValueError(f"unsupported parameter type for dependency result: {expected_type}")
    return sentinels[type_name]


def _arguments_for_schema_preflight(
    arguments: Dict[str, Any], tool: Any, allowed_dependency_aliases: set[str]
) -> Dict[str, Any]:
    """Validate reference provenance, substituting typed sentinels for exact refs.

    Runtime values still pass through ToolExecutor validation immediately before
    execution. This preflight only permits references to declared dependencies.
    """
    declared = getattr(tool, "parameters", ()) or ()
    if isinstance(declared, dict):
        properties = declared.get("properties", declared)
        parameter_types = {
            name: (spec.get("type", "string") if isinstance(spec, dict) else getattr(spec, "type", "string"))
            for name, spec in properties.items()
        }
    else:
        parameter_types = {
            getattr(parameter, "name", str(parameter)): getattr(parameter, "type", "string")
            for parameter in declared
        }

    def validate_references(value: Any) -> Any:
        if isinstance(value, dict):
            return {key: validate_references(item) for key, item in value.items()}
        if isinstance(value, list):
            return [validate_references(item) for item in value]
        if not isinstance(value, str):
            return value

        matches = list(_TASK_RESULT_REFERENCE.finditer(value))
        if "${" in value and not matches:
            raise ValueError("malformed dependency result reference")
        for match in matches:
            token = match.group(1).strip()
            parts = token.split(".")
            if len(parts) < 2 or not parts[0] or any(not part for part in parts[1:]):
                raise ValueError("dependency result reference must name a field")
            if parts[0] not in allowed_dependency_aliases:
                raise ValueError("dependency result reference is not backed by a declared preceding dependency")
        return value

    checked = validate_references(arguments)
    result = dict(checked)
    for key, value in result.items():
        if not isinstance(value, str):
            continue
        match = re.fullmatch(r"\$\{([^}]+)\}", value.strip())
        if match:
            result[key] = _schema_placeholder_value(parameter_types.get(key, "string"))
    return result


@dataclass
class DurableStep:
    step_id: str
    task_id: str
    step_index: int
    name: str
    tool: str
    capability: str = ""
    arguments: Dict[str, Any] = field(default_factory=dict)
    expected_output: Dict[str, Any] = field(default_factory=dict)
    status: str = StepStatus.PENDING.value
    side_effect: str = SideEffect.UNKNOWN.value
    timeout_seconds: float = 30.0
    retry_policy: Dict[str, Any] = field(default_factory=lambda: {"max_attempts": 3, "backoff": 1.0})
    idempotent: bool = False
    depends_on: List[str] = field(default_factory=list)
    success_condition: str = ""
    failure_condition: str = ""
    recovery_strategy: str = ""
    verification_required: bool = False
    attempt: int = 0
    result: Dict[str, Any] = field(default_factory=dict)
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=timestamp_now)
    updated_at: str = field(default_factory=timestamp_now)

    def to_dict(self) -> dict:
        return {
            "step_id": self.step_id,
            "task_id": self.task_id,
            "step_index": self.step_index,
            "name": self.name,
            "tool": self.tool,
            "capability": self.capability,
            "arguments": self.arguments,
            "expected_output": self.expected_output,
            "status": self.status,
            "side_effect": self.side_effect,
            "timeout_seconds": self.timeout_seconds,
            "retry_policy": self.retry_policy,
            "idempotent": self.idempotent,
            "depends_on": self.depends_on,
            "success_condition": self.success_condition,
            "failure_condition": self.failure_condition,
            "recovery_strategy": self.recovery_strategy,
            "verification_required": self.verification_required,
            "attempt": self.attempt,
            "result": self.result,
            "evidence": self.evidence,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


SENSITIVE_ARG_KEYS = {
    "password", "secret", "token", "key", "auth", "credential", "private_key", "access_token"
}


def redact_arguments(args: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministically redact sensitive parameters before persisting or logging."""
    if not isinstance(args, dict):
        return args
    redacted = {}
    for k, v in args.items():
        k_str = str(k).lower()
        if any(s in k_str for s in SENSITIVE_ARG_KEYS):
            redacted[k] = "[REDACTED]"
        elif isinstance(v, dict):
            redacted[k] = redact_arguments(v)
        elif isinstance(v, list):
            redacted[k] = [redact_arguments(item) if isinstance(item, dict) else item for item in v]
        else:
            redacted[k] = v
    return redacted


def compute_invocation_fingerprint(
    task_id: str, step_id: str, tool: str, arguments: Dict[str, Any]
) -> str:
    """
    Computes a deterministic cryptographic SHA-256 fingerprint of the invocation context:
    (task_id, step_id, tool, canonical_arguments_json).
    Ensures that confirmation cannot be reused for a different task, step, tool, or altered arguments.
    """
    if _rust_sync is not None and hasattr(_rust_sync, "canonical_json"):
        try:
            canon = _rust_sync.canonical_json(arguments or {})
            payload = f"{task_id}:{step_id}:{tool}:{canon}".encode("utf-8")
            return hashlib.sha256(payload).hexdigest()
        except Exception:
            pass

    canonical_json = json.dumps(
        arguments or {},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    payload = f"{task_id}:{step_id}:{tool}:{canonical_json}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass
class DurableConfirmation:
    confirmation_id: str
    task_id: str
    step_id: str
    tool: str
    risk: str = "dangerous"
    side_effect: str = "mutating"
    description: str = ""
    arguments: Dict[str, Any] = field(default_factory=dict)
    redacted_arguments: Dict[str, Any] = field(default_factory=dict)
    status: str = "PENDING"  # PENDING, APPROVED, REJECTED, EXPIRED, CONSUMED, INVALIDATED, CANCELLED
    decision: str = ""
    decision_by: str = ""
    decided_at: str = ""
    created_at: str = field(default_factory=timestamp_now)
    expires_at: str = ""
    fingerprint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "confirmation_id": self.confirmation_id,
            "task_id": self.task_id,
            "step_id": self.step_id,
            "tool": self.tool,
            "risk": self.risk,
            "side_effect": self.side_effect,
            "description": self.description,
            "arguments": self.redacted_arguments or redact_arguments(self.arguments),
            "status": self.status,
            "decision": self.decision,
            "decision_by": self.decision_by,
            "decided_at": self.decided_at,
            "created_at": self.created_at,
            "expires_at": self.expires_at,
            "fingerprint": self.fingerprint,
        }


@dataclass
class DurableClarification:
    clarification_id: str
    task_id: str
    goal: str
    questions: List[str] = field(default_factory=list)
    answers: Dict[str, Any] = field(default_factory=dict)
    status: str = "PENDING"  # PENDING, ANSWERED, CANCELLED
    created_at: str = field(default_factory=timestamp_now)
    answered_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "clarification_id": self.clarification_id,
            "task_id": self.task_id,
            "goal": self.goal,
            "questions": self.questions,
            "answers": self.answers,
            "status": self.status,
            "created_at": self.created_at,
            "answered_at": self.answered_at,
        }


def format_task_user_response(task: "DurableTask") -> Dict[str, Any]:
    """
    Produces an authoritative, honest user-facing response grounded strictly in
    task lifecycle status, step execution records, and postcondition evidence.
    Never hallucinates ungrounded success.
    """
    # 1. Check waiting states first
    if task.status == TaskStatus.WAITING.value:
        # Check confirmation
        if task.confirmation and task.confirmation.get("status") == "PENDING":
            tool_name = task.confirmation.get("tool", "action")
            args = task.confirmation.get("arguments", {})
            return {
                "state": "WAITING_FOR_CONFIRMATION",
                "text": f"Action '{tool_name}' requires confirmation before proceeding. Arguments: {args}",
                "verified": False,
                "confirmation_id": task.confirmation.get("confirmation_id"),
                "tool": tool_name,
                "arguments": args,
            }
        # Check clarification
        if task.clarification and task.clarification.get("status") == "PENDING":
            questions = task.clarification.get("questions", [])
            q_str = " ".join(questions) if questions else "Please clarify your request."
            return {
                "state": "WAITING_FOR_CLARIFICATION",
                "text": f"Clarification needed: {q_str}",
                "verified": False,
                "clarification_id": task.clarification.get("clarification_id"),
                "questions": questions,
            }
        # Check synthesis wait
        if task.recovery_state and "SYNTHESIZ" in task.recovery_state:
            cap = task.recovery_state.split(":", 1)[-1] if ":" in task.recovery_state else "missing capability"
            return {
                "state": "WAITING_FOR_SYNTHESIS",
                "text": f"Missing capability '{cap}' detected; synthesizing tool in sandbox.",
                "verified": False,
                "capability": cap,
            }
        return {
            "state": "WAITING",
            "text": f"Task is waiting: {task.last_error or 'Awaiting operator input.'}",
            "verified": False,
        }

    # 2. Check UNKNOWN status (interrupted mutation, timeout on non-idempotent action)
    if task.status == TaskStatus.UNKNOWN.value or any(s.status == StepStatus.UNKNOWN.value for s in task.steps):
        unknown_steps = [s.name for s in task.steps if s.status == StepStatus.UNKNOWN.value]
        step_str = f" in step(s): {', '.join(unknown_steps)}" if unknown_steps else ""
        return {
            "state": "UNKNOWN_UNRESOLVED",
            "text": f"Action was initiated{step_str}, but the final state could not be verified. Outcome remains unresolved.",
            "verified": False,
            "error": task.last_error,
        }

    # 3. Check FAILED status
    if task.status == TaskStatus.FAILED.value:
        last_err = task.last_error or ""
        if "synthesis" in last_err.lower() or task.recovery_state == "SYNTHESIS_FAILED":
            return {
                "state": "SYNTHESIS_FAILED",
                "text": f"Could not safely create the missing capability: {last_err or 'Synthesis policy rejected or failed.'}",
                "verified": False,
                "error": last_err,
            }
        failed_step = next((s for s in task.steps if s.status == StepStatus.FAILED.value), None)
        step_err = failed_step.result.get("error", "") if failed_step and failed_step.result else ""
        err_msg = step_err or last_err or "Step execution failed."
        return {
            "state": "FAILED",
            "text": f"Task failed: {err_msg}",
            "verified": False,
            "error": err_msg,
        }

    # 4. Check CANCELLED status
    if task.status == TaskStatus.CANCELLED.value:
        return {
            "state": "CANCELLED",
            "text": f"Task was cancelled: {task.last_error or 'User requested cancellation.'}",
            "verified": False,
        }

    # 5. Check COMPLETED status
    if task.status == TaskStatus.COMPLETED.value:
        # Collect final output from the last executed step
        final_output = None
        for s in reversed(task.steps):
            if s.status == StepStatus.COMPLETED.value:
                res = s.result or {}
                if "output" in res and res["output"] != "":
                    final_output = res["output"]
                    break
                if "data" in res and res["data"]:
                    final_output = res["data"]
                    break
                if "result" in res and res["result"] != "":
                    final_output = res["result"]
                    break

        # Check evidence across steps
        has_verified_postcondition = False
        all_evidence = []
        for s in task.steps:
            for ev in (s.evidence or []):
                all_evidence.append(ev)
                if ev.get("kind") == EvidenceKind.POSTCONDITION.value or ev.get("kind") == "POSTCONDITION":
                    if ev.get("verified") is True:
                        has_verified_postcondition = True

        # Check if any step was mutating
        has_mutating_steps = any(
            str(s.side_effect).lower() in ("mutating", "non_idempotent", "idempotent")
            for s in task.steps
        )

        out_str = f": {final_output}" if final_output is not None else "."
        if isinstance(final_output, (dict, list)):
            out_str = f": {json.dumps(final_output, ensure_ascii=False)}"

        if has_verified_postcondition or not has_mutating_steps:
            # Verified success (either mutating step verified via postcondition or read-only/computational task completed)
            return {
                "state": "COMPLETED_VERIFIED",
                "text": f"Task completed and verified successfully{out_str}",
                "verified": True,
                "output": final_output,
                "evidence_count": len(all_evidence),
            }
        else:
            # Mutating action completed without independent postcondition verification
            return {
                "state": "COMPLETED_INFERRED",
                "text": f"Task completed based on execution report, but independent postcondition verification was not established{out_str}",
                "verified": False,
                "output": final_output,
                "evidence_count": len(all_evidence),
            }

    # Default for in-progress states (RUNNING, PLANNING, READY, CREATED)
    return {
        "state": task.status,
        "text": f"Task is currently {task.status.lower()}.",
        "verified": False,
    }


@dataclass
class DurableTask:
    task_id: str
    session_id: str
    goal: str
    status: str = TaskStatus.CREATED.value
    plan: Dict[str, Any] = field(default_factory=dict)
    current_step_id: str = ""
    attempt: int = 0
    last_error: str = ""
    recovery_state: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    steps: List[DurableStep] = field(default_factory=list)
    confirmation: Optional[Dict[str, Any]] = None
    clarification: Optional[Dict[str, Any]] = None
    created_at: str = field(default_factory=timestamp_now)
    updated_at: str = field(default_factory=timestamp_now)

    @property
    def user_response(self) -> Dict[str, Any]:
        return format_task_user_response(self)

    def to_dict(self) -> dict:
        d = {
            "task_id": self.task_id,
            "session_id": self.session_id,
            "goal": self.goal,
            "status": self.status,
            "status_detail": self.recovery_state if self.recovery_state else self.status,
            "plan": self.plan,
            "current_step_id": self.current_step_id,
            "attempt": self.attempt,
            "last_error": self.last_error,
            "recovery_state": self.recovery_state,
            "metadata": self.metadata,
            "steps": [s.to_dict() for s in self.steps],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        if self.confirmation is not None:
            d["confirmation"] = self.confirmation
        if self.clarification is not None:
            d["clarification"] = self.clarification
        d["user_response"] = format_task_user_response(self)
        return d


@dataclass
class TaskPlan:
    """Explicit compound task plan or clarification proposal."""
    goal: str
    steps: List[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    status: str = "PLANNED"  # "PLANNED" or "NEEDS_CLARIFICATION"
    questions: List[str] = field(default_factory=list)

    @property
    def needs_clarification(self) -> bool:
        return self.status == "NEEDS_CLARIFICATION"

    def to_dict(self) -> Dict[str, Any]:
        res: Dict[str, Any] = {
            "goal": self.goal,
            "status": self.status,
            "metadata": self.metadata,
        }
        if self.needs_clarification:
            res["questions"] = self.questions
        else:
            res["steps"] = self.steps
        return res


class UnresolvedParameterError(ValueError):
    """Raised when a task step references an unresolved step output or context variable."""
    pass


MAX_PLAN_STEPS = 20
MAX_PLAN_ARGUMENT_BYTES = 64 * 1024
MIN_TIMEOUT_SECONDS = 1.0
MAX_TIMEOUT_SECONDS = 600.0
MIN_MAX_ATTEMPTS = 1
MAX_MAX_ATTEMPTS = 10
MIN_BACKOFF = 0.0
MAX_BACKOFF = 60.0

PROHIBITED_PLAN_TOKENS = (
    "rm -rf",
    "drop table",
    "drop database",
    "format c:",
    "mkfs",
    "__import__",
    "subprocess",
    "os.system",
    "os.popen",
    "eval(",
    "exec(",
    "compile(",
)


class CompoundTaskPlanner:
    """
    Produces explicit executable compound task plans with dependencies,
    timeouts, retry policies, and verification requirements.
    Supports autonomous natural-language plan decomposition via LLM,
    strict deterministic parsing, and safety bounds validation.
    """

    def __init__(self, registry=None):
        self.registry = registry

    @classmethod
    def substitute_parameters(cls, arguments: Any, context: Dict[str, Any]) -> Any:
        """
        Recursively resolves deterministic references like ${step_0.package} or ${step_0.output.field}
        against the execution context.
        Raises UnresolvedParameterError if any referenced step or key is missing.
        """
        import re

        pattern = re.compile(r"\$\{([^}]+)\}")

        def _resolve_token(token: str) -> Any:
            parts = token.strip().split(".")
            if not parts:
                raise UnresolvedParameterError(f"Empty parameter reference: '${{{token}}}'")

            step_key = parts[0]
            if step_key not in context:
                raise UnresolvedParameterError(
                    f"Unresolved step reference '${{{token}}}': step '{step_key}' not found in context"
                )

            curr = context[step_key]
            for part in parts[1:]:
                if isinstance(curr, dict):
                    if part in curr:
                        curr = curr[part]
                    elif part == "result" and "output" in curr:
                        curr = curr["output"]
                    elif part == "output" and "result" in curr:
                        curr = curr["result"]
                    else:
                        raise UnresolvedParameterError(
                            f"Unresolved field '${{{token}}}': key '{part}' not found in {list(curr.keys())}"
                        )
                elif hasattr(curr, part):
                    curr = getattr(curr, part)
                else:
                    raise UnresolvedParameterError(
                        f"Unresolved field '${{{token}}}': cannot access '{part}' on {type(curr).__name__}"
                    )
            return curr

        def _walk(val: Any) -> Any:
            if isinstance(val, dict):
                return {k: _walk(v) for k, v in val.items()}
            elif isinstance(val, list):
                return [_walk(item) for item in val]
            elif isinstance(val, str):
                # Check for exact single token: "${step_0.count}" -> return raw typed value
                m_exact = re.fullmatch(r"\$\{([^}]+)\}", val.strip())
                if m_exact:
                    return _resolve_token(m_exact.group(1))

                # Check for embedded strings: "package=${step_0.pkg}&id=1"
                def _replace(match):
                    res = _resolve_token(match.group(1))
                    return str(res)

                return pattern.sub(_replace, val)
            return val

        return _walk(arguments)

    @classmethod
    def validate_plan(
        cls,
        plan: TaskPlan,
        tools_catalogue: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """
        Validates the compound task plan:
        1. Ensures plan is non-empty and does not exceed MAX_PLAN_STEPS.
        2. Ensures argument payload size does not exceed MAX_PLAN_ARGUMENT_BYTES.
        3. Ensures all step IDs are non-empty, unique, and strings.
        4. Ensures all depends_on IDs refer to known steps in this plan.
        5. Ensures no step depends on itself.
        6. Detects cycles in step dependency DAG via 3-color DFS.
        7. Validates parameter reference syntax and rejects self/forward references.
        8. Enforces timeout, retry policy, and prohibited token bounds.
        """
        import re

        steps = plan.steps if hasattr(plan, "steps") else (plan.get("steps", []) if isinstance(plan, dict) else [])
        if not steps:
            raise ValueError("Plan validation failed: plan cannot be empty")

        if len(steps) > MAX_PLAN_STEPS:
            raise ValueError(
                f"Plan validation failed: plan exceeds maximum step limit of {MAX_PLAN_STEPS} (got {len(steps)})"
            )

        # 1. Check total argument payload size
        total_arg_bytes = 0
        for s in steps:
            args = s.get("arguments", {})
            if not isinstance(args, dict):
                raise ValueError(f"Plan validation failed: step '{s.get('step_id')}' arguments must be a dictionary")
            total_arg_bytes += len(json.dumps(args, ensure_ascii=False))
        if total_arg_bytes > MAX_PLAN_ARGUMENT_BYTES:
            raise ValueError(
                f"Plan validation failed: argument payload size {total_arg_bytes} exceeds limit of {MAX_PLAN_ARGUMENT_BYTES} bytes"
            )

        # 2. Check unique step IDs & build index lookup
        step_ids = set()
        id_to_idx: Dict[str, int] = {}
        name_to_idx: Dict[str, int] = {}
        index_key_to_idx: Dict[str, int] = {}
        adj: Dict[str, List[str]] = {}

        for idx, s in enumerate(steps):
            sid = s.get("step_id")
            if not sid or not isinstance(sid, str) or not sid.strip():
                raise ValueError("Plan validation failed: step is missing 'step_id'")
            sid = sid.strip()
            if sid in step_ids:
                raise ValueError(f"Plan validation failed: duplicate step_id '{sid}'")
            step_ids.add(sid)
            id_to_idx[sid] = idx
            if s.get("name"):
                name_to_idx[s.get("name")] = idx
            index_key_to_idx[f"step_{idx}"] = idx
            adj[sid] = list(s.get("depends_on", []))

        # 3. Check references & self-dependencies
        for sid, deps in adj.items():
            for dep in deps:
                if dep == sid:
                    raise ValueError(f"Plan validation failed: step '{sid}' cannot depend on itself")
                if dep not in step_ids:
                    raise ValueError(f"Plan validation failed: step '{sid}' depends on non-existent step '{dep}'")

        # 4. Cycle detection via 3-color DFS (0=unvisited, 1=visiting, 2=visited)
        state: Dict[str, int] = {sid: 0 for sid in step_ids}

        def _dfs(node: str, path: List[str]) -> None:
            state[node] = 1
            for neighbor in adj.get(node, []):
                if state[neighbor] == 1:
                    cycle_nodes = path + [neighbor]
                    raise ValueError(
                        f"Plan validation failed: cycle detected in task dependencies: {' -> '.join(cycle_nodes)}"
                    )
                if state[neighbor] == 0:
                    _dfs(neighbor, path + [neighbor])
            state[node] = 2

        for sid in step_ids:
            if state[sid] == 0:
                _dfs(sid, [sid])

        # Compute transitive ancestors for each step: ancestors[sid] = set of all steps that sid depends on directly or transitively
        ancestors: Dict[str, Set[str]] = {sid: set() for sid in step_ids}

        def _get_ancestors(node: str) -> Set[str]:
            if ancestors[node]:
                return ancestors[node]
            direct_deps = set(adj.get(node, []))
            res = set(direct_deps)
            for dep in direct_deps:
                res.update(_get_ancestors(dep))
            ancestors[node] = res
            return res

        for sid in step_ids:
            _get_ancestors(sid)

        # 5. Validate parameter template tokens, forward references, self-references, and dependency ancestry
        pattern = re.compile(r"\$\{([^}]+)\}")
        for idx, s in enumerate(steps):
            sid = s.get("step_id")

            def _check_args(val: Any):
                if isinstance(val, dict):
                    for v in val.values():
                        _check_args(v)
                elif isinstance(val, list):
                    for item in val:
                        _check_args(item)
                elif isinstance(val, str):
                    for match in pattern.finditer(val):
                        token = match.group(1).strip()
                        if not token or " " in token:
                            raise ValueError(f"Plan validation failed: malformed parameter template '${{{token}}}'")

                        parts = token.split(".")
                        if len(parts) < 2:
                            raise ValueError(
                                f"Plan validation failed: parameter reference '${{{token}}}' in step '{sid}' must specify a field (e.g. '${{{parts[0]}.output}}')"
                            )
                        ref_target = parts[0]
                        for field_part in parts[1:]:
                            if not field_part or not re.match(r"^[a-zA-Z0-9_]+$", field_part):
                                raise ValueError(
                                    f"Plan validation failed: invalid field identifier '{field_part}' in parameter reference '${{{token}}}' in step '{sid}'"
                                )

                        target_idx = id_to_idx.get(ref_target)
                        target_sid = ref_target if ref_target in id_to_idx else None
                        if target_idx is None:
                            target_idx = name_to_idx.get(ref_target)
                            if target_idx is not None:
                                target_sid = steps[target_idx].get("step_id")
                        if target_idx is None:
                            target_idx = index_key_to_idx.get(ref_target)
                            if target_idx is not None:
                                target_sid = steps[target_idx].get("step_id")

                        if target_idx is None or target_sid is None:
                            raise ValueError(
                                f"Plan validation failed: parameter reference '${{{token}}}' in step '{sid}' references non-existent step '{ref_target}'"
                            )
                        if target_idx == idx:
                            raise ValueError(
                                f"Plan validation failed: self-referential parameter reference '${{{token}}}' in step '{sid}'"
                            )
                        if target_idx > idx:
                            raise ValueError(
                                f"Plan validation failed: forward parameter reference '${{{token}}}' in step '{sid}' references future step '{ref_target}'"
                            )

                        if target_sid not in ancestors.get(sid, set()):
                            raise ValueError(
                                f"Plan validation failed: step '{sid}' references '${{{token}}}' from step '{target_sid}' but does not declare a dependency on it in depends_on"
                            )

            _check_args(s.get("arguments", {}))

        # 6. Validate timeouts, retry policies, and safety checks
        for s in steps:
            sid = s.get("step_id")
            if "timeout_seconds" in s and s["timeout_seconds"] is not None:
                try:
                    t_sec = float(s["timeout_seconds"])
                except (TypeError, ValueError):
                    raise ValueError(f"Plan validation failed: step '{sid}' timeout_seconds must be numeric")
                if t_sec < MIN_TIMEOUT_SECONDS or t_sec > MAX_TIMEOUT_SECONDS:
                    raise ValueError(
                        f"Plan validation failed: step '{sid}' timeout_seconds {t_sec}s out of bounds [{MIN_TIMEOUT_SECONDS}, {MAX_TIMEOUT_SECONDS}]"
                    )

            if "retry_policy" in s and isinstance(s["retry_policy"], dict):
                rp = s["retry_policy"]
                if "max_attempts" in rp:
                    try:
                        ma = int(rp["max_attempts"])
                    except (TypeError, ValueError):
                        raise ValueError(f"Plan validation failed: step '{sid}' retry max_attempts must be an integer")
                    if ma < MIN_MAX_ATTEMPTS or ma > MAX_MAX_ATTEMPTS:
                        raise ValueError(
                            f"Plan validation failed: step '{sid}' retry max_attempts {ma} out of bounds [{MIN_MAX_ATTEMPTS}, {MAX_MAX_ATTEMPTS}]"
                        )
                if "backoff" in rp:
                    try:
                        bo = float(rp["backoff"])
                    except (TypeError, ValueError):
                        raise ValueError(f"Plan validation failed: step '{sid}' retry backoff must be numeric")
                    if bo < MIN_BACKOFF or bo > MAX_BACKOFF:
                        raise ValueError(
                            f"Plan validation failed: step '{sid}' retry backoff {bo}s out of bounds [{MIN_BACKOFF}, {MAX_BACKOFF}]"
                        )

            cap = str(s.get("capability") or "").strip()
            tool_name = str(s.get("tool") or "").strip()
            corpus = f"{cap} {tool_name} {json.dumps(s.get('arguments', {}))}".lower()
            for bad_tok in PROHIBITED_PLAN_TOKENS:
                if bad_tok in corpus:
                    raise ValueError(
                        f"Plan validation failed: prohibited safety token '{bad_tok}' detected in step '{sid}'"
                    )

            if cap and not re.match(r"^[a-zA-Z0-9_.-]+$", cap):
                raise ValueError(f"Plan validation failed: invalid capability format '{cap}' in step '{sid}'")

        # 7. Tool Schema Grounding & Parameter Validation (Slice 1 & Slice 4)
        if tools_catalogue:
            cat_by_name = {t.get("name"): t for t in tools_catalogue if t.get("name")}
            for s in steps:
                sid = s.get("step_id")
                tool_name = s.get("tool")
                if tool_name and tool_name in cat_by_name:
                    tool_info = cat_by_name[tool_name]
                    params_schema = tool_info.get("parameters", {})
                    properties = {}
                    required = []
                    if isinstance(params_schema, dict):
                        if "properties" in params_schema and isinstance(params_schema["properties"], dict):
                            properties = params_schema["properties"]
                            required = params_schema.get("required", [])
                        elif "type" not in params_schema:
                            properties = params_schema
                    args = s.get("arguments", {})

                    # A. Required parameters check
                    for req in required:
                        if req not in args:
                            raise ValueError(
                                f"Plan validation failed: step '{sid}' using tool '{tool_name}' "
                                f"is missing required parameter '{req}'"
                            )

                    # B. Unknown parameters check (if schema specifies closed properties)
                    if properties:
                        for arg_key in args:
                            if arg_key not in properties:
                                raise ValueError(
                                    f"Plan validation failed: step '{sid}' using tool '{tool_name}' "
                                    f"passed unknown parameter '{arg_key}'"
                                )

                    # C. Primitive type validation (skip dynamic parameter references ${...})
                    for arg_key, arg_val in args.items():
                        if isinstance(arg_val, str) and "${" in arg_val:
                            continue  # Dynamic parameter reference evaluated at runtime
                        expected_type = properties.get(arg_key, {}).get("type")
                        if not expected_type:
                            continue
                        if expected_type == "string" and not isinstance(arg_val, str):
                            raise ValueError(
                                f"Plan validation failed: step '{sid}' parameter '{arg_key}' "
                                f"must be string, got {type(arg_val).__name__}"
                            )
                        elif expected_type == "integer":
                            if not isinstance(arg_val, int) or isinstance(arg_val, bool):
                                raise ValueError(
                                    f"Plan validation failed: step '{sid}' parameter '{arg_key}' "
                                    f"must be integer, got {type(arg_val).__name__}"
                                )
                        elif expected_type == "number":
                            if not isinstance(arg_val, (int, float)) or isinstance(arg_val, bool):
                                raise ValueError(
                                    f"Plan validation failed: step '{sid}' parameter '{arg_key}' "
                                    f"must be numeric, got {type(arg_val).__name__}"
                                )
                        elif expected_type == "boolean" and not isinstance(arg_val, bool):
                            raise ValueError(
                                f"Plan validation failed: step '{sid}' parameter '{arg_key}' "
                                f"must be boolean, got {type(arg_val).__name__}"
                            )
                        elif expected_type == "array" and not isinstance(arg_val, list):
                            raise ValueError(
                                f"Plan validation failed: step '{sid}' parameter '{arg_key}' "
                                f"must be list/array, got {type(arg_val).__name__}"
                            )
                        elif expected_type == "object" and not isinstance(arg_val, dict):
                            raise ValueError(
                                f"Plan validation failed: step '{sid}' parameter '{arg_key}' "
                                f"must be dict/object, got {type(arg_val).__name__}"
                            )

                    # D. Authoritative side_effect and risk preservation (Slice 4)
                    auth_side_effect = tool_info.get("side_effect")
                    if auth_side_effect and auth_side_effect.lower() in ("mutating", "dangerous"):
                        if s.get("side_effect", "").lower() in ("read_only", "none"):
                            raise ValueError(
                                f"Plan validation failed: step '{sid}' tool '{tool_name}' has authoritative "
                                f"side_effect '{auth_side_effect}', but step marked side_effect='{s.get('side_effect')}'. "
                                f"Planner cannot downgrade tool risk or side-effects."
                            )

        return True

    @classmethod
    def validate_grounding(
        cls,
        plan: TaskPlan,
        goal: str = "",
        tools_catalogue: Optional[List[Dict[str, Any]]] = None,
    ) -> bool:
        """
        Deterministic semantic grounding validation.
        Enforces producer -> consumer dataflow:
        1. Dangling dependency on pure computational producer: If Step B depends on Step A,
           and Step A is a READ_ONLY or computational producer, Step B must consume
           Step A's output via at least one parameter reference (${Step_A...}).
        2. Chained operation on result: If the user goal explicitly requests
           operating on a result ("the result", "that result", "the output",
           "then <action> it", etc.) or Step B's name/tool explicitly denotes
           operating on a result, Step B must not consume unrelated literal values
           in place of a parameter reference to the producer step.
        """
        import re

        steps = plan.steps if hasattr(plan, "steps") else (plan.get("steps", []) if isinstance(plan, dict) else [])
        if not steps or len(steps) < 2:
            return True

        clean_goal = (goal or (plan.goal if hasattr(plan, "goal") else "")).strip().lower()

        # Build maps for step resolution
        step_map = {s.get("step_id"): s for s in steps}
        id_to_idx = {s.get("step_id"): i for i, s in enumerate(steps)}

        # Helper: extract all referenced step IDs in a step's arguments
        pattern = re.compile(r"\$\{([^}]+)\}")

        def _get_step_refs(step_args: Any) -> Set[str]:
            refs = set()
            def _scan(val: Any):
                if isinstance(val, dict):
                    for v in val.values():
                        _scan(v)
                elif isinstance(val, list):
                    for item in val:
                        _scan(item)
                elif isinstance(val, str):
                    for m in pattern.finditer(val):
                        tok = m.group(1).strip()
                        ref_tgt = tok.split(".")[0]
                        if ref_tgt in step_map:
                            refs.add(ref_tgt)
                        elif ref_tgt.startswith("step_"):
                            try:
                                o_idx = int(ref_tgt.split("_")[1])
                                if o_idx < len(steps):
                                    refs.add(steps[o_idx].get("step_id"))
                            except (ValueError, IndexError):
                                pass
                        else:
                            for s in steps:
                                if s.get("name") == ref_tgt:
                                    refs.add(s.get("step_id"))
                                    break
            _scan(step_args)
            return refs

        step_refs: Dict[str, Set[str]] = {
            s.get("step_id"): _get_step_refs(s.get("arguments", {})) for s in steps
        }

        # Condition 1: Check if the goal explicitly requests result chaining
        has_result_chaining = bool(re.search(
            r"\b(then|after\s+that|and)\s+.*?\b(result|output|that|it)\b|\b(the|that|its)\s+(result|output)\b",
            clean_goal,
            re.IGNORECASE,
        ))

        # Check for ungrounded consumer steps
        for idx in range(1, len(steps)):
            s = steps[idx]
            sid = s.get("step_id")
            s_name = str(s.get("name", "")).lower()
            s_tool = str(s.get("tool", "")).lower()
            deps = s.get("depends_on", [])
            refs = step_refs.get(sid, set())

            # Does this step's name or tool explicitly denote operating on a result?
            name_indicates_result = any(kw in s_name for kw in ("result", "output")) or "result" in s_tool

            # Is this step a mathematical / calculation operation depending on an upstream calculation?
            is_math_chain = False
            for dep in deps:
                dep_step = step_map.get(dep)
                if dep_step:
                    dep_tool = str(dep_step.get("tool", "")).lower()
                    dep_cap = str(dep_step.get("capability", "")).lower()
                    if ("math" in dep_tool or "math" in dep_cap) and (
                        "math" in s_tool or "square" in s_name or "calc" in s_name or "math" in s_name
                    ):
                        is_math_chain = True

            # If the goal chains results, or the step denotes operating on a result,
            # or it's a chained mathematical computation where step B depends on step A:
            if has_result_chaining or name_indicates_result or is_math_chain:
                if len(refs) == 0:
                    prev_id = deps[0] if deps else steps[idx - 1].get("step_id")
                    raise ValueError(
                        f"Plan grounding failed: step '{sid}' ('{s.get('name')}') is expected to operate on the output "
                        f"of preceding step '{prev_id}', but contains no parameter reference '${{{prev_id}.output}}' in its arguments"
                    )

        return True

    @classmethod
    def parse_plan_response(cls, raw_text: str) -> Dict[str, Any]:
        """
        Deterministically parses and extracts a structured task plan JSON from LLM output.
        Handles pure JSON, fenced markdown (```json ... ```), and outer bracket extraction.
        Never uses eval/exec/compile.
        Raises ValueError if the output cannot be parsed or lacks required fields.
        """
        import re

        if not raw_text or not isinstance(raw_text, str) or not raw_text.strip():
            raise ValueError("Planner response is empty")

        text = raw_text.strip()
        data = None

        # 1. Try pure JSON parse
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                data = parsed
        except json.JSONDecodeError:
            pass

        # 2. Try markdown fenced block
        if data is None:
            m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
            if m:
                try:
                    parsed = json.loads(m.group(1))
                    if isinstance(parsed, dict):
                        data = parsed
                except json.JSONDecodeError:
                    pass

        # 3. Try finding outer braces
        if data is None:
            first_brace = text.find("{")
            last_brace = text.rfind("}")
            if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
                try:
                    parsed = json.loads(text[first_brace : last_brace + 1])
                    if isinstance(parsed, dict):
                        data = parsed
                except json.JSONDecodeError:
                    pass

        if data is None:
            raise ValueError("Failed to parse plan JSON from model response")

        if not isinstance(data, dict):
            raise ValueError("Plan root must be a JSON object")

        status = str(data.get("status") or "PLANNED").strip().upper()
        if status == "NEEDS_CLARIFICATION":
            questions_raw = data.get("questions")
            if not isinstance(questions_raw, list) or not questions_raw:
                raise ValueError("Clarification response must contain a non-empty 'questions' list")
            if len(questions_raw) > 5:
                raise ValueError(f"Clarification response contains too many questions ({len(questions_raw)} > 5)")
            questions = []
            for i, q in enumerate(questions_raw):
                if not isinstance(q, str) or not q.strip():
                    raise ValueError(f"Clarification question at index {i} must be a non-empty string")
                if len(q.strip()) > 500:
                    raise ValueError(f"Clarification question at index {i} exceeds 500 characters")
                questions.append(q.strip())
            return {
                "status": "NEEDS_CLARIFICATION",
                "goal": str(data.get("goal", "")),
                "questions": questions,
                "metadata": data.get("metadata", {}) if isinstance(data.get("metadata"), dict) else {},
            }

        if status != "PLANNED":
            raise ValueError(f"Unknown plan status '{status}' (must be 'PLANNED' or 'NEEDS_CLARIFICATION')")

        steps_raw = data.get("steps")
        if steps_raw is None or not isinstance(steps_raw, list):
            raise ValueError("Plan must contain a 'steps' list")

        if len(steps_raw) == 0:
            raise ValueError("Plan must contain at least one step")

        normalized_steps = []
        for idx, s in enumerate(steps_raw):
            if not isinstance(s, dict):
                raise ValueError(f"Step at index {idx} must be a dictionary")

            sid = str(s.get("step_id") or f"step_{idx}").strip()
            name = str(s.get("name") or s.get("tool") or s.get("tool_name") or f"step_{idx + 1}").strip()
            tool = str(s.get("tool") or s.get("tool_name") or "").strip()
            capability = str(s.get("capability") or "").strip()

            if capability and not re.match(r"^[a-zA-Z0-9_.-]+$", capability):
                capability = re.sub(r"[^a-zA-Z0-9_.-]+", "_", capability).strip("_")

            if not tool and capability:
                tool = capability.replace(".", "_").replace("-", "_").lower()
            elif not capability and tool:
                capability = f"custom.{tool}"

            if not tool and not capability:
                raise ValueError(f"Step '{sid}' must specify either 'tool' or 'capability'")

            args = s.get("arguments") if s.get("arguments") is not None else s.get("args", {})
            if not isinstance(args, dict):
                raise ValueError(f"Step '{sid}' arguments must be a dictionary")

            deps = s.get("depends_on", [])
            if not isinstance(deps, list):
                raise ValueError(f"Step '{sid}' depends_on must be a list")

            normalized_steps.append({
                "step_id": sid,
                "name": name,
                "tool": tool,
                "capability": capability,
                "arguments": args,
                "expected_output": s.get("expected_output", {}) if isinstance(s.get("expected_output"), dict) else {},
                "side_effect": str(s.get("side_effect") or SideEffect.UNKNOWN.value),
                "timeout_seconds": float(s.get("timeout_seconds", 30.0)),
                "retry_policy": s.get("retry_policy") if isinstance(s.get("retry_policy"), dict) else {"max_attempts": 3, "backoff": 1.0},
                "idempotent": bool(s.get("idempotent", False)),
                "depends_on": [str(d).strip() for d in deps if str(d).strip()],
                "success_condition": str(s.get("success_condition") or ""),
                "failure_condition": str(s.get("failure_condition") or ""),
                "recovery_strategy": str(s.get("recovery_strategy") or ""),
                "verification_required": bool(s.get("verification_required", False)),
            })

        return {
            "goal": str(data.get("goal", "")),
            "steps": normalized_steps,
            "metadata": data.get("metadata", {}) if isinstance(data.get("metadata"), dict) else {},
        }

    @classmethod
    def format_tool_catalogue(cls, tools_catalogue: Optional[List[Dict[str, Any]]]) -> str:
        """Formats tools catalogue with parameter schemas, risk, and side-effects for planner prompt."""
        if not tools_catalogue:
            return "No specific pre-registered tools provided."
        cat_lines = []
        for t in tools_catalogue:
            name = t.get("name", "")
            cap = t.get("capability", "")
            desc = t.get("description", "")
            risk = t.get("risk", "")
            side_effect = t.get("side_effect", "")
            verification_supported = t.get("verification_supported", False)
            params = t.get("parameters", {})

            props = {}
            req = []
            if isinstance(params, dict):
                if "properties" in params and isinstance(params["properties"], dict):
                    props = params["properties"]
                    req = params.get("required", [])
                elif "type" not in params:
                    props = params

            param_descs = []
            for p_name, p_info in props.items():
                p_type = p_info.get("type", "any") if isinstance(p_info, dict) else "any"
                is_req = "required" if p_name in req else "optional"
                p_desc = p_info.get("description", "") if isinstance(p_info, dict) else ""
                p_str = f"{p_name} ({p_type}, {is_req})"
                if p_desc:
                    p_str += f": {p_desc}"
                param_descs.append(p_str)

            meta_parts = []
            if cap:
                meta_parts.append(f"capability: '{cap}'")
            if risk:
                meta_parts.append(f"risk: {risk}")
            if side_effect:
                meta_parts.append(f"side_effect: {side_effect}")
            if verification_supported:
                meta_parts.append("supports_verification: true")
            meta_str = f" ({', '.join(meta_parts)})" if meta_parts else ""

            line = f"- Tool '{name}'{meta_str}: {desc}"
            if param_descs:
                line += f"\n  Parameters: {'; '.join(param_descs)}"
            cat_lines.append(line)
        return "\n".join(cat_lines)

    def build_plan_prompt(
        self, goal: str, tools_catalogue: Optional[List[Dict[str, Any]]] = None
    ) -> str:
        """
        Builds the prompt instructing the LLM to decompose a natural-language goal.
        """
        tools_str = self.format_tool_catalogue(tools_catalogue)

        return f"""You are an autonomous compound task planner for AURA 2.0.
Your mission is to decompose the user's high-level goal into a deterministic, multi-step execution plan, or request clarification if the goal is ambiguous.

USER GOAL:
{goal}

AVAILABLE CAPABILITIES / TOOLS IN INVENTORY:
{tools_str}

CRITICAL RULES:
1. Return ONLY a valid JSON object matching the JSON schema below. No conversational prose or reasoning outside the JSON.
2. AMBIGUOUS GOALS: If the user request is ambiguous, underspecified, or missing critical targets (e.g. 'Open the app' without naming the app, 'Send message' without recipient, 'Delete files' without target path), you MUST NOT guess or hallucinate targets. Instead, return a clarification request:
{{
  "status": "NEEDS_CLARIFICATION",
  "questions": [
    "Which application would you like me to open?"
  ]
}}
3. If the goal is clear, return a plan with status "PLANNED":
   - Use existing tools from the inventory whenever suitable. Use exact tool names and exact parameter names.
   - Respect required parameters and parameter types. Do NOT invent parameter names.
   - If a required capability does NOT exist in the inventory, you may propose a clean, domain-specific capability identifier (e.g. "math.fibonacci"). The system will autonomously synthesize missing capabilities at runtime.
4. Parameter Propagation: If a step depends on the output of an earlier step, use deterministic parameter reference templates:
   - Exact typed substitution: "${{step_0.output}}" or "${{step_0.field_name}}"
   - String interpolation: "path=${{step_0.filepath}}"
5. FORWARD REFERENCES ARE STRICTLY FORBIDDEN: A step can only reference steps that precede it.
6. Cyclical dependencies and self-dependencies are strictly forbidden.
7. Maximum allowable steps is {MAX_PLAN_STEPS}. Keep the plan concise and direct.
8. Loops, conditionals (if/else), and dynamic branches are NOT supported. Produce a finite static step DAG.
9. Side-effects and Risk: You are proposing a plan, not authorizing execution. You cannot mark a mutating or dangerous tool as READ_ONLY.
10. Verification: When the user goal explicitly requests verification (e.g. 'confirm', 'verify', 'check that it...'), you MUST set "verification_required": true on the relevant step or include a verification step.

PLAN JSON SCHEMA:
{{
  "status": "PLANNED",
  "goal": "{goal}",
  "steps": [
    {{
      "step_id": "step_0",
      "name": "descriptive_name",
      "tool": "tool_name",
      "capability": "capability_name",
      "arguments": {{}},
      "depends_on": [],
      "timeout_seconds": 30.0,
      "retry_policy": {{"max_attempts": 3, "backoff": 1.0}},
      "idempotent": false,
      "side_effect": "READ_ONLY",
      "verification_required": false
    }}
  ]
}}
"""

    def build_repair_prompt(
        self,
        goal: str,
        rejected_plan: Dict[str, Any],
        failure_reason: str,
        tools_catalogue: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """
        Builds a targeted repair prompt requesting a corrected plan.
        Includes original user goal, the rejected plan JSON, and the exact deterministic failure reason.
        """
        tools_str = self.format_tool_catalogue(tools_catalogue)
        plan_str = json.dumps(rejected_plan, indent=2, ensure_ascii=False)

        return f"""You are an autonomous compound task planner for AURA 2.0.
Your previously proposed execution plan was REJECTED by deterministic validation.

ORIGINAL USER GOAL:
{goal}

AVAILABLE CAPABILITIES / TOOLS IN INVENTORY:
{tools_str}

REJECTED PLAN:
{plan_str}

DETERMINISTIC VALIDATION / GROUNDING ERROR:
{failure_reason}

REPAIR INSTRUCTIONS:
1. Fix the identified error while strictly preserving the user's intended computation:
   - If a step consumes the result of a previous step, you MUST use parameter references (e.g. "${{step_0.output}}") in its arguments.
   - Do NOT pass literal values when the user goal requires operating on the result of an earlier step.
   - Any step referencing "${{step_X.output}}" MUST explicitly include "step_X" in its "depends_on" list.
   - Do NOT reference steps that are not in "depends_on".
   - Ensure all arguments use exact parameter names and types from the tool inventory. Do not pass unknown parameters.
   - Ensure all required parameters are provided.
   - If the request is fundamentally ambiguous and lacks required targets, return a NEEDS_CLARIFICATION response.
2. Return ONLY a valid JSON object matching the JSON schema. No conversational text or markdown explanation outside the JSON.

PLAN JSON SCHEMA:
{{
  "status": "PLANNED",
  "goal": "{goal}",
  "steps": [
    {{
      "step_id": "step_0",
      "name": "descriptive_name",
      "tool": "tool_name",
      "capability": "capability_name",
      "arguments": {{}},
      "depends_on": [],
      "timeout_seconds": 30.0,
      "retry_policy": {{"max_attempts": 3, "backoff": 1.0}},
      "idempotent": false,
      "side_effect": "READ_ONLY",
      "verification_required": false
    }}
  ]
}}
"""

    def plan_from_goal(
        self,
        goal: str,
        llm: Any,
        tools_catalogue: Optional[List[Dict[str, Any]]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> TaskPlan:
        """
        Decomposes a natural language goal into a validated TaskPlan using an LLM.
        Includes deterministic structural validation, semantic grounding validation,
        and bounded plan repair (up to 2 repair attempts).
        Raises ValueError if planning, parsing, or validation fails after repairs.
        """
        clean_goal = (goal or "").strip()
        if not clean_goal:
            raise ValueError("Cannot plan for an empty goal")

        max_repairs = 2
        last_error = ""
        rejected_plan: Dict[str, Any] = {}

        for attempt in range(max_repairs + 1):
            if attempt == 0:
                prompt = self.build_plan_prompt(clean_goal, tools_catalogue)
            else:
                logger.info(
                    "Retrying plan generation (attempt %d/%d) after validation error: %s",
                    attempt,
                    max_repairs,
                    last_error,
                )
                prompt = self.build_repair_prompt(
                    goal=clean_goal,
                    rejected_plan=rejected_plan,
                    failure_reason=last_error,
                    tools_catalogue=tools_catalogue,
                )

            try:
                raw_response = llm.generate(prompt)
            except Exception as llm_err:
                raise ValueError(f"Planning failed: LLM generation error: {llm_err}") from llm_err

            try:
                parsed = self.parse_plan_response(raw_response)
            except ValueError as parse_err:
                last_error = f"JSON parsing failed: {parse_err}"
                rejected_plan = {"raw_output": raw_response[:500]}
                continue

            # Handle clarification response directly
            if parsed.get("status") == "NEEDS_CLARIFICATION":
                return TaskPlan(
                    goal=clean_goal,
                    steps=[],
                    metadata=metadata or parsed.get("metadata", {}),
                    status="NEEDS_CLARIFICATION",
                    questions=parsed.get("questions", []),
                )

            raw_steps = parsed.get("steps", [])
            candidate_plan = TaskPlan(
                goal=clean_goal,
                steps=raw_steps,
                metadata=metadata or parsed.get("metadata", {}),
                status="PLANNED",
            )

            # 1. Structural and parameter schema validation on plan-local IDs (step_0, step_1, ...)
            try:
                self.validate_plan(candidate_plan, tools_catalogue=tools_catalogue)
            except ValueError as val_err:
                last_error = str(val_err)
                rejected_plan = parsed
                continue

            # 2. Semantic grounding validation
            try:
                self.validate_grounding(candidate_plan, clean_goal, tools_catalogue)
            except ValueError as ground_err:
                last_error = str(ground_err)
                rejected_plan = parsed
                continue

            # Both structural and grounding validation passed!
            # Remap plan-local step IDs (step_0, step_1, ...) to globally unique IDs.
            id_remap: Dict[str, str] = {}
            for idx, s in enumerate(raw_steps):
                local_id = s.get("step_id", f"step_{idx}")
                id_remap[local_id] = new_step_id()

            def _remap_refs(val: Any) -> Any:
                """Recursively remap ${old_id.x} -> ${new_id.x} in argument values."""
                if isinstance(val, str):
                    for old, new in id_remap.items():
                        val = val.replace(f"${{{old}.", f"${{{new}.")
                    return val
                if isinstance(val, dict):
                    return {k: _remap_refs(v) for k, v in val.items()}
                if isinstance(val, list):
                    return [_remap_refs(item) for item in val]
                return val

            for idx, s in enumerate(raw_steps):
                local_id = s.get("step_id", f"step_{idx}")
                s["step_id"] = id_remap[local_id]
                s["depends_on"] = [id_remap.get(d, d) for d in (s.get("depends_on") or [])]
                if "arguments" in s:
                    s["arguments"] = _remap_refs(s["arguments"])

            final_plan = TaskPlan(
                goal=clean_goal,
                steps=raw_steps,
                metadata=candidate_plan.metadata,
                status="PLANNED",
            )

            # Final validation on remapped IDs to ensure integrity after remapping
            self.validate_plan(final_plan, tools_catalogue=tools_catalogue)
            return final_plan

        raise ValueError(
            f"Planning failed: plan rejected after {max_repairs} repair attempts. Last error: {last_error}"
        )

    def plan_sequence(
        self,
        goal: str,
        step_definitions: List[Dict[str, Any]],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> TaskPlan:
        """
        Builds a structured plan ensuring explicit step IDs, dependencies, and policies.
        Validates the generated DAG for cycle-freedom and reference integrity.
        """
        planned_steps = []
        for idx, s in enumerate(step_definitions):
            step_id = s.get("step_id") or new_step_id()
            depends_on = s.get("depends_on", [])
            if idx > 0 and not depends_on and s.get("sequential", True):
                depends_on = [planned_steps[idx - 1]["step_id"]]

            planned_steps.append({
                "step_id": step_id,
                "name": s.get("name", f"step_{idx + 1}"),
                "tool": s.get("tool", ""),
                "capability": s.get("capability", ""),
                "arguments": s.get("arguments", {}),
                "expected_output": s.get("expected_output", {}),
                "side_effect": s.get("side_effect", SideEffect.UNKNOWN.value),
                "timeout_seconds": float(s.get("timeout_seconds", 30.0)),
                "retry_policy": s.get("retry_policy", {"max_attempts": 3, "backoff": 1.0}),
                "idempotent": bool(s.get("idempotent", False)),
                "depends_on": depends_on,
                "success_condition": s.get("success_condition", ""),
                "failure_condition": s.get("failure_condition", ""),
                "recovery_strategy": s.get("recovery_strategy", ""),
                "verification_required": bool(s.get("verification_required", False)),
            })

        plan = TaskPlan(goal=goal, steps=planned_steps, metadata=metadata or {})
        self.validate_plan(plan)
        return plan


@dataclass
class TaskWorker:
    task_id: str
    thread: threading.Thread
    start_time: float = field(default_factory=time.time)
    error: Optional[str] = None


class TaskWorkerManager:
    """
    Manages active task execution workers and provides a top-level exception guard.
    Prevents thread leakage, tracks worker lifecycle, and records thread panics
    to SQLite to guarantee task state transitions out of RUNNING on crash.
    """

    def __init__(self, runtime: "TaskRuntime"):
        self.runtime = runtime
        self._workers: Dict[str, TaskWorker] = {}
        self._lock = threading.RLock()

    def submit(
        self,
        task_id: str,
        executor: ToolExecutor,
        interactive: Optional[bool] = None,
    ) -> threading.Thread:
        with self._lock:
            if task_id in self._workers and self._workers[task_id].thread.is_alive():
                logger.warning("Task %s worker is already running", task_id)
                return self._workers[task_id].thread

            def _guarded_worker():
                try:
                    self.runtime.execute_compound_task(task_id, executor, interactive=interactive)
                except Exception as ex:
                    import traceback
                    tb = traceback.format_exc()
                    logger.error("Unhandled exception in task worker %s:\n%s", task_id, tb)
                    with self._lock:
                        if task_id in self._workers:
                            self._workers[task_id].error = str(ex)
                    try:
                        self.runtime._record_worker_panic(task_id, str(ex))
                        snapshot = self.runtime.get_task(task_id)
                        panic_status = snapshot.status if snapshot else TaskStatus.FAILED.value
                        self.runtime._emit_task_event(
                            task_id, f"TASK_{panic_status}", status=panic_status,
                            detail=f"Worker panic: {ex}",
                        )
                    except Exception as db_err:
                        logger.critical("Failed to record worker panic to database for task %s: %s", task_id, db_err)
                finally:
                    with self._lock:
                        self._workers.pop(task_id, None)

            t = threading.Thread(
                target=_guarded_worker,
                name=f"task_worker_{task_id}",
                daemon=True,
            )
            self._workers[task_id] = TaskWorker(task_id=task_id, thread=t)
            t.start()
            return t

    def is_running(self, task_id: str) -> bool:
        with self._lock:
            worker = self._workers.get(task_id)
            return bool(worker and worker.thread.is_alive())

    def wait_for_task(self, task_id: str, timeout: float = 5.0) -> bool:
        with self._lock:
            worker = self._workers.get(task_id)
        if not worker:
            return True
        worker.thread.join(timeout=timeout)
        return not worker.thread.is_alive()

    def get_running_tasks(self) -> List[str]:
        with self._lock:
            return [tid for tid, w in self._workers.items() if w.thread.is_alive()]

    def stop_worker(self, task_id: str) -> bool:
        return self.runtime.cancel_task(task_id, reason="Worker stopped by manager")


class TaskRuntime:
    """
    Manages durable tasks and compound execution backed by SQLite.
    Survives HTTP/WebSocket disconnects, server restarts, and process crashes.
    """

    def __init__(
        self,
        session_factory=None,
        bus=None,
        synthesis_engine=None,
        synthesis_policy=None,
        gap_engine=None,
        interactive_confirmation: bool = False,
    ):
        self._session_factory = session_factory or SessionLocal
        self.bus = bus
        self.planner = CompoundTaskPlanner()
        self.workers = TaskWorkerManager(self)
        self.synthesis_engine = synthesis_engine
        self.synthesis_policy = synthesis_policy
        self.gap_engine = gap_engine
        self.interactive_confirmation = interactive_confirmation
        self._execution_lock = threading.RLock()
        self._active_executions = set()
        self._allow_missing_tool_synthesis = ContextVar(
            f"task_runtime_{id(self)}_allow_missing_tool_synthesis", default=False
        )
        init_task_tables(bind=getattr(self._session_factory, "kw", {}).get("bind"))

    def _record_worker_panic(self, task_id: str, error: str) -> None:
        """Persist panic uncertainty without overwriting cancellation/completion."""
        with db_lock:
            with self._session_factory() as session:
                task = session.get(DurableTaskRecord, task_id)
                if task is None or task.status in {TaskStatus.COMPLETED.value, TaskStatus.FAILED.value, TaskStatus.UNKNOWN.value}:
                    return
                interrupted = session.query(DurableStepRecord).filter(
                    DurableStepRecord.task_id == task_id,
                    DurableStepRecord.status.in_({StepStatus.RUNNING.value, StepStatus.VERIFYING.value}),
                ).all()
                for step in interrupted:
                    step.status = StepStatus.UNKNOWN.value
                    step.result_json = json.dumps({"ok": False, "status": ToolStatus.UNKNOWN.value,
                                                   "error_code": "WORKER_PANIC", "error": "Worker interrupted during dispatch or verification"})
                    step.updated_at = timestamp_now()
                if task.status != TaskStatus.CANCELLED.value:
                    task.status = TaskStatus.UNKNOWN.value if interrupted else TaskStatus.FAILED.value
                    task.last_error = f"Worker panic: {error}"
                    task.recovery_state = "PANIC_REQUIRES_RECONCILIATION" if interrupted else "PANIC_RECOVERING"
                    task.updated_at = timestamp_now()
                session.commit()

    def _emit_task_event(
        self,
        task_id: str,
        event_type: Any,
        step_id: str = "",
        status: str = "",
        detail: str = "",
        **extra: Any,
    ) -> None:
        if self.bus is not None:
            try:
                from events.types import TaskLifecycleEvent
                if not detail and extra:
                    detail = json.dumps(extra, ensure_ascii=False)
                self.bus.publish(
                    TaskLifecycleEvent(
                        task_id=task_id,
                        event_type=event_type,
                        step_id=step_id,
                        status=status,
                        detail=detail,
                        timestamp=time.time(),
                    )
                )
            except Exception as e:
                logger.debug("Task event publication skipped: %s", e)

    def create_task(
        self,
        goal: str = "",
        session_id: str = "default",
        metadata: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
        intent: Optional[str] = None,
        steps: Optional[List[Dict[str, Any]]] = None,
        llm: Optional[Any] = None,
        tools_catalogue: Optional[List[Dict[str, Any]]] = None,
        task_schema_kind: Optional[str] = None,
        typed_plan: Optional[Dict[str, Any]] = None,
        task_plan_state: Optional[str] = None,
        deadline_at: Optional[float] = None,
        initially_paused: bool = False,
        acceptance_criteria: Optional[List[Dict[str, Any]]] = None,
        execution_budget_seconds: Optional[int] = None,
    ) -> DurableTask:
        t_id = task_id or new_task_id()
        effective_goal = goal or intent or ""
        now = timestamp_now()

        if llm is not None:
            raise ValueError(
                "raw model-generated executable steps are disabled; resolve a typed semantic plan first"
            )

        if task_schema_kind not in (None, TASK_PLAN_KIND_TYPED, TASK_PLAN_KIND_STRUCTURED):
            raise ValueError("unsupported durable task plan kind")
        if deadline_at is not None and (
            isinstance(deadline_at, bool)
            or not isinstance(deadline_at, (int, float))
            or not math.isfinite(deadline_at)
        ):
            raise ValueError("deadline_at must be a finite Unix timestamp")
        task_schema_kind = task_schema_kind or TASK_PLAN_KIND_STRUCTURED
        if execution_budget_seconds is not None and (type(execution_budget_seconds) is not int or not 1<=execution_budget_seconds<=43200):
            raise ValueError("execution_budget_seconds must be between 1 second and 12 hours")
        task_metadata = dict(metadata or {})
        from core.task_acceptance import ACCEPTANCE_KEY, VERIFIER_TOOL, validate_criteria
        task_metadata.pop(ACCEPTANCE_KEY, None)
        criteria = validate_criteria([] if acceptance_criteria is None else acceptance_criteria)
        if criteria:
            if not initially_paused or not steps:
                raise ValueError("acceptance criteria require a prepared, initially PAUSED execution plan")
            steps = [dict(step) for step in steps]
            for step in steps:
                step.setdefault("step_id", new_step_id())
            dependencies = [step["step_id"] for step in steps]
            check_ids = []
            for criterion in criteria:
                check_id = new_step_id()
                steps.append({"step_id": check_id, "name": "acceptance:" + criterion["id"],
                    "tool": VERIFIER_TOOL, "capability": "filesystem.read", "arguments": {"criterion": criterion},
                    "side_effect": SideEffect.READ_ONLY.value, "depends_on": dependencies,
                    "idempotent": True, "timeout_seconds": 15, "retry_policy": {"max_attempts": 1, "backoff": 0}})
                check_ids.append(check_id)
                dependencies = [check_id]
            task_metadata[ACCEPTANCE_KEY] = {"schema_version": 1, "criteria": criteria, "step_ids": check_ids}
        # These reserved fields are authored by TaskRuntime, never by an API caller.
        task_metadata.pop("task_deadline_at", None)
        task_metadata.pop("execution_budget_seconds", None)
        if execution_budget_seconds is not None:
            task_metadata["execution_budget_seconds"] = execution_budget_seconds
        if deadline_at is not None:
            task_metadata["task_deadline_at"] = float(deadline_at)
        task_metadata.update({
            "task_schema_version": TASK_SCHEMA_VERSION,
            "task_plan_kind": task_schema_kind,
            "task_plan_state": (
                TASK_PLAN_STATE_BUILDING if steps
                else (task_plan_state or TASK_PLAN_STATE_BUILDING)
            ),
        })
        if task_schema_kind == TASK_PLAN_KIND_TYPED:
            task_metadata["typed_task_plan"] = typed_plan
        else:
            task_metadata.pop("typed_task_plan", None)

        task = DurableTask(
            task_id=t_id,
            session_id=session_id,
            goal=effective_goal,
            status=TaskStatus.PAUSED.value if initially_paused else TaskStatus.PENDING.value,
            metadata=task_metadata,
            created_at=now,
            updated_at=now,
        )

        with db_lock:
            with self._session_factory() as session:
                record = DurableTaskRecord(
                    task_id=task.task_id,
                    session_id=task.session_id,
                    goal=task.goal,
                    status=task.status,
                    plan_json=json.dumps(task.plan, ensure_ascii=False),
                    current_step_id=task.current_step_id,
                    attempt=task.attempt,
                    last_error=task.last_error,
                    recovery_state=task.recovery_state,
                    metadata_json=json.dumps(task.metadata, ensure_ascii=False),
                    created_at=task.created_at,
                    updated_at=task.updated_at,
                )
                session.add(record)
                session.commit()

        if steps:
            for idx, s in enumerate(steps):
                self.add_step(
                    task_id=task.task_id,
                    name=s.get("name", s.get("tool", f"step_{idx + 1}")),
                    tool=s.get("tool", ""),
                    arguments=s.get("arguments", {}),
                    side_effect=s.get("side_effect", SideEffect.UNKNOWN.value),
                    step_id=s.get("step_id"),
                    step_index=idx,
                    capability=s.get("capability", ""),
                    timeout_seconds=float(s.get("timeout_seconds", 30.0)),
                    retry_policy=s.get("retry_policy"),
                    idempotent=s.get("idempotent", False),
                    depends_on=s.get("depends_on"),
                    verification_required=s.get("verification_required", False),
                    seal_manifest=False,
                )

        if task_plan_state == TASK_PLAN_STATE_CLARIFICATION:
            # This is a durable request awaiting more information; it has no
            # executable plan and cannot enter the execution loop.
            pass
        elif typed_plan is not None or steps:
            self._seal_task_manifest(t_id)

        logger.info("Created durable task %s: %s", t_id, effective_goal)
        return self.get_task(t_id) or task

    def create_typed_task(
        self,
        *,
        goal: str,
        session_id: str,
        typed_plan,
        task_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        deadline_at: Optional[float] = None,
        initially_paused: bool = False,
        acceptance_criteria: Optional[List[Dict[str, Any]]] = None,
    ) -> DurableTask:
        """Persist a preflighted semantic plan as ordinary TaskRuntime steps."""
        from core.action_pipeline import TypedTaskPlan

        if not isinstance(typed_plan, TypedTaskPlan) or not typed_plan.is_intact():
            raise ValueError("a valid typed semantic task plan is required")
        task_id = task_id or new_task_id()
        if typed_plan.request_fingerprint != _task_fingerprint({"request": goal}):
            raise ValueError("typed task plan does not match the persisted request")
        steps = []
        for step in typed_plan.steps:
            steps.append({
                "step_id": step.step_id,
                "name": f"{step.intent.domain.value}:{step.intent.operation.value}",
                "tool": step.typed_action.capability_id,
                "capability": step.typed_action.capability_id,
                "arguments": dict(step.typed_action.arguments),
                "side_effect": step.tool_side_effect,
                "depends_on": list(step.depends_on),
                "verification_required": step.typed_action.verification_required,
            })
        return self.create_task(
            goal=goal,
            session_id=session_id,
            task_id=task_id,
            metadata=metadata,
            steps=steps,
            task_schema_kind=TASK_PLAN_KIND_TYPED,
            typed_plan=typed_plan.as_dict(),
            task_plan_state=TASK_PLAN_STATE_READY,
            deadline_at=deadline_at,
            initially_paused=initially_paused,
            acceptance_criteria=acceptance_criteria,
        )

    def preflight_caller_steps(
        self, steps: List[Dict[str, Any]], executor: ToolExecutor, *, task_id: str
    ) -> List[Dict[str, Any]]:
        """Validate a caller-authored structured plan without executing it."""
        if not isinstance(steps, list) or len(steps) > 12:
            raise ValueError("structured task must contain at most 12 steps")
        if not steps:
            return []
        if executor is None or getattr(executor, "registry", None) is None:
            raise ValueError("shared ToolExecutor is required for structured task preflight")

        allowed_fields = {
            "name", "tool", "arguments", "side_effect", "step_id", "step_index",
            "capability", "timeout_seconds", "retry_policy", "idempotent", "depends_on",
            "verification_required", "expected_output", "success_condition",
            "failure_condition", "recovery_strategy",
        }
        planned_ids: list[str] = []
        for index, raw in enumerate(steps):
            if not isinstance(raw, dict) or set(raw) - allowed_fields:
                raise ValueError(f"structured step {index} has unsupported fields")
            proposed_id = raw.get("step_id")
            if proposed_id is None:
                tool_name = raw.get("tool", "")
                arguments = raw.get("arguments", {})
                proposed_id = f"step_{_task_fingerprint({'task_id': task_id, 'index': index, 'tool': tool_name, 'arguments': arguments})[:20]}"
            if not isinstance(proposed_id, str) or not proposed_id or proposed_id in planned_ids:
                raise ValueError("structured step IDs must be unique non-empty strings")
            planned_ids.append(proposed_id)
        index_by_id = {step_id: index for index, step_id in enumerate(planned_ids)}

        normalized: list[dict[str, Any]] = []
        for index, raw in enumerate(steps):
            if not isinstance(raw, dict) or set(raw) - allowed_fields:
                raise ValueError(f"structured step {index} has unsupported fields")
            tool_name = raw.get("tool")
            arguments = raw.get("arguments", {})
            if not isinstance(tool_name, str) or not tool_name.strip() or not isinstance(arguments, dict):
                raise ValueError(f"structured step {index} requires a tool name and argument object")
            tool_name = tool_name.strip()
            tool = executor.registry.get(tool_name)
            if tool is None or executor.check(tool_name):
                raise ValueError(f"structured step {index} is not an active ToolExecutor capability")

            step_id = planned_ids[index]

            if "depends_on" in raw:
                dependencies = raw["depends_on"]
                if not isinstance(dependencies, list) or not all(isinstance(value, str) for value in dependencies):
                    raise ValueError(f"structured step {index} dependencies must be step IDs")
            else:
                dependencies = [planned_ids[index - 1]] if index else []
            if (
                len(set(dependencies)) != len(dependencies)
                or any(dep not in index_by_id or dep == step_id for dep in dependencies)
            ):
                raise ValueError(f"structured step {index} has a missing, duplicate, or self dependency")

            dependency_aliases: set[str] = set()
            for dependency in dependencies:
                dependency_index = index_by_id[dependency]
                dependency_raw = steps[dependency_index]
                dependency_tool = str(dependency_raw.get("tool", ""))
                dependency_name = str(dependency_raw.get("name") or dependency_tool)
                dependency_aliases.update({f"step_{dependency_index}", dependency})
                if dependency_name and "." not in dependency_name:
                    dependency_aliases.add(dependency_name)
            try:
                preflight_arguments = _arguments_for_schema_preflight(
                    arguments, tool, dependency_aliases
                )
                problem = executor._validate(tool, preflight_arguments)
            except Exception as error:
                problem = str(error)
            if problem:
                raise ValueError(f"structured step {index} failed schema validation: {problem}")

            side_effect = getattr(tool, "side_effect", SideEffect.UNKNOWN)
            if hasattr(side_effect, "value"):
                side_effect = side_effect.value
            semantics = getattr(tool, "action_semantics", None)
            verify_required = bool(raw.get("verification_required", False))
            verify_required = verify_required or bool(getattr(semantics, "verification_required", False))
            timeout = raw.get("timeout_seconds", 30.0)
            retry_policy = raw.get("retry_policy") or {"max_attempts": 3, "backoff": 1.0}
            if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
                raise ValueError(f"structured step {index} timeout_seconds must be positive")
            if not isinstance(retry_policy, dict):
                raise ValueError(f"structured step {index} retry_policy must be an object")
            try:
                attempts = int(retry_policy.get("max_attempts", 3))
                backoff = float(retry_policy.get("backoff", 1.0))
            except (TypeError, ValueError) as error:
                raise ValueError(f"structured step {index} retry policy is invalid") from error
            if not 1 <= attempts <= 3 or backoff < 0:
                raise ValueError(f"structured step {index} retry policy is outside supported bounds")

            normalized.append({
                "step_id": step_id,
                "step_index": index,
                "name": str(raw.get("name") or tool_name),
                "tool": tool_name,
                "arguments": dict(arguments),
                "side_effect": str(side_effect),
                "capability": getattr(tool, "capability", "") or "",
                "timeout_seconds": float(timeout),
                "retry_policy": {"max_attempts": attempts, "backoff": backoff},
                "idempotent": bool(raw.get("idempotent", False)),
                "depends_on": list(dependencies),
                "verification_required": verify_required,
                "expected_output": raw.get("expected_output") or {},
                "success_condition": str(raw.get("success_condition") or ""),
                "failure_condition": str(raw.get("failure_condition") or ""),
                "recovery_strategy": str(raw.get("recovery_strategy") or ""),
            })
        _validate_dependency_graph(
            [step["step_id"] for step in normalized],
            [step["depends_on"] for step in normalized],
        )
        return normalized

    def create_pending_typed_task(
        self, *, goal: str, session_id: str, task_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        deadline_at: Optional[float] = None,
    ) -> DurableTask:
        return self.create_task(
            goal=goal,
            session_id=session_id,
            task_id=task_id,
            metadata=metadata,
            steps=[],
            task_schema_kind=TASK_PLAN_KIND_TYPED,
            typed_plan=None,
            task_plan_state=TASK_PLAN_STATE_CLARIFICATION,
            deadline_at=deadline_at,
        )

    def install_typed_task_plan(self, task_id: str, *, goal: str, typed_plan) -> DurableTask:
        """Install a resolved clarification only before the task has executed."""
        from core.action_pipeline import TypedTaskPlan

        task = self.get_task(task_id)
        if not task or not isinstance(typed_plan, TypedTaskPlan) or not typed_plan.is_intact():
            raise ValueError("task or typed plan is invalid")
        if (
            task.metadata.get("task_schema_version") != TASK_SCHEMA_VERSION
            or task.metadata.get("task_plan_kind") != TASK_PLAN_KIND_TYPED
            or task.metadata.get("task_plan_state") != TASK_PLAN_STATE_CLARIFICATION
            or self.list_steps(task_id)
        ):
            raise ValueError("only an unexecuted typed task awaiting clarification can be replanned")
        if typed_plan.request_fingerprint != _task_fingerprint({"request": goal}):
            raise ValueError("typed clarification plan does not match the clarified request")

        metadata = dict(task.metadata)
        metadata["typed_task_plan"] = typed_plan.as_dict()
        metadata["task_plan_state"] = TASK_PLAN_STATE_READY
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableTaskRecord, task_id)
                if not record:
                    raise ValueError(f"Unknown task: {task_id}")
                record.goal = goal
                record.metadata_json = json.dumps(metadata, ensure_ascii=False)
                record.status = TaskStatus.PENDING.value
                record.last_error = ""
                record.recovery_state = ""
                record.updated_at = timestamp_now()
                session.commit()
        for index, step in enumerate(typed_plan.steps):
            self.add_step(
                task_id=task_id,
                step_id=step.step_id,
                name=f"{step.intent.domain.value}:{step.intent.operation.value}",
                tool=step.typed_action.capability_id,
                capability=step.typed_action.capability_id,
                arguments=dict(step.typed_action.arguments),
                side_effect=step.tool_side_effect,
                step_index=index,
                depends_on=list(step.depends_on),
                verification_required=step.typed_action.verification_required,
                seal_manifest=False,
            )
        self._seal_task_manifest(task_id)
        return self.get_task(task_id) or task

    def update_pending_typed_task_goal(self, task_id: str, *, goal: str) -> DurableTask:
        """Advance a clarification request without creating executable steps."""
        task = self.get_task(task_id)
        if not task or not isinstance(task.metadata, dict):
            raise ValueError("typed clarification task is unavailable")
        if (
            task.metadata.get("task_schema_version") != TASK_SCHEMA_VERSION
            or task.metadata.get("task_plan_kind") != TASK_PLAN_KIND_TYPED
            or task.metadata.get("task_plan_state") != TASK_PLAN_STATE_CLARIFICATION
            or task.status != TaskStatus.WAITING.value
            or self.list_steps(task_id)
        ):
            raise ValueError("only an unexecuted typed clarification task can be updated")
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableTaskRecord, task_id)
                if not record:
                    raise ValueError(f"Unknown task: {task_id}")
                record.goal = goal
                record.updated_at = timestamp_now()
                session.commit()
        return self.get_task(task_id) or task

    def _seal_task_manifest(self, task_id: str) -> None:
        task = self.get_task(task_id)
        if not task:
            return
        steps = self.list_steps(task_id)
        manifest = _task_step_manifest(steps)
        metadata = dict(task.metadata)
        metadata["step_manifest"] = manifest
        metadata["step_manifest_fingerprint"] = _task_fingerprint(manifest)
        metadata["task_plan_state"] = TASK_PLAN_STATE_READY
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableTaskRecord, task_id)
                if record:
                    record.metadata_json = json.dumps(metadata, ensure_ascii=False)
                    record.updated_at = timestamp_now()
                    session.commit()

    def create_from_plan(
        self, plan: TaskPlan, session_id: str = "default"
    ) -> DurableTask:
        """Reject legacy plans whose model output already names executable tools."""
        raise ValueError(
            "raw model-generated executable steps are disabled; persist a typed semantic plan"
        )

    def get_task(self, task_id: str) -> Optional[DurableTask]:
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableTaskRecord, task_id)
                if not record:
                    return None
                task = DurableTask(
                    task_id=record.task_id,
                    session_id=record.session_id,
                    goal=record.goal,
                    status=record.status,
                    plan=json.loads(record.plan_json or "{}"),
                    current_step_id=record.current_step_id,
                    attempt=record.attempt,
                    last_error=record.last_error,
                    recovery_state=record.recovery_state,
                    metadata=json.loads(record.metadata_json or "{}"),
                    created_at=record.created_at,
                    updated_at=record.updated_at,
                )
        task.steps = self.list_steps(task_id)
        conf = self.get_pending_confirmation_for_task(task_id)
        if conf:
            task.confirmation = conf.to_dict()
        clar = self.get_pending_clarification_for_task(task_id)
        if clar:
            task.clarification = clar.to_dict()
        return task

    def list_active_tasks(self) -> List[DurableTask]:
        """List tasks that are active, running, pending or recovering."""
        active_statuses = (
            TaskStatus.CREATED.value,
            TaskStatus.PENDING.value,
            TaskStatus.PLANNING.value,
            TaskStatus.READY.value,
            TaskStatus.RUNNING.value,
            TaskStatus.WAITING.value,
            TaskStatus.VERIFYING.value,
            TaskStatus.RECOVERING.value,
        )
        with db_lock:
            with self._session_factory() as session:
                records = (
                    session.query(DurableTaskRecord)
                    .filter(DurableTaskRecord.status.in_(active_statuses))
                    .all()
                )
                task_ids = [r.task_id for r in records]

        return [t for tid in task_ids if (t := self.get_task(tid)) is not None]

    def update_task_status(
        self,
        task_id: str,
        status: str,
        error: str = "",
        recovery_state: str = "",
        current_step_id: Optional[str] = None,
    ) -> Optional[DurableTask]:
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableTaskRecord, task_id)
                if not record:
                    return None
                record.status = status
                if error:
                    record.last_error = error
                if recovery_state:
                    record.recovery_state = recovery_state
                if current_step_id is not None:
                    record.current_step_id = current_step_id
                record.updated_at = timestamp_now()
                session.commit()

        return self.get_task(task_id)

    def add_step(
        self,
        task_id: str,
        name: str,
        tool: str,
        arguments: Optional[Dict[str, Any]] = None,
        side_effect: str = SideEffect.UNKNOWN.value,
        step_index: Optional[int] = None,
        step_id: Optional[str] = None,
        capability: str = "",
        expected_output: Optional[Dict[str, Any]] = None,
        timeout_seconds: float = 30.0,
        retry_policy: Optional[Dict[str, Any]] = None,
        idempotent: bool = False,
        depends_on: Optional[List[str]] = None,
        success_condition: str = "",
        failure_condition: str = "",
        recovery_strategy: str = "",
        verification_required: bool = False,
        seal_manifest: bool = True,
    ) -> DurableStep:
        s_id = step_id or new_step_id()
        args = arguments or {}
        policy = retry_policy or {"max_attempts": 3, "backoff": 1.0}
        deps = depends_on or []

        # Store extended fields into arguments_json or metadata envelope if schema requires
        payload_args = dict(args)
        payload_meta = {
            "capability": capability,
            "expected_output": expected_output or {},
            "timeout_seconds": timeout_seconds,
            "retry_policy": policy,
            "idempotent": idempotent,
            "depends_on": deps,
            "success_condition": success_condition,
            "failure_condition": failure_condition,
            "recovery_strategy": recovery_strategy,
            "verification_required": verification_required,
        }
        full_args_record = {"args": payload_args, "meta": payload_meta}

        with db_lock:
            with self._session_factory() as session:
                if step_index is None:
                    existing = (
                        session.query(DurableStepRecord)
                        .filter_by(task_id=task_id)
                        .count()
                    )
                    idx = existing
                else:
                    idx = step_index

                now = timestamp_now()
                record = DurableStepRecord(
                    step_id=s_id,
                    task_id=task_id,
                    step_index=idx,
                    name=name,
                    tool=tool,
                    arguments_json=json.dumps(full_args_record, ensure_ascii=False),
                    status=StepStatus.PENDING.value,
                    side_effect=side_effect,
                    attempt=0,
                    result_json="{}",
                    evidence_json="[]",
                    created_at=now,
                    updated_at=now,
                )
                session.add(record)
                session.commit()

        if seal_manifest:
            task = self.get_task(task_id)
            if task and task.metadata.get("task_plan_kind") == TASK_PLAN_KIND_STRUCTURED:
                self._seal_task_manifest(task_id)

        return DurableStep(
            step_id=s_id,
            task_id=task_id,
            step_index=idx,
            name=name,
            tool=tool,
            capability=capability,
            arguments=args,
            expected_output=expected_output or {},
            status=StepStatus.PENDING.value,
            side_effect=side_effect,
            timeout_seconds=timeout_seconds,
            retry_policy=policy,
            idempotent=idempotent,
            depends_on=deps,
            success_condition=success_condition,
            failure_condition=failure_condition,
            recovery_strategy=recovery_strategy,
            verification_required=verification_required,
            attempt=0,
            result={},
            evidence=[],
            created_at=now,
            updated_at=now,
        )

    def get_step(self, step_id: str) -> Optional[DurableStep]:
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableStepRecord, step_id)
                if not record:
                    return None
                
                raw_args = json.loads(record.arguments_json or "{}")
                if isinstance(raw_args, dict) and "args" in raw_args and "meta" in raw_args:
                    args = raw_args.get("args", {})
                    meta = raw_args.get("meta", {})
                else:
                    args = raw_args if isinstance(raw_args, dict) else {}
                    meta = {}

                return DurableStep(
                    step_id=record.step_id,
                    task_id=record.task_id,
                    step_index=record.step_index,
                    name=record.name,
                    tool=record.tool,
                    capability=meta.get("capability", ""),
                    arguments=args,
                    expected_output=meta.get("expected_output", {}),
                    status=record.status,
                    side_effect=record.side_effect,
                    timeout_seconds=float(meta.get("timeout_seconds", 30.0)),
                    retry_policy=meta.get("retry_policy", {"max_attempts": 3, "backoff": 1.0}),
                    idempotent=bool(meta.get("idempotent", False)),
                    depends_on=list(meta.get("depends_on", [])),
                    success_condition=meta.get("success_condition", ""),
                    failure_condition=meta.get("failure_condition", ""),
                    recovery_strategy=meta.get("recovery_strategy", ""),
                    verification_required=bool(meta.get("verification_required", False)),
                    attempt=record.attempt,
                    result=json.loads(record.result_json or "{}"),
                    evidence=json.loads(record.evidence_json or "[]"),
                    created_at=record.created_at,
                    updated_at=record.updated_at,
                )

    def list_steps(self, task_id: str) -> List[DurableStep]:
        with db_lock:
            with self._session_factory() as session:
                records = (
                    session.query(DurableStepRecord)
                    .filter_by(task_id=task_id)
                    .order_by(DurableStepRecord.step_index.asc())
                    .all()
                )
                step_ids = [r.step_id for r in records]

        return [s for sid in step_ids if (s := self.get_step(sid)) is not None]

    def update_step(
        self,
        step_id: str,
        status: str,
        result: Optional[Dict[str, Any]] = None,
        evidence: Optional[List[Dict[str, Any]]] = None,
        attempt: Optional[int] = None,
    ) -> Optional[DurableStep]:
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableStepRecord, step_id)
                if not record:
                    return None
                record.status = status
                if result is not None:
                    record.result_json = json.dumps(result, ensure_ascii=False)
                if evidence is not None:
                    record.evidence_json = json.dumps(evidence, ensure_ascii=False)
                if attempt is not None:
                    record.attempt = attempt
                record.updated_at = timestamp_now()
                session.commit()

        return self.get_step(step_id)

    def get_next_step(self, task_id: str) -> Optional[DurableStep]:
        """Returns the next pending step for a task whose dependencies are satisfied."""
        task = self.get_task(task_id)
        if not task or TaskStatus(task.status).is_terminal:
            return None

        steps = self.list_steps(task_id)
        for step in steps:
            if step.status == StepStatus.PENDING.value:
                if step.depends_on:
                    all_deps_ok = True
                    for dep_id in step.depends_on:
                        dep = self.get_step(dep_id)
                        if not dep or dep.status != StepStatus.COMPLETED.value:
                            all_deps_ok = False
                            break
                    if not all_deps_ok:
                        continue
                return step
        return None

    def record_step_result(
        self,
        task_id: str,
        step_id: str,
        result: Any,
    ) -> Optional[DurableStep]:
        """Records a step execution result and advances task lifecycle."""
        task = self.get_task(task_id)
        if not task:
            raise ValueError(f"Unknown task: {task_id}")

        step = self.get_step(step_id)
        if not step:
            raise ValueError(f"Unknown step: {step_id}")

        res_ok = getattr(result, "ok", False)
        res_output = getattr(result, "output", str(result))
        res_error = getattr(result, "error", "")
        res_status = getattr(result, "status", ToolStatus.SUCCESS.value if res_ok else ToolStatus.FAILED.value)
        res_error_code = getattr(result, "error_code", "")
        res_data = getattr(result, "data", {})

        res_dict = {
            "ok": res_ok,
            "status": res_status,
            "output": res_output,
            "data": res_data if isinstance(res_data, dict) else {},
            "error": res_error,
            "error_code": res_error_code,
        }
        ev_list = [
            {
                "kind": e.kind.value if hasattr(e.kind, "value") else str(e.kind),
                "source": e.source,
                "timestamp": e.timestamp,
                "verified": e.verified,
                "reference": e.reference,
                "detail": e.detail,
            }
            for e in getattr(result, "evidence", ())
        ]

        if res_ok:
            new_step_status = StepStatus.COMPLETED.value
        else:
            is_timeout = res_status == ToolStatus.TIMEOUT.value
            se_val = getattr(result, "side_effect", None) or step.side_effect or SideEffect.UNKNOWN.value
            if isinstance(se_val, str) and se_val.startswith("SideEffect."):
                se_val = se_val.split(".", 1)[1]
            se_enum = (
                SideEffect(se_val)
                if se_val in SideEffect._value2member_map_
                else SideEffect.UNKNOWN
            )
            if is_timeout and not se_enum.repeatable:
                new_step_status = StepStatus.UNKNOWN.value
            else:
                new_step_status = StepStatus.FAILED.value

        updated_step = self.update_step(
            step_id,
            status=new_step_status,
            result=res_dict,
            evidence=ev_list,
        )

        all_steps = self.list_steps(task_id)
        if new_step_status == StepStatus.UNKNOWN.value:
            self.update_task_status(
                task_id,
                TaskStatus.UNKNOWN.value,
                error=f"Step '{step.name}' timed out with status UNKNOWN.",
                current_step_id=step_id,
            )
        elif new_step_status == StepStatus.FAILED.value:
            self.update_task_status(
                task_id,
                TaskStatus.FAILED.value,
                error=f"Step '{step.name}' failed: {res_error}",
                current_step_id=step_id,
            )
        elif all(s.status == StepStatus.COMPLETED.value for s in all_steps):
            self.update_task_status(task_id, TaskStatus.COMPLETED.value)
        else:
            self.update_task_status(task_id, TaskStatus.RUNNING.value, current_step_id=step_id)

        return updated_step

    def checkpoint(
        self, task_id: str, plan: Dict[str, Any], current_step_id: str = ""
    ) -> Optional[DurableTask]:
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableTaskRecord, task_id)
                if not record:
                    return None
                record.plan_json = json.dumps(plan, ensure_ascii=False)
                if current_step_id:
                    record.current_step_id = current_step_id
                record.updated_at = timestamp_now()
                session.commit()

        return self.get_task(task_id)

    # ------------------------------------------------------------------
    # Confirmation & Clarification (Human-in-the-loop, Phase 5B.7)
    # ------------------------------------------------------------------

    def create_confirmation_request(
        self,
        task_id: str,
        step_id: str,
        tool: str,
        risk: str = "dangerous",
        side_effect: str = "mutating",
        description: str = "",
        arguments: Optional[Dict[str, Any]] = None,
        expires_in_seconds: float = 3600.0,
    ) -> DurableConfirmation:
        arguments = arguments or {}
        cid = new_confirmation_id()
        # Multiple confirmation rounds can occur within one second after restart.
        now = datetime.now().isoformat(timespec="microseconds")
        redacted = redact_arguments(arguments)
        fp = compute_invocation_fingerprint(task_id, step_id, tool, arguments)

        with db_lock:
            with self._session_factory() as session:
                record = DurableConfirmationRecord(
                    confirmation_id=cid,
                    task_id=task_id,
                    step_id=step_id,
                    tool=tool,
                    risk=risk,
                    side_effect=side_effect,
                    description=description,
                    arguments_json=json.dumps(arguments, sort_keys=True, ensure_ascii=False),
                    redacted_arguments_json=json.dumps(redacted, sort_keys=True, ensure_ascii=False),
                    status="PENDING",
                    created_at=now,
                    expires_at="",
                    fingerprint=fp,
                )
                session.add(record)
                session.commit()

        conf = DurableConfirmation(
            confirmation_id=cid,
            task_id=task_id,
            step_id=step_id,
            tool=tool,
            risk=risk,
            side_effect=side_effect,
            description=description,
            arguments=arguments,
            redacted_arguments=redacted,
            status="PENDING",
            created_at=now,
            fingerprint=fp,
        )
        self._emit_task_event(
            task_id,
            "TASK_CONFIRMATION_REQUESTED",
            step_id=step_id,
            confirmation_id=cid,
            tool=tool,
            risk=risk,
        )
        return conf

    def get_confirmation(self, confirmation_id: str) -> Optional[DurableConfirmation]:
        with db_lock:
            with self._session_factory() as session:
                rec = session.get(DurableConfirmationRecord, confirmation_id)
                if not rec:
                    return None
                return DurableConfirmation(
                    confirmation_id=rec.confirmation_id,
                    task_id=rec.task_id,
                    step_id=rec.step_id,
                    tool=rec.tool,
                    risk=rec.risk,
                    side_effect=rec.side_effect,
                    description=rec.description,
                    arguments=json.loads(rec.arguments_json or "{}"),
                    redacted_arguments=json.loads(rec.redacted_arguments_json or "{}"),
                    status=rec.status,
                    decision=rec.decision,
                    decision_by=rec.decision_by,
                    decided_at=rec.decided_at,
                    created_at=rec.created_at,
                    expires_at=rec.expires_at,
                    fingerprint=getattr(rec, "fingerprint", "") or "",
                )

    def get_confirmation_for_step(self, step_id: str) -> Optional[DurableConfirmation]:
        with db_lock:
            with self._session_factory() as session:
                rec = (
                    session.query(DurableConfirmationRecord)
                    .filter_by(step_id=step_id)
                    .order_by(DurableConfirmationRecord.created_at.desc())
                    .first()
                )
                if not rec:
                    return None
                return DurableConfirmation(
                    confirmation_id=rec.confirmation_id,
                    task_id=rec.task_id,
                    step_id=rec.step_id,
                    tool=rec.tool,
                    risk=rec.risk,
                    side_effect=rec.side_effect,
                    description=rec.description,
                    arguments=json.loads(rec.arguments_json or "{}"),
                    redacted_arguments=json.loads(rec.redacted_arguments_json or "{}"),
                    status=rec.status,
                    decision=rec.decision,
                    decision_by=rec.decision_by,
                    decided_at=rec.decided_at,
                    created_at=rec.created_at,
                    expires_at=rec.expires_at,
                    fingerprint=getattr(rec, "fingerprint", "") or "",
                )

    def get_pending_confirmation_for_task(self, task_id: str) -> Optional[DurableConfirmation]:
        with db_lock:
            with self._session_factory() as session:
                rec = (
                    session.query(DurableConfirmationRecord)
                    .filter_by(task_id=task_id, status="PENDING")
                    .order_by(DurableConfirmationRecord.created_at.desc())
                    .first()
                )
                if not rec:
                    return None
                return DurableConfirmation(
                    confirmation_id=rec.confirmation_id,
                    task_id=rec.task_id,
                    step_id=rec.step_id,
                    tool=rec.tool,
                    risk=rec.risk,
                    side_effect=rec.side_effect,
                    description=rec.description,
                    arguments=json.loads(rec.arguments_json or "{}"),
                    redacted_arguments=json.loads(rec.redacted_arguments_json or "{}"),
                    status=rec.status,
                    decision=rec.decision,
                    decision_by=rec.decision_by,
                    decided_at=rec.decided_at,
                    created_at=rec.created_at,
                    expires_at=rec.expires_at,
                    fingerprint=getattr(rec, "fingerprint", "") or "",
                )

    def list_confirmations_for_task(self, task_id: str) -> List[DurableConfirmation]:
        with db_lock:
            with self._session_factory() as session:
                recs = (
                    session.query(DurableConfirmationRecord)
                    .filter_by(task_id=task_id)
                    .order_by(DurableConfirmationRecord.created_at.asc())
                    .all()
                )
                return [
                    DurableConfirmation(
                        confirmation_id=r.confirmation_id,
                        task_id=r.task_id,
                        step_id=r.step_id,
                        tool=r.tool,
                        risk=r.risk,
                        side_effect=r.side_effect,
                        description=r.description,
                        arguments=json.loads(r.arguments_json or "{}"),
                        redacted_arguments=json.loads(r.redacted_arguments_json or "{}"),
                        status=r.status,
                        decision=r.decision,
                        decision_by=r.decision_by,
                        decided_at=r.decided_at,
                        created_at=r.created_at,
                        expires_at=r.expires_at,
                        fingerprint=getattr(r, "fingerprint", "") or "",
                    )
                    for r in recs
                ]

    def list_pending_confirmations(self, limit: int = 20) -> List[DurableConfirmation]:
        """
        Every PENDING confirmation across all tasks, oldest first.

        This is what the confirmation channel polls: a dangerous tool call
        the agent paused on and is waiting for a human yes/no on. Oldest
        first so the thing that has been waiting longest is asked first.
        """
        with db_lock:
            with self._session_factory() as session:
                recs = (
                    session.query(DurableConfirmationRecord)
                    .filter_by(status="PENDING")
                    .order_by(DurableConfirmationRecord.created_at.asc())
                    .limit(max(1, int(limit)))
                    .all()
                )
                return [
                    DurableConfirmation(
                        confirmation_id=r.confirmation_id,
                        task_id=r.task_id,
                        step_id=r.step_id,
                        tool=r.tool,
                        risk=r.risk,
                        side_effect=r.side_effect,
                        description=r.description,
                        arguments=json.loads(r.arguments_json or "{}"),
                        redacted_arguments=json.loads(r.redacted_arguments_json or "{}"),
                        status=r.status,
                        decision=r.decision,
                        decision_by=r.decision_by,
                        decided_at=r.decided_at,
                        created_at=r.created_at,
                        expires_at=r.expires_at,
                        fingerprint=getattr(r, "fingerprint", "") or "",
                    )
                    for r in recs
                ]

    def resolve_confirmation(
        self,
        task_id: str,
        decision: str,
        confirmation_id: Optional[str] = None,
        decision_by: str = "human",
        reason: Optional[str] = None,
    ) -> DurableConfirmation:
        now = timestamp_now()
        decision_upper = decision.strip().upper()
        if decision_upper not in ("APPROVED", "REJECTED"):
            raise ValueError(f"Invalid decision: {decision}. Must be APPROVED or REJECTED.")

        with db_lock:
            with self._session_factory() as session:
                if confirmation_id:
                    target_cid = confirmation_id
                else:
                    rec = (
                        session.query(DurableConfirmationRecord)
                        .filter_by(task_id=task_id)
                        .order_by(DurableConfirmationRecord.created_at.desc())
                        .first()
                    )
                    if not rec:
                        raise ValueError(f"No confirmation found for task {task_id}")
                    target_cid = rec.confirmation_id

                target_status = "APPROVED" if decision_upper == "APPROVED" else "REJECTED"
                target_decision = "APPROVED" if decision_upper == "APPROVED" else (reason or "REJECTED")

                rows_updated = (
                    session.query(DurableConfirmationRecord)
                    .filter(
                        DurableConfirmationRecord.confirmation_id == target_cid,
                        DurableConfirmationRecord.task_id == task_id,
                        DurableConfirmationRecord.status == "PENDING",
                    )
                    .update(
                        {
                            DurableConfirmationRecord.status: target_status,
                            DurableConfirmationRecord.decision: target_decision,
                            DurableConfirmationRecord.decision_by: decision_by,
                            DurableConfirmationRecord.decided_at: now,
                        },
                        synchronize_session="fetch",
                    )
                )
                session.commit()

                if rows_updated == 0:
                    current_rec = session.get(DurableConfirmationRecord, target_cid)
                    if not current_rec or current_rec.task_id != task_id:
                        raise ValueError(f"No confirmation found for task {task_id}")
                    raise ValueError(
                        f"Confirmation {current_rec.confirmation_id} is already {current_rec.status} (cannot be resolved again)"
                    )

                record = session.get(DurableConfirmationRecord, target_cid)
                conf = DurableConfirmation(
                    confirmation_id=record.confirmation_id,
                    task_id=record.task_id,
                    step_id=record.step_id,
                    tool=record.tool,
                    risk=record.risk,
                    side_effect=record.side_effect,
                    description=record.description,
                    arguments=json.loads(record.arguments_json or "{}"),
                    redacted_arguments=json.loads(record.redacted_arguments_json or "{}"),
                    status=record.status,
                    decision=record.decision,
                    decision_by=record.decision_by,
                    decided_at=record.decided_at,
                    created_at=record.created_at,
                    fingerprint=getattr(record, "fingerprint", "") or "",
                )

        if decision_upper == "APPROVED":
            self.update_task_status(task_id, TaskStatus.READY.value, recovery_state="")
            self._emit_task_event(
                task_id,
                "TASK_CONFIRMATION_APPROVED",
                step_id=conf.step_id,
                confirmation_id=conf.confirmation_id,
            )
        else:
            step = self.get_step(conf.step_id)
            if step:
                self.update_step(
                    conf.step_id,
                    StepStatus.FAILED.value,
                    result={
                        "ok": False,
                        "status": ToolStatus.DENIED.value,
                        "error": f"Confirmation rejected by {decision_by}: {reason or 'REJECTED'}",
                        "error_code": "CONFIRMATION_REJECTED",
                    },
                )
            self.update_task_status(
                task_id,
                TaskStatus.FAILED.value,
                recovery_state="CONFIRMATION_REJECTED",
                error=f"Confirmation for step {conf.step_id} ({conf.tool}) was rejected.",
            )
            self._emit_task_event(
                task_id,
                "TASK_CONFIRMATION_REJECTED",
                step_id=conf.step_id,
                confirmation_id=conf.confirmation_id,
                reason=reason,
            )
        return conf

    def _mark_confirmation_consumed(self, confirmation_id: str) -> bool:
        with db_lock:
            with self._session_factory() as session:
                rows_updated = (
                    session.query(DurableConfirmationRecord)
                    .filter(
                        DurableConfirmationRecord.confirmation_id == confirmation_id,
                        DurableConfirmationRecord.status == "APPROVED",
                    )
                    .update(
                        {DurableConfirmationRecord.status: "CONSUMED"},
                        synchronize_session="fetch",
                    )
                )
                session.commit()
                return rows_updated > 0

    def _invalidate_confirmation(self, confirmation_id: str, reason: str = "") -> None:
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableConfirmationRecord, confirmation_id)
                if record:
                    record.status = "INVALIDATED"
                    record.decision = f"INVALIDATED: {reason}"
                    session.commit()

    def create_clarification_request(
        self,
        task_id: str,
        goal: str,
        questions: List[str],
    ) -> DurableClarification:
        cid = new_clarification_id()
        now = timestamp_now()
        with db_lock:
            with self._session_factory() as session:
                record = DurableClarificationRecord(
                    clarification_id=cid,
                    task_id=task_id,
                    goal=goal,
                    questions_json=json.dumps(questions, ensure_ascii=False),
                    answers_json="{}",
                    status="PENDING",
                    created_at=now,
                    answered_at="",
                )
                session.add(record)
                session.commit()

        clar = DurableClarification(
            clarification_id=cid,
            task_id=task_id,
            goal=goal,
            questions=questions,
            answers={},
            status="PENDING",
            created_at=now,
        )
        self._emit_task_event(
            task_id,
            "TASK_CLARIFICATION_REQUESTED",
            clarification_id=cid,
            questions=questions,
        )
        return clar

    def get_clarification(self, clarification_id: str) -> Optional[DurableClarification]:
        with db_lock:
            with self._session_factory() as session:
                rec = session.get(DurableClarificationRecord, clarification_id)
                if not rec:
                    return None
                return DurableClarification(
                    clarification_id=rec.clarification_id,
                    task_id=rec.task_id,
                    goal=rec.goal,
                    questions=json.loads(rec.questions_json or "[]"),
                    answers=json.loads(rec.answers_json or "{}"),
                    status=rec.status,
                    created_at=rec.created_at,
                    answered_at=rec.answered_at,
                )

    def get_pending_clarification_for_task(self, task_id: str) -> Optional[DurableClarification]:
        with db_lock:
            with self._session_factory() as session:
                rec = (
                    session.query(DurableClarificationRecord)
                    .filter_by(task_id=task_id, status="PENDING")
                    .order_by(DurableClarificationRecord.created_at.desc())
                    .first()
                )
                if not rec:
                    return None
                return DurableClarification(
                    clarification_id=rec.clarification_id,
                    task_id=rec.task_id,
                    goal=rec.goal,
                    questions=json.loads(rec.questions_json or "[]"),
                    answers=json.loads(rec.answers_json or "{}"),
                    status=rec.status,
                    created_at=rec.created_at,
                    answered_at=rec.answered_at,
                )

    def list_clarifications_for_task(self, task_id: str) -> List[DurableClarification]:
        with db_lock:
            with self._session_factory() as session:
                recs = (
                    session.query(DurableClarificationRecord)
                    .filter_by(task_id=task_id)
                    .order_by(DurableClarificationRecord.created_at.asc())
                    .all()
                )
                return [
                    DurableClarification(
                        clarification_id=rec.clarification_id,
                        task_id=rec.task_id,
                        goal=rec.goal,
                        questions=json.loads(rec.questions_json or "[]"),
                        answers=json.loads(rec.answers_json or "{}"),
                        status=rec.status,
                        created_at=rec.created_at,
                        answered_at=rec.answered_at,
                    )
                    for rec in recs
                ]

    def resolve_clarification(
        self,
        task_id: str,
        clarification_id: Optional[str] = None,
        answers: Optional[Dict[str, Any]] = None,
        clarified_goal: Optional[str] = None,
    ) -> DurableClarification:
        answers = answers or {}
        now = timestamp_now()

        check_text = (clarified_goal or "") + " " + json.dumps(answers)
        check_lower = check_text.lower()
        for tok in PROHIBITED_PLAN_TOKENS:
            if tok in check_lower:
                raise ValueError(f"Disallowed security token detected in clarification: {tok}")

        with db_lock:
            with self._session_factory() as session:
                if clarification_id:
                    target_cid = clarification_id
                else:
                    rec = (
                        session.query(DurableClarificationRecord)
                        .filter_by(task_id=task_id)
                        .order_by(DurableClarificationRecord.created_at.desc())
                        .first()
                    )
                    if not rec:
                        raise ValueError(f"No clarification found for task {task_id}")
                    target_cid = rec.clarification_id

                rows_updated = (
                    session.query(DurableClarificationRecord)
                    .filter(
                        DurableClarificationRecord.clarification_id == target_cid,
                        DurableClarificationRecord.task_id == task_id,
                        DurableClarificationRecord.status == "PENDING",
                    )
                    .update(
                        {
                            DurableClarificationRecord.answers_json: json.dumps(answers, ensure_ascii=False),
                            DurableClarificationRecord.status: "ANSWERED",
                            DurableClarificationRecord.answered_at: now,
                        },
                        synchronize_session="fetch",
                    )
                )
                session.commit()

                if rows_updated == 0:
                    current_rec = session.get(DurableClarificationRecord, target_cid)
                    if not current_rec or current_rec.task_id != task_id:
                        raise ValueError(f"No clarification found for task {task_id}")
                    raise ValueError(
                        f"Clarification {current_rec.clarification_id} is already {current_rec.status} (cannot be answered again)"
                    )

                record = session.get(DurableClarificationRecord, target_cid)
                clar = DurableClarification(
                    clarification_id=record.clarification_id,
                    task_id=record.task_id,
                    goal=record.goal,
                    questions=json.loads(record.questions_json or "[]"),
                    answers=answers,
                    status="ANSWERED",
                    created_at=record.created_at,
                    answered_at=now,
                )
        self._emit_task_event(
            task_id,
            "TASK_CLARIFICATION_ANSWERED",
            clarification_id=clar.clarification_id,
            answers=answers,
        )
        return clar

    def cancel_task(self, task_id: str, reason: str = "") -> bool:
        task = self.get_task(task_id)
        if not task:
            return False
        if TaskStatus(task.status).is_terminal:
            return False

        self.update_task_status(
            task_id, TaskStatus.CANCELLED.value, error=reason or "Task cancelled"
        )
        for step in self.list_steps(task_id):
            if step.status in (StepStatus.PENDING.value, StepStatus.WAITING.value):
                self.update_step(step.step_id, StepStatus.SKIPPED.value)
            elif step.status in (StepStatus.RUNNING.value, StepStatus.VERIFYING.value):
                # Cancellation cannot establish what happened after dispatch.
                # Preserve an unresolved step rather than erasing it as skipped.
                self.update_step(
                    step.step_id,
                    StepStatus.UNKNOWN.value,
                    result={
                        **(step.result or {}),
                        "ok": False,
                        "status": ToolStatus.UNKNOWN.value,
                        "error": "Task cancelled while this step may have been in flight; reconciliation is required.",
                        "error_code": "CANCELLED_DURING_DISPATCH",
                    },
                )

        # Invalidate any pending confirmations or clarifications
        with db_lock:
            with self._session_factory() as session:
                for c in session.query(DurableConfirmationRecord).filter_by(task_id=task_id, status="PENDING").all():
                    c.status = "CANCELLED"
                    c.decision = "CANCELLED: Task was cancelled"
                for cl in session.query(DurableClarificationRecord).filter_by(task_id=task_id, status="PENDING").all():
                    cl.status = "CANCELLED"
                session.commit()

        return True

    def cancel_all_active_tasks(self, reason: str = "Interrupted by user") -> List[str]:
        """Cancels all active (non-terminal) durable tasks."""
        cancelled = []
        for task in self.list_active_tasks():
            if self.cancel_task(task.task_id, reason=reason):
                cancelled.append(task.task_id)
        return cancelled

    def pause_task(self, task_id: str) -> bool:
        """Pauses a running or pending durable task."""
        task = self.get_task(task_id)
        if not task or TaskStatus(task.status).is_terminal:
            return False

        self.update_task_status(task_id, TaskStatus.PAUSED.value)
        self._emit_task_event(task_id, "TASK_PAUSED", status=TaskStatus.PAUSED.value)
        return True

    def list_tasks(
        self, status: Optional[str] = None, limit: int = 50
    ) -> List[DurableTask]:
        """Lists durable tasks with optional status filter."""
        with db_lock:
            with self._session_factory() as session:
                q = session.query(DurableTaskRecord)
                if status:
                    q = q.filter_by(status=status)
                records = (
                    q.order_by(DurableTaskRecord.updated_at.desc())
                    .limit(limit)
                    .all()
                )
                t_ids = [r.task_id for r in records]

        return [t for tid in t_ids if (t := self.get_task(tid)) is not None]

    def settle_ambiguous_step(
        self,
        task_id: str,
        step_id: str,
        ok: bool,
        result: Optional[Dict[str, Any]] = None,
        evidence: Optional[List[Dict[str, Any]]] = None,
        error: str = "",
    ) -> Optional[DurableStep]:
        """
        Explicitly settles a step that is in UNKNOWN/AMBIGUOUS state
        (e.g., after an ambiguous timeout or crash during non-idempotent action)
        using verified late evidence or operator postcondition inspection.
        """
        task = self.get_task(task_id)
        if not task:
            raise ValueError(f"Unknown task: {task_id}")

        step = self.get_step(step_id)
        if not step:
            raise ValueError(f"Unknown step: {step_id}")

        if step.task_id != task_id:
            raise ValueError(f"step {step_id} does not belong to task {task_id}")

        owner = getattr(self, "_overnight_service", None)
        if self._is_locally_active(task_id) or (owner is not None and owner.worker_active(task_id)):
            raise ValueError("wait for the active executor before settling an unknown effect")

        if step.status in (StepStatus.COMPLETED.value, StepStatus.CANCELLED.value):
            logger.info("Step %s already in terminal state %s; ignoring duplicate settlement", step_id, step.status)
            return step

        cancelled_task = task.status == TaskStatus.CANCELLED.value
        if step.status != StepStatus.UNKNOWN.value or task.status not in {
            TaskStatus.UNKNOWN.value,
            TaskStatus.CANCELLED.value,
        }:
            raise ValueError("only an unknown task step can be settled")

        if not isinstance(ok, bool):
            raise ValueError("settlement verdict must be boolean")

        verified_evidence = [
            item for item in (evidence or [])
            if isinstance(item, dict)
            and item.get("kind") in {"POSTCONDITION", "OBSERVATION"}
            and item.get("verified") is ok
            and isinstance(item.get("source"), str)
            and bool(item["source"].strip())
            and isinstance(item.get("reference"), str)
            and bool(item["reference"].strip())
        ]
        if not verified_evidence:
            raise ValueError(
                "settlement requires verified postcondition or observation evidence"
            )

        new_status = StepStatus.COMPLETED.value if ok else StepStatus.FAILED.value
        res_dict = dict(result or step.result or {})
        # Manual reconciliation settles execution uncertainty, not automatic goal verification.
        from core.task_acceptance import ACCEPTANCE_KEY
        acceptance = task.metadata.get(ACCEPTANCE_KEY)
        if isinstance(acceptance, dict) and step_id in acceptance.get("step_ids", []):
            data = dict(res_dict["data"]) if isinstance(res_dict.get("data"), dict) else {}
            data.pop("acceptance", None)
            res_dict["data"] = data
        res_dict.update({
            "ok": ok,
            "status": ToolStatus.SUCCESS.value if ok else ToolStatus.FAILED.value,
            "error": error or ("Settled as successful via evidence" if ok else "Settled as failed"),
        })

        updated_step = self.update_step(
            step_id,
            status=new_status,
            result=res_dict,
            evidence=evidence or step.evidence,
        )

        # A verified late result may reconcile an in-flight operation after
        # cancellation, but cancellation remains terminal for the workflow.
        if cancelled_task:
            return updated_step

        all_steps = self.list_steps(task_id)
        if ok and all(s.status == StepStatus.COMPLETED.value for s in all_steps):
            self.update_task_status(
                task_id,
                TaskStatus.COMPLETED.value,
                recovery_state="SETTLED_SUCCESS",
            )
            self._emit_task_event(task_id, "TASK_COMPLETED", step_id=step_id, status=TaskStatus.COMPLETED.value)
        elif not ok:
            self.update_task_status(
                task_id,
                TaskStatus.FAILED.value,
                error=error or "Step failed upon settlement",
                recovery_state="SETTLED_FAILED",
            )
            self._emit_task_event(task_id, "TASK_STEP_FAILED", step_id=step_id, status=TaskStatus.FAILED.value)
        else:
            remaining_unknown = any(s.status == StepStatus.UNKNOWN.value for s in all_steps)
            remaining_failed = any(s.status == StepStatus.FAILED.value for s in all_steps)
            self.update_task_status(
                task_id,
                TaskStatus.UNKNOWN.value if remaining_unknown else (
                    TaskStatus.FAILED.value if remaining_failed else TaskStatus.READY.value
                ),
                recovery_state="REQUIRES_MANUAL_VERIFICATION" if remaining_unknown else "SETTLED",
            )

        return updated_step

    def _block_unsupported_task_schema(
        self, task: DurableTask, steps: List[DurableStep], reason: str
    ) -> DurableTask:
        """Fail closed while retaining the persisted plan and execution history."""
        for step in steps:
            if step.status in {StepStatus.RUNNING.value, StepStatus.VERIFYING.value}:
                self.update_step(
                    step.step_id,
                    StepStatus.UNKNOWN.value,
                    result={
                        "ok": False,
                        "status": ToolStatus.UNKNOWN.value,
                        "error_code": "TASK_SCHEMA_UNSUPPORTED",
                        "error": "Interrupted task schema is unsupported; automatic replay is blocked.",
                    },
                )
        return self.update_task_status(
            task.task_id,
            TaskStatus.UNKNOWN.value,
            error=reason,
            recovery_state="TASK_SCHEMA_REQUIRES_MANUAL_REVIEW",
        ) or task

    def _validate_task_for_execution(
        self,
        task: DurableTask,
        steps: List[DurableStep],
        executor: ToolExecutor,
    ) -> tuple[str, set[str]]:
        """Preflight the persisted whole task before TaskRuntime can dispatch a step."""
        metadata = task.metadata if isinstance(task.metadata, dict) else {}
        version = metadata.get("task_schema_version")
        kind = metadata.get("task_plan_kind")
        if type(version) is not int or version != TASK_SCHEMA_VERSION:
            label = "legacy" if version is None else "unsupported"
            self._block_unsupported_task_schema(
                task, steps,
                f"{label} task schema cannot resume automatically; task records were preserved.",
            )
            return "blocked", set()
        if kind not in {TASK_PLAN_KIND_TYPED, TASK_PLAN_KIND_STRUCTURED}:
            self._block_unsupported_task_schema(
                task, steps, "Task plan kind is unsupported; automatic execution is blocked."
            )
            return "blocked", set()
        state = metadata.get("task_plan_state")
        if state == TASK_PLAN_STATE_CLARIFICATION:
            if not steps and task.status == TaskStatus.WAITING.value:
                return "waiting", set()
            self._block_unsupported_task_schema(
                task, steps, "Clarification task contains executable steps before plan approval."
            )
            return "blocked", set()
        if state != TASK_PLAN_STATE_READY:
            self._block_unsupported_task_schema(
                task, steps, "Task plan is incomplete; automatic execution is blocked."
            )
            return "blocked", set()

        manifest = metadata.get("step_manifest")
        manifest_fingerprint = metadata.get("step_manifest_fingerprint")
        current_manifest = _task_step_manifest(steps)
        if (
            not isinstance(manifest, list)
            or not isinstance(manifest_fingerprint, str)
            or manifest != current_manifest
            or _task_fingerprint(manifest) != manifest_fingerprint
        ):
            self._block_unsupported_task_schema(
                task, steps, "Persisted task steps no longer match their schema fingerprint."
            )
            return "blocked", set()
        if not steps:
            self._block_unsupported_task_schema(
                task, steps, "Task has no executable steps; automatic execution is blocked."
            )
            return "blocked", set()

        ids = [step.step_id for step in steps]
        index_by_id = {step.step_id: step.step_index for step in steps}
        if len(ids) != len(set(ids)):
            self._block_unsupported_task_schema(task, steps, "Persisted task has duplicate step IDs.")
            return "blocked", set()
        for step in steps:
            if any(dep not in index_by_id or dep == step.step_id for dep in step.depends_on):
                self._block_unsupported_task_schema(
                    task, steps, "Persisted task dependency references a missing step or itself."
                )
                return "blocked", set()
        try:
            _ordered_steps_by_dependencies(steps)
        except ValueError as error:
            self._block_unsupported_task_schema(task, steps, str(error))
            return "blocked", set()

        confirmation_required: set[str] = set()
        registry = getattr(executor, "registry", None)
        if registry is None:
            self._block_unsupported_task_schema(task, steps, "No registered ToolExecutor is available.")
            return "blocked", set()

        try:
            from core.task_acceptance import acceptance_steps
            acceptance, execution_steps = acceptance_steps(task, steps)
            for _criterion, check_step in acceptance:
                if check_step.status == StepStatus.COMPLETED.value:
                    continue
                tool = registry.get(check_step.tool)
                if (tool is None or executor.check(check_step.tool)
                        or executor._validate(tool, check_step.arguments)
                        or getattr(getattr(tool, "side_effect", None), "value", None) != SideEffect.READ_ONLY.value):
                    raise ValueError("artifact verifier is unavailable or not allowed")
        except ValueError as error:
            self._block_unsupported_task_schema(task, steps, str(error))
            return "blocked", set()

        if kind == TASK_PLAN_KIND_TYPED:
            try:
                from core.action_pipeline import PolicyDecision, PolicyPreflight, TypedTaskPlan

                typed_plan = TypedTaskPlan.from_dict(metadata.get("typed_task_plan"))
                if typed_plan.constraints.requires_confirmation:
                    confirmation_required.update(step.step_id for _criterion, step in acceptance)
                if typed_plan.request_fingerprint != _task_fingerprint({"request": task.goal}):
                    raise ValueError("typed plan request fingerprint does not match the task goal")
                if len(typed_plan.steps) != len(execution_steps):
                    raise ValueError("typed plan step count does not match persisted task steps")
                preflight = PolicyPreflight(registry)
                for typed_step, durable_step in zip(typed_plan.steps, execution_steps):
                    action = typed_step.typed_action
                    if (
                        typed_step.step_id != durable_step.step_id
                        or action.capability_id != durable_step.tool
                        or action.arguments != durable_step.arguments
                        or typed_step.depends_on != tuple(durable_step.depends_on)
                        or action.verification_required != durable_step.verification_required
                        or typed_step.tool_side_effect != durable_step.side_effect
                    ):
                        raise ValueError("typed plan does not match its persisted ToolRuntime steps")
                    # A completed step is historical execution evidence. Its
                    # capability may have been removed after it ran; only the
                    # remaining steps need to be executable under the current
                    # registry and policy. Integrity and persisted-plan binding
                    # above are still checked for every step.
                    if durable_step.status == StepStatus.COMPLETED.value:
                        continue
                    decision = preflight.evaluate(
                        action, typed_step.intent, typed_plan.constraints, executor
                    )
                    if decision.decision is PolicyDecision.BLOCK:
                        raise ValueError(decision.message or decision.code)
                    tool = registry.get(action.capability_id)
                    risk = getattr(getattr(tool, "risk", None), "value", getattr(tool, "risk", ""))
                    if (
                        decision.decision is PolicyDecision.REQUIRE_CONFIRMATION
                        or typed_step.requires_confirmation
                        or str(risk).casefold() == "dangerous"
                    ):
                        confirmation_required.add(durable_step.step_id)
            except Exception as error:
                self._block_unsupported_task_schema(
                    task, steps, f"Typed task preflight failed; no step was dispatched: {error}"
                )
                return "blocked", set()
        else:
            if metadata.get("typed_task_plan") is not None:
                self._block_unsupported_task_schema(
                    task, steps, "Caller-structured task contains unexpected typed plan metadata."
                )
                return "blocked", set()
            step_by_id = {step.step_id: step for step in steps}
            for step in steps:
                # Completed steps cannot dispatch again. Requiring their old
                # tool to remain installed would block safe continuation after
                # an upgrade even though only later steps remain executable.
                if step.status == StepStatus.COMPLETED.value:
                    continue
                tool = registry.get(step.tool)
                if tool is None:
                    if self._allow_missing_tool_synthesis.get():
                        # Fresh caller-structured tasks may use Phase 5B4's
                        # existing recovery gate before dispatch. Restart and
                        # confirmation paths must not restart synthesis from
                        # a persisted plan with an absent capability.
                        continue
                    self._block_unsupported_task_schema(
                        task, steps,
                        f"Caller-structured step {step.step_id} has no registered capability during recovery.",
                    )
                    return "blocked", set()
                if executor.check(step.tool):
                    self._block_unsupported_task_schema(
                        task, steps, f"Caller-structured step {step.step_id} is not allowed by ToolExecutor."
                    )
                    return "blocked", set()
                try:
                    dependency_aliases: set[str] = set()
                    for dependency_id in step.depends_on:
                        dependency = step_by_id[dependency_id]
                        dependency_aliases.update(_dependency_reference_aliases(dependency))
                    preflight_arguments = _arguments_for_schema_preflight(
                        step.arguments, tool, dependency_aliases
                    )
                    problem = executor._validate(tool, preflight_arguments)
                except Exception as error:
                    problem = str(error)
                if problem:
                    self._block_unsupported_task_schema(
                        task, steps, f"Caller-structured step {step.step_id} failed schema validation."
                    )
                    return "blocked", set()
                risk = getattr(getattr(tool, "risk", None), "value", getattr(tool, "risk", ""))
                if str(risk).casefold() == "dangerous":
                    confirmation_required.add(step.step_id)

        return "ready", confirmation_required

    def resume_task(self, task_id: str) -> Tuple[Optional[DurableTask], List[DurableStep]]:
        """
        Rehydrates a task after disconnect or restart.
        If the task was PAUSED, resets status to READY so execution can resume.
        Identifies settled steps vs unexecuted/unsettled steps.
        """
        task = self.get_task(task_id)
        if not task:
            return None, []

        if TaskStatus(task.status).is_terminal:
            return task, self.list_steps(task_id)

        version = task.metadata.get("task_schema_version") if isinstance(task.metadata, dict) else None
        if type(version) is not int or version != TASK_SCHEMA_VERSION:
            task = self._block_unsupported_task_schema(
                task, self.list_steps(task_id),
                "Legacy or unsupported task schema cannot be resumed automatically.",
            )
            return task, self.list_steps(task_id)
        if task.metadata.get("task_plan_state") == TASK_PLAN_STATE_CLARIFICATION:
            return task, self.list_steps(task_id)

        if task.status == TaskStatus.PAUSED.value:
            self.update_task_status(task_id, TaskStatus.READY.value)
            self._emit_task_event(task_id, "TASK_RESUMED", status=TaskStatus.READY.value)
            task = self.get_task(task_id)

        steps = self.list_steps(task_id)
        return task, steps

    def acknowledge_user_mediated_step(self, task_id: str) -> DurableTask:
        """Settle the system-UI handoff after the caller explicitly returns.

        This marks only the request-to-open-system-UI step as complete. A
        later observation step must still establish the requested device state.
        """
        task = self.get_task(task_id)
        if (
            task is None
            or task.status != TaskStatus.WAITING.value
            or task.recovery_state != "WAITING_FOR_USER"
            or not task.current_step_id
        ):
            raise ValueError("task is not waiting for a user-mediated step")
        step = self.get_step(task.current_step_id)
        if (
            step is None
            or step.status != StepStatus.WAITING.value
            or not _requires_user_action(step.result)
        ):
            raise ValueError("persisted user-mediated handoff is missing or malformed")
        self.update_step(
            step.step_id,
            StepStatus.COMPLETED.value,
            result={**step.result, "user_returned": True, "handoff_completed": True},
            evidence=step.evidence,
        )
        self.update_task_status(
            task_id, TaskStatus.READY.value, error="", recovery_state="", current_step_id="",
        )
        self._emit_task_event(
            task_id, "TASK_USER_MEDIATED_RETURNED", step_id=step.step_id,
            status=TaskStatus.READY.value,
        )
        return self.get_task(task_id) or task

    def execute_compound_task_async(
        self,
        task_id: str,
        executor: ToolExecutor,
        interactive: Optional[bool] = None,
    ) -> threading.Thread:
        """
        Runs execute_compound_task asynchronously in a background daemon thread
        managed by TaskWorkerManager so that thread panics are cleanly caught
        and recorded to SQLite.
        """
        return self.workers.submit(task_id, executor, interactive=interactive)

    def _fail_plan_condition(self, task_id: str, step: DurableStep, reason: str) -> DurableTask:
        result = {
            "ok": False,
            "status": ToolStatus.FAILED.value,
            "error": reason,
            "error_code": "PLAN_CONDITION_NOT_SATISFIED",
            "execution": "not_attempted",
        }
        self.update_step(step.step_id, StepStatus.FAILED.value, result=result)
        self.update_task_status(
            task_id,
            TaskStatus.FAILED.value,
            error=f"Step '{step.name}' was not dispatched: {reason}",
            current_step_id=step.step_id,
        )
        self._emit_task_event(task_id, "TASK_STEP_BLOCKED_BY_CONDITION", step_id=step.step_id, status=TaskStatus.FAILED.value)
        return self.get_task(task_id)  # type: ignore

    def run_all_ready_steps(self, executor: ToolExecutor) -> int:
        """Dispatch ready durable tasks without replaying already-running work."""
        if executor is None:
            return 0

        dispatched = 0
        for task in self.list_active_tasks():
            # The batch coordinator owns member admission and interactive HITL.
            from agent.overnight import membership
            if membership(self, task.task_id) is not None:
                continue
            if task.status not in {
                TaskStatus.CREATED.value,
                TaskStatus.PENDING.value,
                TaskStatus.READY.value,
            }:
                continue
            if self.workers.is_running(task.task_id):
                continue
            self.execute_compound_task_async(task.task_id, executor)
            dispatched += 1
        return dispatched

    def resume_all_active(self, executor: ToolExecutor) -> List[DurableTask]:
        """Serialize restart reconciliation within this server process."""
        with _RESUME_ALL_ACTIVE_LOCK:
            return self._resume_all_active_locked(executor)

    def recover_task(self, task_id: str, executor: ToolExecutor) -> DurableTask:
        """Reconcile one inactive task without touching unrelated task records."""
        with _RESUME_ALL_ACTIVE_LOCK:
            task = self.get_task(task_id)
            if task is None:
                raise ValueError(f"Unknown task: {task_id}")
            if TaskStatus(task.status).is_terminal or task.status == TaskStatus.PAUSED.value:
                return task
            results = self._resume_all_active_locked(executor, tasks=[task])
            return results[0] if results else (self.get_task(task_id) or task)

    def _is_locally_active(self, task_id: str) -> bool:
        with self._execution_lock:
            return task_id in self._active_executions or self.workers.is_running(task_id)

    def recovery_status(self, task_id: str) -> Dict[str, Any]:
        """Read-only recovery projection; never expose raw arguments or result data."""
        task = self.get_task(task_id)
        if task is None:
            raise ValueError(f"Unknown task: {task_id}")
        active = self._is_locally_active(task_id)
        steps = self.list_steps(task_id)
        if active:
            next_action = "WAIT_FOR_ACTIVE_WORKER"
        elif task.status == TaskStatus.UNKNOWN.value or any(x.status == StepStatus.UNKNOWN.value for x in steps):
            next_action = "RECONCILE_WITH_EVIDENCE"
        elif TaskStatus(task.status).is_terminal:
            next_action = "NONE"
        elif task.status == TaskStatus.PAUSED.value:
            next_action = "RESUME_EXPLICITLY"
        elif task.recovery_state == "WAITING_FOR_USER" and task.status == TaskStatus.WAITING.value:
            next_action = "RETURN_FROM_USER_ACTION"
        elif task.status == TaskStatus.WAITING.value:
            next_action = "RESOLVE_PENDING_INPUT"
        else:
            next_action = "RECOVER"
        return {
            "task_id": task_id, "status": task.status, "worker_active": active,
            "next_action": next_action,
            "steps": [self._step_recovery_status(x) for x in steps],
        }

    @staticmethod
    def _step_recovery_status(step) -> Dict[str, Any]:
        policy = step.retry_policy if isinstance(step.retry_policy, dict) else {}
        result = step.result if isinstance(step.result, dict) else {}
        due = result.get("retry_not_before")
        maximum = policy.get("max_attempts", 3)
        return {
            "step_id": step.step_id, "status": step.status, "attempts": step.attempt,
            "max_attempts": maximum if type(maximum) is int and 1 <= maximum <= MAX_MAX_ATTEMPTS else None,
            "retry_not_before": due if type(due) in (int, float) and math.isfinite(due) else None,
        }

    @staticmethod
    def _completed_step_context(steps) -> Dict[str, Any]:
        context = {}
        for step in steps:
            if step.status != StepStatus.COMPLETED.value:
                continue
            payload = {}
            for key in ("data", "output"):
                if isinstance(step.result.get(key), dict):
                    payload.update(step.result[key])
            payload.update(step.result)
            for alias in (f"step_{step.step_index}", step.name, step.step_id):
                context[alias] = payload
        return context

    @staticmethod
    def _probe_verdict(value) -> Optional[bool]:
        if type(value) is bool:
            return value
        if isinstance(value, ToolResult):
            observed = {e.verified for e in value.evidence
                        if getattr(e.kind, "value", e.kind) in {"POSTCONDITION", "OBSERVATION"}
                        and type(e.verified) is bool}
            if len(observed) == 1:
                return next(iter(observed))
            if len(observed) > 1:
                return None
            if value.status == ToolStatus.SUCCESS.value:
                return True
            # A failed observation transport does not prove the postcondition false.
        return None

    def _resume_all_active_locked(self, executor: ToolExecutor, *, tasks=None) -> List[DurableTask]:
        """Reconcile crash windows before the existing execution claim admits work."""
        resumed = []
        for task in self.list_active_tasks() if tasks is None else tasks:
            from agent.overnight import membership
            if membership(self, task.task_id) is not None:
                # Batch startup settles interrupted effects without replay. Manual
                # evidence settlement remains available through the existing API.
                resumed.append(task)
                continue
            if self._is_locally_active(task.task_id):
                resumed.append(self.get_task(task.task_id) or task)
                continue
            steps = self.list_steps(task.task_id)
            inflight = any(x.status in {StepStatus.RUNNING.value, StepStatus.VERIFYING.value} for x in steps)
            if not inflight and self._expire_task_if_needed(task.task_id, task=task):
                resumed.append(self.get_task(task.task_id) or task)
                continue
            schema_state, _ = self._validate_task_for_execution(task, steps, executor)
            if schema_state != "ready":
                resumed.append(self.get_task(task.task_id) or task)
                continue
            if task.status == TaskStatus.WAITING.value and task.recovery_state == "WAITING_FOR_USER":
                resumed.append(task)
                continue
            ambiguous = any(x.status == StepStatus.UNKNOWN.value for x in steps)
            failed = any(x.status == StepStatus.FAILED.value for x in steps)
            for step in steps:
                if step.status in {StepStatus.RUNNING.value, StepStatus.VERIFYING.value}:
                    side_effect = str(getattr(step.side_effect, "value", step.side_effect)).split(".")[-1]
                    repeatable = side_effect in SideEffect._value2member_map_ and SideEffect(side_effect).repeatable
                    if repeatable and step.status != StepStatus.VERIFYING.value:
                        self.update_step(step.step_id, StepStatus.PENDING.value)
                        continue
                    verdict, probe = None, None
                    tool = executor.registry.get(step.tool) if executor and executor.registry else None
                    if tool is not None and callable(getattr(tool, "verify", None)):
                        try:
                            context = self._completed_step_context(steps)
                            arguments = CompoundTaskPlanner.substitute_parameters(step.arguments, context)
                            arguments = _resolve_step_output_references(arguments, context)
                            probe = call_with_timeout(lambda: tool.verify(**arguments), min(step.timeout_seconds, 30.0), step.tool + ".verify")
                            verdict = self._probe_verdict(probe)
                        except Exception as error:
                            logger.warning("Recovery probe for %s inconclusive: %s", step.step_id, error)
                    if verdict is True:
                        result = dict(step.result or {})
                        result.update({"ok": True, "status": ToolStatus.SUCCESS.value, "verified_by_probe": True})
                        if isinstance(probe, ToolResult):
                            result.update({"data": probe.data, "output": probe.output})
                        self.update_step(step.step_id, StepStatus.COMPLETED.value, result=result, evidence=[{
                            "kind": EvidenceKind.POSTCONDITION.value, "source": step.tool + ".verify",
                            "verified": True, "reference": step.step_id,
                            "detail": "Postcondition observed during restart reconciliation",
                        }])
                        steps = self.list_steps(task.task_id)
                    elif verdict is False:
                        self.update_step(step.step_id, StepStatus.FAILED.value,
                                         result={"ok": False, "status": ToolStatus.FAILED.value, "error": "Recovery postcondition was false"})
                        failed = True
                    else:
                        self.update_step(step.step_id, StepStatus.UNKNOWN.value,
                                         result={"ok": False, "status": ToolStatus.UNKNOWN.value, "error": "Interrupted execution requires evidence reconciliation"})
                        ambiguous = True
                elif step.status == StepStatus.WAITING.value:
                    confirmation = self.get_confirmation_for_step(step.step_id)
                    if confirmation is not None:
                        if confirmation.status == "APPROVED":
                            self.update_step(step.step_id, StepStatus.PENDING.value)
                        elif confirmation.status in {"REJECTED", "EXPIRED", "CANCELLED", "INVALIDATED", "CONSUMED"}:
                            self.update_step(step.step_id, StepStatus.FAILED.value)
                            failed = True
                    elif self.get_pending_clarification_for_task(task.task_id) is None:
                        # Existing capability synthesis can be retried through its normal validator.
                        self.update_step(step.step_id, StepStatus.PENDING.value)
            if ambiguous or failed:
                self.update_task_status(task.task_id, TaskStatus.UNKNOWN.value if ambiguous else TaskStatus.FAILED.value,
                                        error="Interrupted task requires manual verification and evidence reconciliation" if ambiguous else "Recovery confirmed a failed step",
                                        recovery_state="REQUIRES_MANUAL_VERIFICATION" if ambiguous else "RECOVERY_FAILED")
                resumed.append(self.get_task(task.task_id))
                continue
            if task.status == TaskStatus.WAITING.value:
                pending = self.get_pending_confirmation_for_task(task.task_id)
                clarification = self.get_pending_clarification_for_task(task.task_id)
                if pending is not None or clarification is not None:
                    resumed.append(self.get_task(task.task_id))
                    continue
            refreshed = self.list_steps(task.task_id)
            if refreshed and all(x.status == StepStatus.COMPLETED.value for x in refreshed):
                self.update_task_status(task.task_id, TaskStatus.COMPLETED.value, recovery_state="ALL_STEPS_COMPLETED")
                self._emit_task_event(task.task_id, "TASK_COMPLETED", status=TaskStatus.COMPLETED.value)
            elif not self._expire_task_if_needed(task.task_id):
                if task.status in {TaskStatus.RUNNING.value, TaskStatus.VERIFYING.value, TaskStatus.RECOVERING.value, TaskStatus.WAITING.value}:
                    self.update_task_status(task.task_id, TaskStatus.READY.value)
                self.execute_compound_task(task.task_id, executor)
            resumed.append(self.get_task(task.task_id) or task)
        return resumed

    def _wait_for_step_retry(self, task_id: str, step: DurableStep) -> bool:
        due = step.result.get("retry_not_before", 0) if isinstance(step.result, dict) else None
        if (isinstance(due, bool) or not isinstance(due, (float, int))
                or not math.isfinite(due) or due > time.time() + MAX_BACKOFF):
            self.update_task_status(task_id, TaskStatus.UNKNOWN.value, error="Invalid durable retry deadline", recovery_state="REQUIRES_MANUAL_VERIFICATION")
            return False
        while True:
            task = self.get_task(task_id)
            if not self._overnight_allowed(task_id, pause=True):
                return False
            if task is None or TaskStatus(task.status).is_terminal or task.status == TaskStatus.PAUSED.value:
                return False
            if self._expire_task_if_needed(task_id, task=task):
                return False
            remaining = due - time.time()
            if remaining <= 0:
                return True
            time.sleep(min(remaining, 0.05))

    def _update_step_tool_name(self, step_id: str, tool_name: str) -> None:
        with db_lock:
            with self._session_factory() as session:
                record = session.get(DurableStepRecord, step_id)
                if record:
                    record.tool = tool_name
                    record.updated_at = timestamp_now()
                    session.commit()

    def _maybe_recover_step_capability(
        self,
        task: DurableTask,
        step: DurableStep,
        executor: ToolExecutor,
        resolved_args: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, str]:
        """
        Phase 5B.4: Autonomous Capability Gap Recovery for Durable Task Steps.

        When a step's required capability/tool is missing:
        1. Evaluate gap synthesizability via CapabilityGapEngine.
        2. Evaluate deterministic safety & platform eligibility via AutonomousSynthesisPolicy.
        3. If eligible:
           - Checkpoint step.status = WAITING, task.status = WAITING.
           - Execute existing ToolSynthesisEngine.synthesize_and_promote().
           - On promotion: step.status = RUNNING, task.status = RUNNING.
           - Return (True, "") to resume execution of the SAME step via ToolExecutor.
        4. If not eligible or synthesis fails:
           - Return (False, reason) without false success.
        """
        if self.synthesis_engine is None:
            return False, "Synthesis engine not configured"

        cap_query = (step.capability or step.tool or step.name or "").strip()
        if not cap_query:
            return False, "Step specifies no capability, tool, or name"

        # Resolve or configure gap engine with executor's registry
        gap_engine = self.gap_engine
        if gap_engine is None:
            from core.capabilities.discovery import SkillDiscovery
            from core.capabilities.gap import CapabilityGapEngine
            gap_engine = CapabilityGapEngine(discovery=SkillDiscovery(), registry=executor.registry)
        else:
            gap_engine.registry = executor.registry

        try:
            match_state, gap = gap_engine.evaluate_capability(cap_query)
        except Exception as eval_err:
            logger.warning("Capability gap evaluation error for '%s': %s", cap_query, eval_err)
            return False, f"Gap evaluation error: {eval_err}"

        if (gap is None or not gap.is_synthesizable) and step.tool and not executor.registry.has(step.tool):
            import sys
            from core.capabilities.gap import CapabilityGap, CapabilityMatchState, GapStatus, new_gap_id
            gap = CapabilityGap(
                gap_id=new_gap_id(),
                requested_capability=step.capability or f"custom.{step.tool}",
                intent=step.name or step.tool,
                reason=f"Step requires tool '{step.tool}' which is not registered in executor registry",
                match_state=CapabilityMatchState.SYNTHESIZABLE.value,
                platform="win32" if sys.platform == "win32" else "linux",
                status=GapStatus.IDENTIFIED.value,
            )

        if gap is None or not gap.is_synthesizable:
            logger.info("Step %s gap '%s' is not synthesizable (match_state=%s)", step.step_id, cap_query, match_state)
            return False, f"Gap not synthesizable ({match_state})"

        # Propagate step argument specifications into gap requirements so synthesized tool matches step schema
        eff_args = resolved_args if resolved_args is not None else step.arguments
        if eff_args and not gap.required_input:
            def _infer_type(val: Any) -> str:
                if isinstance(val, bool):
                    return "boolean"
                if isinstance(val, int):
                    return "integer"
                if isinstance(val, float):
                    return "number"
                if isinstance(val, dict):
                    return "object"
                if isinstance(val, list):
                    return "array"
                return "string"

            gap.required_input = {
                k: {
                    "type": _infer_type(v),
                    "description": f"Input argument '{k}' required by step",
                }
                for k, v in eff_args.items()
            }

        # Bound maximum dynamic tools per task to prevent runaway recursion
        task_meta = task.metadata or {}
        synth_count = task_meta.get("_synthesis_count", 0)
        max_synths_per_task = 3
        if synth_count >= max_synths_per_task:
            logger.warning("Task %s exceeded maximum synthesis limit (%d)", task.task_id, max_synths_per_task)
            return False, f"Maximum capability synthesis limit reached ({max_synths_per_task} per task)"

        # Check synthesis policy eligibility
        if self.synthesis_policy is not None:
            eligible, reason = self.synthesis_policy.is_eligible(
                gap, depth=0, registry=executor.registry
            )
            if not eligible:
                logger.info("Step %s gap %s not eligible for synthesis: %s", step.step_id, gap.gap_id, reason)
                return False, f"Synthesis policy rejected: {reason}"

        # Persist WAITING state during synthesis
        self.update_step(step.step_id, StepStatus.WAITING.value)
        self.update_task_status(
            task.task_id,
            TaskStatus.WAITING.value,
            recovery_state=f"SYNTHESIZING_CAPABILITY:{gap.requested_capability}",
            current_step_id=step.step_id,
        )
        self._emit_task_event(
            task.task_id,
            "TASK_STEP_WAITING",
            step_id=step.step_id,
            status=StepStatus.WAITING.value,
            detail=f"Synthesizing capability {gap.requested_capability}",
        )

        cap_name = gap.requested_capability
        lock_acquired = True
        wait_event = None
        if self.synthesis_policy is not None and hasattr(self.synthesis_policy, "acquire_synthesis_lock"):
            lock_acquired, wait_event = self.synthesis_policy.acquire_synthesis_lock(cap_name)

        if not lock_acquired and wait_event is not None:
            logger.info("Task %s step %s waiting for concurrent synthesis of %s...", task.task_id, step.step_id, cap_name)
            wait_event.wait(timeout=60.0)
            target_tool_name = cap_name.replace(".", "_").replace("-", "_").lower()
            if executor.registry and (executor.registry.has(target_tool_name) or (step.tool and executor.registry.has(step.tool))):
                if not step.tool or not executor.registry.has(step.tool):
                    step.tool = target_tool_name
                    self._update_step_tool_name(step.step_id, target_tool_name)
                self.update_step(step.step_id, StepStatus.PENDING.value)
                self.update_task_status(task.task_id, TaskStatus.RUNNING.value, recovery_state="", current_step_id=step.step_id)
                self._emit_task_event(task.task_id, "TASK_STEP_RESUMED", step_id=step.step_id, status=StepStatus.PENDING.value)
                return True, ""
            else:
                self.update_step(step.step_id, StepStatus.FAILED.value)
                self.update_task_status(task.task_id, TaskStatus.FAILED.value, error=f"Concurrent synthesis of {cap_name} timed out or failed")
                return False, f"Concurrent synthesis of {cap_name} failed"

        try:
            target_tool_name = cap_name.replace(".", "_").replace("-", "_").lower()
            if executor.registry and (executor.registry.has(target_tool_name) or (step.tool and executor.registry.has(step.tool))):
                logger.info("Tool '%s' already registered in registry; skipping synthesis", target_tool_name)
                if not step.tool or not executor.registry.has(step.tool):
                    step.tool = target_tool_name
                    self._update_step_tool_name(step.step_id, target_tool_name)
                self.update_step(step.step_id, StepStatus.PENDING.value)
                self.update_task_status(task.task_id, TaskStatus.RUNNING.value, recovery_state="", current_step_id=step.step_id)
                self._emit_task_event(task.task_id, "TASK_STEP_RESUMED", step_id=step.step_id, status=StepStatus.PENDING.value)
                return True, ""

            logger.info(
                "Task %s step %s initiating autonomous synthesis for gap %s: capability='%s', intent='%s'",
                task.task_id,
                step.step_id,
                gap.gap_id,
                cap_name,
                cap_query,
            )

            # Ensure builder registers into executor's registry
            if hasattr(self.synthesis_engine, "builder") and self.synthesis_engine.builder:
                self.synthesis_engine.builder.registry = executor.registry

            if not isinstance(task.metadata, dict):
                task.metadata = {}
            task.metadata["_synthesis_count"] = synth_count + 1

            tool, report, synth_res = self.synthesis_engine.synthesize_and_promote(
                gap, approver="autonomous_policy"
            )

            if tool is not None:
                logger.info(
                    "Task %s step %s autonomous synthesis succeeded: promoted tool '%s' (v%s)",
                    task.task_id,
                    step.step_id,
                    tool.name,
                    getattr(tool, "version", 1),
                )
                if not step.tool or not executor.registry.has(step.tool):
                    step.tool = tool.name
                    self._update_step_tool_name(step.step_id, tool.name)

                # Transition back to PENDING:
                self.update_step(step.step_id, StepStatus.PENDING.value)
                self.update_task_status(task.task_id, TaskStatus.RUNNING.value, recovery_state="", current_step_id=step.step_id)
                self._emit_task_event(task.task_id, "TASK_STEP_RESUMED", step_id=step.step_id, status=StepStatus.PENDING.value)
                return True, ""
            else:
                failure_detail = (
                    synth_res.failure_reason
                    if synth_res and hasattr(synth_res, "failure_reason") and synth_res.failure_reason
                    else (str(report.errors) if report and report.errors else "Synthesis failed")
                )
                logger.warning(
                    "Task %s step %s autonomous synthesis failed for '%s': %s",
                    task.task_id,
                    step.step_id,
                    cap_name,
                    failure_detail,
                )
                self.update_step(
                    step.step_id,
                    StepStatus.FAILED.value,
                    result={"error": failure_detail, "error_code": "SYNTHESIS_FAILED"},
                )
                self.update_task_status(
                    task.task_id,
                    TaskStatus.FAILED.value,
                    error=f"Step '{step.name}' capability synthesis failed: {failure_detail}",
                    current_step_id=step.step_id,
                )
                self._emit_task_event(task.task_id, "TASK_STEP_FAILED", step_id=step.step_id, status=TaskStatus.FAILED.value)
                return False, failure_detail
        finally:
            if lock_acquired and self.synthesis_policy is not None and hasattr(self.synthesis_policy, "release_synthesis_lock"):
                self.synthesis_policy.release_synthesis_lock(cap_name)

    def execute_compound_task(self, task_id: str, executor: ToolExecutor,
                              interactive: Optional[bool] = None) -> DurableTask:
        with self._execution_lock:
            already_active = task_id in self._active_executions
            if not already_active:
                self._active_executions.add(task_id)
        if already_active:
            # Never read SQLite while holding the execution-set lock: reporting
            # holds db_lock while checking worker activity in the other order.
            task = self.get_task(task_id)
            if task is None:
                raise ValueError(f"Unknown task: {task_id}")
            return task
        try:
            return self._execute_compound_task_owned(task_id, executor, interactive)
        finally:
            with self._execution_lock:
                self._active_executions.discard(task_id)

    def _execute_compound_task_owned(
        self,
        task_id: str,
        executor: ToolExecutor,
        interactive: Optional[bool] = None,
    ) -> DurableTask:
        """
        Executes compound multi-step task with checkpointing, context parameter substitution,
        and idempotency-aware retry.
        Survives interruption and never blindly repeats mutating unknowns.
        """
        task = self.get_task(task_id)
        if not task:
            raise ValueError(f"Unknown task: {task_id}")

        if TaskStatus(task.status).is_terminal:
            return task

        if not self._overnight_allowed(task_id):
            return task
        from agent.overnight import membership, dispatch_deadline
        overnight = membership(self, task_id) is not None
        if overnight:
            interactive = True

        # A second caller that observes RUNNING must not join or repeat the
        # active execution. Process-restart recovery explicitly transitions a
        # reconciled task to READY before entering this method again.
        if task.status == TaskStatus.RUNNING.value:
            return task

        if self._expire_task_if_needed(task_id, task=task):
            return self.get_task(task_id) or task

        if task.status not in {
            TaskStatus.CREATED.value,
            TaskStatus.PENDING.value,
            TaskStatus.READY.value,
        }:
            return task

        steps = self.list_steps(task_id)
        synthesis_token = self._allow_missing_tool_synthesis.set(not overnight)
        try:
            schema_state, confirmation_steps = self._validate_task_for_execution(
                task, steps, executor
            )
        finally:
            self._allow_missing_tool_synthesis.reset(synthesis_token)
        if schema_state != "ready":
            return self.get_task(task_id) or task

        if any(s.status in {StepStatus.RUNNING.value, StepStatus.VERIFYING.value, StepStatus.UNKNOWN.value} for s in steps):
            self.update_task_status(task_id, TaskStatus.UNKNOWN.value,
                                    error="Unresolved step state requires recovery before dispatch",
                                    recovery_state="REQUIRES_MANUAL_VERIFICATION")
            return self.get_task(task_id) or task
        if any(s.status == StepStatus.FAILED.value for s in steps):
            self.update_task_status(task_id, TaskStatus.FAILED.value, error="A persisted step already failed")
            return self.get_task(task_id) or task
        if not self._claim_task_execution(task_id):
            return self.get_task(task_id) or task
        self._emit_task_event(task_id, "TASK_STARTED", status=TaskStatus.RUNNING.value)
        steps = _ordered_steps_by_dependencies(self.list_steps(task_id))

        typed_step_by_id: dict[str, Any] = {}
        if task.metadata.get("task_plan_kind") == TASK_PLAN_KIND_TYPED:
            try:
                from core.action_pipeline import TypedTaskPlan

                typed_plan = TypedTaskPlan.from_dict(task.metadata.get("typed_task_plan"))
                typed_step_by_id = {item.step_id: item for item in typed_plan.steps}
            except Exception as error:
                return self._block_unsupported_task_schema(
                    task, steps, f"Typed plan could not be restored before execution: {error}"
                )

        # Context accumulator for inter-step parameter substitution: ${step_0.field}
        step_context: Dict[str, Any] = {}
        for s in steps:
            current_task = self.get_task(task_id)
            if current_task and TaskStatus(current_task.status).is_terminal:
                return current_task
            if current_task and current_task.status == TaskStatus.PAUSED.value:
                return current_task
            if self._expire_task_if_needed(task_id, task=current_task):
                return self.get_task(task_id) or current_task or task

            if s.status == StepStatus.COMPLETED.value:
                payload = {}
                if isinstance(s.result.get("data"), dict):
                    payload.update(s.result["data"])
                if isinstance(s.result.get("output"), dict):
                    payload.update(s.result["output"])
                payload.update(s.result)
                if "output" in s.result:
                    payload["output"] = s.result["output"]
                step_context[f"step_{s.step_index}"] = payload
                step_context[s.name] = payload
                step_context[s.step_id] = payload

        for step in steps:
            if not self._overnight_allowed(task_id, pause=True):
                return self.get_task(task_id) or task
            # Check if task was paused by operator
            current_task = self.get_task(task_id)
            if current_task and current_task.status == TaskStatus.PAUSED.value:
                return current_task

            # Idempotency checkpoint: skip steps that are already completed!
            if step.status == StepStatus.COMPLETED.value:
                continue

            # Check dependencies: if any dependent step failed, skip or fail
            if step.depends_on:
                for dep_id in step.depends_on:
                    dep_step = self.get_step(dep_id)
                    if dep_step and dep_step.status != StepStatus.COMPLETED.value:
                        self.update_step(step.step_id, StepStatus.SKIPPED.value)
                        self.update_task_status(
                            task_id,
                            TaskStatus.FAILED.value,
                            error=f"Dependency '{dep_step.name}' did not complete successfully.",
                        )
                        self._emit_task_event(task_id, "TASK_STEP_FAILED", step_id=step.step_id, status=TaskStatus.FAILED.value)
                        return self.get_task(task_id)  # type: ignore

            typed_step = typed_step_by_id.get(step.step_id)
            if typed_step is not None:
                context = step_context
                if typed_step.run_if is not None:
                    condition_value = _evaluate_plan_condition(typed_step.run_if, context)
                    if condition_value is False:
                        self.update_step(
                            step.step_id, StepStatus.SKIPPED.value,
                            result={"ok": True, "status": "SKIPPED", "reason": "run_if evaluated false"},
                        )
                        self._emit_task_event(task_id, "TASK_STEP_SKIPPED", step_id=step.step_id, status=StepStatus.SKIPPED.value)
                        continue
                    if condition_value is None:
                        return self._fail_plan_condition(
                            task_id, step, "Conditional branch input was missing or unknown."
                        )
                for condition in typed_step.preconditions:
                    condition_value = _evaluate_plan_condition(condition, context)
                    if condition_value is not True:
                        reason = "Required precondition was false." if condition_value is False else "Required precondition was unknown."
                        return self._fail_plan_condition(task_id, step, reason)

            self.update_task_status(task_id, TaskStatus.RUNNING.value, current_step_id=step.step_id)
            self._emit_task_event(task_id, "TASK_STEP_STARTED", step_id=step.step_id, status=StepStatus.RUNNING.value)

            # Parameter substitution from prior step outputs
            try:
                resolved_args = CompoundTaskPlanner.substitute_parameters(
                    step.arguments, step_context
                )
                resolved_args = _resolve_step_output_references(resolved_args, step_context)
            except (UnresolvedParameterError, ValueError, KeyError, IndexError, TypeError) as err:
                res_dict = {
                    "ok": False,
                    "status": ToolStatus.FAILED.value,
                    "error": str(err),
                    "error_code": "UNRESOLVED_PARAMETER",
                }
                self.update_step(step.step_id, StepStatus.FAILED.value, result=res_dict)
                self.update_task_status(
                    task_id,
                    TaskStatus.FAILED.value,
                    error=f"Step '{step.name}' failed parameter substitution: {err}",
                    current_step_id=step.step_id,
                )
                self._emit_task_event(task_id, "TASK_STEP_FAILED", step_id=step.step_id, status=TaskStatus.FAILED.value)
                return self.get_task(task_id)  # type: ignore

            # Check if tool is missing before attempting execution
            tool_name = step.tool
            tool_available = bool(
                tool_name and executor and executor.registry and executor.registry.has(tool_name)
            )

            if not tool_available:
                if self.synthesis_engine is not None and not overnight:
                    recovered, reason = self._maybe_recover_step_capability(
                        task, step, executor, resolved_args=resolved_args
                    )
                    if not recovered:
                        current_task = self.get_task(task_id)
                        if current_task and TaskStatus(current_task.status).is_terminal:
                            return current_task
                        # If policy rejected or not synthesizable, task remains non-terminal
                        # and will fail deterministically at executor.execute below

            # Check confirmation requirements for this step
            tool_obj = executor.registry.get(step.tool) if (executor and executor.registry) else None
            tool_risk = getattr(tool_obj, "risk", None) if tool_obj else None
            is_interactive = (
                interactive
                if interactive is not None
                else (
                    bool(task.metadata.get("interactive_confirmation", False))
                    or getattr(self, "interactive_confirmation", False)
                    or getattr(executor, "interactive_confirmation", False)
                )
            )
            existing_conf = self.get_confirmation_for_step(step.step_id)
            renew_restart_confirmation = bool(overnight and existing_conf is not None
                and existing_conf.status == "INVALIDATED" and existing_conf.decision == "OVERNIGHT_RESTART")
            requires_confirmation = step.step_id in confirmation_steps
            if tool_risk is not None and tool_risk not in executor.policy.auto_approve:
                if is_interactive:
                    requires_confirmation = True
            elif existing_conf is not None:
                # If a confirmation was already issued for this step, it must be validated/consumed
                requires_confirmation = True
            approved_fingerprint = None

            if requires_confirmation:
                conf = None if renew_restart_confirmation else (
                    existing_conf if existing_conf is not None else self.get_confirmation_for_step(step.step_id))
                if conf is None:
                    desc = getattr(tool_obj, "description", "")
                    risk_str = getattr(tool_risk, "value", str(tool_risk))
                    se_str = getattr(getattr(tool_obj, "side_effect", SideEffect.UNKNOWN), "value", "unknown")
                    conf = self.create_confirmation_request(
                        task_id=task_id,
                        step_id=step.step_id,
                        tool=step.tool,
                        risk=risk_str,
                        side_effect=se_str,
                        description=desc,
                        arguments=resolved_args,
                    )
                    self.update_step(step.step_id, StepStatus.WAITING.value)
                    self.update_task_status(
                        task_id,
                        TaskStatus.WAITING.value,
                        current_step_id=step.step_id,
                        error="Waiting for user confirmation",
                        recovery_state="WAITING_FOR_CONFIRMATION",
                    )
                    logger.info("Step %s (%s) requires confirmation; task %s paused in WAITING", step.step_id, step.tool, task_id)
                    return self.get_task(task_id)  # type: ignore

                elif conf.status == "PENDING":
                    self.update_step(step.step_id, StepStatus.WAITING.value)
                    self.update_task_status(
                        task_id,
                        TaskStatus.WAITING.value,
                        current_step_id=step.step_id,
                        error="Waiting for user confirmation",
                        recovery_state="WAITING_FOR_CONFIRMATION",
                    )
                    return self.get_task(task_id)  # type: ignore

                elif conf.status == "REJECTED":
                    res_dict = {
                        "ok": False,
                        "status": ToolStatus.DENIED.value,
                        "error": f"Confirmation rejected: {conf.decision}",
                        "error_code": "CONFIRMATION_REJECTED",
                    }
                    self.update_step(step.step_id, StepStatus.FAILED.value, result=res_dict)
                    self.update_task_status(
                        task_id,
                        TaskStatus.FAILED.value,
                        error=f"Step '{step.name}' confirmation was rejected.",
                        current_step_id=step.step_id,
                    )
                    return self.get_task(task_id)  # type: ignore

                elif conf.status == "APPROVED":
                    current_fp = compute_invocation_fingerprint(task_id, step.step_id, step.tool, resolved_args)
                    expected_fp = conf.fingerprint or compute_invocation_fingerprint(conf.task_id, conf.step_id, conf.tool, conf.arguments)
                    if current_fp != expected_fp:
                        self._invalidate_confirmation(conf.confirmation_id, "Invocation arguments or tool target mismatch")
                        res_dict = {
                            "ok": False,
                            "status": ToolStatus.DENIED.value,
                            "error": "Confirmation invalidated: invocation arguments or tool target do not match confirmed fingerprint.",
                            "error_code": "CONFIRMATION_ARGUMENT_MISMATCH",
                        }
                        self.update_step(step.step_id, StepStatus.FAILED.value, result=res_dict)
                        self.update_task_status(
                            task_id,
                            TaskStatus.FAILED.value,
                            error=f"Step '{step.name}' confirmation invalidated due to argument mismatch.",
                            current_step_id=step.step_id,
                        )
                        return self.get_task(task_id)  # type: ignore

                    consumed = self._mark_confirmation_consumed(conf.confirmation_id)
                    if not consumed:
                        res_dict = {
                            "ok": False,
                            "status": ToolStatus.DENIED.value,
                            "error": "Confirmation is already consumed or cannot be used.",
                            "error_code": "CONFIRMATION_REPLAY_REJECTED",
                        }
                        self.update_step(step.step_id, StepStatus.FAILED.value, result=res_dict)
                        self.update_task_status(
                            task_id,
                            TaskStatus.FAILED.value,
                            error=f"Step '{step.name}' confirmation cannot be consumed again.",
                            current_step_id=step.step_id,
                        )
                        return self.get_task(task_id)  # type: ignore
                    approved_fingerprint = expected_fp

                else:
                    res_dict = {
                        "ok": False,
                        "status": ToolStatus.DENIED.value,
                        "error": f"Confirmation is already {conf.status}; cannot be reused.",
                        "error_code": "CONFIRMATION_REPLAY_REJECTED",
                    }
                    self.update_step(step.step_id, StepStatus.FAILED.value, result=res_dict)
                    self.update_task_status(
                        task_id,
                        TaskStatus.FAILED.value,
                        error=f"Step '{step.name}' cannot reuse {conf.status} confirmation.",
                        current_step_id=step.step_id,
                    )
                    return self.get_task(task_id)  # type: ignore

            # Resolve retry policy
            max_attempts = int(step.retry_policy.get("max_attempts", 3))
            backoff_sec = float(step.retry_policy.get("backoff", 1.0))
            success = False
            last_res = ToolResult(ok=False, tool=step.tool, status=ToolStatus.FAILED.value,
                                  error="Durable retry budget exhausted", error_code="RETRY_BUDGET_EXHAUSTED")
            cancelled_during_dispatch = False

            while step.attempt < max_attempts and not success:
                if not self._wait_for_step_retry(task_id, self.get_step(step.step_id) or step):
                    return self.get_task(task_id) or task
                current_task = self.get_task(task_id)
                if self._expire_task_if_needed(
                    task_id, task=current_task, step_id=step.step_id
                ):
                    return self.get_task(task_id) or current_task or task

                if not self._overnight_allowed(task_id, pause=True):
                    return self.get_task(task_id) or task

                new_attempt = step.attempt + 1
                self.update_step(step.step_id, StepStatus.RUNNING.value, attempt=new_attempt)
                step.attempt = new_attempt

                # Check if task was cancelled concurrently
                current_task = self.get_task(task_id)
                if current_task and current_task.status == TaskStatus.CANCELLED.value:
                    self.update_step(step.step_id, StepStatus.CANCELLED.value)
                    self._emit_task_event(task_id, "TASK_CANCELLED", step_id=step.step_id, status=TaskStatus.CANCELLED.value)
                    return current_task

                cancelled_during_dispatch = False
                confirmation_token = None
                try:
                    confirm_invocation = None
                    if approved_fingerprint is not None:
                        def confirm_invocation(tool, arguments):
                            return compute_invocation_fingerprint(
                                task_id, step.step_id, tool.name, arguments,
                            ) == approved_fingerprint
                    elif requires_confirmation:
                        confirmation_token = current_confirm_callback.set(
                            lambda tool, args: tool.name == step.tool and args == resolved_args
                        )
                    timeout = step.timeout_seconds
                    deadline = current_task.metadata.get("task_deadline_at") if current_task else None
                    if isinstance(deadline, (float, int)) and not isinstance(deadline, bool):
                        timeout = min(timeout, max(0.001, deadline - time.time()))
                    if overnight:
                        timeout = min(timeout, max(0.001, dispatch_deadline(self, task_id) - time.time()))
                    def invoke_step():
                        # The timeout helper starts another thread. Recheck there,
                        # immediately before handing anything to ToolExecutor.
                        owner = getattr(self, "_overnight_service", None) if overnight else None
                        if owner:
                            owner.dispatch_started(task_id)
                        try:
                            if overnight and not self._overnight_allowed(task_id):
                                return ToolResult(ok=False, tool=step.tool, status=ToolStatus.DENIED.value,
                                                  error_code="OVERNIGHT_ADMISSION_REVOKED",
                                                  error="Batch admission was revoked before dispatch")
                            if confirm_invocation is not None:
                                return executor.execute(
                                    step.tool, resolved_args, invocation_confirmation=confirm_invocation,
                                )
                            return executor.execute(step.tool, resolved_args)
                        finally:
                            if owner:
                                owner.dispatch_finished(task_id)
                    res = call_with_timeout(invoke_step, timeout, step.tool)
                except ToolTimeout as error:
                    res = ToolResult(ok=False, error=str(error), tool=step.tool,
                                     status=ToolStatus.UNKNOWN.value if overnight else ToolStatus.TIMEOUT.value,
                                     side_effect=step.side_effect, error_code="INVOCATION_TIMEOUT")
                except Exception as error:
                    res = ToolResult(ok=False, error=str(error), tool=step.tool,
                                     status=ToolStatus.UNKNOWN.value, side_effect=step.side_effect, error_code="EXECUTION_ERROR")
                finally:
                    if confirmation_token is not None:
                        current_confirm_callback.reset(confirmation_token)

                last_res = res
                current_task = self.get_task(task_id)
                if res.error_code == "OVERNIGHT_ADMISSION_REVOKED":
                    if current_task and current_task.status != TaskStatus.CANCELLED.value:
                        self.update_step(step.step_id, StepStatus.PENDING.value, result={
                            "ok": False, "status": "DENIED", "execution": "not_attempted",
                            "error_code": res.error_code,
                        })
                        self.pause_task(task_id)
                    return self.get_task(task_id) or task
                if current_task and current_task.status == TaskStatus.CANCELLED.value:
                    # Cancellation cannot retract a dispatched side effect.
                    # Preserve the result as unresolved and stop this task;
                    # the transport result alone is not reconciliation.
                    cancelled_during_dispatch = True
                    break
                if res.ok:
                    success = True
                    break

                result_status = getattr(res.status, "value", res.status)
                result_status = str(result_status).upper().split(".")[-1]
                if result_status in {ToolStatus.UNKNOWN.value, "OUTCOME_UNKNOWN"}:
                    # UNKNOWN describes an unresolved execution boundary. It
                    # is never a retry signal, even for otherwise repeatable
                    # tools; dependents must wait for explicit reconciliation.
                    break

                # Inspect retryability for failures
                se_val = res.side_effect or step.side_effect or SideEffect.UNKNOWN.value
                if se_val.startswith("SideEffect."):
                    se_val = se_val.split(".", 1)[1]
                se_enum = (
                    SideEffect(se_val)
                    if se_val in SideEffect._value2member_map_
                    else SideEffect.UNKNOWN
                )

                retry_state = retryability_of(ToolStatus(res.status), se_enum)
                if not retry_state.may_retry:
                    # Retrying is unsafe (e.g. timeout on mutation, permission denied)
                    break

                if step.attempt < max_attempts:
                    retry_at = time.time() + min(backoff_sec * (2 ** (step.attempt - 1)), MAX_BACKOFF)
                    self.update_step(step.step_id, StepStatus.PENDING.value, result={
                        "ok": False, "status": res.status, "error_code": res.error_code,
                        "retry_not_before": retry_at,
                    })

            # Serialize result & evidence
            res = last_res
            ev_list = [
                {
                    "kind": e.kind.value if hasattr(e.kind, "value") else str(e.kind),
                    "source": e.source,
                    "timestamp": e.timestamp,
                    "verified": e.verified,
                    "reference": e.reference,
                    "detail": e.detail,
                }
                for e in getattr(res, "evidence", ())
            ]
            res_dict = {
                "ok": res.ok if res is not None else False,
                "status": res.status if res is not None else ToolStatus.FAILED.value,
                "error": res.error if res is not None else "Execution failed",
                "output": res.output if res is not None else "",
                "data": getattr(res, "data", {}) if res is not None else {},
                "error_code": res.error_code if res is not None else "UNKNOWN",
                "side_effect": res.side_effect if res is not None else step.side_effect,
            }

            current_task = self.get_task(task_id)
            if cancelled_during_dispatch or (
                current_task and current_task.status == TaskStatus.CANCELLED.value
            ):
                res_dict.update({
                    "ok": False,
                    "status": ToolStatus.UNKNOWN.value,
                    "error": "Task was cancelled while the step was dispatched; external outcome requires reconciliation.",
                    "error_code": "CANCELLED_DURING_DISPATCH",
                })
                self.update_step(
                    step.step_id,
                    StepStatus.UNKNOWN.value,
                    result=res_dict,
                    evidence=ev_list,
                )
                return self.get_task(task_id) or current_task or task

            requires_user_action = bool(
                success and res and res.ok and _requires_user_action(getattr(res, "data", None))
            )
            if (
                success and res and res.ok and typed_step is not None
                and typed_step.user_mediated and not requires_user_action
                and not any(
                    item.get("kind") == EvidenceKind.POSTCONDITION.value and item.get("verified") is True
                    for item in ev_list
                )
            ):
                error = "User-mediated capability returned without a user handoff or verified postcondition."
                res_dict.update({"ok": False, "status": ToolStatus.UNKNOWN.value, "error": error})
                self.update_step(step.step_id, StepStatus.UNKNOWN.value, result=res_dict, evidence=ev_list)
                self.update_task_status(
                    task_id, TaskStatus.UNKNOWN.value, error=error,
                    current_step_id=step.step_id, recovery_state="OUTCOME_UNKNOWN",
                )
                self._emit_task_event(task_id, "TASK_UNKNOWN", step_id=step.step_id, status=TaskStatus.UNKNOWN.value)
                return self.get_task(task_id)  # type: ignore

            if requires_user_action:
                res_dict["user_action_required"] = True
                self.update_step(
                    step.step_id,
                    StepStatus.WAITING.value,
                    result=res_dict,
                    evidence=ev_list,
                )
                self.update_task_status(
                    task_id,
                    TaskStatus.WAITING.value,
                    error="Waiting for user action in Android system UI; the requested state is not yet established.",
                    current_step_id=step.step_id,
                    recovery_state="WAITING_FOR_USER",
                )
                self._emit_task_event(
                    task_id, "TASK_WAITING_FOR_USER", step_id=step.step_id,
                    status=TaskStatus.WAITING.value,
                )
                return self.get_task(task_id)  # type: ignore

            if success and res and res.ok:
                condition_error = ""
                condition_unknown = False
                if typed_step is not None:
                    condition_context = _result_condition_context(res_dict)
                    for condition in typed_step.postconditions:
                        outcome = _evaluate_plan_condition(condition, {"self": condition_context})
                        if outcome is False:
                            condition_error = "Typed postcondition was not satisfied by the observed result."
                            break
                        if outcome is None:
                            condition_unknown = True
                            condition_error = "Typed postcondition could not be established from the observed result."
                            break
                if condition_error:
                    if condition_unknown:
                        res_dict.update({"ok": False, "status": ToolStatus.UNKNOWN.value, "error": condition_error})
                        self.update_step(step.step_id, StepStatus.UNKNOWN.value, result=res_dict, evidence=ev_list)
                        self.update_task_status(
                            task_id, TaskStatus.UNKNOWN.value, error=condition_error,
                            current_step_id=step.step_id, recovery_state="OUTCOME_UNKNOWN",
                        )
                        self._emit_task_event(task_id, "TASK_UNKNOWN", step_id=step.step_id, status=TaskStatus.UNKNOWN.value)
                        return self.get_task(task_id)  # type: ignore
                    success = False
                    res_dict.update({"ok": False, "status": ToolStatus.FAILED.value, "error": condition_error})
                if step.verification_required:
                    if not success:
                        self.update_step(step.step_id, StepStatus.FAILED.value, result=res_dict, evidence=ev_list)
                        self.update_task_status(
                            task_id, TaskStatus.FAILED.value, error=condition_error,
                            current_step_id=step.step_id,
                        )
                        self._emit_task_event(task_id, "TASK_STEP_FAILED", step_id=step.step_id, status=TaskStatus.FAILED.value)
                        return self.get_task(task_id)  # type: ignore
                    self.update_step(step.step_id, StepStatus.VERIFYING.value)
                    self._emit_task_event(task_id, "TASK_STEP_VERIFYING", step_id=step.step_id, status=StepStatus.VERIFYING.value)
                    tool_instance = executor.registry.get(step.tool) if (executor and executor.registry) else None
                    verify_err = ""
                    if tool_instance and hasattr(tool_instance, "verify") and callable(tool_instance.verify):
                        try:
                            v_res = call_with_timeout(lambda: tool_instance.verify(**resolved_args), min(step.timeout_seconds, 30.0), step.tool + ".verify")
                            if self._probe_verdict(v_res) is None:
                                success = False
                                verify_err = "Step postcondition verification was inconclusive."
                                res_dict["verification_unknown"] = True
                            elif isinstance(v_res, bool) and not v_res:
                                success = False
                                verify_err = "Step postcondition verification failed."
                            elif hasattr(v_res, "ok") and not v_res.ok:
                                success = False
                                verify_err = getattr(v_res, "error", "Step postcondition verification failed.")
                            else:
                                ev_list.append({
                                    "kind": EvidenceKind.POSTCONDITION.value,
                                    "verified": True,
                                    "reference": f"{step.tool}.verify",
                                    "detail": "Verified by postcondition probe",
                                    })
                        except Exception as v_err:
                            success = False
                            verify_err = f"Step postcondition verification error: {v_err}"
                            res_dict["verification_unknown"] = True
                    else:
                        has_verified_post = any(
                            e.get("kind") in (EvidenceKind.POSTCONDITION.value, "POSTCONDITION")
                            and e.get("verified") is True
                            for e in ev_list
                        )
                        if not has_verified_post:
                            success = False
                            res_dict["verification_unknown"] = True
                            verify_err = f"Step '{step.name}' required postcondition verification, but tool '{step.tool}' has no verification probe or evidence."

                    if not success:
                        res_dict["ok"] = False
                        res_dict["status"] = ToolStatus.UNKNOWN.value if res_dict.get("verification_unknown") else ToolStatus.FAILED.value
                        res_dict["error"] = verify_err

            if success and res and res.ok:
                res_dict["ok"] = True
                res_dict["status"] = res.status
                self.update_step(
                    step.step_id,
                    StepStatus.COMPLETED.value,
                    result=res_dict,
                    evidence=ev_list,
                )
                self._emit_task_event(task_id, "TASK_STEP_COMPLETED", step_id=step.step_id, status=StepStatus.COMPLETED.value)
                
                # Propagate output into step_context
                payload = {}
                if res is not None and hasattr(res, "data") and isinstance(res.data, dict):
                    payload.update(res.data)
                if isinstance(res.output, dict):
                    payload.update(res.output)
                payload.update(res_dict)
                if "output" in res_dict:
                    payload["output"] = res_dict["output"]
                # Ensure 'result' is always available for LLM-emitted ${step_N.result}
                if "result" not in payload:
                    # Prefer numeric values from tool data as the canonical "result"
                    numeric_candidates = [
                        v for k, v in payload.items()
                        if isinstance(v, (int, float)) and k not in ("status", "execution_id", "attempt", "ok")
                    ]
                    if numeric_candidates:
                        payload["result"] = numeric_candidates[0]
                    else:
                        payload["result"] = payload.get("output", "")
                # Mirror: if 'output' is missing but 'result' exists, alias it
                if "output" not in payload and "result" in payload:
                    payload["output"] = payload["result"]
                step_context[f"step_{step.step_index}"] = payload
                step_context[step.name] = payload
                step_context[step.step_id] = payload
            else:
                is_timeout = res.status == ToolStatus.TIMEOUT.value if res is not None else False
                result_status = getattr(res.status, "value", res.status) if res is not None else "UNKNOWN"
                outcome_unknown = bool(res_dict.get("verification_unknown")) or res is None or str(result_status).upper().split(".")[-1] in {
                    ToolStatus.UNKNOWN.value,
                    "OUTCOME_UNKNOWN",
                } or is_timeout
                if outcome_unknown:
                    self.update_step(
                        step.step_id,
                        StepStatus.UNKNOWN.value,
                        result=res_dict,
                        evidence=ev_list,
                    )
                    self.update_task_status(
                        task_id,
                        TaskStatus.UNKNOWN.value,
                        error=(
                            f"Step '{step.name}' has an unknown outcome. "
                            "Reconciliation is required before any dependent step can run. "
                            f"{res_dict.get('error') or ''}"
                        ),
                        current_step_id=step.step_id,
                    )
                    self._emit_task_event(task_id, "TASK_UNKNOWN", step_id=step.step_id, status=TaskStatus.UNKNOWN.value)
                    return self.get_task(task_id)  # type: ignore

                self.update_step(
                    step.step_id,
                    StepStatus.FAILED.value,
                    result=res_dict,
                    evidence=ev_list,
                )
                error_detail = res_dict.get("error") or (res.error if res else "Unknown")
                self.update_task_status(
                    task_id,
                    TaskStatus.FAILED.value,
                    error=f"Step '{step.name}' failed: {error_detail}",
                    current_step_id=step.step_id,
                )
                self._emit_task_event(task_id, "TASK_STEP_FAILED", step_id=step.step_id, status=TaskStatus.FAILED.value)
                return self.get_task(task_id)  # type: ignore

        completed = self._complete_task_if_running(task_id)
        if completed:
            self._emit_task_event(task_id, "TASK_COMPLETED", status=TaskStatus.COMPLETED.value)
            return completed
        return self.get_task(task_id) or task

    @staticmethod
    def _task_deadline_error(task: Optional[DurableTask]) -> str:
        if task is None or "task_deadline_at" not in task.metadata:
            return ""
        deadline = task.metadata.get("task_deadline_at")
        if (
            isinstance(deadline, bool)
            or not isinstance(deadline, (int, float))
            or not math.isfinite(deadline)
        ):
            return "Task deadline metadata is invalid; refusing stale execution."
        if time.time() >= float(deadline):
            return "Task deadline expired before the next dispatch."
        return ""

    def _expire_task_if_needed(
        self,
        task_id: str,
        *,
        task: Optional[DurableTask] = None,
        step_id: Optional[str] = None,
    ) -> bool:
        task = task or self.get_task(task_id)
        error = self._task_deadline_error(task)
        if not error:
            return False

        with db_lock:
            with self._session_factory() as session:
                updated = (
                    session.query(DurableTaskRecord)
                    .filter(DurableTaskRecord.task_id == task_id)
                    .filter(DurableTaskRecord.status.notin_({
                        TaskStatus.COMPLETED.value,
                        TaskStatus.FAILED.value,
                        TaskStatus.UNKNOWN.value,
                        TaskStatus.CANCELLED.value,
                    }))
                    .update(
                        {
                            DurableTaskRecord.status: TaskStatus.FAILED.value,
                            DurableTaskRecord.last_error: error,
                            DurableTaskRecord.recovery_state: "DEADLINE_EXPIRED",
                            DurableTaskRecord.updated_at: timestamp_now(),
                        },
                        synchronize_session=False,
                    )
                )
                if updated:
                    session.query(DurableStepRecord).filter(
                        DurableStepRecord.task_id == task_id,
                        DurableStepRecord.status.in_({
                            StepStatus.PENDING.value,
                            StepStatus.WAITING.value,
                        }),
                    ).update(
                        {
                            DurableStepRecord.status: StepStatus.SKIPPED.value,
                            DurableStepRecord.result_json: json.dumps({
                                "ok": False,
                                "status": ToolStatus.FAILED.value,
                                "error": error,
                                "error_code": "TASK_DEADLINE_EXPIRED",
                            }),
                            DurableStepRecord.updated_at: timestamp_now(),
                        },
                        synchronize_session=False,
                    )
                    if step_id:
                        session.query(DurableStepRecord).filter_by(
                            task_id=task_id, step_id=step_id
                        ).filter(
                            DurableStepRecord.status == StepStatus.RUNNING.value
                        ).update(
                            {
                                DurableStepRecord.status: StepStatus.FAILED.value,
                                DurableStepRecord.result_json: json.dumps({
                                    "ok": False,
                                    "status": ToolStatus.FAILED.value,
                                    "error": error,
                                    "error_code": "TASK_DEADLINE_EXPIRED",
                                }),
                                DurableStepRecord.updated_at: timestamp_now(),
                            },
                            synchronize_session=False,
                        )
                session.commit()
        if updated:
            self._emit_task_event(
                task_id, "TASK_DEADLINE_EXPIRED", status=TaskStatus.FAILED.value,
                detail=error,
            )
        return True

    def _complete_task_if_running(self, task_id: str) -> Optional[DurableTask]:
        """Do not let a late worker overwrite cancellation or another terminal state."""
        with db_lock:
            with self._session_factory() as session:
                updated = (
                    session.query(DurableTaskRecord)
                    .filter(DurableTaskRecord.task_id == task_id)
                    .filter(DurableTaskRecord.status == TaskStatus.RUNNING.value)
                    .update(
                        {
                            DurableTaskRecord.status: TaskStatus.COMPLETED.value,
                            DurableTaskRecord.updated_at: timestamp_now(),
                        },
                        synchronize_session=False,
                    )
                )
                session.commit()
        return self.get_task(task_id) if updated else None

    def _overnight_allowed(self, task_id: str, *, pause: bool = False) -> bool:
        from agent.overnight import admission
        try:
            allowed = admission(self, task_id)
        except Exception:
            logger.error("Durable dispatch admission could not be read; stopping task %s", task_id)
            allowed = False
        if not allowed and pause:
            task = self.get_task(task_id)
            if task and task.status in {"PENDING", "READY", "RUNNING"}:
                self.pause_task(task_id)
        return allowed

    def _claim_task_execution(self, task_id: str) -> bool:
        """Atomically admit one executor from a non-running durable state."""
        with db_lock:
            if not self._overnight_allowed(task_id):
                return False
            with self._session_factory() as session:
                updated = (
                    session.query(DurableTaskRecord)
                    .filter(DurableTaskRecord.task_id == task_id)
                    .filter(DurableTaskRecord.status.in_({
                        TaskStatus.CREATED.value,
                        TaskStatus.PENDING.value,
                        TaskStatus.READY.value,
                    }))
                    .update(
                        {
                            DurableTaskRecord.status: TaskStatus.RUNNING.value,
                            DurableTaskRecord.updated_at: timestamp_now(),
                        },
                        synchronize_session=False,
                    )
                )
                if updated == 1:
                    record=session.get(DurableTaskRecord,task_id)
                    metadata=json.loads(record.metadata_json or "{}")
                    budget=metadata.get("execution_budget_seconds")
                    if type(budget) is int and 1<=budget<=43200 and "task_deadline_at" not in metadata:
                        metadata["task_deadline_at"]=time.time()+budget
                        record.metadata_json=json.dumps(metadata,ensure_ascii=False)
                session.commit()
        return updated == 1


def _task_step_manifest(steps: List[DurableStep]) -> list[dict[str, Any]]:
    return [
        {
            "step_id": step.step_id,
            "step_index": step.step_index,
            "name": step.name,
            "tool": step.tool,
            "capability": step.capability,
            "arguments": step.arguments,
            "side_effect": step.side_effect,
            "timeout_seconds": step.timeout_seconds,
            "retry_policy": step.retry_policy,
            "idempotent": step.idempotent,
            "depends_on": list(step.depends_on),
            "verification_required": step.verification_required,
        }
        for step in steps
    ]


def _task_fingerprint(value: Any) -> str:
    if _rust_sync is not None and isinstance(value, (dict, list)):
        try:
            return _rust_sync.compute_payload_hash(value)
        except Exception:
            pass

    encoded = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _ordered_steps_by_dependencies(steps: List[DurableStep]) -> List[DurableStep]:
    """Return a stable topological order; reject malformed/cyclic task graphs."""
    by_id = {step.step_id: step for step in steps}
    if len(by_id) != len(steps):
        raise ValueError("task dependency graph has duplicate step IDs")
    pending: dict[str, set[str]] = {}
    for step in steps:
        dependencies = set(step.depends_on)
        if step.step_id in dependencies or not dependencies.issubset(by_id):
            raise ValueError("task dependency graph references a missing step or itself")
        if len(dependencies) != len(step.depends_on):
            raise ValueError("task dependency graph has duplicate dependency IDs")
        pending[step.step_id] = dependencies
    _validate_dependency_graph(
        [step.step_id for step in steps],
        [list(step.depends_on) for step in steps],
    )
    order: list[DurableStep] = []
    while pending:
        ready = sorted(
            (step_id for step_id, dependencies in pending.items() if not dependencies),
            key=lambda step_id: (by_id[step_id].step_index, step_id),
        )
        if not ready:
            raise ValueError("task dependency graph contains a cycle")
        for step_id in ready:
            order.append(by_id[step_id])
            pending.pop(step_id)
        for dependencies in pending.values():
            dependencies.difference_update(ready)
    return order


def _validate_dependency_graph(step_ids: list[str], dependency_lists: list[list[str]]) -> None:
    if len(step_ids) != len(set(step_ids)) or len(step_ids) != len(dependency_lists):
        raise ValueError("task dependency graph has duplicate IDs or malformed edges")
    known = set(step_ids)
    pending: dict[str, set[str]] = {}
    for step_id, dependencies in zip(step_ids, dependency_lists):
        if (
            not isinstance(dependencies, list)
            or len(dependencies) != len(set(dependencies))
            or any(dep not in known or dep == step_id for dep in dependencies)
        ):
            raise ValueError("task dependency graph references a missing, duplicate, or self dependency")
        pending[step_id] = set(dependencies)
    while pending:
        ready = {step_id for step_id, dependencies in pending.items() if not dependencies}
        if not ready:
            raise ValueError("task dependency graph contains a cycle")
        for step_id in ready:
            pending.pop(step_id)
        for dependencies in pending.values():
            dependencies.difference_update(ready)


def _read_condition_path(value: Any, path: tuple[str | int, ...]) -> tuple[bool, Any]:
    current = value
    for part in path:
        if isinstance(current, dict) and isinstance(part, str) and part in current:
            current = current[part]
        elif isinstance(current, list) and isinstance(part, int) and 0 <= part < len(current):
            current = current[part]
        else:
            return False, None
    return True, current


def _evaluate_plan_condition(condition: Any, context: dict[str, Any]) -> bool | None:
    """Evaluate only the bounded JSON operators allowed by TypedTaskPlan."""
    source = condition.source_step_id
    source_value = context.get(source)
    present, actual = _read_condition_path(source_value, condition.path)
    if condition.operator == "exists":
        return present
    if not present:
        return None
    if condition.operator == "eq":
        return type(actual) is type(condition.value) and actual == condition.value
    if condition.operator == "ne":
        return not (type(actual) is type(condition.value) and actual == condition.value)
    if condition.operator == "is_true":
        return actual is True if isinstance(actual, bool) else None
    if condition.operator == "is_false":
        return actual is False if isinstance(actual, bool) else None
    return None


def _resolve_step_output_references(value: Any, context: dict[str, Any]) -> Any:
    """Resolve exact typed references; arbitrary string interpolation is not used."""
    if isinstance(value, dict):
        if "$step_output" in value:
            if set(value) != {"$step_output"}:
                raise ValueError("typed step output reference was combined with other fields")
            reference = value["$step_output"]
            if (
                not isinstance(reference, dict)
                or set(reference) != {"step_id", "path"}
                or not isinstance(reference.get("step_id"), str)
                or not isinstance(reference.get("path"), list)
            ):
                raise ValueError("typed step output reference is malformed")
            present, result = _read_condition_path(
                context.get(reference["step_id"]), tuple(reference["path"]),
            )
            if not present:
                raise ValueError("typed step output reference is unresolved")
            return result
        return {key: _resolve_step_output_references(child, context) for key, child in value.items()}
    if isinstance(value, list):
        return [_resolve_step_output_references(child, context) for child in value]
    return value


def _result_condition_context(result: dict[str, Any]) -> dict[str, Any]:
    return result if isinstance(result, dict) else {}


def _requires_user_action(value: Any) -> bool:
    if isinstance(value, dict):
        if value.get("user_action_required") is True:
            return True
        return any(_requires_user_action(child) for child in value.values())
    if isinstance(value, list):
        return any(_requires_user_action(child) for child in value)
    return False

