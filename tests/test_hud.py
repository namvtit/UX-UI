"""Unit tests for the HUD subsystem and overlay window in Black assistant."""

from __future__ import annotations

import time
from unittest.mock import MagicMock

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from black_assistant.config import AppConfig
from black_assistant.hud import (
    HUDConfig,
    HUDOverlay,
    HUDSpinner,
    HUDState,
    SettingsDialog,
)


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Ensure a QApplication instance exists for GUI tests."""
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestHUDConfig:
    """Tests for HUD configuration model."""

    def test_default_config(self) -> None:
        """Verify default configuration parameters."""
        cfg = HUDConfig()
        assert cfg.width == 400
        assert cfg.height == 300
        assert cfg.opacity == 0.92
        assert cfg.corner_radius == 12
        assert cfg.font_size == 13
        assert cfg.monitor_index == 0
        assert cfg.position == "bottom-right"
        assert cfg.animation_duration == 200
        assert cfg.auto_hide_delay == 30000
        assert cfg.margin == 24

    def test_from_app_config(self) -> None:
        """Verify factory mapping from AppConfig."""
        app_cfg = AppConfig(
            hud_width=500,
            hud_height=350,
            hud_opacity=0.88,
            hud_border_radius=16,
            hud_font_size=12,
            hud_monitor=1,
        )
        hud_cfg = HUDConfig.from_app_config(app_cfg)
        assert hud_cfg.width == 500
        assert hud_cfg.height == 350
        assert hud_cfg.opacity == 0.88
        assert hud_cfg.corner_radius == 16
        assert hud_cfg.font_size == 12
        assert hud_cfg.monitor_index == 1


class TestHUDSpinner:
    """Tests for lightweight animated spinner."""

    def test_spinner_lifecycle(self, qapp: QApplication) -> None:
        """Verify start, stop, and rotate actions."""
        spinner = HUDSpinner(size=30)
        assert not spinner._timer.isActive()

        spinner.start()
        assert spinner._timer.isActive()

        spinner._rotate()
        assert spinner._angle == 12.0

        spinner.stop()
        assert not spinner._timer.isActive()


class TestHUDOverlay:
    """Tests for HUDOverlay window states, click-through, positioning, and interactions."""

    def test_initialization_flags_and_attributes(self, qapp: QApplication) -> None:
        """Verify window flags and translucent background attributes."""
        overlay = HUDOverlay()
        flags = overlay.windowFlags()

        assert bool(flags & Qt.WindowType.FramelessWindowHint)
        assert bool(flags & Qt.WindowType.WindowStaysOnTopHint)
        assert bool(flags & Qt.WindowType.Tool)
        assert overlay.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert overlay.current_state == HUDState.IDLE
        overlay.close()

    def test_click_through_behavior(self, qapp: QApplication) -> None:
        """Verify click-through is enabled in IDLE and disabled in READY/ERROR/PROCESSING."""
        overlay = HUDOverlay()

        # In IDLE, should be click-through
        overlay.set_state(HUDState.IDLE)
        assert bool(overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput)

        # In CAPTURING, click-through
        overlay.set_state(HUDState.CAPTURING)
        assert bool(overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput)

        # In PROCESSING, interactive (not click-through)
        overlay.set_state(HUDState.PROCESSING)
        assert not bool(overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput)

        # In READY, interactive (not click-through)
        overlay.set_state(HUDState.READY)
        assert not bool(overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput)

        # In ERROR, interactive (not click-through)
        overlay.set_state(HUDState.ERROR)
        assert not bool(overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput)

        overlay.close()

    def test_state_transitions(self, qapp: QApplication) -> None:
        """Verify state machine page changes and signal emissions."""
        overlay = HUDOverlay()
        state_history: list[str] = []
        overlay.state_changed.connect(state_history.append)

        # 1. CAPTURING
        overlay.set_state(HUDState.CAPTURING, data="Scanning region")
        assert overlay.current_state == HUDState.CAPTURING
        assert overlay._stack.currentWidget() == overlay._page_capturing
        assert overlay._capture_spinner._timer.isActive()
        assert overlay._capture_sublabel.text() == "Scanning region"

        # 2. PROCESSING
        overlay.set_state(HUDState.PROCESSING, data="Reasoning model...")
        assert overlay.current_state == HUDState.PROCESSING
        assert overlay._stack.currentWidget() == overlay._page_processing
        assert overlay._process_spinner._timer.isActive()
        assert overlay._stopwatch_timer.isActive()

        # 3. READY
        overlay.set_result("## Markdown Analysis\n- Point A\n- Point B")
        assert overlay.current_state == HUDState.READY
        assert overlay._stack.currentWidget() == overlay._page_ready
        assert not overlay._process_spinner._timer.isActive()
        assert not overlay._stopwatch_timer.isActive()
        assert "Point A" in overlay._result_text.toPlainText()

        # 4. ERROR
        overlay.set_error("Failed to connect to Gemini API")
        assert overlay.current_state == HUDState.ERROR
        assert overlay._stack.currentWidget() == overlay._page_error
        assert "Failed to connect to Gemini API" in overlay._error_text.text()

        # 5. CANCELLED
        overlay.set_state(HUDState.CANCELLED)
        assert overlay.current_state == HUDState.CANCELLED
        assert overlay._stack.currentWidget() == overlay._page_cancelled
        assert overlay._cancel_timer.isActive()

        # 6. IDLE
        overlay.set_state(HUDState.IDLE)
        assert overlay.current_state == HUDState.IDLE
        assert overlay._stack.currentWidget() == overlay._page_idle

        assert "CAPTURING" in state_history
        assert "PROCESSING" in state_history
        assert "READY" in state_history
        assert "ERROR" in state_history
        assert "CANCELLED" in state_history
        assert "IDLE" in state_history
        overlay.close()

    def test_positioning_on_monitor(self, qapp: QApplication) -> None:
        """Verify monitor positioning calculations for each corner/center."""
        cfg = HUDConfig(width=300, height=200, margin=10)
        overlay = HUDOverlay(config=cfg)

        screen = qapp.primaryScreen()
        avail = screen.availableGeometry()

        # Bottom-right
        overlay.config.position = "bottom-right"
        overlay._position_on_monitor(0)
        assert overlay.x() == avail.right() - 300 - 10 + 1
        assert overlay.y() == avail.bottom() - 200 - 10 + 1

        # Bottom-left
        overlay.config.position = "bottom-left"
        overlay._position_on_monitor(0)
        assert overlay.x() == avail.left() + 10
        assert overlay.y() == avail.bottom() - 200 - 10 + 1

        # Top-right
        overlay.config.position = "top-right"
        overlay._position_on_monitor(0)
        assert overlay.x() == avail.right() - 300 - 10 + 1
        assert overlay.y() == avail.top() + 10

        # Top-left
        overlay.config.position = "top-left"
        overlay._position_on_monitor(0)
        assert overlay.x() == avail.left() + 10
        assert overlay.y() == avail.top() + 10

        # Center
        overlay.config.position = "center"
        overlay._position_on_monitor(0)
        assert overlay.x() == avail.left() + (avail.width() - 300) // 2
        assert overlay.y() == avail.top() + (avail.height() - 200) // 2

        overlay.close()

    def test_hold_to_reveal_interactions(self, qapp: QApplication) -> None:
        """Verify on_hold_start and on_hold_release behaviors."""
        overlay = HUDOverlay()

        # Hold start should trigger fade-in
        overlay.on_hold_start()
        assert not overlay._hold_release_timer.isActive()

        # Hold release in IDLE triggers fade-out timer
        overlay.set_state(HUDState.IDLE)
        overlay.on_hold_release()
        assert overlay._hold_release_timer.isActive()

        # Timeout expires
        overlay._on_hold_release_timeout()
        assert overlay.current_state == HUDState.IDLE

        overlay.close()

    def test_user_retry_and_dismiss_signals(self, qapp: QApplication) -> None:
        """Verify user clicking retry and dismiss emits signals."""
        overlay = HUDOverlay()

        retries: list[bool] = []
        dismissals: list[bool] = []

        overlay.retry_requested.connect(lambda: retries.append(True))
        overlay.dismissed.connect(lambda: dismissals.append(True))

        overlay._on_retry()
        assert len(retries) == 1

        overlay._on_user_dismiss()
        assert len(dismissals) == 1
        assert overlay.current_state == HUDState.IDLE

        overlay.close()

    def test_auto_hide_and_hover_pause(self, qapp: QApplication) -> None:
        """Verify auto-hide timer starts in READY and pauses on mouse hover."""
        cfg = HUDConfig(auto_hide_delay=5000)
        overlay = HUDOverlay(config=cfg)

        overlay.set_result("Result content")
        assert overlay._auto_hide_timer.isActive()

        # Mouse hover pauses auto-hide
        overlay.enterEvent(None)
        assert not overlay._auto_hide_timer.isActive()

        # Mouse leave resumes auto-hide
        overlay.leaveEvent(None)
        assert overlay._auto_hide_timer.isActive()

        overlay.close()

    def test_copy_to_clipboard(self, qapp: QApplication) -> None:
        """Verify copying analysis result to clipboard."""
        overlay = HUDOverlay()
        overlay.set_result("Test result for clipboard")

        overlay._copy_to_clipboard()
        clipboard = qapp.clipboard()
        assert clipboard.text() == "Test result for clipboard"
        assert overlay._copy_button.text() == "Copied! ✓"

        overlay.close()


class TestSettingsDialog:
    """Tests for SettingsDialog form, fields, and signal emission."""

    def test_settings_dialog_save(self, qapp: QApplication) -> None:
        """Verify SettingsDialog collects inputs and emits settings_changed."""
        initial = {
            "api_key": "initial_key",
            "model_name": "gemini-1.5-pro",
            "monitor_index": 0,
            "position": "top-left",
            "hold_key": "Left Alt",
        }
        dialog = SettingsDialog(current_settings=initial)

        assert dialog.api_key_input.text() == "initial_key"
        assert dialog.model_combo.currentText() == "gemini-1.5-pro"
        assert dialog.pos_combo.currentText() == "top-left"
        assert dialog.hold_combo.currentText() == "Left Alt"

        # Change fields
        dialog.api_key_input.setText("updated_key_123")
        dialog.model_combo.setCurrentText("gemini-2.0-flash")
        dialog.pos_combo.setCurrentText("bottom-right")

        emitted_settings: list[dict] = []
        dialog.settings_changed.connect(emitted_settings.append)

        dialog._on_save()

        assert len(emitted_settings) == 1
        assert emitted_settings[0]["api_key"] == "updated_key_123"
        assert emitted_settings[0]["model_name"] == "gemini-2.0-flash"
        assert emitted_settings[0]["position"] == "bottom-right"
        assert emitted_settings[0]["monitor_index"] == 0

        dialog.close()
