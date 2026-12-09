"""Tests for the Capture Engine.

Tests capture interface, MSS backend, and frame validation.
WGC backend is tested only if available on the system.
"""

from __future__ import annotations

import sys
import time
import uuid
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from black_assistant.capture.interface import (
    CaptureBackendType,
    CaptureEngine,
    CaptureErrorCode,
    CaptureResult,
    CaptureError,
    MonitorInfo,
)


# ==================== CaptureResult Tests ====================


class TestCaptureResult:
    """Tests for CaptureResult dataclass."""

    def test_success_with_valid_image(self) -> None:
        """Successful capture produces a valid result."""
        img = Image.new("RGB", (1920, 1080), color=(128, 64, 32))
        result = CaptureResult(
            image=img,
            width=1920,
            height=1080,
            backend_used="test",
        )
        assert result.success is True
        assert result.error_code == CaptureErrorCode.SUCCESS

    def test_validate_updates_dimensions(self) -> None:
        """Validation corrects mismatched dimensions."""
        img = Image.new("RGB", (1920, 1080), color=(100, 150, 200))
        result = CaptureResult(
            image=img,
            width=0,
            height=0,
            backend_used="test",
        )
        result.validate()
        assert result.width == 1920
        assert result.height == 1080

    def test_validate_detects_blank_frame(self) -> None:
        """Validation detects uniform color (blank) frames."""
        # Create a completely uniform image
        img = Image.new("RGB", (1920, 1080), color=(0, 0, 0))
        result = CaptureResult(
            image=img,
            width=1920,
            height=1080,
            backend_used="test",
        )
        result.validate()
        assert result.error_code == CaptureErrorCode.BLANK_FRAME

    def test_validate_passes_non_blank_frame(self) -> None:
        """Validation passes frames with varied content."""
        img = Image.new("RGB", (100, 100), color=(0, 0, 0))
        # Add some variation
        img.putpixel((25, 25), (255, 0, 0))
        img.putpixel((75, 25), (0, 255, 0))
        img.putpixel((50, 50), (0, 0, 255))
        img.putpixel((25, 75), (255, 255, 0))
        img.putpixel((75, 75), (0, 255, 255))

        result = CaptureResult(
            image=img,
            width=100,
            height=100,
            backend_used="test",
        )
        result.validate()
        assert result.success is True

    def test_validate_detects_no_image(self) -> None:
        """Validation fails when no image data present."""
        result = CaptureResult(
            width=1920,
            height=1080,
            backend_used="test",
        )
        result.validate()
        assert result.success is False
        assert result.error_code == CaptureErrorCode.CAPTURE_FAILED

    def test_validate_detects_stale_frame(self) -> None:
        """Validation detects frames older than 5 seconds."""
        img = Image.new("RGB", (100, 100), color=(0, 0, 0))
        img.putpixel((25, 25), (255, 0, 0))
        img.putpixel((75, 75), (0, 255, 0))

        result = CaptureResult(
            image=img,
            width=100,
            height=100,
            backend_used="test",
            timestamp=time.time() - 10.0,  # 10 seconds ago
        )
        result.validate()
        assert result.error_code == CaptureErrorCode.FRAME_STALE

    def test_image_bytes_returns_png(self) -> None:
        """image_bytes property returns valid PNG data."""
        img = Image.new("RGB", (100, 100), color=(128, 128, 128))
        result = CaptureResult(
            image=img,
            width=100,
            height=100,
            backend_used="test",
        )
        png_bytes = result.image_bytes
        assert png_bytes is not None
        assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"  # PNG magic bytes

    def test_image_bytes_none_when_no_image(self) -> None:
        """image_bytes returns None when no image captured."""
        result = CaptureResult(backend_used="test")
        assert result.image_bytes is None

    def test_request_id_auto_generated(self) -> None:
        """Request ID is automatically generated as UUID."""
        result = CaptureResult(backend_used="test")
        # Should be a valid UUID
        uuid.UUID(result.request_id)


# ==================== MonitorInfo Tests ====================


