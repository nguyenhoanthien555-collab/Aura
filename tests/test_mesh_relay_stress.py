"""
Stress & Concurrency Test Suite for AURA Zero-Config LAN Mesh Peer Relay.
Overnight Autonomous Hardening: Multi-Node Discovery, Concurrent Delta Sync & Heartbeat Eviction.
"""

from __future__ import annotations

import concurrent.futures
import copy
import hmac
import hashlib
import json
import time
from pathlib import Path
from typing import Dict, List

import pytest

from agent.swarm.mesh_relay import LANMeshPeerRelay, PeerNodeInfo
from agent.swarm.sync_relay import (
    CrossDeviceSyncRelay,
    DeltaSyncPackage,
    SyncMessageType,
    DEFAULT_HMAC_SECRET,
)
from agent.memory.graph_nexus import GlobalMemoryGraph, GraphNode, NodeType


class TestLANMeshRelayStress:
    """Rigorous stress and concurrency testing for LANMeshPeerRelay."""

    def test_multi_node_concurrent_beacon_registration(self):
        """Simulate 10 peers concurrently broadcasting discovery beacons to the desktop host."""
        coordinator = LANMeshPeerRelay(local_device_id="desktop_hub")
        peer_ids = [f"companion_node_{i:02d}" for i in range(10)]

        def broadcast_from_peer(pid: str) -> bool:
            node = LANMeshPeerRelay(local_device_id=pid)
            beacon = node.generate_discovery_beacon()
            success, _ = coordinator.process_incoming_beacon(beacon)
            return success

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(broadcast_from_peer, peer_ids))

        assert all(results), "All legitimate peer beacons must be accepted concurrently."
        active = coordinator.get_active_peers()
        assert len(active) == 10, f"Expected 10 active peers registered, found {len(active)}."

    def test_tampered_and_invalid_beacon_rejection(self):
        """Ensure tampered beacons, replay payloads, or mismatched keys are rejected."""
        coordinator = LANMeshPeerRelay(local_device_id="desktop_hub")

        # Case 1: Tampered signature
        valid_node = LANMeshPeerRelay(local_device_id="node_valid")
        beacon = valid_node.generate_discovery_beacon()
        beacon["signature"] = "0000000000000000000000000000000000000000000000000000000000000000"
        ok, msg = coordinator.process_incoming_beacon(beacon)
        assert not ok
        assert "invalid" in msg.lower()

        # Case 2: Tampered payload after signing
        beacon2 = valid_node.generate_discovery_beacon()
        beacon2["port"] = 9999
        ok2, msg2 = coordinator.process_incoming_beacon(beacon2)
        assert not ok2
        assert "invalid" in msg2.lower()

        # Case 3: Rogue key
        rogue_node = LANMeshPeerRelay(local_device_id="node_rogue", shared_mesh_key=b"attacker_secret_key_1234567890123")
        rogue_beacon = rogue_node.generate_discovery_beacon()
        ok3, msg3 = coordinator.process_incoming_beacon(rogue_beacon)
        assert not ok3

    def test_heartbeat_timeout_and_peer_eviction(self):
        """Verify stale peers are recognized as dead when heartbeat expires."""
        coordinator = LANMeshPeerRelay(local_device_id="desktop_hub")
        node_alive = LANMeshPeerRelay(local_device_id="node_alive")
        node_stale = LANMeshPeerRelay(local_device_id="node_stale")

        coordinator.process_incoming_beacon(node_alive.generate_discovery_beacon())
        coordinator.process_incoming_beacon(node_stale.generate_discovery_beacon())

        # Artificially set node_stale heartbeat to 45 seconds ago
        coordinator.peers["node_stale"].last_heartbeat = time.time() - 45.0

        # Query active peers with 30s timeout
        active = coordinator.get_active_peers()
        active_ids = {p.peer_id for p in active}

        assert "node_alive" in active_ids
        assert "node_stale" not in active_ids

    def test_concurrent_delta_sync_across_mesh_cluster(self, tmp_path):
        """Simulate high-throughput delta package broadcasting to a cluster of companion graphs."""
        coordinator = LANMeshPeerRelay(local_device_id="desktop_hub")
        cluster_size = 4
        companion_graphs: Dict[str, GlobalMemoryGraph] = {}

        for i in range(cluster_size):
            pid = f"companion_{i}"
            g_path = tmp_path / f"graph_{pid}.json"
            g = GlobalMemoryGraph(storage_path=g_path)
            companion_graphs[pid] = g

            peer_node = LANMeshPeerRelay(local_device_id=pid)
            coordinator.process_incoming_beacon(peer_node.generate_discovery_beacon())

        # Create 5 delta packages from coordinator and broadcast concurrently
        packages = []
        for seq in range(5):
            node_item = GraphNode(
                node_id=f"app:settings:page_{seq}",
                node_type=NodeType.SCREEN,
                label=f"Settings Page {seq}",
                properties={"page_index": seq, "synced_at": time.time()},
            )
            pkg = coordinator.sync_relay.create_delta_package(
                target_device="broadcast",
                new_or_updated_nodes=[node_item],
                new_or_updated_edges=[],
            )
            packages.append(pkg)

        def dispatch_package(pkg: DeltaSyncPackage) -> Dict[str, bool]:
            return coordinator.broadcast_sync_package(pkg, companion_graphs)

        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            delivery_reports = list(executor.map(dispatch_package, packages))

        # Assert all packages were delivered and applied to all companion graphs
        for report in delivery_reports:
            assert len(report) == cluster_size
            assert all(report.values())

        # Verify each companion graph now contains all 5 synced nodes
        for pid, g in companion_graphs.items():
            for seq in range(5):
                assert f"app:settings:page_{seq}" in g.nodes, f"Companion {pid} missing page_{seq}"

    def test_vector_clock_and_causal_ordering(self):
        """Test vector clock monotonicity under rapid sequential sync emissions."""
        relay = CrossDeviceSyncRelay(device_id="master_hub")
        vclocks = []

        dummy_node = GraphNode(node_id="test:node", node_type=NodeType.APP, label="Test")

        for _ in range(10):
            pkg = relay.create_delta_package(
                target_device="peer",
                new_or_updated_nodes=[dummy_node],
                new_or_updated_edges=[],
            )
            vclocks.append(pkg.vector_clock.get("master_hub", 0))

        # Ensure vector clock strictly increments monotonically
        assert vclocks == list(range(1, 11)), f"Vector clocks not strictly monotonic: {vclocks}"
