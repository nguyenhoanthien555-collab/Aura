"""Exercise every Android route on one all-enabled Rust listener."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_android_route_inventory import android_http_operations
from scripts.record_rust_chat_contract import TOKEN


def serve_fastapi():
    import uvicorn

    from server.main import app

    uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    args = parser.parse_args()
    upstream = python_worker("scripts.verify_full_android_bridge", "serve_fastapi")
    binary = [str(args.rust_binary.resolve(strict=True))]
    routes = sorted(android_http_operations())
    options = {
        f"YUNA_TRANSPORT_ANDROID_{name}": "1"
        for name in ("READS", "NOTIFICATIONS", "SYNC_WRITES", "MEMORY_WRITES",
                     "SETTINGS_WRITES", "SCREEN", "DEVICE")
    }
    with TemporaryDirectory() as directory:
        overrides = {"AURA_DATA_DIR": directory, "AURA_SERVER_AUTH_TOKEN": TOKEN}
        with (
            server(upstream, overrides=overrides, log_on_failure=True) as origin_port,
            server(binary, upstream_port=origin_port, overrides=options, log_on_failure=True) as bridge_port,
            httpx.Client(base_url=f"http://127.0.0.1:{origin_port}", trust_env=False) as direct,
            httpx.Client(base_url=f"http://127.0.0.1:{bridge_port}", trust_env=False) as relay,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            results = [pool.submit(check_access, method, path, direct, relay) for method, path in routes]
            for result in results:
                result.result()
            assert relay.post("/api/device/invoke").status_code == 404
            assert relay.get("/api/memory/export").status_code == 404
    print(json.dumps({"android_routes_matching_auth": len(routes), "unlisted_routes_closed": True}))


if __name__ == "__main__":
    main()
