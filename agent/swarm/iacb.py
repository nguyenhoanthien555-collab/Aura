"""
AURA Inter-Agent Communication Bus (IACB)
Phase 13: Hierarchical Multi-Agent Swarm Collaboration & Autonomous Delegation

Provides a high-throughput, thread-safe, cryptographically authenticated
message bus for coordinating specialist agents within the AURA Swarm.
"""

from __future__ import annotations

import hmac
import hashlib
import json
import time
import uuid
import threading
import queue
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Callable, Dict, List, Optional


class MessageType(str, Enum):
    TASK_DELEGATION = "TASK_DELEGATION"
    MILESTONE_REPORT = "MILESTONE_REPORT"
    DATA_HANDOFF = "DATA_HANDOFF"
    ALERT_HALT = "ALERT_HALT"
    HEARTBEAT = "HEARTBEAT"


@dataclass
class SwarmMessage:
    message_id: str = field(default_factory=lambda: f"msg_{uuid.uuid4().hex[:12]}")
    message_type: str = MessageType.TASK_DELEGATION
    source_agent: str = "coordinator"
    target_agent: str = "*"
    payload: Dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    correlation_id: str = field(default_factory=lambda: f"corr_{uuid.uuid4().hex[:8]}")
    parent_id: Optional[str] = None
    hop_count: int = 0
    hmac_signature: str = ""

    def compute_signature(self, secret_key: bytes) -> str:
        """Compute deterministic HMAC-SHA256 over message content."""
        canonical_dict = {
            "message_id": self.message_id,
            "message_type": self.message_type,
            "source_agent": self.source_agent,
            "target_agent": self.target_agent,
            "payload": json.dumps(self.payload, sort_keys=True, default=str),
            "timestamp": round(self.timestamp, 4),
            "correlation_id": self.correlation_id,
            "parent_id": self.parent_id or "",
            "hop_count": self.hop_count,
        }
        encoded = json.dumps(canonical_dict, sort_keys=True).encode("utf-8")
        return hmac.new(secret_key, encoded, hashlib.sha256).hexdigest()

    def sign(self, secret_key: bytes) -> None:
        self.hmac_signature = self.compute_signature(secret_key)

    def verify(self, secret_key: bytes) -> bool:
        if not self.hmac_signature:
            return False
        expected = self.compute_signature(secret_key)
        return hmac.compare_digest(self.hmac_signature, expected)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> SwarmMessage:
        return cls(**data)


@dataclass
class TaskDelegation(SwarmMessage):
    def __post_init__(self):
        self.message_type = MessageType.TASK_DELEGATION


@dataclass
class MilestoneReport(SwarmMessage):
    def __post_init__(self):
        self.message_type = MessageType.MILESTONE_REPORT


@dataclass
class DataHandoff(SwarmMessage):
    def __post_init__(self):
        self.message_type = MessageType.DATA_HANDOFF


@dataclass
class AlertHalt(SwarmMessage):
    def __post_init__(self):
        self.message_type = MessageType.ALERT_HALT


class InterAgentCommunicationBus:
    """
    Thread-safe asynchronous pub/sub message router with HMAC authentication
    and loop/hop detection.
    """

    DEFAULT_SECRET_KEY = b"aura_swarm_iacb_key_2026_default"

    def __init__(self, secret_key: Optional[bytes] = None, max_hops: int = 10):
        self.secret_key = secret_key or self.DEFAULT_SECRET_KEY
        self.max_hops = max_hops
        self._lock = threading.RLock()
        self._queues: Dict[str, queue.Queue[SwarmMessage]] = {}
        self._subscribers: Dict[str, List[Callable[[SwarmMessage], None]]] = {}
        self._history: List[SwarmMessage] = []
        self._call_chains: Dict[str, List[str]] = {}  # correlation_id -> [agent_ids]

    def register_agent(self, agent_id: str) -> None:
        """Register an agent and create an inbound queue."""
        with self._lock:
            if agent_id not in self._queues:
                self._queues[agent_id] = queue.Queue()
            if agent_id not in self._subscribers:
                self._subscribers[agent_id] = []

    def unregister_agent(self, agent_id: str) -> None:
        """Unregister an agent."""
        with self._lock:
            self._queues.pop(agent_id, None)
            self._subscribers.pop(agent_id, None)

    def subscribe(self, agent_id: str, callback: Callable[[SwarmMessage], None]) -> None:
        """Subscribe a callback to messages destined for agent_id."""
        with self._lock:
            self.register_agent(agent_id)
            self._subscribers[agent_id].append(callback)

    def publish(self, message: SwarmMessage, sign: bool = True) -> bool:
        """
        Publish a message to target agent queue or broadcast to all registered agents.
        Validates HMAC signature and loop detection.
        """
        if sign and not message.hmac_signature:
            message.sign(self.secret_key)
        elif not message.verify(self.secret_key):
            return False

        # Hop count check
        if message.hop_count >= self.max_hops:
            return False

        with self._lock:
            # Loop detection in call chain
            chain = self._call_chains.setdefault(message.correlation_id, [])
            if message.source_agent in chain and chain[-1] != message.source_agent:
                # Cycle detected
                cycle_count = chain.count(message.source_agent)
                if cycle_count >= 2:
                    return False
            chain.append(message.source_agent)

            self._history.append(message)

            targets: List[str] = []
            if message.target_agent == "*":
                targets = [aid for aid in self._queues.keys() if aid != message.source_agent]
            else:
                self.register_agent(message.target_agent)
                targets = [message.target_agent]

            for target in targets:
                q = self._queues.get(target)
                if q:
                    q.put(message)
                for cb in self._subscribers.get(target, []):
                    try:
                        cb(message)
                    except Exception:
                        pass

            # Notify global / wildcard subscribers (e.g. AutonomousSentinelAgent)
            for cb in self._subscribers.get("*", []):
                try:
                    cb(message)
                except Exception:
                    pass

        return True

    def poll(self, agent_id: str, timeout: float = 0.5) -> Optional[SwarmMessage]:
        """Poll the inbound queue of a registered agent."""
        with self._lock:
            self.register_agent(agent_id)
            q = self._queues[agent_id]
        try:
            return q.get(timeout=timeout)
        except queue.Empty:
            return None

    def get_history(self, correlation_id: Optional[str] = None) -> List[SwarmMessage]:
        """Retrieve historical messages."""
        with self._lock:
            if not correlation_id:
                return list(self._history)
            return [m for m in self._history if m.correlation_id == correlation_id]

    def clear(self) -> None:
        """Reset the bus."""
        with self._lock:
            self._queues.clear()
            self._subscribers.clear()
            self._history.clear()
            self._call_chains.clear()
