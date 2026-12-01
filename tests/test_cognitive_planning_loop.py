"""
Test suite for Phase 6B: The Cognitive Planning Loop (PlannerNode, CriticNode,
SemanticStagnationDetector, and CognitiveLoopOrchestrator).
"""

import json
import shutil
import tempfile
import pytest

from agent.cognitive.critic_node import CriticNode, EvaluationResult
from agent.cognitive.orchestrator import CognitiveLoopOrchestrator, CognitiveLoopResult
from agent.cognitive.planner_node import PlanDecision, PlannerNode
from agent.cognitive.semantic_encoder import SemanticStateEncoder
from agent.cognitive.stagnation_detector import (
    SemanticStagnationDetector,
    StagnationReport,
)
from agent.memory.models import (
    ActionStep,
    ActionTrajectory,
    SemanticUIElement,
    SemanticUIState,
    TrajectoryStep,
)
from agent.memory.trajectory_logger import TrajectoryLogger
from agent.memory.ui_memory_store import UIMemoryStore, UIStateMemoryEntry


@pytest.fixture
def temp_dir():
    d = tempfile.mkdtemp()
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def sample_settings_state():
    elements = [
        SemanticUIElement(
            id="search_box",
            role="text_field",
            text="Search settings",
            bounds=(50, 100, 950, 180),
            center=(500, 140),
            is_interactive=True,
        ),
        SemanticUIElement(
            id="btn_network",
            role="button",
            text="Network & internet",
            bounds=(50, 220, 950, 300),
            center=(500, 260),
            is_interactive=True,
        ),
        SemanticUIElement(
            id="btn_connected",
            role="button",
            text="Connected devices",
            bounds=(50, 320, 950, 400),
            center=(500, 360),
            is_interactive=True,
        ),
        SemanticUIElement(
            id="toggle_bluetooth",
            role="toggle",
            text="Bluetooth",
            bounds=(800, 330, 930, 390),
            center=(865, 360),
            is_interactive=True,
            is_checked=True,
        ),
        SemanticUIElement(
            id="btn_battery",
            role="button",
            text="Battery",
            bounds=(50, 420, 950, 500),
            center=(500, 460),
            is_interactive=True,
        ),
    ]
    return SemanticUIState(
        target="mobile",
        app_identity="com.android.settings",
        activity_or_window="SettingsHome",
        summary="Android Settings: Home with 5 interactive elements.",
        elements=elements,
        key_actions=["Tap 'Network & internet'", "Toggle 'Bluetooth' (currently ON)", "Tap 'Battery'"],
    )


# ==============================================================================
# 1. PlannerNode Tests
# ==============================================================================

class TestPlannerNode:

    def test_heuristic_plans_button_click_matching_goal(self, sample_settings_state):
        planner = PlannerNode()
        decision = planner.plan(
            goal="Check Battery consumption",
            current_state=sample_settings_state,
        )

        assert isinstance(decision, PlanDecision)
        assert decision.action.action_type == "click"
        assert decision.action.target_text == "Battery"
        assert decision.action.coordinates == (500, 460)
        assert decision.confidence >= 0.8
        assert not decision.is_goal_achieved

    def test_heuristic_plans_toggle_click(self, sample_settings_state):
        planner = PlannerNode()
        decision = planner.plan(
            goal="Turn off Bluetooth",
            current_state=sample_settings_state,
        )

        assert decision.action.action_type == "click"
        assert "Bluetooth" in str(decision.action.target_text)
        assert decision.action.coordinates == (865, 360)

    def test_recognizes_already_achieved_goal(self, sample_settings_state):
        # Sample state already has Bluetooth toggle is_checked=True
        planner = PlannerNode()
        decision = planner.plan(
            goal="Turn on Bluetooth",
            current_state=sample_settings_state,
        )

        assert decision.is_goal_achieved is True
        assert decision.action.action_type == "none"
        assert "already in the ON state" in decision.thought

    def test_prioritizes_high_confidence_episodic_memory(self, sample_settings_state):
        planner = PlannerNode(memory_confidence_threshold=0.85)

        # Episodic memory hint from a previous run
        rec_action = ActionStep(
            step_index=0,
            action_type="click",
            target_text="Connected devices",
            coordinates=(500, 360),
        )
        mem_entry = UIStateMemoryEntry(
            state_id="state_past_123",
            dense_hash=sample_settings_state.dense_hash,
            target="mobile",
            app_identity="com.android.settings",
            summary="Previous settings screen",
            raw_text="Settings",
            vector=[],
            successful_actions=[rec_action.to_dict()],
        )
        memory_hint = (rec_action, 0.95, mem_entry)

        decision = planner.plan(
            goal="Manage paired earphones",
            current_state=sample_settings_state,
            memory_hint=memory_hint,
        )

        assert decision.confidence == 0.95
        assert decision.action.target_text == "Connected devices"
        assert "episodic memory" in decision.thought.lower()

    def test_enforces_grounding_against_hallucinated_coordinates(self, sample_settings_state):
        # Mock LLM returning slightly offset or hallucinated coordinates for Battery
        def mock_llm_response(prompt: str) -> str:
            return json.dumps({
                "thought": "I should click Battery to inspect power usage.",
                "action": {
                    "action_type": "click",
                    "target_text": "Battery",
                    "coordinates": [520, 475],  # 20px off from real center (500, 460)
                    "tool_name": "android.tap",
                },
                "confidence": 0.9,
                "is_goal_achieved": False,
            })

        planner = PlannerNode(llm_callable=mock_llm_response)
        decision = planner.plan(
            goal="Inspect battery",
            current_state=sample_settings_state,
        )

        assert decision.action.target_text == "Battery"
        # Grounding snaps to exact element center (500, 460)
        assert decision.action.coordinates == (500, 460)
        assert decision.grounding_adjusted is True


