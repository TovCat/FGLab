"""Qt scheduler adapter for the unchanged bounded ClientComputeExecutor."""
from pathlib import Path
from PySide6.QtCore import QObject,QTimer,Signal
from .wizard_forms import variables
from .qt_scheduler import Scheduler
from fglab_core.client_compute import ClientComputeExecutor
from fglab_core.local_compute_control import LocalComputations
from fglab_core.molecule_settings import MoleculeSettings
class Status:
    def __init__(self,owner):self.owner=owner
    def set(self,value):self.owner.statusChanged.emit(str(value))
class ClientExecutor(QObject):
    statusChanged=Signal(str)
    failed=Signal(object)
    completed=Signal(object)
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.scheduler=Scheduler(self);self.root_path=Path(__file__).resolve().parents[2];self.local_computations=LocalComputations(self);self.status=Status(self);self.futures=[];self.timers=[];self.refresh_preferences();self.executor=ClientComputeExecutor(self)
    @property
    def store(self):return self.owner.store
    def refresh_preferences(self):
        defaults=MoleculeSettings().to_dict();self.values={k:self.owner.preferences.get(k,defaults[k]) for k in ('cores','memory_per_core_mb','memory_gb')};self.vars=variables(self.values)
    def notify_error(self,title,error):self.failed.emit(RuntimeError(title+': '+str(error)))
    def refresh_project_catalogs(self):self.owner.refresh_catalog()
    def autosave_project(self):self.owner.changed.emit()
    def log(self,text):self.statusChanged.emit(str(text))
    def submit(self,scope,operation,data,apply,on_error=None,on_cancelled=None):
        self.refresh_preferences()
        def done(folder):self.completed.emit(folder);apply(folder)
        def failed(error):self.failed.emit(error);on_error(error) if on_error else None
        ident=self.executor.submit(scope,operation,data,done,silent=True,on_error=failed,on_cancelled=on_cancelled)
        task=self.executor.tasks.get(scope)
        if task:self.futures=[f for f in self.futures if not f.done()]+[task['future']]
        return ident
    def cancel(self,scope=None):self.executor.cancel(scope)
    def idle(self):return not self.executor.tasks and all(f.done() for f in self.futures)
    def shutdown(self):self.executor.shutdown();self.scheduler.close()
