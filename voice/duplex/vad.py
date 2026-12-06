"""
Streaming Voice Activity Detection (VAD) Engine.
Phase 17: Full-Duplex Continuous Voice Interaction.

Operates on continuous 20ms frames (16kHz, 16-bit mono PCM = 320 samples = 640 bytes).
Calculates normalized RMS energy and Zero-Crossing Rate (ZCR) with adaptive noise floor estimation
and hangover smoothing, eliminating unnatural turn-taking delays.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from enum import Enum
from typing import List, Optional


class VADState(str, Enum):
    SILENCE = "SILENCE"
    SPEECH_ONSET = "SPEECH_ONSET"
    ACTIVE_SPEECH = "ACTIVE_SPEECH"
    HANGOVER = "HANGOVER"


@dataclass
class AudioFrame:
    """A single discrete time-slice of audio (typically 20ms)."""

    pcm_bytes: bytes
    timestamp_ms: float
    sample_rate: int = 16000
    rms_db: float = -96.0
    zcr: float = 0.0
    is_speech: bool = False
    state: VADState = VADState.SILENCE


try:
    from duplex_rs import compute_energy_and_zcr as _rust_compute_energy_and_zcr, AudioRingBuffer

    def compute_energy_and_zcr(pcm_bytes: bytes) -> tuple[float, float]:
        """Compute RMS energy in dBFS and Zero-Crossing Rate (Rust accelerated)."""
        try:
            return _rust_compute_energy_and_zcr(pcm_bytes)
        except Exception:
            num_samples = len(pcm_bytes) // 2
            if num_samples == 0:
                return -96.0, 0.0

            # Unpack 16-bit signed integers
            samples = struct.unpack(f"<{num_samples}h", pcm_bytes[: num_samples * 2])

            # RMS Energy
            sum_sq = sum(s * s for s in samples)
            mean_sq = sum_sq / num_samples
            rms = math.sqrt(mean_sq)

            if rms > 0:
                # 32767 is max amplitude for 16-bit signed PCM
                rms_db = 20.0 * math.log10(rms / 32768.0)
            else:
                rms_db = -96.0

            # Zero-Crossing Rate
            crossings = 0
            for i in range(1, num_samples):
                if (samples[i] >= 0 and samples[i - 1] < 0) or (samples[i] < 0 and samples[i - 1] >= 0):
                    crossings += 1
            zcr = crossings / float(num_samples)

            return rms_db, zcr
except ImportError:
    AudioRingBuffer = None

    def compute_energy_and_zcr(pcm_bytes: bytes) -> tuple[float, float]:
        """Compute RMS energy in dBFS and Zero-Crossing Rate."""
        num_samples = len(pcm_bytes) // 2
        if num_samples == 0:
            return -96.0, 0.0

        # Unpack 16-bit signed integers
        samples = struct.unpack(f"<{num_samples}h", pcm_bytes[: num_samples * 2])

        # RMS Energy
        sum_sq = sum(s * s for s in samples)
        mean_sq = sum_sq / num_samples
        rms = math.sqrt(mean_sq)

        if rms > 0:
            # 32767 is max amplitude for 16-bit signed PCM
            rms_db = 20.0 * math.log10(rms / 32768.0)
        else:
            rms_db = -96.0

        # Zero-Crossing Rate
        crossings = 0
        for i in range(1, num_samples):
            if (samples[i] >= 0 and samples[i - 1] < 0) or (samples[i] < 0 and samples[i - 1] >= 0):
                crossings += 1
        zcr = crossings / float(num_samples)

        return rms_db, zcr


class StreamingVAD:
    """
    Low-latency, frame-by-frame streaming voice activity detector.
    """

    def __init__(
        self,
        sample_rate: int = 16000,
        frame_duration_ms: int = 20,
        speech_threshold_db: float = -38.0,
        zcr_speech_min: float = 0.03,
        zcr_speech_max: float = 0.65,
        onset_frames: int = 3,       # 3 * 20ms = 60ms sustained energy to trigger ONSET
        hangover_frames: int = 15,   # 15 * 20ms = 300ms hangover to absorb inter-word pauses
        noise_adapt_rate: float = 0.05,
    ):
        self.sample_rate = sample_rate
        self.frame_duration_ms = frame_duration_ms
        self.frame_samples = int(sample_rate * (frame_duration_ms / 1000.0))
        self.frame_bytes = self.frame_samples * 2  # 16-bit PCM = 2 bytes per sample

        self.speech_threshold_db = speech_threshold_db
        self.zcr_speech_min = zcr_speech_min
        self.zcr_speech_max = zcr_speech_max
        self.onset_frames = onset_frames
        self.hangover_frames = hangover_frames
        self.noise_adapt_rate = noise_adapt_rate

        self.current_state = VADState.SILENCE
        self._consecutive_speech_frames = 0
        self._hangover_counter = 0
        self._noise_floor_db = -55.0
        self._total_frames_processed = 0

    def compute_energy_and_zcr(self, pcm_bytes: bytes) -> tuple[float, float]:
        """Compute RMS energy in dBFS and Zero-Crossing Rate."""
        return compute_energy_and_zcr(pcm_bytes)

    def process_frame(self, pcm_bytes: bytes, timestamp_ms: Optional[float] = None) -> AudioFrame:
        """
        Process a single 20ms audio frame and update the VAD state machine.
        """
        if timestamp_ms is None:
            timestamp_ms = self._total_frames_processed * self.frame_duration_ms

        self._total_frames_processed += 1

        rms_db, zcr = self.compute_energy_and_zcr(pcm_bytes)

        # Dynamic threshold based on adaptive noise floor
        dynamic_threshold = max(self.speech_threshold_db, self._noise_floor_db + 12.0)
        has_energy = rms_db > dynamic_threshold
        has_vocal_zcr = self.zcr_speech_min <= zcr <= self.zcr_speech_max
        frame_is_voice = has_energy and has_vocal_zcr

        # State transitions
        if self.current_state == VADState.SILENCE:
            if frame_is_voice:
                self._consecutive_speech_frames += 1
                if self._consecutive_speech_frames >= self.onset_frames:
                    self.current_state = VADState.ACTIVE_SPEECH
                else:
                    self.current_state = VADState.SPEECH_ONSET
            else:
                self._consecutive_speech_frames = 0
                # Adapt noise floor slowly during silence
                self._noise_floor_db = (
                    (1.0 - self.noise_adapt_rate) * self._noise_floor_db
                    + self.noise_adapt_rate * rms_db
                )

        elif self.current_state == VADState.SPEECH_ONSET:
            if frame_is_voice:
                self._consecutive_speech_frames += 1
                if self._consecutive_speech_frames >= self.onset_frames:
                    self.current_state = VADState.ACTIVE_SPEECH
            else:
                self._consecutive_speech_frames = 0
                self.current_state = VADState.SILENCE

        elif self.current_state == VADState.ACTIVE_SPEECH:
            if frame_is_voice:
                self._hangover_counter = 0
            else:
                self.current_state = VADState.HANGOVER
                self._hangover_counter = 1

        elif self.current_state == VADState.HANGOVER:
            if frame_is_voice:
                self.current_state = VADState.ACTIVE_SPEECH
                self._hangover_counter = 0
            else:
                self._hangover_counter += 1
                if self._hangover_counter >= self.hangover_frames:
                    self.current_state = VADState.SILENCE
                    self._consecutive_speech_frames = 0
                    self._hangover_counter = 0

        is_speech = self.current_state in (VADState.SPEECH_ONSET, VADState.ACTIVE_SPEECH, VADState.HANGOVER)

        return AudioFrame(
            pcm_bytes=pcm_bytes,
            timestamp_ms=timestamp_ms,
            sample_rate=self.sample_rate,
            rms_db=round(rms_db, 2),
            zcr=round(zcr, 3),
            is_speech=is_speech,
            state=self.current_state,
        )

    def reset(self) -> None:
        """Reset state machine counters."""
        self.current_state = VADState.SILENCE
        self._consecutive_speech_frames = 0
        self._hangover_counter = 0
        self._total_frames_processed = 0
