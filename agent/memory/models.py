"""
Data models for Semantic UI State, Trajectories, and Episodic UI Memory.

Phase 6A: Episodic State Memory & Embedding Pipeline.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class SemanticUIElement:
    """A semantic representation of an interactive or significant UI element."""

    id: str
    role: str  # button, text_field, toggle, checkbox, tab, heading, list_item, etc.
    text: str
    bounds: tuple[int, int, int, int]  # normalized [0, 1000]: (left, top, right, bottom)
    center: tuple[int, int]  # normalized [0, 1000]: (x, y)
    is_interactive: bool = True
    is_focused: bool = False
    is_checked: Optional[bool] = None
    is_password: bool = False
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "role": self.role,
            "text": self.text,
            "bounds": list(self.bounds),
            "center": list(self.center),
            "is_interactive": self.is_interactive,
            "is_focused": self.is_focused,
            "is_checked": self.is_checked,
            "is_password": self.is_password,
            "confidence": self.confidence,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SemanticUIElement:
        return cls(
            id=str(data.get("id", "")),
            role=str(data.get("role", "element")),
            text=str(data.get("text", "")),
            bounds=tuple(data.get("bounds", [0, 0, 0, 0])),  # type: ignore
            center=tuple(data.get("center", [0, 0])),  # type: ignore
            is_interactive=bool(data.get("is_interactive", True)),
            is_focused=bool(data.get("is_focused", False)),
            is_checked=data.get("is_checked"),
            is_password=bool(data.get("is_password", False)),
            confidence=float(data.get("confidence", 1.0)),
        )

    def to_compact_line(self) -> str:
        """Render a single concise line for LLM context windows."""
        state_tags = []
        if self.is_checked is True:
            state_tags.append("[ON]")
        elif self.is_checked is False:
            state_tags.append("[OFF]")
        if self.is_focused:
            state_tags.append("[FOCUSED]")
        if self.is_password:
            state_tags.append("[PASSWORD]")

        tag_str = f" {' '.join(state_tags)}" if state_tags else ""
        text_disp = f'"{self.text}"' if self.text else "<no-text>"
        return f"- {self.role} {text_disp}{tag_str} @ [{self.center[0]}, {self.center[1]}]"


@dataclass
class SemanticUIState:
    """Dense semantic summary and element index of a screen state."""

    state_id: str = field(default_factory=lambda: f"state_{uuid.uuid4().hex[:12]}")
    target: str = "desktop"  # "desktop" | "mobile"
    app_identity: str = ""  # package name (com.android.settings) or window title (Notepad)
    activity_or_window: str = ""
    summary: str = ""
    elements: list[SemanticUIElement] = field(default_factory=list)
    key_actions: list[str] = field(default_factory=list)
    dense_hash: str = ""
    raw_text_summary: str = ""
    timestamp: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.dense_hash:
            self.dense_hash = self.compute_dense_hash()
        if not self.raw_text_summary:
            self.raw_text_summary = self._build_raw_text_summary()

    def compute_dense_hash(self) -> str:
        """Compute an invariant semantic fingerprint of the screen."""
        items = [
            self.target,
            self.app_identity,
            self.activity_or_window,
        ]
        # Include sorted skeleton of interactive elements (role, text, approx center)
        for el in sorted(self.elements, key=lambda e: (e.center[1] // 50, e.center[0] // 50, e.text)):
            if el.is_interactive or el.text:
                # Quantize coordinates to 5% (50 units) to absorb micro-animation jitter
                qx = (el.center[0] // 50) * 50
                qy = (el.center[1] // 50) * 50
                items.append(f"{el.role}:{el.text[:30]}:{qx}:{qy}")
        return hashlib.sha256("|".join(items).encode("utf-8")).hexdigest()[:16]

    def _build_raw_text_summary(self) -> str:
        """Extract all prominent visible texts into a searchable string."""
        tokens = []
        if self.app_identity:
            tokens.append(self.app_identity)
        if self.summary:
            tokens.append(self.summary)
        for el in self.elements:
            if el.text and el.text not in tokens:
                tokens.append(el.text)
        return " | ".join(tokens)

    def to_prompt_context(self, max_elements: int = 35) -> str:
        """
        Compress into dense structured Markdown suitable for LLM prompt context.
        Provides massive token reduction vs. verbose raw accessibility trees.
        """
        lines = [
            f"[SCREEN: {self.target.upper()} • {self.app_identity or 'Unknown App'}]",
        ]
        if self.activity_or_window:
            lines.append(f"View: {self.activity_or_window}")
        if self.summary:
            lines.append(f"Summary: {self.summary}")
        if self.key_actions:
            lines.append(f"Affordances: {', '.join(self.key_actions)}")

        lines.append("Key Elements:")
        # Prioritize interactive elements, then focused, then informative
        sorted_elements = sorted(
            self.elements,
            key=lambda e: (
                not e.is_focused,
                not e.is_interactive,
                e.center[1],
            ),
        )

        rendered = 0
        for el in sorted_elements:
            if rendered >= max_elements:
                lines.append(f"... (+ {len(self.elements) - rendered} more elements)")
                break
            lines.append(el.to_compact_line())
            rendered += 1

        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "state_id": self.state_id,
            "target": self.target,
            "app_identity": self.app_identity,
            "activity_or_window": self.activity_or_window,
            "summary": self.summary,
            "elements": [e.to_dict() for e in self.elements],
            "key_actions": list(self.key_actions),
            "dense_hash": self.dense_hash,
            "raw_text_summary": self.raw_text_summary,
            "timestamp": self.timestamp,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SemanticUIState:
        elements = [SemanticUIElement.from_dict(e) for e in data.get("elements", [])]
        return cls(
            state_id=str(data.get("state_id", f"state_{uuid.uuid4().hex[:12]}")),
            target=str(data.get("target", "desktop")),
            app_identity=str(data.get("app_identity", "")),
            activity_or_window=str(data.get("activity_or_window", "")),
            summary=str(data.get("summary", "")),
            elements=elements,
            key_actions=list(data.get("key_actions", [])),
            dense_hash=str(data.get("dense_hash", "")),
            raw_text_summary=str(data.get("raw_text_summary", "")),
            timestamp=float(data.get("timestamp", time.time())),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass
class ActionStep:
    """An atomic action executed by the agent on a screen."""

    step_index: int = 0
    action_type: str = "click"  # click, type, swipe, key, wait, back, switch_target
    target_id: Optional[str] = None
    target_role: Optional[str] = None
    target_text: Optional[str] = None
    coordinates: Optional[tuple[int, int]] = None
    input_value: Optional[str] = None
    tool_name: str = ""
    tool_args: dict[str, Any] = field(default_factory=dict)
    sub_actions: list[ActionStep] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_index": self.step_index,
            "action_type": self.action_type,
            "target_id": self.target_id,
            "target_role": self.target_role,
            "target_text": self.target_text,
            "coordinates": list(self.coordinates) if self.coordinates else None,
            "input_value": self.input_value,
            "tool_name": self.tool_name,
            "tool_args": dict(self.tool_args),
            "sub_actions": [sa.to_dict() for sa in self.sub_actions],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ActionStep:
        coords = data.get("coordinates")
        coords_tuple = tuple(coords) if coords else None  # type: ignore
        sub_actions_raw = data.get("sub_actions", [])
        sub_actions = [cls.from_dict(sa) for sa in sub_actions_raw if isinstance(sa, dict)]
        return cls(
            step_index=int(data.get("step_index", 0)),
            action_type=str(data.get("action_type", "click")),
            target_id=data.get("target_id"),
            target_role=data.get("target_role"),
            target_text=data.get("target_text"),
            coordinates=coords_tuple,
            input_value=data.get("input_value"),
            tool_name=str(data.get("tool_name", "")),
            tool_args=dict(data.get("tool_args", {})),
            sub_actions=sub_actions,
        )


@dataclass
class TrajectoryStep:
    """A transition record: State_N -> Action_N -> State_N+1 with Reward/Outcome."""

    step_id: str = field(default_factory=lambda: f"step_{uuid.uuid4().hex[:10]}")
    state_before: SemanticUIState = field(default_factory=SemanticUIState)
    action: ActionStep = field(default_factory=lambda: ActionStep(step_index=0, action_type="none"))
    state_after: Optional[SemanticUIState] = None
    outcome: str = "UNKNOWN"  # SUCCESS, FAILED, CIRCUIT_BROKEN, USER_ABORTED, UNKNOWN
    semantic_delta: float = 0.0
    reward: float = 0.0
    notes: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "step_id": self.step_id,
            "state_before": self.state_before.to_dict(),
            "action": self.action.to_dict(),
            "state_after": self.state_after.to_dict() if self.state_after else None,
            "outcome": self.outcome,
            "semantic_delta": self.semantic_delta,
            "reward": self.reward,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TrajectoryStep:
        state_before = SemanticUIState.from_dict(data.get("state_before", {}))
        action = ActionStep.from_dict(data.get("action", {}))
        state_after_raw = data.get("state_after")
        state_after = SemanticUIState.from_dict(state_after_raw) if state_after_raw else None
        return cls(
            step_id=str(data.get("step_id", f"step_{uuid.uuid4().hex[:10]}")),
            state_before=state_before,
            action=action,
            state_after=state_after,
            outcome=str(data.get("outcome", "UNKNOWN")),
            semantic_delta=float(data.get("semantic_delta", 0.0)),
            reward=float(data.get("reward", 0.0)),
            notes=data.get("notes"),
        )


@dataclass
class ActionTrajectory:
    """The black-box execution recording of a multi-step user goal."""

    trajectory_id: str = field(default_factory=lambda: f"traj_{uuid.uuid4().hex[:12]}")
    goal: str = ""
    target: str = "desktop"  # desktop | mobile | hybrid
    steps: list[TrajectoryStep] = field(default_factory=list)
    status: str = "IN_PROGRESS"  # IN_PROGRESS, COMPLETED, FAILED, PAUSED
    created_at: float = field(default_factory=time.time)
    completed_at: Optional[float] = None
    total_reward: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_step(
        self,
        state_before: SemanticUIState,
        action: ActionStep,
        state_after: Optional[SemanticUIState] = None,
        outcome: str = "SUCCESS",
        reward: float = 0.0,
        notes: Optional[str] = None,
    ) -> TrajectoryStep:
        # Calculate semantic delta if both states exist
        delta = 0.0
        if state_after:
            delta = 0.0 if state_before.dense_hash == state_after.dense_hash else 1.0

        step = TrajectoryStep(
            state_before=state_before,
            action=action,
            state_after=state_after,
            outcome=outcome,
            semantic_delta=delta,
            reward=reward,
            notes=notes,
        )
        self.steps.append(step)
        self.total_reward += reward
        return step

    def to_dict(self) -> dict[str, Any]:
        return {
            "trajectory_id": self.trajectory_id,
            "goal": self.goal,
            "target": self.target,
            "steps": [s.to_dict() for s in self.steps],
            "status": self.status,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "total_reward": self.total_reward,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ActionTrajectory:
        steps = [TrajectoryStep.from_dict(s) for s in data.get("steps", [])]
        return cls(
            trajectory_id=str(data.get("trajectory_id", f"traj_{uuid.uuid4().hex[:12]}")),
            goal=str(data.get("goal", "")),
            target=str(data.get("target", "desktop")),
            steps=steps,
            status=str(data.get("status", "IN_PROGRESS")),
            created_at=float(data.get("created_at", time.time())),
            completed_at=data.get("completed_at"),
            total_reward=float(data.get("total_reward", 0.0)),
            metadata=dict(data.get("metadata", {})),
        )
