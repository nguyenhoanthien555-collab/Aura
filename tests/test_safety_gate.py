#!/usr/bin/env python3
"""
Unit and integration tests for ActionSafetyGate, PrivacyRedactor, and HITL (Phase 5C).
Strictly validates Argon Guardrails 3.1 - 3.6.
"""

import time
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from agent.computer_use_runtime import (
    ComputerUseDirective,
    ComputerUseRun,
    ComputerUseRuntime,
    DesktopTargetAdapter,
    RunStatus,
    StopReason,
)
from agent.cross_device_buffer import CrossDeviceBuffer
from agent.safety_gate import (
    ActionSafetyGate,
    BoundingBox,
    PrivacyRedactor,
    RiskCategory,
    SafetyEvaluation,
    SafetyVerdict,
)
from core.coordinates import CoordinateTransformer, ScreenBounds
from tools.base import ToolResult, ToolRisk
from tools.executor import ToolExecutor, ToolPolicy
from tools.registry import ToolRegistry


class TestPrivacyRedactor:
    """Argon Refinement 2.0: Solid slate-900 fill with 0% pixel leakage."""

    def test_redacts_single_box_with_solid_fill(self):
        # Create a bright red 200x200 image
        img = Image.new("RGB", (200, 200), color=(255, 0, 0))
        box = BoundingBox(50, 50, 150, 100)

        redacted = PrivacyRedactor.redact_image(img, [box])

        # Pixels inside the box (away from label/border) must be slate-900 (15, 23, 42)
        # and NOT red (255, 0, 0)
        pixel_inside = redacted.getpixel((60, 60))
        assert pixel_inside == PrivacyRedactor.FILL_COLOR
        assert pixel_inside != (255, 0, 0)

        # Pixels outside the box must remain bright red
        pixel_outside = redacted.getpixel((10, 10))
        assert pixel_outside == (255, 0, 0)

    def test_redacts_multiple_boxes_and_tuple_coords(self):
        img = Image.new("RGB", (300, 300), color=(255, 255, 255))
        boxes = [
            BoundingBox(10, 10, 80, 50),
            (100, 100, 200, 150),
        ]

        redacted = PrivacyRedactor.redact_image(img, boxes)

        assert redacted.getpixel((20, 20)) == PrivacyRedactor.FILL_COLOR
        assert redacted.getpixel((120, 120)) == PrivacyRedactor.FILL_COLOR
        assert redacted.getpixel((250, 250)) == (255, 255, 255)

    def test_handles_out_of_bounds_gracefully(self):
        img = Image.new("RGB", (100, 100), color=(0, 255, 0))
        boxes = [
            BoundingBox(-50, -50, 200, 200),
            BoundingBox(150, 150, 250, 250),  # entirely out of bounds
        ]
        redacted = PrivacyRedactor.redact_image(img, boxes)
        assert redacted.size == (100, 100)
        assert redacted.getpixel((15, 15)) == PrivacyRedactor.FILL_COLOR
        assert redacted.getpixel((50, 50)) != (0, 255, 0)


