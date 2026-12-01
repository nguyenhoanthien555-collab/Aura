"""
Unit and Contract Tests for AgentJevClient and Adapter.
"""

import json
import urllib.error
from unittest.mock import MagicMock, patch
import pytest

from agent.jev.adapter import AgentJevClient, _sanitize_state, MAX_STATE_CHARS
from agent.jev.errors import (
    AgentJevCandidateMismatchError,
    AgentJevError,
    AgentJevOverContextError,
    AgentJevProtocolError,
    AgentJevTimeoutError,
    AgentJevUnavailableError,
)
from agent.jev.models import (
    BooleanAnswer,
    BooleanQuestion,
    ChoiceAnswer,
    ChoiceQuestion,
    JevDecision,
    ScoreAnswer,
    ScoreQuestion,
)


def _mock_response(body_dict: dict, status: int = 200):
    mock = MagicMock()
    mock.status = status
    mock.read.return_value = json.dumps(body_dict).encode("utf-8")
    mock.__enter__.return_value = mock
    mock.__exit__.return_value = False
    return mock


class TestAgentJevAdapter:

    @patch("urllib.request.urlopen")
    def test_evaluate_valid_score_uses_upstream_distribution(self, mock_urlopen):
        client = AgentJevClient()
        question = ScoreQuestion(id="risk", question="How risky?", levels=["low", "medium", "high"])
        mock_urlopen.return_value = _mock_response({
            "api_version": "agentjev.decision.v1",
            "results": [{"id": "0", "answers": [{
                "id": "risk", "type": "score", "level": 1, "score": 1.1,
                "distribution": [0.1, 0.7, 0.2],
            }]}],
        })
        decision = client.evaluate("state", [question])
        answer = decision.get_score("risk")
        assert answer is not None
        assert answer.level == 1
        assert answer.probabilities == [0.1, 0.7, 0.2]

    def test_sanitize_state_strips_sensitive_data(self):
        raw = "User requested with Bearer eyJhbGciOiJIUzI1NiJ9.secretToken12345 and api_key='sk-1234567890abcdef' password='MySecretPassword123'"
        sanitized = _sanitize_state(raw)
        assert "eyJhbGciOiJIUzI1NiJ9" not in sanitized
        assert "sk-1234567890abcdef" not in sanitized
        assert "MySecretPassword123" not in sanitized
        assert "[REDACTED]" in sanitized

    def test_sanitize_jwe_and_sensitive_nested_fields(self):
        jwe = "eyJhbGciOiJkaXIiLCJlbmMiOiJBMjU2R0NNIn0..iv.ciphertext.tag"
        assert "ciphertext" not in _sanitize_state(jwe)
        state = {"session-token.0": jwe, "nested": {"cookie": "private-cookie"}}
        sanitized = AgentJevClient.sanitize_state(state)
        assert sanitized["session-token.0"] == "[REDACTED]"
        assert sanitized["nested"]["cookie"] == "[REDACTED]"

    @patch("urllib.request.urlopen")
    def test_protocol_version_mismatch_fails_closed(self, mock_urlopen):
        client = AgentJevClient()
        mock_urlopen.return_value = _mock_response({
            "api_version": "other", "results": [{"answers": []}],
        })
        with pytest.raises(AgentJevProtocolError, match="version mismatch"):
            client.evaluate("state", [BooleanQuestion(id="q1", question="Safe?")])

    @patch("urllib.request.urlopen")
    def test_oversized_response_fails_closed(self, mock_urlopen):
        response = MagicMock()
        response.status = 200
        response.read.side_effect = lambda limit: b"x" * (limit + 1)
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        mock_urlopen.return_value = response
        client = AgentJevClient()
        with pytest.raises(AgentJevProtocolError, match="exceeds"):
            client.evaluate("state", [BooleanQuestion(id="q1", question="Safe?")])

    def test_over_context_state_rejected(self):
        client = AgentJevClient()
        huge_state = "x" * (MAX_STATE_CHARS + 10)
        q = BooleanQuestion(id="q1", question="Is this safe?")

        with pytest.raises(AgentJevOverContextError) as exc_info:
            client.evaluate(state=huge_state, questions=[q])
        assert "context ceiling" in str(exc_info.value)

    def test_empty_questions_raises_protocol_error(self):
        client = AgentJevClient()
        with pytest.raises(AgentJevProtocolError):
            client.evaluate(state="some state", questions=[])

    @patch("urllib.request.urlopen")
    def test_check_health_success(self, mock_urlopen):
        mock_urlopen.return_value = _mock_response({"status": "ok", "model": "agentjev-0.6b"})
        client = AgentJevClient()
        info = client.check_health()
        assert info["status"] == "ok"
        assert info["model"] == "agentjev-0.6b"

    @patch("urllib.request.urlopen")
    def test_check_health_unreachable_fails_closed(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError("Connection refused")
        client = AgentJevClient()
        with pytest.raises(AgentJevUnavailableError) as exc_info:
            client.check_health()
        assert "unreachable" in str(exc_info.value).lower()

    @patch("urllib.request.urlopen")
    def test_evaluate_valid_boolean_and_choice(self, mock_urlopen):
        client = AgentJevClient()
        q_bool = BooleanQuestion(id="safe_q", question="Is it safe?")
        q_choice = ChoiceQuestion(
            id="choice_q",
            question="Which tool?",
            options={"c1": "Battery check", "c2": "Flashlight"},
        )

        resp_body = {
            "api_version": "agentjev.decision.v1",
            "results": [
                {
                    "id": "0",
                    "answers": [
                        {
                            "id": "safe_q",
                            "type": "boolean",
                            "value": True,
                            "distribution": {"true": 0.95, "false": 0.05},
                        },
                        {
                            "id": "choice_q",
                            "type": "choice",
                            "value": "c1",
                            "top_probability": 0.82,
                            "margin": 0.64,
                            "distribution": {"c1": 0.82, "c2": 0.18},
                        },
                    ],
                }
            ],
        }
        mock_urlopen.return_value = _mock_response(resp_body)

        decision: JevDecision = client.evaluate("task state", [q_bool, q_choice])
        assert decision.api_version == "agentjev.decision.v1"
        assert decision.latency_ms >= 0

        bool_ans = decision.get_boolean("safe_q")
        assert bool_ans is not None
        assert bool_ans.value is True
        assert bool_ans.probability == 0.95

        choice_ans = decision.get_choice("choice_q")
        assert choice_ans is not None
        assert choice_ans.value == "c1"
        assert choice_ans.top_probability == 0.82
        assert choice_ans.margin == 0.64
        assert choice_ans.probabilities["c1"] == 0.82

    @patch("urllib.request.urlopen")
    def test_candidate_mismatch_raises_error(self, mock_urlopen):
        """If AgentJev selects a candidate ID that was not provided in options, fail closed."""
        client = AgentJevClient()
        q_choice = ChoiceQuestion(
            id="choice_q",
            question="Which tool?",
            options={"c1": "Battery", "c2": "Clock"},
        )
        resp_body = {
            "api_version": "agentjev.decision.v1",
            "results": [
                {
                    "answers": [
                        {
                            "id": "choice_q",
                            "type": "choice",
                            "value": "hallucinated_candidate_c99",  # NOT in {"c1", "c2"}
                            "top_probability": 0.99,
                            "margin": 0.98,
                            "probabilities": {"hallucinated_candidate_c99": 0.99},
                        }
                    ]
                }
            ],
        }
        mock_urlopen.return_value = _mock_response(resp_body)

        with pytest.raises(AgentJevCandidateMismatchError) as exc_info:
            client.evaluate("state", [q_choice])
        assert "hallucinated_candidate_c99" in str(exc_info.value)

    @patch("urllib.request.urlopen")
    def test_invalid_probability_nan_or_inf_fails_closed(self, mock_urlopen):
        client = AgentJevClient()
        q_bool = BooleanQuestion(id="q1", question="Is valid?")
        resp_body = {
            "api_version": "agentjev.decision.v1",
            "results": [
                {
                    "answers": [
                        {
                            "id": "q1",
                            "type": "boolean",
                            "value": True,
                            "probability": float("nan"),
                            "probabilities": {"true": 1.0, "false": 0.0},
                        }
                    ]
                }
            ],
        }
        mock_urlopen.return_value = _mock_response(resp_body)

        with pytest.raises(AgentJevProtocolError) as exc_info:
            client.evaluate("state", [q_bool])
        assert "NaN" in str(exc_info.value)

    @patch("urllib.request.urlopen")
    def test_out_of_range_probability_fails_closed(self, mock_urlopen):
        question = BooleanQuestion(id="q1", question="Does it match?")
        mock_urlopen.return_value = _mock_response({
            "api_version": "agentjev.decision.v1",
            "results": [{"answers": [{
                "id": "q1", "type": "boolean", "value": True,
                "probability": 1.2, "distribution": {"true": 0.8, "false": 0.2},
            }]}],
        })

        with pytest.raises(AgentJevProtocolError, match="out of bounds"):
            AgentJevClient().evaluate("state", [question])

    @patch("urllib.request.urlopen")
    def test_malformed_json_fails_closed(self, mock_urlopen):
        response = MagicMock()
        response.status = 200
        response.read.return_value = b"{not-json"
        response.__enter__.return_value = response
        response.__exit__.return_value = False
        mock_urlopen.return_value = response

        with pytest.raises(AgentJevProtocolError, match="Malformed JSON"):
            AgentJevClient().evaluate("state", [BooleanQuestion(id="q1", question="Valid?")])

    @patch("urllib.request.urlopen")
    def test_non_numeric_score_fails_as_protocol_error(self, mock_urlopen):
        question = ScoreQuestion(id="risk", question="Risk?", levels=["low", "medium", "high"])
        mock_urlopen.return_value = _mock_response({
            "api_version": "agentjev.decision.v1",
            "results": [{"answers": [{
                "id": "risk", "type": "score", "level": 1, "score": "not-a-number",
                "distribution": [0.1, 0.8, 0.1],
            }]}],
        })

        with pytest.raises(AgentJevProtocolError, match="invalid score"):
            AgentJevClient().evaluate("state", [question])

    @patch("urllib.request.urlopen")
    def test_missing_question_answer_fails_closed(self, mock_urlopen):
        client = AgentJevClient()
        q1 = BooleanQuestion(id="q1", question="Is q1?")
        q2 = BooleanQuestion(id="q2", question="Is q2?")
        # AgentJev returns answer only for q1, missing q2
        resp_body = {
            "api_version": "agentjev.decision.v1",
            "results": [
                {
                    "answers": [
                        {
                            "id": "q1",
                            "type": "boolean",
                            "value": True,
                            "probability": 0.9,
                            "probabilities": {"true": 0.9, "false": 0.1},
                        }
                    ]
                }
            ],
        }
        mock_urlopen.return_value = _mock_response(resp_body)

        with pytest.raises(AgentJevProtocolError) as exc_info:
            client.evaluate("state", [q1, q2])
        assert "Missing answer for submitted question 'q2'" in str(exc_info.value)

    @patch("urllib.request.urlopen")
    def test_network_timeout_fails_closed(self, mock_urlopen):
        mock_urlopen.side_effect = TimeoutError("timed out")
        client = AgentJevClient(timeout=1.0)
        q = BooleanQuestion(id="q1", question="Is it safe?")

        with pytest.raises(AgentJevTimeoutError) as exc_info:
            client.evaluate("state", [q])
        assert "timed out" in str(exc_info.value).lower()

    @patch("urllib.request.urlopen")
    def test_connection_refused_fails_closed(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError("Connection refused")
        client = AgentJevClient()
        q = BooleanQuestion(id="q1", question="Is it safe?")

        with pytest.raises(AgentJevUnavailableError) as exc_info:
            client.evaluate("state", [q])
        assert "connection failed" in str(exc_info.value).lower()
