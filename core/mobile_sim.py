"""
Standalone In-Process Android Phone Simulator for Aura Mobile Companion.

Simulates a complete Android Companion device environment without requiring
a physical ADB connection or heavy external emulator:
1. 1080x2400 portrait display buffer with PIL-rendered UI screens:
   - Aura Settings (toggles, status, NDK switches)
   - Chat (interactive message history and input bar)
   - Live Call (duplex audio orb, VAD telemetry, call controls)
   - Quick Action Cards (grid of interactive system cards)
2. Accessibility Node Hierarchy tree parser conforming to Android Accessibility:
   - Generates compact UI tree with IDs, class names, bounds, and states.
   - Dynamic hit testing and element discovery.
3. Dual-mode touch input:
   - Accepts normalized coordinates [0..1000] (Anthropic/Computer Use standard)
     or raw physical pixels [0..1080, 0..2400].
   - Translates coordinates using coordinates_rs (Rust accelerated).
   - Simulates taps, swipes, text entry, and hardware key events.
4. Simulated P4 Distributed Sync Packet transmission:
   - Deterministic canonical JSON sorting and SHA-256 cryptographic hashing
     matching CanonicalJson and sync_rs.
5. Adapter bridge for Computer Use Runtime (MobileTargetAdapter).
"""

from __future__ import annotations

import base64
import io
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageFont

from core.coordinates import CoordinateTransformer, ScreenBounds
from core.sync.models import (
    SyncEvent,
    SyncEventType,
    SyncNodeType,
    canonical_json,
    compute_payload_hash,
)

try:
    import temporal_rs as _rust_temporal
except ImportError:
    _rust_temporal = None

# -----------------------------------------------------------------------------
# Anthropic Claude Design System Tokens (Warm, Literary, Human-Centric Companion)
# -----------------------------------------------------------------------------
CLAUDE_CREAM = (250, 249, 245)          # #FAF9F5 - Warm Paper / Bone Canvas (Light)
CLAUDE_DARK = (24, 23, 22)              # #181716 - Warm Espresso Obsidian Canvas (Dark)
CLAUDE_SURFACE = (31, 30, 29)           # #1F1E1D - Warm elevated card surface
CLAUDE_SURFACE_ALT = (40, 39, 37)       # #282725 - Subtle card inner well
CLAUDE_SURFACE_LIGHT = (245, 244, 239)  # #F5F4EF - Warm Card Surface (Light)
CLAUDE_BORDER = (52, 50, 48)            # #343230 - Delicate warm hairline border
CLAUDE_BORDER_SUBTLE = (38, 36, 35)     # #262423 - Subdued inner border
CLAUDE_BORDER_ACTIVE = (217, 119, 87)   # #D97757 - Terracotta active border
CLAUDE_TERRACOTTA = (217, 119, 87)      # #D97757 - Signature Anthropic Clay / Terracotta Accent
CLAUDE_TERRACOTTA_TINT = (55, 35, 30)   # #37231E - Soft warm terracotta wash
CLAUDE_AMBER = (217, 119, 6)            # #D97706 - Warm honey amber
CLAUDE_SAGE = (85, 166, 112)            # #55A670 - Muted serene sage (online/synced)
CLAUDE_CORAL = (226, 107, 74)           # #E26B4A - Warm coral
CLAUDE_ROSE = (220, 70, 70)             # #DC4646 - Warm crimson

# Semantic Base Mappings (Warm Anthropic Companion Theme)
BG_MAIN = CLAUDE_DARK
BG_SURFACE = CLAUDE_SURFACE
BG_SURFACE_ALT = CLAUDE_SURFACE_ALT
BG_ACCENT_DIM = (36, 34, 32)
BORDER_COLOR = CLAUDE_BORDER
BORDER_ACTIVE = CLAUDE_TERRACOTTA

TEXT_PRIMARY = (250, 249, 245)          # #FAF9F5 - Pure literary warm cream
TEXT_SECONDARY = (176, 174, 165)        # #B0AEA5 - Warm stone secondary
TEXT_MUTED = (117, 115, 108)            # #75736C - Quiet muted text

COLOR_CYAN = (120, 190, 210)            # Calm soft sky
COLOR_EMERALD = CLAUDE_SAGE             # Serene sage
COLOR_PURPLE = (168, 130, 210)          # Soft lavender
COLOR_ROSE = CLAUDE_ROSE
COLOR_AMBER = CLAUDE_AMBER
COLOR_ORANGE = CLAUDE_TERRACOTTA
COLOR_LIME = (150, 185, 90)             # Warm olive sage

# Retain backward-compatible TE hardware tokens mapped to warm Claude tokens
TE_BLACK = CLAUDE_DARK
TE_PANEL = CLAUDE_SURFACE
TE_PANEL_ALT = CLAUDE_SURFACE_ALT
TE_WELL = (20, 19, 18)
TE_BEVEL_LIGHT = (65, 63, 60)
TE_BEVEL_DARK = (28, 27, 26)
TE_ORANGE = CLAUDE_TERRACOTTA
TE_AMBER = CLAUDE_AMBER
TE_ACID_LIME = (150, 185, 90)
TE_CYAN = (120, 190, 210)
TE_LCD_BG = (28, 27, 25)
TE_LCD_FG = (220, 215, 200)
TE_LCD_DIM = (70, 68, 64)
TE_WHITE = (250, 249, 245)
TE_ASH = (176, 174, 165)
TE_DARK_ASH = (117, 115, 108)


def _get_font(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Load system font with graceful fallback and full Unicode/Vietnamese support."""
    font_path = "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf"
    try:
        if Path(font_path).exists():
            return ImageFont.truetype(font_path, size)
    except Exception:
        pass
    for fb in ["C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/calibri.ttf", "arial.ttf"]:
        try:
            return ImageFont.truetype(fb, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _get_serif_font(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Load literary serif font (Times / Anthropic Serif) with full Vietnamese diacritics support."""
    font_path = "C:/Windows/Fonts/timesbd.ttf" if bold else "C:/Windows/Fonts/times.ttf"
    try:
        if Path(font_path).exists():
            return ImageFont.truetype(font_path, size)
    except Exception:
        pass
    return _get_font(size, bold=bold)


def _get_mono_font(size: int, bold: bool = False) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """Load monospace font for technical telemetry and LCD readouts."""
    font_path = "C:/Windows/Fonts/consolab.ttf" if bold else "C:/Windows/Fonts/consola.ttf"
    try:
        if Path(font_path).exists():
            return ImageFont.truetype(font_path, size)
    except Exception:
        pass
    return _get_font(size, bold=bold)


def _draw_starburst(
    draw: ImageDraw.ImageDraw,
    center: tuple[int, int],
    radius: int = 14,
    fill: tuple[int, int, int] = CLAUDE_TERRACOTTA,
) -> None:
    """Draw crisp Anthropic-style 4-point organic starburst emblem (vector polygon)."""
    cx, cy = center
    r_out = radius
    r_in = max(2, int(radius * 0.32))
    points = [
        (cx, cy - r_out),
        (cx + r_in, cy - r_in),
        (cx + r_out, cy),
        (cx + r_in, cy + r_in),
        (cx, cy + r_out),
        (cx - r_in, cy + r_in),
        (cx - r_out, cy),
        (cx - r_in, cy - r_in),
    ]
    draw.polygon(points, fill=fill)


def _draw_smooth_presence_orb(
    base_img: Image.Image,
    center: tuple[int, int],
    radius: int = 195,
    scale: int = 4,
    is_call: bool = False,
) -> None:
    """
    Renders silky smooth, anti-aliased concentric radiant presence aura and
    breathing core onto base_img using 4x super-sampled Lanczos downsampling.
    Eliminates all stair-step pixelation on circular edges.
    """
    cx, cy = center
    scratch_r = radius + 60
    sw = scratch_r * 2 * scale
    scratch = Image.new("RGBA", (sw, sw), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(scratch, "RGBA")
    scx, scy = sw // 2, sw // 2

    if is_call:
        radii_widths = [
            (360, 3, (65, 42, 36, 180)),
            (280, 4, (95, 52, 42, 210)),
            (200, 6, (140, 70, 52, 240)),
        ]
        core_r = 135
    else:
        radii_widths = [
            (195, 3, (60, 38, 32, 180)),
            (155, 4, (90, 50, 40, 210)),
            (120, 5, (140, 70, 52, 240)),
        ]
        core_r = 88

    for r, width, color in radii_widths:
        sr = int(r * scale)
        swidth = int(width * scale)
        sdraw.ellipse([scx - sr, scy - sr, scx + sr, scy + sr], outline=color, width=swidth)

    # Core breathing disc
    score_r = int(core_r * scale)
    # Subtle outer glow rim
    sdraw.ellipse(
        [scx - score_r - int(6 * scale), scy - score_r - int(6 * scale),
         scx + score_r + int(6 * scale), scy + score_r + int(6 * scale)],
        outline=(245, 145, 115, 90), width=int(4 * scale)
    )
    # Terracotta core with delicate warm border
    sdraw.ellipse(
        [scx - score_r, scy - score_r, scx + score_r, scy + score_r],
        fill=CLAUDE_TERRACOTTA, outline=(252, 245, 238, 255), width=int(2.5 * scale)
    )

    # Starburst center
    star_r = int((38 if is_call else 34) * scale)
    star_pts = [
        (scx, scy - star_r),
        (scx + int(star_r * 0.22), scy - int(star_r * 0.22)),
        (scx + star_r, scy),
        (scx + int(star_r * 0.22), scy + int(star_r * 0.22)),
        (scx, scy + star_r),
        (scx - int(star_r * 0.22), scy + int(star_r * 0.22)),
        (scx - star_r, scy),
        (scx - int(star_r * 0.22), scy - int(star_r * 0.22)),
    ]
    sdraw.polygon(star_pts, fill=CLAUDE_CREAM)

    # Downsample with Lanczos for razor-sharp, buttery-smooth curves
    orb_final = scratch.resize((scratch_r * 2, scratch_r * 2), Image.Resampling.LANCZOS)
    base_img.alpha_composite(orb_final, (cx - scratch_r, cy - scratch_r))


def _draw_send_arrow(
    draw: ImageDraw.ImageDraw,
    center: tuple[int, int],
    size: int = 14,
    fill: tuple[int, int, int] = CLAUDE_CREAM,
) -> None:
    """Draw crisp upward-pointing send arrow icon (vector polygon)."""
    cx, cy = center
    pts = [
        (cx, cy - size),
        (cx + size, cy + int(size * 0.4)),
        (cx + int(size * 0.4), cy + int(size * 0.2)),
        (cx + int(size * 0.4), cy + size),
        (cx - int(size * 0.4), cy + size),
        (cx - int(size * 0.4), cy + int(size * 0.2)),
        (cx - size, cy + int(size * 0.4)),
    ]
    draw.polygon(pts, fill=fill)


def _draw_chevron_down(
    draw: ImageDraw.ImageDraw,
    center: tuple[int, int],
    size: int = 7,
    fill: tuple[int, int, int] = (160, 158, 150),
) -> None:
    """Draw crisp downward-pointing chevron / triangle."""
    cx, cy = center
    pts = [
        (cx - size, cy - int(size * 0.5)),
        (cx + size, cy - int(size * 0.5)),
        (cx, cy + int(size * 0.6)),
    ]
    draw.polygon(pts, fill=fill)


def _draw_camera_aperture(
    draw: ImageDraw.ImageDraw,
    center: tuple[int, int],
    radius: int = 16,
    fill: tuple[int, int, int] = CLAUDE_CREAM,
) -> None:
    """Draw crisp camera lens / aperture icon (vector polygon)."""
    cx, cy = center
    draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], outline=fill, width=2)
    draw.ellipse([cx - int(radius * 0.45), cy - int(radius * 0.45), cx + int(radius * 0.45), cy + int(radius * 0.45)], fill=fill)


