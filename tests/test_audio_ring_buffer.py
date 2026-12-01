"""
Unit tests for AudioRingBuffer in duplex_rs and voice.duplex.
Validates thread-safe audio buffering, arbitrary chunk sizes, odd-byte residual buffering,
fixed-size frame popping, streaming VAD analysis, and pure Python fallback parity.
"""

import threading
import time
import pytest
from typing import Type

from duplex_rs import AudioRingBuffer, PurePythonAudioRingBuffer, compute_energy_and_zcr
from voice.duplex.audio_stream import MicrophoneStream, MockAudioStream


@pytest.mark.parametrize("buffer_cls", [AudioRingBuffer, PurePythonAudioRingBuffer])
class TestAudioRingBuffer:
    def test_arbitrary_byte_chunks_and_residual_bytes(self, buffer_cls: Type):
        buf = buffer_cls(capacity_samples=1000, default_frame_samples=320, sample_rate=16000)
        assert buf.buffered_samples == 0
        assert buf.buffered_bytes == 0
        assert buf.buffered_frames == 0
        assert buf.is_empty is True

        # Push 3 bytes: 1 sample (2 bytes) + 1 residual byte
        pushed1 = buf.push_bytes(b"\x01\x02\x03")
        assert pushed1 == 1
        assert buf.buffered_samples == 1
        assert buf.buffered_bytes == 2
        assert buf.is_empty is False

        # Push 3 more bytes: [0x04, 0x05, 0x06]
        # Residual 0x03 + 0x04 = sample 2
        # 0x05 + 0x06 = sample 3
        pushed2 = buf.push_bytes(b"\x04\x05\x06")
        assert pushed2 == 2
        assert buf.buffered_samples == 3
        assert buf.buffered_bytes == 6

        # Pop 2 samples (4 bytes)
        frame = buf.pop_frame(4)
        assert frame == b"\x01\x02\x03\x04"
        assert buf.buffered_samples == 1

        # Pop remaining 1 sample (2 bytes)
        frame2 = buf.pop_frame(2)
        assert frame2 == b"\x05\x06"
        assert buf.buffered_samples == 0
        assert buf.pop_frame(2) is None

    def test_pop_fixed_20ms_frames(self, buffer_cls: Type):
        # 320 samples = 640 bytes for 20ms @ 16kHz
        buf = buffer_cls(max_buffer_frames=10, default_frame_samples=320)

        # Push 1000 bytes (500 samples)
        data = b"\x10\x20" * 250
        buf.push_bytes(data)

        assert buf.buffered_samples == 250
        # Not yet 320 samples
        assert buf.pop_frame() is None

        # Push another 1000 bytes (500 samples) -> 750 samples total
        buf.push_bytes(data)
        assert buf.buffered_samples == 500
        assert buf.buffered_frames == 1

        # Pop frame 1 (640 bytes / 320 samples)
        f1 = buf.pop_frame()
        assert f1 is not None
        assert len(f1) == 640
        assert buf.buffered_samples == 180
        assert buf.buffered_frames == 0

        # Cannot pop second frame yet
        assert buf.pop_frame() is None

        # Push 140 samples (280 bytes) -> 320 samples total
        buf.push_bytes(b"\x30\x40" * 140)
        assert buf.buffered_samples == 320
        f2 = buf.pop_frame()
        assert f2 is not None
        assert len(f2) == 640
        assert buf.buffered_samples == 0

    def test_capacity_eviction_ring_behavior(self, buffer_cls: Type):
        # Capacity = 4 samples (8 bytes)
        buf = buffer_cls(capacity_samples=4, default_frame_samples=2)

        # Push 6 samples: 1, 2, 3, 4, 5, 6
        import struct
        data = struct.pack("<6h", 1, 2, 3, 4, 5, 6)
        buf.push_bytes(data)

        # Oldest 2 samples (1, 2) should be discarded
        assert buf.buffered_samples == 4
        popped = buf.pop_frame(8)
        assert popped is not None
        samples = struct.unpack("<4h", popped)
        assert samples == (3, 4, 5, 6)

    def test_streaming_vad_analysis(self, buffer_cls: Type):
        # 3 onset frames, 3 hangover frames
        buf = buffer_cls(
            capacity_samples=5000,
            default_frame_samples=320,
            onset_frames=3,
            hangover_frames=3,
        )

        silence_frame = MockAudioStream.generate_silence_pcm(20)
        tone_frame = MockAudioStream.generate_sine_tone_pcm(440.0, 20, amplitude=0.6)

        # 1. Silence
        buf.push_bytes(silence_frame)
        res = buf.process_vad_frame()
        assert res is not None
        _, rms_db, zcr, is_speech, state = res
        assert state == "SILENCE"
        assert not is_speech

        # 2. Tone frame 1 -> SPEECH_ONSET
        buf.push_bytes(tone_frame)
        res = buf.process_vad_frame()
        assert res is not None
        assert res[4] == "SPEECH_ONSET"

        # 3. Tone frame 2 -> SPEECH_ONSET
        buf.push_bytes(tone_frame)
        res = buf.process_vad_frame()
        assert res is not None
        assert res[4] == "SPEECH_ONSET"

        # 4. Tone frame 3 -> ACTIVE_SPEECH
        buf.push_bytes(tone_frame)
        res = buf.process_vad_frame()
        assert res is not None
        assert res[4] == "ACTIVE_SPEECH"
        assert res[3] is True

        # 5. Silence frame 1 -> HANGOVER
        buf.push_bytes(silence_frame)
        res = buf.process_vad_frame()
        assert res is not None
        assert res[4] == "HANGOVER"
        assert res[3] is True

        # 6. Silence frame 2 -> HANGOVER
        buf.push_bytes(silence_frame)
        res = buf.process_vad_frame()
        assert res is not None
        assert res[4] == "HANGOVER"

        # 7. Silence frame 3 -> SILENCE (hangover expired)
        buf.push_bytes(silence_frame)
        res = buf.process_vad_frame()
        assert res is not None
        assert res[4] == "SILENCE"
        assert res[3] is False

    def test_thread_safety_concurrent_push_pop(self, buffer_cls: Type):
        buf = buffer_cls(capacity_samples=50000, default_frame_samples=320)
        chunk = b"\x01\x02" * 50  # 100 bytes = 50 samples
        stop_event = threading.Event()
        popped_count = [0]

        def producer():
            for _ in range(200):
                buf.push_bytes(chunk)
                time.sleep(0.0001)

        def consumer():
            while not stop_event.is_set() or buf.buffered_samples > 0:
                frame = buf.pop_frame(100)
                if frame is not None:
                    popped_count[0] += 1
                time.sleep(0.0001)

        t_prod = threading.Thread(target=producer)
        t_cons = threading.Thread(target=consumer)

        t_prod.start()
        t_cons.start()

        t_prod.join()
        stop_event.set()
        t_cons.join()

        assert popped_count[0] > 0
        assert buf.capacity == 50000


