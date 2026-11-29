"""
Tests for Standalone In-Process Android Phone Simulator (core/mobile_sim.py).

Verifies:
1. 1080x2400 Portrait Display Buffer & PIL screen rendering.
2. Accessibility Node Hierarchy tree parser & hit testing.
3. Dual-mode touch input (normalized [0..1000] and physical pixels).
4. Interactive screen navigation (tabs & swipe gestures).
5. Chat typing, drafts, and message delivery.
6. Settings toggles and state resets.
7. Live Call controls (mute, speaker, end).
8. P4 Distributed Sync packet canonical hashing & tampering detection.
9. Direct integration with Computer Use MobileTargetAdapter.
"""

from pathlib import Path
import pytest
from PIL import Image

from agent.computer_use_runtime import MobileTargetAdapter
from core.mobile_sim import AndroidPhoneSimulator, ScreenId, AccessibilityNode
from core.sync.models import SyncEvent, SyncEventType, compute_payload_hash


@pytest.fixture
def sim() -> AndroidPhoneSimulator:
    return AndroidPhoneSimulator(width=1080, height=2400, node_id="TEST_ANDROID_SIM")


def test_simulator_initialization_and_dimensions(sim: AndroidPhoneSimulator):
    assert sim.width == 1080
    assert sim.height == 2400
    assert sim.node_id == "TEST_ANDROID_SIM"
    assert sim.active_screen == ScreenId.ACTIONS
    assert sim.transformer.bounds.width == 1080
    assert sim.transformer.bounds.height == 2400


def test_render_all_screens(sim: AndroidPhoneSimulator):
    for screen in [ScreenId.ACTIONS, ScreenId.CHAT, ScreenId.CALL, ScreenId.SETTINGS]:
        sim.navigate_to(screen)
        img = sim.render()
        assert isinstance(img, Image.Image)
        assert img.size == (1080, 2400)
        assert img.mode == "RGB"
        assert len(sim.nodes) >= 10


def test_accessibility_node_hierarchy(sim: AndroidPhoneSimulator):
    tree = sim.get_accessibility_tree()
    assert tree["screen"] == ScreenId.ACTIONS.value
    assert tree["width"] == 1080
    assert tree["height"] == 2400
    assert "nodes" in tree

    nodes = tree["nodes"]
    assert "status_bar" in nodes
    assert "header_title" in nodes
    assert "tab_chat" in nodes
    assert "tab_call" in nodes
    assert "tab_actions" in nodes
    assert "tab_settings" in nodes

    # Verify status bar node structure
    sb = nodes["status_bar"]
    assert sb["clickable"] is False
    assert sb["bounds"] == [0, 0, 1080, 100]
    assert "09:41" in sb["text"]


def test_dual_mode_touch_tap_normalized_and_physical(sim: AndroidPhoneSimulator):
    # Normalized tap on Chat tab: normalized (150, 950) -> ~ (162, 2280)
    res_norm = sim.tap(150, 950, normalized=True)
    assert res_norm["success"] is True
    assert res_norm["target_node"] == "tab_chat"
    assert res_norm["action"] == "switch_screen_chat"
    assert sim.active_screen == ScreenId.CHAT

    # Physical tap on Settings tab: (900, 2300)
    res_phys = sim.tap(900, 2300, normalized=False)
    assert res_phys["success"] is True
    assert res_phys["target_node"] == "tab_settings"
    assert res_phys["action"] == "switch_screen_settings"
    assert sim.active_screen == ScreenId.SETTINGS


def test_swipe_navigation_between_screens(sim: AndroidPhoneSimulator):
    sim.navigate_to(ScreenId.CHAT)

    # Swipe left: CHAT -> CALL
    res1 = sim.swipe(800, 1000, 200, 1000, normalized=False)
    assert res1["success"] is True
    assert sim.active_screen == ScreenId.CALL

    # Swipe left: CALL -> ACTIONS
    res2 = sim.swipe(800, 1000, 200, 1000, normalized=False)
    assert res2["success"] is True
    assert sim.active_screen == ScreenId.ACTIONS

    # Swipe right: ACTIONS -> CALL
    res3 = sim.swipe(200, 1000, 800, 1000, normalized=False)
    assert res3["success"] is True
    assert sim.active_screen == ScreenId.CALL


