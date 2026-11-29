"""
Unit and Integration Tests for Phase 6C:
Long-Horizon Workflows, Cross-Device Orchestration, WorkingMemoryBuffer,
Compound Actions, and Deep HITL Fallback.
"""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest

from agent.cognitive.critic_node import CriticNode
from agent.cognitive.orchestrator import CognitiveLoopOrchestrator, CognitiveLoopResult
from agent.cognitive.planner_node import PlannerNode
from agent.cognitive.semantic_encoder import SemanticStateEncoder
from agent.cognitive.stagnation_detector import SemanticStagnationDetector
from agent.cognitive.working_memory import WorkingMemoryBuffer
from agent.memory.models import ActionStep, SemanticUIElement, SemanticUIState
from agent.memory.trajectory_logger import TrajectoryLogger
from agent.memory.ui_memory_store import UIMemoryStore


@pytest.fixture
def working_memory() -> WorkingMemoryBuffer:
    return WorkingMemoryBuffer()


class TestWorkingMemoryBuffer:
    def test_store_get_masked_logging(self, working_memory: WorkingMemoryBuffer):
        working_memory.set_variable("otp_code", "849201", source_step=1)
        working_memory.set_variable("user_id", "admin_hoanthien", source_step=0)

        assert working_memory.get_variable("otp_code") == "849201"
        assert working_memory.get_variable("user_id") == "admin_hoanthien"
        assert working_memory.has_variable("otp_code") is True
        assert working_memory.has_variable("unknown") is False

        # Verify masked representation
        masked = working_memory.list_variables()
        assert masked["otp_code"] == "8***1"  # OTP is masked
        assert masked["user_id"] == "admin_hoanthien"  # normal variable is unmasked

    def test_substitute_variables(self, working_memory: WorkingMemoryBuffer):
        working_memory.set_variable("code", "992144")
        working_memory.set_variable("service", "AURA-Gate")

        input_str = "Your verification code for {service} is {code}."
        substituted = working_memory.substitute_variables(input_str)

        assert substituted == "Your verification code for AURA-Gate is 992144."

    def test_extract_and_store_otp(self, working_memory: WorkingMemoryBuffer):
        sms_text = "Your bank verification code is 482910. Do not share this with anyone."
        code = working_memory.extract_and_store_otp(sms_text, step_index=2)

        assert code == "482910"
        assert working_memory.get_variable("otp_code") == "482910"

    def test_delete_and_clear(self, working_memory: WorkingMemoryBuffer):
        working_memory.set_variable("temp", "value")
        assert working_memory.has_variable("temp") is True

        assert working_memory.delete_variable("temp") is True
        assert working_memory.has_variable("temp") is False

        working_memory.set_variable("v1", 1)
        working_memory.set_variable("v2", 2)
        working_memory.clear()
        assert len(working_memory.list_variables()) == 0


class TestCrossDevicePlanning:
    def test_planner_switches_target_to_mobile_for_otp(self, working_memory: WorkingMemoryBuffer):
        planner = PlannerNode()
        desktop_state = SemanticUIState(
            target="desktop",
            app_identity="Notepad",
            summary="Desktop: Notepad window with empty text area.",
            elements=[
                SemanticUIElement(id="doc", role="document", text="Notepad Document", bounds=(50, 50, 950, 950), center=(500, 500), is_interactive=True)
            ],
        )

        decision = planner.plan(
            goal="Read OTP from mobile and type into desktop Notepad",
            current_state=desktop_state,
            working_memory=working_memory,
        )

        assert decision.action.action_type == "switch_target"
        assert decision.action.target_text == "mobile"
        assert "Switching target to Mobile" in decision.thought

    def test_planner_switches_target_to_desktop_when_otp_ready(self, working_memory: WorkingMemoryBuffer):
        planner = PlannerNode()
        # Pre-seed OTP in working memory
        working_memory.set_variable("otp_code", "773901")

        mobile_state = SemanticUIState(
            target="mobile",
            app_identity="com.android.mms",
            summary="Mobile: SMS notification with OTP 773901.",
            elements=[
                SemanticUIElement(id="msg", role="label", text="Your code: 773901", bounds=(50, 50, 950, 200), center=(500, 125), is_interactive=False)
            ],
        )

        decision = planner.plan(
            goal="Read OTP from mobile and type into desktop Notepad",
            current_state=mobile_state,
            working_memory=working_memory,
        )

        assert decision.action.action_type == "switch_target"
        assert decision.action.target_text == "desktop"
        assert "Switching target to Desktop" in decision.thought

    def test_planner_types_otp_on_desktop(self, working_memory: WorkingMemoryBuffer):
        planner = PlannerNode()
        working_memory.set_variable("otp_code", "654321")

        desktop_state = SemanticUIState(
            target="desktop",
            app_identity="Notepad",
            summary="Desktop: Notepad window.",
            elements=[
                SemanticUIElement(id="txt_input", role="text_field", text="Enter Code", bounds=(100, 200, 400, 250), center=(250, 225), is_interactive=True)
            ],
        )

        decision = planner.plan(
            goal="Enter 2FA OTP code on desktop",
            current_state=desktop_state,
            working_memory=working_memory,
        )

        assert decision.action.action_type == "type"
        assert decision.action.input_value == "654321"
        assert "Injecting OTP" in decision.thought


