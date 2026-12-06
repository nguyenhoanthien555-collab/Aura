"""
Agent endpoints - the device-driven step API.

This is the wire contract of the migrated architecture. The phone no
longer runs the loop and parses action strings; it captures a fresh
observation, hands it here with the results of the previous tool calls,
and receives either structured tool-call directives or a final answer.

    device                                    server
    ------                                    ------
    capture observation ──► POST /api/agent/step
                            (record observation + fold tool reports,
                             one native-FC model round)
    ◄── directive {tool_calls | final}
    execute deterministically
    verify postconditions
    (next step)           ──► POST /api/agent/step with the envelopes

Every request carries ids; every response carries the run snapshot.
A run belongs to exactly one session and one task; nothing from another
run can answer here.

GET /runs/{run_id}  - status for diagnostics.
POST /runs/{run_id}/cancel - owner-initiated stop.
"""

import time
from typing import Optional, Union

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, FiniteFloat, StrictInt, field_validator
from starlette.concurrency import run_in_threadpool

from brain.providers.capabilities import (
    CapabilityStatus,
    capabilities_for,
    mark_function_calling_verified,
)
from brain.providers.errors import CapabilityUnavailableError
from core.ids import is_valid_id
from core.logger import logger
from core.observations import Observation, ObservationStore
from server.auth import verify_token

router = APIRouter(prefix="/api/agent", tags=["agent"])


class DesktopSessionRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=8000)
    max_steps: int = Field(default=25, ge=1, le=50)
    auto_run: bool = True
    client_request_id: Optional[str] = Field(default=None, max_length=36)


class DesktopConfirmationRequest(BaseModel):
    approved: bool
    reason: str = Field(default="", max_length=2000)


def get_desktop_session():
    from server.config import settings
    from server.runtime import get_runtime
    # Physical host control is unavailable in the general API's tokenless dev mode.
    if not settings.auth_token:
        raise HTTPException(503, "Configure API authentication before desktop control")
    from agent.desktop_session import DesktopUnavailableError
    try:
        return get_runtime().desktop_session
    except DesktopUnavailableError as error:
        raise HTTPException(503, str(error))


async def _desktop_call(method, *args, **kwargs):
    from agent.desktop_session import DesktopBusyError, DesktopUnavailableError
    try:
        return await run_in_threadpool(method, *args, **kwargs)
    except KeyError:
        raise HTTPException(404, "Desktop session not found")
    except PermissionError as error:
        raise HTTPException(403, str(error))
    except DesktopBusyError as error:
        raise HTTPException(409, str(error))
    except DesktopUnavailableError as error:
        raise HTTPException(503, str(error))
    except ValueError:
        raise HTTPException(400, "Invalid desktop session request")


@router.post("/computer/sessions", dependencies=[Depends(verify_token)])
async def start_desktop_session(request: DesktopSessionRequest):
    return await _desktop_call(get_desktop_session().start, request.goal,
                               max_steps=request.max_steps, auto_run=request.auto_run,
                               client_request_id=request.client_request_id)


@router.get('/computer/recipes',dependencies=[Depends(verify_token)])
def desktop_recipes():
    from agent.desktop_session import DESKTOP_RECIPES
    return {'recipes':[{'id':key,**value} for key,value in DESKTOP_RECIPES.items()]}


@router.get("/computer/readiness", dependencies=[Depends(verify_token)])
async def desktop_readiness():
    return await _desktop_call(get_desktop_session().readiness)


@router.post("/computer/probe", dependencies=[Depends(verify_token)])
async def probe_desktop_model():
    return await _desktop_call(get_desktop_session().probe)


@router.get("/computer/sessions/current", dependencies=[Depends(verify_token)])
async def current_desktop_session():
    return await _desktop_call(get_desktop_session().current)


@router.get("/computer/sessions/{run_id}", dependencies=[Depends(verify_token)])
async def desktop_session_status(run_id: str):
    return await _desktop_call(get_desktop_session().status, run_id)


@router.post("/computer/sessions/{run_id}/advance", dependencies=[Depends(verify_token)])
async def advance_desktop_session(run_id: str):
    return await _desktop_call(get_desktop_session().advance, run_id)


@router.post("/computer/sessions/{run_id}/confirm", dependencies=[Depends(verify_token)])
async def confirm_desktop_session(run_id: str, request: DesktopConfirmationRequest):
    return await _desktop_call(get_desktop_session().confirm, run_id, request.approved, request.reason)


@router.post("/computer/sessions/{run_id}/cancel", dependencies=[Depends(verify_token)])
async def cancel_desktop_session(run_id: str):
    return await _desktop_call(get_desktop_session().cancel, run_id)


@router.post("/computer/sessions/{run_id}/reconcile", dependencies=[Depends(verify_token)])
async def reconcile_desktop_session(run_id: str):
    return await _desktop_call(get_desktop_session().reconcile, run_id)


# ----------------------------------------------------------------------
# The runtime singleton
# ----------------------------------------------------------------------

_agent_runtime = None
_intent_executor = None
_device_registry = None


def configure_agent_runtime(runtime) -> None:
    """Install the one typed inline runtime used by action-facing routes."""

    global _agent_runtime, _intent_runtime, _intent_executor
    if runtime is None:
        _agent_runtime = None
        _intent_runtime = None
        _intent_executor = None
        return
    runtime = _bind_typed_action_boundary(runtime)
    _agent_runtime = runtime
    _intent_runtime = runtime
    _intent_executor = runtime.executor


