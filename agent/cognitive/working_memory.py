"""
Working Memory Buffer for Autonomous Cognitive Workflows.

Maintains ephemeral key-value variables, rich structured payloads (entities, dicts, lists),
provenance metadata, recursive privacy masking, and dotted template substitution across
multi-step, cross-device execution horizons.

Phase 6C & Phase 8: Long-Horizon Workflows, Multi-App Payloads & Cross-Device Handoff.
"""

from __future__ import annotations

import copy
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from core.logger import logger

SENSITIVE_KEY_PATTERNS = (
    "otp",
    "code",
    "pin",
    "secret",
    "token",
    "password",
    "passwd",
    "auth",
    "cvv",
    "cvc",
    "credential",
    "phone",
    "ssn",
    "card_number",
)


def deep_mask_sensitive_data(data: Any, sensitive_keys: tuple[str, ...] = SENSITIVE_KEY_PATTERNS) -> Any:
    """
    Recursively scan data structures and obfuscate sensitive values (OTPs, passwords, tokens)
    into 'x***y' representations while preserving structural integrity.
    """
    if isinstance(data, dict):
        masked_dict = {}
        for k, v in data.items():
            k_str = str(k).lower()
            if any(sec in k_str for sec in sensitive_keys):
                if isinstance(v, (str, int, float)):
                    s = str(v)
                    masked_dict[k] = "****" if len(s) <= 4 else f"{s[:1]}***{s[-1:]}"
                elif v is None:
                    masked_dict[k] = None
                else:
                    masked_dict[k] = deep_mask_sensitive_data(v, sensitive_keys)
            else:
                masked_dict[k] = deep_mask_sensitive_data(v, sensitive_keys)
        return masked_dict
    elif isinstance(data, list):
        return [deep_mask_sensitive_data(item, sensitive_keys) for item in data]
    elif isinstance(data, tuple):
        return tuple(deep_mask_sensitive_data(item, sensitive_keys) for item in data)
    return data


# Backward compatibility alias
deep_mask_secrets = deep_mask_sensitive_data


@dataclass
class WorkingMemoryVariable:
    """A single scalar variable held in working memory."""

    key: str
    value: Any
    source_step: int = 0
    confidence: float = 1.0
    extracted_at: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    def masked_value(self) -> str:
        """Mask sensitive secrets (OTPs, passwords) for safe logging."""
        str_val = str(self.value)
        if any(sec in self.key.lower() for sec in SENSITIVE_KEY_PATTERNS):
            if len(str_val) <= 4:
                return "****"
            return f"{str_val[:1]}***{str_val[-1:]}"
        return str_val


@dataclass
class StructuredPayload:
    """
    A rich structured entity (e.g. event, contact card, flight info, table row)
    passed across application boundaries and platforms.
    """

    key: str
    data: dict[str, Any] | list[Any]
    source_app: str = ""
    source_target: str = "desktop"
    source_step: int = 0
    confidence: float = 1.0
    created_at: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    def masked_data(self) -> Any:
        """Return a copy of the payload data with all sensitive fields masked."""
        return deep_mask_sensitive_data(copy.deepcopy(self.data))