class TestCompoundActions:
    def test_planner_generates_compound_action_for_search(self):
        planner = PlannerNode()
        screen_state = SemanticUIState(
            target="mobile",
            app_identity="com.android.settings",
            summary="Settings Home without direct Battery button.",
            elements=[
                SemanticUIElement(id="search_box", role="text_field", text="Search settings", bounds=(100, 50, 900, 150), center=(500, 100), is_interactive=True)
            ],
        )

        decision = planner.plan(
            goal="Search Display settings",
            current_state=screen_state,
        )

        assert decision.action.action_type == "compound"
        assert len(decision.action.sub_actions) == 2
        assert decision.action.sub_actions[0].action_type == "click"
        assert decision.action.sub_actions[0].coordinates == (500, 100)
        assert decision.action.sub_actions[1].action_type == "type"
        assert decision.action.sub_actions[1].input_value == "Display settings"

    def test_orchestrator_executes_compound_sub_actions_sequentially(self, tmp_path):
        encoder = SemanticStateEncoder("mobile")
        planner = PlannerNode()
        critic = CriticNode()
        stagnation = SemanticStagnationDetector()
        memory_store = UIMemoryStore(storage_file=tmp_path / "mem.json")
        logger_inst = TrajectoryLogger(storage_dir=tmp_path / "trajs")

        orchestrator = CognitiveLoopOrchestrator(
            encoder=encoder,
            planner=planner,
            critic=critic,
            stagnation_detector=stagnation,
            ui_memory=memory_store,
            trajectory_logger=logger_inst,
            max_steps=3,
        )

        executed_actions = []

        def mock_observe():
            # State 0: search box visible
            # State 1: results visible
            if not executed_actions:
                nodes = [{
                    "id": "search_box",
                    "role": "text_field",
                    "class_name": "EditText",
                    "text": "Search settings",
                    "clickable": True,
                    "editable": True,
                    "bounds": [100, 50, 900, 150],
                }]
            else:
                nodes = [
                    {
                        "id": "search_box",
                        "role": "text_field",
                        "class_name": "EditText",
                        "text": "Display",
                        "bounds": [100, 50, 900, 150],
                    },
                    {
                        "id": "res_display",
                        "role": "button",
                        "class_name": "TextView",
                        "text": "Display settings result",
                        "clickable": True,
                        "bounds": [100, 200, 900, 300],
                    }
                ]
            return (nodes, "com.android.settings", (0, 0, 1000, 1000))

        def mock_execute(act: ActionStep) -> bool:
            executed_actions.append(act)
            return True

        result = orchestrator.run_goal(
            goal="Search Display",
            target="mobile",
            observe_func=mock_observe,
            execute_func=mock_execute,
        )

        assert result.status == "SUCCESS"
        # Two sub-actions executed in the compound batch: click and type
        assert len(executed_actions) == 2
        assert executed_actions[0].action_type == "click"
        assert executed_actions[1].action_type == "type"
        assert executed_actions[1].input_value == "Display"


