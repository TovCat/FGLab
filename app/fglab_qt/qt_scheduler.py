"""Owner-bound Qt timers; cancellation and destruction prevent stale delivery."""
from PySide6.QtCore import QObject,QTimer
from shiboken6 import isValid

class Scheduler(QObject):
    def __init__(self,owner):super().__init__(owner);self.pending=set();self.closed=False
    def call_later(self,delay,callback):
        if self.closed:return None
        timer=QTimer(self);timer.setSingleShot(True);self.pending.add(timer)
        def deliver():
            self.pending.discard(timer);timer.deleteLater()
            if not self.closed and isValid(self.parent()):callback()
        timer.timeout.connect(deliver);timer.start(max(0,round(delay)));return timer
    def cancel(self,timer):
        if timer is not None and timer in self.pending:
            self.pending.discard(timer);timer.stop();timer.deleteLater()
    def cancel_all(self):
        for timer in tuple(self.pending):self.cancel(timer)
    def close(self):
        self.closed=True;self.cancel_all()
