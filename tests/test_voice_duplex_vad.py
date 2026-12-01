"""
Unit and Integration Tests for Component 1:
AURA Full-Duplex Continuous Voice Layer (VAD, Audio Stream & Sub-100ms Barge-In).
Phase 17: Project "Omni-Voice Live & Predictive World Model".
"""

import time
import pytest

from voice.duplex.vad import StreamingVAD, VADState, AudioFrame
from voice.duplex.audio_stream import FullDuplexAudioPipe, MockAudioStream
from voice.duplex.barge_in import BargeInController, InterruptionEvent
from voice.duplex.live_orchestrator import TurnlessLiveOrchestrator, LiveDialogueState


class TestStreamingVAD:
    def test_silence_vs_tone_energy(self):
        vad = StreamingVAD()
        silence_frame = MockAudioStream.generate_silence_pcm(20)
        tone_frame = MockAudioStream.generate_sine_tone_pcm(440.0, 20, amplitude=0.6)

        silence_db, silence_zcr = vad.compute_energy_and_zcr(silence_frame)
        tone_db, tone_zcr = vad.compute_energy_and_zcr(tone_frame)

        assert silence_db < -70.0, f"Silence dBFS should be very low, got {silence_db}"
        assert tone_db > -25.0, f"Tone dBFS should be high, got {tone_db}"
        assert tone_zcr > 0.01, "Tone should have measurable zero crossings"

    def test_vad_state_transitions(self):
        vad = StreamingVAD(onset_frames=3, hangover_frames=3)
        silence_frame = MockAudioStream.generate_silence_pcm(20)
        tone_frame = MockAudioStream.generate_sine_tone_pcm(440.0, 20, amplitude=0.6)

        # Initially silent
        frame = vad.process_frame(silence_frame)
        assert frame.state == VADState.SILENCE
        assert not frame.is_speech

        # Frame 1 of voice: SPEECH_ONSET
        frame = vad.process_frame(tone_frame)
        assert frame.state == VADState.SPEECH_ONSET

        # Frame 2 of voice: SPEECH_ONSET
        frame = vad.process_frame(tone_frame)
        assert frame.state == VADState.SPEECH_ONSET

        # Frame 3 of voice: ACTIVE_SPEECH (onset reached)
        frame = vad.process_frame(tone_frame)
        assert frame.state == VADState.ACTIVE_SPEECH
        assert frame.is_speech is True

        # Frame 4: Silence begins -> HANGOVER
        frame = vad.process_frame(silence_frame)
        assert frame.state == VADState.HANGOVER
        assert frame.is_speech is True  # Hangover still considered speech

        # Frame 5: Still hangover
        frame = vad.process_frame(silence_frame)
        assert frame.state == VADState.HANGOVER

        # Frame 6: Hangover expires -> back to SILENCE
        frame = vad.process_frame(silence_frame)
        assert frame.state == VADState.SILENCE
        assert frame.is_speech is False


class TestFullDuplexAudioStream:
    def test_microphone_stream_buffering(self):
        pipe = FullDuplexAudioPipe()
        pipe.start()

        frame_data = MockAudioStream.generate_sine_tone_pcm(440.0, 20)
        pipe.mic.push_frame(frame_data)
        pipe.mic.push_frame(frame_data)

        assert pipe.mic.buffered_frames == 2
        pulled = pipe.mic.pull_frame()
        assert pulled == frame_data
        assert pipe.mic.buffered_frames == 1

        pipe.stop()
        assert pipe.mic.buffered_frames == 0

    def test_speaker_stream_enqueue_and_cancel(self):
        pipe = FullDuplexAudioPipe()
        chunk = b"\x01\x02\x03\x04" * 160

        for _ in range(5):
            pipe.speaker.enqueue_chunk(chunk)

        assert pipe.speaker.is_playing is True

        # Instant cancel discard
        discarded = pipe.speaker.cancel_playback()
        assert discarded == 5
        assert pipe.speaker.is_playing is False
        assert pipe.speaker.pull_chunk() is None


class TestBargeInController:
    def test_no_cut_when_bot_is_silent(self):
        cut_called = False

        def on_cut():
            nonlocal cut_called
            cut_called = True

        controller = BargeInController(audio_cut_callback=on_cut)
        controller.set_bot_speaking(False)

        tone_frame = AudioFrame(
            pcm_bytes=b"",
            timestamp_ms=0,
            is_speech=True,
            state=VADState.ACTIVE_SPEECH,
        )

        event = controller.process_incoming_frame(tone_frame)
        assert event is None
        assert cut_called is False

    def test_instant_barge_in_cut_when_bot_is_speaking(self):
        audio_cut_called = False
        tts_cancel_called = False

        def on_audio_cut():
            nonlocal audio_cut_called
            audio_cut_called = True

        def on_tts_cancel():
            nonlocal tts_cancel_called
            tts_cancel_called = True

        controller = BargeInController(
            min_interruption_ms=40.0,
            audio_cut_callback=on_audio_cut,
            tts_cancel_callback=on_tts_cancel,
        )
        controller.set_bot_speaking(True, current_text="Tớ đang kiểm tra trạng thái pin...")

        speech_frame = AudioFrame(
            pcm_bytes=b"",
            timestamp_ms=0,
            is_speech=True,
            state=VADState.ACTIVE_SPEECH,
        )

        # Feed frame 1 (onset)
        evt1 = controller.process_incoming_frame(speech_frame)
        time.sleep(0.05)  # 50ms elapsed (> 40ms min threshold)

        # Feed frame 2 (threshold satisfied)
        evt2 = controller.process_incoming_frame(speech_frame)

        assert evt2 is not None
        assert audio_cut_called is True
        assert tts_cancel_called is True
        assert evt2.cut_latency_ms < 50.0  # Cut executed well under 50ms!
        assert controller.is_bot_speaking is False
        assert len(controller.interruptions_history) == 1


class TestTurnlessLiveOrchestrator:
    def test_orchestrator_dialogue_flow(self):
        spoken_replies = []

        def mock_reply(text):
            spoken_replies.append(text)

        orchestrator = TurnlessLiveOrchestrator(fast_voice_reply_fn=mock_reply)

        # Aura speaks
        orchestrator.speak_response("Tớ đang mở mục Bluetooth cho cậu nhé.")
        assert orchestrator.state == LiveDialogueState.AURA_SPEAKING
        assert len(spoken_replies) == 1

        # Simulate user interruption via voice
        tone_frame = MockAudioStream.generate_sine_tone_pcm(440.0, 20, amplitude=0.7)
        # Advance through onset
        for _ in range(3):
            orchestrator.handle_incoming_audio_frame(tone_frame)
        time.sleep(0.09)
        orchestrator.handle_incoming_audio_frame(tone_frame)

        # Barge-in should have tripped state
        assert orchestrator.state in (LiveDialogueState.INTERRUPTED, LiveDialogueState.USER_SPEAKING)
        ack = orchestrator.trigger_interruption_acknowledgment()
        assert any(w in ack for w in ["Ừ", "tớ", "cậu"])
