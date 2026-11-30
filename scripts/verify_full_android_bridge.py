"""Exercise every Android route on one all-enabled Rust listener."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_android_route_inventory import android_http_operations
from scripts.record_rust_chat_contract import TOKEN


FIXTURE_CHAT = "Xin chào Yuna"
HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def serve_fastapi():
    import uvicorn

    from server.main import app

    lifespan = "on" if os.environ.get("YUNA_REHEARSE_FASTAPI") == "1" else "off"
    uvicorn.run(app, host="127.0.0.1", port=0, lifespan=lifespan, access_log=False)


def check_access(method, path, direct, relay):
    path = path.replace("{}", "1")
    if method == "POST" and path == "/api/screen/upload":
        # Let FastAPI reach its authentication dependency for the multipart route.
        arguments = {"files": {"screenshot": ("fixture.txt", b"", "text/plain")}}
    else:
        arguments = {}
    origin = direct.request(method, path, **arguments)
    bridged = relay.request(method, path, **arguments)
    assert origin.status_code == bridged.status_code == 401, (method, path, origin.status_code, bridged.status_code)
    assert origin.content == bridged.content, (method, path)
    assert origin.headers["WWW-Authenticate"] == bridged.headers["WWW-Authenticate"] == "Bearer"


def verify_live_runtime(direct, relay, expected_provider):
    ready = relay.get("/api/ready")
    assert ready.status_code == 200 and ready.json()["ready"], ready.status_code
    assert ready.json()["llm_provider"] == expected_provider
    assert relay.get("/api/health", headers=HEADERS).json()["status"] == "healthy"
    for path in (
        "/api/settings",
        "/api/memory/overview",
        "/api/memory/episodes",
        "/api/sync/conflicts",
    ):
        origin = direct.get(path, headers=HEADERS)
        bridged = relay.get(path, headers=HEADERS)
        assert origin.status_code == bridged.status_code == 200, (path, origin.status_code, bridged.status_code)
        assert origin.content == bridged.content, path
    check_chat(relay, "android-release-rehearsal")


def check_chat(client, session_id):
    response = client.post("/api/chat", headers=HEADERS, json={
        "session_id": session_id, "message": FIXTURE_CHAT,
    })
    assert response.is_success, response.status_code
    result = response.json()
    assert result["reply"].strip() and result["session_id"] == session_id


def verify_rollback(binary, origin_port, bridge_port, direct, options):
    bridge_url = f"http://127.0.0.1:{bridge_port}"
    with httpx.Client(base_url=bridge_url, trust_env=False, timeout=2) as stopped:
        try:
            stopped.get("/api/ready")
        except (httpx.ConnectError, httpx.ConnectTimeout):
            pass
        else:
            raise RuntimeError("The retired Rust listener still accepts requests")

    ready = direct.get("/api/ready")
    assert ready.status_code == 200 and ready.json()["ready"]
    check_chat(direct, "android-release-rehearsal-direct")
    origin = direct.get("/api/settings", headers=HEADERS)
    assert origin.status_code == 200

    restart_options = {**options, "YUNA_TRANSPORT_PORT": str(bridge_port)}
    with server(binary, upstream_port=origin_port, overrides=restart_options, log_on_failure=True) as restarted:
        assert restarted == bridge_port
        with httpx.Client(base_url=bridge_url, trust_env=False) as relay:
            ready = relay.get("/api/ready")
            assert ready.status_code == 200 and ready.json()["ready"]
            check_chat(relay, "android-release-rehearsal-restarted")
            bridged = relay.get("/api/settings", headers=HEADERS)
            assert bridged.status_code == origin.status_code and bridged.content == origin.content


def rehearsal_settings(directory, model_port=None, model_alias=None):
    root = Path(directory)
    config = root / "config.yaml"
    model = {"provider": "mock"}
    if model_port is not None:
        model = {
            "provider": "custom", "custom_base_url": f"http://127.0.0.1:{model_port}/v1",
            "custom_model": model_alias, "custom_prompt_cache": True,
            "fallback_providers": [], "max_output_tokens": 128,
            "temperature": 0, "timeout": 30,
        }
    config.write_text(json.dumps({
        "llm": model,
        "memory": {"profile": False, "recall": False, "companion": False},
        "voice": {"tts": {"enabled": False}, "stt": {"enabled": False}},
        "vision": {"enabled": False},
        "avatar": {"enabled": False},
        "tools": {"enabled": False},
        "plugins": {"enabled": False},
        "proactive": {"enabled": False},
        "server": {"daemon": {"enabled": False}, "screen": {"enabled": False},
                   "companion": {"enabled": False}},
    }), encoding="utf-8")
    environment = {
        "AURA_CONFIG_PATH": str(config), "AURA_LOGS_DIR": str(root / "logs"),
        "AURA_BRAINS_DIR": str(root / "brains"),
        "AURA_SERVER_HOST": "127.0.0.1", "AURA_SERVER_PORT": "0", "PORT": "0",
        "YUNA_REHEARSE_FASTAPI": "1",
    }
    if model_port is not None:
        # BrainRouter adds Gemini as a fallback when that key is present.
        environment.update(CUSTOM_API_KEY="local", CUSTOM_BASE_URL="",
                           GEMINI_API_KEY="", PYTHON_DOTENV_DISABLED="1")
    return environment


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    parser.add_argument("--lifespan", action="store_true", help="Exercise a complete offline FastAPI startup")
    parser.add_argument("--local-model-port", type=int, help="Use an already running loopback model in lifespan mode")
    parser.add_argument("--local-model-alias")
    parser.add_argument("--restart-bridge", action="store_true",
                        help="Verify direct fallback and restart the Rust listener on the original port")
    args = parser.parse_args()
    if args.local_model_port is not None and (
        not args.lifespan or not 1 <= args.local_model_port <= 65535 or not args.local_model_alias
    ):
        parser.error("local model requires a valid port, model alias and --lifespan")
    if args.local_model_alias and args.local_model_port is None:
        parser.error("local model alias requires a port")
    if args.restart_bridge and not args.lifespan:
        parser.error("--restart-bridge requires --lifespan")
    upstream = python_worker("scripts.verify_full_android_bridge", "serve_fastapi")
    binary = [str(args.rust_binary.resolve(strict=True))]
    routes = sorted(android_http_operations())
    options = {
        f"YUNA_TRANSPORT_ANDROID_{name}": "1"
        for name in ("READS", "NOTIFICATIONS", "SYNC_WRITES", "MEMORY_WRITES",
                     "SETTINGS_WRITES", "SCREEN", "DEVICE")
    }
    with TemporaryDirectory() as directory:
        upstream_logs = []
        overrides = {"AURA_DATA_DIR": directory, "AURA_SERVER_AUTH_TOKEN": TOKEN}
        if args.lifespan:
            overrides.update(rehearsal_settings(directory, args.local_model_port, args.local_model_alias))
        with (
            server(upstream, overrides=overrides, log_on_failure=True,
                   collect_log=upstream_logs.append if args.lifespan else None) as origin_port,
            httpx.Client(base_url=f"http://127.0.0.1:{origin_port}", trust_env=False) as direct,
        ):
            with (
                server(binary, upstream_port=origin_port, overrides=options, log_on_failure=True) as bridge_port,
                httpx.Client(base_url=f"http://127.0.0.1:{bridge_port}", trust_env=False) as relay,
                ThreadPoolExecutor(max_workers=2) as pool,
            ):
                results = [pool.submit(check_access, method, path, direct, relay) for method, path in routes]
                for result in results:
                    result.result()
                assert relay.post("/api/device/invoke").status_code == 404
                assert relay.get("/api/memory/export").status_code == 404
                if args.lifespan:
                    verify_live_runtime(direct, relay, "custom" if args.local_model_port else "mock")
            if args.restart_bridge:
                verify_rollback(binary, origin_port, bridge_port, direct, options)
        if args.lifespan:
            assert all(FIXTURE_CHAT not in log and "========== PROMPT ==========" not in log
                       for log in upstream_logs)
    print(json.dumps({"android_routes_matching_auth": len(routes), "unlisted_routes_closed": True,
                      "full_fastapi_startup": args.lifespan, "local_model": args.local_model_port is not None,
                      "bridge_restart_and_direct_fallback": args.restart_bridge}))


if __name__ == "__main__":
    main()