class TestActionSafetyGateClassifiers:
    """Argon Guardrails 3.2 - 3.4: Bilingual classification, shortcuts, show password."""

    def setup_method(self):
        self.gate = ActionSafetyGate(hitl_timeout_seconds=60.0)

    def test_android_password_field_detection(self):
        snapshot = {
            "nodes": [
                {
                    "nodeId": 101,
                    "isPassword": True,
                    "text": "••••••",
                    "bounds": [100, 200, 400, 260],
                },
                {
                    "nodeId": 102,
                    "isPassword": False,
                    "text": "Submit",
                    "bounds": [100, 300, 400, 360],
                },
            ]
        }
        # Typing into password field -> REQUIRE_CONFIRMATION
        res = self.gate.evaluate_android_snapshot(
            snapshot=snapshot,
            proposed_action="android.type",
            arguments={"node_id": 101, "text": "secret123"},
        )
        assert res.verdict == SafetyVerdict.REQUIRE_CONFIRMATION
        assert res.category == RiskCategory.PASSWORD_INPUT
        assert len(res.sensitive_boxes) == 1
        assert res.sensitive_boxes[0].to_tuple() == (100, 200, 400, 260)

    def test_android_show_password_toggle_blocked(self):
        """Argon Guardrail 3.3: Show/hide password toggle click unconditionally BLOCKED."""
        snapshot = {"nodes": []}
        for label in ("Show password", "Hiện mật khẩu", "toggle password visibility", "Ẩn mật khẩu"):
            res = self.gate.evaluate_android_snapshot(
                snapshot=snapshot,
                proposed_action="android.tap",
                arguments={"text": label},
            )
            assert res.verdict == SafetyVerdict.BLOCK, f"Failed for label '{label}'"
            assert res.category == RiskCategory.SHOW_PASSWORD_TOGGLE
            assert res.action_blocked is True

    def test_desktop_show_password_toggle_blocked(self):
        res = self.gate.evaluate_desktop_action(
            proposed_action="click_mouse",
            arguments={"target": "show password"},
            active_window_text="Login Dialog",
        )
        assert res.verdict == SafetyVerdict.BLOCK
        assert res.category == RiskCategory.SHOW_PASSWORD_TOGGLE
        assert res.action_blocked is True

    def test_bilingual_financial_action_detection(self):
        # English
        res_en = self.gate.evaluate_desktop_action(
            proposed_action="click_mouse",
            arguments={"x": 500, "y": 600},
            active_window_text="Bank Portal - Wire Transfer Checkout",
        )
        assert res_en.verdict == SafetyVerdict.REQUIRE_CONFIRMATION
        assert res_en.category == RiskCategory.FINANCIAL_TRANSACTION

        # Vietnamese
        res_vi = self.gate.evaluate_desktop_action(
            proposed_action="click_mouse",
            arguments={"x": 500, "y": 600},
            active_window_text="Ứng dụng Ngân hàng - Xác nhận chuyển tiền",
        )
        assert res_vi.verdict == SafetyVerdict.REQUIRE_CONFIRMATION
        assert res_vi.category == RiskCategory.FINANCIAL_TRANSACTION

    def test_bilingual_destructive_action_detection(self):
        # English
        res_en = self.gate.evaluate_desktop_action(
            proposed_action="click_mouse",
            arguments={"x": 500, "y": 600},
            active_window_text="Settings - Factory Reset and Wipe Data",
        )
        assert res_en.verdict == SafetyVerdict.REQUIRE_CONFIRMATION
        assert res_en.category == RiskCategory.DESTRUCTIVE_ACTION

        # Vietnamese
        res_vi = self.gate.evaluate_desktop_action(
            proposed_action="click_mouse",
            arguments={"x": 500, "y": 600},
            active_window_text="Cài đặt hệ thống - Khôi phục cài đặt gốc và xóa toàn bộ",
        )
        assert res_vi.verdict == SafetyVerdict.REQUIRE_CONFIRMATION
        assert res_vi.category == RiskCategory.DESTRUCTIVE_ACTION

    def test_blind_keyboard_shortcut_interception(self):
        """Argon Guardrail 3.4: Intercept Enter/Space on high-risk forms."""
        # Enter on financial window
        res = self.gate.evaluate_desktop_action(
            proposed_action="press_key",
            arguments={"chord": "enter"},
            active_window_text="Payment Gateway Checkout",
        )
        assert res.verdict == SafetyVerdict.REQUIRE_CONFIRMATION
        assert res.category == RiskCategory.BLIND_KEYBOARD_SHORTCUT

        # Normal typing on harmless window -> ALLOW
        res_safe = self.gate.evaluate_desktop_action(
            proposed_action="press_key",
            arguments={"chord": "enter"},
            active_window_text="Notepad - document.txt",
        )
        assert res_safe.verdict == SafetyVerdict.ALLOW
        assert res_safe.category == RiskCategory.SAFE


