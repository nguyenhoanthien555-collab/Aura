"""
Tests for Phase 12: Unified Autonomous Long-Horizon Resilience, Cognitive Memory & Enterprise Governance.

Validates:
1. TamperProofAuditLogger (HMAC-SHA256 blockchain-style chaining, tamper detection).
2. AuraSecurityGovernor & RBAC (Role hierarchy, dangerous hotkey blocks, dynamic risk scoring).
3. AuraExceptionAuditor (Transient, Semantic, Fatal classification & dynamic remediation).
4. PlanCacheManager & VisualMemoryBank (LRU/TTL cache, Hamming distance pHash recall).
5. MCP Gateway Integration (13 tools, RBAC enforcement on REST /call).
"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agent.cognitive.exception_auditor import AuraExceptionAuditor, ExceptionCategory
from agent.cognitive.goal_decomposer import GoalPlan, GoalStage, SubGoal, SubGoalStatus
from agent.cognitive.plan_cache import PlanCacheManager
from agent.cognitive.visual_memory_bank import VisualMemoryBank
from agent.security.audit_logger import AuditLogEntry, TamperProofAuditLogger
from agent.security.governor import AuraRole, AuraSecurityGovernor
from server.routes.computer_use_mcp import _computer_use_tools, router
from tools.mcp_computer_use import (
    AuraAuditTrailTool,
    AuraDiagnoseExceptionTool,
    AuraQueryPlanCacheTool,
)


# ============================================================================
# 1. TamperProofAuditLogger Tests
# ============================================================================


def test_audit_logger_append_and_chain():
    with tempfile.TemporaryDirectory() as tmpdir:
        log_path = Path(tmpdir) / "audit.jsonl"
        logger = TamperProofAuditLogger(log_file_path=log_path, secret_key=b"test-secret-key-123")

        e1 = logger.log_event(
            session_id="s1",
            actor_id="u1",
            actor_role="OPERATOR",
            tool_name="aura_see_screen",
            arguments={},
            target_device="desktop",
        )
        e2 = logger.log_event(
            session_id="s1",
            actor_id="u1",
            actor_role="OPERATOR",
            tool_name="aura_mouse_click",
            arguments={"x": 500, "y": 500},
            target_device="desktop",
        )

        assert e1.sequence_id == 1
        assert e2.sequence_id == 2
        assert e1.previous_hash == TamperProofAuditLogger.GENESIS_HASH
        assert e2.previous_hash == e1.entry_signature

        # Verify chain integrity
        is_valid, reason = logger.verify_chain_integrity()
        assert is_valid is True
        assert "verified" in reason.lower()


def test_audit_logger_detects_payload_tamper():
    with tempfile.TemporaryDirectory() as tmpdir:
        log_path = Path(tmpdir) / "audit.jsonl"
        logger = TamperProofAuditLogger(log_file_path=log_path, secret_key=b"test-secret-key-123")

        logger.log_event("s1", "u1", "OPERATOR", "tool_a", {"val": 1})
        logger.log_event("s1", "u1", "OPERATOR", "tool_b", {"val": 2})

        # Directly tamper with an in-memory entry
        logger._entries[0].tool_name = "tool_tampered"

        is_valid, reason = logger.verify_chain_integrity()
        assert is_valid is False
        assert "signature" in reason.lower() or "tamper" in reason.lower()


def test_audit_logger_detects_broken_chain_sequence():
    with tempfile.TemporaryDirectory() as tmpdir:
        log_path = Path(tmpdir) / "audit.jsonl"
        logger = TamperProofAuditLogger(log_file_path=log_path, secret_key=b"test-secret-key-123")

        logger.log_event("s1", "u1", "OPERATOR", "tool_1", {})
        logger.log_event("s1", "u1", "OPERATOR", "tool_2", {})
        logger.log_event("s1", "u1", "OPERATOR", "tool_3", {})

        # Remove the middle entry
        logger._entries.pop(1)

        is_valid, reason = logger.verify_chain_integrity()
        assert is_valid is False
        assert "discrepancy" in reason.lower() or "broken" in reason.lower()


# ============================================================================
# 2. AuraSecurityGovernor & RBAC Tests
# ============================================================================


def test_governor_rbac_permissions():
    with tempfile.TemporaryDirectory() as tmpdir:
        logger = TamperProofAuditLogger(log_file_path=Path(tmpdir) / "audit.jsonl")
        gov = AuraSecurityGovernor(audit_logger=logger)

        # READONLY can inspect screen
        res_read = gov.evaluate_action("s1", "u1", AuraRole.READONLY, "aura_see_screen", {})
        assert res_read.verdict == "ALLOW"

        # READONLY CANNOT click
        res_click = gov.evaluate_action("s1", "u1", AuraRole.READONLY, "aura_mouse_click", {"x": 100, "y": 100})
        assert res_click.verdict == "BLOCK"
        assert "unauthorized" in res_click.reason.lower()

        # OPERATOR can click
        res_op_click = gov.evaluate_action("s1", "u1", AuraRole.OPERATOR, "aura_mouse_click", {"x": 100, "y": 100})
        assert res_op_click.verdict in ["ALLOW", "REQUIRE_CONFIRMATION"]

        # Audit logger must have recorded all evaluations
        assert logger.count() == 3


def test_governor_dangerous_hotkeys_blocked():
    with tempfile.TemporaryDirectory() as tmpdir:
        logger = TamperProofAuditLogger(log_file_path=Path(tmpdir) / "audit.jsonl")
        gov = AuraSecurityGovernor(audit_logger=logger)

        res = gov.evaluate_action("s1", "u1", AuraRole.ADMIN, "aura_keyboard_hotkey", {"hotkey": "ctrl+alt+del"})
        assert res.verdict == "BLOCK"
        assert res.risk_score == 1.0
        assert "dangerous" in res.reason.lower()


def test_governor_sensitive_keywords_elevation():
    with tempfile.TemporaryDirectory() as tmpdir:
        logger = TamperProofAuditLogger(log_file_path=Path(tmpdir) / "audit.jsonl")
        gov = AuraSecurityGovernor(audit_logger=logger)

        # High risk text
        res = gov.evaluate_action("s1", "u1", AuraRole.OPERATOR, "aura_keyboard_type", {"text": "rm -rf /"})
        assert res.verdict in ["REQUIRE_CONFIRMATION", "BLOCK"]
        assert res.risk_score >= 0.80


# ============================================================================
# 3. AuraExceptionAuditor Tests
# ============================================================================


def test_exception_auditor_transient_error():
    with tempfile.TemporaryDirectory() as tmpdir:
        logger = TamperProofAuditLogger(log_file_path=Path(tmpdir) / "audit.jsonl")
        auditor = AuraExceptionAuditor(audit_logger=logger)

        exc = auditor.classify_and_diagnose(
            error=TimeoutError("Socket connection timeout waiting for bridge"),
            source_target="mobile",
            retry_count=1,
        )

        assert exc.category == ExceptionCategory.TRANSIENT
        assert exc.remediation.action_type == "RETRY_WITH_BACKOFF"
        assert exc.remediation.parameters["backoff_seconds"] == 1.5


def test_exception_auditor_occlusion_semantic_error():
    with tempfile.TemporaryDirectory() as tmpdir:
        logger = TamperProofAuditLogger(log_file_path=Path(tmpdir) / "audit.jsonl")
        auditor = AuraExceptionAuditor(audit_logger=logger)

        exc = auditor.classify_and_diagnose(
            error=RuntimeError("Target button is occluded by soft keyboard"),
            source_target="mobile",
        )

        assert exc.category == ExceptionCategory.SEMANTIC
        assert exc.remediation.action_type == "DISMISS_OVERLAY"
        assert exc.remediation.parameters["key_event"] == "KEYCODE_BACK"


def test_exception_auditor_anr_crash():
    with tempfile.TemporaryDirectory() as tmpdir:
        logger = TamperProofAuditLogger(log_file_path=Path(tmpdir) / "audit.jsonl")
        auditor = AuraExceptionAuditor(audit_logger=logger)

        exc = auditor.classify_and_diagnose(
            error="App Settings keeps stopping",
            source_target="mobile",
        )

        assert exc.category == ExceptionCategory.SEMANTIC
        assert exc.remediation.action_type == "RELAUNCH_APP"


def test_exception_auditor_exhausted_retry_escalates_to_fatal():
    with tempfile.TemporaryDirectory() as tmpdir:
        logger = TamperProofAuditLogger(log_file_path=Path(tmpdir) / "audit.jsonl")
        auditor = AuraExceptionAuditor(audit_logger=logger, max_retry_budget=3)

        exc = auditor.classify_and_diagnose(
            error="Repeated connection failure",
            retry_count=3,
        )

        assert exc.category == ExceptionCategory.FATAL
        assert exc.remediation.action_type == "ESCALATE_HITL"


# ============================================================================
# 4. PlanCacheManager & VisualMemoryBank Tests
# ============================================================================


def test_plan_cache_store_and_query():
    with tempfile.TemporaryDirectory() as tmpdir:
        cache_path = Path(tmpdir) / "cache.json"
        mgr = PlanCacheManager(cache_file_path=cache_path)

        dummy_sg = SubGoal(
            id="sg-1",
            title="Open Settings",
            target="mobile",
            objective="Navigate to settings",
        )
        dummy_stage = GoalStage(stage_index=1, sub_goals=[dummy_sg])
        plan = GoalPlan(
            plan_id="plan-test-1",
            original_goal="Open Android Settings app",
            stages=[dummy_stage],
            shared_context={"app": "settings"},
        )

        # Store
        mgr.store_plan(
            goal="Open Android Settings app",
            initial_ui_state=None,
            goal_plan=plan,
            duration_ms=450.0,
        )

        assert mgr.count() == 1

        # Query with slightly different casing/whitespace
        hit = mgr.query_plan(goal="  open android settings app  ")
        assert hit is not None
        assert len(hit.stages) == 1
        assert hit.stages[0].sub_goals[0].title == "Open Settings"
        assert hit.shared_context["app"] == "settings"


def test_visual_memory_bank():
    with tempfile.TemporaryDirectory() as tmpdir:
        bank_path = Path(tmpdir) / "vmb.jsonl"
        vmb = VisualMemoryBank(bank_file_path=bank_path)

        # Record 2 impressions
        vmb.record_impression(
            device_target="desktop",
            phash="ffff0000ffff0000",
            dense_hash="d1d1",
            semantic_labels=["search_bar", "icon"],
            successful_action="click(500, 300)",
        )
        vmb.record_impression(
            device_target="desktop",
            phash="ffff0000ffff0001",  # 1 bit different
            dense_hash="d1d2",
            semantic_labels=["search_bar"],
            successful_action="click(500, 300)",
        )

        assert vmb.count() == 2

        # Query similar with 1-bit drift
        matches = vmb.recall_similar("ffff0000ffff0000", max_distance=5)
        assert len(matches) == 2
        # First match is exact (distance 0)
        assert matches[0][1] == 0
        # Second match is distance 1
        assert matches[1][1] == 1


# ============================================================================
# 5. MCP Gateway Phase 12 Tools Tests
# ============================================================================


def test_mcp_phase12_tools_registered():
    assert "aura_query_plan_cache" in _computer_use_tools
    assert "aura_diagnose_exception" in _computer_use_tools
    assert "aura_audit_trail" in _computer_use_tools
    assert len(_computer_use_tools) >= 13


def test_mcp_audit_trail_tool():
    with tempfile.TemporaryDirectory() as tmpdir:
        logger = TamperProofAuditLogger(log_file_path=Path(tmpdir) / "audit.jsonl")
        logger.log_event("s1", "u1", "OPERATOR", "aura_see_screen", {})

        tool = AuraAuditTrailTool(audit_logger=logger)
        res_verify = tool.execute(action="verify")
        assert res_verify.ok is True
        assert res_verify.output["chain_valid"] is True

        res_recent = tool.execute(action="recent", limit=5)
        assert res_recent.ok is True
        assert len(res_recent.output["entries"]) == 1


def test_mcp_diagnose_exception_tool():
    tool = AuraDiagnoseExceptionTool()
    res = tool.execute(error_message="Window is hung and not responding", target="desktop")
    assert res.ok is True
    assert res.output["category"] == "SEMANTIC"
    assert res.output["remediation"]["action_type"] == "RELAUNCH_APP"
