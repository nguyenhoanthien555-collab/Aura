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
    AuraVoiceLiveStreamTool,
    AuraWorldModelSimulateTool,
    AuraVoiceHITLEscalateTool,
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
    "aura_voice_live_stream": AuraVoiceLiveStreamTool(),
    "aura_world_model_simulate": AuraWorldModelSimulateTool(),
    "aura_voice_hitl_escalate": AuraVoiceHITLEscalateTool(),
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


def _execute_governed_tool(
    *,
    tool: Any,
    tool_name: str,
    arguments: dict[str, Any],
    role: str,
    actor_id: str,
    session_id: str,
    approved_token_id: Optional[str] = None,
) -> dict[str, Any]:
    """Apply the shared RBAC/risk check before executing an MCP tool."""
    try:
        caller_role = AuraRole(role.upper())
    except Exception:
        caller_role = AuraRole.OPERATOR

    eval_res = _governor.evaluate_action(
        session_id=session_id,
        actor_id=actor_id,
        role=caller_role,
        tool_name=tool_name,
        arguments=arguments,
        target_device=str(arguments.get("target", "desktop")),
    )

    if eval_res.verdict == "BLOCK":
        return {
            "ok": False,
            "verdict": "BLOCK",
            "risk_score": eval_res.risk_score,
            "error": f"Security Policy Blocked: {eval_res.reason}",
            "tool": tool.name,
        }

    approved_token = None
    if approved_token_id:
        approved_token = confirmation_store.get_token(approved_token_id)
        if (
            not approved_token
            or approved_token.status != "APPROVED"
            or approved_token.is_expired
            or approved_token.execution_mode != "gateway"
            or not confirmation_store.matches(approved_token, tool_name, arguments)
            or approved_token.role != caller_role.value
            or approved_token.actor_id != actor_id
            or approved_token.session_id != session_id
        ):
            return {
                "ok": False,
                "verdict": "BLOCK",
                "risk_score": eval_res.risk_score,
                "error": "Confirmation token is invalid, expired, or bound to a different action.",
                "tool": tool.name,
            }

    if eval_res.verdict == "REQUIRE_CONFIRMATION" and approved_token is None:
        token = confirmation_store.create_token(
            tool_name=tool_name,
            arguments=arguments,
            execution_mode="gateway",
            role=caller_role.value,
            actor_id=actor_id,
            session_id=session_id,
        )
        return {
            "ok": True,
            "verdict": "REQUIRE_CONFIRMATION",
            "risk_score": eval_res.risk_score,
            "output": {
                "status": "PENDING_CONFIRMATION",
                "token_id": token.token_id,
                "payload_hash": token.payload_hash,
                "expires_in_seconds": max(0, int(token.expires_at - time.time())),
            },
            "tool": tool.name,
        }

    try:
        result = tool.execute(**arguments)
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
        return {"ok": False, "error": str(e), "tool": tool.name}


@router.post("/call")
async def call_computer_use_tool(req: ToolCallRequest) -> dict[str, Any]:
    """Direct invocation of a Computer Use MCP tool with Enterprise RBAC & Audit logging."""
    tool = _computer_use_tools.get(req.name)
    if not tool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Computer Use tool '{req.name}' not found.",
        )

    return _execute_governed_tool(
        tool=tool,
        tool_name=req.name,
        arguments=req.arguments,
        role=req.role,
        actor_id=req.actor_id,
        session_id=req.session_id,
    )


@router.post("/confirm")
async def confirm_pending_action(req: ConfirmRequest) -> dict[str, Any]:
    """Resolve a pending Human-In-The-Loop confirmation token."""
    approved = req.decision.lower() == "approve"
    token = confirmation_store.get_token(req.token_id)
    success = confirmation_store.resolve_token(req.token_id, approved=approved)
    if not success:
        if token and token.is_expired:
            raise HTTPException(status_code=400, detail="Confirmation token has expired (60s TTL).")
        raise HTTPException(status_code=404, detail="Token not found or already resolved.")

    if not approved:
        return {"ok": True, "token_id": req.token_id, "status": "REJECTED"}

    if token and token.execution_mode == "gateway":
        tool = _computer_use_tools.get(token.tool_name)
        if tool is None:
            confirmation_store.consume_token(req.token_id)
            raise HTTPException(status_code=404, detail=f"Tool '{token.tool_name}' is no longer available.")

        execution = _execute_governed_tool(
            tool=tool,
            tool_name=token.tool_name,
            arguments=token.arguments,
            role=token.role,
            actor_id=token.actor_id,
            session_id=token.session_id,
            approved_token_id=token.token_id,
        )
        output = execution.get("output")
        tool_confirmation_pending = (
            isinstance(output, dict) and output.get("status") == "PENDING_CONFIRMATION"
        )
        try:
            _governor.audit_logger.log_event(
                session_id=token.session_id,
                actor_id=token.actor_id,
                actor_role=token.role,
                tool_name=token.tool_name,
                arguments=token.arguments,
                target_device=str(token.arguments.get("target", "desktop")),
                verdict="REQUIRE_CONFIRMATION" if tool_confirmation_pending else "ALLOW",
                execution_status=(
                    "PENDING_TOOL_CONFIRMATION"
                    if tool_confirmation_pending
                    else "EXECUTED_AFTER_CONFIRMATION" if execution["ok"] else "FAILED_AFTER_CONFIRMATION"
                ),
                metadata={
                    "confirmation_token_id": token.token_id,
                    "payload_hash": token.payload_hash,
                },
            )
        except Exception as e:
            logger.error("Failed to record confirmed MCP action: %s", e)
        finally:
            confirmation_store.consume_token(req.token_id)
        return {
            "ok": execution["ok"],
            "token_id": req.token_id,
            "status": (
                "PENDING_TOOL_CONFIRMATION" if tool_confirmation_pending
                else "EXECUTED" if execution["ok"] else "EXECUTION_FAILED"
            ),
            "execution": execution,
        }

    return {
        "ok": True,
        "token_id": req.token_id,
        "status": "APPROVED",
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

        if not isinstance(tool_name, str) or not isinstance(arguments, dict):
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32602, "message": "Tool name must be a string and arguments must be an object."},
            }

        tool = _computer_use_tools.get(tool_name)
        if not tool:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Tool '{tool_name}' not found"},
            }

        governed = _execute_governed_tool(
            tool=tool,
            tool_name=tool_name,
            arguments=arguments,
            role=str(params.get("role", "OPERATOR")),
            actor_id=str(params.get("actor_id", "mcp-caller")),
            session_id=str(params.get("session_id", "mcp-session")),
        )
        if governed["ok"]:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"content": [{"type": "text", "text": str(governed.get("output"))}]},
            }
        else:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(governed.get("error"))},
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method '{req.method}' not supported"},
    }
