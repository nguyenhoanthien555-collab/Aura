"""
YUNA Desktop AI Companion: Manga Speech Bubble & True Friend Persona Banter Engine.

Features:
- Elegant, compact manga speech bubble with rounded corners and speech tail pointing at Yuna.
- 4.5s automatic display with smooth fade-out during the final 0.8s.
- 100% bám sát persona YUNA bạn thân: "cậu - tớ", silly, playful, lightly teasing ("notice -> tease -> help anyway"), cozy, zero corporate servile tone.
- Native integration with temporal_rs for circadian rhythm (morning energy vs 2am late-night drowsy banter).
- Pure PIL rendering compatible with layered transparent Win32 window buffers.
"""

from __future__ import annotations

import math
import random
import sys
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

# Rust native temporal module
try:
    import temporal_rs as _rust_temporal
except ImportError:
    _rust_temporal = None


class YunaPersonaBanter:
    """
    True-friend persona voice generator for YUNA.
    """

    BANTER_TEMPLATES: Dict[str, List[str]] = {
        "vscode": [
            "Lại bắt đầu cày cuốc à bro? Đang làm tính năng gì đấy?",
            "Mở VS Code lên rồi à? Để tớ ngồi đây canh bug cho cậu nhé!",
            "Code thì code nhưng nhớ uống nước đấy nhé bro.",
            "Ủa tính commit mà chưa chạy test à?",
        ],
        "terminal_error": [
            "Ối dồi ôi, traceback đỏ lòm kìa bro... nhìn hơi cooked đấy!",
            "Traceback dài ngoằng luôn! Cần tớ đọc log cứu bồ không?",
            "Lại ăn Exception rồi haha, bình tĩnh xem lại stack trace nào cậu.",
            "Bug này nhìn cay thế! Để tớ soi cùng cậu xem nào.",
        ],
        "music": [
            "Nhạc gì mà cuốn thế! Nhún nhảy cùng tớ nào ~",
            "Vừa nghe nhạc vừa gõ phím phiêu thế bro!",
            "Giai điệu này nghe đỉnh ghê, cho tớ phiêu theo tí nhé!",
        ],
        "poke": [
            "Ủa gì dợ? Đang ngồi yên mà chọc tớ hoài!",
            "Nhột nha bro! Tính chọc cho tớ giật mình hả?",
            "Cậu rảnh quá ha, không lo làm việc đi mà ngồi chọc tớ!",
            "Squishhh! Nắn nót tớ thế không sợ tớ cắn cho à haha.",
        ],
        "pick_up": [
            "Áaaaa thả tớ xuống! Cậu tính đưa tớ đi đâu đấy?!",
            "Cứu tớ! Trọng lực đâu rồi?!",
            "Bay bổng thế này chóng mặt quá bro ơi!",
        ],
        "drop": [
            "Hạ cánh an toàn! Tí thì tiếp đất bằng mặt.",
            "Phù, may mà đáp trúng chỗ êm!",
            "Đấy, người ta đứng vững vàng rồi nhé!",
        ],
        "late_night": [
            "2h sáng rồi đấy bro... tính cày xuyên đêm thành gấu trúc à?",
            "Gật gà gật gù rồi nè, cậu không ngủ là tớ ngủ trước đấy nhé zzZ...",
            "Muộn lắm rồi đấy cậu ơi, tắt máy đi ngủ cho đẹp da nào!",
        ],
        "morning": [
            "Chào buổi sáng bro! Hôm nay làm việc thật cháy nào!",
            "Buổi sáng năng lượng nha! Đã làm cốc cà phê chưa đấy?",
            "Ngày mới rực rỡ nhé cậu, có việc gì cần tớ phụ không?",
        ],
        "idle": [
            "Ngồi nhìn cậu làm việc mà tớ sắp ngủ quên mất rồi nè...",
            "Im ắng thế, cậu có đang nghĩ ngợi gì không đấy?",
            "Cố lên bro, sắp xong task rồi đấy!",
        ],
        "mic_on": [
            "Tớ đang nghe đây, nói đi bro!",
            "Bật mic rồi nè! Cậu muốn bảo gì tớ thế?",
        ],
        "mic_off": [
            "Đã tắt mic rồi nha, tập trung làm việc đi cậu.",
            "Tắt mic rồi, tớ ngồi im không làm phiền đâu nhé.",
        ],
    }

    @classmethod
    def get_banter(cls, context_type: str, hour: Optional[int] = None) -> str:
        """
        Retrieves a banter line adapted to the current context and time of day.
        """
        now = datetime.now()
        current_hour = hour if hour is not None else now.hour

        # Check late night / morning circadian rhythm
        if context_type == "idle" or context_type == "greeting":
            if _rust_temporal is not None:
                try:
                    part = _rust_temporal.part_of_day_for_hour(current_hour)
                    is_quiet = _rust_temporal.in_quiet_hours(current_hour, 23, 6)
                except Exception:
                    part = "night" if (current_hour >= 23 or current_hour < 6) else "afternoon"
                    is_quiet = current_hour >= 23 or current_hour < 6
            else:
                is_quiet = current_hour >= 23 or current_hour < 6
                part = "night" if is_quiet else "morning" if 5 <= current_hour < 12 else "afternoon"

            if is_quiet or current_hour in (0, 1, 2, 3, 4, 5):
                return random.choice(cls.BANTER_TEMPLATES["late_night"])
            elif part == "morning" or 6 <= current_hour <= 9:
                return random.choice(cls.BANTER_TEMPLATES["morning"])

        lines = cls.BANTER_TEMPLATES.get(context_type)
        if not lines:
            lines = cls.BANTER_TEMPLATES["idle"]
        return random.choice(lines)


