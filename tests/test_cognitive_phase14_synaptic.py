"""
Unit & Integration Tests for AURA Phase 14:
Global Memory Graph & Cross-Session Collective Intelligence (The Synaptic Nexus)
"""

import time
import pytest
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.memory.graph_nexus import (
    GlobalMemoryGraph,
    GraphNode,
    GraphEdge,
    NodeType,
    EdgeType,
)
from agent.swarm.router import (
    HybridModelRouter,
    InferenceTier,
    RoutingDecision,
)
from agent.reflection.healer import (
    AutonomousSelfHealer,
    DynamicActionPatch,
)
from agent.security.governor import AuraSecurityGovernor, AuraRole
from tools.mcp_computer_use import (
    AuraKnowledgeGraphQueryTool,
    AuraModelRouterTool,
    AuraDynamicPatchTool,
)
from server.routes.computer_use_mcp import _computer_use_tools


def test_graph_nexus_add_nodes_and_edges():
    with TemporaryDirectory() as tmp_dir:
        storage_path = Path(tmp_dir) / "knowledge_graph.json"
        graph = GlobalMemoryGraph(storage_path=storage_path)

        app_node = GraphNode(node_id="app:com.android.settings", node_type=NodeType.APP, label="Android Settings")
        screen_node = GraphNode(node_id="screen:hash_settings_root", node_type=NodeType.SCREEN, label="Settings Root")
        action_node = GraphNode(node_id="action:tap_battery", node_type=NodeType.ACTION, label="Tap Battery")

        graph.add_node(app_node)
        graph.add_node(screen_node)
        graph.add_node(action_node)

        edge1 = GraphEdge(source_id=app_node.node_id, target_id=screen_node.node_id, edge_type=EdgeType.CONTAINS_SCREEN)
        edge2 = GraphEdge(source_id=screen_node.node_id, target_id=action_node.node_id, edge_type=EdgeType.TRIGGERS_ACTION)

        graph.add_edge(edge1)
        graph.add_edge(edge2)

        stats = graph.get_stats()
        assert stats["total_nodes"] == 3
        assert stats["total_edges"] == 2
        assert stats["node_types"]["APP"] == 1
        assert stats["node_types"]["SCREEN"] == 1
        assert stats["node_types"]["ACTION"] == 1


def test_graph_nexus_record_transition_and_query_optimal_action():
    with TemporaryDirectory() as tmp_dir:
        storage_path = Path(tmp_dir) / "knowledge_graph.json"
        graph = GlobalMemoryGraph(storage_path=storage_path)

        # Record a successful transition
        graph.record_transition(
            app_id="com.android.settings",
            from_screen_hash="hash_home_01",
            action_name="aura_mobile_gesture",
            action_args={"gesture_type": "tap", "x": 540, "y": 600},
            to_screen_hash="hash_battery_01",
            success=True,
        )

        # Query optimal action for this screen
        optimal = graph.query_optimal_action(app_id="com.android.settings", screen_hash="hash_home_01")
        assert optimal is not None
        assert optimal["action_name"] == "aura_mobile_gesture"
        assert optimal["arguments"]["x"] == 540
        assert optimal["confidence"] == 1.0


def test_graph_nexus_record_and_query_invariants():
    with TemporaryDirectory() as tmp_dir:
        storage_path = Path(tmp_dir) / "knowledge_graph.json"
        graph = GlobalMemoryGraph(storage_path=storage_path)

        inv_data = {
            "recommended_settle_ms": 1900,
            "requires_scrim_dismiss": True,
            "drift_tolerance_px": 45.0,
            "confidence": 0.95,
        }
        graph.record_app_invariant("com.android.settings", inv_data)

        retrieved = graph.query_app_invariants("com.android.settings")
        assert retrieved is not None
        assert retrieved["recommended_settle_ms"] == 1900
        assert retrieved["requires_scrim_dismiss"] is True


def test_graph_nexus_navigation_pathfinder_bfs():
    with TemporaryDirectory() as tmp_dir:
        storage_path = Path(tmp_dir) / "knowledge_graph.json"
        graph = GlobalMemoryGraph(storage_path=storage_path)

        # Step 1: Screen A -> Screen B
        graph.record_transition(
            app_id="app_nav",
            from_screen_hash="screen_A",
            action_name="click_next",
            action_args={"target": "btn_next"},
            to_screen_hash="screen_B",
            success=True,
        )
        # Step 2: Screen B -> Screen C
        graph.record_transition(
            app_id="app_nav",
            from_screen_hash="screen_B",
            action_name="click_finish",
            action_args={"target": "btn_finish"},
            to_screen_hash="screen_C",
            success=True,
        )

        path = graph.find_navigation_path(from_screen_hash="screen_A", target_screen_hash="screen_C")
        assert len(path) == 2
        assert path[0]["action"] == "click_next"
        assert path[1]["action"] == "click_finish"


