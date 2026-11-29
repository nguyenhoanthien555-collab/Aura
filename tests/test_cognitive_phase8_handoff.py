"""
Unit and Integration Tests for Phase 8:
Long-Horizon Multi-App Workflows, Rich Structured Payloads,
Recursive Privacy Masking, and Web-to-Mobile Handoff Pipeline.
"""

from __future__ import annotations

import time
from unittest.mock import MagicMock, call

import pytest

from agent.cognitive.handoff_pipeline import (
    CrossDeviceWorkflow,
    CrossDeviceWorkflowStep,
    HandoffCoordinator,
    HandoffStage,
    HandoffState,
)
from agent.cognitive.planner_node import PlannerNode
from agent.cognitive.working_memory import (
    StructuredPayload,
    WorkingMemoryBuffer,
    deep_mask_sensitive_data,
)
from agent.memory.models import ActionStep, SemanticUIElement, SemanticUIState


@pytest.fixture
def working_memory() -> WorkingMemoryBuffer:
    return WorkingMemoryBuffer()


# =====================================================================
# 1. PILLAR 1: WORKING MEMORY BUFFER & RECURSIVE DEEP MASKING TESTS
# =====================================================================

class TestWorkingMemoryBufferPayloads:
    def test_store_and_retrieve_payload(self, working_memory: WorkingMemoryBuffer):
        event_data = {
            "title": "AURA Engineering Sync",
            "time": "15:30",
            "location": "Room 402",
            "attendees": ["Hoan Thien", "Antigravity", "Argon"],
        }
        working_memory.set_payload(
            key="calendar_event",
            data=event_data,
            source_app="Chrome",
            source_target="desktop",
            source_step=1,
            confidence=0.99,
        )

        assert working_memory.has_payload("calendar_event") is True
        assert working_memory.has_payload("CALENDAR_EVENT") is True  # Case-insensitive
        assert working_memory.has_payload("nonexistent") is False

        retrieved = working_memory.get_payload("calendar_event")
        assert retrieved == event_data

        entry = working_memory.get_payload_entry("calendar_event")
        assert entry is not None
        assert entry.source_app == "Chrome"
        assert entry.source_target == "desktop"
        assert entry.source_step == 1
        assert entry.confidence == 0.99

    def test_list_payloads_with_deep_masking(self, working_memory: WorkingMemoryBuffer):
        """Verify strict privacy masking assertions per Argon Refinement 2."""
        sensitive_payload = {
            "title": "Banking Transfer Confirmation",
            "auth_token": "bearer_super_secret_token_12345",
            "otp_code": "849201",
            "pin": "1234",
            "user_phone": "0987654321",
            "account": {
                "number": "9988776655",
                "secret_key": "private_key_xyz",
            },
            "public_info": "Safe details",
        }
        working_memory.set_payload("bank_tx", sensitive_payload)

        # 1. Retrieve masked payloads for telemetry/logging
        masked = working_memory.list_payloads(mask_sensitive=True)["bank_tx"]
        assert masked["title"] == "Banking Transfer Confirmation"
        assert masked["public_info"] == "Safe details"
        assert masked["auth_token"] == "b***5"
        assert masked["otp_code"] == "8***1"
        assert masked["pin"] == "****"  # len <= 4 masked to ****
        assert masked["user_phone"] == "0***1"
        assert masked["account"]["secret_key"] == "p***z"

        # 2. Assert raw data remains unmutated
        raw = working_memory.get_payload("bank_tx")
        assert raw["auth_token"] == "bearer_super_secret_token_12345"
        assert raw["pin"] == "1234"

    def test_delete_and_clear_payloads(self, working_memory: WorkingMemoryBuffer):
        working_memory.set_payload("p1", {"data": 1})
        working_memory.set_payload("p2", {"data": 2})
        assert len(working_memory.list_payloads()) == 2

        assert working_memory.delete_payload("p1") is True
        assert working_memory.has_payload("p1") is False
        assert len(working_memory.list_payloads()) == 1

        working_memory.clear()
        assert len(working_memory.list_payloads()) == 0
        assert len(working_memory.list_variables()) == 0

    def test_dotted_variable_substitution(self, working_memory: WorkingMemoryBuffer):
        # 1. Scalar variables
        working_memory.set_variable("user", "Hoan Thien")

        # 2. Rich structured payload
        meeting = {
            "title": "Quantum Computing Review",
            "time": "10:00 AM",
            "location": "Virtual Meet",
            "details": {
                "room": "Room B",
                "code": "QM-2026",
            },
            "tags": ["AI", "Hardware"],
        }
        working_memory.set_payload("meeting", meeting)

        # Dotted template substitution
        template = (
            "Hi {user}, you have {meeting.title} at {meeting.time} in {meeting.details.room} "
            "(Tag: {meeting.tags.0}). Code: {meeting.details.code}."
        )
        substituted = working_memory.substitute_variables(template)
        assert substituted == (
            "Hi Hoan Thien, you have Quantum Computing Review at 10:00 AM in Room B "
            "(Tag: AI). Code: QM-2026."
        )

    def test_to_dict_serialization(self, working_memory: WorkingMemoryBuffer):
        working_memory.set_variable("auth_token", "secret12345")
        working_memory.set_payload("card", {"token": "tok_9988", "label": "Visa"})

        data_masked = working_memory.to_dict(mask_sensitive=True)
        assert data_masked["variables"]["auth_token"] == "s***5"
        assert data_masked["payloads"]["card"]["token"] == "t***8"
        assert data_masked["payloads"]["card"]["label"] == "Visa"