def get_device_registry():
    """
    The one Tool Registry that owns the android.* catalogue.

    Shared, not copied: `/api/device/invoke` resolves tools out of this
    exact registry, so the CLI harness and the agent runtime execute the
    same tool objects through the same provider and the same bridge. A
    capability that works from one therefore works from the other by
    construction rather than by two implementations agreeing.
    """

    global _device_registry

    if _device_registry is not None:
        return _device_registry

    from tools.providers.android_bridge import GatewayDeviceBridge
    from tools.providers.android_provider import AndroidProvider
    from tools.providers.android_task_provider import AndroidTaskProvider
    from tools.registry import ToolRegistry

    registry = ToolRegistry()

    # The gateway bridge, not the declared-only one: in deferred mode the
    # runtime hands tool calls to the phone and never invokes the bridge,
    # but `/api/device/invoke` does - and PART 5 forbids advertising an
    # android tool the real provider cannot execute.
    AndroidProvider(GatewayDeviceBridge()).register_into(registry)
    AndroidTaskProvider(GatewayDeviceBridge()).register_into(registry)

    # Rehydrate active dynamic tools from SQLite
    try:
        from tools.builder.rehydrate import rehydrate_active_tools
        rehydrate_active_tools(registry)
    except Exception as exc:
        logger.warning("Dynamic tool startup rehydration encountered error: %s", exc)

    _device_registry = registry
    return _device_registry


def configure_device_registry(registry) -> None:
    """Install a registry explicitly (tests install a fake bridge)."""

    global _device_registry, _intent_executor, _intent_runtime, _agent_runtime
    _device_registry = registry
    if getattr(_intent_runtime, "registry", None) is not registry and getattr(_agent_runtime, "registry", None) is not registry:
        _intent_executor = None
        _intent_runtime = None
        _agent_runtime = None


def _get_shared_intent_executor(registry=None):
    """Return the single ToolExecutor shared by routes and AgentRuntime."""
    global _intent_executor
    from tools.base import ToolRisk
    from tools.executor import ToolExecutor, ToolPolicy

    registry = registry or get_device_registry()
    if _intent_executor is not None and _intent_executor.registry is registry:
        return _intent_executor
    _intent_executor = ToolExecutor(
        registry=registry,
        policy=ToolPolicy(
            enabled=True,
            allowed=frozenset(registry.names()),
            auto_approve=frozenset({ToolRisk.SAFE, ToolRisk.SENSITIVE}),
        ),
    )
    return _intent_executor


class RouterToolCallingLLM:
    """
    Adapts whatever LLM the server process already owns to the
    generate_with_tools port.

    Selection is capability-first (brain/providers/capabilities.py):
    candidates the registry marks UNSUPPORTED are skipped before any
    request is built, and when nothing capable remains the failure is a
    CapabilityUnavailableError - named for the gap, never silently
    degraded to prose parsing, because a silent fallback would be two
    architectures alive at once.

    A real round trip through a provider whose function calling was only
    UNKNOWN promotes it to VERIFIED on success: evidence, not hope.
    """

    def __init__(self, llm):
        self.llm = llm

    def _capable(self, candidate) -> bool:
        """
        Structurally and registry-wise able to take a tool catalogue.

        The hasattr check is the structural half (the same evidence the
        registry rows were written from); the registry check is the
        declarative half, so a future declaration can rule a provider
        out even where the method exists.
        """

        if not hasattr(candidate, "generate_with_tools"):
            return False

        name = getattr(candidate, "provider_name", type(candidate).__name__)

        return capabilities_for(name).function_calling is not (
            CapabilityStatus.UNSUPPORTED
        )

    def generate_with_tools(self, system: str, messages: list, tools: list):
        candidate = self.llm

        # BrainRouter-style wrappers hold the concrete provider behind
        # them; walk one level of indirection if needed.
        if not self._capable(candidate):
            if hasattr(candidate, "provider"):
                candidate = candidate.provider
            elif hasattr(candidate, "providers"):
                for p in candidate.providers:
                    if self._capable(p):
                        candidate = p
                        break
            else:
                candidate = getattr(candidate, "_provider", None)

        if candidate is None or not self._capable(candidate):
            raise CapabilityUnavailableError(
                "no provider in the configured chain supports native "
                "function calling (needs generate_with_tools and no "
                "UNSUPPORTED declaration)"
            )

        turn = candidate.generate_with_tools(system, messages, tools)

        mark_function_calling_verified(
            getattr(candidate, "provider_name", type(candidate).__name__)
        )

        return turn

    def generate(self, prompt: str):
        """Expose semantic-only generation on the same configured Main LLM."""
        generate = getattr(self.llm, "generate", None)
        if not callable(generate):
            raise CapabilityUnavailableError(
                "configured Main LLM does not support semantic text generation"
            )
        return generate(prompt)


def get_agent_runtime():
    """
    The agent runtime for this process, built once.

    Normal action requests share the typed inline runtime with `/intent`.
    Android remains reachable only through ToolExecutor and its registered
    Gateway bridge; the phone's poller handles that bridge transport.
    """

    global _agent_runtime, _intent_runtime

    if _agent_runtime is not None:
        return _agent_runtime
    if _intent_runtime is not None:
        _agent_runtime = _intent_runtime
        return _agent_runtime

    _agent_runtime = get_intent_runtime()
    return _agent_runtime


def _resolve_llm():

    try:
        from server.runtime import get_runtime

        services = get_runtime().services
        conversation_llm = services.engine.conversation.llm

    except Exception as error:
        raise HTTPException(
            status_code=503,
            detail=f"server LLM not available yet: {error}",
        )

    return RouterToolCallingLLM(conversation_llm)


def _system_prompt() -> str:
    return (
        "You are Aura's autonomous device agent. You fulfill the user's goals by "
        "calling device tools. You have full vision and control capabilities on the device.\n\n"
        "Guidelines:\n"
        "1. Compound & Multi-Step Actions: For complex requests like 'mở youtube rồi search minecraft', "
        "execute the complete flow: launch the appropriate app, wait for it or inspect UI state, find the search "
        "field/button, tap it, type the requested text, and submit with enter or search button. "
        "You can plan and execute multiple necessary tool calls.\n"
        "2. Vision & Screen Inspection: Use `android.screenshot` whenever you need visual verification "
        "or when UI elements lack clear text in the accessibility tree. The screenshot returns an automated visual "
        "description of everything on screen.\n"
        "3. Verification: Ensure actions take effect before claiming completion. Finish when the requested goal "
        "is achieved.\n"
        "4. Language & Tone: When concluding, answer helpfully in the user's language (e.g. Vietnamese when addressed in Vietnamese) "
        "confirming what was done."
    )



