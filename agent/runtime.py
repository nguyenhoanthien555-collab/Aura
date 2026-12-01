"""
The agent runtime.

One authoritative multi-round loop. Every caller - the server API, the
CLI harness, benchmarks, tests - drives tasks through this module, which
is what retires the family of bugs the old design bred by having three
half-loops (device tick state, chat tool path, ad-hoc intents) that each
kept state in different places.

Shape of one run:

    goal -> [model round] -> tool calls -> policy gates -> execution
         -> structured envelopes -> fresh observations -> model round
         -> ... -> verified completion | explicit failure

Termination is enumerated, never emergent. The step ceiling exists as a
safety net only - a run that ends on it is recorded as STEP_CEILING,
which is a diagnosis, not an outcome. Convergence happens because the
goal was achieved AND its postconditions verified; anything else stops
the loop under a named reason (FAILED, CANCELLED, RETRY_EXHAUSTED,
MODEL_ERROR).

Two execution sites, one protocol:

    inline      the runtime executes through the ToolExecutor here
                (loopback bridges, adb harnesses, desktop/file tools)
    deferred    the runtime hands tool-call directives to a device that
                polls (the Android step endpoint), and folds the device's
                structured reports back as tool messages next round

Both produce identical transcripts, envelopes and observations, so a
task debugged over the CLI replays byte-for-byte against the live path.
"""

import json
import re
import threading
import time
from dataclasses import dataclass, field
from enum import Enum

from brain.native_fc import ModelTurn, ToolCallRequest
from core.ids import new_run_id, new_task_id, new_tool_call_id
from core.logger import logger
from core.observations import ObservationKind, ObservationStore
from core.capabilities import resolve_capability
from core.capabilities.discovery import SkillDiscovery
from core.capabilities.models import CapabilityState
from core.trace import emit_trace, provider_label
from tools.schema import openai_tools_payload


class RunStatus(str, Enum):

    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


class StopReason(str, Enum):
    """
    Why a run stopped. Every value is a statement someone can act on;
    there is deliberately no generic "steps ran out" success-shaped
    answer, because that ambiguity was the old loop's signature failure.
    """

    GOAL_VERIFIED = "goal_verified"
    COMPLETED_UNVERIFIED = "completed_unverified"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RETRY_EXHAUSTED = "retry_exhausted"
    MODEL_ERROR = "model_error"
    STEP_CEILING = "step_ceiling"


# Risk names whose results must carry verification evidence before a run
# may claim completion. Mirrors the ToolRisk ladder rather than inventing
# a second classification.
MUTATING_RISKS = frozenset({"dangerous", "sensitive"})

# How many corrective rounds a completion claim may be sent back for
# verification before it is accepted as unverified. Bounded: verification
# nudging must be able to lose gracefully.
MAX_VERIFY_ROUNDS = 2

# Consecutive failed tool calls tolerated before the run fails outright.
MAX_CONSECUTIVE_FAILURES = 4

# Transcript budget before compaction. Rounds are pairs (assistant +
# tool results); keeping the last few verbatim preserves exactly the
# facts the current decision depends on.
COMPACTION_THRESHOLD_ROUNDS = 12

KEEP_VERBATIM_ROUNDS = 6

# Anything longer than this in an old message is a payload (a tree, a
# frame reference block), and payloads are what compaction exists for.
COMPACTION_MIN_LENGTH = 600

# Corrective nudges allowed before an unobserved answer is filed
# as completed-unverified: nudging must be able to lose
# gracefully rather than trap a run forever.
MAX_UNOBSERVED_ANSWERS = 2


@dataclass
class AgentRun:
    """
    One execution of the loop, with everything it owns.

    All mutable state lives here - never on the runtime, which serves
    every session concurrently, and never as loose strings on a caller.
    """

    run_id: str
    task_id: str
    session_id: str
    goal: str

    status: RunStatus = RunStatus.RUNNING
    stop_reason: StopReason | None = None
    stop_detail: str = ""

    # Wire-form transcript: roles user / assistant / tool. Compacted in
    # place by `_compact`.
    messages: list[dict] = field(default_factory=list)

    rounds: int = 0
    tool_call_count: int = 0
    consecutive_failures: int = 0
    verify_rounds: int = 0

    # (tool, tool_call_id, reason) for mutating calls lacking verified
    # postconditions - the queue a completion claim must empty.
    unverified: list[tuple] = field(default_factory=list)

    created_at: float = field(default_factory=time.time)

    # Question-shaped goals ("what app is open?") must be answered from a
    # successful observation; these track whether one actually happened.
    requires_observation: bool = False
    observed_ok: int = 0
    unobserved_rounds: int = 0

    def snapshot(self) -> dict:
        """Status for APIs and logs, without the transcript bulk."""

        return {
            "run_id": self.run_id,
            "task_id": self.task_id,
            "session_id": self.session_id,
            "goal": self.goal,
            "status": self.status.value,
            "stop_reason": (
                self.stop_reason.value if self.stop_reason else None
            ),
            "rounds": self.rounds,
            "tool_call_count": self.tool_call_count,
            "unverified_count": len(self.unverified),
        }


@dataclass(frozen=True)
class Directive:
    """
    What one round decided.

    Either `tool_calls` carries calls to perform (with their runtime ids
    pre-assigned), or `text` is the final answer. `envelopes` carries the
    structured results when the calls were executed inline.
    """

    kind: str                      # "tool_calls" | "final"
    text: str = ""
    tool_calls: tuple = ()
    envelopes: tuple = ()

    def to_dict(self) -> dict:

        base = {"type": self.kind}

        if self.kind == "final":
            base["text"] = self.text
        else:
            base["tool_calls"] = [
                {
                    "tool_call_id": call_id,
                    "tool": request.name,
                    "arguments": request.arguments,
                }
                for call_id, request in self.tool_calls
            ]
            base["results"] = list(self.envelopes)

        return base


def _result_payload(result) -> dict:
    """Structured result values, decoded from the tool's output line."""

    if not getattr(result, "ok", False):
        return {}

    import json as _json

    try:
        decoded = _json.loads(result.output)
        return decoded if isinstance(decoded, dict) else {"value": decoded}
    except (ValueError, TypeError):
        return {"output": result.output}


def _check_target(envelope: dict) -> str:
    """
    The state a verify/wait_for checked, extracted from its arguments:
    'package_is=com.y' -> 'com.y', 'foreground=com.y' -> 'com.y'.
    Empty when the check names no comparable target.
    """

    arguments = envelope.get("arguments") or {}

    raw = (
        arguments.get("check")
        or arguments.get("condition")
        or ""
    )

    _, _, value = str(raw).partition("=")

    return value.strip()


