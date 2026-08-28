from __future__ import annotations

import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from .models import OperationProgress


ProgressCallback = Callable[[OperationProgress], None]


class TaskCancelled(Exception):
    """Raised by cooperative workers when the user cancels an operation."""


class CancellationToken:
    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next_callback_id = 0

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def cancel(self) -> None:
        with self._lock:
            if self._event.is_set():
                return
            self._event.set()
            callbacks = tuple(self._callbacks.values())
            self._callbacks.clear()
        for callback in callbacks:
            try:
                callback()
            except Exception:
                pass

    def add_cancel_callback(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Register cleanup that can interrupt blocking work, returning an unregister hook."""
        with self._lock:
            if self._event.is_set():
                run_now = True
                callback_id = -1
            else:
                run_now = False
                callback_id = self._next_callback_id
                self._next_callback_id += 1
                self._callbacks[callback_id] = callback
        if run_now:
            try:
                callback()
            except Exception:
                pass

        def unregister() -> None:
            if callback_id < 0:
                return
            with self._lock:
                self._callbacks.pop(callback_id, None)

        return unregister

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise TaskCancelled("Операцію зупинено користувачем.")


TaskOperation = Callable[[ProgressCallback, CancellationToken], object]


class TaskSignals(QObject):
    progress = Signal(object)
    succeeded = Signal(object)
    failed = Signal(object)
    cancelled = Signal()
    finished = Signal()


class BackgroundTask(QRunnable):
    """Run one operation in Qt's global pool and marshal its result to the UI."""

    def __init__(self, operation: TaskOperation) -> None:
        super().__init__()
        self.operation = operation
        self.signals = TaskSignals()
        self.cancellation = CancellationToken()

    def cancel(self) -> None:
        self.cancellation.cancel()

    @Slot()
    def run(self) -> None:
        try:
            self.cancellation.raise_if_cancelled()
            result = self.operation(self.signals.progress.emit, self.cancellation)
        except TaskCancelled:
            self.signals.cancelled.emit()
        except Exception as error:
            self.signals.failed.emit(error)
        else:
            self.signals.succeeded.emit(result)
        finally:
            self.signals.finished.emit()
