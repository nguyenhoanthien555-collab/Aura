"""
CriticNode for Outcome Evaluation & Reward Assignment in Autonomous Computer Use.

Analyzes semantic delta between State_{N-1} and State_N to evaluate goal progress,
detect regressions or errors, and assign numeric rewards for trajectory optimization.

Phase 6B: The Cognitive Planning Loop.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from agent.cognitive.evaluator import TrajectoryEvaluation, TrajectoryEvaluator
from agent.memory.models import ActionStep, ActionTrajectory, SemanticUIState, TrajectoryStep
from core.logger import logger


@dataclass
class EvaluationResult:
    """The outcome evaluation produced by the CriticNode."""

    status: str  # "SUCCESS", "IN_PROGRESS", "STAGNANT", "FAILED"
    reward: float  # +1.0 (goal reached), +0.5 (progress), 0.0 (stagnant/neutral), -1.0 (failure)
    critique: str
    semantic_delta: float
    is_terminal: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reward": self.reward,
            "critique": self.critique,
            "semantic_delta": self.semantic_delta,
            "is_terminal": self.is_terminal,
            "metadata": dict(self.metadata),
        }


class CriticNode:
    """
    Evaluates state transitions to verify whether actions advanced the user's goal.
    """

    def evaluate(
        self,
        goal: str,
        state_before: SemanticUIState,
        action: ActionStep,
        state_after: Optional[SemanticUIState],
    ) -> EvaluationResult:
        """
        Evaluate (State_{N-1}, Action_N, State_N) against UserGoal.
        """
        if state_after is None:
            return EvaluationResult(
                status="FAILED",
                reward=-1.0,
                critique="No observation captured after action execution.",
                semantic_delta=0.0,
                is_terminal=True,
            )

        # 1. Compute Semantic Delta
        is_identical_hash = (state_before.dense_hash == state_after.dense_hash)
        semantic_delta = 0.0 if is_identical_hash else 1.0

        # Check for system crash or error dialog
        for elem in state_after.elements:
            elem_text_lower = elem.text.lower()
            if any(err_word in elem_text_lower for err_word in ["keeps stopping", "isn't responding", "error occurred", "has crashed"]):
                return EvaluationResult(
                    status="FAILED",
                    reward=-1.0,
                    critique=f"System error or crash popup detected: '{elem.text}'.",
                    semantic_delta=semantic_delta,
                    is_terminal=True,
                )

        # 2. Check if Goal was explicitly achieved in state_after
        goal_lower = goal.lower()

        # Case A: Toggle Goal (e.g. "turn off bluetooth", "enable wi-fi")
        if any(tog_word in goal_lower for tog_word in ["turn off", "turn on", "enable", "disable", "toggle"]):
            desired_state = False if any(w in goal_lower for w in ["turn off", "disable", "off"]) else True
            for elem in state_after.elements:
                if elem.role == "toggle":
                    elem_text_lower = elem.text.lower()
                    if any(target_kw in elem_text_lower for target_kw in ["bluetooth", "wi-fi", "wifi", "airplane"]):
                        if elem.is_checked == desired_state:
                            state_str = "ON" if desired_state else "OFF"
                            return EvaluationResult(
                                status="SUCCESS",
                                reward=1.0,
                                critique=f"Goal achieved: Toggle '{elem.text}' is now {state_str}.",
                                semantic_delta=semantic_delta,
                                is_terminal=True,
                            )

        # Case B: Target Search Goal or Text Input (e.g. "search Display", "find Battery")
        has_type_action = (action.action_type == "type") or (
            action.action_type == "compound" and any(sa.action_type == "type" for sa in action.sub_actions)
        )
        if has_type_action and action.input_value:
            query = action.input_value.lower()
            # Check if this was a cross-device OTP / credential entry goal
            if any(w in goal_lower for w in ("otp", "2fa", "code", "mã")) and len(action.input_value) >= 4:
                return EvaluationResult(
                    status="SUCCESS",
                    reward=1.0,
                    critique=f"Goal achieved: Injected credential/OTP '{action.input_value}' into target.",
                    semantic_delta=semantic_delta,
                    is_terminal=True,
                )

            # If search results or query text appears in state_after
            found_results = any(
                query in elem.text.lower()
                for elem in state_after.elements
                if elem.role in ("button", "list_item", "heading", "label") and elem.id != action.target_id
            )
            if found_results:
                return EvaluationResult(
                    status="SUCCESS",
                    reward=1.0,
                    critique=f"Goal achieved: Search for '{action.input_value}' produced matching results on screen.",
                    semantic_delta=semantic_delta,
                    is_terminal=True,
                )

        # Case B2: Target Switch (Cross-Device Handoff)
        if action.action_type == "switch_target":
            target_name = action.target_text or action.tool_args.get("target", "unknown")
            return EvaluationResult(
                status="IN_PROGRESS",
                reward=0.5,
                critique=f"Switched execution context to target '{target_name}'.",
                semantic_delta=1.0,
                is_terminal=False,
            )

        # Case C: Screen Navigation Progress
        # If a click action loaded a new screen matching words from the goal
        if action.action_type == "click" and not is_identical_hash:
            # Check if screen summary or headings reflect goal keywords
            goal_keywords = set(w for w in re.findall(r"\w+", goal_lower) if len(w) > 3)
            screen_keywords = set(w for w in re.findall(r"\w+", state_after.summary.lower() + " " + state_after.activity_or_window.lower()))

            overlap = goal_keywords.intersection(screen_keywords)
            primary_subject = [w for w in goal_keywords if w not in ("search", "find", "check", "view", "open", "status", "level", "info", "settings")]
            is_goal_met = (len(overlap) >= len(goal_keywords)) or bool(primary_subject and all(s in screen_keywords for s in primary_subject))

            if overlap:
                return EvaluationResult(
                    status="SUCCESS" if is_goal_met else "IN_PROGRESS",
                    reward=1.0 if is_goal_met else 0.5,
                    critique=f"Navigated to '{state_after.activity_or_window or state_after.summary}'. Matching keywords: {list(overlap)}.",
                    semantic_delta=semantic_delta,
                    is_terminal=is_goal_met,
                )
            else:
                return EvaluationResult(
                    status="IN_PROGRESS",
                    reward=0.5,
                    critique=f"Screen changed ({state_before.dense_hash} -> {state_after.dense_hash}), progressing forward.",
                    semantic_delta=semantic_delta,
                    is_terminal=False,
                )

        # Case D: Stagnant Action (action had zero effect)
        if is_identical_hash and action.action_type in ("click", "type", "swipe"):
            return EvaluationResult(
                status="STAGNANT",
                reward=0.0,
                critique=f"Action '{action.action_type}' on '{action.target_text}' produced zero semantic change (dense_hash unchanged).",
                semantic_delta=0.0,
                is_terminal=False,
            )

        # Default Neutral
        return EvaluationResult(
            status="IN_PROGRESS",
            reward=0.0,
            critique="Action executed, continuing execution.",
            semantic_delta=semantic_delta,
            is_terminal=False,
        )

    def evaluate_trajectory(
        self,
        trajectory: ActionTrajectory,
        goal: str,
        final_state: Optional[SemanticUIState] = None,
        min_confidence: float = 0.70,
    ) -> TrajectoryEvaluation:
        """
        Autonomous self-evaluation of an entire execution trajectory.
        Grades outcome confidence, calculates reward score [0.0, 1.0], and checks
        if rollback or retry is required.
        """
        evaluator = TrajectoryEvaluator(min_confidence_threshold=min_confidence)
        return evaluator.evaluate_trajectory(
            trajectory=trajectory,
            goal=goal,
            final_state=final_state,
            min_confidence=min_confidence,
        )

