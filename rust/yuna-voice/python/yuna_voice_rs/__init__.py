"""Optional Windows CPAL capture and playback for Yuna's voice engines."""

from ._native import (
    Mp3Playback,
    PcmCapture,
    VmcExpressionOutput,
    capture_pcm16,
    capture_pcm16_on_activity,
    input_available,
    output_available,
)

__all__ = [
    "Mp3Playback", "PcmCapture", "VmcExpressionOutput", "capture_pcm16",
    "capture_pcm16_on_activity", "input_available", "output_available",
]
