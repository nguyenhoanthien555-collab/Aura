"""
Unit and integration tests for agent/computer_use_runtime.py
"""

from __future__ import annotations

import pytest
from unittest.mock import MagicMock, patch

from agent.computer_use_runtime import (
    ComputerUseDirective,
    ComputerUseRun,
    ComputerUseRuntime,
    FailSafeException,
    RunStatus,
    StopReason,
    check_mouse_failsafe,
    compact_image_history,
    detect_infinite_loop,
)
from brain.native_fc import ModelTurn, ToolCallRequest
from core.coordinates import CoordinateTransformer, ScreenBounds
from tools.base import Parameter, Tool, ToolResult, ToolRisk
from tools.executor import ToolExecutor, ToolPolicy
from tools.registry import ToolRegistry


class DummyMockTool(Tool):
    name = "click_mouse"
    description = "Click mouse at coordinates"
    capability = "desktop.input"
    risk = ToolRisk.SAFE
    parameters = (
        Parameter(name="x", type="integer", required=True),
        Parameter(name="y", type="integer", required=True),
        Parameter(name="button", type="string", required=False),
    )

    def __init__(self):
        self.calls = []

    def execute(self, x: int = 0, y: int = 0, button: str = "left") -> ToolResult:
        self.calls.append({"x": x, "y": y, "button": button})
        return ToolResult(ok=True, output=f"Clicked at ({x}, {y})")


class DummyTypeTextTool(Tool):
    name = "type_text"
    description = "Type text"
    capability = "desktop.input"
    risk = ToolRisk.SAFE
    parameters = (
        Parameter(name="text", type="string", required=True),
    )

    def __init__(self):
        self.calls = []

    def execute(self, text: str = "") -> ToolResult:
        self.calls.append({"text": text})
        return ToolResult(ok=True, output=f"Typed: {text}")


@pytest.fixture
def test_setup():
    registry = ToolRegistry()
    click_tool = DummyMockTool()
    type_tool = DummyTypeTextTool()
    registry.register(click_tool)
    registry.register(type_tool)

    policy = ToolPolicy(
        enabled=True,
        allow_all=True,
        auto_approve=frozenset({ToolRisk.SAFE, ToolRisk.SENSITIVE, ToolRisk.DANGEROUS}),
    )
    executor = ToolExecutor(registry=registry, policy=policy)
    transformer = CoordinateTransformer(ScreenBounds(0, 0, 1920, 1080))

    # Mock screen capture returning constant dummy image
    mock_capture = MagicMock(return_value=("fake_base64_data", "image/jpeg", 1920, 1080))

    return {
        "registry": registry,
        "executor": executor,
        "transformer": transformer,
        "capture": mock_capture,
        "click_tool": click_tool,
        "type_tool": type_tool,
    }


def test_start_run_initializes_messages_with_screenshot(test_setup):
    runtime = ComputerUseRuntime(
        llm=MagicMock(),
        executor=test_setup["executor"],
        registry=test_setup["registry"],
        transformer=test_setup["transformer"],
        capture_func=test_setup["capture"],
    )

    run = runtime.start_run("Click the submit button")
    assert run.status == RunStatus.RUNNING
    assert run.goal == "Click the submit button"
    assert len(run.messages) == 1
    assert run.messages[0]["role"] == "user"

    content = run.messages[0]["content"]
    assert isinstance(content, list)
    assert any(part.get("type") == "image_url" for part in content)
    assert run.last_screenshot_b64 == "fake_base64_data"
    assert len(run.recent_hashes) == 1


def test_advance_executes_tool_call_with_normalized_coordinates(test_setup):
    # LLM returns click at normalized (500, 500) -> should transform to (960, 540)
    mock_llm = MagicMock()
    mock_llm.generate_with_tools.return_value = ModelTurn(
        text="Clicking center of screen",
        tool_calls=(
            ToolCallRequest(
                call_id="call_1",
                name="click_mouse",
                arguments={"x": 500, "y": 500},
            ),
        ),
    )

    runtime = ComputerUseRuntime(
        llm=mock_llm,
        executor=test_setup["executor"],
        registry=test_setup["registry"],
        transformer=test_setup["transformer"],
        capture_func=test_setup["capture"],
        settle_time=0.01,  # fast settle for tests
    )

    run = runtime.start_run("Click center")
    directive = runtime.advance(run)

    assert directive.kind == "tool_calls"
    assert len(directive.results) == 1
    assert directive.results[0]["ok"] is True

    # Check physical pixel transformation: 500/1000 * 1920 = 960, 500/1000 * 1080 = 540
    click_calls = test_setup["click_tool"].calls
    assert len(click_calls) == 1
    assert click_calls[0]["x"] == 960
    assert click_calls[0]["y"] == 540

    # Ensure rounds incremented and new observation was added
    assert run.rounds == 1
    assert len(run.messages) == 4  # Initial User -> Assistant -> Tool Result -> Next User Screen


def test_advance_completion_when_no_tools_wished(test_setup):
    mock_llm = MagicMock()
    mock_llm.generate_with_tools.return_value = ModelTurn(
        text="Task is completely done!",
        tool_calls=(),
    )

    runtime = ComputerUseRuntime(
        llm=mock_llm,
        executor=test_setup["executor"],
        registry=test_setup["registry"],
        transformer=test_setup["transformer"],
        capture_func=test_setup["capture"],
        settle_time=0.0,
    )

    run = runtime.start_run("Inspect screen")
    directive = runtime.advance(run)

    assert directive.kind == "final"
    assert directive.text == "Task is completely done!"
    assert run.status == RunStatus.COMPLETED
    assert run.stop_reason == StopReason.MODEL_REPORTED_COMPLETION
    assert run.goal_verified is False


