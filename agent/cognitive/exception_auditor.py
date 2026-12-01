"""
AURA Autonomous Multi-Modal Exception Auditor (Phase 12 Milestone 2).

Implements an Observer/Pipeline exception diagnosis engine classifying runtime
failures into Transient, Semantic, and Fatal categories, synthesizing dynamic
remediation actions, and logging all incidents to the cryptographic audit trail
per Argon Directives.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

from agent.security.audit_logger import TamperProofAuditLogger


class ExceptionCategory(str, Enum):
    TRANSIENT = "TRANSIENT"  # Temporary glitch (network jitter, animation settle, render lag)
    SEMANTIC = "SEMANTIC"    # Logic/Layout mismatch (element occluded, view moved, popup overlay)
    FATAL = "FATAL"          # Unrecoverable crash, security lockdown, exhausted retry budget


@dataclass
class RemediationAction:
    action_type: str  # e.g., "RETRY_WITH_BACKOFF", "DISMISS_OVERLAY", "REANCHOR_AND_RETRY", "RELAUNCH_APP", "ESCALATE_HITL", "ABORT"
    parameters: dict[str, Any] = field(default_factory=dict)
    priority: int = 1
    reason: str = ""


@dataclass
class AuditedException:
    exception_id: str
    timestamp: float
    category: ExceptionCategory
    source_target: str
    error_type: str
    error_message: str
    retry_count: int
    remediation: RemediationAction
    screenshot_phash: Optional[str] = None
    dense_hash: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)


class AuraExceptionAuditor:
    """System 2 Cognitive Exception Auditor & Policy Synthesizer."""

    MAX_RETRY_BUDGET = 3

    def __init__(
        self,
        audit_logger: Optional[TamperProofAuditLogger] = None,
        max_retry_budget: int = 3,
    ):
        self.audit_logger = audit_logger or TamperProofAuditLogger()
        self.max_retry_budget = max_retry_budget
        self._history: list[AuditedException] = []

    def classify_and_diagnose(
        self,
        error: Exception | str,
        source_target: str = "desktop",
        current_ui_state: Optional[Any] = None,
        retry_count: int = 0,
        session_id: str = "sys-default",
    ) -> AuditedException:
        """Analyzes failure context and produces a categorized AuditedException with remediation."""
        err_msg = str(error)
        err_type = type(error).__name__ if isinstance(error, Exception) else "RuntimeError"
        now = time.time()
        exc_id = f"exc-{uuid.uuid4().hex[:8]}"

        # Extract visual fingerprints if available
        dense_hash = getattr(current_ui_state, "dense_hash", None) if current_ui_state else None
        phash = getattr(current_ui_state, "phash", None) if current_ui_state else None

        # 1. Check if retry budget is exhausted
        if retry_count >= self.max_retry_budget:
            remediation = RemediationAction(
                action_type="ESCALATE_HITL",
                parameters={"retry_count": retry_count, "budget": self.max_retry_budget},
                priority=10,
                reason=f"Exhausted maximum retry budget ({self.max_retry_budget})",
            )
            category = ExceptionCategory.FATAL

        # 2. Check for ANR, System Crash or Unresponsive App
        elif any(k in err_msg.lower() for k in ["keeps stopping", "has stopped", "not responding", "crash", "anr"]):
            remediation = RemediationAction(
                action_type="RELAUNCH_APP",
                parameters={"force_stop": True},
                priority=8,
                reason="Application crash or ANR dialogue detected; forcing clean relaunch",
            )
            category = ExceptionCategory.SEMANTIC

        # 3. Check for Occlusion, Popup, or Soft-Keyboard Interference
        elif any(k in err_msg.lower() for k in ["occluded", "covered", "keyboard", "dialog", "popup", "scrim"]):
            remediation = RemediationAction(
                action_type="DISMISS_OVERLAY",
                parameters={"key_event": "KEYCODE_BACK" if source_target == "mobile" else "Escape"},
                priority=5,
                reason="UI target is occluded by transient overlay or soft keyboard",
            )
            category = ExceptionCategory.SEMANTIC

        # 4. Check for Visual Coordinate Drift or Element Relocation
        elif any(k in err_msg.lower() for k in ["drift", "element not found", "coordinate mismatch", "missing node"]):
            remediation = RemediationAction(
                action_type="REANCHOR_AND_RETRY",
                parameters={"adaptive_radius": 120},
                priority=4,
                reason="Element moved or shifted; triggering visual drift re-anchoring",
            )
            category = ExceptionCategory.SEMANTIC

        # 5. Check for Network or Bridge Timeout (Transient)
        elif any(k in err_msg.lower() for k in ["timeout", "socket", "connection reset", "broken pipe", "temporary"]):
            backoff_sec = 1.0 * (1.5 ** retry_count)
            remediation = RemediationAction(
                action_type="RETRY_WITH_BACKOFF",
                parameters={"backoff_seconds": backoff_sec},
                priority=2,
                reason=f"Transient connection glitch; backing off for {backoff_sec:.2f}s",
            )
            category = ExceptionCategory.TRANSIENT

        # Default fallback
        else:
            category = ExceptionCategory.SEMANTIC
            remediation = RemediationAction(
                action_type="RETRY_WITH_BACKOFF",
                parameters={"backoff_seconds": 1.0},
                priority=1,
                reason="General semantic error; attempting single retry with settle delay",
            )

        audited = AuditedException(
            exception_id=exc_id,
            timestamp=now,
            category=category,
            source_target=source_target,
            error_type=err_type,
            error_message=err_msg,
            retry_count=retry_count,
            remediation=remediation,
            screenshot_phash=phash,
            dense_hash=dense_hash,
            metadata={"session_id": session_id},
        )

        self._history.append(audited)

        # Log exception into HMAC audit ledger
        self.audit_logger.log_event(
            session_id=session_id,
            actor_id="AuraExceptionAuditor",
            actor_role="AUDITOR",
            tool_name="exception_auditor",
            arguments={"error_type": err_type, "message": err_msg, "retry_count": retry_count},
            target_device=source_target,
            verdict="ALLOW" if category != ExceptionCategory.FATAL else "BLOCK",
            execution_status=category.value,
            metadata={
                "exception_id": exc_id,
                "remediation_action": remediation.action_type,
                "remediation_reason": remediation.reason,
            },
        )

        return audited

    def get_history(self, limit: int = 20) -> list[AuditedException]:
        return self._history[-limit:]
