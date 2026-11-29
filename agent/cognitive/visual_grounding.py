"""
Multi-Modal Visual Grounding Pipeline for Computer Use.

Phase 10: Multi-Modal Screen Perception & Visual Grounding.
Bridges the gap between semantic accessibility trees and pure multi-modal visual perception
when operating on canvases, games, Flutter/Compose pure visual elements, or remote desktops.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Optional
from PIL import Image, ImageFilter, ImageOps
import numpy as np

try:
    import vision_rs as _rust_vision
except ImportError:
    _rust_vision = None

from agent.cognitive.semantic_encoder import SemanticStateEncoder
from agent.memory.models import SemanticUIElement, SemanticUIState
from core.coordinates import NORMALIZED_MAX, ScreenBounds


@dataclass
class VisualContour:
    """Represents a visually detected UI contour/affordance."""

    bounds: tuple[int, int, int, int]  # normalized [0, 1000]: (left, top, right, bottom)
    center: tuple[int, int]  # normalized [0, 1000]: (x, y)
    aspect_ratio: float
    area: int
    confidence: float
    visual_type: str = "button"  # "button", "input", "icon", "card", "element"
    phash: str = ""
    label: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "bounds": list(self.bounds),
            "center": list(self.center),
            "aspect_ratio": round(self.aspect_ratio, 2),
            "area": self.area,
            "confidence": round(self.confidence, 2),
            "visual_type": self.visual_type,
            "phash": self.phash,
            "label": self.label,
        }


class PerceptualSignatureMatcher:
    """
    Fast perceptual hash (pHash) and color histogram matcher for static UI components
    (toolbar icons, close/minimize buttons, search icons, chevrons).
    """

    KNOWN_SIGNATURES: dict[str, str] = {
        "close_button": "f0f0f0f0f0f0f0f0",
        "minimize_button": "000000ffff000000",
        "search_icon": "0f1e3c78f0e1c387",
        "chevron_right": "183c7eff7e3c1800",
        "chevron_down": "0000ffff7e3c1800",
        "back_arrow": "10307fffe0604000",
    }

    @staticmethod
    def compute_phash(image: Image.Image, hash_size: int = 8) -> str:
        """
        Compute standard 64-bit perceptual hash (pHash) using 8x8 resized grayscale.
        """
        try:
            # 1. Grayscale and resize to hash_size x hash_size
            resized = image.convert("L").resize(
                (hash_size, hash_size),
                Image.Resampling.BILINEAR,
            )
            if _rust_vision is not None and hash_size == 8:
                return _rust_vision.compute_phash(resized.tobytes())
            pixels = np.asarray(resized, dtype=np.float32)
            avg = float(pixels.mean())
            # 2. Compute 1/0 bits comparing each pixel to average
            diff = pixels > avg
            # 3. Pack bits into hexadecimal string
            bit_string = "".join("1" if val else "0" for val in diff.flatten())
            hex_str = f"{int(bit_string, 2):0{hash_size * hash_size // 4}x}"
            return hex_str
        except Exception:
            return "0" * (hash_size * hash_size // 4)

    @classmethod
    def hamming_distance(cls, hash1: str, hash2: str) -> int:
        """Calculate bitwise Hamming distance between two hex hashes."""
        if _rust_vision is not None:
            try:
                return _rust_vision.hamming_distance(hash1, hash2)
            except Exception:
                pass
        try:
            val1 = int(hash1, 16)
            val2 = int(hash2, 16)
            return bin(val1 ^ val2).count("1")
        except Exception:
            return 64

    @classmethod
    def match_signature(
        cls,
        crop: Image.Image,
        max_distance: int = 14,
    ) -> tuple[Optional[str], float]:
        """
        Match cropped region against known perceptual UI signatures.
        Returns (matched_label, confidence [0.0, 1.0]).
        """
        phash = cls.compute_phash(crop)
        best_match = None
        min_dist = max_distance + 1

        for label, known_hash in cls.KNOWN_SIGNATURES.items():
            dist = cls.hamming_distance(phash, known_hash)
            if dist < min_dist:
                min_dist = dist
                best_match = label

        if best_match and min_dist <= max_distance:
            confidence = max(0.5, 1.0 - (min_dist / 64.0))
            return best_match, confidence

        return None, 0.0


class ContourAffordanceDetector:
    """
    Lightweight contour & bounding box detector using PIL edge gradients and projection profiling.
    Detects buttons, text input fields, cards, and icon clusters on accessibility-free surfaces.
    """

    def __init__(
        self,
        min_width_px: int = 24,
        min_height_px: int = 16,
        max_area_ratio: float = 0.85,
    ) -> None:
        self.min_width_px = min_width_px
        self.min_height_px = min_height_px
        self.max_area_ratio = max_area_ratio

    def detect_contours(self, image: Image.Image) -> list[VisualContour]:
        """
        Extract rectangular UI affordances from an image using edge detection,
        horizontal/vertical segment pairing, and Non-Maximum Suppression (NMS).
        Returns a list of VisualContour normalized to [0, 1000] x [0, 1000].
        """
        w, h = image.size
        if w < 10 or h < 10:
            return []

        # 1. Edge gradient via PIL FIND_EDGES
        gray = image.convert("L")
        edges = gray.filter(ImageFilter.FIND_EDGES)
        arr = np.asarray(edges, dtype=np.uint8)

        # 2. Binary edge mask using adaptive Otsu-like threshold
        threshold = max(20, int(arr.mean() * 1.5))
        edge_mask = arr > threshold

        # 3. Extract horizontal line segments on each row
        h_segments: list[tuple[int, int, int]] = []
        for y in range(h):
            row = edge_mask[y]
            if not np.any(row):
                continue
            diff = np.diff(np.concatenate(([0], row, [0])))
            starts = np.where(diff == 1)[0]
            ends = np.where(diff == -1)[0]
            for s, e in zip(starts, ends):
                length = e - s
                if length >= self.min_width_px and length < int(w * 0.99):
                    h_segments.append((y, int(s), int(e)))

        # 4. Pair top and bottom horizontal segments forming rectangular boxes
        raw_boxes: list[tuple[int, int, int, int]] = []
        for i, (y1, s1, e1) in enumerate(h_segments):
            for y2, s2, e2 in h_segments[i + 1 :]:
                dh = y2 - y1
                if dh < self.min_height_px:
                    continue
                if dh > int(h * 0.85):
                    break
                overlap = min(e1, e2) - max(s1, s2)
                max_len = max(e1 - s1, e2 - s2)
                if max_len > 0 and (overlap / max_len) >= 0.70:
                    raw_boxes.append((min(s1, s2), y1, max(e1, e2), y2))

        # 5. Non-Maximum Suppression (IoU deduplication)
        kept_boxes: list[tuple[int, int, int, int]] = []
        for b in raw_boxes:
            if not any(HybridPerceptionFusion.calculate_iou(b, k) > 0.50 for k in kept_boxes):
                kept_boxes.append(b)

        contours: list[VisualContour] = []
        total_pixels = w * h
        for left, top, right, bottom in kept_boxes:
            contour = self._build_contour(image, left, top, right, bottom, w, h, total_pixels)
            if contour:
                contours.append(contour)

        # Limit to top 25 most prominent contours sorted by confidence
        contours.sort(key=lambda c: (c.confidence, c.area), reverse=True)
        return contours[:25]

    def _build_contour(
        self,
        image: Image.Image,
        left: int,
        top: int,
        right: int,
        bottom: int,
        w: int,
        h: int,
        total_pixels: int,
    ) -> Optional[VisualContour]:
        width = right - left
        height = bottom - top
        area = width * height

        # Filter out trivial or fullscreen bounding boxes
        if area <= 0 or (area / total_pixels) > self.max_area_ratio:
            return None

        aspect_ratio = width / max(1, height)

        # Classify affordance type
        if 0.75 <= aspect_ratio <= 1.35 and max(width, height) < 70:
            visual_type = "icon"
        elif 1.35 < aspect_ratio <= 6.5 and height < 120:
            visual_type = "button"
        elif aspect_ratio > 6.5 and height < 90:
            visual_type = "input"
        elif area > int(total_pixels * 0.08):
            visual_type = "card"
        else:
            visual_type = "element"

        # Crop region for perceptual signature matching
        try:
            crop = image.crop((left, top, right, bottom))
            phash = PerceptualSignatureMatcher.compute_phash(crop)
            matched_label, match_conf = PerceptualSignatureMatcher.match_signature(crop)
        except Exception:
            phash = ""
            matched_label = None
            match_conf = 0.0

        label = matched_label or visual_type
        confidence = max(0.70, match_conf if matched_label else 0.80)

        # Normalize to [0, 1000] space
        nl = max(0, min(NORMALIZED_MAX, int(round((left / w) * NORMALIZED_MAX))))
        nt = max(0, min(NORMALIZED_MAX, int(round((top / h) * NORMALIZED_MAX))))
        nr = max(0, min(NORMALIZED_MAX, int(round((right / w) * NORMALIZED_MAX))))
        nb = max(0, min(NORMALIZED_MAX, int(round((bottom / h) * NORMALIZED_MAX))))
        cx = (nl + nr) // 2
        cy = (nt + nb) // 2

        return VisualContour(
            bounds=(nl, nt, nr, nb),
            center=(cx, cy),
            aspect_ratio=aspect_ratio,
            area=area,
            confidence=confidence,
            visual_type=visual_type,
            phash=phash,
            label=label,
        )


class HybridPerceptionFusion:
    """
    Fuses semantic accessibility elements with multi-modal visual contours.
    Applies IoU > 0.70 deduplication, enriching accessibility elements with visual
    contours and introducing visually grounded elements where accessibility is absent.
    """

    @staticmethod
    def calculate_iou(
        box_a: tuple[int, int, int, int],
        box_b: tuple[int, int, int, int],
    ) -> float:
        """
        Calculate Intersection over Union (IoU) between two bounding boxes
        represented as (left, top, right, bottom).
        """
        if _rust_vision is not None:
            try:
                return _rust_vision.calculate_iou(box_a, box_b)
            except Exception:
                pass

        la, ta, ra, ba = box_a
        lb, tb, rb, bb = box_b

        ix1 = max(la, lb)
        iy1 = max(ta, tb)
        ix2 = min(ra, rb)
        iy2 = min(ba, bb)

        inter_w = max(0, ix2 - ix1)
        inter_h = max(0, iy2 - iy1)
        inter_area = inter_w * inter_h

        if inter_area <= 0:
            return 0.0

        area_a = max(1, (ra - la) * (ba - ta))
        area_b = max(1, (rb - lb) * (bb - tb))
        union_area = area_a + area_b - inter_area

        return inter_area / max(1, union_area)

    @classmethod
    def fuse(
        cls,
        accessibility_elements: list[SemanticUIElement],
        visual_contours: list[VisualContour],
        iou_threshold: float = 0.70,
    ) -> list[SemanticUIElement]:
        """
        Fuse accessibility elements and visual contours into a single unified list.
        """
        fused_elements: list[SemanticUIElement] = list(accessibility_elements)
        unmatched_contours: list[VisualContour] = []

        for contour in visual_contours:
            matched = False
            for elem in fused_elements:
                iou = cls.calculate_iou(elem.bounds, contour.bounds)
                if iou >= iou_threshold:
                    # Enrich accessibility element with visual metadata if missing text/role
                    if not elem.text and contour.label:
                        elem.text = contour.label
                    if elem.role in ("element", "unknown") and contour.visual_type != "element":
                        elem.role = contour.visual_type
                    matched = True
                    break

            if not matched:
                unmatched_contours.append(contour)

        # Append unmatched visual contours as grounded interactive UI elements
        for i, contour in enumerate(unmatched_contours):
            fused_elements.append(
                SemanticUIElement(
                    id=f"vis_contour_{i+1}",
                    role=contour.visual_type,
                    text=contour.label if contour.label != contour.visual_type else "",
                    bounds=contour.bounds,
                    center=contour.center,
                    is_interactive=True,
                    confidence=contour.confidence,
                )
            )

        return fused_elements


class VisualGroundingEngine:
    """
    High-level Visual Grounding Engine coordinating image edge detection,
    perceptual signature matching, and semantic fusion.
    """

    def __init__(self) -> None:
        self.detector = ContourAffordanceDetector()
        self.matcher = PerceptualSignatureMatcher()
        self.encoder = SemanticStateEncoder()

    def ground(
        self,
        image: Image.Image,
        accessibility_nodes: Optional[list[dict[str, Any]]] = None,
        target: str = "desktop",
        active_app: str = "",
    ) -> SemanticUIState:
        """
        Execute multi-modal visual grounding.
        If accessibility_nodes are provided, fuses them; otherwise operates in pure-vision mode.
        """
        # 1. Parse accessibility elements if present
        sem_elements: list[SemanticUIElement] = []
        if accessibility_nodes:
            sem_state = self.encoder.encode(
                accessibility_nodes,
                target=target,
                active_app=active_app,
            )
            sem_elements = sem_state.elements

        # 2. Detect visual contours on the screenshot
        visual_contours = self.detector.detect_contours(image)

        # 3. Fuse semantic and visual perception
        fused_elements = HybridPerceptionFusion.fuse(sem_elements, visual_contours)

        # 4. Generate summary and quantized dense hash
        interactive_count = sum(1 for el in fused_elements if el.is_interactive)
        summary = (
            f"{target.capitalize()} UI ({active_app or 'VisualSurface'}): "
            f"{len(fused_elements)} elements ({interactive_count} interactive, "
            f"{len(visual_contours)} visual contours detected)"
        )

        dense_repr = "|".join(
            f"{el.role}:{el.text}:{el.bounds[0]},{el.bounds[1]}"
            for el in fused_elements[:20]
        )
        dense_hash = hashlib.sha256(dense_repr.encode("utf-8")).hexdigest()[:16]

        return SemanticUIState(
            target=target,
            app_identity=active_app or ("Desktop" if target == "desktop" else "Mobile"),
            summary=summary,
            elements=fused_elements,
            dense_hash=dense_hash,
            timestamp=float(np.datetime64("now").astype("int64") / 1e6) if hasattr(np, "datetime64") else 0.0,
        )
