"""Detached worker operations; callbacks are delivered on the QObject owner."""
from threading import Event
from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from .state import RequestClock


class _Signals(QObject):
    done = Signal(object, object, object)


class _Work(QRunnable):
    def __init__(self, token, cancel, operation):
        super().__init__()
        self.token, self.cancel, self.operation = token, cancel, operation
        self.signals = _Signals()

    def run(self):
        try:
            value = self.operation(self.cancel)
            error = None
        except Exception as exc:
            value, error = None, exc
        self.signals.done.emit(self.token, value, error)


class LatestWorker(QObject):
    ready = Signal(object)
    failed = Signal(object)
    settled = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.clock = RequestClock()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.running = {}
        self.pending = None

    def submit(self, operation):
        if self.clock.closed:
            return None
        self.cancel()
        token = self.clock.request()
        event = Event()
        work = _Work(token, event, operation)
        if len(self.running) >= 2:
            self.pending = (token, event, work)
        else:
            self._start(token, event, work)
        return token

    def _start(self, token, event, work):
        self.running[token] = (event, work)
        work.signals.done.connect(self._receive, Qt.ConnectionType.QueuedConnection)
        self.pool.start(work)

    @Slot(object, object, object)
    def _receive(self, token, value, error):
        item = self.running.pop(token, None)
        if self.pending is not None and not self.clock.closed:
            pending, self.pending = self.pending, None
            self._start(*pending)
        try:
            if item is None or item[0].is_set() or not self.clock.accepts(token):return
            if error is not None:self.failed.emit(error)
            else:self.ready.emit(value)
        finally:self.settled.emit()

    def cancel(self):
        self.pending = None
        for event, work in self.running.values():
            event.set()
        self.clock.request()

    def switch_project(self):
        self.cancel()
        self.clock.switch_project()

    def close(self):
        self.cancel()
        self.clock.closed = True
        # The owner must stay alive until finished. Do not destroy this QObject
        # while jobs run: its pool destructor can block. Application shutdown
        # coordinates worker completion before deleting the UI.

    def idle(self):
        return not self.running and self.pool.activeThreadCount() == 0
