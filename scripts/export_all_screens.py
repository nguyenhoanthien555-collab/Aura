"""
Export full-screen high-resolution views of all 4 Yuna Companion screens:
1. Cyber Control Deck (OP-1 Style)
2. Live Duplex Voice Call
3. Neural Chat
4. System Settings & NDK Toggles
And composite a 4K panoramic display gallery.
"""

import sys
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageDraw, ImageFont
from core.mobile_sim import AndroidPhoneSimulator, ScreenId


def _get_mono(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    font_path = "C:/Windows/Fonts/consolab.ttf" if bold else "C:/Windows/Fonts/consola.ttf"
    try:
        if Path(font_path).exists():
            return ImageFont.truetype(font_path, size)
    except Exception:
        pass
    try:
        return ImageFont.truetype("arial.ttf", size)
    except Exception:
        return ImageFont.load_default()


def main():
    print("=" * 70)
    print("EXPORTING ALL 4 FULL SCREENS OF YUNA COMPANION APP")
    print("=" * 70)

    sim = AndroidPhoneSimulator(width=1080, height=2400, node_id="AURA_OP1A_PHONE_01")
    sim.audio_vu_level = 9
    sim.audio_dbfs = -12.4

    # 1. Screen 1: Cyber Control Deck (ACTIONS)
    sim.navigate_to(ScreenId.ACTIONS)
    img_deck = sim.render()
    path_deck = Path("d:/YUNA/yuna_fullscreen_01_deck.png")
    img_deck.save(path_deck)
    print(f"[Screen 1] Cyber Control Deck saved: {path_deck} ({path_deck.stat().st_size:,} bytes)")

    # 2. Screen 2: Live Voice Call (CALL)
    sim.navigate_to(ScreenId.CALL)
    img_call = sim.render()
    path_call = Path("d:/YUNA/yuna_fullscreen_02_call.png")
    img_call.save(path_call)
    print(f"[Screen 2] Live Call saved: {path_call} ({path_call.stat().st_size:,} bytes)")

    # 3. Screen 3: Neural Chat (CHAT)
    sim.navigate_to(ScreenId.CHAT)
    img_chat = sim.render()
    path_chat = Path("d:/YUNA/yuna_fullscreen_03_chat.png")
    img_chat.save(path_chat)
    print(f"[Screen 3] Neural Chat saved: {path_chat} ({path_chat.stat().st_size:,} bytes)")

    # 4. Screen 4: Settings (SETTINGS)
    sim.navigate_to(ScreenId.SETTINGS)
    img_settings = sim.render()
    path_settings = Path("d:/YUNA/yuna_fullscreen_04_settings.png")
    img_settings.save(path_settings)
    print(f"[Screen 4] System Settings saved: {path_settings} ({path_settings.stat().st_size:,} bytes)")

    # 5. Composite Ultra-HD 4K Panoramic Showcase Gallery (3840 x 2160)
    pano_w, pano_h = 3840, 2160
    pano = Image.new("RGB", (pano_w, pano_h), (8, 9, 12))
    pdraw = ImageDraw.Draw(pano)

    # Top Header Bar
    pdraw.rectangle([0, 0, pano_w, 140], fill=(14, 16, 22), outline=(35, 40, 52), width=3)
    pdraw.text((60, 42), "YUNA // AUTONOMOUS COMPANION APP — COMPLETE 4-SCREEN HARDWARE SUITE", font=_get_mono(44, bold=True), fill=(245, 245, 247))
    pdraw.rounded_rectangle([3240, 36, 3760, 104], radius=10, fill=(35, 18, 12), outline=(255, 87, 34), width=2)
    pdraw.text((3275, 52), "SWISS INDUSTRIAL OP-1A", font=_get_mono(28, bold=True), fill=(255, 87, 34))

    # Scale and paste 4 screens side by side
    # Target dimensions per phone: width 820px, height 1822px
    phone_target_w = 820
    phone_target_h = int(2400 * (phone_target_w / 1080))  # 1822px
    start_y = 220
    gap = 100
    start_x = 90

    screens = [
        (img_deck, "01 // CYBER CONTROL DECK", "4-Zone Modular Hardware Synthesizer & Telemetry Matrix", (255, 87, 34)),
        (img_call, "02 // LIVE VOICE DUPLEX", "Pulsating Concentric Audio Orb & duplex-rs VAD", (0, 229, 255)),
        (img_chat, "03 // NEURAL CHAT STREAM", "Streaming Tokens, Code Fencing & Multi-Turn Context", (34, 197, 94)),
        (img_settings, "04 // DIAGNOSTICS & SETTINGS", "P4 Distributed Sync, JNI NDK & Rust Acceleration Toggles", (255, 179, 0)),
    ]

    for idx, (img, title, subtitle, accent_col) in enumerate(screens):
        x = start_x + idx * (phone_target_w + gap)
        thumb = img.resize((phone_target_w, phone_target_h), Image.Resampling.LANCZOS)

        # Phone Chassis Bezel with chamfered corners
        pdraw.rounded_rectangle([x - 12, start_y - 12, x + phone_target_w + 12, start_y + phone_target_h + 12],
                                radius=32, fill=(18, 18, 22), outline=(48, 52, 64), width=3)
        # Paste phone screen
        pano.paste(thumb, (x, start_y))

        # Bottom Annotation Card
        card_y1 = start_y + phone_target_h + 24
        card_y2 = card_y1 + 80
        pdraw.rounded_rectangle([x - 12, card_y1, x + phone_target_w + 12, card_y2], radius=10, fill=(16, 18, 24), outline=accent_col, width=2)
        pdraw.text((x + 8, card_y1 + 14), title, font=_get_mono(24, bold=True), fill=(245, 245, 247))
        pdraw.text((x + 8, card_y1 + 46), subtitle, font=_get_mono(18), fill=accent_col)

    path_pano = Path("d:/YUNA/yuna_app_quad_fullscreen_panorama.png")
    pano.save(path_pano)
    print(f"\n[Panorama Saved] 4K Ultra-HD Gallery: {path_pano} ({path_pano.stat().st_size:,} bytes)")
    print("=" * 70)


if __name__ == "__main__":
    main()
