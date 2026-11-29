"""
Unit tests for Pangolin Zero-Trust Tunnel Supervisor (core/pangolin_tunnel.py).
"""

import io
import json
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from core.pangolin_tunnel import (
    PangolinTunnelManager,
    ScopedResourceConfig,
    TunnelStatus,
)


def test_validate_security_invariants_rejects_argon_ports():
    config = ScopedResourceConfig(resource_id="bad", target_port=4988)
    mgr = PangolinTunnelManager(config)
    with pytest.raises(ValueError, match="Security Violation"):
        mgr.validate_security_invariants()


def test_generate_site_connector_manifest():
    config = ScopedResourceConfig(resource_id="yuna-core-api", target_port=8000)
    mgr = PangolinTunnelManager(config)
    manifest = mgr.generate_site_connector_manifest()

    assert manifest["version"] == "1"
    assert manifest["resource"]["id"] == "yuna-core-api"
    assert manifest["resource"]["upstream"] == "127.0.0.1:8000"
    assert manifest["resource"]["security"]["isolate_from_lan"] is True
    assert 4988 in manifest["resource"]["security"]["forbidden_ports"]


def test_probe_endpoint_healthy_pc_online():
    mgr = PangolinTunnelManager()
    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_resp.read.return_value = json.dumps({
        "status": "ok",
        "host_instance_id": "pc-001",
        "capability_flags": {"agy_pc": True},
    }).encode("utf-8")
    mock_cm = MagicMock()
    mock_cm.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_cm):
        status = mgr.probe_remote_endpoint("https://yuna-tunnel.example.invalid", "token-123")
        assert status == TunnelStatus.HEALTHY_PC_ONLINE


def test_probe_endpoint_pc_shutdown_returns_tunnel_connected_pc_offline():
    mgr = PangolinTunnelManager()
    err = urllib.error.HTTPError(
        url="https://yuna-tunnel.example.invalid/api/device/capabilities",
        code=502,
        msg="Bad Gateway - Host Offline",
        hdrs={},
        fp=io.BytesIO(b"Host PC unreachable"),
    )

    with patch("urllib.request.urlopen", side_effect=err):
        status = mgr.probe_remote_endpoint("https://yuna-tunnel.example.invalid", "token-123")
        assert status == TunnelStatus.TUNNEL_CONNECTED_PC_OFFLINE


def test_probe_endpoint_tunnel_down_returns_disconnected():
    mgr = PangolinTunnelManager()
    err = urllib.error.URLError("Connection refused")

    with patch("urllib.request.urlopen", side_effect=err):
        status = mgr.probe_remote_endpoint("https://yuna-tunnel.example.invalid", "token-123")
        assert status == TunnelStatus.DISCONNECTED


def test_newt_connector_compatibility():
    from tools.pangolin.newt_connector import NewtConnector
    connector = NewtConnector()
    manifest = connector.generate_site_connector_manifest()
    assert manifest["resource"]["upstream"] == "127.0.0.1:8000"
    assert issubclass(NewtConnector, PangolinTunnelManager)

