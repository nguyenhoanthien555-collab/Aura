#!/usr/bin/env python3
"""
Unit and integration tests for RecoveryReflexEngine, VisualStagnationDetector,
MobileKeyboardHandler, and Focus Assertion (Phase 5D).
Strictly validates Argon Guardrails 4.1 - 4.6.
"""

import base64
import io
import time
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from agent.computer_use_runtime import (
    ComputerUseDirective,
    ComputerUseRun,
    ComputerUseRuntime,
    RunStatus,
    StopReason,
)
from agent.recovery_reflex import (
    AnomalyType,
    ForegroundAssertion,
    MobileKeyboardHandler,
    PermissionReflexEngine,
    PureVisionSafetyFallback,
    RecoveryReflexEngine,
    ReflexCircuitBreaker,
    VisualStagnationDetector,
    WindowsHangDetector,
)
from tools.base import ToolResult, ToolRisk
from tools.registry import ToolRegistry


def make_valid_b64_image(w: int = 100, h: int = 100, color: tuple = (100, 100, 100)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color=color).save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


class DummyTool:
    def __init__(self, name: str, risk: ToolRisk = ToolRisk.DANGEROUS):
        self.name = name
        self.description = f"Dummy {name}"
        self.risk = risk
        self.parameters = []
        self.capability = "test"
        self.side_effect = None

    def execute(self, **kwargs) -> ToolResult:
        return ToolResult(ok=True, output="executed")


class TestPermissionReflexEngine:
    """Argon Guardrail 4.1: Permission Reflexes."""

    def test_anr_dialog_recommends_wait(self):
        text = "Process system isn't responding. Do you want to close it?"
        action = PermissionReflexEngine.evaluate_dialog_text(text)
        assert action is not None
        assert action.anomaly_type == AnomalyType.ANR_DIALOG
        assert action.recommended_action == "wait"
        assert action.requires_hitl is False

    def test_crash_dialog_recommends_dismiss(self):
        text = "Settings keeps stopping. Close app"
        action = PermissionReflexEngine.evaluate_dialog_text(text)
        assert action is not None
        assert action.anomaly_type == AnomalyType.CRASH_DIALOG
        assert action.recommended_action == "dismiss"

    def test_sensitive_permission_escalates_to_hitl(self):
        """Never auto-approve sensitive permissions (camera/mic/location)."""
        texts = [
            "Allow Chrome to access your Camera?",
            "Cho phép ứng dụng truy cập Vị trí của bạn?",
            "Grant permission to record Audio?",
            "Allow access to SMS messages?",
        ]
        for t in texts:
            action = PermissionReflexEngine.evaluate_dialog_text(t)
            assert action is not None, f"Failed on '{t}'"
            assert action.anomaly_type == AnomalyType.PERMISSION_PROMPT
            assert action.requires_hitl is True
            assert action.recommended_action == "deny"


class TestMobileKeyboardHandler:
    """Argon Guardrail 4.2: Soft-Keyboard Occlusion Handling."""

    def test_detects_occluded_target(self):
        screen_h = 2400
        # Target in bottom 20% of display (y=2100) -> occluded
        assert MobileKeyboardHandler.is_target_occluded(2100, screen_h, keyboard_visible=True) is True

        # Target in middle of display (y=1000) -> not occluded
        assert MobileKeyboardHandler.is_target_occluded(1000, screen_h, keyboard_visible=True) is False

        # Keyboard hidden -> never occluded
        assert MobileKeyboardHandler.is_target_occluded(2100, screen_h, keyboard_visible=False) is False

    def test_resolve_occlusion_strategy(self):
        action = MobileKeyboardHandler.resolve_occlusion_strategy(
            target_y=2000, screen_height=2400, keyboard_visible=True
        )
        assert action.anomaly_type == AnomalyType.KEYBOARD_OCCLUSION
        assert action.recommended_action == "hide_keyboard"
        assert action.details.get("requires_route_verification") is True


class TestVisualStagnationAndCircuitBreaker:
    """Argon Guardrail 4.3: Visual Stagnation & Reflex Circuit Breaker."""

    def test_circuit_breaker_trips_after_max_attempts(self):
        cb = ReflexCircuitBreaker(max_attempts=2, window_seconds=10.0)
        assert cb.record_attempt(AnomalyType.CRASH_DIALOG) is True
        assert cb.record_attempt(AnomalyType.CRASH_DIALOG) is True
        # 3rd attempt within window must trip
        assert cb.record_attempt(AnomalyType.CRASH_DIALOG) is False

    def test_stagnation_detector_triggers_on_unchanged_frames(self):
        detector = VisualStagnationDetector(delta_threshold=0.02, max_stagnant_steps=3)
        img = Image.new("RGB", (100, 100), color=(128, 128, 128))

        detector.record_frame(img)
        assert detector.is_stagnant is False

        # Step 1 identical
        detector.record_frame(img)
        assert detector.stagnant_count == 1

        # Step 2 identical
        detector.record_frame(img)
        assert detector.stagnant_count == 2

        # Step 3 identical -> tripped
        detector.record_frame(img)
        assert detector.is_stagnant is True


