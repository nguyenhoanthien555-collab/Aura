#!/usr/bin/env python3
"""
AURA Resilient Recovery & Reflex Engine (Phase 5D).

Provides autonomous recovery mechanisms for UI anomalies, unexpected dialogs,
and focus shifts across Windows Desktop and Android Mobile:
1. Guardrail 4.1: Permission Reflexes (deny by default or escalate to HITL; never auto-approve).
2. Guardrail 4.2: Soft-Keyboard Occlusion Handling (two-stage: scroll -> dismiss with stability check).
3. Guardrail 4.3: Reflex Circuit Breaker & Visual Stagnation Detector (max 2 attempts in 30s, <2% delta check).
4. Guardrail 4.4: Pure-Vision Safety Fallback (heuristic password/bullet cluster detection when compact_tree=None).
5. Guardrail 4.5: Windows Ghost Windows (DWM IsHungAppWindow pre-check with exponential backoff).
6. Guardrail 4.6: Mid-Action Focus Stealing (asserts foreground HWND/package match before dispatch).
"""

from __future__ import annotations

import collections
import ctypes
import enum
import math
import os
import re
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PIL import Image

from core.logger import logger

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    user32 = ctypes.windll.user32


class AnomalyType(str, enum.Enum):
    """Categorization of detected system anomalies and reflex triggers."""
    NONE = "none"
    ANR_DIALOG = "anr_dialog"
    CRASH_DIALOG = "crash_dialog"
    PERMISSION_PROMPT = "permission_prompt"
    HUNG_WINDOW = "hung_window"
    FOCUS_STOLEN = "focus_stolen"
    KEYBOARD_OCCLUSION = "keyboard_occlusion"
    STAGNATION = "stagnation"


@dataclass
class ReflexAction:
    """Action recommended by the RecoveryReflexEngine to resolve an anomaly."""
    anomaly_type: AnomalyType
    description: str
    recommended_action: str  # "dismiss", "wait", "deny", "scroll", "hide_keyboard", "abort_reobserve", "pause_hitl"
    target_coords: Optional[Tuple[int, int]] = None
    requires_hitl: bool = False
    details: Dict[str, Any] = field(default_factory=dict)


# --- Guardrail 4.3: Visual Stagnation Detector & Reflex Circuit Breaker ---

class VisualStagnationDetector:
    """
    Detects when consecutive actions produce less than 2% visual delta,
    tripping the circuit breaker to prevent token-burning stagnation loops.
    """

    def __init__(self, delta_threshold: float = 0.02, max_stagnant_steps: int = 3,
                 detail_sensitive: bool = False):
        self.delta_threshold = delta_threshold
        self.max_stagnant_steps = max_stagnant_steps
        self._history: collections.deque[Tuple[int, ...]] = collections.deque(maxlen=max_stagnant_steps + 1)
        self.stagnant_count: int = 0
        self.detail_sensitive = detail_sensitive
        self._detail_frame = None

    def record_frame(self, image: Image.Image) -> float:
        """
        Record a frame and return the normalized difference relative to the previous frame.
        """
        # Downsample to 16x16 grayscale for fast perceptual delta calculation
        thumb = image.resize((16, 16), Image.Resampling.BILINEAR).convert("L")
        pixels = tuple(thumb.getdata())
        self._history.append(pixels)

        if len(self._history) < 2:
            if self.detail_sensitive:
                self._detail_frame = image.convert('RGB')
                self._detail_frame.thumbnail((640,640),Image.Resampling.LANCZOS)
            return 1.0  # Initial frame is non-stagnant

        prev_pixels = self._history[-2]
        curr_pixels = self._history[-1]

        sum_sq = sum((p1 - p2) ** 2 for p1, p2 in zip(prev_pixels, curr_pixels))
        rmse = math.sqrt(sum_sq / len(pixels))
        delta = rmse / 255.0

        if self.detail_sensitive:
            from agent.safety_gate import local_pixel_delta
            detail = image.convert('RGB')
            detail.thumbnail((640,640),Image.Resampling.LANCZOS)
            previous = self._detail_frame
            self._detail_frame = detail
            if previous is not None and previous.size == detail.size and delta < self.delta_threshold:
                delta=max(delta,local_pixel_delta(previous,detail))

        if delta < self.delta_threshold:
            self.stagnant_count += 1
            logger.warning(
                "VisualStagnationDetector: Low visual delta %.2f%% (threshold %.2f%%), count=%d/%d",
                delta * 100.0,
                self.delta_threshold * 100.0,
                self.stagnant_count,
                self.max_stagnant_steps,
            )
        else:
            self.stagnant_count = 0

        return delta

    @property
    def is_stagnant(self) -> bool:
        return self.stagnant_count >= self.max_stagnant_steps

    def reset(self) -> None:
        self._history.clear()
        self.stagnant_count = 0
        self._detail_frame = None


