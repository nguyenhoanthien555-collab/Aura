"""LAN discovery lifecycle and security, without opening multicast sockets."""
import asyncio
import socket
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from server.discovery import LanAdvertisement, SERVICE_TYPE, lan_address


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "::", "8.8.8.8", "169.254.1.1"])
def test_non_lan_listener_cannot_be_advertised(host):
    with pytest.raises(ValueError):
        lan_address(host, "192.168.1.10")


def test_override_must_match_specific_listener():
    with pytest.raises(ValueError):
        lan_address("192.168.1.11", "192.168.1.10")
    assert lan_address("0.0.0.0", "192.168.1.10") == "192.168.1.10"


def test_auto_address_filters_loopback_and_public(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args: [
        (None, None, None, None, (ip, 0))
        for ip in ["127.0.0.1", "8.8.8.8", "10.2.3.4"]
    ])
    assert lan_address("0.0.0.0") == "10.2.3.4"


@pytest.fixture
def mdns(monkeypatch):
    async def register(*args, **kwargs):
        task = asyncio.create_task(asyncio.sleep(0))
        return task

    instance = SimpleNamespace(
        async_register_service=AsyncMock(side_effect=register), async_close=AsyncMock(),
    )
    constructor = Mock(return_value=instance)
    info = Mock()
    monkeypatch.setitem(sys.modules, "zeroconf", SimpleNamespace(
        IPVersion=SimpleNamespace(V4Only="ipv4"), ServiceInfo=info,
    ))
    monkeypatch.setitem(sys.modules, "zeroconf.asyncio", SimpleNamespace(AsyncZeroconf=constructor))
    return instance, constructor, info


def config(**kwargs):
    return SimpleNamespace(**(dict(discovery_enabled=True, is_auth_enabled=True,
        host="0.0.0.0", discovery_address="192.168.1.10", port=8123) | kwargs))


@pytest.mark.asyncio
@pytest.mark.parametrize("options", [dict(discovery_enabled=False), dict(is_auth_enabled=False)])
async def test_disabled_or_unauthenticated_never_opens_sockets(mdns, options):
    advert = LanAdvertisement()
    await advert.start(config(**options))
    await advert.close()
    mdns[1].assert_not_called()


@pytest.mark.asyncio
async def test_advertises_actual_port_protocol_and_no_secrets_then_closes(mdns):
    instance, constructor, info = mdns
    advert = LanAdvertisement()
    await advert.start(config(auth_token="NEVER_BROADCAST_THIS"))
    assert info.call_args.args[0] == SERVICE_TYPE
    assert info.call_args.kwargs["port"] == 8123
    assert info.call_args.kwargs["addresses"] == [socket.inet_aton("192.168.1.10")]
    assert info.call_args.kwargs["properties"] == {
        "version": "1", "scheme": "http", "auth": "bearer",
    }
    assert "NEVER_BROADCAST_THIS" not in repr(info.call_args)
    constructor.assert_called_once_with(interfaces=["192.168.1.10"], ip_version="ipv4")
    instance.async_register_service.assert_awaited_once()
    await advert.close()
    await advert.close()
    instance.async_close.assert_awaited_once()


@pytest.mark.asyncio
async def test_registration_failure_is_nonfatal_and_releases_sockets(mdns):
    mdns[0].async_register_service.side_effect = OSError("multicast blocked")
    advert = LanAdvertisement()
    await advert.start(config())
    mdns[0].async_close.assert_awaited_once()
    await advert.close()
    mdns[0].async_close.assert_awaited_once()


@pytest.mark.asyncio
async def test_lifespan_cleans_up_even_when_request_context_raises(monkeypatch):
    from server import main
    advertisement = SimpleNamespace(start=AsyncMock(), close=AsyncMock())
    monkeypatch.setattr(main, "LanAdvertisement", lambda: advertisement)
    monkeypatch.setattr(main, "enforce_auth_policy", lambda: None)
    monkeypatch.setattr(main, "is_initialized", lambda: True)
    monkeypatch.setattr(main, "get_runtime", lambda: SimpleNamespace())
    shutdown = Mock()
    monkeypatch.setattr(main, "shutdown_runtime", shutdown)
    with pytest.raises(RuntimeError):
        async with main.lifespan(main.app):
            raise RuntimeError("test exception")
    advertisement.close.assert_awaited_once()
    shutdown.assert_called_once()


@pytest.mark.asyncio
async def test_same_address_keeps_existing_sockets(mdns):
    advert = LanAdvertisement()
    try:
        await advert.start(config())
        await advert.refresh(config())
        mdns[1].assert_called_once()
        mdns[0].async_close.assert_not_awaited()
    finally:
        await advert.close()


@pytest.mark.asyncio
async def test_dhcp_change_withdraws_old_service_and_advertises_new_address(mdns, monkeypatch):
    from server import discovery
    current = ["192.168.1.10"]
    monkeypatch.setattr(discovery, "lan_address", lambda *args: current[0])
    advert = LanAdvertisement()
    try:
        await advert.start(config(discovery_address=""))
        current[0] = "192.168.1.20"
        await advert.refresh(config(discovery_address=""))
        assert mdns[1].call_count == 2
        mdns[0].async_close.assert_awaited_once()
        assert mdns[2].call_args.kwargs["addresses"] == [socket.inet_aton(current[0])]
    finally:
        await advert.close()
    assert mdns[0].async_close.await_count == 2


@pytest.mark.asyncio
async def test_loss_of_lan_withdraws_and_return_of_lan_recovers(mdns, monkeypatch):
    from server import discovery
    advert = LanAdvertisement()
    original = discovery.lan_address
    try:
        await advert.start(config())
        def offline(*args):
            raise OSError("no Wi-Fi")
        monkeypatch.setattr(discovery, "lan_address", offline)
        await advert.refresh(config())
        mdns[0].async_close.assert_awaited_once()
        monkeypatch.setattr(discovery, "lan_address", original)
        await advert.refresh(config())
        assert mdns[1].call_count == 2
    finally:
        await advert.close()


@pytest.mark.asyncio
async def test_background_monitor_recovers_failed_start_and_is_cancelled_on_close(mdns):
    recovered = asyncio.Event()
    calls = []
    async def registration(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("network not ready at startup")
        recovered.set()
        return asyncio.create_task(asyncio.sleep(0))
    mdns[0].async_register_service.side_effect = registration
    advert = LanAdvertisement()
    advert._refresh_seconds = 0.01
    try:
        await advert.start(config())
        monitor = advert._monitor_task
        await asyncio.wait_for(recovered.wait(), timeout=2)
    finally:
        await advert.close()
    assert len(calls) >= 2
    assert monitor.done()
    assert advert._zeroconf is None


@pytest.mark.asyncio
async def test_disabling_auth_withdraws_existing_advertisement(mdns):
    advert = LanAdvertisement()
    try:
        await advert.start(config())
        await advert.refresh(config(is_auth_enabled=False))
        mdns[0].async_close.assert_awaited_once()
        assert mdns[1].call_count == 1
    finally:
        await advert.close()
