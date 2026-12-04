"""Full-stack deterministic Yuna workload for `fast-anything` profiling & benchmarking.

Covers ALL major Yuna Python runtime subsystems:
  1. Vision capture (`vision.capture._bgrx_to_rgb`) — 1280x720 desktop frame conversion
  2. Agent computer-use safety (`agent.safety_gate.local_pixel_delta_rgb`) — 32x32 tile change detection
  3. Memory indexing & retrieval (`memory.embeddings`, `memory.retrieval`, `memory.semantic`)
  4. Brain persona & style (`brain.persona`, `brain.persona_validator`, `brain.style`)

Run:
    .venv\\Scripts\\python.exe -m scripts.benchmark_yuna_full_stack
    fast-anything scan -- .venv\\Scripts\\python.exe -m scripts.benchmark_yuna_full_stack
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from agent.safety_gate import local_pixel_delta_rgb
from brain.persona import resolve, words_of
from brain.persona_validator import validate
from brain.style import AuraStyle, hide_code, restore_code
from memory.embeddings import HashingEmbeddingProvider
from memory.episodic import EpisodicStore
from memory.models import Base
from memory.retrieval import RankedRetriever, tokenize
from memory.semantic import HybridRetriever, SemanticIndexer, SemanticRetriever
from vision.capture import _bgrx_to_rgb

NOW = datetime(2026, 12, 4, 16, 0, 0)

TOPICS = [
    ("Cậu thích lập trình Kotlin và Rust cho dự án Yuna Android companion", "project"),
    ("Hôm nay vừa sửa xong lỗi TrustedHTML trên Gemini WebView bridge", "work"),
    ("Báo thức sáng đặt lúc 6 giờ 30 phút các ngày trong tuần", "routine"),
    ("Yuna dùng tông màu Warm Silk và Obsidian nhẹ mắt vào ban đêm", "preference"),
    ("Tối cuối tuần hay nghe nhạc lo-fi khi debug shader và animation", "hobby"),
    ("Dự án đang chạy 632 unit test trên cả standard và automation flavor", "project"),
    ("Nhớ chuẩn bị kế hoạch du lịch Đà Lạt vào cuối tháng này", "plan"),
    ("Chuyển bộ nhớ trò chuyện sang SQLite WAL kết hợp FTS4 tìm kiếm tiếng Việt", "project"),
    ("Thích cà phê sữa đá ít ngọt mỗi sáng trước khi mở IDE", "preference"),
    ("Cần tối ưu tốc độ truy xuất ký ức ngữ nghĩa và phân tích văn bản tiếng Việt", "work"),
]

QUERIES = [
    "dự án Yuna Android Kotlin Rust",
    "lỗi TrustedHTML Gemini WebView",
    "báo thức buổi sáng mấy giờ",
    "tông màu giao diện ban đêm",
    "nghe nhạc gì lúc debug",
    "unit test standard automation",
    "kế hoạch đi Đà Lạt",
    "SQLite WAL FTS4 tiếng Việt",
]

SAMPLE_REPLIES = [
    "Certainly! Chào cậu, tớ thấy lỗi này ở `tao_count` chứ không phải ở cậu đâu 😄😄😄. Cậu kiểm tra lại nhé cậu! Let me know if you need anything else.",
    "Of course! Ông xem lại đoạn code ```python\ndef foo():\n    return 'mày tao'\n``` rồi gửi log cho tớ nhé. I hope this helps!",
    "Chỗ này tớ chưa chắc lắm, để mình kiểm tra lại SQLite WAL rồi báo cậu liền nha 🚀🚀🚀🚀.",
    "Sure thing! Mày đừng lo, hôm nay test xanh hết rồi đó cậu. Cậu nghỉ tay uống nước đi cậu!",
    "As an AI assistant, tớ nghĩ hướng dùng PyO3 cho hàm nóng gọn hơn nhiều. Cậu muốn chạy benchmark trước không?",
]


def _make_synthetic_frames(width: int = 320, height: int = 180) -> tuple[bytes, bytes, bytes]:
    """Deterministic BGRX + RGB before/after frame pair for vision & safety_gate."""
    pixels = width * height
    bgrx = bytearray(pixels * 4)
    for i in range(pixels):
        base = i * 4
        bgrx[base] = (i * 7) & 0xFF
        bgrx[base + 1] = (i * 13 + 31) & 0xFF
        bgrx[base + 2] = (i * 29 + 73) & 0xFF
        bgrx[base + 3] = 255
    before_rgb = _bgrx_to_rgb(bytes(bgrx))
    after = bytearray(before_rgb)
    # Apply a clear local UI button highlight in a 40x24 patch
    for y in range(60, 84):
        for x in range(110, 150):
            p = (y * width + x) * 3
            after[p] = min(255, after[p] + 140)
            after[p + 1] = min(255, after[p + 1] + 90)
            after[p + 2] = max(0, after[p + 2] - 80)
    return bytes(bgrx), before_rgb, bytes(after)


def run_full_stack() -> dict[str, int | float]:
    # 1. Vision BGRX -> RGB conversion (12 frames of 640x360 = ~11MB total)
    vw, vh = 640, 360
    big_bgrx = bytes((i * 17) & 0xFF for i in range(vw * vh * 4))
    rgb_bytes = 0
    for _ in range(12):
        converted = _bgrx_to_rgb(big_bgrx)
        rgb_bytes += len(converted)

    # 2. Agent Safety Gate local_pixel_delta_rgb (12 before/after action verifications at 320x180)
    sw, sh = 320, 180
    _bgrx_s, before_rgb, after_rgb = _make_synthetic_frames(sw, sh)
    delta_sum = 0.0
    for step in range(12):
        if step % 3 == 0:
            delta_sum += local_pixel_delta_rgb(before_rgb, before_rgb, sw, sh)
        else:
            delta_sum += local_pixel_delta_rgb(before_rgb, after_rgb, sw, sh)

    # 3. Memory embeddings + hybrid retrieval (180 memories, 4 batch embeds, 32 queries)
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    store = EpisodicStore(session=session)
    texts = []
    for idx in range(180):
        base_text, cat = TOPICS[idx % len(TOPICS)]
        content = f"{base_text} — đợt {idx // len(TOPICS) + 1} #{idx:03d}"
        texts.append(content)
        store.remember(
            content=content,
            category=cat,
            importance=round(0.4 + (idx % 6) * 0.1, 2),
            confidence=0.85,
            occurred_at=NOW - timedelta(days=(idx * 3) % 120 + 1),
        )

    provider = HashingEmbeddingProvider()
    indexer = SemanticIndexer(provider, session=session, store=store)
    indexer.reindex()
    batch_count = 0
    for _ in range(4):
        batch_count += len(provider.embed_batch(texts))

    lexical = RankedRetriever(store, clock=lambda: NOW, scope=180)
    semantic = SemanticRetriever(store, indexer, clock=lambda: NOW, scope=180)
    hybrid = HybridRetriever(lexical, semantic)
    tok_total = 0
    retrieved_total = 0
    for _ in range(4):
        for q in QUERIES:
            tok_total += len(tokenize(q))
            retrieved_total += len(hybrid.rank_full(q, limit=5))

    # 4. Brain persona resolution + validator + style cleanup (600 turns)
    styler = AuraStyle()
    persona_state = resolve(
        history=[],
        user_message="Nay code mệt quá Yuna ơi, tớ với cậu soi bug tiếp nhé",
    )
    cleaned_chars = 0
    words_total = 0
    for i in range(600):
        raw = SAMPLE_REPLIES[i % len(SAMPLE_REPLIES)]
        words_total += len(words_of(raw))
        hidden, blocks = hide_code(raw)
        _ = restore_code(hidden, blocks)
        cleaned_chars += len(styler.style(validate(raw, persona_state)))

    return {
        "rgb_bytes": rgb_bytes,
        "delta_sum": round(delta_sum, 4),
        "batch_count": batch_count,
        "tok_total": tok_total,
        "retrieved_total": retrieved_total,
        "words_total": words_total,
        "cleaned_chars": cleaned_chars,
    }


def main() -> int:
    stats = run_full_stack()
    print(
        f"YUNA full-stack: rgb_bytes={stats['rgb_bytes']} delta_sum={stats['delta_sum']} "
        f"batch={stats['batch_count']} toks={stats['tok_total']} "
        f"retrieved={stats['retrieved_total']} words={stats['words_total']} "
        f"cleaned={stats['cleaned_chars']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
