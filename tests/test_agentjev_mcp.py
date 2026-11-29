"""
Unit and integration tests for AgentJev MCP Gateway integration.
Verifies unified tool isolation (AURA_MCP_JEV_ONLY), tools/list and tools/call contracts,
confirmation flow formatting, and authentication enforcement.
"""

from unittest.mock import MagicMock
import pytest
from fastapi.testclient import TestClient

from agent.jev.coordinator import (
    AuraJevTaskTool,
    get_jev_coordinator,
    set_jev_coordinator,
)
from agent.jev.models import JevTaskResult, JevTaskStatus
from server.config import settings
from server.main import app
from server.routes.mcp import (
    execute_mcp_tool,
    get_all_mcp_tools,
    handle_jsonrpc_request,
)
from tools.outcome import EvidenceKind


@pytest.fixture
def mcp_client():
    orig_token = settings.auth_token
    settings.auth_token = "test-jev-mcp-secret"
    try:
        with TestClient(app) as tc:
            yield tc
    finally:
        settings.auth_token = orig_token


@pytest.fixture
def mock_coordinator(monkeypatch):
    monkeypatch.setenv("AURA_JEV_ENABLED", "1")
    coord = MagicMock()
    orig_coord = get_jev_coordinator()
    set_jev_coordinator(coord)
    yield coord
    set_jev_coordinator(orig_coord)


class TestAgentJevMcpIsolation:

    def test_jev_mcp_only_mode_exposes_single_tool(self, monkeypatch):
        """When AURA_MCP_JEV_ONLY=1, only aura_jev_task is visible to MCP clients."""
        monkeypatch.setenv("AURA_JEV_ENABLED", "1")
        monkeypatch.setenv("AURA_MCP_JEV_ONLY", "1")

        tools = get_all_mcp_tools()
        names = [t.name for t in tools]
        assert names == ["aura_jev_task"]
        assert len(tools) == 1

        jev_tool = tools[0]
        assert jev_tool.name == "aura_jev_task"
        param_names = [p.name for p in jev_tool.parameters]
        assert "intent" in param_names
        assert "confirmation_id" in param_names
        assert "action" in param_names

    def test_jev_enabled_without_mcp_only_includes_internal_tools(self, monkeypatch):
        """When AURA_MCP_JEV_ONLY=0, aura_jev_task is included alongside standard tools."""
        monkeypatch.setenv("AURA_JEV_ENABLED", "1")
        monkeypatch.setenv("AURA_MCP_JEV_ONLY", "0")

        tools = get_all_mcp_tools()
        names = [t.name for t in tools]
        assert "aura_jev_task" in names
        assert not any(name.startswith("android.") for name in names)
        assert len(names) > 1

    def test_raw_android_mcp_calls_are_hidden_and_refused(self, monkeypatch):
        monkeypatch.setenv("AURA_JEV_ENABLED", "1")
        monkeypatch.setenv("AURA_MCP_JEV_ONLY", "0")

        assert not any(tool.name.startswith("android.") for tool in get_all_mcp_tools())
        with pytest.raises(PermissionError, match="use aura_jev_task"):
            execute_mcp_tool("android.tap", {"text": "Settings"})

    def test_mcp_tools_list_schema_under_jev_only(self, monkeypatch):
        """JSON-RPC tools/list under JEV-only returns valid MCP compliant schema."""
        monkeypatch.setenv("AURA_JEV_ENABLED", "1")
        monkeypatch.setenv("AURA_MCP_JEV_ONLY", "1")

        req = {
            "jsonrpc": "2.0",
            "id": 101,
            "method": "tools/list",
        }
        resp = handle_jsonrpc_request(req)
        assert resp["jsonrpc"] == "2.0"
        assert resp["id"] == 101
        tools = resp["result"]["tools"]
        assert len(tools) == 1
        t = tools[0]
        assert t["name"] == "aura_jev_task"
        assert "inputSchema" in t
        props = t["inputSchema"]["properties"]
        assert "intent" in props
        assert "confirmation_id" in props
        assert "action" in props

    def test_jev_only_rejects_hidden_direct_tool_calls(self, monkeypatch):
        monkeypatch.setenv("AURA_JEV_ENABLED", "1")
        monkeypatch.setenv("AURA_MCP_JEV_ONLY", "1")
        response = handle_jsonrpc_request({
            "jsonrpc": "2.0", "id": "hidden", "method": "tools/call",
            "params": {"name": "current_time", "arguments": {}},
        })
        assert response["error"]["code"] == -32601
        with pytest.raises(PermissionError):
            execute_mcp_tool("current_time", {})

    def test_jev_only_fails_closed_when_jev_disabled(self, monkeypatch):
        monkeypatch.setenv("AURA_JEV_ENABLED", "0")
        monkeypatch.setenv("AURA_MCP_JEV_ONLY", "1")
        assert get_all_mcp_tools() == []
        response = handle_jsonrpc_request({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "current_time", "arguments": {}},
        })
        assert response["error"]["code"] == -32601


