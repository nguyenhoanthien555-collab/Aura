"""
Speech to text engine.

Coordinates a microphone and a provider, and announces what it heard on
the event bus. It owns no audio code of its own and no model - both are
injected, so the engine itself is fully testable with a mock pair.

Three listening modes, all built on the same primitive:

    listen_once()        one utterance, then return   (push to talk)
    listen_continuous()  utterance after utterance     (always on)
    wake word            continuous, but only forwards after the phrase
"""

from typing import Callable, Protocol, runtime_checkable

from core.logger import logger
from events.types import InputActivityStartedEvent, ListeningEvent, TranscriptEvent
from voice.stt.microphone import (
    DEFAULT_RECORD_SECONDS,
    Microphone,
    MockMicrophone,
)
from voice.stt.provider import AudioChunk, SpeechToTextProvider


@runtime_checkable
class WakeWord(Protocol):
    """Decides whether a transcript was addressed to Aura."""

    def matches(self, text: str) -> bool:
        ...

    def strip(self, text: str) -> str:
        ...


class KeywordWakeWord:
    """
    Plain substring wake word.

    Deliberately not an audio model: it runs on the transcript, after
    transcription, so it needs no extra dependency and no training. A
    real acoustic detector can replace it later by satisfying WakeWord.
    """

    def __init__(self, phrases: list[str] | None = None):

        self.phrases = [
            phrase.lower().strip()
            for phrase in (phrases or ["aura"])
            if phrase.strip()
        ]

    def matches(self, text: str) -> bool:

        lowered = text.lower()

        return any(phrase in lowered for phrase in self.phrases)

    def strip(self, text: str) -> str:
        """Remove the wake phrase so the brain sees only the request."""

        result = text

        for phrase in self.phrases:

            lowered = result.lower()
            index = lowered.find(phrase)

            if index != -1:
                result = result[:index] + result[index + len(phrase):]

        return result.strip(" ,.:;!?-").strip()


class SpeechToTextEngine:

    def __init__(
        self,
        provider: SpeechToTextProvider,
        microphone: Microphone | None = None,
        events=None,
        wake_word: WakeWord | None = None,
        record_seconds: float = DEFAULT_RECORD_SECONDS,
        enabled: bool = True,
        interrupt_threshold: float | None = None,
    ):

        self.provider = provider
        self.microphone = microphone or MockMicrophone()
        self.events = events
        self.wake_word = wake_word
        self.record_seconds = record_seconds
        self.enabled = enabled
        self.interrupt_threshold = (
            float(interrupt_threshold)
            if (
                type(interrupt_threshold) in (float, int)
                and 0 < interrupt_threshold <= 1
            )
            else None
        )

        self._stop = False
        self._stop_generation = 0

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------

    def is_available(self) -> bool:
        """
        True when this engine can actually produce a transcript.

        Providers and microphones are not required to implement
        `is_available`; anything that omits it is assumed to work.
        """

        if not self.enabled:
            return False

        return (
            self._probe(self.microphone)
            and self._probe(self.provider)
        )

    @staticmethod
    def _probe(component) -> bool:

        check = getattr(component, "is_available", None)

        if check is None:
            return True

        try:
            return bool(check())
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Listening
    # ------------------------------------------------------------------

    def transcribe(self, audio: AudioChunk) -> str:
        """
        Transcribe audio that was captured elsewhere.

        A provider failure yields an empty transcript rather than an
        exception - a misheard turn should not end the session.
        """

        try:
            return (self.provider.transcribe(audio) or "").strip()

        except Exception as error:
            logger.warning("Transcription failed: %s", error)
            return ""

    def listen_once(self, seconds: float | None = None) -> str:
        """
        Record one utterance and return its transcript.

        This is the push to talk primitive: call it while a key is held,
        or from a button handler. Returns "" when nothing was heard.
        """

        if not self.enabled:
            return ""

        generation = self._stop_generation
        if seconds is None:
            seconds = self.record_seconds

        def cancelled() -> bool:
            return generation != self._stop_generation

        def on_activity(sample_offset: int) -> None:
            if not cancelled():
                self._input_activity(sample_offset)

        self._emit(ListeningEvent(active=True))

        try:
            if cancelled():
                return ""

            cancellable_capture = getattr(self.microphone, "record_cancellable", None)
            activity_capture = getattr(self.microphone, "record_with_activity", None)
            if cancellable_capture is not None:
                audio = cancellable_capture(seconds, self.interrupt_threshold, on_activity, cancelled)
            elif activity_capture is not None and self.interrupt_threshold is not None:
                audio = activity_capture(seconds, self.interrupt_threshold, on_activity)
            else:
                audio = self.microphone.record(seconds)

        except Exception as error:
            logger.warning("Recording failed: %s", error)
            audio = AudioChunk(data=b"")

        finally:
            self._emit(ListeningEvent(active=False))

        if cancelled() or audio.is_empty():
            return ""
        text = self.transcribe(audio)
        if cancelled():
            return ""

        if text:
            self._emit(TranscriptEvent(text=text))

        return text

    def listen_continuous(
        self,
        on_transcript: Callable[[str], None],
        should_continue: Callable[[], bool] | None = None,
        max_turns: int | None = None,
    ) -> int:
        """
        Listen in a loop, handing each transcript to `on_transcript`.

        Blocking by design - the caller decides whether to run it on a
        background thread. `should_continue` and `max_turns` both bound
        the loop, and `max_turns` is what keeps tests finite.

        Returns the number of transcripts forwarded.
        """

        self._stop = False
        forwarded = 0
        turns = 0

        while not self._stop:

            if max_turns is not None and turns >= max_turns:
                break

            if should_continue is not None and not should_continue():
                break

            if self._stop:
                break
            turns += 1

            text = self.listen_once()

            if self._stop:
                break
            if not text:
                continue

            text = self._apply_wake_word(text)

            if not text:
                continue

            try:
                on_transcript(text)
                forwarded += 1

            except Exception as error:
                # A failure downstream must not kill the microphone loop.
                logger.exception("Transcript handler failed: %s", error)

        return forwarded

    def stop(self) -> None:
        """Stop continuous listening and cancel the active capture when supported."""

        self._stop = True
        self._stop_generation += 1
        stop_capture = getattr(self.microphone, "stop", None)
        if callable(stop_capture):
            stop_capture()

    def _input_activity(self, sample_offset: int) -> None:
        self._emit(InputActivityStartedEvent(sample_offset=sample_offset))

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _apply_wake_word(self, text: str) -> str:
        """
        Gate a transcript on the wake phrase.

        With no wake word configured everything passes through. With one,
        only utterances containing the phrase pass, and the phrase itself
        is removed so the brain never sees "aura, " prefixes.
        """

        if self.wake_word is None:
            return text

        if not self.wake_word.matches(text):
            return ""

        return self.wake_word.strip(text)

    def _emit(self, event) -> None:

        if self.events is None:
            return

        try:
            self.events.publish(event)
        except Exception:
            pass