# ----------------------------------------------------------------------
# Wire models
# ----------------------------------------------------------------------

class ObservationIn(BaseModel):
    """One fresh measurement from the device."""

    kind: str
    source: str = "device"
    data: dict = Field(default_factory=dict)
    observation_id: str = ""
    observed_at: float = 0.0
    content_hash: str = ""


class ToolResultIn(BaseModel):
    """The device's structured report for one issued call."""

    tool_call_id: str
    call_id: str = ""
    tool: str
    arguments: dict = Field(default_factory=dict)
    ok: bool
    result: dict = Field(default_factory=dict)
    error: Optional[dict] = None
    postcondition: Optional[dict] = None
    observation_id: str = ""
    # Android Device Action State is the authority for logical-action
    # lifecycle. Preserve its bounded snapshot in the tool-result envelope
    # so an action selector can consume it without the run or invocation
    # model silently dropping the identity/budget boundary.
    action_lifecycle: Optional[dict] = None


class AgentStepRequest(BaseModel):

    session_id: str
    goal: str = ""                 # required when starting a run
    run_id: str = ""               # empty -> a new run starts
    observations: list[ObservationIn] = Field(default_factory=list)
    tool_results: list[ToolResultIn] = Field(default_factory=list)


# ----------------------------------------------------------------------
# Routes
# ----------------------------------------------------------------------

class IntentRequest(BaseModel):

    session_id: str = ""
    intent: str
    durable: bool = False


# ----------------------------------------------------------------------
# Natural-language intents: discovery -> capability gates -> ToolExecutor
# ----------------------------------------------------------------------

_intent_runtime = None


def configure_intent_runtime(runtime) -> None:
    """Install the shared typed inline runtime (tests, custom deployments)."""
    global _intent_runtime, _agent_runtime, _intent_executor
    runtime = _bind_typed_action_boundary(runtime)
    _intent_runtime = runtime
    _agent_runtime = runtime
    _intent_executor = runtime.executor if runtime is not None else None


def _bind_typed_action_boundary(runtime):
    """Attach the shared deterministic boundary or reject legacy runtimes.

    Route configuration is an execution boundary too: accepting a deferred
    runtime here would re-enable model-authored tool IDs and arguments on
    ``/api/agent/step``. Inline custom runtimes can be adapted using their
    existing registry and ToolExecutor; no alternate execution path is made.
    """

    if runtime is None:
        return None

    if getattr(runtime, "deferred", False):
        raise ValueError(
            "Deferred raw tool-call runtimes cannot be installed on agent routes; "
            "configure the typed inline action runtime."
        )

    registry = getattr(runtime, "registry", None)
    executor = getattr(runtime, "executor", None)
    if registry is None or executor is None or getattr(executor, "registry", None) is not registry:
        raise ValueError(
            "Agent routes require a runtime with one shared ToolRegistry and ToolExecutor."
        )

    if getattr(runtime, "action_decision", None) is None:
        from core.action_pipeline import ActionDecisionPipeline
        from core.capabilities import resolve_capability_readiness

        runtime.action_decision = ActionDecisionPipeline(
            registry=registry,
            executor=executor,
            availability=lambda tool_name: tool_name in executor.available(),
            readiness=resolve_capability_readiness,
        )

    return runtime


def get_intent_runtime():
    """
    The inline autonomous runtime for one natural-language intent.

    It uses the SAME tool registry, AndroidProvider and GatewayDeviceBridge
    as everything else in this process - there is no second execution
    path. Only the loop's site differs: inline, so skill discovery,
    permission/health refusals, postcondition verification and the final
    grounded reply all happen here, bounded by a low round ceiling.
    """

    global _intent_runtime, _agent_runtime

    if _intent_runtime is not None:
        return _intent_runtime
    if _agent_runtime is not None:
        _intent_runtime = _agent_runtime
        return _intent_runtime

    from agent.runtime import AgentRuntime
    from core.action_pipeline import ActionDecisionPipeline
    from core.capabilities import resolve_capability_readiness

    registry = get_device_registry()
    # Mirrors the device-invoke policy: authenticated use of these narrow
    # endpoints is the approval; the exact same executor is reused by
    # durable task routes and startup recovery.
    executor = _get_shared_intent_executor(registry)

    # Availability is re-read at each resolution, while final policy,
    # permission, health and approval checks remain inside ToolExecutor.
    action_decision = ActionDecisionPipeline(
        registry=registry,
        executor=executor,
        availability=lambda tool_name: tool_name in executor.available(),
        readiness=resolve_capability_readiness,
    )
    runtime = AgentRuntime(
        llm=_resolve_llm(),
        executor=executor,
        registry=registry,
        observations=ObservationStore(),
        system_prompt=_system_prompt(),
        deferred=False,
        max_steps=8,
        action_decision=action_decision,
    )

    _intent_runtime = runtime
    _agent_runtime = runtime

    logger.info(
        "Typed action runtime initialised inline: %d tools declared",
        len(registry),
    )

    return _intent_runtime


