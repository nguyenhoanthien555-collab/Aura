"""Optional DNS-SD advertisement for the Android LAN connection picker."""

import asyncio
from contextlib import suppress
import ipaddress
import socket

from core.logger import logger

SERVICE_TYPE = "_aura-core._tcp.local."


def lan_address(host: str, override: str = "") -> str:
    """Advertise only a reachable RFC1918 IPv4 on the listener's interface."""
    private_ranges = tuple(ipaddress.ip_network(cidr) for cidr in (
        "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
    ))
    candidates = [override or host]
    if host == "0.0.0.0" and not override:
        candidates = [row[4][0] for row in socket.getaddrinfo(
            socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM,
        )]
    for candidate in candidates:
        address = ipaddress.ip_address(candidate)
        if any(address in network for network in private_ranges):
            if host not in ("0.0.0.0", str(address)):
                raise ValueError("Discovery address does not match the server bind address")
            return str(address)
    raise ValueError("Discovery requires a LAN IPv4 listener and address")


class LanAdvertisement:
    """Own the multicast sockets for exactly one application lifespan.

    A missing optional dependency or unavailable multicast never prevents chat
    startup. Import lazily so cloud deployments need no multicast package.
    """

    def __init__(self):
        self._zeroconf = None
        self._address = None
        self._monitor_task = None
        self._refresh_seconds = 30

    async def start(self, settings):
        if not settings.discovery_enabled:
            return
        if not settings.is_auth_enabled:
            logger.warning("LAN discovery disabled: a bearer token is required")
            return
        if self._monitor_task is not None:
            return
        await self._advertise(settings)
        self._monitor_task = asyncio.create_task(
            self._monitor(settings), name="aura-lan-discovery",
        )

    async def _advertise(self, settings):
        try:
            address = await asyncio.to_thread(lan_address, settings.host, settings.discovery_address)
            from zeroconf import IPVersion, ServiceInfo
            from zeroconf.asyncio import AsyncZeroconf

            info = ServiceInfo(
                SERVICE_TYPE, "Aura Core." + SERVICE_TYPE,
                addresses=[socket.inet_aton(address)], port=settings.port,
                properties={"version": "1", "scheme": "http", "auth": "bearer"},
                server="aura-core-" + address.replace(".", "-") + ".local.",
            )
            self._zeroconf = AsyncZeroconf(interfaces=[address], ip_version=IPVersion.V4Only)
            # Registration returns an announcement task; await both phases.
            announcement = await self._zeroconf.async_register_service(info, allow_name_change=True)
            await announcement
            self._address = address
            logger.info("Aura LAN discovery active on %s:%s", address, settings.port)
        except Exception:
            logger.warning("LAN discovery unavailable; manual connection remains available", exc_info=True)
            await self._close_advertisement()

    async def _monitor(self, settings):
        """Recover after a late Wi-Fi connection or DHCP address change.

        An explicit address remains fixed. Wildcard listeners without an
        override re-resolve the LAN address; no API credential or client URL
        is moved by this server-side advertisement refresh.
        """
        while True:
            await asyncio.sleep(self._refresh_seconds)
            await self.refresh(settings)

    async def refresh(self, settings):
        if not settings.discovery_enabled or not settings.is_auth_enabled:
            await self._close_advertisement()
            return
        try:
            address = await asyncio.to_thread(lan_address, settings.host, settings.discovery_address)
        except (OSError, ValueError):
            # Withdraw a stale service while the host has no LAN address.
            await self._close_advertisement()
            return
        if self._zeroconf is not None and self._address == address:
            return
        await self._close_advertisement()
        await self._advertise(settings)

    async def close(self):
        task, self._monitor_task = self._monitor_task, None
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await self._close_advertisement()

    async def _close_advertisement(self):
        instance, self._zeroconf = self._zeroconf, None
        self._address = None
        if instance is not None:
            try:
                await instance.async_close()
            except Exception:
                logger.warning("Could not close LAN discovery sockets", exc_info=True)