class WorkingMemoryBuffer:
    """
    Thread-safe short-term working memory scratchpad for active cognitive trajectories.
    Supports primitive variables, rich multi-app structured payloads, recursive masking,
    and dotted variable substitution.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._variables: dict[str, WorkingMemoryVariable] = {}
        self._payloads: dict[str, StructuredPayload] = {}

    # --- Scalar Variables ---
    def set_variable(
        self,
        key: str,
        value: Any,
        source_step: int = 0,
        confidence: float = 1.0,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        """Store a variable in working memory."""
        with self._lock:
            clean_key = key.strip().lower()
            var = WorkingMemoryVariable(
                key=clean_key,
                value=value,
                source_step=source_step,
                confidence=confidence,
                metadata=dict(metadata or {}),
            )
            self._variables[clean_key] = var
            logger.info(
                "WorkingMemoryBuffer: stored variable '%s' = %s (step=%d)",
                clean_key,
                var.masked_value(),
                source_step,
            )

    def get_variable(self, key: str, default: Any = None) -> Any:
        """Retrieve variable value by key."""
        with self._lock:
            clean_key = key.strip().lower()
            var = self._variables.get(clean_key)
            if var is not None:
                return var.value
            return default

    def get_variable_entry(self, key: str) -> Optional[WorkingMemoryVariable]:
        """Retrieve full variable entry."""
        with self._lock:
            clean_key = key.strip().lower()
            return self._variables.get(clean_key)

    def has_variable(self, key: str) -> bool:
        """Check if variable exists."""
        with self._lock:
            return key.strip().lower() in self._variables

    def delete_variable(self, key: str) -> bool:
        """Remove a variable from memory."""
        with self._lock:
            clean_key = key.strip().lower()
            if clean_key in self._variables:
                del self._variables[clean_key]
                return True
            return False

    def list_variables(self) -> dict[str, str]:
        """List all variables with masked representation."""
        with self._lock:
            return {k: v.masked_value() for k, v in self._variables.items()}

    # --- Structured Payloads (Phase 8) ---
    def set_payload(
        self,
        key: str,
        data: dict[str, Any] | list[Any],
        source_app: str = "",
        source_target: str = "desktop",
        source_step: int = 0,
        confidence: float = 1.0,
        metadata: Optional[dict[str, Any]] = None,
    ) -> None:
        """Store a rich structured payload in working memory."""
        with self._lock:
            clean_key = key.strip().lower()
            payload = StructuredPayload(
                key=clean_key,
                data=data,
                source_app=source_app,
                source_target=source_target,
                source_step=source_step,
                confidence=confidence,
                metadata=dict(metadata or {}),
            )
            self._payloads[clean_key] = payload
            logger.info(
                "WorkingMemoryBuffer: stored structured payload '%s' (app=%s, target=%s, step=%d)",
                clean_key,
                source_app,
                source_target,
                source_step,
            )

    def get_payload(self, key: str, default: Any = None) -> Any:
        """Retrieve raw payload data by key."""
        with self._lock:
            clean_key = key.strip().lower()
            payload = self._payloads.get(clean_key)
            if payload is not None:
                return payload.data
            return default

    def get_payload_entry(self, key: str) -> Optional[StructuredPayload]:
        """Retrieve full structured payload entry."""
        with self._lock:
            clean_key = key.strip().lower()
            return self._payloads.get(clean_key)

    def has_payload(self, key: str) -> bool:
        """Check if structured payload exists."""
        with self._lock:
            return key.strip().lower() in self._payloads

    def delete_payload(self, key: str) -> bool:
        """Remove a structured payload."""
        with self._lock:
            clean_key = key.strip().lower()
            if clean_key in self._payloads:
                del self._payloads[clean_key]
                return True
            return False

    def list_payloads(self, mask_sensitive: bool = True) -> dict[str, Any]:
        """List all payloads, optionally masked for telemetry."""
        with self._lock:
            if mask_sensitive:
                return {k: v.masked_data() for k, v in self._payloads.items()}
            return {k: copy.deepcopy(v.data) for k, v in self._payloads.items()}

    # --- Dotted Variable Substitution ---
    def substitute_variables(self, text: str) -> str:
        """
        Substitute placeholder tokens in text supporting both scalar variables
        and dotted structured payload paths, e.g.:
        "Meeting {event.title} at {event.time} in {event.location}"
        "Enter OTP {otp_code} now"
        """
        if not text or "{" not in text:
            return text

        with self._lock:
            result = text

            # 1. Substitute scalar variables {key}
            for key, var in self._variables.items():
                pattern = re.compile(rf"\{{{key}\}}", re.IGNORECASE)
                result = pattern.sub(str(var.value), result)

            # 2. Substitute dotted payload keys {payload_key.field.subfield}
            tokens = re.findall(r"\{([\w\.\-]+)\}", result)
            for token in tokens:
                if "." in token:
                    parts = token.split(".")
                    payload_key = parts[0].strip().lower()
                    if payload_key in self._payloads:
                        curr = self._payloads[payload_key].data
                        for p in parts[1:]:
                            if isinstance(curr, dict) and p in curr:
                                curr = curr[p]
                            elif isinstance(curr, dict) and p.lower() in curr:
                                curr = curr[p.lower()]
                            elif isinstance(curr, (list, tuple)) and p.isdigit() and int(p) < len(curr):
                                curr = curr[int(p)]
                            else:
                                curr = None
                                break
                        if curr is not None:
                            pattern = re.compile(rf"\{{{re.escape(token)}\}}", re.IGNORECASE)
                            result = pattern.sub(str(curr), result)

            return result

    def extract_and_store_otp(self, text: str, step_index: int = 0) -> Optional[str]:
        """Scan text for OTP codes and store under 'otp_code'."""
        if not text:
            return None

        # Look for 4 to 8 digit codes
        matches = re.findall(r"\b(\d{4,8})\b", text)
        if matches:
            code = matches[0]
            self.set_variable("otp_code", code, source_step=step_index)
            return code
        return None

    def clear(self) -> None:
        """Reset working memory."""
        with self._lock:
            self._variables.clear()
            self._payloads.clear()

    def to_dict(self, mask_sensitive: bool = True) -> dict[str, Any]:
        """Serialize state for checkpointing or logging."""
        with self._lock:
            return {
                "variables": self.list_variables() if mask_sensitive else {k: v.value for k, v in self._variables.items()},
                "payloads": self.list_payloads(mask_sensitive=mask_sensitive),
            }
