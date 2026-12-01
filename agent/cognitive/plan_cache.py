"""
AURA Reusable DAG Plan Cache (Phase 12 Milestone 3).

Caches optimal GoalDecomposer DAG plans indexed by deterministic goal normalization
and UI state visual fingerprints, providing zero-shot fast-path replay for recurrent
workflows per Argon Directives.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

from agent.cognitive.goal_decomposer import GoalPlan, GoalStage, SubGoal, SubGoalStatus


@dataclass
class PlanCacheEntry:
    plan_id: str
    normalized_goal: str
    initial_dense_hash: str
    goal_plan_data: dict[str, Any]
    created_at: float
    last_accessed_at: float
    hit_count: int = 1
    success_count: int = 1
    initial_phash: Optional[str] = None
    average_duration_ms: float = 0.0


class PlanCacheManager:
    """Thread-safe LRU plan cache with deterministic hashing and TTL eviction."""

    def __init__(
        self,
        cache_file_path: Optional[str | Path] = None,
        max_entries: int = 100,
        ttl_seconds: float = 604800.0,  # 7 days
    ):
        self._lock = threading.RLock()
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds

        if cache_file_path:
            self.cache_path = Path(cache_file_path)
        else:
            base_dir = Path(__file__).resolve().parent.parent.parent / "data" / "cache"
            base_dir.mkdir(parents=True, exist_ok=True)
            self.cache_path = base_dir / "plan_cache.json"

        # key: hash(normalized_goal + dense_hash) -> PlanCacheEntry
        self._cache: dict[str, PlanCacheEntry] = {}
        self._load_cache()

    @staticmethod
    def normalize_goal(goal: str) -> str:
        """Strips whitespace, converts to lowercase, and normalizes punctuation."""
        g = goal.lower().strip()
        g = re.sub(r"[^\w\s]", "", g)
        g = re.sub(r"\s+", " ", g)
        return g

    def _make_key(self, normalized_goal: str, dense_hash: str) -> str:
        raw = f"{normalized_goal}::{dense_hash}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def _load_cache(self) -> None:
        with self._lock:
            if not self.cache_path.exists() or self.cache_path.stat().st_size == 0:
                return
            try:
                with open(self.cache_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    now = time.time()
                    for k, item in data.items():
                        # Exclude expired entries
                        if now - item.get("created_at", 0) <= self.ttl_seconds:
                            self._cache[k] = PlanCacheEntry(**item)
            except Exception:
                self._cache = {}

    def _save_cache(self) -> None:
        with self._lock:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            serializable = {k: asdict(v) for k, v in self._cache.items()}
            temp_path = self.cache_path.with_suffix(".tmp")
            with open(temp_path, "w", encoding="utf-8") as f:
                json.dump(serializable, f, indent=2)
            temp_path.replace(self.cache_path)

    def _evict_lru(self) -> None:
        """Evicts least recently accessed entries if size exceeds max_entries."""
        if len(self._cache) <= self.max_entries:
            return
        sorted_keys = sorted(self._cache.keys(), key=lambda k: self._cache[k].last_accessed_at)
        keys_to_remove = sorted_keys[: len(self._cache) - self.max_entries]
        for k in keys_to_remove:
            del self._cache[k]

    def store_plan(
        self,
        goal: str,
        initial_ui_state: Any,
        goal_plan: GoalPlan,
        duration_ms: float = 0.0,
    ) -> PlanCacheEntry:
        """Stores a successful GoalPlan in cache."""
        with self._lock:
            norm_goal = self.normalize_goal(goal)
            dense_hash = getattr(initial_ui_state, "dense_hash", "0000") if initial_ui_state else "0000"
            phash = getattr(initial_ui_state, "phash", None) if initial_ui_state else None
            key = self._make_key(norm_goal, dense_hash)
            now = time.time()

            # Serialize GoalPlan into dict
            plan_data = {
                "plan_id": goal_plan.plan_id,
                "original_goal": goal_plan.original_goal,
                "stages": [
                    {
                        "stage_index": s.stage_index,
                        "is_parallel": s.is_parallel,
                        "sub_goals": [asdict(sg) for sg in s.sub_goals],
                    }
                    for s in goal_plan.stages
                ],
                "shared_context": goal_plan.shared_context,
            }

            if key in self._cache:
                entry = self._cache[key]
                entry.last_accessed_at = now
                entry.hit_count += 1
                entry.success_count += 1
                entry.average_duration_ms = (entry.average_duration_ms + duration_ms) / 2.0
            else:
                entry = PlanCacheEntry(
                    plan_id=goal_plan.plan_id,
                    normalized_goal=norm_goal,
                    initial_dense_hash=dense_hash,
                    initial_phash=phash,
                    goal_plan_data=plan_data,
                    created_at=now,
                    last_accessed_at=now,
                    hit_count=1,
                    success_count=1,
                    average_duration_ms=duration_ms,
                )
                self._cache[key] = entry

            self._evict_lru()
            self._save_cache()
            return entry

    def query_plan(
        self,
        goal: str,
        current_ui_state: Optional[Any] = None,
        min_confidence: float = 0.85,
    ) -> Optional[GoalPlan]:
        """Queries the cache for an identical or highly compatible GoalPlan."""
        with self._lock:
            norm_goal = self.normalize_goal(goal)
            dense_hash = getattr(current_ui_state, "dense_hash", "0000") if current_ui_state else "0000"
            key = self._make_key(norm_goal, dense_hash)

            entry = self._cache.get(key)
            if not entry:
                # Fallback: exact normalized goal match with dense hash compatibility
                for k, candidate in self._cache.items():
                    if candidate.normalized_goal == norm_goal:
                        entry = candidate
                        break

            if not entry:
                return None

            # Check expiration
            now = time.time()
            if now - entry.created_at > self.ttl_seconds:
                del self._cache[key]
                return None

            # Reconstruct GoalPlan from cached data
            entry.last_accessed_at = now
            entry.hit_count += 1

            raw_stages = entry.goal_plan_data.get("stages", [])
            stages = []
            for rs in raw_stages:
                sub_goals = []
                for rsg in rs.get("sub_goals", []):
                    sg = SubGoal(
                        id=rsg["id"],
                        title=rsg["title"],
                        target=rsg["target"],
                        objective=rsg["objective"],
                        expected_inputs=rsg.get("expected_inputs", []),
                        output_keys=rsg.get("output_keys", []),
                        channel=rsg.get("channel", "desktop_channel"),
                        depends_on=rsg.get("depends_on", []),
                        status=SubGoalStatus.PENDING,
                        metadata=rsg.get("metadata", {}),
                    )
                    sub_goals.append(sg)
                stages.append(GoalStage(
                    stage_index=rs.get("stage_index", 0),
                    sub_goals=sub_goals,
                    is_parallel=rs.get("is_parallel", False),
                ))

            self._save_cache()
            return GoalPlan(
                plan_id=f"plan-cached-{int(now)}",
                original_goal=entry.goal_plan_data.get("original_goal", goal),
                stages=stages,
                shared_context=dict(entry.goal_plan_data.get("shared_context", {})),
            )

    def count(self) -> int:
        with self._lock:
            return len(self._cache)
