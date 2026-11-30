"""Optional Windows CPAL capture for Yuna's existing speech-to-text engine."""

from ._native import capture_pcm16, input_available

__all__ = ["capture_pcm16", "input_available"]
