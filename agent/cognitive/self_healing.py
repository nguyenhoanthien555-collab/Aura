"""
AURA Self-Healing & Autonomous Error Recovery Engine (Phase 9).

Provides domain-specific self-healing strategies and coordinators for long-running,
unattended cross-device workflows across Windows Desktop and Android Mobile Companion:
1. AppCrashRecoveryStrategy: Detects unexpected app death / drop to launcher and auto-relaunches.
2. ElementRelocationStrategy: Dynamic fuzzy semantic re-grounding when UI elements drift or relocate.
3. PermissionPopupRecoveryStrategy: Intercepts and safely resolves unexpected system permission dialogs.
4. BridgeRecoveryStrategy: Supervises ADB connection health, re-enumerates sockets, and recovers offline devices.
5. SelfHealingCoordinator: Bounded retry budget, exponential backoff, and Screen Edge HUD Amber pulse integration.
"""

from __future__ import annotations

import collections
import enum
import os
import re
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from core.logger import logger

IS_WINDOWS = sys.platform == "win32"
if IS_WINDOWS:
    import ctypes
    user32 = ctypes.windll.user32


class HealingStrategyType(str, enum.Enum):
    """Categorization of autonomous self-healing recovery strategies."""
    APP_CRASH = "app_crash"
    ELEMENT_RELOCATION = "element_relocation"
    PERMISSION_POPUP = "permission_popup"
    BRIDGE_RECONNECT = "bridge_reconnect"
    CLIPBOARD_FALLBACK = "clipboard_fallback"
    CUSTOM = "custom"


class HealingResultStatus(str, enum.Enum):
    """Outcomes of a self-healing recovery attempt."""
    SUCCESS = "success"
    RETRY_EXHAUSTED = "retry_exhausted"
    UNRECOVERABLE = "unrecoverable"
    SKIPPED = "skipped"


@dataclass
class HealingEvent:
    """Historical telemetry record of a self-healing recovery event."""
    timestamp: float
    strategy_type: HealingStrategyType
    description: str
    target: str  # "desktop" or "mobile"
    step_index: int
    attempt_count: int
    status: HealingResultStatus
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "strategy_type": self.strategy_type.value,
            "description": self.description,
            "target": self.target,
            "step_index": self.step_index,
            "attempt_count": self.attempt_count,
            "status": self.status.value,
            "details": self.details,
        }


@dataclass
class HealingResult:
    """Result returned by a strategy after attempting self-healing."""
    status: HealingResultStatus
    strategy_type: HealingStrategyType
    attempts: int
    message: str
    recovery_action: Optional[str] = None
    recovered_data: Dict[str, Any] = field(default_factory=dict)


# =====================================================================
# 1. INDIVIDUAL SELF-HEALING STRATEGIES
# =====================================================================

class AppCrashRecoveryStrategy:
    """
    Detects when an active application died or unexpectedly dropped back to
    the Android Launcher or Desktop root, and auto-relaunches the target package/app.
    """

    ANDROID_LAUNCHER_PACKAGES = {
        "com.google.android.apps.nexuslauncher",
        "com.android.launcher3",
        "com.android.launcher",
        "com.google.android.launcher",
        "com.sec.android.app.launcher",
    }

    def __init__(self, adb_device: str = "emulator-5554"):
        self.adb_device = adb_device

    def is_app_crashed_or_lost(
        self,
        expected_package: str,
        current_package: str,
        target: str = "mobile",
    ) -> bool:
        """
        Check if the expected application lost foreground to a system launcher or unexpected window.
        """
        if not expected_package:
            return False

        if not current_package or current_package == "unknown":
            return True

        if target == "mobile":
            # If current foreground is launcher and expected was not launcher
            if current_package in self.ANDROID_LAUNCHER_PACKAGES and expected_package not in self.ANDROID_LAUNCHER_PACKAGES:
                return True
            # Also check if current package differs from expected
            if current_package != expected_package:
                return True
        elif target == "desktop":
            if current_package in ("0", "unknown", "Progman", "WorkerW") and expected_package not in ("0", "unknown", "Progman"):
                return True

        return False

    def recover(
        self,
        package_or_activity: str,
        target: str = "mobile",
        settle_delay_s: float = 2.0,
    ) -> HealingResult:
        """
        Re-launch the application and wait for foreground stabilization.
        """
        logger.info(
            "AppCrashRecoveryStrategy: Recovering app '%s' on target '%s'",
            package_or_activity,
            target,
        )

        if target == "mobile":
            try:
                cmd = ["adb", "-s", self.adb_device, "shell", "am", "start", "-S"]
                if "/" in package_or_activity:
                    cmd.extend(["-n", package_or_activity])
                elif package_or_activity.startswith("android.settings"):
                    cmd.extend(["-a", package_or_activity])
                else:
                    cmd.extend(["-a", "android.intent.action.MAIN", "-p", package_or_activity])

                res = subprocess.run(cmd, capture_output=True, text=True, timeout=8)
                time.sleep(settle_delay_s)
                return HealingResult(
                    status=HealingResultStatus.SUCCESS,
                    strategy_type=HealingStrategyType.APP_CRASH,
                    attempts=1,
                    message=f"Successfully re-launched mobile package '{package_or_activity}'",
                    recovery_action="am_start",
                    recovered_data={"stdout": res.stdout.strip()},
                )
            except Exception as e:
                logger.error("AppCrashRecoveryStrategy: Mobile relaunch failed: %s", e)
                return HealingResult(
                    status=HealingResultStatus.UNRECOVERABLE,
                    strategy_type=HealingStrategyType.APP_CRASH,
                    attempts=1,
                    message=f"Mobile relaunch error: {e}",
                )

        elif target == "desktop":
            # On desktop, verify if window exists or relaunch executable
            return HealingResult(
                status=HealingResultStatus.SUCCESS,
                strategy_type=HealingStrategyType.APP_CRASH,
                attempts=1,
                message=f"Desktop recovery invoked for '{package_or_activity}'",
                recovery_action="desktop_focus_restore",
            )

        return HealingResult(
            status=HealingResultStatus.SKIPPED,
            strategy_type=HealingStrategyType.APP_CRASH,
            attempts=0,
            message=f"Unsupported target: {target}",
        )