class TestPureVisionSafetyFallback:
    """Argon Guardrail 4.4: Pure-Vision Safety Fallback."""

    def test_detects_bullet_masked_password_tokens(self):
        img = Image.new("RGB", (200, 200), color=(255, 255, 255))
        tokens = [
            ("Username", (10, 10, 80, 30)),
            ("••••••••", (10, 50, 120, 80)),
            ("Password", (10, 90, 80, 110)),
        ]
        boxes = PureVisionSafetyFallback.detect_visual_password_regions(img, tokens)
        assert len(boxes) == 2
        assert (10, 50, 120, 80) in boxes
        assert (10, 90, 80, 110) in boxes


class TestWindowsHangDetector:
    """Argon Guardrail 4.5: IsHungAppWindow Detection & Backoff."""

    def test_hung_window_recovers_with_backoff(self):
        with patch.object(WindowsHangDetector, "check_window_hung") as mock_check:
            # First check hung, second check recovered
            mock_check.side_effect = [True, True, False]
            recovered = WindowsHangDetector.wait_for_hung_window(1234, backoff_steps=[0.01, 0.01])
            assert recovered is True

    def test_hung_window_stays_hung(self):
        with patch.object(WindowsHangDetector, "check_window_hung", return_value=True):
            recovered = WindowsHangDetector.wait_for_hung_window(1234, backoff_steps=[0.01])
            assert recovered is False


class TestForegroundAssertion:
    """Argon Guardrail 4.6: Mid-Action Focus Stealing."""

    def test_focus_matches_cleanly(self):
        matches, _ = ForegroundAssertion.assert_focus_matches("1001", "1001")
        assert matches is True

    def test_focus_stealing_detected(self):
        matches, reason = ForegroundAssertion.assert_focus_matches("1001", "2002")
        assert matches is False
        assert "FOCUS_STOLEN" in reason


class TestComputerUseRuntimeResilienceIntegration:
    """End-to-end integration of Phase 5D resilience in ComputerUseRuntime."""

    def setup_method(self):
        self.registry = ToolRegistry()
        self.mock_tool = DummyTool(name="click_mouse", risk=ToolRisk.DANGEROUS)
        self.registry.register(self.mock_tool)

    def test_focus_stealing_aborts_action(self):
        """When focus changes between planning and dispatch, action is aborted."""
        runtime = ComputerUseRuntime(
            llm=MagicMock(),
            registry=self.registry,
            enable_hud=False,
            capture_func=lambda: (make_valid_b64_image(), "image/jpeg", 1920, 1080),
        )

        mock_llm_turn = MagicMock()
        mock_llm_turn.wants_tools = True
        mock_call = MagicMock()
        mock_call.call_id = "call_focus_1"
        mock_call.name = "click_mouse"
        mock_call.arguments = {"x": 500, "y": 500}
        mock_llm_turn.tool_calls = [mock_call]
        runtime.llm.generate_with_tools.return_value = mock_llm_turn

        run = runtime.start_run("Click button")
        run.baseline_foreground_id = "hwnd_target_app"

        # Simulate foreground change to popup window
        with patch.object(ForegroundAssertion, "get_current_foreground_id", return_value="hwnd_stolen_popup"):
            directive = runtime.advance(run)

        # Action was aborted and tool was NOT executed
        assert len(run.actions_history) == 1
        assert run.actions_history[0]["focus_stolen"] is True
        assert "FOCUS_STOLEN" in run.actions_history[0]["result"]["error"]

    def test_stagnation_circuit_breaker_pauses_run(self):
        """When 3 consecutive actions produce <2% delta, run pauses with Amber HUD."""
        reflex_engine = RecoveryReflexEngine(stagnation_steps=2, stagnation_threshold=0.05)
        runtime = ComputerUseRuntime(
            llm=MagicMock(),
            registry=self.registry,
            reflex_engine=reflex_engine,
            enable_hud=False,
            capture_func=lambda: (make_valid_b64_image(), "image/jpeg", 1920, 1080),
        )

        mock_llm_turn = MagicMock()
        mock_llm_turn.wants_tools = True
        mock_call = MagicMock()
        mock_call.call_id = "call_stag_1"
        mock_call.name = "click_mouse"
        mock_call.arguments = {"x": 500, "y": 500}
        mock_llm_turn.tool_calls = [mock_call]
        runtime.llm.generate_with_tools.return_value = mock_llm_turn

        run = runtime.start_run("Repeated click")

        # Simulate stagnation reflex
        from agent.recovery_reflex import ReflexAction
        with patch.object(reflex_engine, "evaluate_screen_anomalies") as mock_eval:
            mock_eval.return_value = ReflexAction(
                anomaly_type=AnomalyType.STAGNATION,
                description="Visual stagnation detected: 3 consecutive actions produced <2% visual delta.",
                recommended_action="pause_hitl",
                requires_hitl=True,
            )
            directive = runtime.advance(run)

        assert directive.kind == "pause_confirmation"
        assert run.status == RunStatus.PAUSED_CONFIRMATION
        assert run.stop_reason == StopReason.STAGNATION_DETECTED
