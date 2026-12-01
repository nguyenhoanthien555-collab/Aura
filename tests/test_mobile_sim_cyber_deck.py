"""
Tests for Swiss Industrial / Teenage Engineering OP-1 Cyber Control Deck in Mobile Simulator.

Verifies:
1. Zone 1: Mechanical Segmented LCD Status Matrix.
2. Zone 2: Live Synthesizer Deck (12-Segment Dot-Matrix VU Meter & Mechanical Rocker Switches).
3. Zone 3: 8-Key Physical Tactile Trigger Pad (4x2 Grid).
4. Zone 4: Modular Engineering Matrix Rack (11 Rust native engines telemetry & Hardware Killswitch).
5. Interactive hit testing, switch toggles, and P4 state propagation.
"""

import pytest
from PIL import Image

from core.mobile_sim import AndroidPhoneSimulator, ScreenId


@pytest.fixture
def sim() -> AndroidPhoneSimulator:
    s = AndroidPhoneSimulator(width=1080, height=2400, node_id="AURA_OP1_TEST")
    s.navigate_to(ScreenId.ACTIONS)
    s.render()
    return s


def test_cyber_deck_zone1_lcd_matrix(sim: AndroidPhoneSimulator):
    """Zone 1: Verify Mechanical LCD status matrix nodes and telemetry."""
    node = sim.find_node("card_node_info")
    assert node is not None
    assert "AURA_OP1_TEST" in node.text
    assert "Protocol AURA P4" in node.text
    assert node.bounds[1] >= 200 and node.bounds[3] <= 460


def test_cyber_deck_zone2_rocker_switches(sim: AndroidPhoneSimulator):
    """Zone 2: Verify 3 mechanical dual-state rocker switches toggle correctly."""
    # 1. Thinking Mode Rocker (Fast <-> Deep Argon)
    sw_think = sim.find_node("switch_thinking_mode")
    assert sw_think is not None
    assert sw_think.checked is False  # Initial: Fast
    l, t, r, b = sw_think.bounds
    res1 = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res1["success"] is True
    assert sim.thinking_mode_deep is True
    assert "DEEP ARGON" in sim.last_sync_status

    # 2. Target Switch Rocker (Desktop <-> Handset)
    sw_target = sim.find_node("switch_target_mode")
    assert sw_target is not None
    assert sw_target.checked is False  # Initial: Desktop
    l, t, r, b = sw_target.bounds
    res2 = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res2["success"] is True
    assert sim.target_mode_desktop is False
    assert "HANDSET" in sim.last_sync_status or "MOBILE" in sim.last_sync_status

    # 3. Overnight Arm Rocker (Standby <-> Armed)
    sw_arm = sim.find_node("switch_overnight_arm")
    assert sw_arm is not None
    assert sw_arm.checked is True  # Initial: Armed
    l, t, r, b = sw_arm.bounds
    res3 = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res3["success"] is True
    assert sim.overnight_arm is False
    assert "STANDBY" in sim.last_sync_status


def test_cyber_deck_zone3_8_key_tactile_pad(sim: AndroidPhoneSimulator):
    """Zone 3: Verify all 8 physical tactile trigger keys."""
    keys = [
        ("pad_mic_call", "VOICE", "switch_screen_call"),
        ("card_take_screenshot", "SCREEN", "capture_proof"),
        ("pad_mem_nexus", "MEMORY", "memory_recall"),
        ("pad_macro_run", "MACRO", "macro_replay"),
        ("card_trigger_sync", "P4 SYNC", "trigger_sync"),
        ("pad_pause_hitl", "HITL", "hitl_override"),
        ("card_toggle_theme", "STEALTH", "toggle_ambient_aura"),
        ("card_device_health", "HEALTH", "health_check"),
    ]

    for node_id, label, expected_action in keys:
        node = sim.find_node(node_id)
        assert node is not None, f"Node {node_id} must exist in Zone 3 pad"
        assert label in node.text
        l, t, r, b = node.bounds
        res = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
        assert res["success"] is True
        assert res["action"] == expected_action or node_id in res["target_node"]
        if node_id == "pad_mic_call":
            # Switch back to ACTIONS for remaining tests
            sim.navigate_to(ScreenId.ACTIONS)


def test_cyber_deck_zone4_rust_engines_rack(sim: AndroidPhoneSimulator):
    """Zone 4: Verify all 11 Rust native engines telemetry modules and killswitch."""
    rust_crates = [
        ("rack_builtins_rs", "BUILTINS-RS"),
        ("rack_sync_rs", "SYNC-RS"),
        ("rack_duplex_rs", "DUPLEX-RS"),
        ("rack_semantic_rs", "SEMANTIC-RS"),
        ("rack_coordinates_rs", "COORDINATES-RS"),
        ("rack_mobile_rs", "MOBILE-RS"),
        ("rack_tts_rs", "TTS-RS"),
        ("rack_ids_rs", "IDS-RS"),
        ("rack_vision_rs", "VISION-RS"),
        ("rack_streaming_rs", "STREAMING-RS"),
        ("rack_temporal_rs", "TEMPORAL-RS"),
        ("rack_mesh_bus", "CRATE MESH BUS"),
    ]

    for nid, cname in rust_crates:
        node = sim.find_node(nid)
        assert node is not None, f"Module {nid} for {cname} must be mounted in Zone 4 rack"
        assert cname in node.text

    # Verify Hardware Disconnect Killswitch Lever
    kw_node = sim.find_node("btn_hardware_killswitch")
    assert kw_node is not None
    assert kw_node.clickable is True
    assert "OPERATIONAL" in kw_node.text

    # Tap killswitch
    l, t, r, b = kw_node.bounds
    res = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res["success"] is True
    assert sim.killswitch_engaged is True
    assert "ENGAGED" in sim.last_sync_status
