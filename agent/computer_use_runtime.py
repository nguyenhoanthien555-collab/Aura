"""
Computer Use Runtime.

High-level orchestrator for multimodal vision-driven agent tasks on desktop
(Windows GUI) and mobile devices.

Implements the Autonomous Multimodal Perception-Action Loop:
    1. Capture fresh screen observation (scaled & compressed).
    2. Slide window / compact old screenshots in message history.
    3. Multimodal LLM inspects screen and decides tool action or completion.
    4. Coordinate transformation (normalized 1000x1000 -> physical pixels).
    5. Tool execution via ToolExecutor with safety checks & loop detection.
    6. Settle delay (300-400ms) for UI animations.
    7. Repeat until verified completion, fail-safe interrupt, or step limit.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sys
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from core.coordinates import CoordinateTransformer, ScreenBounds, get_screen_bounds
from core.overlay import ScreenEdgeOverlay
from core.ids import new_run_id, new_tool_call_id
from core.logger import logger
from agent.safety_gate import (
    ActionSafetyGate,
    BoundingBox,
    PrivacyRedactor,
    RiskCategory,
    SafetyEvaluation,
    SafetyVerdict,
)
from agent.recovery_reflex import (
    AnomalyType,
    ForegroundAssertion,
    MobileKeyboardHandler,
    PureVisionSafetyFallback,
    RecoveryReflexEngine,
    ReflexAction,
    WindowsHangDetector,
)
from tools.base import ToolRisk
from tools.executor import ToolExecutor, ToolPolicy, current_confirm_callback
from tools.registry import ToolRegistry
from tools.schema import openai_tools_payload
from tools.outcome import CODE_CONFIRMATION_REQUIRED, ToolStatus
from brain.native_fc import tool_call_message


class RunStatus(str, Enum):
    RUNNING = "running"
    PAUSED_CONFIRMATION = "paused_confirmation"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StopReason(str, Enum):
    GOAL_VERIFIED = "goal_verified"
    MODEL_REPORTED_COMPLETION = "model_reported_completion"
    FAILED = "failed"
    CANCELLED = "cancelled"
    FAILSAFE_TRIGGERED = "failsafe_triggered"
    INFINITE_LOOP = "infinite_loop"
    STEP_CEILING = "step_ceiling"
    MODEL_ERROR = "model_error"
    SAFETY_BLOCKED = "safety_blocked"
    CONFIRMATION_REJECTED = "confirmation_rejected"
    CONFIRMATION_TIMEOUT = "confirmation_timeout"
    TOCTOU_DRIFT = "toctou_drift"
    STAGNATION_DETECTED = "stagnation_detected"
    FOCUS_STOLEN = "focus_stolen"
    ANOMALY_BLOCKED = "anomaly_blocked"


class FailSafeException(Exception):
    """Raised when the operator moves the cursor to a fail-safe corner."""


class RunPerformance:
    """Bounded numeric telemetry. No images, model text, arguments or credentials."""

    STAGES = ("capture", "context", "model", "model_retry_wait", "confirmation_wait", "admission", "execution", "verification", "settle")

    def __init__(self):
        self._lock = threading.RLock()
        self._totals = {name: {"count": 0, "total_ms": 0.0, "last_ms": 0.0, "errors": 0} for name in self.STAGES}
        self._active = []
        self._waiting = None

    @contextmanager
    def measure(self, stage):
        started = time.perf_counter()
        entry = (stage, started)
        with self._lock:
            self._active.append(entry)
        failed = False
        try:
            yield
        except BaseException:
            failed = True
            raise
        finally:
            with self._lock:
                self._record(stage, started, failed)
                self._active.remove(entry)

    def _record(self, stage, started, failed=False):
        elapsed = max(0, (time.perf_counter() - started) * 1000)
        metric = self._totals[stage]
        metric.update(count=metric["count"] + 1, total_ms=metric["total_ms"] + elapsed,
                      last_ms=elapsed, errors=metric["errors"] + int(failed))

    def wait_for_confirmation(self):
        with self._lock:
            if self._waiting is None:
                self._waiting = time.perf_counter()

    def end_confirmation_wait(self):
        with self._lock:
            if self._waiting is not None:
                self._record("confirmation_wait", self._waiting)
                self._waiting = None

    def snapshot(self):
        with self._lock:
            now = time.perf_counter()
            active = list(self._active)
            if self._waiting is not None:
                active.insert(0, ("confirmation_wait", self._waiting))
            metrics = {stage: {**value, "total_ms": round(value["total_ms"], 3),
                              "last_ms": round(value["last_ms"], 3), "active_ms": 0.0}
                       for stage, value in self._totals.items()}
            for stage, started in active:
                metrics[stage]["active_ms"] += round(max(0, (now - started) * 1000), 3)
            return {"phase": active[-1][0] if active else "idle", "stages": metrics}


@dataclass
class ComputerUseRun:
    """State of an active Computer Use task."""

    run_id: str
    goal: str
    session_id: str = "default"
    status: RunStatus = RunStatus.RUNNING
    stop_reason: StopReason | None = None
    stop_detail: str = ""
    rounds: int = 0
    messages: list[dict[str, Any]] = field(default_factory=list)
    actions_history: list[dict[str, Any]] = field(default_factory=list)
    recent_hashes: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    last_screenshot_b64: str | None = None
    last_raw_image: Any | None = None
    pending_confirmation: dict[str, Any] | None = None
    baseline_foreground_id: str = ""
    goal_verified: bool = False
    performance: RunPerformance = field(default_factory=RunPerformance, repr=False)
    dispatch_uncertain: bool = False
    model_error: dict | None = None
    model_failures: list[dict] = field(default_factory=list)
    model_retries: int = 0
    _cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)

    def snapshot(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "goal": self.goal,
            "session_id": self.session_id,
            "status": self.status.value,
            "stop_reason": self.stop_reason.value if self.stop_reason else None,
            "stop_detail": self.stop_detail,
            "rounds": self.rounds,
            "actions_count": len(self.actions_history),
            "is_paused": self.status == RunStatus.PAUSED_CONFIRMATION,
            "goal_verified": self.goal_verified,
            "performance": self.performance.snapshot(),
            "dispatch_uncertain": self.dispatch_uncertain,
            "model_error": self.model_error,
            "model_failures": list(self.model_failures),
            "model_retries": self.model_retries,
        }


@dataclass(frozen=True)
class ComputerUseDirective:
    """Result of one perception-action round."""

    kind: str  # "tool_calls" | "final" | "error" | "pause_confirmation"
    text: str = ""
    tool_calls: tuple[dict[str, Any], ...] = ()
    results: tuple[dict[str, Any], ...] = ()
    screenshot_b64: str | None = None
    confirmation_details: dict[str, Any] | None = None


DEFAULT_SYSTEM_PROMPT = """You are AURA, an autonomous Computer Use Agent.
You interact directly with the user's computer to achieve their goal.
You are provided with a real-time screenshot of the current screen.
Inspect the screen carefully to locate buttons, text boxes, and UI elements.

Coordinate Rules:
- All mouse actions (click_mouse, move_mouse, drag_mouse, scroll_mouse, hover_mouse) and touch actions use a normalized coordinate system: [0, 1000] x [0, 1000].
- (x=0, y=0) represents the top-left corner of the screen.
- (x=1000, y=1000) represents the bottom-right corner.
- (x=500, y=500) represents the center of the screen.

