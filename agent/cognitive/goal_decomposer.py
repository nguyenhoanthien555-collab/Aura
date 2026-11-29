"""
Hierarchical Goal Decomposition & Multi-Stage Execution Engine.

Deconstructs compound, long-horizon user intents across Windows Desktop and
Android Companion into Directed Acyclic Graphs (DAG) of SubGoals, identifying
stages that can execute concurrently across devices.

Phase 11: Unified Autonomous Cognitive Orchestration (Pillar 1).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set

from agent.cognitive.working_memory import WorkingMemoryBuffer
from core.logger import logger


class SubGoalStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


@dataclass
class SubGoal:
    """Represents a discrete, target-bound sub-task within a decomposed plan."""

    id: str
    title: str
    target: str  # "desktop" or "mobile"
    objective: str
    expected_inputs: List[str] = field(default_factory=list)
    output_keys: List[str] = field(default_factory=list)
    channel: str = "desktop_channel"
    depends_on: List[str] = field(default_factory=list)
    status: SubGoalStatus = SubGoalStatus.PENDING
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "target": self.target,
            "objective": self.objective,
            "expected_inputs": list(self.expected_inputs),
            "output_keys": list(self.output_keys),
            "channel": self.channel,
            "depends_on": list(self.depends_on),
            "status": self.status.value,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SubGoal:
        return cls(
            id=data["id"],
            title=data.get("title", ""),
            target=data.get("target", "desktop"),
            objective=data.get("objective", ""),
            expected_inputs=data.get("expected_inputs", []),
            output_keys=data.get("output_keys", []),
            channel=data.get("channel", "desktop_channel"),
            depends_on=data.get("depends_on", []),
            status=SubGoalStatus(data.get("status", "PENDING")),
            metadata=data.get("metadata", {}),
        )


@dataclass
class GoalStage:
    """A collection of sub-goals that can be executed concurrently or in phase."""

    stage_index: int
    sub_goals: List[SubGoal] = field(default_factory=list)
    is_parallel: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "stage_index": self.stage_index,
            "is_parallel": self.is_parallel,
            "sub_goals": [sg.to_dict() for sg in self.sub_goals],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> GoalStage:
        return cls(
            stage_index=data["stage_index"],
            is_parallel=data.get("is_parallel", False),
            sub_goals=[SubGoal.from_dict(sg) for sg in data.get("sub_goals", [])],
        )


@dataclass
class GoalPlan:
    """The complete DAG execution plan for a compound goal."""

    plan_id: str
    original_goal: str
    stages: List[GoalStage] = field(default_factory=list)
    shared_context: Dict[str, Any] = field(default_factory=dict)
    current_stage_index: int = 0

    @property
    def all_sub_goals(self) -> List[SubGoal]:
        result: List[SubGoal] = []
        for stage in self.stages:
            result.extend(stage.sub_goals)
        return result

    def get_sub_goal(self, sub_goal_id: str) -> Optional[SubGoal]:
        for sg in self.all_sub_goals:
            if sg.id == sub_goal_id:
                return sg
        return None

    def is_completed(self) -> bool:
        return all(
            sg.status in (SubGoalStatus.COMPLETED, SubGoalStatus.SKIPPED)
            for sg in self.all_sub_goals
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "original_goal": self.original_goal,
            "current_stage_index": self.current_stage_index,
            "shared_context": dict(self.shared_context),
            "stages": [st.to_dict() for st in self.stages],
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> GoalPlan:
        return cls(
            plan_id=data["plan_id"],
            original_goal=data["original_goal"],
            current_stage_index=data.get("current_stage_index", 0),
            shared_context=data.get("shared_context", {}),
            stages=[GoalStage.from_dict(st) for st in data.get("stages", [])],
        )


class GoalDecomposer:
    """
    Deconstructs high-level compound user goals into staged sub-goals,
    detecting cross-device dependencies and identifying parallelizable execution branches.
    """

    MOBILE_KEYWORDS = (
        "mobile",
        "phone",
        "companion",
        "android",
        "sms",
        "otp",
        "authenticator",
        "2fa",
        "notification",
        "điện thoại",
        "tin nhắn",
        "mã otp",
    )

    DESKTOP_KEYWORDS = (
        "desktop",
        "browser",
        "chrome",
        "opera",
        "windows",
        "notepad",
        "terminal",
        "file",
        "excel",
        "máy tính",
        "trình duyệt",
        "màn hình",
    )

    def decompose(self, goal: str, context: Optional[Dict[str, Any]] = None) -> GoalPlan:
        """
        Analyze the goal and synthesize a structured GoalPlan with DAG stages.
        """
        plan_id = f"plan_{uuid.uuid4().hex[:12]}"
        shared_ctx = dict(context or {})

        # Step 1: Detect if the goal spans multiple devices / sub-clauses
        raw_clauses = self._split_clauses(goal)

        if len(raw_clauses) <= 1:
            # Single-step simple goal
            target = self._resolve_target(goal)
            sg = SubGoal(
                id="sg_1",
                title="Execute Goal",
                target=target,
                objective=goal,
                channel=f"{target}_channel",
            )
            stage = GoalStage(stage_index=0, sub_goals=[sg], is_parallel=False)
            return GoalPlan(
                plan_id=plan_id,
                original_goal=goal,
                stages=[stage],
                shared_context=shared_ctx,
            )

        # Step 2: Build sub-goals from clauses
        sub_goals: List[SubGoal] = []
        for i, clause in enumerate(raw_clauses):
            clause_target = self._resolve_target(clause)
            sg_id = f"sg_{i + 1}"

            # Detect inputs/outputs (e.g. OTP, tokens, files)
            expected_inputs: List[str] = []
            output_keys: List[str] = []

            clause_lower = clause.lower()
            if any(k in clause_lower for k in ("otp", "2fa", "code", "mã")):
                if clause_target == "mobile":
                    output_keys.append("otp_code")
                else:
                    expected_inputs.append("otp_code")

            if any(k in clause_lower for k in ("report", "file", "invoice", "báo cáo")):
                if "download" in clause_lower or "export" in clause_lower:
                    output_keys.append("report_path")
                elif "send" in clause_lower or "upload" in clause_lower:
                    expected_inputs.append("report_path")

            depends_on: List[str] = []
            # Check dependencies on prior sub-goals based on input requirements
            if expected_inputs:
                for prior_sg in sub_goals:
                    if any(req in prior_sg.output_keys for req in expected_inputs):
                        depends_on.append(prior_sg.id)

            sub_goals.append(
                SubGoal(
                    id=sg_id,
                    title=f"Stage {i + 1}: {clause[:40]}...",
                    target=clause_target,
                    objective=clause,
                    channel=f"{clause_target}_channel",
                    expected_inputs=expected_inputs,
                    output_keys=output_keys,
                    depends_on=depends_on,
                )
            )

        # Step 3: Cluster sub-goals into stages via topological dependency levels
        stages = self._build_dag_stages(sub_goals)

        return GoalPlan(
            plan_id=plan_id,
            original_goal=goal,
            stages=stages,
            shared_context=shared_ctx,
        )

    def validate_prerequisites(
        self, sub_goal: SubGoal, memory: WorkingMemoryBuffer
    ) -> bool:
        """
        Verify that all expected input keys exist in the working memory buffer.
        """
        if not sub_goal.expected_inputs:
            return True

        for key in sub_goal.expected_inputs:
            if not memory.has_variable(key) and not memory.has_payload(key):
                return False
        return True

    def _split_clauses(self, text: str) -> List[str]:
        """Split compound instructions by conjunctions and temporal markers."""
        pattern = r"\b(?:then|and then|meanwhile|while|after that|sau đó|đồng thời|trong khi|tiếp theo)\b|;"
        splits = re.split(pattern, text, flags=re.IGNORECASE)
        clean = [s.strip(" ,.\n") for s in splits if s.strip(" ,.\n")]
        return clean if clean else [text]

    def _resolve_target(self, text: str) -> str:
        """Resolve whether clause pertains to desktop or mobile."""
        lower = text.lower()
        mobile_score = sum(1 for kw in self.MOBILE_KEYWORDS if kw in lower)
        desktop_score = sum(1 for kw in self.DESKTOP_KEYWORDS if kw in lower)

        if mobile_score > desktop_score:
            return "mobile"
        return "desktop"

    def _build_dag_stages(self, sub_goals: List[SubGoal]) -> List[GoalStage]:
        """
        Organize sub-goals into parallel/sequential stages based on dependency resolution.
        """
        completed_ids: Set[str] = set()
        remaining = list(sub_goals)
        stages: List[GoalStage] = []
        stage_idx = 0

        while remaining:
            # Find all sub-goals whose dependencies are satisfied
            ready = [
                sg
                for sg in remaining
                if all(dep in completed_ids for dep in sg.depends_on)
            ]

            if not ready:
                # Cyclic or deadlocked dependency: break cycle by taking the first remaining
                logger.warning(
                    "GoalDecomposer: Cyclic dependency detected, breaking on %s",
                    remaining[0].id,
                )
                ready = [remaining[0]]

            # Determine if this stage can run in parallel:
            # Parallel if >1 sub-goals and they operate on different targets or independent channels
            targets_in_stage = {sg.target for sg in ready}
            is_parallel = len(ready) > 1 and len(targets_in_stage) > 1

            stages.append(
                GoalStage(
                    stage_index=stage_idx,
                    sub_goals=ready,
                    is_parallel=is_parallel,
                )
            )

            for sg in ready:
                completed_ids.add(sg.id)
                remaining.remove(sg)

            stage_idx += 1

        return stages
