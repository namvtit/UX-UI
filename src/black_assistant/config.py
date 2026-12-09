"""Application configuration module for the Black desktop assistant.

Defines Pydantic-based settings with environment variable loading, validation,
and sensible defaults for all subsystems (Gemini AI, screen capture, HUD, logging).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
VALID_CAPTURE_BACKENDS = {"auto", "wgc", "mss", "gdi"}


class AppConfig(BaseSettings):
    """Core application configuration loaded from environment and defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="BLACK_",
        extra="ignore",
        populate_by_name=True,
    )

    # API Configuration
    api_key: Optional[SecretStr] = Field(
        default=None,
        validation_alias=AliasChoices(
            "GEMINI_API_KEY",
            "BLACK_GEMINI_API_KEY",
            "BLACK_API_KEY",
            "api_key",
        ),
        description="Google Gemini API key for multimodal vision inference.",
    )

    model_name: str = Field(
        default="gemini-2.0-flash",
        validation_alias=AliasChoices("BLACK_MODEL", "model_name"),
        description="Gemini model identifier for vision and text analysis.",
    )

    # Screen Capture Configuration
    capture_backend: str = Field(
        default="auto",
        validation_alias=AliasChoices("BLACK_CAPTURE_BACKEND", "capture_backend"),
        description="Screen capture backend engine ('auto', 'wgc', 'mss', 'gdi').",
    )

    # Logging Configuration
    log_level: str = Field(
        default="INFO",
        validation_alias=AliasChoices("BLACK_LOG_LEVEL", "log_level"),
        description="Application logging level (DEBUG, INFO, WARNING, ERROR, CRITICAL).",
    )

    log_dir: Path = Field(
        default_factory=lambda: Path("logs"),
        description="Directory for persisting application log files.",
    )

    log_filename: str = Field(
        default="black_assistant.log",
        description="Base log file name for file handler.",
    )

    log_to_file: bool = Field(
        default=True,
        description="Flag indicating whether to write structured logs to disk.",
    )

    log_to_console: bool = Field(
        default=True,
        description="Flag indicating whether to output logs to standard output.",
    )

    # Hotkeys and Input Settings
    hold_key: str = Field(
        default="alt",
        validation_alias=AliasChoices("BLACK_HOLD_KEY", "hold_key"),
        description="Hold key to trigger screen region selection overlay.",
    )

    trigger_hotkey: str = Field(
        default="alt+space",
        description="Global hotkey combination to activate HUD or trigger capture.",
    )

    cancel_hotkey: str = Field(
        default="escape",
        description="Global hotkey to abort ongoing capture or dismiss overlay.",
    )

    diagnostics_hotkey: str = Field(
        default="ctrl+alt+d",
        description="Global hotkey to toggle diagnostic HUD panel.",
    )

    # HUD Interface Settings
    hud_monitor: int = Field(
        default=0,
        ge=0,
        validation_alias=AliasChoices("BLACK_HUD_MONITOR", "hud_monitor"),
        description="Monitor index where the HUD interface should be displayed.",
    )

    hud_width: int = Field(
        default=420,
        ge=200,
        le=3840,
        description="Width of the floating HUD panel in pixels.",
    )

    hud_height: int = Field(
        default=640,
        ge=200,
        le=2160,
        description="Height of the floating HUD panel in pixels.",
    )

    hud_opacity: float = Field(
        default=0.96,
        ge=0.1,
        le=1.0,
        description="HUD panel opacity level from 0.1 to 1.0.",
    )

    hud_always_on_top: bool = Field(
        default=True,
        description="Whether HUD window maintains topmost Z-order.",
    )

    hud_border_radius: int = Field(
        default=12,
        ge=0,
        le=50,
        description="Border radius in pixels for the modern rounded HUD styling.",
    )

    hud_font_family: str = Field(
        default="Segoe UI Variable",
        description="Primary font family used for typography across HUD widgets.",
    )

    hud_font_size: int = Field(
        default=11,
        ge=8,
        le=36,
        description="Base font size in points for HUD text elements.",
    )

    # Timeout Settings
    capture_timeout_seconds: float = Field(
        default=5.0,
        gt=0.0,
        description="Maximum seconds to wait for a screen frame capture.",
    )

    api_timeout_seconds: float = Field(
        default=30.0,
        gt=0.0,
        description="Timeout in seconds for Gemini API multimodal inference calls.",
    )

    task_timeout_seconds: float = Field(
        default=60.0,
        gt=0.0,
        description="Total end-to-end timeout for task execution.",
    )

    @field_validator("capture_backend")
    @classmethod
    def validate_capture_backend(cls, value: str) -> str:
        """Validate and normalize capture backend choice."""
        normalized = value.strip().lower()
        if normalized not in VALID_CAPTURE_BACKENDS:
            raise ValueError(
                f"Invalid capture backend '{value}'. "
                f"Must be one of {sorted(VALID_CAPTURE_BACKENDS)}"
            )
        return normalized

    @field_validator("log_level")
    @classmethod
    def validate_log_level(cls, value: str) -> str:
        """Validate and normalize logging level."""
        normalized = value.strip().upper()
        if normalized not in VALID_LOG_LEVELS:
            raise ValueError(
                f"Invalid log level '{value}'. "
                f"Must be one of {sorted(VALID_LOG_LEVELS)}"
            )
        return normalized

    @field_validator("model_name")
    @classmethod
    def validate_model_name(cls, value: str) -> str:
        """Ensure model name is a non-empty string."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("Model name must not be empty.")
        return stripped

    def get_api_key_str(self) -> Optional[str]:
        """Return the unmasked API key as a string, or None if not set."""
        if self.api_key is None:
            return None
        return self.api_key.get_secret_value()

    def has_valid_api_key(self) -> bool:
        """Check if an API key is configured and non-empty."""
        key = self.get_api_key_str()
        return bool(key and key.strip())

    def get_log_file_path(self) -> Path:
        """Return the fully resolved log file path."""
        return self.log_dir / self.log_filename

    def ensure_directories(self) -> None:
        """Ensure necessary output directories like log_dir exist on disk."""
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def to_safe_dict(self) -> dict[str, Any]:
        """Export settings dictionary with sensitive credentials masked."""
        data = self.model_dump()
        if self.api_key is not None:
            data["api_key"] = "******"
        return data


def load_config(**overrides: Any) -> AppConfig:
    """Instantiate application configuration with optional parameter overrides.

    Args:
        **overrides: Key-value pairs to override environment and default settings.

    Returns:
        Validated AppConfig instance.
    """
    return AppConfig(**overrides)