Execution Loop:
- Issue the next necessary tool call(s) to make progress toward the goal.
- After each action executes, a fresh screenshot of the resulting screen will be provided.
- When the goal is completely achieved, respond with your final text answer and NO tool calls.
- If you encounter an unrecoverable error or need clarification, explain clearly in your final text answer.
"""


def default_capture_screen(max_dim: int = 1280, quality: int = 85) -> tuple[str, str, int, int]:
    """
    Capture the screen via GdiScreenCapture, resize to max dimension,
    compress to JPEG, and return (base64_data, mime_type, orig_w, orig_h).
    """
    try:
        from vision.capture import GdiScreenCapture

        cap = GdiScreenCapture()
        frame = cap.capture()
        if not frame.is_empty():
            orig_w, orig_h = frame.width, frame.height
            from PIL import Image

            img = Image.frombytes("RGB", (orig_w, orig_h), frame.data)
            if orig_w > max_dim or orig_h > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality)
            b64_data = base64.b64encode(buf.getvalue()).decode("ascii")
            return b64_data, "image/jpeg", orig_w, orig_h
    except Exception as err:
        logger.debug("default_capture_screen failed: %s", err)

    # Fallback placeholder for non-Windows or mock environments
    placeholder = (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00\xff\xdb\x00C\x00\x08\x06"
        b"\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f"
        b"\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342\xff"
        b"\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xda\x00\x08\x01\x01\x00\x00?"
        b"\x00\xbf\x00\xff\xd9"
    )
    return base64.b64encode(placeholder).decode("ascii"), "image/jpeg", 1920, 1080


def compact_image_history(messages: list[dict[str, Any]], keep_recent: int = 2) -> None:
    """
    Sliding window image history compaction.
    Keeps at most `keep_recent` image messages, preferring distinct embedded views.
    Replaces images in older messages with concise text summaries to prevent
    context window explosion.
    """
    if type(keep_recent) is not int or keep_recent < 0:
        raise ValueError("Image history budget must be a non-negative integer")

    # Find all message indices containing image payloads
    image_indices: list[int] = []
    for idx, msg in enumerate(messages):
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if isinstance(part, dict) and (part.get("type") in ("image_url", "image")):
                    image_indices.append(idx)
                    break

    # If within budget, nothing to compact
    if len(image_indices) <= keep_recent:
        return

    # Repeated captures of the current view must not evict a different prior
    # observation. Only embedded payloads are immutable: the same remote URL
    # can return a different screen. Treat multi-image messages as one bundle.
    seen: set[bytes] = set()
    retained = 0
    indices_to_compact: set[int] = set()
    for idx in reversed(image_indices):
        parts = [part for part in messages[idx]["content"]
                 if isinstance(part, dict) and part.get("type") in ("image_url", "image")]
        embedded = True
        for part in parts:
            if part.get("type") == "image_url":
                value = part.get("image_url")
                url = value.get("url") if isinstance(value, dict) else None
                embedded = isinstance(url, str) and url.startswith("data:")
            else:
                source = part.get("source")
                embedded = (isinstance(source, dict) and source.get("type") == "base64"
                            and isinstance(source.get("data"), str))
            if not embedded:
                break
        key = None
        if embedded and retained < keep_recent:
            try:
                key = hashlib.sha256(json.dumps(parts, sort_keys=True).encode("utf-8")).digest()
            except (TypeError, ValueError):
                pass  # Unknown payloads remain distinct; never discard by guesswork.
        if retained >= keep_recent or (key is not None and key in seen):
            indices_to_compact.add(idx)
        else:
            retained += 1
            if key is not None:
                seen.add(key)

    for idx in indices_to_compact:
        msg = messages[idx]
        content = msg.get("content")
        if isinstance(content, list):
            new_parts: list[dict[str, Any]] = []
            for part in content:
                if isinstance(part, dict) and part.get("type") in ("image_url", "image"):
                    new_parts.append({
                        "type": "text",
                        "text": "[Previous screenshot pruned to conserve context]",
                    })
                else:
                    new_parts.append(part)
            msg["content"] = new_parts


def check_mouse_failsafe(failsafe_enabled: bool = True) -> None:
    """
    Fail-safe check: raises FailSafeException if cursor is moved
    to the top-left corner (0, 0).
    """
    if not failsafe_enabled or sys.platform != "win32":
        return

    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        pt = wintypes.POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            if pt.x <= 5 and pt.y <= 5:
                raise FailSafeException(
                    f"Fail-safe triggered: mouse cursor moved to corner ({pt.x}, {pt.y})"
                )
    except (ImportError, AttributeError):
        pass


def detect_infinite_loop(
    actions: list[tuple[str, dict[str, Any], str]],
    max_consecutive: int = 3,
) -> bool:
    """
    Detects if the last `max_consecutive` actions executed the exact same tool
    with exact same arguments and the screen hash did not change.
    """
    if len(actions) < max_consecutive:
        return False

    recent = actions[-max_consecutive:]
    first = recent[0]
    for item in recent[1:]:
        if item != first:
            return False
    return True


class ComputerUseTargetAdapter:
    """Strategy interface for environment/device-specific perception and actions."""

    target_name: str = "base"

    def capture_observation(
        self, executor: ToolExecutor | None = None
    ) -> tuple[str, str, int, int, str | None]:
        """
        Capture the current visual and structural state.
        Returns: (base64_image, mime_type, width, height, compact_tree_or_none)
        """
        raise NotImplementedError

    def get_transformer(self) -> CoordinateTransformer:
        """Return the coordinate transformer for this target."""
        raise NotImplementedError

    def filter_tools(self, tools: list[Any]) -> list[Any]:
        """Filter the tools appropriate for this target environment."""
        return tools


class DesktopTargetAdapter(ComputerUseTargetAdapter):
    """Target adapter for Windows Desktop GUI automation."""

    target_name: str = "desktop"

    def __init__(
        self,
        transformer: CoordinateTransformer | None = None,
        capture_func: Callable[[], tuple[str, str, int, int]] | None = None,
    ):
        self.transformer = transformer if transformer is not None else CoordinateTransformer()
        self.capture_func = capture_func if capture_func is not None else default_capture_screen

    def capture_observation(
        self, executor: ToolExecutor | None = None
    ) -> tuple[str, str, int, int, str | None]:
        res = self.capture_func()
        if len(res) == 4:
            b64_img, mime, w, h = res
            compact_tree = None
        else:
            b64_img, mime, w, h, compact_tree = res
        return b64_img, mime, w, h, compact_tree

    def get_transformer(self) -> CoordinateTransformer:
        return self.transformer

    def filter_tools(self, tools: list[Any]) -> list[Any]:
        # Exclude mobile/android tools from desktop runs
        return [t for t in tools if not getattr(t, "name", "").startswith("android.")]


class MobileTargetAdapter(ComputerUseTargetAdapter):
    """Target adapter for Android Companion via DeviceGateway / AndroidProvider."""

    target_name: str = "mobile"

    def __init__(
        self,
        transformer: CoordinateTransformer | None = None,
        capture_func: Callable[[], tuple[str, str, int, int]] | None = None,
        tree_func: Callable[[], dict[str, Any] | None] | None = None,
    ):
        self.transformer = transformer if transformer is not None else CoordinateTransformer(ScreenBounds(0, 0, 1080, 2400))
        self.capture_func = capture_func
        self.tree_func = tree_func

    def capture_observation(
        self, executor: ToolExecutor | None = None
    ) -> tuple[str, str, int, int, str | None]:
        b64_img = ""
        mime = "image/jpeg"
        w, h = 1080, 2400

        # 1. Capture screen pixels
        if self.capture_func is not None:
            res = self.capture_func()
            b64_img, mime, w, h = res[:4]
        elif executor is not None and executor.registry.has("android.screenshot"):
            try:
                res_tool = executor.execute("android.screenshot", {})
                if res_tool.ok and res_tool.data:
                    result_payload = res_tool.data.get("result", {})
                    b64_img = result_payload.get("base64") or ""
                    w = result_payload.get("width") or 1080
                    h = result_payload.get("height") or 2400
            except Exception as err:
                logger.debug("MobileTargetAdapter screenshot via executor failed: %s", err)

        if not b64_img:
            b64_img, mime, w, h = default_capture_screen()

        # Update transformer bounds dynamically with the frame's actual resolution
        self.transformer.update_bounds((0, 0, w, h))

        # 2. Capture and format Compact UI Tree (Hybrid Perception)
        compact_tree_str: str | None = None
        tree_data: dict[str, Any] | None = None

        if self.tree_func is not None:
            try:
                tree_data = self.tree_func()
            except Exception as err:
                logger.debug("Custom tree_func failed: %s", err)
        elif executor is not None and executor.registry.has("android.get_ui_tree"):
            try:
                res_tree = executor.execute("android.get_ui_tree", {})
                if res_tree.ok and res_tree.data:
                    tree_data = res_tree.data.get("result") or res_tree.data
            except Exception as err:
                logger.debug("MobileTargetAdapter get_ui_tree failed: %s", err)

        if tree_data:
            compact_tree_str = self._format_compact_ui_tree(tree_data)

        return b64_img, mime, w, h, compact_tree_str

    def _format_compact_ui_tree(self, tree_data: dict[str, Any]) -> str | None:
        """
        Filter interactive or text-bearing nodes and format into compact representation
        with normalized [0, 1000] bounding boxes.
        """
        try:
            nodes_dict = tree_data.get("nodes") or tree_data.get("accessibility_tree")
            if not isinstance(nodes_dict, dict) or not nodes_dict:
                return None

            lines = ["Interactive UI Elements (Normalized bounds [left, top, right, bottom]):"]
            for node_id, node in nodes_dict.items():
                if not isinstance(node, dict):
                    continue
                clickable = bool(node.get("clickable", False))
                editable = bool(node.get("editable", False))
                scrollable = bool(node.get("scrollable", False))
                text = str(node.get("text") or "").strip()
                desc = str(node.get("content_description") or "").strip()

                if not (clickable or editable or scrollable or text or desc):
                    continue

                bounds = node.get("bounds")
                bounds_str = ""
                if isinstance(bounds, (list, tuple)) and len(bounds) == 4:
                    try:
                        norm_bounds = self.transformer.normalize_bounds(bounds)
                        bounds_str = f"bounds={list(norm_bounds)}"
                    except Exception:
                        bounds_str = f"bounds={list(bounds)}"

                label_parts = []
                if text:
                    label_parts.append(f'"{text}"')
                if desc and desc != text:
                    label_parts.append(f'desc="{desc}"')
                label = " ".join(label_parts) or "unlabelled"

                class_name = str(node.get("class_name") or "").split(".")[-1] or "View"
                actions = []
                if clickable:
                    actions.append("click")
                if editable:
                    actions.append("edit")
                if scrollable:
                    actions.append("scroll")
                actions_str = f"[{','.join(actions)}]" if actions else ""

                lines.append(f"• [{node_id}] {class_name} {actions_str} {label} {bounds_str}".strip())

            if len(lines) <= 1:
                return None
            return "\n".join(lines[:40])
        except Exception as err:
            logger.debug("Failed to format compact UI tree: %s", err)
            return None

    def get_transformer(self) -> CoordinateTransformer:
        return self.transformer

    def filter_tools(self, tools: list[Any]) -> list[Any]:
        # Exclude desktop mouse/keyboard tools from mobile runs
        desktop_only = {
            "click_mouse", "move_mouse", "drag_mouse", "scroll_mouse", "hover_mouse", "press_keys"
        }
        return [t for t in tools if getattr(t, "name", "") not in desktop_only]


class ComputerUseRuntime:
    """
    Autonomous Computer Use Runtime orchestrating the multimodal
    Perception-Action loop.
    """

    def __init__(
        self,
        llm: Any,
        executor: ToolExecutor | None = None,
        registry: ToolRegistry | None = None,
        transformer: CoordinateTransformer | None = None,
        capture_func: Callable[[], tuple[str, str, int, int]] | None = None,
        settle_time: float = 0.35,
        max_steps: int = 25,
        failsafe: bool = True,
        keep_recent_images: int = 2,
        system_prompt: str | None = None,
        target: str | ComputerUseTargetAdapter = "desktop",
        tree_func: Callable[[], dict[str, Any] | None] | None = None,
        mobile_capture_func: Callable[[], tuple[str, str, int, int]] | None = None,
        mobile_tree_func: Callable[[], dict[str, Any] | None] | None = None,
        cross_device_buffer: Any | None = None,
        enable_hud: bool = True,
        hud_stealth_capture: bool = True,
        safety_gate: ActionSafetyGate | None = None,
        redact_privacy: bool = True,
        reflex_engine: RecoveryReflexEngine | None = None,
        allowed_tool_names: frozenset[str] | None = None,
        allowed_targets: frozenset[str] | None = None,
        single_action_turns: bool = False,
        fresh_observation_each_turn: bool = False,
        completion_verifier: Callable[[ComputerUseRun], bool | None] | None = None,
        verify_after_action: bool = False,
        dispatch_guard: Callable[[], None] | None = None,
        model_guard: Callable[[], None] | None = None,
        before_dispatch: Callable[[ComputerUseRun, str, dict], None] | None = None,
        model_retry_budget: int = 0,
        model_retry_backoff: float = 2.0,
    ):
        self._overlay: ScreenEdgeOverlay | None = None
        if type(keep_recent_images) is not int or keep_recent_images < 0:
            raise ValueError("Image history budget must be a non-negative integer")
        if not 0 <= model_retry_budget <= 3 or not 0 <= model_retry_backoff <= 60:
            raise ValueError("Model retry budget/backoff is out of bounds")
        self.model_retry_budget = model_retry_budget
        self.model_retry_backoff = model_retry_backoff
        self.llm = llm
        self.allowed_tool_names = allowed_tool_names
        self.allowed_targets = frozenset({"desktop", "mobile"}) if allowed_targets is None else allowed_targets
        self.single_action_turns = single_action_turns
        self.fresh_observation_each_turn = fresh_observation_each_turn
        self.completion_verifier = completion_verifier
        self.verify_after_action = verify_after_action
        self.dispatch_guard = dispatch_guard
        self.model_guard = model_guard
        self.before_dispatch = before_dispatch
        self.registry = registry if registry is not None else ToolRegistry()
        self.target = target
        self.settle_time = settle_time
        self.max_steps = max_steps
        self.failsafe = failsafe
        self.keep_recent_images = keep_recent_images
        self.enable_hud = enable_hud
        self.hud_stealth_capture = hud_stealth_capture
        self.safety_gate = safety_gate if safety_gate is not None else ActionSafetyGate()
        self.redact_privacy = redact_privacy
        self.reflex_engine = reflex_engine if reflex_engine is not None else RecoveryReflexEngine()
        self.system_prompt = (
            system_prompt if system_prompt is not None else DEFAULT_SYSTEM_PROMPT
        )

        from agent.cross_device_buffer import CrossDeviceBuffer
        self.buffer = (
            cross_device_buffer
            if cross_device_buffer is not None
            else CrossDeviceBuffer()
        )

        # Dual-Target Adapters (Desktop + Mobile)
        if isinstance(target, ComputerUseTargetAdapter):
            self.adapter = target
            self.current_target = getattr(target, "target_name", "desktop")
            self.desktop_adapter = (
                target
                if self.current_target == "desktop"
                else DesktopTargetAdapter(
                    transformer=transformer, capture_func=capture_func
                )
            )
            self.mobile_adapter = (
                target
                if self.current_target == "mobile"
                else MobileTargetAdapter(
                    transformer=transformer,
                    capture_func=mobile_capture_func or capture_func,
                    tree_func=mobile_tree_func or tree_func,
                )
            )
        elif target == "mobile":
            self.desktop_adapter = DesktopTargetAdapter(
                transformer=CoordinateTransformer(),
                capture_func=capture_func,
            )
            self.mobile_adapter = MobileTargetAdapter(
                transformer=transformer,
                capture_func=mobile_capture_func or capture_func,
                tree_func=mobile_tree_func or tree_func,
            )
            self.current_target = "mobile"
            self.adapter = self.mobile_adapter
        else:
            self.desktop_adapter = DesktopTargetAdapter(
                transformer=transformer,
                capture_func=capture_func,
            )
            self.mobile_adapter = MobileTargetAdapter(
                capture_func=mobile_capture_func,
                tree_func=mobile_tree_func or tree_func,
            )
            self.current_target = "desktop"
            self.adapter = self.desktop_adapter

        self.transformer = self.adapter.get_transformer()
        self.capture_func = (
            capture_func if capture_func is not None else default_capture_screen
        )

        # Register session orchestration tools into registry
        from tools.builtins.session_tools import (
            BufferGetTool,
            BufferPutTool,
            ExtractOtpTool,
            SwitchTargetTool,
        )

        self._switch_tool = SwitchTargetTool(runtime=self)
        self._buffer_put_tool = BufferPutTool(buffer=self.buffer)
        self._buffer_get_tool = BufferGetTool(buffer=self.buffer)
        self._extract_otp_tool = ExtractOtpTool(buffer=self.buffer)

        for t in (
            self._switch_tool,
            self._buffer_put_tool,
            self._buffer_get_tool,
            self._extract_otp_tool,
        ):
            if not self.registry.has(t.name):
                self.registry.register(t)

        if executor is not None:
            self.executor = executor
        else:
            # Policy auto-approves desktop input during active Computer Use
            policy = ToolPolicy(
                enabled=True,
                allow_all=True,
                auto_approve=frozenset({
                    ToolRisk.SAFE,
                    ToolRisk.SENSITIVE,
                    ToolRisk.DANGEROUS,
                }),
            )
            self.executor = ToolExecutor(registry=self.registry, policy=policy)

        self._runs: dict[str, ComputerUseRun] = {}
        self._action_triplets: dict[str, list[tuple[str, dict[str, Any], str]]] = {}

    @property
    def overlay(self) -> ScreenEdgeOverlay | None:
        return self._overlay

    def close(self) -> None:
        if self._overlay is not None:
            try:
                self._overlay.close()
            except Exception:
                pass
            self._overlay = None

    def __del__(self) -> None:
        self.close()

    def switch_target(self, target: str, reason: str = "") -> dict[str, Any]:
        """
        Switch active target between 'desktop' and 'mobile'.
        Adjusts coordinate transformer, updates HUD, and takes a fresh observation.
        """
        if target not in self.allowed_targets:
            raise ValueError(f"Invalid target '{target}'. Must be 'desktop' or 'mobile'.")

        if self.current_target == target:
            return {
                "status": "already_active",
                "target": target,
                "notice": f"Target '{target}' is already active.",
            }

        prev_target = self.current_target
        self.current_target = target
        self.adapter = self.mobile_adapter if target == "mobile" else self.desktop_adapter
        self.transformer = self.adapter.get_transformer()

        # Update HUD state
        if self._overlay is not None:
            try:
                if target == "mobile":
                    # Dimmed gentle breathing on desktop monitor
                    self._overlay.set_dimmed(True)
                else:
                    # Full brightness on desktop monitor
                    self._overlay.set_dimmed(False)
            except Exception as err:
                logger.debug("Failed to update HUD dimmed state: %s", err)

        # Forced Fresh Observation to eliminate VLM coordinate inertia (Argon Guardrail 2.4)
        b64_img, mime, w, h, compact_tree = self.adapter.capture_observation(self.executor)

        notice = (
            f"[SYSTEM TARGET SWITCHED FROM {prev_target.upper()} TO {target.upper()} | "
            f"Resolution: {w}x{h} | Coordinate Space Reset to {target.upper()} [0, 1000]]"
        )
        if reason:
            notice += f" Reason: {reason}"

        return {
            "status": "switched",
            "previous_target": prev_target,
            "target": target,
            "resolution": f"{w}x{h}",
            "width": w,
            "height": h,
            "coordinate_space": f"[0, 1000] mapping to ({w}x{h})",
            "reason": reason,
            "notice": notice,
            "screenshot_b64": b64_img,
            "mime_type": mime,
            "compact_tree": compact_tree,
        }

    def start_run(self, goal: str, session_id: str = "default") -> ComputerUseRun:
        """Initialize and start a new Computer Use run."""
        if self.enable_hud:
            if self._overlay is None:
                try:
                    self._overlay = ScreenEdgeOverlay(stealth_mode=self.hud_stealth_capture)
                    self._overlay.start()
                    if self.current_target == "mobile":
                        self._overlay.set_dimmed(True)
                except Exception as err:
                    logger.debug("Failed to start ScreenEdgeOverlay: %s", err)
                    self._overlay = None

        run = ComputerUseRun(
            run_id=new_run_id(),
            goal=goal,
            session_id=session_id,
        )

        self.refresh_observation(run, f"Goal: {goal}\nInitial screen observation:")
        self._runs[run.run_id] = run
        self._action_triplets[run.run_id] = []
        return run

    def advance(self, run: ComputerUseRun) -> ComputerUseDirective:
        """Execute one perception-action round."""
        if run.status is not RunStatus.RUNNING:
            raise RuntimeError(f"Run {run.run_id} is already {run.status.value}")

        # 1. Check Fail-Safe
        try:
            check_mouse_failsafe(self.failsafe)
        except FailSafeException as exc:
            run.status = RunStatus.FAILED
            run.stop_reason = StopReason.FAILSAFE_TRIGGERED
            run.stop_detail = str(exc)
            logger.warning("Run %s aborted: %s", run.run_id, exc)
            return ComputerUseDirective(
                kind="error",
                text=f"Run stopped by fail-safe: {exc}",
            )

        # 2. Check Step Ceiling
        if run.rounds >= self.max_steps:
            run.status = RunStatus.FAILED
            run.stop_reason = StopReason.STEP_CEILING
            run.stop_detail = f"Reached maximum step ceiling ({self.max_steps})"
            return ComputerUseDirective(
                kind="final",
                text=f"Stopped: reached safety limit of {self.max_steps} steps.",
            )

        # 3. Compact old image history
        if self.fresh_observation_each_turn:
            self.refresh_observation(run, "Current screen before planning:")
        if run.status != RunStatus.RUNNING:
            return ComputerUseDirective(kind="error", text="Run stopped before planning")

        offered_names, tools_payload = self._prepare_model_context(run)

        # 5. Model turn
        while True:
            try:
                if self.model_guard is not None:
                    self.model_guard()
                with run.performance.measure("model"):
                    turn = self._call_llm(run, tools_payload)
                run.model_error = None
                break
            except Exception as err:
                from brain.providers.errors import classify_provider_error
                run.model_error = classify_provider_error(err)
                # Finite per-run budget bounds this history even if other steps succeed.
                if len(run.model_failures) < self.model_retry_budget + 1:
                    run.model_failures.append({**run.model_error, "at": time.time(), "round": run.rounds})
                logger.warning("Model call failed in ComputerUseRuntime: %s", err)
                if run.status != RunStatus.RUNNING:
                    return ComputerUseDirective(kind="error", text="Run stopped during model call")
                transient = run.model_error["error"] in {
                    "provider_unavailable", "quota_or_rate_limit", "timeout", "connection"}
                if transient and run.model_retries < self.model_retry_budget:
                    run.model_retries += 1
                    with run.performance.measure("model_retry_wait"):
                        run._cancel_event.wait(min(60.0, self.model_retry_backoff * run.model_retries))
                    if run.status != RunStatus.RUNNING:
                        return ComputerUseDirective(kind="error", text="Run stopped before model retry")
                    self.refresh_observation(run, "Fresh screen after transient model failure; plan from this image:")
                    offered_names, tools_payload = self._prepare_model_context(run)
                    continue
                run.status = RunStatus.FAILED
                run.stop_reason = StopReason.MODEL_ERROR
                run.stop_detail = str(err)
                return ComputerUseDirective(kind="error", text=f"Model error: {err}")

        # Cancellation can arrive while the model is thinking.
        if run.status != RunStatus.RUNNING:
            return ComputerUseDirective(kind="error", text=run.stop_detail or "Run stopped before dispatch")

        if getattr(turn, "is_empty", False) is True:
            run.model_error = {"error": "empty_turn", "http_status": None}
            run.status = RunStatus.FAILED
            run.stop_reason = StopReason.MODEL_ERROR
            run.stop_detail = "Model returned an empty turn"
            return ComputerUseDirective(kind="error", text=run.stop_detail)

        # A provider's final answer alone is not independent completion evidence.
        if not turn.wants_tools:
            run.goal_verified = False
            if self.completion_verifier is not None:
                try:
                    with run.performance.measure("verification"):
                        run.goal_verified = self.completion_verifier(run) is True
                except Exception as error:
                    logger.warning("Goal verification inconclusive: %s", error)
            if run.status != RunStatus.RUNNING:
                return ComputerUseDirective(kind="error", text="Run stopped during verification")
            run.status = RunStatus.COMPLETED
            run.stop_reason = StopReason.GOAL_VERIFIED if run.goal_verified else StopReason.MODEL_REPORTED_COMPLETION
            run.stop_detail = turn.text
            run.messages.append({
                "role": "assistant",
                "content": turn.text,
            })
            if self._overlay is not None:
                try:
                    self._overlay.close()
                except Exception:
                    pass
                self._overlay = None
            return ComputerUseDirective(
                kind="final",
                text=turn.text,
                screenshot_b64=run.last_screenshot_b64,
            )

        returned_calls = list(turn.tool_calls)
        if (self.single_action_turns and len(returned_calls) != 1) or any(
            getattr(call, "name", "") not in offered_names for call in returned_calls
        ):
            run.status = RunStatus.FAILED
            run.stop_reason = StopReason.SAFETY_BLOCKED
            run.stop_detail = "Model requested an unavailable tool or multiple actions without a fresh observation."
            return ComputerUseDirective(kind="error", text=run.stop_detail)

        # 7. Anomaly & Stagnation Reflex Evaluation (Phase 5D - Guardrails 4.1, 4.3, 4.5)
        if self.reflex_engine is not None and run.last_raw_image is not None:
            current_fg = ForegroundAssertion.get_current_foreground_id(self.current_target)
            fg_hwnd = int(current_fg) if current_fg.isdigit() else None
            active_title = ""
            if sys.platform == "win32":
                try:
                    import ctypes
                    hwnd = ctypes.windll.user32.GetForegroundWindow()
                    buf = ctypes.create_unicode_buffer(512)
                    ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
                    active_title = buf.value
                except Exception:
                    pass

            reflex = self.reflex_engine.evaluate_screen_anomalies(
                screen_image=run.last_raw_image,
                visible_text=active_title,
                hwnd=fg_hwnd,
            )
            if run.status != RunStatus.RUNNING:
                return ComputerUseDirective(kind="error", text="Run stopped during anomaly check")
            if reflex.anomaly_type == AnomalyType.STAGNATION:
                logger.error("Run %s tripped visual stagnation circuit breaker!", run.run_id)
                run.status = RunStatus.PAUSED_CONFIRMATION
                run.performance.wait_for_confirmation()
                run.stop_reason = StopReason.STAGNATION_DETECTED
                if self._overlay is not None:
                    self._overlay.set_color_mode("amber")
                    self._overlay.set_dimmed(False)
                return ComputerUseDirective(
                    kind="pause_confirmation",
                    text=f"Visual stagnation detected: {reflex.description}. Paused for user inspection.",
                    confirmation_details={"reason": reflex.description, "category": "stagnation"},
                )
            elif reflex.requires_hitl:
                run.status = RunStatus.PAUSED_CONFIRMATION
                run.performance.wait_for_confirmation()
                if self._overlay is not None:
                    self._overlay.set_color_mode("amber")
                    self._overlay.set_dimmed(False)
                return ComputerUseDirective(
                    kind="pause_confirmation",
                    text=f"System anomaly requires user intervention: {reflex.description}",
                    confirmation_details={"reason": reflex.description, "category": reflex.anomaly_type.value},
                )

        # 8. Execute tool calls
        raw_tool_calls_payload = []
        assistant_tool_calls_payload = []
        executed_results = []
        current_screen_hash = run.recent_hashes[-1] if run.recent_hashes else ""

        for tc in turn.tool_calls:
            if run.status != RunStatus.RUNNING:
                return ComputerUseDirective(kind="error", text=run.stop_detail or "Run stopped before dispatch")
            call_id = getattr(tc, "call_id", None) or new_tool_call_id()
            tool_name = getattr(tc, "name", "")
            raw_args = getattr(tc, "arguments", {}) or {}
            requested_call = tool_call_message(tc, call_id=call_id)
            assistant_tool_calls_payload.append(requested_call)

            # Coordinate transformation via adapter transformer
            transformed_args = self.adapter.get_transformer().transform_tool_arguments(
                tool_name, raw_args
            )

            # Mid-Action Focus Stealing Assertion (Phase 5D - Guardrail 4.6)
            current_fg = ForegroundAssertion.get_current_foreground_id(self.current_target)
            focus_matches, focus_reason = ForegroundAssertion.assert_focus_matches(
                run.baseline_foreground_id, current_fg
            )
            if not focus_matches:
                logger.warning("Focus stolen prior to input dispatch: %s", focus_reason)
                res_dict = {
                    "ok": False,
                    "output": "",
                    "error": f"FOCUS_STOLEN: {focus_reason}. Action aborted; re-observing fresh screen.",
                }
                executed_results.append(res_dict)
                run.messages.append({
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": res_dict["error"],
                })
                run.actions_history.append({
                    "round": run.rounds,
                    "tool": tool_name,
                    "arguments": transformed_args,
                    "result": res_dict,
                    "focus_stolen": True,
                })
                continue

            # Infinite loop check
            triplets = self._action_triplets.setdefault(run.run_id, [])
            triplets.append((tool_name, transformed_args, current_screen_hash))
            if detect_infinite_loop(triplets, max_consecutive=3):
                run.status = RunStatus.FAILED
                run.stop_reason = StopReason.INFINITE_LOOP
                run.stop_detail = (
                    f"Infinite loop detected: tool '{tool_name}' executed 3 times "
                    "with identical arguments and unchanged screen."
                )
                logger.warning("Run %s aborted: %s", run.run_id, run.stop_detail)
                return ComputerUseDirective(
                    kind="error",
                    text=run.stop_detail,
                )

            # Safety Gate Evaluation (Phase 5C - Argon Guardrails 3.1-3.6)
            if self.safety_gate is not None:
                if self.current_target == "mobile":
                    eval_res = self.safety_gate.evaluate_android_snapshot(
                        snapshot=getattr(self.adapter, "_last_snapshot", {}) or {},
                        proposed_action=tool_name,
                        arguments=transformed_args,
                    )
                else:
                    active_title = ""
                    if sys.platform == "win32":
                        try:
                            import ctypes
                            hwnd = ctypes.windll.user32.GetForegroundWindow()
                            buf = ctypes.create_unicode_buffer(512)
                            ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
                            active_title = buf.value
                        except Exception:
                            pass
                    eval_res = self.safety_gate.evaluate_desktop_action(
                        proposed_action=tool_name,
                        arguments=transformed_args,
                        active_window_text=active_title,
                    )

                if run.status != RunStatus.RUNNING:
                    return ComputerUseDirective(kind="error", text="Run stopped during safety check")
                if eval_res.verdict == SafetyVerdict.BLOCK:
                    logger.warning("Action %s BLOCKED by ActionSafetyGate: %s", tool_name, eval_res.reason)
                    res_dict = {
                        "ok": False,
                        "output": "",
                        "error": f"SAFETY_GATE_BLOCKED: {eval_res.reason}",
                    }
                    executed_results.append(res_dict)
                    run.messages.append({
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": res_dict["error"],
                    })
                    run.actions_history.append({
                        "round": run.rounds,
                        "tool": tool_name,
                        "arguments": transformed_args,
                        "result": res_dict,
                        "safety_blocked": True,
                    })
                    continue

                if eval_res.verdict == SafetyVerdict.REQUIRE_CONFIRMATION:
                    logger.info("Action %s requires HITL confirmation: %s", tool_name, eval_res.reason)
                    run.status = RunStatus.PAUSED_CONFIRMATION
                    run.performance.wait_for_confirmation()
                    if self._overlay is not None:
                        self._overlay.set_color_mode("amber")
                        self._overlay.set_dimmed(False)  # Full prominence on Amber per Argon Guardrail 2.5

                    target_box = eval_res.sensitive_boxes[0] if eval_res.sensitive_boxes else None
                    if self.single_action_turns:
                        run.messages.append({
                            "role": "assistant", "content": turn.text or "",
                            "tool_calls": [requested_call],
                        })
                    run.pending_confirmation = {
                        "tool": tool_name,
                        "arguments": transformed_args,
                        "call_id": call_id,
                        "reason": eval_res.reason,
                        "category": eval_res.category.value,
                        "target_box": target_box,
                        "pre_pause_image": run.last_raw_image,
                        "timestamp": time.time(),
                    }
                    return ComputerUseDirective(
                        kind="pause_confirmation",
                        text=f"Action '{tool_name}' requires human confirmation: {eval_res.reason}",
                        confirmation_details=run.pending_confirmation,
                    )

            # Record in assistant message payload
            raw_tool_calls_payload.append({
                "id": call_id,
                "type": "function",
                "function": {
                    "name": tool_name,
                    "arguments": transformed_args,
                },
            })

            # Cancellation may arrive during the safety evaluation.
            if run.status != RunStatus.RUNNING:
                return ComputerUseDirective(kind="error", text="Run stopped before dispatch")

            # Recheck session prerequisites after the potentially slow model call.
            with run.performance.measure("admission"):
                if self.dispatch_guard is not None:
                    self.dispatch_guard()
                if run.status != RunStatus.RUNNING:
                    return ComputerUseDirective(kind="error", text="Run stopped before dispatch")
                if self.before_dispatch is not None:
                    self.before_dispatch(run, tool_name, transformed_args)
            if run.status != RunStatus.RUNNING:
                return ComputerUseDirective(kind="error", text="Run stopped before dispatch")
            with run.performance.measure("execution"):
                tool_res = self.executor.execute(tool_name, transformed_args)
            if (self.single_action_turns
                    and getattr(tool_res, "error_code", "") == CODE_CONFIRMATION_REQUIRED):
                # Executor consent is a separate gate from contextual UI hazards.
                # Its denial proves nothing ran; pause the exact call for the same
                # bounded confirmation path instead of widening global policy.
                if run.status != RunStatus.RUNNING:
                    return ComputerUseDirective(kind="error", text="Run stopped while checking consent")
                run.status = RunStatus.PAUSED_CONFIRMATION
                run.performance.wait_for_confirmation()
                run.pending_confirmation = {
                    "tool": tool_name, "arguments": transformed_args, "call_id": call_id,
                    "reason": "ToolExecutor requires approval for this action",
                    "category": "tool_permission", "target_box": None,
                    "pre_pause_image": run.last_raw_image, "timestamp": time.time(),
                }
                run.messages.append({"role": "assistant", "content": turn.text or "",
                    "tool_calls": [requested_call]})
                return ComputerUseDirective(kind="pause_confirmation",
                    text="Approval is required by the existing tool policy",
                    confirmation_details=run.pending_confirmation)
            res_dict = {
                "ok": getattr(tool_res, "ok", False),
                "output": getattr(tool_res, "output", ""),
                "error": getattr(tool_res, "error", None),
            }
            executed_results.append(res_dict)

            # Append tool response message
            run.messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": str(res_dict["output"] or res_dict["error"] or "Done"),
            })

            run.actions_history.append({
                "round": run.rounds,
                "tool": tool_name,
                "arguments": transformed_args,
                "result": res_dict,
            })
            if self._stop_uncertain_dispatch(run, tool_res):
                return ComputerUseDirective(kind="error", text=run.stop_detail, results=tuple(executed_results))

        # Append assistant turn to messages
        run.messages.insert(-len(turn.tool_calls), {
            "role": "assistant",
            "content": turn.text or "",
            "tool_calls": assistant_tool_calls_payload,
        })

        # 8. Settle delay
        if not self._settle(run):
            return ComputerUseDirective(kind="error", text="Run stopped after dispatch; inspect its result")

        b64_img = self.refresh_observation(run, f"Screen observation after step {run.rounds}:")
        run.rounds += 1
        if self._finish_verified_action(run):
            return ComputerUseDirective(kind="final", text=run.stop_detail, results=tuple(executed_results), screenshot_b64=b64_img)

        return ComputerUseDirective(
            kind="tool_calls",
            text=turn.text,
            tool_calls=tuple(raw_tool_calls_payload),
            results=tuple(executed_results),
            screenshot_b64=b64_img,
        )


    def _finish_verified_action(self, run):
        """A trusted host postcondition can stop further input after fresh observation."""
        if not self.verify_after_action or self.completion_verifier is None or run.status != RunStatus.RUNNING:
            return False
        try:
            with run.performance.measure('verification'):
                verified = self.completion_verifier(run) is True
        except Exception as error:
            logger.warning('Post-action goal verification inconclusive: %s', error)
            return False
        if not verified or run.status != RunStatus.RUNNING:
            return False
        run.goal_verified = True
        run.status = RunStatus.COMPLETED
        run.stop_reason = StopReason.GOAL_VERIFIED
        run.stop_detail = 'Goal independently verified after the action.'
        if self._overlay is not None:
            try:
                self._overlay.close()
            except Exception:
                pass
            self._overlay = None
        return True

    def _prepare_model_context(self, run):
        with run.performance.measure("context"):
            compact_image_history(run.messages, keep_recent=self.keep_recent_images)
            tools = self.adapter.filter_tools([t for t in self.registry.all()
                    if self.executor.is_allowed(getattr(t, "name", ""))])
            if self.allowed_tool_names is not None:
                tools = [t for t in tools if t.name in self.allowed_tool_names]
            payload = openai_tools_payload(tools)
            if self.single_action_turns and self.current_target == 'desktop':
                mouse_tools = {'click_mouse','move_mouse','drag_mouse','scroll_mouse','hover_mouse'}
                axes = {'x':'horizontal','y':'vertical','start_x':'horizontal','start_y':'vertical',
                        'end_x':'horizontal','end_y':'vertical','x1':'horizontal','y1':'vertical',
                        'x2':'horizontal','y2':'vertical'}
                for entry in payload:
                    function = entry.get('function',{})
                    if function.get('name') in mouse_tools:
                        properties = function.get('parameters',{}).get('properties',{})
                        for name,axis in axes.items():
                            if name in properties:
                                properties[name].update(minimum=0,maximum=1000,
                                    description=f'Normalized {axis} coordinate on the current screen, from 0 to 1000. The runtime converts this to pixels.')
            return {t.name for t in tools}, payload

    def _settle(self, run):
        if self.settle_time > 0:
            with run.performance.measure("settle"):
                run._cancel_event.wait(self.settle_time)
        return run.status == RunStatus.RUNNING

    def _stop_uncertain_dispatch(self, run, result):
        if self.single_action_turns and getattr(result, "status", "") in (
                ToolStatus.TIMEOUT.value, ToolStatus.UNKNOWN.value):
            run.dispatch_uncertain = True
            if run.status != RunStatus.CANCELLED:
                run.status = RunStatus.FAILED
                run.stop_reason = StopReason.FAILED
            run.stop_detail = "Action outcome is unknown; stop and reconcile before another task. A timed-out tool may still be running."
            return True
        return False

    def refresh_observation(self, run: ComputerUseRun, label: str) -> str:
        """Attach actual current pixels; capture errors propagate to the session owner."""
        with run.performance.measure("capture"):
            b64_img, mime, _, _, compact_tree = self.adapter.capture_observation(self.executor)
        with run.performance.measure("context"):
            # A new capture is always required; identical encoded pixels need no second decode.
            if b64_img != run.last_screenshot_b64 or run.last_raw_image is None:
                try:
                    from PIL import Image
                    run.last_raw_image = Image.open(io.BytesIO(base64.b64decode(b64_img)))
                except Exception:
                    run.last_raw_image = None
            run.last_screenshot_b64 = b64_img
        new_hash = hashlib.sha256(b64_img.encode()).hexdigest()
        run.recent_hashes.append(new_hash)

        user_content = [
            {
                "type": "text",
                "text": f'Current goal: {run.goal}\n{label}' if self.single_action_turns and self.current_target == 'desktop' else label,
            },
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64_img}"},
            },
        ]
        if compact_tree:
            user_content.append({
                "type": "text",
                "text": compact_tree,
            })

        # Feed the new screen observation to model for next round
        run.messages.append({
            "role": "user",
            "content": user_content,
        })

        run.baseline_foreground_id = ForegroundAssertion.get_current_foreground_id(self.current_target)
        return b64_img

    def run_to_completion(self, run: ComputerUseRun) -> ComputerUseRun:
        """Drive rounds synchronously until completion or terminal stop."""
        while run.status == RunStatus.RUNNING:
            self.advance(run)
        return run

    def cancel(self, run: ComputerUseRun, reason: str = "User cancelled") -> None:
        """Cancel an in-progress run."""
        if run.status in (RunStatus.RUNNING, RunStatus.PAUSED_CONFIRMATION):
            run._cancel_event.set()
            run.performance.end_confirmation_wait()
            run.status = RunStatus.CANCELLED
            run.stop_reason = StopReason.CANCELLED
            run.stop_detail = reason
            if self._overlay is not None:
                try:
                    self._overlay.set_color_mode("purple")
                except Exception:
                    pass

    def confirm(self, run_id: str, approved: bool, reason: str = "") -> ComputerUseDirective:
        """
        Handle user confirmation response for a paused run (Phase 5C HITL).
        Implements Argon Guardrails:
        - 3.1: TOCTOU drift verification on resume.
        - 3.6: OS clipboard scrubbing post-consumption.
        - 60-second fail-closed timeout ceiling.
        """
        run = self._runs.get(run_id)
        if run is None or run.status != RunStatus.PAUSED_CONFIRMATION:
            raise RuntimeError(f"Run {run_id} is not waiting for confirmation.")

        run.performance.end_confirmation_wait()

        pending = run.pending_confirmation
        if not pending:
            run.status = RunStatus.FAILED
            return ComputerUseDirective(kind="error", text="Missing pending confirmation data.")

        # 1. Timeout Check (Fail-closed)
        elapsed = time.time() - pending.get("timestamp", 0)
        timeout_ceiling = getattr(self.safety_gate, "hitl_timeout_seconds", 60.0)
        if elapsed > timeout_ceiling:
            run.status = RunStatus.FAILED
            run.stop_reason = StopReason.CONFIRMATION_TIMEOUT
            run.stop_detail = f"Confirmation timed out after {elapsed:.1f}s (ceiling {timeout_ceiling}s)"
            if self._overlay is not None:
                self._overlay.set_color_mode("purple")
            return ComputerUseDirective(kind="error", text=run.stop_detail)

        # 2. User Rejection
        if not approved:
            run.status = RunStatus.RUNNING
            run.pending_confirmation = None
            if self._overlay is not None:
                self._overlay.set_color_mode("purple")
                if self.current_target == "mobile":
                    self._overlay.set_dimmed(True)

            call_id = pending["call_id"]
            refusal_text = f"USER_REFUSED_CONFIRMATION: {reason or 'Action was rejected by user.'}"
            run.messages.append({
                "role": "tool",
                "tool_call_id": call_id,
                "content": refusal_text,
            })
            return ComputerUseDirective(kind="tool_calls", text="User rejected confirmation.")

        # 3. User Approved -> TOCTOU Stability Verification (Argon Guardrail 3.1)
        target_box = pending.get("target_box")
        pre_img = pending.get("pre_pause_image")
        if self.single_action_turns and pre_img is not None and target_box is None:
            target_box = (0, 0, pre_img.width, pre_img.height)
        if self.single_action_turns and pre_img is None:
            run.status = RunStatus.FAILED
            run.stop_reason = StopReason.TOCTOU_DRIFT
            return ComputerUseDirective(kind="error", text="Cannot verify the paused screen; action was not dispatched")
        if target_box is not None and pre_img is not None:
            try:
                with run.performance.measure("capture"):
                    fresh_b64, _, _, _, _ = self.adapter.capture_observation(self.executor)
                import base64
                from PIL import Image
                fresh_img = Image.open(io.BytesIO(base64.b64decode(fresh_b64)))
                if run.status != RunStatus.PAUSED_CONFIRMATION:
                    return ComputerUseDirective(kind="error", text="Run stopped during screen check")
                if fresh_img.size != pre_img.size:
                    raise ValueError("Screen geometry changed during confirmation")
                with run.performance.measure("verification"):
                    is_stable, drift_score = ActionSafetyGate.verify_target_stability(
                        pre_img, fresh_img, target_box
                    )
                if run.status != RunStatus.PAUSED_CONFIRMATION:
                    return ComputerUseDirective(kind="error", text="Run stopped during stability verification")
                if not is_stable:
                    run.status = RunStatus.RUNNING
                    run.pending_confirmation = None
                    if self._overlay is not None:
                        self._overlay.set_color_mode("purple")
                        if self.current_target == "mobile":
                            self._overlay.set_dimmed(True)
                    drift_msg = (
                        f"TOCTOU_DRIFT_DETECTED: Target UI element changed by {drift_score*100:.1f}% "
                        "during pause. Action cancelled for safety; re-observation required."
                    )
                    run.messages.append({
                        "role": "tool",
                        "tool_call_id": pending["call_id"],
                        "content": drift_msg,
                    })
                    self.refresh_observation(run, "Screen changed while waiting; replan:")
                    return ComputerUseDirective(kind="error", text=drift_msg)
            except Exception as err:
                logger.warning("Failed TOCTOU drift comparison: %s", err)
                if run.status != RunStatus.CANCELLED:
                    run.status = RunStatus.FAILED
                    run.stop_reason = StopReason.TOCTOU_DRIFT
                    run.stop_detail = "Screen stability could not be verified; action was not dispatched"
                run.pending_confirmation = None
                return ComputerUseDirective(kind="error", text=run.stop_detail)

        # 4. Approved & Verified -> Execute Action
        if self.single_action_turns:
            current_fg=ForegroundAssertion.get_current_foreground_id(self.current_target)
            matches,_=ForegroundAssertion.assert_focus_matches(run.baseline_foreground_id,current_fg)
            if not matches:
                run.status=RunStatus.RUNNING
                run.pending_confirmation=None
                run.messages.append({'role':'tool','tool_call_id':pending['call_id'],
                    'content':'FOCUS_STOLEN: Foreground changed while approval was pending; action was not dispatched.'})
                self.refresh_observation(run,'Foreground changed during confirmation; replan:')
                return ComputerUseDirective(kind='error',text='FOCUS_STOLEN: Pending action was not dispatched')
        tool_name = pending["tool"]
        args = pending["arguments"]
        call_id = pending["call_id"]

        if run.status != RunStatus.PAUSED_CONFIRMATION:
            return ComputerUseDirective(kind="error", text="Run stopped before confirmed dispatch")
        if (self.allowed_tool_names is not None and tool_name not in self.allowed_tool_names) or not self.executor.is_allowed(tool_name):
            run.status = RunStatus.FAILED
            run.stop_reason = StopReason.SAFETY_BLOCKED
            run.pending_confirmation = None
            return ComputerUseDirective(kind="error", text="Pending tool is no longer allowed")
        with run.performance.measure("admission"):
            if self.dispatch_guard is not None:
                self.dispatch_guard()
        if run.status != RunStatus.PAUSED_CONFIRMATION:
            return ComputerUseDirective(kind="error", text="Run stopped before confirmed dispatch")
        approval_token = current_confirm_callback.set(
            lambda tool, arguments: tool.name == tool_name and arguments == args
        )
        try:
            with run.performance.measure("admission"):
                if self.before_dispatch is not None:
                    self.before_dispatch(run, tool_name, args)
            if run.status != RunStatus.PAUSED_CONFIRMATION:
                return ComputerUseDirective(kind="error", text="Run stopped before confirmed dispatch")
            with run.performance.measure("execution"):
                tool_res = self.executor.execute(tool_name, args)
        finally:
            current_confirm_callback.reset(approval_token)
        res_dict = {
            "ok": getattr(tool_res, "ok", False),
            "output": getattr(tool_res, "output", ""),
            "error": getattr(tool_res, "error", None),
        }

        if run.status != RunStatus.CANCELLED:
            run.status = RunStatus.RUNNING
        run.pending_confirmation = None
        if self._overlay is not None:
            self._overlay.set_color_mode("purple")
            if self.current_target == "mobile":
                self._overlay.set_dimmed(True)

        run.messages.append({
            "role": "tool",
            "tool_call_id": call_id,
            "content": str(res_dict["output"] or res_dict["error"] or "Done"),
        })

        run.actions_history.append({
            "round": run.rounds,
            "tool": tool_name,
            "arguments": args,
            "result": res_dict,
            "user_confirmed": True,
        })
        if self._stop_uncertain_dispatch(run, tool_res):
            return ComputerUseDirective(kind="error", text=run.stop_detail, results=(res_dict,))

        run.rounds += 1
        if not self._settle(run):
            return ComputerUseDirective(kind="error", text="Run stopped after confirmed dispatch; inspect its result")
        self.refresh_observation(run, "Screen after confirmed action:")
        if self._finish_verified_action(run):
            return ComputerUseDirective(kind='final', text=run.stop_detail, results=(res_dict,))
        return ComputerUseDirective(
            kind="tool_calls",
            text="Action executed after user confirmation.",
            results=(res_dict,),
        )

    def _call_llm(self, run: ComputerUseRun, tools_payload: list[dict[str, Any]]) -> Any:
        """Invoke LLM supporting multimodal native tool calls."""
        if hasattr(self.llm, "generate_with_tools"):
            return self.llm.generate_with_tools(
                self.system_prompt,
                list(run.messages),
                tools_payload,
            )
        if hasattr(self.llm, "generate_multimodal"):
            return self.llm.generate_multimodal(
                self.system_prompt,
                list(run.messages),
                tools_payload,
            )
        if callable(self.llm):
            return self.llm(run.messages, tools_payload)

        raise TypeError(f"Provided LLM {type(self.llm)} does not support tool calling")