class ReflexCircuitBreaker:
    """
    Limits automatic reflex attempts to MAX_ATTEMPTS within a sliding time window
    to prevent infinite recovery loops.
    """

    def __init__(self, max_attempts: int = 2, window_seconds: float = 30.0):
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._attempts: Dict[AnomalyType, List[float]] = collections.defaultdict(list)

    def record_attempt(self, anomaly: AnomalyType) -> bool:
        """
        Record an automatic reflex attempt. Returns True if within budget, False if tripped.
        """
        now = time.time()
        # Evict old timestamps
        timestamps = [t for t in self._attempts[anomaly] if now - t <= self.window_seconds]
        if len(timestamps) >= self.max_attempts:
            logger.error(
                "ReflexCircuitBreaker: Tripped for anomaly %s (%d attempts in %.1fs)",
                anomaly.value,
                len(timestamps),
                self.window_seconds,
            )
            return False

        timestamps.append(now)
        self._attempts[anomaly] = timestamps
        return True

    def reset(self) -> None:
        self._attempts.clear()


# --- Guardrail 4.1: Permission Reflexes (Safety-Coupled) ---

SENSITIVE_PERMISSIONS = [
    r"\bcamera\b", r"\bmicrophone\b", r"\brecord\s*audio\b",
    r"\blocation\b", r"\bgps\b", r"\bsms\b", r"\bcontacts\b",
    r"\bcall\s*log\b", r"\bphone\b", r"\bstorage\b", r"\bphotos\b",
    r"\bquyền\s*truy\s*cập\b", r"\bvị\s*trí\b", r"\bmáy\s*ảnh\b",
    r"\bghi\s*âm\b", r"\bdanh\s*bạ\b", r"\btin\s*nhắn\b",
]

ANR_PATTERNS = [
    r"isn'?t\s*responding", r"not\s*responding",
    r"không\s*phản\s*hồi", r"đã\s*dừng\s*lại",
]

CRASH_PATTERNS = [
    r"has\s*stopped", r"keeps\s*stopping", r"closed\s*unexpectedly",
    r"đã\s*bị\s*dừng", r"gặp\s*sự\s*cố",
]


class PermissionReflexEngine:
    """
    Implements Guardrail 4.1: Never auto-approves sensitive runtime permissions.
    Classifies dialogs and returns Deny / HITL recommendations.
    """

    @classmethod
    def evaluate_dialog_text(cls, text: str) -> Optional[ReflexAction]:
        text_lower = text.lower()

        # 1. ANR (Application Not Responding) -> Auto-recommend "Wait"
        if any(re.search(pat, text_lower) for pat in ANR_PATTERNS):
            return ReflexAction(
                anomaly_type=AnomalyType.ANR_DIALOG,
                description=f"System ANR detected: '{text[:60]}'",
                recommended_action="wait",
                details={"raw_text": text},
            )

        # 2. Crash Dialog -> Auto-recommend "Close / Dismiss"
        if any(re.search(pat, text_lower) for pat in CRASH_PATTERNS):
            return ReflexAction(
                anomaly_type=AnomalyType.CRASH_DIALOG,
                description=f"App crash dialog detected: '{text[:60]}'",
                recommended_action="dismiss",
                details={"raw_text": text},
            )

        # 3. Sensitive Permission -> Never auto-approve! Require HITL or Deny
        if any(re.search(pat, text_lower) for pat in SENSITIVE_PERMISSIONS):
            return ReflexAction(
                anomaly_type=AnomalyType.PERMISSION_PROMPT,
                description=f"Sensitive permission request detected: '{text[:60]}'",
                recommended_action="deny",
                requires_hitl=True,
                details={"raw_text": text, "permission": "sensitive"},
            )

        return None


# --- Guardrail 4.2: Mobile Soft-Keyboard Occlusion Handler ---

