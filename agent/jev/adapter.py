"""
AgentJev Client and Network Adapter.

Handles typed HTTP communication with a local AgentJev decision service,
enforcing strict protocol schema validation, bounds checks, timeouts, and fail-closed security.
"""

import json
import math
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Union
import socket
import urllib.error
import urllib.request

from core.logger import logger
from agent.jev.errors import (
    AgentJevCandidateMismatchError,
    AgentJevError,
    AgentJevOverContextError,
    AgentJevProtocolError,
    AgentJevRefusedError,
    AgentJevTimeoutError,
    AgentJevUnavailableError,
)
from agent.jev.models import (
    BooleanAnswer,
    BooleanQuestion,
    ChoiceAnswer,
    ChoiceQuestion,
    JevDecision,
    JevQuestionType,
    ScoreAnswer,
    ScoreQuestion,
)

# Default local loopback endpoint
DEFAULT_JEV_ENDPOINT = "http://127.0.0.1:8149"
MAX_STATE_CHARS = 8000  # Roughly 2,000 tokens ceiling
MAX_RESPONSE_BYTES = 1_048_576
MAX_INFO_RESPONSE_BYTES = 65_536
PROTOCOL_VERSION = "agentjev.decision.v1"

# Patterns to strip from state to prevent accidental credential leakage
_SECRET_PATTERNS = [
    re.compile(r'-----BEGIN [A-Z ]+PRIVATE KEY-----[\s\S]*?-----END [A-Z ]+PRIVATE KEY-----'),
    re.compile(r'(?i)(bearer\s+)[A-Za-z0-9_\-\.]{8,}'),
    re.compile(r'(?i)((?:api[_-]?key|anthropic[_-]?key|github[_-]?token|auth[_-]?header|access[_-]?token|token|secret)["\']?\s*[:=]\s*["\'])[^\s"\']+(["\'])'),
    re.compile(r'(?i)(session[_-]?token["\']?\s*[:=]\s*["\'])[^\s"\']+(["\'])'),
    re.compile(r'(?i)(password["\']?\s*[:=]\s*["\'])[^\s"\']+(["\'])'),
    re.compile(r'(?i)(cookie["\']?\s*[:=]\s*["\'])[^\s"\']+(["\'])'),
    re.compile(r'(?i)\b(sk-proj-[A-Za-z0-9_\-]{10,})\b'),
    re.compile(r'(?i)\b(sk-ant-[A-Za-z0-9_\-]{10,})\b'),
    re.compile(r'(?i)\b(ghp_[A-Za-z0-9_\-]{10,})\b'),
    # Compact JWT/JWE forms, including encrypted cookies with an empty second part.
    re.compile(r'\beyJ[A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]*\.[A-Za-z0-9_\-]*\b'),
    re.compile(r'\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}(?:\.[A-Za-z0-9_\-]*)?\b'),
]

_SENSITIVE_KEY = re.compile(r"(?i)(?:^|[._-])(?:api[_-]?key|access[_-]?token|auth[_-]?header|authorization|bearer|cookie|password|passwd|secret|session[_-]?token|token)(?:$|[._-])")


def _redact_sensitive_fields(value: Any) -> Any:
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if _SENSITIVE_KEY.search(str(key)):
                result[key] = "[REDACTED]"
            else:
                result[key] = _redact_sensitive_fields(item)
        return result
    if isinstance(value, list):
        return [_redact_sensitive_fields(item) for item in value]
    return value


def _read_bounded(response: Any, maximum: int) -> bytes:
    body = response.read(maximum + 1)
    if len(body) > maximum:
        raise AgentJevProtocolError(f"AgentJev response exceeds {maximum} bytes")
    return body


def _sanitize_state(state_text: str) -> str:
    """Redact known secret patterns from state prior to sending to JEV."""
    sanitized = state_text
    for pat in _SECRET_PATTERNS:
        if pat.groups == 2:
            sanitized = pat.sub(r'\1[REDACTED]\2', sanitized)
        elif pat.groups == 1:
            sanitized = pat.sub(r'\1[REDACTED]' if 'bearer' in pat.pattern.lower() else '[REDACTED]', sanitized)
        else:
            sanitized = pat.sub('[REDACTED]', sanitized)
    return sanitized


