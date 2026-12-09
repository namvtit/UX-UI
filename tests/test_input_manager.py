"""Unit tests for the InputManager subsystem in Black assistant."""

from __future__ import annotations

import time
from unittest.mock import MagicMock, patch

import pytest
from PyQt6.QtCore import QCoreApplication

from black_assistant.input_manager import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    VK_LMENU,
    VK_SPACE,
    HotkeyAction,
    HotkeyConfig,
    HotkeySignals,
    InputManager,
    format_hotkey_combo,
)


@pytest.fixture(scope="session")
def qapp() -> QCoreApplication:
    """Ensure a QCoreApplication exists for Qt signals."""
    app = QCoreApplication.instance()
    if app is None:
        app = QCoreApplication([])
    return app


class TestHotkeyConfig:
    """Tests for HotkeyAction, HotkeyConfig, and formatting helpers."""

    def test_hotkey_action_enum(self) -> None:
        """Verify HotkeyAction enumeration members."""
        assert HotkeyAction.CAPTURE_SCREEN == "CAPTURE_SCREEN"
        assert HotkeyAction.ANALYZE_TEXT == "ANALYZE_TEXT"
        assert HotkeyAction.HOLD_REVEAL == "HOLD_REVEAL"
        assert HotkeyAction.TOGGLE_HUD == "TOGGLE_HUD"

    def test_format_hotkey_combo(self) -> None:
        """Verify string formatting of key combinations."""
        res1 = format_hotkey_combo(MOD_CONTROL | MOD_SHIFT, 0x31)
        assert res1 == "Ctrl+Shift+1"

        res2 = format_hotkey_combo(MOD_ALT, VK_SPACE)
        assert res2 == "Alt+Space"

        res3 = format_hotkey_combo(MOD_CONTROL | MOD_ALT, 0x41)  # 'A'
        assert res3 == "Ctrl+Alt+A"

    def test_hotkey_config_properties(self) -> None:
        """Verify HotkeyConfig attributes and dictionary conversion."""
        config = HotkeyConfig(
            action=HotkeyAction.CAPTURE_SCREEN,
            modifiers=MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT,
            vk_code=0x31,
            description="Capture screen test",
        )
        assert config.action == HotkeyAction.CAPTURE_SCREEN
        assert config.key_string == "Ctrl+Shift+1"

        d = config.to_dict()
        assert d["action"] == "CAPTURE_SCREEN"
        assert d["vk_code"] == 0x31
        assert d["key_combination"] == "Ctrl+Shift+1"
        assert d["description"] == "Capture screen test"


class TestHotkeySignals:
    """Tests for Qt signal bus."""

    def test_signals_emission(self, qapp: QCoreApplication) -> None:
        """Verify HotkeySignals emit correctly."""
        signals = HotkeySignals()

        received_hotkeys: list[str] = []
        hold_starts: list[bool] = []
        hold_releases: list[bool] = []

        signals.hotkey_pressed.connect(received_hotkeys.append)
        signals.hold_started.connect(lambda: hold_starts.append(True))
        signals.hold_released.connect(lambda: hold_releases.append(True))

        signals.hotkey_pressed.emit("CAPTURE_SCREEN")
        signals.hold_started.emit()
        signals.hold_released.emit()

        assert received_hotkeys == ["CAPTURE_SCREEN"]
        assert len(hold_starts) == 1
        assert len(hold_releases) == 1