# ==============================================================================
# 2. CriticNode Tests
# ==============================================================================

class TestCriticNode:

    def test_evaluates_goal_achievement_on_toggle_state_change(self, sample_settings_state):
        critic = CriticNode()
        action = ActionStep(step_index=0, action_type="click", target_text="Bluetooth", coordinates=(865, 360))

        # State after: Bluetooth toggle is now is_checked=False
        state_after = SemanticUIState.from_dict(sample_settings_state.to_dict())
        for e in state_after.elements:
            if e.role == "toggle":
                e.is_checked = False
        state_after.dense_hash = "new_hash_after_off"

        res = critic.evaluate(
            goal="Turn off Bluetooth",
            state_before=sample_settings_state,
            action=action,
            state_after=state_after,
        )

        assert res.status == "SUCCESS"
        assert res.reward == 1.0
        assert res.is_terminal is True
        assert "Goal achieved" in res.critique

    def test_evaluates_search_goal_achievement(self, sample_settings_state):
        critic = CriticNode()
        action = ActionStep(step_index=0, action_type="type", target_text="Search settings", input_value="Display")

        # State after: shows Display search result
        state_after = SemanticUIState(
            target="mobile",
            app_identity="com.android.settings",
            activity_or_window="SearchResults",
            summary="Search results for Display",
            elements=[
                SemanticUIElement(id="res_1", role="list_item", text="Display settings", bounds=(50, 200, 950, 300), center=(500, 250)),
            ],
            dense_hash="hash_search_results",
        )

        res = critic.evaluate(
            goal="Find Display",
            state_before=sample_settings_state,
            action=action,
            state_after=state_after,
        )

        assert res.status == "SUCCESS"
        assert res.reward == 1.0
        assert res.is_terminal is True

    def test_evaluates_stagnant_action_with_zero_reward(self, sample_settings_state):
        critic = CriticNode()
        action = ActionStep(step_index=0, action_type="click", target_text="Battery")

        # State after has exact same dense_hash (unresponsive click)
        state_after = SemanticUIState.from_dict(sample_settings_state.to_dict())

        res = critic.evaluate(
            goal="Check Battery",
            state_before=sample_settings_state,
            action=action,
            state_after=state_after,
        )

        assert res.status == "STAGNANT"
        assert res.reward == 0.0
        assert res.is_terminal is False

    def test_evaluates_system_error_or_crash_as_failure(self, sample_settings_state):
        critic = CriticNode()
        action = ActionStep(step_index=0, action_type="click", target_text="Battery")

        state_after = SemanticUIState(
            target="mobile",
            app_identity="com.android.settings",
            summary="Crash Dialog",
            elements=[
                SemanticUIElement(id="err_1", role="label", text="Settings keeps stopping", bounds=(100, 800, 900, 900), center=(500, 850)),
                SemanticUIElement(id="btn_close", role="button", text="Close app", bounds=(600, 950, 850, 1050), center=(725, 1000)),
            ],
            dense_hash="hash_crash",
        )

        res = critic.evaluate(
            goal="Check Battery",
            state_before=sample_settings_state,
            action=action,
            state_after=state_after,
        )

        assert res.status == "FAILED"
        assert res.reward == -1.0
        assert res.is_terminal is True
        assert "System error or crash" in res.critique


