"""
Python wrapper for zero-allocation Rust coordinate translation module.
"""
from __future__ import annotations

try:
    from ._native import normalize_bounds, to_normalized, to_pixels
except ImportError:
    from _native import normalize_bounds, to_normalized, to_pixels

__all__ = ["to_pixels", "to_normalized", "normalize_bounds"]
