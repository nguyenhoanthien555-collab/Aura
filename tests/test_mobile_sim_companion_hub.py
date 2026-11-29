"""
Unit test suite for YUNA Anthropic Claude AI Companion Living Room Hub (Sanctuary).

Verifies:
1. Zone 1: Warm Presence Core & Living Breathing Orb (voice call trigger).
2. Zone 2: Continuity Horizon & Thought Sparks (Resume dialogue & Evening reflection).
3. Zone 3: Ambient Chronicle / Memory Glance ("What I hold about you").
4. Zone 4: Tactile Action Dock (Vision Lens, Inline Input Capsule, Hero Voice Orb).
5. Inline Expandable Dialogue Canvas (typing, sending, and collapsing).
6. Under-The-Hood System Specs Sheet (11 Rust native crates, pass rates, and toggles).
7. Rust-driven temporal greeting computation across parts of day.
"""

import pytest
from PIL import Image

from core.mobile_sim import AndroidPhoneSimulator, ScreenId, _compute_greeting


@pytest.fixture
def sim() -> AndroidPhoneSimulator:
    s = AndroidPhoneSimulator(width=1080, height=2400, node_id="AURA_LIVING_ROOM_TEST")
    s.navigate_to(ScreenId.ACTIONS)
    s.render()
    return s


def test_companion_living_room_presence_orb(sim: AndroidPhoneSimulator):
    """Verify Zone 1 Presence Core and breathing orb voice call trigger."""
    orb = sim.find_node("orb_presence")
    assert orb is not None
    assert orb.clickable is True
    assert "Yuna Living Breathing Core" in orb.text
    assert orb.bounds == (360, 260, 720, 620)

    # Tapping orb directly switches to Voice Link (ScreenId.CALL)
    l, t, r, b = orb.bounds
    res = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res["success"] is True
    assert res["action"] == "switch_screen_call"
    assert sim.active_screen == ScreenId.CALL


def test_companion_continuity_thought_sparks(sim: AndroidPhoneSimulator):
    """Verify Zone 2 Thought Sparks (Resume Thread & Reflection)."""
    # 1. Resume Recent Thread Spark
    spark1 = sim.find_node("spark_resume")
    assert spark1 is not None
    assert spark1.clickable is True
    assert "Autonomous Agent Craftsmanship" in spark1.text

    # Tap resume spark -> expands inline composer with prompt draft
    l, t, r, b = spark1.bounds
    res1 = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res1["success"] is True
    assert res1["action"] == "open_spark_resume"
    assert sim.chat_composer_expanded is True
    assert "autonomous agent craftsmanship" in sim.input_draft.lower()

    # Collapse composer
    sim.close_chat_composer()
    assert sim.chat_composer_expanded is False

    # 2. Evening Reflection Spark
    spark2 = sim.find_node("spark_reflect")
    assert spark2 is not None
    assert spark2.clickable is True
    assert "What brought you clarity" in spark2.text

    l, t, r, b = spark2.bounds
    res2 = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res2["success"] is True
    assert res2["action"] == "open_spark_reflect"
    assert sim.chat_composer_expanded is True
    assert "clarity today" in sim.input_draft.lower()


def test_companion_memory_glance(sim: AndroidPhoneSimulator):
    """Verify Zone 3 Ambient Chronicle Memory Glance and Header Badge."""
    # 1. Memory Card
    mem_card = sim.find_node("card_memory_glance")
    assert mem_card is not None
    assert mem_card.clickable is True
    assert "14 Memory Anchors" in mem_card.text

    l, t, r, b = mem_card.bounds
    res = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res["success"] is True
    assert res["action"] == "open_memory_vault"
    assert "Memory Vault" in sim.last_sync_status

    # 2. Header Memory Vault Badge
    badge_vault = sim.find_node("badge_memory_vault")
    assert badge_vault is not None
    assert badge_vault.clickable is True
    assert "14 Anchors" in badge_vault.text