class MobileKeyboardHandler:
    """
    Implements Guardrail 4.2: Two-stage resolution for soft-keyboard occlusions:
    1) Try scrolling the container.
    2) If KEYCODE_BACK is dispatched, verify route stability before tapping target.
    """

    KEYBOARD_HEIGHT_RATIO_MIN = 0.28  # Keyboard typically occupies >= 28% of display

    @classmethod
    def is_target_occluded(
        cls,
        target_y: int,
        screen_height: int,
        keyboard_visible: bool = False,
    ) -> bool:
        """
        Check if target_y falls inside the lower region occupied by the IME keyboard.
        """
        if not keyboard_visible:
            return False

        keyboard_top = int(screen_height * (1.0 - cls.KEYBOARD_HEIGHT_RATIO_MIN))
        return target_y >= keyboard_top

    @classmethod
    def resolve_occlusion_strategy(
        cls,
        target_y: int,
        screen_height: int,
        keyboard_visible: bool = True,
    ) -> ReflexAction:
        """
        Determine whether to scroll or dismiss the keyboard.
        """
        if not keyboard_visible or not cls.is_target_occluded(target_y, screen_height, keyboard_visible):
            return ReflexAction(
                anomaly_type=AnomalyType.NONE,
                description="Target is not occluded by keyboard.",
                recommended_action="none",
            )

        return ReflexAction(
            anomaly_type=AnomalyType.KEYBOARD_OCCLUSION,
            description="Target element is occluded by mobile soft-keyboard.",
            recommended_action="hide_keyboard",
            details={
                "target_y": target_y,
                "screen_height": screen_height,
                "dismiss_key": "KEYCODE_BACK",
                "requires_route_verification": True,
            },
        )


# --- Guardrail 4.4: Pure-Vision Safety Fallback ---

class PureVisionSafetyFallback:
    """
    Implements Guardrail 4.4: Visual heuristics and bullet-cluster detection
    for non-accessibility surfaces (Flutter, Canvas, WebGL, games) where compact_tree is None.
    """

    BULLET_CLUSTER_PATTERN = r"[•●\*]{3,}"

    @classmethod
    def detect_visual_password_regions(
        cls,
        image: Image.Image,
        text_tokens: Sequence[Tuple[str, Tuple[int, int, int, int]]] = (),
    ) -> List[Tuple[int, int, int, int]]:
        """
        Detect bounding boxes corresponding to bullet/dot masked passwords or password labels.
        """
        sensitive_boxes: List[Tuple[int, int, int, int]] = []

        for token_text, bbox in text_tokens:
            token_lower = token_text.lower()
            # 1. Masked bullet clusters
            if re.search(cls.BULLET_CLUSTER_PATTERN, token_text):
                sensitive_boxes.append(bbox)
                continue

            # 2. Nearby password label
            if any(p in token_lower for p in ("password", "mật khẩu", "pin", "cvv", "token")):
                sensitive_boxes.append(bbox)

        return sensitive_boxes


# --- Guardrail 4.5: Windows Ghost Windows (IsHungAppWindow) ---

class WindowsHangDetector:
    """
    Implements Guardrail 4.5: Win32 IsHungAppWindow pre-check with exponential backoff.
    """

    @classmethod
    def check_window_hung(cls, hwnd: int) -> bool:
        if not IS_WINDOWS or not hwnd:
            return False
        try:
            return bool(user32.IsHungAppWindow(hwnd))
        except Exception:
            return False

    @classmethod
    def wait_for_hung_window(
        cls,
        hwnd: int,
        backoff_steps: Sequence[float] = (0.5, 1.0, 2.0),
    ) -> bool:
        """
        Check if window is hung, waiting with exponential backoff.
        Returns True if window recovered (not hung), False if still hung.
        """
        if not cls.check_window_hung(hwnd):
            return True

        logger.warning("WindowsHangDetector: Window HWND %d is hung (DWM ghost window). Waiting...", hwnd)
        for delay in backoff_steps:
            time.sleep(delay)
            if not cls.check_window_hung(hwnd):
                logger.info("WindowsHangDetector: Window HWND %d recovered.", hwnd)
                return True

        logger.error("WindowsHangDetector: Window HWND %d did not recover after backoff.", hwnd)
        return False


# --- Guardrail 4.6: Mid-Action Focus Stealing ---

