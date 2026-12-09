"""Tests for domain data models, Enums, serialization, and validation."""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from pydantic import ValidationError

from black_assistant.models import (
    AnalysisResult,
    CaptureBackend,
    CaptureError,
    CaptureException,
    CaptureResult,
    ErrorCode,
    HUDState,
    TaskRequest,
    TaskResult,
    TaskStatus,
    TaskType,
)


class TestCaptureResult:
    """Tests for the CaptureResult data model."""

    def test_valid_capture_result(self, sample_image_bytes: bytes) -> None:
        """Verify CaptureResult properties, sizing, and normalization."""
        result = CaptureResult(
            image_data=sample_image_bytes,
            width=1920,
            height=1080,
            format="PNG",
            backend_used=CaptureBackend.WGC,
            metadata={"source": "desktop"},
        )

        assert result.width == 1920
        assert result.height == 1080
        assert result.format == "png"  # normalized
        assert result.dimensions == (1920, 1080)
        assert result.size_bytes == len(sample_image_bytes)
        assert result.backend_used == CaptureBackend.WGC
        assert result.metadata["source"] == "desktop"
        assert uuid.UUID(result.request_id)  # Auto-generated valid UUID

    def test_invalid_dimensions(self, sample_image_bytes: bytes) -> None:
        """Verify that zero or negative dimensions raise ValidationError."""
        with pytest.raises(ValidationError):
            CaptureResult(
                image_data=sample_image_bytes,
                width=0,
                height=1080,
                backend_used=CaptureBackend.MSS,
            )

        with pytest.raises(ValidationError):
            CaptureResult(
                image_data=sample_image_bytes,
                width=1920,
                height=-5,
                backend_used=CaptureBackend.GDI,
            )


class TestAnalysisResult:
    """Tests for the AnalysisResult model."""

    def test_valid_analysis_serialization(self) -> None:
        """Verify AnalysisResult serialization and deserialization."""
        analysis = AnalysisResult(
            request_id="req-999",
            content="Summary of window content.",
            model_used="gemini-2.0-flash",
            latency_ms=125.4,
            confidence=0.95,
            limitations=["Window partially occluded"],
            raw_response={"tokens": 42},
        )

        dumped = analysis.model_dump()
        assert dumped["request_id"] == "req-999"
        assert dumped["content"] == "Summary of window content."
        assert dumped["confidence"] == 0.95

        # Roundtrip JSON
        json_str = analysis.model_dump_json()
        restored = AnalysisResult.model_validate_json(json_str)
        assert restored.request_id == analysis.request_id
        assert restored.content == analysis.content
        assert restored.latency_ms == analysis.latency_ms

    def test_invalid_confidence_range(self) -> None:
        """Verify confidence scores outside [0.0, 1.0] raise ValidationError."""
        with pytest.raises(ValidationError):
            AnalysisResult(
                request_id="req-err",
                content="test",
                model_used="gemini-2.0-flash",
                latency_ms=10.0,
                confidence=1.5,
            )

        with pytest.raises(ValidationError):
            AnalysisResult(
                request_id="req-err",
                content="test",
                model_used="gemini-2.0-flash",
                latency_ms=10.0,
                confidence=-0.1,
            )


class TestTaskModels:
    """Tests for TaskRequest and TaskResult models."""

    def test_task_request_defaults(self) -> None:
        """Verify TaskRequest auto-generated fields and enum validation."""
        req = TaskRequest(
            task_type=TaskType.CAPTURE,
            payload={"action": "full_screen"},
        )

        assert uuid.UUID(req.request_id)
        assert req.task_type == TaskType.CAPTURE
        assert req.payload["action"] == "full_screen"
        assert req.priority == 0
        assert isinstance(req.created_at, datetime)

    def test_task_result_success(self, sample_analysis_result: AnalysisResult) -> None:
        """Verify TaskResult success status evaluation."""
        result = TaskResult(
            request_id="req-456",
            status=TaskStatus.COMPLETED,
            result=sample_analysis_result,
            duration_ms=250.0,
        )

        assert result.is_successful is True
        assert result.status == TaskStatus.COMPLETED
        assert result.result == sample_analysis_result
        assert result.error is None

    def test_task_result_failure(self) -> None:
        """Verify TaskResult failure status evaluation."""
        result = TaskResult(
            request_id="req-456",
            status=TaskStatus.FAILED,
            error="API quota exceeded",
            duration_ms=120.0,
        )

        assert result.is_successful is False
        assert result.error == "API quota exceeded"


class TestErrorsAndEnums:
    """Tests for ErrorCode, CaptureError, and CaptureException."""

    def test_capture_error_and_exception(self) -> None:
        """Verify CaptureError structure and CaptureException raising."""
        error = CaptureError(
            error_code=ErrorCode.DPI_MISMATCH,
            message="Display scaling changed during capture operation",
            details={"monitor": 0, "dpi": 150},
        )

        assert error.error_code == ErrorCode.DPI_MISMATCH
        assert error.details["dpi"] == 150

        exc = CaptureException(error)
        assert "[DPI_MISMATCH]" in str(exc)
        assert "Display scaling changed" in str(exc)
        assert exc.error == error

    def test_enum_members(self) -> None:
        """Verify expected members of core domain Enums."""
        assert HUDState.IDLE.value == "IDLE"
        assert HUDState.CAPTURING.value == "CAPTURING"
        assert HUDState.PROCESSING.value == "PROCESSING"

        assert CaptureBackend.WGC.value == "wgc"
        assert CaptureBackend.MSS.value == "mss"
        assert CaptureBackend.GDI.value == "gdi"

        assert ErrorCode.CAPTURE_FAILED.value == "CAPTURE_FAILED"
        assert ErrorCode.BLANK_FRAME.value == "BLANK_FRAME"
        assert ErrorCode.TIMEOUT.value == "TIMEOUT"
