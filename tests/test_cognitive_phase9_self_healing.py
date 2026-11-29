"""
Unit and Integration Tests for Phase 9:
Autonomous Error Recovery & Long-Horizon Self-Healing.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from unittest.mock import MagicMock, patch

import pytest

from agent.cognitive.handoff_pipeline import (
    CrossDeviceWorkflow,
    CrossDeviceWorkflowStep,
    HandoffCoordinator,
    HandoffStage,
    HandoffState,
)
from agent.cognitive.self_healing import (
    AppCrashRecoveryStrategy,
    BridgeRecoveryStrategy,
    ElementRelocationStrategy,
    HealingEvent,
    HealingResult,
    HealingResultStatus,
    HealingStrategyType,
    PermissionPopupRecoveryStrategy,
    SelfHealingCoordinator,
)
from agent.cognitive.workflow_journal import (
    WorkflowJournal,
    WorkflowLifecycleManager,
    WorkflowSnapshot,
)
from agent.cognitive.working_memory import WorkingMemoryBuffer
from agent.memory.models import SemanticUIElement, SemanticUIState


@pytest.fixture
def temp_dir():
    d = tempfile.mkdtemp(prefix="aura_phase9_test_")
    yield d
    shutil.rmtree(d, ignore_errors=True)


# =====================================================================
# 1. PILLAR 1: STRATEGY UNIT TESTS
# =====================================================================

class TestAppCrashRecovery:
    def test_detects_app_crashed_when_foreground_is_launcher(self):
        strategy = AppCrashRecoveryStrategy()
        assert strategy.is_app_crashed_or_lost(
            expected_package="com.android.settings",
            current_package="com.google.android.apps.nexuslauncher",
            target="mobile",
        ) is True

    def test_not_crashed_when_foreground_matches(self):
        strategy = AppCrashRecoveryStrategy()
        assert strategy.is_app_crashed_or_lost(
            expected_package="com.android.settings",
            current_package="com.android.settings",
            target="mobile",
        ) is False

    @patch("subprocess.run")
    def test_relaunch_app_success(self, mock_run):
        mock_run.return_value = MagicMock(stdout="Starting: Intent ...", returncode=0)
        strategy = AppCrashRecoveryStrategy()
        res = strategy.recover("com.android.settings", target="mobile", settle_delay_s=0.01)

        assert res.status == HealingResultStatus.SUCCESS
        assert res.strategy_type == HealingStrategyType.APP_CRASH
        assert res.recovery_action == "am_start"


class TestElementRelocation:
    def test_find_relocated_exact_match(self):
        strategy = ElementRelocationStrategy()
        elements = [
            SemanticUIElement(id="e1", role="button", text="Cancel", bounds=(10, 10, 50, 50), center=(30, 30)),
            SemanticUIElement(id="e2", role="button", text="Confirm Order", bounds=(100, 200, 300, 250), center=(200, 225)),
        ]
        coords = strategy.find_relocated_element("Confirm Order", elements)
        assert coords == (200, 225)

    def test_find_relocated_fuzzy_substring_match(self):
        strategy = ElementRelocationStrategy()
        elements = [
            SemanticUIElement(id="e1", role="text_field", text="Search all settings and apps", bounds=(50, 100, 400, 150), center=(225, 125)),
        ]
        coords = strategy.find_relocated_element("Search settings", elements)
        assert coords == (225, 125)

    def test_role_affinity_scoring(self):
        strategy = ElementRelocationStrategy()
        elements = [
            SemanticUIElement(id="e1", role="heading", text="Dark theme", bounds=(10, 10, 100, 30), center=(55, 20)),
            SemanticUIElement(id="e2", role="toggle", text="Dark theme", bounds=(200, 10, 250, 30), center=(225, 20)),
        ]
        coords = strategy.find_relocated_element("Dark theme", elements, target_role="toggle")
        assert coords == (225, 20)

    def test_missing_element_returns_none(self):
        strategy = ElementRelocationStrategy()
        elements = [
            SemanticUIElement(id="e1", role="button", text="Back", bounds=(0, 0, 10, 10), center=(5, 5)),
        ]
        assert strategy.find_relocated_element("Checkout Now", elements) is None


class TestPermissionPopupRecovery:
    def test_detects_permissioncontroller_activity(self):
        strategy = PermissionPopupRecoveryStrategy()
        assert strategy.is_permission_dialog_active(
            "com.android.permissioncontroller.permission.ui.GrantPermissionsActivity"
        ) is True

    def test_detects_permission_elements(self):
        strategy = PermissionPopupRecoveryStrategy()
        elements = [
            SemanticUIElement(id="p_title", role="heading", text="Allow AURA to send notifications?", bounds=(0, 0, 100, 50), center=(50, 25)),
            SemanticUIElement(id="p_deny", role="button", text="Don't allow", bounds=(0, 60, 50, 90), center=(25, 75)),
        ]
        assert strategy.is_permission_dialog_active("com.android.settings", elements) is True

    @patch("subprocess.run")
    def test_dismiss_permission_dialog(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        strategy = PermissionPopupRecoveryStrategy()
        res = strategy.dismiss_permission_dialog(target="mobile")
        assert res.status == HealingResultStatus.SUCCESS
        assert res.recovery_action == "keycode_back"


class TestBridgeRecovery:
    @patch("subprocess.run")
    def test_check_connection_online(self, mock_run):
        mock_run.return_value = MagicMock(
            stdout="List of devices attached\nemulator-5554\tdevice\n\n",
            returncode=0,
        )
        strategy = BridgeRecoveryStrategy("emulator-5554")
        assert strategy.check_connection() is True

    @patch("subprocess.run")
    def test_recover_connection_success(self, mock_run):
        mock_run.side_effect = [
            MagicMock(returncode=0),  # adb reconnect
            MagicMock(stdout="List of devices attached\nemulator-5554\tdevice\n", returncode=0),  # adb devices
        ]
        strategy = BridgeRecoveryStrategy("emulator-5554")
        res = strategy.recover_connection(max_wait_seconds=1.0)
        assert res.status == HealingResultStatus.SUCCESS
        assert res.strategy_type == HealingStrategyType.BRIDGE_RECONNECT


# =====================================================================
# 2. PILLAR 1: COORDINATOR UNIT TESTS
# =====================================================================

class TestSelfHealingCoordinator:
    def test_coordinator_executes_recovery_with_backoff(self):
        coordinator = SelfHealingCoordinator(
            max_attempts_per_step=3,
            base_backoff_s=0.01,
            backoff_multiplier=1.5,
        )
        mock_overlay = MagicMock()

        call_count = 0
        def dummy_recovery():
            nonlocal call_count
            call_count += 1
            return HealingResult(
                status=HealingResultStatus.SUCCESS,
                strategy_type=HealingStrategyType.APP_CRASH,
                attempts=1,
                message="Relaunched app",
            )

        res = coordinator.execute_healing_cycle(
            strategy_type=HealingStrategyType.APP_CRASH,
            step_index=0,
            recovery_fn=dummy_recovery,
            overlay=mock_overlay,
            target="mobile",
        )
        assert res.status == HealingResultStatus.SUCCESS
        assert call_count == 1
        assert len(coordinator.history) == 1
        assert (mock_overlay.set_color_mode.called or mock_overlay.set_palette_amber.called)
        assert mock_overlay.set_dimmed.called

    def test_coordinator_circuit_breaker_exhausts_budget(self):
        coordinator = SelfHealingCoordinator(
            max_attempts_per_step=2,
            base_backoff_s=0.01,
        )
        def fail_recovery():
            return HealingResult(
                status=HealingResultStatus.UNRECOVERABLE,
                strategy_type=HealingStrategyType.APP_CRASH,
                attempts=1,
                message="Failed",
            )

        # Attempt 1
        coordinator.execute_healing_cycle(HealingStrategyType.APP_CRASH, 0, fail_recovery)
        # Attempt 2
        coordinator.execute_healing_cycle(HealingStrategyType.APP_CRASH, 0, fail_recovery)
        # Attempt 3 -> Should be blocked by budget
        res3 = coordinator.execute_healing_cycle(HealingStrategyType.APP_CRASH, 0, fail_recovery)
        assert res3.status == HealingResultStatus.RETRY_EXHAUSTED


# =====================================================================
# 3. PILLAR 2: WORKFLOW JOURNAL & LIFECYCLE TESTS
# =====================================================================

class TestWorkflowJournal:
    def test_atomic_save_and_load_snapshot(self, temp_dir):
        journal = WorkflowJournal(journal_dir=temp_dir)
        snap = WorkflowSnapshot(
            workflow_id="wf_test_01",
            name="Calendar to Notes Handoff",
            goal="Extract event and save to notes",
            status="RUNNING",
            current_step_index=1,
            completed_steps=[0],
            total_steps=3,
            target="mobile",
            working_memory_payloads={"event": {"title": "Meeting", "time": "15:00"}},
            working_memory_variables={"user": "Hoan Thien"},
        )
        path = journal.save_snapshot(snap)
        assert os.path.exists(path)

        loaded = journal.load_snapshot("wf_test_01")
        assert loaded is not None
        assert loaded.workflow_id == "wf_test_01"
        assert loaded.current_step_index == 1
        assert loaded.completed_steps == [0]
        assert loaded.working_memory_payloads["event"]["title"] == "Meeting"
        assert loaded.working_memory_variables["user"] == "Hoan Thien"

    def test_list_and_delete_snapshots(self, temp_dir):
        journal = WorkflowJournal(journal_dir=temp_dir)
        snap1 = WorkflowSnapshot(workflow_id="wf_01", name="Task 1", goal="Goal 1", status="COMPLETED", current_step_index=2, total_steps=2)
        snap2 = WorkflowSnapshot(workflow_id="wf_02", name="Task 2", goal="Goal 2", status="RUNNING", current_step_index=1, total_steps=3)

        journal.save_snapshot(snap1)
        journal.save_snapshot(snap2)

        snapshots = journal.list_snapshots()
        assert len(snapshots) == 2
        ids = [s.workflow_id for s in snapshots]
        assert "wf_01" in ids
        assert "wf_02" in ids

        deleted = journal.delete_snapshot("wf_01")
        assert deleted is True
        assert journal.load_snapshot("wf_01") is None
        assert len(journal.list_snapshots()) == 1


class TestWorkflowLifecycleManager:
    def test_pause_and_hibernate_workflow(self, temp_dir):
        journal = WorkflowJournal(journal_dir=temp_dir)
        mgr = WorkflowLifecycleManager(journal=journal)
        snap = WorkflowSnapshot(workflow_id="wf_pause_01", name="Long Task", goal="Data sync", status="RUNNING", current_step_index=2, total_steps=5)

        paused = mgr.pause_workflow(snap)
        assert paused.status == "PAUSED"
        assert journal.load_snapshot("wf_pause_01").status == "PAUSED"

        hibernated = mgr.hibernate_workflow(snap)
        assert hibernated.status == "HIBERNATED"
        assert journal.load_snapshot("wf_pause_01").status == "HIBERNATED"

    def test_resume_workflow_rehydrates_memory_and_step_pointer(self, temp_dir):
        journal = WorkflowJournal(journal_dir=temp_dir)
        mgr = WorkflowLifecycleManager(journal=journal)

        snap = WorkflowSnapshot(
            workflow_id="wf_resume_01",
            name="Handoff Sync",
            goal="Sync event",
            status="PAUSED",
            current_step_index=1,
            completed_steps=[0, 1],  # Step 1 was completed
            total_steps=3,
            target="mobile",
            working_memory_payloads={"calendar": {"title": "Design Review", "auth_token": "secret"}},
            working_memory_variables={"code": "1234"},
        )
        journal.save_snapshot(snap)

        wm = WorkingMemoryBuffer()
        mock_overlay = MagicMock()

        resumed_snap, resume_step = mgr.resume_workflow(
            workflow_id="wf_resume_01",
            working_memory=wm,
            overlay=mock_overlay,
        )

        assert resumed_snap is not None
        assert resumed_snap.status == "RUNNING"
        # Since step 1 was already in completed_steps, resume starts at step 2
        assert resume_step == 2

        # Assert memory re-hydration
        assert wm.has_payload("calendar") is True
        assert wm.get_payload_entry("calendar").data["title"] == "Design Review"
        assert wm.get_variable("code") == "1234"
        assert mock_overlay.set_dimmed.called


# =====================================================================
# 4. INTEGRATION: HANDOFF WITH SELF-HEALING & JOURNALING
# =====================================================================

class TestHandoffSelfHealingIntegration:
    def test_handoff_workflow_auto_heals_step_failure(self, temp_dir):
        journal = WorkflowJournal(journal_dir=temp_dir)
        wm = WorkingMemoryBuffer()
        wm.set_payload("event", {"title": "AURA Release"}, source_app="Browser", source_target="desktop")

        self_healing = SelfHealingCoordinator(
            max_attempts_per_step=2,
            base_backoff_s=0.01,
        )
        # Mock app crash recovery strategy to succeed
        self_healing.app_crash_strategy.recover = MagicMock(return_value=HealingResult(
            status=HealingResultStatus.SUCCESS,
            strategy_type=HealingStrategyType.APP_CRASH,
            attempts=1,
            message="Relaunched Settings app",
        ))

        coordinator = HandoffCoordinator(
            working_memory=wm,
            settle_timeout_ms=10,
            journal=journal,
            self_healing_coordinator=self_healing,
        )

        workflow = CrossDeviceWorkflow(
            workflow_id="wf_self_healing_01",
            goal="Test self-healing on step crash",
            steps=[
                CrossDeviceWorkflowStep(stage=HandoffStage.EXTRACT, target="desktop", action_type="extract_payload", payload_key="event", timeout_ms=10),
                CrossDeviceWorkflowStep(stage=HandoffStage.SWITCH_TARGET, target="mobile", action_type="switch_target", payload_key="event", timeout_ms=10),
                CrossDeviceWorkflowStep(stage=HandoffStage.POPULATE, target="mobile", action_type="type", app_identity="com.android.settings", input_value="{event.title}", timeout_ms=10),
            ],
            extracted_payload_key="event",
        )

        step2_attempts = 0
        def step_callback(step: CrossDeviceWorkflowStep) -> bool:
            nonlocal step2_attempts
            if step.action_type == "type":
                step2_attempts += 1
                if step2_attempts == 1:
                    # Simulate failure on first attempt
                    return False
                return True
            return True

        success = coordinator.execute_workflow(workflow, step_callback)
        assert success is True
        assert workflow.status == HandoffState.COMPLETED
        assert step2_attempts == 2  # Proves self-healing triggered retry and succeeded
        assert self_healing.app_crash_strategy.recover.called

        # Assert final journal snapshot was recorded
        snap = journal.load_snapshot("wf_self_healing_01")
        assert snap is not None
        assert snap.status == "COMPLETED"
        assert snap.current_step_index == 3
