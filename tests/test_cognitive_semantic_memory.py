"""
Test suite for Phase 6A: Semantic State Encoder, Trajectory Logger, and Vectorized UI Memory.
"""

import json
import os
import shutil
import tempfile
import pytest

from agent.cognitive.semantic_encoder import SemanticStateEncoder
from agent.memory.models import (
    ActionStep,
    ActionTrajectory,
    SemanticUIElement,
    SemanticUIState,
    TrajectoryStep,
)
from agent.memory.trajectory_logger import TrajectoryLogger
from agent.memory.ui_memory_store import UIMemoryStore
from memory.embeddings import HashingEmbeddingProvider


@pytest.fixture
def temp_dir():
    d = tempfile.mkdtemp()
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def verbose_android_tree():
    """Simulates a real-world verbose Android Accessibility Tree from Settings."""
    return {
        "package_name": "com.android.settings",
        "activity": "SubSettings",
        "nodes": {
            "root_0": {
                "class_name": "android.widget.FrameLayout",
                "clickable": False,
                "bounds": [0, 0, 1080, 2400],
            },
            "viewgroup_1": {
                "class_name": "android.view.ViewGroup",
                "clickable": False,
                "bounds": [0, 0, 1080, 2400],
            },
            "linear_title": {
                "class_name": "android.widget.LinearLayout",
                "clickable": False,
                "bounds": [48, 120, 1032, 260],
            },
            "title_text": {
                "class_name": "android.widget.TextView",
                "text": "Connected devices",
                "bounds": [60, 130, 800, 250],
                "clickable": False,
            },
            "search_box": {
                "class_name": "android.widget.EditText",
                "text": "Search settings",
                "bounds": [48, 300, 1032, 450],
                "clickable": True,
                "editable": True,
                "focused": False,
            },
            "bluetooth_container": {
                "class_name": "android.widget.LinearLayout",
                "bounds": [48, 500, 1032, 650],
                "clickable": True,
            },
            "bluetooth_label": {
                "class_name": "android.widget.TextView",
                "text": "Bluetooth",
                "bounds": [60, 520, 400, 630],
                "clickable": False,
            },
            "bluetooth_switch": {
                "class_name": "android.widget.Switch",
                "content_description": "Bluetooth toggle",
                "bounds": [850, 520, 1000, 630],
                "clickable": True,
                "checkable": True,
                "checked": True,
            },
            "pair_item": {
                "class_name": "android.widget.TextView",
                "text": "Pair new device",
                "bounds": [60, 700, 900, 820],
                "clickable": True,
            },
            "connection_pref": {
                "class_name": "android.widget.TextView",
                "text": "Connection preferences",
                "bounds": [60, 850, 900, 970],
                "clickable": True,
            },
            # Offscreen element (should be pruned)
            "offscreen_element": {
                "class_name": "android.widget.TextView",
                "text": "Hidden footer",
                "bounds": [60, 3000, 900, 3100],
                "clickable": True,
            },
            # Zero-dimension invisible spacer (should be pruned)
            "spacer_0": {
                "class_name": "android.view.View",
                "bounds": [0, 0, 0, 0],
                "clickable": False,
            },
        },
    }


# ==============================================================================
# 1. SemanticStateEncoder Tests
# ==============================================================================

