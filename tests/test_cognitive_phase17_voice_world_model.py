"""
Unit and Integration Tests for AURA Phase 17:
Project "Omni-Voice Live & Predictive World Model".

Covers:
- MCP Tool 26: AuraVoiceLiveStreamTool (aura_voice_live_stream)
- MCP Tool 27: AuraWorldModelSimulateTool (aura_world_model_simulate)
- MCP Tool 28: AuraVoiceHITLEscalateTool (aura_voice_hitl_escalate)
- Fast-path 28-tool MCP Gateway endpoint /api/mcp/computer_use
- Two-Tier Live Voice Bridge & Predictive UI World Model simulation
"""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from agent.cognitive.world_model import (
    HazardCategory,
    HazardClassifier,
    WorldModelSimulationEngine,
)
from agent.memory.graph_nexus import GlobalMemoryGraph, GraphEdge, GraphNode, NodeType, EdgeType
from agent.swarm.live_voice_bridge import BridgeStatus, LiveVoiceBridge
from server.routes.computer_use_mcp import router, _computer_use_tools
from tools.base import ToolResult
from tools.mcp_computer_use import (
    AuraVoiceHITLEscalateTool,
    AuraVoiceLiveStreamTool,
    AuraWorldModelSimulateTool,
)
from voice.duplex.barge_in import BargeInController, InterruptionEvent
from voice.duplex.live_orchestrator import LiveDialogueState, TurnlessLiveOrchestrator


@pytest.fixture
def app():
    api = FastAPI()
    api.include_router(router)
    return api


@pytest.fixture
def client(app):
    return TestClient(app)


def test_mcp_gateway_lists_28_tools(client):
    """Verify that MCP Gateway mounts exactly 28 tools including Phase 17 suite."""
    resp = client.get("/api/mcp/computer_use/tools")
    assert resp.status_code == 200
    data = resp.json()
    assert "tools" in data
    assert len(data["tools"]) == 28

    names = {t["name"] for t in data["tools"]}
    assert "aura_voice_live_stream" in names
    assert "aura_world_model_simulate" in names
    assert "aura_voice_hitl_escalate" in names


def test_mcp_voice_live_stream_tool_direct():
    orchestrator = TurnlessLiveOrchestrator()
    tool = AuraVoiceLiveStreamTool(orchestrator=orchestrator)

    # 1. Status
    res_stat = tool.execute(action="status")
    assert res_stat.ok is True
    assert res_stat.output["state"] == "IDLE"
    assert res_stat.output["barge_in_armed"] is False

    # 2. Speak
    res_speak = tool.execute(action="speak", text="Chào cậu, tớ là Aura.")
    assert res_speak.ok is True
    assert res_speak.output["status"] == "SPEAKING"
    assert orchestrator.state == LiveDialogueState.AURA_SPEAKING

    # 3. Interrupt
    res_int = tool.execute(action="interrupt")
    assert res_int.ok is True
    assert res_int.output["status"] == "INTERRUPTED"
    assert any(term in res_int.output["acknowledgment"].lower() for term in ["tớ", "cậu"])

    # 4. Finish speaking
    res_fin = tool.execute(action="finish_speaking")
    assert res_fin.ok is True
    assert res_fin.output["status"] == "IDLE"


def test_mcp_world_model_simulate_tool_direct(tmp_path):
    g_path = tmp_path / "graph.json"
    graph = GlobalMemoryGraph(storage_path=g_path)
    engine = WorldModelSimulationEngine(knowledge_graph=graph)
    tool = AuraWorldModelSimulateTool(engine=engine)

    # 1. Safe simulation
    res_safe = tool.execute(
        target_label="Settings",
        action_name="click",
        current_screen="home",
        app_id="system",
    )
    assert res_safe.ok is True
    assert res_safe.output["is_terminal_hazard"] is False
    assert res_safe.output["hazard"]["category"] == "SAFE"

    # 2. Dangerous destructive simulation
    res_danger = tool.execute(
        target_label="Khôi phục cài đặt gốc",
        action_name="click",
        current_screen="system_settings",
        app_id="system",
    )
    assert res_danger.ok is True
    assert res_danger.output["is_terminal_hazard"] is True
    assert res_danger.output["hazard"]["category"] == "IRREVERSIBLE_DESTRUCTION"
    assert "cậu" in res_danger.output["hazard"]["recommended_voice_warning"].lower()