def test_settings_toggles_and_reset(sim: AndroidPhoneSimulator):
    sim.navigate_to(ScreenId.SETTINGS)
    sim.render()

    initial_vad = sim.settings["vad_acceleration"]
    node = sim.find_node("switch_vad_acceleration")
    assert node is not None

    # Tap center of toggle
    l, t, r, b = node.bounds
    res = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res["success"] is True
    assert sim.settings["vad_acceleration"] != initial_vad

    # Reset state
    reset_node = sim.find_node("btn_reset_state")
    assert reset_node is not None
    rl, rt, rr, rb = reset_node.bounds
    sim.tap((rl + rr) // 2, (rt + rb) // 2, normalized=False)
    assert sim.settings["vad_acceleration"] is True


def test_chat_typing_and_sending(sim: AndroidPhoneSimulator):
    sim.navigate_to(ScreenId.CHAT)
    sim.render()

    initial_count = len(sim.chat_messages)

    # Focus chat input
    sim.tap(500, 2100, normalized=False)
    assert sim.is_input_focused is True

    # Type text
    sim.type_text("Running autonomous mobile test")
    assert sim.input_draft == "Running autonomous mobile test"

    # Tap send button (x: 950, y: 2120)
    res_send = sim.tap(950, 2120, normalized=False)
    assert res_send["action"] == "send_chat_message"
    assert sim.input_draft == ""
    assert len(sim.chat_messages) == initial_count + 2
    assert sim.chat_messages[-2]["text"] == "Running autonomous mobile test"


def test_live_call_controls(sim: AndroidPhoneSimulator):
    sim.navigate_to(ScreenId.CALL)
    sim.render()

    assert sim.call_active is True
    assert sim.call_muted is False

    # Mute
    sim.tap(220, 1900, normalized=False)
    assert sim.call_muted is True

    # Speaker
    init_spk = sim.call_speaker
    sim.tap(540, 1900, normalized=False)
    assert sim.call_speaker != init_spk

    # End Call
    sim.tap(860, 1900, normalized=False)
    assert sim.call_active is False


def test_p4_sync_packet_generation_and_verification(sim: AndroidPhoneSimulator):
    # 1. Create and send packet
    payload = {"status": "HEALTHY", "battery": 88, "active_features": ["duplex", "coordinates"]}
    event = sim.send_sync_event(
        event_type=SyncEventType.CAPABILITY_UPDATE.value,
        entity_type="MOBILE_DEVICE",
        entity_id="sim_phone_01",
        payload=payload,
    )

    assert event.origin_node_id == "TEST_ANDROID_SIM"
    assert event.verify_hash() is True
    assert len(event.payload_hash) == 64

    # 2. Receive valid packet
    ok, reason = sim.receive_sync_event(event)
    assert ok is True
    assert "accepted and verified" in reason

    # 3. Detect tampered packet
    tampered_event = SyncEvent(
        event_id="tampered_001",
        origin_node_id="MALICIOUS_NODE",
        event_type=SyncEventType.CAPABILITY_UPDATE.value,
        entity_type="MOBILE_DEVICE",
        entity_id="sim_phone_01",
        payload={"status": "FORGED"},
        payload_hash=event.payload_hash,  # Mismatched hash
    )
    ok_tampered, reason_tampered = sim.receive_sync_event(tampered_event)
    assert ok_tampered is False
    assert "Hash mismatch" in reason_tampered


def test_mobile_target_adapter_integration(sim: AndroidPhoneSimulator):
    adapter = MobileTargetAdapter(
        transformer=sim.transformer,
        capture_func=sim.capture_observation,
        tree_func=sim.get_accessibility_tree,
    )

    b64, mime, w, h, compact_tree = adapter.capture_observation()
    assert b64 is not None and len(b64) > 1000
    assert mime == "image/png"
    assert w == 1080
    assert h == 2400
    assert compact_tree is not None
    assert "Interactive UI Elements" in compact_tree
    assert "tab_chat" in compact_tree
    assert "tab_settings" in compact_tree