class TestTOCTOUDriftVerifier:
    """Argon Guardrail 3.1: TOCTOU UI Drift Verification."""

    def test_identical_target_reports_stable(self):
        img_pre = Image.new("RGB", (200, 200), color=(100, 150, 200))
        img_post = Image.new("RGB", (200, 200), color=(100, 150, 200))
        box = BoundingBox(50, 50, 150, 100)

        is_stable, score = ActionSafetyGate.verify_target_stability(img_pre, img_post, box)
        assert is_stable is True
        assert score == 0.0

    def test_drifted_target_reports_unstable(self):
        img_pre = Image.new("RGB", (200, 200), color=(255, 255, 255))
        # Button inside target shifted to black (e.g. dialog dismissed or occluded)
        img_post = Image.new("RGB", (200, 200), color=(0, 0, 0))
        box = BoundingBox(50, 50, 150, 100)

        is_stable, score = ActionSafetyGate.verify_target_stability(
            img_pre, img_post, box, drift_threshold=0.15
        )
        assert is_stable is False
        assert score > 0.15


class TestClipboardScrubbing:
    """Argon Guardrail 3.6: Clipboard scrubbing on sensitive consumption."""

    def test_get_with_consume_triggers_scrub(self):
        buffer = CrossDeviceBuffer()
        buffer.put(key="otp_test", value="992811", data_type="otp_code")

        with patch.object(CrossDeviceBuffer, "scrub_desktop_clipboard", return_value=True) as mock_scrub:
            val = buffer.get("otp_test", consume=True)
            assert val == "992811"
            assert mock_scrub.called


class DummyTool:
    def __init__(self, name: str, risk: ToolRisk = ToolRisk.DANGEROUS):
        self.name = name
        self.description = f"Dummy tool {name}"
        self.risk = risk
        self.parameters = []
        self.capability = "test"
        self.side_effect = None

    def execute(self, **kwargs) -> ToolResult:
        return ToolResult(ok=True, output="executed")


