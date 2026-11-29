"""
Live Voice Swarm Delegation Bridge & Multimodal Reactive HUD.
Phase 17: Project "Omni-Voice Live & Predictive World Model".

Connects the sub-100ms TurnlessLiveOrchestrator to the heavy strategic AuraSwarmCoordinator,
handling real-time barge-in cancellation, proactive voice HITL safety queries,
and driving the Screen Edge HUD audio-reactive breathing glow.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from agent.cognitive.world_model import HazardAssessment, HazardCategory, WorldModelSimulationEngine
from agent.swarm.coordinator import AuraSwarmCoordinator, MissionState
from voice.duplex.barge_in import InterruptionEvent
from voice.duplex.live_orchestrator import LiveDialogueState, TurnlessLiveOrchestrator

logger = logging.getLogger("AuraLiveVoiceBridge")


class BridgeStatus(str, Enum):
    IDLE = "IDLE"
    DELEGATING = "DELEGATING"
    RUNNING_MISSION = "RUNNING_MISSION"
    AWAITING_VOICE_HITL = "AWAITING_VOICE_HITL"
    HALTED_BY_USER = "HALTED_BY_USER"
    COMPLETED = "COMPLETED"
    SIMULATED = "SIMULATED"
    FAILED = "FAILED"


@dataclass
class VoiceMissionRecord:
    mission_id: str
    user_prompt: str
    status: BridgeStatus = BridgeStatus.IDLE
    created_at: float = field(default_factory=time.time)
    hazard_paused: bool = False
    pending_hazard: Optional[HazardAssessment] = None
    swarm_mission_id: Optional[str] = None
    error: Optional[str] = None


class LiveVoiceBridge:
    """
    Two-tier delegation bridge linking high-speed turnless voice presence
    with long-horizon multi-agent computer use missions.
    Strictly adheres to peer companion persona ('cậu - tớ', NOT lovers).
    """

    CONFIRMATION_PHRASES = [
        "Ừ, tớ đang xử lý tác vụ này cho cậu nhé.",
        "Được rồi, để tớ mở kiểm tra ngay cho cậu.",
        "Tớ bắt đầu làm đây, cậu đợi tớ một chút nhé.",
    ]

    HALT_PHRASES = [
        "Ừ tớ đã dừng tác vụ lại rồi, cậu cần tớ làm gì tiếp theo?",
        "Tớ dừng rồi nhé cậu. Cậu nói đi tớ nghe.",
        "Đã dừng lại rồi cậu ơi.",
    ]

    def __init__(
        self,
        orchestrator: Optional[TurnlessLiveOrchestrator] = None,
        swarm_coordinator: Optional[AuraSwarmCoordinator] = None,
        world_model: Optional[WorldModelSimulationEngine] = None,
        overlay: Optional[Any] = None,
        avatar_controller: Optional[Any] = None,
    ):
        self.orchestrator = orchestrator or TurnlessLiveOrchestrator()
        self.swarm_coordinator = swarm_coordinator
        self.world_model = world_model or WorldModelSimulationEngine()
        self.overlay = overlay
        self.avatar_controller = avatar_controller

        self.status = BridgeStatus.IDLE
        self._lock = threading.RLock()
        self.active_missions: Dict[str, VoiceMissionRecord] = {}
        self._last_progress_spoken_at: float = 0.0

        # Wire orchestrator barge-in to cancel active swarm tasks if interrupted
        if hasattr(self.orchestrator, "barge_in"):
            previous_hook = self.orchestrator.barge_in.on_interrupted_hook
            def interrupted(event):
                if previous_hook:
                    previous_hook(event)
                self.on_voice_barge_in(event)
            self.orchestrator.barge_in.on_interrupted_hook = interrupted

    def update_audio_intensity(self, rms_intensity: float) -> None:
        """
        Dynamically modulates Screen Edge HUD glow and Avatar mouth-flap
        based on real-time voice amplitude [0.0, 1.0].
        """
        clamped = max(0.0, min(1.0, float(rms_intensity)))

        # 1. Drive Screen Edge HUD
        if self.overlay and hasattr(self.overlay, "set_audio_intensity"):
            try:
                self.overlay.set_audio_intensity(clamped)
            except Exception as e:
                logger.debug(f"Failed to update overlay audio intensity: {e}")

        # 2. Drive Avatar mouth-flap / speaking animation
        if self.avatar_controller and hasattr(self.avatar_controller, "on_audio_amplitude"):
            try:
                self.avatar_controller.on_audio_amplitude(clamped)
            except Exception as e:
                logger.debug(f"Failed to update avatar audio amplitude: {e}")

    def delegate_voice_goal(self, user_text: str) -> VoiceMissionRecord:
        """
        Accepts a user voice intent, immediately utters a fast peer vocal response (<300ms),
        and dispatches background task to the swarm coordinator.
        """
        import uuid
        mission_id = f"v_mission_{uuid.uuid4().hex[:6]}"
        record = VoiceMissionRecord(
            mission_id=mission_id,
            user_prompt=user_text,
            status=BridgeStatus.DELEGATING,
        )

        with self._lock:
            self.status = BridgeStatus.DELEGATING
            self.active_missions[mission_id] = record

        # 1. Immediate vocal peer acknowledgment
        spoken_ack = random.choice(self.CONFIRMATION_PHRASES)
        self.orchestrator.speak_response(spoken_ack)

        # 2. Set HUD to active state
        if self.overlay and hasattr(self.overlay, "set_color_mode"):
            self.overlay.set_color_mode("purple")

        _, hazard = self.world_model.simulate_action("voice_goal", "execute", user_text)
        if hazard.is_hazard:
            self.request_voice_hitl_escalation(mission_id, hazard)
        else:
            self._dispatch_record(record)

        return record

    def _dispatch_record(self, record: VoiceMissionRecord) -> None:
        if self.swarm_coordinator is None:
            return
        from agent.cognitive.goal_decomposer import GoalDecomposer

        try:
            plan = GoalDecomposer().decompose(record.user_prompt)
            with self._lock:
                if record.status == BridgeStatus.HALTED_BY_USER:
                    return
                mission = self.swarm_coordinator.create_mission_from_plan(record.user_prompt, plan)
                record.swarm_mission_id = mission.mission_id
                record.status = self.status = BridgeStatus.RUNNING_MISSION

            def run():
                try:
                    result = self.swarm_coordinator.execute_mission(mission)
                    with self._lock:
                        if record.status != BridgeStatus.RUNNING_MISSION:
                            return
                        record.status = {
                            "COMPLETED": BridgeStatus.COMPLETED,
                            "HALTED": BridgeStatus.HALTED_BY_USER,
                        }.get(result.status, BridgeStatus.FAILED)
                        if record.status == BridgeStatus.COMPLETED and getattr(result, "shared_context", {}).get("execution_mode") == "SIMULATED":
                            record.status = BridgeStatus.SIMULATED
                        self.status = record.status
                except Exception as exc:
                    with self._lock:
                        if record.status == BridgeStatus.RUNNING_MISSION:
                            record.status = self.status = BridgeStatus.FAILED
                            record.error = str(exc)

            threading.Thread(target=run, daemon=True, name=f"voice-{record.mission_id}").start()
        except Exception as exc:
            record.status = self.status = BridgeStatus.FAILED
            record.error = str(exc)

    def on_voice_barge_in(self, event: InterruptionEvent) -> None:
        """
        Triggered when user interrupts Aura with voice.
        Instantly halts running swarm tasks and vocalizes peer confirmation.
        """
        logger.info(f"LiveVoiceBridge: Received barge-in interruption (cut_latency={event.cut_latency_ms:.1f}ms).")

        with self._lock:
            self.status = BridgeStatus.HALTED_BY_USER

            # Stop or halt any active missions
            for record in self.active_missions.values():
                if record.status in (BridgeStatus.RUNNING_MISSION, BridgeStatus.DELEGATING, BridgeStatus.AWAITING_VOICE_HITL):
                    record.status = BridgeStatus.HALTED_BY_USER
                    record.hazard_paused = False
                    record.pending_hazard = None
                    logger.info(f"LiveVoiceBridge: Halted swarm mission {record.mission_id} due to voice barge-in.")

            if self.swarm_coordinator:
                for record in self.active_missions.values():
                    if record.swarm_mission_id and record.status == BridgeStatus.HALTED_BY_USER:
                        self.swarm_coordinator.halt_mission(
                            record.swarm_mission_id, "User voice barge-in interruption"
                        )

        # Vocalize gentle peer halt
        ack = random.choice(self.HALT_PHRASES)
        self.orchestrator.speak_response(ack)

    def request_voice_hitl_escalation(
        self,
        mission_id: str,
        hazard: HazardAssessment,
    ) -> str:
        """
        Escalates high-risk actions to interactive Voice HITL dialogue.
        Pauses swarm mission, shifts HUD to Warning Amber, and poses clarifying question.
        """
        with self._lock:
            self.status = BridgeStatus.AWAITING_VOICE_HITL
            if mission_id in self.active_missions:
                rec = self.active_missions[mission_id]
                rec.hazard_paused = True
                rec.pending_hazard = hazard
                rec.status = BridgeStatus.AWAITING_VOICE_HITL
                if self.swarm_coordinator and rec.swarm_mission_id:
                    self.swarm_coordinator.halt_mission(rec.swarm_mission_id, "Voice safety confirmation")

        # Set HUD to Warning Amber
        if self.overlay and hasattr(self.overlay, "set_color_mode"):
            self.overlay.set_color_mode("amber")

        # Spoken warning to user
        warning_msg = hazard.recommended_voice_warning or (
            f"Cậu ơi, hành động '{hazard.action_label}' có thể gây rủi ro ({hazard.category.value}). "
            "Cậu có muốn tớ tiếp tục không?"
        )
        self.orchestrator.speak_response(warning_msg)
        return warning_msg

    def resolve_voice_hitl(self, mission_id: str, confirmed: bool) -> str:
        """
        Resolves pending voice confirmation based on user response.
        """
        with self._lock:
            if mission_id not in self.active_missions:
                return "Tác vụ không tồn tại."

            rec = self.active_missions[mission_id]
            if not rec.hazard_paused:
                return "Tác vụ không trong trạng thái chờ xác nhận."

            rec.hazard_paused = False
            rec.pending_hazard = None

            if confirmed and rec.swarm_mission_id is not None:
                rec.status = self.status = BridgeStatus.HALTED_BY_USER
                reply = "Tác vụ đã dừng ở bước đang chạy. Tớ cần lập kế hoạch mới trước khi tiếp tục."
            elif confirmed:
                rec.status = BridgeStatus.RUNNING_MISSION
                self.status = BridgeStatus.RUNNING_MISSION
                if self.overlay and hasattr(self.overlay, "set_color_mode"):
                    self.overlay.set_color_mode("purple")
                reply = "Được rồi, tớ tiếp tục thực hiện nhé."
            else:
                rec.status = BridgeStatus.HALTED_BY_USER
                self.status = BridgeStatus.HALTED_BY_USER
                if self.overlay and hasattr(self.overlay, "set_color_mode"):
                    self.overlay.set_color_mode("purple")
                reply = "Tớ đã huỷ hành động đó rồi nhé cậu."

        self.orchestrator.speak_response(reply)
        if confirmed and rec.swarm_mission_id is None:
            self._dispatch_record(rec)
        return reply
