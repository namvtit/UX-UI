"""Black: High-performance Windows Desktop AI Assistant.

Black integrates screen perception, Google Gemini 2.0 multimodal reasoning,
and a modern HUD interface designed for seamless desktop workflow augmentation.
"""

from __future__ import annotations

from black_assistant.app import BlackAssistant
from black_assistant.config import AppConfig, load_config
from black_assistant.gemini import (
    AnalysisRequest,
    AnalysisResponse,
    AnalysisType,
    GeminiAPIError,
    GeminiConfig,
    GeminiGateway,
    GeminiGatewayError,
)
from black_assistant.hud import (
    HUDConfig,
    HUDOverlay,
    HUDState,
    SettingsDialog,
)
from black_assistant.input_manager import (
    HotkeyAction,
    HotkeyConfig,
    HotkeySignals,
    InputManager,
    format_hotkey_combo,
)
from black_assistant.models import (
    AnalysisResult,
    CaptureBackend,
    CaptureError,
    CaptureException,
    CaptureResult,
    ErrorCode,
    TaskRequest,
    TaskResult,
    TaskStatus,
    TaskType,
)

__version__ = "1.0.0"
__author__ = "Black Team"

__all__ = [
    "__version__",
    "__author__",
    "AppConfig",
    "load_config",
    "BlackAssistant",
    "AnalysisResult",
    "CaptureBackend",
    "CaptureError",
    "CaptureException",
    "CaptureResult",
    "ErrorCode",
    "HUDState",
    "TaskRequest",
    "TaskResult",
    "TaskStatus",
    "TaskType",
    "InputManager",
    "HotkeyAction",
    "HotkeyConfig",
    "HotkeySignals",
    "format_hotkey_combo",
    "AnalysisRequest",
    "AnalysisResponse",
    "AnalysisType",
    "GeminiAPIError",
    "GeminiConfig",
    "GeminiGateway",
    "GeminiGatewayError",
    "HUDOverlay",
    "HUDConfig",
    "SettingsDialog",
]
