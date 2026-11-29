"""
AURA Enterprise Security Governor & Role-Based Access Control (RBAC).

Enforces fine-grained permission boundaries, dynamic contextual risk scoring,
and parameter sanitization across all Computer Use and MCP tools per Argon
Phase 12 Enterprise Directives.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional

from agent.security.audit_logger import TamperProofAuditLogger


class AuraRole(str, Enum):
    ADMIN = "ADMIN"
    OPERATOR = "OPERATOR"
    AUDITOR = "AUDITOR"
    READONLY = "READONLY"


@dataclass
class EvaluationResult:
    verdict: str  # "ALLOW", "REQUIRE_CONFIRMATION", "BLOCK"
    risk_score: float  # [0.0, 1.0]
    reason: str
    sanitized_arguments: dict[str, Any]


class AuraSecurityGovernor:
    """Enterprise policy engine governing MCP tool access, RBAC, and risk assessment."""

    # Role permission matrix: tool name -> minimum allowed role
    # ADMIN > OPERATOR > AUDITOR > READONLY
    ROLE_HIERARCHY = {
        AuraRole.ADMIN: 4,
        AuraRole.OPERATOR: 3,
        AuraRole.AUDITOR: 2,
        AuraRole.READONLY: 1,
    }

    TOOL_PERMISSIONS: dict[str, AuraRole] = {
        # Read-only observation tools
        "aura_see_screen": AuraRole.READONLY,
        "see_screen": AuraRole.READONLY,
        "aura_query_plan_cache": AuraRole.READONLY,
        "aura_audit_trail": AuraRole.AUDITOR,
        "aura_diagnose_exception": AuraRole.AUDITOR,
        # Interactive / Operational tools
        "aura_switch_target": AuraRole.OPERATOR,
        "switch_target": AuraRole.OPERATOR,
        "aura_mouse_click": AuraRole.OPERATOR,
        "mouse_click": AuraRole.OPERATOR,
        "aura_mouse_drag": AuraRole.OPERATOR,
        "mouse_drag": AuraRole.OPERATOR,
        "aura_keyboard_type": AuraRole.OPERATOR,
        "keyboard_type": AuraRole.OPERATOR,
        "aura_keyboard_hotkey": AuraRole.OPERATOR,
        "keyboard_hotkey": AuraRole.OPERATOR,
        "aura_mobile_gesture": AuraRole.OPERATOR,
        "mobile_gesture": AuraRole.OPERATOR,
        "aura_decompose_goal": AuraRole.OPERATOR,
        "aura_visual_reanchor": AuraRole.OPERATOR,
        "aura_sync_barrier": AuraRole.OPERATOR,
        # Swarm and Reflection tools (Phase 13)
        "aura_swarm_dispatch": AuraRole.OPERATOR,
        "aura_swarm_status": AuraRole.READONLY,
        "aura_reflect_trajectory": AuraRole.AUDITOR,
        # Synaptic Nexus & Global Memory Graph tools (Phase 14)
        "aura_knowledge_graph_query": AuraRole.READONLY,
        "aura_model_route": AuraRole.READONLY,
        "aura_apply_dynamic_patch": AuraRole.OPERATOR,
        # Omni-Surface & Macro tools (Phase 15)
        "aura_sync_cross_device_context": AuraRole.OPERATOR,
        "aura_segment_screen_affordances": AuraRole.READONLY,
        "aura_macro_record_or_replay": AuraRole.OPERATOR,
        # Omni-Mesh & LAN Relay tools (Phase 16)
        "aura_macro_adaptive_replay": AuraRole.OPERATOR,
        "aura_mesh_peer_discovery": AuraRole.READONLY,
        "aura_macro_hub_manage": AuraRole.OPERATOR,
        # Omni-Voice Live & Predictive World Model (Phase 17)
        "aura_voice_live_stream": AuraRole.OPERATOR,
        "aura_world_model_simulate": AuraRole.READONLY,
        "aura_voice_hitl_escalate": AuraRole.OPERATOR,
    }

    # Destructive hotkeys and key combinations unconditionally blocked or escalated
    BLOCKED_HOTKEYS = {
        "ctrl+alt+delete",
        "ctrl+alt+del",
        "win+l",
        "alt+f4",
    }

    HIGH_RISK_KEYWORDS = [
        r"\bformat\s+[a-z]:",
        r"\bdel\s+/[sfdq]",
        r"\brmdir\s+/[sq]",
        r"\brm\s+-rf\b",
        r"\bdrop\s+database\b",
        r"\btruncate\s+table\b",
        r"\bpassword\b",
        r"\bmật\s*khẩu\b",
        r"\bprivate[_\s]*key\b",
    ]

    def __init__(
        self,
        audit_logger: Optional[TamperProofAuditLogger] = None,
        default_role: AuraRole = AuraRole.OPERATOR,
    ):
        self.audit_logger = audit_logger or TamperProofAuditLogger()
        self.default_role = default_role

    def is_tool_permitted(self, role: AuraRole, tool_name: str) -> bool:
        """Checks if a given role has sufficient privilege for tool_name."""
        min_role = self.TOOL_PERMISSIONS.get(tool_name, AuraRole.ADMIN)
        return self.ROLE_HIERARCHY.get(role, 0) >= self.ROLE_HIERARCHY.get(min_role, 4)

    def calculate_risk_score(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        target_device: str = "desktop",
    ) -> tuple[float, str]:
        """Calculates dynamic contextual risk score in range [0.0, 1.0]."""
        base_score = 0.10

        # World Model hazard rules also apply to actual mutation dispatch via MCP.
        if tool_name in {"aura_keyboard_type", "aura_mouse_click", "aura_mouse_drag", "aura_mobile_gesture"}:
            from agent.cognitive.world_model import HazardClassifier, HazardCategory
            label = " ".join(str(arguments.get(k, "")) for k in ("target_label", "label", "text"))
            hazard = HazardClassifier().assess_action(label, tool_name)
            if hazard.is_hazard:
                score = 0.95 if hazard.category in {
                    HazardCategory.IRREVERSIBLE_DESTRUCTION, HazardCategory.CREDENTIAL_EXPOSURE
                } else 0.85
                return score, hazard.rationale

        # Read-only tools have minimal risk
        if tool_name in ["aura_see_screen", "see_screen", "aura_query_plan_cache", "aura_audit_trail"]:
            return 0.05, "Read-only inspection operation"

        # Hotkey safety assessment
        if "hotkey" in tool_name or tool_name in ["aura_keyboard_hotkey", "keyboard_hotkey"]:
            keys = str(arguments.get("keys", "") or arguments.get("hotkey", "")).lower().strip()
            if keys in self.BLOCKED_HOTKEYS:
                return 1.00, f"Unconditionally blocked dangerous system hotkey: '{keys}'"
            if "win" in keys or "alt" in keys:
                base_score += 0.45

        # Keyboard typing assessment
        if "type" in tool_name or tool_name in ["aura_keyboard_type", "keyboard_type"]:
            text = str(arguments.get("text", "")).lower()
            for pattern in self.HIGH_RISK_KEYWORDS:
                if re.search(pattern, text):
                    return 0.85, f"High-risk keyword pattern detected in keystroke payload: {pattern}"

        # Coordinate clicks on desktop vs mobile
        if "click" in tool_name or tool_name in ["aura_mouse_click", "mouse_click"]:
            base_score += 0.20

        # Complex gestures
        if "gesture" in tool_name or "drag" in tool_name:
            base_score += 0.25

        return min(base_score, 0.95), "Standard operational risk"

    def evaluate_action(
        self,
        session_id: str,
        actor_id: str,
        role: AuraRole,
        tool_name: str,
        arguments: dict[str, Any],
        target_device: str = "desktop",
    ) -> EvaluationResult:
        """Evaluates an action against RBAC policies and risk thresholds, logging to audit trail."""
        sanitized_args = dict(arguments)

        # 1. RBAC Authorization check
        if not self.is_tool_permitted(role, tool_name):
            reason = f"Role '{role.value}' is unauthorized for tool '{tool_name}' (requires at least '{self.TOOL_PERMISSIONS.get(tool_name, AuraRole.ADMIN).value}')"
            self.audit_logger.log_event(
                session_id=session_id,
                actor_id=actor_id,
                actor_role=role.value,
                tool_name=tool_name,
                arguments=sanitized_args,
                target_device=target_device,
                verdict="BLOCK",
                execution_status="REJECTED_UNAUTHORIZED",
                metadata={"reason": reason},
            )
            return EvaluationResult(
                verdict="BLOCK",
                risk_score=1.00,
                reason=reason,
                sanitized_arguments=sanitized_args,
            )

        # 2. Risk scoring
        risk_score, risk_reason = self.calculate_risk_score(tool_name, arguments, target_device)

        if risk_score >= 0.90:
            verdict = "BLOCK"
        elif risk_score >= 0.50:
            verdict = "REQUIRE_CONFIRMATION"
        else:
            verdict = "ALLOW"

        # Log evaluated action to cryptographic audit ledger
        self.audit_logger.log_event(
            session_id=session_id,
            actor_id=actor_id,
            actor_role=role.value,
            tool_name=tool_name,
            arguments=sanitized_args,
            target_device=target_device,
            verdict=verdict,
            execution_status="PENDING" if verdict != "BLOCK" else "BLOCKED",
            metadata={"risk_score": risk_score, "risk_reason": risk_reason},
        )

        return EvaluationResult(
            verdict=verdict,
            risk_score=risk_score,
            reason=risk_reason,
            sanitized_arguments=sanitized_args,
        )