@router.post("/intent")
async def agent_intent(
    request: IntentRequest,
    token: str = Depends(verify_token),
):
    """
    One natural-language intent -> discovery -> execution -> grounded
    answer.

    Nothing here trusts the model's wording: skills come from discovery
    ranked against LIVE capability state, unavailable or unauthorized
    candidates are filtered out by the registry, ToolExecutor remains the
    only thing that runs anything, and mutating actions need verified
    postconditions before completion counts. `grounded` reports whether
    the verdict rests on real executed evidence rather than prose.
    """

    from agent.runtime import RunStatus, StopReason
    from core.ids import new_session_id

    session_id = request.session_id or new_session_id()

    runtime = get_intent_runtime()

    run = await run_in_threadpool(
        lambda: runtime.run_to_completion(
            runtime.start_run(request.intent, session_id)
        )
    )

    reply = ""
    for message in reversed(run.messages):
        content = message.get("content")
        if (
            message.get("role") == "assistant"
            and not message.get("tool_calls")
            and isinstance(content, str)
            and content.strip()
        ):
            reply = content.strip()
            break

    reply, verifier_summary = _verify_run_reply(reply, run)

    grounded = (
        run.status is RunStatus.COMPLETED
        and run.stop_reason is StopReason.GOAL_VERIFIED
    )
    response = {
        "session_id": session_id,
        "run_id": run.run_id,
        "task_id": run.task_id,
        "status": run.status.value,
        "stop_reason": run.stop_reason.value if run.stop_reason else None,
        "grounded": grounded,
        "reply": reply,
        "verifier": verifier_summary,
        "rounds": run.rounds,
        "tool_calls": run.tool_call_count,
        "unverified_count": len(run.unverified),
        "durable": bool(request.durable),
    }
    if request.durable:
        # AgentRun is already persisted by AgentRuntime. Keep the legacy
        # response summary without creating a second TaskRuntime state owner.
        response["user_response"] = {
            "state": "COMPLETED_VERIFIED" if grounded else run.status.value.upper(),
            "text": reply,
            "verified": grounded,
            "stop_reason": response["stop_reason"],
        }
    return response


def _verify_run_reply(reply: str, run) -> tuple[str, dict | None]:
    """
    Phase 4.5: the claim->evidence boundary for the intent reply.

    This route's `reply` is user-visible prose produced by the model over
    a transcript the server owns - so it gets the same verification the
    conversation path gets. The ledger is built from the run's own
    structured tool envelopes (agent/verify transcript), never from the
    reply text; the model's wording cannot ground itself here either.

    Behaviour is config-gated (`response.verify.enabled`, default on;
    `repair` off means observe-only) and never fails a run: any internal
    problem returns the reply unchanged with no summary, because a
    grounding outage must not cost the task its answer.
    """

    if not reply.strip():
        return reply, None

    try:
        from core.config import load_config

        settings = (
            ((load_config() or {}).get("response") or {}).get("verify")
            or {}
        )
    except Exception:  # noqa: BLE001 - config trouble must not break a reply
        settings = {}

    if not settings.get("enabled", True):
        return reply, None

    try:
        from brain.verify import ResponseVerifier, verify_run_reply

        result = verify_run_reply(
            reply,
            run.messages,
            request_id=run.run_id,
            verifier=ResponseVerifier(
                repair=bool(settings.get("repair", True))
            ),
        )

        summary = {
            "decision": result.decision.value,
            "claims": int(result.counts.get("claims", 0)),
            "contradicted": int(result.counts.get("contradicted", 0)),
            "unsupported": int(result.counts.get("unsupported", 0)),
            "repairs": len(result.repairs),
        }

        if result.changed:
            return result.repaired_text, summary

        return reply, summary

    except Exception as error:  # noqa: BLE001
        logger.debug("Intent reply verification skipped: %s", error)
        return reply, None


@router.post("/step")
async def agent_step(
    request: AgentStepRequest,
    token: str = Depends(verify_token),
):
    """
    One round of the loop, driven by the device.

    Accepts the fresh observation(s) and the previous calls' structured
    results; returns the next directive plus the run snapshot.
    """

    runtime = get_agent_runtime()

    if request.run_id:
        if not is_valid_id(request.run_id):
            raise HTTPException(422, "run_id is not a valid identifier")

        run = runtime.get_run(request.run_id)

        if run is None:
            raise HTTPException(404, f"unknown run {request.run_id}")

        if run.session_id != request.session_id:
            # A session may only drive its own runs - this check is what
            # makes cross-task replay structurally impossible rather
            # than merely discouraged.
            raise HTTPException(403, "run belongs to another session")

    else:
        if not request.goal.strip():
            raise HTTPException(422, "goal is required to start a run")

        run = runtime.start_run(
            goal=request.goal.strip(),
            session_id=request.session_id,
        )

    # Record the fresh observations under this run's identity first -
    # they are the state every decision this round may depend on.
    for incoming in request.observations:

        stored = Observation(
            observation_id=incoming.observation_id,
            kind=incoming.kind,
            source=incoming.source or "device",
            observed_at=incoming.observed_at or time.time(),
            content_hash=incoming.content_hash,
            data=incoming.data,
        ).with_scope(
            task_id=run.task_id,
            run_id=run.run_id,
            session_id=run.session_id,
        )

        try:
            runtime.observations.record(stored)
        except ValueError as error:
            raise HTTPException(422, str(error))

    # Fold the device's execution reports into the transcript before the
    # model sees anything - results precede reasoning.
    if request.tool_results:
        if not run.messages[-1].get("tool_calls"):
            raise HTTPException(
                409,
                "tool_results sent but the run has no pending calls",
            )
        runtime.fold_tool_reports(
            run, [result.model_dump() for result in request.tool_results]
        )

    directive_dict = None

    if run.status.value == "running":
        try:
            directive = await run_in_threadpool(runtime.advance, run)
            directive_dict = directive.to_dict()
        except RuntimeError:
            pass          # stopped mid-round by cancel; report as-is
        except Exception as error:
            logger.warning("agent step failed: %s", error)
            raise HTTPException(502, f"model round failed: {error}")

    snapshot = run.snapshot()

    if directive_dict is not None:
        snapshot["directive"] = directive_dict

    return snapshot


@router.get("/runs/{run_id}")
async def get_run(run_id: str, token: str = Depends(verify_token)):

    runtime = get_agent_runtime()
    run = runtime.get_run(run_id)

    if run is None:
        raise HTTPException(404, f"unknown run {run_id}")

    return {
        **run.snapshot(),
        "rounds": run.rounds,
        "messages": len(run.messages),
    }


