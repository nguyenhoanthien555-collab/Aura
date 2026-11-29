"""
Unit tests for ManagedAntigravityProvider (brain/providers/managed_antigravity.py).
"""

import io
import json
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from brain.providers.errors import ProviderUnavailableError
from brain.providers.managed_antigravity import ManagedAntigravityProvider


def test_managed_antigravity_generate_success():
    provider = ManagedAntigravityProvider(
        gateway_url="http://127.0.0.1:8787",
        bearer_token="test-token",
    )

    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.read.return_value = json.dumps({
        "status": "COMPLETED",
        "output": "Xin chào từ AGY Cloud!",
        "source_verified": True,
    }).encode("utf-8")
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_cm):
        res = provider.generate("Chào cậu")
        assert res == "Xin chào từ AGY Cloud!"


def test_managed_antigravity_blocked_raises_unavailable():
    provider = ManagedAntigravityProvider(
        gateway_url="http://127.0.0.1:8787",
        bearer_token="test-token",
    )

    err = urllib.error.HTTPError(
        url="http://127.0.0.1:8787/v1/yuna/agent/interactions",
        code=503,
        msg="Service Unavailable",
        hdrs={},
        fp=io.BytesIO(json.dumps({
            "status": "BLOCKED",
            "reason": "MANAGED_INTERACTIONS_PREVIEW_ACCESS_PENDING",
            "provider_id": "agy_managed_cloud",
        }).encode("utf-8")),
    )
    err.read = MagicMock(return_value=json.dumps({
        "status": "BLOCKED",
        "reason": "MANAGED_INTERACTIONS_PREVIEW_ACCESS_PENDING",
        "provider_id": "agy_managed_cloud",
    }).encode("utf-8"))

    with patch("urllib.request.urlopen", side_effect=err):
        with pytest.raises(ProviderUnavailableError, match="BLOCKED"):
            provider.generate("Chào cậu")


def test_managed_antigravity_continue_interaction_success():
    provider = ManagedAntigravityProvider(
        gateway_url="http://127.0.0.1:8787",
        bearer_token="test-token",
    )

    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.read.return_value = json.dumps({
        "status": "COMPLETED",
        "output": "Tiếp tục đoạn hội thoại!",
        "interaction_id": "inter_abc",
        "source_verified": True,
    }).encode("utf-8")
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_cm):
        res = provider.continue_interaction("inter_abc", "Tiếp tục nhé")
        assert res == "Tiếp tục đoạn hội thoại!"

