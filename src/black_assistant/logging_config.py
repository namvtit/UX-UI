"""Structured logging configuration for the Black desktop assistant.

Provides JSON-formatted file logging, sanitized log output (redacting API keys and secrets),
contextual correlation ID tracking across async tasks, and high-precision performance timing.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Generator, Optional

from black_assistant.config import AppConfig

# Context variable tracking correlation ID across asynchronous call chains
_CORRELATION_ID_CTX: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar(
    "black_correlation_id", default=None
)

# Common credential patterns to sanitize
_REDACT_PATTERNS = [
    re.compile(r"AIzaSy[0-9A-Za-z\-_]{33}"),  # Google API key pattern
    re.compile(r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?([A-Za-z0-9\-_.]{8,})['\"]?"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9\-._~+/]+=*"),
]


def get_correlation_id() -> Optional[str]:
    """Retrieve the current task/request correlation ID from context."""
    return _CORRELATION_ID_CTX.get()


def set_correlation_id(correlation_id: str) -> None:
    """Explicitly assign a correlation ID to the current context."""
    _CORRELATION_ID_CTX.set(correlation_id)


def clear_correlation_id() -> None:
    """Reset the correlation ID in the current context."""
    _CORRELATION_ID_CTX.set(None)


@contextmanager
def correlation_context(correlation_id: Optional[str] = None) -> Generator[str, None, None]:
    """Context manager for scoping a correlation ID.

    Args:
        correlation_id: Optional ID to use; generates a new UUID4 string if omitted.

    Yields:
        The active correlation ID string.
    """
    cid = correlation_id or str(uuid.uuid4())
    token = _CORRELATION_ID_CTX.set(cid)
    try:
        yield cid
    finally:
        _CORRELATION_ID_CTX.reset(token)


def sanitize_text(text: str) -> str:
    """Redact known credentials and API keys from a text string.

    Args:
        text: Raw log or message string.

    Returns:
        Sanitized text with secrets replaced by [REDACTED].
    """
    if not isinstance(text, str):
        return text

    sanitized = text
    for pattern in _REDACT_PATTERNS:
        if "api" in pattern.pattern.lower():
            sanitized = pattern.sub(r"\1=***REDACTED***", sanitized)
        else:
            sanitized = pattern.sub("***REDACTED***", sanitized)
    return sanitized


def sanitize_data(data: Any) -> Any:
    """Recursively sanitize strings, dictionaries, and iterables.

    Args:
        data: Arbitrary structure to sanitize.

    Returns:
        Deep-sanitized copy of the input.
    """
    if isinstance(data, str):
        return sanitize_text(data)
    if isinstance(data, dict):
        sanitized_dict: dict[str, Any] = {}
        for k, v in data.items():
            lower_k = str(k).lower()
            is_secret = (
                lower_k in {"api_key", "secret", "token", "password", "access_token"}
                or any(s in lower_k for s in ("api_key", "apikey", "secret_key", "auth_token", "private_key"))
            ) and not any(exempt in lower_k for exempt in ("hotkey", "hold_key", "key_press", "key_event"))
            sanitized_dict[k] = "***REDACTED***" if is_secret else sanitize_data(v)
        return sanitized_dict
    if isinstance(data, (list, tuple, set)):
        sanitized_items = [sanitize_data(item) for item in data]
        return type(data)(sanitized_items)
    return data


class StructuredJsonFormatter(logging.Formatter):
    """Custom logging formatter outputting single-line JSON records."""

    def format(self, record: logging.LogRecord) -> str:
        """Format the log record as a structured JSON object string."""
        log_entry: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": sanitize_text(record.getMessage()),
            "correlation_id": getattr(record, "correlation_id", None) or get_correlation_id(),
            "module": record.module,
            "function": record.funcName,
            "line": record.lineno,
        }

        # Include exception trace if present
        if record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)

        # Include custom extra fields if attached
        standard_attrs = {
            "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
            "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
            "created", "msecs", "relativeCreated", "thread", "threadName",
            "processName", "process", "message", "correlation_id",
        }
        extra_fields = {
            k: sanitize_data(v)
            for k, v in record.__dict__.items()
            if k not in standard_attrs and not k.startswith("_")
        }
        if extra_fields:
            log_entry["extra"] = extra_fields

        return json.dumps(log_entry, default=str)


class ConsoleFormatter(logging.Formatter):
    """Clean, human-readable console formatter with correlation ID and secret masking."""

    def format(self, record: logging.LogRecord) -> str:
        """Format the log record for terminal output."""
        cid = getattr(record, "correlation_id", None) or get_correlation_id()
        cid_str = f" [{cid[:8]}]" if cid else ""
        raw_msg = record.getMessage()
        sanitized_msg = sanitize_text(raw_msg)
        time_str = datetime.fromtimestamp(record.created).strftime("%H:%M:%S.%f")[:-3]
        formatted = f"{time_str} | {record.levelname:<7} | {record.name}:{record.funcName}:{record.lineno}{cid_str} - {sanitized_msg}"

        if record.exc_info:
            formatted += f"\n{self.formatException(record.exc_info)}"
        return formatted


class CorrelationFilter(logging.Filter):
    """Log filter that injects the current contextual correlation ID into records."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Inject correlation ID into log record."""
        if not hasattr(record, "correlation_id") or not record.correlation_id:
            record.correlation_id = get_correlation_id()
        return True


