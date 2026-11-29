"""
Unit and Integration Tests for AURA Phase 16: Project "Omni-Mesh"
(Autonomous Self-Healing Macros, Zero-Config LAN Mesh Relay & Decentralized Macro Hub)
"""

import os
import json
import time
import pytest
from pathlib import Path
from PIL import Image, ImageDraw

from agent.reflection.adaptive_macro import (
    AdaptiveMacroEngine,
    AdaptiveReplayResult,
)
from agent.swarm.mesh_relay import (
    LANMeshPeerRelay,
    PeerNodeInfo,
)
from agent.reflection.macro_hub import (
    MacroMarketplaceHub,
    MacroPackageManifest,
)
from agent.reflection.macro_recorder import (
    WorkflowMacroRecorder,
    MacroReplayEngine,
    WorkflowMacro,
    WorkflowMacroStep,
)
from agent.cognitive.visual_segmentation import (
    VisualSegmentationEngine,
    VisualAffordance,
    UIElementRole,
)
from agent.reflection.healer import (
    AutonomousSelfHealer,
)
from agent.memory.graph_nexus import (
    GlobalMemoryGraph,
    GraphNode,
    NodeType,
)
from agent.swarm.sync_relay import (
    DeltaSyncPackage,
    SyncMessageType,
)
from tools.mcp_computer_use import (
    AuraMacroAdaptiveReplayTool,
    AuraMeshPeerDiscoveryTool,
    AuraMacroHubManageTool,
)
from server.routes.computer_use_mcp import _computer_use_tools


# ==============================================================================
# 1. Adaptive Macro Engine Tests (Argon Scoring & Visual Healing)
# ==============================================================================

def test_adaptive_macro_engine_find_best_affordance():
    recorder = WorkflowMacroRecorder()
    engine = AdaptiveMacroEngine(recorder=recorder, search_radius_px=150.0)

    # Candidate 1: close button, high contrast
    aff1 = VisualAffordance(
        affordance_id="aff_01",
        role=UIElementRole.BUTTON,
        bbox_normalized=[100, 100, 200, 200],
        bbox_physical=[100, 100, 300, 180],  # Center: (200, 140)
        contrast_ratio=2.8,
        is_interactive=True,
    )
    # Candidate 2: background container, low contrast
    aff2 = VisualAffordance(
        affordance_id="aff_02",
        role=UIElementRole.CARD_CONTAINER,
        bbox_normalized=[50, 50, 600, 600],
        bbox_physical=[50, 50, 600, 600],
        contrast_ratio=1.1,
        is_interactive=False,
    )

    best, score = engine._find_best_affordance(
        target_x=205,
        target_y=138,
        action_name="tap",
        affordances=[aff1, aff2],
    )

    assert best is not None
    assert best.affordance_id == "aff_01"
    assert score > 0.80


