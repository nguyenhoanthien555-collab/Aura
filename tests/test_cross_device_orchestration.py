"""
Unit and Integration Tests for Cross-Device Handoff & Dual-Target Dynamic Orchestration (Phase 5B).
"""

import time
from unittest.mock import MagicMock

import pytest

from agent.computer_use_runtime import (
    ComputerUseDirective,
    ComputerUseRun,
    ComputerUseRuntime,
    DesktopTargetAdapter,
    MobileTargetAdapter,
    RunStatus,
    StopReason,
)
from agent.cross_device_buffer import BufferEntry, CrossDeviceBuffer
from core.coordinates import CoordinateTransformer, ScreenBounds
from tools.base import ToolResult, ToolRisk
from tools.builtins.session_tools import (
    BufferGetTool,
    BufferPutTool,
    ExtractOtpTool,
    SwitchTargetTool,
)
from tools.executor import ToolExecutor, ToolPolicy
from tools.registry import ToolRegistry


class TestCrossDeviceBuffer:
    """Tests for the thread-safe CrossDeviceBuffer."""

    def test_put_get_and_has(self):
        buf = CrossDeviceBuffer(default_ttl_seconds=60.0)
        entry = buf.put(key="token", value="secret_123", source_target="mobile", data_type="auth_token")

        assert entry.key == "token"
        assert entry.value == "secret_123"
        assert entry.source_target == "mobile"
        assert entry.data_type == "auth_token"
        assert buf.has("token") is True
        assert buf.get("token") == "secret_123"
        assert buf.has("nonexistent") is False
        assert buf.get("nonexistent") is None

    def test_masked_value_telemetry(self):
        e1 = BufferEntry(key="otp", value="123456", source_target="mobile", data_type="otp_code")
        assert e1.masked_value == "1***6"

        e2 = BufferEntry(key="token", value="Bearer_xyz_987654321", source_target="desktop", data_type="auth_token")
        assert e2.masked_value.startswith("Be****21")

        e3 = BufferEntry(key="url", value="https://example.com/login", source_target="desktop", data_type="url")
        assert e3.masked_value == "https://example.com/login"

        e4 = BufferEntry(key="long", value="A" * 80, source_target="mobile", data_type="text")
        assert len(e4.masked_value) < 80
        assert "..." in e4.masked_value

    def test_ttl_expiration_and_cleanup(self):
        buf = CrossDeviceBuffer(default_ttl_seconds=0.1)
        buf.put(key="short_lived", value="temp_val", ttl_seconds=0.05)
        assert buf.has("short_lived") is True
        assert buf.get("short_lived") == "temp_val"

        time.sleep(0.08)
        # Entry should now be expired
        assert buf.has("short_lived") is False
        assert buf.get("short_lived") is None
        assert buf.get("short_lived", allow_expired=True) is None

        # Put an expired entry directly and test cleanup_expired
        entry_exp = BufferEntry(key="old", value="val", source_target="desktop", data_type="text", timestamp=time.time() - 10, ttl_seconds=5)
        buf._store["old"] = entry_exp
        pruned = buf.cleanup_expired()
        assert pruned == 1
        assert "old" not in buf.list_keys(include_expired=True)

    def test_consume_one_time_semantics(self):
        buf = CrossDeviceBuffer()
        buf.put(key="otp_code", value="839201", data_type="otp_code")
        assert buf.has("otp_code") is True

        # First read with consume=True
        val = buf.get("otp_code", consume=True)
        assert val == "839201"

        # After consumption, has(include_consumed=False) returns False
        assert buf.has("otp_code", include_consumed=False) is False
        assert buf.has("otp_code", include_consumed=True) is True

        entry = buf.get_entry("otp_code")
        assert entry is not None
        assert entry.consumed is True

    def test_delete_and_clear(self):
        buf = CrossDeviceBuffer()
        buf.put(key="k1", value="v1")
        buf.put(key="k2", value="v2")
        assert len(buf.list_keys()) == 2

        assert buf.delete("k1") is True
        assert buf.delete("k1") is False
        assert buf.list_keys() == ["k2"]

        buf.clear()
        assert buf.list_keys() == []


