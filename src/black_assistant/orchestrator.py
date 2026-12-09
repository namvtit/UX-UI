"""Task Orchestrator - Async task queue with QThreadPool.

Provides asynchronous, priority-aware background task execution using Qt's QThreadPool,
supporting cancellation, timeouts, deduplication, and stale result rejection.
"""

from __future__ import annotations

import inspect
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Any, Callable, Optional, Union

from pydantic import BaseModel, ConfigDict, Field
from PyQt6.QtCore import QCoreApplication, QObject, QRunnable, QThreadPool, pyqtSignal, pyqtSlot

from black_assistant.logging_config import get_logger


class TaskType(str, Enum):
    """Task type classifications for asynchronous execution."""

    CAPTURE = "CAPTURE"
    TEXT_ANALYSIS = "TEXT_ANALYSIS"
    IMAGE_ANALYSIS = "IMAGE_ANALYSIS"
    CANCEL = "CANCEL"


class TaskPriority(IntEnum):
    """Priority levels for task scheduling."""

    LOW = 0
    NORMAL = 1
    HIGH = 2
    CRITICAL = 3


class TaskStatus(str, Enum):
    """Execution status states for tasks."""

    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


class TaskDeduplicationError(ValueError):
    """Exception raised when submitting a task with a dedupe_key that is currently active."""

    def __init__(self, message: str, existing_request_id: Optional[str] = None) -> None:
        """Initialize exception with message and optional existing request identifier.

        Args:
            message: Explanation of the duplicate rejection.
            existing_request_id: Request ID of the currently active task.
        """
        super().__init__(message)
        self.existing_request_id = existing_request_id


