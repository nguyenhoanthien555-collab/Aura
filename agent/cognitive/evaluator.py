"""
Autonomous Self-Evaluation Engine for Trajectory Grading & Verification.

Grades completed trajectories from the TrajectoryLogger against user goals,
calculating holistic confidence, reward scores, and determining whether
a task requires rollback or retry before declaring final completion.

Phase 7: Autonomous Self-Evaluation, Policy Distillation & Long-Running Overnight Workflows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Optional

from agent.memory.models import ActionTrajectory, SemanticUIState, TrajectoryStep
from core.logger import logger


@dataclass
class TrajectoryEvaluation:
    """Holistic grading of a completed execution trajectory."""

    trajectory_id: str
    goal: str
    status: str  # "VERIFIED_SUCCESS", "PARTIAL_PROGRESS", "UNVERIFIED_COMPLETION", "FAILED"
    score: float  # [0.0, 1.0] holistic performance score
    confidence: float  # [0.0, 1.0] confidence that the true goal was achieved
    critique: str
    requires_retry: bool = False
    recommended_action: str = "accept"  # "accept", "retry", "rollback", "escalate_hitl"
    stagnation_ratio: float = 0.0
    keyword_match_ratio: float = 0.0
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "trajectory_id": self.trajectory_id,
            "goal": self.goal,
            "status": self.status,
            "score": round(self.score, 4),
            "confidence": round(self.confidence, 4),
            "critique": self.critique,
            "requires_retry": self.requires_retry,
            "recommended_action": self.recommended_action,
            "stagnation_ratio": round(self.stagnation_ratio, 4),
            "keyword_match_ratio": round(self.keyword_match_ratio, 4),
            "evidence": dict(self.evidence),
        }


class TrajectoryEvaluator:
    """
    Evaluates completed execution trajectories without requiring human validation.
    """

    def __init__(self, min_confidence_threshold: float = 0.70):
        self.min_confidence_threshold = min_confidence_threshold

    def evaluate_trajectory(
        self,
        trajectory: ActionTrajectory,
        goal: str,
        final_state: Optional[SemanticUIState] = None,
        min_confidence: Optional[float] = None,
    ) -> TrajectoryEvaluation:
        """
        Analyze the full trajectory and final UI state against the goal.
        """
        threshold = min_confidence if min_confidence is not None else self.min_confidence_threshold

        if not trajectory.steps:
            return TrajectoryEvaluation(
                trajectory_id=trajectory.trajectory_id,
                goal=goal,
                status="FAILED",
                score=0.0,
                confidence=0.0,
                critique="Trajectory contains zero execution steps.",
                requires_retry=True,
                recommended_action="retry",
                evidence={"step_count": 0},
            )

        total_steps = len(trajectory.steps)
        last_step: TrajectoryStep = trajectory.steps[-1]
        resolved_final_state = final_state or last_step.state_after

        # 1. Stagnation & Anomaly Analysis
        stagnant_steps = 0
        error_detected = False
        error_message = ""

        for step in trajectory.steps:
            if step.outcome == "STAGNANT":
                stagnant_steps += 1
            elif (
                step.action.action_type not in ("extract_payload", "switch_target", "buffer_put", "buffer_get")
                and step.state_after
                and step.state_before.dense_hash == step.state_after.dense_hash
            ):
                stagnant_steps += 1

            # Check for crash or error popups during execution
            check_state = step.state_after or step.state_before
            for elem in check_state.elements:
                elem_lower = elem.text.lower()
                for err_phrase in ["keeps stopping", "has crashed", "isn't responding", "error occurred"]:
                    if err_phrase in elem_lower:
                        error_detected = True
                        error_message = elem.text
                        break

        stagnation_ratio = stagnant_steps / total_steps if total_steps > 0 else 0.0

        if error_detected:
            return TrajectoryEvaluation(
                trajectory_id=trajectory.trajectory_id,
                goal=goal,
                status="FAILED",
                score=0.0,
                confidence=0.0,
                critique=f"Fatal system error encountered during execution: '{error_message}'.",
                requires_retry=True,
                recommended_action="rollback",
                stagnation_ratio=stagnation_ratio,
                evidence={"error_detected": True, "error_message": error_message},
            )

        # 2. Semantic Keyword & Goal Matching
        goal_lower = goal.lower()
        stopwords = {
            "the", "a", "an", "and", "or", "to", "in", "on", "for", "with", "from",
            "check", "view", "find", "open", "show", "get", "navigate", "see", "screen",
            "settings", "please", "aura", "trên", "và", "của", "cho", "vào", "mở", "xem"
        }
        goal_words = [w for w in re.findall(r"\w+", goal_lower) if len(w) > 2 and w not in stopwords]

        keyword_matches = 0
        matched_words = []
        screen_text_corpus = ""

        if resolved_final_state:
            screen_text_corpus = (
                resolved_final_state.summary.lower()
                + " " + resolved_final_state.activity_or_window.lower()
                + " " + " ".join(e.text.lower() for e in resolved_final_state.elements)
            )
            for word in goal_words:
                if word in screen_text_corpus:
                    keyword_matches += 1
                    matched_words.append(word)

        keyword_match_ratio = (keyword_matches / len(goal_words)) if goal_words else 1.0

        # 3. Goal-Specific Domain Verification
        is_verified_specific = False
        specific_note = ""

        # Domain A: Toggle State Verification
        if any(tog_word in goal_lower for tog_word in ["turn off", "turn on", "enable", "disable", "toggle"]):
            desired_state = False if any(w in goal_lower for w in ["turn off", "disable", "off", "tắt"]) else True
            if resolved_final_state:
                for elem in resolved_final_state.elements:
                    if elem.role == "toggle":
                        elem_text_lower = elem.text.lower()
                        if any(kw in elem_text_lower for kw in ["bluetooth", "wi-fi", "wifi", "airplane", "chế độ máy bay"]):
                            if elem.is_checked == desired_state:
                                is_verified_specific = True
                                specific_note = f"Verified toggle '{elem.text}' is in expected state ({'ON' if desired_state else 'OFF'})."
                                break

        # Domain B: Credential / OTP Entry Verification
        if any(w in goal_lower for w in ("otp", "2fa", "code", "mã")):
            has_credential_entry = any(
                step.action.action_type in ("type", "compound")
                and step.action.input_value
                and len(step.action.input_value) >= 4
                for step in trajectory.steps
            )
            if has_credential_entry:
                is_verified_specific = True
                specific_note = "Verified OTP/credential was typed into target destination."

        # Domain C: Search & Results Discovery
        if any(w in goal_lower for w in ("search", "find", "tìm")):
            has_search_action = any(
                (step.action.action_type == "type" or (step.action.action_type == "compound" and any(sa.action_type == "type" for sa in step.action.sub_actions)))
                for step in trajectory.steps
            )
            if has_search_action and keyword_match_ratio >= 0.5:
                is_verified_specific = True
                specific_note = f"Verified search executed with matching results ({matched_words})."

        # Domain D: Multi-App & Cross-Device Handoff
        if any(w in goal_lower for w in ("handoff", "extract", "transfer", "cross-device", "web-to-mobile", "populate")):
            has_handoff_action = any(
                step.action.action_type in ("switch_target", "extract_payload", "handoff")
                or (step.action.action_type == "type" and step.action.input_value)
                for step in trajectory.steps
            )
            has_switch_target = any(
                step.action.action_type == "switch_target"
                or (step.state_before and step.state_after and step.state_before.target != step.state_after.target)
                for step in trajectory.steps
            )
            if has_handoff_action and has_switch_target:
                is_verified_specific = True
                specific_note = "Verified cross-device handoff and payload transfer executed."

        # 4. Confidence & Score Calculation
        # Reward contribution from trajectory steps
        avg_reward = max(0.0, trajectory.total_reward / total_steps) if total_steps > 0 else 0.0
        terminal_reward = max(0.0, last_step.reward)

        # Baseline confidence from keyword alignment and terminal reward
        confidence_base = (
            (0.50 * keyword_match_ratio)
            + (0.35 * terminal_reward)
            + (0.15 * (1.0 - stagnation_ratio))
        )
        if is_verified_specific:
            confidence = min(1.0, confidence_base + 0.30)
        else:
            confidence = min(1.0, max(0.0, confidence_base))

        # Overall score
        score = (0.40 * terminal_reward) + (0.35 * keyword_match_ratio) + (0.25 * (1.0 - stagnation_ratio))
        if is_verified_specific:
            score = min(1.0, score + 0.20)
        score = max(0.0, min(1.0, score))

        # 5. Status & Recommendation Formulation
        if confidence >= threshold and (keyword_match_ratio >= 0.5 or is_verified_specific):
            status = "VERIFIED_SUCCESS"
            requires_retry = False
            recommended_action = "accept"
            critique = f"Self-evaluation verified goal completion (Confidence: {confidence:.2f}, Score: {score:.2f}). {specific_note}"
        elif confidence >= 0.40:
            status = "PARTIAL_PROGRESS"
            requires_retry = True
            recommended_action = "retry"
            critique = f"Goal partially progressed but confidence ({confidence:.2f}) below threshold ({threshold:.2f}). Keywords matched: {matched_words}."
        elif trajectory.status == "COMPLETED" and confidence < threshold:
            status = "UNVERIFIED_COMPLETION"
            requires_retry = True
            recommended_action = "rollback"
            critique = f"Task marked completed but self-evaluation confidence ({confidence:.2f}) is too low. Requires rollback or retry."
        else:
            status = "FAILED"
            requires_retry = True
            recommended_action = "retry"
            critique = f"Execution failed self-evaluation (Confidence: {confidence:.2f}, Stagnation ratio: {stagnation_ratio:.2f})."

        return TrajectoryEvaluation(
            trajectory_id=trajectory.trajectory_id,
            goal=goal,
            status=status,
            score=score,
            confidence=confidence,
            critique=critique.strip(),
            requires_retry=requires_retry,
            recommended_action=recommended_action,
            stagnation_ratio=stagnation_ratio,
            keyword_match_ratio=keyword_match_ratio,
            evidence={
                "total_steps": total_steps,
                "stagnant_steps": stagnant_steps,
                "matched_words": matched_words,
                "goal_words": goal_words,
                "is_verified_specific": is_verified_specific,
                "specific_note": specific_note,
                "terminal_reward": terminal_reward,
            },
        )
