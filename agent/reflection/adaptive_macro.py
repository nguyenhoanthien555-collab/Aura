"""
AURA Adaptive Self-Healing Visual Macro Engine
Phase 16: Project "Omni-Mesh"

Combines pure-vision segmentation with macro replay and dynamic action patching.
When macro steps execute on shifted UI layouts or across different DPIs,
this engine dynamically calculates multi-factor visual scores (Euclidean distance,
affordance role match, and Argon luminance contrast ratio) to re-anchor targets
and synthesize in-flight repair patches without halting execution.
"""

from __future__ import annotations

import math
import time
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image

from agent.cognitive.visual_segmentation import (
    VisualSegmentationEngine,
    VisualAffordance,
    UIElementRole,
)
from agent.reflection.healer import (
    AutonomousSelfHealer,
    DynamicActionPatch,
)
from agent.reflection.macro_recorder import (
    WorkflowMacroRecorder,
    MacroReplayEngine,
    WorkflowMacro,
)

try:
    import vision_rs as _rust_vision
except ImportError:
    _rust_vision = None

logger = logging.getLogger("AuraAdaptiveMacroEngine")


@dataclass
class AdaptiveReplayResult:
    macro_id: str
    total_steps: int
    executed_steps: int
    healed_steps_count: int
    patches_synthesized: List[str] = field(default_factory=list)
    reanchored_steps: List[Dict[str, Any]] = field(default_factory=list)
    status: str = "COMPLETED"


