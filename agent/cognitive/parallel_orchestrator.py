"""
Cross-Device Parallel Orchestration & Dual-Channel Execution Engine.

Enables concurrent, thread-safe execution across Windows Desktop and Android Companion,
coordinated through cross-channel synchronization barriers and synchronized Screen Edge HUD visual states.

Phase 11: Unified Autonomous Cognitive Orchestration (Pillar 3).
"""

from __future__ import annotations

import concurrent.futures
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from agent.cognitive.goal_decomposer import GoalPlan, GoalStage, SubGoal, SubGoalStatus
from agent.cognitive.working_memory import WorkingMemoryBuffer
from core.logger import logger


class WorkerState(str, Enum):
    IDLE = "IDLE"
    RUNNING = "RUNNING"
    WAITING_BARRIER = "WAITING_BARRIER"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


@dataclass
class SubGoalExecutionResult:
    """Outcome of a sub-goal execution on a worker channel."""

    sub_goal_id: str
    target: str
    status: SubGoalStatus
    output_data: Dict[str, Any] = field(default_factory=dict)
    execution_time_s: float = 0.0
    error: Optional[str] = None


class ChannelSynchronizationBarrier:
    """
    Thread-safe synchronization barrier allowing concurrent cross-device workers
    to signal and wait on milestone events without busy polling.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._conditions: Dict[str, threading.Condition] = {}
        self._events: Dict[str, Dict[str, Any]] = {}

    def _get_condition(self, name: str) -> threading.Condition:
        with self._lock:
            if name not in self._conditions:
                self._conditions[name] = threading.Condition(self._lock)
            return self._conditions[name]

    def signal_barrier(self, name: str, payload: Optional[Dict[str, Any]] = None) -> None:
        """
        Signal a barrier milestone and unblock all waiting workers.
        """
        cond = self._get_condition(name)
        with cond:
            self._events[name] = {
                "signaled": True,
                "timestamp": time.time(),
                "payload": dict(payload or {}),
            }
            cond.notify_all()
            logger.info("ChannelSynchronizationBarrier: Signaled barrier '%s'", name)

    def wait_barrier(self, name: str, timeout: float = 30.0) -> Optional[Dict[str, Any]]:
        """
        Block until a barrier milestone is signaled, or until timeout.
        Returns the event payload, or None on timeout.
        """
        cond = self._get_condition(name)
        start_t = time.time()
        with cond:
            while name not in self._events:
                remaining = timeout - (time.time() - start_t)
                if remaining <= 0:
                    logger.warning(
                        "ChannelSynchronizationBarrier: Timeout waiting for barrier '%s'",
                        name,
                    )
                    return None
                cond.wait(timeout=remaining)

            return dict(self._events[name]["payload"])

    def is_signaled(self, name: str) -> bool:
        """Check if a barrier has already been signaled."""
        with self._lock:
            return name in self._events

    def reset_barrier(self, name: str) -> None:
        """Clear an event barrier for reuse."""
        with self._lock:
            self._events.pop(name, None)


class ParallelOrchestrator:
    """
    Coordinates concurrent, dual-target task execution across desktop and mobile
    workers with unified memory synchronization and Screen Edge HUD state transitions.
    """

    def __init__(
        self,
        memory: Optional[WorkingMemoryBuffer] = None,
        overlay: Optional[Any] = None,
        barrier: Optional[ChannelSynchronizationBarrier] = None,
        max_workers: int = 4,
    ) -> None:
        self.memory = memory or WorkingMemoryBuffer()
        self.overlay = overlay
        self.barrier = barrier or ChannelSynchronizationBarrier()
        self.pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="AuraParallelWorker"
        )
        self._worker_states: Dict[str, WorkerState] = {
            "desktop": WorkerState.IDLE,
            "mobile": WorkerState.IDLE,
        }
        self._lock = threading.Lock()

    def get_worker_state(self, target: str) -> WorkerState:
        with self._lock:
            return self._worker_states.get(target, WorkerState.IDLE)

    def _set_worker_state(self, target: str, state: WorkerState) -> None:
        with self._lock:
            self._worker_states[target] = state
        self._update_hud_state()

    def _update_hud_state(self) -> None:
        """Dynamically coordinate Screen Edge HUD based on active worker channels."""
        if not self.overlay:
            return

        with self._lock:
            desktop_running = self._worker_states["desktop"] == WorkerState.RUNNING
            mobile_running = self._worker_states["mobile"] == WorkerState.RUNNING

        try:
            if desktop_running and mobile_running:
                # Parallel dual-device active: prominent pulse
                if hasattr(self.overlay, "set_color_mode"):
                    self.overlay.set_color_mode("purple")
                if hasattr(self.overlay, "set_dimmed"):
                    self.overlay.set_dimmed(False)
            elif mobile_running and not desktop_running:
                # Only mobile active: dimmed breathing mode
                if hasattr(self.overlay, "set_dimmed"):
                    self.overlay.set_dimmed(True)
            elif desktop_running and not mobile_running:
                # Desktop active: full brightness Cyber Purple
                if hasattr(self.overlay, "set_color_mode"):
                    self.overlay.set_color_mode("purple")
                if hasattr(self.overlay, "set_dimmed"):
                    self.overlay.set_dimmed(False)
        except Exception as e:
            logger.debug("ParallelOrchestrator: HUD update error: %s", e)

    def execute_stage(
        self,
        stage: GoalStage,
        executors: Dict[str, Callable[[SubGoal], SubGoalExecutionResult]],
        timeout_s: float = 60.0,
    ) -> List[SubGoalExecutionResult]:
        """
        Execute all sub-goals in a GoalStage.
        If stage.is_parallel is True, executes across worker threads concurrently.
        """
        results: List[SubGoalExecutionResult] = []

        if not stage.sub_goals:
            return results

        if stage.is_parallel:
            logger.info(
                "ParallelOrchestrator: Executing Stage %d concurrently across %d targets",
                stage.stage_index,
                len(stage.sub_goals),
            )
            futures: Dict[concurrent.futures.Future[SubGoalExecutionResult], SubGoal] = {}

            for sg in stage.sub_goals:
                executor_fn = executors.get(sg.target)
                if not executor_fn:
                    logger.error(
                        "ParallelOrchestrator: No executor registered for target '%s'",
                        sg.target,
                    )
                    results.append(
                        SubGoalExecutionResult(
                            sub_goal_id=sg.id,
                            target=sg.target,
                            status=SubGoalStatus.FAILED,
                            error=f"No executor registered for target {sg.target}",
                        )
                    )
                    continue

                def _wrapped(s=sg, fn=executor_fn) -> SubGoalExecutionResult:
                    self._set_worker_state(s.target, WorkerState.RUNNING)
                    start_t = time.time()
                    try:
                        res = fn(s)
                        res.execution_time_s = time.time() - start_t
                        self._set_worker_state(
                            s.target,
                            WorkerState.COMPLETED
                            if res.status == SubGoalStatus.COMPLETED
                            else WorkerState.FAILED,
                        )
                        return res
                    except Exception as e:
                        logger.error("Parallel worker error on %s: %s", s.id, e)
                        self._set_worker_state(s.target, WorkerState.FAILED)
                        return SubGoalExecutionResult(
                            sub_goal_id=s.id,
                            target=s.target,
                            status=SubGoalStatus.FAILED,
                            error=str(e),
                            execution_time_s=time.time() - start_t,
                        )

                f = self.pool.submit(_wrapped)
                futures[f] = sg

            # Await all parallel futures
            done, not_done = concurrent.futures.wait(
                futures.keys(), timeout=timeout_s, return_when=concurrent.futures.ALL_COMPLETED
            )

            for f in done:
                res = f.result()
                results.append(res)
                # Persist output keys to shared working memory
                if res.status == SubGoalStatus.COMPLETED and res.output_data:
                    for k, v in res.output_data.items():
                        self.memory.set_variable(k, v)

            for f in not_done:
                sg = futures[f]
                f.cancel()
                results.append(
                    SubGoalExecutionResult(
                        sub_goal_id=sg.id,
                        target=sg.target,
                        status=SubGoalStatus.FAILED,
                        error="Execution timed out",
                    )
                )

        else:
            # Sequential execution for this stage
            logger.info("ParallelOrchestrator: Executing Stage %d sequentially", stage.stage_index)
            for sg in stage.sub_goals:
                executor_fn = executors.get(sg.target)
                if not executor_fn:
                    results.append(
                        SubGoalExecutionResult(
                            sub_goal_id=sg.id,
                            target=sg.target,
                            status=SubGoalStatus.FAILED,
                            error=f"No executor registered for target {sg.target}",
                        )
                    )
                    continue

                self._set_worker_state(sg.target, WorkerState.RUNNING)
                start_t = time.time()
                try:
                    res = executor_fn(sg)
                    res.execution_time_s = time.time() - start_t
                    results.append(res)
                    self._set_worker_state(
                        sg.target,
                        WorkerState.COMPLETED
                        if res.status == SubGoalStatus.COMPLETED
                        else WorkerState.FAILED,
                    )
                    if res.status == SubGoalStatus.COMPLETED and res.output_data:
                        for k, v in res.output_data.items():
                            self.memory.set_variable(k, v)
                except Exception as e:
                    logger.error("Sequential worker error on %s: %s", sg.id, e)
                    self._set_worker_state(sg.target, WorkerState.FAILED)
                    results.append(
                        SubGoalExecutionResult(
                            sub_goal_id=sg.id,
                            target=sg.target,
                            status=SubGoalStatus.FAILED,
                            error=str(e),
                            execution_time_s=time.time() - start_t,
                        )
                    )

        # Reset worker states back to IDLE
        with self._lock:
            self._worker_states["desktop"] = WorkerState.IDLE
            self._worker_states["mobile"] = WorkerState.IDLE

        return results

    def execute_plan(
        self,
        plan: GoalPlan,
        executors: Dict[str, Callable[[SubGoal], SubGoalExecutionResult]],
        stage_timeout_s: float = 60.0,
    ) -> List[SubGoalExecutionResult]:
        """
        Execute an entire GoalPlan stage by stage.
        """
        all_results: List[SubGoalExecutionResult] = []

        for stage in plan.stages:
            plan.current_stage_index = stage.stage_index
            stage_res = self.execute_stage(stage, executors, timeout_s=stage_timeout_s)
            all_results.extend(stage_res)

            # Update sub-goal statuses
            for r in stage_res:
                sg = plan.get_sub_goal(r.sub_goal_id)
                if sg:
                    sg.status = r.status

            # Stop if any critical step failed
            if any(r.status == SubGoalStatus.FAILED for r in stage_res):
                logger.warning(
                    "ParallelOrchestrator: Stage %d encountered failures, halting plan",
                    stage.stage_index,
                )
                break

        # If plan succeeded completely, transition HUD to Emerald Green
        if plan.is_completed() and self.overlay:
            try:
                if hasattr(self.overlay, "set_color_mode"):
                    self.overlay.set_color_mode("emerald")
                if hasattr(self.overlay, "set_dimmed"):
                    self.overlay.set_dimmed(False)
            except Exception as e:
                logger.debug("Overlay emerald update: %s", e)

        return all_results

    def shutdown(self) -> None:
        """Cleanly shutdown the worker pool."""
        self.pool.shutdown(wait=False)
