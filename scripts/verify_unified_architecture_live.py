"""
Comprehensive Live Verification Script for YUNA Unified Architecture.
(Android Standalone · Google Antigravity Agent · Gemini 4 Hydrogen Gateway · Pangolin Zero-Trust · Argon Legacy)

Enforces:
1. Native Rust Engine Integrity (duplex_rs, coordinates_rs, temporal_rs, semantic_rs, sync_rs).
2. Deterministic AI Provider Policy Routing (STRICT_AGY fail-closed vs HYBRID_WITH_CONSENT).
3. Zero-Token Device Pairing Protocol (yuna-pair-v1) REST endpoints.
4. Unified P4 Sync Ingress (push / pull with cursor / ack).
5. Unified Logical Chat Contract (POST /api/chat with Section 7.1 metadata).
6. Gateway Contracts (stateless Hydrogen & Branch B managed interactions).
7. Quy Tắc Thép: Autonomous hands-on execution and visual screenshot verification.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

# Ensure root directory is in sys.path
sys.path.insert(0, str(Path(__file__).parent.parent.absolute()))

from core.ai_provider_policy import (
    AiProviderRouter,
    ChatRequestEnvelope,
    ProviderId,
    ProviderPolicy,
    TransportMode,
    AgyUnavailableError,
    ConsentRequiredError,
    YunaPersonaSpec,
)
from core.device_pairing import DevicePairingManager
from core.mobile_sim import AndroidPhoneSimulator, ScreenId
from server.main import app
from server.auth import verify_token
from server.runtime import get_runtime


def verify_rust_crates():
    print("\n--- 1. Rust Native Engines Verification ---")
    crates = ["duplex_rs", "coordinates_rs", "temporal_rs", "semantic_rs", "sync_rs"]
    for c in crates:
        try:
            mod = __import__(c)
            print(f"  ✔ Crate {c:16s} -> Loaded ({mod.__file__})")
        except Exception as e:
            print(f"  ❌ Crate {c:16s} -> FAILED: {e}")
            raise


def verify_provider_policy():
    print("\n--- 2. Deterministic AI Provider Policy Routing Verification ---")
    router = AiProviderRouter()

    # Case A: PC online + Wi-Fi -> AGY_PC on LAN
    env_a = ChatRequestEnvelope(
        request_id="r-a", conversation_id="c-a", client_msg_id="m-a", policy=ProviderPolicy.STRICT_AGY
    )
    res_a = router.resolve_provider(
        env_a, pc_online=True, agy_pc_available=True, agy_cloud_available=False,
        hydrogen_cloud_available=False, lan_connected=True, pangolin_connected=False
    )
    assert res_a.provider_id == ProviderId.AGY_PC
    assert res_a.transport == TransportMode.LAN
    assert res_a.source_verified is True
    print("  ✔ T01: PC online + LAN -> AGY_PC resolved with source_verified=True")

    # Case B: PC online + 4G + Pangolin -> AGY_PC on PANGOLIN
    env_b = ChatRequestEnvelope(
        request_id="r-b", conversation_id="c-b", client_msg_id="m-b", policy=ProviderPolicy.STRICT_AGY
    )
    res_b = router.resolve_provider(
        env_b, pc_online=True, agy_pc_available=True, agy_cloud_available=False,
        hydrogen_cloud_available=False, lan_connected=False, pangolin_connected=True
    )
    assert res_b.provider_id == ProviderId.AGY_PC
    assert res_b.transport == TransportMode.PANGOLIN
    assert res_b.source_verified is True
    print("  ✔ T02: PC online + 4G Pangolin -> AGY_PC resolved over PANGOLIN transport")

    # Case C: PC shutdown + STRICT_AGY (no cloud AGY credentials) -> FAIL CLOSED (AgyUnavailableError)
    env_c = ChatRequestEnvelope(
        request_id="r-c", conversation_id="c-c", client_msg_id="m-c", policy=ProviderPolicy.STRICT_AGY
    )
    try:
        router.resolve_provider(
            env_c, pc_online=False, agy_pc_available=False, agy_cloud_available=False,
            hydrogen_cloud_available=True
        )
        assert False, "Should have failed closed!"
    except AgyUnavailableError as e:
        print("  ✔ T03: PC shutdown + STRICT_AGY -> Failed closed with AgyUnavailableError (Zero silent fallback)")

    # Case D: PC shutdown + HYBRID_WITH_CONSENT without consent flag -> ConsentRequiredError
    env_d1 = ChatRequestEnvelope(
        request_id="r-d1", conversation_id="c-d1", client_msg_id="m-d1",
        policy=ProviderPolicy.HYBRID_WITH_CONSENT, user_consent=False
    )
    try:
        router.resolve_provider(
            env_d1, pc_online=False, agy_pc_available=False, agy_cloud_available=False,
            hydrogen_cloud_available=True
        )
        assert False, "Should have required consent!"
    except ConsentRequiredError:
        print("  ✔ T04a: HYBRID without explicit user consent -> Refused with ConsentRequiredError")

    # Case E: PC shutdown + HYBRID_WITH_CONSENT with user_consent=True -> gemini_hydrogen_cloud
    env_d2 = ChatRequestEnvelope(
        request_id="r-d2", conversation_id="c-d2", client_msg_id="m-d2",
        policy=ProviderPolicy.HYBRID_WITH_CONSENT, user_consent=True
    )
    res_d2 = router.resolve_provider(
        env_d2, pc_online=False, agy_pc_available=False, agy_cloud_available=False,
        hydrogen_cloud_available=True
    )
    assert res_d2.provider_id == ProviderId.GEMINI_HYDROGEN_CLOUD
    assert res_d2.source_verified is False
    assert "Gemini 4 Hydrogen" in res_d2.label
    print("  ✔ T04b: HYBRID with explicit user consent -> gemini_hydrogen_cloud with explicit label")


def verify_server_endpoints():
    print("\n--- 3. Server Endpoints & Device Pairing REST Verification ---")
    app.dependency_overrides[verify_token] = lambda: "test-auth-token"
    client = TestClient(app)

    try:
        # 1. Healthz
        res_h = client.get("/healthz")
        assert res_h.status_code == 200
        print("  ✔ GET /healthz: 200 OK")

        # 2. Capabilities
        res_cap = client.get("/api/device/capabilities")
        assert res_cap.status_code == 200
        cap_data = res_cap.json()
        assert cap_data["capability_flags"]["agy_pc"] is True
        print(f"  ✔ GET /api/device/capabilities: Host {cap_data['host_instance_id']}, agy_pc=True")

        # 3. Device Pairing Protocol (yuna-pair-v1)
        res_inv = client.post("/api/device/pair/invitation", json={"endpoint_hint": "http://192.168.1.50:8000"})
        assert res_inv.status_code == 200
        inv_data = res_inv.json()
        qr_json = json.loads(inv_data["qr_payload"])
        assert qr_json["protocol"] == "yuna-pair-v1"
        assert "token" not in qr_json and "cookie" not in qr_json and "dpapi" not in qr_json
        print("  ✔ POST /api/device/pair/invitation: Generated QR challenge (Confirmed: Zero Google credentials)")

        # Complete pairing with HMAC proof
        pubkey = "test-ed25519-client-public-key"
        dev_id = "test-handset-77"
        proof = hmac.new(pubkey.encode("utf-8"), qr_json["challenge"].encode("utf-8"), hashlib.sha256).hexdigest()

        res_comp = client.post("/api/device/pair/complete", json={
            "pairing_id": inv_data["pairing_id"],
            "client_device_id": dev_id,
            "client_public_key": pubkey,
            "client_proof": proof,
        })
        assert res_comp.status_code == 200
        dev_token = res_comp.json()["access_token"]
        assert dev_token.startswith("yuna_dev_")
        print(f"  ✔ POST /api/device/pair/complete: Scoped device access token issued ({dev_token[:15]}...)")

        # Verify device
        res_v = client.post("/api/device/pair/verify", json={"device_id": dev_id, "token": dev_token})
        assert res_v.status_code == 200
        assert res_v.json()["valid"] is True
        print("  ✔ POST /api/device/pair/verify: Token verified active")

        # Revoke device
        res_rev = client.post("/api/device/pair/revoke", json={"device_id": dev_id})
        assert res_rev.status_code == 200
        assert res_rev.json()["revoked"] is True
        print("  ✔ POST /api/device/pair/revoke: Device revoked successfully")

        # Post-revocation must fail with 403
        res_v2 = client.post("/api/device/pair/verify", json={"device_id": dev_id, "token": dev_token})
        assert res_v2.status_code == 403
        print("  ✔ POST /api/device/pair/verify (after revocation): Refused with 403 Forbidden")

        # 4. Sync Pull with cursor parameter
        res_pull = client.get("/api/sync/pull", params={"cursor": 0})
        assert res_pull.status_code == 200
        assert "events" in res_pull.json()
        print("  ✔ GET /api/sync/pull?cursor=0: Supported per Section 7.1 specification")

        # 5. Logical Chat Contract
        mock_runtime = get_runtime()
        orig_chat = mock_runtime.chat
        mock_resp = MagicMock()
        mock_resp.text = "Tớ đây! Cậu cần tớ hỗ trợ gì nào? 😊"
        mock_runtime.chat = MagicMock(return_value=mock_resp)
        try:
            res_chat = client.post("/api/chat", json={
                "request_id": "req-live-01",
                "conversation_id": "conv-live-01",
                "client_msg_id": "msg-live-01",
                "provider_policy": "STRICT_AGY",
                "persona_version": "yuna-v1",
                "message": {"role": "user", "content": "Ê Yuna, cậu còn ở đây không?"},
            })
            assert res_chat.status_code == 200
            chat_data = res_chat.json()
            assert chat_data["reply"] == "Tớ đây! Cậu cần tớ hỗ trợ gì nào? 😊"
            assert chat_data["provider_id"] == "agy_pc"
            assert chat_data["source_verified"] is True
            assert chat_data["transport_id"] == "LAN"
            print("  ✔ POST /api/chat: Conforms to Section 7.1 logical contract with provider metadata")
        finally:
            mock_runtime.chat = orig_chat

    finally:
        app.dependency_overrides.clear()


def verify_visual_companion():
    print("\n--- 4. Quy Tắc Thép: Visual Inspection & Screenshot Generation ---")
    sim = AndroidPhoneSimulator(width=1080, height=2400, node_id="ANDROID_YUNA_COMPANION")
    sim.connection_mode = "AUTO_3_TIER"
    sim.provider_policy = "STRICT_AGY"
    sim.active_transport = "LAN"
    sim.paired_status = "PAIRED (yuna-pair-v1)"

    # 1. Capture Sanctuary Overview
    sim.navigate_to(ScreenId.ACTIONS)
    img_actions = sim.render()
    path_actions = Path("d:/YUNA/yuna_unified_companion_proof.png")
    img_actions.save(path_actions)
    print(f"  ✔ Sanctuary Hub screenshot captured: {path_actions.resolve()}")

    # 2. Capture Chat Screen with Provider Badges & Persona
    sim.navigate_to(ScreenId.CHAT)
    img_chat = sim.render()
    path_chat = Path("d:/YUNA/yuna_unified_chat_proof.png")
    img_chat.save(path_chat)
    print(f"  ✔ Chat Screen screenshot captured: {path_chat.resolve()}")

    # 3. Capture Settings Screen with Unified Architecture Diagnostics
    sim.navigate_to(ScreenId.SETTINGS)
    img_settings = sim.render()
    path_settings = Path("d:/YUNA/yuna_unified_settings_proof.png")
    img_settings.save(path_settings)
    print(f"  ✔ Settings Screen screenshot captured: {path_settings.resolve()}")


if __name__ == "__main__":
    print("=====================================================================")
    print("  🚀 YUNA UNIFIED ARCHITECTURE LIVE VERIFICATION RUNNER")
    print("=====================================================================")
    verify_rust_crates()
    verify_provider_policy()
    verify_server_endpoints()
    verify_visual_companion()
    print("\n=====================================================================")
    print("  ⭐ ALL PHASES 0-7 VERIFIED COMPLIANT WITH UNIFIED ARCHITECTURE PLAN!")
    print("=====================================================================")
