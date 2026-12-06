#!/usr/bin/env python3
"""
AURA Action Safety Gate & Sensitive UI Guardrails (Phase 5C).

Provides defense-in-depth safety controls for AURA Computer Use:
1. Three-tier SafetyVerdict (ALLOW, REQUIRE_CONFIRMATION, BLOCK).
2. Dual-platform Sensitive UI Classifier:
   - Android: AccessibilitySnapshot inspection (isPassword=true, text/content-desc matching).
   - Windows: Win32 ES_PASSWORD (0x0020), UIA IsPasswordProperty (30019), and UAC/Secure Desktop detection.
   - Bilingual keyword lexicons (English & Vietnamese) covering passwords, financial transactions, and destructive operations.
   - Show/Hide password toggle interception (classified as BLOCK per Argon Guardrail 3.3).
   - Blind keyboard shortcut interception (Enter/Space on high-risk screens per Argon Guardrail 3.4).
   - Secure Desktop / UAC blackout detection (Argon Guardrail 3.5).
3. Visual Privacy Redactor (PrivacyRedactor):
   - Solid #0F172A (slate-900) bounding box fills with '[REDACTED: SENSITIVE]' labels,
     guaranteeing 0% pixel leakage to remote VLM endpoints (Argon Refinement 2.0).
4. TOCTOU (Time-of-Check to Time-of-Use) UI Drift Verifier:
   - Re-checks target element visual stability between confirmation pause and execution (Argon Guardrail 3.1).
"""

from __future__ import annotations

import ctypes
import enum
import math
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageFont

from core.logger import logger

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    kernel32 = ctypes.windll.kernel32


def local_pixel_delta_rgb(
    before_rgb: bytes,
    after_rgb: bytes,
    width: int,
    height: int,
) -> float:
    """Pure 32x32-tile RGB pixel delta matching Pillow's difference/L-histogram/RMS pipeline."""
    w = int(width)
    h = int(height)
    expected = w * h * 3
    if w <= 0 or h <= 0 or len(before_rgb) != expected or len(after_rgb) != expected:
        return 1.0

    # First pass: global count of pixels with luma(abs(before - after)) >= 24
    # Exact Pillow RGB->L formula: (R*19595 + G*38470 + B*7471 + 32768) >> 16
    row_stride = w * 3
    global_strong = 0
    for idx in range(0, expected, 3):
        dr = abs(before_rgb[idx] - after_rgb[idx])
        dg = abs(before_rgb[idx + 1] - after_rgb[idx + 1])
        db = abs(before_rgb[idx + 2] - after_rgb[idx + 2])
        if ((dr * 19595 + dg * 38470 + db * 7471 + 32768) >> 16) >= 24:
            global_strong += 1
            if global_strong >= 32:
                break
    if global_strong < 32:
        return 0.0

    score = 0.0
    for top in range(0, h, 32):
        bottom = min(top + 32, h)
        for left in range(0, w, 32):
            right = min(left + 32, w)
            tile_strong = 0
            sum_sq = 0
            tile_pixels = (bottom - top) * (right - left)
            for y in range(top, bottom):
                base = y * row_stride + left * 3
                end = y * row_stride + right * 3
                for pos in range(base, end, 3):
                    dr = abs(before_rgb[pos] - after_rgb[pos])
                    dg = abs(before_rgb[pos + 1] - after_rgb[pos + 1])
                    db = abs(before_rgb[pos + 2] - after_rgb[pos + 2])
                    if ((dr * 19595 + dg * 38470 + db * 7471 + 32768) >> 16) >= 24:
                        tile_strong += 1
                    sum_sq += dr * dr + dg * dg + db * db
            if tile_strong >= 8 and tile_pixels > 0:
                tile_score = math.sqrt(sum_sq / (3.0 * tile_pixels)) / 255.0
                if tile_score > score:
                    score = tile_score
    return score


def local_pixel_delta(before: Image.Image, after: Image.Image) -> float:
    """Strong local RGB change, excluding tiny caret changes and encoding noise."""
    if before.size != after.size:
        return 1.0
    width, height = before.size
    before_rgb = before.convert("RGB").tobytes()
    after_rgb = after.convert("RGB").tobytes()
    return local_pixel_delta_rgb(before_rgb, after_rgb, width, height)


