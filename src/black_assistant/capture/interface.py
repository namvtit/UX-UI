"""Capture Engine Interface - Abstract base and unified capture interface.

Defines the contract that all capture backends must implement,
plus the unified CaptureEngine facade.
"""

from __future__ import annotations

import abc
import enum
import time
import uuid
import logging
from dataclasses import dataclass, field
from typing import Optional, Protocol, runtime_checkable

from PIL import Image

logger = logging.getLogger(__name__)


class CaptureBackendType(enum.Enum):
    """Available capture backend types."""
    WGC = "wgc"          # Windows Graphics Capture
    MSS = "mss"          # MSS (cross-platform fallback)
    GDI = "gdi"          # GDI via Win32 (legacy fallback)
    AUTO = "auto"        # Auto-select best available


class CaptureErrorCode(enum.Enum):
    """Structured error codes for capture failures."""
    SUCCESS = "success"
    CAPTURE_FAILED = "capture_failed"
    BLANK_FRAME = "blank_frame"
    INVALID_DIMENSIONS = "invalid_dimensions"
    DPI_MISMATCH = "dpi_mismatch"
    PERMISSION_DENIED = "permission_denied"
    TIMEOUT = "timeout"
    BACKEND_UNAVAILABLE = "backend_unavailable"
    NO_MONITORS = "no_monitors"
    FRAME_STALE = "frame_stale"
    WINDOW_NOT_FOUND = "window_not_found"
    INITIALIZATION_FAILED = "initialization_failed"


@dataclass
class MonitorInfo:
    """Information about a connected monitor."""
    index: int
    name: str
    x: int
    y: int
    width: int
    height: int
    width_mm: int = 0
    height_mm: int = 0
    scale_factor: float = 1.0
    is_primary: bool = False

    @property
    def resolution(self) -> str:
        """Human-readable resolution string."""
        return f"{self.width}x{self.height}"

    @property
    def dpi(self) -> int:
        """Approximate DPI based on scale factor."""
        return int(96 * self.scale_factor)