class TestMonitorInfo:
    """Tests for MonitorInfo dataclass."""

    def test_resolution_string(self) -> None:
        """Resolution property returns formatted string."""
        info = MonitorInfo(
            index=0, name="Test", x=0, y=0,
            width=1920, height=1080, is_primary=True,
        )
        assert info.resolution == "1920x1080"

    def test_dpi_calculation(self) -> None:
        """DPI is correctly calculated from scale factor."""
        info = MonitorInfo(
            index=0, name="Test", x=0, y=0,
            width=3840, height=2160,
            scale_factor=2.0,
        )
        assert info.dpi == 192

    def test_default_scale_factor(self) -> None:
        """Default scale factor is 1.0 (96 DPI)."""
        info = MonitorInfo(index=0, name="Test", x=0, y=0, width=1920, height=1080)
        assert info.scale_factor == 1.0
        assert info.dpi == 96


# ==================== CaptureError Tests ====================


class TestCaptureError:
    """Tests for CaptureError helper."""

    def test_to_result(self) -> None:
        """CaptureError converts to CaptureResult with error state."""
        error = CaptureError(
            code=CaptureErrorCode.PERMISSION_DENIED,
            message="Access denied",
            backend="test",
        )
        result = error.to_result("test-123")
        assert result.request_id == "test-123"
        assert result.error_code == CaptureErrorCode.PERMISSION_DENIED
        assert result.error_message == "Access denied"
        assert result.success is False


# ==================== MSS Backend Tests ====================


class TestMSSBackend:
    """Tests for the MSS capture backend."""

    def test_mss_availability(self) -> None:
        """MSS backend reports availability correctly."""
        from black_assistant.capture.mss_backend import MSSBackend

        backend = MSSBackend()
        # MSS should be available since it's in requirements
        assert backend.is_available is True
        assert backend.name == "mss"

    def test_mss_initialization(self) -> None:
        """MSS backend initializes successfully."""
        from black_assistant.capture.mss_backend import MSSBackend

        backend = MSSBackend()
        assert backend.initialize() is True

        # Clean up
        backend.shutdown()

    def test_mss_monitor_detection(self) -> None:
        """MSS backend detects at least one monitor."""
        from black_assistant.capture.mss_backend import MSSBackend

        backend = MSSBackend()
        backend.initialize()

        monitors = backend.get_monitors()
        assert len(monitors) >= 1
        assert monitors[0].width > 0
        assert monitors[0].height > 0

        backend.shutdown()

    def test_mss_capture_primary_monitor(self) -> None:
        """MSS backend captures the primary monitor successfully."""
        from black_assistant.capture.mss_backend import MSSBackend

        backend = MSSBackend()
        backend.initialize()

        result = backend.capture_monitor(0)
        assert result.image is not None
        assert result.width > 0
        assert result.height > 0
        assert result.backend_used == "mss"

        backend.shutdown()

    def test_mss_capture_invalid_monitor(self) -> None:
        """MSS backend returns error for invalid monitor index."""
        from black_assistant.capture.mss_backend import MSSBackend

        backend = MSSBackend()
        backend.initialize()

        result = backend.capture_monitor(999)
        assert result.error_code == CaptureErrorCode.NO_MONITORS

        backend.shutdown()

    def test_mss_capture_region(self) -> None:
        """MSS backend captures a screen region."""
        from black_assistant.capture.mss_backend import MSSBackend

        backend = MSSBackend()
        backend.initialize()

        result = backend.capture_region(0, 0, 200, 200)
        assert result.image is not None
        assert result.width == 200
        assert result.height == 200

        backend.shutdown()

    def test_mss_invalid_region_dimensions(self) -> None:
        """MSS backend rejects invalid region dimensions."""
        from black_assistant.capture.mss_backend import MSSBackend

        backend = MSSBackend()
        backend.initialize()

        result = backend.capture_region(0, 0, 0, 0)
        assert result.error_code == CaptureErrorCode.INVALID_DIMENSIONS

        backend.shutdown()


# ==================== CaptureEngine Tests ====================


