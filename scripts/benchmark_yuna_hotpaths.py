"""Representative deterministic Yuna Python hot-path workload for `fast-anything`.

Exercises Yuna's real pure-Python runtime paths with synthetic Vietnamese & English data:
  1. Local semantic embedding (`memory.embeddings.HashingEmbeddingProvider`)
  2. Lexical + Hybrid episodic memory retrieval (`memory.retrieval`, `memory.semantic`)
  3. Persona register validation & style cleanup (`brain.persona`, `brain.persona_validator`, `brain.style`)

Run:
    .venv\\Scripts\\python.exe -m scripts.benchmark_yuna_hotpaths
    fast-anything scan -- .venv\\Scripts\\python.exe -m scripts.benchmark_yuna_hotpaths
"""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from brain.persona import PronounStyle, resolve
from brain.persona_validator import validate
from brain.style import AuraStyle
from memory.embeddings import HashingEmbeddingProvider
from memory.episodic import EpisodicStore
from memory.models import Base
from memory.retrieval import RankedRetriever, tokenize
from memory.semantic import HybridRetriever, SemanticIndexer, SemanticRetriever

NOW = datetime(2026, 12, 4, 15, 0, 0)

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
    "sở thích uống cà phê buổi sáng",
    "tối ưu tốc độ ký ức ngữ nghĩa",
    "món ăn trưa hôm nay chưa lưu",
    "cấu hình mạng proxy không liên quan",
]

SAMPLE_REPLIES = [
    "Certainly! Chào cậu, tớ thấy lỗi này ở `tao_count` chứ không phải ở cậu đâu 😄😄😄. Cậu kiểm tra lại nhé cậu! Let me know if you need anything else.",
    "Of course! Ông xem lại đoạn code ```python\ndef foo():\n    return 'mày tao'\n``` rồi gửi log cho tớ nhé. I hope this helps!",
    "Chỗ này tớ chưa chắc lắm, để mình kiểm tra lại SQLite WAL rồi báo cậu liền nha 🚀🚀🚀🚀.",
    "Sure thing! Mày đừng lo, hôm nay test xanh hết rồi đó cậu. Cậu nghỉ tay uống nước đi cậu!",
    "As an AI assistant, tớ nghĩ hướng dùng PyO3 cho hàm nóng gọn hơn nhiều. Cậu muốn chạy benchmark trước không?",
]


def build_corpus(count: int = 240) -> list[tuple[str, str, int, float, float]]:
    rows = []
    for idx in range(count):
        base_text, cat = TOPICS[idx % len(TOPICS)]
        text = f"{base_text} — ghi chú đợt {idx // len(TOPICS) + 1} mã mục #{idx:03d}"
        days_old = (idx * 3) % 180 + 1
        importance = round(0.4 + (idx % 6) * 0.1, 2)
        confidence = round(0.75 + (idx % 4) * 0.05, 2)
        rows.append((text, cat, days_old, importance, confidence))
    return rows


def run_workload() -> dict[str, float | int]:
    started = time.perf_counter()

    # 1. Semantic embedding + indexing over 240 episodic memories
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    store = EpisodicStore(session=session)

    corpus = build_corpus(240)
    for content, category, days_old, importance, confidence in corpus:
        store.remember(
            content=content,
            category=category,
            importance=importance,
            confidence=confidence,
            occurred_at=NOW - timedelta(days=days_old),
        )

    provider = HashingEmbeddingProvider()
    indexer = SemanticIndexer(provider, session=session, store=store)
    indexer.reindex()

    # Also exercise batch embedding directly (typical background reindex/clustering)
    texts = [row[0] for row in corpus]
    batch_vecs = []
    for _ in range(8):
        batch_vecs = provider.embed_batch(texts)

    # 2. Lexical + Semantic + Hybrid retrieval across 60 queries
    lexical = RankedRetriever(store, clock=lambda: NOW, scope=240)
    semantic = SemanticRetriever(store, indexer, clock=lambda: NOW, scope=240)
    hybrid = HybridRetriever(lexical, semantic)

    retrieved_total = 0
    for round_idx in range(5):
        for q in QUERIES:
            _ = tokenize(q)
            res = hybrid.rank_full(q, limit=5)
            retrieved_total += len(res)

    # 3. Persona resolution + validator + styler over 250 turns
    styler = AuraStyle()
    persona_state = resolve(
        history=[],
        user_message="Nay code mệt quá Yuna ơi, tớ với cậu soi bug tiếp nhé",
    )
    cleaned_chars = 0
    for i in range(250):
        raw = SAMPLE_REPLIES[i % len(SAMPLE_REPLIES)]
        cleaned = styler.style(validate(raw, persona_state))
        cleaned_chars += len(cleaned)

    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
    return {
        "memories": len(corpus),
        "batch_vecs": len(batch_vecs),
        "retrieved_total": retrieved_total,
        "cleaned_chars": cleaned_chars,
        "elapsed_ms": elapsed_ms,
    }


def main() -> int:
    stats = run_workload()
    print(
        f"YUNA hot-path workload: memories={stats['memories']} "
        f"vecs={stats['batch_vecs']} retrieved={stats['retrieved_total']} "
        f"cleaned_chars={stats['cleaned_chars']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