@router.post("/runs/{run_id}/cancel")
async def cancel_run(run_id: str, token: str = Depends(verify_token)):

    runtime = get_agent_runtime()

    if not runtime.cancel(run_id):
        raise HTTPException(409, "run not running or unknown")

    # Whatever this run had queued for the phone dies with it. Without
    # this the run is cancelled while its invocations stay pending, and
    # the handset executes an action for a task nobody is waiting on -
    # the orphaned-operation failure TEST I looks for.
    from server.device_gateway import get_device_gateway

    orphaned = get_device_gateway().cancel_run(run_id)

    return {
        "cancelled": True,
        "run_id": run_id,
        "device_invocations_cancelled": orphaned,
    }


class InterruptRequest(BaseModel):
    reason: str = Field(default="User requested emergency stop")
    session_id: Optional[str] = None


@router.post("/interrupt")
async def interrupt_agent(
    request: Optional[InterruptRequest] = None,
    token: str = Depends(verify_token),
):
    """
    Emergency action interruption (barge-in mechanism).
    Immediately halts running tasks, active agent loops, and pending device actions.
    """
    reason = request.reason if request and request.reason else "User requested emergency stop"
    try:
        from server.runtime import get_runtime
        runtime = get_runtime()
        result = runtime.interrupt(reason=reason)
    except Exception as exc:
        logger.error("Agent interrupt failed: %s", exc)
        result = {
            "interrupted": True,
            "cancelled_tasks": [],
            "cancelled_runs": [],
            "cancelled_device_invocations": 0,
            "message": "Em đã dừng lại ngay lập tức theo lệnh của anh rồi!",
            "error": str(exc),
        }
    return result


@router.post("/tasks/interrupt")
async def interrupt_tasks(
    request: Optional[InterruptRequest] = None,
    token: str = Depends(verify_token),
):
    """Alias for emergency task interruption."""
    return await interrupt_agent(request=request, token=token)


tasks_router = APIRouter(prefix="/api/tasks", tags=["tasks"])


@tasks_router.post("/interrupt")
async def interrupt_tasks_direct(
    request: Optional[InterruptRequest] = None,
    token: str = Depends(verify_token),
):
    """Alias for emergency task interruption mounted under /api/tasks."""
    return await interrupt_agent(request=request, token=token)


# ----------------------------------------------------------------------
# Phase 5B: Durable Tasks & Dynamic Tool APIs
# ----------------------------------------------------------------------

from core.task_acceptance import ArtifactCriterion


class CreateTaskRequest(BaseModel):
    goal: str
    session_id: str = "default"
    steps: Optional[list[dict]] = None
    metadata: dict = Field(default_factory=dict)
    run_async: bool = True
    defer_execution: bool = False
    acceptance_criteria: list[ArtifactCriterion] = Field(default_factory=list, max_length=5)
    durable_clarification: bool = False
    # Absolute Unix timestamp; strict integer or finite float prevents bool,
    # NaN, and infinity from becoming a durable execution deadline.
    deadline_at: Optional[Union[StrictInt, FiniteFloat]] = None

    @field_validator("deadline_at", mode="before")
    @classmethod
    def reject_boolean_deadline(cls, value):
        if isinstance(value, bool):
            raise ValueError("deadline_at must be a finite Unix timestamp")
        return value


class ConfirmTaskRequest(BaseModel):
    confirmation_id: Optional[str] = None
    decision: str = "APPROVED"  # APPROVED or REJECTED
    decision_by: str = "human_operator"
    reason: Optional[str] = None


class ClarifyTaskRequest(BaseModel):
    clarification_id: Optional[str] = None
    answers: dict = Field(default_factory=dict)
    clarified_goal: Optional[str] = None


class SettleStepRequest(BaseModel):
    step_id: str
    ok: bool
    evidence: list[dict] = Field(default_factory=list)
    result: dict = Field(default_factory=dict)
    error: str = ""


_task_runtime_instance = None


def configure_task_runtime(runtime) -> None:
    """Install a TaskRuntime explicitly (tests, custom deployments)."""
    global _task_runtime_instance
    _task_runtime_instance = runtime


def get_task_runtime():
    global _task_runtime_instance
    if _task_runtime_instance is None:
        from agent.task_runtime import TaskRuntime
        try:
            from server.runtime import get_runtime
            bus = get_runtime().bus
        except Exception:
            bus = None

        synthesis_engine = None
        synthesis_policy = None
        try:
            from brain.router import BrainRouter
            from tools.builder.builder import ToolBuilder
            from tools.builder.policy import AutonomousSynthesisPolicy
            from tools.builder.synthesis import ToolSynthesisEngine

            registry = get_device_registry()
            synthesis_llm = BrainRouter()
            builder = ToolBuilder(registry=registry)
            synthesis_engine = ToolSynthesisEngine(llm=synthesis_llm, builder=builder)
            synthesis_policy = AutonomousSynthesisPolicy()
        except Exception as exc:
            logger.warning("TaskRuntime synthesis initialization skipped: %s", exc)

        _task_runtime_instance = TaskRuntime(
            bus=bus,
            synthesis_engine=synthesis_engine,
            synthesis_policy=synthesis_policy,
            interactive_confirmation=True,
        )
    return _task_runtime_instance


def _get_task_executor():
    """Return the one process ToolExecutor used by the inline typed runtime."""
    runtime = _intent_runtime or _agent_runtime
    if runtime is not None:
        executor = getattr(runtime, "executor", None)
        if executor is not None:
            return executor
    return _get_shared_intent_executor(get_device_registry())