class TestDeepHITLFallback:
    def test_hitl_fallback_trips_amber_hud_on_stagnation(self, tmp_path):
        encoder = SemanticStateEncoder("desktop")
        planner = PlannerNode()
        critic = CriticNode()
        stagnation = SemanticStagnationDetector(max_static_steps=2)
        memory_store = UIMemoryStore(storage_file=tmp_path / "mem.json")
        logger_inst = TrajectoryLogger(storage_dir=tmp_path / "trajs")

        mock_overlay = MagicMock()
        hitl_called = []

        def mock_hitl(prompt: str, state: SemanticUIState) -> str:
            hitl_called.append(prompt)
            return "manual_done"

        orchestrator = CognitiveLoopOrchestrator(
            encoder=encoder,
            planner=planner,
            critic=critic,
            stagnation_detector=stagnation,
            ui_memory=memory_store,
            trajectory_logger=logger_inst,
            max_steps=5,
        )

        def mock_observe():
            # Static unyielding screen
            nodes = [{
                "id": "btn_blocked",
                "role": "button",
                "class_name": "Button",
                "text": "Unresponsive Button",
                "clickable": True,
                "bounds": [200, 200, 800, 400],
            }]
            return (nodes, "HangingApp", (0, 0, 1000, 1000))

        def mock_execute(act: ActionStep) -> bool:
            return True

        result = orchestrator.run_goal(
            goal="Click Unresponsive Button",
            target="desktop",
            observe_func=mock_observe,
            execute_func=mock_execute,
            hitl_callback=mock_hitl,
            overlay=mock_overlay,
        )

        # Verified HUD turned Amber on stagnation pause!
        mock_overlay.set_color_mode.assert_any_call("amber")
        # Verified HITL callback was invoked
        assert len(hitl_called) == 1
        assert "Semantic stagnation [STATIC_STATE] detected" in hitl_called[0]
        # Verified "manual_done" guidance resulted in SUCCESS with Emerald Green HUD
        assert result.status == "SUCCESS"
        mock_overlay.set_color_mode.assert_called_with("emerald")

    def test_hitl_guidance_abort_terminates_run(self, tmp_path):
        encoder = SemanticStateEncoder("desktop")
        planner = PlannerNode()
        critic = CriticNode()
        stagnation = SemanticStagnationDetector(max_static_steps=2)
        memory_store = UIMemoryStore(storage_file=tmp_path / "mem.json")
        logger_inst = TrajectoryLogger(storage_dir=tmp_path / "trajs")

        def mock_hitl(prompt: str, state: SemanticUIState) -> str:
            return "abort"

        orchestrator = CognitiveLoopOrchestrator(
            encoder=encoder,
            planner=planner,
            critic=critic,
            stagnation_detector=stagnation,
            ui_memory=memory_store,
            trajectory_logger=logger_inst,
            max_steps=5,
        )

        def mock_observe():
            nodes = [{
                "id": "btn",
                "role": "button",
                "class_name": "Button",
                "text": "Target Button",
                "clickable": True,
                "bounds": [200, 200, 800, 400],
            }]
            return (nodes, "StuckApp", (0, 0, 1000, 1000))

        result = orchestrator.run_goal(
            goal="Click Target Button",
            target="desktop",
            observe_func=mock_observe,
            execute_func=lambda act: True,
            hitl_callback=mock_hitl,
        )

        assert result.status == "USER_ABORTED"
        assert "aborted by user" in result.critique.lower()


class TestEndToEndCrossDeviceCognitiveWorkflow:
    def test_full_cross_device_handoff_simulation(self, tmp_path):
        """
        Full simulation of Argon Use-Case:
        1. Start on Desktop -> needs OTP -> switches to Mobile.
        2. Mobile displays SMS with OTP '849201' -> extracts into Working Memory -> switches to Desktop.
        3. Desktop inputs OTP '849201' into text field -> Critic marks SUCCESS!
        """
        encoder = SemanticStateEncoder()
        planner = PlannerNode()
        critic = CriticNode()
        stagnation = SemanticStagnationDetector()
        memory_store = UIMemoryStore(storage_file=tmp_path / "mem.json")
        logger_inst = TrajectoryLogger(storage_dir=tmp_path / "trajs")
        working_memory = WorkingMemoryBuffer()

        orchestrator = CognitiveLoopOrchestrator(
            encoder=encoder,
            planner=planner,
            critic=critic,
            stagnation_detector=stagnation,
            ui_memory=memory_store,
            trajectory_logger=logger_inst,
            working_memory=working_memory,
            max_steps=6,
        )

        # Target states
        desktop_typed_value = []
        current_active_target = "desktop"

        def desktop_observe():
            nodes = [{
                "id": "txt_otp",
                "role": "text_field",
                "class_name": "Edit",
                "text": "Enter OTP",
                "clickable": True,
                "editable": True,
                "bounds": [100, 100, 500, 200],
            }]
            return (nodes, "BankingDesktop", (0, 0, 1920, 1080))

        def mobile_observe():
            nodes = [{
                "id": "msg_otp",
                "role": "label",
                "class_name": "TextView",
                "text": "Your AURA 2FA OTP code is 849201.",
                "clickable": False,
                "bounds": [50, 100, 950, 300],
            }]
            return (nodes, "com.android.mms", (0, 0, 1080, 1920))

        def desktop_execute(act: ActionStep) -> bool:
            nonlocal current_active_target
            if act.action_type == "switch_target":
                current_active_target = act.target_text
                return True
            if act.action_type == "type":
                desktop_typed_value.append(act.input_value)
                return True
            return True

        def mobile_execute(act: ActionStep) -> bool:
            nonlocal current_active_target
            if act.action_type == "switch_target":
                current_active_target = act.target_text
                return True
            return True

        observe_funcs = {
            "desktop": desktop_observe,
            "mobile": mobile_observe,
        }
        execute_funcs = {
            "desktop": desktop_execute,
            "mobile": mobile_execute,
        }

        result = orchestrator.run_goal(
            goal="Read 2FA OTP code from mobile and type into desktop",
            target="desktop",
            observe_funcs=observe_funcs,
            execute_funcs=execute_funcs,
        )

        assert result.status == "SUCCESS"
        assert working_memory.get_variable("otp_code") == "849201"
        assert desktop_typed_value == ["849201"]
        assert result.total_reward >= 1.0
