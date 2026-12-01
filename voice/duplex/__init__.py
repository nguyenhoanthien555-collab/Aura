"""
AURA Full-Duplex Continuous Voice Interaction Suite.
Phase 17: Project "Omni-Voice Live & Predictive World Model".

Inspired by OpenAI GPT-Live & Google Gemini Multimodal Live.
Provides streaming VAD, full-duplex audio buffers, sub-100ms barge-in interruption,
and turnless continuous dialogue coordination.
"""

from voice.duplex.vad import StreamingVAD, VADState, AudioFrame, compute_energy_and_zcr
from voice.duplex.audio_stream import (
    FullDuplexAudioPipe,
    MockAudioStream,
    MicrophoneStream,
    SpeakerStream,
    AudioRingBuffer,
)
from voice.duplex.barge_in import BargeInController, InterruptionEvent
from voice.duplex.live_orchestrator import TurnlessLiveOrchestrator

__all__ = [
    "compute_energy_and_zcr",
    "AudioRingBuffer",
    "StreamingVAD",
    "VADState",
    "AudioFrame",
    "FullDuplexAudioPipe",
    "MockAudioStream",
    "MicrophoneStream",
    "SpeakerStream",
    "BargeInController",
    "InterruptionEvent",
    "TurnlessLiveOrchestrator",
]
