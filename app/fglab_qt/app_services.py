"""Explicit application-service dependencies for native scientific controllers."""
import json
from pathlib import Path
from PySide6.QtCore import QObject,QUrl,Signal
from PySide6.QtGui import QDesktopServices
from .qt_state import field,fields
from .qt_scheduler import Scheduler
from .message_boxes import MessageBox

class ClientComputeService:
    def __init__(self,workspace):self.workspace=workspace
    @property
    def tasks(self):return self.workspace.client.executor.tasks
    def cancel(self,scope=None):self.workspace.client.cancel(scope)
    def submit(self,scope,operation,data,apply,**options):
        client=self.workspace.client;client.refresh_preferences();error_callback=options.pop('on_error',None);silent=options.pop('silent',False)
        def failed(error):
            client.failed.emit(error)
            if error_callback:error_callback(error)
            elif not silent:MessageBox.warning(self.workspace,self.workspace.title,str(error))
        result=client.executor.submit(scope,operation,data,apply,silent=True,on_error=failed,**options);task=client.executor.tasks.get(scope)
        if task:client.futures=[f for f in client.futures if not f.done()]+[task['future']]
        return result

class EditorService:
    def __init__(self,main):self.main=main
    @property
    def m(self):return self.main.geometry.m
    def apply_document(self,data):
        from geometry_editor.model import Molecule
        self.main.geometry.replace(Molecule.from_data(data))
    def open(self,path):self.main.geometry.open(path)

class MoleculeService:
    def __init__(self,main):self.main=main
    @property
    def geometry_source(self):return field(self.main.molecule._sources.get(self.main.molecule.source_id,{}).get('path',''))
    @property
    def derivative_key(self):return field(self.main.molecule._variant_key)
    @property
    def derivative_rows(self):return self.main.molecule.derivative_rows
    @property
    def preview(self):
        from types import SimpleNamespace
        from fglab_core.docking import Molecule
        from fglab_core.molecule_graph import from_editor
        from geometry_editor.model import Molecule as Geometry
        p=self.main.molecule;m=p.result['molecule'] if p.result else Geometry.from_data(p.snapshot) if p.snapshot else None
        return SimpleNamespace(molecule=Molecule(m.elements,m.xyz.copy(),m.name,self.geometry_source.get(),graph=from_editor(m)) if m is not None and m.atoms else None)

class AppServices(QObject):
    doctorChanged=Signal()
    def __init__(self,workspace,main):
        super().__init__(workspace);self.host=workspace;self.main=main;self._preferences_override=None;self.status=field('',self);self.status.changed.connect(lambda value:workspace.statusChanged.emit(str(value)));self.project_geometry_selection=field('',self);self.geometry_widgets=[];self.root_path=Path(__file__).resolve().parents[2];self.vars={};self.client_compute=ClientComputeService(workspace);self.local_computations=workspace.client.local_computations;self.scheduler=Scheduler(self);self.main_ready=True;self.atomic_density_finished=None;self._wizard=None
        self.doctor_pending=None;self.doctor_notice=''
        workspace.server.finished.connect(self.doctor_finished)
        workspace.server.failed.connect(self.doctor_failed)
        self.editor=EditorService(main) if main else None;self.molecule_post=MoleculeService(main) if main else None;self.refresh_vars()
    @property
    def preferences(self):return self._preferences_override if self._preferences_override is not None else self.main.preferences if self.main else self.host.preferences
    @preferences.setter
    def preferences(self,value):
        if self._preferences_override is not None:self._preferences_override=dict(value)
        if self.main:self.main.preferences=dict(value)
        self.host.preferences=dict(value)
    @property
    def store(self):return self.host.store
    @property
    def busy(self):return self.host.server.submission_pending
    @property
    def _restoring_project(self):return self.host.restoring
    @property
    def single(self):
        if self._wizard is None:
            from .wizard_service import WizardService
            self._wizard=WizardService(self)
        return self._wizard
    @property
    def molecule_calculation(self):return self.single
    def refresh_vars(self):
        from fglab_core.models import Settings
        from fglab_core.molecule_settings import MoleculeSettings
        from fglab_core.task_resources import apply
        self._vars={**Settings().to_dict(),**MoleculeSettings().to_dict(),**self.preferences};apply(self._vars);self._vars.update(output=str(self.store.root/'results'),project_name=self.store.root.name)
        if not self.vars:self.vars=fields(self._vars,self)
        else:
            for value in self.vars.values():value.data=self._vars
    def window(self):return self.main or self.host.window()
    def log(self,text):self.status.set(str(text))
    def notify_error(self,title,error):MessageBox.warning(self.window(),title,str(error))
    def defer_startup_data(self,key,operation):return self.host.defer_startup_data(key,operation)
    def autosave_project(self):self.host.changed.emit()
    def own_input(self,path):return str(self.store.import_input(path))
    def associate_result(self,folder):return self.store.import_result(folder)
    def refresh_project_catalogs(self):self.main.refresh_project_catalogs() if self.main else self.host.refresh_catalog()
    def select_route(self,route):
        if self.main:self.main.select_route(route)
    def open_path(self,path):return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
    def show_server(self):
        if self.main:self.main.molecule.show_server()
    def launch(self,args,file=None,on_submitted=None):
        self.host.on_submitted=on_submitted;data=json.loads(Path(file).read_text(encoding='utf-8-sig')) if file else {}
        self.host.server.submit_data(args[0].removeprefix('--'),data,self.store,self.main.project_snapshot() if self.main else {},self.host.title)
    def check_environment(self):
        if self.busy or self.doctor_pending is not None:return
        self.doctor_pending='';self.doctor_notice='';self.doctorChanged.emit()
        def accepted(job):
            self.doctor_pending=job['id'];self.doctorChanged.emit()
        try:self.launch(['--doctor'],on_submitted=accepted)
        except (OSError,ValueError,RuntimeError) as error:self.doctor_failed(error)
    def doctor_finished(self,job):
        if not self.doctor_pending or self.doctor_pending!=job.get('id'):return
        from startup import saved_status
        record=saved_status();self.doctor_pending=None
        self.doctor_notice='' if record.get('job_id')==job['id'] else str(job.get('error') or job.get('state',''))
        self.doctorChanged.emit()
    def doctor_failed(self,error):
        if self.doctor_pending!='':return
        self.host.on_submitted=None;self.doctor_pending=None;self.doctor_notice=str(error);self.doctorChanged.emit()
    def import_geometry(self,extensions,callback):
        from .geometry_selector import import_external_file
        return import_external_file(self,extensions,callback)
    def sync_default_resources(self):
        self.refresh_vars()
        if self.main:
            for page in self.main.pages.values():
                if hasattr(page,'client'):page.client.refresh_preferences()
            self.main.molecule.preferences=dict(self.preferences)
    def refresh_graphics(self):
        if self.main:self.main.refresh_graphics()

    def load_project_input(self,path):return self.main.load_project_input(path) if self.main else False
    def load_project_calculation(self,record):return self.main.load_project_calculation(record) if self.main else False
    def remove_project_entry(self,path,kind):
        if self.main:self.main.remove_project_entry(path,kind)
    def open_molecule_result(self,folder):
        if self.main:self.main.molecule._auto_folder=str(folder);self.main.molecule.refresh()
