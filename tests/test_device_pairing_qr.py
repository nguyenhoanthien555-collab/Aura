"""
Unit tests for Device Pairing & QR Protocol (core/device_pairing.py).

Verifies:
1. QR payload is strictly a device pairing invitation and contains NO Google credentials.
2. TTL expiration reject.
3. Proof verification and token minting.
4. Replay attacks are prevented (one-time invitation).
5. Device revocation terminates access.
"""

import json
import time
import pytest
from core.device_pairing import (
    DevicePairingInvitation,
    DevicePairingManager,
    DeviceRevokedError,
    InvitationExpiredError,
    InvalidSignatureError,
    PairingError,
)
import hashlib
import hmac


def test_qr_payload_contains_no_google_credentials():
    mgr = DevicePairingManager()
    invitation = mgr.create_invitation("https://yuna-pc.example.invalid", ttl_seconds=300)
    qr_json = invitation.to_qr_payload()

    data = json.loads(qr_json)
    assert data["protocol"] == "yuna-pair-v1"
    assert "pairing_id" in data
    assert "server_public_key_fingerprint" in data
    assert "challenge" in data

    # Security Assertion: Zero Google tokens / credentials
    assert "google_token" not in qr_json
    assert "bearer" not in qr_json.lower()
    assert "cookie" not in qr_json.lower()
    assert "dpapi" not in qr_json.lower()


def test_pairing_successful_flow():
    mgr = DevicePairingManager()
    invitation = mgr.create_invitation("https://yuna-pc.example.invalid", ttl_seconds=300)

    client_id = "phone-pixel-01"
    client_pubkey = "ssh-ed25519-mock-pubkey-001"
    proof = hmac.new(
        client_pubkey.encode("utf-8"),
        invitation.challenge.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    token = mgr.complete_pairing(
        pairing_id=invitation.pairing_id,
        client_device_id=client_id,
        client_public_key=client_pubkey,
        client_proof=proof,
    )

    assert token.startswith("yuna_dev_")
    assert mgr.verify_device_token(client_id, token) is True
    assert mgr.verify_device_token(client_id, "wrong_token") is False


def test_pairing_replay_prevented():
    mgr = DevicePairingManager()
    invitation = mgr.create_invitation("https://yuna-pc.example.invalid", ttl_seconds=300)

    client_id = "phone-pixel-01"
    client_pubkey = "pubkey-001"
    proof = hmac.new(
        client_pubkey.encode("utf-8"),
        invitation.challenge.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    mgr.complete_pairing(invitation.pairing_id, client_id, client_pubkey, proof)

    # Replay attempt with same pairing_id
    with pytest.raises(PairingError, match="Invalid or unknown"):
        mgr.complete_pairing(invitation.pairing_id, client_id, client_pubkey, proof)


def test_pairing_expiration():
    mgr = DevicePairingManager()
    # Expired invitation (ttl = -10 seconds)
    invitation = mgr.create_invitation("https://yuna-pc.example.invalid", ttl_seconds=-10)

    client_id = "phone-pixel-01"
    client_pubkey = "pubkey-001"
    proof = hmac.new(
        client_pubkey.encode("utf-8"),
        invitation.challenge.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    with pytest.raises(InvitationExpiredError, match="has expired"):
        mgr.complete_pairing(invitation.pairing_id, client_id, client_pubkey, proof)


def test_device_revocation():
    mgr = DevicePairingManager()
    invitation = mgr.create_invitation("https://yuna-pc.example.invalid", ttl_seconds=300)

    client_id = "phone-pixel-01"
    client_pubkey = "pubkey-001"
    proof = hmac.new(
        client_pubkey.encode("utf-8"),
        invitation.challenge.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    token = mgr.complete_pairing(invitation.pairing_id, client_id, client_pubkey, proof)
    assert mgr.verify_device_token(client_id, token) is True

    # Revoke device
    assert mgr.revoke_device(client_id) is True

    with pytest.raises(DeviceRevokedError, match="has been revoked"):
        mgr.verify_device_token(client_id, token)
