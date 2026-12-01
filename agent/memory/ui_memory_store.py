"""
Vectorized & Fingerprinted UI Memory Store.

Embeds and indexes UI screen states using local or remote EmbeddingProviders,
enabling semantic memory queries:
"Have I seen a UI like this before, and what action succeeded last time?"

Phase 6A: Episodic State Memory & Embedding Pipeline.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from agent.memory.models import ActionStep, SemanticUIState, TrajectoryStep
from core.logger import logger
from memory.embeddings import EmbeddingProvider, HashingEmbeddingProvider


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


@dataclass
class UIStateMemoryEntry:
    """An indexed screen state in episodic UI memory."""

    state_id: str
    dense_hash: str
    target: str
    app_identity: str
    summary: str
    raw_text: str
    vector: list[float]
    successful_actions: list[dict[str, Any]] = field(default_factory=list)
    visit_count: int = 1
    last_seen: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "state_id": self.state_id,
            "dense_hash": self.dense_hash,
            "target": self.target,
            "app_identity": self.app_identity,
            "summary": self.summary,
            "raw_text": self.raw_text,
            "vector": self.vector,
            "successful_actions": self.successful_actions,
            "visit_count": self.visit_count,
            "last_seen": self.last_seen,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UIStateMemoryEntry:
        return cls(
            state_id=str(data.get("state_id", "")),
            dense_hash=str(data.get("dense_hash", "")),
            target=str(data.get("target", "desktop")),
            app_identity=str(data.get("app_identity", "")),
            summary=str(data.get("summary", "")),
            raw_text=str(data.get("raw_text", "")),
            vector=list(data.get("vector", [])),
            successful_actions=list(data.get("successful_actions", [])),
            visit_count=int(data.get("visit_count", 1)),
            last_seen=float(data.get("last_seen", time.time())),
        )


class UIMemoryStore:
    """
    Episodic UI vector store that correlates screen states with successful actions.
    Combines fast hash lookup with semantic vector retrieval.
    """

    def __init__(
        self,
        embedding_provider: Optional[EmbeddingProvider] = None,
        storage_file: Optional[str] = None,
    ):
        self._lock = threading.RLock()
        self.embedder: EmbeddingProvider = embedding_provider or HashingEmbeddingProvider()

        if storage_file is None:
            base_dir = os.path.join(os.getcwd(), "data", "memory")
            os.makedirs(base_dir, exist_ok=True)
            storage_file = os.path.join(base_dir, "ui_memory.json")
        self.storage_file = Path(storage_file)

        # In-memory indices
        self._entries_by_id: dict[str, UIStateMemoryEntry] = {}
        self._entries_by_hash: dict[str, UIStateMemoryEntry] = {}

        self.load()

    def store_state(
        self,
        state: SemanticUIState,
        action: Optional[ActionStep] = None,
        is_success: bool = True,
    ) -> UIStateMemoryEntry:
        """
        Index or update a screen state and optionally associate a successful action.
        """
        with self._lock:
            # Check if dense hash already known
            existing = self._entries_by_hash.get(state.dense_hash)
            if existing is not None:
                existing.visit_count += 1
                existing.last_seen = time.time()
                if action and is_success:
                    self._append_action_if_unique(existing, action)
                self.save()
                return existing

            # Embed the semantic summary & prominent visible text
            embed_text = f"{state.app_identity} {state.summary} {state.raw_text_summary[:500]}"
            vector = self.embedder.embed(embed_text)

            entry = UIStateMemoryEntry(
                state_id=state.state_id,
                dense_hash=state.dense_hash,
                target=state.target,
                app_identity=state.app_identity,
                summary=state.summary,
                raw_text=state.raw_text_summary,
                vector=vector,
                visit_count=1,
                last_seen=time.time(),
            )

            if action and is_success:
                self._append_action_if_unique(entry, action)

            self._entries_by_id[entry.state_id] = entry
            self._entries_by_hash[entry.dense_hash] = entry
            self.save()
            return entry

    def _append_action_if_unique(self, entry: UIStateMemoryEntry, action: ActionStep) -> None:
        act_dict = action.to_dict()
        # Avoid exact duplicate actions
        for existing_act in entry.successful_actions:
            if (
                existing_act.get("action_type") == act_dict.get("action_type")
                and existing_act.get("coordinates") == act_dict.get("coordinates")
                and existing_act.get("target_text") == act_dict.get("target_text")
            ):
                return
        entry.successful_actions.append(act_dict)

    def find_similar_states(
        self,
        state: SemanticUIState,
        top_k: int = 3,
        min_similarity: float = 0.65,
    ) -> list[tuple[UIStateMemoryEntry, float]]:
        """
        Find previously seen UI states matching the query state.
        Tier 1: Exact dense hash (similarity = 1.0)
        Tier 2: Vector cosine similarity
        """
        with self._lock:
            # Tier 1: Exact hash match
            if state.dense_hash in self._entries_by_hash:
                exact = self._entries_by_hash[state.dense_hash]
                return [(exact, 1.0)]

            if not self._entries_by_id:
                return []

            # Tier 2: Vector search
            embed_text = f"{state.app_identity} {state.summary} {state.raw_text_summary[:500]}"
            query_vec = self.embedder.embed(embed_text)

            scored: list[tuple[UIStateMemoryEntry, float]] = []
            for entry in self._entries_by_id.values():
                # Filter by target device if specified
                if entry.target != state.target:
                    continue
                sim = _cosine_similarity(query_vec, entry.vector)
                if sim >= min_similarity:
                    scored.append((entry, sim))

            scored.sort(key=lambda x: x[1], reverse=True)
            return scored[:top_k]

    def get_successful_action(
        self,
        state: SemanticUIState,
        min_similarity: float = 0.65,
    ) -> Optional[tuple[ActionStep, float, UIStateMemoryEntry]]:
        """
        Answers: 'Have I seen a UI like this before, and what action succeeded last time?'
        Returns: (ActionStep, confidence_score, matching_memory_entry) or None.
        """
        matches = self.find_similar_states(state, top_k=1, min_similarity=min_similarity)
        if not matches:
            return None

        best_entry, score = matches[0]
        if not best_entry.successful_actions:
            return None

        # Return the most recent successful action
        action_dict = best_entry.successful_actions[-1]
        action = ActionStep.from_dict(action_dict)
        return action, score, best_entry

    def save(self) -> None:
        """Persist memory entries to disk."""
        try:
            data = [entry.to_dict() for entry in self._entries_by_id.values()]
            with open(self.storage_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as err:
            logger.warning("UIMemoryStore: failed to save memory: %s", err)

    def load(self) -> None:
        """Load memory entries from disk."""
        if not self.storage_file.exists():
            return

        with self._lock:
            try:
                with open(self.storage_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    for item in data:
                        entry = UIStateMemoryEntry.from_dict(item)
                        self._entries_by_id[entry.state_id] = entry
                        self._entries_by_hash[entry.dense_hash] = entry
                logger.info("UIMemoryStore: loaded %d UI states from %s", len(self._entries_by_id), self.storage_file)
            except Exception as err:
                logger.warning("UIMemoryStore: failed to load memory: %s", err)

    def clear(self) -> None:
        with self._lock:
            self._entries_by_id.clear()
            self._entries_by_hash.clear()
            if self.storage_file.exists():
                try:
                    os.remove(self.storage_file)
                except OSError:
                    pass
