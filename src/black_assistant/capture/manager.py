"""Capture Manager - High-level capture management and diagnostics.

Provides the main interface for the application to perform captures,
run diagnostics, and manage capture lifecycle.
"""

from __future__ import annotations

import json
import logging
import time
from typing import Optional

from PIL import Image

from black_assistant.capture.interface import (
    CaptureBackendType,
    CaptureEngine,
    CaptureErrorCode,
    CaptureResult,
    MonitorInfo,
)

logger = logging.getLogger(__name__)


class CaptureManager:
    """High-level capture management.

    Wraps CaptureEngine with additional diagnostics, health checks,
    and integration-friendly methods.
    """

    def __init__(
        self,
        preferred_backend: CaptureBackendType = CaptureBackendType.AUTO,
    ) -> None:
        self._engine = CaptureEngine(preferred_backend)
        self._capture_count = 0
        self._error_count = 0
        self._last_capture_time: Optional[float] = None
        self._total_capture_ms = 0.0

    @property
    def engine(self) -> CaptureEngine:
        """Access to the underlying capture engine."""
        return self._engine

    def initialize(self) -> bool:
        """Initialize the capture system.

        Returns:
            True if at least one backend is available.
        """
        return self._engine.initialize()

    def shutdown(self) -> None:
        """Shut down the capture system."""
        self._engine.shutdown()

    def capture_primary_monitor(
        self, request_id: Optional[str] = None
    ) -> CaptureResult:
        """Capture the primary monitor.

        Convenience method that captures monitor index 0.

        Args:
            request_id: Optional tracking ID.

        Returns:
            CaptureResult with image data or error.
        """
        result = self._engine.capture_monitor(0, request_id)
        self._record_result(result)
        return result

    def capture_monitor(
        self, monitor_index: int = 0, request_id: Optional[str] = None
    ) -> CaptureResult:
        """Capture a specific monitor.

        Args:
            monitor_index: Zero-based monitor index.
            request_id: Optional tracking ID.

        Returns:
            CaptureResult with image data or error.
        """
        result = self._engine.capture_monitor(monitor_index, request_id)
        self._record_result(result)
        return result

    def capture_window(
        self, window_title: str, request_id: Optional[str] = None
    ) -> CaptureResult:
        """Capture a window by title.

        Args:
            window_title: Title of the window.
            request_id: Optional tracking ID.

        Returns:
            CaptureResult with image data or error.
        """
        result = self._engine.capture_window(window_title, request_id)
        self._record_result(result)
        return result

    def capture_region(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        monitor_index: int = 0,
        request_id: Optional[str] = None,
    ) -> CaptureResult:
        """Capture a screen region.

        Args:
            x: Left coordinate.
            y: Top coordinate.
            width: Width in pixels.
            height: Height in pixels.
            monitor_index: Monitor reference.
            request_id: Optional tracking ID.

        Returns:
            CaptureResult with image data or error.
        """
        result = self._engine.capture_region(
            x, y, width, height, monitor_index, request_id
        )
        self._record_result(result)
        return result

    def get_monitors(self) -> list[MonitorInfo]:
        """Get list of available monitors."""
        return self._engine.get_monitors()

    def run_diagnostics(self) -> dict:
        """Run comprehensive capture diagnostics.

        Tests all available backends and monitors, returning
        a detailed diagnostic report.

        Returns:
            Dictionary with diagnostic results.
        """
        logger.info("Running capture diagnostics...")
        start_time = time.perf_counter()

        report: dict = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "engine": self._engine.get_diagnostics(),
            "tests": [],
            "statistics": self.get_statistics(),
            "overall_status": "unknown",
        }

        # Test 1: Initialization
        init_test = {
            "name": "Backend Initialization",
            "status": "pass" if self._engine._initialized else "fail",
            "details": {
                "active_backend": self._engine.active_backend_name,
                "available": self._engine.available_backends,
            },
        }
        report["tests"].append(init_test)

        if not self._engine._initialized:
            if not self._engine.initialize():
                report["overall_status"] = "fail"
                report["error"] = "No capture backends could be initialized"
                return report

        # Test 2: Monitor detection
        monitors = self.get_monitors()
        monitor_test = {
            "name": "Monitor Detection",
            "status": "pass" if monitors else "fail",
            "monitor_count": len(monitors),
            "monitors": [
                {
                    "index": m.index,
                    "name": m.name,
                    "resolution": m.resolution,
                    "position": f"({m.x}, {m.y})",
                    "scale": m.scale_factor,
                    "primary": m.is_primary,
                }
                for m in monitors
            ],
        }
        report["tests"].append(monitor_test)

        # Test 3: Capture each monitor
        for monitor in monitors:
            capture_test = {
                "name": f"Capture Monitor {monitor.index}",
                "monitor": monitor.name,
            }

            result = self._engine.capture_monitor(monitor.index)

            if result.success:
                capture_test["status"] = "pass"
                capture_test["details"] = {
                    "size": f"{result.width}x{result.height}",
                    "backend": result.backend_used,
                    "duration_ms": round(result.capture_duration_ms, 1),
                }
            else:
                capture_test["status"] = "fail"
                capture_test["error"] = {
                    "code": result.error_code.value,
                    "message": result.error_message,
                }

            report["tests"].append(capture_test)

        # Test 4: Frame validation
        if monitors:
            result = self._engine.capture_monitor(0)
            validation_test = {"name": "Frame Validation"}

            if result.success:
                result.validate()
                validation_test["status"] = "pass" if result.success else "fail"
                validation_test["details"] = {
                    "dimensions_valid": result.width > 0 and result.height > 0,
                    "not_blank": result.error_code != CaptureErrorCode.BLANK_FRAME,
                    "fresh": result.error_code != CaptureErrorCode.FRAME_STALE,
                }
            else:
                validation_test["status"] = "fail"
                validation_test["error"] = result.error_message

            report["tests"].append(validation_test)

        # Determine overall status
        all_passed = all(t.get("status") == "pass" for t in report["tests"])
        any_failed = any(t.get("status") == "fail" for t in report["tests"])
        report["overall_status"] = "pass" if all_passed else ("fail" if any_failed else "partial")

        duration = (time.perf_counter() - start_time) * 1000
        report["diagnostic_duration_ms"] = round(duration, 1)

        logger.info(
            f"Diagnostics complete: {report['overall_status']}",
            extra={"duration_ms": report["diagnostic_duration_ms"]},
        )

        return report

    def get_statistics(self) -> dict:
        """Get capture statistics.

        Returns:
            Dictionary with capture counts, error rates, and timing.
        """
        avg_ms = (
            self._total_capture_ms / self._capture_count
            if self._capture_count > 0
            else 0
        )

        return {
            "total_captures": self._capture_count,
            "error_count": self._error_count,
            "error_rate": (
                self._error_count / self._capture_count
                if self._capture_count > 0
                else 0
            ),
            "average_capture_ms": round(avg_ms, 1),
            "last_capture_time": self._last_capture_time,
        }

    def _record_result(self, result: CaptureResult) -> None:
        """Record capture result for statistics."""
        self._capture_count += 1
        self._last_capture_time = time.time()
        self._total_capture_ms += result.capture_duration_ms

        if not result.success:
            self._error_count += 1