def test_companion_action_dock_lens_input_voice(sim: AndroidPhoneSimulator):
    """Verify Zone 4 Tactile Action Dock (Lens, Input Capsule, Hero Voice Orb)."""
    # 1. Vision Lens
    lens = sim.find_node("dock_lens")
    assert lens is not None
    assert lens.clickable is True
    l, t, r, b = lens.bounds
    res_lens = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res_lens["success"] is True
    assert res_lens["action"] == "capture_proof"
    assert "Vision Proof" in sim.last_sync_status

    # 2. Inline Input Capsule
    inp = sim.find_node("dock_input")
    assert inp is not None
    assert inp.clickable is True
    l, t, r, b = inp.bounds
    res_inp = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res_inp["success"] is True
    assert res_inp["action"] == "toggle_chat_composer"
    assert sim.chat_composer_expanded is True

    sim.close_chat_composer()

    # 3. Hero Voice Orb
    voice_hero = sim.find_node("dock_voice_hero")
    assert voice_hero is not None
    assert voice_hero.clickable is True
    l, t, r, b = voice_hero.bounds
    res_v = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res_v["success"] is True
    assert res_v["action"] == "switch_screen_call"
    assert sim.active_screen == ScreenId.CALL


def test_inline_composer_sheet_interaction(sim: AndroidPhoneSimulator):
    """Verify typing, sending messages, and collapsing the inline dialogue canvas."""
    # Expand composer
    sim.open_chat_composer()
    sim.render()
    assert sim.chat_composer_expanded is True

    # Type reflection
    initial_count = len(sim.chat_messages)
    sim.type_text("Crafting an intimate companion interface.")
    assert "Crafting an intimate companion interface." in sim.input_draft

    # Send message via btn_send
    btn_send = sim.find_node("btn_send")
    assert btn_send is not None
    l, t, r, b = btn_send.bounds
    res_send = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res_send["success"] is True
    assert res_send["action"] == "send_chat_message"
    assert len(sim.chat_messages) == initial_count + 2
    assert sim.input_draft == ""

    # Collapse via btn_collapse_composer
    btn_col = sim.find_node("btn_collapse_composer")
    assert btn_col is not None
    l, t, r, b = btn_col.bounds
    res_col = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res_col["success"] is True
    assert res_col["action"] == "collapse_chat_composer"
    assert sim.chat_composer_expanded is False


def test_under_the_hood_specs_sheet_interaction(sim: AndroidPhoneSimulator):
    """Verify opening, inspecting 11 Rust crates, and closing the Under-The-Hood Specs Sheet."""
    # Ensure sheet is closed initially
    assert sim.system_specs_sheet_open is False

    # Header pill triggers sheet open
    pill = sim.find_node("pill_system_specs")
    assert pill is not None
    l, t, r, b = pill.bounds
    res_open = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res_open["success"] is True
    assert res_open["action"] == "toggle_system_specs_sheet"
    assert sim.system_specs_sheet_open is True

    # Check 11 Rust crates are rendered inside the open sheet
    assert sim.find_node("rack_builtins_rs") is not None
    assert sim.find_node("rack_sync_rs") is not None
    assert sim.find_node("rack_duplex_rs") is not None
    assert sim.find_node("rack_semantic_rs") is not None
    assert sim.find_node("rack_coordinates_rs") is not None
    assert sim.find_node("rack_mobile_rs") is not None
    assert sim.find_node("rack_tts_rs") is not None
    assert sim.find_node("rack_ids_rs") is not None
    assert sim.find_node("rack_vision_rs") is not None
    assert sim.find_node("rack_streaming_rs") is not None
    assert sim.find_node("rack_temporal_rs") is not None

    # Close sheet via sheet_specs_close
    btn_close = sim.find_node("sheet_specs_close")
    assert btn_close is not None
    l, t, r, b = btn_close.bounds
    res_close = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
    assert res_close["success"] is True
    assert res_close["action"] == "close_system_specs_sheet"
    assert sim.system_specs_sheet_open is False


def test_rust_temporal_greeting_logic():
    """Verify time-of-day greeting generation across 4 parts of day using temporal logic."""
    # Morning
    sal_m, whisp_m, st_m = _compute_greeting("08:30", "Thien")
    assert "Good morning, Thien." in sal_m
    assert "Morning Focus" in st_m

    # Afternoon
    sal_a, whisp_a, st_a = _compute_greeting("14:15", "Thien")
    assert "Good afternoon, Thien." in sal_a
    assert "Active Sanctuary" in st_a

    # Evening
    sal_e, whisp_e, st_e = _compute_greeting("19:45", "Thien")
    assert "Good evening, Thien." in sal_e
    assert "Evening Sanctuary" in st_e

    # Night
    sal_n, whisp_n, st_n = _compute_greeting("23:10", "Thien")
    assert "Rest well, Thien." in sal_n
    assert "Night Sanctuary" in st_n
