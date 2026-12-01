"""Software acceptance using fake pixels/input, never physical-device evidence."""
import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.desktop_session import (
    DesktopSessionService, DesktopBusyError, DesktopUnavailableError, build_desktop_runtime, desktop_model,
)
from agent.safety_gate import SafetyEvaluation, SafetyVerdict, RiskCategory
from brain.native_fc import ModelTurn, ToolCallRequest
from tools.base import Tool, ToolRisk, ToolResult, Parameter
from tools.executor import ToolExecutor, ToolPolicy
from tools.registry import ToolRegistry
from vision.capture import Frame


class RecordingClick(Tool):
    name = "click_mouse"
    description = "Record fake input"
    risk = ToolRisk.SAFE
    capability = "desktop.input"
    parameters = (Parameter(name="x", type="integer", required=True),
                  Parameter(name="y", type="integer", required=True))

    def __init__(self):
        self.calls = []

    def execute(self, x, y):
        self.calls.append((x, y))
        return ToolResult(ok=True, output="Recorded fake input")


class OutsideTool(RecordingClick):
    name = "run_command"


def click_turn(name="click_mouse", count=1):
    return ModelTurn(text="Click center", tool_calls=tuple(
        ToolCallRequest(call_id=f"call_{i}", name=name, arguments={"x": 500, "y": 500})
        for i in range(count)))


@pytest.fixture
def setup(monkeypatch):
    click, outside = RecordingClick(), OutsideTool()
    executor = ToolExecutor(ToolRegistry([click, outside]), ToolPolicy(
        enabled=True, allow_all=True, auto_approve=frozenset({ToolRisk.SAFE})))
    capture = SimpleNamespace(capture=Mock(return_value=Frame(width=100, height=60, data=b"\x24" * 18000, image_format="rgb")))
    model = Mock()
    model.generate_with_tools.return_value = click_turn()
    server = SimpleNamespace(
        config={"vision": {"enabled": True, "capture_screen": True, "send_screen_to_cloud": True}},
        services=SimpleNamespace(tools=executor),
        engine=SimpleNamespace(conversation=SimpleNamespace(llm=model)),
        vision=SimpleNamespace(source="screen", capture=capture),
    )
    # OS focus and cursor position are controlled for deterministic software tests.
    monkeypatch.setattr("agent.computer_use_runtime.check_mouse_failsafe", lambda *_: None)
    monkeypatch.setattr("agent.computer_use_runtime.ForegroundAssertion.get_current_foreground_id", lambda *_: "same")

    def factory(max_steps):
        runtime = build_desktop_runtime(server, max_steps)
        runtime.settle_time = 0
        runtime.model_retry_backoff = 0
        return runtime

    service = DesktopSessionService(factory)
    yield SimpleNamespace(service=service, server=server, model=model, capture=capture,
                          click=click, outside=outside, executor=executor)
    service.close()
    if service._worker is not None:
        service._worker.join(3)


def start(setup, **kwargs):
    return setup.service.start("Click the center of the screen", auto_run=False, **kwargs)["run_id"]


def test_actual_composition_reuses_executor_and_maps_captured_dimensions(setup):
    run_id = start(setup)
    result = setup.service.advance(run_id)
    assert result["directive"]["results"][0]["ok"] is True
    assert setup.click.calls == [(50, 30)]
    assert setup.service._runtime.executor is setup.executor
    assert setup.capture.capture.call_count == 3  # start, before planning, after action
    offered = setup.model.generate_with_tools.call_args.args[2]
    assert {t["function"]["name"] for t in offered} == {"click_mouse"}
    assert setup.service._run.messages[-1]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
    assistant = setup.service._run.messages[-3]
    assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {"x": 500, "y": 500}


@pytest.mark.parametrize("name,count", [("run_command", 1), ("unknown", 1),
                                         ("switch_target", 1), ("click_mouse", 2)])
