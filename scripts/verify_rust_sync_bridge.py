"""Exercise the Android sync relay with FastAPI and a disposable SQLite store."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from fastapi import FastAPI

from core.sync.models import SyncEvent, SyncEventType
from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_rust_chat_contract import TOKEN


def serve_sync():
    import uvicorn

    from server.routes.sync import router

    app = FastAPI()
    app.include_router(router)
    uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


def read(response, status=200):
    assert response.status_code == status, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def verify(client):
    node = {"node_id": "fixture-android", "metadata": {"label": "Thiết bị kiểm thử"}}
    rejected = client.post("/api/sync/register", json=node, headers={"Authorization": ""})
    assert rejected.status_code == 401 and rejected.headers["WWW-Authenticate"] == "Bearer"
    assert read(client.post("/api/sync/register", json=node))["node_id"] == node["node_id"]
    read(client.post("/api/sync/events/push", json=node), status=422)

    event = SyncEvent(
        event_id="fixture-sync-event",
        origin_node_id=node["node_id"],
        event_type=SyncEventType.STATE_CHECKPOINT.value,
        entity_type="state",
        entity_id="fixture",
        logical_sequence=1,
        payload={"label": "Trạng thái kiểm thử"},
    ).to_dict()
    packet = {"node_id": node["node_id"], "events": [event]}
    for _ in range(2):
        assert read(client.post("/api/sync/events/push", json=packet))["acknowledged"] == [event["event_id"]]
    response = read(client.get("/api/sync/events/pull", params={"node_id": "fixture peer", "limit": 20}))
    assert [(item["event_id"], item["payload"]) for item in response["events"]] == [
        (event["event_id"], event["payload"]),
    ]
    acknowledgement = {"node_id": "fixture peer", "event_ids": [event["event_id"]]}
    assert read(client.post("/api/sync/events/ack", json=acknowledgement))["acknowledged_count"] == 1

    invalid = {**event, "event_id": "fixture-invalid-hash", "payload_hash": "fixture-invalid"}
    result = read(client.post("/api/sync/events/push", json={**packet, "events": [invalid]}))
    assert not result["acknowledged"] and len(result["conflicts"]) == 1
    [conflict] = read(client.get("/api/sync/conflicts"))["conflicts"]
    resolution = {"resolution": "MERGED_MANUAL"}
    assert client.post("/api/sync/conflicts/invalid%20id/resolve", json=resolution).status_code == 400
    path = f'/api/sync/conflicts/{conflict["conflict_id"]}/resolve'
    assert read(client.post(path, json=resolution))["conflict_id"] == conflict["conflict_id"]
    assert read(client.get("/api/sync/conflicts"))["conflicts"] == []
    assert len(read(client.get("/api/sync/conflicts?status=RESOLVED"))["conflicts"]) == 1
    assert read(client.get("/api/sync/status"))["total_local_events"] == 1
    assert client.post("/api/sync/unlisted", json={}).status_code == 404
    assert client.post("/api/sync/events/push", content=b"x" * (8 * 1024 * 1024 + 1)).status_code == 413


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    args = parser.parse_args()
    worker = python_worker("scripts.verify_rust_sync_bridge", "serve_sync")
    bridge = [str(args.rust_binary.resolve(strict=True))]
    with TemporaryDirectory() as directory:
        upstream_options = {"AURA_DATA_DIR": directory, "AURA_SERVER_AUTH_TOKEN": TOKEN}
        auth = {"Authorization": f"Bearer {TOKEN}"}
        with server(worker, overrides=upstream_options, log_on_failure=True) as upstream:
            with server(bridge, upstream_port=upstream) as port:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=auth, trust_env=False) as client:
                    assert client.post("/api/sync/register", json={"node_id": "fixture"}).status_code == 404
            options = {"YUNA_TRANSPORT_ANDROID_READS": "1", "YUNA_TRANSPORT_ANDROID_SYNC_WRITES": "1"}
            with server(bridge, upstream_port=upstream, overrides=options, log_on_failure=True) as port:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=auth, trust_env=False) as client:
                    verify(client)
    print(json.dumps({"registration": "pass", "push_pull_ack": "pass", "conflict_resolution": "pass"}))


if __name__ == "__main__":
    main()