# ==============================================================================
# 3. SemanticStagnationDetector Tests
# ==============================================================================

class TestSemanticStagnationDetector:

    def test_trips_on_consecutive_static_actions(self):
        detector = SemanticStagnationDetector(max_static_steps=2)

        s1 = SemanticUIState(dense_hash="hash_static_A")
        a1 = ActionStep(step_index=0, action_type="click")
        step1 = TrajectoryStep(state_before=s1, action=a1, state_after=s1)

        rep1 = detector.record_step(step1)
        assert rep1.is_stagnant is False

        # Second consecutive identical static step
        rep2 = detector.record_step(step1)
        assert rep2.is_stagnant is True
        assert rep2.stagnation_type == "STATIC_STATE"
        assert rep2.consecutive_static_count == 2
        assert rep2.recommended_recovery is not None

    def test_trips_on_period_2_oscillation(self):
        detector = SemanticStagnationDetector(oscillation_window=6)

        sA = SemanticUIState(dense_hash="hash_screen_A")
        sB = SemanticUIState(dense_hash="hash_screen_B")
        act = ActionStep(step_index=0, action_type="click")

        # Cycle: A -> B -> A -> B
        detector.record_step(TrajectoryStep(state_before=sA, action=act, state_after=sB))
        detector.record_step(TrajectoryStep(state_before=sB, action=act, state_after=sA))
        detector.record_step(TrajectoryStep(state_before=sA, action=act, state_after=sB))
        rep = detector.record_step(TrajectoryStep(state_before=sB, action=act, state_after=sA))

        assert rep.is_stagnant is True
        assert rep.stagnation_type == "OSCILLATION"
        assert rep.cycle_length == 2
        assert rep.recommended_recovery == "NAVIGATE_BACK"


# ==============================================================================
# 4. CognitiveLoopOrchestrator End-to-End Tests
# ==============================================================================

class TestCognitiveLoopOrchestrator:

    def test_runs_multi_step_goal_to_success(self, temp_dir, sample_settings_state):
        store_path = f"{temp_dir}/ui_memory.json"
        traj_dir = f"{temp_dir}/trajectories"

        ui_mem = UIMemoryStore(storage_file=store_path)
        traj_log = TrajectoryLogger(storage_dir=traj_dir)

        orchestrator = CognitiveLoopOrchestrator(
            ui_memory=ui_mem,
            trajectory_logger=traj_log,
            max_steps=5,
        )

        # Simulation:
        # Step 0: Screen is Home (sample_settings_state) -> Action is click "Battery"
        # Step 1: Screen changes to Battery details -> Goal verified
        sim_step = 0

        def mock_observe():
            nonlocal sim_step
            if sim_step == 0:
                return (sample_settings_state.to_dict(), "com.android.settings", (0, 0, 1080, 1920))
            else:
                battery_state = {
                    "app": "com.android.settings",
                    "activity": "BatteryUsageDetails",
                    "summary": "Battery settings: 84% - Normal consumption",
                    "nodes": [
                        {"id": "b_title", "class_name": "TextView", "text": "Battery", "bounds": [50, 100, 950, 200], "clickable": False},
                        {"id": "b_pct", "class_name": "TextView", "text": "84% Charged", "bounds": [50, 220, 950, 320], "clickable": False},
                    ],
                }
                return (battery_state, "com.android.settings", (0, 0, 1080, 1920))

        dispatched_actions = []

        def mock_execute(action: ActionStep) -> bool:
            nonlocal sim_step
            dispatched_actions.append(action)
            sim_step += 1
            return True

        result = orchestrator.run_goal(
            goal="Check Battery status",
            target="mobile",
            observe_func=mock_observe,
            execute_func=mock_execute,
        )

        assert result.status == "SUCCESS"
        assert len(dispatched_actions) >= 1
        assert dispatched_actions[0].target_text == "Battery"
        assert result.total_reward >= 1.0

        # Verify episodic memory was updated with the successful action
        assert len(ui_mem._entries_by_id) >= 1
        rec = ui_mem.get_successful_action(sample_settings_state)
        assert rec is not None
        assert rec[0].target_text == "Battery"