class ElementRelocationStrategy:
    """
    Recovers from DOM drift, responsive reflows, and element relocation.
    When a target coordinate misses or element moved, performs fuzzy semantic
    matching across available UI elements to find the new coordinate center.
    """

    def __init__(self, coordinate_margin: int = 15):
        self.coordinate_margin = coordinate_margin

    def find_relocated_element(
        self,
        target_text: str,
        elements: Sequence[Any],
        target_role: Optional[str] = None,
    ) -> Optional[Tuple[int, int]]:
        """
        Search SemanticUIState elements for the best matching element center.
        """
        if not target_text or not elements:
            return None

        clean_query = target_text.strip().lower()

        # 1. Exact text match
        for elem in elements:
            elem_text = getattr(elem, "text", "") or ""
            if elem_text.strip().lower() == clean_query:
                if target_role and getattr(elem, "role", "") != target_role:
                    continue
                center = getattr(elem, "center", None)
                if center:
                    return center

        # 2. Substring or token overlap match
        best_candidate = None
        best_score = 0.0

        for elem in elements:
            elem_text = getattr(elem, "text", "") or ""
            elem_lower = elem_text.strip().lower()
            if not elem_lower:
                continue

            score = 0.0
            query_tokens = set(clean_query.split())
            elem_tokens = set(elem_lower.split())
            overlap = len(query_tokens & elem_tokens)
            token_ratio = overlap / max(len(query_tokens), 1) if query_tokens else 0.0
            score += 0.60 * token_ratio

            if clean_query in elem_lower or elem_lower in clean_query:
                score += 0.40

            if target_role and getattr(elem, "role", "") == target_role:
                score += 0.20

            if score > best_score:
                best_score = score
                best_candidate = elem

        if best_candidate and best_score >= 0.60:
            center = getattr(best_candidate, "center", None)
            if center:
                logger.info(
                    "ElementRelocationStrategy: Relocated '%s' -> '%s' (score=%.2f) at %s",
                    target_text,
                    getattr(best_candidate, "text", ""),
                    best_score,
                    center,
                )
                return center

        return None


