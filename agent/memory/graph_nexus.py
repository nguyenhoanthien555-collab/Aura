"""
AURA Global Memory Graph & Cross-Session Collective Intelligence
Phase 14: The Synaptic Nexus

Provides a graph-based collective cross-session knowledge store linking
Apps, Screens, Interactive Affordances, Execution Actions, and Invariants.
Enables cross-session transfer learning and graph-based navigation pathfinding.
"""

from __future__ import annotations

import os
import json
import time
import uuid
import logging
import threading
from collections import deque
from pathlib import Path
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

try:
    import sync_rs as _rust_sync
except ImportError:
    _rust_sync = None

try:
    import ids_rs as _rust_ids
except ImportError:
    _rust_ids = None

logger = logging.getLogger("AuraGlobalMemoryGraph")


class NodeType(str, Enum):
    APP = "APP"
    SCREEN = "SCREEN"
    ELEMENT = "ELEMENT"
    ACTION = "ACTION"
    INVARIANT = "INVARIANT"
    USER_GOAL = "USER_GOAL"


class EdgeType(str, Enum):
    CONTAINS_SCREEN = "CONTAINS_SCREEN"
    HAS_ELEMENT = "HAS_ELEMENT"
    TRIGGERS_ACTION = "TRIGGERS_ACTION"
    LEADS_TO_SCREEN = "LEADS_TO_SCREEN"
    HAS_INVARIANT = "HAS_INVARIANT"
    RESOLVES_GOAL = "RESOLVES_GOAL"


@dataclass
class GraphNode:
    node_id: str
    node_type: NodeType
    label: str
    properties: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    access_count: int = 1

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["node_type"] = self.node_type.value
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> GraphNode:
        return cls(
            node_id=data["node_id"],
            node_type=NodeType(data["node_type"]),
            label=data["label"],
            properties=data.get("properties", {}),
            created_at=data.get("created_at", time.time()),
            updated_at=data.get("updated_at", time.time()),
            access_count=data.get("access_count", 1),
        )


def _new_edge_id() -> str:
    if _rust_ids is not None:
        try:
            return f"edge_{_rust_ids.new_id('edge').split('_', 1)[1][:8]}"
        except Exception:
            pass
    return f"edge_{uuid.uuid4().hex[:8]}"


@dataclass
class GraphEdge:
    edge_id: str = field(default_factory=_new_edge_id)
    source_id: str = ""
    target_id: str = ""
    edge_type: EdgeType = EdgeType.CONTAINS_SCREEN
    weight: float = 1.0  # Success score / confidence
    properties: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["edge_type"] = self.edge_type.value
        return d

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> GraphEdge:
        return cls(
            edge_id=data.get("edge_id", f"edge_{uuid.uuid4().hex[:8]}"),
            source_id=data["source_id"],
            target_id=data["target_id"],
            edge_type=EdgeType(data["edge_type"]),
            weight=data.get("weight", 1.0),
            properties=data.get("properties", {}),
            created_at=data.get("created_at", time.time()),
        )