class TestOtpExtractionHeuristics:
    """Tests for context-anchored OTP extraction heuristics and noise filters."""

    def test_extract_english_sms(self):
        text = "Your Google verification code is 492810. Never share this code with anyone."
        assert CrossDeviceBuffer.extract_otp(text) == "492810"

        text2 = "Use code 7839 to verify your account."
        assert CrossDeviceBuffer.extract_otp(text2) == "7839"

        text3 = "Security code: 819203 for login attempt."
        assert CrossDeviceBuffer.extract_otp(text3) == "819203"

    def test_extract_vietnamese_sms(self):
        text = "Ma xac thuc OTP cua quy khach la 629104. Hieu luc trong 3 phut."
        assert CrossDeviceBuffer.extract_otp(text) == "629104"

        text2 = "Mã xác thực: 849201. Không chia sẻ mã này cho bất kỳ ai."
        assert CrossDeviceBuffer.extract_otp(text2) == "849201"

        text3 = "Ma OTP: 192837 de hoan tat giao dich."
        assert CrossDeviceBuffer.extract_otp(text3) == "192837"

    def test_negative_filtering_time_and_years(self):
        # Text with time (11:12), year (2026), currency ($100), and legitimate OTP (849201)
        text = "Lúc 11:12 ngày 26/10/2026, GD $150. Mã xác thực OTP của bạn là: 849201."
        otp = CrossDeviceBuffer.extract_otp(text)
        assert otp == "849201"
        assert otp not in ("1112", "2026", "150")

    def test_no_otp_found(self):
        text = "Meeting scheduled at 10:30 on 2025-05-12. No codes mentioned."
        assert CrossDeviceBuffer.extract_otp(text) is None
        assert CrossDeviceBuffer.extract_otp("") is None


class TestSessionTools:
    """Tests for SwitchTargetTool, BufferPutTool, BufferGetTool, ExtractOtpTool."""

    def test_switch_target_tool(self):
        mock_runtime = MagicMock()
        mock_runtime.switch_target.return_value = {
            "status": "switched",
            "target": "mobile",
            "notice": "[SYSTEM TARGET SWITCHED TO MOBILE]",
        }

        tool = SwitchTargetTool(runtime=mock_runtime)
        assert tool.name == "session.switch_target"
        assert tool.risk == ToolRisk.SAFE

        # Valid switch
        res = tool.execute(target="mobile", reason="Need to read SMS")
        assert res.ok is True
        assert "[SYSTEM TARGET SWITCHED TO MOBILE]" in res.output
        mock_runtime.switch_target.assert_called_once_with(target="mobile", reason="Need to read SMS")

        # Invalid target
        res_invalid = tool.execute(target="smartwatch")
        assert res_invalid.ok is False
        assert "Invalid target" in res_invalid.error

    def test_buffer_put_and_get_tools(self):
        buf = CrossDeviceBuffer()
        put_tool = BufferPutTool(buffer=buf)
        get_tool = BufferGetTool(buffer=buf)

        res_put = put_tool.execute(key="test_otp", value="992810", data_type="otp_code")
        assert res_put.ok is True
        assert "test_otp" in res_put.output

        res_get = get_tool.execute(key="test_otp", consume=True)
        assert res_get.ok is True
        assert res_get.data["value"] == "992810"
        assert res_get.data["consumed"] is True

        # Second read
        res_get_missing = get_tool.execute(key="nonexistent")
        assert res_get_missing.ok is False
        assert "not found" in res_get_missing.error

    def test_extract_otp_tool(self):
        buf = CrossDeviceBuffer()
        extract_tool = ExtractOtpTool(buffer=buf)

        res = extract_tool.execute(text="Ma OTP xac thuc: 582019", store_key="auth_code")
        assert res.ok is True
        assert res.data["otp"] == "582019"
        assert buf.get("auth_code") == "582019"


