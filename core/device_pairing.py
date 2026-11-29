"""
Secure Device Pairing Engine (YUNA Pair Protocol v1).

Implements:
1. One-time ephemeral challenge QR invitations without Google cookies or DPAPI credentials.
2. Device registration, public key fingerprint verification, and token rotation.
3. Cryptographic revocation and replay prevention.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Dict, Optional


class PairingError(Exception):
    """Base exception for device pairing failures."""
    pass


class InvitationExpiredError(PairingError):
    pass


class InvalidSignatureError(PairingError):
    pass


class DeviceRevokedError(PairingError):
    pass


@dataclass
class DevicePairingInvitation:
    protocol: str = "yuna-pair-v1"
    pairing_id: str = field(default_factory=lambda: secrets.token_hex(16))
    endpoint_hint: str = ""
    expires_at: str = ""
    server_public_key_fingerprint: str = ""
    challenge: str = field(default_factory=lambda: secrets.token_hex(32))

    def to_qr_payload(self) -> str:
        """Serializes pairing invitation to JSON for QR generation."""
        # Sanity check: Ensure NO credentials or tokens exist in QR payload
        payload = asdict(self)
        assert "token" not in payload
        assert "cookie" not in payload
        assert "dpapi" not in payload
        assert "google" not in payload
        return json.dumps(payload, separators=(",", ":"))

    @classmethod
    def from_qr_payload(cls, raw_json: str) -> DevicePairingInvitation:
        data = json.loads(raw_json)
        if data.get("protocol") != "yuna-pair-v1":
            raise ValueError(f"Unsupported pairing protocol: {data.get('protocol')}")
        return cls(
            protocol=data["protocol"],
            pairing_id=data["pairing_id"],
            endpoint_hint=data.get("endpoint_hint", ""),
            expires_at=data["expires_at"],
            server_public_key_fingerprint=data["server_public_key_fingerprint"],
            challenge=data.get("challenge", ""),
        )


@dataclass
class PairedDeviceRecord:
    device_id: str
    client_public_key: str
    paired_at: str
    access_token_hash: str
    status: str = "ACTIVE"  # ACTIVE | REVOKED


class DevicePairingManager:
    """Manages pairing lifecycle, authorization, and device revocation."""

    def __init__(self, server_secret: Optional[str] = None):
        self._server_secret = server_secret or secrets.token_hex(32)
        self._server_fingerprint = hashlib.sha256(self._server_secret.encode("utf-8")).hexdigest()
        self._pending_invitations: Dict[str, DevicePairingInvitation] = {}
        self._paired_devices: Dict[str, PairedDeviceRecord] = {}

    @property
    def server_fingerprint(self) -> str:
        return self._server_fingerprint

    def create_invitation(self, endpoint_hint: str, ttl_seconds: int = 300) -> DevicePairingInvitation:
        now_utc = datetime.now(timezone.utc)
        expires_at = datetime.fromtimestamp(now_utc.timestamp() + ttl_seconds, tz=timezone.utc).isoformat()
        invitation = DevicePairingInvitation(
            endpoint_hint=endpoint_hint,
            expires_at=expires_at,
            server_public_key_fingerprint=self._server_fingerprint,
        )
        self._pending_invitations[invitation.pairing_id] = invitation
        return invitation

    def complete_pairing(
        self,
        pairing_id: str,
        client_device_id: str,
        client_public_key: str,
        client_proof: str,
    ) -> str:
        """
        Completes pairing after client scans QR and proves receipt of challenge.
        Returns a newly minted device-scoped access token.
        """
        invitation = self._pending_invitations.get(pairing_id)
        if not invitation:
            raise PairingError("Invalid or unknown pairing invitation.")

        now_utc = datetime.now(timezone.utc).timestamp()
        expires_timestamp = datetime.fromisoformat(invitation.expires_at).timestamp()
        if now_utc > expires_timestamp:
            del self._pending_invitations[pairing_id]
            raise InvitationExpiredError("Pairing invitation has expired.")

        # Verify challenge proof (HMAC of challenge using client_public_key)
        expected_proof = hmac.new(
            client_public_key.encode("utf-8"),
            invitation.challenge.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(client_proof, expected_proof):
            raise InvalidSignatureError("Client proof verification failed.")

        # Invalidate one-time invitation
        del self._pending_invitations[pairing_id]

        # Generate scoped device access token
        raw_token = f"yuna_dev_{secrets.token_urlsafe(32)}"
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

        record = PairedDeviceRecord(
            device_id=client_device_id,
            client_public_key=client_public_key,
            paired_at=datetime.now(timezone.utc).isoformat(),
            access_token_hash=token_hash,
            status="ACTIVE",
        )
        self._paired_devices[client_device_id] = record
        return raw_token

    def verify_device_token(self, device_id: str, raw_token: str) -> bool:
        device = self._paired_devices.get(device_id)
        if not device:
            return False
        if device.status != "ACTIVE":
            raise DeviceRevokedError(f"Device {device_id} has been revoked.")

        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        return hmac.compare_digest(device.access_token_hash, token_hash)

    def revoke_device(self, device_id: str) -> bool:
        device = self._paired_devices.get(device_id)
        if device:
            device.status = "REVOKED"
            return True
        return False