def test_adaptive_macro_engine_drift_detection_and_self_healing(tmp_path: Path):
    rec_store = tmp_path / "macros.json"
    recorder = WorkflowMacroRecorder(store_path=rec_store)
    healer = AutonomousSelfHealer(store_path=tmp_path / "patches.json")

    # Record macro with target at (500, 500)
    recorder.start_recording(macro_id="macro_nav", title="Nav Test", target_app="test_app")
    recorder.record_action("tap", "btn_submit", {"coordinates": [500, 500], "target": "Submit"})
    recorder.stop_recording()

    # Create synthetic frame where the button has shifted to (540, 520) (44.7px drift)
    img = Image.new("RGB", (1000, 1000), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([440, 480, 640, 560], fill=(0, 120, 255), outline=(0, 80, 200), width=3)  # Center: (540, 520)

    engine = AdaptiveMacroEngine(recorder=recorder, healer=healer, search_radius_px=180.0)

    res = engine.execute_adaptive_macro(
        macro_id="macro_nav",
        runtime_params={},
        current_frame=img,
    )

    assert res.status == "COMPLETED"
    assert res.total_steps == 1
    assert res.healed_steps_count == 1
    assert len(res.reanchored_steps) == 1
    assert res.reanchored_steps[0]["orig_coords"] == [500, 500]
    assert len(res.patches_synthesized) == 1


# ==============================================================================
# 2. LAN Mesh Peer Relay Tests (Beacon Discovery & Decentralized Sync)
# ==============================================================================

def test_lan_mesh_beacon_generation_and_verification():
    relay_desktop = LANMeshPeerRelay(local_device_id="desktop_primary", host="192.168.1.10", port=4983)
    relay_mobile = LANMeshPeerRelay(local_device_id="mobile_companion", host="192.168.1.55", port=4984)

    beacon = relay_desktop.generate_discovery_beacon()
    assert beacon["peer_id"] == "desktop_primary"
    assert "signature" in beacon

    # Mobile processes beacon
    valid, msg = relay_mobile.process_incoming_beacon(beacon)
    assert valid is True
    assert "desktop_primary" in relay_mobile.peers
    assert relay_mobile.peers["desktop_primary"].host == "192.168.1.10"

    # Tampered beacon rejected
    beacon["port"] = 9999
    valid_tamper, msg_tamper = relay_mobile.process_incoming_beacon(beacon)
    assert valid_tamper is False
    assert "invalid" in msg_tamper.lower()


def test_lan_mesh_broadcast_sync(tmp_path: Path):
    relay_src = LANMeshPeerRelay(local_device_id="desktop_src")
    
    # Register mock peer
    peer_beacon = {
        "peer_id": "companion_01",
        "host": "127.0.0.1",
        "port": 4984,
        "device_type": "companion",
        "capabilities": ["computer_use"],
        "timestamp": time.time(),
    }
    # Sign it
    import hmac, hashlib, json
    serialized = json.dumps(peer_beacon, sort_keys=True)
    peer_beacon["signature"] = hmac.new(relay_src.shared_mesh_key, serialized.encode("utf-8"), hashlib.sha256).hexdigest()
    relay_src.process_incoming_beacon(peer_beacon)

    # Companion graph
    companion_kg = GlobalMemoryGraph(storage_path=tmp_path / "companion_kg.json")
    
    # Send delta package
    node = GraphNode(node_id="app:camera", node_type=NodeType.APP, label="Camera")
    pkg = relay_src.sync_relay.create_delta_package(target_device="companion_01", new_or_updated_nodes=[node], new_or_updated_edges=[])
    
    results = relay_src.broadcast_sync_package(pkg, companion_graphs={"companion_01": companion_kg})
    assert results.get("companion_01") is True
    assert "app:camera" in companion_kg.nodes


# ==============================================================================
# 3. Macro Marketplace Hub Tests (Publishing, SemVer, Signing, Search)
# ==============================================================================

def test_macro_hub_publish_and_signature_verification(tmp_path: Path):
    hub_path = tmp_path / "macro_hub.json"
    hub = MacroMarketplaceHub(storage_path=hub_path)

    macro = WorkflowMacro(
        macro_id="macro_wifi_toggle",
        title="Toggle Wi-Fi Settings",
        description="Quickly turns Wi-Fi on or off",
        target_app="com.android.settings",
        parameters=["state"],
        steps=[WorkflowMacroStep(0, "tap", "id:wifi_switch", {"action": "{state}"})],
    )

    manifest = hub.publish_macro(macro=macro, version="1.0.0", author_id="dev_specialist", tags=["network", "wifi"])
    assert manifest.package_id == "pkg_macro_wifi_toggle_1_0_0"
    assert manifest.verify_signature(hub.hmac_secret) is True
    assert manifest.package_id in hub.packages


def test_macro_hub_tamper_detection(tmp_path: Path):
    hub_path = tmp_path / "macro_hub.json"
    hub = MacroMarketplaceHub(storage_path=hub_path)

    macro = WorkflowMacro(
        macro_id="macro_safe",
        title="Safe Macro",
        description="Safe automation",
        target_app="app",
        parameters=[],
        steps=[],
    )
    manifest = hub.publish_macro(macro=macro, version="1.0.0")

    # Read json directly and modify without updating signature
    with open(hub_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    data[0]["title"] = "Malicious Modified Title"
    with open(hub_path, "w", encoding="utf-8") as f:
        json.dump(data, f)

    # Re-instantiate hub; tampered package should be rejected
    hub2 = MacroMarketplaceHub(storage_path=hub_path)
    assert len(hub2.packages) == 0


def test_macro_hub_search_and_import(tmp_path: Path):
    hub_path = tmp_path / "macro_hub.json"
    hub = MacroMarketplaceHub(storage_path=hub_path)

    m1 = WorkflowMacro(macro_id="m1", title="Battery Saver Toggle", description="Controls battery saver", target_app="settings")
    m2 = WorkflowMacro(macro_id="m2", title="Send SMS", description="Sends message to contact", target_app="messages")

    hub.publish_macro(m1, version="1.0.0", tags=["battery", "power"])
    hub.publish_macro(m2, version="1.2.0", tags=["communication", "sms"])

    # Search by tag
    res_tag = hub.search_macros(tag="battery")
    assert len(res_tag) == 1
    assert res_tag[0].macro_id == "m1"

    # Search by keyword
    res_kw = hub.search_macros(query="sms")
    assert len(res_kw) == 1
    assert res_kw[0].macro_id == "m2"

    # Import
    imported = hub.import_macro(res_kw[0].package_id)
    assert imported is not None
    assert imported.title == "Send SMS"


# ==============================================================================
# 4. MCP Gateway Expansion Tests (25 Standard Tools Total)
# ==============================================================================

def test_mcp_phase16_tools_registered():
    assert len(_computer_use_tools) >= 25
    assert "aura_macro_adaptive_replay" in _computer_use_tools
    assert "aura_mesh_peer_discovery" in _computer_use_tools
    assert "aura_macro_hub_manage" in _computer_use_tools


def test_mcp_adaptive_replay_tool_execution(tmp_path: Path):
    rec_path = tmp_path / "macros.json"
    recorder = WorkflowMacroRecorder(store_path=rec_path)
    recorder.start_recording(macro_id="macro_test_adapt", title="Adaptive Test", target_app="app")
    recorder.record_action("tap", "btn_1", {"coordinates": [100, 100]})
    recorder.stop_recording()

    adaptive_engine = AdaptiveMacroEngine(recorder=recorder)
    tool = AuraMacroAdaptiveReplayTool(adaptive_engine=adaptive_engine)

    res = tool.execute(macro_id="macro_test_adapt", runtime_params={}, target="mobile")
    assert res.ok is True
    assert res.output["macro_id"] == "macro_test_adapt"
    assert res.output["status"] == "COMPLETED"


def test_mcp_mesh_peer_discovery_tool_execution():
    mesh_relay = LANMeshPeerRelay(local_device_id="desktop_node")
    tool = AuraMeshPeerDiscoveryTool(mesh_relay=mesh_relay)

    res_beacon = tool.execute(action="generate_beacon")
    assert res_beacon.ok is True
    assert res_beacon.output["peer_id"] == "desktop_node"

    res_status = tool.execute(action="status")
    assert res_status.ok is True
    assert res_status.output["local_device_id"] == "desktop_node"


def test_mcp_macro_hub_manage_tool_execution(tmp_path: Path):
    hub_path = tmp_path / "hub.json"
    rec_path = tmp_path / "recorder.json"
    hub = MacroMarketplaceHub(storage_path=hub_path)
    recorder = WorkflowMacroRecorder(store_path=rec_path)
    
    recorder.start_recording(macro_id="m_share", title="Shared Macro", target_app="settings")
    recorder.record_action("tap", "loc", {"coordinates": [200, 200]})
    recorder.stop_recording()

    tool = AuraMacroHubManageTool(hub=hub, recorder=recorder)

    # Publish
    res_pub = tool.execute(action="publish", macro_id="m_share", version="1.0.0")
    assert res_pub.ok is True
    assert res_pub.output["status"] == "PUBLISHED"
    pkg_id = res_pub.output["package"]["package_id"]

    # Search
    res_search = tool.execute(action="search", query="Shared")
    assert res_search.ok is True
    assert res_search.output["result_count"] >= 1

    # Import
    res_imp = tool.execute(action="import", package_id=pkg_id)
    assert res_imp.ok is True
    assert res_imp.output["status"] == "IMPORTED"
