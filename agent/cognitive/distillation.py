"""
Policy Distillation Engine: Memory-to-Skill Transformation for Autonomous Computer Use.

Converts slow, multi-step ReAct trajectories (especially those resolved via HITL or
repeated explorations) into parameterized, fast-path Reflex Action Skills.
Distilled skills eliminate redundant reasoning cycles and prevent repetitive human interventions.

Phase 7: Autonomous Self-Evaluation, Policy Distillation & Long-Running Overnight Workflows.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from agent.memory.models import ActionStep, ActionTrajectory, SemanticUIState, TrajectoryStep
from core.logger import logger


@dataclass
class DistilledStep:
    """A single templated action step within a DistilledSkill."""

    action_type: str
    target_role: Optional[str] = None
    target_text_pattern: Optional[str] = None
    input_value_pattern: Optional[str] = None
    coordinates: Optional[tuple[int, int]] = None
    tool_args: dict[str, Any] = field(default_factory=dict)
    sub_actions: list[DistilledStep] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action_type": self.action_type,
            "target_role": self.target_role,
            "target_text_pattern": self.target_text_pattern,
            "input_value_pattern": self.input_value_pattern,
            "coordinates": self.coordinates,
            "tool_args": dict(self.tool_args),
            "sub_actions": [sa.to_dict() for sa in self.sub_actions],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DistilledStep:
        sub_actions = [cls.from_dict(sa) for sa in data.get("sub_actions", [])]
        coords = data.get("coordinates")
        if coords is not None:
            coords = tuple(coords)
        return cls(
            action_type=data["action_type"],
            target_role=data.get("target_role"),
            target_text_pattern=data.get("target_text_pattern"),
            input_value_pattern=data.get("input_value_pattern"),
            coordinates=coords,
            tool_args=data.get("tool_args", {}),
            sub_actions=sub_actions,
        )


@dataclass
class DistilledSkill:
    """A parameterized, reusable macro-reflex distilled from experience."""

    skill_id: str
    name: str
    description: str
    target: str  # "mobile", "desktop", "cross_device"
    goal_patterns: list[str]  # Regex patterns matching applicable goals
    required_variables: list[str]  # e.g. ["query", "setting_name"]
    steps: list[DistilledStep]
    success_count: int = 1
    confidence: float = 1.0
    source_trajectory_id: Optional[str] = None
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "skill_id": self.skill_id,
            "name": self.name,
            "description": self.description,
            "target": self.target,
            "goal_patterns": self.goal_patterns,
            "required_variables": self.required_variables,
            "steps": [s.to_dict() for s in self.steps],
            "success_count": self.success_count,
            "confidence": round(self.confidence, 4),
            "source_trajectory_id": self.source_trajectory_id,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DistilledSkill:
        steps = [DistilledStep.from_dict(s) for s in data.get("steps", [])]
        return cls(
            skill_id=data["skill_id"],
            name=data["name"],
            description=data.get("description", ""),
            target=data.get("target", "mobile"),
            goal_patterns=data.get("goal_patterns", []),
            required_variables=data.get("required_variables", []),
            steps=steps,
            success_count=data.get("success_count", 1),
            confidence=data.get("confidence", 1.0),
            source_trajectory_id=data.get("source_trajectory_id"),
            created_at=data.get("created_at", time.time()),
        )


class PolicyDistillationEngine:
    """
    Extracts, parameterizes, stores, and executes reusable skills from successful trajectories.
    """

    def __init__(self, storage_file: str = "data/skills/distilled_skills.json"):
        self.storage_file = storage_file
        self._lock = threading.RLock()
        self._skills: dict[str, DistilledSkill] = {}
        self._ensure_storage()
        self._load_skills()

    def _ensure_storage(self) -> None:
        parent = os.path.dirname(self.storage_file)
        if parent and not os.path.exists(parent):
            os.makedirs(parent, exist_ok=True)

    def _load_skills(self) -> None:
        with self._lock:
            if not os.path.exists(self.storage_file):
                return
            try:
                with open(self.storage_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    for item in data:
                        skill = DistilledSkill.from_dict(item)
                        self._skills[skill.skill_id] = skill
                logger.info("PolicyDistillationEngine: loaded %d skills from %s", len(self._skills), self.storage_file)
            except Exception as e:
                logger.error("PolicyDistillationEngine: error loading skills: %s", e)

    def _save_skills(self) -> None:
        with self._lock:
            try:
                temp_file = self.storage_file + ".tmp"
                with open(temp_file, "w", encoding="utf-8") as f:
                    json.dump([s.to_dict() for s in self._skills.values()], f, indent=2, ensure_ascii=False)
                os.replace(temp_file, self.storage_file)
            except Exception as e:
                logger.error("PolicyDistillationEngine: error saving skills: %s", e)

    def distill_trajectory(
        self,
        trajectory: ActionTrajectory,
        skill_name: str,
        description: str = "",
        variable_mappings: Optional[dict[str, str]] = None,
        goal_patterns: Optional[list[str]] = None,
    ) -> Optional[DistilledSkill]:
        """
        Distill an ActionTrajectory into a parameterized DistilledSkill.

        Args:
            trajectory: The recorded execution trajectory.
            skill_name: Short human-readable identifier (e.g. "android_settings_search").
            description: Description of the skill.
            variable_mappings: Map of concrete value -> parameter name, e.g. {"Display": "query"}.
            goal_patterns: List of regex patterns for goal matching.
        """
        if not trajectory.steps:
            logger.warning("PolicyDistillationEngine: cannot distill empty trajectory %s", trajectory.trajectory_id)
            return None

        mappings = dict(variable_mappings or {})
        required_vars = list(set(mappings.values()))

        # Auto-detect patterns if not explicitly provided
        if not goal_patterns:
            # Create regex pattern from goal
            # e.g. "Search Display settings" -> r"(?i)search\s+(?P<query>.+)\s+settings"
            pattern = re.escape(trajectory.goal)
            for val, param in mappings.items():
                escaped_val = re.escape(val)
                pattern = pattern.replace(escaped_val, rf"(?P<{param}>.+)")
            goal_patterns = [rf"(?i)^{pattern}$", rf"(?i){pattern}"]

        distilled_steps: list[DistilledStep] = []

        for step in trajectory.steps:
            # Skip stagnant / zero-reward non-mutating steps
            if step.outcome == "STAGNANT":
                continue

            act = step.action

            def _parameterize_str(s: Optional[str]) -> Optional[str]:
                if not s:
                    return s
                result = s
                for val, param in mappings.items():
                    if val.lower() in result.lower():
                        # Case-insensitive replace
                        pattern = re.compile(re.escape(val), re.IGNORECASE)
                        result = pattern.sub(f"{{{param}}}", result)
                return result

            # Process sub-actions if compound
            distilled_sub_actions = []
            if act.sub_actions:
                for sa in act.sub_actions:
                    distilled_sub_actions.append(
                        DistilledStep(
                            action_type=sa.action_type,
                            target_role=getattr(sa, "target_role", None),
                            target_text_pattern=_parameterize_str(sa.target_text),
                            input_value_pattern=_parameterize_str(sa.input_value),
                            coordinates=sa.coordinates,
                            tool_args=dict(sa.tool_args),
                        )
                    )

            distilled_step = DistilledStep(
                action_type=act.action_type,
                target_role=getattr(act, "target_role", None),
                target_text_pattern=_parameterize_str(act.target_text),
                input_value_pattern=_parameterize_str(act.input_value),
                coordinates=act.coordinates,
                tool_args=dict(act.tool_args),
                sub_actions=distilled_sub_actions,
            )
            distilled_steps.append(distilled_step)

        if not distilled_steps:
            logger.warning("PolicyDistillationEngine: no active steps remained after filtering.")
            return None

        skill_id = f"skill_{int(time.time())}_{re.sub(r'[^a-zA-Z0-9_]', '', skill_name).lower()}"
        skill = DistilledSkill(
            skill_id=skill_id,
            name=skill_name,
            description=description or f"Distilled macro reflex from trajectory {trajectory.trajectory_id}",
            target=trajectory.target,
            goal_patterns=goal_patterns,
            required_variables=required_vars,
            steps=distilled_steps,
            success_count=1,
            confidence=1.0,
            source_trajectory_id=trajectory.trajectory_id,
        )

        self.save_skill(skill)
        logger.info("PolicyDistillationEngine: successfully distilled skill '%s' (%d steps)", skill.name, len(distilled_steps))
        return skill

    def save_skill(self, skill: DistilledSkill) -> None:
        """Persist a skill to storage."""
        with self._lock:
            # Check if skill with same name exists; if so, update success_count
            existing = next((s for s in self._skills.values() if s.name == skill.name), None)
            if existing:
                existing.success_count += 1
                existing.steps = skill.steps
                existing.goal_patterns = list(set(existing.goal_patterns + skill.goal_patterns))
                existing.required_variables = list(set(existing.required_variables + skill.required_variables))
                existing.confidence = min(1.0, existing.confidence + 0.05)
            else:
                self._skills[skill.skill_id] = skill
            self._save_skills()

    def list_skills(self) -> list[DistilledSkill]:
        """Return all available distilled skills."""
        with self._lock:
            return list(self._skills.values())

    def match_skill(
        self,
        goal: str,
        state: Optional[SemanticUIState] = None,
    ) -> Optional[tuple[DistilledSkill, dict[str, str]]]:
        """
        Find a matching skill for the given goal and optional UI state.
        Returns (skill, extracted_variables) or None.
        """
        with self._lock:
            for skill in self._skills.values():
                if state and state.target != skill.target and skill.target != "cross_device":
                    continue

                for pattern_str in skill.goal_patterns:
                    try:
                        match = re.search(pattern_str, goal, re.IGNORECASE)
                        if match:
                            extracted = match.groupdict()
                            # Verify all required variables are extracted
                            if all(v in extracted for v in skill.required_variables):
                                return skill, extracted
                    except re.error:
                        continue

            return None

    def instantiate_skill(
        self,
        skill: DistilledSkill,
        variables: dict[str, str],
    ) -> list[ActionStep]:
        """
        Expand a DistilledSkill into concrete ActionStep instances.
        """
        concrete_steps: list[ActionStep] = []

        def _substitute(s: Optional[str]) -> Optional[str]:
            if not s:
                return s
            res = s
            for k, v in variables.items():
                res = res.replace(f"{{{k}}}", str(v))
            return res

        for step in skill.steps:
            sub_actions = []
            for sa in step.sub_actions:
                sub_actions.append(
                    ActionStep(
                        action_type=sa.action_type,
                        target_role=sa.target_role,
                        target_text=_substitute(sa.target_text_pattern),
                        input_value=_substitute(sa.input_value_pattern),
                        coordinates=sa.coordinates,
                        tool_args=dict(sa.tool_args),
                    )
                )

            concrete_steps.append(
                ActionStep(
                    action_type=step.action_type,
                    target_role=step.target_role,
                    target_text=_substitute(step.target_text_pattern),
                    input_value=_substitute(step.input_value_pattern),
                    coordinates=step.coordinates,
                    tool_args=dict(step.tool_args),
                    sub_actions=sub_actions,
                )
            )

        return concrete_steps