class AgentRuntime:
    """
    Owns runs, tools, observations and the loop itself.

    Constructed once per process with its dependencies injected; all
    per-task state lives on AgentRun objects, so one instance serves
    every session without sharing a mutable field between them.
    """

    def __init__(
        self,
        llm,
        executor=None,
        registry=None,
        observations: ObservationStore | None = None,
        system_prompt: str = "",
        max_steps: int = 25,
        deferred: bool = False,
        clock=time.time,
        synthesis_engine=None,
        synthesis_policy=None,
        action_decision=None,
    ):
        """
        `llm` is anything with generate_with_tools(system, messages,
        tools) -> ModelTurn. `executor` is a ToolExecutor (policy gates
        included); when omitted, only deferred mode works.

        `deferred=True` selects the device-polling execution site: tool
        calls are returned as directives instead of being executed here,
        and the reports arrive through `fold_tool_reports`.
        """

        self.llm = llm
        self.executor = executor
        self.registry = registry
        self.observations = observations or ObservationStore(clock=clock)
        self.system_prompt = system_prompt
        self.max_steps = max_steps
        self.deferred = deferred
        self._clock = clock
        self.synthesis_engine = synthesis_engine
        self.synthesis_policy = synthesis_policy
        self.action_decision = action_decision

        self._runs: dict[str, AgentRun] = {}
        self._lock = threading.Lock()
        self.discovery = SkillDiscovery()
        from core.capabilities.gap import CapabilityGapEngine
        self.gap_engine = CapabilityGapEngine(discovery=self.discovery, registry=self.registry)

        if not deferred and executor is None:
            raise ValueError(
                "AgentRuntime needs an executor for inline mode, or "
                "deferred=True for device-driven execution"
            )
        if action_decision is not None and deferred:
            raise ValueError(
                "typed action decisions require inline ToolExecutor execution; "
                "deferred tool directives are not an execution authority"
            )

        self._tools_payload = []

    # ------------------------------------------------------------------
    # Run lifecycle
    # ------------------------------------------------------------------

    def start_run(
        self,
        goal: str,
        session_id: str,
        task_id: str | None = None,
    ) -> AgentRun:
        """
        A new run for one goal in one session.

        A run never reuses another's transcript: the goal becomes this
        run's first and only user message, which is the structural reason
        a previous task's response cannot satisfy a new request.
        """

        run = AgentRun(
            run_id=new_run_id(),
            task_id=task_id or new_task_id(),
            session_id=session_id,
            goal=goal,
        )

        run.messages.append({"role": "user", "content": f"Goal: {goal}"})
        run.requires_observation = self._requires_observation_goal(goal)

        with self._lock:
            self._runs[run.run_id] = run

        self._persist_run(run)
        return run

    def get_run(self, run_id: str) -> AgentRun | None:
        with self._lock:
            run = self._runs.get(run_id)
            if run is not None:
                return run

        loaded = self._load_run(run_id)
        if loaded is not None:
            with self._lock:
                self._runs[run_id] = loaded
            return loaded
        return None

    def _persist_run(self, run: AgentRun) -> None:
        """Durable persistence for AgentRun to survive server restarts."""
        try:
            from memory.sqlite import SessionLocal, init_agent_run_tables, db_lock
            from memory.models import AgentRunRecord, timestamp_now
            init_agent_run_tables()
            with db_lock:
                with SessionLocal() as session:
                    rec = session.get(AgentRunRecord, run.run_id)
                    if rec is None:
                        rec = AgentRunRecord(
                            run_id=run.run_id,
                            task_id=run.task_id,
                            session_id=run.session_id,
                            goal=run.goal,
                            status=run.status.value,
                            stop_reason=run.stop_reason.value if run.stop_reason else "",
                            stop_detail=run.stop_detail,
                            rounds=run.rounds,
                            tool_call_count=run.tool_call_count,
                            consecutive_failures=run.consecutive_failures,
                            verify_rounds=run.verify_rounds,
                            requires_observation=run.requires_observation,
                            observed_ok=run.observed_ok,
                            unobserved_rounds=run.unobserved_rounds,
                            messages_json=json.dumps(run.messages),
                            unverified_json=json.dumps(run.unverified),
                            created_at=run.created_at,
                            updated_at=timestamp_now(),
                        )
                        session.add(rec)
                    else:
                        rec.status = run.status.value
                        rec.stop_reason = run.stop_reason.value if run.stop_reason else ""
                        rec.stop_detail = run.stop_detail
                        rec.rounds = run.rounds
                        rec.tool_call_count = run.tool_call_count
                        rec.consecutive_failures = run.consecutive_failures
                        rec.verify_rounds = run.verify_rounds
                        rec.observed_ok = run.observed_ok
                        rec.unobserved_rounds = run.unobserved_rounds
                        rec.messages_json = json.dumps(run.messages)
                        rec.unverified_json = json.dumps(run.unverified)
                        rec.updated_at = timestamp_now()
                    session.commit()
        except Exception as err:
            logger.debug("Run %s persistence skipped or failed: %s", run.run_id, err)

    def _load_run(self, run_id: str) -> AgentRun | None:
        """Restore AgentRun from durable SQLite store if not in memory."""
        try:
            from memory.sqlite import SessionLocal, db_lock
            from memory.models import AgentRunRecord
            with db_lock:
                with SessionLocal() as session:
                    rec = session.get(AgentRunRecord, run_id)
                    if rec is None:
                        return None

                    status = RunStatus(rec.status) if rec.status in RunStatus._value2member_map_ else RunStatus.FAILED
                    stop_reason = StopReason(rec.stop_reason) if rec.stop_reason and rec.stop_reason in StopReason._value2member_map_ else None

                    messages = []
                    try:
                        messages = json.loads(rec.messages_json)
                    except Exception:
                        pass

                    unverified = []
                    try:
                        unverified = [tuple(x) for x in json.loads(rec.unverified_json)]
                    except Exception:
                        pass

                    run = AgentRun(
                        run_id=rec.run_id,
                        task_id=rec.task_id,
                        session_id=rec.session_id,
                        goal=rec.goal,
                        status=status,
                        stop_reason=stop_reason,
                        stop_detail=rec.stop_detail,
                        messages=messages,
                        rounds=rec.rounds,
                        tool_call_count=rec.tool_call_count,
                        consecutive_failures=rec.consecutive_failures,
                        verify_rounds=rec.verify_rounds,
                        unverified=unverified,
                        created_at=rec.created_at,
                        requires_observation=rec.requires_observation,
                        observed_ok=rec.observed_ok,
                        unobserved_rounds=rec.unobserved_rounds,
                    )
                    return run
        except Exception as err:
            logger.debug("Run %s restoration failed: %s", run_id, err)
            return None

    # ------------------------------------------------------------------
    # Interrupted-run recovery (P4.5.2)
    # ------------------------------------------------------------------

    def list_interrupted_runs(self, session_factory=None) -> list[str]:
        """
        Scan SQLite for runs still marked ``running`` — these are candidates
        that were interrupted by a crash or process termination.
        """
        try:
            from memory.sqlite import SessionLocal, db_lock
            from memory.models import AgentRunRecord
            factory = session_factory or SessionLocal
            with db_lock:
                with factory() as session:
                    recs = (
                        session.query(AgentRunRecord.run_id)
                        .filter(AgentRunRecord.status == "running")
                        .all()
                    )
                    return [r.run_id for r in recs]
        except Exception as err:
            logger.debug("list_interrupted_runs failed: %s", err)
            return []

    def recover_interrupted_run(
        self,
        run_id: str,
        session_factory=None,
    ) -> AgentRun | None:
        """
        Load a run from durable storage and reconcile its transcript so
        that ``advance()`` can safely be called on the **same run ID**.

        If the last assistant message contains ``tool_calls`` without
        matching ``tool`` response messages, synthesize timeout responses
        so the transcript is valid for the next LLM call.

        Returns the recovered ``AgentRun`` (status either RUNNING or
        INTERRUPTED) or ``None`` if the run cannot be found.
        """
        with self._lock:
            if session_factory:
                # Support isolated DBs in tests
                run = self._load_run_with_factory(run_id, session_factory)
            else:
                run = self._load_run(run_id)
            if run is None:
                return None

            # Safe validation for corrupted transcripts
            if not isinstance(run.messages, list):
                logger.warning("Run %s has corrupted non-list messages transcript; marking failed", run_id)
                run.messages = []
                run.status = RunStatus.FAILED
                run.stop_reason = StopReason.INTERNAL_ERROR
                run.stop_detail = "Corrupted message transcript in durable storage"
                self._persist_run(run)
                self._runs[run_id] = run
                return run

            # Reconcile transcript: find pending tool_calls without responses
            pending_tool_call_ids = self._find_pending_tool_calls(run.messages)

            if pending_tool_call_ids:
                # Synthesize timeout tool responses for each unresolved call
                for tc_id, tc_name in pending_tool_call_ids:
                    run.messages.append({
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "content": json.dumps({
                            "ok": False,
                            "status": "TIMEOUT_RECOVERY",
                            "tool": tc_name,
                            "error": {
                                "code": "PROCESS_CRASH_RECOVERY",
                                "message": (
                                    f"Tool call {tc_id} ({tc_name}) was interrupted "
                                    f"by process crash. Result unknown. The system "
                                    f"has recovered this run for safe continuation."
                                ),
                            },
                        }),
                    })
                run.status = RunStatus.INTERRUPTED
                logger.info(
                    "Run %s recovered with %d synthesized timeout responses",
                    run_id,
                    len(pending_tool_call_ids),
                )
            else:
                # Transcript is clean; run can continue directly
                if run.status == RunStatus.RUNNING:
                    logger.info("Run %s recovered cleanly — no pending tool calls", run_id)

            # Re-persist the reconciled state
            self._persist_run(run)

            self._runs[run_id] = run
            return run

    def _load_run_with_factory(self, run_id: str, session_factory) -> AgentRun | None:
        """Load a run using an explicit session factory (for test isolation)."""
        try:
            from memory.models import AgentRunRecord
            with session_factory() as session:
                rec = session.get(AgentRunRecord, run_id)
                if rec is None:
                    return None

                status = RunStatus(rec.status) if rec.status in RunStatus._value2member_map_ else RunStatus.FAILED
                stop_reason = StopReason(rec.stop_reason) if rec.stop_reason and rec.stop_reason in StopReason._value2member_map_ else None

                messages = []
                try:
                    messages = json.loads(rec.messages_json)
                except Exception:
                    pass

                unverified = []
                try:
                    unverified = [tuple(x) for x in json.loads(rec.unverified_json)]
                except Exception:
                    pass

                return AgentRun(
                    run_id=rec.run_id,
                    task_id=rec.task_id,
                    session_id=rec.session_id,
                    goal=rec.goal,
                    status=status,
                    stop_reason=stop_reason,
                    stop_detail=rec.stop_detail,
                    messages=messages,
                    rounds=rec.rounds,
                    tool_call_count=rec.tool_call_count,
                    consecutive_failures=rec.consecutive_failures,
                    verify_rounds=rec.verify_rounds,
                    unverified=unverified,
                    created_at=rec.created_at,
                    requires_observation=rec.requires_observation,
                    observed_ok=rec.observed_ok,
                    unobserved_rounds=rec.unobserved_rounds,
                )
        except Exception as err:
            logger.debug("Run %s restoration (factory) failed: %s", run_id, err)
            return None

    @staticmethod
    def _find_pending_tool_calls(messages: list[dict]) -> list[tuple[str, str]]:
        """
        Walk the message transcript and find assistant tool_calls whose
        corresponding tool responses have not yet arrived.

        Returns list of ``(tool_call_id, function_name)`` tuples.
        """
        # Collect all tool_call_ids that have responses
        responded_ids: set[str] = set()
        for msg in messages:
            if msg.get("role") == "tool" and msg.get("tool_call_id"):
                responded_ids.add(msg["tool_call_id"])

        # Walk backwards to find the last assistant message with tool_calls
        pending: list[tuple[str, str]] = []
        for msg in reversed(messages):
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                for tc in msg["tool_calls"]:
                    tc_id = tc.get("id", "")
                    tc_name = tc.get("function", {}).get("name", "unknown")
                    if tc_id and tc_id not in responded_ids:
                        pending.append((tc_id, tc_name))
                break  # Only check the last assistant turn with tool_calls

        return pending


    def cancel(self, run_id: str) -> bool:
        """User-initiated stop. Takes effect at the next round boundary."""

        run = self.get_run(run_id)

        if run is None or run.status is not RunStatus.RUNNING:
            return False

        self._stop(run, StopReason.CANCELLED, "cancelled by owner")
        return True

    def cancel_all_active_runs(self) -> list[str]:
        """Cancels all currently running agent runs."""
        cancelled = []
        for run_id, run in list(self._runs.items()):
            if getattr(run, "status", None) is RunStatus.RUNNING:
                if self.cancel(run_id):
                    cancelled.append(run_id)
        return cancelled

    def _maybe_synthesize_gap(self, run: AgentRun) -> None:
        """
        Phase 5B.3: Autonomous Capability Gap -> Tool Synthesis and Promotion.

        If a request cannot be fulfilled by registered capabilities, is eligible
        under AutonomousSynthesisPolicy, and inline execution with a synthesis engine
        is enabled, autonomously synthesize, validate, test, and promote the required
        tool into self.registry BEFORE model turn round 0.
        """
        if self.deferred or self.synthesis_engine is None:
            return

        try:
            match_state, gap = self.gap_engine.evaluate_capability(run.goal)
            if gap is None:
                return

            if self.synthesis_policy is not None:
                eligible, reason = self.synthesis_policy.is_eligible(
                    gap, depth=0, registry=self.registry
                )
                if not eligible:
                    logger.info(
                        "Run %s autonomous synthesis not eligible for gap %s: %s",
                        run.run_id,
                        gap.gap_id,
                        reason,
                    )
                    return

            cap_name = gap.requested_capability
            lock_acquired = True
            wait_event = None
            if self.synthesis_policy is not None and hasattr(self.synthesis_policy, "acquire_synthesis_lock"):
                lock_acquired, wait_event = self.synthesis_policy.acquire_synthesis_lock(cap_name)

            if not lock_acquired and wait_event is not None:
                logger.info("Run %s waiting for concurrent synthesis of %s...", run.run_id, cap_name)
                wait_event.wait(timeout=45.0)
                return

            try:
                target_tool_name = cap_name.replace(".", "_").replace("-", "_").lower()
                if self.registry and self.registry.has(target_tool_name):
                    logger.info("Tool '%s' already registered in registry; skipping synthesis", target_tool_name)
                    return

                logger.info(
                    "Run %s initiating autonomous synthesis for gap %s: capability='%s', intent='%s'",
                    run.run_id,
                    gap.gap_id,
                    cap_name,
                    run.goal,
                )
                tool, report, synth_res = self.synthesis_engine.synthesize_and_promote(
                    gap, approver="autonomous_policy"
                )
                if tool is not None:
                    logger.info(
                        "Run %s autonomous synthesis succeeded: promoted tool '%s' (v%s)",
                        run.run_id,
                        tool.name,
                        getattr(tool, "version", 1),
                    )
                    self.discovery = SkillDiscovery()
                    from core.capabilities.gap import CapabilityGapEngine
                    self.gap_engine = CapabilityGapEngine(discovery=self.discovery, registry=self.registry)
                else:
                    failure_detail = (
                        synth_res.failure_reason
                        if synth_res
                        else (report.errors if report else "unknown")
                    )
                    logger.warning(
                        "Run %s autonomous synthesis failed for '%s': %s",
                        run.run_id,
                        cap_name,
                        failure_detail,
                    )
            finally:
                if lock_acquired and self.synthesis_policy is not None and hasattr(self.synthesis_policy, "release_synthesis_lock"):
                    self.synthesis_policy.release_synthesis_lock(cap_name)

        except Exception as synth_err:
            logger.error("Run %s unexpected error in _maybe_synthesize_gap: %s", run.run_id, synth_err)

    # ------------------------------------------------------------------
    # The loop
    # ------------------------------------------------------------------

    def advance(self, run: AgentRun) -> Directive:
        """
        One round: ask the model, then either execute what it asked for
        (inline) or hand the calls back (deferred).
        """

        if run.status is not RunStatus.RUNNING:
            raise RuntimeError(f"run {run.run_id} is {run.status.value}")

        if run.rounds == 0 and self.action_decision is None:
            self._maybe_synthesize_gap(run)

        if self.action_decision is not None and run.tool_call_count == 0:
            refusal = self._execute_typed_request(run)
            if refusal is not None:
                self._persist_run(run)
                return refusal

        try:
            turn = self._model_round(run)
        except Exception as error:
            logger.warning("Model round failed for %s: %s", run.run_id, error)
            self._stop(run, StopReason.MODEL_ERROR, str(error))
            return Directive(kind="final", text=f"model error: {error}")

        if turn.is_empty:
            # Silence is not completion. One retry with an explicit
            # correction, then fail under a name.
            run.messages.append({
                "role": "user",
                "content": "Your last reply was empty. Either call a tool "
                           "or state the final answer.",
            })
            run.consecutive_failures += 1

            if run.consecutive_failures >= 2:
                self._stop(run, StopReason.FAILED, "model produced empty rounds")
                return Directive(kind="final", text="failed: empty model reply")

            return self.advance(run)

        if turn.wants_tools and self.action_decision is not None:
            self._stop(
                run,
                StopReason.FAILED,
                "MODEL_PROPOSED_UNTYPED_ACTION",
            )
            directive = Directive(
                kind="final",
                text=(
                    "No additional action ran. The request must be resolved "
                    "through the typed intent and capability boundary."
                ),
            )
        elif turn.wants_tools:
            directive = self._take_tool_calls(run, turn)
        else:
            directive = self._consider_completion(run, turn)

        self._persist_run(run)
        return directive

    def run_to_completion(self, run: AgentRun) -> AgentRun:
        """
        Drive rounds until the run stops, inline.

        The step ceiling bounds runaway runs but no path to success runs
        through it: every other exit is a named verdict first.
        """

        while run.status is RunStatus.RUNNING:

            if run.rounds >= self.max_steps:
                self._stop(
                    run,
                    StopReason.STEP_CEILING,
                    f"reached the {self.max_steps}-round safety ceiling",
                )
                break

            self.advance(run)

        return run

    # ------------------------------------------------------------------
    # Deferred (device-driven) mode
    # ------------------------------------------------------------------

    def fold_tool_reports(self, run: AgentRun, envelopes: list[dict]) -> None:
        """
        Turn device-reported results into transcript messages.

        The deferred twin of inline execution: the phone performed the
        calls this runtime handed out and sends back structured reports
        shaped exactly like inline envelopes. Folding is bookkeeping
        only - verification verdicts are read here just as they are from
        an inline run.
        """
        last_msg = run.messages[-1] if run.messages else {}
        expected_calls = last_msg.get("tool_calls", []) if isinstance(last_msg, dict) else []
        expected_ids = [c.get("id", "") for c in expected_calls if isinstance(c, dict)]

        if len(envelopes) <= 1:
            call_id = envelopes[0].get("tool_call_id", "") if envelopes else "call_0"
            raw_id = envelopes[0].get("call_id", "") if envelopes else ""
            match_id = ""
            if f"{call_id}|{raw_id}" in expected_ids:
                match_id = f"{call_id}|{raw_id}"
            elif call_id in expected_ids:
                match_id = call_id
            elif expected_ids:
                match_id = expected_ids[0]
            else:
                match_id = f"{call_id}|{raw_id}" if raw_id else call_id

            run.messages.append({
                "role": "tool",
                "tool_call_id": match_id,
                "content": json.dumps(envelopes, ensure_ascii=False, default=str),
            })
        else:
            for i, env in enumerate(envelopes):
                call_id = env.get("tool_call_id", "") or "call_0"
                raw_id = env.get("call_id", "")
                match_id = ""
                if f"{call_id}|{raw_id}" in expected_ids:
                    match_id = f"{call_id}|{raw_id}"
                elif call_id in expected_ids:
                    match_id = call_id
                elif i < len(expected_ids):
                    match_id = expected_ids[i]
                else:
                    match_id = f"{call_id}|{raw_id}" if raw_id else call_id

                run.messages.append({
                    "role": "tool",
                    "tool_call_id": match_id,
                    "content": json.dumps([env], ensure_ascii=False, default=str),
                })

        # Synthesize fallback response for any pending tool calls that weren't reported
        if expected_ids:
            answered_ids = {m.get("tool_call_id") for m in run.messages if isinstance(m, dict) and m.get("role") == "tool"}
            for exp_id in expected_ids:
                if exp_id not in answered_ids:
                    run.messages.append({
                        "role": "tool",
                        "tool_call_id": exp_id,
                        "content": json.dumps([{"ok": False, "error": {"code": "OMITTED", "message": "No report returned for this call"}}]),
                    })

        self._absorb_envelopes(run, envelopes)
        ledger = getattr(self, "invocation_ledger", None)
        if ledger is None:
            try:
                from core.sync.invocation_ledger import DurableInvocationLedger
                self.invocation_ledger = DurableInvocationLedger()
                ledger = self.invocation_ledger
            except Exception:
                ledger = None
        if ledger is not None:
            for env in envelopes:
                cid = env.get("tool_call_id") or env.get("call_id")
                if cid:
                    try:
                        ledger.record_completed(cid, env)
                    except Exception:
                        pass
        self._persist_run(run)

    # ------------------------------------------------------------------
    # Rounds
    # ------------------------------------------------------------------

    def _model_round(self, run: AgentRun) -> ModelTurn:

        self._compact(run)

        # Capability state can change while a deferred run is alive (for
        # example, the phone reconnects or screen capture is switched on),
        # so schemas are filtered at every round rather than frozen at boot.
        executable = []
        if self.registry is not None and self.action_decision is None:
            for tool in self.registry.all():
                capability_id = getattr(tool, "capability", None)
                if not capability_id:
                    continue
                if resolve_capability(capability_id) == CapabilityState.AVAILABLE:
                    executable.append(tool)
        self._tools_payload = openai_tools_payload(executable)

        live_context = self._live_capability_context(run.goal)

        turn = self.llm.generate_with_tools(
            self.system_prompt + live_context,
            list(run.messages),
            self._tools_payload,
        )

        run.rounds += 1

        if not turn.wants_tools:
            run.consecutive_failures = 0

        return turn

    def _execute_typed_request(self, run: AgentRun) -> Directive | None:
        """Resolve one user request to a typed plan before ToolExecutor.

        The model's semantic output is never an executable call. Only a
        registry-bound plan produced by ActionDecisionPipeline may enter
        the existing inline invocation ledger and ToolExecutor path.
        """
        prior_user_messages = []
        for item in run.messages:
            if not isinstance(item, dict) or item.get("role") != "user":
                continue
            content = item.get("content")
            if not isinstance(content, str) or not content.strip():
                continue
            content = content.strip()
            if content.removeprefix("Goal:").strip() != run.goal.strip():
                prior_user_messages.append(content)
        prior_user_context = tuple(prior_user_messages[-4:])
        try:
            intent, constraints, resolution = self.action_decision.prepare(
                run.goal, self.llm, context=prior_user_context
            )
        except Exception as error:
            self._stop(run, StopReason.MODEL_ERROR, type(error).__name__)
            return Directive(
                kind="final",
                text="No action ran. Aura could not safely interpret the request.",
            )

        if resolution.status.value != "ready" or resolution.plan is None:
            code = resolution.code or resolution.status.value.upper()
            requirement = getattr(resolution, "clarification_requirement", None)
            detail = (
                getattr(requirement, "question", "")
                or resolution.clarification or resolution.message or code
            )
            self._stop(run, StopReason.FAILED, code)
            return Directive(kind="final", text=f"No action ran. {detail}")

        preflight = self.action_decision.check_plan(
            resolution.plan, intent, constraints
        )
        if preflight.decision.value not in {"allow", "require_confirmation"}:
            self._stop(run, StopReason.FAILED, preflight.code or "POLICY_BLOCKED")
            return Directive(
                kind="final",
                text=f"No action ran. {preflight.message or preflight.code}",
            )

        typed = resolution.plan.typed_action
        if typed is None:
            self._stop(run, StopReason.FAILED, "INVALID_TYPED_PLAN")
            return Directive(
                kind="final", text="No action ran. A typed capability plan is required."
            )

        call_id = new_tool_call_id()
        request = ToolCallRequest(
            call_id=call_id,
            name=typed.capability_id,
            arguments=dict(typed.arguments),
            raw={},
        )
        run.tool_call_count += 1
        run.messages.append({
            "role": "assistant",
            "content": "",
            "tool_calls": [{
                "id": call_id,
                "type": "function",
                "function": {
                    "name": typed.capability_id,
                    "arguments": json.dumps(typed.arguments, ensure_ascii=False),
                },
            }],
        })

        # Persist the non-replayable decision boundary before the invocation
        # ledger marks execution. A restarted run cannot reinterpret itself
        # as a fresh request after an action may have started.
        self._persist_run(run)
        envelope = self._execute_inline(
            call_id,
            request,
            run,
            typed_plan=resolution.plan,
            action_intent=intent,
            action_constraints=constraints,
        )
        run.messages.append({
            "role": "tool",
            "tool_call_id": call_id,
            "content": json.dumps([envelope], ensure_ascii=False, default=str),
        })
        self._absorb_envelopes(run, [envelope])

        if not envelope.get("ok"):
            detail = str(
                envelope.get("error")
                or envelope.get("output")
                or envelope.get("status")
                or "ToolExecutor reported that the action failed."
            )
            self._stop(run, StopReason.FAILED, detail)
            return Directive(
                kind="final",
                text=f"The requested action did not complete. {detail}",
            )

        return None

    def _live_capability_context(self, intent: str) -> str:
        """Provide the model runtime evidence without exposing blocked schemas."""
        if self.registry is None:
            return ""

        explained = self.discovery.explain(intent)
        ranked = explained.get("ranked", [])
        diagnosis = explained.get("diagnosis", {})

        lines = [
            "\nLIVE CAPABILITY EVIDENCE (authoritative for this turn):",
            "Only capabilities in AVAILABLE state may be called.",
        ]
        for item in ranked[:8]:
            reason = f"; {item['reason']}" if item.get("reason") else ""
            lines.append(
                f"- {item['capability_id']}: {item['state']}{reason}"
            )

        if diagnosis.get("no_capability_matched"):
            lines.append("\nCAPABILITY GAP: No registered capability matches this intent.")
        elif diagnosis.get("all_candidates_blocked"):
            top = diagnosis.get("top_candidate", {})
            lines.append(f"\nCAPABILITY GAP: Matched candidate {top.get('capability_id')} is currently blocked/unhealthy.")

        try:
            match_state, gap = self.gap_engine.evaluate_capability(intent)
            if gap is not None:
                state_str = match_state.value if hasattr(match_state, "value") else str(match_state)
                lines.append(f"\nCAPABILITY DIAGNOSIS [{state_str}]: {gap.reason}")
                if gap.candidate_solution:
                    lines.append(f"Candidate Resolution: {gap.candidate_solution}")
        except Exception as gap_err:
            logger.debug("Gap engine evaluation skipped in context: %s", gap_err)

        evidence = "\n" + "\n".join(lines)

        if re.search(r"what can you|abilities|capabilit", intent.lower()):
            try:
                from core.capabilities.introspection import \
                    get_introspection_service

                inventory = get_introspection_service().render_summary()
            except Exception as error:
                logger.debug(
                    "Capability inventory unavailable for context: %s", error
                )
                inventory = ""

            if inventory:
                evidence += (
                    "\n\nFULL LIVE CAPABILITY INVENTORY (authoritative, "
                    "changes with real device state):\n" + inventory
                )

        return evidence

    # ------------------------------------------------------------------
    # Grounding question intents in observations
    # ------------------------------------------------------------------

    def _is_observation_tool(self, tool_name: str) -> bool:
        """Does this registered tool report current device state?"""

        if self.registry is None:
            return False

        tool = self.registry.get(tool_name)
        capability_id = getattr(tool, "capability", "") if tool else ""

        return capability_id in SkillDiscovery.OBSERVATION_CAPABILITIES

    def _hallucinated_call_report(
        self, request: ToolCallRequest,
    ) -> dict | None:
        """
        The deferred-mode pre-handout guard. None when the named tool is
        declared by this registry; otherwise the structured refusal that
        stands in for it locally, so invented tools stop at the runtime.
        Health/permission truth is re-checked on the device by its own
        just-in-time gate rather than from stale server state here.
        """

        if self.registry is not None \
                and self.registry.get(request.name) is not None:
            return None

        report = {
            "ok": False,
            "tool": request.name,
            "error": {
                "code": "UNKNOWN_TOOL",
                "message": (
                    f"requested tool {request.name} is not declared by "
                    "this registry; refusing before any directive is "
                    "handed out"
                ),
            },
            "execution": "not_attempted",
        }
        try:
            match_state, gap = self.gap_engine.evaluate_capability(request.name)
            if gap is not None:
                report["gap"] = gap.to_dict()
                report["gap_state"] = match_state.value if hasattr(match_state, "value") else str(match_state)
        except Exception:
            pass

        return report

    @staticmethod
    def _requires_observation_goal(goal: str) -> bool:
        """
        Questions about live device state need observations. Questions
        about Aura itself are answered from the capability inventory,
        and commands simply do what they say.
        """

        lowered = goal.lower()

        if re.search(r"what can you|what do you|your capabilit|abilities", lowered):
            return False

        asked = SkillDiscovery.QUESTION_PATTERN.search(goal) is not None
        tokens = set(lowered.replace("?", "").replace(".", "").split())
        device_words = {
            "phone", "android", "screen", "app", "apps", "button",
            "message", "notification", "battery", "launcher", "field",
        }

        return asked and bool(device_words & tokens)

    def _observation_gap_correction(self, run: AgentRun) -> str | None:
        """
        What to tell a run about to answer a device-state question with
        no successful observation behind it - or None once some
        observation really did land this run.
        """

        if not run.requires_observation or run.observed_ok > 0:
            return None

        available = [
            item["capability_id"]
            for item in self.discovery.discover(run.goal)
            if item["state"] == CapabilityState.AVAILABLE.value
        ]
        hint = ", ".join(available[:4]) or             "no matching capability is AVAILABLE right now"

        return (
            "You are about to answer a question about live device "
            "state, but this run has no successful observation yet. "
            f"Call an available observation capability first ({hint}), "
            "then answer strictly from its result. If none is "
            "executable, say exactly what blocked you instead of "
            "describing the device from memory."
        )

    def _take_tool_calls(self, run: AgentRun, turn) -> Directive:
        """
        Assign ids, refuse what may not leave the runtime, then execute
        or hand out the rest.

        Deferred mode validates the model's selection before hand-out: a
        call naming a tool this registry does not declare folds straight
        back as UNKNOWN_TOOL with execution=not_attempted, so a
        hallucinated name can never become a device directive. Inline
        mode defers entirely to ToolExecutor, which stays the single
        gate for anything that runs.
        """

        assigned = []
        raw_calls_by_id = {}

        for request in turn.tool_calls:
            call_id = new_tool_call_id()
            assigned.append((call_id, request))

            if request.raw:
                call_obj = request.raw.copy()
                call_obj["id"] = f"{call_id}|{request.call_id}"
            else:
                call_obj = {
                    "id": f"{call_id}|{request.call_id}",
                    "type": "function",
                    "function": {
                        "name": request.name,
                        "arguments": json.dumps(
                            request.arguments, ensure_ascii=False
                        ),
                    },
                }
            raw_calls_by_id[call_id] = call_obj

        run.tool_call_count += len(assigned)
        # Deliberately NO reset of consecutive_failures here: it is what
        # lets failures accumulate across rounds. Only a successful
        # envelope (see _absorb_envelopes) proves progress worth
        # resetting on.

        envelopes: list[dict] = []
        executed = []

        for call_id, request in assigned:
            problem = (
                self._hallucinated_call_report(request)
                if self.deferred
                else None
            )

            if problem is None:
                executed.append((call_id, request))
                continue

            report = {**problem, "result": {}}
            envelopes.append(
                self._build_envelope(call_id, request, report, run=run)
            )

        wire_calls = [raw_calls_by_id[call_id] for call_id, _ in executed]

        run.messages.append({
            "role": "assistant",
            "content": turn.text or "",
            "tool_calls": wire_calls,
        })

        if self.deferred:
            # Immediate refusals fold exactly like device reports so a
            # deferred transcript mirrors an inline one call for call.
            for envelope in envelopes:
                self.fold_tool_reports(run, [envelope])
            return Directive(
                kind="tool_calls",
                tool_calls=tuple(executed),
                envelopes=tuple(envelopes),
            )

        envelopes.extend(
            self._execute_inline(call_id, request, run)
            for call_id, request in executed
        )

        if len(envelopes) <= 1:
            tool_call_id = wire_calls[0]["id"] if wire_calls else "call_0"
            run.messages.append({
                "role": "tool",
                "tool_call_id": tool_call_id,
                "content": json.dumps(envelopes, ensure_ascii=False, default=str),
            })
        else:
            for wire_call, env in zip(wire_calls, envelopes):
                run.messages.append({
                    "role": "tool",
                    "tool_call_id": wire_call["id"],
                    "content": json.dumps([env], ensure_ascii=False, default=str),
                })

        self._absorb_envelopes(run, envelopes)

        return Directive(kind="tool_calls", tool_calls=tuple(executed),
                         envelopes=tuple(envelopes))

    def _execute_inline(
        self,
        call_id: str,
        request: ToolCallRequest,
        run: AgentRun | None = None,
        *,
        typed_plan=None,
        action_intent=None,
        action_constraints=None,
    ) -> dict:
        ledger = getattr(self, "invocation_ledger", None)
        if ledger is None:
            try:
                from core.sync.invocation_ledger import DurableInvocationLedger
                self.invocation_ledger = DurableInvocationLedger()
                ledger = self.invocation_ledger
            except Exception:
                ledger = None

        if ledger is not None and call_id:
            cached = ledger.check_replay(call_id)
            if cached is not None:
                logger.info("AgentRuntime: replay detected for %s; returning cached report", call_id)
                return self._build_envelope(call_id, request, cached, run=run)

        # Pre-record the invocation BEFORE executing the side effect.
        # This ensures a durable EXECUTING record exists in case the process
        # crashes during executor.execute() — check_replay() will then
        # return AMBIGUOUS_CRASH_RECOVERY instead of None, preventing
        # duplicate side effects on restart.
        if ledger is not None and call_id:
            try:
                ledger.record_received(
                    invocation_id=call_id,
                    tool=request.name,
                    arguments=dict(request.arguments or {}),
                    run_id=run.run_id if run else "",
                    tool_call_id=call_id,
                )
                acquired = ledger.record_executing(call_id)
                if acquired is False:
                    cached = ledger.check_replay(call_id)
                    if cached is not None:
                        logger.info("AgentRuntime: concurrent race/recovery detected for %s; returning cached report", call_id)
                        return self._build_envelope(call_id, request, cached, run=run)
            except Exception:
                pass

        if typed_plan is not None:
            if self.action_decision is None or action_intent is None or action_constraints is None:
                raise RuntimeError("typed execution context is incomplete")
            result = self.action_decision.execute(
                typed_plan, action_intent, action_constraints
            )
        else:
            result = self.executor.execute(request.name, request.arguments)

        report = dict(getattr(result, "data", {}) or {})
        report.setdefault("ok", bool(result.ok))
        report.setdefault("tool", request.name)
        report.setdefault("result", _result_payload(result))
        # Phase 3: the canonical status travels with the envelope. The
        # executor already folds it into `data`; the setdefault covers a
        # duck-typed result that arrived without it. status is the fact
        # the model branches on; a plain ok flag cannot say whether an
        # outcome is merely unverified.
        report.setdefault(
            "status",
            getattr(result, "status", "") or ("SUCCESS" if result.ok else "FAILED"),
        )

        if not result.ok:
            report.setdefault(
                "error",
                {
                    "code": getattr(result, "error_code", "") or "TOOL_ERROR",
                    "message": result.error,
                },
            )

        if ledger is not None and call_id:
            try:
                ledger.record_completed(call_id, report)
            except Exception:
                pass

        return self._build_envelope(call_id, request, report, run=run)

    # ------------------------------------------------------------------
    # Envelopes, verification, termination
    # ------------------------------------------------------------------

    def _build_envelope(
        self,
        call_id: str,
        request: ToolCallRequest,
        report: dict,
        run: AgentRun | None,
    ) -> dict:
        """
        The PART 8 shape every tool produces, whoever executed it.

        `observation_id` links the post-state evidence; `postcondition`
        carries the tool's own verification claim when it made one.
        """

        envelope = {
            "tool_call_id": call_id,
            "call_id": request.call_id,
            "tool": request.name,
            "arguments": request.arguments,
            "ok": bool(report.get("ok")),
        }

        if envelope["ok"]:
            envelope["result"] = report.get("result") or {}
        else:
            error = report.get("error") or {}
            envelope["error"] = {
                "code": str(error.get("code", "TOOL_ERROR")),
                "message": str(error.get("message", "")),
            }

        postcondition = report.get("postcondition")

        if postcondition is not None:
            envelope["postcondition"] = postcondition

        observation = report.get("observation")

        if isinstance(observation, dict):
            stored = self.observations.create(
                kind=str(observation.get("kind")
                         or ObservationKind.DEVICE_STATE),
                source=f"tool:{request.name}",
                data=observation.get("data") or {},
                task_id=run.task_id if run is not None else "",
                run_id=run.run_id if run is not None else "",
                session_id=run.session_id if run is not None else "",
            )

            envelope["observation_id"] = stored.observation_id

        return envelope

    def _absorb_envelopes(self, run: AgentRun, envelopes: list[dict]) -> None:

        for envelope in envelopes:

            if not envelope.get("ok"):
                run.consecutive_failures += 1
                continue

            run.consecutive_failures = 0

            if self._is_observation_tool(envelope["tool"]):
                run.observed_ok += 1

            risk = self._risk_of(envelope["tool"])
            postcondition = envelope.get("postcondition")

            # A verified wait_for / verify is positive evidence: it can
            # retire an earlier mutation's pending verification (the
            # canonical case - launch_app reports unmet while settling,
            # then wait_for('foreground=x') proves the settle landed).
            if (
                envelope["tool"] in ("android.verify", "android.wait_for")
                and isinstance(postcondition, dict)
                and postcondition.get("verified")
            ):
                target = _check_target(envelope)

                if target:
                    run.unverified = [
                        entry for entry in run.unverified
                        if entry[3] != target
                    ]
                continue

            if risk not in MUTATING_RISKS:
                continue

            if not isinstance(postcondition, dict):
                run.unverified.append((
                    envelope["tool"],
                    envelope["tool_call_id"],
                    "no postcondition reported",
                    "",
                ))
            elif not postcondition.get("verified", True):
                run.unverified.append((
                    envelope["tool"],
                    envelope["tool_call_id"],
                    "postcondition reported unmet",
                    str(postcondition.get("expected_package")
                        or postcondition.get("expected_text") or ""),
                ))

        if run.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
            self._stop(
                run,
                StopReason.RETRY_EXHAUSTED,
                f"{run.consecutive_failures} consecutive tool failures",
            )

    def _risk_of(self, tool_name: str) -> str:
        """The declared risk of a tool, as a lowercase string."""

        if self.registry is None:
            return ""

        tool = self.registry.get(tool_name)

        if tool is None:
            return ""

        return getattr(getattr(tool, "risk", None), "value", "")

    def _consider_completion(self, run: AgentRun, turn) -> Directive:

        text = turn.text.strip()

        gap = self._observation_gap_correction(run)
        if gap is not None:
            remaining = MAX_UNOBSERVED_ANSWERS - run.unobserved_rounds
            if remaining > 1:
                run.unobserved_rounds += 1
                run.messages.append({"role": "assistant", "content": text})
                run.messages.append({"role": "user", "content": gap})
                return Directive(kind="final", text="observation required")
            # Out of corrections: accept the words but file them as
            # unverified so nothing downstream reads fabrication as fact.
            run.unverified.append((
                "observation", "",
                "question answered without any successful observation",
                "",
            ))

        elif run.unverified and run.verify_rounds < MAX_VERIFY_ROUNDS:
            # The model does not get to declare success over an
            # unverified mutation. One bounded corrective round asks for
            # evidence; if it never arrives, completion is accepted but
            # labelled unverified - honest rather than blocked forever.
            run.verify_rounds += 1

            pending = ", ".join(
                f"{tool} ({reason})"
                for tool, _, reason, _ in run.unverified
            )
            run.messages.append({"role": "assistant", "content": text})
            run.messages.append({
                "role": "user",
                "content": (
                    f"These actions were not verified: {pending}. Use "
                    "android.verify or android.wait_for to confirm them, "
                    "then finish."
                ),
            })
            return Directive(kind="final", text="verification required")

        reason = (
            StopReason.GOAL_VERIFIED
            if not run.unverified
            else StopReason.COMPLETED_UNVERIFIED
        )
        self._stop(run, reason, "")
        run.messages.append({"role": "assistant", "content": text})

        return Directive(kind="final", text=text)

    def _stop(
        self,
        run: AgentRun,
        reason: StopReason,
        detail: str,
    ) -> None:

        if reason is StopReason.CANCELLED:
            run.status = RunStatus.CANCELLED
        elif reason in (StopReason.GOAL_VERIFIED,
                        StopReason.COMPLETED_UNVERIFIED):
            run.status = RunStatus.COMPLETED
        else:
            run.status = RunStatus.FAILED

        run.stop_reason = reason
        run.stop_detail = detail

        logger.info(
            "Agent run %s stopped: %s%s",
            run.run_id,
            reason.value,
            f" ({detail})" if detail else "",
        )

        # The consolidated per-request trace. One JSON line per run,
        # identifiers and counts only (the goal is truncated; no
        # transcript content crosses). Emission is swallowed on failure
        # by emit_trace, so a diagnostics problem can never cost a run.
        emit_trace(
            "agent_run",
            run_id=run.run_id,
            task_id=run.task_id,
            session_id=run.session_id,
            goal=run.goal[:200],
            status=run.status.value,
            stop_reason=run.stop_reason.value,
            stop_detail=detail[:200] or None,
            rounds=run.rounds,
            tool_calls=run.tool_call_count,
            consecutive_failures=run.consecutive_failures,
            unverified=len(run.unverified),
            provider=provider_label(self.llm),
            duration_s=round(time.time() - run.created_at, 3),
        )

        self._persist_run(run)

    # ------------------------------------------------------------------
    # Context compaction
    # ------------------------------------------------------------------

    def _compact(self, run: AgentRun) -> None:
        """
        Shrink old payload-heavy messages without losing facts.

        Rounds are (assistant + tool results) pairs. Beyond the verbatim
        window, any message whose content is a large payload becomes a
        one-line summary that keeps the outcome and drops the bulk. The
        goal (first user message), recent rounds and small messages are
        never touched - compaction must never delete what finishing the
        task depends on.
        """

        total_pairs = sum(
            1 for message in run.messages if message["role"] == "assistant"
        )

        if total_pairs <= COMPACTION_THRESHOLD_ROUNDS:
            return

        cutoff_pair = total_pairs - KEEP_VERBATIM_ROUNDS
        seen_assistants = 0

        for index, message in enumerate(run.messages):

            if message["role"] == "assistant":
                seen_assistants += 1

            if seen_assistants > cutoff_pair:
                break

            content = message.get("content")

            if (
                not isinstance(content, str)
                or len(content) < COMPACTION_MIN_LENGTH
            ):
                continue

            summary = self._summarize(content)

            if summary is not None:
                run.messages[index] = {**message, "content": summary}

    @staticmethod
    def _summarize(content: str) -> str | None:

        try:
            envelopes = json.loads(content)
        except (ValueError, TypeError):
            return None

        if not isinstance(envelopes, list):
            return None

        lines = []

        for envelope in envelopes:
            if isinstance(envelope, dict):
                verdict = "ok" if envelope.get("ok") else "failed"
                lines.append(f"{envelope.get('tool')}: {verdict}")

        return "[compacted] " + "; ".join(lines)
