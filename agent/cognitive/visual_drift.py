"""
Real-Time Visual Self-Healing & Drift Correction Engine.

Detects and auto-corrects micro-spatial UI drift (caused by dynamic layout reflows,
animations, keyboard dismissals, or scrolling) before input dispatch, preventing
missed clicks and interaction failures.

Phase 11: Unified Autonomous Cognitive Orchestration (Pillar 2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image

from agent.cognitive.visual_grounding import (
    ContourAffordanceDetector,
    PerceptualSignatureMatcher,
    VisualContour,
)
from core.logger import logger

try:
    import vision_rs as _rust_vision
except ImportError:
    _rust_vision = None


@dataclass
class DriftCorrectionResult:
    """Telemetry and outcome of a visual drift correction attempt."""

    original_x: int
    original_y: int
    corrected_x: int
    corrected_y: int
    drift_x: int
    drift_y: int
    confidence: float
    is_drift_detected: bool
    is_corrected: bool
    matched_label: Optional[str] = None
    search_radius: int = 80
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "original_coordinates": [self.original_x, self.original_y],
            "corrected_coordinates": [self.corrected_x, self.corrected_y],
            "drift_offset": [self.drift_x, self.drift_y],
            "confidence": round(self.confidence, 4),
            "is_drift_detected": self.is_drift_detected,
            "is_corrected": self.is_corrected,
            "matched_label": self.matched_label,
            "search_radius": self.search_radius,
            "details": dict(self.details),
        }


class VisualDriftCorrector:
    """
    Performs localized perceptual template matching and contour affordance correlation
    around expected target coordinates to correct spatial drift dynamically.
    """

    def __init__(
        self,
        confidence_threshold: float = 0.75,
        default_radius: int = 80,
    ) -> None:
        self.confidence_threshold = confidence_threshold
        self.default_radius = default_radius
        self.detector = ContourAffordanceDetector()
        self.matcher = PerceptualSignatureMatcher()

    def calculate_adaptive_radius(
        self,
        element_width: Optional[int] = None,
        viewport_width: int = 1000,
    ) -> int:
        """
        Argon Recommendation 2: Dynamic radius scaling:
        R = max(60, min(120, int(element_width * 0.75)))
        """
        if _rust_vision is not None and hasattr(_rust_vision, "calculate_adaptive_radius"):
            return _rust_vision.calculate_adaptive_radius(element_width, self.default_radius)
        if element_width and element_width > 0:
            # Scale proportionally to element dimension
            scaled = int(element_width * 0.75)
            return max(60, min(120, scaled))
        return self.default_radius

    def correct_drift(
        self,
        image: Image.Image,
        target_x: int,
        target_y: int,
        expected_width: Optional[int] = None,
        expected_height: Optional[int] = None,
        expected_signature: Optional[str] = None,
        expected_label: Optional[str] = None,
        is_normalized: bool = True,
    ) -> DriftCorrectionResult:
        """
        Scan a local ROI around (target_x, target_y), detect affordances, and
        calculate spatial drift correction vector (dx, dy).
        """
        w_img, h_img = image.size

        # Convert target coordinates to physical pixels if normalized [0, 1000]
        if is_normalized:
            phys_x = int(target_x * w_img / 1000.0)
            phys_y = int(target_y * h_img / 1000.0)
            phys_expected_w = (
                int(expected_width * w_img / 1000.0) if expected_width else 60
            )
            phys_expected_h = (
                int(expected_height * h_img / 1000.0) if expected_height else 40
            )
        else:
            phys_x = target_x
            phys_y = target_y
            phys_expected_w = expected_width or 60
            phys_expected_h = expected_height or 40

        radius = self.calculate_adaptive_radius(phys_expected_w, viewport_width=w_img)

        # 1. Compute ROI bounding box
        roi_x1 = max(0, phys_x - radius)
        roi_y1 = max(0, phys_y - radius)
        roi_x2 = min(w_img, phys_x + radius)
        roi_y2 = min(h_img, phys_y + radius)

        if roi_x2 <= roi_x1 or roi_y2 <= roi_y1:
            return DriftCorrectionResult(
                original_x=target_x,
                original_y=target_y,
                corrected_x=target_x,
                corrected_y=target_y,
                drift_x=0,
                drift_y=0,
                confidence=0.0,
                is_drift_detected=False,
                is_corrected=False,
                details={"reason": "Invalid ROI bounds"},
            )

        # 2. Crop local search patch
        roi_crop = image.crop((roi_x1, roi_y1, roi_x2, roi_y2))

        # 3. Detect candidate contours in the local patch
        local_contours = self.detector.detect_contours(roi_crop)
        crop_w, crop_h = roi_crop.size

        if not local_contours:
            # Fallback: check if the center pixel patch itself has a matching perceptual signature
            crop_patch = image.crop(
                (
                    max(0, phys_x - phys_expected_w // 2),
                    max(0, phys_y - phys_expected_h // 2),
                    min(w_img, phys_x + phys_expected_w // 2),
                    min(h_img, phys_y + phys_expected_h // 2),
                )
            )
            sig = self.matcher.compute_phash(crop_patch)
            if expected_signature and self.matcher.hamming_distance(sig, expected_signature) <= 10:
                return DriftCorrectionResult(
                    original_x=target_x,
                    original_y=target_y,
                    corrected_x=target_x,
                    corrected_y=target_y,
                    drift_x=0,
                    drift_y=0,
                    confidence=1.0,
                    is_drift_detected=False,
                    is_corrected=False,
                    matched_label=expected_label or "stationary_target",
                    search_radius=radius,
                )

            return DriftCorrectionResult(
                original_x=target_x,
                original_y=target_y,
                corrected_x=target_x,
                corrected_y=target_y,
                drift_x=0,
                drift_y=0,
                confidence=0.0,
                is_drift_detected=False,
                is_corrected=False,
                search_radius=radius,
                details={"reason": "No local affordances detected in ROI"},
            )

        # 4. Score each local contour against the expected element
        best_candidate: Optional[VisualContour] = None
        best_score = 0.0
        best_dist = float("inf")
        best_abs_center = (phys_x, phys_y)

        # Expected bounding box in parent coordinates
        exp_box = (
            phys_y - phys_expected_h // 2,
            phys_x - phys_expected_w // 2,
            phys_y + phys_expected_h // 2,
            phys_x + phys_expected_w // 2,
        )
        exp_aspect = (
            float(phys_expected_w) / max(1, phys_expected_h)
            if phys_expected_h
            else 1.0
        )

        for contour in local_contours:
            # Map contour coordinates from roi_crop space back to full image coordinate space
            norm_l, norm_t, norm_r, norm_b = contour.bounds
            abs_xmin = roi_x1 + int(norm_l * crop_w / 1000.0)
            abs_ymin = roi_y1 + int(norm_t * crop_h / 1000.0)
            abs_xmax = roi_x1 + int(norm_r * crop_w / 1000.0)
            abs_ymax = roi_y1 + int(norm_b * crop_h / 1000.0)
            abs_cx = (abs_xmin + abs_xmax) // 2
            abs_cy = (abs_ymin + abs_ymax) // 2

            cand_w = abs_xmax - abs_xmin
            cand_h = abs_ymax - abs_ymin
            cand_aspect = contour.aspect_ratio

            if _rust_vision is not None and hasattr(_rust_vision, "compute_drift_score"):
                hamm = None
                if expected_signature:
                    cand_crop = image.crop((abs_xmin, abs_ymin, abs_xmax, abs_ymax))
                    cand_sig = self.matcher.compute_phash(cand_crop)
                    hamm = self.matcher.hamming_distance(cand_sig, expected_signature)
                score, dist = _rust_vision.compute_drift_score(
                    abs_cx, abs_cy, phys_x, phys_y, radius,
                    cand_w, cand_h, phys_expected_w, phys_expected_h,
                    cand_aspect, exp_aspect, hamm,
                )
            else:
                # Euclidean distance from expected center (used for proximity and tie-breaking)
                dist = math.hypot(abs_cx - phys_x, abs_cy - phys_y)
                proximity_score = max(0.0, 1.0 - (dist / max(1.0, float(radius))))

                # Size similarity (width & height matching)
                w_diff = abs(cand_w - phys_expected_w) / max(1.0, float(max(cand_w, phys_expected_w)))
                h_diff = abs(cand_h - phys_expected_h) / max(1.0, float(max(cand_h, phys_expected_h)))
                size_score = max(0.0, 1.0 - 0.5 * (w_diff + h_diff))

                # Aspect ratio similarity
                aspect_diff = abs(cand_aspect - exp_aspect) / max(1.0, float(exp_aspect))
                aspect_score = max(0.0, 1.0 - aspect_diff)

                # Compute composite score
                if expected_signature:
                    cand_crop = image.crop((abs_xmin, abs_ymin, abs_xmax, abs_ymax))
                    cand_sig = self.matcher.compute_phash(cand_crop)
                    hamm = self.matcher.hamming_distance(cand_sig, expected_signature)
                    phash_score = max(0.0, 1.0 - (hamm / 64.0))
                    score = (
                        0.30 * proximity_score
                        + 0.30 * phash_score
                        + 0.20 * size_score
                        + 0.20 * aspect_score
                    )
                else:
                    score = (
                        0.40 * proximity_score
                        + 0.30 * size_score
                        + 0.30 * aspect_score
                    )

            # Tie-breaking logic per Argon Recommendation 2
            if score > best_score or (abs(score - best_score) < 0.05 and dist < best_dist):
                best_score = score
                best_candidate = contour
                best_dist = dist
                best_abs_center = (abs_cx, abs_cy)

        # 5. Evaluate if score meets the confidence threshold
        is_confident = best_score >= self.confidence_threshold
        phys_corr_x, phys_corr_y = best_abs_center
        phys_drift_x = phys_corr_x - phys_x
        phys_drift_y = phys_corr_y - phys_y

        # Convert back to normalized coordinates if requested
        if is_normalized:
            norm_corr_x = int(phys_corr_x * 1000.0 / w_img)
            norm_corr_y = int(phys_corr_y * 1000.0 / h_img)
            norm_drift_x = norm_corr_x - target_x
            norm_drift_y = norm_corr_y - target_y
            final_corr_x = norm_corr_x if is_confident else target_x
            final_corr_y = norm_corr_y if is_confident else target_y
            final_drift_x = norm_drift_x if is_confident else 0
            final_drift_y = norm_drift_y if is_confident else 0
        else:
            final_corr_x = phys_corr_x if is_confident else target_x
            final_corr_y = phys_corr_y if is_confident else target_y
            final_drift_x = phys_drift_x if is_confident else 0
            final_drift_y = phys_drift_y if is_confident else 0

        # Enforce minimum drift threshold (3 pixels) to prevent sub-pixel quantization jitter
        drift_dist = math.hypot(final_drift_x, final_drift_y)
        drift_detected = drift_dist >= 3.0

        if not drift_detected:
            final_corr_x = target_x
            final_corr_y = target_y
            final_drift_x = 0
            final_drift_y = 0

        return DriftCorrectionResult(
            original_x=target_x,
            original_y=target_y,
            corrected_x=final_corr_x,
            corrected_y=final_corr_y,
            drift_x=final_drift_x,
            drift_y=final_drift_y,
            confidence=best_score,
            is_drift_detected=drift_detected,
            is_corrected=is_confident and drift_detected,
            matched_label=expected_label or (best_candidate.label if best_candidate else None),
            search_radius=radius,
            details={
                "best_score": round(best_score, 4),
                "euclidean_distance": round(best_dist, 2),
                "adaptive_radius": radius,
            },
        )

    def _compute_iou(
        self, box_a: Tuple[int, int, int, int], box_b: Tuple[int, int, int, int]
    ) -> float:
        """Compute Intersection-over-Union between two boxes [ymin, xmin, ymax, xmax]."""
        y_top = max(box_a[0], box_b[0])
        x_left = max(box_a[1], box_b[1])
        y_bottom = min(box_a[2], box_b[2])
        x_right = min(box_a[3], box_b[3])

        if y_bottom <= y_top or x_right <= x_left:
            return 0.0

        inter_area = (y_bottom - y_top) * (x_right - x_left)
        area_a = (box_a[2] - box_a[0]) * (box_a[3] - box_a[1])
        area_b = (box_b[2] - box_b[0]) * (box_b[3] - box_b[1])
        union_area = float(area_a + area_b - inter_area)

        if union_area <= 0:
            return 0.0
        return inter_area / union_area
