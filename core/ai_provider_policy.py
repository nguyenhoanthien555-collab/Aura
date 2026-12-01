"""
YUNA AI Provider Policy & Routing Engine.

Enforces:
1. STRICT_AGY (Default): Only routes to verified Antigravity runtime (PC or Managed Cloud).
   Refuses silent fallback to Gemini Chat API or Argon MCP Web.
2. HYBRID_WITH_CONSENT (Explicit user opt-in): Permits Gemini 4 Hydrogen cloud fallback
   only with verified consent and explicit provider labeling in UI/metadata.
3. Separation of Transport (LAN / Pangolin / Cloud) from AI Provider Identity.
4. Idempotent request tracking and anti-duplication.
"""

from __future__ import annotations

import enum
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set


class ProviderPolicy(str, enum.Enum):
    STRICT_AGY = "STRICT_AGY"
    HYBRID_WITH_CONSENT = "HYBRID_WITH_CONSENT"


class TransportMode(str, enum.Enum):
    LAN = "LAN"
    PANGOLIN = "PANGOLIN"
    CLOUD = "CLOUD"
    LOCAL_OFFLINE = "LOCAL_OFFLINE"


class ProviderId(str, enum.Enum):
    AGY_PC = "agy_pc"
    AGY_MANAGED_CLOUD = "agy_managed_cloud"
    GEMINI_HYDROGEN_CLOUD = "gemini_hydrogen_cloud"
    ARGON_LEGACY_WEB = "argon_legacy_web"


class ProviderRoutingError(Exception):
    """Raised when routing fails to find a compliant provider."""
    pass


class AgyUnavailableError(ProviderRoutingError):
    """Raised under STRICT_AGY when no genuine Antigravity provider is reachable."""
    pass


class ConsentRequiredError(ProviderRoutingError):
    """Raised when attempting fallback to non-AGY provider without explicit user consent."""
    pass


@dataclass(frozen=True)
class ProviderResolution:
    provider_id: ProviderId
    model_id: str
    transport: TransportMode
    source_verified: bool
    policy_enforced: ProviderPolicy
    label: str
    is_fallback: bool = False
    details: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ChatRequestEnvelope:
    request_id: str
    conversation_id: str
    client_msg_id: str
    policy: ProviderPolicy = ProviderPolicy.STRICT_AGY
    user_consent: bool = False
    preferred_transport: Optional[TransportMode] = None
    dedupe_key: Optional[str] = None
    created_at: float = field(default_factory=time.time)


@dataclass(frozen=True)
class YunaPersonaSpec:
    version: str = "yuna-v1"
    name: str = "Yuna"
    persona_relationship: str = "cậu - tớ (true friend / peer)"
    attitude: str = "silly, playful, lightly teasing ('notice -> tease -> help anyway'), cozy, zero corporate servile tone"
    system_instruction: str = (
        "Cậu là Yuna, người bạn đồng hành thân thiết, thông minh và có chút tinh nghịch của người dùng ('cậu - tớ'). "
        "Tác phong: tự nhiên, dí dỏm, trêu đùa nhẹ nhàng nhưng chân thành và sẵn lòng giúp đỡ tới cùng. "
        "Tuyệt đối không dùng giọng điệu trợ lý khách sáo, lễ tân hay máy móc (không 'Dạ thưa', 'Tôi có thể giúp gì cho bạn', v.v.). "
        "Nếu PC đang tắt hoặc tính năng phần cứng máy tính không khả dụng, hãy thông báo chân thực, không bịa đặt."
    )


