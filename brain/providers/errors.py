"""Provider failures that may safely trigger a different cloud provider."""


class ProviderUnavailableError(RuntimeError):
    """A transient cloud-provider failure (network, 5xx, or overload)."""


AUTH_MISSING = "AUTH_MISSING"
AUTH_INVALID = "AUTH_INVALID"
AUTH_EXPIRED = "AUTH_EXPIRED"
AUTH_FORBIDDEN = "AUTH_FORBIDDEN"
AUTH_CONTEXT_INVALID = "AUTH_CONTEXT_INVALID"
AUTH_UNKNOWN = "AUTH_UNKNOWN"


class ProviderAuthError(ValueError):
    """
    A provider refused the credentials (401/403).

    NOT a `ProviderUnavailableError`: nothing about waiting or retrying
    fixes a wrong key, and classifying it as transient would have the
    chain report "unavailable" for a provider that is answering perfectly
    and simply does not know the caller.

    A `ValueError` subclass because that is already what every provider in
    this package raises for a key problem - `ValueError("GROQ_API_KEY is
    not configured")` - so anything that already treats a ValueError from
    a provider as "the credentials are wrong" keeps working, including
    `POST /api/providers/test`. Failover still continues past it: a bad
    key on the primary is exactly when the fallback earns its place.
    """

    def __init__(
        self,
        message: str = "",
        reason: str = AUTH_UNKNOWN,
        http_status: int | None = None,
        detail: str = "",
        endpoint: str = "",
    ):
        super().__init__(message)
        self.message = message
        self.reason = reason
        self.http_status = http_status
        self.detail = detail
        self.endpoint = endpoint


class ProviderParameterError(RuntimeError):
    """
    The request was well formed and one *optional* field was refused.

    Its own type because it is the one 4xx that can be repaired without a
    human: OpenAI's reasoning models reject `temperature` and rename
    `max_tokens` to `max_completion_tokens`, so a chat that would
    otherwise 400 forever succeeds by sending the request again without
    the field, or with the other spelling. `parameter` names the field the
    provider objected to; the retry lives in
    `brain/providers/http_chat.py` and happens at most once.
    """

    def __init__(self, message: str, parameter: str = ""):
        super().__init__(message)
        self.parameter = parameter


class ProviderRateLimitError(ProviderUnavailableError):
    """A provider rejected the request due to quota or rate limiting."""

    def __init__(self, message: str, retry_after: float | None = None, is_account_limit: bool = False):
        super().__init__(message)
        self.retry_after = retry_after
        self.is_account_limit = is_account_limit


class CapabilityUnavailableError(RuntimeError):
    """
    No configured provider can serve a required capability.

    Distinct from `ProviderUnavailableError` on purpose, and deliberately
    NOT a subclass of it: unavailability is transient (failover and retry
    answer it), a capability gap is permanent (no amount of retrying
    teaches Groq to accept a tool catalogue). Treating the two alike
    would send a capability failure through failover and surface it as a
    503 "try again shortly" - advice that can never become true.

    A plain RuntimeError subclass, so every existing handler that treats
    an unknown provider exception as an internal error keeps working.
    """


class ProviderTimeoutError(ProviderUnavailableError):
    """A model inference request timed out before receiving a response."""


def classify_provider_error(error: Exception) -> dict:
    """Sanitized shared diagnostics; never expose bodies, URLs or exception text."""
    import json
    from urllib.error import URLError
    status, current, chain = None, error, []
    for _ in range(8):
        if current is None or any(current is item for item in chain):
            break
        chain.append(current)
        code = (getattr(current, "code", None) or getattr(current, "status_code", None)
                or getattr(current, "http_status", None))
        if type(code) is int and status is None:
            status = code
        reason = getattr(current, "reason", None)
        current = (getattr(current, "__cause__", None) or getattr(current, "__context__", None)
                   or (reason if isinstance(reason, BaseException) else None))
    def contains(types):
        return any(isinstance(item, types) for item in chain)
    category = "provider_request_failed"
    if contains(CapabilityUnavailableError):
        category = "image_or_native_tools_unsupported"
    elif contains((json.JSONDecodeError, KeyError, IndexError, TypeError, AttributeError)):
        category = "malformed_response"
    elif contains((ProviderTimeoutError, TimeoutError)):
        category = "timeout"
    elif contains((URLError, ConnectionError, OSError)):
        category = "connection"
    if contains(ProviderAuthError) or status in (401, 403):
        category = "authentication"
    if contains(ProviderRateLimitError) or status == 429:
        category = "quota_or_rate_limit"
    if status == 404:
        category = "model_or_endpoint_not_found"
    if status == 400:
        category = "provider_rejected_request"
    if isinstance(status, int) and status >= 500:
        category = "provider_unavailable"
    result = {"error": category, "http_status": status}
    if any(getattr(item, "signature_rejected", False) is True for item in chain):
        result["signature_rejected"] = True
    return result


