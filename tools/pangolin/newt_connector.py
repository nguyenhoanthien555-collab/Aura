"""
Pangolin / Newt compatibility connector for YUNA.
Per c:\\Users\\Hoan Thien\\Downloads\\YUNA_ARGON_AGY_PANGOLIN_UNIFIED_PLAN.md:
Newt is phased out in favor of Pangolin CLI / site connector architecture.
This module provides a backward-compatibility layer delegating to core.pangolin_tunnel.
"""

from core.pangolin_tunnel import (
    PangolinTunnelManager,
    ScopedResourceConfig,
    TunnelStatus,
)

__all__ = [
    "PangolinTunnelManager",
    "ScopedResourceConfig",
    "TunnelStatus",
    "NewtConnector",
]


class NewtConnector(PangolinTunnelManager):
    """
    Compatibility alias for legacy Newt references mapping to PangolinTunnelManager.
    """
    pass
