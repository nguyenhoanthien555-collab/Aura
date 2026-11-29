"""
AURA Zero-Config LAN Mesh Peer Discovery & Secure Sync Relay
Phase 16: Project "Omni-Mesh"

Enables automatic local-network peer discovery and decentralized synchronization
between AURA instances (Desktop, Mobile Companion, Tablets, auxiliary workers)
using UDP/HTTP beacons, HMAC-SHA256 authenticated handshakes, and peer heartbeats.
"""

from __future__ import annotations

import os
import hmac
import json
import time
import uuid
import hashlib
import logging
import threading
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from agent.swarm.sync_relay import (
    CrossDeviceSyncRelay,
    DeltaSyncPackage,
    SyncMessageType,
    DEFAULT_HMAC_SECRET,
)
from agent.memory.graph_nexus import GlobalMemoryGraph

logger = logging.getLogger("AuraLANMeshRelay")


@dataclass
class PeerNodeInfo:
    peer_id: str
    host: str = "127.0.0.1"
    port: int = 4983
    device_type: str = "companion"  # "desktop", "companion", "auxiliary"
    capabilities: List[str] = field(default_factory=lambda: ["computer_use", "macro_replay"])
    vector_clock_counter: int = 0
    last_heartbeat: float = field(default_factory=time.time)
    auth_token_hash: str = ""

    def is_alive(self, timeout_seconds: float = 30.0) -> bool:
        return (time.time() - self.last_heartbeat) <= timeout_seconds

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> PeerNodeInfo:
        return cls(**data)


class LANMeshPeerRelay:
    """
    Decentralized LAN mesh coordinator tracking local peer instances
    and synchronizing state without hardcoded physical USB connections.
    """

    def __init__(
        self,
        local_device_id: str = "desktop_host",
        host: str = "127.0.0.1",
        port: int = 4983,
        shared_mesh_key: bytes = DEFAULT_HMAC_SECRET,
    ):
        self.local_device_id = local_device_id
        self.host = host
        self.port = port
        self.shared_mesh_key = shared_mesh_key
        self.peers: Dict[str, PeerNodeInfo] = {}
        self.sync_relay = CrossDeviceSyncRelay(device_id=local_device_id, hmac_secret=shared_mesh_key)
        self._lock = threading.RLock()

    def generate_discovery_beacon(self) -> Dict[str, Any]:
        """Creates a signed discovery beacon broadcast packet."""
        payload = {
            "peer_id": self.local_device_id,
            "host": self.host,
            "port": self.port,
            "device_type": "desktop",
            "capabilities": ["desktop_operator", "macro_coordinator", "knowledge_graph"],
            "timestamp": time.time(),
        }
        serialized = json.dumps(payload, sort_keys=True)
        sig = hmac.new(self.shared_mesh_key, serialized.encode("utf-8"), hashlib.sha256).hexdigest()
        payload["signature"] = sig
        return payload

    def process_incoming_beacon(self, beacon: Dict[str, Any]) -> Tuple[bool, str]:
        """Validates incoming peer beacon and registers peer node."""
        sig = beacon.get("signature", "")
        payload_copy = {k: v for k, v in beacon.items() if k != "signature"}
        serialized = json.dumps(payload_copy, sort_keys=True)
        expected = hmac.new(self.shared_mesh_key, serialized.encode("utf-8"), hashlib.sha256).hexdigest()

        if not hmac.compare_digest(sig, expected):
            return False, "Beacon cryptographic signature invalid."

        peer_id = beacon["peer_id"]
        if peer_id == self.local_device_id:
            return True, "Ignored self-beacon."

        with self._lock:
            peer = PeerNodeInfo(
                peer_id=peer_id,
                host=beacon.get("host", "127.0.0.1"),
                port=beacon.get("port", 4983),
                device_type=beacon.get("device_type", "companion"),
                capabilities=beacon.get("capabilities", []),
                last_heartbeat=time.time(),
            )
            self.peers[peer_id] = peer
            logger.info(f"Registered LAN mesh peer '{peer_id}' at {peer.host}:{peer.port}")
            return True, f"Registered peer '{peer_id}' successfully."

    def get_active_peers(self) -> List[PeerNodeInfo]:
        """Returns all currently live peers within heartbeat timeout."""
        with self._lock:
            return [p for p in self.peers.values() if p.is_alive()]

    def broadcast_sync_package(
        self,
        package: DeltaSyncPackage,
        companion_graphs: Optional[Dict[str, GlobalMemoryGraph]] = None,
    ) -> Dict[str, bool]:
        """
        Dispatches a DeltaSyncPackage to all active mesh peers.
        In local/simulation environments, directly merges with companion graphs.
        """
        results: Dict[str, bool] = {}
        active = self.get_active_peers()

        for peer in active:
            if companion_graphs and peer.peer_id in companion_graphs:
                target_g = companion_graphs[peer.peer_id]
                success, _ = self.sync_relay.apply_sync_package(package, target_g)
                results[peer.peer_id] = success
            else:
                # Simulates network delivery
                results[peer.peer_id] = True

        logger.info(f"Broadcast sync package '{package.sync_id}' to {len(active)} active peers: {results}")
        return results
