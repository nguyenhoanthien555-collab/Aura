"""Run the existing prompt memory boundary through the SQLx wheel."""

import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.paths import PROJECT_ROOT
from core.temporal import TemporalClock
from memory.embeddings import EmbeddingMetadata, EmbeddingUnavailableError
from memory.models import Base, EpisodicMemory, SemanticVector
from memory.pipeline import build_memory_pipeline
from memory.semantic import encode_vector


class FixtureEmbedding:
    def __init__(self):
        self.calls = 0
        self.unavailable = False

    def metadata(self):
        return EmbeddingMetadata("fixture", "two", 2, "1", "local")

    def embed(self, _text):
        self.calls += 1
        if self.unavailable:
            raise EmbeddingUnavailableError("fixture failure")
        return [1.0, 0.0]


@pytest.fixture
def seeded(tmp_path, monkeypatch):
    path = tmp_path / "memory.db"
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    provider = FixtureEmbedding()
    monkeypatch.setattr("memory.embeddings.build_embedding_provider", lambda _settings: provider)
    clock = TemporalClock(now=lambda: datetime(2026, 11, 30, 12))
    with Session(engine) as session:
        session.add_all([
            EpisodicMemory(
                id=1, content="the rust lexical match", category="project", source="user",
                occurred_at="2026-11-28", created_at="2026-11-29",
            ),
            EpisodicMemory(
                id=2, content="Tokio runtime", category="project", source="inferred",
                occurred_at="2026-11-29", created_at="2026-11-29",
            ),
            EpisodicMemory(
                id=3, content="rust future event", category="event", source="user",
                occurred_at="2026-12-01", created_at="2026-11-29",
            ),
            EpisodicMemory(
                id=4, content="rust future plan", category="plan", source="user",
                occurred_at="2026-12-02", created_at="2026-11-29",
            ),
            SemanticVector(
                memory_id=2, provider="fixture", model="two", version="1", dimensions=2,
                vector=encode_vector([1.0, 0.0]),
            ),
        ])
        session.commit()
        yield path, session, clock, provider
    engine.dispose()


def build(session, clock, *, recall=True, scope=400):
    return build_memory_pipeline(
        {"memory": {"native_hybrid": True, "recall": recall, "retrieval_scope": scope,
                    "semantic": {"enabled": True, "provider": "hashing"}}},
        session=session,
        clock=clock,
    )


def test_missing_wheel_and_recall_disabled_preserve_existing_paths(seeded, monkeypatch):
    _, session, clock, provider = seeded
    monkeypatch.setitem(sys.modules, "yuna_memory_rs", None)
    pipeline = build(session, clock)
    assert pipeline.retriever.native_reader is None
    assert any("Tokio" in line for line in pipeline.retriever.search("rust"))
    prior_calls = provider.calls
    disabled = build(session, clock, recall=False)
    assert disabled.memory_lines("rust", max_user_model=0) == []
    assert provider.calls == prior_calls


def test_native_rank_reads_provenance_and_preserves_database(seeded):
    if os.environ.get("YUNA_NATIVE_MODE") != "native":
        pytest.importorskip("yuna_memory_rs")
    path, session, clock, provider = seeded
    assert build(session, clock).retriever.native_reader is None
    migration = PROJECT_ROOT / "rust/yuna-memory/migrations/0001_episode_search.sql"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(migration.read_text(encoding="utf-8"))
    original = path.read_bytes()

    pipeline = build(session, clock)
    retriever = pipeline.retriever
    assert retriever.native_reader is not None
    results = {result.memory_id: result for result in retriever.rank_full("rust", limit=5)}
    assert set(results) == {1, 2, 4}
    assert results[2].source == "inferred"
    assert results[2].semantic_score == pytest.approx(1.0)
    assert results[1].source == "user"
    assert results[1].lexical_score > 0
    lines = pipeline.memory_lines("rust", max_episodic=5, max_user_model=0)
    assert any("Tokio runtime" in line for line in lines)
    assert any("future plan" in line for line in lines)
    assert all("future event" not in line for line in lines)
    bounded = build(session, clock, scope=1)
    assert {hit.memory_id for hit in bounded.retriever.rank_full("rust", limit=5)} == {2, 4}

    provider.unavailable = True
    assert {hit.memory_id for hit in retriever.rank_full("rust", limit=5)} == {1, 4}
    assert retriever.last_mode == "lexical_fallback"
    assert retriever.rank_full("the and", limit=5) == []
    assert path.read_bytes() == original

    bounded.retriever.native_reader.close()
    retriever.native_reader.close()
    provider.unavailable = False
    calls = provider.calls
    assert {hit.memory_id for hit in retriever.rank_full("rust", limit=5)} == {1, 4}
    assert retriever.last_mode == "lexical_fallback"
    assert provider.calls == calls + 1
