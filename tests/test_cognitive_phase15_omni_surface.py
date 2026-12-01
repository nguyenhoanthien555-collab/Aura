"""
Unit and Integration Tests for AURA Phase 15: Project "Omni-Surface"
(Adaptive Multi-Device Orchestration, Pure-Vision Segmentation & Autonomous Workflow Macros)
"""

import os
import json
import time
import pytest
from pathlib import Path
from PIL import Image, ImageDraw

from agent.swarm.sync_relay import (
    CrossDeviceSyncRelay,
    DeltaSyncPackage,
    SyncMessageType,
)
from agent.cognitive.visual_segmentation import (
    VisualSegmentationEngine,
    VisualAffordance,
    UIElementRole,
)
from agent.reflection.macro_recorder import (
    WorkflowMacroRecorder,
    MacroReplayEngine,
    WorkflowMacro,
    WorkflowMacroStep,
)
from agent.memory.graph_nexus import (
    GlobalMemoryGraph,
    GraphNode,
    GraphEdge,
    NodeType,
    EdgeType,
)
from tools.mcp_computer_use import (
    AuraSyncCrossDeviceContextTool,
    AuraSegmentScreenAffordancesTool,
    AuraMacroRecordOrReplayTool,
)
from server.routes.computer_use_mcp import _computer_use_tools


# ==============================================================================
# 1. Cross-Device Sync Relay Tests
# ==============================================================================

def test_sync_relay_create_snapshot_package(tmp_path: Path):
    kg_path = tmp_path / "test_kg.json"
    kg = GlobalMemoryGraph(storage_path=kg_path)
    kg.add_node(GraphNode(node_id="app:settings", node_type=NodeType.APP, label="Settings"))
    kg.add_node(GraphNode(node_id="screen:home", node_type=NodeType.SCREEN, label="Home"))
    kg.add_edge(GraphEdge(source_id="app:settings", target_id="screen:home", edge_type=EdgeType.CONTAINS_SCREEN))

    relay = CrossDeviceSyncRelay(device_id="desktop")
    working_mem = {"last_otp": "123456", "session_user": "tester"}
    pkg = relay.create_snapshot_package(
        target_device="mobile",
        graph=kg,
        working_memory_vars=working_mem,
    )

    assert pkg.message_type == SyncMessageType.CONTEXT_SNAPSHOT
    assert pkg.source_device == "desktop"
    assert pkg.target_device == "mobile"
    assert len(pkg.nodes_delta) == 2
    assert len(pkg.edges_delta) == 1
    assert pkg.working_memory_delta["last_otp"] == "123456"
    assert pkg.signature != ""
    assert pkg.verify_signature(relay.hmac_secret) is True


def test_sync_relay_signature_verification():
    relay = CrossDeviceSyncRelay(device_id="desktop")
    pkg = DeltaSyncPackage(
        sync_id="sync_test_01",
        message_type=SyncMessageType.DELTA_GRAPH_UPDATE,
        source_device="desktop",
        target_device="mobile",
        nodes_delta=[{"node_id": "test_node"}],
    )
    pkg.signature = pkg.compute_signature(relay.hmac_secret)
    assert pkg.verify_signature(relay.hmac_secret) is True

    # Tamper with payload
    pkg.source_device = "attacker_device"
    assert pkg.verify_signature(relay.hmac_secret) is False


def test_sync_relay_apply_sync_package_lww(tmp_path: Path):
    kg_dest_path = tmp_path / "kg_dest.json"
    kg_dest = GlobalMemoryGraph(storage_path=kg_dest_path)
    
    # Existing node with older timestamp
    older_node = GraphNode(
        node_id="node_counter",
        node_type=NodeType.ELEMENT,
        label="Old Counter",
        properties={"val": 10},
        updated_at=time.time() - 100,
    )
    kg_dest.add_node(older_node)

    # Newer node from sender
    newer_node = GraphNode(
        node_id="node_counter",
        node_type=NodeType.ELEMENT,
        label="New Counter",
        properties={"val": 25},
        updated_at=time.time(),
    )

    relay_dest = CrossDeviceSyncRelay(device_id="mobile")
    pkg = DeltaSyncPackage(
        sync_id="pkg_update_01",
        message_type=SyncMessageType.DELTA_GRAPH_UPDATE,
        source_device="desktop",
        target_device="mobile",
        nodes_delta=[newer_node.to_dict()],
    )
    pkg.signature = pkg.compute_signature(relay_dest.hmac_secret)

    dest_working_mem = {}
    success, msg = relay_dest.apply_sync_package(pkg, kg_dest, dest_working_mem)
    assert success is True
    assert kg_dest.nodes["node_counter"].label == "New Counter"
    assert kg_dest.nodes["node_counter"].properties["val"] == 25


