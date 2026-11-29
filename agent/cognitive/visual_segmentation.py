"""
AURA Pure-Vision UI Semantic Segmentation Engine
Phase 15: Project "Omni-Surface"

Performs lightweight, local pure-vision segmentation directly on raw UI frames
without relying on an Accessibility Tree. Detects interactive affordances
(BUTTON, INPUT_FIELD, ICON_ACTION, TEXT_BLOCK, CARD_CONTAINER) using gradient edge
contours, contrast analysis, and heuristic aspect-ratio glyph filters.
"""

from __future__ import annotations

import math
import logging
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image

try:
    import vision_rs as _rust_vision
except ImportError:
    _rust_vision = None

logger = logging.getLogger("AuraVisualSegmentationEngine")


class UIElementRole(str, Enum):
    BUTTON = "BUTTON"
    INPUT_FIELD = "INPUT_FIELD"
    ICON_ACTION = "ICON_ACTION"
    TEXT_BLOCK = "TEXT_BLOCK"
    CARD_CONTAINER = "CARD_CONTAINER"
    UNKNOWN = "UNKNOWN"


@dataclass
class VisualAffordance:
    affordance_id: str
    role: UIElementRole
    bbox_normalized: List[int]  # [ymin, xmin, ymax, xmax] in [0, 1000]
    bbox_physical: List[int]    # [left, top, right, bottom] in screen pixels
    confidence: float = 0.90
    contrast_ratio: float = 1.0
    aspect_ratio: float = 1.0   # width / height
    is_interactive: bool = True
    suggested_action: str = "click"
    text_label: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["role"] = self.role.value
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> VisualAffordance:
        d = dict(data)
        if "role" in d:
            d["role"] = UIElementRole(d["role"])
        return cls(**d)


