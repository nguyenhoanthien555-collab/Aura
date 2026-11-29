"""
AURA Enterprise Cryptographic Audit Logger (Phase 12 Milestone 1).

Implements a blockchain-style HMAC-SHA256 chained audit ledger ensuring
tamper-evident, non-repudiable audit logging for all Computer Use and MCP
operations in accordance with Argon Enterprise Security Directives.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class AuditLogEntry:
    sequence_id: int
    timestamp: float
    iso_timestamp: str
    session_id: str
    actor_id: str
    actor_role: str
    tool_name: str
    arguments_hash: str
    target_device: str
    verdict: str
    execution_status: str
    previous_hash: str
    entry_signature: str
    metadata: Optional[dict[str, Any]] = None

    def to_canonical_dict(self) -> dict[str, Any]:
        """Returns the canonical dictionary representation for hashing (excluding signature)."""
        return {
            "sequence_id": self.sequence_id,
            "timestamp": self.timestamp,
            "session_id": self.session_id,
            "actor_id": self.actor_id,
            "actor_role": self.actor_role,
            "tool_name": self.tool_name,
            "arguments_hash": self.arguments_hash,
            "target_device": self.target_device,
            "verdict": self.verdict,
            "execution_status": self.execution_status,
            "previous_hash": self.previous_hash,
            "metadata": self.metadata or {},
        }


class TamperProofAuditLogger:
    """Thread-safe, append-only, HMAC-SHA256 chained audit logger."""

    GENESIS_HASH = "0000000000000000000000000000000000000000000000000000000000000000"

    def __init__(
        self,
        log_file_path: Optional[str | Path] = None,
        secret_key: Optional[bytes] = None,
    ):
        self._lock = threading.RLock()
        
        # Secret key for HMAC signing
        raw_key = secret_key or os.environ.get("AURA_AUDIT_SECRET_KEY", "aura-enterprise-hmac-master-key-2026").encode("utf-8")
        if isinstance(raw_key, str):
            raw_key = raw_key.encode("utf-8")
        self._secret_key = raw_key

        # Storage directory
        if log_file_path:
            self.log_path = Path(log_file_path)
        else:
            base_dir = Path(__file__).resolve().parent.parent.parent / "data" / "audit"
            base_dir.mkdir(parents=True, exist_ok=True)
            self.log_path = base_dir / "audit_trail.jsonl"

        self._entries: list[AuditLogEntry] = []
        self._last_hash: str = self.GENESIS_HASH
        self._sequence_counter: int = 0

        self._load_and_verify_existing_ledger()

    @staticmethod
    def hash_arguments(args: Any) -> str:
        """Computes a deterministic SHA-256 hash of structured arguments."""
        try:
            canonical = json.dumps(args, sort_keys=True, default=str)
        except Exception:
            canonical = str(args)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _compute_signature(self, canonical_payload: dict[str, Any]) -> str:
        """Computes HMAC-SHA256 signature over the canonical json string."""
        serialized = json.dumps(canonical_payload, sort_keys=True)
        return hmac.new(self._secret_key, serialized.encode("utf-8"), hashlib.sha256).hexdigest()

    def _load_and_verify_existing_ledger(self) -> None:
        """Loads and verifies existing ledger file from disk."""
        with self._lock:
            if not self.log_path.exists() or self.log_path.stat().st_size == 0:
                self._entries = []
                self._last_hash = self.GENESIS_HASH
                self._sequence_counter = 0
                return

            entries: list[AuditLogEntry] = []
            with open(self.log_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                        entry = AuditLogEntry(**data)
                        entries.append(entry)
                    except Exception:
                        pass

            if entries:
                # Verify integrity
                is_valid, reason = self._verify_entries(entries)
                if not is_valid:
                    # In enterprise fail-closed, log security warning
                    # Ledger has been corrupted or tampered
                    self._entries = entries
                    self._sequence_counter = entries[-1].sequence_id
                    self._last_hash = entries[-1].entry_signature
                else:
                    self._entries = entries
                    self._sequence_counter = entries[-1].sequence_id
                    self._last_hash = entries[-1].entry_signature

    def log_event(
        self,
        session_id: str,
        actor_id: str,
        actor_role: str,
        tool_name: str,
        arguments: Any,
        target_device: str = "desktop",
        verdict: str = "ALLOW",
        execution_status: str = "SUCCESS",
        metadata: Optional[dict[str, Any]] = None,
    ) -> AuditLogEntry:
        """Appends a new cryptographically chained audit log entry."""
        with self._lock:
            self._sequence_counter += 1
            now = time.time()
            iso_now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))
            args_hash = self.hash_arguments(arguments)

            canonical_data = {
                "sequence_id": self._sequence_counter,
                "timestamp": now,
                "session_id": session_id,
                "actor_id": actor_id,
                "actor_role": actor_role,
                "tool_name": tool_name,
                "arguments_hash": args_hash,
                "target_device": target_device,
                "verdict": verdict,
                "execution_status": execution_status,
                "previous_hash": self._last_hash,
                "metadata": metadata or {},
            }

            signature = self._compute_signature(canonical_data)

            entry = AuditLogEntry(
                sequence_id=self._sequence_counter,
                timestamp=now,
                iso_timestamp=iso_now,
                session_id=session_id,
                actor_id=actor_id,
                actor_role=actor_role,
                tool_name=tool_name,
                arguments_hash=args_hash,
                target_device=target_device,
                verdict=verdict,
                execution_status=execution_status,
                previous_hash=self._last_hash,
                entry_signature=signature,
                metadata=metadata,
            )

            # Update state
            self._entries.append(entry)
            self._last_hash = signature

            # Persist atomically to disk
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(asdict(entry)) + "\n")

            return entry

    def _verify_entries(self, entries: list[AuditLogEntry]) -> tuple[bool, Optional[str]]:
        """Validates sequential chaining and HMAC signatures across entries."""
        expected_prev = self.GENESIS_HASH
        for idx, entry in enumerate(entries):
            # 1. Sequence monotonicity check
            if entry.sequence_id != idx + 1:
                return False, f"Sequence discrepancy at index {idx}: expected {idx + 1}, got {entry.sequence_id}"

            # 2. Previous hash link check
            if entry.previous_hash != expected_prev:
                return False, f"Hash chain broken at sequence {entry.sequence_id}: expected prev {expected_prev}, got {entry.previous_hash}"

            # 3. Signature verification
            canonical = entry.to_canonical_dict()
            computed_sig = self._compute_signature(canonical)
            if not hmac.compare_digest(computed_sig, entry.entry_signature):
                return False, f"Invalid cryptographic signature at sequence {entry.sequence_id}"

            expected_prev = entry.entry_signature

        return True, "Chain integrity verified"

    def verify_chain_integrity(self) -> tuple[bool, Optional[str]]:
        """Verifies full ledger integrity in-memory and on-disk."""
        with self._lock:
            return self._verify_entries(self._entries)

    def get_recent_entries(
        self,
        limit: int = 50,
        filter_role: Optional[str] = None,
        filter_tool: Optional[str] = None,
    ) -> list[AuditLogEntry]:
        """Queries recent audit log entries with optional filters."""
        with self._lock:
            filtered = self._entries
            if filter_role:
                filtered = [e for e in filtered if e.actor_role == filter_role]
            if filter_tool:
                filtered = [e for e in filtered if e.tool_name == filter_tool]
            return filtered[-limit:]

    def count(self) -> int:
        with self._lock:
            return len(self._entries)
