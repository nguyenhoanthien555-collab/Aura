"""Small failover wrapper for cloud LLM providers."""

from typing import Any, Optional
from core.logger import logger
from brain.capabilities import generate_for as generate_for_provider
from brain.providers.cooldown import ProviderCooldowns
from brain.providers.errors import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderUnavailableError,
)


# The one category that stops failover rather than continuing it, named
# so the check below cannot drift from the string that produces it.
ACCOUNT_LIMIT = "account/project quota exhaustion"


def _category_of(error: Exception) -> str:
    """
    Why a provider failed, in the terms failover cares about.

    Only the typed provider errors can be categorised with any
    confidence. Anything else is a provider raising something this layer
    was never taught to read - a urllib3 timeout, a JSON decode failure,
    a genuine misconfiguration - and calling that "authentication error"
    sends whoever reads the log looking for a key problem that is not
    there. The exception type is reported instead, by the caller, and
    the category says plainly that it is unclassified.
    """

    if isinstance(error, ProviderAuthError):
        reason = getattr(error, "reason", "AUTH_UNKNOWN") or "AUTH_UNKNOWN"
        return f"auth failure ({reason})"

    if isinstance(error, ProviderRateLimitError):

        if getattr(error, "is_account_limit", False):
            return ACCOUNT_LIMIT

        return "model/provider rate limit"

    if isinstance(error, ProviderUnavailableError):
        return "transient/unavailable"

    return "unclassified provider error"


def _fingerprint_of(provider: Any) -> str:
    if hasattr(provider, "credential_fingerprint") and callable(provider.credential_fingerprint):
        try:
            return provider.credential_fingerprint() or ""
        except Exception:
            return ""
    return ""


