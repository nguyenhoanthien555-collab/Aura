"""
AURA Trajectory Invariants & Friction Models
Phase 13: Continuous Reflection & Trajectory Learning Engine

Data models capturing execution friction, UI anomalies, and persistent
app-specific operational invariants.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional


class FrictionType(str, Enum):
    SETTLE_DELAY = "SETTLE_DELAY"
    VISUAL_DRIFT = "VISUAL_DRIFT"
    RECOVERY_LOOP = "RECOVERY_LOOP"
    PERMISSION_POPUP = "PERMISSION_POPUP"
    TOUCH_SLIP = "TOUCH_SLIP"
    FOCUS_STOLEN = "FOCUS_STOLEN"


@dataclass
class TrajectoryFrictionPoint:
    friction_id: str = field(default_factory=lambda: f"fric_{uuid.uuid4().hex[:8]}")
    friction_type: FrictionType = FrictionType.SETTLE_DELAY
    step_index: int = 0
    target_app: str = "unknown"
    element_target: str = ""
    observed_delta: float = 0.0
    suggested_fix: str = ""
    severity: str = "MEDIUM"  # LOW, MEDIUM, HIGH, CRITICAL
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["friction_type"] = self.friction_type.value
        return d


@dataclass
class AppInvariant:
    app_id: str
    recommended_settle_ms: int = 700
    requires_scrim_dismiss: bool = False
    double_click_required: bool = False
    sensitive_fields: List[str] = field(default_factory=list)
    drift_tolerance_px: float = 40.0
    sample_count: int = 1
    confidence: float = 0.85
    last_updated: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> AppInvariant:
        return cls(**data)


@dataclass
class ReflectionReport:
    report_id: str = field(default_factory=lambda: f"refl_{uuid.uuid4().hex[:8]}")
    trajectory_id: str = ""
    goal: str = ""
    total_steps: int = 0
    friction_count: int = 0
    friction_points: List[TrajectoryFrictionPoint] = field(default_factory=list)
    extracted_invariants: List[AppInvariant] = field(default_factory=list)
    optimization_recommendations: List[str] = field(default_factory=list)
    score: float = 1.0  # Quality score of trajectory execution [0.0, 1.0]
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "report_id": self.report_id,
            "trajectory_id": self.trajectory_id,
            "goal": self.goal,
            "total_steps": self.total_steps,
            "friction_count": self.friction_count,
            "friction_points": [f.to_dict() for f in self.friction_points],
            "extracted_invariants": [inv.to_dict() for inv in self.extracted_invariants],
            "optimization_recommendations": self.optimization_recommendations,
            "score": round(self.score, 3),
            "created_at": self.created_at,
        }
