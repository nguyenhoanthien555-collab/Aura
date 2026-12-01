"""
Hands-On Visual & Interaction Verification for YUNA Anthropic AI Companion Living Room Hub.
Quy Tắc Thép: Build -> Operate -> Inspect -> Evaluate -> Refine.

Renders and operates:
1. View 1: Living Room Sanctuary Home (Breathing Terracotta Orb, Time-Aware Greeting, Thought Sparks, Memory Glance, Action Dock).
2. View 2: Inline Expandable Dialogue Canvas (Seamless conversational canvas expanded over Living Room).
3. View 3: Under-The-Hood System & Crate Specs Sheet (11 Rust native engines, pass rates, latency benchmarks, developer switches).
4. View 4: Live Voice Link (Full-Duplex VAD audio orb & streaming telemetry).

Assembles a 2400x1400 Quad-Screen Proof Board: aura_companion_living_room_proof.png
and single viewport: simulated_companion_hub_viewport.png.
"""

from __future__ import annotations

import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.mobile_sim import (
    AndroidPhoneSimulator,
    ScreenId,
    CLAUDE_TERRACOTTA,
    CLAUDE_CREAM,
    CLAUDE_DARK,
    CLAUDE_SURFACE,
    CLAUDE_BORDER,
    _get_serif_font,
    _get_font,
    _draw_starburst,
)


