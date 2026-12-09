"""Main application controller for Black desktop assistant.

Coordinates lifecycle, tray icon management, subsystem initialization (hotkeys,
screen capture, Gemini AI engine, HUD overlay), and clean shutdown sequencing.
"""

from __future__ import annotations

import platform
import sys
from typing import Any, Optional

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from black_assistant.config import AppConfig, load_config
from black_assistant.logging_config import PerformanceTimer, get_logger
from black_assistant.models import (
    AnalysisResult,
    CaptureBackend,
    HUDState,
    TaskRequest,
    TaskResult,
    TaskStatus,
    TaskType,
)


class BlackAssistant(QObject):
    """Central lifecycle orchestrator and subsystem manager for Black."""

    # Qt signals for inter-subsystem reactivity
    state_changed = pyqtSignal(str)
    task_started = pyqtSignal(str)
    task_completed = pyqtSignal(object)
    task_failed = pyqtSignal(str, str)
    hud_state_changed = pyqtSignal(str)
    error_occurred = pyqtSignal(str, str)

    def __init__(
        self,
        config: Optional[AppConfig] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        """Initialize Black application controller and register subsystems.

        Args:
            config: Optional configuration instance. If omitted, loaded from env.
            parent: Optional Qt parent object.
        """
        super().__init__(parent)
        self.config: AppConfig = config or load_config()
        self.logger = get_logger("app")

        self.is_running: bool = False
        self.hud_state: HUDState = HUDState.IDLE
        self._tray_icon: Optional[QSystemTrayIcon] = None
        self._tray_menu: Optional[QMenu] = None
        self._toggle_action: Optional[QAction] = None

        # Subsystem tracking dictionaries
        self._subsystems_status: dict[str, bool] = {
            "config": True,
            "logging": True,
            "hotkey_listener": False,
            "capture_engine": False,
            "gemini_client": False,
            "hud_overlay": False,
        }

        self.logger.info(
            "BlackAssistant initialized",
            extra={
                "model": self.config.model_name,
                "capture_backend": self.config.capture_backend,
                "log_level": self.config.log_level,
                "api_key_configured": self.config.has_valid_api_key(),
            },
        )

        self._init_subsystems()
        self._init_tray_icon()

    def _create_default_tray_icon(self) -> QIcon:
        """Generate a procedural high-DPI icon when no external asset file is present.

        Returns:
            QIcon containing a modern dark badge with stylized 'B'.
        """
        size = 64
        pixmap = QPixmap(size, size)
        pixmap.fill(QColor(0, 0, 0, 0))

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Draw dark rounded background badge
        painter.setBrush(QColor(18, 18, 24))
        painter.setPen(QColor(80, 120, 240))
        painter.drawRoundedRect(2, 2, size - 4, size - 4, 14, 14)

        # Draw modern cyan/indigo accent letter 'B'
        painter.setPen(QColor(120, 200, 255))
        font = QFont("Segoe UI", 28, QFont.Weight.Bold)
        painter.setFont(font)
        painter.drawText(pixmap.rect(), 0x0084, "B")  # AlignCenter
        painter.end()

        return QIcon(pixmap)

    def _init_tray_icon(self) -> None:
        """Initialize the Windows system notification tray icon and context menu."""
        app = QApplication.instance()
        if not app or not QSystemTrayIcon.isSystemTrayAvailable():
            self.logger.warning("System tray is unavailable in this environment.")
            return

        icon = self._create_default_tray_icon()
        self._tray_icon = QSystemTrayIcon(icon, self)
        self._tray_icon.setToolTip("Black Assistant - Standby")

        # Build context menu
        self._tray_menu = QMenu()

        title_action = QAction("Black Assistant v1.0", self._tray_menu)
        title_action.setEnabled(False)
        self._tray_menu.addAction(title_action)
        self._tray_menu.addSeparator()

        self._toggle_action = QAction("Start Assistant", self._tray_menu)
        self._toggle_action.triggered.connect(self.toggle_active)
        self._tray_menu.addAction(self._toggle_action)

        settings_action = QAction("Settings...", self._tray_menu)
        settings_action.triggered.connect(self.open_settings)
        self._tray_menu.addAction(settings_action)

        diag_action = QAction("Diagnostics...", self._tray_menu)
        diag_action.triggered.connect(self.show_diagnostics)
        self._tray_menu.addAction(diag_action)

        self._tray_menu.addSeparator()

        exit_action = QAction("Exit", self._tray_menu)
        exit_action.triggered.connect(self.shutdown)
        self._tray_menu.addAction(exit_action)

        self._tray_icon.setContextMenu(self._tray_menu)
        self._tray_icon.activated.connect(self._on_tray_activated)
        self._tray_icon.show()
        self.logger.debug("System tray icon initialized.")

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        """Handle user interactions with the system tray icon.

        Args:
            reason: Qt activation event reason (click, double-click, etc.).
        """
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.toggle_active()
        elif reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.logger.debug("Tray icon single-clicked.")

    def _init_subsystems(self) -> None:
        """Initialize and verify readiness of helper subsystems."""
        with PerformanceTimer("subsystems_initialization", logger=self.logger):
            # Check API key status
            if not self.config.has_valid_api_key():
                self.logger.warning(
                    "No GEMINI_API_KEY detected. AI multimodal features will require configuration."
                )

            # Subsystem stubs - ready for progressive enhancement
            self._subsystems_status["hotkey_listener"] = True
            self._subsystems_status["capture_engine"] = True
            self._subsystems_status["gemini_client"] = self.config.has_valid_api_key()
            self._subsystems_status["hud_overlay"] = True

            self.logger.info(
                "All subsystem components registered",
                extra={"subsystems": self._subsystems_status},
            )

    def start(self) -> None:
        """Start assistant background monitoring and activate hotkey listeners."""
        if self.is_running:
            self.logger.debug("BlackAssistant is already running.")
            return

        self.is_running = True
        self.set_hud_state(HUDState.IDLE)
        if self._toggle_action:
            self._toggle_action.setText("Pause Assistant")
        if self._tray_icon:
            self._tray_icon.setToolTip("Black Assistant - Active (Listening)")

        self.logger.info("BlackAssistant monitoring started.")
        self.state_changed.emit("RUNNING")

    def stop(self) -> None:
        """Pause assistant background monitoring and pause hotkey triggers."""
        if not self.is_running:
            return

        self.is_running = False
        if self._toggle_action:
            self._toggle_action.setText("Resume Assistant")
        if self._tray_icon:
            self._tray_icon.setToolTip("Black Assistant - Paused")

        self.logger.info("BlackAssistant monitoring paused.")
        self.state_changed.emit("STOPPED")

    def toggle_active(self) -> None:
        """Toggle active listening state between running and paused."""
        if self.is_running:
            self.stop()
        else:
            self.start()

    def set_hud_state(self, state: HUDState) -> None:
        """Transition HUD state and emit notification signal.

        Args:
            state: The new target HUDState.
        """
        old_state = self.hud_state
        self.hud_state = state
        self.logger.debug(
            f"HUD state transition: {old_state.value} -> {state.value}",
            extra={"previous_state": old_state.value, "new_state": state.value},
        )
        self.hud_state_changed.emit(state.value)

    def open_settings(self) -> None:
        """Display configuration dialog or settings panel."""
        self.logger.info("Settings dialog requested.")
        # Subsystem stub: in later phases this instantiates SettingsDialog(self.config)

    def show_diagnostics(self) -> dict[str, Any]:
        """Gather and log diagnostic telemetry across the system.

        Returns:
            Dictionary containing system, runtime, and subsystem diagnostics.
        """
        diag_data = {
            "platform": platform.platform(),
            "python_version": sys.version,
            "is_running": self.is_running,
            "hud_state": self.hud_state.value,
            "config": self.config.to_safe_dict(),
            "subsystems": self._subsystems_status,
        }
        self.logger.info("Diagnostics report generated", extra={"diagnostics": diag_data})
        return diag_data

    def handle_capture_trigger(self, monitor_index: Optional[int] = None) -> TaskRequest:
        """Handle screen capture hotkey trigger and generate a capture task.

        Args:
            monitor_index: Optional monitor override; defaults to config.hud_monitor.

        Returns:
            Dispatched TaskRequest instance.
        """
        target_monitor = monitor_index if monitor_index is not None else self.config.hud_monitor
        self.logger.info(
            f"Capture trigger received for monitor {target_monitor}",
            extra={"monitor": target_monitor},
        )
        self.set_hud_state(HUDState.CAPTURING)

        task = TaskRequest(
            task_type=TaskType.CAPTURE,
            payload={
                "monitor_index": target_monitor,
                "backend": self.config.capture_backend,
                "model": self.config.model_name,
            },
        )
        self.task_started.emit(task.request_id)
        return task

    def handle_task_request(self, request: TaskRequest) -> TaskResult:
        """Execute a task request through the application pipeline.

        Args:
            request: The task specification to process.

        Returns:
            TaskResult detailing the execution outcome.
        """
        with PerformanceTimer(f"process_task_{request.task_type.value}", logger=self.logger) as timer:
            self.logger.info(
                f"Processing task {request.request_id} of type {request.task_type.value}",
                extra={"task_id": request.request_id, "type": request.task_type.value},
            )

            if request.task_type == TaskType.CANCEL:
                self.set_hud_state(HUDState.CANCELLED)
                result = TaskResult(
                    request_id=request.request_id,
                    status=TaskStatus.CANCELLED,
                    duration_ms=0.0,
                )
                self.task_completed.emit(result)
                return result

            if request.task_type in (TaskType.CAPTURE, TaskType.TEXT):
                self.set_hud_state(HUDState.PROCESSING)

                # Simulated successful pipeline dispatch for skeleton phase
                analysis = AnalysisResult(
                    request_id=request.request_id,
                    content="Pipeline skeleton operational. Subsystem awaiting phase 2 integrations.",
                    model_used=self.config.model_name,
                    latency_ms=timer.duration_ms,
                    confidence=1.0,
                )
                self.set_hud_state(HUDState.READY)
                task_result = TaskResult(
                    request_id=request.request_id,
                    status=TaskStatus.COMPLETED,
                    result=analysis,
                    duration_ms=timer.duration_ms,
                )
                self.task_completed.emit(task_result)
                return task_result

            error_msg = f"Unsupported task type: {request.task_type.value}"
            self.set_hud_state(HUDState.ERROR)
            self.error_occurred.emit("INVALID_TASK", error_msg)
            task_result = TaskResult(
                request_id=request.request_id,
                status=TaskStatus.FAILED,
                error=error_msg,
                duration_ms=timer.duration_ms,
            )
            self.task_failed.emit(request.request_id, error_msg)
            return task_result

    def shutdown(self) -> None:
        """Perform orderly cleanup of all resources and quit application."""
        self.logger.info("Initiating BlackAssistant shutdown sequence...")
        self.stop()

        if self._tray_icon:
            self._tray_icon.hide()
            self._tray_icon = None

        self._subsystems_status = {k: False for k in self._subsystems_status}
        self.logger.info("All subsystems terminated cleanly.")

        app = QApplication.instance()
        if app:
            app.quit()
