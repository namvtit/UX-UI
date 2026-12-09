"""Core domain and data models for Black desktop assistant.

Defines Pydantic models and Enums for screen capture results, AI multimodal analysis,
background task lifecycle, error representation, and HUD states.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ErrorCode(str, Enum):
    """Standardized error codes across screen capture and AI processing."""

    CAPTURE_FAILED = "CAPTURE_FAILED"
    BLANK_FRAME = "BLANK_FRAME"
    DPI_MISMATCH = "DPI_MISMATCH"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    TIMEOUT = "TIMEOUT"
    API_ERROR = "API_ERROR"
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    SUBSYSTEM_ERROR = "SUBSYSTEM_ERROR"
    UNKNOWN = "UNKNOWN"


class CaptureBackend(str, Enum):
    """Supported screen capture backend technologies."""

    WGC = "wgc"
    MSS = "mss"
    GDI = "gdi"
    AUTO = "auto"


class HUDState(str, Enum):
    """Lifecycle states of the Heads-Up Display (HUD) overlay."""

    IDLE = "IDLE"
    CAPTURING = "CAPTURING"
    PROCESSING = "PROCESSING"
    READY = "READY"
    ERROR = "ERROR"
    CANCELLED = "CANCELLED"


class TaskType(str, Enum):
    """Task classifications accepted by the processing pipeline."""

    CAPTURE = "CAPTURE"
    TEXT = "TEXT"
    CANCEL = "CANCEL"


class TaskStatus(str, Enum):
    """Status states for asynchronous task execution."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


class CaptureError(BaseModel):
    """Structured capture error representation."""

    model_config = ConfigDict(frozen=True)

    error_code: ErrorCode
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CaptureException(Exception):
    """Domain exception wrapping a structured CaptureError."""

    def __init__(self, error: CaptureError) -> None:
        super().__init__(f"[{error.error_code.value}] {error.message}")
        self.error = error


class CaptureResult(BaseModel):
    """Immutable result of a screen capture operation."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    image_data: bytes
    width: int = Field(gt=0, description="Image width in pixels")
    height: int = Field(gt=0, description="Image height in pixels")
    format: str = Field(default="png", description="Image encoding format (e.g. png, raw, bmp)")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    monitor_index: int = Field(default=0, ge=0)
    backend_used: CaptureBackend
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("format")
    @classmethod
    def normalize_format(cls, value: str) -> str:
        """Normalize format string to lower case."""
        return value.strip().lower()

    @property
    def size_bytes(self) -> int:
        """Return raw byte size of the captured image data."""
        return len(self.image_data)

    @property
    def dimensions(self) -> tuple[int, int]:
        """Return (width, height) tuple."""
        return self.width, self.height


class AnalysisResult(BaseModel):
    """Structured response from the Gemini multimodal AI reasoning engine."""

    request_id: str
    content: str = Field(description="Generated analysis text or response")
    model_used: str = Field(description="Name/version of the Gemini model used")
    latency_ms: float = Field(ge=0.0, description="API round-trip latency in milliseconds")
    confidence: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Optional model confidence score between 0.0 and 1.0",
    )
    limitations: list[str] = Field(
        default_factory=list,
        description="Any potential quality limitations or disclaimers noted by the model",
    )
    raw_response: Optional[dict[str, Any]] = Field(
        default=None,
        description="Optional raw payload or token usage statistics",
    )


class TaskRequest(BaseModel):
    """Task submission request for asynchronous pipeline scheduling."""

    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    task_type: TaskType
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    priority: int = Field(default=0, description="Priority level (higher values execute first)")


class TaskResult(BaseModel):
    """Final outcome and metadata of a completed or failed task."""

    request_id: str
    status: TaskStatus
    result: Optional[AnalysisResult] = None
    error: Optional[str] = None
    duration_ms: float = Field(default=0.0, ge=0.0)

    @property
    def is_successful(self) -> bool:
        """Check whether task finished successfully with a result."""
        return self.status == TaskStatus.COMPLETED and self.result is not None