class TestInputManager:
    """Tests for InputManager runtime lifecycle, debouncing, and hold monitoring."""

    def test_default_initialization(self, qapp: QCoreApplication) -> None:
        """Verify InputManager initializes default shortcuts and properties."""
        manager = InputManager()
        assert not manager.is_running
        assert manager.hold_vk == VK_LMENU

        hotkeys = manager.get_registered_hotkeys()
        assert len(hotkeys) == 2
        assert hotkeys[0]["action"] == "CAPTURE_SCREEN"
        assert hotkeys[0]["key_combination"] == "Ctrl+Shift+1"
        assert hotkeys[1]["action"] == "ANALYZE_TEXT"
        assert hotkeys[1]["key_combination"] == "Ctrl+Shift+2"

    def test_custom_hotkeys(self, qapp: QCoreApplication) -> None:
        """Verify InputManager accepts custom HotkeyConfig list."""
        custom = [
            HotkeyConfig(
                action=HotkeyAction.TOGGLE_HUD,
                modifiers=MOD_ALT,
                vk_code=VK_SPACE,
                description="Toggle HUD",
            )
        ]
        manager = InputManager(hotkeys=custom)
        hotkeys = manager.get_registered_hotkeys()
        assert len(hotkeys) == 1
        assert hotkeys[0]["action"] == "TOGGLE_HUD"
        assert hotkeys[0]["key_combination"] == "Alt+Space"

    def test_set_hold_vk(self, qapp: QCoreApplication) -> None:
        """Verify modifying the Hold-to-Reveal virtual key."""
        manager = InputManager()
        manager.set_hold_vk(VK_SPACE)
        assert manager.hold_vk == VK_SPACE

    def test_trigger_action_manually(self, qapp: QCoreApplication) -> None:
        """Verify manual programmatic action trigger."""
        manager = InputManager()
        actions: list[str] = []
        manager.signals.hotkey_pressed.connect(actions.append)

        manager.trigger_action(HotkeyAction.CAPTURE_SCREEN)
        assert actions == ["CAPTURE_SCREEN"]

        manager.trigger_action("CUSTOM_ACTION")
        assert actions == ["CAPTURE_SCREEN", "CUSTOM_ACTION"]

    def test_debouncing_logic(self, qapp: QCoreApplication) -> None:
        """Verify debouncing ignores repeated triggers within 300ms."""
        manager = InputManager(debounce_ms=300)
        actions: list[str] = []
        manager.signals.hotkey_pressed.connect(actions.append)

        # Trigger hotkey 1
        manager._handle_hotkey(1)
        assert len(actions) == 1
        assert actions[0] == "CAPTURE_SCREEN"

        # Immediate second trigger (within 300ms) should be ignored
        manager._handle_hotkey(1)
        assert len(actions) == 1

        # Simulate elapsed time beyond debounce window
        manager._last_fire_time[1] -= 0.35
        manager._handle_hotkey(1)
        assert len(actions) == 2

    def test_hold_transitions_and_auto_release(self, qapp: QCoreApplication) -> None:
        """Verify hold detection edge transitions and 10-second timeout auto-release."""
        manager = InputManager(hold_timeout_seconds=2.0)
        hold_starts: list[bool] = []
        hold_releases: list[bool] = []

        manager.signals.hold_started.connect(lambda: hold_starts.append(True))
        manager.signals.hold_released.connect(lambda: hold_releases.append(True))

        # 1. Simulate key down (GetAsyncKeyState returns 0x8000)
        with patch("black_assistant.input_manager._user32.GetAsyncKeyState", return_value=0x8000):
            manager._check_hold_key()
            assert len(hold_starts) == 1
            assert manager._hold_active

            # Key remains held (no new start signal)
            manager._check_hold_key()
            assert len(hold_starts) == 1

            # Simulate timeout (exceeding 2.0s hold limit)
            manager._hold_start_time -= 2.5
            manager._check_hold_key()
            assert not manager._hold_active
            assert len(hold_releases) == 1
            assert manager._hold_suppressed_until_up

            # While still held down physically, suppressed state prevents re-triggering
            manager._check_hold_key()
            assert len(hold_starts) == 1

        # 2. Key physically released (GetAsyncKeyState returns 0)
        with patch("black_assistant.input_manager._user32.GetAsyncKeyState", return_value=0):
            manager._check_hold_key()
            assert not manager._hold_suppressed_until_up
            assert not manager._hold_active

    def test_start_stop_lifecycle(self, qapp: QCoreApplication) -> None:
        """Verify thread starts, registers hotkeys, and cleanly stops."""
        manager = InputManager()
        started = manager.start()
        assert started
        assert manager.is_running

        registered = manager.get_registered_hotkeys()
        assert all(h["is_registered"] for h in registered)

        # Context manager exit or stop
        manager.stop()
        assert not manager.is_running

    def test_context_manager(self, qapp: QCoreApplication) -> None:
        """Verify InputManager works as a context manager."""
        with InputManager() as mgr:
            assert mgr.is_running
        assert not mgr.is_running