class VisualSegmentationEngine:
    """
    Lightweight, high-speed pure-vision segmentation engine operating
    at the EDGE_FAST tier (<80ms) using PIL image analysis.
    """

    def __init__(self, min_area_ratio: float = 0.0005, max_area_ratio: float = 0.70):
        self.min_area_ratio = min_area_ratio
        self.max_area_ratio = max_area_ratio

    def segment_frame(
        self,
        image: Image.Image,
        downsample_size: Tuple[int, int] = (640, 480),
    ) -> List[VisualAffordance]:
        """
        Segments raw image into classified UI affordances.
        """
        orig_w, orig_h = image.size
        # Fast grayscale conversion
        gray = image.convert("L")
        
        # Sample luminance grid for edge and contrast analysis
        small = gray.resize(downsample_size, Image.Resampling.BILINEAR)
        sw, sh = downsample_size

        affordances: List[VisualAffordance] = []

        if _rust_vision is not None:
            try:
                consolidated = _rust_vision.extract_affordance_boxes(
                    small.tobytes(),
                    sw,
                    sh,
                    self.min_area_ratio,
                    self.max_area_ratio,
                    0.40,
                )
            except Exception:
                consolidated = None
        else:
            consolidated = None

        if consolidated is None:
            pixels = list(small.getdata())
            visited = bytearray(sw * sh)

            # 1. Edge gradient thresholding (Sobel approximation)
            gradient_map = bytearray(sw * sh)
            for y in range(1, sh - 1):
                row_curr = y * sw
                row_prev = (y - 1) * sw
                row_next = (y + 1) * sw
                for x in range(1, sw - 1):
                    gx = abs(pixels[row_curr + x + 1] - pixels[row_curr + x - 1])
                    gy = abs(pixels[row_next + x] - pixels[row_prev + x])
                    grad = min(255, gx + gy)
                    if grad > 35:
                        gradient_map[row_curr + x] = 255

            # 2. Connected Component Bounding Box Detection
            rectangles: List[Tuple[int, int, int, int]] = []  # [xmin, ymin, xmax, ymax]
            for y in range(2, sh - 2, 3):
                for x in range(2, sw - 2, 3):
                    idx = y * sw + x
                    if gradient_map[idx] == 255 and not visited[idx]:
                        # Quick flood fill / bounding scan
                        min_x, max_x = x, x
                        min_y, max_y = y, y
                        q = [(x, y)]
                        visited[idx] = 1
                        pixel_count = 0

                        while q and pixel_count < 1200:
                            cx, cy = q.pop()
                            pixel_count += 1
                            if cx < min_x: min_x = cx
                            if cx > max_x: max_x = cx
                            if cy < min_y: min_y = cy
                            if cy > max_y: max_y = cy

                            for nx, ny in ((cx+2, cy), (cx-2, cy), (cx, cy+2), (cx, cy-2)):
                                if 0 <= nx < sw and 0 <= ny < sh:
                                    nidx = ny * sw + nx
                                    if gradient_map[nidx] == 255 and not visited[nidx]:
                                        visited[nidx] = 1
                                        q.append((nx, ny))

                        w = max_x - min_x + 1
                        h = max_y - min_y + 1
                        area_ratio = (w * h) / (sw * sh)
                        if self.min_area_ratio <= area_ratio <= self.max_area_ratio and w >= 8 and h >= 8:
                            rectangles.append((min_x, min_y, max_x, max_y))

            # 3. Non-Maximum Suppression / Overlap Consolidation
            consolidated = self._nms_boxes(rectangles, sw, sh)

        # 4. Feature Extraction & Role Classification
        for i, (xmin, ymin, xmax, ymax) in enumerate(consolidated):
            # Scale up to original physical coordinates
            phys_left = int(xmin * (orig_w / sw))
            phys_top = int(ymin * (orig_h / sh))
            phys_right = int(xmax * (orig_w / sw))
            phys_bottom = int(ymax * (orig_h / sh))
            
            w_phys = max(1, phys_right - phys_left)
            h_phys = max(1, phys_bottom - phys_top)
            aspect = w_phys / h_phys

            # Normalized [0, 1000] bounds [ymin, xmin, ymax, xmax]
            norm_ymin = int((phys_top / orig_h) * 1000)
            norm_xmin = int((phys_left / orig_w) * 1000)
            norm_ymax = int((phys_bottom / orig_h) * 1000)
            norm_xmax = int((phys_right / orig_w) * 1000)

            # Contrast ratio estimation
            contrast = self._estimate_contrast(small, sw, sh, xmin, ymin, xmax, ymax)

            # Argon Refinement: Heuristic classification of Role
            role, is_interactive, suggested_act = self._classify_affordance(
                aspect_ratio=aspect,
                w_phys=w_phys,
                h_phys=h_phys,
                orig_w=orig_w,
                orig_h=orig_h,
                contrast=contrast,
            )

            affordance = VisualAffordance(
                affordance_id=f"aff_{i+1:03d}",
                role=role,
                bbox_normalized=[norm_ymin, norm_xmin, norm_ymax, norm_xmax],
                bbox_physical=[phys_left, phys_top, phys_right, phys_bottom],
                confidence=0.88,
                contrast_ratio=contrast,
                aspect_ratio=aspect,
                is_interactive=is_interactive,
                suggested_action=suggested_act,
            )
            affordances.append(affordance)

        logger.info(f"Segmented {len(affordances)} affordances from {orig_w}x{orig_h} frame")
        return affordances

    def _nms_boxes(
        self,
        boxes: List[Tuple[int, int, int, int]],
        sw: int,
        sh: int,
        iou_threshold: float = 0.40,
    ) -> List[Tuple[int, int, int, int]]:
        """Consolidates overlapping detected bounding boxes."""
        if not boxes:
            return []

        if _rust_vision is not None:
            try:
                return _rust_vision.nms_boxes(boxes, iou_threshold)
            except Exception:
                pass

        # Sort by area descending
        sorted_boxes = sorted(boxes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]), reverse=True)
        kept: List[Tuple[int, int, int, int]] = []

        for box in sorted_boxes:
            overlap = False
            b_area = (box[2] - box[0]) * (box[3] - box[1])
            for k in kept:
                # Calculate Intersection
                ixmin = max(box[0], k[0])
                iymin = max(box[1], k[1])
                ixmax = min(box[2], k[2])
                iymax = min(box[3], k[3])

                if ixmax > ixmin and iymax > iymin:
                    iarea = (ixmax - ixmin) * (iymax - iymin)
                    k_area = (k[2] - k[0]) * (k[3] - k[1])
                    iou = iarea / float(b_area + k_area - iarea)
                    if iou > iou_threshold:
                        overlap = True
                        break
            if not overlap:
                kept.append(box)

        return kept

    def _estimate_contrast(
        self,
        gray_img: Image.Image,
        sw: int,
        sh: int,
        xmin: int,
        ymin: int,
        xmax: int,
        ymax: int,
    ) -> float:
        """Estimates contrast ratio between interior box and outer boundary."""
        try:
            # Sample center pixel
            cx = (xmin + xmax) // 2
            cy = (ymin + ymax) // 2
            center_val = gray_img.getpixel((cx, cy))
            
            # Sample border pixels
            border_vals = [
                gray_img.getpixel((max(0, xmin - 1), cy)),
                gray_img.getpixel((min(sw - 1, xmax + 1), cy)),
                gray_img.getpixel((cx, max(0, ymin - 1))),
                gray_img.getpixel((cx, min(sh - 1, ymax + 1))),
            ]
            border_avg = sum(border_vals) / len(border_vals)
            
            l1 = max(center_val, border_avg) + 0.05
            l2 = min(center_val, border_avg) + 0.05
            return round(l1 / l2, 2)
        except Exception:
            return 1.5

    def _classify_affordance(
        self,
        aspect_ratio: float,
        w_phys: int,
        h_phys: int,
        orig_w: int,
        orig_h: int,
        contrast: float,
    ) -> Tuple[UIElementRole, bool, str]:
        """
        Argon Refinement Heuristic:
        Distinguishes static text, cards, buttons, input fields, and icons.
        """
        area_ratio = (w_phys * h_phys) / (orig_w * orig_h)

        # 1. Large container / Card
        if area_ratio > 0.25:
            return UIElementRole.CARD_CONTAINER, False, "scroll"

        # 2. Square-ish compact element -> Icon / Action button
        if 0.75 <= aspect_ratio <= 1.35 and w_phys < (orig_w * 0.18):
            return UIElementRole.ICON_ACTION, True, "click"

        # 3. Wide and moderately thin -> Input Field
        if aspect_ratio >= 3.5 and h_phys <= (orig_h * 0.08) and contrast > 1.2:
            return UIElementRole.INPUT_FIELD, True, "type"

        # 4. Medium width rectangle with good contrast -> Action Button
        if 1.4 <= aspect_ratio <= 5.0 and h_phys >= 30 and h_phys <= (orig_h * 0.12) and contrast > 1.2:
            return UIElementRole.BUTTON, True, "click"

        # 5. Very wide or low contrast -> Static Text Block (reading material)
        if aspect_ratio > 4.5 or contrast <= 1.25:
            return UIElementRole.TEXT_BLOCK, False, "inspect"

        # Default fallback
        if aspect_ratio > 1.5:
            return UIElementRole.BUTTON, True, "click"
        return UIElementRole.ICON_ACTION, True, "click"
