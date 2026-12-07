#!/usr/bin/env python3
"""TikTok Live -> YUNA Transport chat bridge.

Connects to a public TikTok Live stream via ``TikTokLiveClient`` and forwards
``CommentEvent`` and ``GiftEvent`` payloads to YUNA Transport's
``POST /api/stream/chat/ingest`` endpoint using a proxy-bypassed HTTP opener
so local loopback calls are never hijacked by Windows system proxies.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import signal
import sys
import time
import urllib.error
import urllib.request
from typing import Any

from TikTokLive import TikTokLiveClient
from TikTokLive.events import CommentEvent, ConnectEvent, DisconnectEvent, GiftEvent

USERNAME_RE = re.compile(r"^[A-Za-z0-9_.]{1,48}$")


def normalize_username(raw: str) -> str:
    cleaned = raw.strip().lstrip("@")
    if not cleaned or not USERNAME_RE.match(cleaned):
        raise ValueError(
            "Invalid TikTok username. Expected 1-48 chars of letters, digits, '_' or '.'."
        )
    return cleaned


def build_no_proxy_opener() -> urllib.request.OpenerDirector:
    """Create a urllib opener that strictly ignores Windows/environment HTTP proxies."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def extract_user_identity(event: Any) -> tuple[str, str]:
    user_obj = getattr(event, "user", None)
    unique_id = (
        getattr(user_obj, "unique_id", None)
        or getattr(user_obj, "username", None)
        or getattr(user_obj, "display_id", None)
        or "viewer"
    )
    nickname = (
        getattr(user_obj, "nick_name", None)
        or getattr(user_obj, "nickname", None)
        or unique_id
    )
    return str(unique_id).strip() or "viewer", str(nickname).strip() or str(unique_id)


def extract_event_id(event: Any, prefix: str) -> str:
    common = getattr(event, "common", None)
    msg_id = getattr(common, "msg_id", None) or getattr(event, "msg_id", None)
    if msg_id:
        return f"tt-{prefix}-{msg_id}"
    return f"tt-{prefix}-{int(time.time() * 1000)}"


def format_gift_text(event: Any) -> tuple[str, bool]:
    """Return ``(formatted_text, should_emit)`` for a TikTok GiftEvent."""
    gift_obj = getattr(event, "gift", None)
    streakable = bool(getattr(gift_obj, "streakable", False))
    streaking = bool(getattr(event, "streaking", False))
    if streakable and streaking:
        return "", False

    gift_name = (
        getattr(gift_obj, "name", None)
        or getattr(gift_obj, "gift_name", None)
        or "Gift"
    )
    repeat_count = (
        getattr(event, "repeat_count", None)
        or getattr(event, "combo_count", None)
        or 1
    )
    try:
        count_int = max(1, int(repeat_count))
    except (TypeError, ValueError):
        count_int = 1
    return f"tặng {gift_name} x{count_int}", True


def post_chat_event(
    opener: urllib.request.OpenerDirector,
    ingest_url: str,
    payload: dict[str, Any],
    token: str | None = None,
    timeout_secs: float = 5.0,
) -> int:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
    }
    if token and token.strip():
        headers["Authorization"] = f"Bearer {token.strip()}"

    req = urllib.request.Request(
        ingest_url,
        data=data,
        headers=headers,
        method="POST",
    )
    with opener.open(req, timeout=timeout_secs) as resp:
        resp.read()
        return int(getattr(resp, "status", 200))


def log_info(msg: str) -> None:
    print(f"[tiktok-bridge] {msg}", file=sys.stderr, flush=True)


