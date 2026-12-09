"""Tests for application configuration loading, validation, and environment variable overrides."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from black_assistant.config import AppConfig, load_config


def test_default_config() -> None:
    """Verify default configuration settings match system specifications."""
    config = AppConfig()

    assert config.model_name == "gemini-2.0-flash"
    assert config.capture_backend == "auto"
    assert config.log_level == "INFO"
    assert config.hud_monitor == 0
    assert config.hold_key == "alt"
    assert config.trigger_hotkey == "alt+space"
    assert config.cancel_hotkey == "escape"
    assert config.capture_timeout_seconds == 5.0
    assert config.api_timeout_seconds == 30.0
    assert config.task_timeout_seconds == 60.0
    assert config.hud_opacity == 0.96
    assert config.hud_always_on_top is True


def test_env_var_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify environment variables correctly override default configuration settings."""
    monkeypatch.setenv("GEMINI_API_KEY", "env-secret-api-key-999")
    monkeypatch.setenv("BLACK_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("BLACK_CAPTURE_BACKEND", "MSS")
    monkeypatch.setenv("BLACK_MODEL", "gemini-2.0-pro")
    monkeypatch.setenv("BLACK_HUD_MONITOR", "2")
    monkeypatch.setenv("BLACK_HOLD_KEY", "ctrl")

    config = AppConfig()

    assert config.get_api_key_str() == "env-secret-api-key-999"
    assert config.has_valid_api_key() is True
    assert config.log_level == "DEBUG"
    assert config.capture_backend == "mss"
    assert config.model_name == "gemini-2.0-pro"
    assert config.hud_monitor == 2
    assert config.hold_key == "ctrl"


def test_validation_invalid_log_level() -> None:
    """Verify that an invalid log level raises a Pydantic ValidationError."""
    with pytest.raises(ValidationError) as exc_info:
        AppConfig(log_level="SUPER_VERBOSE")
    assert "Invalid log level" in str(exc_info.value)


def test_validation_invalid_capture_backend() -> None:
    """Verify that an unsupported capture backend raises a Pydantic ValidationError."""
    with pytest.raises(ValidationError) as exc_info:
        AppConfig(capture_backend="directx_invalid")
    assert "Invalid capture backend" in str(exc_info.value)


def test_validation_empty_model_name() -> None:
    """Verify that an empty model string raises a Pydantic ValidationError."""
    with pytest.raises(ValidationError) as exc_info:
        AppConfig(model_name="   ")
    assert "Model name must not be empty" in str(exc_info.value)


def test_validation_negative_monitor() -> None:
    """Verify that a negative monitor index fails validation."""
    with pytest.raises(ValidationError):
        AppConfig(hud_monitor=-1)


def test_validation_invalid_timeouts() -> None:
    """Verify that zero or negative timeouts raise ValidationError."""
    with pytest.raises(ValidationError):
        AppConfig(capture_timeout_seconds=0.0)

    with pytest.raises(ValidationError):
        AppConfig(api_timeout_seconds=-10.0)


def test_to_safe_dict_redaction() -> None:
    """Verify that sensitive API keys are masked in to_safe_dict export."""
    config = AppConfig(api_key="super-secret-production-token")
    safe = config.to_safe_dict()

    assert safe["api_key"] == "******"
    assert safe["model_name"] == "gemini-2.0-flash"


def test_ensure_directories(temp_dir: Path) -> None:
    """Verify that ensure_directories creates log directory structure."""
    target_dir = temp_dir / "custom_black_logs"
    assert not target_dir.exists()

    config = AppConfig(log_dir=target_dir)
    config.ensure_directories()

    assert target_dir.exists()
    assert target_dir.is_dir()


def test_load_config_helper() -> None:
    """Verify load_config helper accepts kwargs overrides."""
    config = load_config(model_name="gemini-custom-exp", log_level="WARNING")
    assert config.model_name == "gemini-custom-exp"
    assert config.log_level == "WARNING"