class TestComputerUseRuntimeSafetyHITL:
    """Integration of ActionSafetyGate & HITL with ComputerUseRuntime."""

    def setup_method(self):
        self.registry = ToolRegistry()
        self.mock_tool = DummyTool(name="click_mouse", risk=ToolRisk.DANGEROUS)
        self.registry.register(self.mock_tool)

        self.mock_synth_tool = DummyTool(name="press_key", risk=ToolRisk.DANGEROUS)
        self.registry.register(self.mock_synth_tool)

    def test_block_verdict_prevents_execution(self):
        """When safety gate returns BLOCK, executor is not called and model gets error."""
        gate = ActionSafetyGate()
        runtime = ComputerUseRuntime(
            llm=MagicMock(),
            registry=self.registry,
            safety_gate=gate,
            enable_hud=False,
            capture_func=lambda: ("dGVzdA==", "image/jpeg", 1920, 1080),
        )

        mock_llm_turn = MagicMock()
        mock_llm_turn.wants_tools = True
        mock_llm_turn.text = "Clicking show password toggle"
        mock_call = MagicMock()
        mock_call.call_id = "call_block_1"
        mock_call.name = "click_mouse"
        mock_call.arguments = {"target": "show password", "x": 100, "y": 100}
        mock_llm_turn.tool_calls = [mock_call]
        runtime.llm.generate_with_tools.return_value = mock_llm_turn

        run = runtime.start_run("View password")
        directive = runtime.advance(run)

        # Run continues running, but tool was NOT executed and error was recorded
        assert len(run.actions_history) == 1
        assert run.actions_history[0]["safety_blocked"] is True
        assert "SAFETY_GATE_BLOCKED" in run.actions_history[0]["result"]["error"]

    def test_hitl_pause_and_user_rejection(self):
        """When safety gate requires confirmation, run pauses until user acts."""
        gate = ActionSafetyGate()
        runtime = ComputerUseRuntime(
            llm=MagicMock(),
            registry=self.registry,
            safety_gate=gate,
            enable_hud=False,
            capture_func=lambda: ("dGVzdA==", "image/jpeg", 1920, 1080),
        )

        # Mock foreground window title returning financial checkout
        mock_llm_turn = MagicMock()
        mock_llm_turn.wants_tools = True
        mock_call = MagicMock()
        mock_call.call_id = "call_hitl_1"
        mock_call.name = "press_key"
        mock_call.arguments = {"chord": "enter"}
        mock_llm_turn.tool_calls = [mock_call]
        runtime.llm.generate_with_tools.return_value = mock_llm_turn

        run = runtime.start_run("Confirm transfer")
        # Trigger desktop action evaluation with financial title
        with patch.object(gate, "evaluate_desktop_action") as mock_eval:
            mock_eval.return_value = SafetyEvaluation(
                verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                category=RiskCategory.BLIND_KEYBOARD_SHORTCUT,
                reason="High-risk Enter shortcut on financial portal",
            )
            directive = runtime.advance(run)

        assert directive.kind == "pause_confirmation"
        assert run.status == RunStatus.PAUSED_CONFIRMATION
        assert run.pending_confirmation is not None

        # User Rejection
        confirm_directive = runtime.confirm(run.run_id, approved=False, reason="Too expensive")
        assert run.status == RunStatus.RUNNING
        assert run.pending_confirmation is None
        assert "USER_REFUSED_CONFIRMATION" in run.messages[-1]["content"]

    def test_hitl_pause_and_user_approval(self):
        """User approves, TOCTOU check passes, and tool executes successfully."""
        gate = ActionSafetyGate()
        runtime = ComputerUseRuntime(
            llm=MagicMock(),
            registry=self.registry,
            safety_gate=gate,
            enable_hud=False,
            capture_func=lambda: ("dGVzdA==", "image/jpeg", 1920, 1080),
        )

        mock_llm_turn = MagicMock()
        mock_llm_turn.wants_tools = True
        mock_call = MagicMock()
        mock_call.call_id = "call_hitl_2"
        mock_call.name = "click_mouse"
        mock_call.arguments = {"x": 500, "y": 500}
        mock_llm_turn.tool_calls = [mock_call]
        runtime.llm.generate_with_tools.return_value = mock_llm_turn

        run = runtime.start_run("Delete account")
        with patch.object(gate, "evaluate_desktop_action") as mock_eval:
            mock_eval.return_value = SafetyEvaluation(
                verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                category=RiskCategory.DESTRUCTIVE_ACTION,
                reason="Destructive action requires confirmation",
            )
            runtime.advance(run)

        assert run.status == RunStatus.PAUSED_CONFIRMATION

        # User Approves
        with patch.object(runtime.executor, "execute") as mock_exec:
            mock_exec.return_value = ToolResult(ok=True, output="Account deleted")
            confirm_dir = runtime.confirm(run.run_id, approved=True)

        assert confirm_dir.kind == "tool_calls"
        assert run.status == RunStatus.RUNNING
        assert run.pending_confirmation is None
        assert mock_exec.called
        assert len(run.actions_history) == 1
        assert run.actions_history[0]["user_confirmed"] is True

    def test_hitl_timeout_fails_closed(self):
        """Confirmation timeout fails closed per Argon Guardrail."""
        gate = ActionSafetyGate(hitl_timeout_seconds=0.05)
        runtime = ComputerUseRuntime(
            llm=MagicMock(),
            registry=self.registry,
            safety_gate=gate,
            enable_hud=False,
            capture_func=lambda: ("dGVzdA==", "image/jpeg", 1920, 1080),
        )

        mock_llm_turn = MagicMock()
        mock_llm_turn.wants_tools = True
        mock_call = MagicMock()
        mock_call.call_id = "call_hitl_3"
        mock_call.name = "click_mouse"
        mock_call.arguments = {"x": 500, "y": 500}
        mock_llm_turn.tool_calls = [mock_call]
        runtime.llm.generate_with_tools.return_value = mock_llm_turn

        run = runtime.start_run("Wipe drive")
        with patch.object(gate, "evaluate_desktop_action") as mock_eval:
            mock_eval.return_value = SafetyEvaluation(
                verdict=SafetyVerdict.REQUIRE_CONFIRMATION,
                category=RiskCategory.DESTRUCTIVE_ACTION,
                reason="Wipe drive requires confirmation",
            )
            runtime.advance(run)

        # Wait past timeout
        time.sleep(0.06)

        confirm_dir = runtime.confirm(run.run_id, approved=True)
        assert confirm_dir.kind == "error"
        assert run.status == RunStatus.FAILED
        assert run.stop_reason == StopReason.CONFIRMATION_TIMEOUT