class TestSemanticStateEncoder:

    def test_compresses_verbose_tree_and_prunes_noise(self, verbose_android_tree):
        encoder = SemanticStateEncoder(target="mobile", default_bounds=(0, 0, 1080, 2400))
        state = encoder.encode(verbose_android_tree)

        assert isinstance(state, SemanticUIState)
        assert state.target == "mobile"
        assert state.app_identity == "com.android.settings"
        assert state.activity_or_window == "SubSettings"

        # Out of 12 raw nodes, empty containers & offscreen nodes must be pruned
        element_texts = [e.text for e in state.elements]
        assert "Connected devices" in element_texts
        assert "Search settings" in element_texts
        assert "Bluetooth" in element_texts
        assert "Pair new device" in element_texts
        assert "Connection preferences" in element_texts

        # Pruned elements
        assert "Hidden footer" not in element_texts
        assert len(state.elements) < 12

    def test_role_classification_and_attributes(self, verbose_android_tree):
        encoder = SemanticStateEncoder(target="mobile", default_bounds=(0, 0, 1080, 2400))
        state = encoder.encode(verbose_android_tree)

        # Check search input role
        search_elem = next(e for e in state.elements if "Search" in e.text)
        assert search_elem.role == "text_field"
        assert search_elem.is_interactive is True

        # Check Bluetooth switch
        switch_elem = next((e for e in state.elements if e.role == "toggle"), None)
        assert switch_elem is not None
        assert switch_elem.is_checked is True

        # Check header
        title_elem = next(e for e in state.elements if e.text == "Connected devices")
        assert title_elem.role == "heading"

    def test_summary_and_affordance_synthesis(self, verbose_android_tree):
        encoder = SemanticStateEncoder(target="mobile", default_bounds=(0, 0, 1080, 2400))
        state = encoder.encode(verbose_android_tree)

        assert "com.android.settings" in state.summary
        assert len(state.key_actions) >= 2
        # Check generated affordances
        actions_str = " ".join(state.key_actions)
        assert "Search settings" in actions_str or "Type" in actions_str

    def test_dense_hash_stability_against_coordinate_jitter(self, verbose_android_tree):
        encoder = SemanticStateEncoder(target="mobile", default_bounds=(0, 0, 1080, 2400))
        state1 = encoder.encode(verbose_android_tree)

        # Perturb coordinates by 5 pixels (sub-visual animation jitter)
        tree_jittered = json.loads(json.dumps(verbose_android_tree))
        tree_jittered["nodes"]["search_box"]["bounds"] = [50, 303, 1030, 452]
        state2 = encoder.encode(tree_jittered)

        assert state1.dense_hash == state2.dense_hash

    def test_prompt_context_token_reduction(self, verbose_android_tree):
        raw_tree_json = json.dumps(verbose_android_tree)
        encoder = SemanticStateEncoder(target="mobile", default_bounds=(0, 0, 1080, 2400))
        state = encoder.encode(verbose_android_tree)

        context_md = state.to_prompt_context()

        # Verify massive compression
        assert len(context_md) < len(raw_tree_json) * 0.4
        assert "[SCREEN: MOBILE • com.android.settings]" in context_md
        assert 'text_field "Search settings"' in context_md

    def test_parses_compact_tree_string_input(self):
        compact_str = """
        Interactive UI Elements (Normalized bounds [left, top, right, bottom]):
        • [node_1] EditText [click,edit] "Search settings" bounds=[44, 125, 955, 187]
        • [node_2] Switch [click] "Wi-Fi" desc="Wi-Fi toggle" bounds=[787, 233, 925, 279]
        • [node_3] TextView [click] "Airplane mode" bounds=[55, 320, 800, 370]
        """
        encoder = SemanticStateEncoder(target="mobile")
        state = encoder.encode(compact_str, active_app="com.android.settings")

        assert len(state.elements) == 3
        roles = [e.role for e in state.elements]
        assert "text_field" in roles
        assert "toggle" in roles
        assert "button" in roles

    def test_merges_nested_container_and_text(self):
        # A clickable layout enclosing a TextView with text
        nested_tree = {
            "app": "TestApp",
            "nodes": [
                {
                    "id": "container_1",
                    "class_name": "android.widget.LinearLayout",
                    "clickable": True,
                    "bounds": [100, 100, 900, 200],
                },
                {
                    "id": "text_1",
                    "class_name": "android.widget.TextView",
                    "text": "Click me now",
                    "clickable": False,
                    "bounds": [120, 110, 880, 190],
                },
            ],
        }
        encoder = SemanticStateEncoder(target="mobile", default_bounds=(0, 0, 1000, 1000))
        state = encoder.encode(nested_tree)

        # After merging, should have 1 consolidated interactive element with text
        assert len(state.elements) == 1
        elem = state.elements[0]
        assert elem.text == "Click me now"
        assert elem.is_interactive is True
        assert elem.role == "button"

    def test_handles_ocr_fallback(self):
        ocr_data = [
            {"text": "Login", "bounds": [400, 600, 600, 680], "clickable": True},
            {"text": "Username", "bounds": [200, 400, 800, 480], "clickable": False},
        ]
        encoder = SemanticStateEncoder(target="desktop")
        state = encoder.encode(tree_data=None, ocr_text=ocr_data, active_app="Chrome")

        assert state.app_identity == "Chrome"
        assert len(state.elements) == 2
        texts = [e.text for e in state.elements]
        assert "Login" in texts
        assert "Username" in texts

    def test_handles_empty_or_malformed_tree(self):
        encoder = SemanticStateEncoder()
        state1 = encoder.encode(None)
        assert isinstance(state1, SemanticUIState)
        assert len(state1.elements) == 0

        state2 = encoder.encode({})
        assert isinstance(state2, SemanticUIState)
        assert len(state2.elements) == 0

        state3 = encoder.encode("Malformed garbage string !@#$")
        assert isinstance(state3, SemanticUIState)
        assert len(state3.elements) == 0


# ==============================================================================
# 2. TrajectoryLogger Tests
# ==============================================================================