def test_sync_relay_task_handoff_and_ack():
    relay_src = CrossDeviceSyncRelay(device_id="desktop")
    pkg = relay_src.create_task_handoff_package(
        target_device="mobile",
        task_id="task_checkout_handoff",
        goal="Complete 2FA verification on companion",
        current_step=3,
        intermediate_state={"cart_id": "cart_9918", "total": 450},
    )
    assert pkg.message_type == SyncMessageType.ACTIVE_TASK_HANDOFF
    assert pkg.active_task["task_id"] == "task_checkout_handoff"
    assert pkg.sync_id in relay_src.pending_acks

    # Mobile acknowledges handoff
    relay_dst = CrossDeviceSyncRelay(device_id="mobile")
    ack_pkg = relay_src.acknowledge_sync(pkg.sync_id, acknowledger_device="mobile")
    assert ack_pkg.message_type == SyncMessageType.SYNC_ACK
    assert pkg.sync_id not in relay_src.pending_acks


# ==============================================================================
# 2. Pure-Vision Visual Segmentation Engine Tests
# ==============================================================================

def test_visual_segmentation_engine_detects_elements():
    engine = VisualSegmentationEngine()

    # Create synthetic test canvas with buttons and inputs
    img = Image.new("RGB", (640, 480), color=(250, 250, 250))
    draw = ImageDraw.Draw(img)

    # 1. Action Button (blue rectangle)
    draw.rectangle([100, 100, 260, 160], fill=(59, 130, 246), outline=(37, 99, 235), width=2)
    # 2. Input Field (wide light-gray rectangle)
    draw.rectangle([100, 220, 500, 270], fill=(255, 255, 255), outline=(156, 163, 175), width=2)
    # 3. Compact Icon Action (square)
    draw.rectangle([540, 50, 600, 110], fill=(229, 231, 235), outline=(107, 114, 128), width=2)

    affordances = engine.segment_frame(img, downsample_size=(320, 240))
    assert len(affordances) >= 2

    roles = [a.role for a in affordances]
    assert any(r in (UIElementRole.BUTTON, UIElementRole.ICON_ACTION, UIElementRole.INPUT_FIELD) for r in roles)
    for a in affordances:
        assert len(a.bbox_normalized) == 4
        assert len(a.bbox_physical) == 4
        assert 0 <= a.bbox_normalized[0] <= 1000
        assert 0 <= a.bbox_normalized[1] <= 1000


def test_visual_segmentation_engine_contrast_and_classification():
    engine = VisualSegmentationEngine()
    
    # Button classification heuristic
    role_btn, is_interactive_btn, _ = engine._classify_affordance(
        aspect_ratio=2.5,
        w_phys=200,
        h_phys=50,
        orig_w=1920,
        orig_h=1080,
        contrast=2.8,
    )
    assert role_btn == UIElementRole.BUTTON
    assert is_interactive_btn is True

    # Input Field classification heuristic
    role_input, is_interactive_input, _ = engine._classify_affordance(
        aspect_ratio=6.0,
        w_phys=450,
        h_phys=45,
        orig_w=1920,
        orig_h=1080,
        contrast=1.8,
    )
    assert role_input == UIElementRole.INPUT_FIELD
    assert is_interactive_input is True

    # Card Container classification
    role_card, is_interactive_card, _ = engine._classify_affordance(
        aspect_ratio=1.5,
        w_phys=1200,
        h_phys=700,
        orig_w=1920,
        orig_h=1080,
        contrast=1.2,
    )
    assert role_card == UIElementRole.CARD_CONTAINER
    assert is_interactive_card is False


def test_visual_segmentation_engine_nms_deduplication():
    engine = VisualSegmentationEngine()
    # Two heavily overlapping boxes
    boxes = [
        (10, 10, 100, 100),
        (12, 12, 98, 98),
        (200, 200, 300, 300),
    ]
    kept = engine._nms_boxes(boxes, sw=640, sh=480, iou_threshold=0.5)
    # The two overlapping boxes should collapse to 1, leaving total 2
    assert len(kept) == 2


# ==============================================================================
# 3. Autonomous Workflow Macro Recorder & Replay Tests
# ==============================================================================

def test_workflow_macro_recorder_start_record_stop(tmp_path: Path):
    store_path = tmp_path / "macros.json"
    recorder = WorkflowMacroRecorder(store_path=store_path)

    recorder.start_recording(macro_id="macro_settings_search", title="Search in Settings", target_app="com.android.settings")
    recorder.record_action("tap", "id:search_bar", {"coordinates": [540, 300]})
    recorder.record_action("type", "id:search_input", {"text": "Battery", "press_enter": True})
    recorder.record_action("tap", "text:Battery usage", {"coordinates": [540, 680]})
    
    macro = recorder.stop_recording(description="Searches for battery settings")
    assert macro.macro_id == "macro_settings_search"
    assert len(macro.steps) == 3
    assert "query" in macro.parameters
    assert macro.steps[1].arguments["text"] == "{query}"


