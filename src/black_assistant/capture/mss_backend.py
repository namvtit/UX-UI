"""MSS Capture Backend - Cross-platform screen capture using MSS.

Provides reliable screen capture using the MSS library, which works
on Windows, macOS, and Linux. Used as the primary fallback backend.
"""

from __future__ import annotations

import logging
import time
import ctypes
from typing import Optional

from PIL import Image

from black_assistant.capture.interface import (
    CaptureBackendInterface,
    CaptureErrorCode,
    CaptureResult,
    CaptureError,
    MonitorInfo,
)

logger = logging.getLogger(__name__)


class MSSBackend:
    """MSS-based screen capture backend.

    Uses the MSS library for cross-platform screen capture.
    Works as a reliable fallback on all platforms.
    """

    def __init__(self) -> None:
        self._sct: Optional[object] = None
        self._initialized = False

    @property
    def name(self) -> str:
        """Backend identifier."""
        return "mss"

    @property
    def is_available(self) -> bool:
        """MSS is available if the package is installed."""
        try:
            import mss  # noqa: F401
            return True
        except ImportError:
            return False

    def initialize(self) -> bool:
        """Initialize MSS capture context.

        Returns:
            True if MSS was initialized successfully.
        """
        try:
            import mss
            self._sct = mss.mss()
            self._initialized = True
            logger.info("MSS backend initialized successfully")

            # Log detected monitors
            monitors = self.get_monitors()
            logger.info(f"MSS detected {len(monitors)} monitor(s)")
            for mon in monitors:
                logger.debug(
                    f"  Monitor {mon.index}: {mon.resolution} at ({mon.x},{mon.y}) "
                    f"scale={mon.scale_factor:.1f}"
                )

            return True
        except Exception as e:
            logger.error(f"Failed to initialize MSS: {e}")
            self._initialized = False
            return False

    def shutdown(self) -> None:
        """Release MSS resources."""
        if self._sct is not None:
            try:
                # MSS context manager cleanup
                if hasattr(self._sct, 'close'):
                    self._sct.close()
            except Exception as e:
                logger.warning(f"Error closing MSS: {e}")
            finally:
                self._sct = None
                self._initialized = False
                logger.info("MSS backend shut down")

    def get_monitors(self) -> list[MonitorInfo]:
        """Get list of available monitors.

        Returns:
            List of MonitorInfo objects. Index 0 is the virtual desktop
            (all monitors combined), real monitors start at index 1 in MSS
            but we re-index from 0.
        """
        if not self._ensure_ready():
            return []

        import mss
        assert self._sct is not None

        monitors: list[MonitorInfo] = []
        # MSS monitors[0] is the virtual desktop (all combined)
        # monitors[1:] are individual monitors
        for i, mon in enumerate(self._sct.monitors[1:], start=0):
            scale = self._get_monitor_scale(i)
            monitors.append(
                MonitorInfo(
                    index=i,
                    name=f"Monitor {i}",
                    x=mon["left"],
                    y=mon["top"],
                    width=mon["width"],
                    height=mon["height"],
                    scale_factor=scale,
                    is_primary=(i == 0),
                )
            )

        return monitors

    def capture_monitor(self, monitor_index: int = 0) -> CaptureResult:
        """Capture a specific monitor.

        Args:
            monitor_index: Zero-based monitor index.

        Returns:
            CaptureResult with captured image or error.
        """
        if not self._ensure_ready():
            return CaptureError(
                code=CaptureErrorCode.INITIALIZATION_FAILED,
                message="MSS backend not initialized",
                backend=self.name,
            ).to_result()

        import mss
        assert self._sct is not None

        # MSS uses 1-based indexing for individual monitors
        mss_index = monitor_index + 1

        if mss_index >= len(self._sct.monitors):
            return CaptureError(
                code=CaptureErrorCode.NO_MONITORS,
                message=f"Monitor index {monitor_index} out of range "
                        f"(have {len(self._sct.monitors) - 1} monitors)",
                backend=self.name,
                monitor_index=monitor_index,
            ).to_result()

        start_time = time.perf_counter()

        try:
            monitor_def = self._sct.monitors[mss_index]
            sct_img = self._sct.grab(monitor_def)

            # Convert to PIL Image
            image = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")

            duration = (time.perf_counter() - start_time) * 1000

            return CaptureResult(
                image=image,
                width=image.width,
                height=image.height,
                timestamp=time.time(),
                monitor_index=monitor_index,
                backend_used=self.name,
                capture_duration_ms=duration,
            )

        except Exception as e:
            logger.error(f"MSS capture failed for monitor {monitor_index}: {e}")
            return CaptureError(
                code=CaptureErrorCode.CAPTURE_FAILED,
                message=f"MSS capture error: {e}",
                backend=self.name,
                monitor_index=monitor_index,
            ).to_result()

    def capture_window(self, window_title: str) -> CaptureResult:
        """Capture a specific window by title.

        MSS does not natively support window capture, so we find the
        window rect using Win32 API and capture that region.

        Args:
            window_title: Title of the window to capture.

        Returns:
            CaptureResult with captured window or error.
        """
        try:
            import ctypes.wintypes
            user32 = ctypes.windll.user32  # type: ignore[attr-defined]

            # Find window by title
            hwnd = user32.FindWindowW(None, window_title)

            if hwnd == 0:
                # Try partial title match
                hwnd = self._find_window_partial(window_title)

            if hwnd == 0:
                return CaptureError(
                    code=CaptureErrorCode.WINDOW_NOT_FOUND,
                    message=f"Window not found: {window_title}",
                    backend=self.name,
                ).to_result()

            # Get window rectangle
            rect = ctypes.wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))

            x = rect.left
            y = rect.top
            width = rect.right - rect.left
            height = rect.bottom - rect.top

            if width <= 0 or height <= 0:
                return CaptureError(
                    code=CaptureErrorCode.INVALID_DIMENSIONS,
                    message=f"Window has invalid dimensions: {width}x{height}",
                    backend=self.name,
                ).to_result()

            # Capture the region
            return self._capture_region_raw(x, y, width, height)

        except ImportError:
            return CaptureError(
                code=CaptureErrorCode.CAPTURE_FAILED,
                message="Window capture requires Win32 API (Windows only)",
                backend=self.name,
            ).to_result()

    def capture_region(
        self, x: int, y: int, width: int, height: int, monitor_index: int = 0
    ) -> CaptureResult:
        """Capture a specific region of the screen.

        Args:
            x: Left coordinate.
            y: Top coordinate.
            width: Region width.
            height: Region height.
            monitor_index: Monitor for reference (region coords are absolute).

        Returns:
            CaptureResult with captured region or error.
        """
        if width <= 0 or height <= 0:
            return CaptureError(
                code=CaptureErrorCode.INVALID_DIMENSIONS,
                message=f"Invalid region: {width}x{height}",
                backend=self.name,
            ).to_result()

        result = self._capture_region_raw(x, y, width, height)
        result.monitor_index = monitor_index
        return result

    def _capture_region_raw(
        self, x: int, y: int, width: int, height: int
    ) -> CaptureResult:
        """Internal region capture."""
        if not self._ensure_ready():
            return CaptureError(
                code=CaptureErrorCode.INITIALIZATION_FAILED,
                message="MSS backend not initialized",
                backend=self.name,
            ).to_result()

        import mss
        assert self._sct is not None

        start_time = time.perf_counter()

        try:
            region = {"left": x, "top": y, "width": width, "height": height}
            sct_img = self._sct.grab(region)
            image = Image.frombytes("RGB", sct_img.size, sct_img.bgra, "raw", "BGRX")
            duration = (time.perf_counter() - start_time) * 1000

            return CaptureResult(
                image=image,
                width=image.width,
                height=image.height,
                timestamp=time.time(),
                backend_used=self.name,
                capture_duration_ms=duration,
            )

        except Exception as e:
            logger.error(f"MSS region capture failed: {e}")
            return CaptureError(
                code=CaptureErrorCode.CAPTURE_FAILED,
                message=f"Region capture error: {e}",
                backend=self.name,
            ).to_result()

    def _ensure_ready(self) -> bool:
        """Ensure MSS is initialized."""
        if not self._initialized or self._sct is None:
            return self.initialize()
        return True

    def _get_monitor_scale(self, monitor_index: int) -> float:
        """Get DPI scale factor for a monitor.

        Uses Win32 API on Windows, defaults to 1.0 elsewhere.
        """
        try:
            # Try Windows-specific DPI detection
            import ctypes.wintypes

            # SetProcessDPIAware to get accurate values
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)  # type: ignore
            except (AttributeError, OSError):
                try:
                    ctypes.windll.user32.SetProcessDPIAware()  # type: ignore
                except (AttributeError, OSError):
                    pass

            # Get the DC for the screen
            hdc = ctypes.windll.user32.GetDC(0)  # type: ignore
            if hdc:
                dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX  # type: ignore
                ctypes.windll.user32.ReleaseDC(0, hdc)  # type: ignore
                return dpi / 96.0

        except Exception:
            pass

        return 1.0

    def _find_window_partial(self, partial_title: str) -> int:
        """Find a window by partial title match.

        Args:
            partial_title: Substring to search for in window titles.

        Returns:
            Window handle (HWND) or 0 if not found.
        """
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32  # type: ignore[attr-defined]
            found_hwnd = 0

            @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
            def enum_callback(hwnd: int, lparam: int) -> bool:
                nonlocal found_hwnd
                if user32.IsWindowVisible(hwnd):
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buf = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buf, length + 1)
                        title = buf.value
                        if partial_title.lower() in title.lower():
                            found_hwnd = hwnd
                            return False  # Stop enumeration
                return True

            user32.EnumWindows(enum_callback, 0)
            return found_hwnd

        except Exception:
            return 0