def _draw_mic_wave(
    draw: ImageDraw.ImageDraw,
    center: tuple[int, int],
    size: int = 16,
    fill: tuple[int, int, int] = CLAUDE_CREAM,
) -> None:
    """Draw crisp microphone / voice wave vector glyph."""
    cx, cy = center
    w = max(3, int(size * 0.35))
    h = max(6, int(size * 0.65))
    # Mic capsule
    draw.rounded_rectangle([cx - w, cy - h, cx + w, cy + int(h * 0.3)], radius=w, fill=fill)
    # Cradle arc
    draw.arc([cx - int(size * 0.6), cy - int(size * 0.2), cx + int(size * 0.6), cy + int(size * 0.7)], start=0, end=180, fill=fill, width=2)
    # Stem & base
    draw.line([(cx, cy + int(size * 0.7)), (cx, cy + size)], fill=fill, width=2)
    draw.line([(cx - int(size * 0.4), cy + size), (cx + int(size * 0.4), cy + size)], fill=fill, width=2)


def _compute_greeting(time_str: str, user_name: str = "Thien") -> tuple[str, str, str]:
    """
    Compute time-aware greeting using Rust temporal-rs part_of_day_for_hour.
    Returns: (salutation, whisper, stance_chip)
    """
    hour = 14
    try:
        parts = time_str.split(":")
        hour = int(parts[0])
    except Exception:
        pass

    part = "afternoon"
    if _rust_temporal is not None:
        try:
            part = _rust_temporal.part_of_day_for_hour(hour)
        except Exception:
            pass
    else:
        if 5 <= hour < 12:
            part = "morning"
        elif 12 <= hour < 17:
            part = "afternoon"
        elif 17 <= hour < 22:
            part = "evening"
        else:
            part = "night"

    if part == "morning":
        salutation = f"Good morning, {user_name}."
        whisper = "The morning is quiet. What shall we explore or create today?"
        stance = "Morning Focus • All 11 Native Crates Armed"
    elif part == "afternoon":
        salutation = f"Good afternoon, {user_name}."
        whisper = "How can I help you explore ideas, reason through code, or reflect today?"
        stance = "Active Sanctuary • All 11 Native Crates Armed"
    elif part == "evening":
        salutation = f"Good evening, {user_name}."
        whisper = "It’s quiet tonight. What's resting on your mind?"
        stance = "Evening Sanctuary • All 11 Native Crates Armed"
    else:
        salutation = f"Rest well, {user_name}."
        whisper = "The world has slowed down. I'm here if you wish to reflect before sleep."
        stance = "Night Sanctuary • Quiet Hours Active"

    return salutation, whisper, stance


class ScreenId(str, Enum):
    SETTINGS = "SETTINGS"
    CHAT = "CHAT"
    CALL = "CALL"
    ACTIONS = "ACTIONS"


@dataclass
class AccessibilityNode:
    """Represents a virtual Android Accessibility node in the hierarchy."""
    node_id: str
    class_name: str
    bounds: tuple[int, int, int, int]  # [left, top, right, bottom]
    clickable: bool = False
    editable: bool = False
    scrollable: bool = False
    text: str = ""
    content_description: str = ""
    checked: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {
            "class_name": self.class_name,
            "bounds": list(self.bounds),
            "clickable": self.clickable,
            "editable": self.editable,
            "scrollable": self.scrollable,
            "text": self.text,
            "content_description": self.content_description or self.text,
        }
        if self.checked is not None:
            d["checked"] = self.checked
        return d

    def contains(self, x: int, y: int) -> bool:
        l, t, r, b = self.bounds
        return l <= x <= r and t <= y <= b


