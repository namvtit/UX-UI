"""Capture Engine - Unified screen capture with multiple backends.

Provides authorized screen capture with Windows Graphics Capture (primary)
and MSS (fallback) backends. Supports multi-monitor, DPI scaling,
frame validation, and structured error reporting.
"""

from black_assistant.capture.interface import CaptureEngine, CaptureBackendInterface
from black_assistant.capture.manager import CaptureManager

__all__ = ["CaptureEngine", "CaptureBackendInterface", "CaptureManager"]
