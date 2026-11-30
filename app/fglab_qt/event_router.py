"""One Qt→Python boundary for application-wide event filters.

Qt visits native filters newest first. Preserve that order and short circuit,
but never call hidden tools' keyboard handlers for paint/layout events.
No queued events and no strong references to widget trees.
"""
from weakref import ref
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid


class ApplicationEvents(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.handlers = {}
        app.installEventFilter(self)

    def remove(self, listener):
        for kind, entries in tuple(self.handlers.items()):
            live = tuple(r for r in entries if r() is not None and r() is not listener and isValid(r()))
            if live:self.handlers[kind] = live
            else:self.handlers.pop(kind, None)

    def add(self, listener, kinds):
        self.remove(listener)
        entry = ref(listener)
        for kind in kinds:
            self.handlers[kind] = (entry, *self.handlers.get(kind, ()))

    def eventFilter(self, watched, event):
        for entry in self.handlers.get(event.type(), ()):
            listener = entry()
            if listener is not None and isValid(listener) and listener.eventFilter(watched, event):
                return True
        return False


def subscribe(listener, *kinds):
    app = QApplication.instance()
    router = getattr(app, '_fglab_event_router', None)
    if router is None:
        router = app._fglab_event_router = ApplicationEvents(app)
    router.add(listener, kinds)


def unsubscribe(listener):
    app = QApplication.instance()
    router = getattr(app, '_fglab_event_router', None)
    if router is not None:router.remove(listener)