class TestMicrophoneStreamIntegration:
    def test_microphone_stream_arbitrary_chunk_ingestion(self):
        stream = MicrophoneStream(max_buffer_frames=100)
        stream.start()

        tone = MockAudioStream.generate_sine_tone_pcm(440.0, 20)  # 640 bytes

        # Push arbitrary non-frame-aligned chunks (e.g. 200 bytes, 200 bytes, 240 bytes)
        stream.push_bytes(tone[:200])
        assert stream.buffered_frames == 0

        stream.push_bytes(tone[200:400])
        assert stream.buffered_frames == 0

        stream.push_bytes(tone[400:])
        assert stream.buffered_frames == 1

        pulled = stream.pull_frame()
        assert pulled == tone
        assert stream.buffered_frames == 0

        stream.stop()
        assert stream.buffered_frames == 0

    def test_microphone_stream_pop_and_analyze(self):
        stream = MicrophoneStream(max_buffer_frames=10)
        stream.start()

        tone = MockAudioStream.generate_sine_tone_pcm(440.0, 20, amplitude=0.5)
        stream.push_frame(tone)

        res = stream.pop_frame_and_analyze()
        assert res is not None
        frame, rms_db, zcr = res
        assert frame == tone
        assert rms_db > -30.0
        assert zcr > 0.01

        stream.stop()