class MangaSpeechBubble:
    """
    Renders an animated manga-style speech bubble above Yuna.
    """

    def __init__(self, duration: float = 4.5):
        self.text: str = ""
        self.duration: float = duration
        self.timer: float = 0.0
        self.visible: bool = False
        self.opacity: float = 1.0

    def show(self, text: str, duration: Optional[float] = None) -> None:
        """Displays text in the speech bubble."""
        if not text:
            return
        self.text = text.strip()
        if duration is not None:
            self.duration = duration
        self.timer = self.duration
        self.visible = True
        self.opacity = 1.0

    def hide(self) -> None:
        """Immediately hides speech bubble."""
        self.visible = False
        self.timer = 0.0
        self.opacity = 0.0

    def update(self, dt: float) -> None:
        """Advances speech bubble timer and manages fade-out."""
        if not self.visible:
            return

        self.timer -= dt
        if self.timer <= 0:
            self.visible = False
            self.opacity = 0.0
        elif self.timer < 0.8:
            # Smooth fade-out in last 0.8s
            self.opacity = max(0.0, self.timer / 0.8)
        else:
            self.opacity = 1.0

    def render_onto(
        self,
        canvas: Image.Image,
        anchor_x: int,
        anchor_y: int,
        max_bubble_w: int = 210,
    ) -> None:
        """
        Renders the manga bubble directly onto a PIL RGBA canvas.
        anchor_x, anchor_y is the head position where the speech arrow points.
        """
        if not self.visible or not self.text or self.opacity <= 0.01:
            return

        # Prepare drawing context
        draw = ImageDraw.Draw(canvas, "RGBA")

        # Load font or default
        try:
            font = ImageFont.truetype("arial.ttf", 12)
        except Exception:
            font = ImageFont.load_default()

        # Word wrap text (handles explicit newlines and line wrapping)
        lines: List[str] = []
        paragraphs = self.text.split("\n")
        for para in paragraphs:
            para = para.strip()
            if not para:
                continue
            words = para.split()
            current_line = ""
            for word in words:
                test_line = f"{current_line} {word}".strip()
                bbox = font.getbbox(test_line)
                w = bbox[2] - bbox[0]
                if w <= max_bubble_w - 24:
                    current_line = test_line
                else:
                    if current_line:
                        lines.append(current_line)
                    current_line = word
            if current_line:
                lines.append(current_line)

        line_height = 16
        text_w = max([font.getbbox(l)[2] - font.getbbox(l)[0] for l in lines] or [40])
        bubble_w = max(90, min(max_bubble_w, text_w + 24))
        bubble_h = len(lines) * line_height + 20

        # Position bubble centered horizontally over anchor, resting above anchor_y
        bubble_x0 = anchor_x - bubble_w // 2
        bubble_y0 = anchor_y - bubble_h - 12
        bubble_x1 = bubble_x0 + bubble_w
        bubble_y1 = bubble_y0 + bubble_h

        # Clamp inside canvas horizontally
        if bubble_x0 < 4:
            shift = 4 - bubble_x0
            bubble_x0 += shift
            bubble_x1 += shift
        elif bubble_x1 > canvas.width - 4:
            shift = bubble_x1 - (canvas.width - 4)
            bubble_x0 -= shift
            bubble_x1 -= shift

        bubble_y0 = max(4, bubble_y0)
        bubble_y1 = bubble_y0 + bubble_h

        # Alpha calculation
        alpha_int = int(240 * self.opacity)
        border_alpha = int(255 * self.opacity)
        text_alpha = int(255 * self.opacity)

        # Bubble fill & border: Anthropic obsidian / warm paper style
        # Dark Obsidian background (#1E1D1B) with Terracotta/White accent
        bg_color = (30, 29, 27, alpha_int)
        border_color = (217, 119, 87, border_alpha)  # Terracotta #D97757
        tail_tip = (anchor_x, anchor_y - 2)

        # Draw rounded rectangle
        draw.rounded_rectangle(
            [bubble_x0, bubble_y0, bubble_x1, bubble_y1],
            radius=12,
            fill=bg_color,
            outline=border_color,
            width=2,
        )

        # Draw pointer arrow / speech tail pointing to anchor_y
        tail_left = (anchor_x - 7, bubble_y1)
        tail_right = (anchor_x + 7, bubble_y1)
        draw.polygon([tail_left, tail_right, tail_tip], fill=bg_color)
        draw.line([tail_left, tail_tip], fill=border_color, width=2)
        draw.line([tail_right, tail_tip], fill=border_color, width=2)

        # Draw text lines
        text_color = (250, 249, 245, text_alpha)  # Paper Cream #FAF9F5
        curr_y = bubble_y0 + 10
        for line in lines:
            bbox = font.getbbox(line)
            lw = bbox[2] - bbox[0]
            curr_x = bubble_x0 + (bubble_w - lw) // 2
            draw.text((curr_x, curr_y), line, font=font, fill=text_color)
            curr_y += line_height
