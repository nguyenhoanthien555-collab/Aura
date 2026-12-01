"""
AURA Real-Time Cross-Device Context Sync Relay
Phase 15: Project "Omni-Surface"

Enables real-time, low-latency synchronization of the Global Memory Graph,
Working Memory, and active task handoffs between Windows Desktop and Android Companion
with cryptographic HMAC integrity and Last-Write-Wins (LWW) conflict resolution.
"""

from __future__ import annotations

import os
import hmac
import time
import json
import uuid
import hashlib
import logging
from dataclasses import dataclass, field, asdict
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from agent.memory.graph_nexus import GlobalMemoryGraph, GraphNode, GraphEdge, NodeType, EdgeType

logger = logging.getLogger("AuraCrossDeviceSyncRelay")

DEFAULT_HMAC_SECRET = b"aura_omni_surface_sync_secret_key_2026"


class SyncMessageType(str, Enum):
    CONTEXT_SNAPSHOT = "CONTEXT_SNAPSHOT"
    DELTA_GRAPH_UPDATE = "DELTA_GRAPH_UPDATE"
    ACTIVE_TASK_HANDOFF = "ACTIVE_TASK_HANDOFF"
    SYNC_ACK = "SYNC_ACK"


@dataclass
class DeltaSyncPackage:
    sync_id: str = field(default_factory=lambda: f"sync_{uuid.uuid4().hex[:8]}")
    message_type: SyncMessageType = SyncMessageType.CONTEXT_SNAPSHOT
    source_device: str = "desktop"
    target_device: str = "mobile"
    timestamp: float = field(default_factory=time.time)
    vector_clock: Dict[str, int] = field(default_factory=dict)
    nodes_delta: List[Dict[str, Any]] = field(default_factory=list)
    edges_delta: List[Dict[str, Any]] = field(default_factory=list)
    working_memory_delta: Dict[str, Any] = field(default_factory=dict)
    active_task: Optional[Dict[str, Any]] = None
    signature: str = ""

    def compute_signature(self, secret: bytes = DEFAULT_HMAC_SECRET) -> str:
        payload = {
            "sync_id": self.sync_id,
            "message_type": self.message_type.value,
            "source_device": self.source_device,
            "target_device": self.target_device,
            "timestamp": self.timestamp,
            "vector_clock": self.vector_clock,
            "nodes_delta": self.nodes_delta,
            "edges_delta": self.edges_delta,
            "working_memory_delta": self.working_memory_delta,
            "active_task": self.active_task,
        }
        serialized = json.dumps(payload, sort_keys=True)
        return hmac.new(secret, serialized.encode("utf-8"), hashlib.sha256).hexdigest()

    def verify_signature(self, secret: bytes = DEFAULT_HMAC_SECRET) -> bool:
        if not self.signature:
            return False
        expected = self.compute_signature(secret)
        return hmac.compare_digest(self.signature, expected)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["message_type"] = self.message_type.value
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> DeltaSyncPackage:
        d = dict(data)
        if "message_type" in d:
            d["message_type"] = SyncMessageType(d["message_type"])
        return cls(**d)


