"""PyQt6 HUD - Frameless overlay with Hold-to-Reveal behavior.

Provides a modern, semi-transparent Heads-Up Display (HUD) overlay for the Black
Windows desktop AI assistant, featuring state animations, multi-monitor placement,
click-through support, and Hold-to-Reveal interaction.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import logging
import time
from typing import Any, Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QPoint,
    QPropertyAnimation,
    QRectF,
    QTimer,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QScreen,
)
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger("black_assistant.hud")


class HUDState(str, Enum):
    """Lifecycle states of the Heads-Up Display (HUD) overlay."""

    IDLE = "IDLE"
    CAPTURING = "CAPTURING"
    PROCESSING = "PROCESSING"
    READY = "READY"
    ERROR = "ERROR"
    CANCELLED = "CANCELLED"


@dataclass
class HUDConfig:
    """Configuration properties for HUD overlay appearance and geometry.

    Attributes:
        width: Width of the HUD panel in pixels.
        height: Height of the HUD panel in pixels.
        opacity: Window opacity level between 0.1 and 1.0.
        corner_radius: Border radius in pixels for rounded corners.
        font_size: Base font size in points for text elements.
        monitor_index: Target monitor index to display the HUD on.
        position: Placement on screen ('bottom-right', 'bottom-left', 'top-right', 'top-left', 'center').
        animation_duration: Transition animation duration in milliseconds.
        auto_hide_delay: Milliseconds before automatically hiding in READY state (0 to disable).
        margin: Padding in pixels from monitor screen borders.
    """

    width: int = 400
    height: int = 300
    opacity: float = 0.92
    corner_radius: int = 12
    font_size: int = 13
    monitor_index: int = 0
    position: str = "bottom-right"
    animation_duration: int = 200
    auto_hide_delay: int = 30000
    margin: int = 24

    @classmethod
    def from_app_config(cls, app_config: Any) -> HUDConfig:
        """Create HUDConfig mapped from an AppConfig instance."""
        return cls(
            width=getattr(app_config, "hud_width", 400),
            height=getattr(app_config, "hud_height", 300),
            opacity=getattr(app_config, "hud_opacity", 0.92),
            corner_radius=getattr(app_config, "hud_border_radius", 12),
            font_size=getattr(app_config, "hud_font_size", 13),
            monitor_index=getattr(app_config, "hud_monitor", 0),
        )


class HUDSpinner(QWidget):
    """Custom lightweight animated circular spinner widget."""

    def __init__(self, parent: Optional[QWidget] = None, size: int = 32) -> None:
        """Initialize animated spinner.

        Args:
            parent: Parent widget.
            size: Dimension of spinner bounding box in pixels.
        """
        super().__init__(parent)
        self._size = size
        self._angle = 0.0
        self.setFixedSize(size, size)

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS
        self._timer.timeout.connect(self._rotate)

    def start(self) -> None:
        """Start rotation animation."""
        if not self._timer.isActive():
            self._timer.start()

    def stop(self) -> None:
        """Stop rotation animation."""
        if self._timer.isActive():
            self._timer.stop()
            self.update()

    def _rotate(self) -> None:
        """Advance rotation angle."""
        self._angle = (self._angle + 12.0) % 360.0
        self.update()

    def paintEvent(self, event: Any) -> None:
        """Draw circular rotating arc."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(3.0, 3.0, float(self._size - 6), float(self._size - 6))

        # Background track
        track_pen = QPen(QColor(255, 255, 255, 25), 2.5)
        painter.setPen(track_pen)
        painter.drawEllipse(rect)

        # Foreground active arc
        arc_pen = QPen(QColor(96, 165, 250), 2.5)
        arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        painter.drawArc(rect, int(-self._angle * 16), int(100 * 16))


