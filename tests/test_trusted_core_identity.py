from types import SimpleNamespace
from fastapi import FastAPI
from fastapi.testclient import TestClient
from server import auth
from server.routes import sync

def test_core_identity_requires_auth_and_exposes_no_machine_or_credentials(monkeypatch):
    monkeypatch.setattr(auth.settings,"auth_token","identity-test-token")
    monkeypatch.setattr(sync.NodeIdentityManager,"get_local_node",lambda:SimpleNamespace(installation_id="installation-1",node_id="node-1"))
    app=FastAPI();app.include_router(sync.router)
    with TestClient(app) as client:
        assert client.get("/api/sync/identity").status_code==401
        response=client.get("/api/sync/identity",headers={"Authorization":"Bearer identity-test-token"})
        assert response.json()=={"core_id":"installation-1","protocol_version":1}
        assert "identity-test-token" not in response.text
