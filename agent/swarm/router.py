"""
AURA Hybrid Model Router & Cost-Latency Optimizer
Phase 14: The Synaptic Nexus

Intelligently routes execution tasks between Edge Fast Reflexes (<100ms)
and Cloud Strategic Reasoning (Gemini 4 Argon), minimizing latency and API overhead.
"""

from __future__ import annotations

import time
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

logger = logging.getLogger("AuraHybridModelRouter")


class InferenceTier(str, Enum):
    EDGE_FAST = "EDGE_FAST"              # Deterministic heuristics / local small model (<100ms)
    CLOUD_STRATEGIC = "CLOUD_STRATEGIC"  # Gemini 4 Argon deep reasoning (1M+ context)
    SWARM_DELEGATED = "SWARM_DELEGATED"  # Specialist Swarm Worker execution


@dataclass
class RoutingDecision:
    selected_tier: InferenceTier
    model_name: str
    reason: str
    estimated_latency_ms: float
    cost_units: float
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "selected_tier": self.selected_tier.value,
            "model_name": self.model_name,
            "reason": self.reason,
            "estimated_latency_ms": self.estimated_latency_ms,
            "cost_units": self.cost_units,
            "timestamp": self.timestamp,
        }


class HybridModelRouter:
    """
    Evaluates execution complexity, latency budgets, and failure history
    to dispatch actions to the most cost-effective and responsive tier.
    """

    # Complexity keywords that demand Cloud Strategic reasoning
    HIGH_COMPLEXITY_KEYWORDS = {
        "analyze", "synthesize", "evaluate", "compare", "plan", "debug",
        "solve", "code", "architect", "security", "audit", "refactor",
    }

    # Deterministic low-latency primitive actions
    EDGE_ACTIONS = {
        "tap", "click", "swipe", "scroll", "keyevent", "inspect", "see_screen",
    }

    def __init__(self, default_edge_model: str = "aura-edge-reflex-v1", cloud_model: str = "gemini-4-argon"):
        self.default_edge_model = default_edge_model
        self.cloud_model = cloud_model
        self.routing_stats = {
            "edge_count": 0,
            "cloud_count": 0,
            "swarm_count": 0,
            "escalations": 0,
        }

    def route_task(
        self,
        task_description: str,
        action_type: str = "inspect",
        latency_budget_ms: Optional[float] = None,
        cached_plan_available: bool = False,
        retry_count: int = 0,
    ) -> RoutingDecision:
        """Determines the optimal execution tier for a task."""
        # 1. Escalation rule: Multiple retries immediately escalate to Cloud Strategic
        if retry_count >= 1:
            self.routing_stats["escalations"] += 1
            self.routing_stats["cloud_count"] += 1
            return RoutingDecision(
                selected_tier=InferenceTier.CLOUD_STRATEGIC,
                model_name=self.cloud_model,
                reason=f"Task has {retry_count} retries; escalating to Cloud Strategic reasoning.",
                estimated_latency_ms=1800.0,
                cost_units=1.0,
            )

        # 2. Strict latency budget constraint (< 500ms) demands Edge Fast
        if latency_budget_ms is not None and latency_budget_ms < 500.0:
            self.routing_stats["edge_count"] += 1
            return RoutingDecision(
                selected_tier=InferenceTier.EDGE_FAST,
                model_name=self.default_edge_model,
                reason=f"Strict latency budget ({latency_budget_ms}ms < 500ms) enforced.",
                estimated_latency_ms=45.0,
                cost_units=0.0,
            )

        # 3. Cached plan or deterministic primitive action -> Edge Fast
        if cached_plan_available or (action_type.lower() in self.EDGE_ACTIONS and not any(k in task_description.lower() for k in self.HIGH_COMPLEXITY_KEYWORDS)):
            self.routing_stats["edge_count"] += 1
            return RoutingDecision(
                selected_tier=InferenceTier.EDGE_FAST,
                model_name=self.default_edge_model,
                reason="Cached plan / standard interaction primitive handled by Edge Reflex.",
                estimated_latency_ms=60.0,
                cost_units=0.0,
            )

        # 4. Swarm delegation check: if task explicitly specifies multi-device coordination
        if any(term in task_description.lower() for term in ["cross-device", "swarm", "parallel", "multi-app"]):
            self.routing_stats["swarm_count"] += 1
            return RoutingDecision(
                selected_tier=InferenceTier.SWARM_DELEGATED,
                model_name="aura-swarm-coordinator",
                reason="Multi-agent / cross-device mission routed to Swarm Coordinator.",
                estimated_latency_ms=450.0,
                cost_units=0.2,
            )

        # 5. Default high-complexity tasks -> Cloud Strategic
        self.routing_stats["cloud_count"] += 1
        return RoutingDecision(
            selected_tier=InferenceTier.CLOUD_STRATEGIC,
            model_name=self.cloud_model,
            reason="High-complexity task requiring deep semantic and multi-modal reasoning.",
            estimated_latency_ms=1500.0,
            cost_units=1.0,
        )

    def get_telemetry(self) -> Dict[str, Any]:
        total = sum(self.routing_stats.values()) or 1
        return {
            "routing_stats": dict(self.routing_stats),
            "edge_ratio": round(self.routing_stats["edge_count"] / total, 3),
            "cloud_ratio": round(self.routing_stats["cloud_count"] / total, 3),
            "estimated_cost_savings_pct": round((self.routing_stats["edge_count"] / total) * 100, 1),
        }
