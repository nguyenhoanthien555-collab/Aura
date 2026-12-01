"""
Tests for Mobile Computer Use Agent (Phase 3).
Verifies MobileTargetAdapter, Hybrid Perception (pixels + compact UI tree),
Graceful Fallback to Pure Vision, Coordinate Transformation on Mobile displays,
and Autonomous Perception-Action loop for Android.
"""

from types import SimpleNamespace
from typing import Any
import pytest

from agent.computer_use_runtime import (
    ComputerUseDirective,
    ComputerUseRun,
    ComputerUseRuntime,
    MobileTargetAdapter,
    DesktopTargetAdapter,
    RunStatus,
    StopReason,
)
from core.coordinates import CoordinateTransformer, ScreenBounds
from tools.base import Parameter, Tool, ToolResult, ToolRisk
from tools.executor import ToolExecutor, ToolPolicy
from tools.registry import ToolRegistry


class DummyAndroidTapTool(Tool):
    name = "android.tap"
    description = "Tap a node or coordinate."
    risk = ToolRisk.DANGEROUS
    capability = "android.tap"
    parameters = (
        Parameter(name="node_id", required=False),
        Parameter(name="text", required=False),
        Parameter(name="x", type="integer", required=False),
        Parameter(name="y", type="integer", required=False),
    )

    def __init__(self):
        super().__init__()
        self.invocations: list[dict[str, Any]] = []

    def execute(self, **arguments) -> ToolResult:
        self.invocations.append(arguments)
        return ToolResult(tool=self.name, ok=True, output="Tap executed successfully")


class DummyAndroidSwipeTool(Tool):
    name = "android.swipe"
    description = "Swipe the screen."
    risk = ToolRisk.DANGEROUS
    capability = "android.swipe"
    parameters = (
        Parameter(name="direction", required=False),
        Parameter(name="start_x", type="integer", required=False),
        Parameter(name="start_y", type="integer", required=False),
        Parameter(name="end_x", type="integer", required=False),
        Parameter(name="end_y", type="integer", required=False),
        Parameter(name="duration_ms", type="integer", required=False),
    )

    def __init__(self):
        super().__init__()
        self.invocations: list[dict[str, Any]] = []

    def execute(self, **arguments) -> ToolResult:
        self.invocations.append(arguments)
        return ToolResult(tool=self.name, ok=True, output="Swipe executed successfully")


class DummyAndroidScreenshotTool(Tool):
    name = "android.screenshot"
    description = "Capture mobile screen."
    risk = ToolRisk.SENSITIVE
    capability = "android.screen_capture"
    parameters = ()

    def execute(self, **arguments) -> ToolResult:
        return ToolResult(
            tool=self.name,
            ok=True,
            data={
                "result": {
                    "captured": True,
                    "base64": "bW9iaWxlX2ZyYW1l",
                    "width": 1080,
                    "height": 2400,
                }
            },
        )


class DummyDesktopClickTool(Tool):
    name = "click_mouse"
    description = "Click mouse on desktop."
    risk = ToolRisk.DANGEROUS
    capability = "desktop.input"
    parameters = (Parameter(name="button", required=False),)

    def execute(self, **arguments) -> ToolResult:
        return ToolResult(tool=self.name, ok=True, output="Desktop click")


def test_mobile_adapter_initialization():
    adapter = MobileTargetAdapter()
    assert adapter.target_name == "mobile"
    assert adapter.transformer.bounds.width == 1080
    assert adapter.transformer.bounds.height == 2400


def test_mobile_adapter_dynamic_viewport_and_rotation():
    # Capture function that simulates phone rotation
    is_landscape = False

    def mock_capture():
        if is_landscape:
            return "b64_landscape", "image/jpeg", 2400, 1080
        return "b64_portrait", "image/jpeg", 1080, 2400

    adapter = MobileTargetAdapter(capture_func=mock_capture)
    b64, mime, w, h, tree = adapter.capture_observation()
    assert w == 1080
    assert h == 2400
    assert adapter.transformer.bounds.width == 1080
    assert adapter.transformer.bounds.height == 2400

    # Rotate phone
    is_landscape = True
    b64, mime, w, h, tree = adapter.capture_observation()
    assert w == 2400
    assert h == 1080
    assert adapter.transformer.bounds.width == 2400
    assert adapter.transformer.bounds.height == 1080


def test_hybrid_perception_compact_ui_tree():
    sample_tree = {
        "nodes": {
            "node_search": {
                "class_name": "android.widget.EditText",
                "clickable": True,
                "editable": True,
                "text": "Search settings",
                "bounds": [108, 240, 972, 360],
            },
            "node_battery": {
                "class_name": "android.widget.TextView",
                "clickable": True,
                "text": "Battery",
                "content_description": "Battery status 85%",
                "bounds": [108, 480, 972, 600],
            },
            "node_empty_container": {
                "class_name": "android.widget.FrameLayout",
                "clickable": False,
                "editable": False,
                "text": "",
                "bounds": [0, 0, 1080, 2400],
            },
        }
    }

    adapter = MobileTargetAdapter(
        capture_func=lambda: ("mobile_img", "image/jpeg", 1080, 2400),
        tree_func=lambda: sample_tree,
    )

    b64, mime, w, h, compact_tree = adapter.capture_observation()
    assert compact_tree is not None
    assert "node_search" in compact_tree
    assert "EditText" in compact_tree
    assert "Search settings" in compact_tree
    assert "node_battery" in compact_tree
    assert "Battery" in compact_tree
    # FrameLayout container should be filtered out
    assert "node_empty_container" not in compact_tree

    # Verify normalized bounds in tree: [108, 240, 972, 360] -> [100, 100, 900, 150]
    assert "bounds=[100, 100, 900, 150]" in compact_tree


