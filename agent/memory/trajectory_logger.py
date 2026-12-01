"""
Trajectory Logger (The "Black Box") for Autonomous Computer Use.

Records State_N -> Action_N -> State_N+1 transitions and rewards to enable
episodic memory replay, post-run forensic audits, and policy improvement.

Phase 6A: Episodic State Memory & Embedding Pipeline.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Optional

from agent.memory.models import (
    ActionStep,
    ActionTrajectory,
    SemanticUIState,
    TrajectoryStep,
)
from core.logger import logger


class TrajectoryLogger:
    """
    Thread-safe black-box logger that records state-action-reward trajectories
    both in-memory and persistently to disk (JSONL format).
    """

    def __init__(self, storage_dir: Optional[str] = None):
        self._lock = threading.RLock()
        self._active_trajectories: dict[str, ActionTrajectory] = {}

        if storage_dir is None:
            storage_dir = os.path.join(os.getcwd(), "data", "trajectories")
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.jsonl_file = self.storage_dir / "trajectories.jsonl"

    def start_trajectory(
        self,
        goal: str,
        target: str = "desktop",
        metadata: Optional[dict[str, Any]] = None,
    ) -> ActionTrajectory:
        """Start a new recorded trajectory session."""
        with self._lock:
            traj = ActionTrajectory(
                goal=goal,
                target=target,
                metadata=metadata or {},
            )
            self._active_trajectories[traj.trajectory_id] = traj
            logger.info("TrajectoryLogger: started trajectory %s for goal: %r", traj.trajectory_id, goal)
            return traj

    def record_step(
        self,
        trajectory_id: str,
        state_before: SemanticUIState,
        action: ActionStep,
        state_after: Optional[SemanticUIState] = None,
        outcome: str = "SUCCESS",
        reward: float = 0.0,
        notes: Optional[str] = None,
    ) -> TrajectoryStep:
        """Record an atomic transition step in an active trajectory."""
        with self._lock:
            traj = self._active_trajectories.get(trajectory_id)
            if traj is None:
                traj = self.start_trajectory(goal="untracked_action", target=state_before.target)

            step = traj.add_step(
                state_before=state_before,
                action=action,
                state_after=state_after,
                outcome=outcome,
                reward=reward,
                notes=notes,
            )
            return step

    def complete_trajectory(
        self,
        trajectory_id: str,
        status: str = "COMPLETED",
        metadata_update: Optional[dict[str, Any]] = None,
    ) -> Optional[ActionTrajectory]:
        """Finalize and persist an active trajectory."""
        with self._lock:
            traj = self._active_trajectories.pop(trajectory_id, None)
            if traj is None:
                logger.warning("TrajectoryLogger: trajectory %s not found to complete", trajectory_id)
                return None

            traj.status = status
            traj.completed_at = time.time()
            if metadata_update:
                traj.metadata.update(metadata_update)

            self._persist_trajectory(traj)
            logger.info(
                "TrajectoryLogger: completed trajectory %s (%s, %d steps, reward=%.2f)",
                traj.trajectory_id,
                status,
                len(traj.steps),
                traj.total_reward,
            )
            return traj

    def get_active(self, trajectory_id: str) -> Optional[ActionTrajectory]:
        with self._lock:
            return self._active_trajectories.get(trajectory_id)

    def _persist_trajectory(self, traj: ActionTrajectory) -> None:
        """Append trajectory record to JSONL."""
        try:
            line = json.dumps(traj.to_dict(), ensure_ascii=False)
            with open(self.jsonl_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception as err:
            logger.error("TrajectoryLogger: failed to persist trajectory: %s", err)

    def load_recent_trajectories(self, limit: int = 50) -> list[ActionTrajectory]:
        """Load recent completed trajectories from disk."""
        trajectories: list[ActionTrajectory] = []
        if not self.jsonl_file.exists():
            return trajectories

        with self._lock:
            try:
                with open(self.jsonl_file, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            data = json.loads(line)
                            trajectories.append(ActionTrajectory.from_dict(data))
                        except Exception:
                            continue
            except Exception as err:
                logger.warning("TrajectoryLogger: error loading trajectories: %s", err)

        return trajectories[-limit:]

    def load_trajectories(self, limit: int = 100) -> list[ActionTrajectory]:
        """Load completed trajectories from disk (alias for load_recent_trajectories)."""
        return self.load_recent_trajectories(limit=limit)

    def get_successful_transitions(self) -> list[TrajectoryStep]:
        """Retrieve all successful steps (outcome=SUCCESS, reward > 0)."""
        trajectories = self.load_recent_trajectories(limit=100)
        successes: list[TrajectoryStep] = []
        for traj in trajectories:
            for step in traj.steps:
                if step.outcome == "SUCCESS" and step.reward >= 0.0:
                    successes.append(step)
        return successes