class TestDeepMaskSensitiveData:
    def test_deep_mask_varied_types(self):
        data = {
            "plain": "normal",
            "user_password": "my_password_xyz",
            "nested_list": [
                {"otp_pin": 9876},
                {"public": "yes"},
            ],
            "tuple_data": ({"secret": "abc"},),
        }
        res = deep_mask_sensitive_data(data)
        assert res["plain"] == "normal"
        assert res["user_password"] == "m***z"
        assert res["nested_list"][0]["otp_pin"] == "****"
        assert res["nested_list"][1]["public"] == "yes"
        assert res["tuple_data"][0]["secret"] == "****"


# =====================================================================
# 2. PILLAR 2: HANDOFF COORDINATOR & WORKFLOW TESTS
# =====================================================================

class TestHandoffCoordinator:
    def test_prepare_handoff_with_payload(self, working_memory: WorkingMemoryBuffer):
        coordinator = HandoffCoordinator(working_memory=working_memory)

        # Missing payload should fail
        assert coordinator.prepare_handoff("desktop", "mobile", payload_key="missing_data") is False
        assert coordinator.state == HandoffState.FAILED

        # Existing payload succeeds
        working_memory.set_payload("flight_info", {"flight": "VN123"})
        assert coordinator.prepare_handoff("desktop", "mobile", payload_key="flight_info") is True
        assert coordinator.state == HandoffState.SWITCHING_TARGET

    def test_target_switch_hud_transitions(self, working_memory: WorkingMemoryBuffer):
        mock_overlay = MagicMock()
        coordinator = HandoffCoordinator(working_memory=working_memory, overlay=mock_overlay)

        # Switch to Mobile: HUD should dim
        coordinator.execute_target_switch("mobile", settle_delay_ms=0)
        mock_overlay.set_dimmed.assert_called_with(True)

        # Switch to Desktop: HUD should return to full Cyber Purple
        coordinator.execute_target_switch("desktop", settle_delay_ms=0)
        mock_overlay.set_color_mode.assert_called_with("purple")
        mock_overlay.set_dimmed.assert_called_with(False)

    def test_target_switch_settle_delay_honored(self, working_memory: WorkingMemoryBuffer):
        """Argon Refinement 1: Verify settle delay is honored."""
        coordinator = HandoffCoordinator(working_memory=working_memory)
        t0 = time.perf_counter()
        coordinator.execute_target_switch("mobile", settle_delay_ms=60)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        assert elapsed_ms >= 50

    def test_populate_template_strict_mode(self, working_memory: WorkingMemoryBuffer):
        coordinator = HandoffCoordinator(working_memory=working_memory)
        working_memory.set_payload("note", {"title": "Call Bob"})

        res = coordinator.populate_template("Task: {note.title}")
        assert res == "Task: Call Bob"

        with pytest.raises(ValueError, match="unresolved variables"):
            coordinator.populate_template("Task: {note.missing}", strict=True)

    def test_complete_workflow_hud_states(self, working_memory: WorkingMemoryBuffer):
        mock_overlay = MagicMock()
        coordinator = HandoffCoordinator(working_memory=working_memory, overlay=mock_overlay)

        # Success -> Emerald
        coordinator.complete_workflow(success=True)
        assert coordinator.state == HandoffState.COMPLETED
        mock_overlay.set_color_mode.assert_called_with("emerald")
        mock_overlay.set_dimmed.assert_called_with(False)

        # Failure -> Amber
        coordinator.complete_workflow(success=False)
        assert coordinator.state == HandoffState.FAILED
        mock_overlay.set_color_mode.assert_called_with("amber")
        mock_overlay.set_dimmed.assert_called_with(False)

    def test_execute_workflow_full_lifecycle(self, working_memory: WorkingMemoryBuffer):
        mock_overlay = MagicMock()
        coordinator = HandoffCoordinator(working_memory=working_memory, overlay=mock_overlay)

        # Pre-seed extracted payload
        working_memory.set_payload("reminder", {"title": "Dentist Appointment", "time": "14:00"})

        steps = [
            CrossDeviceWorkflowStep(stage=HandoffStage.EXTRACT, target="desktop", action_type="extract_payload", payload_key="reminder"),
            CrossDeviceWorkflowStep(stage=HandoffStage.SWITCH_TARGET, target="mobile", action_type="switch_target", payload_key="reminder", timeout_ms=0),
            CrossDeviceWorkflowStep(stage=HandoffStage.POPULATE, target="mobile", action_type="type", target_text="Title", input_value="{reminder.title}"),
            CrossDeviceWorkflowStep(stage=HandoffStage.VERIFY, target="mobile", action_type="verify", target_text="Dentist Appointment"),
        ]

        workflow = CrossDeviceWorkflow(
            workflow_id="wf_dentist_01",
            goal="Extract dentist reminder from web and schedule on mobile calendar",
            steps=steps,
            extracted_payload_key="reminder",
        )

        executed_actions: list[str] = []

        def execute_step(step: CrossDeviceWorkflowStep) -> bool:
            executed_actions.append(f"{step.target}:{step.action_type}:{step.input_value or step.target_text}")
            return True

        success = coordinator.execute_workflow(workflow, execute_step_fn=execute_step, overlay=mock_overlay)
        assert success is True
        assert workflow.status == HandoffState.COMPLETED
        assert coordinator.state == HandoffState.COMPLETED

        # Check all steps executed in order with populated variable
        assert executed_actions == [
            "desktop:extract_payload:None",
            "mobile:switch_target:None",
            "mobile:type:Dentist Appointment",
            "mobile:verify:Dentist Appointment",
        ]
        # HUD transitioned to Emerald Green
        mock_overlay.set_color_mode.assert_called_with("emerald")