class CrossDeviceSyncRelay:
    """
    Manages cross-device state synchronization and lossless task handoff.
    """

    def __init__(self, device_id: str = "desktop", hmac_secret: bytes = DEFAULT_HMAC_SECRET):
        self.device_id = device_id
        self.hmac_secret = hmac_secret
        self.vector_clock: Dict[str, int] = {device_id: 0}
        self.sync_history: List[DeltaSyncPackage] = []
        self.pending_acks: Dict[str, DeltaSyncPackage] = {}

    def _tick_clock(self) -> Dict[str, int]:
        self.vector_clock[self.device_id] = self.vector_clock.get(self.device_id, 0) + 1
        return dict(self.vector_clock)

    def create_snapshot_package(
        self,
        target_device: str,
        graph: GlobalMemoryGraph,
        working_memory_vars: Optional[Dict[str, Any]] = None,
        active_task: Optional[Dict[str, Any]] = None,
    ) -> DeltaSyncPackage:
        """Create a full snapshot package of graph and working memory."""
        clock = self._tick_clock()
        nodes_data = [n.to_dict() for n in graph.nodes.values()]
        edges_data = [e.to_dict() for e in graph.edges.values()]

        pkg = DeltaSyncPackage(
            message_type=SyncMessageType.CONTEXT_SNAPSHOT,
            source_device=self.device_id,
            target_device=target_device,
            vector_clock=clock,
            nodes_delta=nodes_data,
            edges_delta=edges_data,
            working_memory_delta=working_memory_vars or {},
            active_task=active_task,
        )
        pkg.signature = pkg.compute_signature(self.hmac_secret)
        self.pending_acks[pkg.sync_id] = pkg
        self.sync_history.append(pkg)
        logger.info(f"Created Context Snapshot package '{pkg.sync_id}' with {len(nodes_data)} nodes, {len(edges_data)} edges")
        return pkg

    def create_delta_package(
        self,
        target_device: str,
        new_or_updated_nodes: List[GraphNode],
        new_or_updated_edges: List[GraphEdge],
        working_memory_updates: Optional[Dict[str, Any]] = None,
    ) -> DeltaSyncPackage:
        """Create a delta update package containing only changed entities."""
        clock = self._tick_clock()
        pkg = DeltaSyncPackage(
            message_type=SyncMessageType.DELTA_GRAPH_UPDATE,
            source_device=self.device_id,
            target_device=target_device,
            vector_clock=clock,
            nodes_delta=[n.to_dict() for n in new_or_updated_nodes],
            edges_delta=[e.to_dict() for e in new_or_updated_edges],
            working_memory_delta=working_memory_updates or {},
        )
        pkg.signature = pkg.compute_signature(self.hmac_secret)
        self.pending_acks[pkg.sync_id] = pkg
        self.sync_history.append(pkg)
        logger.info(f"Created Delta Update package '{pkg.sync_id}' with {len(new_or_updated_nodes)} nodes, {len(new_or_updated_edges)} edges")
        return pkg

    def create_task_handoff_package(
        self,
        target_device: str,
        task_id: str,
        goal: str,
        current_step: int,
        intermediate_state: Dict[str, Any],
    ) -> DeltaSyncPackage:
        """Create an active task handoff package transferring execution authority."""
        clock = self._tick_clock()
        handoff_data = {
            "task_id": task_id,
            "goal": goal,
            "current_step": current_step,
            "intermediate_state": intermediate_state,
            "delegated_at": time.time(),
        }
        pkg = DeltaSyncPackage(
            message_type=SyncMessageType.ACTIVE_TASK_HANDOFF,
            source_device=self.device_id,
            target_device=target_device,
            vector_clock=clock,
            active_task=handoff_data,
        )
        pkg.signature = pkg.compute_signature(self.hmac_secret)
        self.pending_acks[pkg.sync_id] = pkg
        self.sync_history.append(pkg)
        logger.info(f"Created Active Task Handoff package '{pkg.sync_id}' for task '{task_id}' -> {target_device}")
        return pkg

    def apply_sync_package(
        self,
        package: DeltaSyncPackage,
        graph: GlobalMemoryGraph,
        working_memory_target: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, str]:
        """
        Validates HMAC signature, checks vector clock, and merges updates
        using Last-Write-Wins (LWW) conflict resolution.
        """
        # 1. Verify cryptographic integrity
        if not package.verify_signature(self.hmac_secret):
            err = f"Integrity verification failed for sync package '{package.sync_id}'"
            logger.error(err)
            return False, err

        # 2. Update vector clock
        for dev, count in package.vector_clock.items():
            self.vector_clock[dev] = max(self.vector_clock.get(dev, 0), count)

        # 3. Apply nodes with Last-Write-Wins
        applied_nodes = 0
        for n_data in package.nodes_delta:
            node = GraphNode.from_dict(n_data)
            existing = graph.nodes.get(node.node_id)
            if not existing or node.updated_at >= existing.updated_at:
                graph.nodes[node.node_id] = node
                applied_nodes += 1

        # 4. Apply edges
        applied_edges = 0
        for e_data in package.edges_delta:
            edge = GraphEdge.from_dict(e_data)
            graph.add_edge(edge)
            applied_edges += 1

        # 5. Apply working memory delta if provided
        if working_memory_target is not None and package.working_memory_delta:
            working_memory_target.update(package.working_memory_delta)

        # Persist updated graph state
        if applied_nodes > 0 or applied_edges > 0:
            graph.persist()

        # Log to history
        self.sync_history.append(package)
        status_msg = f"Merged {applied_nodes} nodes, {applied_edges} edges from '{package.source_device}' (Sync ID: {package.sync_id})"
        logger.info(status_msg)
        return True, status_msg

    def acknowledge_sync(self, sync_id: str, acknowledger_device: str) -> DeltaSyncPackage:
        """Create a SYNC_ACK package unblocking pending handoffs."""
        clock = self._tick_clock()
        ack = DeltaSyncPackage(
            sync_id=f"ack_{sync_id}",
            message_type=SyncMessageType.SYNC_ACK,
            source_device=acknowledger_device,
            target_device=self.device_id,
            vector_clock=clock,
            active_task={"acknowledged_sync_id": sync_id},
        )
        ack.signature = ack.compute_signature(self.hmac_secret)
        if sync_id in self.pending_acks:
            del self.pending_acks[sync_id]
        return ack