class AgentJevClient:
    """
    Client for the local AgentJev decision service.
    """

    def __init__(
        self,
        endpoint: Optional[str] = None,
        timeout: float = 5.0,
        max_concurrent: int = 8,
    ):
        self.endpoint = (endpoint or os.environ.get("AURA_JEV_ENDPOINT", DEFAULT_JEV_ENDPOINT)).rstrip("/")
        self.eval_url = f"{self.endpoint}/api/evaluate"
        self.info_url = f"{self.endpoint}/api/info"
        self.timeout = float(timeout)
        self._semaphore = threading.Semaphore(max_concurrent)

    @staticmethod
    def sanitize_state(state: Any) -> Any:
        """Sanitize a state string, dictionary, or list, masking sensitive credentials."""
        if isinstance(state, str):
            return _sanitize_state(state)
        elif isinstance(state, (dict, list)):
            dumped = json.dumps(_redact_sensitive_fields(state), ensure_ascii=False)
            sanitized_str = _sanitize_state(dumped)
            try:
                return json.loads(sanitized_str)
            except Exception:
                return sanitized_str
        return str(state)

    _sanitize_state = sanitize_state

    def check_health(self) -> Dict[str, Any]:
        """
        Probe the AgentJev /api/info endpoint to verify service availability.
        Fails closed with AgentJevUnavailableError if unreachable.
        """
        req = urllib.request.Request(self.info_url, headers={"User-Agent": "Aura-AgentJev-Client/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=min(self.timeout, 2.0)) as resp:
                if resp.status != 200:
                    raise AgentJevUnavailableError(f"Health probe returned HTTP {resp.status}")
                body = _read_bounded(resp, MAX_INFO_RESPONSE_BYTES)
        except urllib.error.HTTPError as exc:
            raise AgentJevUnavailableError(f"Health probe HTTP error: {exc.code} {exc.reason}") from exc
        except urllib.error.URLError as exc:
            raise AgentJevUnavailableError(f"AgentJev service unreachable at {self.info_url}: {exc.reason}") from exc
        except AgentJevProtocolError:
            raise
        except Exception as exc:
            raise AgentJevUnavailableError(f"AgentJev health check failed: {exc}") from exc

        try:
            info = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AgentJevProtocolError(f"Malformed AgentJev health response: {exc}") from exc
        if not isinstance(info, dict):
            raise AgentJevProtocolError("AgentJev health response must be a JSON object")
        return info

    def evaluate(
        self,
        state: Any,
        questions: List[Union[BooleanQuestion, ChoiceQuestion, ScoreQuestion, Dict[str, Any]]],
    ) -> JevDecision:
        """
        Submit state and typed decision questions to AgentJev.
        Validates all responses strictly against the protocol schema.
        """
        if not questions:
            raise AgentJevProtocolError("Questions list cannot be empty")

        # 1. Format and sanitize state
        if isinstance(state, (dict, list)):
            state_str = json.dumps(state, ensure_ascii=False)
        else:
            state_str = str(state)

        if len(state_str) > MAX_STATE_CHARS:
            raise AgentJevOverContextError(
                f"State length {len(state_str)} characters exceeds maximum context ceiling of {MAX_STATE_CHARS}"
            )

        sanitized_state = _sanitize_state(state_str)

        # 2. Prepare serialized questions and option index for candidate validation
        question_payloads: List[Dict[str, Any]] = []
        options_by_q_id: Dict[str, Dict[str, str]] = {}
        levels_by_q_id: Dict[str, List[str]] = {}
        type_by_q_id: Dict[str, str] = {}

        for q in questions:
            if isinstance(q, (BooleanQuestion, ChoiceQuestion, ScoreQuestion)):
                q_dict = q.to_dict()
            elif isinstance(q, dict):
                q_dict = q
            else:
                raise AgentJevProtocolError(f"Unsupported question type: {type(q)}")

            q_id = q_dict.get("id")
            q_type = q_dict.get("type")
            if not q_id or not q_type:
                raise AgentJevProtocolError(f"Question missing id or type: {q_dict}")

            type_by_q_id[q_id] = q_type
            if q_type == JevQuestionType.CHOICE.value:
                options = q_dict.get("options") or {}
                if not isinstance(options, dict) or not options:
                    raise AgentJevProtocolError(f"Choice question '{q_id}' must provide a non-empty options dict")
                options_by_q_id[q_id] = options
            elif q_type == JevQuestionType.SCORE.value:
                levels = q_dict.get("levels")
                if not isinstance(levels, list) or not 2 <= len(levels) <= 10:
                    raise AgentJevProtocolError(f"Score question '{q_id}' must provide 2 to 10 levels")
                levels_by_q_id[q_id] = levels

            question_payloads.append(q_dict)

        payload = json.dumps({
            "state": sanitized_state,
            "questions": question_payloads,
        }).encode("utf-8")

        req = urllib.request.Request(
            self.eval_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "Aura-AgentJev-Client/1.0",
            },
        )

        t0 = time.time()
        # 3. Network request bounded by concurrency semaphore and timeout
        acquired = self._semaphore.acquire(timeout=self.timeout)
        if not acquired:
            raise AgentJevTimeoutError("AgentJev client concurrency limit reached; request timed out")

        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                status_code = resp.status
                if status_code != 200:
                    raise AgentJevUnavailableError(f"AgentJev returned HTTP {status_code}")
                body_bytes = _read_bounded(resp, MAX_RESPONSE_BYTES)
        except urllib.error.HTTPError as exc:
            if exc.code in (413, 400) and "context" in str(exc.reason).lower():
                raise AgentJevOverContextError(f"AgentJev rejected request as over-context: {exc.reason}") from exc
            if exc.code == 403:
                raise AgentJevRefusedError(f"AgentJev refused evaluation: {exc.reason}") from exc
            raise AgentJevUnavailableError(f"AgentJev returned HTTP {exc.code}: {exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            reason_obj = getattr(exc, "reason", None)
            err_str = str(reason_obj or exc)
            if isinstance(reason_obj, (TimeoutError, socket.timeout)) or "timed out" in err_str.lower() or "timeout" in err_str.lower():
                raise AgentJevTimeoutError(f"AgentJev evaluation timed out after {self.timeout}s: {err_str}") from exc
            raise AgentJevUnavailableError(f"AgentJev connection failed at {self.eval_url}: {err_str}") from exc
        except AgentJevProtocolError:
            raise
        except Exception as exc:
            raise AgentJevUnavailableError(f"AgentJev unexpected transport error: {exc}") from exc
        finally:
            self._semaphore.release()

        latency_ms = (time.time() - t0) * 1000

        # 4. Strict response validation
        try:
            data = json.loads(body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AgentJevProtocolError(f"Malformed JSON response from AgentJev: {exc}") from exc

        if not isinstance(data, dict):
            raise AgentJevProtocolError("AgentJev response must be a JSON object")

        api_version = data.get("api_version")
        if api_version != PROTOCOL_VERSION:
            raise AgentJevProtocolError(
                f"AgentJev protocol version mismatch: expected {PROTOCOL_VERSION}, got {api_version}"
            )

        results = data.get("results")
        if not isinstance(results, list) or len(results) != 1 or not isinstance(results[0], dict):
            raise AgentJevProtocolError("AgentJev response must contain exactly one result object")

        first_result = results[0]
        raw_answers = first_result.get("answers")
        if not isinstance(raw_answers, list):
            raise AgentJevProtocolError("AgentJev response missing 'answers' list")

        parsed_answers: Dict[str, Union[BooleanAnswer, ChoiceAnswer, ScoreAnswer]] = {}

        for ans in raw_answers:
            if not isinstance(ans, dict):
                raise AgentJevProtocolError(f"Malformed answer element: {ans}")

            ans_id = ans.get("id")
            ans_type = ans.get("type")

            if not ans_id or ans_id not in type_by_q_id:
                raise AgentJevProtocolError(f"Unexpected question id '{ans_id}' in answers")
            if ans_id in parsed_answers:
                raise AgentJevProtocolError(f"Duplicate answer for question '{ans_id}'")

            expected_type = type_by_q_id[ans_id]
            if ans_type != expected_type:
                raise AgentJevProtocolError(
                    f"Answer type mismatch for '{ans_id}': expected '{expected_type}', got '{ans_type}'"
                )

            # Validate based on question type
            if ans_type == JevQuestionType.CHOICE.value:
                val = ans.get("value")
                top_p = ans.get("top_probability")
                margin = ans.get("margin", 0.0)
                probs = ans.get("distribution", ans.get("probabilities"))

                if not isinstance(val, str):
                    raise AgentJevProtocolError(f"Choice answer '{ans_id}' missing string 'value'")

                # Invariant: Selected candidate ID MUST be present in submitted options
                valid_options = options_by_q_id.get(ans_id, {})
                if val not in valid_options:
                    raise AgentJevCandidateMismatchError(
                        f"AgentJev selected candidate ID '{val}' which was not in submitted options: {list(valid_options.keys())}"
                    )

                top_p_float = self._validate_probability(top_p, f"Choice answer '{ans_id}' top_probability")
                try:
                    margin_float = float(margin) if margin is not None else 0.0
                except (ValueError, TypeError) as exc:
                    raise AgentJevProtocolError(f"Choice answer '{ans_id}' invalid margin: {margin}") from exc
                if math.isnan(margin_float) or math.isinf(margin_float) or not 0.0 <= margin_float <= 1.0:
                    raise AgentJevProtocolError(f"Choice answer '{ans_id}' invalid margin: {margin}")

                validated_probs = self._validate_probability_distribution(probs, valid_options.keys(), ans_id)
                ranked_probs = sorted(validated_probs.values(), reverse=True)
                if val != max(validated_probs, key=validated_probs.get):
                    raise AgentJevProtocolError(f"Choice answer '{ans_id}' value is not the highest-probability option")
                if abs(top_p_float - ranked_probs[0]) > 0.02:
                    raise AgentJevProtocolError(f"Choice answer '{ans_id}' top_probability disagrees with its distribution")
                expected_margin = ranked_probs[0] - ranked_probs[1]
                if abs(margin_float - expected_margin) > 0.02:
                    raise AgentJevProtocolError(f"Choice answer '{ans_id}' margin disagrees with its distribution")

                parsed_answers[ans_id] = ChoiceAnswer(
                    id=ans_id,
                    value=val,
                    top_probability=top_p_float,
                    margin=margin_float,
                    probabilities=validated_probs,
                )

            elif ans_type == JevQuestionType.BOOLEAN.value:
                val = ans.get("value")
                prob = ans.get("probability")
                probs = ans.get("distribution", ans.get("probabilities"))

                if not isinstance(val, bool):
                    # Coerce if string or int, or reject
                    if isinstance(val, str) and val.lower() in ("true", "false"):
                        val = val.lower() == "true"
                    else:
                        raise AgentJevProtocolError(f"Boolean answer '{ans_id}' invalid value: {val}")

                if prob is None and isinstance(probs, dict):
                    prob = probs.get("true")
                prob_float = self._validate_probability(prob, f"Boolean answer '{ans_id}' probability")
                validated_probs = self._validate_probability_distribution(probs, ["true", "false"], ans_id)
                if val != (validated_probs["true"] >= validated_probs["false"]):
                    raise AgentJevProtocolError(f"Boolean answer '{ans_id}' value disagrees with its distribution")
                if abs(prob_float - validated_probs["true"]) > 0.02:
                    raise AgentJevProtocolError(f"Boolean answer '{ans_id}' probability disagrees with its distribution")

                parsed_answers[ans_id] = BooleanAnswer(
                    id=ans_id,
                    value=val,
                    probability=prob_float,
                    probabilities=validated_probs,
                )

            elif ans_type == JevQuestionType.SCORE.value:
                level = ans.get("level")
                score = ans.get("score")
                probs = ans.get("distribution", ans.get("probabilities"))

                expected_level_count = len(levels_by_q_id[ans_id])
                if not isinstance(level, int) or not 0 <= level < expected_level_count:
                    raise AgentJevProtocolError(f"Score answer '{ans_id}' invalid level: {level}")

                try:
                    score_float = float(score)
                except (ValueError, TypeError) as exc:
                    raise AgentJevProtocolError(f"Score answer '{ans_id}' invalid score: {score}") from exc
                if math.isnan(score_float) or math.isinf(score_float):
                    raise AgentJevProtocolError(f"Score answer '{ans_id}' invalid score: {score}")
                if isinstance(probs, list):
                    if len(probs) != expected_level_count:
                        raise AgentJevProtocolError(f"Score answer '{ans_id}' distribution has the wrong number of levels")
                    probs = [self._validate_probability(p, f"Score answer '{ans_id}' distribution") for p in probs]
                    if not 0.95 <= sum(probs) <= 1.05:
                        raise AgentJevProtocolError(f"Score answer '{ans_id}' distribution must sum to 1.0")
                elif isinstance(probs, dict):
                    expected_keys = {str(i) for i in range(expected_level_count)}
                    if set(probs) != expected_keys:
                        raise AgentJevProtocolError(f"Score answer '{ans_id}' distribution keys do not match levels")
                    probs = {key: self._validate_probability(value, f"Score answer '{ans_id}' distribution") for key, value in probs.items()}
                    if not 0.95 <= sum(probs.values()) <= 1.05:
                        raise AgentJevProtocolError(f"Score answer '{ans_id}' distribution must sum to 1.0")
                else:
                    raise AgentJevProtocolError(f"Score answer '{ans_id}' distribution must be a list or object")
                if isinstance(probs, list):
                    expected_score = sum(i * p for i, p in enumerate(probs))
                    argmax_level = max(range(len(probs)), key=probs.__getitem__)
                else:
                    expected_score = sum(int(i) * p for i, p in probs.items())
                    argmax_level = max(probs, key=probs.get)
                    argmax_level = int(argmax_level)
                if level != argmax_level or not 0.0 <= score_float <= expected_level_count - 1 or abs(score_float - expected_score) > 0.05:
                    raise AgentJevProtocolError(f"Score answer '{ans_id}' score/level disagrees with its distribution")

                parsed_answers[ans_id] = ScoreAnswer(
                    id=ans_id,
                    level=level,
                    score=score_float,
                    probabilities=probs,
                )

        # Ensure all submitted questions have answers
        for q_id in type_by_q_id:
            if q_id not in parsed_answers:
                raise AgentJevProtocolError(f"Missing answer for submitted question '{q_id}'")

        return JevDecision(
            answers=parsed_answers,
            latency_ms=round(latency_ms, 2),
            api_version=api_version or PROTOCOL_VERSION,
            raw_response=data,
        )

    def _validate_probability(self, val: Any, field_name: str) -> float:
        if val is None:
            raise AgentJevProtocolError(f"{field_name} is missing")
        try:
            f = float(val)
        except (ValueError, TypeError) as exc:
            raise AgentJevProtocolError(f"{field_name} is not a valid float: {val}") from exc
        if math.isnan(f) or math.isinf(f):
            raise AgentJevProtocolError(f"{field_name} is NaN or Inf")
        if not (0.0 <= f <= 1.0001):
            raise AgentJevProtocolError(f"{field_name} {f} is out of bounds [0.0, 1.0]")
        return min(max(f, 0.0), 1.0)

    def _validate_probability_distribution(
        self,
        probs: Dict[str, Any],
        expected_keys: Any,
        question_id: str,
    ) -> Dict[str, float]:
        if not isinstance(probs, dict):
            raise AgentJevProtocolError(f"Question '{question_id}' probabilities must be a dict")

        clean_probs: Dict[str, float] = {}
        total = 0.0
        expected = list(expected_keys)
        if set(probs) != set(expected):
            raise AgentJevProtocolError(
                f"Question '{question_id}' probability keys must exactly match {expected}"
            )
        for k in expected:
            p = self._validate_probability(probs[k], f"Question '{question_id}' prob[{k}]")
            clean_probs[k] = p
            total += p

        if not 0.95 <= total <= 1.05:
            raise AgentJevProtocolError(
                f"Question '{question_id}' probability distribution must sum to 1.0 (got {total})"
            )

        return clean_probs