# =====================================================================
# 3. PLANNER NODE CROSS-DEVICE MULTI-APP WORKFLOW INTEGRATION
# =====================================================================

class TestPlannerNodePhase8Handoff:
    def test_planner_switches_target_to_mobile_when_payload_ready(self, working_memory: WorkingMemoryBuffer):
        planner = PlannerNode()
        working_memory.set_payload("event", {"title": "Doctor Visit", "date": "Tomorrow"})

        desktop_state = SemanticUIState(
            target="desktop",
            app_identity="Chrome",
            summary="Browser window with conference details extracted.",
            elements=[
                SemanticUIElement(id="doc", role="document", text="Web Page", bounds=(0, 0, 1000, 1000), center=(500, 500), is_interactive=True)
            ],
        )

        decision = planner.plan(
            goal="Extract conference details from browser on desktop, then schedule reminder on Android Calendar",
            current_state=desktop_state,
            working_memory=working_memory,
        )

        assert decision.action.action_type == "switch_target"
        assert decision.action.target_text == "mobile"
        assert "Switching execution context to Mobile Companion" in decision.thought

    def test_planner_populates_companion_on_mobile_from_payload(self, working_memory: WorkingMemoryBuffer):
        planner = PlannerNode()
        working_memory.set_payload("event", {"title": "Quarterly Review", "time": "09:00"})

        mobile_state = SemanticUIState(
            target="mobile",
            app_identity="Calendar",
            summary="Android Calendar: Create New Event screen",
            elements=[
                SemanticUIElement(id="title_box", role="text_field", text="Add title", bounds=(100, 200, 900, 300), center=(500, 250), is_interactive=True)
            ],
        )

        decision = planner.plan(
            goal="Schedule quarterly review event on mobile calendar",
            current_state=mobile_state,
            working_memory=working_memory,
        )

        assert decision.action.action_type == "type"
        assert decision.action.target_id == "title_box"
        assert decision.action.input_value == "Quarterly Review"
        assert "Populating companion form field" in decision.thought
