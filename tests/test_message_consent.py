"""Real tool boundary and consent wire behavior; no SMS is physically sent."""
from types import SimpleNamespace

import pytest

from server.tool_confirmation import request_tool_consent
from tests.test_android_task_tools import make_task_executor
from tools.executor import current_confirm_callback
from tools.providers.android_task_provider import SendSMS


def test_sms_requires_fresh_consent_despite_auto_approval_and_prior_tool_grant(monkeypatch):
    from server import tool_consent
    monkeypatch.setattr(tool_consent, "get_consent_store", lambda: SimpleNamespace(is_approved=lambda name: True))
    bridge, _, executor, _ = make_task_executor()
    original = list(bridge.sms_messages)
    args = {"recipient": "+15551234567", "message": "A private draft"}
    denied = executor.execute("android.send_sms", args)
    assert denied.error_code == "CONFIRMATION_REQUIRED"
    assert bridge.sms_messages == original
    decisions = []
    token = current_confirm_callback.set(lambda tool, draft: decisions.append(dict(draft)) or True)
    try:
        assert executor.execute("android.send_sms", args).ok
        revised = dict(args, message="A revised draft")
        assert executor.execute("android.send_sms", revised).ok
        assert decisions == [args, revised]
    finally:
        current_confirm_callback.reset(token)
    assert executor.execute("android.send_sms", args).error_code == "CONFIRMATION_REQUIRED"
    assert len(bridge.sms_messages) == len(original) + 2


@pytest.mark.parametrize("decision,expected", [(True, True), (False, False), ("false", False), (1, False)])
def test_wire_consent_binds_exact_draft_and_accepts_boolean_true_only(decision, expected):
    pending = {}
    args = {"recipient": "+15551234567", "message": "Hello <script>inert</script>"}
    def send(payload):
        assert payload["requires_explicit_confirmation"] is True
        assert args["recipient"] in payload["tool_description"]
        assert args["message"] in payload["tool_description"]
        event, result = pending[payload["request_id"]]
        result["approved"] = decision
        event.set()
    assert request_tool_consent(SendSMS(None), args, send, pending, timeout=0) is expected
    assert pending == {}


def test_timeout_and_failed_delivery_never_send_or_retain_pending_consent():
    pending = {}
    tool = SimpleNamespace(name="android.send_sms", description="Draft", confirm_each_call=True)
    assert request_tool_consent(tool, {}, lambda payload: None, pending, timeout=0) is False
    assert pending == {}
    def fail(payload):
        raise ConnectionError("closed")
    assert request_tool_consent(tool, {}, fail, pending, timeout=0) is False
    assert pending == {}


def test_background_voice_requires_fresh_review_for_sensitive_calls(monkeypatch):
    from server import tool_consent
    monkeypatch.setattr(tool_consent, "get_consent_store", lambda: SimpleNamespace(is_approved=lambda name: True))
    bridge, _, executor, _ = make_task_executor()
    decisions = []
    def review(tool, args):
        decisions.append(tool.name)
        return False
    review.require_fresh_confirmation = True
    token = current_confirm_callback.set(review)
    try:
        result = executor.execute("android.create_calendar_event", {
            "title": "Reviewed separately", "start_time": "2026-11-04T12:00:00"})
        assert result.error_code == "CONFIRMATION_REQUIRED"
        assert decisions == ["android.create_calendar_event"]
    finally:
        current_confirm_callback.reset(token)


def test_forced_review_includes_exact_args_without_turning_generic_approval_into_send():
    pending = {}
    def send(payload):
        assert '"name": "project_tests"' in payload["tool_description"]
        assert payload["requires_explicit_confirmation"] is False
        event, response = pending[payload["request_id"]]
        response["approved"] = True; event.set()
    assert request_tool_consent(SimpleNamespace(name="run_command", description="Run", confirm_each_call=False),
        {"name": "project_tests"}, send, pending, timeout=0, force_review=True)
    assert pending == {}