def test_outside_tools_and_action_batches_cannot_dispatch(setup, name, count):
    setup.model.generate_with_tools.return_value = click_turn(name, count)
    run_id = start(setup)
    result = setup.service.advance(run_id)
    assert result["run"]["stop_reason"] == "safety_blocked"
    assert not setup.click.calls and not setup.outside.calls


def test_desktop_target_cannot_switch_to_phone(setup):
    start(setup)
    with pytest.raises(ValueError):
        setup.service._runtime.switch_target("mobile")


@pytest.mark.parametrize("setting,value", [("enabled", False), ("capture_screen", False), ("monitor", 2)])
def test_capture_permission_and_monitor_scope(setup, setting, value):
    setup.server.config["vision"][setting] = value
    with pytest.raises((PermissionError, DesktopUnavailableError)):
        start(setup)
    setup.capture.capture.assert_not_called()


@pytest.mark.parametrize("frame", [None, Frame(), Frame(1, 1, b"123", "rgb"),
                                   Frame(100, 60, b"x" * 18000, "rgb", "phone")])
def test_missing_or_wrong_capture_cannot_start(setup, frame):
    setup.capture.capture.return_value = frame
    with pytest.raises(DesktopUnavailableError):
        start(setup)
    setup.model.generate_with_tools.assert_not_called()


def test_capture_revoked_between_rounds_stops_before_model(setup):
    run_id = start(setup)
    setup.server.config["vision"]["capture_screen"] = False
    result = setup.service.advance(run_id)
    assert result["run"]["status"] == "failed"
    setup.model.generate_with_tools.assert_not_called()
    assert not setup.click.calls


def test_capture_revoked_while_model_thinks_blocks_dispatch(setup):
    def model(*_):
        setup.server.config["vision"]["capture_screen"] = False
        return click_turn()
    setup.model.generate_with_tools.side_effect = model
    result = setup.service.advance(start(setup))
    assert result["run"]["status"] == "failed"
    assert not setup.click.calls


def test_remote_vision_manager_cannot_supply_desktop_pixels(setup, monkeypatch):
    setup.server.screen_source = object()
    local_capture = SimpleNamespace(capture=Mock(return_value=setup.capture.capture.return_value))
    monkeypatch.setattr("vision.capture.default_screen_capture", lambda **_: local_capture)
    start(setup)
    setup.capture.capture.assert_not_called()
    local_capture.capture.assert_called_once()


def test_capture_failure_after_action_is_not_retried(setup):
    run_id = start(setup)
    frame = setup.capture.capture.return_value
    setup.capture.capture.side_effect = [frame, None]
    result = setup.service.advance(run_id)
    assert result["run"]["status"] == "failed"
    assert setup.click.calls == [(50, 30)]
    with pytest.raises(DesktopBusyError):
        setup.service.advance(run_id)
    assert len(setup.click.calls) == 1


def test_model_completion_is_not_trusted_goal_verification(setup):
    setup.model.generate_with_tools.return_value = ModelTurn(text="Done")
    run_id = start(setup)
    result = setup.service.advance(run_id)
    assert result["run"]["status"] == "completed"
    assert result["run"]["goal_verified"] is False
    assert result["run"]["stop_reason"] == "model_reported_completion"


@pytest.mark.parametrize("verdict,expected", [(True, True), (False, False), (None, False), ("true", False)])
def test_only_explicit_trusted_verdict_marks_goal_verified(setup, verdict, expected):
    run_id = start(setup)
    setup.model.generate_with_tools.return_value = ModelTurn(text="Done")
    setup.service._runtime.completion_verifier = lambda _: verdict
    result = setup.service.advance(run_id)
    assert result["run"]["goal_verified"] is expected
    assert result["run"]["stop_reason"] == ("goal_verified" if expected else "model_reported_completion")


def test_empty_model_turn_fails(setup):
    setup.model.generate_with_tools.return_value = ModelTurn()
    result = setup.service.advance(start(setup))
    assert result["run"]["stop_reason"] == "model_error"


