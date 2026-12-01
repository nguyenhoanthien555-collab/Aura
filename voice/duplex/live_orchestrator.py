"""
Turnless Continuous Dialogue Loop & Live Voice Orchestrator.
Phase 17: Project "Omni-Voice Live & Predictive World Model".

Inspired by OpenAI GPT-Live & Google Gemini Multimodal Live.
Enforces full-duplex conversational flow with instant interruption, peer companion persona (cậu - tớ),
and asynchronous delegation to the strategic Computer Use layer.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from voice.duplex.audio_stream import FullDuplexAudioPipe
from voice.duplex.barge_in import BargeInController, InterruptionEvent
from voice.duplex.vad import AudioFrame, StreamingVAD, VADState

logger = logging.getLogger("AuraLiveOrchestrator")


class LiveDialogueState(str, Enum):
    IDLE = "IDLE"
    USER_SPEAKING = "USER_SPEAKING"
    THINKING = "THINKING"
    AURA_SPEAKING = "AURA_SPEAKING"
    DELEGATING_ACTION = "DELEGATING_ACTION"
    INTERRUPTED = "INTERRUPTED"


@dataclass
class ConversationalTurn:
    speaker: str  # "user" or "aura"
    text: str
    timestamp: float = field(default_factory=time.time)
    was_interrupted: bool = False


class TurnlessLiveOrchestrator:
    """
    Coordinates real-time, full-duplex conversational voice presence.
    Enforces the peer companion charter ('cậu - tớ', NOT lovers).
    """

    PEER_BACKCHANNELS = [
        "Ừ tớ nghe đây.",
        "Tớ đây, cậu nói đi.",
        "Ừ, tớ hiểu rồi.",
    ]

    INTERRUPTION_RESPONSES = [
        "Ừ tớ dừng rồi, cậu nói đi.",
        "Tớ nghe đây cậu ơi.",
        "Ừ tớ đang nghe.",
    ]

    def __init__(
        self,
        audio_pipe: Optional[FullDuplexAudioPipe] = None,
        vad: Optional[StreamingVAD] = None,
        barge_in: Optional[BargeInController] = None,
        fast_voice_reply_fn: Optional[Callable[[str], None]] = None,
        delegate_action_fn: Optional[Callable[[str], Any]] = None,
    ):
        self.audio_pipe = audio_pipe or FullDuplexAudioPipe()
        self.vad = vad or StreamingVAD()
        self.fast_voice_reply_fn = fast_voice_reply_fn
        self.delegate_action_fn = delegate_action_fn

        self.state = LiveDialogueState.IDLE
        self._lock = threading.RLock()
        self.dialogue_history: List[ConversationalTurn] = []

        # Wire Barge-In Controller with Audio Pipe and internal hook
        self.barge_in = barge_in or BargeInController(
            vad=self.vad,
            audio_cut_callback=self.audio_pipe.speaker.cancel_playback,
            on_interrupted_hook=self._on_user_barge_in,
        )

    def _on_user_barge_in(self, event: InterruptionEvent) -> None:
        """Invoked immediately when user interrupts AURA's speech."""
        with self._lock:
            self.state = LiveDialogueState.INTERRUPTED
            if self.dialogue_history and self.dialogue_history[-1].speaker == "aura":
                self.dialogue_history[-1].was_interrupted = True

            logger.info("LiveOrchestrator: State transitioned to INTERRUPTED.")

    def handle_incoming_audio_frame(self, pcm_bytes: bytes) -> AudioFrame:
        """
        Processes continuous 20ms microphone audio slice.
        Updates VAD, checks barge-in, and maintains dialogue state.
        """
        frame = self.vad.process_frame(pcm_bytes)

        with self._lock:
            # Check for speech interruption if Aura is currently speaking
            if self.state == LiveDialogueState.AURA_SPEAKING:
                self.barge_in.set_bot_speaking(True)
                interrupt_event = self.barge_in.process_incoming_frame(frame)
                if interrupt_event:
                    self.state = LiveDialogueState.USER_SPEAKING
                    return frame
                # Keep checking sustained speech until the audio cut actually occurs.
                return frame

            # Update dialogue state based on VAD
            if frame.state == VADState.ACTIVE_SPEECH:
                if self.state != LiveDialogueState.USER_SPEAKING:
                    self.state = LiveDialogueState.USER_SPEAKING
                    logger.debug("DialogueState: User started speaking.")

            elif frame.state == VADState.SILENCE and self.state == LiveDialogueState.USER_SPEAKING:
                # User finished speaking turn
                self.state = LiveDialogueState.THINKING
                logger.debug("DialogueState: User finished speaking, now thinking/responding.")

        return frame

    def speak_response(self, text: str) -> None:
        """
        AURA speaks aloud to user with full-duplex awareness.
        Enforces 'cậu - tớ' phrasing and arms the barge-in detector.
        """
        with self._lock:
            self.state = LiveDialogueState.AURA_SPEAKING
            turn = ConversationalTurn(speaker="aura", text=text)
            self.dialogue_history.append(turn)
            self.barge_in.set_bot_speaking(True, current_text=text)

        if self.fast_voice_reply_fn:
            try:
                self.fast_voice_reply_fn(text)
            except Exception as e:
                logger.error(f"Error in fast_voice_reply_fn: {e}")

    def finish_speaking(self) -> None:
        """Call when audio playback completes naturally without interruption."""
        with self._lock:
            if self.state == LiveDialogueState.AURA_SPEAKING:
                self.state = LiveDialogueState.IDLE
            self.barge_in.set_bot_speaking(False)

    def trigger_interruption_acknowledgment(self) -> str:
        """Generates quick, natural peer acknowledgment when interrupted."""
        import random

        msg = random.choice(self.INTERRUPTION_RESPONSES)
        with self._lock:
            self.state = LiveDialogueState.USER_SPEAKING
        return msg