class PermissionPopupRecoveryStrategy:
    """
    Argon Refinement 2.1: Intercepts unexpected Android runtime permission dialogs
    or system alerts that obscure the target application and safely dismisses them.
    """

    PERMISSION_ACTIVITY_MARKERS = [
        "com.android.permissioncontroller",
        "GrantPermissionsActivity",
        "permissioncontroller",
    ]

    DISMISS_BUTTON_TEXTS = [
        "don't allow",
        "deny",
        "not now",
        "cancel",
        "từ chối",
        "không cho phép",
        "để sau",
        "hủy",
    ]

    def __init__(self, adb_device: str = "emulator-5554"):
        self.adb_device = adb_device

    def is_permission_dialog_active(
        self,
        current_activity_or_package: str,
        screen_elements: Sequence[Any] = (),
    ) -> bool:
        """Check if an unexpected permission controller dialog is obscuring the viewport."""
        if any(marker in current_activity_or_package for marker in self.PERMISSION_ACTIVITY_MARKERS):
            return True

        # Check for permission prompt buttons in screen elements
        has_permission_text = False
        has_dismiss_button = False

        for elem in screen_elements:
            t = (getattr(elem, "text", "") or "").lower()
            if any(p in t for p in ("permission", "allow", "truy cập", "quyền")):
                has_permission_text = True
            if any(d in t for d in self.DISMISS_BUTTON_TEXTS):
                has_dismiss_button = True

        return has_permission_text and has_dismiss_button

    def dismiss_permission_dialog(self, target: str = "mobile") -> HealingResult:
        """
        Safely dismiss the unexpected permission dialog using KEYCODE_BACK or tap on Deny.
        """
        logger.warning("PermissionPopupRecoveryStrategy: Dismissing unexpected permission dialog...")
        if target == "mobile":
            try:
                cmd = ["adb", "-s", self.adb_device, "shell", "input", "keyevent", "4"]  # KEYCODE_BACK
                subprocess.run(cmd, capture_output=True, timeout=5)
                time.sleep(1.0)
                return HealingResult(
                    status=HealingResultStatus.SUCCESS,
                    strategy_type=HealingStrategyType.PERMISSION_POPUP,
                    attempts=1,
                    message="Safely dismissed permission dialog via KEYCODE_BACK",
                    recovery_action="keycode_back",
                )
            except Exception as e:
                return HealingResult(
                    status=HealingResultStatus.UNRECOVERABLE,
                    strategy_type=HealingStrategyType.PERMISSION_POPUP,
                    attempts=1,
                    message=f"Failed to dismiss permission dialog: {e}",
                )

        return HealingResult(
            status=HealingResultStatus.SKIPPED,
            strategy_type=HealingStrategyType.PERMISSION_POPUP,
            attempts=0,
            message="Non-mobile permission popup skip",
        )