def test_workflow_macro_recorder_explicit_hints(tmp_path: Path):
    store_path = tmp_path / "macros.json"
    recorder = WorkflowMacroRecorder(store_path=store_path)

    recorder.start_recording(macro_id="macro_send_email", title="Send Email", target_app="com.google.android.gm")
    recorder.record_action(
        "type",
        "id:recipient_field",
        {"text": "alice@example.com"},
        known_param_hints={"alice@example.com": "recipient"},
    )
    recorder.record_action(
        "type",
        "id:subject_field",
        {"text": "Invoice #1042"},
        known_param_hints={"Invoice #1042": "subject"},
    )
    macro = recorder.stop_recording()

    assert "recipient" in macro.parameters
    assert "subject" in macro.parameters
    assert macro.steps[0].arguments["text"] == "{recipient}"
    assert macro.steps[1].arguments["text"] == "{subject}"


def test_macro_replay_engine_instantiation(tmp_path: Path):
    store_path = tmp_path / "macros.json"
    recorder = WorkflowMacroRecorder(store_path=store_path)
    recorder.start_recording(macro_id="macro_search", title="Search", target_app="app")
    recorder.record_action("type", "input", {"text": "display"}, known_param_hints={"display": "search_term"})
    recorder.stop_recording()

    replay_engine = MacroReplayEngine(recorder)
    concrete_steps = replay_engine.instantiate("macro_search", {"search_term": "Bluetooth"})
    
    assert len(concrete_steps) == 1
    assert concrete_steps[0]["arguments"]["text"] == "Bluetooth"


def test_macro_link_to_knowledge_graph(tmp_path: Path):
    kg_path = tmp_path / "kg.json"
    kg = GlobalMemoryGraph(storage_path=kg_path)
    kg.add_node(GraphNode(node_id="app:settings", node_type=NodeType.APP, label="Settings"))

    store_path = tmp_path / "macros.json"
    recorder = WorkflowMacroRecorder(store_path=store_path)
    recorder.start_recording(macro_id="macro_battery_nav", title="Battery Nav", target_app="settings")
    recorder.record_action("tap", "target:battery", {})
    recorder.stop_recording()

    recorder.link_macro_to_knowledge_graph("macro_battery_nav", kg)
    goal_nid = "goal:macro_battery_nav"
    assert goal_nid in kg.nodes
    assert kg.nodes[goal_nid].node_type == NodeType.USER_GOAL
    outgoing = kg.get_outgoing("app:settings", EdgeType.RESOLVES_GOAL)
    assert len(outgoing) == 1
    assert outgoing[0].target_id == goal_nid


# ==============================================================================
# 4. MCP Gateway Expansion Tests (22 Tools Total)
# ==============================================================================

def test_mcp_phase15_tools_registered():
    assert len(_computer_use_tools) >= 22
    assert "aura_sync_cross_device_context" in _computer_use_tools
    assert "aura_segment_screen_affordances" in _computer_use_tools
    assert "aura_macro_record_or_replay" in _computer_use_tools


def test_mcp_sync_cross_device_tool_execution(tmp_path: Path):
    kg = GlobalMemoryGraph(storage_path=tmp_path / "mcp_kg.json")
    relay = CrossDeviceSyncRelay(device_id="desktop")
    tool = AuraSyncCrossDeviceContextTool(relay=relay, graph=kg)

    res = tool.execute(action="status")
    assert res.ok is True
    assert res.output["device_id"] == "desktop"

    # Create snapshot
    res_snap = tool.execute(action="create_snapshot", target_device="mobile")
    assert res_snap.ok is True
    assert res_snap.output["message_type"] == "CONTEXT_SNAPSHOT"

    # Create handoff
    res_handoff = tool.execute(action="create_handoff", target_device="mobile", task_id="task_123", goal="handoff to mobile")
    assert res_handoff.ok is True
    assert res_handoff.output["active_task"]["task_id"] == "task_123"


def test_mcp_segment_affordances_tool_execution():
    tool = AuraSegmentScreenAffordancesTool()
    res = tool.execute(target="mobile", interactive_only=True)
    assert res.ok is True
    assert "affordance_count" in res.output
    assert isinstance(res.output["affordances"], list)


def test_mcp_macro_tool_execution(tmp_path: Path):
    store_path = tmp_path / "mcp_macros.json"
    recorder = WorkflowMacroRecorder(store_path=store_path)
    tool = AuraMacroRecordOrReplayTool(recorder=recorder)

    # Start recording
    res1 = tool.execute(action="start_recording", macro_id="macro_test", title="Test Macro", target_app="test_app")
    assert res1.ok is True
    assert res1.output["status"] == "RECORDING_STARTED"

    # Record step
    res2 = tool.execute(
        action="record_step",
        step_data={"action_name": "type", "target_locator": "input_box", "arguments": {"text": "hello"}},
    )
    assert res2.ok is True
    assert res2.output["status"] == "STEP_RECORDED"

    # Stop recording
    res3 = tool.execute(action="stop_recording")
    assert res3.ok is True
    assert res3.output["status"] == "RECORDING_SAVED"

    # Replay
    res4 = tool.execute(action="replay", macro_id="macro_test", runtime_params={"query": "AURA Omni"})
    assert res4.ok is True
    assert res4.output["status"] == "REPLAY_INSTANTIATED"
    assert res4.output["steps"][0]["arguments"]["text"] == "AURA Omni"
