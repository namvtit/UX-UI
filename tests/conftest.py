"""Pytest fixtures for Black Assistant test suite."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Generator

import pytest
from PIL import Image

from black_assistant.config import AppConfig
from black_assistant.models import (
    AnalysisResult,
    CaptureBackend,
    CaptureResult,
    TaskRequest,
    TaskResult,
    TaskStatus,
    TaskType,
)


@pytest.fixture
def temp_dir(tmp_path: Path) -> Path:
    """Fixture providing a temporary directory Path."""
    return tmp_path


@pytest.fixture
def app_config(temp_dir: Path) -> AppConfig:
    """Fixture providing a test AppConfig instance."""
    return AppConfig(
        api_key="test-gemini-key-1234567890",
        model_name="gemini-2.0-flash",
        capture_backend="mss",
        log_level="DEBUG",
        log_dir=temp_dir / "logs",
        log_filename="test_run.log",
        log_to_file=False,
        log_to_console=False,
        hud_monitor=0,
        hud_width=320,
        hud_height=480,
    )


@pytest.fixture
def sample_image_bytes() -> bytes:
    """Fixture generating a valid 64x64 PNG image in memory."""
    img = Image.new("RGBA", (64, 64), color=(30, 144, 255, 255))
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.fixture
def sample_capture_result(sample_image_bytes: bytes) -> CaptureResult:
    """Fixture returning a valid CaptureResult instance."""
    return CaptureResult(
        image_data=sample_image_bytes,
        width=64,
        height=64,
        format="png",
        monitor_index=0,
        backend_used=CaptureBackend.MSS,
        metadata={"window_title": "Visual Studio Code", "dpi_scale": 1.0},
    )


@pytest.fixture
def sample_analysis_result() -> AnalysisResult:
    """Fixture returning a valid AnalysisResult instance."""
    return AnalysisResult(
        request_id="req-test-1234",
        content="Detected user editing Python code in VS Code editor.",
        model_used="gemini-2.0-flash",
        latency_ms=342.5,
        confidence=0.98,
        limitations=["Low contrast code highlights"],
        raw_response={"prompt_tokens": 120, "candidates_tokens": 45},
    )


@pytest.fixture
def sample_task_request() -> TaskRequest:
    """Fixture returning a valid TaskRequest instance."""
    return TaskRequest(
        task_type=TaskType.CAPTURE,
        payload={"monitor_index": 0, "region": [0, 0, 1920, 1080]},
        priority=10,
    )


@pytest.fixture
def sample_task_result(sample_analysis_result: AnalysisResult) -> TaskResult:
    """Fixture returning a valid TaskResult instance."""
    return TaskResult(
        request_id="task-test-5678",
        status=TaskStatus.COMPLETED,
        result=sample_analysis_result,
        duration_ms=450.0,
    )