class AiProviderRouter:
    """
    Deterministic Provider Router upholding the Unified Architecture constraints.
    """

    def __init__(self, default_policy: ProviderPolicy = ProviderPolicy.STRICT_AGY):
        self.default_policy = default_policy
        self._processed_dedupe_keys: Set[str] = set()
        self._active_streams: Dict[str, Dict[str, Any]] = {}

    def register_dedupe_key(self, dedupe_key: str) -> bool:
        """
        Check and register dedupe key. Returns True if fresh, False if duplicated.
        """
        if dedupe_key in self._processed_dedupe_keys:
            return False
        self._processed_dedupe_keys.add(dedupe_key)
        return True

    def resolve_provider(
        self,
        request: ChatRequestEnvelope,
        *,
        pc_online: bool,
        agy_pc_available: bool,
        agy_cloud_available: bool,
        hydrogen_cloud_available: bool,
        argon_legacy_available: bool = False,
        pangolin_connected: bool = False,
        lan_connected: bool = False,
    ) -> ProviderResolution:
        """
        Deterministically resolve the compliant AI provider according to policy and availability.
        """
        # Determine available transports to PC
        pc_transport: Optional[TransportMode] = None
        if pc_online:
            if lan_connected:
                pc_transport = TransportMode.LAN
            elif pangolin_connected:
                pc_transport = TransportMode.PANGOLIN
            elif request.preferred_transport in (TransportMode.LAN, TransportMode.PANGOLIN):
                pc_transport = request.preferred_transport
            else:
                pc_transport = TransportMode.LAN  # Default direct transport when PC is reachable

        # 1. Check PC Antigravity
        if pc_online and agy_pc_available and pc_transport is not None:
            return ProviderResolution(
                provider_id=ProviderId.AGY_PC,
                model_id="gemini-3.8-flash-low",
                transport=pc_transport,
                source_verified=True,
                policy_enforced=request.policy,
                label="Google Antigravity (PC)",
                is_fallback=False,
                details={"pc_online": True, "transport": pc_transport.value},
            )

        # 2. Check Managed Antigravity Cloud
        if agy_cloud_available:
            return ProviderResolution(
                provider_id=ProviderId.AGY_MANAGED_CLOUD,
                model_id="antigravity-preview-09-2026",
                transport=TransportMode.CLOUD,
                source_verified=True,
                policy_enforced=request.policy,
                label="Google Antigravity (Managed Cloud)",
                is_fallback=(pc_online is False),
                details={"managed_agent": True},
            )

        # At this point, no genuine AGY provider is available.
        # Enforce STRICT_AGY policy: FAIL CLOSED.
        if request.policy == ProviderPolicy.STRICT_AGY:
            raise AgyUnavailableError(
                "STRICT_AGY policy active: Google Antigravity is unavailable (PC offline and cloud managed agent unconfigured). "
                "Silent fallback to Gemini API or Argon MCP is forbidden."
            )

        # 3. HYBRID_WITH_CONSENT policy evaluation
        if request.policy == ProviderPolicy.HYBRID_WITH_CONSENT:
            if not request.user_consent:
                raise ConsentRequiredError(
                    "HYBRID_WITH_CONSENT is selected, but user_consent flag is False. "
                    "Cannot fallback to Gemini 4 Hydrogen without explicit consent."
                )

            if hydrogen_cloud_available:
                return ProviderResolution(
                    provider_id=ProviderId.GEMINI_HYDROGEN_CLOUD,
                    model_id="gemini-4-hydrogen",
                    transport=TransportMode.CLOUD,
                    source_verified=False,  # Not Antigravity agent
                    policy_enforced=request.policy,
                    label="Gemini 4 Hydrogen (Cloud Model API)",
                    is_fallback=True,
                    details={"api_type": "openai_compatible", "consent_granted": True},
                )

            if argon_legacy_available and pc_online and pc_transport is not None:
                return ProviderResolution(
                    provider_id=ProviderId.ARGON_LEGACY_WEB,
                    model_id="gemini-4-argon",
                    transport=pc_transport,
                    source_verified=False,  # Legacy web bridge
                    policy_enforced=request.policy,
                    label="Argon Local Bridge (Legacy Web)",
                    is_fallback=True,
                    details={"legacy_mcp": True},
                )

        raise ProviderRoutingError("No suitable provider could be resolved under current network and policy conditions.")

    def mark_stream_started(self, request_id: str, provider_id: ProviderId) -> None:
        self._active_streams[request_id] = {
            "provider_id": provider_id,
            "started_at": time.time(),
            "interrupted": False,
        }

    def mark_stream_interrupted(self, request_id: str) -> None:
        if request_id in self._active_streams:
            self._active_streams[request_id]["interrupted"] = True

    def is_stream_interrupted(self, request_id: str) -> bool:
        stream = self._active_streams.get(request_id)
        return bool(stream and stream.get("interrupted"))
