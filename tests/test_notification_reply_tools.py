"""Notification replies use the shared executor, not an alternate send path."""
from types import SimpleNamespace
from unittest.mock import Mock

from tools.executor import ToolExecutor, ToolPolicy
from tools.providers.android_task_provider import AndroidTaskProvider
from tools.registry import ToolRegistry


def test_reply_tools_are_registered_with_fresh_send_consent():
    provider = AndroidTaskProvider(Mock())
    tools = {tool.name: tool for tool in provider.capabilities()}
    assert "android.notification.prepare_reply" in tools
    send = tools["android.notification.send_reply"]
    assert send.confirm_each_call is True
    assert send.action_semantics.confirmation_required is True
    assert send.side_effect.value == "NON_IDEMPOTENT"
    assert {parameter.name for parameter in send.parameters} == {
        "draft_id", "fingerprint", "package_name", "recipient", "message"}


def test_remote_reply_cannot_use_prior_grant_or_auto_approval(monkeypatch):
    from server import tool_consent
    monkeypatch.setattr(tool_consent, "get_consent_store", lambda: SimpleNamespace(is_approved=lambda name: True))
    bridge = Mock()
    bridge.status.return_value = {"state": "AVAILABLE", "healthy": True,
        "permissions": {"aura.permission.NOTIFICATION_ACCESS": True}}
    registry = ToolRegistry()
    AndroidTaskProvider(bridge).register_into(registry)
    executor = ToolExecutor(registry=registry, policy=ToolPolicy.from_config({
        "enabled": True, "allowed": ["android.notification.send_reply"], "auto_approve": ["dangerous"]}))
    result = executor.execute("android.notification.send_reply", {
        "draft_id": "d-1", "fingerprint": "f-1", "package_name": "com.zing.zalo",
        "recipient": "A real notification sender", "message": "A reviewed draft"})
    assert result.error_code == "CONFIRMATION_REQUIRED"
    bridge.invoke.assert_not_called()


def test_uncertain_remote_submission_preserves_unknown_status():
    from tools.providers.android_provider import tool_result_from_report
    result = tool_result_from_report({"ok": False, "tool": "android.notification.send_reply",
        "error": {"code": "OUTCOME_UNKNOWN", "message": "Submission outcome is unknown"}})
    assert result.status == "UNKNOWN"
