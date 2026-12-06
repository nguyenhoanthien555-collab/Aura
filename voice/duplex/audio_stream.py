"""
Full-Duplex Bidirectional Audio Pipe.
Phase 17: Project "Omni-Voice Live & Predictive World Model".

Decouples capture from playback. Provides continuous non-blocking circular buffers
with acoustic ducking and instantaneous sample-level discard on interruption.
Enhanced with thread-safe Rust-accelerated AudioRingBuffer.
"""

from __future__ import annotations

import collections
import threading
import time
from typing import Callable, Deque, List, Optional, Tuple

try:
    from duplex_rs import AudioRingBuffer
except ImportError:
    try:
        from voice.duplex.vad import AudioRingBuffer
    except ImportError:
        AudioRingBuffer = None


class MicrophoneStream:
    """Continuous audio capture stream providing frames to VAD and speech recognition."""

    def __init__(self, max_buffer_frames: int = 500):
        self._max_buffer_frames = max_buffer_frames
        self._lock = threading.RLock()
        self._is_active = False
        if AudioRingBuffer is not None:
            self._ring = AudioRingBuffer(max_buffer_frames=max_buffer_frames)
            self._buffer = collections.deque(maxlen=max_buffer_frames)
        else:
            self._ring = None
            self._buffer = collections.deque(maxlen=max_buffer_frames)

    @property
    def ring(self) -> Optional[object]:
        """Underlying AudioRingBuffer instance (Rust or pure Python fallback)."""
        return self._ring

    def start(self) -> None:
        with self._lock:
            self._is_active = True

    def stop(self) -> None:
        with self._lock:
            self._is_active = False
            self.clear()

    def push_frame(self, pcm_bytes: bytes) -> None:
        """Push a raw 20ms PCM frame into the ring buffer."""
        with self._lock:
            if self._is_active:
                if self._ring is not None:
                    self._ring.push_frame(pcm_bytes)
                else:
                    self._buffer.append(pcm_bytes)

    def push_bytes(self, pcm_bytes: bytes) -> int:
        """Push arbitrary byte chunks into the ring buffer. Returns number of samples added."""
        with self._lock:
            if self._is_active:
                if self._ring is not None:
                    return self._ring.push_bytes(pcm_bytes)
                else:
                    self._buffer.append(pcm_bytes)
                    return len(pcm_bytes) // 2
            return 0

    def pull_frame(self) -> Optional[bytes]:
        """Pull the next chronological frame from the buffer, or None if empty."""
        with self._lock:
            if self._ring is not None:
                return self._ring.pull_frame()
            if self._buffer:
                return self._buffer.popleft()
            return None

    def pop_frame_and_analyze(self, num_bytes: Optional[int] = None) -> Optional[Tuple[bytes, float, float]]:
        """Pull frame and compute energy/zcr in a single pass."""
        with self._lock:
            if self._ring is not None and hasattr(self._ring, "pop_frame_and_analyze"):
                return self._ring.pop_frame_and_analyze(num_bytes)
            frame = self.pull_frame()
            if frame is None:
                return None
            from voice.duplex.vad import compute_energy_and_zcr
            rms_db, zcr = compute_energy_and_zcr(frame)
            return frame, rms_db, zcr

    def clear(self) -> None:
        with self._lock:
            if self._ring is not None:
                self._ring.clear()
            self._buffer.clear()

    @property
    def buffered_frames(self) -> int:
        with self._lock:
            if self._ring is not None:
                return self._ring.buffered_frames
            return len(self._buffer)

    @property
    def buffered_samples(self) -> int:
        with self._lock:
            if self._ring is not None and hasattr(self._ring, "buffered_samples"):
                return self._ring.buffered_samples
            return len(self._buffer) * 320


class SpeakerStream:
    """
    Playback stream queueing synthesized audio frames.
    Supports instant sample-level cancellation and acoustic ducking.
    """

    def __init__(self):
        self._queue: Deque[bytes] = collections.deque()
        self._lock = threading.RLock()
        self._is_playing = False
        self._ducking_factor = 1.0  # 1.0 = normal, 0.2 = ducked

    def enqueue_chunk(self, pcm_bytes: bytes) -> None:
        with self._lock:
            self._queue.append(pcm_bytes)
            self._is_playing = True

    def pull_chunk(self) -> Optional[bytes]:
        with self._lock:
            if self._queue:
                chunk = self._queue.popleft()
                if not self._queue:
                    self._is_playing = False
                return chunk
            self._is_playing = False
            return None

    def cancel_playback(self) -> int:
        """Instant hard stop: empties all queued playback frames. Returns discarded count."""
        with self._lock:
            discarded = len(self._queue)
            self._queue.clear()
            self._is_playing = False
            return discarded

    def set_ducking(self, ducked: bool) -> None:
        with self._lock:
            self._ducking_factor = 0.2 if ducked else 1.0

    @property
    def is_playing(self) -> bool:
        with self._lock:
            return self._is_playing or len(self._queue) > 0


class FullDuplexAudioPipe:
    """
    Unified manager governing simultaneous microphone ingestion and speaker playback.
    """

    def __init__(self):
        self.mic = MicrophoneStream()
        self.speaker = SpeakerStream()
        self._lock = threading.RLock()
        self.running = False

    def start(self) -> None:
        with self._lock:
            self.mic.start()
            self.running = True

    def stop(self) -> None:
        with self._lock:
            self.running = False
            self.mic.stop()
            self.speaker.cancel_playback()


class MockAudioStream:
    """
    Test helper feeding scripted synthetic frames into MicrophoneStream
    for deterministic evaluation of VAD, speech onset, and barge-in.
    """

    @staticmethod
    def generate_sine_tone_pcm(
        freq_hz: float = 440.0,
        duration_ms: int = 20,
        sample_rate: int = 16000,
        amplitude: float = 0.5,
    ) -> bytes:
        """Generate a 20ms sine tone matching typical vocal formant energy."""
        import math
        import struct

        num_samples = int(sample_rate * (duration_ms / 1000.0))
        samples = []
        for i in range(num_samples):
            val = math.sin(2.0 * math.pi * freq_hz * (i / sample_rate))
            # Scale to 16-bit integer
            int_val = int(val * amplitude * 32767.0)
            int_val = max(-32768, min(32767, int_val))
            samples.append(int_val)

        return struct.pack(f"<{num_samples}h", *samples)

    @staticmethod
    def generate_silence_pcm(duration_ms: int = 20, sample_rate: int = 16000) -> bytes:
        """Generate 20ms digital silence."""
        num_samples = int(sample_rate * (duration_ms / 1000.0))
        return b"\x00" * (num_samples * 2)
