"""
AgentJev Exception Hierarchy.

All exceptions fail closed: an error in the decision layer never defaults to an automatic allow
or a silent fallback to a generative model.
"""

from typing import Optional


class AgentJevError(RuntimeError):
    """Base exception for all AgentJev decision and adapter failures."""

    def __init__(self, message: str, details: Optional[dict] = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class AgentJevUnavailableError(AgentJevError):
    """Raised when the AgentJev local HTTP server is unreachable or offline."""


class AgentJevTimeoutError(AgentJevError):
    """Raised when AgentJev evaluation exceeds the configured network timeout."""


class AgentJevProtocolError(AgentJevError):
    """Raised when AgentJev returns invalid JSON, unexpected schema, or malformed probabilities."""


class AgentJevOverContextError(AgentJevError):
    """Raised when the input state exceeds AgentJev's 2,048-token context ceiling."""


class AgentJevCandidateMismatchError(AgentJevError):
    """Raised when AgentJev selects a candidate ID that was not in the submitted options set."""


class AgentJevLowConfidenceError(AgentJevError):
    """Raised when the winning candidate probability or margin fails the required threshold."""


class AgentJevRefusedError(AgentJevError):
    """Raised when the AgentJev service explicitly refuses evaluation."""
