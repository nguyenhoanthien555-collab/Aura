"""
Zero-allocation native Computer Vision and UI Affordance Perception module.
"""
from __future__ import annotations

try:
    from ._native import (
        calculate_adaptive_radius,
        calculate_iou,
        compute_argon_affordance_score,
        compute_drift_score,
        compute_phash,
        extract_affordance_boxes,
        hamming_distance,
        nms_boxes,
    )
except ImportError:
    from _native import (
        calculate_adaptive_radius,
        calculate_iou,
        compute_argon_affordance_score,
        compute_drift_score,
        compute_phash,
        extract_affordance_boxes,
        hamming_distance,
        nms_boxes,
    )

__all__ = [
    "compute_phash",
    "hamming_distance",
    "calculate_iou",
    "nms_boxes",
    "extract_affordance_boxes",
    "calculate_adaptive_radius",
    "compute_drift_score",
    "compute_argon_affordance_score",
]
