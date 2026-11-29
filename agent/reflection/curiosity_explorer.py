"""
Autonomous UI Topology Curiosity & Exploration Engine.
Phase 17: Project "Omni-Voice Live & Predictive World Model".

Safely discovers and maps unvisited screens during idle periods, pruning hazardous branches
using the WorldModelSimulationEngine to expand GlobalMemoryGraph without data loss.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set

from agent.cognitive.world_model import WorldModelSimulationEngine, HazardCategory
from agent.cognitive.visual_segmentation import VisualAffordance, UIElementRole
from agent.memory.graph_nexus import GlobalMemoryGraph, GraphNode, GraphEdge, NodeType, EdgeType

logger = logging.getLogger("AuraCuriosityExplorer")


@dataclass
class ExplorationStepResult:
    from_screen: str
    target_affordance: str
    destination_screen: str
    pruned_as_hazard: bool = False
    hazard_rationale: str = ""
    graph_node_created: bool = False


class AutonomousCuriosityExplorer:
    """
    Explores and charts unvisited UI screens with guaranteed safety pre-checks.
    """

    def __init__(
        self,
        world_model: Optional[WorldModelSimulationEngine] = None,
        knowledge_graph: Optional[GlobalMemoryGraph] = None,
        max_hops_per_session: int = 10,
    ):
        self.world_model = world_model or WorldModelSimulationEngine()
        self.knowledge_graph = knowledge_graph or self.world_model.knowledge_graph
        self.max_hops_per_session = max_hops_per_session
        self.visited_screens: Set[str] = set()

    def plan_safe_exploration_action(
        self,
        current_screen: str,
        observed_affordances: List[VisualAffordance],
        app_id: str = "general",
    ) -> Optional[VisualAffordance]:
        """
        Selects an unexplored affordance, verifying safety with WorldModelSimulationEngine.
        Prunes all hazardous operations.
        """
        for aff in observed_affordances:
            if aff.role not in (UIElementRole.BUTTON, UIElementRole.ICON_ACTION, UIElementRole.CARD_CONTAINER):
                continue

            target_text = aff.text_label or getattr(aff, "text_content", None) or f"elem_{aff.affordance_id}"

            # Pre-check hazard with World Model
            _, hazard = self.world_model.simulate_action(
                current_screen=current_screen,
                action_name="click",
                target_label=target_text,
                app_id=app_id,
            )

            if hazard.is_hazard:
                logger.warning(
                    f"CuriosityExplorer: Pruned hazardous affordance '{target_text}' "
                    f"({hazard.category.value}: {hazard.rationale})"
                )
                continue

            # Check if this transition is already mapped in knowledge graph
            potential_dest_id = f"app:{app_id}:screen:{current_screen}:{target_text.lower().replace(' ', '_')}"
            if potential_dest_id in self.knowledge_graph.nodes:
                continue

            # Safe and unexplored!
            return aff

        return None

    def record_discovered_transition(
        self,
        app_id: str,
        from_screen: str,
        action_label: str,
        to_screen: str,
        discovered_affordances: Optional[List[str]] = None,
    ) -> bool:
        """
        Adds newly discovered screen and action edge to GlobalMemoryGraph.
        """
        source_id = f"app:{app_id}:screen:{from_screen}"
        dest_id = f"app:{app_id}:screen:{to_screen}"

        # 1. Ensure source node exists
        if source_id not in self.knowledge_graph.nodes:
            self.knowledge_graph.add_node(GraphNode(
                node_id=source_id,
                node_type=NodeType.SCREEN,
                label=from_screen,
                properties={"app_id": app_id},
            ))

        # 2. Add destination node
        if dest_id not in self.knowledge_graph.nodes:
            self.knowledge_graph.add_node(GraphNode(
                node_id=dest_id,
                node_type=NodeType.SCREEN,
                label=to_screen,
                properties={"app_id": app_id, "affordances": discovered_affordances or []},
            ))

        # 3. Add directional transition edge
        edge_id = f"edge:{source_id}->{dest_id}"
        self.knowledge_graph.add_edge(GraphEdge(
            edge_id=edge_id,
            source_id=source_id,
            target_id=dest_id,
            edge_type=EdgeType.LEADS_TO_SCREEN,
            properties={"action": "click", "target": action_label},
        ))

        self.visited_screens.add(to_screen)
        logger.info(f"CuriosityExplorer: Successfully mapped new topology edge '{from_screen}' -> '{to_screen}'")
        return True