class TestAgentJevMcpCallExecution:

    @pytest.mark.parametrize("kind", [EvidenceKind.POSTCONDITION, "postcondition"])
    def test_jev_task_tool_preserves_postcondition_evidence_kind(self, mock_coordinator, kind):
        mock_coordinator.coordinate.return_value = JevTaskResult(
            task_id="task_evidence",
            run_id="run_evidence",
            status=JevTaskStatus.SUCCESS.value,
            summary="The target is visible.",
            tool="android.verify",
            evidence=[{
                "kind": kind,
                "source": "android.postcondition",
                "verified": True,
                "detail": "text_visible=Target",
            }],
        )

        result = AuraJevTaskTool().execute(intent="Verify the target")

        assert result.evidence[0].kind is EvidenceKind.POSTCONDITION
        assert result.evidence[0].verified is True
        assert result.evidence[0].detail == "text_visible=Target"

    def test_mcp_tools_call_success(self, mock_coordinator):
        """Test successful execution via aura_jev_task tool call."""
        mock_coordinator.coordinate.return_value = JevTaskResult(
            task_id="task_123",
            run_id="run_456",
            status=JevTaskStatus.SUCCESS.value,
            summary="Bây giờ là 22:30 ngày 03/10/2026.",
            tool="current_time",
            arguments={},
            evidence=[{
                "kind": "observation",
                "source": "clock",
                "verified": True,
                "detail": "2026-10-03 22:30:00",
            }],
        )

        req = {
            "jsonrpc": "2.0",
            "id": 201,
            "method": "tools/call",
            "params": {
                "name": "aura_jev_task",
                "arguments": {
                    "intent": "Mấy giờ rồi?",
                },
            },
        }
        resp = handle_jsonrpc_request(req)
        assert resp["jsonrpc"] == "2.0"
        assert resp["id"] == 201
        res = resp["result"]
        assert res["isError"] is False
        assert "22:30" in res["content"][0]["text"]
        assert res["_aura_meta"]["status"] == "SUCCESS"

    def test_mcp_tools_call_pending_confirmation(self, mock_coordinator):
        """Test formatting when action requires human confirmation."""
        cid = "conf_abc123xyz"
        mock_coordinator.coordinate.return_value = JevTaskResult(
            task_id="task_789",
            run_id="run_999",
            status=JevTaskStatus.PENDING_CONFIRMATION.value,
            summary="Hành động 'android.toggle_flashlight' yêu cầu người dùng xác nhận.",
            session_id="session_for_confirmation",
            tool="android.toggle_flashlight",
            arguments={"enabled": True},
            confirmation_id=cid,
        )

        req = {
            "jsonrpc": "2.0",
            "id": 202,
            "method": "tools/call",
            "params": {
                "name": "aura_jev_task",
                "arguments": {
                    "intent": "Bật đèn pin",
                },
            },
        }
        resp = handle_jsonrpc_request(req)
        res = resp["result"]
        # Pending confirmation is not an unhandled error; it directs the model to solicit confirmation
        text = res["content"][0]["text"]
        assert "[AURA CONFIRMATION REQUIRED]" in text
        assert "PENDING_CONFIRMATION" in text
        assert cid in text
        assert "call aura_jev_task with confirmation_id" in text
        assert "session_for_confirmation" in text

    def test_mcp_tools_call_user_confirms(self, mock_coordinator):
        """Test user executing confirmation token through aura_jev_task."""
        cid = "conf_abc123xyz"
        mock_coordinator.coordinate.return_value = JevTaskResult(
            task_id="task_789",
            run_id="run_999",
            status=JevTaskStatus.SUCCESS.value,
            summary="Đã bật đèn pin trên thiết bị.",
            tool="android.toggle_flashlight",
            arguments={"enabled": True},
            verified=True,
            evidence=[{
                "kind": "postcondition",
                "source": "torch_manager",
                "verified": True,
                "detail": "torch_enabled=True",
            }],
        )

        req = {
            "jsonrpc": "2.0",
            "id": 203,
            "method": "tools/call",
            "params": {
                "name": "aura_jev_task",
                "arguments": {
                    "confirmation_id": cid,
                    "action": "confirm",
                },
            },
        }
        resp = handle_jsonrpc_request(req)
        res = resp["result"]
        assert res["isError"] is False
        assert "Đã bật đèn pin" in res["content"][0]["text"]
        assert "[AURA EVIDENCE: Verified physical postcondition on device]" in res["content"][0]["text"]

    def test_mcp_tools_call_refused_or_offline(self, mock_coordinator):
        """Test failure response formatting when Jev fails closed."""
        mock_coordinator.coordinate.return_value = JevTaskResult(
            task_id="task_000",
            run_id="run_000",
            status=JevTaskStatus.UNAVAILABLE.value,
            summary="AgentJev service không khả dụng.",
            error_code="JEV_OFFLINE",
        )

        req = {
            "jsonrpc": "2.0",
            "id": 204,
            "method": "tools/call",
            "params": {
                "name": "aura_jev_task",
                "arguments": {
                    "intent": "Bật đèn pin",
                },
            },
        }
        resp = handle_jsonrpc_request(req)
        res = resp["result"]
        assert res["isError"] is True
        text = res["content"][0]["text"]
        assert "[AURA EXECUTION REFUSED/FAILED]" in text
        assert "JEV_OFFLINE" in text


class TestAgentJevMcpAuthSecurity:

    def test_mcp_http_endpoint_bearer_auth(self, mcp_client, monkeypatch):
        """Verify strict Bearer auth and rejection of query tokens on /api/mcp."""
        monkeypatch.setenv("AURA_JEV_ENABLED", "1")
        monkeypatch.setenv("AURA_MCP_JEV_ONLY", "1")

        # 1. Unauthenticated request rejected
        unauth_resp = mcp_client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
        assert unauth_resp.status_code == 401

        # 2. Query token rejected (SEC-AUTH-002: no query params in POST)
        query_resp = mcp_client.post(
            "/api/mcp?token=test-jev-mcp-secret",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
        assert query_resp.status_code == 401

        # 3. Valid Bearer auth succeeds
        valid_resp = mcp_client.post(
            "/api/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Authorization": "Bearer test-jev-mcp-secret"},
        )
        assert valid_resp.status_code == 200
        assert valid_resp.json()["result"] == {}