async def run_bridge(
    username: str,
    transport_base: str,
    token: str | None,
    reconnect_delay: float = 5.0,
    max_reconnect_delay: float = 30.0,
) -> int:
    ingest_url = f"{transport_base.rstrip('/')}/api/stream/chat/ingest"
    opener = build_no_proxy_opener()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()

    def _request_stop(signum: int, _frame: Any) -> None:
        log_info(f"Received signal {signum}; shutting down cleanly.")
        loop.call_soon_threadsafe(stop_event.set)

    for sig in (signal.SIGINT, getattr(signal, "SIGTERM", None)):
        if sig is not None:
            try:
                signal.signal(sig, _request_stop)
            except (ValueError, OSError):
                pass

    delay = max(1.0, reconnect_delay)

    while not stop_event.is_set():
        client = TikTokLiveClient(unique_id=username)

        async def _forward(payload: dict[str, Any]) -> None:
            try:
                status = await asyncio.to_thread(
                    post_chat_event, opener, ingest_url, payload, token
                )
                if status >= 400:
                    log_info(f"Ingest HTTP {status} for {payload['kind']} from @{payload['user']}")
            except urllib.error.HTTPError as exc:
                log_info(f"Ingest HTTP error {exc.code} for @{payload['user']}: {exc.reason}")
            except Exception as exc:  # noqa: BLE001
                log_info(f"Ingest transient failure for @{payload['user']}: {exc}")

        @client.on(ConnectEvent)
        async def on_connect(_event: ConnectEvent) -> None:
            nonlocal delay
            delay = max(1.0, reconnect_delay)
            log_info(f"Connected to TikTok Live @{username} -> {ingest_url}")

        @client.on(DisconnectEvent)
        async def on_disconnect(_event: DisconnectEvent) -> None:
            log_info(f"Disconnected from TikTok Live @{username}")

        @client.on(CommentEvent)
        async def on_comment(event: CommentEvent) -> None:
            text = str(getattr(event, "comment", "") or "").strip()
            if not text:
                return
            user_id, display_name = extract_user_identity(event)
            payload = {
                "id": extract_event_id(event, "comment"),
                "user": user_id,
                "name": display_name,
                "text": text,
                "kind": "comment",
                "source": "tiktok_live",
            }
            await _forward(payload)

        @client.on(GiftEvent)
        async def on_gift(event: GiftEvent) -> None:
            text, should_emit = format_gift_text(event)
            if not should_emit or not text:
                return
            user_id, display_name = extract_user_identity(event)
            payload = {
                "id": extract_event_id(event, "gift"),
                "user": user_id,
                "name": display_name,
                "text": text,
                "kind": "gift",
                "source": "tiktok_live",
            }
            await _forward(payload)

        connect_task: asyncio.Task[Any] | None = None
        stop_wait_task: asyncio.Task[Any] | None = None
        try:
            log_info(f"Connecting to @{username}...")
            connect_task = asyncio.create_task(client.connect())
            stop_wait_task = asyncio.create_task(stop_event.wait())
            done, _pending = await asyncio.wait(
                {connect_task, stop_wait_task},
                return_when=asyncio.FIRST_COMPLETED,
            )
            if stop_wait_task in done:
                try:
                    await client.disconnect()
                except Exception:  # noqa: BLE001
                    pass
                if not connect_task.done():
                    connect_task.cancel()
                    try:
                        await connect_task
                    except (asyncio.CancelledError, Exception):  # noqa: BLE001
                        pass
                break

            # connect_task finished (stream ended or transient error)
            exc = connect_task.exception() if not connect_task.cancelled() else None
            if exc is not None:
                log_info(f"Connection ended with error: {exc}")
            else:
                log_info("TikTok Live stream ended; will attempt reconnect.")
        except asyncio.CancelledError:
            stop_event.set()
            break
        except Exception as exc:  # noqa: BLE001
            log_info(f"Bridge loop transient error: {exc}")
        finally:
            if stop_wait_task is not None and not stop_wait_task.done():
                stop_wait_task.cancel()
            try:
                await client.disconnect()
            except Exception:  # noqa: BLE001
                pass

        if stop_event.is_set():
            break

        log_info(f"Reconnecting to @{username} in {delay:.1f}s...")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass
        delay = min(max_reconnect_delay, delay * 1.5)

    log_info("Bridge stopped cleanly.")
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Forward TikTok Live comments and gifts to YUNA Transport."
    )
    parser.add_argument(
        "--username",
        required=True,
        help="TikTok creator @username (with or without leading '@').",
    )
    parser.add_argument(
        "--transport",
        default="http://127.0.0.1:8012",
        help="YUNA Transport base URL (default: http://127.0.0.1:8012).",
    )
    parser.add_argument(
        "--token",
        default=None,
        help="Optional Bearer token for YUNA Transport authentication.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate imports, CLI arguments, and HTTP opener offline then exit 0.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        username = normalize_username(args.username)
    except ValueError as exc:
        print(f"[tiktok-bridge] error: {exc}", file=sys.stderr)
        return 2

    transport = args.transport.strip().rstrip("/")
    if not (transport.startswith("http://") or transport.startswith("https://")):
        print(
            f"[tiktok-bridge] error: --transport must start with http:// or https:// (got {transport!r})",
            file=sys.stderr,
        )
        return 2

    if args.dry_run:
        _ = build_no_proxy_opener()
        _ = TikTokLiveClient(unique_id=username)
        print(
            json.dumps(
                {
                    "ok": True,
                    "dry_run": True,
                    "username": username,
                    "ingest_url": f"{transport}/api/stream/chat/ingest",
                    "proxy_bypassed": True,
                }
            ),
            flush=True,
        )
        return 0

    try:
        return asyncio.run(run_bridge(username=username, transport_base=transport, token=args.token))
    except KeyboardInterrupt:
        log_info("Interrupted by user; exiting cleanly.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