class PerformanceTimer:
    """Context manager and decorator for measuring and logging block execution durations."""

    def __init__(
        self,
        operation_name: str,
        logger: Optional[logging.Logger] = None,
        level: int = logging.INFO,
        extra: Optional[dict[str, Any]] = None,
    ) -> None:
        """Initialize performance timer.

        Args:
            operation_name: Human-readable label for the measured operation.
            logger: Optional logger instance; defaults to black_assistant.perf.
            level: Logging level for the completion message.
            extra: Optional supplementary metadata to log with the timing result.
        """
        self.operation_name = operation_name
        self.logger = logger or logging.getLogger("black_assistant.perf")
        self.level = level
        self.extra = extra or {}
        self.start_time: float = 0.0
        self.duration_ms: float = 0.0

    def __enter__(self) -> PerformanceTimer:
        """Begin timer measurement."""
        self.start_time = time.perf_counter()
        self.logger.debug(
            f"Started {self.operation_name}",
            extra={"operation": self.operation_name, "event": "start", **self.extra},
        )
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[Any],
    ) -> None:
        """Complete timing and emit structured log entry."""
        self.duration_ms = (time.perf_counter() - self.start_time) * 1000.0
        status = "failed" if exc_val is not None else "success"
        log_payload = {
            "operation": self.operation_name,
            "duration_ms": round(self.duration_ms, 2),
            "status": status,
            **self.extra,
        }
        if exc_val is not None:
            self.logger.error(
                f"Operation '{self.operation_name}' failed after {self.duration_ms:.2f}ms: {exc_val}",
                extra=log_payload,
                exc_info=True,
            )
        else:
            self.logger.log(
                self.level,
                f"Completed '{self.operation_name}' in {self.duration_ms:.2f}ms",
                extra=log_payload,
            )


def setup_logging(config: Optional[AppConfig] = None) -> logging.Logger:
    """Configure application-wide structured logging.

    Args:
        config: Optional AppConfig instance. If omitted, default AppConfig is loaded.

    Returns:
        The root black_assistant Logger.
    """
    cfg = config or AppConfig()
    cfg.ensure_directories()

    log_level = getattr(logging, cfg.log_level.upper(), logging.INFO)
    logger = logging.getLogger("black_assistant")
    logger.setLevel(log_level)
    logger.propagate = False

    # Clear existing handlers to prevent duplicates during reconfiguration
    for handler in list(logger.handlers):
        logger.removeHandler(handler)

    correlation_filter = CorrelationFilter()

    # Console Handler
    if cfg.log_to_console:
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(log_level)
        console_handler.setFormatter(ConsoleFormatter())
        console_handler.addFilter(correlation_filter)
        logger.addHandler(console_handler)

    # File Handler (Structured JSON)
    if cfg.log_to_file:
        log_file = cfg.get_log_file_path()
        file_handler = logging.FileHandler(str(log_file), encoding="utf-8")
        file_handler.setLevel(log_level)
        file_handler.setFormatter(StructuredJsonFormatter())
        file_handler.addFilter(correlation_filter)
        logger.addHandler(file_handler)

    logger.info(
        "Structured logging initialized",
        extra={
            "log_level": cfg.log_level,
            "log_file": str(cfg.get_log_file_path()) if cfg.log_to_file else None,
            "console_enabled": cfg.log_to_console,
        },
    )
    return logger


def get_logger(name: str) -> logging.Logger:
    """Retrieve a namespaced child logger under black_assistant.

    Args:
        name: Sub-module identifier (e.g. 'capture', 'hud', 'gemini').

    Returns:
        Configured Logger instance.
    """
    if name.startswith("black_assistant"):
        return logging.getLogger(name)
    return logging.getLogger(f"black_assistant.{name}")