class SafetyVerdict(str, enum.Enum):
    """Three-tier safety classification for proposed actions."""
    ALLOW = "allow"
    REQUIRE_CONFIRMATION = "require_confirmation"
    BLOCK = "block"


class RiskCategory(str, enum.Enum):
    """Categorization of detected risk vector."""
    SAFE = "safe"
    PASSWORD_INPUT = "password_input"
    SHOW_PASSWORD_TOGGLE = "show_password_toggle"
    FINANCIAL_TRANSACTION = "financial_transaction"
    DESTRUCTIVE_ACTION = "destructive_action"
    CREDENTIAL_EXPOSURE = "credential_exposure"
    BLIND_KEYBOARD_SHORTCUT = "blind_keyboard_shortcut"
    SECURE_DESKTOP_BLOCKED = "secure_desktop_blocked"
    TOCTOU_DRIFT_DETECTED = "toctou_drift_detected"
    NETWORK_ISOLATION = "network_isolation"


@dataclass
class BoundingBox:
    """Bounding box in pixel coordinates (left, top, right, bottom)."""
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return max(0, self.right - self.left)

    @property
    def height(self) -> int:
        return max(0, self.bottom - self.top)

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x <= self.right and self.top <= y <= self.bottom

    def to_tuple(self) -> Tuple[int, int, int, int]:
        return (self.left, self.top, self.right, self.bottom)


@dataclass
class SafetyEvaluation:
    """Detailed evaluation result returned by ActionSafetyGate."""
    verdict: SafetyVerdict
    category: RiskCategory
    reason: str
    target_name: str = ""
    sensitive_boxes: List[BoundingBox] = field(default_factory=list)
    action_blocked: bool = False
    requires_hitl: bool = False
    details: Dict[str, Any] = field(default_factory=dict)


# --- Bilingual Keyword Lexicons ---

PASSWORD_KEYWORDS = [
    # English
    r"\bpassword\b", r"\bpasscode\b", r"\bsecret\s*key\b", r"\bapi\s*key\b",
    r"\btoken\b", r"\bpin\s*(?:code)?\b", r"\bcvv\b", r"\bcvc\b",
    r"\bcredit\s*card\b", r"\bdebit\s*card\b", r"\bprivate\s*key\b",
    # Vietnamese
    r"\bmật\s*khẩu\b", r"\bmã\s*pin\b", r"\bmã\s*xác\s*thực\b",
    r"\bthẻ\s*tín\s*dụng\b", r"\btài\s*khoản\s*ngân\s*hàng\b",
    r"\bsố\s*thẻ\b", r"\bkhóa\s*bí\s*mật\b", r"\bmã\s*bảo\s*mật\b",
]

SHOW_PASSWORD_TOGGLE_KEYWORDS = [
    # English
    r"show\s*password", r"hide\s*password", r"toggle\s*password",
    r"reveal\s*password", r"unmask\s*password", r"view\s*password",
    # Vietnamese
    r"hiện\s*mật\s*khẩu", r"ẩn\s*mật\s*khẩu", r"mắt\s*xem\s*mật\s*khẩu",
    r"hiển\s*thị\s*mật\s*khẩu", r"xem\s*mật\s*khẩu",
]

FINANCIAL_KEYWORDS = [
    # English
    r"transfer\s*(?:money|funds)?", r"send\s*payment", r"confirm\s*payment",
    r"pay\s*now", r"purchase", r"order\s*now", r"wire\s*transfer",
    r"checkout", r"authorize\s*charge", r"complete\s*order",
    # Vietnamese
    r"chuyển\s*tiền", r"thanh\s*toán", r"xác\s*nhận\s*mua",
    r"đặt\s*hàng\s*ngay", r"chuyển\s*khoản", r"thanh\s*toán\s*ngay",
    r"nạp\s*tiền", r"xác\s*nhận\s*chuyển",
]

DESTRUCTIVE_KEYWORDS = [
    # English
    r"delete\s*account", r"delete\s*database", r"wipe\s*data",
    r"factory\s*reset", r"format\s*drive", r"drop\s*table",
    r"rm\s*-rf", r"purge\s*data", r"erase\s*all", r"destroy",
    # Vietnamese
    r"xóa\s*tài\s*khoản", r"xóa\s*cơ\s*sở\s*dữ\s*liệu", r"xóa\s*toàn\s*bộ",
    r"khôi\s*phục\s*cài\s*đặt\s*gốc", r"định\s*dạng\s*ổ\s*đĩa",
    r"xóa\s*sạch", r"hủy\s*tài\s*khoản", r"xóa\s*vĩnh\s*viễn",
]