class TestCaptureEngine:
    """Tests for the unified CaptureEngine."""

    def test_engine_initialization(self) -> None:
        """Engine initializes with at least one backend."""
        engine = CaptureEngine()
        assert engine.initialize() is True
        assert engine.active_backend_name != "none"

        engine.shutdown()

    def test_engine_monitor_detection(self) -> None:
        """Engine detects monitors through active backend."""
        engine = CaptureEngine()
        engine.initialize()

        monitors = engine.get_monitors()
        assert len(monitors) >= 1

        engine.shutdown()

    def test_engine_capture_monitor(self) -> None:
        """Engine captures primary monitor."""
        engine = CaptureEngine()
        engine.initialize()

        result = engine.capture_monitor(0)
        assert result.success is True
        assert result.image is not None
        assert result.width > 0
        assert result.height > 0

        engine.shutdown()

    def test_engine_capture_with_request_id(self) -> None:
        """Engine preserves the provided request ID."""
        engine = CaptureEngine()
        engine.initialize()

        rid = "test-request-123"
        result = engine.capture_monitor(0, request_id=rid)
        assert result.request_id == rid

        engine.shutdown()

    def test_engine_capture_region(self) -> None:
        """Engine captures a screen region."""
        engine = CaptureEngine()
        engine.initialize()

        result = engine.capture_region(0, 0, 300, 200)
        assert result.success is True
        assert result.width == 300
        assert result.height == 200

        engine.shutdown()

    def test_engine_rejects_invalid_region(self) -> None:
        """Engine rejects zero/negative region dimensions."""
        engine = CaptureEngine()
        engine.initialize()

        result = engine.capture_region(0, 0, -1, -1)
        assert result.success is False
        assert result.error_code == CaptureErrorCode.INVALID_DIMENSIONS

        engine.shutdown()

    def test_engine_diagnostics(self) -> None:
        """Engine returns diagnostic information."""
        engine = CaptureEngine()
        engine.initialize()

        diag = engine.get_diagnostics()
        assert "initialized" in diag
        assert diag["initialized"] is True
        assert "active_backend" in diag
        assert "monitors" in diag

        engine.shutdown()

    def test_engine_backend_preference_mss(self) -> None:
        """Engine respects MSS backend preference."""
        engine = CaptureEngine(preferred_backend=CaptureBackendType.MSS)
        engine.initialize()

        assert engine.active_backend_name == "mss"

        engine.shutdown()

    def test_engine_shutdown_is_clean(self) -> None:
        """Engine shuts down cleanly without errors."""
        engine = CaptureEngine()
        engine.initialize()
        engine.shutdown()

        assert engine.active_backend_name == "none"

    def test_engine_double_initialize(self) -> None:
        """Double initialization is safe."""
        engine = CaptureEngine()
        assert engine.initialize() is True
        assert engine.initialize() is True  # Should be idempotent

        engine.shutdown()


# ==================== CaptureManager Tests ====================


class TestCaptureManager:
    """Tests for the CaptureManager high-level interface."""

    def test_manager_initialization(self) -> None:
        """Manager initializes successfully."""
        from black_assistant.capture.manager import CaptureManager

        manager = CaptureManager()
        assert manager.initialize() is True

        manager.shutdown()

    def test_manager_capture_primary(self) -> None:
        """Manager captures primary monitor."""
        from black_assistant.capture.manager import CaptureManager

        manager = CaptureManager()
        manager.initialize()

        result = manager.capture_primary_monitor()
        assert result.success is True

        manager.shutdown()

    def test_manager_statistics(self) -> None:
        """Manager tracks capture statistics."""
        from black_assistant.capture.manager import CaptureManager

        manager = CaptureManager()
        manager.initialize()

        # Capture once
        manager.capture_primary_monitor()

        stats = manager.get_statistics()
        assert stats["total_captures"] == 1

        manager.shutdown()

    def test_manager_diagnostics(self) -> None:
        """Manager runs full diagnostics."""
        from black_assistant.capture.manager import CaptureManager

        manager = CaptureManager()
        manager.initialize()

        report = manager.run_diagnostics()
        assert "overall_status" in report
        assert "tests" in report
        assert len(report["tests"]) > 0

        manager.shutdown()
