"""
FastAPI Router for AURA Computer Use MCP Gateway.

Phase 10: Multi-Modal Screen Perception & Unified Computer Use MCP Gateway.
Exposes standard MCP endpoints at /api/mcp/computer_use for Claude, Antigravity,
and external AI agents to operate Windows Desktop and Android Mobile Companion.
"""

from __future__ import annotations

import time
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field

from core.logger import logger
from agent.security.governor import AuraRole, AuraSecurityGovernor
from tools.mcp_computer_use import (
    AuraAuditTrailTool,
    AuraDecomposeGoalTool,
    AuraDiagnoseExceptionTool,
    AuraDynamicPatchTool,
    AuraKeyboardHotkeyTool,
    AuraKeyboardTypeTool,
    AuraKnowledgeGraphQueryTool,
    AuraMobileGestureTool,
    AuraModelRouterTool,
    AuraMouseClickTool,
    AuraMouseDragTool,
    AuraQueryPlanCacheTool,
    AuraReflectTrajectoryTool,
    AuraSeeScreenTool,
    AuraSwarmDispatchTool,
    AuraSwarmStatusTool,
    AuraSwitchTargetTool,
    AuraSyncBarrierTool,
    AuraVisualReanchorTool,
    AuraSyncCrossDeviceContextTool,
    AuraSegmentScreenAffordancesTool,
    AuraMacroRecordOrReplayTool,
    AuraMacroAdaptiveReplayTool,
    AuraMeshPeerDiscoveryTool,
    AuraMacroHubManageTool,
    confirmation_store,
)
from tools.schema import mcp_export

router = APIRouter(prefix="/api/mcp/computer_use", tags=["computer_use_mcp"])

# Instantiate security governor
_governor = AuraSecurityGovernor()

# Instantiate tools
_computer_use_tools = {
    "aura_see_screen": AuraSeeScreenTool(),
    "aura_mouse_click": AuraMouseClickTool(),
    "aura_mouse_drag": AuraMouseDragTool(),
    "aura_keyboard_type": AuraKeyboardTypeTool(),
    "aura_keyboard_hotkey": AuraKeyboardHotkeyTool(),
    "aura_mobile_gesture": AuraMobileGestureTool(),
    "aura_switch_target": AuraSwitchTargetTool(),
    "aura_decompose_goal": AuraDecomposeGoalTool(),
    "aura_visual_reanchor": AuraVisualReanchorTool(),
    "aura_sync_barrier": AuraSyncBarrierTool(),
    "aura_query_plan_cache": AuraQueryPlanCacheTool(),
    "aura_diagnose_exception": AuraDiagnoseExceptionTool(),
    "aura_audit_trail": AuraAuditTrailTool(),
    "aura_swarm_dispatch": AuraSwarmDispatchTool(),
    "aura_swarm_status": AuraSwarmStatusTool(),
    "aura_reflect_trajectory": AuraReflectTrajectoryTool(),
    "aura_knowledge_graph_query": AuraKnowledgeGraphQueryTool(),
    "aura_model_route": AuraModelRouterTool(),
    "aura_apply_dynamic_patch": AuraDynamicPatchTool(),
    "aura_sync_cross_device_context": AuraSyncCrossDeviceContextTool(),
    "aura_segment_screen_affordances": AuraSegmentScreenAffordancesTool(),
    "aura_macro_record_or_replay": AuraMacroRecordOrReplayTool(),
    "aura_macro_adaptive_replay": AuraMacroAdaptiveReplayTool(),
    "aura_mesh_peer_discovery": AuraMeshPeerDiscoveryTool(),
    "aura_macro_hub_manage": AuraMacroHubManageTool(),
}


class ToolCallRequest(BaseModel):
    name: str = Field(..., description="Tool name to invoke.")
    arguments: dict[str, Any] = Field(default_factory=dict, description="Arguments for the tool.")
    role: str = Field(default="OPERATOR", description="Caller role ('ADMIN', 'OPERATOR', 'AUDITOR', 'READONLY').")
    actor_id: str = Field(default="mcp-caller", description="Actor identifier.")
    session_id: str = Field(default="mcp-session", description="Session identifier.")


class ConfirmRequest(BaseModel):
    token_id: str = Field(..., description="Confirmation token ID.")
    decision: str = Field(..., description="'approve' or 'reject'.")


class JsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: Optional[Any] = None
    method: str
    params: Optional[dict[str, Any]] = None


@router.get("/tools")
async def list_computer_use_tools() -> dict[str, Any]:
    """Inspect Computer Use tools in standardized MCP schema."""
    tools_list = mcp_export(list(_computer_use_tools.values()))
    return {"tools": tools_list}


@router.post("/call")
async def call_computer_use_tool(req: ToolCallRequest) -> dict[str, Any]:
    """Direct invocation of a Computer Use MCP tool with Enterprise RBAC & Audit logging."""
    tool = _computer_use_tools.get(req.name)
    if not tool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Computer Use tool '{req.name}' not found.",
        )

    # 1. RBAC & Risk Evaluation
    try:
        caller_role = AuraRole(req.role.upper())
    except Exception:
        caller_role = AuraRole.OPERATOR

    eval_res = _governor.evaluate_action(
        session_id=req.session_id,
        actor_id=req.actor_id,
        role=caller_role,
        tool_name=req.name,
        arguments=req.arguments,
        target_device=str(req.arguments.get("target", "desktop")),
    )

    if eval_res.verdict == "BLOCK":
        return {
            "ok": False,
            "verdict": "BLOCK",
            "risk_score": eval_res.risk_score,
            "error": f"Security Policy Blocked: {eval_res.reason}",
            "tool": tool.name,
        }

    try:
        result = tool.execute(**req.arguments)
        return {
            "ok": result.ok,
            "verdict": eval_res.verdict,
            "risk_score": eval_res.risk_score,
            "output": result.output,
            "error": result.error,
            "tool": tool.name,
        }
    except Exception as e:
        logger.error("Computer Use MCP dispatch failed: %s", e)
        return {
            "ok": False,
            "error": str(e),
            "tool": tool.name,
        }


@router.post("/confirm")
async def confirm_pending_action(req: ConfirmRequest) -> dict[str, Any]:
    """Resolve a pending Human-In-The-Loop confirmation token."""
    approved = req.decision.lower() == "approve"
    success = confirmation_store.resolve_token(req.token_id, approved=approved)
    if not success:
        token = confirmation_store.get_token(req.token_id)
        if token and token.is_expired:
            raise HTTPException(status_code=400, detail="Confirmation token has expired (60s TTL).")
        raise HTTPException(status_code=404, detail="Token not found or already resolved.")

    return {
        "ok": True,
        "token_id": req.token_id,
        "status": "APPROVED" if approved else "REJECTED",
    }


@router.post("")
async def jsonrpc_computer_use(req: JsonRpcRequest) -> dict[str, Any]:
    """JSON-RPC 2.0 endpoint compliant with Model Context Protocol."""
    req_id = req.id

    if req.method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "aura-computer-use-mcp", "version": "1.0.0"},
            },
        }

    elif req.method == "tools/list":
        tools_list = mcp_export(list(_computer_use_tools.values()))
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"tools": tools_list},
        }

    elif req.method == "tools/call":
        params = req.params or {}
        tool_name = params.get("name")
        arguments = params.get("arguments", {})

        tool = _computer_use_tools.get(tool_name)
        if not tool:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Tool '{tool_name}' not found"},
            }

        result = tool.execute(**arguments)
        if result.ok:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": str(result.output)}]},
            }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(result.error)},
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method '{req.method}' not supported"},
    }