@router.post("/tasks")
async def create_durable_task(
    request: CreateTaskRequest,
    token: str = Depends(verify_token),
):
    """Create a durable semantic plan or a caller-authored structured task."""
    if not request.goal.strip():
        raise HTTPException(422, "goal is required")
    criteria = [criterion.model_dump() for criterion in request.acceptance_criteria]
    if criteria:
        from core.task_acceptance import VERIFIER_TOOL, validate_criteria
        try:
            validate_criteria(criteria)
        except ValueError as error:
            raise HTTPException(422, str(error))
        if not request.defer_execution:
            raise HTTPException(422, "acceptance criteria require defer_execution: true")
        if request.steps == []:
            raise HTTPException(422, "acceptance criteria require a nonempty execution plan")
        if _get_task_executor().check(VERIFIER_TOOL):
            raise HTTPException(422, "Enable verify_artifact and configure allowed read paths before preparing criteria")

    task_runtime = get_task_runtime()
    goal = request.goal.strip()

    if request.steps is None:
        agent_runtime = get_intent_runtime()
        executor = _get_task_executor()
        from core.ids import new_task_id
        task_id = new_task_id()
        action_pipeline = getattr(agent_runtime, "action_decision", None)
        if action_pipeline is None:
            raise HTTPException(503, "typed semantic planner is unavailable")
        try:
            resolution = await run_in_threadpool(
                action_pipeline.prepare_task_plan, goal, agent_runtime.llm, task_id=task_id
            )
        except ValueError as error:
            raise HTTPException(422, detail={"code": "INVALID_SEMANTIC_PLAN", "message": str(error)})

        if resolution.plan is not None:
            task = task_runtime.create_typed_task(
                goal=goal,
                session_id=request.session_id,
                task_id=task_id,
                metadata=request.metadata,
                typed_plan=resolution.plan,
                deadline_at=request.deadline_at,
                initially_paused=request.defer_execution,
                acceptance_criteria=criteria,
            )
        elif resolution.status.value in {"clarify", "ambiguous"}:
            if criteria:
                raise HTTPException(422, "Resolve the goal clarification before preparing artifact criteria")
            task = task_runtime.create_pending_typed_task(
                goal=goal,
                session_id=request.session_id,
                task_id=task_id,
                metadata=request.metadata,
                deadline_at=request.deadline_at,
            )
            clarification = task_runtime.create_clarification_request(
                task_id=task_id,
                goal=goal,
                questions=[resolution.clarification or "Please clarify the missing action details."],
            )
            task_runtime.update_task_status(
                task_id,
                "WAITING",
                error=resolution.message or "Additional information is required.",
                recovery_state="WAITING_FOR_CLARIFICATION",
            )
            return {
                **task_runtime.get_task(task_id).to_dict(),
                "status": "WAITING_FOR_CLARIFICATION",
                "clarification_id": clarification.clarification_id,
                "questions": clarification.questions,
            }
        else:
            raise HTTPException(422, detail={
                "code": resolution.code or resolution.status.value.upper(),
                "message": resolution.message or "No executable typed plan was resolved.",
            })
    else:
        executor = _get_task_executor()
        from core.ids import new_task_id

        task_id = new_task_id()
        try:
            steps = task_runtime.preflight_caller_steps(
                list(request.steps), executor, task_id=task_id
            )
        except ValueError as error:
            raise HTTPException(422, detail={"code": "INVALID_STRUCTURED_PLAN", "message": str(error)})
        task = task_runtime.create_task(
            goal=goal,
            session_id=request.session_id,
            task_id=task_id,
            metadata=request.metadata,
            steps=steps,
            deadline_at=request.deadline_at,
            initially_paused=request.defer_execution,
            acceptance_criteria=criteria,
        )

    if task.steps and not request.defer_execution:
        if request.run_async:
            task_runtime.execute_compound_task_async(task.task_id, executor)
        else:
            task = await run_in_threadpool(
                lambda: task_runtime.execute_compound_task(task.task_id, executor)
            )

    return task.to_dict()


@router.get("/tasks")
async def list_durable_tasks(
    status: Optional[str] = None,
    limit: int = 50,
    token: str = Depends(verify_token),
):
    """Lists durable tasks."""
    task_runtime = get_task_runtime()
    tasks = task_runtime.list_tasks(status=status, limit=limit)
    return [t.to_dict() for t in tasks]


@router.get("/tasks/{task_id}")
async def get_durable_task(
    task_id: str,
    token: str = Depends(verify_token),
):
    """Inspects a durable task, its steps, and its recovery state."""
    task_runtime = get_task_runtime()
    task = task_runtime.get_task(task_id)
    if not task:
        raise HTTPException(404, f"unknown task {task_id}")
    return task.to_dict()


@router.get("/tasks/{task_id}/recovery")
async def get_task_recovery(task_id: str, token: str = Depends(verify_token)):
    """Inspect recovery state without executing or probing tools."""
    try:
        return get_task_runtime().recovery_status(task_id)
    except ValueError as error:
        raise HTTPException(404, str(error)) from error


@router.post("/tasks/{task_id}/recover")
async def recover_durable_task(task_id: str, token: str = Depends(verify_token)):
    """Reconcile only this task; unknown outcomes still require evidence settlement."""
    runtime = get_task_runtime()
    if runtime.get_task(task_id) is None:
        raise HTTPException(404, f"unknown task {task_id}")
    task = await run_in_threadpool(runtime.recover_task, task_id, _get_task_executor())
    return {"task_id": task_id, "status": task.status,
            "recovery": runtime.recovery_status(task_id)}


@router.post("/tasks/{task_id}/pause")
async def pause_durable_task(
    task_id: str,
    token: str = Depends(verify_token),
):
    task_runtime = get_task_runtime()
    if not task_runtime.pause_task(task_id):
        raise HTTPException(409, f"task {task_id} not running or cannot be paused")
    return {"paused": True, "task_id": task_id}