@dataclass
class CaptureResult:
    """Result of a screen capture operation."""
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    image: Optional[Image.Image] = None
    width: int = 0
    height: int = 0
    timestamp: float = field(default_factory=time.time)
    monitor_index: int = 0
    backend_used: str = ""
    capture_duration_ms: float = 0.0
    error_code: CaptureErrorCode = CaptureErrorCode.SUCCESS
    error_message: str = ""
    metadata: dict = field(default_factory=dict)

    @property
    def success(self) -> bool:
        """Whether the capture was successful."""
        return self.error_code == CaptureErrorCode.SUCCESS and self.image is not None

    @property
    def image_bytes(self) -> Optional[bytes]:
        """Get image as PNG bytes for API transmission."""
        if self.image is None:
            return None
        import io
        buffer = io.BytesIO()
        self.image.save(buffer, format="PNG")
        return buffer.getvalue()

    def validate(self) -> "CaptureResult":
        """Validate the capture result, updating error state if invalid."""
        if self.image is None:
            if self.error_code == CaptureErrorCode.SUCCESS:
                self.error_code = CaptureErrorCode.CAPTURE_FAILED
                self.error_message = "Capture returned no image data"
            return self

        # Check dimensions
        actual_w, actual_h = self.image.size
        if actual_w <= 0 or actual_h <= 0:
            self.error_code = CaptureErrorCode.INVALID_DIMENSIONS
            self.error_message = f"Invalid dimensions: {actual_w}x{actual_h}"
            return self

        if actual_w != self.width or actual_h != self.height:
            self.width = actual_w
            self.height = actual_h

        # Check for blank frame (all pixels same color)
        if self._is_blank_frame():
            self.error_code = CaptureErrorCode.BLANK_FRAME
            self.error_message = "Captured frame appears blank (uniform color)"
            return self

        # Check freshness (reject frames older than 5 seconds)
        age = time.time() - self.timestamp
        if age > 5.0:
            self.error_code = CaptureErrorCode.FRAME_STALE
            self.error_message = f"Frame is {age:.1f}s old (max 5s)"
            return self

        return self

    def _is_blank_frame(self) -> bool:
        """Check if the captured frame is blank (uniform color)."""
        if self.image is None:
            return True

        # Sample pixels from different regions
        w, h = self.image.size
        if w < 4 or h < 4:
            return False

        sample_points = [
            (w // 4, h // 4),
            (3 * w // 4, h // 4),
            (w // 2, h // 2),
            (w // 4, 3 * h // 4),
            (3 * w // 4, 3 * h // 4),
        ]

        try:
            pixels = [self.image.getpixel(p) for p in sample_points]
            # If all sampled pixels are identical, likely blank
            return len(set(pixels)) == 1
        except Exception:
            return False


@dataclass
class CaptureError:
    """Structured capture error with diagnostic information."""
    code: CaptureErrorCode
    message: str
    backend: str = ""
    monitor_index: int = -1
    details: dict = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def to_result(self, request_id: Optional[str] = None) -> CaptureResult:
        """Convert error to a CaptureResult with error state."""
        return CaptureResult(
            request_id=request_id or str(uuid.uuid4()),
            error_code=self.code,
            error_message=self.message,
            backend_used=self.backend,
            monitor_index=self.monitor_index,
            metadata=self.details,
        )


@runtime_checkable
class CaptureBackendInterface(Protocol):
    """Protocol defining the contract for capture backends."""

    @property
    def name(self) -> str:
        """Backend identifier name."""
        ...

    @property
    def is_available(self) -> bool:
        """Whether this backend is available on the current system."""
        ...

    def initialize(self) -> bool:
        """Initialize the backend. Returns True on success."""
        ...

    def shutdown(self) -> None:
        """Clean up backend resources."""
        ...

    def get_monitors(self) -> list[MonitorInfo]:
        """List available monitors."""
        ...

    def capture_monitor(self, monitor_index: int = 0) -> CaptureResult:
        """Capture a specific monitor by index."""
        ...

    def capture_window(self, window_title: str) -> CaptureResult:
        """Capture a specific window by title."""
        ...

    def capture_region(
        self, x: int, y: int, width: int, height: int, monitor_index: int = 0
    ) -> CaptureResult:
        """Capture a specific region of the screen."""
        ...


class CaptureEngine:
    """Unified capture engine that manages backends and provides capture operations.

    Automatically selects the best available backend and falls back
    to alternatives on failure.
    """

    def __init__(self, preferred_backend: CaptureBackendType = CaptureBackendType.AUTO):
        self._preferred_backend = preferred_backend
        self._backends: dict[str, CaptureBackendInterface] = {}
        self._active_backend: Optional[CaptureBackendInterface] = None
        self._initialized = False
        self._fallback_order: list[str] = []
        logger.info(
            "CaptureEngine created",
            extra={"preferred_backend": preferred_backend.value},
        )

    @property
    def active_backend_name(self) -> str:
        """Name of the currently active backend."""
        return self._active_backend.name if self._active_backend else "none"

    @property
    def available_backends(self) -> list[str]:
        """List of available backend names."""
        return [name for name, b in self._backends.items() if b.is_available]

    def register_backend(self, backend: CaptureBackendInterface) -> None:
        """Register a capture backend."""
        self._backends[backend.name] = backend
        logger.info(f"Registered capture backend: {backend.name}")

    def initialize(self) -> bool:
        """Initialize backends and select the best one.

        Returns:
            True if at least one backend was initialized successfully.
        """
        if self._initialized:
            return True

        # Register default backends
        self._register_default_backends()

        # Build fallback order based on preference
        self._fallback_order = self._build_fallback_order()

        # Try to initialize backends in order
        for backend_name in self._fallback_order:
            backend = self._backends.get(backend_name)
            if backend is None:
                continue

            if not backend.is_available:
                logger.info(f"Backend '{backend_name}' is not available on this system")
                continue

            try:
                if backend.initialize():
                    self._active_backend = backend
                    self._initialized = True
                    logger.info(f"Initialized capture backend: {backend_name}")
                    return True
                else:
                    logger.warning(f"Backend '{backend_name}' failed to initialize")
            except Exception as e:
                logger.error(f"Error initializing backend '{backend_name}': {e}")

        logger.error("No capture backends could be initialized")
        return False

    def shutdown(self) -> None:
        """Shut down all backends and release resources."""
        for name, backend in self._backends.items():
            try:
                backend.shutdown()
                logger.info(f"Shut down backend: {name}")
            except Exception as e:
                logger.error(f"Error shutting down backend '{name}': {e}")

        self._active_backend = None
        self._initialized = False

    def get_monitors(self) -> list[MonitorInfo]:
        """Get list of available monitors from the active backend."""
        if not self._ensure_initialized():
            return []
        assert self._active_backend is not None
        try:
            return self._active_backend.get_monitors()
        except Exception as e:
            logger.error(f"Error getting monitors: {e}")
            return []

    def capture_monitor(
        self, monitor_index: int = 0, request_id: Optional[str] = None
    ) -> CaptureResult:
        """Capture a monitor with automatic fallback on failure.

        Args:
            monitor_index: Index of the monitor to capture.
            request_id: Optional request ID for tracking.

        Returns:
            CaptureResult with image data or error information.
        """
        rid = request_id or str(uuid.uuid4())

        if not self._ensure_initialized():
            return CaptureError(
                code=CaptureErrorCode.INITIALIZATION_FAILED,
                message="No capture backends available",
            ).to_result(rid)

        start_time = time.perf_counter()

        # Try active backend first, then fallbacks
        backends_to_try = self._get_backends_to_try()

        last_error: Optional[CaptureResult] = None

        for backend in backends_to_try:
            try:
                logger.debug(
                    f"Attempting capture on monitor {monitor_index} "
                    f"with backend '{backend.name}'"
                )
                result = backend.capture_monitor(monitor_index)
                result.request_id = rid
                result.capture_duration_ms = (time.perf_counter() - start_time) * 1000

                # Validate the result
                result.validate()

                if result.success:
                    # If we fell back, update active backend
                    if backend != self._active_backend:
                        logger.info(
                            f"Falling back from '{self.active_backend_name}' "
                            f"to '{backend.name}'"
                        )
                        self._active_backend = backend

                    logger.info(
                        f"Capture successful",
                        extra={
                            "request_id": rid,
                            "backend": backend.name,
                            "monitor": monitor_index,
                            "size": f"{result.width}x{result.height}",
                            "duration_ms": f"{result.capture_duration_ms:.1f}",
                        },
                    )
                    return result
                else:
                    last_error = result
                    logger.warning(
                        f"Capture validation failed on backend '{backend.name}': "
                        f"{result.error_code.value} - {result.error_message}"
                    )

            except Exception as e:
                logger.error(f"Capture error on backend '{backend.name}': {e}")
                last_error = CaptureError(
                    code=CaptureErrorCode.CAPTURE_FAILED,
                    message=str(e),
                    backend=backend.name,
                    monitor_index=monitor_index,
                ).to_result(rid)

        # All backends failed
        if last_error is not None:
            last_error.capture_duration_ms = (time.perf_counter() - start_time) * 1000
            return last_error

        return CaptureError(
            code=CaptureErrorCode.CAPTURE_FAILED,
            message="All capture backends failed",
        ).to_result(rid)

    def capture_window(
        self, window_title: str, request_id: Optional[str] = None
    ) -> CaptureResult:
        """Capture a specific window by title.

        Args:
            window_title: Title (or partial title) of the window to capture.
            request_id: Optional request ID for tracking.

        Returns:
            CaptureResult with image data or error information.
        """
        rid = request_id or str(uuid.uuid4())

        if not self._ensure_initialized():
            return CaptureError(
                code=CaptureErrorCode.INITIALIZATION_FAILED,
                message="No capture backends available",
            ).to_result(rid)

        start_time = time.perf_counter()
        backends_to_try = self._get_backends_to_try()

        for backend in backends_to_try:
            try:
                result = backend.capture_window(window_title)
                result.request_id = rid
                result.capture_duration_ms = (time.perf_counter() - start_time) * 1000
                result.validate()

                if result.success:
                    logger.info(
                        f"Window capture successful",
                        extra={
                            "request_id": rid,
                            "backend": backend.name,
                            "window": window_title,
                            "size": f"{result.width}x{result.height}",
                        },
                    )
                    return result
            except Exception as e:
                logger.error(f"Window capture error on '{backend.name}': {e}")

        return CaptureError(
            code=CaptureErrorCode.WINDOW_NOT_FOUND,
            message=f"Could not capture window: {window_title}",
        ).to_result(rid)

    def capture_region(
        self,
        x: int,
        y: int,
        width: int,
        height: int,
        monitor_index: int = 0,
        request_id: Optional[str] = None,
    ) -> CaptureResult:
        """Capture a specific region of the screen.

        Args:
            x: Left coordinate.
            y: Top coordinate.
            width: Region width.
            height: Region height.
            monitor_index: Monitor containing the region.
            request_id: Optional request ID for tracking.

        Returns:
            CaptureResult with image data or error information.
        """
        rid = request_id or str(uuid.uuid4())

        if not self._ensure_initialized():
            return CaptureError(
                code=CaptureErrorCode.INITIALIZATION_FAILED,
                message="No capture backends available",
            ).to_result(rid)

        if width <= 0 or height <= 0:
            return CaptureError(
                code=CaptureErrorCode.INVALID_DIMENSIONS,
                message=f"Invalid region dimensions: {width}x{height}",
            ).to_result(rid)

        start_time = time.perf_counter()
        backends_to_try = self._get_backends_to_try()

        for backend in backends_to_try:
            try:
                result = backend.capture_region(x, y, width, height, monitor_index)
                result.request_id = rid
                result.capture_duration_ms = (time.perf_counter() - start_time) * 1000
                result.validate()

                if result.success:
                    return result
            except Exception as e:
                logger.error(f"Region capture error on '{backend.name}': {e}")

        return CaptureError(
            code=CaptureErrorCode.CAPTURE_FAILED,
            message="Region capture failed on all backends",
        ).to_result(rid)

    def get_diagnostics(self) -> dict:
        """Get diagnostic information about the capture engine."""
        diag = {
            "initialized": self._initialized,
            "active_backend": self.active_backend_name,
            "available_backends": self.available_backends,
            "registered_backends": list(self._backends.keys()),
            "fallback_order": self._fallback_order,
            "monitors": [],
        }

        if self._initialized:
            monitors = self.get_monitors()
            diag["monitors"] = [
                {
                    "index": m.index,
                    "name": m.name,
                    "resolution": m.resolution,
                    "position": f"({m.x}, {m.y})",
                    "scale": m.scale_factor,
                    "primary": m.is_primary,
                }
                for m in monitors
            ]

        return diag

    # --- Private methods ---

    def _ensure_initialized(self) -> bool:
        """Ensure the engine is initialized, attempt initialization if not."""
        if not self._initialized:
            return self.initialize()
        return True

    def _register_default_backends(self) -> None:
        """Register the default capture backends."""
        # Import and register MSS backend (always available)
        try:
            from black_assistant.capture.mss_backend import MSSBackend
            self.register_backend(MSSBackend())
        except ImportError as e:
            logger.warning(f"MSS backend unavailable: {e}")

        # Import and register WGC backend (Windows 10+ only)
        try:
            from black_assistant.capture.wgc_backend import WGCBackend
            self.register_backend(WGCBackend())
        except ImportError as e:
            logger.info(f"WGC backend unavailable: {e}")

    def _build_fallback_order(self) -> list[str]:
        """Build the backend fallback order based on preference."""
        if self._preferred_backend == CaptureBackendType.AUTO:
            # Prefer WGC > MSS
            return ["wgc", "mss"]
        elif self._preferred_backend == CaptureBackendType.WGC:
            return ["wgc", "mss"]
        elif self._preferred_backend == CaptureBackendType.MSS:
            return ["mss", "wgc"]
        elif self._preferred_backend == CaptureBackendType.GDI:
            return ["gdi", "mss", "wgc"]
        else:
            return list(self._backends.keys())

    def _get_backends_to_try(self) -> list[CaptureBackendInterface]:
        """Get ordered list of backends to attempt."""
        result: list[CaptureBackendInterface] = []

        # Active backend first
        if self._active_backend is not None:
            result.append(self._active_backend)

        # Then fallbacks
        for name in self._fallback_order:
            backend = self._backends.get(name)
            if backend is not None and backend not in result and backend.is_available:
                result.append(backend)

        return result
