"""
Unit tests for core/ai_provider_policy.py.

Verifies:
1. STRICT_AGY fails closed and refuses silent fallback.
2. Transports (LAN / Pangolin / Cloud) are cleanly separated from provider identity.
3. HYBRID_WITH_CONSENT requires explicit user consent before routing to Hydrogen or Argon.
4. Source verification flags are accurately assigned (AGY = True, Hydrogen/Argon = False).
5. Deduplication and stream interruption tracking.
6. Persona specification integrity.
"""

import pytest
from core.ai_provider_policy import (
    AgyUnavailableError,
    AiProviderRouter,
    ChatRequestEnvelope,
    ConsentRequiredError,
    ProviderId,
    ProviderPolicy,
    ProviderRoutingError,
    TransportMode,
    YunaPersonaSpec,
)


def test_strict_agy_pc_lan():
    router = AiProviderRouter()
    envelope = ChatRequestEnvelope(
        request_id="req-1",
        conversation_id="conv-1",
        client_msg_id="msg-1",
        policy=ProviderPolicy.STRICT_AGY,
    )

    resolution = router.resolve_provider(
        envelope,
        pc_online=True,
        agy_pc_available=True,
        agy_cloud_available=False,
        hydrogen_cloud_available=True,
        lan_connected=True,
        pangolin_connected=False,
    )

    assert resolution.provider_id == ProviderId.AGY_PC
    assert resolution.transport == TransportMode.LAN
    assert resolution.source_verified is True
    assert resolution.is_fallback is False
    assert "Google Antigravity" in resolution.label


def test_strict_agy_pc_pangolin():
    router = AiProviderRouter()
    envelope = ChatRequestEnvelope(
        request_id="req-2",
        conversation_id="conv-1",
        client_msg_id="msg-2",
        policy=ProviderPolicy.STRICT_AGY,
    )

    resolution = router.resolve_provider(
        envelope,
        pc_online=True,
        agy_pc_available=True,
        agy_cloud_available=False,
        hydrogen_cloud_available=True,
        lan_connected=False,
        pangolin_connected=True,
    )

    assert resolution.provider_id == ProviderId.AGY_PC
    assert resolution.transport == TransportMode.PANGOLIN
    assert resolution.source_verified is True


def test_strict_agy_pc_offline_managed_cloud_available():
    router = AiProviderRouter()
    envelope = ChatRequestEnvelope(
        request_id="req-3",
        conversation_id="conv-1",
        client_msg_id="msg-3",
        policy=ProviderPolicy.STRICT_AGY,
    )

    resolution = router.resolve_provider(
        envelope,
        pc_online=False,
        agy_pc_available=False,
        agy_cloud_available=True,
        hydrogen_cloud_available=True,
        lan_connected=False,
        pangolin_connected=False,
    )

    assert resolution.provider_id == ProviderId.AGY_MANAGED_CLOUD
    assert resolution.transport == TransportMode.CLOUD
    assert resolution.source_verified is True
    assert resolution.is_fallback is True


def test_strict_agy_fail_closed_when_pc_off_and_no_managed_cloud():
    router = AiProviderRouter()
    envelope = ChatRequestEnvelope(
        request_id="req-4",
        conversation_id="conv-1",
        client_msg_id="msg-4",
        policy=ProviderPolicy.STRICT_AGY,
    )

    # Even though hydrogen_cloud_available is True, STRICT_AGY must NOT fallback
    with pytest.raises(AgyUnavailableError, match="STRICT_AGY policy active"):
        router.resolve_provider(
            envelope,
            pc_online=False,
            agy_pc_available=False,
            agy_cloud_available=False,
            hydrogen_cloud_available=True,
            argon_legacy_available=True,
        )