@router.post("/tasks/{task_id}/resume")
async def resume_durable_task(
    task_id: str,
    token: str = Depends(verify_token),
):
    from agent.task_runtime import TaskStatus

    task_runtime = get_task_runtime()
    task, steps = task_runtime.resume_task(task_id)
    if not task:
        raise HTTPException(404, f"unknown task {task_id}")

    if TaskStatus(task.status).is_terminal:
        return {"resumed": False, "task_id": task_id, "status": task.status}
    if task.status == TaskStatus.WAITING.value:
        if task.recovery_state != "WAITING_FOR_USER":
            return {"resumed": False, "task_id": task_id, "status": task.status}
        try:
            task = task_runtime.acknowledge_user_mediated_step(task_id)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
    executor = _get_task_executor()
    task_runtime.execute_compound_task_async(task_id, executor)
    return {"resumed": True, "task_id": task_id, "status": task.status}


@router.post("/tasks/{task_id}/cancel")
async def cancel_durable_task(
    task_id: str,
    reason: str = "User requested cancellation",
    token: str = Depends(verify_token),
):
    task_runtime = get_task_runtime()
    if not task_runtime.cancel_task(task_id, reason=reason):
        raise HTTPException(409, f"task {task_id} already terminal or unknown")
    return {"cancelled": True, "task_id": task_id}


@router.post("/tasks/{task_id}/settle")
async def settle_durable_step(
    task_id: str,
    request: SettleStepRequest,
    token: str = Depends(verify_token),
):
    """
    Settle an ambiguous mutation step using verified late evidence or postcondition.
    """
    task_runtime = get_task_runtime()
    try:
        step = task_runtime.settle_ambiguous_step(
            task_id=task_id,
            step_id=request.step_id,
            ok=request.ok,
            result=request.result,
            evidence=request.evidence,
            error=request.error,
        )
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    if not step:
        raise HTTPException(404, f"unknown step {request.step_id}")
    return step.to_dict()


@router.post("/tasks/{task_id}/confirm")
async def confirm_durable_task(
    task_id: str,
    request: ConfirmTaskRequest,
    token: str = Depends(verify_token),
):
    """
    Approves or rejects a pending human confirmation for a dangerous/sensitive step.
    If approved, resumes task execution from the confirmed step.
    If rejected, marks step and task as failed/rejected without executing the tool.
    """
    task_runtime = get_task_runtime()
    task = task_runtime.get_task(task_id)
    if not task:
        raise HTTPException(404, f"unknown task {task_id}")

    executor = _get_task_executor()
    schema_state, _ = task_runtime._validate_task_for_execution(
        task, task_runtime.list_steps(task_id), executor
    )
    if schema_state != "ready":
        raise HTTPException(409, "task is not a valid executable typed/structured plan")

    try:
        conf = task_runtime.resolve_confirmation(
            task_id=task_id,
            decision=request.decision,
            confirmation_id=request.confirmation_id,
            decision_by=request.decision_by,
            reason=request.reason,
        )
    except ValueError as val_err:
        raise HTTPException(409, str(val_err))

    if conf.status == "APPROVED":
        from agent.overnight import membership
        if membership(task_runtime, task_id) is not None:
            return {"confirmed": True, "task_id": task_id, "confirmation_id": conf.confirmation_id,
                    "decision": "APPROVED", "status": "AWAITING_BATCH_RESUME"}
        task_runtime.execute_compound_task_async(task_id, executor)
        return {
            "confirmed": True,
            "task_id": task_id,
            "confirmation_id": conf.confirmation_id,
            "decision": "APPROVED",
            "status": "RESUMING",
        }
    else:
        return {
            "confirmed": False,
            "task_id": task_id,
            "confirmation_id": conf.confirmation_id,
            "decision": conf.decision,
            "status": "REJECTED",
        }


@router.post("/tasks/{task_id}/clarify")
async def clarify_durable_task(
    task_id: str,
    request: ClarifyTaskRequest,
    token: str = Depends(verify_token),
):
    from agent.task_runtime import TaskStatus

    """
    Answers an ambiguous goal clarification request, updating the durable task
    and resuming planning / execution with the provided answers.
    """
    task_runtime = get_task_runtime()
    task = task_runtime.get_task(task_id)
    if not task:
        raise HTTPException(404, f"unknown task {task_id}")

    metadata = task.metadata if isinstance(task.metadata, dict) else {}
    if (
        metadata.get("task_schema_version") != 1
        or metadata.get("task_plan_kind") != "typed_semantic"
        or metadata.get("task_plan_state") != "awaiting_clarification"
        or task.status != TaskStatus.WAITING.value
        or task_runtime.list_steps(task_id)
    ):
        raise HTTPException(409, "only an unexecuted typed task awaiting clarification can be clarified")

    agent_runtime = get_intent_runtime()
    action_pipeline = getattr(agent_runtime, "action_decision", None)
    if action_pipeline is None:
        raise HTTPException(503, "typed semantic planner is unavailable")
    executor = _get_task_executor()

    try:
        resolved_clar = task_runtime.resolve_clarification(
            task_id=task_id,
            clarification_id=request.clarification_id,
            answers=request.answers,
            clarified_goal=request.clarified_goal,
        )
    except ValueError as val_err:
        raise HTTPException(409, str(val_err))

    if request.clarified_goal:
        combined_goal = request.clarified_goal.strip()
    else:
        ans_parts = [f"{k}: {v}" for k, v in request.answers.items()]
        combined_goal = f"{task.goal} ({'; '.join(ans_parts)})"

    try:
        resolution = action_pipeline.prepare_task_plan(
            combined_goal, agent_runtime.llm, task_id=task_id
        )
    except ValueError as error:
        task_runtime.update_pending_typed_task_goal(task_id, goal=combined_goal)
        new_clar = task_runtime.create_clarification_request(
            task_id=task_id,
            goal=combined_goal,
            questions=["Please restate the requested action and any missing details."],
        )
        task_runtime.update_task_status(
            task_id,
            TaskStatus.WAITING.value,
            error=f"Semantic plan needs clarification: {error}",
            recovery_state="WAITING_FOR_CLARIFICATION",
        )
        return {
            "task_id": task_id,
            "status": "WAITING_FOR_CLARIFICATION",
            "goal": combined_goal,
            "clarification_id": new_clar.clarification_id,
            "questions": new_clar.questions,
        }

    if resolution.plan is None and resolution.status.value in {"clarify", "ambiguous"}:
        task_runtime.update_pending_typed_task_goal(task_id, goal=combined_goal)
        new_clar = task_runtime.create_clarification_request(
            task_id=task_id,
            goal=combined_goal,
            questions=[resolution.clarification or "Please clarify the requested action."],
        )
        task_runtime.update_task_status(
            task_id,
            TaskStatus.WAITING.value,
            error=resolution.message or "Further clarification is required.",
            recovery_state="WAITING_FOR_CLARIFICATION",
        )
        return {
            "clarified": False,
            "task_id": task_id,
            "status": "WAITING_FOR_CLARIFICATION",
            "clarification_id": new_clar.clarification_id,
            "questions": new_clar.questions,
        }

    if resolution.plan is None:
        task_runtime.update_task_status(
            task_id,
            TaskStatus.FAILED.value,
            error=resolution.message or "The clarified request could not be resolved safely.",
            recovery_state="TYPED_PLAN_RESOLUTION_FAILED",
        )
        raise HTTPException(422, detail={
            "code": resolution.code or resolution.status.value.upper(),
            "message": resolution.message or "The clarified request could not be resolved safely.",
        })

    try:
        task_runtime.install_typed_task_plan(
            task_id, goal=combined_goal, typed_plan=resolution.plan
        )
    except ValueError as error:
        raise HTTPException(409, str(error))
    task_runtime.execute_compound_task_async(task_id, executor)
    return {
        "clarified": True,
        "task_id": task_id,
        "clarification_id": resolved_clar.clarification_id,
        "status": "READY",
        "steps_count": len(resolution.plan.steps),
    }


