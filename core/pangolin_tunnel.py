"""
Pangolin Zero-Trust Tunnel Supervisor for YUNA.

Architecture (fosrl/pangolin):
1. Runs as a supervised site connector routing exclusively port 8000 (YUNA backend).
2. Explicitly forbids exposing loopback ports 498x (Argon accounts) and 4988 (Argon dashboard).
3. Distinguishes Pangolin control plane availability from YUNA host PC availability.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

logger = logging.getLogger("yuna.pangolin")


class TunnelStatus(str, Enum):
    DISCONNECTED = "DISCONNECTED"
    TUNNEL_CONNECTED_PC_OFFLINE = "TUNNEL_CONNECTED_PC_OFFLINE"
    HEALTHY_PC_ONLINE = "HEALTHY_PC_ONLINE"
    CONFIG_ERROR = "CONFIG_ERROR"


@dataclass
class ScopedResourceConfig:
    resource_id: str
    target_host: str = "127.0.0.1"
    target_port: int = 8000
    allowed_subnets: List[str] = field(default_factory=lambda: ["127.0.0.1/32"])
    forbidden_ports: List[int] = field(default_factory=lambda: [4980, 4981, 4982, 4983, 4984, 4988])
    require_bearer_auth: bool = True
    assigned_domain: Optional[str] = None


class PangolinTunnelManager:
    """
    Manages and verifies the Pangolin Zero-Trust Site Connector for YUNA.
    """

    def __init__(
        self,
        config: Optional[ScopedResourceConfig] = None,
        probe_timeout_s: float = 2.5,
    ):
        self.config = config or ScopedResourceConfig(resource_id="yuna-core-api")
        self.probe_timeout_s = probe_timeout_s

    def validate_security_invariants(self) -> bool:
        """
        Invariants:
        1. Target port must only be YUNA backend (8000).
        2. Forbidden ports (Argon dashboard 4988, account bridges 498x) must not be published.
        """
        if self.config.target_port in self.config.forbidden_ports:
            raise ValueError(
                f"Security Violation: Target port {self.config.target_port} is reserved for Argon internal loopback."
            )
        if self.config.target_port != 8000:
            logger.warning(f"Target port is {self.config.target_port}, standard YUNA backend is 8000.")
        return True

    def generate_site_connector_manifest(self) -> Dict[str, Any]:
        """Generate the scoped Pangolin resource definition."""
        self.validate_security_invariants()
        return {
            "version": "1",
            "resource": {
                "id": self.config.resource_id,
                "protocol": "http",
                "upstream": f"{self.config.target_host}:{self.config.target_port}",
                "auth": {
                    "type": "bearer",
                    "required": self.config.require_bearer_auth,
                },
                "security": {
                    "isolate_from_lan": True,
                    "forbidden_ports": self.config.forbidden_ports,
                },
            },
        }

    def probe_remote_endpoint(
        self,
        tunnel_url: str,
        bearer_token: Optional[str] = None,
    ) -> TunnelStatus:
        """
        Probe remote YUNA instance over Pangolin tunnel.
        Distinguishes tunnel broker presence from host PC shutdown.
        """
        endpoint = f"{tunnel_url.rstrip('/')}/api/device/capabilities"
        headers = {}
        if bearer_token:
            headers["Authorization"] = f"Bearer {bearer_token}"

        req = urllib.request.Request(endpoint, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.probe_timeout_s) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    if data.get("status") == "ok" and data.get("capability_flags", {}).get("agy_pc"):
                        return TunnelStatus.HEALTHY_PC_ONLINE
                return TunnelStatus.TUNNEL_CONNECTED_PC_OFFLINE
        except urllib.error.HTTPError as e:
            # If 502/503/504 from Pangolin gateway, tunnel is connected but PC is turned off
            if e.code in (502, 503, 504):
                return TunnelStatus.TUNNEL_CONNECTED_PC_OFFLINE
            return TunnelStatus.DISCONNECTED
        except (urllib.error.URLError, TimeoutError, OSError):
            return TunnelStatus.DISCONNECTED
