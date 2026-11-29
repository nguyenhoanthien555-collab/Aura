"""
AURA Visual Memory Bank (Phase 12 Milestone 3).

Stores and indexes cross-session visual UI states, perceptual hashes, and
successful interaction primitives enabling instant recall and drift-resistant
action mapping per Argon Directives.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional


@dataclass
class VisualMemoryEntry:
    entry_id: str
    timestamp: float
    device_target: str
    phash: str
    dense_hash: str
    semantic_labels: list[str] = field(default_factory=list)
    successful_action: Optional[str] = None
    metadata: dict[str, Any] = field(default_factory=dict)


class VisualMemoryBank:
    """Cross-session episodic visual state store with Hamming pHash distance indexing."""

    def __init__(
        self,
        bank_file_path: Optional[str | Path] = None,
        max_entries: int = 500,
    ):
        self._lock = threading.RLock()
        self.max_entries = max_entries

        if bank_file_path:
            self.bank_path = Path(bank_file_path)
        else:
            base_dir = Path(__file__).resolve().parent.parent.parent / "data" / "memory"
            base_dir.mkdir(parents=True, exist_ok=True)
            self.bank_path = base_dir / "visual_memory_bank.jsonl"

        self._entries: list[VisualMemoryEntry] = []
        self._load_bank()

    @staticmethod
    def hamming_distance(hash1: str, hash2: str) -> int:
        """Calculates bitwise Hamming distance between two hex string hashes."""
        try:
            val1 = int(hash1, 16)
            val2 = int(hash2, 16)
            return bin(val1 ^ val2).count("1")
        except Exception:
            return 64  # Max distance for 64-bit hash on error

    def _load_bank(self) -> None:
        with self._lock:
            if not self.bank_path.exists() or self.bank_path.stat().st_size == 0:
                return
            entries = []
            try:
                with open(self.bank_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            data = json.loads(line)
                            entries.append(VisualMemoryEntry(**data))
                        except Exception:
                            pass
                self._entries = entries[-self.max_entries :]
            except Exception:
                self._entries = []

    def record_impression(
        self,
        device_target: str,
        phash: str,
        dense_hash: str,
        semantic_labels: Optional[list[str]] = None,
        successful_action: Optional[str] = None,
        metadata: Optional[dict[str, Any]] = None,
    ) -> VisualMemoryEntry:
        """Records a verified visual UI impression into the persistent bank."""
        with self._lock:
            entry = VisualMemoryEntry(
                entry_id=f"vmb-{uuid.uuid4().hex[:8]}",
                timestamp=time.time(),
                device_target=device_target,
                phash=phash,
                dense_hash=dense_hash,
                semantic_labels=semantic_labels or [],
                successful_action=successful_action,
                metadata=metadata or {},
            )

            self._entries.append(entry)
            if len(self._entries) > self.max_entries:
                self._entries = self._entries[-self.max_entries :]

            # Append to file
            self.bank_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.bank_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(asdict(entry)) + "\n")

            return entry

    def recall_similar(
        self,
        phash: str,
        max_distance: int = 12,
        limit: int = 5,
    ) -> list[tuple[VisualMemoryEntry, int]]:
        """Recalls historical UI states within max_distance Hamming radius."""
        with self._lock:
            matches = []
            for e in self._entries:
                dist = self.hamming_distance(phash, e.phash)
                if dist <= max_distance:
                    matches.append((e, dist))

            # Sort by distance ascending
            matches.sort(key=lambda item: item[1])
            return matches[:limit]

    def count(self) -> int:
        with self._lock:
            return len(self._entries)
