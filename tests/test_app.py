"""Tests for BlackAssistant application controller and lifecycle."""

from __future__ import annotations

import pytest
from PyQt6.QtWidgets import QApplication

from black_assistant.app import BlackAssistant
from black_assistant.config import AppConfig
from black_assistant.models import HUDState, TaskRequest, TaskStatus, TaskType


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Ensure QApplication instance is active for Qt tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_assistant_initialization(qapp: QApplication, app_config: AppConfig) -> None:
    """Verify assistant initializes in idle state with correct configuration."""
    assistant = BlackAssistant(config=app_config)

    assert assistant.is_running is False
    assert assistant.hud_state == HUDState.IDLE
    assert assistant.config.model_name == app_config.model_name


def test_assistant_start_stop(qapp: QApplication, app_config: AppConfig) -> None:
    """Verify start, stop, and toggle state changes and signals."""
    assistant = BlackAssistant(config=app_config)
    states_emitted: list[str] = []

    assistant.state_changed.connect(states_emitted.append)

    assistant.start()
    assert assistant.is_running is True
    assert states_emitted[-1] == "RUNNING"

    assistant.stop()
    assert assistant.is_running is False
    assert states_emitted[-1] == "STOPPED"

    assistant.toggle_active()
    assert assistant.is_running is True

    assistant.shutdown()
    assert assistant.is_running is False


def test_hud_state_transitions(qapp: QApplication, app_config: AppConfig) -> None:
    """Verify HUD state transitions emit signals."""
    assistant = BlackAssistant(config=app_config)
    hud_states: list[str] = []

    assistant.hud_state_changed.connect(hud_states.append)

    assistant.set_hud_state(HUDState.CAPTURING)
    assert assistant.hud_state == HUDState.CAPTURING
    assert hud_states[-1] == HUDState.CAPTURING.value

    assistant.set_hud_state(HUDState.PROCESSING)
    assert assistant.hud_state == HUDState.PROCESSING
    assert hud_states[-1] == HUDState.PROCESSING.value


def test_capture_trigger(qapp: QApplication, app_config: AppConfig) -> None:
    """Verify handle_capture_trigger transitions state and produces task."""
    assistant = BlackAssistant(config=app_config)

    task = assistant.handle_capture_trigger(monitor_index=1)
    assert task.task_type == TaskType.CAPTURE
    assert task.payload["monitor_index"] == 1
    assert assistant.hud_state == HUDState.CAPTURING


def test_handle_task_request(qapp: QApplication, app_config: AppConfig) -> None:
    """Verify task execution dispatch and result handling."""
    assistant = BlackAssistant(config=app_config)

    # Test Capture task
    task = TaskRequest(task_type=TaskType.CAPTURE)
    result = assistant.handle_task_request(task)

    assert result.status == TaskStatus.COMPLETED
    assert result.is_successful is True
    assert result.result is not None
    assert "skeleton operational" in result.result.content

    # Test Cancel task
    cancel_task = TaskRequest(task_type=TaskType.CANCEL)
    cancel_result = assistant.handle_task_request(cancel_task)
    assert cancel_result.status == TaskStatus.CANCELLED
    assert assistant.hud_state == HUDState.CANCELLED


def test_diagnostics_report(qapp: QApplication, app_config: AppConfig) -> None:
    """Verify diagnostics dictionary structure."""
    assistant = BlackAssistant(config=app_config)
    diag = assistant.show_diagnostics()

    assert "platform" in diag
    assert "python_version" in diag
    assert "subsystems" in diag
    assert "config" in diag
