"""
AURA Trajectory Reflection Engine
Phase 13: Continuous Reflection & Trajectory Learning Engine

Analyzes execution friction, UI settling latency, visual drift, and recovery
loops across completed trajectories to discover and persist app-specific invariants.
"""

from __future__ import annotations

import os
import json
import time
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from agent.reflection.invariants import (
    FrictionType,
    TrajectoryFrictionPoint,
    AppInvariant,
    ReflectionReport,
)

logger = logging.getLogger("AuraTrajectoryReflectionEngine")


class TrajectoryReflectionEngine:
    """
    Continuous reflection engine extracting operational invariants from
    execution trajectories and optimizing future planning parameters.
    """

    DEFAULT_STORE_PATH = Path("data/reflection/app_invariants.json")

    def __init__(self, store_path: Optional[Path] = None):
        self.store_path = store_path or self.DEFAULT_STORE_PATH
        self.invariants: Dict[str, AppInvariant] = {}
        self.reports_history: List[ReflectionReport] = []
        self._load_invariants()

    def _load_invariants(self) -> None:
        if not self.store_path.exists():
            return
        try:
            with open(self.store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            for app_id, inv_dict in data.items():
                self.invariants[app_id] = AppInvariant.from_dict(inv_dict)
        except Exception as e:
            logger.warning(f"Failed to load app invariants from {self.store_path}: {e}")

    def persist_invariants(self) -> None:
        try:
            self.store_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self.store_path.with_suffix(".tmp")
            out_data = {app_id: inv.to_dict() for app_id, inv in self.invariants.items()}
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(out_data, f, indent=2)
            os.replace(tmp_path, self.store_path)
        except Exception as e:
            logger.error(f"Failed to persist app invariants: {e}")

    def get_invariant(self, app_id: str) -> Optional[AppInvariant]:
        return self.invariants.get(app_id)

    def detect_friction_points(self, steps: List[Dict[str, Any]]) -> List[TrajectoryFrictionPoint]:
        """Examine step logs to detect friction events."""
        friction_points: List[TrajectoryFrictionPoint] = []

        for idx, step in enumerate(steps):
            app = step.get("target_app") or step.get("app_id", "unknown_app")
            retries = step.get("retry_count", 0)
            latency_ms = step.get("latency_ms", 0)
            settle_needed = step.get("settle_needed_ms", 0)
            drift_px = step.get("drift_px", 0.0)
            popup_detected = step.get("popup_detected", False)
            state_delta = step.get("state_delta", 1.0)

            # 1. Check recovery loop
            if retries >= 1:
                friction_points.append(
                    TrajectoryFrictionPoint(
                        friction_type=FrictionType.RECOVERY_LOOP,
                        step_index=idx,
                        target_app=app,
                        observed_delta=float(retries),
                        suggested_fix=f"Increase pre-action wait time or verify target locator for app '{app}'",
                        severity="HIGH" if retries >= 2 else "MEDIUM",
                    )
                )

            # 2. Check settle latency friction
            if settle_needed > 1000 or latency_ms > 2000:
                friction_points.append(
                    TrajectoryFrictionPoint(
                        friction_type=FrictionType.SETTLE_DELAY,
                        step_index=idx,
                        target_app=app,
                        observed_delta=float(max(settle_needed, latency_ms)),
                        suggested_fix=f"Set recommended_settle_ms to at least {max(settle_needed, 1200)}ms",
                        severity="MEDIUM",
                    )
                )

            # 3. Check visual drift
            if drift_px >= 30.0:
                friction_points.append(
                    TrajectoryFrictionPoint(
                        friction_type=FrictionType.VISUAL_DRIFT,
                        step_index=idx,
                        target_app=app,
                        observed_delta=float(drift_px),
                        suggested_fix="Expand drift re-anchoring search radius or refresh dense hash",
                        severity="HIGH" if drift_px >= 60.0 else "MEDIUM",
                    )
                )

            # 4. Check popup interruptions
            if popup_detected:
                friction_points.append(
                    TrajectoryFrictionPoint(
                        friction_type=FrictionType.PERMISSION_POPUP,
                        step_index=idx,
                        target_app=app,
                        suggested_fix="Register default popup dismissal policy for permission/dialog overlay",
                        severity="MEDIUM",
                    )
                )

            # 5. Check touch slip / stagnant action
            if state_delta < 0.05 and step.get("action_type") in {"click", "tap"}:
                friction_points.append(
                    TrajectoryFrictionPoint(
                        friction_type=FrictionType.TOUCH_SLIP,
                        step_index=idx,
                        target_app=app,
                        observed_delta=float(state_delta),
                        suggested_fix="Attempt double click or re-verify element center click coordinates",
                        severity="LOW",
                    )
                )

        return friction_points

    def extract_and_update_invariants(
        self,
        friction_points: List[TrajectoryFrictionPoint],
        steps: List[Dict[str, Any]],
    ) -> List[AppInvariant]:
        """Aggregate friction observations to update or create AppInvariant records."""
        updated_invariants: List[AppInvariant] = []
        apps_observed = set(s.get("target_app") or s.get("app_id", "unknown_app") for s in steps)

        for app_id in apps_observed:
            if not app_id or app_id == "unknown_app":
                continue

            inv = self.invariants.get(app_id) or AppInvariant(app_id=app_id)
            app_frictions = [f for f in friction_points if f.target_app == app_id]

            # Adjust settle delay based on friction
            settle_frictions = [f for f in app_frictions if f.friction_type == FrictionType.SETTLE_DELAY]
            if settle_frictions:
                max_observed = max(f.observed_delta for f in settle_frictions)
                inv.recommended_settle_ms = max(inv.recommended_settle_ms, int(max_observed * 1.2))

            # Adjust scrim/popup flags
            popup_frictions = [f for f in app_frictions if f.friction_type == FrictionType.PERMISSION_POPUP]
            if popup_frictions:
                inv.requires_scrim_dismiss = True

            # Adjust touch slips
            slip_frictions = [f for f in app_frictions if f.friction_type == FrictionType.TOUCH_SLIP]
            if len(slip_frictions) >= 2:
                inv.double_click_required = True

            # Adjust drift tolerance
            drift_frictions = [f for f in app_frictions if f.friction_type == FrictionType.VISUAL_DRIFT]
            if drift_frictions:
                max_drift = max(f.observed_delta for f in drift_frictions)
                inv.drift_tolerance_px = max(inv.drift_tolerance_px, max_drift * 1.1)

            inv.sample_count += 1
            inv.confidence = min(0.99, 0.70 + (inv.sample_count * 0.05))
            inv.last_updated = time.time()

            self.invariants[app_id] = inv
            updated_invariants.append(inv)

        self.persist_invariants()
        return updated_invariants

    def reflect_on_trajectory(
        self,
        trajectory_id: str,
        steps: List[Dict[str, Any]],
        goal: str = "",
    ) -> ReflectionReport:
        """Perform end-to-end reflection over a finished execution trajectory."""
        friction_points = self.detect_friction_points(steps)
        extracted = self.extract_and_update_invariants(friction_points, steps)

        recommendations: List[str] = []
        for inv in extracted:
            recommendations.append(
                f"For app '{inv.app_id}': apply settle_delay={inv.recommended_settle_ms}ms, "
                f"scrim_dismiss={inv.requires_scrim_dismiss}, drift_tol={inv.drift_tolerance_px:.1f}px"
            )

        # Calculate execution score: penalized by severe frictions
        penalty = sum(0.25 if f.severity in {"HIGH", "CRITICAL"} else 0.10 for f in friction_points)
        score = max(0.1, 1.0 - penalty)

        report = ReflectionReport(
            trajectory_id=trajectory_id,
            goal=goal,
            total_steps=len(steps),
            friction_count=len(friction_points),
            friction_points=friction_points,
            extracted_invariants=extracted,
            optimization_recommendations=recommendations,
            score=score,
        )
        self.reports_history.append(report)
        return report