def test_graph_nexus_atomic_persistence_and_reload():
    with TemporaryDirectory() as tmp_dir:
        storage_path = Path(tmp_dir) / "knowledge_graph.json"
        graph = GlobalMemoryGraph(storage_path=storage_path)

        graph.record_transition(
            app_id="opera.exe",
            from_screen_hash="opera_tab_1",
            action_name="open_url",
            action_args={"url": "http://127.0.0.1:4988"},
            to_screen_hash="opera_tab_2",
            success=True,
        )

        assert storage_path.exists()

        reloaded = GlobalMemoryGraph(storage_path=storage_path)
        stats = reloaded.get_stats()
        assert stats["total_nodes"] >= 4
        optimal = reloaded.query_optimal_action(app_id="opera.exe", screen_hash="opera_tab_1")
        assert optimal is not None
        assert optimal["action_name"] == "open_url"


def test_hybrid_model_router_edge_fast():
    router = HybridModelRouter()
    decision = router.route_task(
        task_description="Click on the search icon",
        action_type="click",
    )
    assert decision.selected_tier == InferenceTier.EDGE_FAST
    assert decision.cost_units == 0.0
    assert decision.estimated_latency_ms < 100.0


def test_hybrid_model_router_latency_budget_override():
    router = HybridModelRouter()
    decision = router.route_task(
        task_description="Analyze layout hierarchy",
        latency_budget_ms=300.0,
    )
    assert decision.selected_tier == InferenceTier.EDGE_FAST
    assert decision.cost_units == 0.0


def test_hybrid_model_router_cloud_strategic_complexity():
    router = HybridModelRouter(cloud_model="gemini-4-argon")
    decision = router.route_task(
        task_description="Analyze and architect multi-step recovery plan for ANR error",
        action_type="plan",
    )
    assert decision.selected_tier == InferenceTier.CLOUD_STRATEGIC
    assert decision.model_name == "gemini-4-argon"
    assert decision.cost_units == 1.0


def test_hybrid_model_router_escalation_on_retry():
    router = HybridModelRouter()
    decision = router.route_task(
        task_description="Tap confirm button",
        action_type="tap",
        retry_count=2,
    )
    assert decision.selected_tier == InferenceTier.CLOUD_STRATEGIC
    assert "retries" in decision.reason.lower()


def test_autonomous_self_healer_synthesize_and_apply_patch():
    with TemporaryDirectory() as tmp_dir:
        store_path = Path(tmp_dir) / "dynamic_patches.json"
        healer = AutonomousSelfHealer(store_path=store_path)

        patch = healer.synthesize_patch(
            app_id="com.android.settings",
            broken_locator="id:search_box_old",
            surrogate_element={"center_coord": [540, 600]},
            strategy="CONTOUR_INTERPOLATION",
        )
        assert patch.repaired_locator == "coords:540,600"
        assert patch.confidence >= 0.90

        # Apply patch
        repaired = healer.apply_patch("com.android.settings", "id:search_box_old")
        assert repaired == "coords:540,600"

        active = healer.get_active_patches()
        assert len(active) == 1
        assert active[0].applied_count == 1


def test_autonomous_self_healer_expiration():
    with TemporaryDirectory() as tmp_dir:
        store_path = Path(tmp_dir) / "dynamic_patches.json"
        healer = AutonomousSelfHealer(store_path=store_path)

        patch = healer.synthesize_patch(
            app_id="test_app",
            broken_locator="btn_old",
            surrogate_element={"text": "btn_new"},
        )
        patch.ttl_seconds = 0.02
        time.sleep(0.05)

        repaired = healer.apply_patch("test_app", "btn_old")
        assert repaired is None


def test_mcp_phase14_tools_registered():
    assert len(_computer_use_tools) >= 19
    assert "aura_knowledge_graph_query" in _computer_use_tools
    assert "aura_model_route" in _computer_use_tools
    assert "aura_apply_dynamic_patch" in _computer_use_tools

    # Test RBAC Governor registration
    gov = AuraSecurityGovernor()
    assert "aura_knowledge_graph_query" in gov.TOOL_PERMISSIONS
    assert "aura_model_route" in gov.TOOL_PERMISSIONS
    assert "aura_apply_dynamic_patch" in gov.TOOL_PERMISSIONS


def test_mcp_knowledge_graph_tool_execution():
    tool = AuraKnowledgeGraphQueryTool()
    res = tool.execute(query_type="stats")
    assert res.ok is True
    assert "total_nodes" in res.output
    assert "total_edges" in res.output


def test_mcp_model_router_tool_execution():
    tool = AuraModelRouterTool()
    res = tool.execute(task_description="Click on close icon", action_type="click")
    assert res.ok is True
    assert res.output["selected_tier"] == "EDGE_FAST"
    assert res.output["cost_units"] == 0.0


def test_mcp_dynamic_patch_tool_execution():
    tool = AuraDynamicPatchTool()
    # Synthesize patch
    res_synth = tool.execute(
        action="synthesize",
        app_id="test_mcp_app",
        locator="broken_search",
        repaired_locator="repaired_search_v2",
    )
    assert res_synth.ok is True
    assert res_synth.output["status"] == "SYNTHESIZED"

    # Query patch
    res_query = tool.execute(
        action="query",
        app_id="test_mcp_app",
        locator="broken_search",
    )
    assert res_query.ok is True
    assert res_query.output["has_patch"] is True
    assert res_query.output["repaired_locator"] == "text:repaired_search_v2"
