"""
Microphone capture.

Recording is separated from transcription so that either half can be
mocked alone. Tests use MockMicrophone and never touch hardware.
"""

from threading import Lock
from typing import Protocol, runtime_checkable

from core.logger import logger
from voice.stt.provider import AudioChunk


DEFAULT_SAMPLE_RATE = 16000
DEFAULT_RECORD_SECONDS = 5.0


@runtime_checkable
class Microphone(Protocol):
    """
    A source of recorded audio.

    `is_available()` must be answerable without recording anything, so a
    launcher can decide whether to offer voice input at all.
    """

    def record(self, seconds: float) -> AudioChunk:
        ...

    def is_available(self) -> bool:
        ...


class MockMicrophone:
    """
    A microphone that exists only in memory.

    Give it a script of chunks and it plays them back in order; once the
    script runs out it returns silence forever. This is what every test
    uses, and it is also the fallback when no audio device is present.
    """

    def __init__(
        self,
        chunks: list[AudioChunk] | None = None,
        available: bool = True,
    ):

        self.chunks = list(chunks or [])
        self.calls: list[float] = []
        self._available = available

    def record(self, seconds: float = DEFAULT_RECORD_SECONDS) -> AudioChunk:

        self.calls.append(seconds)

        if self.chunks:
            return self.chunks.pop(0)

        return AudioChunk.silence(seconds)

    def is_available(self) -> bool:
        return self._available


class SystemMicrophone:
    """
    Real capture through `sounddevice`.

    The dependency is optional and imported lazily, so importing this
    module on a machine without PortAudio installed is harmless. If the
    import or the device query fails, `is_available()` returns False and
    the launcher falls back to MockMicrophone.
    """

    def __init__(
        self,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        channels: int = 1,
        device: int | str | None = None,
    ):

        self.sample_rate = sample_rate
        self.channels = channels
        self.device = device

    @staticmethod
    def _sounddevice():
        import sounddevice          # noqa: PLC0415  (optional dependency)

        return sounddevice

    def is_available(self) -> bool:

        try:
            sd = self._sounddevice()
        except Exception:
            return False

        try:
            devices = sd.query_devices()
        except Exception as error:
            logger.debug("Microphone query failed: %s", error)
            return False

        for device in devices:
            if device.get("max_input_channels", 0) > 0:
                return True

        return False

    def record(self, seconds: float = DEFAULT_RECORD_SECONDS) -> AudioChunk:
        """
        Block for `seconds` and return what was heard.

        Any capture failure degrades to silence rather than raising, so a
        yanked USB microphone cannot crash a running companion.
        """

        try:
            sd = self._sounddevice()

            frames = int(seconds * self.sample_rate)

            recording = sd.rec(
                frames,
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                device=self.device,
            )

            sd.wait()

            return AudioChunk(
                data=bytes(recording),
                sample_rate=self.sample_rate,
                channels=self.channels,
            )

        except Exception as error:
            logger.warning("Microphone capture failed: %s", error)
            return AudioChunk.silence(seconds, self.sample_rate)


class CpalMicrophone:
    """Opt-in capture from the Windows default device through CPAL."""

    def __init__(self, native):
        self._native = native
        self._capture_lock = Lock()
        self._active_capture = None

    def is_available(self) -> bool:
        return bool(self._native.input_available())

    def record(self, seconds: float = DEFAULT_RECORD_SECONDS) -> AudioChunk:
        return self.record_cancellable(seconds)

    def record_with_activity(self, seconds, threshold, on_activity) -> AudioChunk:
        return self.record_cancellable(seconds, threshold, on_activity)

    def stop(self) -> None:
        with self._capture_lock:
            if self._active_capture is not None:
                self._active_capture.stop()

    def record_cancellable(self, seconds, threshold=None, on_activity=None, cancelled=None) -> AudioChunk:
        try:
            capture_class = getattr(self._native, "PcmCapture", None)
            if capture_class is not None:
                with self._capture_lock:
                    if self._active_capture is not None or (cancelled is not None and cancelled()):
                        return AudioChunk(data=b"")
                    capture = capture_class()
                    self._active_capture = capture
                try:
                    return AudioChunk(data=capture.record(seconds, threshold, on_activity) or b"")
                finally:
                    with self._capture_lock:
                        self._active_capture = None

            if cancelled is not None and cancelled():
                return AudioChunk(data=b"")
            activity_capture = getattr(self._native, "capture_pcm16_on_activity", None)
            if threshold is not None and activity_capture is not None:
                return AudioChunk(data=activity_capture(seconds, threshold, on_activity))
            return AudioChunk(data=self._native.capture_pcm16(seconds))
        except (OSError, RuntimeError, TypeError, ValueError) as error:
            logger.warning("Native microphone capture failed (%s)", type(error).__name__)
            return AudioChunk(data=b"")