class AndroidPhoneSimulator:
    """
    In-process Android Phone Simulator with PIL rendering,
    dual-mode touch input, accessibility tree parsing, and P4 sync engine.
    """

    def __init__(self, width: int = 1080, height: int = 2400, node_id: str = "ANDROID_SIM_01"):
        self.width = width
        self.height = height
        self.node_id = node_id

        # Coordinate transformation engine (Rust accelerated)
        self.transformer = CoordinateTransformer(ScreenBounds(0, 0, width, height))

        # Device state
        self.active_screen: ScreenId = ScreenId.ACTIONS
        self.battery_level: int = 88
        self.wifi_connected: bool = True
        self.time_str: str = "09:41"
        self.network_type: str = "5G"

        # Interactive settings toggles
        self.settings: dict[str, bool] = {
            "continuous_listening": True,
            "offline_sync": True,
            "haptic_feedback": True,
            "vad_acceleration": True,
            "ambient_aura": True,
        }

        # Chat state
        self.chat_messages: list[dict[str, str]] = [
            {"sender": "assistant", "text": "Aura Mobile Companion link established.", "provenance": "Google Antigravity (PC) • LAN"},
            {"sender": "assistant", "text": "All native Rust engines active: duplex-rs, coordinates-rs, temporal-rs, semantic-rs, sync-rs.", "provenance": "Google Antigravity (PC) • LAN"},
            {"sender": "user", "text": "Ê Yuna, cậu còn ở đây không?"},
            {"sender": "assistant", "text": "Tớ đây nè! Cậu cần tớ giúp gì hay trêu cậu xíu đây? (¬‿¬)", "provenance": "Google Antigravity (PC) • LAN"},
        ]
        self.input_draft: str = ""
        self.is_input_focused: bool = False

        # Live Call state
        self.call_active: bool = True
        self.call_duration_seconds: int = 168
        self.call_muted: bool = False
        self.call_speaker: bool = True
        self.audio_dbfs: float = -24.5

        # Cyber Control Deck [OP-1A] Rocker Switches & Telemetry States
        self.thinking_mode_deep: bool = False   # False = FAST (0.8s), True = DEEP ARGON (15s)
        self.target_mode_desktop: bool = True   # True = DESKTOP, False = MOBILE COMPANION
        self.overnight_arm: bool = True         # True = ARMED, False = STANDBY
        self.audio_vu_level: int = 8            # 0..12 active segments
        self.killswitch_engaged: bool = False   # Hardware bus disconnect

        # Companion Living Room & Sanctuary States (Anthropic Claude Architecture)
        self.chat_composer_expanded: bool = False
        self.system_specs_sheet_open: bool = False
        self.user_name: str = "Thien"
        self.breath_phase: float = 0.0
        self.recent_memories: list[str] = [
            "Values deliberate software craftsmanship & clean architecture over hasty hacks",
            "Exploring warm, literary AI companion experiences inspired by Anthropic Claude",
            "Active host workstation: Windows 11 Pro with 11 native Rust crates integrated",
        ]

        # Sync telemetry
        self.sync_packets_sent: list[SyncEvent] = []
        self.sync_packets_received: list[SyncEvent] = []
        self.last_sync_status: str = "IDLE"

        # Active nodes on screen
        self.nodes: dict[str, AccessibilityNode] = {}
        self._cached_image: Image.Image | None = None
        self._dirty: bool = True

    # -------------------------------------------------------------------------
    # Display Buffer Rendering (PIL)
    # -------------------------------------------------------------------------

    def render(self) -> Image.Image:
        """Render the complete 1080x2400 portrait screen buffer."""
        img = Image.new("RGBA", (self.width, self.height), (*BG_MAIN, 255))
        self._current_canvas = img
        draw = ImageDraw.Draw(img, "RGBA")
        self.nodes.clear()

        # 1. Render Status Bar (0..100)
        self._render_status_bar(draw)

        # 2. Render Header (100..230)
        self._render_header(draw)

        # 3. Render Active Screen Content (240..2210)
        if self.active_screen == ScreenId.SETTINGS:
            self._render_settings_screen(draw)
        elif self.active_screen == ScreenId.CHAT:
            self._render_chat_screen(draw)
        elif self.active_screen == ScreenId.CALL:
            self._render_call_screen(draw)
        elif self.active_screen == ScreenId.ACTIONS:
            self._render_actions_screen(draw)

        # 4. Render Bottom Navigation Bar (2220..2360)
        self._render_nav_bar(draw)

        # 5. Render Android Home Pill Bar (2370..2395)
        self._render_home_bar(draw)

        self._cached_image = img.convert("RGB")
        self._dirty = False
        return self._cached_image

    def _render_status_bar(self, draw: ImageDraw.ImageDraw) -> None:
        """Render top Android status bar with clock, dynamic island, and connectivity."""
        font_time = _get_font(34, bold=True)
        font_icons = _get_font(26, bold=False)

        # Clock
        draw.text((60, 32), self.time_str, font=font_time, fill=TEXT_PRIMARY)

        # Dynamic island / punch hole camera
        draw.rounded_rectangle([470, 24, 610, 68], radius=22, fill=(0, 0, 0), outline=(30, 41, 59), width=2)
        # Small camera lens inside island
        draw.ellipse([575, 38, 595, 58], fill=(15, 23, 42))

        # Battery & connectivity
        conn_text = f"{self.network_type}  WiFi  {self.battery_level}%"
        draw.text((820, 34), conn_text, font=font_icons, fill=TEXT_SECONDARY)

        # Register accessibility node
        self.nodes["status_bar"] = AccessibilityNode(
            node_id="status_bar",
            class_name="android.widget.FrameLayout",
            bounds=(0, 0, self.width, 100),
            clickable=False,
            text=f"Time {self.time_str}, Battery {self.battery_level}%, Network {self.network_type}",
            content_description="Android System Status Bar",
        )

    def _render_header(self, draw: ImageDraw.ImageDraw) -> None:
        """Render top app bar with Anthropic literary branding and status indicator."""
        font_serif_title = _get_serif_font(38, bold=True)
        font_badge = _get_font(20, bold=True)

        screen_titles = {
            ScreenId.SETTINGS: "Yuna Settings",
            ScreenId.CHAT: "Yuna Dialogue",
            ScreenId.CALL: "Yuna Voice Link",
            ScreenId.ACTIONS: "Yuna Companion",
        }
        title = screen_titles.get(self.active_screen, "Yuna Companion")

        # Crisp Vector Starburst emblem before title
        _draw_starburst(draw, (82, 150), radius=16, fill=CLAUDE_TERRACOTTA)
        draw.text((115, 128), title, font=font_serif_title, fill=TEXT_PRIMARY)

        # Status Badges / Header Controls
        if self.active_screen == ScreenId.ACTIONS:
            # 1. System Specs Pill (11 Cores Grounded)
            draw.rounded_rectangle([520, 128, 855, 185], radius=16, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
            _draw_starburst(draw, (542, 156), radius=8, fill=CLAUDE_TERRACOTTA)
            draw.text((560, 142), "11 CORES GROUNDED", font=_get_font(18, bold=True), fill=CLAUDE_TERRACOTTA)

            self.nodes["pill_system_specs"] = AccessibilityNode(
                node_id="pill_system_specs",
                class_name="android.widget.Button",
                bounds=(520, 128, 855, 185),
                clickable=True,
                text="11 Cores Grounded • P4 Sync",
                content_description="Open Under-The-Hood Engine & Crate Specs Sheet",
            )

            # 2. Memory Vault Pill
            draw.rounded_rectangle([865, 128, 1020, 185], radius=16, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
            _draw_starburst(draw, (886, 156), radius=7, fill=CLAUDE_TERRACOTTA)
            draw.text((902, 142), "14 VAULT", font=_get_font(16, bold=True), fill=TEXT_SECONDARY)

            self.nodes["badge_memory_vault"] = AccessibilityNode(
                node_id="badge_memory_vault",
                class_name="android.widget.TextView",
                bounds=(865, 128, 1020, 185),
                clickable=True,
                text="Memory Vault: 14 Anchors",
                content_description="View stored companion memories",
            )
            # Backward-compat alias for badge_status
            self.nodes["badge_status"] = self.nodes["pill_system_specs"]
        else:
            # Status Badge Pill (Anthropic Terracotta / Sage Style for Chat/Call/Settings)
            badge_text = "ACTIVE"
            badge_outline = CLAUDE_SAGE
            badge_fill = (25, 45, 32)
            draw.rounded_rectangle([800, 128, 1020, 185], radius=16, fill=badge_fill, outline=badge_outline, width=1)
            _draw_starburst(draw, (826, 156), radius=8, fill=badge_outline)
            draw.text((848, 142), badge_text, font=font_badge, fill=badge_outline)

            self.nodes["badge_status"] = AccessibilityNode(
                node_id="badge_status",
                class_name="android.widget.TextView",
                bounds=(800, 128, 1020, 185),
                clickable=True,
                text=badge_text,
                content_description=f"Yuna Companion Connection State: {badge_text}",
            )

        # Hairline divider line
        draw.line([(60, 215), (1020, 215)], fill=CLAUDE_BORDER, width=1)

        self.nodes["header_title"] = AccessibilityNode(
            node_id="header_title",
            class_name="android.widget.TextView",
            bounds=(60, 110, 500, 210),
            clickable=False,
            text=title,
        )

    def _render_settings_screen(self, draw: ImageDraw.ImageDraw) -> None:
        """Render Settings screen with toggles and system diagnostics."""
        font_label = _get_font(34, bold=True)
        font_desc = _get_font(25, bold=False)
        font_diag = _get_font(28, bold=True)

        # 1. Diagnostic Card (Frosted Glass Obsidian Surface)
        draw.rounded_rectangle([60, 235, 1020, 505], radius=24, fill=(32, 30, 28, 235), outline=CLAUDE_BORDER, width=2)
        # Top specular hairline highlight
        draw.line([(80, 237), (1000, 237)], fill=(255, 255, 255, 22), width=1)

        _draw_starburst(draw, (92, 276), radius=10, fill=CLAUDE_TERRACOTTA)
        draw.text((116, 260), "YUNA Unified Architecture Status", font=font_diag, fill=CLAUDE_CREAM)
        draw.text((100, 310), f"Node ID: {self.node_id}  •  Pangolin Zero-Trust :8000", font=font_desc, fill=TEXT_PRIMARY)
        conn_mode = getattr(self, "connection_mode", "AUTO_3_TIER")
        active_trans = getattr(self, "active_transport", "LAN")
        draw.text((100, 355), f"Connection Transport: {conn_mode} (Active Link: {active_trans})", font=font_desc, fill=CLAUDE_SAGE)
        prov_pol = getattr(self, "provider_policy", "STRICT_AGY")
        draw.text((100, 400), f"AI Policy: {prov_pol} (Fail-Closed, Zero Silent Fallback)", font=font_desc, fill=CLAUDE_TERRACOTTA)
        pair_stat = getattr(self, "paired_status", "PAIRED (yuna-pair-v1, Zero-Token QR)")
        draw.text((100, 445), f"Pairing: {pair_stat} | P4 Ledger: Synced", font=font_desc, fill=COLOR_PURPLE)

        self.nodes["card_node_info"] = AccessibilityNode(
            node_id="card_node_info",
            class_name="android.widget.CardView",
            bounds=(60, 235, 1020, 505),
            clickable=False,
            text=f"Node {self.node_id}, Transport {conn_mode}, Policy {prov_pol}",
        )

        # 2. Toggle definitions: (key, title, subtitle)
        toggles = [
            ("continuous_listening", "Continuous Listening", "Real-time streaming voice detection (VAD)"),
            ("offline_sync", "Offline NDK Sync", "Durable event ledger with SHA-256 canonical hashing"),
            ("haptic_feedback", "Haptic Touch Feedback", "Physical vibration on interaction"),
            ("vad_acceleration", "Rust duplex-rs Acceleration", "Low-latency sub-6µs RMS dBFS & ZCR filtering"),
            ("ambient_aura", "Ambient Edge Lighting", "Radiant overlay synchronized with agent thought state"),
        ]

        start_y = 525
        item_height = 160

        for idx, (key, title, desc) in enumerate(toggles):
            y1 = start_y + idx * item_height
            y2 = y1 + 138
            is_checked = self.settings.get(key, False)

            # Container card (Glassy Frosted Surface)
            draw.rounded_rectangle([60, y1, 1020, y2], radius=20, fill=(36, 34, 32, 230), outline=CLAUDE_BORDER, width=1)
            # Subtle top highlight
            draw.line([(80, y1 + 1), (1000, y1 + 1)], fill=(255, 255, 255, 20), width=1)

            # Text
            draw.text((95, y1 + 26), title, font=font_label, fill=TEXT_PRIMARY)
            draw.text((95, y1 + 80), desc, font=font_desc, fill=TEXT_SECONDARY)

            # Android Switch Widget (Strictly bounded: Width 84px, Height 48px, Radius 24px)
            sw_w, sw_h = 84, 48
            sw_x2 = 980
            sw_x1 = sw_x2 - sw_w  # 896
            sw_cy = (y1 + y2) // 2
            sw_y1 = sw_cy - sw_h // 2
            sw_y2 = sw_cy + sw_h // 2

            if is_checked:
                track_fill = CLAUDE_TERRACOTTA
                track_outline = (235, 137, 105)
            else:
                track_fill = (46, 43, 40)
                track_outline = (68, 64, 60)

            draw.rounded_rectangle([sw_x1, sw_y1, sw_x2, sw_y2], radius=24, fill=track_fill, outline=track_outline, width=1)

            # Switch Thumb: 36px diameter with exact 6px padding inside track
            thumb_r = 18
            thumb_y1 = sw_cy - thumb_r
            thumb_y2 = sw_cy + thumb_r

            if is_checked:
                thumb_x2 = sw_x2 - 6  # 974
                thumb_x1 = thumb_x2 - 36  # 938
                thumb_fill = CLAUDE_CREAM
            else:
                thumb_x1 = sw_x1 + 6  # 902
                thumb_x2 = thumb_x1 + 36  # 938
                thumb_fill = (155, 150, 144)

            draw.ellipse([thumb_x1, thumb_y1, thumb_x2, thumb_y2], fill=thumb_fill)

            node_id = f"switch_{key}"
            self.nodes[node_id] = AccessibilityNode(
                node_id=node_id,
                class_name="android.widget.Switch",
                bounds=(60, y1, 1020, y2),
                clickable=True,
                text=f"{title}: {'ON' if is_checked else 'OFF'}",
                content_description=f"{title} switch, currently {'checked' if is_checked else 'not checked'}",
                checked=is_checked,
            )

        # 3. Reset Button (Centered label, subtle slate with terracotta/rose accent)
        btn_y1 = start_y + len(toggles) * item_height + 20
        btn_y2 = btn_y1 + 110
        draw.rounded_rectangle([60, btn_y1, 1020, btn_y2], radius=22, fill=(34, 32, 30), outline=COLOR_ROSE, width=1)
        font_btn = _get_font(32, bold=True)
        reset_label = "Reset Mobile State"
        bbox_reset = font_btn.getbbox(reset_label)
        rw = bbox_reset[2] - bbox_reset[0]
        rx = 540 - rw / 2 - bbox_reset[0]
        ry = (btn_y1 + btn_y2) // 2 - (bbox_reset[3] - bbox_reset[1]) // 2 - bbox_reset[1]
        draw.text((rx, ry), reset_label, font=font_btn, fill=COLOR_ROSE)

        self.nodes["btn_reset_state"] = AccessibilityNode(
            node_id="btn_reset_state",
            class_name="android.widget.Button",
            bounds=(60, btn_y1, 1020, btn_y2),
            clickable=True,
            text=reset_label,
        )

    def _render_chat_screen(self, draw: ImageDraw.ImageDraw) -> None:
        """Render Anthropic-styled Literary Companion Dialogue with thinking blocks and serene dock."""
        font_msg = _get_font(28, bold=False)
        font_serif_msg = _get_serif_font(29, bold=False)
        font_sender = _get_font(22, bold=True)
        font_input = _get_font(30, bold=False)
        font_thought = _get_font(21, bold=False)

        # Message List Container
        cur_y = 240
        max_y = 2020

        # Optional Collapsible Thinking Process Block banner at top of chat
        th_box_x1, th_box_y1, th_box_x2, th_box_y2 = 60, cur_y, 1020, cur_y + 60
        draw.rounded_rectangle([th_box_x1, th_box_y1, th_box_x2, th_box_y2], radius=14, fill=CLAUDE_SURFACE, outline=CLAUDE_BORDER, width=1)
        _draw_starburst(draw, (th_box_x1 + 35, th_box_y1 + 30), radius=10, fill=CLAUDE_TERRACOTTA)
        draw.text((th_box_x1 + 56, th_box_y1 + 18), "Thought for 8 seconds", font=font_thought, fill=CLAUDE_TERRACOTTA)
        _draw_chevron_down(draw, (th_box_x2 - 35, th_box_y1 + 30), size=7, fill=TEXT_MUTED)
        self.nodes["block_thinking"] = AccessibilityNode(
            node_id="block_thinking",
            class_name="android.view.View",
            bounds=(th_box_x1, th_box_y1, th_box_x2, th_box_y2),
            clickable=True,
            text="Thought for 8 seconds",
            content_description="Anthropic Collapsible Thinking Process Block",
        )
        cur_y += 75

        for idx, msg in enumerate(self.chat_messages[-5:]):  # Display last 5 messages
            is_user = msg["sender"] == "user"
            text = msg["text"]

            # Robust paragraph and word wrapping (handles newlines cleanly)
            lines = []
            paragraphs = str(text).split("\n")
            for para in paragraphs:
                if not para.strip():
                    lines.append("")
                    continue
                words = para.split(" ")
                cur_line = []
                for w in words:
                    cur_line.append(w)
                    if len(" ".join(cur_line)) > 34:
                        lines.append(" ".join(cur_line))
                        cur_line = []
                if cur_line:
                    lines.append(" ".join(cur_line))

            box_height = 54 + len(lines) * 42
            if cur_y + box_height > max_y:
                break

            if is_user:
                b_x1, b_x2 = 280, 1020
                bubble_fill = CLAUDE_SURFACE_ALT
                border = CLAUDE_BORDER
                sender_label = "You"
                label_color = TEXT_SECONDARY
                f_body = font_msg
            else:
                b_x1, b_x2 = 60, 840
                bubble_fill = CLAUDE_SURFACE
                border = CLAUDE_BORDER
                sender_label = "Yuna"
                label_color = CLAUDE_TERRACOTTA
                f_body = font_serif_msg

            draw.rounded_rectangle([b_x1, cur_y, b_x2, cur_y + box_height], radius=20, fill=bubble_fill, outline=border, width=1)
            if not is_user:
                _draw_starburst(draw, (b_x1 + 24, cur_y + 26), radius=7, fill=CLAUDE_TERRACOTTA)
                draw.text((b_x1 + 38, cur_y + 14), sender_label, font=font_sender, fill=label_color)
                prov = msg.get("provenance") or "Google Antigravity (PC) • LAN"
                prov_font = _get_font(18, bold=False)
                draw.text((b_x1 + 105, cur_y + 17), f"[{prov}]", font=prov_font, fill=COLOR_CYAN)
            else:
                draw.text((b_x1 + 24, cur_y + 14), sender_label, font=font_sender, fill=label_color)

            line_y = cur_y + 50
            for l in lines:
                draw.text((b_x1 + 24, line_y), l, font=f_body, fill=TEXT_PRIMARY)
                line_y += 42

            node_id = f"msg_{idx}_{msg['sender']}"
            self.nodes[node_id] = AccessibilityNode(
                node_id=node_id,
                class_name="android.widget.TextView",
                bounds=(b_x1, cur_y, b_x2, cur_y + box_height),
                clickable=False,
                text=f"{sender_label}: {text}",
            )
            cur_y += box_height + 20

        # Input Dock Area (y: 2060..2190)
        draw.rounded_rectangle([60, 2060, 860, 2185], radius=28, fill=CLAUDE_SURFACE_ALT,
                               outline=BORDER_ACTIVE if self.is_input_focused else CLAUDE_BORDER, width=1)

        # Attachment / Voice icons inside input dock
        draw.text((85, 2095), "+", font=_get_font(34, bold=True), fill=TEXT_MUTED)

        display_text = self.input_draft if self.input_draft else "Message Yuna..."
        text_color = TEXT_PRIMARY if self.input_draft else TEXT_MUTED
        draw.text((130, 2098), display_text, font=font_input, fill=text_color)

        self.nodes["chat_input"] = AccessibilityNode(
            node_id="chat_input",
            class_name="android.widget.EditText",
            bounds=(60, 2060, 860, 2185),
            clickable=True,
            editable=True,
            text=self.input_draft,
            content_description="Chat input text field",
        )

        # Send Button in Anthropic Terracotta (x: 880..1020, y: 2060..2185)
        draw.rounded_rectangle([880, 2060, 1020, 2185], radius=28, fill=CLAUDE_TERRACOTTA)
        _draw_send_arrow(draw, (950, 2122), size=16, fill=CLAUDE_CREAM)

        self.nodes["btn_send"] = AccessibilityNode(
            node_id="btn_send",
            class_name="android.widget.Button",
            bounds=(880, 2060, 1020, 2180),
            clickable=True,
            text="Send",
            content_description="Send message button",
        )

    def _render_call_screen(self, draw: ImageDraw.ImageDraw) -> None:
        """Render Live Full-Duplex Voice Call screen with warm breathing companion orb and telemetry."""
        font_call_title = _get_serif_font(40, bold=True)
        font_duration = _get_font(34, bold=False)
        font_telemetry = _get_font(26, bold=True)
        font_btn = _get_font(24, bold=True)

        # 1. Header info with optical centering
        call_title = "Yuna Voice Link"
        bbox_title = font_call_title.getbbox(call_title)
        draw.text((540 - (bbox_title[2] - bbox_title[0]) / 2 - bbox_title[0], 315), call_title, font=font_call_title, fill=CLAUDE_CREAM)

        mins, secs = divmod(self.call_duration_seconds, 60)
        dur_str = f"{mins:02d}:{secs:02d}"
        bbox_dur = font_duration.getbbox(dur_str)
        draw.text((540 - (bbox_dur[2] - bbox_dur[0]) / 2 - bbox_dur[0], 385), dur_str, font=font_duration, fill=CLAUDE_TERRACOTTA)

        # 2. Silky Smooth Anti-Aliased Concentric Audio Orb (center at 540, 920)
        cx, cy = 540, 920
        if hasattr(self, "_current_canvas") and self._current_canvas is not None:
            _draw_smooth_presence_orb(self._current_canvas, (cx, cy), radius=360, scale=4, is_call=True)
        else:
            # Fallback
            draw.ellipse([cx - 360, cy - 360, cx + 360, cy + 360], outline=(65, 42, 36), width=3)
            draw.ellipse([cx - 280, cy - 280, cx + 280, cy + 280], outline=(95, 52, 42), width=4)
            draw.ellipse([cx - 200, cy - 200, cx + 200, cy + 200], outline=(140, 70, 52), width=6)
            draw.ellipse([cx - 135, cy - 135, cx + 135, cy + 135], fill=CLAUDE_TERRACOTTA, outline=(252, 245, 238), width=3)
            _draw_starburst(draw, (cx, cy), radius=38, fill=CLAUDE_CREAM)

        # Voice Orb Accessibility Node
        self.nodes["voice_orb"] = AccessibilityNode(
            node_id="voice_orb",
            class_name="android.view.View",
            bounds=(cx - 200, cy - 200, cx + 200, cy + 200),
            clickable=True,
            text="Yuna Voice Orb",
            content_description="Full-duplex streaming companion voice orb visualizer",
        )

        # 3. Telemetry Card in warm frosted obsidian surface
        draw.rounded_rectangle([140, 1380, 940, 1580], radius=24, fill=(34, 32, 30, 235), outline=CLAUDE_BORDER, width=1)
        draw.line([(160, 1381), (920, 1381)], fill=(255, 255, 255, 22), width=1)

        vad_status = "SPEECH DETECTED" if self.settings.get("continuous_listening") else "STANDBY"
        draw.text((180, 1420), f"VAD Status: {vad_status}", font=font_telemetry, fill=CLAUDE_SAGE if vad_status == "SPEECH DETECTED" else TEXT_MUTED)
        draw.text((180, 1475), f"RMS Energy: {self.audio_dbfs:.1f} dBFS  |  Latency: 5.6µs", font=font_telemetry, fill=TEXT_SECONDARY)
        draw.text((180, 1525), "Native Engine: duplex-rs VAD (16-bit PCM)", font=font_telemetry, fill=CLAUDE_TERRACOTTA)

        self.nodes["card_vad_telemetry"] = AccessibilityNode(
            node_id="card_vad_telemetry",
            class_name="android.widget.CardView",
            bounds=(140, 1380, 940, 1580),
            clickable=False,
            text=f"VAD: {vad_status}, {self.audio_dbfs} dBFS",
        )

        # 4. Modern Anthropic Glassmorphic Call Controls (y: 1805..1965)
        # Centers: cx = 220 (Mute), 540 (Speaker), 860 (End Call), cy = 1880, radius = 75px
        call_buttons = [
            ("btn_call_mute", 220, 1880, "Unmute" if self.call_muted else "Mute", "mute", self.call_muted),
            ("btn_call_speaker", 540, 1880, "Speaker", "speaker", self.call_speaker),
            ("btn_call_end", 860, 1880, "End Call", "end", False),
        ]

        btn_r = 75
        for nid, bcx, bcy, label, kind, is_active in call_buttons:
            # Glassy frosted disc fill & glowing rim
            if kind == "end":
                bg_fill = (205, 55, 55, 235)
                rim_col = (250, 110, 110, 240)
            elif is_active:
                bg_fill = (32, 85, 48, 235)
                rim_col = (85, 166, 112, 240)
            else:
                bg_fill = (36, 34, 32, 230)
                rim_col = (68, 64, 60, 240)

            # Draw frosted disc
            draw.ellipse([bcx - btn_r, bcy - btn_r, bcx + btn_r, bcy + btn_r], fill=bg_fill, outline=rim_col, width=2)
            # Specular top highlight arc
            draw.arc([bcx - btn_r + 4, bcy - btn_r + 4, bcx + btn_r - 4, bcy + btn_r - 4], start=210, end=330, fill=(255, 255, 255, 55), width=2)

            # Vector Icon Glyphs
            icon_cy = bcy - 18
            if kind == "mute":
                draw.rounded_rectangle([bcx - 10, icon_cy - 20, bcx + 10, icon_cy + 4], radius=10, outline=CLAUDE_CREAM, width=3)
                draw.arc([bcx - 16, icon_cy - 10, bcx + 16, icon_cy + 12], start=0, end=180, fill=CLAUDE_CREAM, width=3)
                draw.line([(bcx, icon_cy + 12), (bcx, icon_cy + 22)], fill=CLAUDE_CREAM, width=3)
                draw.line([(bcx - 12, icon_cy + 22), (bcx + 12, icon_cy + 22)], fill=CLAUDE_CREAM, width=3)
                if is_active:
                    # Diagonal strike-through line
                    draw.line([(bcx - 18, icon_cy - 22), (bcx + 18, icon_cy + 16)], fill=(255, 210, 210), width=3)
            elif kind == "speaker":
                horn_pts = [(bcx - 18, icon_cy - 8), (bcx - 6, icon_cy - 8), (bcx + 8, icon_cy - 18), (bcx + 8, icon_cy + 18), (bcx - 6, icon_cy + 8), (bcx - 18, icon_cy + 8)]
                draw.polygon(horn_pts, fill=CLAUDE_CREAM)
                draw.arc([bcx + 4, icon_cy - 14, bcx + 22, icon_cy + 14], start=305, end=55, fill=CLAUDE_CREAM, width=3)
                draw.arc([bcx + 8, icon_cy - 22, bcx + 32, icon_cy + 22], start=305, end=55, fill=CLAUDE_CREAM, width=3)
            elif kind == "end":
                draw.arc([bcx - 22, icon_cy - 12, bcx + 22, icon_cy + 18], start=200, end=340, fill=CLAUDE_CREAM, width=8)
                draw.ellipse([bcx - 25, icon_cy + 2, bcx - 13, icon_cy + 16], fill=CLAUDE_CREAM)
                draw.ellipse([bcx + 13, icon_cy + 2, bcx + 25, icon_cy + 16], fill=CLAUDE_CREAM)

            # Mathematically Centered Label
            bbox = font_btn.getbbox(label)
            tw = bbox[2] - bbox[0]
            tx = bcx - tw / 2 - bbox[0]
            ty = bcy + 24 - bbox[1]
            draw.text((tx, ty), label, font=font_btn, fill=CLAUDE_CREAM)

            self.nodes[nid] = AccessibilityNode(
                node_id=nid,
                class_name="android.widget.Button",
                bounds=(bcx - btn_r, bcy - btn_r, bcx + btn_r, bcy + btn_r),
                clickable=True,
                text=label,
                content_description=f"{label} call control button",
            )

    def _render_actions_screen(self, draw: ImageDraw.ImageDraw) -> None:
        """
        Render Anthropic Claude Companion Living Room Hub (Sanctuary).
        
        Warm, literary, intimate AI companion space:
        - Zone 1: Warm Presence Core with animated Terracotta Breathing Orb & time-aware greeting.
        - Zone 2: Continuity Horizon & Thought Sparks (Resume dialogue & Evening reflection).
        - Zone 3: Ambient Chronicle / Memory Glance ('What I hold about you').
        - Zone 4: Tactile Action Dock at bottom (Lens, Inline Input Capsule, Hero Voice Orb).
        - Modal Sheets:
          * Inline Expandable Dialogue Canvas (when chat_composer_expanded=True).
          * Under-The-Hood System & Crate Specs Sheet (when system_specs_sheet_open=True).
        """
        font_serif_h1 = _get_serif_font(36, bold=True)
        font_serif_h2 = _get_serif_font(23, bold=True)
        font_serif_body = _get_serif_font(21, bold=False)
        font_ui_bold = _get_font(22, bold=True)
        font_ui_norm = _get_font(19, bold=False)
        font_ui_small = _get_font(16, bold=False)
        font_chip = _get_font(17, bold=True)

        salutation, whisper, stance_chip = _compute_greeting(self.time_str, self.user_name)

        # ---------------------------------------------------------------------
        # ZONE 1: WARM PRESENCE CORE & LIVING BREATHING ORB (y: 235..840)
        # ---------------------------------------------------------------------
        cx, cy = 540, 440

        # Silky smooth, anti-aliased radiant aura rings & breathing core
        if hasattr(self, "_current_canvas") and self._current_canvas is not None:
            _draw_smooth_presence_orb(self._current_canvas, (cx, cy), radius=195, scale=4, is_call=False)
        else:
            # Fallback
            draw.ellipse([cx - 195, cy - 195, cx + 195, cy + 195], outline=(60, 38, 32), width=3)
            draw.ellipse([cx - 155, cy - 155, cx + 155, cy + 155], outline=(90, 50, 40), width=4)
            draw.ellipse([cx - 120, cy - 120, cx + 120, cy + 120], outline=(140, 70, 52), width=5)
            draw.ellipse([cx - 88, cy - 88, cx + 88, cy + 88], fill=CLAUDE_TERRACOTTA, outline=(252, 245, 238), width=2)
            _draw_starburst(draw, (cx, cy), radius=34, fill=CLAUDE_CREAM)

        self.nodes["orb_presence"] = AccessibilityNode(
            node_id="orb_presence",
            class_name="android.view.View",
            bounds=(cx - 180, cy - 180, cx + 180, cy + 180),
            clickable=True,
            text="Yuna Living Breathing Core",
            content_description="Yuna Living Breathing Core. Tap to start live voice call.",
        )

        # Literary Greeting & Contextual Whisper
        sx = int((self.width - draw.textlength(salutation, font=font_serif_h1)) / 2)
        draw.text((sx, 672), salutation, font=font_serif_h1, fill=CLAUDE_CREAM)

        wx = int((self.width - draw.textlength(whisper, font=font_serif_body)) / 2)
        draw.text((wx, 722), whisper, font=font_serif_body, fill=TEXT_SECONDARY)

        # Sanctuary Stance Capsule Chip
        chip_w = int(draw.textlength(stance_chip, font=font_chip)) + 36
        chip_x1 = (self.width - chip_w) // 2
        chip_y1 = 776
        draw.rounded_rectangle([chip_x1, chip_y1, chip_x1 + chip_w, chip_y1 + 42], radius=12, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
        draw.text((chip_x1 + 18, chip_y1 + 10), stance_chip, font=font_chip, fill=CLAUDE_TERRACOTTA)

        self.nodes["card_node_info"] = AccessibilityNode(
            node_id="card_node_info",
            class_name="android.widget.CardView",
            bounds=(50, 230, 1030, 435),
            clickable=False,
            text=f"{salutation} — Protocol AURA P4 — Node {self.node_id}",
            content_description="Yuna Companion Sanctuary & Living Presence Core",
        )

        # ---------------------------------------------------------------------
        # ZONE 2: CONTINUITY HORIZON & THOUGHT SPARKS (y: 860..1300)
        # ---------------------------------------------------------------------
        _draw_starburst(draw, (72, 878), radius=9, fill=CLAUDE_TERRACOTTA)
        draw.text((92, 866), "CONTINUITY & THOUGHT SPARKS", font=_get_font(20, bold=True), fill=CLAUDE_TERRACOTTA)

        # Card 1: Resume Recent Thread
        c1_x1, c1_y1, c1_x2, c1_y2 = 50, 905, 1030, 1085
        draw.rounded_rectangle([c1_x1, c1_y1, c1_x2, c1_y2], radius=18, fill=CLAUDE_SURFACE, outline=CLAUDE_BORDER, width=1)
        draw.rounded_rectangle([c1_x1, c1_y1, c1_x1 + 6, c1_y2], radius=3, fill=CLAUDE_TERRACOTTA)

        _draw_starburst(draw, (c1_x1 + 38, c1_y1 + 28), radius=7, fill=CLAUDE_TERRACOTTA)
        draw.text((c1_x1 + 54, c1_y1 + 18), "RESUME RECENT THREAD", font=_get_font(16, bold=True), fill=CLAUDE_TERRACOTTA)
        draw.text((c1_x1 + 28, c1_y1 + 50), "“Autonomous Agent Craftsmanship & Living Room UX”", font=_get_serif_font(23, bold=True), fill=CLAUDE_CREAM)
        draw.text((c1_x1 + 28, c1_y1 + 90), "Reflecting on decoupling companion presence from raw telemetry...", font=_get_font(18), fill=TEXT_SECONDARY)
        draw.text((c1_x1 + 28, c1_y1 + 135), "2 hours ago   •   Tap to resume dialogue →", font=_get_font(15, bold=True), fill=TEXT_MUTED)

        self.nodes["spark_resume"] = AccessibilityNode(
            node_id="spark_resume",
            class_name="android.widget.CardView",
            bounds=(c1_x1, c1_y1, c1_x2, c1_y2),
            clickable=True,
            text="Pick up where we left off: Autonomous Agent Craftsmanship",
            content_description="Resume recent dialogue thread",
        )

        # Card 2: Evening Reflection Prompt
        c2_x1, c2_y1, c2_x2, c2_y2 = 50, 1105, 1030, 1285
        draw.rounded_rectangle([c2_x1, c2_y1, c2_x2, c2_y2], radius=18, fill=CLAUDE_SURFACE, outline=CLAUDE_BORDER, width=1)
        draw.rounded_rectangle([c2_x1, c2_y1, c2_x1 + 6, c2_y2], radius=3, fill=CLAUDE_AMBER)

        _draw_starburst(draw, (c2_x1 + 38, c2_y1 + 28), radius=7, fill=CLAUDE_AMBER)
        draw.text((c2_x1 + 54, c2_y1 + 18), "DAILY REFLECTION", font=_get_font(16, bold=True), fill=CLAUDE_AMBER)
        draw.text((c2_x1 + 28, c2_y1 + 50), "“What brought you clarity or unexpected momentum today?”", font=_get_serif_font(23, bold=True), fill=CLAUDE_CREAM)
        draw.text((c2_x1 + 28, c2_y1 + 90), "A quiet reflection prompt to synthesize your day's journey.", font=_get_font(18), fill=TEXT_SECONDARY)
        draw.text((c2_x1 + 28, c2_y1 + 135), "Daily Ritual   •   Tap to reflect with Yuna →", font=_get_font(15, bold=True), fill=TEXT_MUTED)

        self.nodes["spark_reflect"] = AccessibilityNode(
            node_id="spark_reflect",
            class_name="android.widget.CardView",
            bounds=(c2_x1, c2_y1, c2_x2, c2_y2),
            clickable=True,
            text="Thought Spark: What brought you clarity today?",
            content_description="Open reflection prompt with Yuna",
        )

        # ---------------------------------------------------------------------
        # ZONE 3: AMBIENT CHRONICLE / MEMORY GLANCE (y: 1310..1630)
        # ---------------------------------------------------------------------
        m_x1, m_y1, m_x2, m_y2 = 50, 1310, 1030, 1630
        draw.rounded_rectangle([m_x1, m_y1, m_x2, m_y2], radius=18, fill=CLAUDE_SURFACE, outline=CLAUDE_BORDER, width=1)

        _draw_starburst(draw, (m_x1 + 32, m_y1 + 26), radius=9, fill=CLAUDE_TERRACOTTA)
        draw.text((m_x1 + 50, m_y1 + 14), "WHAT I HOLD ABOUT YOU", font=_get_serif_font(22, bold=True), fill=CLAUDE_CREAM)
        draw.text((m_x2 - 230, m_y1 + 16), "14 memory anchors →", font=_get_font(17, bold=True), fill=CLAUDE_TERRACOTTA)

        draw.line([(m_x1 + 20, m_y1 + 50), (m_x2 - 20, m_y1 + 50)], fill=CLAUDE_BORDER_SUBTLE, width=1)

        draw.text((m_x1 + 25, m_y1 + 68), "• Values deliberate software craftsmanship & clean architecture over hasty hacks", font=_get_serif_font(20), fill=TEXT_SECONDARY)
        draw.text((m_x1 + 25, m_y1 + 118), "• Exploring warm, literary AI companion experiences inspired by Anthropic Claude", font=_get_serif_font(20), fill=TEXT_SECONDARY)
        draw.text((m_x1 + 25, m_y1 + 168), "• Active host workstation: Windows 11 Pro with 11 native Rust crates integrated", font=_get_serif_font(20), fill=TEXT_SECONDARY)

        draw.text((m_x1 + 25, m_y1 + 235), f"Recent Event: {self.last_sync_status}   |   Grounded Memory: 14 Active Anchors", font=_get_font(16), fill=TEXT_MUTED)

        self.nodes["card_memory_glance"] = AccessibilityNode(
            node_id="card_memory_glance",
            class_name="android.widget.CardView",
            bounds=(m_x1, m_y1, m_x2, m_y2),
            clickable=True,
            text="What I hold about you: 14 Memory Anchors Grounded",
            content_description="View stored companion memories",
        )

        # ---------------------------------------------------------------------
        # ZONE 4: TACTILE ACTION DOCK (FLOATING BOTTOM) (y: 2020..2190)
        # ---------------------------------------------------------------------
        dk_x1, dk_y1, dk_x2, dk_y2 = 40, 2020, 1040, 2190
        draw.rounded_rectangle([dk_x1, dk_y1, dk_x2, dk_y2], radius=36, fill=CLAUDE_SURFACE, outline=CLAUDE_BORDER, width=1)

        # 1. Vision Lens Button
        lens_x1, lens_y1, lens_x2, lens_y2 = 60, 2038, 180, 2172
        draw.rounded_rectangle([lens_x1, lens_y1, lens_x2, lens_y2], radius=24, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
        _draw_camera_aperture(draw, (120, 2088), radius=18, fill=CLAUDE_CREAM)
        draw.text((102, 2125), "LENS", font=_get_font(13, bold=True), fill=TEXT_SECONDARY)

        self.nodes["dock_lens"] = AccessibilityNode(
            node_id="dock_lens",
            class_name="android.widget.Button",
            bounds=(lens_x1, lens_y1, lens_x2, lens_y2),
            clickable=True,
            text="Lens",
            content_description="Capture screen vision proof",
        )

        # 2. Inline Input Capsule
        inp_x1, inp_y1, inp_x2, inp_y2 = 195, 2038, 885, 2172
        draw.rounded_rectangle([inp_x1, inp_y1, inp_x2, inp_y2], radius=28, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
        _draw_starburst(draw, (225, 2105), radius=8, fill=CLAUDE_TERRACOTTA)
        placeholder_text = self.input_draft if self.input_draft else "Share a thought with Yuna..."
        draw.text((246, 2090), placeholder_text[:38], font=_get_font(23), fill=TEXT_PRIMARY if self.input_draft else TEXT_MUTED)

        self.nodes["dock_input"] = AccessibilityNode(
            node_id="dock_input",
            class_name="android.widget.EditText",
            bounds=(inp_x1, inp_y1, inp_x2, inp_y2),
            clickable=True,
            editable=True,
            text=placeholder_text,
            content_description="Share a thought with Yuna. Opens inline composer.",
        )

        # 3. Hero Voice Orb Button
        v_x1, v_y1, v_x2, v_y2 = 900, 2038, 1020, 2172
        draw.rounded_rectangle([v_x1, v_y1, v_x2, v_y2], radius=34, fill=CLAUDE_TERRACOTTA)
        _draw_mic_wave(draw, (960, 2090), size=18, fill=CLAUDE_CREAM)
        _draw_starburst(draw, (960, 2135), radius=5, fill=CLAUDE_CREAM)

        self.nodes["dock_voice_hero"] = AccessibilityNode(
            node_id="dock_voice_hero",
            class_name="android.widget.Button",
            bounds=(v_x1, v_y1, v_x2, v_y2),
            clickable=True,
            text="Voice Hero Orb",
            content_description="Start full-duplex live voice link",
        )

        # ---------------------------------------------------------------------
        # OVERLAY SHEET 1: INLINE EXPANDABLE DIALOGUE CANVAS
        # ---------------------------------------------------------------------
        if self.chat_composer_expanded:
            self._render_inline_composer_sheet(draw)

        # ---------------------------------------------------------------------
        # OVERLAY SHEET 2: UNDER-THE-HOOD SYSTEM & CRATE SPECS SHEET
        # ---------------------------------------------------------------------
        if self.system_specs_sheet_open:
            self._render_system_specs_sheet(draw)

        # Toast notification if active
        if self.last_sync_status != "IDLE":
            t_y1, t_y2 = 1945, 2005
            draw.rounded_rectangle([100, t_y1, 980, t_y2], radius=12, fill=CLAUDE_TERRACOTTA_TINT, outline=CLAUDE_TERRACOTTA, width=1)
            _draw_starburst(draw, (125, t_y1 + 30), radius=7, fill=CLAUDE_TERRACOTTA)
            draw.text((145, t_y1 + 18), f"COMPANION EVENT: {self.last_sync_status}", font=_get_font(18, bold=True), fill=CLAUDE_TERRACOTTA)
            self.nodes["toast_status"] = AccessibilityNode(
                node_id="toast_status",
                class_name="android.widget.Toast",
                bounds=(100, t_y1, 980, t_y2),
                clickable=False,
                text=self.last_sync_status,
            )

    def _render_inline_composer_sheet(self, draw: ImageDraw.ImageDraw) -> None:
        """Render seamless inline floating dialogue canvas over the Living Room."""
        sh_x1, sh_y1, sh_x2, sh_y2 = 40, 1140, 1040, 2200
        draw.rounded_rectangle([sh_x1, sh_y1, sh_x2, sh_y2], radius=28, fill=(18, 17, 16), outline=CLAUDE_TERRACOTTA, width=2)

        # Grab handle
        draw.rounded_rectangle([500, sh_y1 + 12, 580, sh_y1 + 18], radius=3, fill=TEXT_MUTED)

        # Header row
        _draw_starburst(draw, (sh_x1 + 30, sh_y1 + 45), radius=10, fill=CLAUDE_TERRACOTTA)
        draw.text((sh_x1 + 50, sh_y1 + 32), "Yuna Dialogue — Companion Canvas", font=_get_serif_font(24, bold=True), fill=CLAUDE_CREAM)

        # Collapse button
        draw.rounded_rectangle([sh_x2 - 70, sh_y1 + 25, sh_x2 - 20, sh_y1 + 65], radius=10, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
        _draw_chevron_down(draw, (sh_x2 - 45, sh_y1 + 45), size=8, fill=TEXT_SECONDARY)

        self.nodes["btn_collapse_composer"] = AccessibilityNode(
            node_id="btn_collapse_composer",
            class_name="android.widget.Button",
            bounds=(sh_x2 - 70, sh_y1 + 25, sh_x2 - 20, sh_y1 + 65),
            clickable=True,
            text="Collapse",
            content_description="Collapse inline dialogue canvas",
        )

        draw.line([(sh_x1 + 20, sh_y1 + 75), (sh_x2 - 20, sh_y1 + 75)], fill=CLAUDE_BORDER_SUBTLE, width=1)

        # Display last 3 messages in bubbles
        msg_y = sh_y1 + 95
        recent = self.chat_messages[-3:]
        for m in recent:
            sender = m.get("sender", "user")
            text = m.get("text", "")
            if sender == "user":
                draw.rounded_rectangle([sh_x1 + 120, msg_y, sh_x2 - 25, msg_y + 110], radius=16, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
                draw.text((sh_x1 + 140, msg_y + 15), "You", font=_get_font(18, bold=True), fill=CLAUDE_TERRACOTTA)
                draw.text((sh_x1 + 140, msg_y + 45), text[:52], font=_get_font(20), fill=CLAUDE_CREAM)
            else:
                draw.rounded_rectangle([sh_x1 + 25, msg_y, sh_x2 - 120, msg_y + 110], radius=16, fill=CLAUDE_SURFACE, outline=CLAUDE_BORDER_SUBTLE, width=1)
                _draw_starburst(draw, (sh_x1 + 45, msg_y + 25), radius=7, fill=CLAUDE_TERRACOTTA)
                draw.text((sh_x1 + 62, msg_y + 15), "Yuna", font=_get_serif_font(18, bold=True), fill=CLAUDE_CREAM)
                draw.text((sh_x1 + 45, msg_y + 45), text[:52], font=_get_serif_font(20), fill=TEXT_SECONDARY)
            msg_y += 125

        # Bottom Input row inside sheet
        inp_y1, inp_y2 = sh_y2 - 145, sh_y2 - 25
        draw.rounded_rectangle([sh_x1 + 20, inp_y1, sh_x2 - 125, inp_y2], radius=24, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_TERRACOTTA if self.is_input_focused else CLAUDE_BORDER_SUBTLE, width=1)
        cur_text = self.input_draft if self.input_draft else "Type a thought to Yuna..."
        draw.text((sh_x1 + 45, inp_y1 + 38), cur_text[:40], font=_get_font(23), fill=TEXT_PRIMARY if self.input_draft else TEXT_MUTED)

        self.nodes["chat_input"] = AccessibilityNode(
            node_id="chat_input",
            class_name="android.widget.EditText",
            bounds=(sh_x1 + 20, inp_y1, sh_x2 - 125, inp_y2),
            clickable=True,
            editable=True,
            text=cur_text,
            content_description="Chat input field",
        )

        # Send button
        send_x1, send_x2 = sh_x2 - 110, sh_x2 - 20
        draw.rounded_rectangle([send_x1, inp_y1, send_x2, inp_y2], radius=24, fill=CLAUDE_TERRACOTTA)
        _draw_send_arrow(draw, ((send_x1 + send_x2) // 2, (inp_y1 + inp_y2) // 2), size=16, fill=CLAUDE_CREAM)

        self.nodes["btn_send"] = AccessibilityNode(
            node_id="btn_send",
            class_name="android.widget.Button",
            bounds=(send_x1, inp_y1, send_x2, inp_y2),
            clickable=True,
            text="Send",
            content_description="Send message button",
        )

    def _render_system_specs_sheet(self, draw: ImageDraw.ImageDraw) -> None:
        """Render Under-The-Hood System & Crate Specs Sheet (sequestered telemetry)."""
        sh_x1, sh_y1, sh_x2, sh_y2 = 40, 240, 1040, 2210
        draw.rounded_rectangle([sh_x1, sh_y1, sh_x2, sh_y2], radius=28, fill=CLAUDE_SURFACE, outline=CLAUDE_TERRACOTTA, width=2)

        # Grab handle
        draw.rounded_rectangle([500, sh_y1 + 12, 580, sh_y1 + 18], radius=3, fill=TEXT_MUTED)

        # Header row
        _draw_starburst(draw, (sh_x1 + 30, sh_y1 + 45), radius=10, fill=CLAUDE_TERRACOTTA)
        draw.text((sh_x1 + 50, sh_y1 + 32), "UNDER-THE-HOOD // ENGINE & CRATE SPECS", font=_get_font(22, bold=True), fill=CLAUDE_TERRACOTTA)

        # Close button
        draw.rounded_rectangle([sh_x2 - 70, sh_y1 + 25, sh_x2 - 20, sh_y1 + 65], radius=10, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
        draw.text((sh_x2 - 53, sh_y1 + 33), "✕", font=_get_font(20, bold=True), fill=TEXT_PRIMARY)

        self.nodes["sheet_specs_close"] = AccessibilityNode(
            node_id="sheet_specs_close",
            class_name="android.widget.Button",
            bounds=(sh_x2 - 70, sh_y1 + 25, sh_x2 - 20, sh_y1 + 65),
            clickable=True,
            text="Close",
            content_description="Close System Specs Sheet",
        )

        draw.line([(sh_x1 + 20, sh_y1 + 75), (sh_x2 - 20, sh_y1 + 75)], fill=CLAUDE_BORDER_SUBTLE, width=1)

        # Node Info Capsule inside sheet
        capsule_x1, capsule_y1, capsule_x2, capsule_y2 = sh_x1 + 20, sh_y1 + 90, sh_x2 - 20, sh_y1 + 175
        draw.rounded_rectangle([capsule_x1, capsule_y1, capsule_x2, capsule_y2], radius=12, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
        _draw_starburst(draw, (capsule_x1 + 28, capsule_y1 + 24), radius=8, fill=CLAUDE_TERRACOTTA)
        draw.text((capsule_x1 + 46, capsule_y1 + 12), f"NODE {self.node_id}   •   PROTOCOL AURA P4   •   11 RUST ENGINES GROUNDED", font=_get_font(18, bold=True), fill=CLAUDE_TERRACOTTA)
        line_sub = f"State: {self.last_sync_status}   |   Host: Win11 Pro   |   Batt: {self.battery_level}%   |   Clock: {self.time_str}"
        draw.text((capsule_x1 + 46, capsule_y1 + 44), line_sub, font=_get_font(15), fill=TEXT_SECONDARY)

        # 3 Developer Rocker Switches
        sw_y1, sw_y2 = sh_y1 + 195, sh_y1 + 330
        switches = [
            ("switch_thinking_mode", "THINKING MODE", "FAST (0.8s)", "DEEP ARGON (15s)", self.thinking_mode_deep, CLAUDE_SAGE, CLAUDE_TERRACOTTA, sh_x1 + 20, sh_x1 + 325),
            ("switch_target_mode", "TARGET SWITCH", "DESKTOP", "HANDSET", not self.target_mode_desktop, COLOR_CYAN, COLOR_PURPLE, sh_x1 + 345, sh_x1 + 650),
            ("switch_overnight_arm", "OVERNIGHT ARM", "STANDBY", "ARMED", self.overnight_arm, TEXT_MUTED, CLAUDE_AMBER, sh_x1 + 670, sh_x2 - 20),
        ]

        for s_node_id, s_title, opt_a, opt_b, is_right, col_a, col_b, sx1, sx2 in switches:
            draw.rounded_rectangle([sx1, sw_y1, sx2, sw_y2], radius=14, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
            draw.text((sx1 + 14, sw_y1 + 12), s_title, font=_get_font(17, bold=True), fill=TEXT_SECONDARY)

            rk_x1, rk_y1, rk_x2, rk_y2 = sx1 + 8, sw_y1 + 40, sx2 - 8, sw_y2 - 12
            draw.rounded_rectangle([rk_x1, rk_y1, rk_x2, rk_y2], radius=10, fill=CLAUDE_SURFACE, outline=CLAUDE_BORDER, width=1)
            mid_x = (rk_x1 + rk_x2) // 2
            if not is_right:
                draw.rounded_rectangle([rk_x1 + 2, rk_y1 + 2, mid_x - 1, rk_y2 - 2], radius=8, fill=(45, 43, 40), outline=CLAUDE_BORDER, width=1)
                draw.ellipse([rk_x1 + 10, rk_y1 + 12, rk_x1 + 18, rk_y1 + 20], fill=col_a)
                draw.text((rk_x1 + 10, rk_y1 + 36), opt_a, font=_get_font(16, bold=True), fill=CLAUDE_CREAM)
                draw.text((mid_x + 6, rk_y1 + 36), opt_b, font=_get_font(15, bold=False), fill=TEXT_MUTED)
            else:
                draw.rounded_rectangle([mid_x + 1, rk_y1 + 2, rk_x2 - 2, rk_y2 - 2], radius=8, fill=CLAUDE_TERRACOTTA_TINT, outline=col_b, width=1)
                draw.ellipse([rk_x2 - 20, rk_y1 + 12, rk_x2 - 12, rk_y1 + 20], fill=col_b)
                draw.text((rk_x1 + 10, rk_y1 + 36), opt_a, font=_get_font(15, bold=False), fill=TEXT_MUTED)
                draw.text((mid_x + 6, rk_y1 + 36), opt_b, font=_get_font(16, bold=True), fill=CLAUDE_CREAM)

            self.nodes[s_node_id] = AccessibilityNode(
                node_id=s_node_id,
                class_name="android.widget.Switch",
                bounds=(sx1, sw_y1, sx2, sw_y2),
                clickable=True,
                text=f"{s_title}: {opt_b if is_right else opt_a}",
                content_description=f"Companion Setting {s_title}",
                checked=is_right,
            )

        # 8-Key Actions / Triggers Pad Grid
        pad_y1 = sh_y1 + 345
        draw.text((sh_x1 + 20, pad_y1), "DIRECT TELEMETRY TRIGGERS", font=_get_font(18, bold=True), fill=CLAUDE_TERRACOTTA)
        key_w = 222
        key_h = 135
        k_gap_x = 22
        k_gap_y = 12
        k_start_x = sh_x1 + 20
        k_start_y = pad_y1 + 28

        pad_keys = [
            ("pad_mic_call", "01", "VOICE", "DUPLEX", CLAUDE_SAGE, "Live voice link"),
            ("card_take_screenshot", "02", "SCREEN", "PROOF", COLOR_PURPLE, "Capture 1080x2400"),
            ("pad_mem_nexus", "03", "MEMORY", "KNN TOP-K", COLOR_CYAN, "Vector recall"),
            ("pad_macro_run", "04", "MACRO", "ADAPTIVE", COLOR_LIME, "Self-healing replay"),
            ("card_trigger_sync", "05", "P4 SYNC", "SHA-256", CLAUDE_TERRACOTTA, "Canonical sync"),
            ("pad_pause_hitl", "06", "HITL", "OVERRIDE", CLAUDE_AMBER, "Pause & confirm"),
            ("card_toggle_theme", "07", "STEALTH", "DIM/LIT", CLAUDE_CREAM, "Ambient light mode"),
            ("card_device_health", "08", "HEALTH", "DIAG 0-ERR", CLAUDE_SAGE, "Companion health"),
        ]

        for idx, (k_node_id, k_idx_str, k_label, k_sub, k_accent, k_desc) in enumerate(pad_keys):
            row = idx // 4
            col = idx % 4
            kx1 = k_start_x + col * (key_w + k_gap_x)
            ky1 = k_start_y + row * (key_h + k_gap_y)
            kx2 = kx1 + key_w
            ky2 = ky1 + key_h

            draw.rounded_rectangle([kx1, ky1, kx2, ky2], radius=12, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
            draw.text((kx1 + 12, ky1 + 8), k_idx_str, font=_get_font(18, bold=True), fill=TEXT_MUTED)
            draw.ellipse([kx2 - 20, ky1 + 12, kx2 - 12, ky1 + 20], fill=k_accent)
            draw.text((kx1 + 12, ky1 + 45), k_label, font=_get_font(18, bold=True), fill=CLAUDE_CREAM)
            draw.text((kx1 + 12, ky1 + 75), k_sub, font=_get_font(15, bold=False), fill=k_accent)

            self.nodes[k_node_id] = AccessibilityNode(
                node_id=k_node_id,
                class_name="android.widget.Button",
                bounds=(kx1, ky1, kx2, ky2),
                clickable=True,
                text=f"{k_label} ({k_sub})",
                content_description=f"Action {k_idx_str}: {k_desc}",
            )

        # 11 Rust Crates Grid
        rack_y1 = k_start_y + 2 * (key_h + k_gap_y) + 10
        draw.text((sh_x1 + 20, rack_y1), "11 RUST GROUNDED CORES (PyO3 abi3-py39)", font=_get_font(18, bold=True), fill=CLAUDE_TERRACOTTA)
        r_w = 465
        r_h = 80
        r_gap_y = 10
        r_col1_x = sh_x1 + 20
        r_col2_x = sh_x1 + 495
        r_start_y = rack_y1 + 28

        rust_engines = [
            ("BUILTINS-RS", "4/4 PASS [100%]", "Session Intelligence • 0.12µs", "rack_builtins_rs", r_col1_x, 0),
            ("SYNC-RS", "5/5 PASS [2.02x]", "Distributed Sync Ledger", "rack_sync_rs", r_col1_x, 1),
            ("DUPLEX-RS", "10/10 PASS [VAD]", "Voice Perception Lab • 0.02ms", "rack_duplex_rs", r_col1_x, 2),
            ("SEMANTIC-RS", "9/9 PASS [SIMD]", "Cognitive Vector Space • Cosine", "rack_semantic_rs", r_col1_x, 3),
            ("COORDINATES-RS", "5/5 PASS [NORM]", "Spatial Coordinate Normalization", "rack_coordinates_rs", r_col1_x, 4),
            ("MOBILE-RS", "3/3 PASS [NDK]", "Android Native Bridge • JNI", "rack_mobile_rs", r_col1_x, 5),
            ("TTS-RS", "2/2 PASS [154x]", "Acoustic Speech Studio • 0-Alloc", "rack_tts_rs", r_col2_x, 0),
            ("IDS-RS", "4/4 PASS [3.0x]", "Identity & Entropy Core • 448ns", "rack_ids_rs", r_col2_x, 1),
            ("VISION-RS", "5/5 PASS [70x]", "Visual Perception • Sobel Flood", "rack_vision_rs", r_col2_x, 2),
            ("STREAMING-RS", "8/8 PASS [2.4x]", "Dialogue Stream Pipeline", "rack_streaming_rs", r_col2_x, 3),
            ("TEMPORAL-RS", "4/4 PASS [ZERO]", "Temporal Event Ledger • Chrono", "rack_temporal_rs", r_col2_x, 4),
            ("CRATE MESH BUS", "11/11 ARMED", "Unified Multi-Agent Mesh Bus", "rack_mesh_bus", r_col2_x, 5),
        ]

        for c_name, c_pass, c_desc, c_nid, rx1, r_row in rust_engines:
            ry1 = r_start_y + r_row * (r_h + r_gap_y)
            rx2 = rx1 + r_w
            ry2 = ry1 + r_h

            draw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=10, fill=CLAUDE_SURFACE_ALT, outline=CLAUDE_BORDER_SUBTLE, width=1)
            _draw_starburst(draw, (rx1 + 20, ry1 + 25), radius=7, fill=CLAUDE_TERRACOTTA)
            draw.text((rx1 + 35, ry1 + 12), c_name, font=_get_font(18, bold=True), fill=CLAUDE_CREAM)
            draw.text((rx1 + 35, ry1 + 42), c_desc, font=_get_font(14), fill=TEXT_SECONDARY)
            draw.rounded_rectangle([rx2 - 130, ry1 + 10, rx2 - 10, ry1 + 36], radius=8, fill=(25, 45, 32), outline=CLAUDE_SAGE, width=1)
            draw.text((rx2 - 124, ry1 + 14), c_pass[:11], font=_get_font(13, bold=True), fill=CLAUDE_SAGE)

            self.nodes[c_nid] = AccessibilityNode(
                node_id=c_nid,
                class_name="android.view.View",
                bounds=(rx1, ry1, rx2, ry2),
                clickable=False,
                text=f"{c_name}: {c_pass}",
                content_description=f"Companion Notebook Core {c_name}",
            )

        # Hardware Killswitch at bottom of sheet
        kw_x1, kw_y1, kw_x2, kw_y2 = sh_x1 + 20, r_start_y + 6 * (r_h + r_gap_y) + 12, sh_x2 - 20, r_start_y + 6 * (r_h + r_gap_y) + 95
        kw_fill = (45, 20, 20) if self.killswitch_engaged else CLAUDE_SURFACE_ALT
        kw_border = CLAUDE_ROSE if self.killswitch_engaged else CLAUDE_BORDER
        draw.rounded_rectangle([kw_x1, kw_y1, kw_x2, kw_y2], radius=12, fill=kw_fill, outline=kw_border, width=1)

        kw_status_text = "ENGAGED // PRIVACY ISOLATED" if self.killswitch_engaged else "OPERATIONAL // BUS LOCKED"
        kw_status_col = CLAUDE_ROSE if self.killswitch_engaged else CLAUDE_SAGE
        draw.text((kw_x1 + 25, kw_y1 + 14), "COMPANION PRIVACY & HARDWARE ISOLATION", font=_get_font(19, bold=True), fill=CLAUDE_CREAM)
        draw.text((kw_x1 + 25, kw_y1 + 46), f"STATUS: {kw_status_text} (TAP TO TOGGLE)", font=_get_font(15), fill=kw_status_col)

        latch_x1 = kw_x2 - 130
        draw.rounded_rectangle([latch_x1, kw_y1 + 12, kw_x2 - 15, kw_y2 - 12], radius=10, fill=CLAUDE_ROSE if self.killswitch_engaged else CLAUDE_TERRACOTTA)
        draw.text((latch_x1 + 22, kw_y1 + 22), "ISOLATE" if not self.killswitch_engaged else "RESUME", font=_get_font(17, bold=True), fill=CLAUDE_CREAM)

        self.nodes["btn_hardware_killswitch"] = AccessibilityNode(
            node_id="btn_hardware_killswitch",
            class_name="android.widget.Button",
            bounds=(kw_x1, kw_y1, kw_x2, kw_y2),
            clickable=True,
            text=f"Killswitch: {kw_status_text}",
            content_description="Companion Privacy & Bus Isolation Switch",
        )

    def _render_nav_bar(self, draw: ImageDraw.ImageDraw) -> None:
        """Render bottom Android companion navigation bar with Anthropic styling."""
        font_tab = _get_font(26, bold=True)
        nav_y1, nav_y2 = 2220, 2360

        draw.rounded_rectangle([40, nav_y1, 1040, nav_y2], radius=32, fill=CLAUDE_SURFACE, outline=CLAUDE_BORDER, width=1)

        tabs = [
            (ScreenId.CHAT, "Chat", "tab_chat", 60, 280),
            (ScreenId.CALL, "Voice", "tab_call", 310, 530),
            (ScreenId.ACTIONS, "Hub", "tab_actions", 560, 780),
            (ScreenId.SETTINGS, "Settings", "tab_settings", 810, 1020),
        ]

        for s_id, label, nid, x1, x2 in tabs:
            is_active = self.active_screen == s_id
            tab_cx = (x1 + x2) // 2
            bbox = font_tab.getbbox(label)
            tw = bbox[2] - bbox[0]
            tx = tab_cx - tw / 2 - bbox[0]
            ty = nav_y1 + 42 - bbox[1]
            if is_active:
                draw.rounded_rectangle([x1, nav_y1 + 18, x2, nav_y2 - 18], radius=24, fill=CLAUDE_TERRACOTTA)
                draw.text((tx, ty), label, font=font_tab, fill=CLAUDE_CREAM)
            else:
                draw.text((tx, ty), label, font=font_tab, fill=TEXT_SECONDARY)

            self.nodes[nid] = AccessibilityNode(
                node_id=nid,
                class_name="android.widget.Button",
                bounds=(x1, nav_y1, x2, nav_y2),
                clickable=True,
                text=label,
                content_description=f"Switch to {label} screen",
                checked=is_active,
            )

    def _render_home_bar(self, draw: ImageDraw.ImageDraw) -> None:
        """Render standard Android gesture navigation bar pill."""
        draw.rounded_rectangle([420, 2378, 660, 2388], radius=5, fill=(100, 116, 139))
        self.nodes["nav_home_bar"] = AccessibilityNode(
            node_id="nav_home_bar",
            class_name="android.view.View",
            bounds=(420, 2370, 660, 2395),
            clickable=True,
            text="Home Pill Bar",
            content_description="Android Home Navigation Gesture Bar",
        )

    # -------------------------------------------------------------------------
    # Accessibility Node Hierarchy Parser
    # -------------------------------------------------------------------------

    def get_accessibility_tree(self) -> dict[str, Any]:
        """
        Produce complete Accessibility Tree dictionary conforming to
        MobileTargetAdapter and standard Android accessibility format.
        """
        if self._cached_image is None or self._dirty:
            self.render()

        nodes_dict: dict[str, Any] = {}
        for nid, node in self.nodes.items():
            nodes_dict[nid] = node.to_dict()

        return {
            "screen": self.active_screen.value,
            "width": self.width,
            "height": self.height,
            "nodes": nodes_dict,
        }

    def find_node(self, node_id: str) -> AccessibilityNode | None:
        """Find an accessibility node by ID."""
        if self._cached_image is None or self._dirty:
            self.render()
        if node_id in self.nodes:
            return self.nodes[node_id]
        # Auto-reveal Under-The-Hood Specs sheet if an engine/telemetry node is queried
        if self.active_screen == ScreenId.ACTIONS and not self.system_specs_sheet_open:
            if node_id.startswith("rack_") or node_id.startswith("switch_") or node_id in (
                "btn_hardware_killswitch", "pad_mic_call", "card_take_screenshot",
                "pad_mem_nexus", "pad_macro_run", "card_trigger_sync",
                "pad_pause_hitl", "card_toggle_theme", "card_device_health"
            ):
                self.system_specs_sheet_open = True
                self.render()
                return self.nodes.get(node_id)
        return None

    def open_system_specs_sheet(self) -> None:
        """Open the under-the-hood engine and crate telemetry sheet."""
        self.system_specs_sheet_open = True
        self._dirty = True

    def close_system_specs_sheet(self) -> None:
        """Close the under-the-hood engine and crate telemetry sheet."""
        self.system_specs_sheet_open = False
        self._dirty = True

    def open_chat_composer(self) -> None:
        """Open inline expandable dialogue composer."""
        self.chat_composer_expanded = True
        self.is_input_focused = True
        self._dirty = True

    def close_chat_composer(self) -> None:
        """Close inline expandable dialogue composer."""
        self.chat_composer_expanded = False
        self.is_input_focused = False
        self._dirty = True

    def find_node_at(self, px: int, py: int) -> AccessibilityNode | None:
        """
        Hit test physical pixel coordinate against active interactive nodes.
        Prioritizes top-most (later rendered) interactive nodes over background containers.
        """
        if self._cached_image is None or self._dirty:
            self.render()

        best_node: AccessibilityNode | None = None
        for node in reversed(list(self.nodes.values())):
            if node.contains(px, py):
                if node.clickable or node.editable:
                    return node  # Top-most interactive target
                if best_node is None:
                    best_node = node
        return best_node

    # -------------------------------------------------------------------------
    # Dual-Mode Touch Input
    # -------------------------------------------------------------------------

    def tap(
        self,
        x: float | int,
        y: float | int,
        normalized: bool | None = None,
    ) -> dict[str, Any]:
        """
        Execute simulated tap at coordinates.
        Supports normalized [0..1000] and physical pixel [0..1080, 0..2400] space.
        """
        px, py = self.transformer.to_pixels(x, y, normalized=normalized)
        node = self.find_node_at(px, py)
        action_result = {"success": True, "pixel_coords": (px, py), "target_node": node.node_id if node else None, "action": "none"}

        if not node:
            return action_result

        # Handle Tab Navigation
        if node.node_id == "tab_chat":
            self.active_screen = ScreenId.CHAT
            self._dirty = True
            action_result["action"] = "switch_screen_chat"
        elif node.node_id == "tab_call":
            self.active_screen = ScreenId.CALL
            self._dirty = True
            action_result["action"] = "switch_screen_call"
        elif node.node_id == "tab_actions":
            self.active_screen = ScreenId.ACTIONS
            self._dirty = True
            action_result["action"] = "switch_screen_actions"
        elif node.node_id == "tab_settings":
            self.active_screen = ScreenId.SETTINGS
            self._dirty = True
            action_result["action"] = "switch_screen_settings"

        # Handle Settings Toggles
        elif node.node_id in ("switch_thinking_mode", "switch_target_mode", "switch_overnight_arm"):
            if node.node_id == "switch_thinking_mode":
                self.thinking_mode_deep = not self.thinking_mode_deep
                mode_str = "DEEP ARGON (15s)" if self.thinking_mode_deep else "FAST (0.8s)"
                self.last_sync_status = f"Thinking Mode: {mode_str}"
                self._dirty = True
                action_result["action"] = f"toggle_thinking_mode_{self.thinking_mode_deep}"
            elif node.node_id == "switch_target_mode":
                self.target_mode_desktop = not self.target_mode_desktop
                target_str = "DESKTOP" if self.target_mode_desktop else "HANDSET"
                self.last_sync_status = f"Target Active: {target_str}"
                self._dirty = True
                action_result["action"] = f"toggle_target_mode_{self.target_mode_desktop}"
            elif node.node_id == "switch_overnight_arm":
                self.overnight_arm = not self.overnight_arm
                self.last_sync_status = f"Overnight Mode: {'ARMED' if self.overnight_arm else 'STANDBY'}"
                self._dirty = True
                action_result["action"] = f"toggle_overnight_arm_{self.overnight_arm}"
        elif node.node_id.startswith("switch_"):
            setting_key = node.node_id.replace("switch_", "")
            if setting_key in self.settings:
                self.settings[setting_key] = not self.settings[setting_key]
                self._dirty = True
                action_result["action"] = f"toggle_{setting_key}_{self.settings[setting_key]}"

        # Handle Reset Button
        elif node.node_id == "btn_reset_state":
            self.reset_state()
            action_result["action"] = "reset_state"

        # Handle Chat Input & Send
        elif node.node_id == "chat_input":
            self.is_input_focused = True
            self._dirty = True
            action_result["action"] = "focus_chat_input"
        elif node.node_id == "btn_send":
            if self.input_draft.strip():
                self.chat_messages.append({"sender": "user", "text": self.input_draft.strip()})
                self.chat_messages.append({"sender": "assistant", "text": f"Ack: '{self.input_draft.strip()}' received."})
                self.input_draft = ""
                self.is_input_focused = False
                self._dirty = True
                action_result["action"] = "send_chat_message"

        # Handle Live Call Controls
        elif node.node_id == "btn_call_mute":
            self.call_muted = not self.call_muted
            self._dirty = True
            action_result["action"] = f"call_mute_{self.call_muted}"
        elif node.node_id == "btn_call_speaker":
            self.call_speaker = not self.call_speaker
            self._dirty = True
            action_result["action"] = f"call_speaker_{self.call_speaker}"
        elif node.node_id == "btn_call_end":
            self.call_active = False
            self.last_sync_status = "Call Ended"
            self._dirty = True
            action_result["action"] = "call_ended"

        # Handle Companion Living Room Sanctuary Actions
        elif node.node_id in ("orb_presence", "dock_voice_hero"):
            self.active_screen = ScreenId.CALL
            self._dirty = True
            action_result["action"] = "switch_screen_call"
        elif node.node_id == "dock_lens":
            self.last_sync_status = "Vision Proof Captured"
            self._dirty = True
            action_result["action"] = "capture_proof"
        elif node.node_id == "dock_input":
            self.chat_composer_expanded = not self.chat_composer_expanded
            self.is_input_focused = self.chat_composer_expanded
            self._dirty = True
            action_result["action"] = "toggle_chat_composer"
        elif node.node_id == "btn_collapse_composer":
            self.chat_composer_expanded = False
            self.is_input_focused = False
            self._dirty = True
            action_result["action"] = "collapse_chat_composer"
        elif node.node_id == "pill_system_specs":
            self.system_specs_sheet_open = not self.system_specs_sheet_open
            self._dirty = True
            action_result["action"] = "toggle_system_specs_sheet"
        elif node.node_id == "sheet_specs_close":
            self.system_specs_sheet_open = False
            self._dirty = True
            action_result["action"] = "close_system_specs_sheet"
        elif node.node_id in ("badge_memory_vault", "card_memory_glance"):
            self.last_sync_status = "Memory Vault: 14 Anchors Grounded"
            self._dirty = True
            action_result["action"] = "open_memory_vault"
        elif node.node_id == "spark_resume":
            self.chat_composer_expanded = True
            self.input_draft = "Regarding autonomous agent craftsmanship: "
            self.is_input_focused = True
            self._dirty = True
            action_result["action"] = "open_spark_resume"
        elif node.node_id == "spark_reflect":
            self.chat_composer_expanded = True
            self.input_draft = "Reflecting on what brought clarity today: "
            self.is_input_focused = True
            self._dirty = True
            action_result["action"] = "open_spark_reflect"

        # Handle Action Cards & OP-1 Trigger Pad Keys
        elif node.node_id == "pad_mic_call":
            self.active_screen = ScreenId.CALL
            self._dirty = True
            action_result["action"] = "switch_screen_call"
        elif node.node_id == "pad_mem_nexus":
            self.last_sync_status = "Memory Recall: 3 Vectors Grounded"
            self._dirty = True
            action_result["action"] = "memory_recall"
        elif node.node_id == "pad_macro_run":
            self.last_sync_status = "Macro Replay: Adaptive Re-anchored"
            self._dirty = True
            action_result["action"] = "macro_replay"
        elif node.node_id == "pad_pause_hitl":
            self.last_sync_status = "HITL Override: Agent Paused"
            self._dirty = True
            action_result["action"] = "hitl_override"
        elif node.node_id == "card_device_health":
            self.last_sync_status = f"Health Check: {self.battery_level}% Batt, 0 Errors, 11 Rust Engines OK"
            self._dirty = True
            action_result["action"] = "health_check"
        elif node.node_id == "btn_hardware_killswitch":
            self.killswitch_engaged = not self.killswitch_engaged
            self.last_sync_status = f"Killswitch: {'ENGAGED' if self.killswitch_engaged else 'DISENGAGED'}"
            self._dirty = True
            action_result["action"] = f"toggle_killswitch_{self.killswitch_engaged}"
        elif node.node_id == "card_trigger_sync":
            event = self.send_sync_event(
                event_type=SyncEventType.CAPABILITY_UPDATE.value,
                entity_type="MOBILE_TELEMETRY",
                entity_id="sim_mobile_01",
                payload={"battery": self.battery_level, "wifi": self.wifi_connected, "active_screen": self.active_screen.value},
            )
            self.last_sync_status = f"Sync Broadcast: {event.payload_hash[:12]}..."
            self._dirty = True
            action_result["action"] = "trigger_sync"
            action_result["event_id"] = event.event_id
        elif node.node_id == "card_take_screenshot":
            self.last_sync_status = "Screenshot Proof Captured"
            self._dirty = True
            action_result["action"] = "capture_proof"
        elif node.node_id == "card_toggle_theme":
            self.settings["ambient_aura"] = not self.settings.get("ambient_aura", True)
            self.last_sync_status = f"Ambient Mode: {'Emerald' if self.settings['ambient_aura'] else 'Dimmed'}"
            self._dirty = True
            action_result["action"] = "toggle_ambient_aura"

        return action_result

    def type_text(self, text: str) -> dict[str, Any]:
        """Type text into active input field or chat draft."""
        self.input_draft += text
        self.is_input_focused = True
        self._dirty = True
        return {"success": True, "draft": self.input_draft}

    def clear_text(self) -> dict[str, Any]:
        """Clear currently focused input text."""
        self.input_draft = ""
        self._dirty = True
        return {"success": True, "draft": ""}

    def swipe(
        self,
        start_x: float | int,
        start_y: float | int,
        end_x: float | int,
        end_y: float | int,
        duration_ms: int = 300,
        normalized: bool | None = None,
    ) -> dict[str, Any]:
        """
        Execute simulated swipe gesture.
        Horizontal swipes switch between navigation screens.
        """
        p_sx, p_sy = self.transformer.to_pixels(start_x, start_y, normalized=normalized)
        p_ex, p_ey = self.transformer.to_pixels(end_x, end_y, normalized=normalized)

        dx = p_ex - p_sx
        dy = p_ey - p_sy

        screens_order = [ScreenId.CHAT, ScreenId.CALL, ScreenId.ACTIONS, ScreenId.SETTINGS]
        curr_idx = screens_order.index(self.active_screen)

        action = "swipe_ignored"
        if abs(dx) > abs(dy) and abs(dx) > 150:
            if dx < 0:  # Swipe Left -> Next tab
                new_idx = min(curr_idx + 1, len(screens_order) - 1)
                self.active_screen = screens_order[new_idx]
                action = f"swipe_left_to_{self.active_screen.value}"
            else:       # Swipe Right -> Previous tab
                new_idx = max(curr_idx - 1, 0)
                self.active_screen = screens_order[new_idx]
                action = f"swipe_right_to_{self.active_screen.value}"
            self._dirty = True

        return {
            "success": True,
            "start": (p_sx, p_sy),
            "end": (p_ex, p_ey),
            "action": action,
            "current_screen": self.active_screen.value,
        }

    def press_key(self, key: str) -> dict[str, Any]:
        """Simulate hardware key events: BACK, HOME, ENTER."""
        key_upper = key.upper()
        if key_upper == "BACK":
            self.active_screen = ScreenId.ACTIONS
            self.is_input_focused = False
            self._dirty = True
            return {"success": True, "action": "back_to_actions"}
        elif key_upper == "HOME":
            self.active_screen = ScreenId.ACTIONS
            self._dirty = True
            return {"success": True, "action": "home"}
        elif key_upper == "ENTER":
            if self.input_draft:
                return self.tap(950, 2120, normalized=False)  # Tap send button
        return {"success": False, "action": f"unhandled_key_{key}"}

    def navigate_to(self, screen: ScreenId | str) -> bool:
        """Explicitly switch active screen."""
        if isinstance(screen, str):
            screen = ScreenId(screen.upper())
        self.active_screen = screen
        self._dirty = True
        return True

    def reset_state(self) -> None:
        """Reset simulator state to clean defaults."""
        self.settings = {
            "continuous_listening": True,
            "offline_sync": True,
            "haptic_feedback": True,
            "vad_acceleration": True,
            "ambient_aura": True,
        }
        self.input_draft = ""
        self.call_active = True
        self.call_muted = False
        self.call_speaker = True
        self.last_sync_status = "State Reset to Default"
        self._dirty = True

    # -------------------------------------------------------------------------
    # Simulated P4 Distributed Sync Packet Engine
    # -------------------------------------------------------------------------

    def send_sync_event(
        self,
        event_type: str,
        entity_type: str,
        entity_id: str,
        payload: dict[str, Any],
    ) -> SyncEvent:
        """
        Create and record an authentic P4 SyncEvent with canonical JSON serialization
        and SHA-256 payload hash verification (accelerated by sync_rs).
        """
        event_id = f"evt_mobile_{int(time.time() * 1000)}_{len(self.sync_packets_sent) + 1}"
        payload_hash = compute_payload_hash(payload)

        event = SyncEvent(
            event_id=event_id,
            origin_node_id=self.node_id,
            event_type=event_type,
            entity_type=entity_type,
            entity_id=entity_id,
            logical_sequence=len(self.sync_packets_sent) + 1,
            payload=payload,
            payload_hash=payload_hash,
        )

        assert event.verify_hash(), "Cryptographic hash verification failed on generated sync event!"
        self.sync_packets_sent.append(event)
        return event

    def receive_sync_event(self, event: SyncEvent | dict[str, Any]) -> tuple[bool, str]:
        """
        Process incoming sync packet, verifying cryptographic SHA-256 hash integrity.
        """
        if isinstance(event, dict):
            event = SyncEvent.from_dict(event)

        if not event.verify_hash():
            return False, f"Hash mismatch: expected {compute_payload_hash(event.payload)}, got {event.payload_hash}"

        self.sync_packets_received.append(event)
        self.last_sync_status = f"Received Event: {event.event_type}"
        self._dirty = True
        return True, "Sync event accepted and verified"

    # -------------------------------------------------------------------------
    # Observation & Screenshot Capture
    # -------------------------------------------------------------------------

    def capture_frame(self) -> Image.Image:
        """Get the active rendered frame buffer as a PIL Image."""
        if self._cached_image is None or self._dirty:
            return self.render()
        return self._cached_image

    def capture_base64(self, format: str = "PNG") -> str:
        """Return base64-encoded string of the current viewport."""
        img = self.capture_frame()
        buffer = io.BytesIO()
        img.save(buffer, format=format)
        return base64.b64encode(buffer.getvalue()).decode("utf-8")

    def capture_observation(self) -> tuple[str, str, int, int]:
        """Return (base64_img, mime_type, width, height) for Computer Use Runtime."""
        b64 = self.capture_base64("PNG")
        return b64, "image/png", self.width, self.height

    def save_screenshot(self, output_path: str | Path) -> str:
        """Save high-resolution snapshot to disk."""
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        img = self.capture_frame()
        img.save(path, format="PNG")
        return str(path.resolve())