class TestTrajectoryLogger:

    def test_record_trajectory_and_persist(self, temp_dir):
        logger = TrajectoryLogger(storage_dir=temp_dir)
        traj = logger.start_trajectory(goal="Turn on Bluetooth", target="mobile")

        state1 = SemanticUIState(target="mobile", app_identity="Settings", summary="Settings Home")
        action1 = ActionStep(step_index=0, action_type="click", target_text="Connected devices")
        state2 = SemanticUIState(target="mobile", app_identity="Settings", summary="Connected devices page")

        # Record step
        step1 = logger.record_step(
            trajectory_id=traj.trajectory_id,
            state_before=state1,
            action=action1,
            state_after=state2,
            outcome="SUCCESS",
            reward=0.5,
        )

        assert step1.outcome == "SUCCESS"
        assert step1.reward == 0.5
        assert traj.total_reward == 0.5

        # Complete trajectory
        completed_traj = logger.complete_trajectory(traj.trajectory_id, status="COMPLETED")
        assert completed_traj is not None
        assert completed_traj.status == "COMPLETED"

        # Verify disk persistence
        recent = logger.load_recent_trajectories(limit=10)
        assert len(recent) == 1
        assert recent[0].goal == "Turn on Bluetooth"
        assert len(recent[0].steps) == 1
        assert recent[0].steps[0].action.target_text == "Connected devices"

    def test_get_successful_transitions(self, temp_dir):
        logger = TrajectoryLogger(storage_dir=temp_dir)
        traj = logger.start_trajectory(goal="Find Battery", target="mobile")

        s1 = SemanticUIState(summary="Home")
        s2 = SemanticUIState(summary="Battery Screen")
        a1 = ActionStep(step_index=0, action_type="click", target_text="Battery")

        logger.record_step(traj.trajectory_id, s1, a1, s2, outcome="SUCCESS", reward=1.0)
        logger.complete_trajectory(traj.trajectory_id)

        successes = logger.get_successful_transitions()
        assert len(successes) == 1
        assert successes[0].action.target_text == "Battery"


# ==============================================================================
# 3. UIMemoryStore Tests
# ==============================================================================

class TestUIMemoryStore:

    def test_store_and_exact_hash_retrieval(self, temp_dir):
        store_path = os.path.join(temp_dir, "ui_memory.json")
        store = UIMemoryStore(storage_file=store_path)

        state = SemanticUIState(
            target="mobile",
            app_identity="com.android.settings",
            summary="Connected devices screen",
            raw_text_summary="Connected devices | Bluetooth | Pair new device",
        )
        action = ActionStep(step_index=0, action_type="click", target_text="Pair new device", coordinates=(500, 750))

        # Store state
        store.store_state(state, action=action, is_success=True)

        # Query exact state
        matches = store.find_similar_states(state)
        assert len(matches) == 1
        entry, score = matches[0]
        assert score == 1.0
        assert entry.app_identity == "com.android.settings"

        # Query recommended action
        rec = store.get_successful_action(state)
        assert rec is not None
        recommended_action, conf, _ = rec
        assert conf == 1.0
        assert recommended_action.target_text == "Pair new device"
        assert recommended_action.coordinates == (500, 750)

    def test_vector_similarity_retrieval(self, temp_dir):
        store_path = os.path.join(temp_dir, "ui_memory.json")
        store = UIMemoryStore(storage_file=store_path)

        state_stored = SemanticUIState(
            target="mobile",
            app_identity="com.android.settings",
            summary="Network & internet settings page with Wi-Fi and hotspot",
            raw_text_summary="Network | Wi-Fi | SIMs | Hotspot & tethering | Airplane mode",
        )
        act = ActionStep(step_index=0, action_type="click", target_text="Wi-Fi", coordinates=(500, 200))
        store.store_state(state_stored, action=act, is_success=True)

        # Query with slightly different state that shares semantic keywords
        query_state = SemanticUIState(
            target="mobile",
            app_identity="com.android.settings",
            summary="Network settings view showing Wi-Fi and connectivity",
            raw_text_summary="Network | Wi-Fi settings | Internet connection",
        )

        matches = store.find_similar_states(query_state, min_similarity=0.4)
        assert len(matches) >= 1
        best_entry, sim_score = matches[0]
        assert sim_score >= 0.4
        assert "Wi-Fi" in best_entry.raw_text

        # Verify action recommendation from similar state
        rec = store.get_successful_action(query_state, min_similarity=0.4)
        assert rec is not None
        rec_action, _, _ = rec
        assert rec_action.target_text == "Wi-Fi"

    def test_persistence_across_instances(self, temp_dir):
        store_path = os.path.join(temp_dir, "ui_memory.json")
        store1 = UIMemoryStore(storage_file=store_path)

        s = SemanticUIState(app_identity="Notepad", summary="Empty text document")
        a = ActionStep(step_index=0, action_type="type", input_value="Hello World")
        store1.store_state(s, action=a, is_success=True)

        # New instance pointing to same file
        store2 = UIMemoryStore(storage_file=store_path)
        assert len(store2._entries_by_id) == 1

        rec = store2.get_successful_action(s)
        assert rec is not None
        assert rec[0].input_value == "Hello World"