class AdaptiveMacroEngine:
    """
    Executes parameterized macros with real-time visual grounding and adaptive self-healing.
    """

    def __init__(
        self,
        recorder: WorkflowMacroRecorder,
        healer: Optional[AutonomousSelfHealer] = None,
        segmentation_engine: Optional[VisualSegmentationEngine] = None,
        search_radius_px: float = 160.0,
    ):
        self.recorder = recorder
        self.replay_engine = MacroReplayEngine(recorder)
        self.healer = healer or AutonomousSelfHealer()
        self.segmentation_engine = segmentation_engine or VisualSegmentationEngine()
        self.search_radius_px = search_radius_px

    def execute_adaptive_macro(
        self,
        macro_id: str,
        runtime_params: Dict[str, Any],
        current_frame: Optional[Image.Image] = None,
        action_executor_callback: Optional[Any] = None,
    ) -> AdaptiveReplayResult:
        """
        Instantiates macro steps and validates them against the current visual frame.
        If a target locator has shifted or drifted, synthesizes an in-flight repair patch.
        """
        steps = self.replay_engine.instantiate(macro_id=macro_id, runtime_params=runtime_params)
        macro = self.recorder.macros.get(macro_id)
        app_id = macro.target_app if macro else "general"

        healed_count = 0
        patches: List[str] = []
        reanchored: List[Dict[str, Any]] = []

        # If a live visual frame is provided, segment it for affordance matching
        affordances: List[VisualAffordance] = []
        if current_frame:
            affordances = self.segmentation_engine.segment_frame(current_frame)

        for step in steps:
            args = step.get("arguments", {})
            orig_coords = args.get("coordinates")
            action_name = step.get("action_name", "tap")
            target_loc = step.get("target_locator", "")

            # 1. Check if a pre-existing dynamic patch exists
            existing_repaired = self.healer.apply_patch(app_id=app_id, locator=target_loc)
            if existing_repaired and existing_repaired.startswith("coords:"):
                try:
                    c_str = existing_repaired.replace("coords:", "")
                    px, py = map(int, c_str.split(","))
                    args["coordinates"] = [px, py]
                    step["repaired"] = True
                    healed_count += 1
                except Exception:
                    pass

            # 2. In-flight visual re-anchoring if affordances exist and target has coordinates
            elif orig_coords and affordances:
                target_x, target_y = orig_coords[0], orig_coords[1]
                best_aff, score = self._find_best_affordance(
                    target_x=target_x,
                    target_y=target_y,
                    action_name=action_name,
                    affordances=affordances,
                )

                if best_aff:
                    # Check if drift exceeds tolerance
                    phys = best_aff.bbox_physical
                    aff_cx = (phys[0] + phys[2]) // 2
                    aff_cy = (phys[1] + phys[3]) // 2
                    drift_dist = math.hypot(aff_cx - target_x, aff_cy - target_y)

                    if drift_dist > 15.0:  # Noticeable layout shift
                        logger.info(f"Visual drift detected ({drift_dist:.1f}px) for step '{step['step_index']}'. Re-anchoring to ({aff_cx}, {aff_cy})")
                        args["coordinates"] = [aff_cx, aff_cy]
                        
                        # Synthesize in-flight patch
                        patch = self.healer.synthesize_patch(
                            app_id=app_id,
                            broken_locator=target_loc or f"coords:{target_x},{target_y}",
                            surrogate_element={"center_coord": [aff_cx, aff_cy], "text": str(args.get("target", ""))},
                            strategy="PURE_VISION_ADAPTIVE_REANCHOR",
                            confidence=round(score, 2),
                        )
                        patches.append(patch.patch_id)
                        healed_count += 1
                        reanchored.append({
                            "step_index": step["step_index"],
                            "orig_coords": [target_x, target_y],
                            "reanchored_coords": [aff_cx, aff_cy],
                            "drift_px": round(drift_dist, 1),
                            "score": round(score, 2),
                        })

            # 3. Dispatch action callback if provided
            if action_executor_callback:
                try:
                    action_executor_callback(step)
                except Exception as ex:
                    logger.error(f"Error executing step #{step['step_index']}: {ex}")

        return AdaptiveReplayResult(
            macro_id=macro_id,
            total_steps=len(steps),
            executed_steps=len(steps),
            healed_steps_count=healed_count,
            patches_synthesized=patches,
            reanchored_steps=reanchored,
            status="COMPLETED",
        )

    def _find_best_affordance(
        self,
        target_x: int,
        target_y: int,
        action_name: str,
        affordances: List[VisualAffordance],
    ) -> Tuple[Optional[VisualAffordance], float]:
        """
        Argon Multi-Factor Visual Scoring:
        Combines Euclidean distance, Affordance Role match, and Luminance Contrast Ratio.
        score = w_dist * (1.0 - norm_dist) + w_role * role_match + w_contrast * norm_contrast
        """
        best_candidate: Optional[VisualAffordance] = None
        best_score = -1.0

        w_dist = 0.50
        w_role = 0.30
        w_contrast = 0.20

        for aff in affordances:
            if not aff.is_interactive:
                continue

            phys = aff.bbox_physical
            cx = (phys[0] + phys[2]) // 2
            cy = (phys[1] + phys[3]) // 2

            # Role match factor
            role_match = 0.5
            if action_name in ("tap", "click") and aff.role in (UIElementRole.BUTTON, UIElementRole.ICON_ACTION):
                role_match = 1.0
            elif action_name in ("type", "write") and aff.role == UIElementRole.INPUT_FIELD:
                role_match = 1.0
            elif aff.role == UIElementRole.TEXT_BLOCK:
                role_match = 0.2

            if _rust_vision is not None and hasattr(_rust_vision, "compute_argon_affordance_score"):
                composite_score, dist = _rust_vision.compute_argon_affordance_score(
                    cx, cy, target_x, target_y, float(self.search_radius_px),
                    role_match, float(aff.contrast_ratio),
                )
                if composite_score < 0.0:
                    continue
            else:
                dist = math.hypot(cx - target_x, cy - target_y)
                if dist > self.search_radius_px:
                    continue

                # Normalized distance factor [0.0, 1.0]
                norm_dist = max(0.0, 1.0 - (dist / self.search_radius_px))

                # Argon Contrast Ratio factor (higher contrast is prioritized over background noise)
                norm_contrast = min(1.0, max(0.0, (aff.contrast_ratio - 1.0) / 3.0))

                composite_score = (w_dist * norm_dist) + (w_role * role_match) + (w_contrast * norm_contrast)

            if composite_score > best_score:
                best_score = composite_score
                best_candidate = aff

        return best_candidate, best_score
