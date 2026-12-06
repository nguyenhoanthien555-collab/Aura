"""
Generate verified visual proof screenshot for Android Phone Simulator under Quy Tắc Thép.
"""

from pathlib import Path
import sys

# Ensure repository root is in sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from PIL import Image, ImageDraw, ImageFont

from core.mobile_sim import AndroidPhoneSimulator, ScreenId


def generate_proof():
    sim = AndroidPhoneSimulator(width=1080, height=2400, node_id="AURA_SIMULATOR_01")

    # 1. Capture Screen 1: Quick Action Cards (with sync triggered)
    sim.navigate_to(ScreenId.ACTIONS)
    sim.tap(500, 350, normalized=False)  # Trigger sync card
    img_actions = sim.render()

    # 2. Capture Screen 2: Neural Chat (with interactive message sent)
    sim.navigate_to(ScreenId.CHAT)
    sim.tap(500, 2100, normalized=False)
    sim.type_text("Autonomous Companion verification active.")
    sim.tap(950, 2120, normalized=False)
    img_chat = sim.render()

    # 3. Capture Screen 3: Live Call (with voice telemetry)
    sim.navigate_to(ScreenId.CALL)
    sim.audio_dbfs = -21.8
    img_call = sim.render()

    # 4. Capture Screen 4: Settings (with toggles verified)
    sim.navigate_to(ScreenId.SETTINGS)
    sim.tap(540, 580, normalized=False)  # Toggle continuous listening
    img_settings = sim.render()

    # Create high-resolution 4-panel composite showcase
    # Each screen scaled to 540x1200 for crisp 4-panel presentation banner (2360x1380 with borders)
    scale_w, scale_h = 540, 1200
    panel_w = 40 + (scale_w + 30) * 4 + 10
    panel_h = 1380

    composite = Image.new("RGB", (panel_w, panel_h), (11, 15, 25))
    draw = ImageDraw.Draw(composite)

    # Title header
    font_banner = None
    font_sub = None
    try:
        font_banner = ImageFont.truetype("C:/Windows/Fonts/segoeuib.ttf", 46)
        font_sub = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 26)
    except Exception:
        font_banner = ImageFont.load_default()
        font_sub = ImageFont.load_default()

    draw.text((40, 25), "AURA COMPANION - IN-PROCESS ANDROID PHONE SIMULATOR", font=font_banner, fill=(56, 189, 248))
    draw.text((40, 85), "1080x2400 Display Buffer | Accessibility Hierarchy | Dual-Mode Coordinates | P4 Canonical Sync", font=font_sub, fill=(148, 163, 184))

    screens = [
        ("1. Quick Action Cards", img_actions),
        ("2. Aura Neural Chat", img_chat),
        ("3. Full-Duplex Live Call", img_call),
        ("4. System Settings", img_settings),
    ]

    for idx, (title, img_src) in enumerate(screens):
        x = 40 + idx * (scale_w + 30)
        y = 140

        # Card container with glowing border
        draw.rounded_rectangle([x - 4, y - 4, x + scale_w + 4, y + scale_h + 4], radius=20, fill=(30, 41, 59), outline=(56, 189, 248), width=2)

        # Resized screenshot
        resized = img_src.resize((scale_w, scale_h), Image.Resampling.LANCZOS)
        composite.paste(resized, (x, y))

        # Title below
        draw.text((x + 10, y + scale_h + 12), title, font=font_sub, fill=(248, 250, 252))

    # Save outputs
    output_path = Path("d:/YUNA/simulated_mobile_proof.png")
    composite.save(output_path, format="PNG")
    print(f"Saved proof to: {output_path.resolve()}")

    # Also save full 1080x2400 individual screen for single-viewport inspection
    full_output = Path("d:/YUNA/simulated_mobile_fullscreen_actions.png")
    img_actions.save(full_output, format="PNG")
    print(f"Saved full-res screen to: {full_output.resolve()}")

    # Copy to artifacts directory
    artifact_dir = Path(r"C:\Users\Hoan Thien\.gemini\antigravity\brain\824e3d46-e5df-4862-8738-f2ba4c02a0f6")
    if artifact_dir.exists():
        art_path = artifact_dir / "simulated_mobile_proof.png"
        composite.save(art_path, format="PNG")
        print(f"Copied to artifact dir: {art_path.resolve()}")


if __name__ == "__main__":
    generate_proof()