@router.get("/tasks/{task_id}/confirmations")
async def list_task_confirmations(
    task_id: str,
    token: str = Depends(verify_token),
):
    task_runtime = get_task_runtime()
    task = task_runtime.get_task(task_id)
    if not task:
        raise HTTPException(404, f"unknown task {task_id}")
    confs = task_runtime.list_confirmations_for_task(task_id)
    return [c.to_dict() for c in confs]


@router.get("/tasks/{task_id}/clarifications")
async def list_task_clarifications(
    task_id: str,
    token: str = Depends(verify_token),
):
    task_runtime = get_task_runtime()
    task = task_runtime.get_task(task_id)
    if not task:
        raise HTTPException(404, f"unknown task {task_id}")
    clars = task_runtime.list_clarifications_for_task(task_id)
    return [c.to_dict() for c in clars]


@router.get("/tasks/{task_id}/steps")
async def list_task_steps(
    task_id: str,
    token: str = Depends(verify_token),
):
    task_runtime = get_task_runtime()
    task = task_runtime.get_task(task_id)
    if not task:
        raise HTTPException(404, f"unknown task {task_id}")
    steps = task_runtime.list_steps(task_id)
    return [s.to_dict() for s in steps]


# --- Dynamic Tools Endpoints ---

@router.get("/tools/dynamic")
async def list_dynamic_tools_endpoint(
    token: str = Depends(verify_token),
):
    registry = get_device_registry()
    tools = []
    for name in registry.names():
        tool = registry.get(name)
        provenance = registry.get_provenance(name) or {}
        if provenance or getattr(tool, "is_dynamic", False):
            tools.append({
                "name": name,
                "version": registry.get_version(name),
                "is_active": registry.is_active(name),
                "is_revoked": registry.is_revoked(name),
                "provenance": provenance,
            })
    return {"tools": tools}


@router.get("/tools/dynamic/{tool_name}")
async def get_dynamic_tool_endpoint(
    tool_name: str,
    token: str = Depends(verify_token),
):
    registry = get_device_registry()
    tool = registry.get(tool_name)
    if not tool:
        raise HTTPException(404, f"unknown tool {tool_name}")
    return {
        "name": tool_name,
        "version": registry.get_version(tool_name),
        "is_active": registry.is_active(tool_name),
        "is_revoked": registry.is_revoked(tool_name),
        "provenance": registry.get_provenance(tool_name) or {},
        "risk": getattr(tool, "risk", "safe"),
    }


@router.post("/tools/dynamic/{tool_name}/approve")
async def approve_dynamic_tool_endpoint(
    tool_name: str,
    approver: str = "operator",
    token: str = Depends(verify_token),
):
    registry = get_device_registry()
    tool = registry.get(tool_name)
    if not tool:
        raise HTTPException(404, f"unknown tool {tool_name}")
    provenance = registry.get_provenance(tool_name) or {}
    provenance["approved_by"] = approver
    provenance["approved_at"] = time.time()
    registry.activate(tool_name)
    return {"approved": True, "tool_name": tool_name, "approver": approver}


@router.post("/tools/dynamic/{tool_name}/revoke")
async def revoke_dynamic_tool_endpoint(
    tool_name: str,
    reason: str = "Revoked by operator",
    token: str = Depends(verify_token),
):
    registry = get_device_registry()
    if not registry.revoke(tool_name, reason=reason):
        raise HTTPException(404, f"unknown tool {tool_name}")
    return {"revoked": True, "tool_name": tool_name, "reason": reason}


@router.post("/tools/dynamic/{tool_name}/rollback")
async def rollback_dynamic_tool_endpoint(
    tool_name: str,
    target_version: int = 1,
    token: str = Depends(verify_token),
):
    registry = get_device_registry()
    if not registry.rollback(tool_name):
        raise HTTPException(409, f"cannot rollback tool {tool_name}")
    return {"rolled_back": True, "tool_name": tool_name, "current_version": registry.get_version(tool_name)}
