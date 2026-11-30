"""Check wheel imports and the existing streaming, temporal, and sync contracts."""

import hashlib
import importlib
import importlib.machinery
import importlib.util
import json
import os
import sysconfig
from datetime import datetime
from pathlib import Path

import pytest

from brain import streaming
from core import observations, temporal
from core.sync import invocation_ledger, models


MODULES = ("streaming_rs", "temporal_rs", "sync_rs")


def test_runtime_selects_the_expected_backend():
    mode = os.environ.get("YUNA_NATIVE_MODE")
    if mode is None:
        pytest.skip("set YUNA_NATIVE_MODE to verify the selected backend")
    assert mode in {"native", "fallback"}
    if mode == "fallback":
        assert all(importlib.util.find_spec(name) is None for name in MODULES)
        assert streaming.SentenceAggregator is streaming.PurePythonSentenceAggregator
        assert temporal._rust_temporal is None
        assert observations._rust_sync is None
        assert not hasattr(models, "_rust_canonical_json")
        assert not hasattr(invocation_ledger, "_rust_canonical_request_hash")
        return

    site_packages = Path(sysconfig.get_path("platlib")).resolve()
    for name in MODULES:
        binary = importlib.import_module(f"{name}._native")
        path = Path(binary.__file__).resolve()
        assert path.is_relative_to(site_packages)
        assert any(path.name.endswith(suffix) for suffix in importlib.machinery.EXTENSION_SUFFIXES)

    import streaming_rs
    import sync_rs
    import temporal_rs

    assert streaming.SentenceAggregator is streaming_rs.SentenceAggregator
    assert temporal._rust_temporal is temporal_rs
    assert observations._rust_sync is sync_rs
    assert models._rust_canonical_json is sync_rs.canonical_json
    assert models._rust_compute_payload_hash is sync_rs.compute_payload_hash
    assert invocation_ledger._rust_canonical_request_hash is sync_rs.canonical_request_hash


@pytest.mark.parametrize("min_chars", [-1, 0, 20])
@pytest.mark.parametrize(
    "text",
    [
        "Chào anh! Tớ đang dùng bản 2.5. Ổn chứ? Hẹn gặp lại 👋",
        "Dr.\u2003Smith đã tới! A?! Có ٥. A followed by ٣? ٤ đang chờ.",
        "Line one.\x1cLine two! \u00a0Phần tiếp theo",
        "First.\n```python\nprint('A. B!')\n```\nDone? Yes.",
        "Stay here. ``` unclosed. Keep holding.",
    ],
)
def test_streaming_parity_at_each_fragment(text, min_chars):
    for chunk_size in (1, 2, 3, 7, len(text)):
        active = streaming.SentenceAggregator(min_chars)
        reference = streaming.PurePythonSentenceAggregator(min_chars)
        for offset in range(0, len(text), chunk_size):
            fragment = text[offset : offset + chunk_size]
            assert active.feed(fragment) == reference.feed(fragment)
            assert active.pending == reference.pending
            assert repr(active) == repr(reference)
        assert active.flush() == reference.flush()
        assert active.pending == reference.pending == ""


@pytest.mark.parametrize(
    "value",
    ["0000-01-01", "1900-02-29", "2026-02-31", "2026-04-31", "2026-11-30T14:32:05 garbage"],
)
def test_invalid_timestamp_stays_invalid(value):
    assert temporal.parse_timestamp(value) is None
    if temporal._rust_temporal is not None:
        assert temporal._rust_temporal.parse_timestamp_parts(value) is None


def test_valid_and_legacy_timestamps():
    assert temporal.parse_timestamp("2000-02-29T12:30:59") == datetime(2000, 2, 29, 12, 30, 59)
    assert temporal.parse_timestamp("2026-1-2 4:05:06") == datetime(2026, 1, 2, 4, 5, 6)
    assert temporal.canonical_timezone_name("\x1cutc\u2003") == "UTC"
    assert temporal.canonical_timezone_name(" Asia/Ho_Chi_Minh ") == "Asia/Ho_Chi_Minh"


@pytest.mark.parametrize(
    "payload",
    [
        {"z": None, "b": True, "a": {"2": ["👋", False, -7], "10": {"tiếng Việt": "\b\n"}}},
        {"tiny": 1e-7, "huge": 1e20, "negative_zero": -0.0, "float": 5.0},
        {"big": 2**100, "small": -(2**100), "tuple": (1, 2), "bytes": b"data"},
        {2: "two", 10: "ten"},
        {"nan": float("nan"), "inf": float("inf"), "minus": float("-inf")},
        {"$int": "42", "$num": {"$tuple": [1, 2]}},
    ],
)
def test_sync_hashes_match_python_bytes(payload):
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    request = json.dumps(
        {"tool": "ví dụ 👋", "arguments": payload}, sort_keys=True, ensure_ascii=False, default=str
    )
    observation = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    payload_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    request_hash = hashlib.sha256(request.encode("utf-8")).hexdigest()
    observation_hash = hashlib.sha256(observation.encode("utf-8")).hexdigest()

    assert models.canonical_json(payload).encode("utf-8") == canonical.encode("utf-8")
    assert models.compute_payload_hash(payload) == payload_hash
    assert invocation_ledger.canonical_request_hash("ví dụ 👋", payload) == request_hash
    assert observations.hash_payload(payload) == "sha256:" + observation_hash

    if importlib.util.find_spec("sync_rs") is not None:
        import sync_rs

        # Call the wheel directly so a caught binding error can't mask mismatches.
        assert sync_rs.canonical_json(payload) == canonical
        assert sync_rs.compute_payload_hash(payload) == payload_hash
        assert sync_rs.canonical_request_hash("ví dụ 👋", payload) == request_hash
        assert sync_rs.compute_payload_hash(payload, ensure_ascii=True) == observation_hash


def test_sync_rejects_a_cyclic_payload():
    data = {}
    data["cycle"] = data
    with pytest.raises(ValueError, match="Circular reference detected"):
        models.canonical_json(data)


@pytest.mark.parametrize(
    ("payload", "canonical", "digest"),
    [
        (
            {"b": 2, "a": 1, "nested": {"y": [3, 2, 1], "x": "hello"}},
            '{"a":1,"b":2,"nested":{"x":"hello","y":[3,2,1]}}',
            "5ce1b3e87330e9d0cf8d5da65008aa26de28c0e75d645eb252f21f327c00bae3",
        ),
        (
            {"package": "com.android.settings", "action": "app_open"},
            '{"action":"app_open","package":"com.android.settings"}',
            "19658421d81bc7cd3f3db907844edff936b2f045020789b554fe81b0b2f75410",
        ),
    ],
)
def test_sync_matches_android_canonical_json_fixtures(payload, canonical, digest):
    # android/app/src/test/java/com/aura/companion/sync/CanonicalJsonTest.kt
    assert models.canonical_json(payload) == canonical
    assert models.compute_payload_hash(payload) == digest