def main():
    print(">>> [1/5] Initializing In-Process Mobile Phone Simulator...")
    sim = AndroidPhoneSimulator(width=1080, height=2400, node_id="YUNA_LIVING_ROOM")

    # Seed realistic companion conversation
    sim.chat_messages = [
        {"sender": "user", "text": "Can you verify our cognitive vector memory architecture?"},
        {
            "sender": "assistant",
            "text": "I have verified all 11 Rust engines. The SIMD-accelerated KNN search delivers sub-microsecond recall, and our canonical P4 ledger guarantees deterministic SHA-256 state synchronization across both desktop and mobile.",
        },
        {"sender": "user", "text": "Help me think through building an intimate AI companion interface."},
        {
            "sender": "assistant",
            "text": "A true companion space feels like a quiet sanctuary. We decouple raw server telemetry into an under-the-hood sheet, keeping the living room centered on warm presence, continuity sparks, and effortless voice dialogue.",
        },
    ]

    print(">>> [2/5] Operating View 1: Companion Living Room Hub (Sanctuary Home)...")
    sim.navigate_to(ScreenId.ACTIONS)
    sim.close_system_specs_sheet()
    sim.close_chat_composer()
    img_hub = sim.render().copy()

    # Save single full-resolution mobile viewport
    viewport_path = Path("d:/YUNA/simulated_companion_hub_viewport.png")
    img_hub.save(str(viewport_path), format="PNG")
    print(f"  - Saved simulated mobile viewport: {viewport_path}")

    print(">>> [3/5] Operating View 2: Inline Expandable Dialogue Canvas...")
    # Tap dock_input to open inline chat composer
    inp_node = sim.find_node("dock_input")
    if inp_node:
        l, t, r, b = inp_node.bounds
        sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
        print("  - Tapped dock_input -> Inline composer expanded.")
    sim.type_text("Crafting an intimate companion interface with Anthropic design language.")
    img_inline_chat = sim.render().copy()

    print(">>> [4/5] Operating View 3: Under-The-Hood System & Crate Specs Sheet...")
    # Close composer and tap header system specs pill
    sim.close_chat_composer()
    pill_node = sim.find_node("pill_system_specs")
    if pill_node:
        l, t, r, b = pill_node.bounds
        sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
        print("  - Tapped pill_system_specs -> Under-The-Hood Specs Sheet displayed.")
    # Exercise a toggle inside sheet
    sw_think = sim.find_node("switch_thinking_mode")
    if sw_think:
        l, t, r, b = sw_think.bounds
        sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
        print(f"  - Toggled thinking mode inside specs sheet -> Deep={sim.thinking_mode_deep}")
    img_specs = sim.render().copy()

    print(">>> [5/5] Operating View 4: Live Full-Duplex Voice Link...")
    # Close sheet and tap breathing orb to start voice call
    sim.close_system_specs_sheet()
    orb_node = sim.find_node("orb_presence")
    if orb_node:
        l, t, r, b = orb_node.bounds
        sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
        print(f"  - Tapped orb_presence -> Transitioned to {sim.active_screen.value}")
    sim.call_duration_seconds = 215
    sim.settings["continuous_listening"] = True
    img_voice = sim.render().copy()

    # -------------------------------------------------------------------------
    # Assemble 2400x1400 Quad-Screen Design Board
    # -------------------------------------------------------------------------
    print(">>> Assembling 2400x1400 Quad-Screen Proof Board...")
    board_w, board_h = 2400, 1400
    board = Image.new("RGB", (board_w, board_h), (20, 19, 18))  # Dark Obsidian Canvas
    draw = ImageDraw.Draw(board)

    font_title = _get_serif_font(38, bold=True)
    font_sub = _get_font(20, bold=False)
    font_col_title = _get_serif_font(22, bold=True)
    font_col_sub = _get_font(16, bold=False)
    font_badge = _get_font(18, bold=True)

    # Board Header
    _draw_starburst(draw, (80, 55), radius=22, fill=CLAUDE_TERRACOTTA)
    draw.text((115, 30), "YUNA AI COMPANION — LIVING ROOM & MESSAGING HUB", font=font_title, fill=CLAUDE_CREAM)
    draw.text(
        (115, 78),
        "Anthropic Claude Design System (Obsidian/Cream/Terracotta) • Living Presence Core • Rust-Driven Logic (temporal-rs, semantic-rs, duplex-rs)",
        font=font_sub,
        fill=(176, 174, 165),
    )

    # Status Pill
    badge_w, badge_h = 320, 48
    bx = board_w - badge_w - 60
    draw.rounded_rectangle([bx, 42, bx + badge_w, 42 + badge_h], radius=24, fill=(45, 28, 24), outline=CLAUDE_TERRACOTTA, width=1)
    _draw_starburst(draw, (bx + 26, 42 + 24), radius=9, fill=CLAUDE_TERRACOTTA)
    draw.text((bx + 46, 42 + 13), "ANTHROPIC COMPANION HUB", font=font_badge, fill=CLAUDE_TERRACOTTA)

    draw.line([(60, 120), (board_w - 60, 120)], fill=CLAUDE_BORDER, width=1)

    # 4 Viewport Columns
    col_w = 520
    col_h = 1155
    y_start = 145
    gap = 55
    x_offset = 60

    screens_data = [
        ("1. LIVING ROOM HUB", "Sanctuary Home • Breathing Core • Sparks", img_hub),
        ("2. INLINE DIALOGUE", "Expandable Canvas • Seamless Composer", img_inline_chat),
        ("3. UNDER-THE-HOOD SPECS", "11 Rust Crates • Pass Rates • Killswitch", img_specs),
        ("4. LIVE VOICE LINK", "Full-Duplex VAD • Breathing Audio Orb", img_voice),
    ]

    for idx, (col_title, col_subtitle, screen_img) in enumerate(screens_data):
        cx = x_offset + idx * (col_w + gap)

        # Column Title
        _draw_starburst(draw, (cx + 12, y_start + 14), radius=7, fill=CLAUDE_TERRACOTTA)
        draw.text((cx + 28, y_start), col_title, font=font_col_title, fill=CLAUDE_CREAM)
        draw.text((cx + 28, y_start + 30), col_subtitle, font=font_col_sub, fill=(160, 158, 150))

        # Downscale 1080x2400 -> ~486x1080 to fit inside 520x1155 card
        thumb_w = 486
        thumb_h = 1080
        thumb = screen_img.resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)

        # Phone frame outline
        frame_x = cx + (col_w - thumb_w) // 2
        frame_y = y_start + 65
        draw.rounded_rectangle(
            [frame_x - 3, frame_y - 3, frame_x + thumb_w + 3, frame_y + thumb_h + 3],
            radius=22,
            fill=(10, 10, 10),
            outline=CLAUDE_BORDER,
            width=2,
        )
        board.paste(thumb, (frame_x, frame_y))

    proof_board_path = Path("d:/YUNA/aura_companion_living_room_proof.png")
    board.save(str(proof_board_path), format="PNG")
    print(f"\n>>> [SUCCESS] Quad-Screen Proof Board saved to: {proof_board_path}")
    print(f"    Dimensions: {board.size[0]}x{board.size[1]} | Format: PNG")


if __name__ == "__main__":
    main()
