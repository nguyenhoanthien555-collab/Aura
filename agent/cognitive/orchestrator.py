"""
Cognitive Loop Orchestrator for Autonomous Computer Use.

Harmonizes the PlannerNode, CriticNode, SemanticStateEncoder, UIMemoryStore,
TrajectoryLogger, and SemanticStagnationDetector into a unified cognitive execution loop.

Phase 6B: The Cognitive Planning Loop.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agent.cognitive.critic_node import CriticNode, EvaluationResult
from agent.cognitive.planner_node import PlanDecision, PlannerNode
from agent.cognitive.semantic_encoder import SemanticStateEncoder
from agent.cognitive.stagnation_detector import (
    SemanticStagnationDetector,
    SemanticStagnationException,
    StagnationReport,
)
from agent.cognitive.working_memory import WorkingMemoryBuffer
from agent.memory.models import ActionStep, ActionTrajectory, SemanticUIState, TrajectoryStep
from agent.memory.trajectory_logger import TrajectoryLogger
from agent.memory.ui_memory_store import UIMemoryStore
from core.logger import logger


@dataclass
class CognitiveLoopResult:
    """Summary result of a cognitive planning loop execution."""

    goal: str
    status: str  # "SUCCESS", "FAILED", "STAGNANT", "MAX_STEPS_REACHED"
    steps_executed: int
    total_reward: float
    trajectory_id: str
    critique: str
    final_state: Optional[SemanticUIState] = None
    metadata: dict[str, Any] = field(default_factory=dict)


class CognitiveLoopOrchestrator:
    """
    Main cognitive engine executing goal-oriented, self-correcting planning loops.
    """

    def __init__(
        self,
        encoder: Optional[SemanticStateEncoder] = None,
        planner: Optional[PlannerNode] = None,
        critic: Optional[CriticNode] = None,
        stagnation_detector: Optional[SemanticStagnationDetector] = None,
        ui_memory: Optional[UIMemoryStore] = None,
        trajectory_logger: Optional[TrajectoryLogger] = None,
        working_memory: Optional[WorkingMemoryBuffer] = None,
        max_steps: int = 15,
    ):
        self.encoder = encoder or SemanticStateEncoder()
        self.planner = planner or PlannerNode()
        self.critic = critic or CriticNode()
        self.stagnation_detector = stagnation_detector or SemanticStagnationDetector()
        self.ui_memory = ui_memory or UIMemoryStore()
        self.trajectory_logger = trajectory_logger or TrajectoryLogger()
        self.working_memory = working_memory or WorkingMemoryBuffer()
        self.max_steps = max_steps

    def run_goal(
        self,
        goal: str,
        target: str = "mobile",
        observe_func: Optional[Callable[[], tuple[Any, Optional[str], Optional[tuple[int, int, int, int]]]]] = None,
        execute_func: Optional[Callable[[ActionStep], bool]] = None,
        recovery_func: Optional[Callable[[str], bool]] = None,
        on_step_callback: Optional[Callable[[int, PlanDecision, EvaluationResult], None]] = None,
        hitl_callback: Optional[Callable[[str, SemanticUIState], str]] = None,
        overlay: Optional[Any] = None,
        observe_funcs: Optional[dict[str, Callable]] = None,
        execute_funcs: Optional[dict[str, Callable]] = None,
    ) -> CognitiveLoopResult:
        """
        Execute an autonomous cognitive goal loop until completion or intervention.

        Args:
            goal: The high-level intent (e.g. "Turn off Bluetooth", "Find Display settings").
            target: Initial target: "mobile" or "desktop".
            observe_func: Single target observation callback.
            execute_func: Single target execution callback.
            recovery_func: Optional reflex recovery callback on stagnation.
            on_step_callback: Optional telemetry listener.
            hitl_callback: Deep Human-in-the-Loop callback on stagnation or critical block.
            overlay: Active ScreenEdgeOverlay instance for ambient HUD feedback.
            observe_funcs: Dict of target-specific observers {"mobile": fn, "desktop": fn}.
            execute_funcs: Dict of target-specific executors {"mobile": fn, "desktop": fn}.
        """
        current_target = target
        logger.info("CognitiveLoopOrchestrator: starting goal %r on %s (max_steps=%d)", goal, current_target, self.max_steps)
        self.stagnation_detector.reset()

        traj = self.trajectory_logger.start_trajectory(goal=goal, target=current_target)
        current_state: Optional[SemanticUIState] = None
        last_eval: Optional[EvaluationResult] = None

        def _get_obs_func():
            if observe_funcs and current_target in observe_funcs:
                return observe_funcs[current_target]
            return observe_func

        def _get_exec_func():
            if execute_funcs and current_target in execute_funcs:
                return execute_funcs[current_target]
            return execute_func

        for step_idx in range(self.max_steps):
            # 1. Perception: Observe & Semantically Encode State on Current Target
            cur_obs = _get_obs_func()
            if not cur_obs:
                raise RuntimeError(f"No observation provider available for target '{current_target}'")
            tree_data, active_app, bounds = cur_obs()
            current_state = self.encoder.encode(
                tree_data=tree_data,
                target=current_target,
                active_app=active_app,
                screen_bounds=bounds,
            )

            # 2. Episodic UI Memory Recall: "Have I seen this UI and what action succeeded?"
            memory_hint = self.ui_memory.get_successful_action(current_state)

            # 3. Deliberation: PlannerNode formulates next grounded action with Working Memory
            decision = self.planner.plan(
                goal=goal,
                current_state=current_state,
                memory_hint=memory_hint,
                step_index=step_idx,
                working_memory=self.working_memory,
            )

            # Check if planner already recognizes goal completion
            if decision.is_goal_achieved:
                logger.info("CognitiveLoopOrchestrator: goal %r already achieved at step %d", goal, step_idx)
                if overlay:
                    try:
                        overlay.set_color_mode("emerald")
                    except Exception:
                        pass
                self.trajectory_logger.complete_trajectory(traj.trajectory_id, status="COMPLETED")
                return CognitiveLoopResult(
                    goal=goal,
                    status="SUCCESS",
                    steps_executed=step_idx + 1,
                    total_reward=traj.total_reward + 1.0,
                    trajectory_id=traj.trajectory_id,
                    critique=decision.thought,
                    final_state=current_state,
                )

            # 4. Action Dispatch (Supporting Compound Actions & Target Switches)
            cur_exec = _get_exec_func()
            if not cur_exec:
                raise RuntimeError(f"No execution provider available for target '{current_target}'")

            dispatched = True
            if decision.action.action_type == "compound" and decision.action.sub_actions:
                logger.info(
                    "Step %d Compound Action: %d sub-actions for %r",
                    step_idx,
                    len(decision.action.sub_actions),
                    decision.action.target_text or decision.action.input_value,
                )
                for sub_idx, sub_act in enumerate(decision.action.sub_actions):
                    logger.info(
                        "  [Sub-action %d] %s %r @ %s",
                        sub_idx,
                        sub_act.action_type,
                        sub_act.target_text or sub_act.input_value,
                        sub_act.coordinates,
                    )
                    sub_ok = cur_exec(sub_act)
                    if not sub_ok:
                        dispatched = False
                        break
                    time.sleep(0.7)
            elif decision.action.action_type == "switch_target":
                new_target = decision.action.target_text or decision.action.tool_args.get("target")
                if new_target and new_target != current_target:
                    logger.info("CognitiveLoopOrchestrator: switching target from %s to %s", current_target, new_target)
                    current_target = new_target
                    if overlay:
                        try:
                            if current_target == "mobile":
                                overlay.set_dimmed(True)
                            elif current_target == "desktop":
                                overlay.set_color_mode("purple")
                                overlay.set_dimmed(False)
                        except Exception:
                            pass
                dispatched = cur_exec(decision.action)
            else:
                logger.info(
                    "Step %d Action: %s %r @ %s",
                    step_idx,
                    decision.action.action_type,
                    decision.action.target_text or decision.action.input_value,
                    decision.action.coordinates,
                )
                dispatched = cur_exec(decision.action)

            if not dispatched:
                logger.warning("Step %d: execution failed or was blocked by safety gate.", step_idx)

            # Settle delay for GUI transition
            time.sleep(0.5)

            # 5. Post-Action Observation & Encoding on Current Target
            cur_obs = _get_obs_func()
            after_tree, after_app, after_bounds = cur_obs()
            state_after = self.encoder.encode(
                tree_data=after_tree,
                target=current_target,
                active_app=after_app,
                screen_bounds=after_bounds,
            )

            # 6. Evaluation: CriticNode evaluates transition & assigns reward
            eval_res = self.critic.evaluate(
                goal=goal,
                state_before=current_state,
                action=decision.action,
                state_after=state_after,
            )
            last_eval = eval_res

            # 7. Record Trajectory Step in Black Box
            recorded_step = self.trajectory_logger.record_step(
                trajectory_id=traj.trajectory_id,
                state_before=current_state,
                action=decision.action,
                state_after=state_after,
                outcome=eval_res.status,
                reward=eval_res.reward,
                notes=eval_res.critique,
            )

            if on_step_callback:
                on_step_callback(step_idx, decision, eval_res)

            # 8. Stagnation Detection & Reflex Self-Healing / HITL Fallback
            stag_report = self.stagnation_detector.record_step(recorded_step)
            if stag_report.is_stagnant:
                logger.warning(
                    "CognitiveLoopOrchestrator: semantic stagnation [%s] detected. Recommended recovery: %s",
                    stag_report.stagnation_type,
                    stag_report.recommended_recovery,
                )
                # First attempt automated reflex healing
                if recovery_func and stag_report.recommended_recovery:
                    recovered = recovery_func(stag_report.recommended_recovery)
                    if recovered:
                        logger.info("CognitiveLoopOrchestrator: successfully applied recovery reflex %s", stag_report.recommended_recovery)
                        time.sleep(0.5)
                        continue

                # Deep HITL Fallback with Amber HUD (Argon Phase 6C Directive 2)
                if overlay:
                    try:
                        overlay.set_color_mode("amber")
                    except Exception:
                        pass

                if hitl_callback is not None:
                    prompt = (
                        f"AURA Cognitive Loop paused: Semantic stagnation [{stag_report.stagnation_type}] detected at step {step_idx}.\n"
                        f"Target: {current_target} | Screen: {state_after.summary}\n"
                        "Options: 'retry' (reset and try again), 'skip' (continue forward), 'manual_done' (user solved, mark success), 'abort'."
                    )
                    guidance = hitl_callback(prompt, state_after).strip().lower()
                    logger.info("CognitiveLoopOrchestrator: HITL response: %r", guidance)
                    if guidance in ("retry", "continue"):
                        self.stagnation_detector.reset()
                        if overlay:
                            try:
                                overlay.set_color_mode("purple")
                            except Exception:
                                pass
                        continue
                    elif guidance == "skip":
                        continue
                    elif guidance in ("manual_done", "done", "success"):
                        if overlay:
                            try:
                                overlay.set_color_mode("emerald")
                            except Exception:
                                pass
                        self.trajectory_logger.complete_trajectory(traj.trajectory_id, status="COMPLETED")
                        return CognitiveLoopResult(
                            goal=goal,
                            status="SUCCESS",
                            steps_executed=step_idx + 1,
                            total_reward=traj.total_reward + 1.0,
                            trajectory_id=traj.trajectory_id,
                            critique="Goal achieved via Human-In-The-Loop guidance.",
                            final_state=state_after,
                        )
                    elif guidance == "abort":
                        self.trajectory_logger.complete_trajectory(traj.trajectory_id, status="USER_ABORTED")
                        return CognitiveLoopResult(
                            goal=goal,
                            status="USER_ABORTED",
                            steps_executed=step_idx + 1,
                            total_reward=traj.total_reward,
                            trajectory_id=traj.trajectory_id,
                            critique="Execution aborted by user during HITL fallback.",
                            final_state=state_after,
                        )

                # If recovery not available and no HITL callback, complete with stagnation
                self.trajectory_logger.complete_trajectory(traj.trajectory_id, status="STAGNANT")
                return CognitiveLoopResult(
                    goal=goal,
                    status="STAGNANT",
                    steps_executed=step_idx + 1,
                    total_reward=traj.total_reward,
                    trajectory_id=traj.trajectory_id,
                    critique=f"Semantic stagnation detected ({stag_report.stagnation_type}).",
                    final_state=state_after,
                )

            # 9. Terminal Check
            if eval_res.is_terminal:
                if eval_res.status == "SUCCESS":
                    if overlay:
                        try:
                            overlay.set_color_mode("emerald")
                        except Exception:
                            pass
                    # Index successful pattern into episodic memory for future acceleration!
                    self.ui_memory.store_state(state=current_state, action=decision.action, is_success=True)
                    self.trajectory_logger.complete_trajectory(traj.trajectory_id, status="COMPLETED")
                    return CognitiveLoopResult(
                        goal=goal,
                        status="SUCCESS",
                        steps_executed=step_idx + 1,
                        total_reward=traj.total_reward,
                        trajectory_id=traj.trajectory_id,
                        critique=eval_res.critique,
                        final_state=state_after,
                    )
                else:
                    self.trajectory_logger.complete_trajectory(traj.trajectory_id, status="FAILED")
                    return CognitiveLoopResult(
                        goal=goal,
                        status="FAILED",
                        steps_executed=step_idx + 1,
                        total_reward=traj.total_reward,
                        trajectory_id=traj.trajectory_id,
                        critique=eval_res.critique,
                        final_state=state_after,
                    )

            current_state = state_after

        # Max steps ceiling reached
        self.trajectory_logger.complete_trajectory(traj.trajectory_id, status="MAX_STEPS")
        return CognitiveLoopResult(
            goal=goal,
            status="MAX_STEPS_REACHED",
            steps_executed=self.max_steps,
            total_reward=traj.total_reward,
            trajectory_id=traj.trajectory_id,
            critique="Maximum step ceiling reached without goal confirmation.",
            final_state=current_state,
        )
