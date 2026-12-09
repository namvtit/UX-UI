"""Input Manager - Global hotkeys and Hold-to-Reveal control.

Provides system-wide keyboard shortcut registration and hold-to-reveal monitoring
for the Black Windows desktop AI assistant using the Win32 API via ctypes.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass, field
from enum import Enum
import logging
import threading
import time
from typing import Any, Optional

from PyQt6.QtCore import QObject, pyqtSignal

logger = logging.getLogger("black_assistant.input_manager")

# Win32 Modifier Constants
MOD_ALT: int = 0x0001
MOD_CONTROL: int = 0x0002
MOD_SHIFT: int = 0x0004
MOD_WIN: int = 0x0008
MOD_NOREPEAT: int = 0x4000

# Win32 Message Constants
WM_QUIT: int = 0x0012
WM_TIMER: int = 0x0113
WM_HOTKEY: int = 0x0312

# Common Virtual Key Codes
VK_LBUTTON: int = 0x01
VK_RBUTTON: int = 0x02
VK_CANCEL: int = 0x03
VK_BACK: int = 0x08
VK_TAB: int = 0x09
VK_CLEAR: int = 0x0C
VK_RETURN: int = 0x0D
VK_SHIFT: int = 0x10
VK_CONTROL: int = 0x11
VK_MENU: int = 0x12  # Alt key
VK_PAUSE: int = 0x13
VK_CAPITAL: int = 0x14
VK_ESCAPE: int = 0x1B
VK_SPACE: int = 0x20
VK_PRIOR: int = 0x21  # Page Up
VK_NEXT: int = 0x22  # Page Down
VK_END: int = 0x23
VK_HOME: int = 0x24
VK_LEFT: int = 0x25
VK_UP: int = 0x26
VK_RIGHT: int = 0x27
VK_DOWN: int = 0x28
VK_SNAPSHOT: int = 0x2C  # Print Screen
VK_INSERT: int = 0x2D
VK_DELETE: int = 0x2E
VK_LSHIFT: int = 0xA0
VK_RSHIFT: int = 0xA1
VK_LCONTROL: int = 0xA2
VK_RCONTROL: int = 0xA3
VK_LMENU: int = 0xA4  # Left Alt
VK_RMENU: int = 0xA5  # Right Alt

# Human-readable virtual key names
_VK_NAMES: dict[int, str] = {
    VK_BACK: "Backspace",
    VK_TAB: "Tab",
    VK_RETURN: "Enter",
    VK_SHIFT: "Shift",
    VK_CONTROL: "Ctrl",
    VK_MENU: "Alt",
    VK_ESCAPE: "Esc",
    VK_SPACE: "Space",
    VK_SNAPSHOT: "PrintScreen",
    VK_INSERT: "Insert",
    VK_DELETE: "Delete",
    VK_LMENU: "Left Alt",
    VK_RMENU: "Right Alt",
    VK_LCONTROL: "Left Ctrl",
    VK_RCONTROL: "Right Ctrl",
    VK_LSHIFT: "Left Shift",
    VK_RSHIFT: "Right Shift",
}

# Win32 ctypes type definitions
_UINT_PTR = ctypes.c_size_t

# Win32 user32 & kernel32 function bindings
_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.RegisterHotKey.restype = wintypes.BOOL

_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.UnregisterHotKey.restype = wintypes.BOOL

_user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_user32.GetMessageW.restype = wintypes.BOOL

_user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.TranslateMessage.restype = wintypes.BOOL

_user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.DispatchMessageW.restype = wintypes.LPARAM

_user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.PostThreadMessageW.restype = wintypes.BOOL

_user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_user32.GetAsyncKeyState.restype = wintypes.SHORT

_user32.SetTimer.argtypes = [wintypes.HWND, _UINT_PTR, wintypes.UINT, wintypes.LPVOID]
_user32.SetTimer.restype = _UINT_PTR

_user32.KillTimer.argtypes = [wintypes.HWND, _UINT_PTR]
_user32.KillTimer.restype = wintypes.BOOL

_kernel32.GetCurrentThreadId.argtypes = []
_kernel32.GetCurrentThreadId.restype = wintypes.DWORD

_kernel32.GetLastError.argtypes = []
_kernel32.GetLastError.restype = wintypes.DWORD


def format_hotkey_combo(modifiers: int, vk_code: int) -> str:
    """Format Win32 modifier bitmask and virtual key code into a readable string.

    Args:
        modifiers: Bitwise OR of MOD_CONTROL, MOD_SHIFT, MOD_ALT, MOD_WIN.
        vk_code: Virtual key code.

    Returns:
        Formatted key combination string (e.g. "Ctrl+Shift+1").
    """
    parts: list[str] = []
    if modifiers & MOD_CONTROL:
        parts.append("Ctrl")
    if modifiers & MOD_ALT:
        parts.append("Alt")
    if modifiers & MOD_SHIFT:
        parts.append("Shift")
    if modifiers & MOD_WIN:
        parts.append("Win")

    # Format key name
    if vk_code in _VK_NAMES:
        parts.append(_VK_NAMES[vk_code])
    elif 0x30 <= vk_code <= 0x39:  # '0' through '9'
        parts.append(chr(vk_code))
    elif 0x41 <= vk_code <= 0x5A:  # 'A' through 'Z'
        parts.append(chr(vk_code))
    elif 0x70 <= vk_code <= 0x7B:  # F1 through F12
        parts.append(f"F{vk_code - 0x70 + 1}")
    elif 0x60 <= vk_code <= 0x69:  # Numpad 0 through 9
        parts.append(f"Num{vk_code - 0x60}")
    else:
        parts.append(f"0x{vk_code:02X}")

    return "+".join(parts)


class HotkeyAction(str, Enum):
    """Enumeration of global actions triggerable via keyboard shortcuts."""

    CAPTURE_SCREEN = "CAPTURE_SCREEN"
    ANALYZE_TEXT = "ANALYZE_TEXT"
    HOLD_REVEAL = "HOLD_REVEAL"
    TOGGLE_HUD = "TOGGLE_HUD"


@dataclass(frozen=True)
class HotkeyConfig:
    """Configuration mapping a HotkeyAction to Win32 modifiers and virtual key code.

    Attributes:
        action: Target HotkeyAction to execute.
        modifiers: Win32 modifier flags (e.g., MOD_CONTROL | MOD_SHIFT).
        vk_code: Windows virtual key code.
        description: Human-readable description of this shortcut.
    """

    action: HotkeyAction
    modifiers: int
    vk_code: int
    description: str = ""

    @property
    def key_string(self) -> str:
        """Return human-readable key combination representation."""
        return format_hotkey_combo(self.modifiers, self.vk_code)

    def to_dict(self) -> dict[str, Any]:
        """Convert configuration to dictionary."""
        return {
            "action": self.action.value,
            "modifiers": self.modifiers,
            "vk_code": self.vk_code,
            "description": self.description,
            "key_combination": self.key_string,
        }


class HotkeySignals(QObject):
    """PyQt6 signal bus dispatching hotkey triggers and hold status events."""

    hotkey_pressed = pyqtSignal(str)  # action name
    hold_started = pyqtSignal()  # Hold key pressed
    hold_released = pyqtSignal()  # Hold key released


class InputManager:
    """Global hotkey manager and Hold-to-Reveal controller using Win32 API.

    Features:
        - Registers system-wide hotkeys using RegisterHotKey via ctypes.
        - Runs a dedicated Win32 message pump (GetMessageW) in a separate threading.Thread.
        - Performs time-based debouncing to ignore duplicate hotkey triggers within 300ms.
        - Provides Hold-to-Reveal detection via GetAsyncKeyState polling (50ms interval).
        - Automatically releases stuck hold states after a configurable safety timeout (default 10s).
        - Exposes Qt signals for smooth integration with PyQt6 UI widgets.
    """

    def __init__(
        self,
        hotkeys: Optional[list[HotkeyConfig]] = None,
        hold_vk: int = VK_LMENU,
        debounce_ms: int = 300,
        hold_timeout_seconds: float = 10.0,
    ) -> None:
        """Initialize the InputManager.

        Args:
            hotkeys: Optional list of HotkeyConfig instances. If omitted, defaults to
                     Ctrl+Shift+1 for capture and Ctrl+Shift+2 for text analysis.
            hold_vk: Virtual key code to monitor for Hold-to-Reveal (default Left Alt).
            debounce_ms: Minimum duration in milliseconds between repeated hotkey events.
            hold_timeout_seconds: Maximum allowed continuous hold duration before auto-release.
        """
        self._signals = HotkeySignals()
        self._hold_vk = hold_vk
        self._debounce_ms = debounce_ms
        self._hold_timeout_seconds = hold_timeout_seconds

        # Configure default hotkeys if none provided
        if hotkeys is None:
            self._configured_hotkeys: list[HotkeyConfig] = [
                HotkeyConfig(
                    action=HotkeyAction.CAPTURE_SCREEN,
                    modifiers=MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT,
                    vk_code=0x31,  # '1'
                    description="Capture screen and analyze with AI (Ctrl+Shift+1)",
                ),
                HotkeyConfig(
                    action=HotkeyAction.ANALYZE_TEXT,
                    modifiers=MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT,
                    vk_code=0x32,  # '2'
                    description="Analyze active or selected text (Ctrl+Shift+2)",
                ),
            ]
        else:
            self._configured_hotkeys = list(hotkeys)

        # Hotkey mapping: hotkey_id (1-based int) -> HotkeyConfig
        self._hotkey_map: dict[int, HotkeyConfig] = {}
        for idx, cfg in enumerate(self._configured_hotkeys, start=1):
            self._hotkey_map[idx] = cfg

        # Threading and lifecycle state
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._is_running = False
        self._lock = threading.Lock()

        # Set of successfully registered hotkey IDs in current thread
        self._active_hotkey_ids: set[int] = set()

        # Debounce tracking: hotkey_id -> monotonic timestamp of last fire
        self._last_fire_time: dict[int, float] = {}

        # Hold-to-Reveal tracking
        self._hold_active = False
        self._hold_start_time: float = 0.0
        self._hold_suppressed_until_up = False

    @property
    def signals(self) -> HotkeySignals:
        """Return the Qt signal bus."""
        return self._signals

    @property
    def is_running(self) -> bool:
        """Check whether the hotkey listener thread is currently active."""
        return self._is_running

    @property
    def hold_vk(self) -> int:
        """Return the current Hold-to-Reveal virtual key code."""
        return self._hold_vk

    def set_hold_vk(self, vk: int) -> None:
        """Update the virtual key code monitored for Hold-to-Reveal.

        Args:
            vk: Windows virtual key code.
        """
        with self._lock:
            if self._hold_active:
                self._hold_active = False
                self._signals.hold_released.emit()
            self._hold_vk = vk
            self._hold_suppressed_until_up = False
            logger.info("Hold-to-Reveal key updated to VK 0x%02X", vk)

    def get_registered_hotkeys(self) -> list[dict[str, Any]]:
        """Return a list of all configured hotkeys with their registration status.

        Returns:
            List of dictionaries detailing hotkey configuration and active state.
        """
        with self._lock:
            items: list[dict[str, Any]] = []
            for hid, cfg in self._hotkey_map.items():
                entry = cfg.to_dict()
                entry["id"] = hid
                entry["is_registered"] = hid in self._active_hotkey_ids
                items.append(entry)
            return items

    def trigger_action(self, action: HotkeyAction | str) -> None:
        """Programmatically trigger a hotkey action and emit its signal.

        Args:
            action: HotkeyAction enum or corresponding action name string.
        """
        action_name = action.value if isinstance(action, HotkeyAction) else str(action)
        logger.info("Programmatic action triggered: %s", action_name)
        self._signals.hotkey_pressed.emit(action_name)

    def start(self) -> bool:
        """Start the Win32 hotkey listener and hold-detection thread.

        Returns:
            True if the listener started successfully, False otherwise.
        """
        with self._lock:
            if self._is_running:
                logger.debug("InputManager listener thread is already active.")
                return True

            ready_event = threading.Event()
            init_error: list[Optional[Exception]] = [None]

            self._thread = threading.Thread(
                target=self._message_loop,
                args=(ready_event, init_error),
                name="BlackInputManagerThread",
                daemon=True,
            )
            self._thread.start()

        # Wait for thread to complete hotkey registration and start message pump
        if not ready_event.wait(timeout=3.0):
            logger.error("Timed out waiting for InputManager listener thread to start.")
            self.stop()
            return False

        if init_error[0] is not None:
            logger.error(
                "Failed to initialize InputManager listener thread: %s",
                init_error[0],
            )
            self.stop()
            return False

        logger.info(
            "InputManager successfully started (%d hotkeys registered).",
            len(self._active_hotkey_ids),
        )
        return True

    def stop(self) -> None:
        """Stop the listener thread and cleanly unregister all Win32 hotkeys."""
        with self._lock:
            if not self._is_running and (self._thread is None or not self._thread.is_alive()):
                return

            self._is_running = False

            # If a hold was currently active, notify listeners of release
            if self._hold_active:
                self._hold_active = False
                try:
                    self._signals.hold_released.emit()
                except Exception as exc:
                    logger.debug("Error emitting hold_released on shutdown: %s", exc)

            # Post WM_QUIT to unblock GetMessageW in the listener thread
            if self._thread_id:
                _user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)

        # Join the thread outside the lock to prevent deadlocks
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
            if self._thread.is_alive():
                logger.warning("InputManager listener thread did not terminate within timeout.")

        with self._lock:
            self._thread = None
            self._thread_id = None
            self._active_hotkey_ids.clear()

        logger.info("InputManager listener stopped.")

    def __enter__(self) -> InputManager:
        """Context manager support."""
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """Context manager exit."""
        self.stop()

    def _message_loop(
        self,
        ready_event: threading.Event,
        init_error: list[Optional[Exception]],
    ) -> None:
        """Dedicated Win32 message pump thread routine.

        Registers hotkeys to this thread's message queue, starts a 50ms Win32 timer
        for hold detection, and processes WM_HOTKEY and WM_TIMER messages.
        """
        timer_id: int = 0
        try:
            self._thread_id = int(_kernel32.GetCurrentThreadId())

            # Register all configured hotkeys
            for hid, cfg in self._hotkey_map.items():
                success = bool(
                    _user32.RegisterHotKey(
                        None,
                        ctypes.c_int(hid),
                        wintypes.UINT(cfg.modifiers),
                        wintypes.UINT(cfg.vk_code),
                    )
                )
                if success:
                    self._active_hotkey_ids.add(hid)
                    logger.debug(
                        "Registered hotkey id=%d [%s] -> %s",
                        hid,
                        cfg.key_string,
                        cfg.action.value,
                    )
                else:
                    err_code = int(_kernel32.GetLastError())
                    logger.warning(
                        "Failed to register hotkey id=%d [%s] for %s. Win32 error code: %d",
                        hid,
                        cfg.key_string,
                        cfg.action.value,
                        err_code,
                    )

            # Set up 50ms polling timer for Hold-to-Reveal
            timer_id = int(_user32.SetTimer(None, 0, 50, None))
            if timer_id == 0:
                logger.warning("Failed to create Win32 timer for hold detection.")

            self._is_running = True
            ready_event.set()

        except Exception as exc:
            logger.exception("Exception initializing InputManager message loop: %s", exc)
            init_error[0] = exc
            self._is_running = False
            ready_event.set()
            return

        # Win32 Message Pump
        msg = wintypes.MSG()
        try:
            while self._is_running:
                # GetMessageW blocks until a message is posted to this thread's queue
                ret = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    # ret == 0 indicates WM_QUIT; ret < 0 indicates error
                    break

                if msg.message == WM_HOTKEY:
                    hotkey_id = int(msg.wParam)
                    self._handle_hotkey(hotkey_id)
                elif msg.message == WM_TIMER:
                    self._check_hold_key()

                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))

        except Exception as exc:
            logger.exception("Error during Win32 message pump execution: %s", exc)
        finally:
            # Cleanup timer and unregistered hotkeys
            if timer_id != 0:
                _user32.KillTimer(None, timer_id)

            for hid in list(self._active_hotkey_ids):
                _user32.UnregisterHotKey(None, ctypes.c_int(hid))

            self._active_hotkey_ids.clear()
            self._is_running = False
            logger.debug("Win32 message pump thread exited cleanly.")

    def _handle_hotkey(self, hotkey_id: int) -> None:
        """Process a WM_HOTKEY message with debouncing.

        Args:
            hotkey_id: 1-based hotkey identifier returned in wParam.
        """
        config = self._hotkey_map.get(hotkey_id)
        if config is None:
            logger.warning("Received WM_HOTKEY for unknown hotkey id %d", hotkey_id)
            return

        now = time.monotonic()
        last_time = self._last_fire_time.get(hotkey_id, 0.0)
        elapsed_ms = (now - last_time) * 1000.0

        # Debounce check
        if elapsed_ms < self._debounce_ms:
            logger.debug(
                "Debouncing hotkey %s (id=%d, delta=%.1fms < %dms)",
                config.action.name,
                hotkey_id,
                elapsed_ms,
                self._debounce_ms,
            )
            return

        self._last_fire_time[hotkey_id] = now
        action_name = config.action.name
        logger.info(
            "Hotkey activated: %s [%s] (id=%d)",
            action_name,
            config.key_string,
            hotkey_id,
        )

        try:
            self._signals.hotkey_pressed.emit(action_name)
        except Exception as exc:
            logger.exception("Error emitting hotkey_pressed signal: %s", exc)

    def _check_hold_key(self) -> None:
        """Poll the Hold-to-Reveal key state and emit edge transitions."""
        # Query key state via GetAsyncKeyState. Most significant bit (0x8000) indicates key down.
        state = _user32.GetAsyncKeyState(self._hold_vk)
        is_down = bool(state & 0x8000)
        now = time.monotonic()

        if is_down:
            if self._hold_suppressed_until_up:
                # Key was auto-released due to timeout; ignore until user releases key physically
                return

            if not self._hold_active:
                # Transition: UP -> DOWN
                self._hold_active = True
                self._hold_start_time = now
                logger.debug("Hold key pressed (VK: 0x%02X)", self._hold_vk)
                try:
                    self._signals.hold_started.emit()
                except Exception as exc:
                    logger.exception("Error emitting hold_started signal: %s", exc)
            else:
                # Key is currently held; check for auto-release timeout (10s safeguard)
                if (now - self._hold_start_time) >= self._hold_timeout_seconds:
                    logger.warning(
                        "Hold key (0x%02X) held longer than %.1fs safety timeout; auto-releasing.",
                        self._hold_vk,
                        self._hold_timeout_seconds,
                    )
                    self._hold_active = False
                    self._hold_suppressed_until_up = True
                    try:
                        self._signals.hold_released.emit()
                    except Exception as exc:
                        logger.exception("Error emitting hold_released signal on timeout: %s", exc)
        else:
            # Key is physically up
            self._hold_suppressed_until_up = False
            if self._hold_active:
                # Transition: DOWN -> UP
                self._hold_active = False
                self._hold_start_time = 0.0
                logger.debug("Hold key released (VK: 0x%02X)", self._hold_vk)
                try:
                    self._signals.hold_released.emit()
                except Exception as exc:
                    logger.exception("Error emitting hold_released signal: %s", exc)
