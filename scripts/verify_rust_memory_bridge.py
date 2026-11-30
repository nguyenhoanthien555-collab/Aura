"""Verify Android memory operations through Rust against disposable FastAPI state."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

import httpx
from fastapi import FastAPI

from scripts.benchmark_rust_chat_transport import python_worker, server
from scripts.record_rust_chat_contract import TOKEN


def serve_memory():
    import uvicorn

    from memory.models import EpisodicMemory
    from memory.sqlite import SessionLocal, init_database, init_graph_tables, init_pipeline_tables
    from server.routes.memory import router

    init_database()
    init_pipeline_tables()
    init_graph_tables()
    with SessionLocal.begin() as session:
        session.add(EpisodicMemory(content="Synthetic episode"))
    app = FastAPI()
    app.include_router(router)
    uvicorn.run(app, host="127.0.0.1", port=0, lifespan="off", access_log=False)


def checked(response, status=200):
    assert response.status_code == status, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def verify(client):
    item = {"key": "fixture_label", "value": "Trà hoa nhài", "category": "fixture"}
    denied = client.post("/api/memory/facts", json=item, headers={"Authorization": ""})
    assert denied.status_code == 401 and denied.headers["WWW-Authenticate"] == "Bearer"
    checked(client.post("/api/memory/facts", json={"key": "", "value": "invalid"}), 422)
    assert checked(client.post("/api/memory/facts", json=item))["fact"]["value"] == item["value"]
    assert checked(client.get("/api/memory/facts", params={"category": "fixture"}))["count"] == 1
    assert checked(client.delete("/api/memory/facts/fixture_label"))["deleted"]
    assert checked(client.get("/api/memory/facts"))["count"] == 0

    names = ("Quán Cà phê ? 100%", "Một dự án")
    for name in names:
        assert checked(client.post("/api/memory/entities", json={"name": name}))["entity"]["name"] == name
    edge = {"source": names[0], "relation": "RELATED_TO", "target": names[1]}
    assert checked(client.post("/api/memory/relations", json=edge))["ok"]
    assert len(checked(client.get("/api/memory/graph"))["relations"]) == 1
    assert checked(client.delete("/api/memory/relations", params=edge))["deleted"]
    path = "/api/memory/entities/" + quote(names[0], safe="")
    deleted = checked(client.delete(path))
    assert deleted["deleted"] and deleted["name"] == names[0]
    assert client.delete("/api/memory/entities/invalid%2Fsegment").status_code == 404
    assert len(checked(client.get("/api/memory/graph"))["entities"]) == 1

    [episode] = checked(client.get("/api/memory/episodes"))["episodes"]
    assert checked(client.delete(f'/api/memory/episodes/{episode["id"]}'))["deleted"]
    assert checked(client.get("/api/memory/episodes"))["count"] == 0

    checked(client.post("/api/memory/facts", json=item))
    checked(client.post("/api/memory/facts", json={**item, "key": "keep_fixture", "category": "keep"}))
    purge = checked(client.post("/api/memory/purge", json={"target": "facts", "category": "fixture"}))
    assert purge["purged"] == "facts"
    assert [fact["key"] for fact in checked(client.get("/api/memory/facts"))["facts"]] == ["keep_fixture"]
    assert len(checked(client.get("/api/memory/graph"))["entities"]) == 1
    assert client.get("/api/memory/export").status_code == 404
    assert client.post("/api/memory/purge", content=b"x" * (128 * 1024 + 1)).status_code == 413


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rust_binary", type=Path)
    args = parser.parse_args()
    worker = python_worker("scripts.verify_rust_memory_bridge", "serve_memory")
    binary = [str(args.rust_binary.resolve(strict=True))]
    headers = {"Authorization": f"Bearer {TOKEN}"}
    with TemporaryDirectory() as directory:
        upstream_options = {"AURA_DATA_DIR": directory, "AURA_SERVER_AUTH_TOKEN": TOKEN}
        with server(worker, overrides=upstream_options, log_on_failure=True) as upstream:
            read = {"YUNA_TRANSPORT_ANDROID_READS": "1"}
            with server(binary, upstream_port=upstream, overrides=read) as port:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False) as client:
                    assert client.post("/api/memory/facts").status_code == 405
                    assert client.post("/api/memory/purge").status_code == 404
            options = {**read, "YUNA_TRANSPORT_ANDROID_MEMORY_WRITES": "1"}
            with server(binary, upstream_port=upstream, overrides=options, log_on_failure=True) as port:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=headers, trust_env=False) as client:
                    verify(client)
    print(json.dumps({"facts": "pass", "graph": "pass", "episodes": "pass", "category_purge": "pass"}))


if __name__ == "__main__":
    main()
