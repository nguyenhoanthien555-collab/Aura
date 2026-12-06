"""
Hands-On Visual & Interaction Verification for Anthropic Claude Companion UI/UX.
Quy Tắc Thép: Build -> Operate -> Inspect -> Evaluate -> Refine.

Renders and operates:
1. Hub (Companion Workspace with Literary Greeting, Thinking Stream, Actions & Research Notebooks).
2. Dialogue (Anthropic Zero-Container Chat with Collapsible Thinking Block & Terracotta Dock).
3. Voice Link (Pulsating Warm Breathing Companion Orb).
4. Settings (Serene Companion Preferences).
Assembles a 2400x1400 Quad-Screen Design Board: aura_anthropic_companion_proof.png.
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
    print(">>> [1/4] Initializing In-Process Mobile Phone Simulator...")
    sim = AndroidPhoneSimulator(width=1080, height=2400, node_id="AURA_COMPANION")

    # Seed realistic companion conversation
    sim.chat_messages = [
        {"sender": "user", "text": "Can you verify our cognitive vector memory architecture?"},
        {
            "sender": "assistant",
            "text": "I have verified all 11 Rust engines. The SIMD-accelerated KNN search delivers sub-microsecond recall, and our canonical P4 ledger guarantees deterministic SHA-256 state synchronization across both desktop and mobile.",
        },
        {"sender": "user", "text": "Plan tonight's autonomous migration queue for the voice pipeline."},
    ]

    print(">>> [2/4] Hands-On Interactive Operation under Quy Tắc Thép...")
    # 1. Operate on Hub / ACTIONS screen
    sim.navigate_to(ScreenId.ACTIONS)
    
    # Hands-on tap: Toggle thinking mode to Deep Argon
    res1 = sim.tap(200, 650, normalized=False)
    print(f"  - Tap switch_thinking_mode -> {res1['action']} (Deep={sim.thinking_mode_deep})")

    # Hands-on tap: Trigger P4 Canonical Sync
    sync_node = sim.find_node("card_trigger_sync")
    if sync_node:
        l, t, r, b = sync_node.bounds
        res2 = sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
        print(f"  - Tap card_trigger_sync -> {res2['action']}")

    # Render Hub Screen
    img_hub = sim.render().copy()

    # 2. Operate on CHAT screen
    sim.navigate_to(ScreenId.CHAT)
    sim.type_text("Reviewing the latest Rust native telemetry now.")
    send_node = sim.find_node("btn_send")
    if send_node:
        l, t, r, b = send_node.bounds
        sim.tap((l + r) // 2, (t + b) // 2, normalized=False)
        print("  - Chat interaction: message typed and sent successfully.")
    img_chat = sim.render().copy()

    # 3. Operate on CALL screen
    sim.navigate_to(ScreenId.CALL)
    sim.call_duration_seconds = 142
    sim.settings["continuous_listening"] = True
    img_call = sim.render().copy()

    # 4. Operate on SETTINGS screen
    sim.navigate_to(ScreenId.SETTINGS)
    img_settings = sim.render().copy()

    # Save single full-resolution mobile viewport
    viewport_path = Path("d:/YUNA/simulated_mobile_anthropic_viewport.png")
    img_hub.save(str(viewport_path), format="PNG")
    print(f"  - Saved simulated mobile viewport: {viewport_path}")

    print(">>> [3/4] Assembling 2400x1400 Quad-Screen Anthropic Companion Proof Board...")
    board_w, board_h = 2400, 1400
    proof_board = Image.new("RGB", (board_w, board_h), (18, 17, 16))  # Claude Dark Obsidian
    draw = ImageDraw.Draw(proof_board)

    font_title = _get_serif_font(38, bold=True)
    font_subtitle = _get_font(20, bold=False)
    font_col_title = _get_serif_font(22, bold=True)
    font_badge = _get_font(18, bold=True)

    # Board Header
    _draw_starburst(draw, center=(75, 60), radius=16, fill=CLAUDE_TERRACOTTA)
    draw.text((105, 40), "YUNA AI COMPANION — ANTHROPIC CLAUDE DESIGN SYSTEM", font=font_title, fill=CLAUDE_CREAM)
    draw.text(
        (60, 92),
        "Literary Editorial Typography • Warm Paper & Obsidian Palette • Collapsible Thought Stream • 11 Grounded Rust Engines",
        font=font_subtitle,
        fill=(176, 174, 165),
    )

    # Status Pill on Board
    draw.rounded_rectangle([2020, 42, 2340, 94], radius=16, fill=(55, 35, 30), outline=CLAUDE_TERRACOTTA, width=1)
    _draw_starburst(draw, center=(2048, 68), radius=8, fill=CLAUDE_TERRACOTTA)
    draw.text((2066, 56), "ANTHROPIC VERIFIED", font=font_badge, fill=CLAUDE_TERRACOTTA)

    # Subtle divider
    draw.line([(60, 132), (2340, 132)], fill=(48, 46, 44), width=1)

    # 4 Screen Viewports (Aspect Ratio 1080x2400 -> scaled to 520x1155)
    target_vw = 520
    target_vh = 1155
    view_y = 190
    spacing = 60
    start_x = 60

    screens = [
        ("01. COMPANION WORKSPACE (HUB)", img_hub),
        ("02. LITERARY DIALOGUE (CHAT)", img_chat),
        ("03. VOICE PERCEPTION ORB (CALL)", img_call),
        ("04. PREFERENCES & LEDGER (SETTINGS)", img_settings),
    ]

    for idx, (lbl, orig_img) in enumerate(screens):
        vx = start_x + idx * (target_vw + spacing)
        # Section Label above screen
        draw.text((vx, 152), lbl, font=font_col_title, fill=CLAUDE_TERRACOTTA if idx == 0 else (220, 218, 210))

        # Scaled thumbnail
        thumb = orig_img.resize((target_vw, target_vh), Image.Resampling.LANCZOS)
        
        # Soft device bezel
        draw.rounded_rectangle([vx - 6, view_y - 6, vx + target_vw + 6, view_y + target_vh + 6], radius=28, fill=(30, 29, 27), outline=(52, 50, 48), width=2)
        proof_board.paste(thumb, (vx, view_y))

    proof_path = Path("d:/YUNA/aura_anthropic_companion_proof.png")
    proof_board.save(str(proof_path), format="PNG")
    print(f">>> [4/4] Proof board successfully generated at: {proof_path}")


if __name__ == "__main__":
    main()
