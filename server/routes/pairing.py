"""
Device Pairing Routes (YUNA Pair Protocol v1).
Exposes REST endpoints for the QR-based device pairing protocol.
Ensures zero Google credentials, cookies, or DPAPI tokens are ever transmitted.
"""

from __future__ import annotations

from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from core.device_pairing import (
    DevicePairingManager,
    DevicePairingInvitation,
    InvitationExpiredError,
    InvalidSignatureError,
    DeviceRevokedError,
    PairingError,
)
from server.auth import verify_token

router = APIRouter(prefix="/api/device/pair", tags=["device_pairing"])

# Global singleton pairing manager
_pairing_manager = DevicePairingManager()


def get_pairing_manager() -> DevicePairingManager:
    return _pairing_manager


class CreateInvitationRequest(BaseModel):
    endpoint_hint: str = Field(default="", description="Endpoint hint for client connection")
    ttl_seconds: int = Field(default=300, ge=30, le=3600)


class CompletePairingRequest(BaseModel):
    pairing_id: str
    client_device_id: str
    client_public_key: str
    client_proof: str


class RevokeDeviceRequest(BaseModel):
    device_id: str


class VerifyDeviceRequest(BaseModel):
    device_id: str
    token: str


@router.post("/invitation")
@router.post("/invite")
def create_invitation(
    req: CreateInvitationRequest,
    token: str = Depends(verify_token),
):
    """
    Generate a one-time QR pairing invitation with an ephemeral challenge.
    Guaranteed zero Google tokens or cookies in the payload.
    """
    mgr = get_pairing_manager()
    invitation = mgr.create_invitation(
        endpoint_hint=req.endpoint_hint,
        ttl_seconds=req.ttl_seconds,
    )
    qr_payload = invitation.to_qr_payload()
    return {
        "status": "ok",
        "pairing_id": invitation.pairing_id,
        "expires_at": invitation.expires_at,
        "server_fingerprint": invitation.server_public_key_fingerprint,
        "qr_payload": qr_payload,
    }


@router.post("/complete")
def complete_pairing(req: CompletePairingRequest):
    """
    Exchange ephemeral challenge proof for a scoped device access token.
    Public endpoint scanned by the mobile client.
    """
    mgr = get_pairing_manager()
    try:
        device_token = mgr.complete_pairing(
            pairing_id=req.pairing_id,
            client_device_id=req.client_device_id,
            client_public_key=req.client_public_key,
            client_proof=req.client_proof,
        )
        return {
            "status": "ok",
            "device_id": req.client_device_id,
            "access_token": device_token,
        }
    except InvitationExpiredError as e:
        raise HTTPException(status_code=410, detail=str(e))
    except InvalidSignatureError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except PairingError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/verify")
def verify_device(req: VerifyDeviceRequest):
    """Verify that a paired device token is active and valid."""
    mgr = get_pairing_manager()
    try:
        is_valid = mgr.verify_device_token(req.device_id, req.token)
        return {"status": "ok", "valid": is_valid}
    except DeviceRevokedError as e:
        raise HTTPException(status_code=403, detail=str(e))


@router.post("/revoke")
def revoke_device(
    req: RevokeDeviceRequest,
    token: str = Depends(verify_token),
):
    """Revoke a previously paired mobile device."""
    mgr = get_pairing_manager()
    success = mgr.revoke_device(req.device_id)
    if not success:
        raise HTTPException(status_code=404, detail="Device not found.")
    return {"status": "ok", "device_id": req.device_id, "revoked": True}


@router.get("/devices")
def list_paired_devices(token: str = Depends(verify_token)):
    """List all paired devices."""
    mgr = get_pairing_manager()
    devices = [
        {
            "device_id": rec.device_id,
            "paired_at": rec.paired_at,
            "status": rec.status,
        }
        for rec in mgr._paired_devices.values()
    ]
    return {"status": "ok", "devices": devices}