def test_cancel_during_model_call_prevents_os_dispatch_and_duplicate_start(setup):
    entered, release = threading.Event(), threading.Event()
    def model(*_):
        entered.set()
        assert release.wait(3)
        return click_turn()
    setup.model.generate_with_tools.side_effect = model
    run_id = setup.service.start("Click center", auto_run=True)["run_id"]
    try:
        assert entered.wait(3)
        with pytest.raises(DesktopBusyError):
            setup.service.advance(run_id)
        assert setup.service.cancel(run_id)["status"] == "cancelled"
        with pytest.raises(DesktopBusyError):
            start(setup)
    finally:
        release.set()
        setup.service._worker.join(3)
    assert not setup.click.calls
    assert setup.service.status(run_id)["status"] == "cancelled"


def test_auto_driver_stops_at_model_completion(setup):
    setup.model.generate_with_tools.side_effect = [click_turn(), ModelTurn(text="Done")]
    run_id = setup.service.start("Click center")["run_id"]
    setup.service._worker.join(3)
    assert setup.service.status(run_id)["status"] == "completed"
    assert len(setup.click.calls) == 1


def test_one_session_step_limit_and_unknown_id(setup):
    run_id = start(setup, max_steps=1)
    with pytest.raises(DesktopBusyError):
        start(setup)
    with pytest.raises(KeyError):
        setup.service.status("other")
    setup.service.advance(run_id)
    result = setup.service.advance(run_id)
    assert result["run"]["stop_reason"] == "step_ceiling"
    assert len(setup.click.calls) == 1


def pause(setup):
    run_id = start(setup)
    setup.service._runtime.safety_gate.evaluate_desktop_action = Mock(return_value=SafetyEvaluation(
        verdict=SafetyVerdict.REQUIRE_CONFIRMATION, category=RiskCategory.DESTRUCTIVE_ACTION,
        reason="Test confirmation"))
    assert setup.service.advance(run_id)["run"]["status"] == "paused_confirmation"
    return run_id


def test_confirm_refreshes_screen_and_cannot_be_replayed(setup):
    run_id = pause(setup)
    assert not setup.click.calls
    before = setup.capture.capture.call_count
    result = setup.service.confirm(run_id, True)
    assert result["run"]["status"] == "running"
    assert len(setup.click.calls) == 1
    assert setup.capture.capture.call_count == before + 2
    assert setup.service._run.messages[-1]["content"][0]["text"].endswith("\nScreen after confirmed action:")
    assert setup.service._run.messages[2]["role"] == "assistant"
    with pytest.raises(DesktopBusyError):
        setup.service.confirm(run_id, True)
    assert len(setup.click.calls) == 1


def test_unreadable_confirmation_capture_fails_closed(setup):
    run_id = pause(setup)
    setup.capture.capture.return_value = None
    result = setup.service.confirm(run_id, True)
    assert result["run"]["stop_reason"] == "toctou_drift"
    assert not setup.click.calls


def test_changed_confirmation_screen_requires_replan(setup):
    run_id = pause(setup)
    setup.capture.capture.return_value = Frame(100, 60, b"\xff" * 18000, "rgb")
    result = setup.service.confirm(run_id, True)
    assert result["directive"]["kind"] == "error"
    assert result["run"]["status"] == "running"
    assert not setup.click.calls
    assert "\nScreen changed" in setup.service._run.messages[-1]["content"][0]["text"]


def test_confirmation_never_overrides_revoked_tool_policy(setup):
    run_id = pause(setup)
    setup.executor.policy = ToolPolicy(enabled=False)
    result = setup.service.confirm(run_id, True)
    assert result["run"]["stop_reason"] == "safety_blocked"
    assert not setup.click.calls


