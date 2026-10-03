"""
AgentJev Integration Package for Aura.

Provides typed System One decision routing, candidate construction, and execution coordination
using the AgentJev-0.6B decision backbone while enforcing Aura's execution and policy gates.
"""

from agent.jev.errors import (
    AgentJevError,
    AgentJevUnavailableError,
    AgentJevTimeoutError,
    AgentJevProtocolError,
    AgentJevOverContextError,
    AgentJevLowConfidenceError,
    AgentJevCandidateMismatchError,
)
from agent.jev.models import (
    ActionCandidate,
    BooleanAnswer,
    ChoiceAnswer,
    ScoreAnswer,
    JevTaskResult,
    JevDecision,
)
from agent.jev.adapter import AgentJevClient
from agent.jev.candidate import CandidateBuilder
from agent.jev.coordinator import AgentJevCoordinator

__all__ = [
    "AgentJevError",
    "AgentJevUnavailableError",
    "AgentJevTimeoutError",
    "AgentJevProtocolError",
    "AgentJevOverContextError",
    "AgentJevLowConfidenceError",
    "AgentJevCandidateMismatchError",
    "ActionCandidate",
    "BooleanAnswer",
    "ChoiceAnswer",
    "ScoreAnswer",
    "JevTaskResult",
    "JevDecision",
    "AgentJevClient",
    "CandidateBuilder",
    "AgentJevCoordinator",
]