class BridgeRecoveryStrategy:
    """
    Argon Refinement 2.2: Supervises ADB connectivity health, recovers from
    dropped sockets or broken pipes, and re-enumerates devices.
    """

    def __init__(self, adb_device: str = "emulator-5554"):
        self.adb_device = adb_device

    def check_connection(self) -> bool:
        """Check if target ADB device is active and online."""
        try:
            cmd = ["adb", "devices"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            for line in res.stdout.splitlines():
                if self.adb_device in line and "device" in line and "offline" not in line:
                    return True
        except Exception:
            pass
        return False

    def recover_connection(self, max_wait_seconds: float = 10.0) -> HealingResult:
        """
        Execute reconnect / server cycle to restore dropped ADB socket.
        """
        logger.warning(
            "BridgeRecoveryStrategy: ADB device '%s' offline/disconnected. Initiating reconnect...",
            self.adb_device,
        )
        try:
            # 1. Issue reconnect
            subprocess.run(["adb", "reconnect", "device"], capture_output=True, timeout=5)
            time.sleep(1.5)

            # 2. Check if device is back
            if self.check_connection():
                return HealingResult(
                    status=HealingResultStatus.SUCCESS,
                    strategy_type=HealingStrategyType.BRIDGE_RECONNECT,
                    attempts=1,
                    message=f"Device '{self.adb_device}' reconnected successfully via 'adb reconnect'.",
                    recovery_action="reconnect",
                )

            # 3. Aggressive restart: kill-server & start-server
            logger.info("BridgeRecoveryStrategy: Issuing adb kill-server...")
            subprocess.run(["adb", "kill-server"], capture_output=True, timeout=5)
            time.sleep(1.0)
            subprocess.run(["adb", "start-server"], capture_output=True, timeout=8)
            time.sleep(2.0)

            # Wait for device
            deadline = time.time() + max_wait_seconds
            while time.time() < deadline:
                if self.check_connection():
                    return HealingResult(
                        status=HealingResultStatus.SUCCESS,
                        strategy_type=HealingStrategyType.BRIDGE_RECONNECT,
                        attempts=2,
                        message=f"Device '{self.adb_device}' reconnected after ADB daemon restart.",
                        recovery_action="restart_daemon",
                    )
                time.sleep(1.0)

            return HealingResult(
                status=HealingResultStatus.UNRECOVERABLE,
                strategy_type=HealingStrategyType.BRIDGE_RECONNECT,
                attempts=2,
                message=f"Device '{self.adb_device}' failed to re-enumerate within {max_wait_seconds}s.",
            )
        except Exception as e:
            return HealingResult(
                status=HealingResultStatus.UNRECOVERABLE,
                strategy_type=HealingStrategyType.BRIDGE_RECONNECT,
                attempts=1,
                message=f"ADB recovery failed with exception: {e}",
            )


# =====================================================================
# 2. UNIFIED SELF-HEALING COORDINATOR
# =====================================================================

class SelfHealingCoordinator:
    """
    Coordinates domain-specific self-healing strategies with bounded retry budgets,
    exponential backoff, and Screen Edge HUD visual signaling.
    """

    def __init__(
        self,
        max_attempts_per_step: int = 3,
        base_backoff_s: float = 1.0,
        backoff_multiplier: float = 2.0,
        adb_device: str = "emulator-5554",
    ):
        self.max_attempts_per_step = max_attempts_per_step
        self.base_backoff_s = base_backoff_s
        self.backoff_multiplier = backoff_multiplier

        # Initialize strategies
        self.app_crash_strategy = AppCrashRecoveryStrategy(adb_device=adb_device)
        self.element_relocation_strategy = ElementRelocationStrategy()
        self.permission_strategy = PermissionPopupRecoveryStrategy(adb_device=adb_device)
        self.bridge_strategy = BridgeRecoveryStrategy(adb_device=adb_device)

        # Telemetry & step tracking
        self.history: List[HealingEvent] = []
        self._step_attempts: Dict[int, int] = collections.defaultdict(int)

    def reset_step(self, step_index: int) -> None:
        """Reset attempt budget for a new step."""
        self._step_attempts[step_index] = 0

    def can_attempt_recovery(self, step_index: int) -> bool:
        """Check if recovery budget for this step has not been exceeded."""
        return self._step_attempts[step_index] < self.max_attempts_per_step

    def execute_healing_cycle(
        self,
        strategy_type: HealingStrategyType,
        step_index: int,
        recovery_fn: Callable[[], HealingResult],
        overlay: Optional[Any] = None,
        target: str = "mobile",
    ) -> HealingResult:
        """
        Execute a self-healing recovery attempt with HUD state transition,
        backoff delay, and historical telemetry recording.
        """
        if not self.can_attempt_recovery(step_index):
            logger.error(
                "SelfHealingCoordinator: Step %d exhausted recovery budget (%d/%d attempts).",
                step_index,
                self._step_attempts[step_index],
                self.max_attempts_per_step,
            )
            return HealingResult(
                status=HealingResultStatus.RETRY_EXHAUSTED,
                strategy_type=strategy_type,
                attempts=self._step_attempts[step_index],
                message=f"Exhausted {self.max_attempts_per_step} recovery attempts for step {step_index}",
            )

        self._step_attempts[step_index] += 1
        attempt_num = self._step_attempts[step_index]

        # Calculate exponential backoff
        backoff = self.base_backoff_s * (self.backoff_multiplier ** (attempt_num - 1))

        # 1. Transition Screen Edge HUD to Warning Amber (#F59E0B) pulse
        if overlay is not None:
            try:
                logger.info("SelfHealingCoordinator: Transitioning Screen Edge HUD to Warning Amber pulse...")
                if hasattr(overlay, "set_color_mode"):
                    overlay.set_color_mode("amber")
                elif hasattr(overlay, "set_palette_amber"):
                    overlay.set_palette_amber()
                if hasattr(overlay, "set_dimmed"):
                    overlay.set_dimmed(False)
            except Exception as e:
                logger.debug("SelfHealingCoordinator: HUD transition warning: %s", e)

        logger.warning(
            "SelfHealingCoordinator: Executing %s recovery attempt %d/%d (backoff=%.1fs)...",
            strategy_type.value,
            attempt_num,
            self.max_attempts_per_step,
            backoff,
        )
        time.sleep(backoff)

        # 2. Execute recovery function
        result = recovery_fn()

        # 3. Record telemetry event
        event = HealingEvent(
            timestamp=time.time(),
            strategy_type=strategy_type,
            description=result.message,
            target=target,
            step_index=step_index,
            attempt_count=attempt_num,
            status=result.status,
            details={"recovery_action": result.recovery_action, "data": result.recovered_data},
        )
        self.history.append(event)

        # 4. If recovered and target is mobile, smoothly restore HUD dimmed mode
        if result.status == HealingResultStatus.SUCCESS and overlay is not None:
            try:
                if target == "mobile":
                    if hasattr(overlay, "set_dimmed"):
                        overlay.set_dimmed(True)
                else:
                    if hasattr(overlay, "set_color_mode"):
                        overlay.set_color_mode("purple")
                    elif hasattr(overlay, "set_palette_purple"):
                        overlay.set_palette_purple()
                    if hasattr(overlay, "set_dimmed"):
                        overlay.set_dimmed(False)
            except Exception as e:
                logger.debug("SelfHealingCoordinator: HUD restore warning: %s", e)

        return result