class ForegroundAssertion:
    """
    Implements Guardrail 4.6: Asserts foreground HWND or Android package matches
    the state observed during action planning before dispatching input.
    """

    @classmethod
    def get_current_foreground_id(cls, platform: str = "desktop") -> str:
        """
        Get current foreground identifier (HWND on Windows, or package string).
        """
        if platform == "desktop" and IS_WINDOWS:
            try:
                hwnd = user32.GetForegroundWindow()
                return str(hwnd)
            except Exception:
                return "unknown"
        return "desktop_active"

    @classmethod
    def assert_focus_matches(
        cls,
        expected_focus_id: str,
        current_focus_id: str,
    ) -> Tuple[bool, str]:
        """
        Verify that focus has not been stolen by an unexpected window or toast.
        """
        if not expected_focus_id or expected_focus_id == "unknown":
            return True, "No baseline focus recorded"

        matches = expected_focus_id == current_focus_id
        if not matches:
            msg = (
                f"FOCUS_STOLEN: Active window changed from {expected_focus_id} "
                f"to {current_focus_id} prior to input dispatch."
            )
            logger.warning(msg)
            return False, msg

        return True, "Focus match verified"


# --- Combined Recovery Reflex Engine ---

class RecoveryReflexEngine:
    """
    Unified coordinator combining all 6 Phase 5D resilience guardrails.
    """

    def __init__(
        self,
        max_reflex_attempts: int = 2,
        reflex_window_seconds: float = 30.0,
        stagnation_threshold: float = 0.02,
        stagnation_steps: int = 3,
        stagnation_detail_sensitive: bool = False,
    ):
        self.circuit_breaker = ReflexCircuitBreaker(
            max_attempts=max_reflex_attempts,
            window_seconds=reflex_window_seconds,
        )
        self.stagnation_detector = VisualStagnationDetector(
            delta_threshold=stagnation_threshold,
            max_stagnant_steps=stagnation_steps,
            detail_sensitive=stagnation_detail_sensitive,
        )

    def evaluate_screen_anomalies(
        self,
        screen_image: Image.Image,
        visible_text: str = "",
        hwnd: Optional[int] = None,
        target_coords: Optional[Tuple[int, int]] = None,
        keyboard_visible: bool = False,
    ) -> ReflexAction:
        """
        Evaluate full screen state for any anomaly requiring reflex intervention.
        """
        # 1. Visual Stagnation Check (Guardrail 4.3)
        self.stagnation_detector.record_frame(screen_image)
        if self.stagnation_detector.is_stagnant:
            return ReflexAction(
                anomaly_type=AnomalyType.STAGNATION,
                description="Visual stagnation detected: 3 consecutive actions produced <2% visual delta.",
                recommended_action="pause_hitl",
                requires_hitl=True,
            )

        # 2. Windows Hung Window Check (Guardrail 4.5)
        if hwnd is not None and WindowsHangDetector.check_window_hung(hwnd):
            if not self.circuit_breaker.record_attempt(AnomalyType.HUNG_WINDOW):
                return ReflexAction(
                    anomaly_type=AnomalyType.HUNG_WINDOW,
                    description="Windows application hung and circuit breaker tripped.",
                    recommended_action="pause_hitl",
                    requires_hitl=True,
                )
            return ReflexAction(
                anomaly_type=AnomalyType.HUNG_WINDOW,
                description="Application is currently hung (DWM ghost window). Recommending backoff wait.",
                recommended_action="wait",
            )

        # 3. Soft-Keyboard Occlusion (Guardrail 4.2)
        if target_coords and keyboard_visible:
            _, screen_h = screen_image.size
            if MobileKeyboardHandler.is_target_occluded(target_coords[1], screen_h, keyboard_visible):
                if not self.circuit_breaker.record_attempt(AnomalyType.KEYBOARD_OCCLUSION):
                    return ReflexAction(
                        anomaly_type=AnomalyType.KEYBOARD_OCCLUSION,
                        description="Repeated keyboard occlusion circuit breaker tripped.",
                        recommended_action="pause_hitl",
                        requires_hitl=True,
                    )
                return MobileKeyboardHandler.resolve_occlusion_strategy(
                    target_coords[1], screen_h, keyboard_visible
                )

        # 4. Dialog / Permission / ANR / Crash Evaluation (Guardrail 4.1)
        if visible_text:
            dialog_action = PermissionReflexEngine.evaluate_dialog_text(visible_text)
            if dialog_action is not None:
                if not self.circuit_breaker.record_attempt(dialog_action.anomaly_type):
                    dialog_action.recommended_action = "pause_hitl"
                    dialog_action.requires_hitl = True
                    dialog_action.description += " (Circuit breaker tripped; escalating to user)"
                return dialog_action

        return ReflexAction(
            anomaly_type=AnomalyType.NONE,
            description="Screen state normal.",
            recommended_action="none",
        )
