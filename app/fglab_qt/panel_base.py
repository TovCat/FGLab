"""Qt scientific panel lifecycle, stale-result guards and owner-bound callbacks."""
from pathlib import Path
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid
from .qt_scheduler import Scheduler
from .qt_state import field,fields
from .workers import LatestWorker
from .message_boxes import MessageBox

class ScientificPanel(QWidget):
    changed=Signal()
    def __init__(self,parent,services):
        super().__init__(parent);self.app=services;self.scheduler=Scheduler(self);self.status=field('',self);self.status.changed.connect(services.status.set);self.reader=LatestWorker(self);self.reader.ready.connect(self._received);self.reader.failed.connect(self._failed);self.epoch=0;self.folder=None;self.summary=None;self._pending=None;self.ready=False
    def guarded(self,title,operation):
        try:return operation()
        except Exception as error:MessageBox.warning(self,title,str(error));return None
    def background(self,title,operation,apply):
        self.epoch+=1;epoch=self.epoch;identity=self.app.store.identity;self.status.set(title+'…');self._pending=(epoch,identity,title,apply);self.reader.submit(lambda cancel:(epoch,identity,operation()))
    def _received(self,packet):
        epoch,identity,value=packet;pending=self._pending
        if not isValid(self) or pending is None or identity!=self.app.store.identity or (epoch,identity)!=pending[:2]:return
        try:pending[3](value);self.status.set(pending[2]+' — готово');self.changed.emit()
        except Exception as error:self._failed(error)
    def _failed(self,error):
        self.status.set(str(error));MessageBox.warning(self,self.windowTitle() or 'Результат',str(error))
    def cancel_local(self):self.epoch+=1;self._pending=None;self.reader.cancel()
    def idle(self):return self.reader.idle()
    def shutdown(self):self.cancel_local();self.scheduler.close();self.reader.close()