class TestDualTargetDynamicOrchestration:
    """Integration tests for dynamic target switching and multi-device perception loop."""

    @pytest.fixture
    def orchestration_setup(self):
        desktop_bounds = ScreenBounds(0, 0, 1920, 1080)
        mobile_bounds = ScreenBounds(0, 0, 1080, 2400)

        desktop_transformer = CoordinateTransformer(desktop_bounds)
        mobile_transformer = CoordinateTransformer(mobile_bounds)

        desktop_capture = MagicMock(return_value=("desktop_b64", "image/jpeg", 1920, 1080))
        mobile_capture = MagicMock(return_value=("mobile_b64", "image/jpeg", 1080, 2400))
        mobile_tree = MagicMock(return_value={
            "nodes": {
                "node_sms": {
                    "text": "Ma OTP la 482910",
                    "clickable": True,
                    "bounds": [100, 200, 980, 400],
                }
            }
        })

        desktop_adapter = DesktopTargetAdapter(
            transformer=desktop_transformer,
            capture_func=desktop_capture,
        )
        mobile_adapter = MobileTargetAdapter(
            transformer=mobile_transformer,
            capture_func=mobile_capture,
            tree_func=mobile_tree,
        )

        buffer = CrossDeviceBuffer()
        registry = ToolRegistry()
        policy = ToolPolicy(enabled=True, allow_all=True)
        executor = ToolExecutor(registry=registry, policy=policy)

        mock_llm = MagicMock()

        runtime = ComputerUseRuntime(
            llm=mock_llm,
            executor=executor,
            registry=registry,
            target=desktop_adapter,
            cross_device_buffer=buffer,
            enable_hud=False,  # Headless test
        )
        runtime.desktop_adapter = desktop_adapter
        runtime.mobile_adapter = mobile_adapter

        return {
            "runtime": runtime,
            "buffer": buffer,
            "desktop_adapter": desktop_adapter,
            "mobile_adapter": mobile_adapter,
            "mock_llm": mock_llm,
            "desktop_capture": desktop_capture,
            "mobile_capture": mobile_capture,
        }

    def test_switch_target_lifecycle_and_forced_observation(self, orchestration_setup):
        runtime = orchestration_setup["runtime"]

        assert runtime.current_target == "desktop"
        assert runtime.transformer.bounds.width == 1920
        assert runtime.transformer.bounds.height == 1080

        # Switch to mobile
        res = runtime.switch_target("mobile", reason="Need to read incoming 2FA code")
        assert res["status"] == "switched"
        assert res["target"] == "mobile"
        assert res["previous_target"] == "desktop"
        assert res["resolution"] == "1080x2400"
        assert "[SYSTEM TARGET SWITCHED FROM DESKTOP TO MOBILE" in res["notice"]
        assert res["screenshot_b64"] == "mobile_b64"
        assert "482910" in res["compact_tree"]

        # Runtime state updated
        assert runtime.current_target == "mobile"
        assert runtime.adapter == orchestration_setup["mobile_adapter"]
        assert runtime.transformer.bounds.width == 1080
        assert runtime.transformer.bounds.height == 2400

        # Idempotent re-switch
        res_same = runtime.switch_target("mobile")
        assert res_same["status"] == "already_active"

        # Switch back to desktop
        res_back = runtime.switch_target("desktop", reason="Entering code into web browser")
        assert res_back["status"] == "switched"
        assert res_back["target"] == "desktop"
        assert runtime.current_target == "desktop"
        assert runtime.transformer.bounds.width == 1920
        assert runtime.transformer.bounds.height == 1080

    def test_hud_dimmed_state_transition(self, orchestration_setup):
        runtime = orchestration_setup["runtime"]
        mock_overlay = MagicMock()
        runtime._overlay = mock_overlay

        # Switch to mobile -> HUD set_dimmed(True)
        runtime.switch_target("mobile")
        mock_overlay.set_dimmed.assert_called_with(True)

        # Switch to desktop -> HUD set_dimmed(False)
        runtime.switch_target("desktop")
        mock_overlay.set_dimmed.assert_called_with(False)