class SettingsDialog(QDialog):
    """Settings dialog for user configuration of Black assistant preferences."""

    settings_changed = pyqtSignal(dict)

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        current_settings: Optional[dict[str, Any]] = None,
    ) -> None:
        """Initialize settings dialog.

        Args:
            parent: Parent widget.
            current_settings: Current dictionary of settings values.
        """
        super().__init__(parent)
        self.setWindowTitle("Black Assistant - Settings")
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setFixedSize(420, 400)

        self._current_settings = current_settings or {}
        self._setup_ui()
        self._apply_stylesheet()
        self._load_current_values()

    def _setup_ui(self) -> None:
        """Construct dialog form layout."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        # Header Title
        title_label = QLabel("Assistant Preferences", self)
        title_font = QFont("Segoe UI Variable", 13)
        title_font.setBold(True)
        title_label.setFont(title_font)
        title_label.setStyleSheet("color: #FFFFFF;")
        layout.addWidget(title_label)

        # 1. API Key Input
        api_layout = QVBoxLayout()
        api_label = QLabel("Gemini API Key:", self)
        api_label.setStyleSheet("color: #9CA3AF; font-size: 11px; font-weight: 600;")
        self.api_key_input = QLineEdit(self)
        self.api_key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_input.setPlaceholderText("Paste Gemini API Key (AIzaSy...)")
        api_layout.addWidget(api_label)
        api_layout.addWidget(self.api_key_input)
        layout.addLayout(api_layout)

        # 2. Model Selector
        model_layout = QVBoxLayout()
        model_label = QLabel("Gemini Model:", self)
        model_label.setStyleSheet("color: #9CA3AF; font-size: 11px; font-weight: 600;")
        self.model_combo = QComboBox(self)
        self.model_combo.addItems([
            "gemini-2.0-flash",
            "gemini-1.5-pro",
            "gemini-1.5-flash",
            "gemini-2.0-pro-exp",
        ])
        model_layout.addWidget(model_label)
        model_layout.addWidget(self.model_combo)
        layout.addLayout(model_layout)

        # 3. Monitor Selector
        monitor_layout = QVBoxLayout()
        monitor_label = QLabel("Display Monitor:", self)
        monitor_label.setStyleSheet("color: #9CA3AF; font-size: 11px; font-weight: 600;")
        self.monitor_combo = QComboBox(self)
        screens = QApplication.screens()
        for idx, screen in enumerate(screens):
            geom = screen.geometry()
            primary_tag = " (Primary)" if screen == QApplication.primaryScreen() else ""
            self.monitor_combo.addItem(
                f"Monitor {idx}: {geom.width()}x{geom.height()}{primary_tag}"
            )
        monitor_layout.addWidget(monitor_label)
        monitor_layout.addWidget(self.monitor_combo)
        layout.addLayout(monitor_layout)

        # 4. HUD Position Selector
        pos_layout = QVBoxLayout()
        pos_label = QLabel("HUD Position:", self)
        pos_label.setStyleSheet("color: #9CA3AF; font-size: 11px; font-weight: 600;")
        self.pos_combo = QComboBox(self)
        self.pos_combo.addItems([
            "bottom-right",
            "bottom-left",
            "top-right",
            "top-left",
            "center",
        ])
        pos_layout.addWidget(pos_label)
        pos_layout.addWidget(self.pos_combo)
        layout.addLayout(pos_layout)

        # 5. Hold Key Selector
        hold_layout = QVBoxLayout()
        hold_label = QLabel("Hold-to-Reveal Key:", self)
        hold_label.setStyleSheet("color: #9CA3AF; font-size: 11px; font-weight: 600;")
        self.hold_combo = QComboBox(self)
        self.hold_combo.addItems([
            "Left Alt",
            "Right Alt",
            "Left Ctrl",
            "Left Shift",
            "Space",
        ])
        hold_layout.addWidget(hold_label)
        hold_layout.addWidget(self.hold_combo)
        layout.addLayout(hold_layout)

        layout.addStretch()

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        self.cancel_button = QPushButton("Cancel", self)
        self.cancel_button.clicked.connect(self.reject)

        self.save_button = QPushButton("Save Settings", self)
        self.save_button.setObjectName("primaryBtn")
        self.save_button.clicked.connect(self._on_save)

        btn_layout.addStretch()
        btn_layout.addWidget(self.cancel_button)
        btn_layout.addWidget(self.save_button)
        layout.addLayout(btn_layout)

    def _apply_stylesheet(self) -> None:
        """Apply modern dark styling."""
        self.setStyleSheet("""
            QDialog {
                background-color: #181920;
                color: #FFFFFF;
                border: 1px solid #2D3139;
                border-radius: 10px;
            }
            QLabel {
                font-family: 'Segoe UI Variable', 'Segoe UI', sans-serif;
            }
            QLineEdit, QComboBox {
                background-color: #232630;
                color: #F3F4F6;
                border: 1px solid #374151;
                border-radius: 6px;
                padding: 6px 10px;
                font-size: 12px;
                font-family: 'Segoe UI Variable', 'Segoe UI', sans-serif;
            }
            QLineEdit:focus, QComboBox:focus {
                border: 1px solid #60A5FA;
                background-color: #282C37;
            }
            QComboBox::drop-down {
                border: none;
                width: 20px;
            }
            QComboBox QAbstractItemView {
                background-color: #232630;
                color: #F3F4F6;
                selection-background-color: #3B82F6;
                border: 1px solid #374151;
            }
            QPushButton {
                background-color: #2D3139;
                color: #E5E7EB;
                border: 1px solid #3E4451;
                border-radius: 6px;
                padding: 6px 14px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: #374151;
            }
            QPushButton#primaryBtn {
                background-color: #2563EB;
                color: #FFFFFF;
                border: 1px solid #3B82F6;
                font-weight: 600;
            }
            QPushButton#primaryBtn:hover {
                background-color: #1D4ED8;
            }
        """)

    def _load_current_values(self) -> None:
        """Populate controls with current settings."""
        if "api_key" in self._current_settings:
            self.api_key_input.setText(str(self._current_settings["api_key"]))

        if "model_name" in self._current_settings:
            idx = self.model_combo.findText(str(self._current_settings["model_name"]))
            if idx >= 0:
                self.model_combo.setCurrentIndex(idx)

        if "monitor_index" in self._current_settings:
            m_idx = int(self._current_settings["monitor_index"])
            if 0 <= m_idx < self.monitor_combo.count():
                self.monitor_combo.setCurrentIndex(m_idx)

        if "position" in self._current_settings:
            idx = self.pos_combo.findText(str(self._current_settings["position"]))
            if idx >= 0:
                self.pos_combo.setCurrentIndex(idx)

        if "hold_key" in self._current_settings:
            idx = self.hold_combo.findText(str(self._current_settings["hold_key"]))
            if idx >= 0:
                self.hold_combo.setCurrentIndex(idx)

    def _on_save(self) -> None:
        """Collect form values, emit settings_changed signal, and close."""
        updated: dict[str, Any] = {
            "api_key": self.api_key_input.text().strip(),
            "model_name": self.model_combo.currentText(),
            "monitor_index": self.monitor_combo.currentIndex(),
            "position": self.pos_combo.currentText(),
            "hold_key": self.hold_combo.currentText(),
        }
        self.settings_changed.emit(updated)
        self.accept()


class HUDOverlay(QWidget):
    """PyQt6 frameless HUD overlay window with Hold-to-Reveal behavior.

    Features:
        - Frameless, always on top, and non-activating tool window.
        - Click-through input transparency in IDLE state.
        - Interactive content presentation in READY / ERROR states.
        - State machine transitions (IDLE, CAPTURING, PROCESSING, READY, ERROR, CANCELLED).
        - Smooth fade-in and fade-out animations using QPropertyAnimation.
        - Multi-monitor placement with display available geometry awareness.
        - Hold-to-Reveal start and release management.
        - Markdown rendering for AI analysis responses with clipboard copy action.
    """

    state_changed = pyqtSignal(str)
    retry_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    dismissed = pyqtSignal()

    def __init__(
        self,
        config: Optional[HUDConfig] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        """Initialize the HUD overlay window.

        Args:
            config: HUD configuration settings. If omitted, uses defaults.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.config = config or HUDConfig()
        self._state = HUDState.IDLE
        self._processing_start_time = 0.0

        # Window configuration flags
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        # Sizing and initial opacity
        self.resize(self.config.width, self.config.height)
        self.setWindowOpacity(0.0)

        # Setup Timers
        self._stopwatch_timer = QTimer(self)
        self._stopwatch_timer.setInterval(100)
        self._stopwatch_timer.timeout.connect(self._update_elapsed_time)

        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.timeout.connect(self._on_auto_hide)

        self._hold_release_timer = QTimer(self)
        self._hold_release_timer.setSingleShot(True)
        self._hold_release_timer.timeout.connect(self._on_hold_release_timeout)

        self._cancel_timer = QTimer(self)
        self._cancel_timer.setSingleShot(True)
        self._cancel_timer.timeout.connect(lambda: self.set_state(HUDState.IDLE))

        # Setup Opacity Animation
        self._anim = QPropertyAnimation(self, b"windowOpacity")
        self._anim.setDuration(self.config.animation_duration)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        # Construct Interface
        self._setup_ui()
        self._apply_theme()

        # Position on monitor
        self._position_on_monitor(self.config.monitor_index)

        # Start in IDLE state with click-through enabled
        self._set_click_through(True)

    @property
    def current_state(self) -> HUDState:
        """Return the current HUD lifecycle state."""
        return self._state

    def _setup_ui(self) -> None:
        """Construct the composite overlay widget layout."""
        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(16, 14, 16, 14)
        self._root_layout.setSpacing(10)

        # 1. Header Bar
        self._header_layout = QHBoxLayout()
        self._header_layout.setSpacing(8)

        # App Brand Title
        self._brand_label = QLabel("✦ BLACK", self)
        brand_font = QFont("Segoe UI Variable", 11)
        brand_font.setBold(True)
        self._brand_label.setFont(brand_font)
        self._brand_label.setStyleSheet("color: #93C5FD; letter-spacing: 1px;")
        self._header_layout.addWidget(self._brand_label)

        # State Pill Badge
        self._badge_label = QLabel("Idle", self)
        badge_font = QFont("Segoe UI Variable", 9)
        badge_font.setBold(True)
        self._badge_label.setFont(badge_font)
        self._badge_label.setStyleSheet(
            "background-color: #374151; color: #D1D5DB; "
            "border-radius: 4px; padding: 2px 8px;"
        )
        self._header_layout.addWidget(self._badge_label)

        self._header_layout.addStretch()

        # Settings Button
        self._settings_button = QPushButton("⚙", self)
        self._settings_button.setToolTip("Settings")
        self._settings_button.setFixedSize(24, 24)
        self._settings_button.clicked.connect(self._open_settings_dialog)
        self._header_layout.addWidget(self._settings_button)

        # Dismiss / Close Button
        self._close_button = QPushButton("✕", self)
        self._close_button.setToolTip("Dismiss")
        self._close_button.setFixedSize(24, 24)
        self._close_button.clicked.connect(self._on_user_dismiss)
        self._header_layout.addWidget(self._close_button)

        self._root_layout.addLayout(self._header_layout)

        # 2. Main Stacked Widget Container
        self._stack = QStackedWidget(self)

        # Page 0: IDLE
        self._page_idle = self._create_idle_page()
        self._stack.addWidget(self._page_idle)

        # Page 1: CAPTURING
        self._page_capturing = self._create_capturing_page()
        self._stack.addWidget(self._page_capturing)

        # Page 2: PROCESSING
        self._page_processing = self._create_processing_page()
        self._stack.addWidget(self._page_processing)

        # Page 3: READY
        self._page_ready = self._create_ready_page()
        self._stack.addWidget(self._page_ready)

        # Page 4: ERROR
        self._page_error = self._create_error_page()
        self._stack.addWidget(self._page_error)

        # Page 5: CANCELLED
        self._page_cancelled = self._create_cancelled_page()
        self._stack.addWidget(self._page_cancelled)

        self._root_layout.addWidget(self._stack)

    def _create_idle_page(self) -> QWidget:
        """Create IDLE standby page."""
        widget = QWidget(self)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 20, 0, 10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = QLabel("Black Assistant Standby", widget)
        title.setStyleSheet("color: #E5E7EB; font-size: 13px; font-weight: 600;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        subtitle = QLabel("Hold [Alt] to reveal • Ctrl+Shift+1 to capture", widget)
        subtitle.setStyleSheet("color: #6B7280; font-size: 11px;")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(title)
        layout.addWidget(subtitle)
        return widget

    def _create_capturing_page(self) -> QWidget:
        """Create CAPTURING animation page."""
        widget = QWidget(self)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 15, 0, 10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(10)

        self._capture_spinner = HUDSpinner(widget, size=38)
        self._capture_label = QLabel("Capturing screen region...", widget)
        self._capture_label.setStyleSheet("color: #93C5FD; font-size: 13px; font-weight: 600;")
        self._capture_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._capture_sublabel = QLabel("Acquiring display frame", widget)
        self._capture_sublabel.setStyleSheet("color: #6B7280; font-size: 11px;")
        self._capture_sublabel.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(self._capture_spinner, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._capture_label)
        layout.addWidget(self._capture_sublabel)
        return widget

    def _create_processing_page(self) -> QWidget:
        """Create PROCESSING indicator page."""
        widget = QWidget(self)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 15, 0, 10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(8)

        self._process_spinner = HUDSpinner(widget, size=38)
        self._process_label = QLabel("Analyzing with Gemini AI...", widget)
        self._process_label.setStyleSheet("color: #C084FC; font-size: 13px; font-weight: 600;")
        self._process_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._elapsed_label = QLabel("Elapsed: 0.0s", widget)
        self._elapsed_label.setStyleSheet("color: #9CA3AF; font-size: 11px; font-mono: true;")
        self._elapsed_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(self._process_spinner, alignment=Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._process_label)
        layout.addWidget(self._elapsed_label)
        return widget

    def _create_ready_page(self) -> QWidget:
        """Create READY result display page."""
        widget = QWidget(self)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # Markdown Text View
        self._result_text = QTextEdit(widget)
        self._result_text.setReadOnly(True)
        self._result_text.setStyleSheet("""
            QTextEdit {
                background-color: rgba(15, 17, 23, 0.75);
                color: #E5E7EB;
                border: 1px solid rgba(255, 255, 255, 0.08);
                border-radius: 8px;
                padding: 10px;
                font-family: 'Segoe UI Variable', 'Segoe UI', sans-serif;
                font-size: 12px;
                line-height: 1.4;
            }
        """)
        layout.addWidget(self._result_text)

        # Bottom Action Bar
        bottom_layout = QHBoxLayout()
        bottom_layout.setSpacing(8)

        self._copy_button = QPushButton("Copy Result", widget)
        self._copy_button.setStyleSheet("""
            QPushButton {
                background-color: #2D3139;
                color: #F3F4F6;
                border: 1px solid #3E4451;
                border-radius: 6px;
                padding: 4px 12px;
                font-size: 11px;
                font-weight: 500;
            }
            QPushButton:hover {
                background-color: #374151;
            }
        """)
        self._copy_button.clicked.connect(self._copy_to_clipboard)
        bottom_layout.addWidget(self._copy_button)

        self._ready_meta_label = QLabel("", widget)
        self._ready_meta_label.setStyleSheet("color: #6B7280; font-size: 10px;")
        bottom_layout.addWidget(self._ready_meta_label)

        bottom_layout.addStretch()

        self._dismiss_button = QPushButton("Dismiss", widget)
        self._dismiss_button.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #9CA3AF;
                border: 1px solid #374151;
                border-radius: 6px;
                padding: 4px 10px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #262933;
                color: #FFFFFF;
            }
        """)
        self._dismiss_button.clicked.connect(self._on_user_dismiss)
        bottom_layout.addWidget(self._dismiss_button)

        layout.addLayout(bottom_layout)
        return widget

    def _create_error_page(self) -> QWidget:
        """Create ERROR presentation page."""
        widget = QWidget(self)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 10, 0, 0)
        layout.setSpacing(10)

        error_header = QLabel("⚠️ Operation Failed", widget)
        error_header.setStyleSheet("color: #F87171; font-size: 13px; font-weight: 600;")
        layout.addWidget(error_header)

        self._error_text = QLabel("An unknown error occurred.", widget)
        self._error_text.setWordWrap(True)
        self._error_text.setStyleSheet("""
            background-color: rgba(239, 68, 68, 0.1);
            color: #FCA5A5;
            border: 1px solid rgba(239, 68, 68, 0.25);
            border-radius: 6px;
            padding: 10px;
            font-size: 12px;
        """)
        layout.addWidget(self._error_text)

        layout.addStretch()

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)

        self._retry_button = QPushButton("↻ Retry", widget)
        self._retry_button.setStyleSheet("""
            QPushButton {
                background-color: #DC2626;
                color: #FFFFFF;
                border: 1px solid #EF4444;
                border-radius: 6px;
                padding: 5px 14px;
                font-size: 11px;
                font-weight: 600;
            }
            QPushButton:hover {
                background-color: #B91C1C;
            }
        """)
        self._retry_button.clicked.connect(self._on_retry)
        btn_layout.addWidget(self._retry_button)

        self._error_dismiss_btn = QPushButton("Dismiss", widget)
        self._error_dismiss_btn.setStyleSheet("""
            QPushButton {
                background-color: #2D3139;
                color: #9CA3AF;
                border: 1px solid #3E4451;
                border-radius: 6px;
                padding: 5px 12px;
                font-size: 11px;
            }
            QPushButton:hover {
                background-color: #374151;
                color: #FFFFFF;
            }
        """)
        self._error_dismiss_btn.clicked.connect(self._on_user_dismiss)
        btn_layout.addWidget(self._error_dismiss_btn)

        btn_layout.addStretch()
        layout.addLayout(btn_layout)
        return widget

    def _create_cancelled_page(self) -> QWidget:
        """Create CANCELLED notification page."""
        widget = QWidget(self)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 25, 0, 10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(6)

        title = QLabel("⊘ Operation Cancelled", widget)
        title.setStyleSheet("color: #FBBF24; font-size: 13px; font-weight: 600;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        subtitle = QLabel("Returning to standby...", widget)
        subtitle.setStyleSheet("color: #6B7280; font-size: 11px;")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout.addWidget(title)
        layout.addWidget(subtitle)
        return widget

    def _apply_theme(self) -> None:
        """Apply top-level styles."""
        self._settings_button.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #9CA3AF;
                border: none;
                border-radius: 4px;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: rgba(255, 255, 255, 0.1);
                color: #FFFFFF;
            }
        """)
        self._close_button.setStyleSheet("""
            QPushButton {
                background-color: transparent;
                color: #9CA3AF;
                border: none;
                border-radius: 4px;
                font-size: 13px;
            }
            QPushButton:hover {
                background-color: rgba(239, 68, 68, 0.2);
                color: #EF4444;
            }
        """)

    def _set_click_through(self, transparent: bool) -> None:
        """Toggle mouse click-through behavior using WindowTransparentForInput flag.

        Args:
            transparent: True to enable click-through, False to receive mouse events.
        """
        current = bool(self.windowFlags() & Qt.WindowType.WindowTransparentForInput)
        if current == transparent:
            return

        flags = self.windowFlags()
        if transparent:
            flags |= Qt.WindowType.WindowTransparentForInput
        else:
            flags &= ~Qt.WindowType.WindowTransparentForInput

        self.setWindowFlags(flags)
        self.show()

    def _position_on_monitor(self, monitor_index: int) -> None:
        """Calculate and apply overlay positioning on the specified monitor.

        Args:
            monitor_index: Target monitor 0-based index.
        """
        screens = QApplication.screens()
        if not screens:
            return

        target_screen: QScreen
        if 0 <= monitor_index < len(screens):
            target_screen = screens[monitor_index]
        else:
            target_screen = QApplication.primaryScreen() or screens[0]

        # DPI-aware dimension adjustment
        dpr = target_screen.devicePixelRatio()
        target_w = self.config.width
        target_h = self.config.height
        self.resize(target_w, target_h)

        avail_geom = target_screen.availableGeometry()
        w = self.width()
        h = self.height()
        margin = self.config.margin

        pos = self.config.position.lower().strip()
        if pos == "bottom-right":
            x = avail_geom.right() - w - margin + 1
            y = avail_geom.bottom() - h - margin + 1
        elif pos == "bottom-left":
            x = avail_geom.left() + margin
            y = avail_geom.bottom() - h - margin + 1
        elif pos == "top-right":
            x = avail_geom.right() - w - margin + 1
            y = avail_geom.top() + margin
        elif pos == "top-left":
            x = avail_geom.left() + margin
            y = avail_geom.top() + margin
        elif pos == "center":
            x = avail_geom.left() + (avail_geom.width() - w) // 2
            y = avail_geom.top() + (avail_geom.height() - h) // 2
        else:
            # Default fallback
            x = avail_geom.right() - w - margin + 1
            y = avail_geom.bottom() - h - margin + 1

        self.move(x, y)

    def paintEvent(self, event: Any) -> None:
        """Paint rounded translucent container with subtle border."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect()
        path = QPainterPath()
        r = float(self.config.corner_radius)
        path.addRoundedRect(1.0, 1.0, rect.width() - 2.0, rect.height() - 2.0, r, r)

        # Semi-transparent dark background
        bg_alpha = int(self.config.opacity * 255)
        painter.fillPath(path, QColor(20, 22, 28, bg_alpha))

        # Thin outer border
        border_pen = QPen(QColor(255, 255, 255, 30), 1.2)
        painter.setPen(border_pen)
        painter.drawPath(path)

    def _fade_in(self) -> None:
        """Smoothly animate window opacity to configured value."""
        self._anim.stop()
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()

        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(self.config.opacity)
        self._anim.start()

    def _fade_out(self, hide_on_finish: bool = True) -> None:
        """Smoothly animate window opacity to 0.0 and optionally hide."""
        self._anim.stop()
        self._anim.setStartValue(self.windowOpacity())
        self._anim.setEndValue(0.0)

        def on_finished() -> None:
            try:
                self._anim.finished.disconnect(on_finished)
            except (TypeError, RuntimeError):
                pass
            if hide_on_finish and self.windowOpacity() <= 0.01:
                self.hide()

        self._anim.finished.connect(on_finished)
        self._anim.start()

    def set_state(self, state: HUDState, data: Optional[str] = None) -> None:
        """Transition HUD to a new state and update UI content.

        Args:
            state: The target HUDState enum value.
            data: Optional payload string (e.g. analysis markdown text, error message).
        """
        self._state = state
        logger.debug("HUD transitioning to state: %s", state.value)

        # Stop active timers
        if state != HUDState.PROCESSING:
            self._stopwatch_timer.stop()
        if state != HUDState.READY:
            self._auto_hide_timer.stop()
        if state != HUDState.CANCELLED:
            self._cancel_timer.stop()

        if state == HUDState.IDLE:
            self._stack.setCurrentWidget(self._page_idle)
            self._badge_label.setText("Idle")
            self._badge_label.setStyleSheet(
                "background-color: #374151; color: #9CA3AF; "
                "border-radius: 4px; padding: 2px 8px;"
            )
            self._capture_spinner.stop()
            self._process_spinner.stop()
            self._set_click_through(True)
            self._fade_out(hide_on_finish=True)

        elif state == HUDState.CAPTURING:
            self._stack.setCurrentWidget(self._page_capturing)
            self._badge_label.setText("Capturing")
            self._badge_label.setStyleSheet(
                "background-color: #1E3A8A; color: #93C5FD; "
                "border-radius: 4px; padding: 2px 8px;"
            )
            if data:
                self._capture_sublabel.setText(data)
            self._capture_spinner.start()
            self._process_spinner.stop()
            self._set_click_through(True)
            self._fade_in()

        elif state == HUDState.PROCESSING:
            self._stack.setCurrentWidget(self._page_processing)
            self._badge_label.setText("Processing")
            self._badge_label.setStyleSheet(
                "background-color: #581C87; color: #D8B4FE; "
                "border-radius: 4px; padding: 2px 8px;"
            )
            if data:
                self._process_label.setText(data)
            self._capture_spinner.stop()
            self._process_spinner.start()
            self._processing_start_time = time.monotonic()
            self._elapsed_label.setText("Elapsed: 0.0s")
            self._stopwatch_timer.start()
            self._set_click_through(False)
            self._fade_in()

        elif state == HUDState.READY:
            self._stack.setCurrentWidget(self._page_ready)
            self._badge_label.setText("Ready")
            self._badge_label.setStyleSheet(
                "background-color: #064E3B; color: #6EE7B7; "
                "border-radius: 4px; padding: 2px 8px;"
            )
            self._capture_spinner.stop()
            self._process_spinner.stop()
            self._set_click_through(False)

            if data is not None:
                self._result_text.setMarkdown(data)
                self._ready_meta_label.setText(f"{len(data)} chars")

            self._fade_in()

            # Start auto-hide timer if configured
            if self.config.auto_hide_delay > 0:
                self._auto_hide_timer.start(self.config.auto_hide_delay)

        elif state == HUDState.ERROR:
            self._stack.setCurrentWidget(self._page_error)
            self._badge_label.setText("Error")
            self._badge_label.setStyleSheet(
                "background-color: #7F1D1D; color: #FCA5A5; "
                "border-radius: 4px; padding: 2px 8px;"
            )
            self._capture_spinner.stop()
            self._process_spinner.stop()
            self._set_click_through(False)

            if data:
                self._error_text.setText(data)

            self._fade_in()

        elif state == HUDState.CANCELLED:
            self._stack.setCurrentWidget(self._page_cancelled)
            self._badge_label.setText("Cancelled")
            self._badge_label.setStyleSheet(
                "background-color: #78350F; color: #FCD34D; "
                "border-radius: 4px; padding: 2px 8px;"
            )
            self._capture_spinner.stop()
            self._process_spinner.stop()
            self._set_click_through(True)
            self._fade_in()
            self._cancel_timer.start(1500)

        self.state_changed.emit(state.value)

    def set_result(self, text: str) -> None:
        """Display AI analysis result text and transition to READY state.

        Args:
            text: Markdown analysis text content.
        """
        self.set_state(HUDState.READY, data=text)

    def set_error(self, message: str) -> None:
        """Display error notice and transition to ERROR state.

        Args:
            message: Description of the failure.
        """
        self.set_state(HUDState.ERROR, data=message)

    def on_hold_start(self) -> None:
        """Respond to hold key press (Hold-to-Reveal initiated)."""
        logger.debug("HUD received hold_start")
        if self._hold_release_timer.isActive():
            self._hold_release_timer.stop()
        if self._auto_hide_timer.isActive():
            self._auto_hide_timer.stop()

        self._fade_in()

    def on_hold_release(self) -> None:
        """Respond to hold key release (Hold-to-Reveal completed)."""
        logger.debug("HUD received hold_release")
        # Start a short fade-out timer if in IDLE or READY state
        if self._state in (HUDState.IDLE, HUDState.READY):
            self._hold_release_timer.start(400)

    def _on_hold_release_timeout(self) -> None:
        """Timer expiry after hold released."""
        if self._state == HUDState.IDLE:
            self._fade_out(hide_on_finish=True)
        elif self._state == HUDState.READY:
            self._fade_out(hide_on_finish=True)
            self.set_state(HUDState.IDLE)

    def _on_auto_hide(self) -> None:
        """Handle auto-hide timer timeout in READY state."""
        logger.debug("HUD auto-hide triggered")
        self.set_state(HUDState.IDLE)

    def _update_elapsed_time(self) -> None:
        """Update elapsed duration stopwatch display."""
        elapsed = time.monotonic() - self._processing_start_time
        self._elapsed_label.setText(f"Elapsed: {elapsed:.1f}s")

    def _copy_to_clipboard(self) -> None:
        """Copy current result text to system clipboard."""
        text = self._result_text.toPlainText()
        if text:
            clipboard = QApplication.clipboard()
            if clipboard:
                clipboard.setText(text)
                self._copy_button.setText("Copied! ✓")
                QTimer.singleShot(1500, lambda: self._copy_button.setText("Copy Result"))

    def _on_retry(self) -> None:
        """Handle user clicking retry button."""
        logger.info("User requested retry")
        self.retry_requested.emit()

    def _on_user_dismiss(self) -> None:
        """Handle user clicking close / dismiss button."""
        logger.debug("User dismissed HUD")
        self.dismissed.emit()
        self.set_state(HUDState.IDLE)

    def _open_settings_dialog(self) -> None:
        """Open settings dialog to allow configuration changes."""
        self.settings_requested.emit()
        dialog = SettingsDialog(
            parent=self,
            current_settings={
                "monitor_index": self.config.monitor_index,
                "position": self.config.position,
            },
        )
        dialog.settings_changed.connect(self._apply_dialog_settings)
        dialog.exec()

    def _apply_dialog_settings(self, settings: dict[str, Any]) -> None:
        """Apply modified settings from dialog."""
        if "monitor_index" in settings:
            self.config.monitor_index = int(settings["monitor_index"])
        if "position" in settings:
            self.config.position = str(settings["position"])

        self._position_on_monitor(self.config.monitor_index)
        logger.info("HUD updated settings: monitor=%d, position=%s", self.config.monitor_index, self.config.position)

    def enterEvent(self, event: Any) -> None:
        """Pause auto-hide timer when user moves mouse over HUD."""
        if self._auto_hide_timer.isActive():
            self._auto_hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        """Resume auto-hide timer when user moves mouse out of HUD."""
        if self._state == HUDState.READY and self.config.auto_hide_delay > 0:
            self._auto_hide_timer.start(self.config.auto_hide_delay)
        super().leaveEvent(event)
