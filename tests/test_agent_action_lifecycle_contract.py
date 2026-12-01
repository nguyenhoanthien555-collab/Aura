"""Wire-contract tests for Android-owned device action lifecycle state."""

from server.routes.agent import ToolResultIn


def test_agent_step_tool_result_preserves_android_action_lifecycle_snapshot():
    snapshot = {
        "logical_action_id": "action-a",
        "logical_run_id": "run-a",
        "status": "RECOVERY_ALLOWED",
        "recovery_step_id": "recovery-1",
        "tool_call_id": "call-1",
        "invocation_id": "inv-1",
        "candidate_set_hash": "sha256:current-set",
        "candidate_id": "candidate-refresh",
        "logical_action_attempts": 1,
        "max_logical_action_attempts": 2,
        "recovery_steps": 0,
        "max_recovery_steps": 2,
        "observation_count": 0,
        "max_observations": 3,
        "tool_invocations": 1,
        "max_tool_invocations": 6,
        "recovery_budget_remaining": 2,
        "cancelled": False,
        "stale": False,
        "verification_status": "NOT_REQUESTED",
        "terminal": False,
    }

    result = ToolResultIn.model_validate(
        {
            "tool_call_id": "call-1",
            "tool": "android.tap",
            "arguments": {"text": "Settings"},
            "ok": False,
            "action_lifecycle": snapshot,
        }
    )

    assert result.model_dump()["action_lifecycle"] == snapshot
