"""
Data models and typed envelopes for AgentJev integration.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Union

from tools.base import ToolRisk


class JevQuestionType(str, Enum):
    BOOLEAN = "boolean"
    CHOICE = "choice"
    SCORE = "score"


@dataclass(frozen=True)
class BooleanQuestion:
    id: str
    question: str
    criteria: Dict[str, str] = field(default_factory=lambda: {
        "true": "Affirmative, safe, or matching",
        "false": "Negative, unsafe, or mismatching",
    })
    type: str = JevQuestionType.BOOLEAN.value

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "question": self.question,
            "criteria": self.criteria,
        }


@dataclass(frozen=True)
class ChoiceQuestion:
    id: str
    question: str
    options: Dict[str, str]  # candidate_id -> compact description
    type: str = JevQuestionType.CHOICE.value

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "question": self.question,
            "options": self.options,
        }


@dataclass(frozen=True)
class ScoreQuestion:
    id: str
    question: str
    levels: List[str]  # lowest to highest
    type: str = JevQuestionType.SCORE.value

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "question": self.question,
            "levels": self.levels,
        }


@dataclass(frozen=True)
class BooleanAnswer:
    id: str
    value: bool
    probability: float
    probabilities: Dict[str, float]
    type: str = JevQuestionType.BOOLEAN.value


@dataclass(frozen=True)
class ChoiceAnswer:
    id: str
    value: str  # Winning option key
    top_probability: float
    margin: float
    probabilities: Dict[str, float]
    type: str = JevQuestionType.CHOICE.value


@dataclass(frozen=True)
class ScoreAnswer:
    id: str
    level: int
    score: float
    probabilities: Union[List[float], Dict[str, float]]
    type: str = JevQuestionType.SCORE.value


@dataclass
class JevDecision:
    answers: Dict[str, Union[BooleanAnswer, ChoiceAnswer, ScoreAnswer]]
    latency_ms: float = 0.0
    api_version: str = "agentjev.decision.v1"
    raw_response: Dict[str, Any] = field(default_factory=dict)

    def get_choice(self, question_id: str) -> Optional[ChoiceAnswer]:
        ans = self.answers.get(question_id)
        if isinstance(ans, ChoiceAnswer):
            return ans
        return None

    def get_boolean(self, question_id: str) -> Optional[BooleanAnswer]:
        ans = self.answers.get(question_id)
        if isinstance(ans, BooleanAnswer):
            return ans
        return None

    def get_score(self, question_id: str) -> Optional[ScoreAnswer]:
        ans = self.answers.get(question_id)
        if isinstance(ans, ScoreAnswer):
            return ans
        return None


@dataclass(frozen=True)
class ActionCandidate:
    """
    Typed, immutable internal envelope representing a fully materialized Aura tool call candidate.
    """
    candidate_id: str
    tool: str
    arguments: Dict[str, Any]
    description: str
    risk: ToolRisk = ToolRisk.SAFE
    confirmation_required: bool = False
    expected_postcondition: str = ""
    idempotency_key: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "tool": self.tool,
            "arguments": self.arguments,
            "description": self.description,
            "risk": self.risk.value if isinstance(self.risk, ToolRisk) else str(self.risk),
            "confirmation_required": self.confirmation_required,
            "expected_postcondition": self.expected_postcondition,
            "idempotency_key": self.idempotency_key,
        }


class JevTaskStatus(str, Enum):
    SUCCESS = "SUCCESS"
    PENDING_CONFIRMATION = "PENDING_CONFIRMATION"
    DENIED = "DENIED"
    UNAVAILABLE = "UNAVAILABLE"
    UNSUPPORTED = "UNSUPPORTED"
    CLARIFICATION_NEEDED = "CLARIFICATION_NEEDED"
    ABSTAINED = "ABSTAINED"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"


@dataclass
class JevTaskResult:
    """
    Structured outcome of a JEV task execution for external callers (MCP, ChatGPT, CLI).
    """
    task_id: str
    run_id: str
    session_id: str = ""
    status: str = "FAILED"  # JevTaskStatus value
    summary: str = ""
    candidate_id: Optional[str] = None
    tool: Optional[str] = None
    arguments: Optional[Dict[str, Any]] = None
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    verified: Optional[bool] = None
    side_effect: str = ""
    retryable: bool = False
    confirmation_id: Optional[str] = None
    error_code: Optional[str] = None
    jev_metadata: Dict[str, Any] = field(default_factory=dict)
    logical_action_id: Optional[str] = None
    action_lifecycle: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        res = {
            "task_id": self.task_id,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "status": self.status,
            "summary": self.summary,
            "tool": self.tool,
            "evidence": self.evidence,
            "verified": self.verified,
            "side_effect": self.side_effect,
            "retryable": self.retryable,
        }
        if self.candidate_id:
            res["candidate_id"] = self.candidate_id
        if self.arguments is not None:
            res["arguments"] = self.arguments
        if self.confirmation_id:
            res["confirmation_id"] = self.confirmation_id
        if self.error_code:
            res["error_code"] = self.error_code
        if self.jev_metadata:
            res["jev_metadata"] = self.jev_metadata
        if self.logical_action_id:
            res["logical_action_id"] = self.logical_action_id
        if self.action_lifecycle is not None:
            res["action_lifecycle"] = self.action_lifecycle
        return res
