"""
Thread-safe Cross-Device Buffer & Scratchpad for AURA Computer Use (Phase 5B).

Enables seamless state handoff, shared context, and clipboard synchronization
between Windows Desktop Host and Android Mobile Companion during multi-device
autonomous workflows (e.g. OTP/2FA extraction, token passing, URL sharing).

Features:
- Thread-safe storage with threading.RLock.
- Lazy TTL expiration and explicit consumption tracking (consume=True).
- Context-anchored OTP extraction heuristics with negative timestamp/year filters.
- Windows host clipboard integration with retry-backoff protecting against locks.
- Sanitized masking for sensitive credentials in system telemetry.
"""

from __future__ import annotations

import ctypes
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from core.logger import logger

IS_WINDOWS = os.name == "nt"

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    # Win32 Clipboard Formats
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002


@dataclass
class BufferEntry:
    """A typed entry stored within CrossDeviceBuffer."""

    key: str
    value: Any
    source_target: str  # "desktop" | "mobile" | "system"
    data_type: str  # "otp_code" | "url" | "text" | "auth_token" | "clipboard"
    timestamp: float = field(default_factory=time.time)
    ttl_seconds: float = 300.0  # 5 minutes default
    consumed: bool = False

    @property
    def is_expired(self) -> bool:
        if self.ttl_seconds <= 0:
            return False
        return (time.time() - self.timestamp) > self.ttl_seconds

    @property
    def masked_value(self) -> str:
        """Return sanitized value representation for safe logging."""
        str_val = str(self.value)
        if self.data_type in ("otp_code", "auth_token"):
            if len(str_val) <= 3:
                return "***"
            if len(str_val) <= 6:
                return f"{str_val[:1]}***{str_val[-1:]}"
            return f"{str_val[:2]}****{str_val[-2:]}"
        if len(str_val) > 60:
            return f"{str_val[:30]}...[+{len(str_val)-30} chars]"
        return str_val