def test_graceful_fallback_to_pure_vision():
    # If tree_func raises or returns None, adapter gracefully degrades to Pure Vision
    def broken_tree():
        raise RuntimeError("Accessibility service disconnected")

    adapter = MobileTargetAdapter(
        capture_func=lambda: ("mobile_img", "image/jpeg", 1080, 2400),
        tree_func=broken_tree,
    )

    b64, mime, w, h, compact_tree = adapter.capture_observation()
    assert b64 == "mobile_img"
    assert compact_tree is None  # Pure vision fallback


def test_mobile_adapter_filters_out_desktop_tools():
    desktop_tool = DummyDesktopClickTool()
    mobile_tap = DummyAndroidTapTool()
    mobile_swipe = DummyAndroidSwipeTool()

    adapter = MobileTargetAdapter()
    filtered = adapter.filter_tools([desktop_tool, mobile_tap, mobile_swipe])
    filtered_names = [t.name for t in filtered]

    assert "click_mouse" not in filtered_names
    assert "android.tap" in filtered_names
    assert "android.swipe" in filtered_names


def test_desktop_adapter_filters_out_android_tools():
    desktop_tool = DummyDesktopClickTool()
    mobile_tap = DummyAndroidTapTool()

    adapter = DesktopTargetAdapter()
    filtered = adapter.filter_tools([desktop_tool, mobile_tap])
    filtered_names = [t.name for t in filtered]

    assert "click_mouse" in filtered_names
    assert "android.tap" not in filtered_names


def test_mobile_runtime_coordinate_tap_and_swipe(monkeypatch):
    from core.capabilities import health
    monkeypatch.setattr(health, "run_check", lambda cap: {"healthy": True})
    tap_tool = DummyAndroidTapTool()
    swipe_tool = DummyAndroidSwipeTool()

    registry = ToolRegistry()
    registry.register(tap_tool)
    registry.register(swipe_tool)

    policy = ToolPolicy(
        enabled=True,
        allow_all=True,
        auto_approve=frozenset({ToolRisk.SAFE, ToolRisk.SENSITIVE, ToolRisk.DANGEROUS}),
    )
    executor = ToolExecutor(registry=registry, policy=policy)

    class MockMobileLLM:
        def __init__(self):
            self.turn_count = 0

        def generate_with_tools(self, sys_prompt, messages, tools):
            self.turn_count += 1
            if self.turn_count == 1:
                # Turn 1: tap screen center using normalized [500, 500]
                tc = SimpleNamespace(
                    call_id="call_tap_1",
                    name="android.tap",
                    arguments={"x": 500, "y": 500, "text": "Settings"},
                )
                return SimpleNamespace(wants_tools=True, tool_calls=[tc], text="Tapping settings")
            elif self.turn_count == 2:
                # Turn 2: swipe up
                tc = SimpleNamespace(
                    call_id="call_swipe_2",
                    name="android.swipe",
                    arguments={"start_x": 500, "start_y": 800, "end_x": 500, "end_y": 200, "duration_ms": 300},
                )
                return SimpleNamespace(wants_tools=True, tool_calls=[tc], text="Swiping up")
            else:
                # Turn 3: completed
                return SimpleNamespace(wants_tools=False, tool_calls=[], text="Mobile task completed successfully!")

    runtime = ComputerUseRuntime(
        llm=MockMobileLLM(),
        executor=executor,
        registry=registry,
        target="mobile",
        capture_func=lambda: ("dummy_b64", "image/jpeg", 1080, 2400),
        settle_time=0.0,
        failsafe=False,
    )

    run = runtime.start_run(goal="Configure mobile device")
    assert run.status == RunStatus.RUNNING

    # Step 1: Tap
    d1 = runtime.advance(run)
    assert d1.kind == "tool_calls"
    assert len(tap_tool.invocations) == 1
    # Check normalized [500, 500] translated to portrait [540, 1200]
    inv_tap = tap_tool.invocations[0]
    assert inv_tap["x"] == 540
    assert inv_tap["y"] == 1200
    assert inv_tap["text"] == "Settings"

    # Step 2: Swipe
    d2 = runtime.advance(run)
    assert d2.kind == "tool_calls"
    assert len(swipe_tool.invocations) == 1
    inv_swipe = swipe_tool.invocations[0]
    assert inv_swipe["start_x"] == 540
    assert inv_swipe["start_y"] == 1920
    assert inv_swipe["end_x"] == 540
    assert inv_swipe["end_y"] == 480

    # Step 3: Complete
    d3 = runtime.advance(run)
    assert d3.kind == "final"
    assert run.status == RunStatus.COMPLETED
    assert run.stop_reason == StopReason.MODEL_REPORTED_COMPLETION
    assert run.goal_verified is False
    assert "Mobile task completed successfully!" in run.stop_detail