class FallbackProvider:
    """Try a configured cloud provider once, then the next one.

    This intentionally has no retry loop: a daily-quota 429 cannot be
    repaired by waiting, and each retry burns another request.
    """

    def __init__(
        self,
        providers: list,
        provider_name: str,
        cooldowns: Optional[ProviderCooldowns] = None,
    ):
        self.providers = providers
        self.provider_name = provider_name
        self.active_provider_name = provider_name.split("->", 1)[0]
        self.cooldowns = cooldowns if cooldowns is not None else ProviderCooldowns()

        # One record per request attempt, in order: (provider, outcome,
        # error_type). The provider trace the diagnostics file wants -
        # "which provider was attempted and why it failed" - is exactly
        # this list, and the caller that owns the request context is the
        # one that can attach it to a trace line.
        self.attempts: list[tuple[str, str, str]] = []

    @property
    def supports_text(self) -> bool:
        return any(getattr(p, "supports_text", False) for p in self.providers)

    @property
    def supports_vision(self) -> bool:
        return any(getattr(p, "supports_vision", False) for p in self.providers)

    def generate_data(self, prompt: str) -> str:
        # Reuse the existing cooldown/retry/failover path, with a narrow adapter
        # that cannot lose the data-only contract when generate() is retried.
        class DataOnly:
            def __init__(self, wrapped): self.wrapped = wrapped
            def __getattr__(self, name): return getattr(self.wrapped, name)
            def generate(self, value):
                method = getattr(self.wrapped, "generate_data", None)
                if not callable(method):
                    raise ProviderUnavailableError("Provider has no data-only inference contract")
                return method(value)
        chain = FallbackProvider([DataOnly(provider) for provider in self.providers], self.provider_name, self.cooldowns)
        try:
            return chain.generate(prompt)
        finally:
            self.attempts.extend(chain.attempts)
            self.active_provider_name = chain.active_provider_name

    def generate(self, prompt: str) -> str:
        last_error = None
        for index, provider in enumerate(self.providers):
            p_name = getattr(provider, "provider_name", type(provider).__name__)
            fp = _fingerprint_of(provider)

            entry = self.cooldowns.check(p_name, fp)
            if entry is not None:
                rem = max(0, int(entry.until - self.cooldowns.clock()))
                logger.info("Provider skipped (cooldown): %s reason=%s remaining=%ds", p_name, entry.reason, rem)
                self.attempts.append((p_name, "cooldown", entry.reason))
                last_error = entry.error
                continue

            logger.info("Provider selected: %s", p_name)
            try:
                reply = provider.generate(prompt)
                self.cooldowns.clear(p_name)
                if not (self.provider_name.startswith("chatgpt_web") and p_name != "chatgpt_web"):
                    self.active_provider_name = p_name
                self.attempts.append((p_name, "ok", ""))
                return reply
            except Exception as error:
                # If primary provider had a transient error, retry once after 1s before failing over.
                # Rate limits and auth errors are NOT transient and must NOT be retried.
                if (
                    index == 0
                    and isinstance(error, ProviderUnavailableError)
                    and not isinstance(error, (ProviderRateLimitError, ProviderAuthError))
                ):
                    logger.info("Primary provider %s encountered transient error; retrying once after 1s...", p_name)
                    import time
                    time.sleep(1.0)
                    try:
                        reply = provider.generate(prompt)
                        self.cooldowns.clear(p_name)
                        if not (self.provider_name.startswith("chatgpt_web") and p_name != "chatgpt_web"):
                            self.active_provider_name = p_name
                        self.attempts.append((p_name, "ok", ""))
                        return reply
                    except Exception as retry_err:
                        error = retry_err

                last_error = error
                self.cooldowns.record(p_name, error, fp)

                category = _category_of(error)
                self.attempts.append((p_name, category, type(error).__name__))

                logger.warning(
                    "Provider failed: %s | Failure category: %s | %s: %s",
                    p_name,
                    category,
                    type(error).__name__,
                    str(error)
                )

                if category == ACCOUNT_LIMIT:
                    logger.info("Provider account quota is exhausted; continuing failover: %s", p_name)
                    continue

                if index + 1 < len(self.providers):
                    next_p = getattr(self.providers[index + 1], "provider_name", type(self.providers[index + 1]).__name__)
                    logger.info("Fallback provider selected: %s", next_p)
                    continue
                else:
                    break

        if isinstance(last_error, Exception):
            raise last_error
        raise ProviderUnavailableError("No cloud provider is configured")

    def generate_for(self, prompt: str, task=None, context: dict | None = None) -> str:
        """Preserve task routing and context while failing over providers."""
        last_error = None
        for provider in self.providers:
            p_name = getattr(provider, "provider_name", type(provider).__name__)
            fp = _fingerprint_of(provider)

            entry = self.cooldowns.check(p_name, fp)
            if entry is not None:
                self.attempts.append((p_name, "cooldown", entry.reason))
                last_error = entry.error
                continue

            try:
                reply = generate_for_provider(provider, prompt, task, context=context)
                self.cooldowns.clear(p_name)
                if not (self.provider_name.startswith("chatgpt_web") and p_name != "chatgpt_web"):
                    self.active_provider_name = p_name
                self.attempts.append((p_name, "ok", ""))
                return reply
            except Exception as error:
                last_error = error
                self.cooldowns.record(p_name, error, fp)
                category = _category_of(error)
                self.attempts.append((p_name, category, type(error).__name__))
                logger.warning(
                    "Provider failed task-routed generation: %s | Failure category: %s | %s: %s",
                    p_name,
                    category,
                    type(error).__name__,
                    str(error),
                )

        if isinstance(last_error, Exception):
            raise last_error
        raise ProviderUnavailableError("No cloud provider is configured")

    def generate_with_tools(self, system: str, messages: list, tools: list):
        last_error = None
        for index, provider in enumerate(self.providers):
            if not hasattr(provider, "generate_with_tools"):
                continue
            p_name = getattr(provider, "provider_name", type(provider).__name__)
            fp = _fingerprint_of(provider)

            entry = self.cooldowns.check(p_name, fp)
            if entry is not None:
                rem = max(0, int(entry.until - self.cooldowns.clock()))
                logger.info("Provider skipped (cooldown): %s reason=%s remaining=%ds", p_name, entry.reason, rem)
                self.attempts.append((p_name, "cooldown", entry.reason))
                last_error = entry.error
                continue

            try:
                turn = provider.generate_with_tools(system, messages, tools)
                self.cooldowns.clear(p_name)
                if not (self.provider_name.startswith("chatgpt_web") and p_name != "chatgpt_web"):
                    self.active_provider_name = p_name
                self.attempts.append((p_name, "ok", ""))
                return turn
            except Exception as error:
                last_error = error
                self.cooldowns.record(p_name, error, fp)
                category = _category_of(error)
                self.attempts.append((p_name, category, type(error).__name__))
                logger.warning(
                    "Provider failed generate_with_tools: %s | Failure category: %s | %s: %s",
                    p_name,
                    category,
                    type(error).__name__,
                    str(error),
                )
                if category == ACCOUNT_LIMIT:
                    continue
        if isinstance(last_error, Exception):
            raise last_error
        raise ProviderUnavailableError("No cloud provider is configured or supports function calling")

    def stream(self, prompt: str, **kwargs):
        """Stream response, attempting each provider in order until one successfully streams."""
        last_error = None
        for index, provider in enumerate(self.providers):
            p_name = getattr(provider, "provider_name", type(provider).__name__)
            fp = _fingerprint_of(provider)

            entry = self.cooldowns.check(p_name, fp)
            if entry is not None:
                rem = max(0, int(entry.until - self.cooldowns.clock()))
                logger.info("Provider skipped (cooldown): %s reason=%s remaining=%ds", p_name, entry.reason, rem)
                self.attempts.append((p_name, "cooldown", entry.reason))
                last_error = entry.error
                continue

            logger.info("Provider selected for stream: %s", p_name)

            # 1. Try real stream if provider supports it
            if hasattr(provider, "stream"):
                chunks_yielded = 0
                try:
                    if kwargs:
                        try:
                            stream_iter = provider.stream(prompt, **kwargs)
                        except TypeError:
                            stream_iter = provider.stream(prompt)
                    else:
                        stream_iter = provider.stream(prompt)

                    for chunk in stream_iter:
                        if chunk:
                            chunks_yielded += 1
                            yield chunk

                    self.cooldowns.clear(p_name)
                    if not (self.provider_name.startswith("chatgpt_web") and p_name != "chatgpt_web"):
                        self.active_provider_name = p_name
                    self.attempts.append((p_name, "ok", ""))
                    return
                except Exception as error:
                    last_error = error
                    # If we already yielded chunks to the client, we cannot rewind the stream
                    if chunks_yielded > 0:
                        raise

                    self.cooldowns.record(p_name, error, fp)
                    category = _category_of(error)
                    self.attempts.append((p_name, category, type(error).__name__))
                    logger.warning(
                        "Provider failed stream: %s | Failure category: %s | %s: %s",
                        p_name,
                        category,
                        type(error).__name__,
                        str(error),
                    )

                    # If primary provider transient blip before any chunks, quick retry once.
                    # Rate limits and auth errors are NOT transient and must NOT be retried.
                    if (
                        index == 0
                        and isinstance(error, ProviderUnavailableError)
                        and not isinstance(error, (ProviderRateLimitError, ProviderAuthError))
                    ):
                        logger.info("Primary stream provider %s encountered transient error; retrying once after 1s...", p_name)
                        import time
                        time.sleep(1.0)
                        try:
                            stream_iter = provider.stream(prompt, **kwargs) if kwargs else provider.stream(prompt)
                            for chunk in stream_iter:
                                if chunk:
                                    chunks_yielded += 1
                                    yield chunk
                            if chunks_yielded > 0:
                                self.cooldowns.clear(p_name)
                                if not (self.provider_name.startswith("chatgpt_web") and p_name != "chatgpt_web"):
                                    self.active_provider_name = p_name
                                self.attempts.append((p_name, "ok", ""))
                                return
                        except Exception as retry_err:
                            error = retry_err
                            self.cooldowns.record(p_name, error, fp)
                            if chunks_yielded > 0:
                                raise

                    if category == ACCOUNT_LIMIT:
                        continue
                    continue

            # 2. If provider only supports generate, yield its reply as single piece
            if hasattr(provider, "generate"):
                try:
                    if kwargs:
                        try:
                            reply = provider.generate(prompt, **kwargs)
                        except TypeError:
                            reply = provider.generate(prompt)
                    else:
                        reply = provider.generate(prompt)

                    self.cooldowns.clear(p_name)
                    if not (self.provider_name.startswith("chatgpt_web") and p_name != "chatgpt_web"):
                        self.active_provider_name = p_name
                    self.attempts.append((p_name, "ok", ""))
                    if reply:
                        yield reply
                    return
                except Exception as error:
                    last_error = error
                    self.cooldowns.record(p_name, error, fp)
                    category = _category_of(error)
                    self.attempts.append((p_name, category, type(error).__name__))
                    logger.warning(
                        "Provider failed generate in stream: %s | Failure category: %s | %s: %s",
                        p_name,
                        category,
                        type(error).__name__,
                        str(error),
                    )
                    if category == ACCOUNT_LIMIT:
                        continue
                    continue

        if isinstance(last_error, Exception):
            raise last_error
        raise ProviderUnavailableError("No cloud provider is configured or supports streaming")