def test_sliding_window_image_compaction():
    messages = [
        {"role": "user", "content": [{"type": "text", "text": "Turn 1"}, {"type": "image_url", "image_url": {"url": "data:img1"}}]},
        {"role": "assistant", "content": "Doing step 1"},
        {"role": "user", "content": [{"type": "text", "text": "Turn 2"}, {"type": "image_url", "image_url": {"url": "data:img2"}}]},
        {"role": "assistant", "content": "Doing step 2"},
        {"role": "user", "content": [{"type": "text", "text": "Turn 3"}, {"type": "image_url", "image_url": {"url": "data:img3"}}]},
        {"role": "assistant", "content": "Doing step 3"},
        {"role": "user", "content": [{"type": "text", "text": "Turn 4"}, {"type": "image_url", "image_url": {"url": "data:img4"}}]},
    ]

    # Keep only 2 most recent images (Turn 3 and Turn 4)
    compact_image_history(messages, keep_recent=2)

    # Turn 1 should be pruned
    assert not any(p.get("type") == "image_url" for p in messages[0]["content"])
    assert any("[Previous screenshot pruned" in p.get("text", "") for p in messages[0]["content"])

    # Turn 2 should be pruned
    assert not any(p.get("type") == "image_url" for p in messages[2]["content"])
    assert any("[Previous screenshot pruned" in p.get("text", "") for p in messages[2]["content"])

    # Turn 3 and Turn 4 MUST retain image_url
    assert any(p.get("type") == "image_url" for p in messages[4]["content"])
    assert any(p.get("type") == "image_url" for p in messages[6]["content"])


def test_step_ceiling_enforcement(test_setup):
    mock_llm = MagicMock()
    mock_llm.generate_with_tools.return_value = ModelTurn(
        text="Still working...",
        tool_calls=(
            ToolCallRequest(
                call_id="call_x",
                name="click_mouse",
                arguments={"x": 100, "y": 100},
            ),
        ),
    )

    runtime = ComputerUseRuntime(
        llm=mock_llm,
        executor=test_setup["executor"],
        registry=test_setup["registry"],
        transformer=test_setup["transformer"],
        capture_func=test_setup["capture"],
        max_steps=2,
        settle_time=0.0,
    )

    run = runtime.start_run("Infinite task")
    runtime.advance(run)  # round 0 -> 1
    runtime.advance(run)  # round 1 -> 2
    directive = runtime.advance(run)  # round 2 >= max_steps

    assert run.status == RunStatus.FAILED
    assert run.stop_reason == StopReason.STEP_CEILING
    assert "safety limit of 2 steps" in directive.text


def test_infinite_loop_detection(test_setup):
    mock_llm = MagicMock()
    # Model requests exact same click at (100, 100) repeatedly
    mock_llm.generate_with_tools.return_value = ModelTurn(
        text="Clicking button",
        tool_calls=(
            ToolCallRequest(
                call_id="call_rep",
                name="click_mouse",
                arguments={"x": 100, "y": 100},
            ),
        ),
    )

    runtime = ComputerUseRuntime(
        llm=mock_llm,
        executor=test_setup["executor"],
        registry=test_setup["registry"],
        transformer=test_setup["transformer"],
        capture_func=test_setup["capture"],
        settle_time=0.0,
    )

    run = runtime.start_run("Looping task")
    runtime.advance(run)  # action 1
    runtime.advance(run)  # action 2
    directive = runtime.advance(run)  # action 3 with identical screen and args -> abort

    assert run.status == RunStatus.FAILED
    assert run.stop_reason == StopReason.INFINITE_LOOP
    assert directive.kind == "error"
    assert "Infinite loop detected" in run.stop_detail


def test_failsafe_mouse_corner():
    with patch("ctypes.windll.user32.GetCursorPos") as mock_get_pos:
        def set_pos(pt_ref):
            pt_ref._obj.x = 2
            pt_ref._obj.y = 3
            return 1

        mock_get_pos.side_effect = set_pos
        with pytest.raises(FailSafeException):
            check_mouse_failsafe(failsafe_enabled=True)


def test_run_to_completion_multiround(test_setup):
    # Round 0: click
    # Round 1: type text
    # Round 2: finish
    turns = [
        ModelTurn(
            text="Clicking input",
            tool_calls=(
                ToolCallRequest(
                    call_id="c1",
                    name="click_mouse",
                    arguments={"x": 200, "y": 200},
                ),
            ),
        ),
        ModelTurn(
            text="Typing username",
            tool_calls=(
                ToolCallRequest(
                    call_id="c2",
                    name="type_text",
                    arguments={"text": "AuraUser"},
                ),
            ),
        ),
        ModelTurn(
            text="All steps successfully completed!",
            tool_calls=(),
        ),
    ]

    mock_llm = MagicMock()
    mock_llm.generate_with_tools.side_effect = turns

    runtime = ComputerUseRuntime(
        llm=mock_llm,
        executor=test_setup["executor"],
        registry=test_setup["registry"],
        transformer=test_setup["transformer"],
        capture_func=test_setup["capture"],
        settle_time=0.0,
    )

    run = runtime.start_run("Login to app")
    completed_run = runtime.run_to_completion(run)

    assert completed_run.status == RunStatus.COMPLETED
    assert completed_run.stop_reason == StopReason.MODEL_REPORTED_COMPLETION
    assert completed_run.goal_verified is False
    assert len(completed_run.actions_history) == 2
    assert completed_run.rounds == 2
    assert completed_run.stop_detail == "All steps successfully completed!"
