"""Cancelable local RDKit process; no live Qt objects cross the boundary."""
import json,sys,tempfile
from pathlib import Path
from .ui_metrics import job_event
from PySide6.QtCore import QObject,QProcess,QTimer,Signal
from fglab_core.project_store import atomic_json
from .workers import LatestWorker
class GeometryJob(QObject):
    ready=Signal(object)
    failed=Signal(object)
    settled=Signal()
    def __init__(self,parent=None):
        super().__init__(parent);self.process=QProcess(self);self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels);self.reader=LatestWorker(self);self.reader.ready.connect(self.deliver);self.reader.failed.connect(self.read_failed)
        self.process.readyReadStandardOutput.connect(self.drain);self.process.finished.connect(self.finished);self.process.errorOccurred.connect(self.error)
        self.kill=QTimer(self);self.kill.setSingleShot(True);self.kill.setInterval(750);self.kill.timeout.connect(self.process.kill)
        self.cancel_poll=QTimer(self);self.cancel_poll.setInterval(15);self.cancel_poll.timeout.connect(self.finish_cancel)
        self.active=False;self.cancelled=False;self.closed=False;self.temp=None;self.tail=''
    def idle(self):return not self.active and self.process.state()==QProcess.ProcessState.NotRunning and self.reader.idle() and not self.kill.isActive() and not self.cancel_poll.isActive()
    def start(self,operation,geometry,options):
        if self.closed or not self.idle():return False
        self.temp=tempfile.TemporaryDirectory(prefix='fglab-geometry-');root=Path(self.temp.name)
        atomic_json(root/'request.json',{'operation':operation,'geometry':geometry,'options':options})
        self.active=True;self.cancelled=False;self.tail='';self.operation=operation
        self._metric_pending=True;self.metric_start=job_event('rdkit.'+operation,'start',atoms=len(geometry.get('atoms',[])))
        self.process.start(sys.executable,['-X','utf8',str(Path(__file__).with_name('geometry_job_entry.py')),str(root/'request.json'),str(root/'reply.json')]);return True
    def drain(self):self.tail=(self.tail+bytes(self.process.readAllStandardOutput()).decode('utf8',errors='replace'))[-8000:]
    def error(self,error):
        if error==QProcess.ProcessError.FailedToStart:self.finished(-1,QProcess.ExitStatus.CrashExit)
    def finished(self,code,status):
        if not self.active:return
        self.active=False;self.kill.stop();self.drain()
        if self.cancelled or self.closed:
            self.measure_result("cancelled");self.cleanup();self.settled.emit();return
        if code or status!=QProcess.ExitStatus.NormalExit:
            self.read_failed(RuntimeError('Подготовка геометрии завершилась с ошибкой: '+self.tail));return
        path=Path(self.temp.name)/'reply.json'
        def read(cancel):
            data=json.loads(path.read_text(encoding='utf8'))
            if not data.get('ok'):raise ValueError(data.get('error','Ошибка геометрической подготовки.'))
            return data
        self.reader.submit(read)
    def deliver(self,value):
        self.measure_result("ok")
        self.cleanup()
        if not self.closed and not self.cancelled:self.ready.emit(value)
        self.settled.emit()
    def read_failed(self,error):
        self.measure_result("failed",error_type=type(error).__name__)
        self.cleanup()
        if not self.closed and not self.cancelled:self.failed.emit(error)
        self.settled.emit()
    def measure_result(self,status,**details):
        if getattr(self,'_metric_pending',False):
            self._metric_pending=False
            job_event('rdkit.'+self.operation,'result',start=self.metric_start,status=status,**details)
    def cleanup(self):
        if self.temp:self.temp.cleanup();self.temp=None
    def cancel(self):
        self.measure_result("cancelled")
        self.cancelled=True;self.reader.cancel()
        if self.active:self.process.terminate();self.kill.start()
        elif self.reader.idle():self.cleanup();self.settled.emit()
        else:self.cancel_poll.start()
    def finish_cancel(self):
        if self.reader.idle() and not self.active:
            self.cancel_poll.stop();self.cleanup();self.settled.emit()
    def close(self):self.closed=True;self.cancel();self.reader.close()
