"""
Sub-100ms Barge-In Arbitrator & Interruption Controller.
Phase 17: Project "Omni-Voice Live & Predictive World Model".

Detects user speech onset while AURA is actively speaking, executing an instant
audio hard-cut (<80ms) and yielding conversational floor without leftover sentence bleed.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional

from voice.duplex.vad import AudioFrame, StreamingVAD, VADState

logger = logging.getLogger("AuraBargeIn")


@dataclass
class InterruptionEvent:
    """Record of a verified user interruption event."""

    event_id: str
    timestamp: float
    user_speech_duration_ms: float
    cut_latency_ms: float
    interrupted_text_snippet: str = ""
    resumed_dialogue_floor: str = "user"


class BargeInController:
    """
    Arbitrates the conversational floor in full-duplex voice streams.
    """

    def __init__(
        self,
        vad: Optional[StreamingVAD] = None,
        min_interruption_ms: float = 80.0,  # Sustained speech needed to confirm deliberate interruption
        tts_cancel_callback: Optional[Callable[[], None]] = None,
        audio_cut_callback: Optional[Callable[[], None]] = None,
        on_interrupted_hook: Optional[Callable[[InterruptionEvent], None]] = None,
    ):
        self.vad = vad or StreamingVAD()
        self.min_interruption_ms = min_interruption_ms
        self.tts_cancel_callback = tts_cancel_callback
        self.audio_cut_callback = audio_cut_callback
        self.on_interrupted_hook = on_interrupted_hook

        self._lock = threading.RLock()
        self.is_bot_speaking = False
        self.active_bot_text = ""
        self._user_speech_start_time: Optional[float] = None
        self.interruptions_history: List[InterruptionEvent] = []

    def set_bot_speaking(self, speaking: bool, current_text: str = "") -> None:
        """Inform controller whether AURA is currently outputting speech."""
        with self._lock:
            self.is_bot_speaking = speaking
            self.active_bot_text = current_text
            if not speaking:
                self._user_speech_start_time = None

    def process_incoming_frame(self, frame: AudioFrame) -> Optional[InterruptionEvent]:
        """
        Evaluate incoming microphone frame.
        If bot is speaking and user voice exceeds threshold, trigger instantaneous barge-in.
        """
        now = time.perf_counter()
        with self._lock:
            if not self.is_bot_speaking:
                self._user_speech_start_time = None
                return None

            # Check if VAD indicates user voice activity
            if frame.is_speech or frame.state == VADState.ACTIVE_SPEECH:
                if self._user_speech_start_time is None:
                    self._user_speech_start_time = now

                duration_ms = (now - self._user_speech_start_time) * 1000.0

                if duration_ms >= self.min_interruption_ms:
                    cut_start = time.perf_counter()

                    # 1. Execute Instant Audio Hard Cut
                    if self.audio_cut_callback:
                        try:
                            self.audio_cut_callback()
                        except Exception as ex:
                            logger.error(f"Error in audio cut callback: {ex}")

                    # 2. Flush in-flight TTS queue and synthesis worker
                    if self.tts_cancel_callback:
                        try:
                            self.tts_cancel_callback()
                        except Exception as ex:
                            logger.error(f"Error in TTS cancel callback: {ex}")

                    cut_latency_ms = (time.perf_counter() - cut_start) * 1000.0

                    # 3. Create Interruption Event
                    event = InterruptionEvent(
                        event_id=f"cut_{int(time.time() * 1000)}",
                        timestamp=time.time(),
                        user_speech_duration_ms=round(duration_ms, 1),
                        cut_latency_ms=round(cut_latency_ms, 2),
                        interrupted_text_snippet=self.active_bot_text[:60],
                        resumed_dialogue_floor="user",
                    )
                    self.interruptions_history.append(event)
                    self.is_bot_speaking = False
                    self._user_speech_start_time = None

                    logger.info(
                        f"⚡ Barge-in interruption triggered! Speech duration: {event.user_speech_duration_ms}ms, "
                        f"Cut latency: {event.cut_latency_ms}ms"
                    )

                    # 4. Trigger external hook
                    if self.on_interrupted_hook:
                        try:
                            self.on_interrupted_hook(event)
                        except Exception as ex:
                            logger.error(f"Error in on_interrupted hook: {ex}")

                    return event
            else:
                # Silence or non-speech reset onset counter
                self._user_speech_start_time = None
                return None
