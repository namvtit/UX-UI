"""Tests for structured logging, correlation IDs, secret sanitization, and timing."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from black_assistant.config import AppConfig
from black_assistant.logging_config import (
    PerformanceTimer,
    StructuredJsonFormatter,
    clear_correlation_id,
    correlation_context,
    get_correlation_id,
    sanitize_data,
    sanitize_text,
    set_correlation_id,
    setup_logging,
)


def test_sanitize_text_redacts_api_keys() -> None:
    """Verify regex patterns redact API keys and secrets."""
    sample_key = "AIzaSy" + "A" * 33
    raw_text = f"Using API key {sample_key} for authorization"
    sanitized = sanitize_text(raw_text)

    assert sample_key not in sanitized
    assert "***REDACTED***" in sanitized


def test_sanitize_data_structure() -> None:
    """Verify dictionary and list sanitization."""
    payload = {
        "api_key": "super_secret_value",
        "nested": {
            "token": "token12345",
            "safe_field": "hello world",
        },
        "items": ["safe", "api_key: secret_12345"],
    }
    sanitized = sanitize_data(payload)

    assert sanitized["api_key"] == "***REDACTED***"
    assert sanitized["nested"]["token"] == "***REDACTED***"
    assert sanitized["nested"]["safe_field"] == "hello world"
    assert sanitized["items"][0] == "safe"


def test_correlation_id_context() -> None:
    """Verify correlation ID tracking and context management."""
    clear_correlation_id()
    assert get_correlation_id() is None

    set_correlation_id("manual-id-123")
    assert get_correlation_id() == "manual-id-123"

    with correlation_context("scoped-id-456") as cid:
        assert cid == "scoped-id-456"
        assert get_correlation_id() == "scoped-id-456"

    assert get_correlation_id() == "manual-id-123"
    clear_correlation_id()
    assert get_correlation_id() is None


def test_structured_json_formatter() -> None:
    """Verify JSON formatting output."""
    formatter = StructuredJsonFormatter()
    record = logging.LogRecord(
        name="test_logger",
        level=logging.INFO,
        pathname=__file__,
        lineno=42,
        msg="Hello %s",
        args=("world",),
        exc_info=None,
    )
    record.correlation_id = "test-cid-999"

    formatted_str = formatter.format(record)
    data = json.loads(formatted_str)

    assert data["message"] == "Hello world"
    assert data["correlation_id"] == "test-cid-999"
    assert data["level"] == "INFO"
    assert data["logger"] == "test_logger"
    assert "timestamp" in data


def test_performance_timer() -> None:
    """Verify PerformanceTimer records elapsed time."""
    with PerformanceTimer("sample_work") as timer:
        # simulate brief work
        sum(i * i for i in range(1000))

    assert timer.duration_ms >= 0.0
    assert timer.operation_name == "sample_work"
