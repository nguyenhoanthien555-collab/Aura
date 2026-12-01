"""
Tests for unified server routes:
- GET /healthz
- GET /api/device/capabilities
- POST /api/sync/push & GET /api/sync/pull & POST /api/sync/ack
"""

from fastapi.testclient import TestClient
import pytest

from server.main import app
from server.auth import verify_token


@pytest.fixture
def client():
    app.dependency_overrides[verify_token] = lambda: "test-valid-token"
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_healthz_endpoint(client):
    res = client.get("/healthz")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "running"
    assert "version" in data


def test_device_capabilities_endpoint(client):
    res = client.get("/api/device/capabilities")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert "host_instance_id" in data
    assert "capabilities" in data
    assert "p4_sync" in data["capabilities"]
    assert data["capability_flags"]["agy_pc"] is True


def test_sync_push_pull_ack_aliases(client):
    from core.sync.models import SyncEvent, SyncEventType

    # 1. Register node
    reg_res = client.post(
        "/api/sync/register",
        json={"node_id": "test-device-android-1", "node_type": "ANDROID"},
    )
    assert reg_res.status_code == 200

    test_event = SyncEvent(
        event_id="evt-alias-123",
        origin_node_id="test-device-android-1",
        event_type=SyncEventType.EXPERIENCE_CREATED.value,
        entity_type="experience",
        entity_id="exp-001",
        logical_sequence=1,
        payload={"text": "Hello sync"},
    )

    # 2. Push event via alias /api/sync/push
    push_res = client.post(
        "/api/sync/push",
        json={
            "node_id": "test-device-android-1",
            "events": [test_event.to_dict()],
        },
    )
    assert push_res.status_code == 200
    push_data = push_res.json()
    assert push_data["status"] == "ok"
    assert "evt-alias-123" in push_data["acknowledged"]

    # 3. Pull events via alias /api/sync/pull from a different node
    pull_res = client.get(
        "/api/sync/pull",
        params={"node_id": "test-device-desktop-pc", "after_sequence": 0},
    )
    assert pull_res.status_code == 200
    pull_data = pull_res.json()
    assert pull_data["status"] == "ok"
    assert "events" in pull_data

    # 4. Ack event via alias /api/sync/ack
    ack_res = client.post(
        "/api/sync/ack",
        json={"node_id": "test-device-android-1", "event_ids": ["evt-alias-123"]},
    )
    assert ack_res.status_code == 200
    ack_data = ack_res.json()
    assert ack_data["status"] == "ok"
    assert ack_data["acknowledged_count"] == 1


def test_sync_pull_with_cursor_param(client):
    """Verify Section 7.1 GET /api/sync/pull?cursor=... operates without requiring node_id."""
    res = client.get("/api/sync/pull", params={"cursor": 0})
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert "events" in data
    assert "cursor" in data


def test_device_pairing_routes_integration(client):
    """
    Test full REST lifecycle of Device Pairing protocol (yuna-pair-v1):
    1. Invitation generation (zero Google credentials)
    2. Challenge proof completion & token issuance
    3. Token verification
    4. Device listing
    5. Cryptographic revocation
    """
    import hmac
    import hashlib
    import json

    # 1. Create invitation
    invite_res = client.post(
        "/api/device/pair/invitation",
        json={"endpoint_hint": "http://192.168.1.50:8000", "ttl_seconds": 300},
    )
    assert invite_res.status_code == 200
    invitation = invite_res.json()
    assert "pairing_id" in invitation
    assert "qr_payload" in invitation
    qr_data = json.loads(invitation["qr_payload"])
    assert qr_data["protocol"] == "yuna-pair-v1"
    assert "challenge" in qr_data

    # Sanity check: Ensure NO Google credentials or tokens exist in QR payload
    assert "token" not in qr_data
    assert "cookie" not in qr_data
    assert "dpapi" not in qr_data

    # 2. Client computes HMAC proof with its public key
    client_pubkey = "ssh-ed25519-mock-mobile-device-pubkey"
    client_device_id = "android-handset-x99"
    challenge = qr_data["challenge"]
    proof = hmac.new(
        client_pubkey.encode("utf-8"),
        challenge.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    # 3. Complete pairing
    complete_res = client.post(
        "/api/device/pair/complete",
        json={
            "pairing_id": invitation["pairing_id"],
            "client_device_id": client_device_id,
            "client_public_key": client_pubkey,
            "client_proof": proof,
        },
    )
    assert complete_res.status_code == 200
    complete_data = complete_res.json()
    assert complete_data["status"] == "ok"
    device_token = complete_data["access_token"]
    assert device_token.startswith("yuna_dev_")

    # 4. Verify token
    verify_res = client.post(
        "/api/device/pair/verify",
        json={"device_id": client_device_id, "token": device_token},
    )
    assert verify_res.status_code == 200
    assert verify_res.json()["valid"] is True

    # 5. List paired devices
    devices_res = client.get("/api/device/pair/devices")
    assert devices_res.status_code == 200
    dev_list = devices_res.json()["devices"]
    assert any(d["device_id"] == client_device_id for d in dev_list)

    # 6. Revoke device
    revoke_res = client.post(
        "/api/device/pair/revoke",
        json={"device_id": client_device_id},
    )
    assert revoke_res.status_code == 200
    assert revoke_res.json()["revoked"] is True

    # 7. Verification after revocation must return 403
    verify_revoked = client.post(
        "/api/device/pair/verify",
        json={"device_id": client_device_id, "token": device_token},
    )
    assert verify_revoked.status_code == 403


def test_chat_unified_logical_contract(client):
    """
    Verify POST /api/chat accepts structured dict messages and returns Section 7.1 metadata.
    """
    from unittest.mock import MagicMock
    from server.runtime import get_runtime

    # Mock runtime.chat to avoid hitting external LLM in tests
    mock_runtime = get_runtime()
    orig_chat = mock_runtime.chat
    mock_resp = MagicMock()
    mock_resp.text = "Chào cậu nhé! Tớ là Yuna đây."
    mock_runtime.chat = MagicMock(return_value=mock_resp)

    try:
        res = client.post(
            "/api/chat",
            json={
                "request_id": "req-logical-001",
                "conversation_id": "conv-logical-001",
                "client_msg_id": "client-msg-001",
                "provider_policy": "STRICT_AGY",
                "source_constraints": ["agy_pc", "agy_managed_cloud"],
                "persona_version": "yuna-v1",
                "message": {"role": "user", "content": "Ê Yuna, cậu còn ở đây không?"},
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["reply"] == "Chào cậu nhé! Tớ là Yuna đây."
        assert data["request_id"] == "req-logical-001"
        assert data["conversation_id"] == "conv-logical-001"
        assert data["status"] == "ok"
        assert data["provider_id"] == "agy_pc"
        assert data["source_verified"] is True
        assert data["transport_id"] == "LAN"
        assert data["metadata"]["persona_version"] == "yuna-v1"
    finally:
        mock_runtime.chat = orig_chat

