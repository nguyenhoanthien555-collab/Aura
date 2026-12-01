"""
Unit and Integration Tests for Phase 7:
Autonomous Self-Evaluation, Policy Distillation & Long-Running Overnight Workflows.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from unittest.mock import MagicMock, patch

import pytest

from agent.cognitive.checkpoint_manager import CheckpointManager, CheckpointState, EnvironmentManager
from agent.cognitive.critic_node import CriticNode
from agent.cognitive.distillation import DistilledSkill, DistilledStep, PolicyDistillationEngine
from agent.cognitive.evaluator import TrajectoryEvaluation, TrajectoryEvaluator
from agent.cognitive.orchestrator import CognitiveLoopOrchestrator, CognitiveLoopResult
from agent.cognitive.overnight_runner import OvernightTask, OvernightTaskRunner
from agent.cognitive.planner_node import PlannerNode
from agent.cognitive.semantic_encoder import SemanticStateEncoder
from agent.cognitive.stagnation_detector import SemanticStagnationDetector
from agent.cognitive.working_memory import WorkingMemoryBuffer
from agent.memory.models import ActionStep, ActionTrajectory, SemanticUIElement, SemanticUIState, TrajectoryStep
from agent.memory.trajectory_logger import TrajectoryLogger
from agent.memory.ui_memory_store import UIMemoryStore


@pytest.fixture
def temp_dir():
    d = tempfile.mkdtemp(prefix="aura_phase7_test_")
    yield d
    shutil.rmtree(d, ignore_errors=True)


# =====================================================================
# 1. PILLAR 1: AUTONOMOUS SELF-EVALUATION TESTS
# =====================================================================

class TestAutonomousSelfEvaluation:
    def test_evaluator_empty_trajectory(self):
        evaluator = TrajectoryEvaluator()
        empty_traj = ActionTrajectory(trajectory_id="empty_1", goal="Search Display", target="mobile", steps=[])

        evaluation = evaluator.evaluate_trajectory(empty_traj, goal="Search Display")
        assert evaluation.status == "FAILED"
        assert evaluation.confidence == 0.0
        assert evaluation.score == 0.0
        assert evaluation.requires_retry is True

    def test_evaluator_verified_success(self):
        evaluator = TrajectoryEvaluator()
        state_before = SemanticUIState(
            target="mobile",
            app_identity="Settings",
            summary="Android Settings Home",
            elements=[
                SemanticUIElement(id="search_bar", role="text_field", text="Search settings", bounds=(100, 100, 900, 200), center=(500, 150), is_interactive=True)
            ],
            dense_hash="hash_home",
        )
        state_after = SemanticUIState(
            target="mobile",
            app_identity="Settings",
            summary="Display settings screen with brightness and dark theme",
            elements=[
                SemanticUIElement(id="disp_hdr", role="heading", text="Display", bounds=(50, 50, 500, 120), center=(275, 85), is_interactive=False),
                SemanticUIElement(id="dark_theme", role="toggle", text="Dark theme", bounds=(50, 150, 950, 250), center=(500, 200), is_interactive=True, is_checked=True),
            ],
            dense_hash="hash_display",
        )
        step = TrajectoryStep(
            step_id="step_0",
            state_before=state_before,
            action=ActionStep(action_type="type", target_text="Search settings", input_value="Display"),
            state_after=state_after,
            outcome="SUCCESS",
            reward=1.0,
            notes="Found Display screen",
        )
        traj = ActionTrajectory(
            trajectory_id="traj_disp",
            goal="Search Display settings",
            target="mobile",
            steps=[step],
            total_reward=1.0,
            status="COMPLETED",
        )

        evaluation = evaluator.evaluate_trajectory(traj, goal="Search Display settings", final_state=state_after)
        assert evaluation.status == "VERIFIED_SUCCESS"
        assert evaluation.confidence >= 0.70
        assert evaluation.score >= 0.70
        assert evaluation.requires_retry is False
        assert evaluation.recommended_action == "accept"
        assert "display" in evaluation.evidence["matched_words"]

    def test_evaluator_detects_crash_popup(self):
        evaluator = TrajectoryEvaluator()
        state_before = SemanticUIState(target="mobile", app_identity="Settings", summary="Settings", dense_hash="h1")
        crash_state = SemanticUIState(
            target="mobile",
            app_identity="Android System",
            summary="System Crash Dialog",
            elements=[
                SemanticUIElement(id="err", role="label", text="Settings keeps stopping", bounds=(100, 100, 900, 500), center=(500, 300)),
                SemanticUIElement(id="close", role="button", text="Close app", bounds=(600, 600, 900, 700), center=(750, 650), is_interactive=True),
            ],
            dense_hash="h_crash",
        )
        step = TrajectoryStep(
            step_id="step_crash",
            state_before=state_before,
            action=ActionStep(action_type="click", target_text="Open Settings"),
            state_after=crash_state,
            outcome="FAILED",
            reward=-1.0,
        )
        traj = ActionTrajectory(trajectory_id="crash_traj", goal="Open Settings", target="mobile", steps=[step], total_reward=-1.0)

        evaluation = evaluator.evaluate_trajectory(traj, goal="Open Settings", final_state=crash_state)
        assert evaluation.status == "FAILED"
        assert evaluation.requires_retry is True
        assert evaluation.recommended_action == "rollback"
        assert "keeps stopping" in evaluation.critique

    def test_critic_node_trajectory_evaluation_integration(self):
        critic = CriticNode()
        state_before = SemanticUIState(target="mobile", app_identity="Settings", summary="Settings", dense_hash="h1")
        state_after = SemanticUIState(
            target="mobile",
            app_identity="Settings",
            summary="Battery 100% Charged",
            elements=[
                SemanticUIElement(id="bat", role="heading", text="Battery", bounds=(50, 50, 400, 120), center=(225, 85)),
                SemanticUIElement(id="pct", role="label", text="100% - Fully Charged", bounds=(50, 130, 600, 200), center=(325, 165)),
            ],
            dense_hash="h_bat",
        )
        step = TrajectoryStep(
            step_id="step_bat",
            state_before=state_before,
            action=ActionStep(action_type="click", target_text="Battery"),
            state_after=state_after,
            outcome="SUCCESS",
            reward=1.0,
        )
        traj = ActionTrajectory(
            trajectory_id="bat_traj",
            goal="Check Battery level",
            target="mobile",
            steps=[step],
            total_reward=1.0,
            status="COMPLETED",
        )

        evaluation = critic.evaluate_trajectory(trajectory=traj, goal="Check Battery level", final_state=state_after)
        assert evaluation.status == "VERIFIED_SUCCESS"
        assert evaluation.confidence >= 0.70
        assert evaluation.requires_retry is False


# =====================================================================
# 2. PILLAR 2: POLICY DISTILLATION TESTS
# =====================================================================

class TestPolicyDistillation:
    def test_distill_and_save_skill(self, temp_dir):
        storage_file = os.path.join(temp_dir, "skills.json")
        distiller = PolicyDistillationEngine(storage_file=storage_file)

        state_before = SemanticUIState(target="mobile", app_identity="Settings", summary="Home", dense_hash="h1")
        state_mid = SemanticUIState(target="mobile", app_identity="Settings", summary="Search", dense_hash="h2")
        state_final = SemanticUIState(target="mobile", app_identity="Settings", summary="Display", dense_hash="h3")

        step1 = TrajectoryStep(
            step_id="step_0",
            state_before=state_before,
            action=ActionStep(
                action_type="compound",
                target_text="Search settings",
                input_value="Display",
                sub_actions=[
                    ActionStep(action_type="click", target_text="Search settings", coordinates=(540, 595)),
                    ActionStep(action_type="type", target_text="Search settings", input_value="Display"),
                ],
            ),
            state_after=state_mid,
            outcome="IN_PROGRESS",
            reward=0.5,
        )
        step2 = TrajectoryStep(
            step_id="step_1",
            state_before=state_mid,
            action=ActionStep(action_type="click", target_text="Display settings item", coordinates=(540, 420)),
            state_after=state_final,
            outcome="SUCCESS",
            reward=1.0,
        )
        traj = ActionTrajectory(
            trajectory_id="traj_search_display",
            goal="Search Display settings",
            target="mobile",
            steps=[step1, step2],
            total_reward=1.5,
            status="COMPLETED",
        )

        # Distill with parameterization: "Display" -> "query"
        skill = distiller.distill_trajectory(
            trajectory=traj,
            skill_name="android_settings_search",
            variable_mappings={"Display": "query"},
            goal_patterns=[r"(?i)search\s+(?P<query>.+)\s+settings"],
        )

        assert skill is not None
        assert skill.name == "android_settings_search"
        assert len(skill.steps) == 2
        # Verify parameterization
        assert skill.steps[0].sub_actions[1].input_value_pattern == "{query}"
        assert "query" in skill.required_variables

        # Verify disk persistence
        reloaded_distiller = PolicyDistillationEngine(storage_file=storage_file)
        skills = reloaded_distiller.list_skills()
        assert len(skills) == 1
        assert skills[0].name == "android_settings_search"

    def test_match_and_instantiate_skill(self, temp_dir):
        storage_file = os.path.join(temp_dir, "skills.json")
        distiller = PolicyDistillationEngine(storage_file=storage_file)

        distilled_step = DistilledStep(
            action_type="compound",
            target_text_pattern="Search settings",
            input_value_pattern="{query}",
            sub_actions=[
                DistilledStep(action_type="click", target_text_pattern="Search settings", coordinates=(540, 595)),
                DistilledStep(action_type="type", input_value_pattern="{query}"),
            ],
        )
        skill = DistilledSkill(
            skill_id="skill_search_settings",
            name="settings_search_skill",
            description="Searches any setting on Android",
            target="mobile",
            goal_patterns=[r"(?i)search\s+(?P<query>.+)\s+settings", r"(?i)find\s+(?P<query>.+)\s+settings"],
            required_variables=["query"],
            steps=[distilled_step],
        )
        distiller.save_skill(skill)

        # Test match
        match = distiller.match_skill("Search Battery settings")
        assert match is not None
        matched_skill, extracted_vars = match
        assert matched_skill.name == "settings_search_skill"
        assert extracted_vars["query"] == "Battery"

        # Test instantiation
        concrete_steps = distiller.instantiate_skill(matched_skill, extracted_vars)
        assert len(concrete_steps) == 1
        assert concrete_steps[0].input_value == "Battery"
        assert concrete_steps[0].sub_actions[1].input_value == "Battery"


# =====================================================================
# 3. PILLAR 3: STATE CHECKPOINTING & ENVIRONMENT RESILIENCY
# =====================================================================

class TestCheckpointingAndEnvironment:
    def test_atomic_checkpoint_lifecycle(self, temp_dir):
        cp_dir = os.path.join(temp_dir, "checkpoints")
        manager = CheckpointManager(checkpoint_dir=cp_dir)

        state = CheckpointState(
            run_id="run_overnight_01",
            goal="Scrape 100 items from Settings",
            target="mobile",
            step_index=14,
            working_memory_vars={"items_scraped": 14, "last_id": "item_14"},
            trajectory_id="traj_01",
        )

        # 1. Save
        path = manager.save_checkpoint(state)
        assert os.path.exists(path)

        # 2. Load
        loaded = manager.load_checkpoint("run_overnight_01")
        assert loaded is not None
        assert loaded.run_id == "run_overnight_01"
        assert loaded.step_index == 14
        assert loaded.working_memory_vars["items_scraped"] == 14

        # 3. List
        all_active = manager.list_active_checkpoints()
        assert len(all_active) == 1
        assert all_active[0].run_id == "run_overnight_01"

        # 4. Delete
        deleted = manager.delete_checkpoint("run_overnight_01")
        assert deleted is True
        assert manager.load_checkpoint("run_overnight_01") is None

    def test_environment_manager_checks(self):
        env = EnvironmentManager(adb_device="127.0.0.1:5555")

        with patch("subprocess.run") as mock_run:
            # Simulate ADB connected and display on
            mock_run.side_effect = [
                MagicMock(stdout="List of devices attached\n127.0.0.1:5555\tdevice\n"),
                MagicMock(stdout="Display Power: state=ON\nmHoldingDisplaySuspendBlocker=true\n"),
            ]
            status = env.check_mobile_environment()
            assert status["is_ready"] is True
            assert status["adb_connected"] is True
            assert status["is_screen_on"] is True

        with patch("subprocess.run") as mock_run:
            # Simulate ADB disconnected
            mock_run.return_value = MagicMock(stdout="List of devices attached\n\n")
            status = env.check_mobile_environment()
            assert status["is_ready"] is False
            assert status["adb_connected"] is False


# =====================================================================
# 4. PILLAR 3: OVERNIGHT TASK RUNNER INTEGRATION
# =====================================================================

class TestOvernightTaskRunner:
    def test_overnight_task_queue_and_execution(self, temp_dir):
        queue_file = os.path.join(temp_dir, "task_queue.json")
        cp_dir = os.path.join(temp_dir, "checkpoints")
        skills_file = os.path.join(temp_dir, "skills.json")
        traj_dir = os.path.join(temp_dir, "trajectories")

        traj_logger = TrajectoryLogger(storage_dir=traj_dir)
        checkpoint_manager = CheckpointManager(checkpoint_dir=cp_dir)
        distillation_engine = PolicyDistillationEngine(storage_file=skills_file)
        evaluator = TrajectoryEvaluator()

        orchestrator = CognitiveLoopOrchestrator(
            trajectory_logger=traj_logger,
            max_steps=3,
        )

        runner = OvernightTaskRunner(
            orchestrator=orchestrator,
            checkpoint_manager=checkpoint_manager,
            distillation_engine=distillation_engine,
            evaluator=evaluator,
            queue_file=queue_file,
        )

        task1 = OvernightTask(
            task_id="task_night_01",
            goal="Search Display settings",
            target="mobile",
            priority=10,
            variables={"query": "Display"},
        )
        runner.enqueue_task(task1)

        # Mock dynamic observation & execution
        step_counter = [0]

        def mock_obs():
            if step_counter[0] == 0:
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
                        "id": "disp_hdr",
                        "role": "heading",
                        "class_name": "TextView",
                        "text": "Display",
                        "bounds": [50, 50, 500, 120],
                    },
                    {
                        "id": "res_display",
                        "role": "button",
                        "class_name": "TextView",
                        "text": "Display settings",
                        "clickable": True,
                        "bounds": [100, 200, 900, 300],
                    }
                ]
            return nodes, "com.android.settings", (0, 0, 1000, 1000)

        def mock_exec(action):
            step_counter[0] += 1
            return True

        with patch.object(runner.env_manager, "ensure_environment_ready", return_value=True):
            summary = runner.run_overnight_batch(
                max_duration_seconds=10.0,
                silent_mode=True,
                observe_funcs={"mobile": mock_obs},
                execute_funcs={"mobile": mock_exec},
            )

        assert summary["completed_tasks"] >= 1
        assert summary["failed_tasks"] == 0

        # Verify queue was updated on disk
        reloaded_tasks = runner.load_queue()
        completed_task = next(t for t in reloaded_tasks if t.task_id == "task_night_01")
        assert completed_task.status == "COMPLETED"
        assert completed_task.evaluation is not None
        assert completed_task.evaluation["status"] == "VERIFIED_SUCCESS"

        # Verify policy distillation was automatically triggered
        skills = distillation_engine.list_skills()
        assert len(skills) >= 1
        assert any("task_night_01" in s.name for s in skills)