def test_mcp_voice_hitl_escalate_tool_direct():
    bridge = LiveVoiceBridge()
    tool = AuraVoiceHITLEscalateTool(bridge=bridge)

    # 1. Request escalation
    rec = bridge.delegate_voice_goal("Xoá tài khoản")
    res_req = tool.execute(
        action_type="request",
        mission_id=rec.mission_id,
        action_label="Xoá tài khoản vĩnh viễn",
        category="IRREVERSIBLE_DESTRUCTION",
    )
    assert res_req.ok is True
    assert res_req.output["status"] == "AWAITING_VOICE_HITL"
    assert "cậu" in res_req.output["spoken_warning"].lower()

    # 2. Resolve escalation (User confirms)
    res_res = tool.execute(
        action_type="resolve",
        mission_id=rec.mission_id,
        confirmed=True,
    )
    assert res_res.ok is True
    assert res_res.output["status"] == "RESOLVED"
    assert res_res.output["confirmed"] is True
    assert "tiếp tục" in res_res.output["spoken_reply"].lower()


def test_mcp_http_invoke_phase17_suite(client):
    """Test full HTTP POST call for Phase 17 tools over FastAPI router."""
    # 1. Invoke aura_voice_live_stream
    resp_stream = client.post(
        "/api/mcp/computer_use/call",
        json={
            "name": "aura_voice_live_stream",
            "arguments": {"action": "status"},
            "role": "OPERATOR",
        },
    )
    assert resp_stream.status_code == 200
    assert resp_stream.json()["ok"] is True

    # 2. Invoke aura_world_model_simulate
    resp_sim = client.post(
        "/api/mcp/computer_use/call",
        json={
            "name": "aura_world_model_simulate",
            "arguments": {
                "target_label": "Thanh toán ngay 500k",
                "action_name": "click",
            },
            "role": "OPERATOR",
        },
    )
    assert resp_sim.status_code == 200
    data_sim = resp_sim.json()
    assert data_sim["ok"] is True
    assert data_sim["output"]["is_terminal_hazard"] is True
    assert data_sim["output"]["hazard"]["category"] == "FINANCIAL_RISK"


def test_jsonrpc_tool_call_enforces_governor_rbac(client):
    """JSON-RPC tool calls must pass the same governor as the HTTP call route."""
    response = client.post(
        "/api/mcp/computer_use",
        json={
            "jsonrpc": "2.0",
            "id": "rbac-check",
            "method": "tools/call",
            "params": {
                "name": "aura_voice_live_stream",
                "arguments": {"action": "speak", "text": "This must not be spoken."},
                "role": "READONLY",
                "actor_id": "rbac-test",
                "session_id": "rbac-test",
            },
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["error"]["code"] == -32000
    assert "unauthorized" in payload["error"]["message"].lower()


def test_jsonrpc_tool_call_rejects_non_object_arguments(client):
    response = client.post(
        "/api/mcp/computer_use",
        json={
            "jsonrpc": "2.0",
            "id": "invalid-arguments",
            "method": "tools/call",
            "params": {"name": "aura_voice_live_stream", "arguments": []},
        },
    )

    assert response.status_code == 200
    assert response.json()["error"]["code"] == -32602


def test_governor_confirmation_runs_only_the_bound_call_after_approval(client, monkeypatch):
    calls = []

    class RecordingTool:
        name = "aura_keyboard_type"

        def execute(self, **arguments):
            calls.append(arguments)
            return ToolResult(ok=True, output={"typed": arguments["text"]}, tool=self.name)

    monkeypatch.setitem(_computer_use_tools, "aura_keyboard_type", RecordingTool())
    request = {
        "name": "aura_keyboard_type",
        "arguments": {"text": "show password"},
        "role": "OPERATOR",
        "actor_id": "confirmation-test",
        "session_id": "confirmation-test",
    }

    pending = client.post("/api/mcp/computer_use/call", json=request).json()
    assert pending["ok"] is True
    assert pending["verdict"] == "REQUIRE_CONFIRMATION"
    assert pending["output"]["status"] == "PENDING_CONFIRMATION"
    assert calls == []

    approved = client.post(
        "/api/mcp/computer_use/confirm",
        json={"token_id": pending["output"]["token_id"], "decision": "approve"},
    ).json()
    assert approved["ok"] is True
    assert approved["status"] == "EXECUTED"
    assert calls == [{"text": "show password"}]


def test_governor_confirmation_rejection_never_runs_the_call(client, monkeypatch):
    calls = []

    class RecordingTool:
        name = "aura_keyboard_type"

        def execute(self, **arguments):
            calls.append(arguments)
            return ToolResult(ok=True, output="unexpected", tool=self.name)

    monkeypatch.setitem(_computer_use_tools, "aura_keyboard_type", RecordingTool())
    pending = client.post(
        "/api/mcp/computer_use/call",
        json={
            "name": "aura_keyboard_type",
            "arguments": {"text": "show password"},
            "role": "OPERATOR",
        },
    ).json()

    rejected = client.post(
        "/api/mcp/computer_use/confirm",
        json={"token_id": pending["output"]["token_id"], "decision": "reject"},
    ).json()
    assert rejected["status"] == "REJECTED"
    assert calls == []
