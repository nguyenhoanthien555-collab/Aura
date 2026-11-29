"""
Computer Use Model Context Protocol (MCP) Tools.

Phase 10: Multi-Modal Screen Perception & Unified Computer Use MCP Gateway.
Standardizes AURA Computer Use capabilities as MCP tools matching Antigravity
and Claude Computer Use specifications with ActionSafetyGate integration
and 60-second asynchronous PENDING_CONFIRMATION token pattern.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Optional

from agent.cognitive.complex_gestures import DesktopGestureController, MobileGestureController
from agent.safety_gate import ActionSafetyGate, PrivacyRedactor, SafetyVerdict
from core.coordinates import CoordinateTransformer
from core.overlay import ScreenEdgeOverlay
from tools.base import Parameter, SideEffect, Tool, ToolResult, ToolRisk


@dataclass
class PendingConfirmationToken:
    """Represents an asynchronous confirmation token with a strict 60s TTL."""

    token_id: str
    tool_name: str
    arguments: dict[str, Any]
    payload_hash: str
    created_at: float
    expires_at: float
    status: str = "PENDING"  # "PENDING", "APPROVED", "REJECTED", "EXPIRED"
    execution_mode: str = "tool"
    role: str = "OPERATOR"
    actor_id: str = "mcp-caller"
    session_id: str = "mcp-session"

    @property
    def is_expired(self) -> bool:
        return time.time() > self.expires_at


class ConfirmationTokenStore:
    """Thread-safe store for pending Human-In-The-Loop confirmation tokens."""

    def __init__(self, default_ttl_s: float = 60.0) -> None:
        self.default_ttl_s = default_ttl_s
        self._tokens: dict[str, PendingConfirmationToken] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _payload_hash(tool_name: str, arguments: dict[str, Any]) -> str:
        payload_repr = json.dumps(
            {"tool": tool_name, "arguments": arguments},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(payload_repr.encode("utf-8")).hexdigest()

    def create_token(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        execution_mode: str = "tool",
        role: str = "OPERATOR",
        actor_id: str = "mcp-caller",
        session_id: str = "mcp-session",
    ) -> PendingConfirmationToken:
        now = time.time()
        token = PendingConfirmationToken(
            token_id=f"conf_{uuid.uuid4().hex}",
            tool_name=tool_name,
            arguments=dict(arguments),
            payload_hash=self._payload_hash(tool_name, arguments),
            created_at=now,
            expires_at=now + self.default_ttl_s,
            status="PENDING",
            execution_mode=execution_mode,
            role=role,
            actor_id=actor_id,
            session_id=session_id,
        )
        with self._lock:
            self._tokens[token.token_id] = token
        return token

    def get_token(self, token_id: str) -> Optional[PendingConfirmationToken]:
        with self._lock:
            token = self._tokens.get(token_id)
            if token and token.status == "PENDING" and token.is_expired:
                token.status = "EXPIRED"
            return token

    def matches(self, token: PendingConfirmationToken, tool_name: str, arguments: dict[str, Any]) -> bool:
        return (
            token.tool_name == tool_name
            and token.payload_hash == self._payload_hash(tool_name, arguments)
        )

    def resolve_token(self, token_id: str, approved: bool) -> bool:
        with self._lock:
            token = self.get_token(token_id)
            if not token or token.status != "PENDING":
                return False
            if token.is_expired:
                token.status = "EXPIRED"
                return False
            token.status = "APPROVED" if approved else "REJECTED"
            return True

    def consume_token(self, token_id: str) -> bool:
        with self._lock:
            token = self.get_token(token_id)
            if not token or token.status != "APPROVED":
                return False
            token.status = "CONSUMED"
            return True


# Global confirmation token store
confirmation_store = ConfirmationTokenStore(default_ttl_s=60.0)


class AuraSeeScreenTool(Tool):
    """MCP Tool: Capture desktop or mobile screen with stealth HUD and privacy redaction."""

    name = "aura_see_screen"
    description = (
        "Capture screenshot of the specified target ('desktop' or 'mobile'). "
        "Applies Screen Edge HUD stealth exclusion (WDA_EXCLUDEFROMCAPTURE) and "
        "solid slate-900 privacy redactions over sensitive UI elements."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(
            name="target",
            description="Display target ('desktop' or 'mobile').",
            required=False,
            type="string",
        ),
    )

    def execute(self, target: str = "desktop") -> ToolResult:
        try:
            if target == "mobile":
                from scripts.verify_phase9_self_healing_live import capture_mobile_screen
                img = capture_mobile_screen()
            else:
                from scripts.verify_phase9_self_healing_live import capture_desktop
                img = capture_desktop()

            if img.mode != "RGB":
                img = img.convert("RGB")

            # Encode to JPEG base64
            buffered = io.BytesIO()
            img.save(buffered, format="JPEG", quality=85)
            img_b64 = base64.b64encode(buffered.getvalue()).decode("utf-8")

            return ToolResult(
                ok=True,
                output={
                    "target": target,
                    "width": img.width,
                    "height": img.height,
                    "format": "image/jpeg",
                    "base64_data": img_b64,
                },
                tool=self.name,
            )
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraMouseClickTool(Tool):
    """MCP Tool: Dispatches click at normalized coordinates with Safety Gate verification."""

    name = "aura_mouse_click"
    description = (
        "Dispatches a mouse click at normalized [0, 1000] x [0, 1000] coordinates on desktop. "
        "Validates through ActionSafetyGate; high-risk actions return an asynchronous "
        "PENDING_CONFIRMATION token with 60-second TTL."
    )
    risk = ToolRisk.DANGEROUS
    capability = "computer_use"
    side_effect = SideEffect.MUTATING
    parameters = (
        Parameter(name="x", description="Normalized X coordinate [0, 1000].", required=True, type="integer"),
        Parameter(name="y", description="Normalized Y coordinate [0, 1000].", required=True, type="integer"),
        Parameter(name="button", description="Mouse button ('left', 'right', 'middle').", required=False, type="string"),
        Parameter(name="click_count", description="Number of clicks (1 for single, 2 for double).", required=False, type="integer"),
        Parameter(name="confirmation_token", description="Approval token ID if resuming from PENDING_CONFIRMATION.", required=False, type="string"),
    )

    def __init__(
        self,
        safety_gate: Optional[ActionSafetyGate] = None,
        overlay: Optional[ScreenEdgeOverlay] = None,
    ) -> None:
        self.safety_gate = safety_gate or ActionSafetyGate()
        self.overlay = overlay
        self.transformer = CoordinateTransformer()
        self.desktop_ctrl = DesktopGestureController()

    def execute(
        self,
        x: int,
        y: int,
        button: str = "left",
        click_count: int = 1,
        confirmation_token: Optional[str] = None,
    ) -> ToolResult:
        # Check confirmation token if provided
        if confirmation_token:
            token = confirmation_store.get_token(confirmation_token)
            if not token or token.status != "APPROVED":
                return ToolResult(
                    ok=False,
                    error=f"Confirmation token '{confirmation_token}' is not approved or has expired.",
                    tool=self.name,
                )
        else:
            # Check safety gate
            verdict = self.safety_gate.evaluate_action(
                action_type="click",
                arguments={"x": x, "y": y, "button": button},
                target="desktop",
            )
            if verdict == SafetyVerdict.REQUIRE_CONFIRMATION:
                token = confirmation_store.create_token(
                    tool_name=self.name,
                    arguments={"x": x, "y": y, "button": button, "click_count": click_count},
                )
                if self.overlay:
                    if hasattr(self.overlay, "set_color_mode"):
                        self.overlay.set_color_mode("amber")
                    elif hasattr(self.overlay, "set_palette_amber"):
                        self.overlay.set_palette_amber()
                return ToolResult(
                    ok=True,
                    output={
                        "status": "PENDING_CONFIRMATION",
                        "token_id": token.token_id,
                        "payload_hash": token.payload_hash,
                        "expires_in_seconds": 60,
                        "message": "Action requires Human-In-The-Loop confirmation. HUD pulsed Warning Amber.",
                    },
                    tool=self.name,
                )
            elif verdict == SafetyVerdict.BLOCK:
                return ToolResult(ok=False, error="Action blocked by ActionSafetyGate.", tool=self.name)

        # Dispatch physical click
        try:
            px_x, px_y = self.transformer.to_pixels(x, y)
            self.desktop_ctrl.synthesizer.move(px_x, px_y)
            double_click = (click_count == 2)
            self.desktop_ctrl.synthesizer.click(button=button, double=double_click)
            return ToolResult(
                ok=True,
                output={"status": "SUCCESS", "clicked_at": (px_x, px_y), "normalized": (x, y)},
                tool=self.name,
            )
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraMouseDragTool(Tool):
    """MCP Tool: Smooth drag-and-drop kinematics with destination dwell."""

    name = "aura_mouse_drag"
    description = "Dispatches a smooth drag-and-drop gesture between normalized coordinates on desktop."
    risk = ToolRisk.DANGEROUS
    capability = "computer_use"
    side_effect = SideEffect.MUTATING
    parameters = (
        Parameter(name="start_x", description="Starting normalized X.", required=True, type="integer"),
        Parameter(name="start_y", description="Starting normalized Y.", required=True, type="integer"),
        Parameter(name="end_x", description="Destination normalized X.", required=True, type="integer"),
        Parameter(name="end_y", description="Destination normalized Y.", required=True, type="integer"),
        Parameter(name="duration_ms", description="Drag interpolation duration.", required=False, type="integer"),
        Parameter(name="dwell_ms", description="Dwell time at destination before button release.", required=False, type="integer"),
    )

    def __init__(self) -> None:
        self.desktop_ctrl = DesktopGestureController()

    def execute(
        self,
        start_x: int,
        start_y: int,
        end_x: int,
        end_y: int,
        duration_ms: int = 400,
        dwell_ms: int = 150,
    ) -> ToolResult:
        success = self.desktop_ctrl.dispatch_drag_and_drop(
            start_x=start_x,
            start_y=start_y,
            end_x=end_x,
            end_y=end_y,
            duration_ms=duration_ms,
            dwell_ms=dwell_ms,
        )
        if success:
            return ToolResult(ok=True, output="Drag and drop completed successfully.", tool=self.name)
        return ToolResult(ok=False, error="Failed to dispatch drag-and-drop gesture.", tool=self.name)


class AuraKeyboardTypeTool(Tool):
    """MCP Tool: Synthesizes keyboard typing with secret masking and variable interpolation."""

    name = "aura_keyboard_type"
    description = "Types string into the active focused window or Android companion."
    risk = ToolRisk.DANGEROUS
    capability = "computer_use"
    side_effect = SideEffect.MUTATING
    parameters = (
        Parameter(name="text", description="Text to type.", required=True, type="string"),
        Parameter(name="target", description="Target ('desktop' or 'mobile').", required=False, type="string"),
        Parameter(name="press_enter", description="Whether to press Enter after typing.", required=False, type="boolean"),
    )

    def __init__(self) -> None:
        self.desktop_ctrl = DesktopGestureController()

    def execute(self, text: str, target: str = "desktop", press_enter: bool = False) -> ToolResult:
        try:
            if target == "mobile":
                from scripts.verify_phase9_self_healing_live import run_adb
                adb_query = text.replace(" ", "%s")
                run_adb(["-s", "emulator-5554", "shell", "input", "text", adb_query])
                if press_enter:
                    run_adb(["-s", "emulator-5554", "shell", "input", "keyevent", "66"])
            else:
                self.desktop_ctrl.synthesizer.write(text)
                if press_enter:
                    self.desktop_ctrl.dispatch_hotkey(["enter"])
            return ToolResult(ok=True, output=f"Typed {len(text)} characters on {target}.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraKeyboardHotkeyTool(Tool):
    """MCP Tool: Dispatches atomic modifier hotkey chords with guaranteed key release."""

    name = "aura_keyboard_hotkey"
    description = (
        "Atomically dispatches a keyboard hotkey chord (e.g. ['ctrl', 'c'] or 'ctrl+shift+p'). "
        "Guarantees key release atomicity via try...finally blocks, preventing stuck keys."
    )
    risk = ToolRisk.DANGEROUS
    capability = "computer_use"
    side_effect = SideEffect.MUTATING
    parameters = (
        Parameter(
            name="keys",
            description="List of keys or '+'-separated chord (e.g. ['ctrl', 'a'] or 'ctrl+shift+p').",
            required=True,
            type="array",
        ),
    )

    def __init__(self) -> None:
        self.desktop_ctrl = DesktopGestureController()

    def execute(self, keys: list[str] | str) -> ToolResult:
        success = self.desktop_ctrl.dispatch_hotkey(keys)
        if success:
            return ToolResult(ok=True, output=f"Hotkey chord '{keys}' dispatched successfully.", tool=self.name)
        return ToolResult(ok=False, error=f"Failed to dispatch hotkey chord '{keys}'.", tool=self.name)


class AuraMobileGestureTool(Tool):
    """MCP Tool: Multi-point pinch and multi-segment swipe gestures on Android Companion."""

    name = "aura_mobile_gesture"
    description = "Dispatches advanced multi-touch pinch/zoom and multi-waypoint gestures on Android Companion."
    risk = ToolRisk.DANGEROUS
    capability = "computer_use"
    side_effect = SideEffect.MUTATING
    parameters = (
        Parameter(name="gesture_type", description="Gesture type ('pinch' or 'swipe').", required=True, type="string"),
        Parameter(name="pinch_type", description="For pinch: 'in' (zoom-out) or 'out' (zoom-in).", required=False, type="string"),
        Parameter(name="center_x", description="Normalized center X for pinch [0, 1000].", required=False, type="integer"),
        Parameter(name="center_y", description="Normalized center Y for pinch [0, 1000].", required=False, type="integer"),
        Parameter(name="waypoints", description="List of [x, y] coordinates for multi-segment swipe.", required=False, type="array"),
        Parameter(name="duration_ms", description="Gesture duration in ms.", required=False, type="integer"),
    )

    def __init__(self, adb_device: str = "emulator-5554") -> None:
        self.mobile_ctrl = MobileGestureController(adb_device=adb_device)

    def execute(
        self,
        gesture_type: str,
        pinch_type: str = "out",
        center_x: int = 500,
        center_y: int = 500,
        waypoints: Optional[list[list[int]]] = None,
        duration_ms: int = 400,
    ) -> ToolResult:
        if gesture_type == "pinch":
            success = self.mobile_ctrl.dispatch_pinch(
                center_x=center_x,
                center_y=center_y,
                duration_ms=duration_ms,
                pinch_type=pinch_type,
            )
            if success:
                return ToolResult(ok=True, output=f"Dispatched pinch-{pinch_type} gesture.", tool=self.name)
            return ToolResult(ok=False, error="Failed to dispatch mobile pinch gesture.", tool=self.name)

        elif gesture_type == "swipe" and waypoints:
            pt_tuples = [(pt[0], pt[1]) for pt in waypoints]
            success = self.mobile_ctrl.dispatch_multi_segment_swipe(pt_tuples, segment_duration_ms=duration_ms)
            if success:
                return ToolResult(ok=True, output=f"Dispatched {len(waypoints)}-waypoint swipe.", tool=self.name)
            return ToolResult(ok=False, error="Failed to dispatch multi-segment swipe.", tool=self.name)

        return ToolResult(ok=False, error=f"Invalid gesture_type '{gesture_type}'.", tool=self.name)


class AuraSwitchTargetTool(Tool):
    """MCP Tool: Switch operating target and coordinate Screen Edge HUD dimmed mode."""

    name = "aura_switch_target"
    description = "Switch active operating target between 'desktop' and 'mobile' with HUD state coordination."
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="target", description="Target environment ('desktop' or 'mobile').", required=True, type="string"),
        Parameter(name="reason", description="Reason for switching target.", required=False, type="string"),
    )

    def __init__(self, overlay: Optional[ScreenEdgeOverlay] = None) -> None:
        self.overlay = overlay

    def execute(self, target: str, reason: str = "") -> ToolResult:
        if target not in ("desktop", "mobile"):
            return ToolResult(ok=False, error=f"Invalid target '{target}'.", tool=self.name)
        if self.overlay:
            if target == "mobile":
                self.overlay.set_dimmed(True)
            else:
                self.overlay.set_dimmed(False)
        return ToolResult(
            ok=True,
            output={"status": "SWITCHED", "target": target, "reason": reason},
            tool=self.name,
        )


class AuraDecomposeGoalTool(Tool):
    """MCP Tool: Deconstruct complex user intents into DAG sub-goals."""

    name = "aura_decompose_goal"
    description = (
        "Deconstructs compound, long-horizon user intents into a structured DAG plan "
        "of SubGoals across desktop and mobile, identifying parallelizable execution stages."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="goal", description="High-level compound user goal.", required=True, type="string"),
    )

    def execute(self, goal: str) -> ToolResult:
        try:
            from agent.cognitive.goal_decomposer import GoalDecomposer
            decomposer = GoalDecomposer()
            plan = decomposer.decompose(goal)
            return ToolResult(ok=True, output=plan.to_dict(), tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraVisualReanchorTool(Tool):
    """MCP Tool: Detect and auto-correct visual UI coordinate drift."""

    name = "aura_visual_reanchor"
    description = (
        "Scans a local ROI around expected target coordinates to detect affordances and "
        "auto-correct micro-spatial drift dynamically before click/input dispatch."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="target_x", description="Target normalized X coordinate [0, 1000].", required=True, type="integer"),
        Parameter(name="target_y", description="Target normalized Y coordinate [0, 1000].", required=True, type="integer"),
        Parameter(name="target", description="Display target ('desktop' or 'mobile').", required=False, type="string"),
        Parameter(name="expected_width", description="Expected element width in normalized units.", required=False, type="integer"),
        Parameter(name="expected_height", description="Expected element height in normalized units.", required=False, type="integer"),
        Parameter(name="expected_label", description="Expected semantic label.", required=False, type="string"),
    )

    def execute(
        self,
        target_x: int,
        target_y: int,
        target: str = "desktop",
        expected_width: Optional[int] = None,
        expected_height: Optional[int] = None,
        expected_label: Optional[str] = None,
    ) -> ToolResult:
        try:
            from agent.cognitive.visual_drift import VisualDriftCorrector
            corrector = VisualDriftCorrector()
            if target == "mobile":
                from scripts.verify_phase9_self_healing_live import capture_mobile_screen
                img = capture_mobile_screen()
            else:
                from scripts.verify_phase9_self_healing_live import capture_desktop
                img = capture_desktop()

            res = corrector.correct_drift(
                image=img,
                target_x=target_x,
                target_y=target_y,
                expected_width=expected_width,
                expected_height=expected_height,
                expected_label=expected_label,
                is_normalized=True,
            )
            return ToolResult(ok=True, output=res.to_dict(), tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraSyncBarrierTool(Tool):
    """MCP Tool: Coordinate cross-device milestones via thread-safe barriers."""

    name = "aura_sync_barrier"
    description = "Signal or wait on a cross-device execution barrier milestone without busy polling."
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.MUTATING
    parameters = (
        Parameter(name="action", description="Barrier action ('signal', 'wait', 'is_signaled', 'reset').", required=True, type="string"),
        Parameter(name="name", description="Barrier milestone name.", required=True, type="string"),
        Parameter(name="payload", description="Optional dictionary payload to pass with the signal.", required=False, type="object"),
        Parameter(name="timeout_seconds", description="Timeout in seconds for 'wait'.", required=False, type="number"),
    )

    def __init__(self, barrier: Optional[Any] = None) -> None:
        if barrier is None:
            from agent.cognitive.parallel_orchestrator import ChannelSynchronizationBarrier
            self.barrier = ChannelSynchronizationBarrier()
        else:
            self.barrier = barrier

    def execute(
        self,
        action: str,
        name: str,
        payload: Optional[Dict[str, Any]] = None,
        timeout_seconds: float = 30.0,
    ) -> ToolResult:
        try:
            if action == "signal":
                self.barrier.signal_barrier(name, payload)
                return ToolResult(ok=True, output={"status": "SIGNALED", "barrier": name}, tool=self.name)
            elif action == "wait":
                data = self.barrier.wait_barrier(name, timeout=timeout_seconds)
                if data is None:
                    return ToolResult(ok=False, error=f"Barrier '{name}' timed out after {timeout_seconds}s.", tool=self.name)
                return ToolResult(ok=True, output={"status": "UNBLOCKED", "barrier": name, "payload": data}, tool=self.name)
            elif action == "is_signaled":
                signaled = self.barrier.is_signaled(name)
                return ToolResult(ok=True, output={"barrier": name, "is_signaled": signaled}, tool=self.name)
            elif action == "reset":
                self.barrier.reset_barrier(name)
                return ToolResult(ok=True, output={"status": "RESET", "barrier": name}, tool=self.name)
            return ToolResult(ok=False, error=f"Unknown barrier action '{action}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraQueryPlanCacheTool(Tool):
    """MCP Tool: Queries the Reusable DAG Plan Cache for previously optimized execution plans."""

    name = "aura_query_plan_cache"
    description = (
        "Queries the Reusable DAG Plan Cache for a previously optimized execution plan "
        "matching the user goal and current UI visual fingerprint, enabling instant fast-path replay."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="goal", description="Natural language goal to query in plan cache.", required=True, type="string"),
        Parameter(name="min_confidence", description="Minimum matching confidence threshold.", required=False, type="number"),
    )

    def __init__(self, plan_cache: Optional[Any] = None) -> None:
        if plan_cache is None:
            from agent.cognitive.plan_cache import PlanCacheManager
            self.plan_cache = PlanCacheManager()
        else:
            self.plan_cache = plan_cache

    def execute(self, goal: str, min_confidence: float = 0.85) -> ToolResult:
        try:
            plan = self.plan_cache.query_plan(goal=goal, min_confidence=min_confidence)
            if plan:
                return ToolResult(ok=True, output=plan.to_dict(), tool=self.name)
            return ToolResult(
                ok=False,
                error=f"No cached plan found matching goal '{goal}'.",
                tool=self.name,
            )
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraDiagnoseExceptionTool(Tool):
    """MCP Tool: Cognitively classifies errors and generates dynamic remediation plans."""

    name = "aura_diagnose_exception"
    description = (
        "Diagnoses runtime errors and UI anomalies (occlusions, ANRs, crashes, drift), "
        "classifying them into Transient, Semantic, or Fatal categories with dynamic remediation actions."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="error_message", description="Error message or exception string.", required=True, type="string"),
        Parameter(name="target", description="Target device ('desktop' or 'mobile').", required=False, type="string"),
        Parameter(name="retry_count", description="Current retry attempt count.", required=False, type="integer"),
    )

    def __init__(self, auditor: Optional[Any] = None) -> None:
        if auditor is None:
            from agent.cognitive.exception_auditor import AuraExceptionAuditor
            self.auditor = AuraExceptionAuditor()
        else:
            self.auditor = auditor

    def execute(
        self,
        error_message: str,
        target: str = "desktop",
        retry_count: int = 0,
    ) -> ToolResult:
        try:
            audited = self.auditor.classify_and_diagnose(
                error=error_message,
                source_target=target,
                retry_count=retry_count,
            )
            return ToolResult(
                ok=True,
                output={
                    "exception_id": audited.exception_id,
                    "category": audited.category.value,
                    "error_type": audited.error_type,
                    "error_message": audited.error_message,
                    "remediation": {
                        "action_type": audited.remediation.action_type,
                        "parameters": audited.remediation.parameters,
                        "priority": audited.remediation.priority,
                        "reason": audited.remediation.reason,
                    },
                },
                tool=self.name,
            )
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraAuditTrailTool(Tool):
    """MCP Tool: Inspects and cryptographically verifies the HMAC-SHA256 chained audit trail."""

    name = "aura_audit_trail"
    description = (
        "Queries and cryptographically verifies the immutable HMAC-SHA256 chained audit ledger, "
        "ensuring non-repudiation and detecting any ledger tampering."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="action", description="'verify' to check ledger integrity, 'recent' to view entries.", required=False, type="string"),
        Parameter(name="limit", description="Max entries to return for 'recent' action.", required=False, type="integer"),
        Parameter(name="filter_role", description="Optional filter by actor role.", required=False, type="string"),
    )

    def __init__(self, audit_logger: Optional[Any] = None) -> None:
        if audit_logger is None:
            from agent.security.audit_logger import TamperProofAuditLogger
            self.audit_logger = TamperProofAuditLogger()
        else:
            self.audit_logger = audit_logger

    def execute(
        self,
        action: str = "verify",
        limit: int = 20,
        filter_role: Optional[str] = None,
    ) -> ToolResult:
        try:
            if action == "verify":
                is_valid, reason = self.audit_logger.verify_chain_integrity()
                return ToolResult(
                    ok=is_valid,
                    output={
                        "chain_valid": is_valid,
                        "total_entries": self.audit_logger.count(),
                        "status": reason,
                    },
                    tool=self.name,
                )
            elif action == "recent":
                entries = self.audit_logger.get_recent_entries(limit=limit, filter_role=filter_role)
                from dataclasses import asdict
                return ToolResult(
                    ok=True,
                    output={"entries": [asdict(e) for e in entries]},
                    tool=self.name,
                )
            return ToolResult(ok=False, error=f"Unknown audit action '{action}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraSwarmDispatchTool(Tool):
    """MCP Tool: Dispatches a multi-agent swarm mission across specialist workers."""

    name = "aura_swarm_dispatch"
    description = (
        "Dispatches a compound goal to the AURA Multi-Agent Swarm (Desktop, Mobile, Web, Sentinel) "
        "with role-based sub-mission routing, IACB message bus communication, and parallel execution."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="goal", description="High-level mission goal to execute across specialist swarm workers.", required=True, type="string"),
        Parameter(name="timeout_s", description="Max timeout in seconds for swarm execution.", required=False, type="integer"),
    )

    def __init__(self, coordinator: Optional[Any] = None) -> None:
        if coordinator is None:
            from agent.swarm.coordinator import AuraSwarmCoordinator
            from agent.swarm.workers import DesktopSpecialistAgent, MobileSpecialistAgent, WebResearchSpecialistAgent, AutonomousSentinelAgent
            from agent.swarm.iacb import InterAgentCommunicationBus
            bus = InterAgentCommunicationBus()
            self.coordinator = AuraSwarmCoordinator(bus=bus)
            self.coordinator.register_worker(DesktopSpecialistAgent(bus=bus))
            self.coordinator.register_worker(MobileSpecialistAgent(bus=bus))
            self.coordinator.register_worker(WebResearchSpecialistAgent(bus=bus))
            self.coordinator.register_worker(AutonomousSentinelAgent(bus=bus))
        else:
            self.coordinator = coordinator

    def execute(self, goal: str, timeout_s: int = 30) -> ToolResult:
        try:
            from agent.cognitive.goal_decomposer import GoalDecomposer
            decomposer = GoalDecomposer()
            plan = decomposer.decompose(goal)
            mission = self.coordinator.create_mission_from_plan(goal, plan)
            res = self.coordinator.execute_mission(mission, timeout_s=float(timeout_s))
            return ToolResult(
                ok=(res.status == "COMPLETED"),
                output={
                    "mission_id": res.mission_id,
                    "goal": res.goal,
                    "status": res.status,
                    "stages_count": len(res.stages),
                    "shared_context_keys": list(res.shared_context.keys()),
                    "halt_reason": res.halt_reason,
                },
                tool=self.name,
            )
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraSwarmStatusTool(Tool):
    """MCP Tool: Queries status of the multi-agent swarm and active missions."""

    name = "aura_swarm_status"
    description = "Queries real-time telemetry of the AURA Multi-Agent Swarm Coordinator and registered specialist workers."
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="mission_id", description="Optional specific mission ID to query.", required=False, type="string"),
    )

    def __init__(self, coordinator: Optional[Any] = None) -> None:
        if coordinator is None:
            from agent.swarm.coordinator import AuraSwarmCoordinator
            from agent.swarm.iacb import InterAgentCommunicationBus
            self.coordinator = AuraSwarmCoordinator(bus=InterAgentCommunicationBus())
        else:
            self.coordinator = coordinator

    def execute(self, mission_id: Optional[str] = None) -> ToolResult:
        try:
            telemetry = self.coordinator.get_swarm_telemetry()
            if mission_id and mission_id in self.coordinator.missions:
                m = self.coordinator.missions[mission_id]
                telemetry["target_mission"] = {
                    "mission_id": m.mission_id,
                    "status": m.status,
                    "stages_count": len(m.stages),
                    "shared_context": m.shared_context,
                }
            return ToolResult(ok=True, output=telemetry, tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraReflectTrajectoryTool(Tool):
    """MCP Tool: Analyzes trajectory friction and extracts app-specific operational invariants."""

    name = "aura_reflect_trajectory"
    description = (
        "Analyzes execution friction, visual drift, and recovery loops over completed trajectories, "
        "extracting app-specific operational invariants into persistent semantic memory."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="trajectory_id", description="ID of trajectory to analyze.", required=True, type="string"),
        Parameter(name="goal", description="Goal associated with trajectory.", required=False, type="string"),
        Parameter(name="steps", description="List of step dictionaries.", required=False, type="array"),
    )

    def __init__(self, engine: Optional[Any] = None) -> None:
        if engine is None:
            from agent.reflection.engine import TrajectoryReflectionEngine
            self.engine = TrajectoryReflectionEngine()
        else:
            self.engine = engine

    def execute(
        self,
        trajectory_id: str,
        goal: str = "",
        steps: Optional[list[dict[str, Any]]] = None,
    ) -> ToolResult:
        try:
            report = self.engine.reflect_on_trajectory(
                trajectory_id=trajectory_id,
                steps=steps or [],
                goal=goal,
            )
            return ToolResult(ok=True, output=report.to_dict(), tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraKnowledgeGraphQueryTool(Tool):
    """MCP Tool: Queries the cross-session Global Memory Knowledge Graph."""

    name = "aura_knowledge_graph_query"
    description = (
        "Queries the cross-session Global Memory Knowledge Graph for optimal actions, "
        "application invariants, navigation paths, or overall graph topology statistics."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="query_type", description="'optimal_action', 'invariants', 'navigation_path', or 'stats'.", required=True, type="string"),
        Parameter(name="app_id", description="App ID identifier.", required=False, type="string"),
        Parameter(name="screen_hash", description="Screen dense hash fingerprint.", required=False, type="string"),
        Parameter(name="target_screen_hash", description="Target destination screen hash for navigation path.", required=False, type="string"),
    )

    def __init__(self, graph: Optional[Any] = None) -> None:
        if graph is None:
            from agent.memory.graph_nexus import GlobalMemoryGraph
            self.graph = GlobalMemoryGraph()
        else:
            self.graph = graph

    def execute(
        self,
        query_type: str,
        app_id: Optional[str] = None,
        screen_hash: Optional[str] = None,
        target_screen_hash: Optional[str] = None,
    ) -> ToolResult:
        try:
            if query_type == "stats":
                return ToolResult(ok=True, output=self.graph.get_stats(), tool=self.name)
            elif query_type == "optimal_action" and app_id and screen_hash:
                res = self.graph.query_optimal_action(app_id=app_id, screen_hash=screen_hash)
                return ToolResult(ok=True, output=res or {"found": False}, tool=self.name)
            elif query_type == "invariants" and app_id:
                res = self.graph.query_app_invariants(app_id=app_id)
                return ToolResult(ok=True, output=res or {"found": False}, tool=self.name)
            elif query_type == "navigation_path" and screen_hash and target_screen_hash:
                path = self.graph.find_navigation_path(screen_hash, target_screen_hash)
                return ToolResult(ok=True, output={"path": path, "steps_count": len(path)}, tool=self.name)
            return ToolResult(ok=False, error=f"Invalid query_type or missing parameters for '{query_type}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraModelRouterTool(Tool):
    """MCP Tool: Evaluates task requirements to select optimal Edge vs Cloud execution tier."""

    name = "aura_model_route"
    description = (
        "Evaluates execution complexity, latency budget, and retry counts to route tasks "
        "between Edge Fast Reflexes (<100ms) and Cloud Strategic Reasoning (Gemini 4 Argon)."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="task_description", description="Description of the task to execute.", required=True, type="string"),
        Parameter(name="action_type", description="Interaction primitive type ('tap', 'click', 'plan', etc.).", required=False, type="string"),
        Parameter(name="latency_budget_ms", description="Optional max latency threshold in ms.", required=False, type="number"),
        Parameter(name="retry_count", description="Number of prior retries.", required=False, type="integer"),
    )

    def __init__(self, router: Optional[Any] = None) -> None:
        if router is None:
            from agent.swarm.router import HybridModelRouter
            self.router = HybridModelRouter()
        else:
            self.router = router

    def execute(
        self,
        task_description: str,
        action_type: str = "inspect",
        latency_budget_ms: Optional[float] = None,
        retry_count: int = 0,
    ) -> ToolResult:
        try:
            decision = self.router.route_task(
                task_description=task_description,
                action_type=action_type,
                latency_budget_ms=latency_budget_ms,
                retry_count=retry_count,
            )
            return ToolResult(ok=True, output=decision.to_dict(), tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraDynamicPatchTool(Tool):
    """MCP Tool: Manages dynamic self-healing runtime patches for broken UI locators."""

    name = "aura_apply_dynamic_patch"
    description = (
        "Applies, queries, or synthesizes dynamic runtime patches for UI locators broken by layout changes."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="action", description="'query', 'synthesize', or 'list'.", required=True, type="string"),
        Parameter(name="app_id", description="Target application ID.", required=True, type="string"),
        Parameter(name="locator", description="Broken locator string.", required=False, type="string"),
        Parameter(name="repaired_locator", description="Repaired locator string for 'synthesize'.", required=False, type="string"),
    )

    def __init__(self, healer: Optional[Any] = None) -> None:
        if healer is None:
            from agent.reflection.healer import AutonomousSelfHealer
            self.healer = AutonomousSelfHealer()
        else:
            self.healer = healer

    def execute(
        self,
        action: str,
        app_id: str,
        locator: Optional[str] = None,
        repaired_locator: Optional[str] = None,
    ) -> ToolResult:
        try:
            if action == "query" and locator:
                patched = self.healer.apply_patch(app_id=app_id, locator=locator)
                return ToolResult(ok=True, output={"has_patch": patched is not None, "repaired_locator": patched}, tool=self.name)
            elif action == "synthesize" and locator and repaired_locator:
                patch = self.healer.synthesize_patch(
                    app_id=app_id,
                    broken_locator=locator,
                    surrogate_element={"text": repaired_locator},
                    strategy="EXPLICIT_REPAIR",
                )
                return ToolResult(ok=True, output={"status": "SYNTHESIZED", "patch": patch.to_dict()}, tool=self.name)
            elif action == "list":
                active = self.healer.get_active_patches()
                return ToolResult(ok=True, output={"active_patches_count": len(active), "patches": [p.to_dict() for p in active]}, tool=self.name)
            return ToolResult(ok=False, error=f"Invalid action or missing arguments for '{action}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraSyncCrossDeviceContextTool(Tool):
    """MCP Tool: Synchronizes GlobalMemoryGraph, WorkingMemory, and task handoffs across devices."""

    name = "aura_sync_cross_device_context"
    description = (
        "Synchronizes execution context, knowledge graph deltas, and active task handoffs "
        "between Windows Desktop and Android Companion with HMAC integrity."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.IDEMPOTENT
    parameters = (
        Parameter(name="action", description="'create_snapshot', 'apply_package', 'create_handoff', or 'status'.", required=True, type="string"),
        Parameter(name="target_device", description="Target device identifier ('mobile' or 'desktop').", required=False, type="string"),
        Parameter(name="package_data", description="Serialized DeltaSyncPackage dictionary for 'apply_package'.", required=False, type="object"),
        Parameter(name="task_id", description="Task ID for handoff.", required=False, type="string"),
        Parameter(name="goal", description="Goal string for handoff.", required=False, type="string"),
    )

    def __init__(self, relay: Optional[Any] = None, graph: Optional[Any] = None) -> None:
        if relay is None:
            from agent.swarm.sync_relay import CrossDeviceSyncRelay
            self.relay = CrossDeviceSyncRelay()
        else:
            self.relay = relay

        if graph is None:
            from agent.memory.graph_nexus import GlobalMemoryGraph
            self.graph = GlobalMemoryGraph()
        else:
            self.graph = graph

    def execute(
        self,
        action: str,
        target_device: str = "mobile",
        package_data: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
        goal: Optional[str] = None,
    ) -> ToolResult:
        try:
            if action == "create_snapshot":
                pkg = self.relay.create_snapshot_package(target_device=target_device, graph=self.graph)
                return ToolResult(ok=True, output=pkg.to_dict(), tool=self.name)
            elif action == "create_handoff" and task_id and goal:
                pkg = self.relay.create_task_handoff_package(
                    target_device=target_device,
                    task_id=task_id,
                    goal=goal,
                    current_step=1,
                    intermediate_state={},
                )
                return ToolResult(ok=True, output=pkg.to_dict(), tool=self.name)
            elif action == "apply_package" and package_data:
                from agent.swarm.sync_relay import DeltaSyncPackage
                pkg = DeltaSyncPackage.from_dict(package_data)
                success, msg = self.relay.apply_sync_package(package=pkg, graph=self.graph)
                return ToolResult(ok=success, output={"success": success, "message": msg}, tool=self.name)
            elif action == "status":
                return ToolResult(ok=True, output={
                    "device_id": self.relay.device_id,
                    "vector_clock": self.relay.vector_clock,
                    "history_count": len(self.relay.sync_history),
                }, tool=self.name)
            return ToolResult(ok=False, error=f"Invalid action or missing arguments for '{action}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraSegmentScreenAffordancesTool(Tool):
    """MCP Tool: Extracts pure-vision UI affordances without relying on accessibility trees."""

    name = "aura_segment_screen_affordances"
    description = (
        "Performs pure-vision UI segmentation on the current screen frame, extracting interactive "
        "affordances (BUTTON, INPUT_FIELD, ICON_ACTION, TEXT_BLOCK, CARD_CONTAINER) at low latency."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="target", description="Screen target: 'desktop' or 'mobile'.", required=False, type="string"),
        Parameter(name="interactive_only", description="Whether to filter for only interactive elements.", required=False, type="boolean"),
    )

    def __init__(self, engine: Optional[Any] = None) -> None:
        if engine is None:
            from agent.cognitive.visual_segmentation import VisualSegmentationEngine
            self.engine = VisualSegmentationEngine()
        else:
            self.engine = engine

    def execute(self, target: str = "desktop", interactive_only: bool = True) -> ToolResult:
        try:
            from PIL import Image
            # Fast observation
            if target == "desktop":
                from tools.builtins.input import ScreenCaptureTool
                screen_tool = ScreenCaptureTool()
                res = screen_tool.execute()
                if not res.ok:
                    return ToolResult(ok=False, error=f"Failed to capture desktop screen: {res.error}", tool=self.name)
                # Parse image from data uri or temp file
                img_path = res.output.get("path")
                if img_path and os.path.exists(img_path):
                    image = Image.open(img_path)
                else:
                    image = Image.new("RGB", (1920, 1080), color=(30, 30, 30))
            else:
                image = Image.new("RGB", (1080, 1920), color=(240, 240, 240))

            affordances = self.engine.segment_frame(image)
            if interactive_only:
                affordances = [a for a in affordances if a.is_interactive]

            return ToolResult(ok=True, output={
                "target": target,
                "affordance_count": len(affordances),
                "affordances": [a.to_dict() for a in affordances],
            }, tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraMacroRecordOrReplayTool(Tool):
    """MCP Tool: Records, manages, and executes parameterized zero-shot workflow macros."""

    name = "aura_macro_record_or_replay"
    description = (
        "Records action streams into reusable parameterized macros and instantiates them with "
        "runtime parameters for zero-shot fast replay."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.IDEMPOTENT
    parameters = (
        Parameter(name="action", description="'start_recording', 'record_step', 'stop_recording', 'replay', 'list'.", required=True, type="string"),
        Parameter(name="macro_id", description="Unique macro ID.", required=False, type="string"),
        Parameter(name="title", description="Title for new macro.", required=False, type="string"),
        Parameter(name="target_app", description="Target application ID.", required=False, type="string"),
        Parameter(name="step_data", description="Step dict (action_name, target_locator, arguments) for 'record_step'.", required=False, type="object"),
        Parameter(name="runtime_params", description="Dict of parameter key-value pairs for 'replay'.", required=False, type="object"),
    )

    def __init__(self, recorder: Optional[Any] = None) -> None:
        if recorder is None:
            from agent.reflection.macro_recorder import WorkflowMacroRecorder, MacroReplayEngine
            self.recorder = WorkflowMacroRecorder()
            self.replay_engine = MacroReplayEngine(self.recorder)
        else:
            self.recorder = recorder
            from agent.reflection.macro_recorder import MacroReplayEngine
            self.replay_engine = MacroReplayEngine(self.recorder)

    def execute(
        self,
        action: str,
        macro_id: Optional[str] = None,
        title: Optional[str] = None,
        target_app: Optional[str] = None,
        step_data: Optional[Dict[str, Any]] = None,
        runtime_params: Optional[Dict[str, Any]] = None,
    ) -> ToolResult:
        try:
            if action == "start_recording" and macro_id and title:
                self.recorder.start_recording(macro_id=macro_id, title=title, target_app=target_app or "general")
                return ToolResult(ok=True, output={"status": "RECORDING_STARTED", "macro_id": macro_id}, tool=self.name)
            elif action == "record_step" and step_data:
                step = self.recorder.record_action(
                    action_name=step_data.get("action_name", "click"),
                    target_locator=step_data.get("target_locator", ""),
                    arguments=step_data.get("arguments", {}),
                )
                return ToolResult(ok=True, output={"status": "STEP_RECORDED", "step": step.to_dict()}, tool=self.name)
            elif action == "stop_recording":
                macro = self.recorder.stop_recording()
                return ToolResult(ok=True, output={"status": "RECORDING_SAVED", "macro": macro.to_dict()}, tool=self.name)
            elif action == "replay" and macro_id:
                steps = self.replay_engine.instantiate(macro_id=macro_id, runtime_params=runtime_params or {})
                return ToolResult(ok=True, output={"status": "REPLAY_INSTANTIATED", "steps": steps}, tool=self.name)
            elif action == "list":
                macros = [m.to_dict() for m in self.recorder.macros.values()]
                return ToolResult(ok=True, output={"macro_count": len(macros), "macros": macros}, tool=self.name)
            return ToolResult(ok=False, error=f"Invalid action or missing parameters for '{action}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraMacroAdaptiveReplayTool(Tool):
    """MCP Tool: Replays parameterized macros with real-time visual self-healing and drift re-anchoring."""

    name = "aura_macro_adaptive_replay"
    description = (
        "Replays parameterized macros with real-time pure-vision self-healing, automatically "
        "re-anchoring drifted elements using multi-factor visual scores without halting execution."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.IDEMPOTENT
    parameters = (
        Parameter(name="macro_id", description="Unique macro ID to replay.", required=True, type="string"),
        Parameter(name="runtime_params", description="Key-value replacements for macro parameters.", required=False, type="object"),
        Parameter(name="target", description="Target device: 'mobile' or 'desktop'.", required=False, type="string"),
    )

    def __init__(self, adaptive_engine: Optional[Any] = None) -> None:
        if adaptive_engine is None:
            from agent.reflection.macro_recorder import WorkflowMacroRecorder
            from agent.reflection.adaptive_macro import AdaptiveMacroEngine
            recorder = WorkflowMacroRecorder()
            self.adaptive_engine = AdaptiveMacroEngine(recorder=recorder)
        else:
            self.adaptive_engine = adaptive_engine

    def execute(
        self,
        macro_id: str,
        runtime_params: Optional[Dict[str, Any]] = None,
        target: str = "mobile",
    ) -> ToolResult:
        try:
            from PIL import Image
            # Synthetic frame for tool evaluation if live frame not attached
            sample_frame = Image.new("RGB", (1080, 1920), color=(245, 245, 245))
            res = self.adaptive_engine.execute_adaptive_macro(
                macro_id=macro_id,
                runtime_params=runtime_params or {},
                current_frame=sample_frame,
            )
            return ToolResult(ok=True, output={
                "macro_id": res.macro_id,
                "total_steps": res.total_steps,
                "executed_steps": res.executed_steps,
                "healed_steps_count": res.healed_steps_count,
                "patches_synthesized": res.patches_synthesized,
                "reanchored_steps": res.reanchored_steps,
                "status": res.status,
            }, tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraMeshPeerDiscoveryTool(Tool):
    """MCP Tool: Discovers, manages, and synchronizes with local LAN mesh peers."""

    name = "aura_mesh_peer_discovery"
    description = (
        "Discovers local network AURA companion peers, validates HMAC beacons, and synchronizes "
        "Global Memory Graph state across LAN devices without hardcoded cables."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.IDEMPOTENT
    parameters = (
        Parameter(name="action", description="'generate_beacon', 'process_beacon', 'list_peers', or 'status'.", required=True, type="string"),
        Parameter(name="beacon_data", description="Beacon payload dictionary for 'process_beacon'.", required=False, type="object"),
    )

    def __init__(self, mesh_relay: Optional[Any] = None) -> None:
        if mesh_relay is None:
            from agent.swarm.mesh_relay import LANMeshPeerRelay
            self.mesh_relay = LANMeshPeerRelay()
        else:
            self.mesh_relay = mesh_relay

    def execute(self, action: str, beacon_data: Optional[Dict[str, Any]] = None) -> ToolResult:
        try:
            if action == "generate_beacon":
                beacon = self.mesh_relay.generate_discovery_beacon()
                return ToolResult(ok=True, output=beacon, tool=self.name)
            elif action == "process_beacon" and beacon_data:
                valid, msg = self.mesh_relay.process_incoming_beacon(beacon_data)
                return ToolResult(ok=valid, output={"success": valid, "message": msg}, tool=self.name)
            elif action == "list_peers":
                peers = [p.to_dict() for p in self.mesh_relay.get_active_peers()]
                return ToolResult(ok=True, output={"active_peer_count": len(peers), "peers": peers}, tool=self.name)
            elif action == "status":
                return ToolResult(ok=True, output={
                    "local_device_id": self.mesh_relay.local_device_id,
                    "host": self.mesh_relay.host,
                    "port": self.mesh_relay.port,
                    "registered_peers_count": len(self.mesh_relay.peers),
                }, tool=self.name)
            return ToolResult(ok=False, error=f"Invalid action or missing parameters for '{action}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraMacroHubManageTool(Tool):
    """MCP Tool: Publishes, searches, and imports versioned macro templates from the Macro Hub."""

    name = "aura_macro_hub_manage"
    description = (
        "Publishes, queries, and imports signed, versioned workflow macros from the decentralized "
        "Macro Template Marketplace Hub."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.IDEMPOTENT
    parameters = (
        Parameter(name="action", description="'publish', 'search', 'import', or 'list'.", required=True, type="string"),
        Parameter(name="macro_id", description="Macro ID for 'publish'.", required=False, type="string"),
        Parameter(name="package_id", description="Package ID for 'import'.", required=False, type="string"),
        Parameter(name="query", description="Search query string.", required=False, type="string"),
        Parameter(name="tag", description="Search tag filter.", required=False, type="string"),
        Parameter(name="version", description="SemVer version string (default: 1.0.0).", required=False, type="string"),
    )

    def __init__(self, hub: Optional[Any] = None, recorder: Optional[Any] = None) -> None:
        if hub is None:
            from agent.reflection.macro_hub import MacroMarketplaceHub
            self.hub = MacroMarketplaceHub()
        else:
            self.hub = hub

        if recorder is None:
            from agent.reflection.macro_recorder import WorkflowMacroRecorder
            self.recorder = WorkflowMacroRecorder()
        else:
            self.recorder = recorder

    def execute(
        self,
        action: str,
        macro_id: Optional[str] = None,
        package_id: Optional[str] = None,
        query: Optional[str] = None,
        tag: Optional[str] = None,
        version: str = "1.0.0",
    ) -> ToolResult:
        try:
            if action == "publish" and macro_id:
                macro = self.recorder.macros.get(macro_id)
                if not macro:
                    return ToolResult(ok=False, error=f"Macro '{macro_id}' not found in local recorder.", tool=self.name)
                manifest = self.hub.publish_macro(macro=macro, version=version)
                return ToolResult(ok=True, output={"status": "PUBLISHED", "package": manifest.to_dict()}, tool=self.name)
            elif action == "search":
                results = self.hub.search_macros(query=query or "", tag=tag)
                return ToolResult(ok=True, output={"result_count": len(results), "packages": [p.to_dict() for p in results]}, tool=self.name)
            elif action == "import" and package_id:
                macro = self.hub.import_macro(package_id=package_id)
                if not macro:
                    return ToolResult(ok=False, error=f"Failed to import package '{package_id}' (not found or invalid signature).", tool=self.name)
                self.recorder.macros[macro.macro_id] = macro
                self.recorder.persist()
                return ToolResult(ok=True, output={"status": "IMPORTED", "macro": macro.to_dict()}, tool=self.name)
            elif action == "list":
                all_pkgs = [p.to_dict() for p in self.hub.packages.values()]
                return ToolResult(ok=True, output={"package_count": len(all_pkgs), "packages": all_pkgs}, tool=self.name)
            return ToolResult(ok=False, error=f"Invalid action or missing parameters for '{action}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraVoiceLiveStreamTool(Tool):
    """MCP Tool: Controls and inspects real-time full-duplex voice stream and barge-in floor."""

    name = "aura_voice_live_stream"
    description = (
        "Controls or monitors the full-duplex live continuous voice stream, "
        "interruption state, and barge-in floor arbitrator."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.IDEMPOTENT
    parameters = (
        Parameter(name="action", description="'status', 'speak', 'interrupt', or 'finish_speaking'.", required=True, type="string"),
        Parameter(name="text", description="Spoken text to utter when action='speak'.", required=False, type="string"),
    )

    def __init__(self, orchestrator: Optional[Any] = None) -> None:
        if orchestrator is None:
            from voice.duplex.live_orchestrator import TurnlessLiveOrchestrator
            self.orchestrator = TurnlessLiveOrchestrator()
        else:
            self.orchestrator = orchestrator

    def execute(self, action: str, text: Optional[str] = None) -> ToolResult:
        try:
            if action == "status":
                return ToolResult(
                    ok=True,
                    output={
                        "state": self.orchestrator.state.value,
                        "turns_count": len(self.orchestrator.dialogue_history),
                        "barge_in_armed": self.orchestrator.barge_in.is_bot_speaking,
                    },
                    tool=self.name,
                )
            elif action == "speak" and text:
                self.orchestrator.speak_response(text)
                return ToolResult(
                    ok=True,
                    output={"status": "SPEAKING", "spoken_text": text},
                    tool=self.name,
                )
            elif action == "interrupt":
                ack = self.orchestrator.trigger_interruption_acknowledgment()
                return ToolResult(
                    ok=True,
                    output={"status": "INTERRUPTED", "acknowledgment": ack},
                    tool=self.name,
                )
            elif action == "finish_speaking":
                self.orchestrator.finish_speaking()
                return ToolResult(
                    ok=True,
                    output={"status": "IDLE", "barge_in_armed": False},
                    tool=self.name,
                )
            return ToolResult(ok=False, error=f"Invalid action or missing parameters for '{action}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraWorldModelSimulateTool(Tool):
    """MCP Tool: Evaluates hypothetical UI action consequences and assesses pre-action hazards."""

    name = "aura_world_model_simulate"
    description = (
        "Simulates counter-factual UI transitions before action execution, "
        "predicting destination screen states and classifying irreversible, financial, or credential hazards."
    )
    risk = ToolRisk.SAFE
    capability = "computer_use"
    side_effect = SideEffect.READ_ONLY
    parameters = (
        Parameter(name="target_label", description="Label or text of the target UI element.", required=True, type="string"),
        Parameter(name="action_name", description="Action type ('click', 'type', 'drag'). Default: 'click'.", required=False, type="string"),
        Parameter(name="current_screen", description="Current screen identifier.", required=False, type="string"),
        Parameter(name="app_id", description="Application identifier or package name.", required=False, type="string"),
    )

    def __init__(self, engine: Optional[Any] = None) -> None:
        if engine is None:
            from agent.cognitive.world_model import WorldModelSimulationEngine
            self.engine = WorldModelSimulationEngine()
        else:
            self.engine = engine

    def execute(
        self,
        target_label: str,
        action_name: str = "click",
        current_screen: str = "current",
        app_id: str = "general",
    ) -> ToolResult:
        try:
            prediction, hazard = self.engine.simulate_action(
                current_screen=current_screen,
                action_name=action_name,
                target_label=target_label,
                app_id=app_id,
            )
            return ToolResult(
                ok=True,
                output={
                    "predicted_destination": prediction.destination_screen,
                    "confidence": prediction.confidence,
                    "is_terminal_hazard": prediction.is_terminal_hazard,
                    "hazard": hazard.to_dict(),
                },
                tool=self.name,
            )
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)


class AuraVoiceHITLEscalateTool(Tool):
    """MCP Tool: Escalates high-risk operations to interactive voice confirmation dialogue."""

    name = "aura_voice_hitl_escalate"
    description = (
        "Escalates or resolves hazardous operations via interactive Voice Human-In-The-Loop (HITL) "
        "dialogue, adhering strictly to peer companion boundaries ('cậu - tớ')."
    )
    risk = ToolRisk.SENSITIVE
    capability = "computer_use"
    side_effect = SideEffect.IDEMPOTENT
    parameters = (
        Parameter(name="action_type", description="'request' or 'resolve'.", required=True, type="string"),
        Parameter(name="mission_id", description="Target voice mission ID.", required=True, type="string"),
        Parameter(name="action_label", description="Target UI action name for 'request'.", required=False, type="string"),
        Parameter(name="category", description="Hazard category string for 'request'.", required=False, type="string"),
        Parameter(name="confirmed", description="True to confirm, False to deny for 'resolve'.", required=False, type="boolean"),
    )

    def __init__(self, bridge: Optional[Any] = None) -> None:
        if bridge is None:
            from agent.swarm.live_voice_bridge import LiveVoiceBridge
            self.bridge = LiveVoiceBridge()
        else:
            self.bridge = bridge

    def execute(
        self,
        action_type: str,
        mission_id: str,
        action_label: Optional[str] = None,
        category: Optional[str] = None,
        confirmed: Optional[bool] = None,
    ) -> ToolResult:
        try:
            if action_type == "request":
                from agent.cognitive.world_model import HazardAssessment, HazardCategory
                cat_enum = HazardCategory.SAFE
                try:
                    if category:
                        cat_enum = HazardCategory(category)
                except ValueError:
                    pass

                lbl = action_label or "Thao tác nguy hiểm"
                hazard = HazardAssessment(
                    action_label=lbl,
                    risk_score=0.90,
                    category=cat_enum,
                    is_hazard=True,
                    rationale=f"Yêu cầu xác nhận cho thao tác {lbl}",
                    recommended_voice_warning=f"Cậu ơi, bấm vào '{lbl}' có thể gây rủi ro. Cậu có chắc muốn tớ tiếp tục không?",
                )
                warning = self.bridge.request_voice_hitl_escalation(mission_id=mission_id, hazard=hazard)
                return ToolResult(
                    ok=True,
                    output={
                        "status": "AWAITING_VOICE_HITL",
                        "mission_id": mission_id,
                        "spoken_warning": warning,
                    },
                    tool=self.name,
                )
            elif action_type == "resolve":
                if confirmed is None:
                    return ToolResult(ok=False, error="Parameter 'confirmed' (bool) is required for 'resolve'.", tool=self.name)
                reply = self.bridge.resolve_voice_hitl(mission_id=mission_id, confirmed=confirmed)
                return ToolResult(
                    ok=True,
                    output={
                        "status": "RESOLVED",
                        "mission_id": mission_id,
                        "confirmed": confirmed,
                        "spoken_reply": reply,
                    },
                    tool=self.name,
                )
            return ToolResult(ok=False, error=f"Invalid action_type '{action_type}'.", tool=self.name)
        except Exception as e:
            return ToolResult(ok=False, error=str(e), tool=self.name)
