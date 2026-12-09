"""Main executable entry point for Black desktop assistant.

Parses command line arguments, configures logging, provisions the Qt application context,
and starts the BlackAssistant lifecycle loop.
"""

from __future__ import annotations

import argparse
import signal
import sys
from typing import Optional, Sequence

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from black_assistant import __version__
from black_assistant.app import BlackAssistant
from black_assistant.config import load_config
from black_assistant.logging_config import get_logger, setup_logging


def build_argument_parser() -> argparse.ArgumentParser:
    """Construct command-line argument parser.

    Returns:
        Configured ArgumentParser instance.
    """
    parser = argparse.ArgumentParser(
        prog="black-assistant",
        description="Black: High-performance Windows Desktop AI Assistant",
    )
    parser.add_argument(
        "-v", "--version",
        action="version",
        version=f"Black Assistant v{__version__}",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="Override logging verbosity level",
    )
    parser.add_argument(
        "--model",
        type=str,
        help="Override default Gemini model (e.g. gemini-2.0-flash)",
    )
    parser.add_argument(
        "--capture-backend",
        type=str,
        choices=["auto", "wgc", "mss", "gdi"],
        help="Force a specific screen capture backend engine",
    )
    parser.add_argument(
        "--diagnostics",
        action="store_true",
        help="Print diagnostics information to standard output and exit",
    )
    return parser


def setup_signal_handling(app: QApplication, assistant: BlackAssistant) -> None:
    """Install signal handlers to ensure clean exit on SIGINT (Ctrl+C).

    Args:
        app: Active QApplication instance.
        assistant: Active BlackAssistant instance.
    """
    # Periodic timer to allow Python signal interpreter to run
    timer = QTimer()
    timer.timeout.connect(lambda: None)
    timer.start(500)

    def handle_sigint(signum: int, frame: Optional[object]) -> None:
        logger = get_logger("main")
        logger.info(f"Signal {signum} received; shutting down cleanly...")
        assistant.shutdown()

    signal.signal(signal.SIGINT, handle_sigint)
    signal.signal(signal.SIGTERM, handle_sigint)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Primary execution entry point for Black Assistant.

    Args:
        argv: Optional command line argument list. Uses sys.argv[1:] if None.

    Returns:
        Exit code (0 for clean exit, non-zero for error).
    """
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    overrides: dict[str, object] = {}
    if args.log_level:
        overrides["log_level"] = args.log_level
    if args.model:
        overrides["model_name"] = args.model
    if args.capture_backend:
        overrides["capture_backend"] = args.capture_backend

    try:
        config = load_config(**overrides)
    except Exception as exc:
        print(f"Failed to load configuration: {exc}", file=sys.stderr)
        return 1

    logger = setup_logging(config)

    # Handle quick diagnostics CLI flag
    if args.diagnostics:
        assistant = BlackAssistant(config=config)
        diag = assistant.show_diagnostics()
        print("\n--- Black Assistant Diagnostics ---")
        for key, value in diag.items():
            print(f"  {key}: {value}")
        print("----------------------------------\n")
        return 0

    # Initialize Qt Application
    qt_app = QApplication.instance()
    if qt_app is None:
        qt_app = QApplication(sys.argv)

    qt_app.setApplicationName("Black Assistant")
    qt_app.setApplicationVersion(__version__)
    qt_app.setOrganizationName("Black")
    qt_app.setQuitOnLastWindowClosed(False)

    assistant = BlackAssistant(config=config)
    setup_signal_handling(qt_app, assistant)

    assistant.start()
    logger.info("Black Assistant running. Press Ctrl+C in console or Exit from tray to quit.")

    return qt_app.exec()


if __name__ == "__main__":
    sys.exit(main())