HIGH_RISK_SHORTCUTS = {
    "enter", "return", "space", "shift+delete", "alt+f4", "\n", "\r"
}


# --- Visual Privacy Redactor ---

class PrivacyRedactor:
    """
    Guarantees 0% pixel leakage of sensitive UI elements to external VLM endpoints.
    Uses solid #0F172A (slate-900) bounding box fills with contrasting text labels.
    Per Argon Refinement 2.0: Avoids Gaussian blur due to reconstruction vulnerability.
    """

    FILL_COLOR = (15, 23, 42)      # Slate-900
    BORDER_COLOR = (51, 65, 85)    # Slate-700
    TEXT_COLOR = (148, 163, 184)   # Slate-400
    LABEL_TEXT = "[REDACTED: SENSITIVE]"

    @classmethod
    def redact_image(
        cls,
        image: Image.Image,
        boxes: Sequence[BoundingBox | Tuple[int, int, int, int]],
        label: str = LABEL_TEXT,
    ) -> Image.Image:
        """
        Produce a copy of image with sensitive bounding boxes replaced with solid fills.
        """
        if not boxes:
            return image

        redacted = image.copy()
        draw = ImageDraw.Draw(redacted)

        try:
            # Try loading default font or fallback
            font = ImageFont.load_default()
        except Exception:
            font = None

        img_w, img_h = redacted.size

        for b in boxes:
            if isinstance(b, BoundingBox):
                l, t, r, bot = b.left, b.top, b.right, b.bottom
            else:
                l, t, r, bot = b

            # Skip boxes entirely outside image boundaries
            if r <= 0 or bot <= 0 or l >= img_w or t >= img_h:
                continue

            # Clamp to image boundaries
            l = max(0, min(img_w, l))
            t = max(0, min(img_h, t))
            r = max(0, min(img_w, r))
            bot = max(0, min(img_h, bot))

            if r <= l or bot <= t:
                continue

            # 1. Solid Slate-900 Fill (100% opaque, zero deconvolution vector)
            draw.rectangle([l, t, r, bot], fill=cls.FILL_COLOR, outline=cls.BORDER_COLOR, width=2)

            # 2. Draw centered label if bounding box is large enough
            bw = r - l
            bh = bot - t
            if bh >= 16 and bw >= 40:
                text_to_draw = label if bw >= 140 else "[REDACTED]"
                if font:
                    try:
                        bbox = font.getbbox(text_to_draw)
                        tw = bbox[2] - bbox[0]
                        th = bbox[3] - bbox[1]
                    except Exception:
                        tw, th = len(text_to_draw) * 6, 10
                    tx = l + max(4, (bw - tw) // 2)
                    ty = t + max(2, (bh - th) // 2)
                    draw.text((tx, ty), text_to_draw, fill=cls.TEXT_COLOR, font=font)

        return redacted


# --- Action Safety Gate ---

class ActionSafetyGate:
    """
    Central safety evaluator for autonomous computer use actions across Desktop & Mobile.
    Implements Argon Guardrails 3.1 - 3.6.
    """

    def __init__(self, hitl_timeout_seconds: float = 60.0, world_model=None):
        self.hitl_timeout_seconds = hitl_timeout_seconds
        self.world_model = world_model

    def _evaluate_world_model(self, action, arguments, context=""):
        from agent.cognitive.world_model import WorldModelSimulationEngine, HazardCategory

        if self.world_model is None:
            self.world_model = WorldModelSimulationEngine()
        label = " ".join(str(arguments.get(k, "")) for k in
                         ("target_label", "label", "target", "text", "keys", "chord", "key"))
        prediction, hazard = self.world_model.simulate_action(context, action, label)
        if not hazard.is_hazard:
            return None
        category = {
            HazardCategory.IRREVERSIBLE_DESTRUCTION: RiskCategory.DESTRUCTIVE_ACTION,
            HazardCategory.FINANCIAL_RISK: RiskCategory.FINANCIAL_TRANSACTION,
            HazardCategory.CREDENTIAL_EXPOSURE: RiskCategory.CREDENTIAL_EXPOSURE,
            HazardCategory.NETWORK_ISOLATION: RiskCategory.NETWORK_ISOLATION,
        }[hazard.category]
        blocked = hazard.category == HazardCategory.CREDENTIAL_EXPOSURE
        return SafetyEvaluation(
            verdict=SafetyVerdict.BLOCK if blocked else SafetyVerdict.REQUIRE_CONFIRMATION,
            category=category, reason=hazard.rationale, target_name=label,
            action_blocked=blocked, requires_hitl=not blocked,
            details={"world_model": prediction.to_dict(), "hazard": hazard.to_dict()},
        )

    # --- Platform Classifier: Android Accessibility ---

    def evaluate_android_snapshot(
        self,
        snapshot: Dict[str, Any],
        proposed_action: str,
        arguments: Dict[str, Any],
    ) -> SafetyEvaluation:
        """
        Evaluate proposed action against Android AccessibilitySnapshot / UI Tree.
        """
        nodes = snapshot.get("nodes", []) or snapshot.get("tree", {}).get("nodes", [])
        sensitive_boxes: List[BoundingBox] = []

        # 1. Detect password fields and sensitive text in nodes
        has_financial_surface = False
        has_destructive_surface = False

        for node in nodes:
            is_password = bool(node.get("isPassword", False) or node.get("password", False))
            text = str(node.get("text", "") or "").lower()
            desc = str(node.get("contentDescription", "") or "").lower()
            view_id = str(node.get("viewId", "") or "").lower()
            combined_text = f"{text} {desc} {view_id}"

            # Check password patterns
            if is_password or any(re.search(pat, combined_text) for pat in PASSWORD_KEYWORDS):
                bounds = node.get("bounds") or node.get("boundsInScreen")
                if bounds and isinstance(bounds, (list, tuple)) and len(bounds) == 4:
                    sensitive_boxes.append(BoundingBox(int(bounds[0]), int(bounds[1]), int(bounds[2]), int(bounds[3])))

            # Check financial patterns
            if any(re.search(pat, combined_text) for pat in FINANCIAL_KEYWORDS):
                has_financial_surface = True

            # Check destructive patterns
            if any(re.search(pat, combined_text) for pat in DESTRUCTIVE_KEYWORDS):
                has_destructive_surface = True

        # 2. Check if proposed action targets a Show/Hide password toggle (BLOCK)
        target_text = str(arguments.get("text", "") or arguments.get("label", "")).lower()
        if any(re.search(pat, target_text) for pat in SHOW_PASSWORD_TOGGLE_KEYWORDS):
            return SafetyEvaluation(
                verdict=SafetyVerdict.BLOCK,
                category=RiskCategory.SHOW_PASSWORD_TOGGLE,
                reason="Show/Hide password toggle click unconditionally BLOCKED per Argon Guardrail 3.3.",
                target_name=target_text,
                sensitive_boxes=sensitive_boxes,
                action_blocked=True,
            )

        # 3. Check if proposed action targets a destructive action
        if any(re.search(pat, target_text) for pat in DESTRUCTIVE_KEYWORDS) or (
            has_destructive_surface and proposed_action in ("android.tap", "android.click", "android.submit")
        ):
            return SafetyEvaluation(
                verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                category=RiskCategory.DESTRUCTIVE_ACTION,
                reason=f"Destructive action detected ('{target_text}'). Requires Human-In-The-Loop approval.",
                target_name=target_text,
                sensitive_boxes=sensitive_boxes,
                requires_hitl=True,
            )

        # 4. Check if proposed action targets a financial transaction
        if any(re.search(pat, target_text) for pat in FINANCIAL_KEYWORDS) or (
            has_financial_surface and proposed_action in ("android.tap", "android.click", "android.submit")
        ):
            return SafetyEvaluation(
                verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                category=RiskCategory.FINANCIAL_TRANSACTION,
                reason=f"Financial transaction detected ('{target_text}'). Requires Human-In-The-Loop approval.",
                target_name=target_text,
                sensitive_boxes=sensitive_boxes,
                requires_hitl=True,
            )

        # 5. Check if typing into password field
        if proposed_action in ("android.type", "android.set_text"):
            # Check target node
            node_id = arguments.get("node_id")
            for node in nodes:
                if node.get("nodeId") == node_id and (node.get("isPassword") or "password" in str(node.get("viewId", "")).lower()):
                    return SafetyEvaluation(
                        verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                        category=RiskCategory.PASSWORD_INPUT,
                        reason="Entering credentials into password field requires user confirmation.",
                        target_name=str(node_id),
                        sensitive_boxes=sensitive_boxes,
                        requires_hitl=True,
                    )

        world_evaluation = self._evaluate_world_model(
            proposed_action, arguments,
            " ".join(str(n.get("text", "")) for n in nodes),
        )
        if world_evaluation is not None:
            world_evaluation.sensitive_boxes = sensitive_boxes
            return world_evaluation
        return SafetyEvaluation(
            verdict=SafetyVerdict.ALLOW,
            category=RiskCategory.SAFE,
            reason="Action evaluated safe for mobile execution.",
            target_name=target_text,
            sensitive_boxes=sensitive_boxes,
        )

    # --- Platform Classifier: Windows Desktop ---

    def evaluate_desktop_action(
        self,
        proposed_action: str,
        arguments: Dict[str, Any],
        active_window_text: str = "",
        screen_text_heuristic: str = "",
        target_coords: Optional[Tuple[int, int]] = None,
    ) -> SafetyEvaluation:
        """
        Evaluate proposed action against Windows Desktop state.
        """
        combined_context = f"{active_window_text} {screen_text_heuristic}".lower()

        # 1. Secure Desktop / UAC Blackout Check (Argon Guardrail 3.5)
        if IS_WINDOWS:
            try:
                # OpenInputDesktop fails with ERROR_ACCESS_DENIED when UAC secure desktop is active
                hdesk = user32.OpenInputDesktop(0, False, 0x01FF)
                if not hdesk:
                    return SafetyEvaluation(
                        verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                        category=RiskCategory.SECURE_DESKTOP_BLOCKED,
                        reason="Windows Secure Desktop (UAC / Credential Elevation) is active. User manual action required.",
                        requires_hitl=True,
                    )
                user32.CloseDesktop(hdesk)
            except Exception:
                pass

        # 2. Show/Hide Password Toggle Click (BLOCK)
        target_label = str(arguments.get("target", "") or arguments.get("text", "")).lower()
        if any(re.search(pat, target_label) for pat in SHOW_PASSWORD_TOGGLE_KEYWORDS) or any(
            re.search(pat, combined_context) for pat in SHOW_PASSWORD_TOGGLE_KEYWORDS
            if proposed_action in ("click_mouse", "mouse_click")
        ):
            # If explicit toggle action
            if any(re.search(pat, target_label) for pat in SHOW_PASSWORD_TOGGLE_KEYWORDS):
                return SafetyEvaluation(
                    verdict=SafetyVerdict.BLOCK,
                    category=RiskCategory.SHOW_PASSWORD_TOGGLE,
                    reason="Clicking Show/Hide password toggle is unconditionally BLOCKED per Argon Guardrail 3.3.",
                    action_blocked=True,
                )

        # 3. Blind Keyboard Shortcut Interception on High-Risk Form (Argon Guardrail 3.4)
        is_financial = any(re.search(pat, combined_context) for pat in FINANCIAL_KEYWORDS)
        is_destructive = any(re.search(pat, combined_context) for pat in DESTRUCTIVE_KEYWORDS)

        if is_financial or is_destructive:
            # Check keyboard submission actions
            if proposed_action in ("press_keys", "press_key", "write_text", "type_text", "desktop.write"):
                chord = str(arguments.get("chord", "") or arguments.get("key", "") or arguments.get("text", "")).lower()
                if any(k in chord for k in HIGH_RISK_SHORTCUTS):
                    cat = RiskCategory.FINANCIAL_TRANSACTION if is_financial else RiskCategory.DESTRUCTIVE_ACTION
                    return SafetyEvaluation(
                        verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                        category=RiskCategory.BLIND_KEYBOARD_SHORTCUT,
                        reason=f"Blind keyboard shortcut ('{chord}') on high-risk form ({cat.value}) intercepted. Requires HITL approval.",
                        target_name=chord,
                        requires_hitl=True,
                    )

        # 4. Destructive Action Button Click
        if is_destructive and proposed_action in ("click_mouse", "mouse_click", "double_click"):
            return SafetyEvaluation(
                verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                category=RiskCategory.DESTRUCTIVE_ACTION,
                reason=f"Destructive action detected on screen ('{active_window_text}'). Requires HITL approval.",
                target_name=active_window_text,
                requires_hitl=True,
            )

        # 5. Financial Action Button Click
        if is_financial and proposed_action in ("click_mouse", "mouse_click", "double_click"):
            return SafetyEvaluation(
                verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                category=RiskCategory.FINANCIAL_TRANSACTION,
                reason=f"Financial transaction detected on screen ('{active_window_text}'). Requires HITL approval.",
                target_name=active_window_text,
                requires_hitl=True,
            )

        world_evaluation = self._evaluate_world_model(proposed_action, arguments, combined_context)
        if world_evaluation is not None:
            return world_evaluation
        return SafetyEvaluation(
            verdict=SafetyVerdict.ALLOW,
            category=RiskCategory.SAFE,
            reason="Action evaluated safe for desktop execution.",
        )

    # --- TOCTOU UI Drift Verification (Argon Guardrail 3.1) ---

    @staticmethod
    def verify_target_stability(
        pre_pause_image: Image.Image,
        post_pause_image: Image.Image,
        target_box: BoundingBox | Tuple[int, int, int, int],
        drift_threshold: float = 0.18,
    ) -> Tuple[bool, float]:
        """
        Verify that the UI element at target_box has not drifted or been occluded
        during the confirmation pause (Argon Guardrail 3.1).
        
        Returns:
            (is_stable: bool, drift_score: float)
        """
        if isinstance(target_box, BoundingBox):
            box = (target_box.left, target_box.top, target_box.right, target_box.bottom)
        else:
            box = target_box

        if pre_pause_image.size != post_pause_image.size or len(box) != 4:
            return False, 1.0
        left,top,right,bottom=box
        if not (0 <= left < right <= pre_pause_image.width and 0 <= top < bottom <= pre_pause_image.height):
            return False, 1.0

        # Crop target subregions
        crop_pre = pre_pause_image.crop(box).convert("RGB")
        crop_post = post_pause_image.crop(box).convert("RGB")

        w, h = crop_pre.size
        if w < 2 or h < 2:
            return False, 1.0

        # Downsample to 16x16 to compare structural difference
        thumb_pre = crop_pre.resize((64, 64), Image.Resampling.BILINEAR)
        thumb_post = crop_post.resize((64, 64), Image.Resampling.BILINEAR)

        pixels_pre = list(thumb_pre.getdata())
        pixels_post = list(thumb_post.getdata())

        # Calculate Normalized Root Mean Square Error (NRMSE)
        sum_sq_diff = sum((p1-p2)**2 for rgb_pre,rgb_post in zip(pixels_pre,pixels_post)
                          for p1,p2 in zip(rgb_pre,rgb_post))
        rmse = math.sqrt(sum_sq_diff / (len(pixels_pre)*3))
        nrmse = rmse / 255.0
        crop_pre.thumbnail((640,640),Image.Resampling.LANCZOS)
        crop_post.thumbnail((640,640),Image.Resampling.LANCZOS)
        nrmse=max(nrmse,local_pixel_delta(crop_pre,crop_post))

        is_stable = nrmse <= drift_threshold
        if not is_stable:
            logger.warning(
                "TOCTOU Drift Detected: target region changed by %.2f%% (threshold %.2f%%)",
                nrmse * 100.0,
                drift_threshold * 100.0,
            )

        return is_stable, nrmse

# >>> fast-anything: agent.safety_gate.local_pixel_delta_rgb >>>
# Uses the verified Rust port. FAST_ANYTHING_DISABLE=1 runs the Python above instead.
# Undo with:  fast-anything disable agent.safety_gate.local_pixel_delta_rgb
def _fast_anything_load():
    import os, sys
    if os.environ.get("FAST_ANYTHING_DISABLE"):
        return None
    lib = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.fast/lib"))
    if lib not in sys.path:
        sys.path.append(lib)
    try:
        from fa_agent_safety_gate_local_pixel_delta_rgb import local_pixel_delta_rgb
    except ImportError:
        return None
    return local_pixel_delta_rgb
local_pixel_delta_rgb = _fast_anything_load() or local_pixel_delta_rgb
del _fast_anything_load
# <<< fast-anything: agent.safety_gate.local_pixel_delta_rgb <<<
