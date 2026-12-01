"""
Unit tests for LiveVoiceBridge & Multimodal Reactive HUD.
Phase 17: Project "Omni-Voice Live & Predictive World Model".
"""

import pytest
from unittest.mock import MagicMock

from agent.cognitive.world_model import HazardAssessment, HazardCategory
from agent.swarm.live_voice_bridge import BridgeStatus, LiveVoiceBridge
from voice.duplex.barge_in import InterruptionEvent
from voice.duplex.live_orchestrator import LiveDialogueState, TurnlessLiveOrchestrator


class MockOverlay:
    def __init__(self):
        self.color_mode = "purple"
        self.audio_intensity = 0.0

    def set_color_mode(self, mode: str):
        self.color_mode = mode

    def set_audio_intensity(self, intensity: float):
        self.audio_intensity = intensity


class MockAvatarController:
    def __init__(self):
        self.amplitude = 0.0

    def on_audio_amplitude(self, amp: float):
        self.amplitude = amp


class TestLiveVoiceBridge:
    def test_voice_goal_delegation(self):
        spoken_responses = []
        orchestrator = TurnlessLiveOrchestrator(
            fast_voice_reply_fn=lambda txt: spoken_responses.append(txt),
        )
        overlay = MockOverlay()
        bridge = LiveVoiceBridge(orchestrator=orchestrator, overlay=overlay)

        record = bridge.delegate_voice_goal("Mở cài đặt kiểm tra pin giúp tớ nhé")

        assert record.mission_id.startswith("v_mission_")
        assert len(spoken_responses) == 1
        assert "cậu" in spoken_responses[0].lower() or "tớ" in spoken_responses[0].lower()
        assert overlay.color_mode == "purple"

    def test_voice_barge_in_interruption_halts_mission(self):
        spoken_responses = []
        orchestrator = TurnlessLiveOrchestrator(
            fast_voice_reply_fn=lambda txt: spoken_responses.append(txt),
        )
        bridge = LiveVoiceBridge(orchestrator=orchestrator)

        rec = bridge.delegate_voice_goal("Mở cài đặt")
        assert bridge.status in (BridgeStatus.DELEGATING, BridgeStatus.RUNNING_MISSION)

        # Trigger barge-in event
        event = InterruptionEvent(
            event_id="int_1",
            timestamp=100.0,
            user_speech_duration_ms=60.0,
            cut_latency_ms=45.0,
        )
        bridge.on_voice_barge_in(event)

        assert bridge.status == BridgeStatus.HALTED_BY_USER
        assert rec.status == BridgeStatus.HALTED_BY_USER
        assert any("dừng" in s.lower() for s in spoken_responses)

    def test_voice_hitl_escalation_and_resolution(self):
        spoken_responses = []
        orchestrator = TurnlessLiveOrchestrator(
            fast_voice_reply_fn=lambda txt: spoken_responses.append(txt),
        )
        overlay = MockOverlay()
        bridge = LiveVoiceBridge(orchestrator=orchestrator, overlay=overlay)

        rec = bridge.delegate_voice_goal("Khôi phục cài đặt gốc")
        hazard = HazardAssessment(
            action_label="Factory Reset",
            risk_score=0.95,
            category=HazardCategory.IRREVERSIBLE_DESTRUCTION,
            is_hazard=True,
            rationale="Xoá sạch dữ liệu",
            recommended_voice_warning="Cậu ơi, xoá hết dữ liệu đấy, cậu có chắc không?",
        )

        warning = bridge.request_voice_hitl_escalation(rec.mission_id, hazard)
        assert bridge.status == BridgeStatus.AWAITING_VOICE_HITL
        assert overlay.color_mode == "amber"
        assert rec.hazard_paused is True
        assert "cậu có chắc không" in warning.lower()

        # User denies
        reply = bridge.resolve_voice_hitl(rec.mission_id, confirmed=False)
        assert bridge.status == BridgeStatus.HALTED_BY_USER
        assert rec.hazard_paused is False
        assert "huỷ" in reply.lower()

    def test_audio_intensity_modulation(self):
        overlay = MockOverlay()
        avatar = MockAvatarController()
        bridge = LiveVoiceBridge(overlay=overlay, avatar_controller=avatar)

        bridge.update_audio_intensity(0.85)
        assert overlay.audio_intensity == 0.85
        assert avatar.amplitude == 0.85

        bridge.update_audio_intensity(1.5)  # Clamping check
        assert overlay.audio_intensity == 1.0
        assert avatar.amplitude == 1.0