class CrossDeviceBuffer:
    """
    Central thread-safe scratchpad for cross-device workflows.
    """

    def __init__(self, default_ttl_seconds: float = 300.0):
        self.default_ttl = default_ttl_seconds
        self._lock = threading.RLock()
        self._store: Dict[str, BufferEntry] = {}

    def put(
        self,
        key: str,
        value: Any,
        source_target: str = "mobile",
        data_type: str = "text",
        ttl_seconds: Optional[float] = None,
    ) -> BufferEntry:
        """Store a value into the cross-device buffer."""
        ttl = ttl_seconds if ttl_seconds is not None else self.default_ttl
        entry = BufferEntry(
            key=key,
            value=value,
            source_target=source_target,
            data_type=data_type,
            timestamp=time.time(),
            ttl_seconds=ttl,
            consumed=False,
        )
        with self._lock:
            self._store[key] = entry
            logger.info(
                "CrossDeviceBuffer.put: key='%s', type='%s', source='%s', value=%s",
                key,
                data_type,
                source_target,
                entry.masked_value,
            )
        return entry

    def get(
        self,
        key: str,
        consume: bool = False,
        allow_expired: bool = False,
        scrub_os_clipboard: bool = True,
    ) -> Any | None:
        """Retrieve a value by key. Optionally marks it consumed and scrubs OS clipboard."""
        with self._lock:
            entry = self.get_entry(key, consume=consume, allow_expired=allow_expired)
            if entry is not None and consume and scrub_os_clipboard:
                if entry.data_type in ("otp_code", "secret", "password"):
                    self.scrub_desktop_clipboard()
            return entry.value if entry is not None else None

    def get_entry(
        self,
        key: str,
        consume: bool = False,
        allow_expired: bool = False,
    ) -> BufferEntry | None:
        """Retrieve the full BufferEntry by key."""
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None

            if entry.is_expired and not allow_expired:
                del self._store[key]
                return None

            if consume:
                entry.consumed = True

            return entry

    def has(self, key: str, include_consumed: bool = False) -> bool:
        """Check if an active key exists in the buffer."""
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return False
            if entry.is_expired:
                del self._store[key]
                return False
            if entry.consumed and not include_consumed:
                return False
            return True

    def consume(self, key: str) -> Any | None:
        """Consume and return a value."""
        return self.get(key, consume=True)

    def delete(self, key: str) -> bool:
        """Delete an entry from the buffer."""
        with self._lock:
            if key in self._store:
                del self._store[key]
                return True
            return False

    def clear(self) -> None:
        """Clear all entries."""
        with self._lock:
            self._store.clear()

    def cleanup_expired(self) -> int:
        """Prune all expired entries."""
        with self._lock:
            now = time.time()
            expired_keys = [
                k for k, v in self._store.items()
                if v.ttl_seconds > 0 and (now - v.timestamp) > v.ttl_seconds
            ]
            for k in expired_keys:
                del self._store[k]
            return len(expired_keys)

    def list_keys(self, include_expired: bool = False) -> List[str]:
        """List active keys in buffer."""
        with self._lock:
            if not include_expired:
                self.cleanup_expired()
            return list(self._store.keys())

    # --- Heuristic OTP / Code Extraction ---

    @staticmethod
    def extract_otp(text: str) -> Optional[str]:
        """
        Extract an authentication/verification OTP code from unstructured text
        (e.g. SMS messages, notification payloads, or screen OCR).

        Applies contextual anchors and negative filters to prevent false positives:
        - Filters out time formats (e.g. 11:12).
        - Filters out calendar years (e.g. 2024, 2025, 2026).
        - Filters out currency values and percentages.
        - Prioritizes proximity to anchor words ('code', 'otp', 'mã', 'xác thực', 'pin').
        """
        if not text:
            return None

        clean_text = text.strip()

        # Step 1: Pre-sanitize negative patterns by replacing them with whitespace
        # Time: HH:MM or HH:MM:SS
        sanitized = re.sub(r"\b\d{1,2}:\d{2}(:\d{2})?\b", " ", clean_text)
        # Currency: $100, 100k, 100$, 50%
        sanitized = re.sub(r"[$€£¥₫]\s*\d+|\d+\s*[$€£¥₫%kK]", " ", sanitized)
        # Years: 1990-2035
        sanitized = re.sub(r"\b(19\d\d|20[0-3]\d)\b", " ", sanitized)

        # Context Anchor keywords (Vietnamese & English)
        anchor_pattern = re.compile(
            r"(?:mã\s*(?:xác\s*thực|otp|bảo\s*mật|pin)?|code|otp|passcode|pin|verification\s*code|security\s*code)",
            re.IGNORECASE,
        )

        # Step 2: High-confidence search around anchor words
        # Look for 4 to 8 digit/alphanumeric code within 30 characters after an anchor word
        anchored_search = re.findall(
            r"(?:mã(?:\s*xác\s*thực|\s*otp|\s*pin)?|code|otp|verification|pin)[\s:]*([A-Za-z0-9]{4,8})\b",
            sanitized,
            re.IGNORECASE,
        )
        if anchored_search:
            for candidate in anchored_search:
                # If candidate is numeric (most common) or mixed alphanumeric
                if candidate.isdigit() and len(candidate) in (4, 5, 6, 7, 8):
                    return candidate
                # If alphanumeric, ensure it contains at least one digit
                if any(c.isdigit() for c in candidate) and len(candidate) in (4, 5, 6, 7, 8):
                    return candidate

        # Step 3: General fallback search for standalone 4-8 digit numbers
        # Pick the most prominent candidate
        digits = re.findall(r"\b\d{4,8}\b", sanitized)
        if digits:
            # Prefer 6-digit codes (standard TOTP/SMS), then 4-digit, then others
            six_digits = [d for d in digits if len(d) == 6]
            if six_digits:
                return six_digits[0]
            four_digits = [d for d in digits if len(d) == 4]
            if four_digits:
                return four_digits[0]
            return digits[0]

        return None

    # --- Desktop Clipboard Integration with Lock Retry ---

    @staticmethod
    def get_desktop_clipboard(max_retries: int = 5, retry_delay_ms: float = 20.0) -> Optional[str]:
        """
        Safely read Unicode text from Windows host clipboard with retry-backoff
        protecting against temporary locks by other applications.
        """
        if not IS_WINDOWS:
            return None

        for attempt in range(max_retries):
            if user32.OpenClipboard(None):
                try:
                    h_data = user32.GetClipboardData(CF_UNICODETEXT)
                    if not h_data:
                        return None
                    p_data = kernel32.GlobalLock(h_data)
                    if not p_data:
                        return None
                    try:
                        text = ctypes.wstring_at(p_data)
                        return text
                    finally:
                        kernel32.GlobalUnlock(h_data)
                finally:
                    user32.CloseClipboard()
            time.sleep(retry_delay_ms / 1000.0)

        logger.warning("CrossDeviceBuffer: Failed to open Windows clipboard after %d retries", max_retries)
        return None

    @staticmethod
    def set_desktop_clipboard(text: str, max_retries: int = 5, retry_delay_ms: float = 20.0) -> bool:
        """
        Safely write Unicode text to Windows host clipboard with retry-backoff.
        """
        if not IS_WINDOWS:
            return False

        text_bytes = (text + "\0").encode("utf-16le")
        buffer_size = len(text_bytes)

        for attempt in range(max_retries):
            if user32.OpenClipboard(None):
                try:
                    user32.EmptyClipboard()
                    h_glob = kernel32.GlobalAlloc(GMEM_MOVEABLE, buffer_size)
                    if not h_glob:
                        return False
                    p_glob = kernel32.GlobalLock(h_glob)
                    if not p_glob:
                        kernel32.GlobalFree(h_glob)
                        return False
                    try:
                        ctypes.memmove(p_glob, text_bytes, buffer_size)
                    finally:
                        kernel32.GlobalUnlock(h_glob)

                    if user32.SetClipboardData(CF_UNICODETEXT, h_glob):
                        return True
                    else:
                        kernel32.GlobalFree(h_glob)
                        return False
                finally:
                    user32.CloseClipboard()
            time.sleep(retry_delay_ms / 1000.0)

        logger.warning("CrossDeviceBuffer: Failed to write to Windows clipboard after %d retries", max_retries)
        return False

    @staticmethod
    def scrub_desktop_clipboard(max_retries: int = 5, retry_delay_ms: float = 20.0) -> bool:
        """
        Immediately scrubs (empties) the Windows OS clipboard to prevent sensitive
        OTP / secret leakage post-paste (Argon Guardrail 3.6).
        """
        if not IS_WINDOWS:
            return False

        for attempt in range(max_retries):
            if user32.OpenClipboard(None):
                try:
                    user32.EmptyClipboard()
                    logger.info("CrossDeviceBuffer: Windows OS clipboard successfully scrubbed.")
                    return True
                finally:
                    user32.CloseClipboard()
            time.sleep(retry_delay_ms / 1000.0)

        logger.warning("CrossDeviceBuffer: Failed to scrub Windows clipboard after %d retries", max_retries)
        return False