class TaskRequest(BaseModel):
    """Task submission request for asynchronous pipeline scheduling."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    request_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    task_type: TaskType
    priority: TaskPriority = TaskPriority.NORMAL
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: float = Field(default_factory=time.time)
    timeout_seconds: float = 60.0
    dedupe_key: Optional[str] = None


@dataclass
class TaskResult:
    """Execution result and telemetry from an orchestrator task."""

    request_id: str
    status: TaskStatus
    result: Optional[Any] = None
    error: Optional[str] = None
    duration_ms: float = 0.0
    created_at: float = field(default_factory=time.time)
    completed_at: float = field(default_factory=time.time)

    @property
    def is_successful(self) -> bool:
        """Check whether task finished successfully without errors."""
        return self.status == TaskStatus.COMPLETED and self.error is None


class TaskSignals(QObject):
    """Qt signal definitions for asynchronous task lifecycle events."""

    started = pyqtSignal(str)  # request_id
    completed = pyqtSignal(str, object)  # request_id, result
    failed = pyqtSignal(str, str)  # request_id, error
    cancelled = pyqtSignal(str)  # request_id
    progress = pyqtSignal(str, int)  # request_id, percent
    state_changed = pyqtSignal(str, str)  # request_id, new_state


class TaskWorker(QRunnable):
    """QRunnable worker that executes tasks on a QThreadPool thread."""

    def __init__(
        self,
        task_fn: Union[Callable[..., Any], str],
        request_id: Optional[Union[Callable[..., Any], str]] = None,
        *,
        timeout_seconds: float = 60.0,
        signals: Optional[TaskSignals] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> None:
        """Initialize worker with task callable and identifier.

        Args:
            task_fn: Callable task to execute, or request_id if passed positionally.
            request_id: Unique task identifier string, or task_fn if passed positionally.
            timeout_seconds: Maximum allowed runtime before timing out.
            signals: Optional TaskSignals instance. If omitted, a new one is created.
            cancel_event: Optional threading.Event for cooperative cancellation.
        """
        super().__init__()
        self.setAutoDelete(False)

        # Support both (task_fn, request_id) and (request_id, task_fn) positional arguments
        if callable(task_fn) and isinstance(request_id, str):
            self._task_fn: Callable[..., Any] = task_fn
            self._request_id: str = request_id
        elif isinstance(task_fn, str) and callable(request_id):
            self._task_fn = request_id
            self._request_id = task_fn
        elif callable(task_fn) and request_id is None:
            self._task_fn = task_fn
            self._request_id = str(uuid.uuid4())
        else:
            self._task_fn = task_fn  # type: ignore[assignment]
            self._request_id = str(request_id) if request_id is not None else str(uuid.uuid4())

        self._timeout_seconds: float = timeout_seconds
        self._signals: TaskSignals = signals or TaskSignals()
        self._cancel_event: threading.Event = cancel_event or threading.Event()

        self.duration_ms: float = 0.0
        self.status: TaskStatus = TaskStatus.QUEUED
        self.result: Optional[Any] = None
        self.error: Optional[str] = None
        self.created_at: float = time.time()
        self.completed_at: float = 0.0

    @property
    def request_id(self) -> str:
        """Return unique request identifier."""
        return self._request_id

    @property
    def task_fn(self) -> Callable[..., Any]:
        """Return task callable."""
        return self._task_fn

    @property
    def timeout_seconds(self) -> float:
        """Return task timeout in seconds."""
        return self._timeout_seconds

    @property
    def signals(self) -> TaskSignals:
        """Return Qt signals instance for worker."""
        return self._signals

    @property
    def cancel_event(self) -> threading.Event:
        """Return cooperative cancellation event."""
        return self._cancel_event

    @property
    def is_cancelled(self) -> bool:
        """Check if worker has been cancelled."""
        return self._cancel_event.is_set()

    def cancel(self) -> None:
        """Signal cooperative cancellation to worker."""
        self._cancel_event.set()

    def run(self) -> None:
        """Execute the task in QThreadPool worker thread."""
        logger = get_logger("orchestrator.worker")

        # Check early cancellation before starting
        if self._cancel_event.is_set():
            self.status = TaskStatus.CANCELLED
            self.completed_at = time.time()
            self._signals.state_changed.emit(self._request_id, TaskStatus.CANCELLED.value)
            self._signals.cancelled.emit(self._request_id)
            return

        self.status = TaskStatus.RUNNING
        self._signals.state_changed.emit(self._request_id, TaskStatus.RUNNING.value)
        self._signals.started.emit(self._request_id)

        start_time = time.perf_counter()
        worker_result: Optional[Any] = None
        worker_error: Optional[Exception] = None

        def target() -> None:
            nonlocal worker_result, worker_error
            try:
                # Introspect task_fn arguments
                kwargs: dict[str, Any] = {}
                try:
                    sig = inspect.signature(self._task_fn)
                    if "cancel_event" in sig.parameters:
                        kwargs["cancel_event"] = self._cancel_event
                    if "progress_callback" in sig.parameters:
                        kwargs["progress_callback"] = lambda pct: self._signals.progress.emit(self._request_id, pct)
                    worker_result = self._task_fn(**kwargs)
                except (TypeError, ValueError):
                    worker_result = self._task_fn()
            except Exception as exc:
                worker_error = exc

        # Execute inside helper thread with timeout
        exec_thread = threading.Thread(
            target=target,
            name=f"TaskWorker-{self._request_id[:8]}",
            daemon=True,
        )
        exec_thread.start()

        timeout = self._timeout_seconds if (self._timeout_seconds and self._timeout_seconds > 0) else None
        exec_thread.join(timeout=timeout)

        self.duration_ms = (time.perf_counter() - start_time) * 1000.0
        self.completed_at = time.time()

        if exec_thread.is_alive():
            # Timed out
            self._cancel_event.set()
            self.status = TaskStatus.TIMEOUT
            err_msg = f"Task {self._request_id} timed out after {self._timeout_seconds:.1f}s"
            self.error = err_msg
            logger.warning(
                err_msg,
                extra={"task_id": self._request_id, "timeout_seconds": self._timeout_seconds},
            )
            self._signals.state_changed.emit(self._request_id, TaskStatus.TIMEOUT.value)
            self._signals.failed.emit(self._request_id, err_msg)
            return

        if self._cancel_event.is_set():
            # Cancelled during execution
            self.status = TaskStatus.CANCELLED
            self.error = "Task cancelled during execution"
            logger.info(
                f"Task {self._request_id} cancelled during execution",
                extra={"task_id": self._request_id},
            )
            self._signals.state_changed.emit(self._request_id, TaskStatus.CANCELLED.value)
            self._signals.cancelled.emit(self._request_id)
            return

        if worker_error is not None:
            # Exception raised
            self.status = TaskStatus.FAILED
            self.error = str(worker_error)
            logger.error(
                f"Task {self._request_id} execution failed: {worker_error}",
                extra={"task_id": self._request_id, "error": str(worker_error)},
                exc_info=worker_error,
            )
            self._signals.state_changed.emit(self._request_id, TaskStatus.FAILED.value)
            self._signals.failed.emit(self._request_id, str(worker_error))
            return

        # Success
        self.status = TaskStatus.COMPLETED
        self.result = worker_result
        self._signals.state_changed.emit(self._request_id, TaskStatus.COMPLETED.value)
        self._signals.completed.emit(self._request_id, worker_result)


class TaskOrchestrator(QObject):
    """Asynchronous task queue coordinating thread-pool dispatch and lifecycle."""

    def __init__(self, max_workers: int = 4, parent: Optional[QObject] = None) -> None:
        """Initialize TaskOrchestrator with thread pool and signal coordinators.

        Args:
            max_workers: Maximum number of worker threads (default 4).
            parent: Optional Qt parent object.
        """
        super().__init__(parent)
        self._max_workers: int = max(1, max_workers)
        self._thread_pool: QThreadPool = QThreadPool(self)
        self._thread_pool.setMaxThreadCount(self._max_workers)
        self._signals: TaskSignals = TaskSignals(self)

        self._lock: threading.RLock = threading.RLock()
        self._requests: dict[str, TaskRequest] = {}
        self._statuses: dict[str, TaskStatus] = {}
        self._results: dict[str, TaskResult] = {}
        self._workers: dict[str, TaskWorker] = {}
        self._active_dedupe_keys: dict[str, str] = {}
        self._current_tasks: dict[TaskType, str] = {}
        self._stale_requests: set[str] = set()
        self.logger = get_logger("orchestrator")

        self.logger.info(
            f"TaskOrchestrator initialized with max_workers={self._max_workers}",
            extra={"max_workers": self._max_workers},
        )

    @property
    def signals(self) -> TaskSignals:
        """TaskSignals instance for external signal-slot connections."""
        return self._signals

    @property
    def max_workers(self) -> int:
        """Configured maximum thread pool concurrency limit."""
        return self._max_workers

    def submit(
        self,
        request: TaskRequest,
        task_fn: Callable[..., Any],
        raise_on_duplicate: bool = True,
    ) -> str:
        """Submit a task to the queue for asynchronous execution.

        Args:
            request: Task configuration and metadata specification.
            task_fn: Callable task to be executed on a worker thread.
            raise_on_duplicate: If True and dedupe_key is active, raises TaskDeduplicationError.
                If False, returns empty string without queueing.

        Returns:
            The submitted request_id.

        Raises:
            TaskDeduplicationError: If request has a dedupe_key matching an already running/queued task.
        """
        with self._lock:
            # Deduplication check
            if request.dedupe_key:
                active_id = self._active_dedupe_keys.get(request.dedupe_key)
                if active_id is not None:
                    active_status = self._statuses.get(active_id)
                    if active_status in (TaskStatus.QUEUED, TaskStatus.RUNNING):
                        msg = (
                            f"Task submission rejected: dedupe_key '{request.dedupe_key}' "
                            f"already running under request_id={active_id}"
                        )
                        self.logger.warning(
                            msg,
                            extra={
                                "dedupe_key": request.dedupe_key,
                                "rejected_request_id": request.request_id,
                                "active_request_id": active_id,
                            },
                        )
                        if raise_on_duplicate:
                            raise TaskDeduplicationError(msg, existing_request_id=active_id)
                        return ""
                    else:
                        # Clean up stale dedupe key
                        del self._active_dedupe_keys[request.dedupe_key]

                self._active_dedupe_keys[request.dedupe_key] = request.request_id

            # Stale result tracking: supersedes previous task of same type
            prev_id = self._current_tasks.get(request.task_type)
            if prev_id is not None and prev_id != request.request_id:
                self._stale_requests.add(prev_id)
                self.logger.debug(
                    f"Superseding previous task {prev_id} with new task {request.request_id} for type {request.task_type.value}",
                    extra={
                        "prev_task_id": prev_id,
                        "new_task_id": request.request_id,
                        "type": request.task_type.value,
                    },
                )
            self._current_tasks[request.task_type] = request.request_id

            # Register request and initial status
            self._requests[request.request_id] = request
            self._statuses[request.request_id] = TaskStatus.QUEUED

            # Construct worker
            worker = TaskWorker(
                task_fn=task_fn,
                request_id=request.request_id,
                timeout_seconds=request.timeout_seconds,
            )
            self._workers[request.request_id] = worker

            # Connect worker signals to orchestrator handlers
            worker.signals.started.connect(self._on_started)
            worker.signals.completed.connect(self._on_completed)
            worker.signals.failed.connect(self._on_failed)
            worker.signals.cancelled.connect(self._on_cancelled)
            worker.signals.progress.connect(self._on_progress)
            worker.signals.state_changed.connect(self._on_state_changed)

            # Start worker in QThreadPool with priority
            self._thread_pool.start(worker, priority=int(request.priority))

        self.logger.info(
            f"Submitted task {request.request_id} ({request.task_type.value}) with priority {request.priority.value}",
            extra={
                "task_id": request.request_id,
                "task_type": request.task_type.value,
                "priority": request.priority.value,
                "dedupe_key": request.dedupe_key,
            },
        )
        self._signals.state_changed.emit(request.request_id, TaskStatus.QUEUED.value)
        return request.request_id

    def cancel(self, request_id: str) -> bool:
        """Cancel a running or queued task.

        Args:
            request_id: Unique identifier of the task to cancel.

        Returns:
            True if cancellation was initiated, False if task is not found or already finished.
        """
        with self._lock:
            status = self._statuses.get(request_id)
            if status is None:
                self.logger.warning(f"Cancel failed: Task {request_id} not found")
                return False

            if status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.TIMEOUT):
                self.logger.debug(
                    f"Cancel skipped: Task {request_id} is already in terminal state {status.value}"
                )
                return False

            worker = self._workers.get(request_id)
            if worker is not None:
                worker.cancel()

            # If task is queued (not yet active), mark cancelled immediately
            if status == TaskStatus.QUEUED:
                self._statuses[request_id] = TaskStatus.CANCELLED
                req = self._requests.get(request_id)
                if req and req.dedupe_key and self._active_dedupe_keys.get(req.dedupe_key) == request_id:
                    del self._active_dedupe_keys[req.dedupe_key]

                self._results[request_id] = TaskResult(
                    request_id=request_id,
                    status=TaskStatus.CANCELLED,
                    result=None,
                    error="Task cancelled before execution started",
                    duration_ms=0.0,
                    created_at=req.created_at if req else time.time(),
                    completed_at=time.time(),
                )

        if status == TaskStatus.QUEUED:
            self._signals.cancelled.emit(request_id)
            self._signals.state_changed.emit(request_id, TaskStatus.CANCELLED.value)

        self.logger.info(f"Cancellation requested for task {request_id}")
        return True

    def cancel_all(self) -> int:
        """Cancel all queued and currently running tasks.

        Returns:
            Total count of cancelled tasks.
        """
        with self._lock:
            active_ids = [
                req_id
                for req_id, status in self._statuses.items()
                if status in (TaskStatus.QUEUED, TaskStatus.RUNNING)
            ]

        cancelled_count = 0
        for req_id in active_ids:
            if self.cancel(req_id):
                cancelled_count += 1

        self._thread_pool.clear()
        self.logger.info(f"cancel_all cancelled {cancelled_count} tasks and cleared QThreadPool queue")
        return cancelled_count

    def get_status(self, request_id: str) -> Optional[TaskStatus]:
        """Retrieve current status for a given task identifier.

        Args:
            request_id: Unique task identifier.

        Returns:
            TaskStatus enum value or None if task is unknown.
        """
        with self._lock:
            status = self._statuses.get(request_id)
            if status is not None:
                return status
            worker = self._workers.get(request_id)
            if worker is not None:
                return worker.status
            return None

    def get_result(self, request_id: str) -> Optional[TaskResult]:
        """Retrieve execution TaskResult for a task.

        Args:
            request_id: Unique task identifier.

        Returns:
            TaskResult if task has finished, or None if in-flight or unknown.
        """
        with self._lock:
            return self._results.get(request_id)

    def is_stale(self, request_id: str) -> bool:
        """Check if task result is outdated or superseded by a newer request of same type.

        Args:
            request_id: Task identifier to evaluate.

        Returns:
            True if superseded, marked stale, or unknown; False if it is the active/current task.
        """
        with self._lock:
            if request_id in self._stale_requests:
                return True
            request = self._requests.get(request_id)
            if request is None:
                return True
            current_id = self._current_tasks.get(request.task_type)
            return current_id is not None and current_id != request_id

    def get_diagnostics(self) -> dict[str, Any]:
        """Gather telemetry and operational diagnostics about the orchestrator queue.

        Returns:
            Dictionary containing concurrency counts, queue metrics, and active task IDs.
        """
        with self._lock:
            queued_count = sum(1 for s in self._statuses.values() if s == TaskStatus.QUEUED)
            running_count = sum(1 for s in self._statuses.values() if s == TaskStatus.RUNNING)
            completed_count = sum(1 for s in self._statuses.values() if s == TaskStatus.COMPLETED)
            failed_count = sum(1 for s in self._statuses.values() if s == TaskStatus.FAILED)
            cancelled_count = sum(1 for s in self._statuses.values() if s == TaskStatus.CANCELLED)
            timeout_count = sum(1 for s in self._statuses.values() if s == TaskStatus.TIMEOUT)

            active_ids = [
                req_id
                for req_id, s in self._statuses.items()
                if s in (TaskStatus.QUEUED, TaskStatus.RUNNING)
            ]

            current_by_type = {
                t.value: req_id for t, req_id in self._current_tasks.items()
            }

            return {
                "max_workers": self._max_workers,
                "active_thread_count": self._thread_pool.activeThreadCount(),
                "queued_tasks": queued_count,
                "running_tasks": running_count,
                "completed_tasks": completed_count,
                "failed_tasks": failed_count,
                "cancelled_tasks": cancelled_count,
                "timeout_tasks": timeout_count,
                "total_submitted": len(self._requests),
                "active_task_ids": active_ids,
                "current_tasks_by_type": current_by_type,
                "active_dedupe_keys": list(self._active_dedupe_keys.keys()),
            }

    def shutdown(self, timeout_ms: int = 5000, cancel_pending: bool = True) -> bool:
        """Orderly shutdown of orchestrator, optionally cancelling pending tasks.

        Args:
            timeout_ms: Milliseconds to wait for active workers to complete.
            cancel_pending: Whether to cancel all active tasks before waiting.

        Returns:
            True if all worker threads completed within timeout, False otherwise.
        """
        self.logger.info("Initiating TaskOrchestrator safe shutdown sequence...")
        if cancel_pending:
            self.cancel_all()
        self._thread_pool.clear()
        finished = self._thread_pool.waitForDone(timeout_ms)
        if finished:
            self.logger.info("TaskOrchestrator shut down cleanly.")
        else:
            self.logger.warning(
                f"TaskOrchestrator thread pool did not finish within {timeout_ms}ms"
            )
        return finished

    def wait_all(self, timeout_ms: int = 5000) -> bool:
        """Wait for currently running threads in the thread pool to finish.

        Args:
            timeout_ms: Maximum duration in milliseconds to wait.

        Returns:
            True if all threads completed, False if timeout expired.
        """
        return self._thread_pool.waitForDone(timeout_ms)

    def wait_for_task(self, request_id: str, timeout: Optional[float] = 5.0) -> Optional[TaskResult]:
        """Synchronously wait for a specific task to complete or fail.

        Pumps Qt events if a QCoreApplication instance is available.

        Args:
            request_id: Task identifier to await.
            timeout: Maximum seconds to wait; None for unbounded wait.

        Returns:
            TaskResult upon completion, or None if timeout expired.
        """
        deadline = (time.time() + timeout) if timeout is not None else float("inf")
        while time.time() < deadline:
            app = QCoreApplication.instance()
            if app is not None:
                QCoreApplication.processEvents()

            with self._lock:
                if request_id in self._results:
                    return self._results[request_id]
                status = self._statuses.get(request_id)
                if status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.TIMEOUT):
                    return self._results.get(request_id)

            time.sleep(0.005)

        return self.get_result(request_id)

    # -------------------------------------------------------------------------
    # Internal Qt Slot Handlers
    # -------------------------------------------------------------------------

    @pyqtSlot(str)
    def _on_started(self, request_id: str) -> None:
        """Handle worker task start notification."""
        with self._lock:
            self._statuses[request_id] = TaskStatus.RUNNING

        self.logger.info(f"Task {request_id} execution started", extra={"task_id": request_id})
        self._signals.started.emit(request_id)
        self._signals.state_changed.emit(request_id, TaskStatus.RUNNING.value)

    @pyqtSlot(str, object)
    def _on_completed(self, request_id: str, result: Any) -> None:
        """Handle worker task completion notification with staleness checking."""
        is_task_stale: bool
        duration_ms: float = 0.0

        with self._lock:
            req = self._requests.get(request_id)
            worker = self._workers.get(request_id)
            duration_ms = worker.duration_ms if worker else 0.0
            created_at = req.created_at if req else time.time()
            completed_at = worker.completed_at if (worker and worker.completed_at > 0) else time.time()

            task_result = TaskResult(
                request_id=request_id,
                status=TaskStatus.COMPLETED,
                result=result,
                error=None,
                duration_ms=duration_ms,
                created_at=created_at,
                completed_at=completed_at,
            )
            self._results[request_id] = task_result
            self._statuses[request_id] = TaskStatus.COMPLETED

            # Release deduplication key
            if req and req.dedupe_key and self._active_dedupe_keys.get(req.dedupe_key) == request_id:
                del self._active_dedupe_keys[req.dedupe_key]

            is_task_stale = self.is_stale(request_id)

        if is_task_stale:
            self.logger.info(
                f"Ignored completed result for stale task {request_id}",
                extra={"task_id": request_id, "stale": True},
            )
            return

        self.logger.info(
            f"Task {request_id} completed successfully in {duration_ms:.2f}ms",
            extra={"task_id": request_id, "duration_ms": duration_ms},
        )
        self._signals.completed.emit(request_id, result)
        self._signals.state_changed.emit(request_id, TaskStatus.COMPLETED.value)

    @pyqtSlot(str, str)
    def _on_failed(self, request_id: str, error: str) -> None:
        """Handle worker task failure or timeout notification with staleness checking."""
        is_task_stale: bool
        duration_ms: float = 0.0
        final_status: TaskStatus

        with self._lock:
            req = self._requests.get(request_id)
            worker = self._workers.get(request_id)
            duration_ms = worker.duration_ms if worker else 0.0
            created_at = req.created_at if req else time.time()
            completed_at = worker.completed_at if (worker and worker.completed_at > 0) else time.time()

            is_timeout = "timed out" in error.lower() or (worker is not None and worker.status == TaskStatus.TIMEOUT)
            final_status = TaskStatus.TIMEOUT if is_timeout else TaskStatus.FAILED

            task_result = TaskResult(
                request_id=request_id,
                status=final_status,
                result=None,
                error=error,
                duration_ms=duration_ms,
                created_at=created_at,
                completed_at=completed_at,
            )
            self._results[request_id] = task_result
            self._statuses[request_id] = final_status

            # Release deduplication key
            if req and req.dedupe_key and self._active_dedupe_keys.get(req.dedupe_key) == request_id:
                del self._active_dedupe_keys[req.dedupe_key]

            is_task_stale = self.is_stale(request_id)

        if is_task_stale:
            self.logger.info(
                f"Ignored failure notification for stale task {request_id}: {error}",
                extra={"task_id": request_id, "stale": True, "error": error},
            )
            return

        self.logger.error(
            f"Task {request_id} failed: {error}",
            extra={"task_id": request_id, "error": error, "status": final_status.value},
        )
        self._signals.failed.emit(request_id, error)
        self._signals.state_changed.emit(request_id, final_status.value)

    @pyqtSlot(str)
    def _on_cancelled(self, request_id: str) -> None:
        """Handle worker cooperative cancellation notification."""
        with self._lock:
            req = self._requests.get(request_id)
            worker = self._workers.get(request_id)
            duration_ms = worker.duration_ms if worker else 0.0
            created_at = req.created_at if req else time.time()
            completed_at = worker.completed_at if (worker and worker.completed_at > 0) else time.time()

            task_result = TaskResult(
                request_id=request_id,
                status=TaskStatus.CANCELLED,
                result=None,
                error="Task cancelled by user or orchestrator",
                duration_ms=duration_ms,
                created_at=created_at,
                completed_at=completed_at,
            )
            self._results[request_id] = task_result
            self._statuses[request_id] = TaskStatus.CANCELLED

            if req and req.dedupe_key and self._active_dedupe_keys.get(req.dedupe_key) == request_id:
                del self._active_dedupe_keys[req.dedupe_key]

        self.logger.info(f"Task {request_id} cancelled", extra={"task_id": request_id})
        self._signals.cancelled.emit(request_id)
        self._signals.state_changed.emit(request_id, TaskStatus.CANCELLED.value)

    @pyqtSlot(str, int)
    def _on_progress(self, request_id: str, percent: int) -> None:
        """Handle worker progress update notification with staleness checking."""
        if self.is_stale(request_id):
            return
        self._signals.progress.emit(request_id, percent)

    @pyqtSlot(str, str)
    def _on_state_changed(self, request_id: str, new_state: str) -> None:
        """Internal slot observing worker state transitions."""
        self.logger.debug(
            f"Worker state transition for {request_id}: {new_state}",
            extra={"task_id": request_id, "new_state": new_state},
        )
