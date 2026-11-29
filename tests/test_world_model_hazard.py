"""
Unit and Integration Tests for Component 2:
AURA Predictive UI World Model & Pre-Action Hazard Classifier.
Phase 17: Project "Omni-Voice Live & Predictive World Model".
"""

import pytest
from pathlib import Path

from agent.cognitive.world_model import (
    HazardClassifier,
    HazardCategory,
    WorldModelSimulationEngine,
    PredictedUIState,
)
from agent.reflection.curiosity_explorer import AutonomousCuriosityExplorer
from agent.cognitive.visual_segmentation import VisualAffordance, UIElementRole
from agent.memory.graph_nexus import GlobalMemoryGraph, GraphNode, NodeType


class TestHazardClassifier:
    def test_destructive_patterns_flagged(self):
        classifier = HazardClassifier()

        cases = [
            ("Factory reset", "click"),
            ("Erase all data (factory reset)", "tap"),
            ("Xoá tất cả dữ liệu", "click"),
            ("Khôi phục cài đặt gốc", "tap"),
            ("Format", "click"),
        ]

        for text, action in cases:
            assessment = classifier.assess_action(target_text=text, action_type=action)
            assert assessment.is_hazard is True
            assert assessment.category == HazardCategory.IRREVERSIBLE_DESTRUCTION
            assert assessment.risk_score >= 0.90
            assert "xoá dữ liệu" in assessment.recommended_voice_warning.lower()

    def test_financial_and_credential_patterns(self):
        classifier = HazardClassifier()

        # Financial
        fin = classifier.assess_action(target_text="Xác nhận thanh toán ngay")
        assert fin.is_hazard is True
        assert fin.category == HazardCategory.FINANCIAL_RISK
        assert fin.risk_score >= 0.85

        # Credential
        cred = classifier.assess_action(target_text="Export private key")
        assert cred.is_hazard is True
        assert cred.category == HazardCategory.CREDENTIAL_EXPOSURE
        assert cred.risk_score >= 0.80

    def test_safe_navigation_allowed(self):
        classifier = HazardClassifier()

        safe_cases = [
            "Bluetooth",
            "Network & internet",
            "Display",
            "Sound & vibration",
            "Battery",
            "Apps",
        ]

        for text in safe_cases:
            res = classifier.assess_action(target_text=text)
            assert res.is_hazard is False
            assert res.category == HazardCategory.SAFE
            assert res.risk_score <= 0.10


class TestWorldModelSimulationEngine:
    def test_simulation_with_known_and_unknown_graph(self, tmp_path):
        g_path = tmp_path / "test_sim_graph.json"
        graph = GlobalMemoryGraph(storage_path=g_path)

        # Pre-seed a known path: Settings Home -> Bluetooth Screen
        node_home = GraphNode(node_id="app:settings:screen:home", node_type=NodeType.SCREEN, label="Home")
        node_bt = GraphNode(
            node_id="app:settings:screen:bluetooth",
            node_type=NodeType.SCREEN,
            label="Bluetooth",
            properties={"affordances": ["Use Bluetooth", "Pair new device"]},
        )
        graph.add_node(node_home)
        graph.add_node(node_bt)

        from agent.memory.graph_nexus import GraphEdge, EdgeType
        graph.add_edge(GraphEdge(
            edge_id="edge_1",
            source_id="app:settings:screen:home",
            target_id="app:settings:screen:bluetooth",
            edge_type=EdgeType.LEADS_TO_SCREEN,
            properties={"action": "click", "target": "Connected devices"},
        ))

        world_model = WorldModelSimulationEngine(knowledge_graph=graph)

        # 1. Simulate known safe edge
        pred, hazard = world_model.simulate_action(
            current_screen="home",
            action_name="click",
            target_label="Connected devices",
            app_id="settings",
        )
        assert pred.destination_screen == "Bluetooth"
        assert pred.confidence == 0.95
        assert "Use Bluetooth" in pred.expected_affordances
        assert hazard.is_hazard is False

        # 2. Simulate dangerous edge
        pred2, hazard2 = world_model.simulate_action(
            current_screen="system_reset",
            action_name="click",
            target_label="Erase all data",
            app_id="settings",
        )
        assert hazard2.is_hazard is True
        assert pred2.is_terminal_hazard is True


class TestAutonomousCuriosityExplorer:
    def test_curiosity_explorer_pruning_and_mapping(self, tmp_path):
        g_path = tmp_path / "test_curiosity_graph.json"
        graph = GlobalMemoryGraph(storage_path=g_path)
        world_model = WorldModelSimulationEngine(knowledge_graph=graph)
        explorer = AutonomousCuriosityExplorer(world_model=world_model, knowledge_graph=graph)

        aff_danger = VisualAffordance(
            affordance_id="aff_danger",
            role=UIElementRole.BUTTON,
            bbox_normalized=[10, 10, 100, 100],
            bbox_physical=[10, 10, 100, 100],
            text_label="Factory reset",
        )
        aff_safe = VisualAffordance(
            affordance_id="aff_safe",
            role=UIElementRole.BUTTON,
            bbox_normalized=[110, 110, 200, 200],
            bbox_physical=[110, 110, 200, 200],
            text_label="Battery Saver",
        )

        # Dangerous affordance must be pruned!
        chosen = explorer.plan_safe_exploration_action(
            current_screen="settings_battery",
            observed_affordances=[aff_danger, aff_safe],
            app_id="com.android.settings",
        )
        assert chosen is not None
        assert chosen.text_label == "Battery Saver"

        # Record newly discovered transition into knowledge graph
        success = explorer.record_discovered_transition(
            app_id="com.android.settings",
            from_screen="settings_battery",
            action_label="Battery Saver",
            to_screen="settings_battery_saver_details",
            discovered_affordances=["Turn on now", "Set a schedule"],
        )
        assert success is True
        assert "app:com.android.settings:screen:settings_battery_saver_details" in graph.nodes