class GlobalMemoryGraph:
    """
    Cross-session knowledge graph consolidating UI topology, successful actions,
    and operational invariants across historical executions.
    """

    DEFAULT_GRAPH_PATH = Path("data/memory/knowledge_graph.json")

    def __init__(self, storage_path: Optional[Path | str] = None):
        self.storage_path = Path(storage_path) if storage_path else self.DEFAULT_GRAPH_PATH
        self._lock = threading.RLock()
        self.nodes: Dict[str, GraphNode] = {}
        self.edges: Dict[str, GraphEdge] = {}
        self._outgoing: Dict[str, List[str]] = {}  # source_id -> [edge_id]
        self._incoming: Dict[str, List[str]] = {}  # target_id -> [edge_id]
        self._load()

    def _load(self) -> None:
        if not self.storage_path.exists():
            return
        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            with self._lock:
                for n_dict in data.get("nodes", []):
                    node = GraphNode.from_dict(n_dict)
                    self.nodes[node.node_id] = node
                for e_dict in data.get("edges", []):
                    edge = GraphEdge.from_dict(e_dict)
                    self.edges[edge.edge_id] = edge
                    self._outgoing.setdefault(edge.source_id, []).append(edge.edge_id)
                    self._incoming.setdefault(edge.target_id, []).append(edge.edge_id)
        except Exception as e:
            logger.warning(f"Failed to load knowledge graph from {self.storage_path}: {e}")

    def persist(self) -> None:
        """Atomic persistence to JSON file."""
        with self._lock:
            try:
                self.storage_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_path = self.storage_path.with_suffix(".tmp")
                payload = {
                    "nodes": [n.to_dict() for n in self.nodes.values()],
                    "edges": [e.to_dict() for e in self.edges.values()],
                    "version": "14.0",
                    "updated_at": time.time(),
                }
                with open(tmp_path, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2)
                os.replace(tmp_path, self.storage_path)
            except Exception as e:
                logger.error(f"Failed to persist knowledge graph: {e}")

    def add_node(self, node: GraphNode) -> GraphNode:
        with self._lock:
            if node.node_id in self.nodes:
                existing = self.nodes[node.node_id]
                existing.access_count += 1
                existing.updated_at = time.time()
                existing.properties.update(node.properties)
                return existing
            self.nodes[node.node_id] = node
            return node

    def add_edge(self, edge: GraphEdge) -> GraphEdge:
        with self._lock:
            # Check if matching edge already exists
            existing_id = None
            for eid in self._outgoing.get(edge.source_id, []):
                e = self.edges[eid]
                if e.target_id == edge.target_id and e.edge_type == edge.edge_type:
                    existing_id = eid
                    break

            if existing_id:
                existing_edge = self.edges[existing_id]
                existing_edge.weight = (existing_edge.weight + edge.weight) / 2.0
                existing_edge.properties.update(edge.properties)
                return existing_edge

            self.edges[edge.edge_id] = edge
            self._outgoing.setdefault(edge.source_id, []).append(edge.edge_id)
            self._incoming.setdefault(edge.target_id, []).append(edge.edge_id)
            return edge

    def get_node(self, node_id: str) -> Optional[GraphNode]:
        with self._lock:
            node = self.nodes.get(node_id)
            if node:
                node.access_count += 1
                node.updated_at = time.time()
            return node

    def get_outgoing(self, node_id: str, edge_type: Optional[EdgeType] = None) -> List[GraphEdge]:
        with self._lock:
            eids = self._outgoing.get(node_id, [])
            res = [self.edges[eid] for eid in eids if eid in self.edges]
            if edge_type:
                res = [e for e in res if e.edge_type == edge_type]
            return res

    def record_transition(
        self,
        app_id: str,
        from_screen_hash: str,
        action_name: str,
        action_args: Dict[str, Any],
        to_screen_hash: Optional[str] = None,
        success: bool = True,
    ) -> None:
        """Consolidate a concrete UI transition step into the graph."""
        with self._lock:
            # 1. Ensure AppNode exists
            app_nid = f"app:{app_id}"
            self.add_node(GraphNode(node_id=app_nid, node_type=NodeType.APP, label=app_id))

            # 2. Ensure ScreenNode exists
            screen_nid = f"screen:{from_screen_hash}"
            self.add_node(GraphNode(
                node_id=screen_nid,
                node_type=NodeType.SCREEN,
                label=f"Screen {from_screen_hash[:8]}",
                properties={"dense_hash": from_screen_hash, "app_id": app_id},
            ))
            # Link App -> Screen
            self.add_edge(GraphEdge(
                source_id=app_nid,
                target_id=screen_nid,
                edge_type=EdgeType.CONTAINS_SCREEN,
            ))

            # 3. Ensure ActionNode exists
            if _rust_sync is not None and isinstance(action_args, (dict, list)):
                try:
                    arg_hash = _rust_sync.compute_payload_hash(action_args)[:8]
                except Exception:
                    arg_hash = f"{hash(json.dumps(action_args, sort_keys=True)) & 0xFFFFFF:x}"
            else:
                arg_hash = f"{hash(json.dumps(action_args, sort_keys=True)) & 0xFFFFFF:x}"
            action_nid = f"action:{app_id}:{action_name}:{arg_hash}"
            self.add_node(GraphNode(
                node_id=action_nid,
                node_type=NodeType.ACTION,
                label=action_name,
                properties={"arguments": action_args, "app_id": app_id},
            ))
            # Link Screen -> Action
            self.add_edge(GraphEdge(
                source_id=screen_nid,
                target_id=action_nid,
                edge_type=EdgeType.TRIGGERS_ACTION,
                weight=1.0 if success else 0.2,
            ))

            # 4. If destination screen provided, link Action -> NextScreen
            if to_screen_hash:
                next_screen_nid = f"screen:{to_screen_hash}"
                self.add_node(GraphNode(
                    node_id=next_screen_nid,
                    node_type=NodeType.SCREEN,
                    label=f"Screen {to_screen_hash[:8]}",
                    properties={"dense_hash": to_screen_hash, "app_id": app_id},
                ))
                self.add_edge(GraphEdge(
                    source_id=action_nid,
                    target_id=next_screen_nid,
                    edge_type=EdgeType.LEADS_TO_SCREEN,
                    weight=1.0 if success else 0.1,
                ))

        self.persist()

    def record_app_invariant(self, app_id: str, invariant_data: Dict[str, Any]) -> None:
        """Link an operational invariant to an app in the graph."""
        with self._lock:
            app_nid = f"app:{app_id}"
            self.add_node(GraphNode(node_id=app_nid, node_type=NodeType.APP, label=app_id))

            inv_nid = f"inv:{app_id}"
            self.add_node(GraphNode(
                node_id=inv_nid,
                node_type=NodeType.INVARIANT,
                label=f"Invariant for {app_id}",
                properties=invariant_data,
            ))
            self.add_edge(GraphEdge(
                source_id=app_nid,
                target_id=inv_nid,
                edge_type=EdgeType.HAS_INVARIANT,
                weight=invariant_data.get("confidence", 0.9),
            ))
        self.persist()

    def query_optimal_action(self, app_id: str, screen_hash: str) -> Optional[Dict[str, Any]]:
        """Retrieve highest weighted action previously executed on this screen."""
        with self._lock:
            screen_nid = f"screen:{screen_hash}"
            if screen_nid not in self.nodes:
                return None

            action_edges = self.get_outgoing(screen_nid, EdgeType.TRIGGERS_ACTION)
            if not action_edges:
                return None

            # Sort by edge weight descending
            best_edge = max(action_edges, key=lambda e: e.weight)
            action_node = self.nodes.get(best_edge.target_id)
            if not action_node:
                return None

            return {
                "action_name": action_node.label,
                "arguments": action_node.properties.get("arguments", {}),
                "confidence": best_edge.weight,
                "node_id": action_node.node_id,
            }

    def query_app_invariants(self, app_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve consolidated invariant properties for an app."""
        with self._lock:
            app_nid = f"app:{app_id}"
            inv_edges = self.get_outgoing(app_nid, EdgeType.HAS_INVARIANT)
            if not inv_edges:
                return None
            inv_node = self.nodes.get(inv_edges[0].target_id)
            return inv_node.properties if inv_node else None

    def find_navigation_path(self, from_screen_hash: str, target_screen_hash: str) -> List[Dict[str, Any]]:
        """
        BFS pathfinder returning sequence of actions to navigate from
        from_screen_hash to target_screen_hash based on collective memory.
        """
        with self._lock:
            start_nid = f"screen:{from_screen_hash}"
            end_nid = f"screen:{target_screen_hash}"

            if start_nid not in self.nodes or end_nid not in self.nodes:
                return []

            queue: deque[Tuple[str, List[Dict[str, Any]]]] = deque([(start_nid, [])])
            visited: Set[str] = {start_nid}

            while queue:
                curr_nid, path = queue.popleft()
                if curr_nid == end_nid:
                    return path

                # Outgoing triggers actions
                for trigger_edge in self.get_outgoing(curr_nid, EdgeType.TRIGGERS_ACTION):
                    action_nid = trigger_edge.target_id
                    action_node = self.nodes.get(action_nid)
                    if not action_node:
                        continue

                    # Action leads to screens
                    for leads_edge in self.get_outgoing(action_nid, EdgeType.LEADS_TO_SCREEN):
                        next_screen_nid = leads_edge.target_id
                        if next_screen_nid not in visited:
                            visited.add(next_screen_nid)
                            step_info = {
                                "action": action_node.label,
                                "arguments": action_node.properties.get("arguments", {}),
                                "weight": trigger_edge.weight * leads_edge.weight,
                            }
                            queue.append((next_screen_nid, path + [step_info]))

            return []

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            type_counts = {}
            for n in self.nodes.values():
                type_counts[n.node_type.value] = type_counts.get(n.node_type.value, 0) + 1
            return {
                "total_nodes": len(self.nodes),
                "total_edges": len(self.edges),
                "node_types": type_counts,
                "storage_path": str(self.storage_path),
            }
