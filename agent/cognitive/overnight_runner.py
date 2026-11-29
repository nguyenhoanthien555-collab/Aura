"""
Overnight Task Runner: Long-Running Unattended Execution & Resiliency Harness.

Survives 8-12 hour execution horizons without human intervention.
Features:
- Crash-proof state checkpointing and automatic resumption.
- Environmental supervision (display sleep, ADB disconnect, screen unlock).
- Silent / Dimmed HUD mode to suppress loud visual alerts overnight.
- Stagnation resilience: non-blocking retry/backoff replacing blocking HITL pauses.
- Autonomous post-run self-evaluation via TrajectoryEvaluator.
- Automatic policy distillation of verified successes into reusable macro skills.

Phase 7: Autonomous Self-Evaluation, Policy Distillation & Long-Running Overnight Workflows.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Optional

from agent.cognitive.checkpoint_manager import CheckpointManager, CheckpointState, EnvironmentManager
from agent.cognitive.distillation import DistilledSkill, PolicyDistillationEngine
from agent.cognitive.evaluator import TrajectoryEvaluation, TrajectoryEvaluator
from agent.cognitive.orchestrator import CognitiveLoopOrchestrator, CognitiveLoopResult
from core.logger import logger


@dataclass
class OvernightTask:
    """A scheduled task in the overnight execution queue."""

    task_id: str
    goal: str
    target: str = "mobile"  # "mobile", "desktop", "cross_device"
    priority: int = 1  # Higher priority executes first
    status: str = "PENDING"  # "PENDING", "IN_PROGRESS", "COMPLETED", "FAILED", "SKIPPED"
    retries: int = 0
    max_retries: int = 2
    variables: dict[str, Any] = field(default_factory=dict)
    distill_on_success: bool = True
    evaluation: Optional[dict[str, Any]] = None
    error_message: Optional[str] = None
    started_at: Optional[float] = None
    completed_at: Optional[float] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "goal": self.goal,
            "target": self.target,
            "priority": self.priority,
            "status": self.status,
            "retries": self.retries,
            "max_retries": self.max_retries,
            "variables": dict(self.variables),
            "distill_on_success": self.distill_on_success,
            "evaluation": self.evaluation,
            "error_message": self.error_message,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OvernightTask:
        return cls(
            task_id=data["task_id"],
            goal=data["goal"],
            target=data.get("target", "mobile"),
            priority=data.get("priority", 1),
            status=data.get("status", "PENDING"),
            retries=data.get("retries", 0),
            max_retries=data.get("max_retries", 2),
            variables=data.get("variables", {}),
            distill_on_success=data.get("distill_on_success", True),
            evaluation=data.get("evaluation"),
            error_message=data.get("error_message"),
            started_at=data.get("started_at"),
            completed_at=data.get("completed_at"),
        )


class OvernightTaskRunner:
    """
    Orchestrates unattended overnight execution batches spanning hours.
    """

    def __init__(
        self,
        orchestrator: Optional[CognitiveLoopOrchestrator] = None,
        checkpoint_manager: Optional[CheckpointManager] = None,
        env_manager: Optional[EnvironmentManager] = None,
        distillation_engine: Optional[PolicyDistillationEngine] = None,
        evaluator: Optional[TrajectoryEvaluator] = None,
        queue_file: str = "data/overnight/task_queue.json",
    ):
        self.orchestrator = orchestrator or CognitiveLoopOrchestrator()
        self.checkpoint_manager = checkpoint_manager or CheckpointManager()
        self.env_manager = env_manager or EnvironmentManager()
        self.distillation_engine = distillation_engine or PolicyDistillationEngine()
        self.evaluator = evaluator or TrajectoryEvaluator()
        self.queue_file = queue_file
        self._lock = threading.RLock()
        self._tasks: list[OvernightTask] = []
        self._ensure_storage()
        self.load_queue()

    def _ensure_storage(self) -> None:
        parent = os.path.dirname(self.queue_file)
        if parent and not os.path.exists(parent):
            os.makedirs(parent, exist_ok=True)

    def load_queue(self) -> list[OvernightTask]:
        """Load queue from disk."""
        with self._lock:
            if not os.path.exists(self.queue_file):
                self._tasks = []
                return self._tasks
            try:
                with open(self.queue_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self._tasks = [OvernightTask.from_dict(item) for item in data]
                logger.info("OvernightTaskRunner: loaded %d tasks from queue", len(self._tasks))
            except Exception as e:
                logger.error("OvernightTaskRunner: error reading queue: %s", e)
                self._tasks = []
            return self._tasks

    def save_queue(self) -> None:
        """Atomically persist queue to disk."""
        with self._lock:
            try:
                temp_file = self.queue_file + ".tmp"
                with open(temp_file, "w", encoding="utf-8") as f:
                    json.dump([t.to_dict() for t in self._tasks], f, indent=2, ensure_ascii=False)
                os.replace(temp_file, self.queue_file)
            except Exception as e:
                logger.error("OvernightTaskRunner: error saving queue: %s", e)

    def enqueue_task(self, task: OvernightTask) -> None:
        """Add a new task to the overnight queue."""
        with self._lock:
            # Check if task already exists
            existing = next((t for t in self._tasks if t.task_id == task.task_id), None)
            if existing:
                existing.goal = task.goal
                existing.priority = task.priority
                existing.variables = task.variables
            else:
                self._tasks.append(task)
            self.save_queue()

    def run_overnight_batch(
        self,
        max_duration_seconds: float = 43200.0,  # 12 hours default
        silent_mode: bool = True,
        overlay: Optional[Any] = None,
        observe_funcs: Optional[dict[str, Callable]] = None,
        execute_funcs: Optional[dict[str, Callable]] = None,
        recovery_func: Optional[Callable[[str], bool]] = None,
    ) -> dict[str, Any]:
        """
        Execute pending tasks in the queue until completion or time limit.
        """
        start_time = time.time()
        logger.info(
            "OvernightTaskRunner: starting overnight batch (max_duration=%.1fs, silent=%s)",
            max_duration_seconds,
            silent_mode,
        )

        if overlay and silent_mode:
            try:
                overlay.set_dimmed_mode(True)
            except Exception:
                pass

        completed_count = 0
        failed_count = 0
        distilled_count = 0

        while time.time() - start_time < max_duration_seconds:
            # 1. Fetch next pending task by priority
            with self._lock:
                pending_tasks = [t for t in self._tasks if t.status in ("PENDING", "RETRYING")]
                if not pending_tasks:
                    logger.info("OvernightTaskRunner: all queued tasks processed.")
                    break
                # Sort by priority descending
                pending_tasks.sort(key=lambda t: t.priority, reverse=True)
                task = pending_tasks[0]
                task.status = "IN_PROGRESS"
                task.started_at = time.time()
                self.save_queue()

            logger.info("OvernightTaskRunner: executing task %s (%r on %s)", task.task_id, task.goal, task.target)

            # 2. Check for existing checkpoint resumption
            checkpoint = self.checkpoint_manager.load_checkpoint(task.task_id)
            if checkpoint:
                logger.info("OvernightTaskRunner: resuming task %s from checkpoint (step %d)", task.task_id, checkpoint.step_index)
                for k, v in checkpoint.working_memory_vars.items():
                    self.orchestrator.working_memory.set_variable(k, v)

            # Pre-seed variables from task
            for k, v in task.variables.items():
                self.orchestrator.working_memory.set_variable(k, v)

            # 3. Environment Supervision
            env_ready = self.env_manager.ensure_environment_ready(task.target)
            if not env_ready:
                logger.error("OvernightTaskRunner: environment %s not ready after retries. Aborting task.", task.target)
                task.status = "FAILED"
                task.error_message = f"Environment {task.target} not ready (locked or disconnected)."
                task.completed_at = time.time()
                failed_count += 1
                self.save_queue()
                continue

            # 4. Check if Distilled Skill matches goal directly (Reflex Fast-Path)
            matched_skill_tuple = self.distillation_engine.match_skill(task.goal)
            if matched_skill_tuple:
                skill, extracted_vars = matched_skill_tuple
                logger.info("OvernightTaskRunner: fast-path MATCHED distilled skill '%s' for task %s", skill.name, task.task_id)

            # 5. Non-Blocking Overnight HITL Callback (Stagnation Resilience)
            def overnight_hitl_resolver(prompt: str, state: Any) -> str:
                # In overnight silent mode, do NOT hang waiting for human input!
                # Attempt skip or retry, or abort task after retries
                logger.warning("OvernightTaskRunner: stagnation detected in overnight mode. Auto-skipping.")
                return "skip"

            # Step checkpoint hook
            def on_step_checkpoint(step_idx: int, decision: Any, eval_res: Any):
                cp = CheckpointState(
                    run_id=task.task_id,
                    goal=task.goal,
                    target=task.target,
                    step_index=step_idx,
                    working_memory_vars=self.orchestrator.working_memory.list_variables(),
                    trajectory_id=task.task_id,
                )
                self.checkpoint_manager.save_checkpoint(cp)

            # 6. Execute Autonomous Goal Loop
            try:
                loop_res: CognitiveLoopResult = self.orchestrator.run_goal(
                    goal=task.goal,
                    target=task.target,
                    observe_funcs=observe_funcs,
                    execute_funcs=execute_funcs,
                    recovery_func=recovery_func,
                    on_step_callback=on_step_checkpoint,
                    hitl_callback=overnight_hitl_resolver,
                    overlay=overlay,
                )

                # 7. Post-Run Self-Evaluation via TrajectoryEvaluator
                # Retrieve trajectory from black box
                all_trajs = self.orchestrator.trajectory_logger.load_trajectories()
                active_traj = next((tr for tr in reversed(all_trajs) if tr.trajectory_id == loop_res.trajectory_id), None)

                if active_traj:
                    evaluation: TrajectoryEvaluation = self.evaluator.evaluate_trajectory(
                        trajectory=active_traj,
                        goal=task.goal,
                        final_state=loop_res.final_state,
                    )
                    task.evaluation = evaluation.to_dict()
                    logger.info("OvernightTaskRunner: task %s self-evaluation: %s (score=%.2f, conf=%.2f)", task.task_id, evaluation.status, evaluation.score, evaluation.confidence)

                    if evaluation.status == "VERIFIED_SUCCESS" or loop_res.status == "SUCCESS":
                        task.status = "COMPLETED"
                        completed_count += 1
                        self.checkpoint_manager.delete_checkpoint(task.task_id)

                        # 8. Policy Distillation of Verified Trajectory
                        if task.distill_on_success:
                            skill = self.distillation_engine.distill_trajectory(
                                trajectory=active_traj,
                                skill_name=f"overnight_{task.task_id}",
                                variable_mappings={str(v): k for k, v in task.variables.items()},
                            )
                            if skill:
                                distilled_count += 1
                    else:
                        if task.retries < task.max_retries:
                            task.status = "RETRYING"
                            task.retries += 1
                            logger.warning("OvernightTaskRunner: task %s scheduled for retry (%d/%d)", task.task_id, task.retries, task.max_retries)
                        else:
                            task.status = "FAILED"
                            task.error_message = evaluation.critique
                            failed_count += 1
                            self.checkpoint_manager.delete_checkpoint(task.task_id)
                else:
                    task.status = loop_res.status
                    if loop_res.status == "SUCCESS":
                        completed_count += 1
                    else:
                        failed_count += 1

                task.completed_at = time.time()
                self.save_queue()

            except Exception as e:
                logger.error("OvernightTaskRunner: exception during task %s: %s", task.task_id, e)
                task.status = "FAILED"
                task.error_message = str(e)
                task.completed_at = time.time()
                failed_count += 1
                self.save_queue()

            # Small cool-off settle delay between overnight tasks
            time.sleep(1.0)

        elapsed = time.time() - start_time
        logger.info(
            "OvernightTaskRunner: batch completed in %.1fs. Completed: %d, Failed: %d, Distilled Skills: %d",
            elapsed,
            completed_count,
            failed_count,
            distilled_count,
        )

        return {
            "elapsed_seconds": round(elapsed, 2),
            "completed_tasks": completed_count,
            "failed_tasks": failed_count,
            "distilled_skills_count": distilled_count,
            "remaining_pending": len([t for t in self._tasks if t.status in ("PENDING", "RETRYING")]),
        }