def test_http_auth_start_status_cancel_and_validation(setup, monkeypatch):
    import server.routes.agent as routes
    from server.config import settings
    monkeypatch.setattr(settings, "auth_token", "desktop-test-token")
    monkeypatch.setattr(routes, "get_desktop_session", lambda: setup.service)
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        path = "/api/agent/computer/sessions"
        assert client.post(path, json={"goal": "Inspect", "auto_run": False}).status_code == 401
        headers = {"Authorization": "Bearer desktop-test-token"}
        response = client.post(path, json={"goal": "Inspect", "auto_run": False}, headers=headers)
        assert response.status_code == 200
        run_id = response.json()["run_id"]
        assert client.get(f"{path}/{run_id}", headers=headers).json()["durable"] is False
        assert client.post(path, json={"goal": "Inspect"}, headers=headers).status_code == 409
        assert client.get(f"{path}/unknown", headers=headers).status_code == 404
        assert client.post(path, json={"goal": "Inspect", "max_steps": 51}, headers=headers).status_code == 422
        assert client.post(f"{path}/{run_id}/cancel", headers=headers).json()["status"] == "cancelled"


def test_tokenless_dev_mode_cannot_enable_host_control(monkeypatch):
    from server.routes.agent import get_desktop_session
    from server.config import settings
    from fastapi import HTTPException
    monkeypatch.setattr(settings, "auth_token", "")
    with pytest.raises(HTTPException) as error:
        get_desktop_session()
    assert error.value.status_code == 503


def test_existing_vision_lane_and_brain_router_are_resolved(setup):
    from brain.model_router import CapabilityRouter
    from brain.router import BrainRouter
    native = setup.model
    native.provider_name = "test_native"
    native.supports_vision = True
    router = CapabilityRouter(chat=SimpleNamespace(provider_name="chatgpt_web"),
                              lanes={"vision": BrainRouter(provider=native)})
    assert desktop_model(router) is native
    assert desktop_model(CapabilityRouter(chat=BrainRouter(provider=native))) is native


def test_web_bridge_is_excluded_from_existing_fallback_chain(setup):
    from brain.providers.fallback import FallbackProvider
    native = setup.model
    native.provider_name = "test_native"
    bridge = SimpleNamespace(provider_name="chatgpt_web", generate_with_tools=Mock())
    with pytest.raises(DesktopUnavailableError):
        desktop_model(bridge)
    chain = FallbackProvider([bridge, native], "chatgpt_web->test_native")
    selected = desktop_model(chain)
    assert selected.providers == [native]
    assert selected.cooldowns is chain.cooldowns
    bridge.generate_with_tools.assert_not_called()


def test_server_lazy_session_lifecycle_and_interrupt(setup, monkeypatch, tmp_path):
    from server.runtime import ServerRuntime
    from server.routes import agent as routes
    server = ServerRuntime.__new__(ServerRuntime)
    server._desktop_session_lock = threading.Lock()
    server._desktop_session = None
    monkeypatch.setattr("agent.desktop_session.build_desktop_runtime", lambda _server, n, **_: setup.service._factory(n))
    from agent.cognitive.workflow_journal import WorkflowJournal
    monkeypatch.setattr("agent.cognitive.workflow_journal.WorkflowJournal", lambda *_: WorkflowJournal(str(tmp_path)))
    monkeypatch.setattr("agent.desktop_connection.DesktopConnection", lambda *_: SimpleNamespace(
        require_verified=lambda: setup.model, guard=lambda: None, identity={}))
    service = server.desktop_session
    assert server.desktop_session is service
    run_id = service.start("Inspect the screen", auto_run=False)["run_id"]
    monkeypatch.setattr(routes, "get_task_runtime", lambda: SimpleNamespace(cancel_all_active_tasks=lambda **_: []))
    monkeypatch.setattr(routes, "get_agent_runtime", lambda: SimpleNamespace(cancel_all_active_runs=lambda: []))
    monkeypatch.setattr("server.device_gateway.get_device_gateway", lambda: SimpleNamespace(cancel_all=lambda **_: 0))
    server.services = SimpleNamespace(bus=None)
    result = server.interrupt()
    assert run_id in result["cancelled_runs"]
    assert service.status(run_id)["status"] == "cancelled"
    server.started = False
    server.stop()
    with pytest.raises(DesktopUnavailableError):
        service.start("New goal", auto_run=False)
