"""Background worker threads for heavy computation."""

from __future__ import annotations

import traceback
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal


class WorkerThread(QThread):
    """Generic background worker. Pass a callable to run in a thread.

    Signals:
        progress(float, str) - percentage (0-100) and message
        finished(object) - result on success
        error(str) - error message on failure
    """

    progress = Signal(float, str)
    finished = Signal(object)
    error = Signal(str)

    def __init__(self, fn: Callable[..., Any] = None, *args, **kwargs):
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs
        # Prevent premature garbage collection by preventing deleteLater issues
        self.setObjectName("WireScope_Worker")

    def run(self):
        try:
            if self._fn:
                result = self._fn(*self._args, **self._kwargs)
                self.finished.emit(result)
        except Exception as e:
            self.error.emit(f"{type(e).__name__}: {e}\n{traceback.format_exc()}")

    def safe_start(self):
        """Start the thread, waiting for any previous run to finish first."""
        if self.isRunning():
            self.wait(2000)
        self.start()
