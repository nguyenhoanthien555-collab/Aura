"""
Semantic Stagnation Detector for Autonomous Computer Use.

Monitors trajectory history to detect execution loops, static unmutated screens,
and cyclical oscillations (A -> B -> A -> B), triggering recovery reflexes.

Phase 6B: The Cognitive Planning Loop.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from agent.memory.models import ActionStep, SemanticUIState, TrajectoryStep
from core.logger import logger


class SemanticStagnationException(RuntimeError):
    """Raised when the cognitive agent is trapped in a persistent UI loop."""
    pass


@dataclass
class StagnationReport:
    """Diagnostic report on semantic stagnation."""

    is_stagnant: bool
    stagnation_type: str  # "NONE", "STATIC_STATE", "OSCILLATION", "PERSISTENT_FAILURE"
    consecutive_static_count: int
    cycle_length: int = 0
    recommended_recovery: Optional[str] = None  # "KEYBOARD_DISMISS", "SCROLL_CONTAINER", "NAVIGATE_BACK", "PAUSE_HITL"


class SemanticStagnationDetector:
    """
    Evaluates running trajectory steps for semantic stagnation and oscillation patterns.
    """

    def __init__(
        self,
        max_static_steps: int = 2,
        oscillation_window: int = 6,
    ):
        self.max_static_steps = max_static_steps
        self.oscillation_window = oscillation_window
        self._history: list[TrajectoryStep] = []

    def record_step(self, step: TrajectoryStep) -> StagnationReport:
        """Add a step and evaluate loop health."""
        self._history.append(step)
        return self.check_health()

    def check_health(self) -> StagnationReport:
        """Inspect recent trajectory history for stagnation."""
        if not self._history:
            return StagnationReport(is_stagnant=False, stagnation_type="NONE", consecutive_static_count=0)

        # 1. Static State Detection: Check trailing steps for unchanged dense_hash
        static_count = 0
        for step in reversed(self._history):
            if step.state_after and step.state_before.dense_hash == step.state_after.dense_hash:
                # Count non-mutating actions
                static_count += 1
            else:
                break

        if static_count >= self.max_static_steps:
            # Determine appropriate recovery based on screen
            latest = self._history[-1]
            rec = "NAVIGATE_BACK"
            if latest.state_after:
                # If target is mobile, keyboard or scroll might fix it
                has_inputs = any(e.role == "text_field" for e in latest.state_after.elements)
                if has_inputs:
                    rec = "KEYBOARD_DISMISS"
                else:
                    rec = "SCROLL_CONTAINER"

            logger.warning(
                "SemanticStagnationDetector: static state detected across %d steps. Recommending %s.",
                static_count,
                rec,
            )
            return StagnationReport(
                is_stagnant=True,
                stagnation_type="STATIC_STATE",
                consecutive_static_count=static_count,
                recommended_recovery=rec,
            )

        # 2. Oscillation Detection (A -> B -> A -> B)
        recent_hashes = [s.state_before.dense_hash for s in self._history[-self.oscillation_window:]]
        if len(recent_hashes) >= 4:
            # Period 2 check: A, B, A, B
            if (
                recent_hashes[-1] == recent_hashes[-3]
                and recent_hashes[-2] == recent_hashes[-4]
                and recent_hashes[-1] != recent_hashes[-2]
            ):
                logger.warning("SemanticStagnationDetector: period-2 oscillation detected (A->B->A->B).")
                return StagnationReport(
                    is_stagnant=True,
                    stagnation_type="OSCILLATION",
                    consecutive_static_count=0,
                    cycle_length=2,
                    recommended_recovery="NAVIGATE_BACK",
                )

            # Period 3 check: A, B, C, A, B, C
            if len(recent_hashes) >= 6:
                if (
                    recent_hashes[-1] == recent_hashes[-4]
                    and recent_hashes[-2] == recent_hashes[-5]
                    and recent_hashes[-3] == recent_hashes[-6]
                ):
                    logger.warning("SemanticStagnationDetector: period-3 oscillation detected (A->B->C->A->B->C).")
                    return StagnationReport(
                        is_stagnant=True,
                        stagnation_type="OSCILLATION",
                        consecutive_static_count=0,
                        cycle_length=3,
                        recommended_recovery="PAUSE_HITL",
                    )

        return StagnationReport(
            is_stagnant=False,
            stagnation_type="NONE",
            consecutive_static_count=static_count,
        )

    def reset(self) -> None:
        self._history.clear()