def test_hybrid_requires_explicit_consent():
    router = AiProviderRouter()
    envelope = ChatRequestEnvelope(
        request_id="req-5",
        conversation_id="conv-1",
        client_msg_id="msg-5",
        policy=ProviderPolicy.HYBRID_WITH_CONSENT,
        user_consent=False,  # Not consented
    )

    with pytest.raises(ConsentRequiredError, match="user_consent flag is False"):
        router.resolve_provider(
            envelope,
            pc_online=False,
            agy_pc_available=False,
            agy_cloud_available=False,
            hydrogen_cloud_available=True,
        )


def test_hybrid_with_consent_routes_to_hydrogen():
    router = AiProviderRouter()
    envelope = ChatRequestEnvelope(
        request_id="req-6",
        conversation_id="conv-1",
        client_msg_id="msg-6",
        policy=ProviderPolicy.HYBRID_WITH_CONSENT,
        user_consent=True,
    )

    resolution = router.resolve_provider(
        envelope,
        pc_online=False,
        agy_pc_available=False,
        agy_cloud_available=False,
        hydrogen_cloud_available=True,
    )

    assert resolution.provider_id == ProviderId.GEMINI_HYDROGEN_CLOUD
    assert resolution.model_id == "gemini-4-hydrogen"
    assert resolution.transport == TransportMode.CLOUD
    assert resolution.source_verified is False  # Must not claim to be AGY
    assert resolution.is_fallback is True
    assert "Gemini 4 Hydrogen" in resolution.label


def test_hybrid_with_consent_routes_to_argon_legacy_if_pc_online():
    router = AiProviderRouter()
    envelope = ChatRequestEnvelope(
        request_id="req-7",
        conversation_id="conv-1",
        client_msg_id="msg-7",
        policy=ProviderPolicy.HYBRID_WITH_CONSENT,
        user_consent=True,
    )

    resolution = router.resolve_provider(
        envelope,
        pc_online=True,
        agy_pc_available=False,
        agy_cloud_available=False,
        hydrogen_cloud_available=False,
        argon_legacy_available=True,
        lan_connected=True,
    )

    assert resolution.provider_id == ProviderId.ARGON_LEGACY_WEB
    assert resolution.model_id == "gemini-4-argon"
    assert resolution.transport == TransportMode.LAN
    assert resolution.source_verified is False
    assert "Argon Local Bridge" in resolution.label


def test_deduplication_and_stream_interruption():
    router = AiProviderRouter()
    dedupe_key = "conv1:msg1:att1"

    assert router.register_dedupe_key(dedupe_key) is True
    assert router.register_dedupe_key(dedupe_key) is False  # Second time is duplicate

    req_id = "req-stream-1"
    router.mark_stream_started(req_id, ProviderId.AGY_PC)
    assert router.is_stream_interrupted(req_id) is False

    router.mark_stream_interrupted(req_id)
    assert router.is_stream_interrupted(req_id) is True


def test_persona_spec_integrity():
    spec = YunaPersonaSpec()
    assert spec.name == "Yuna"
    assert "cậu - tớ" in spec.persona_relationship
    assert "notice -> tease -> help anyway" in spec.attitude
    assert "Tuyệt đối không dùng giọng điệu trợ lý khách sáo" in spec.system_instruction


def test_strict_agy_pc_default_local_transport():
    """
    Verify that when pc_online=True and agy_pc_available=True,
    it successfully resolves to LAN transport even if lan_connected flag is not explicitly passed.
    """
    router = AiProviderRouter()
    envelope = ChatRequestEnvelope(
        request_id="req-local-1",
        conversation_id="conv-1",
        client_msg_id="msg-local-1",
    )
    resolution = router.resolve_provider(
        envelope,
        pc_online=True,
        agy_pc_available=True,
        agy_cloud_available=False,
        hydrogen_cloud_available=False,
        lan_connected=False,
        pangolin_connected=False,
    )
    assert resolution.provider_id == ProviderId.AGY_PC
    assert resolution.transport == TransportMode.LAN
    assert resolution.source_verified is True
