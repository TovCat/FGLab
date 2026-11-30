"""Native scientific workspaces with explicit controllers and project ownership."""
import copy
from pathlib import Path
from PySide6.QtCore import Signal,QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout
from shiboken6 import isValid
from .workers import LatestWorker
from .client_executor import ClientExecutor
from .server_jobs import ServerJobs
from .app_services import AppServices
from .message_boxes import MessageBox
from .molecule_preview import MoleculePreview

class ScientificWorkspace(QWidget):
    changed=Signal();framePrepared=Signal();statusChanged=Signal(str);routeRequested=Signal(str);routeStatesChanged=Signal(object)
    panel_type=None;kind='';title=''
    def __init__(self,main=None,preferences=None,store=None):
        super().__init__();self.main=main;self.preferences=dict(preferences or {});self.panel=None;self.ui_build_count=0;self.saved={};self.restoring=False;self._closed=False;self.revision=0;self.view_revision=0;self.result_revision='';self.view='';self.on_submitted=None;self.auxiliary_windows=[]
        from fglab_core.project_store import ProjectStore
        self.store=store or (main.molecule.store if main else ProjectStore());self.client=ClientExecutor(self);self.local_computations=self.client.local_computations;self.client.statusChanged.connect(self.statusChanged);self.client.failed.connect(lambda error:self.statusChanged.emit(str(error)));self.server=ServerJobs(self);self.server.submitted.connect(self.submitted);self.server.finished.connect(self.finished);self.server.delivered.connect(self.delivered);self.server.failed.connect(lambda error:self.statusChanged.emit(str(error)));self.server.similar.connect(lambda jobs:self.server.confirm_duplicate(MessageBox.question(self,self.title,'В очереди уже есть похожий расчёт. Добавить ещё один?')==MessageBox.StandardButton.Yes));self.app=AppServices(self,main);self.changed.connect(self._changed);self.ready_timer=QTimer(self);self.ready_timer.setSingleShot(True);self.ready_timer.timeout.connect(self._finish_prepare);QVBoxLayout(self).setContentsMargins(0,0,0,0)
    def _changed(self):self.revision+=1
    def defer_startup_data(self,key,operation):
        return bool(self.main and self.main.defer_startup_data((self.kind,key),operation))
    def ensure_ui(self):
        if self.panel is not None:return
        self.restoring=True
        try:
            panel=self.panel_type(self,self.app);self.panel=panel;self.layout().addWidget(panel);self.apply_saved()
            if self.kind in ('transport','intermolecular','exciton') and not self.view:
                self.view={'transport':'calculation','intermolecular':'dimer','exciton':'model'}[self.kind]
            panel.setVisible(True)
            if not self.saved:
                from .projects import project_fingerprint
                self._default_project_key=project_fingerprint(self.document())
            from fglab_core.gui_themes import palette
            self.set_theme(palette(self.preferences))
            self._deferred_theme=None
            self.ui_build_count+=1
        except BaseException:
            if self.panel is not None:
                self.panel.hide();self.layout().removeWidget(self.panel)
                self.panel.shutdown();self.panel.deleteLater()
            self.panel=None;raise
        finally:self.restoring=False
    def prepare(self):
        self.ensure_ui()
        def activate(widget):
            layout=widget.layout()
            if layout is not None:layout.activate()
            for child in widget.children():
                if isinstance(child,QWidget) and not child.isWindow() and not child.isHidden():activate(child)
        activate(self)
        for preview in self.previews():
            if preview.isVisibleTo(self) and (preview.molecule is not None or preview.view.document is not None):
                preview.prepare_frame()
        self.ready_timer.start(0)
    def _finish_prepare(self):
        if self._closed or min(self.width(),self.height())<=0:return
        if self.main is not None:
            pending=self.main.navigation.pending
            if pending is None or self.main.pages.get(pending[1]) is not self:return
        # Server polling, unused previews and auxiliary windows are not
        # prerequisites for the local view's first frame.
        for preview in self.previews():
            if not preview.isVisibleTo(self):continue
            view=preview.view
            if not preview.worker.idle() or view.pending!=view.frame_key:
                self.ready_timer.start(32);return
        self.framePrepared.emit()
    def show_view(self,key):
        self.ensure_ui()
        if self.view==key:return
        self.view=key
        if hasattr(self.panel,'show_view'):self.panel.show_view(key)
        elif hasattr(self.panel,'studio'):self.panel.studio.show_view(key)
        self.view_revision+=1
    def previews(self):return self.findChildren(MoleculePreview)
    @property
    def render_backend(self):return 'qt-scientific'
    def focus_view(self):
        target=next((p.view for p in self.previews() if p.isVisibleTo(self)),self.panel)
        if target is not None:target.setFocus()
    def submitted(self,job):
        callback,self.on_submitted=self.on_submitted,None
        if callback:callback(job)
        self.statusChanged.emit('Расчёт передан серверу.');self.changed.emit()
    def delivered(self,job):
        if job.get('project_id')==self.store.identity:
            self.refresh_catalog();self.changed.emit()
            if self.main:self.main.refresh_project_catalogs(exclude=self)

    def finished(self,job):
        if job.get('project_id') not in (None,self.store.identity):return
        self.ensure_ui()
        if job.get('kind')=='atomic-density' and self.app.atomic_density_finished:self.app.atomic_density_finished(job);return
        if job.get('kind') in ('prepare-fields','fukui'):self.refresh_catalog();self.changed.emit();return
        if self.kind=='polymer' and job.get('state')=='completed' and job.get('markers',{}).get('POLYMER_PREP_DONE'):self.panel.accept_preparation(Path(job['markers']['POLYMER_PREP_DONE']));self.changed.emit();return
        from fglab_core.server_queue import TERMINAL
        folder=next((v for k,v in job.get('markers',{}).items() if k.endswith('DONE')),None)
        if folder and job.get('state')=='completed':self.load(folder)
        elif job.get('state') in TERMINAL:self.statusChanged.emit(job.get('error') or job['state'])
        self.refresh_catalog();self.changed.emit()
        if self.main:self.main.refresh_project_catalogs(exclude=self)
    def load(self,folder):
        self.ensure_ui();self.panel.load(str(folder));self.result_revision=str(folder);self.changed.emit()
    def refresh_catalog(self):
        if self._closed or self.panel is None:return
        if hasattr(self.panel,'refresh_catalog'):self.panel.refresh_catalog()
        self.app.geometry_widgets[:]=[widget for widget in self.app.geometry_widgets if isValid(widget)]
        for widget in self.app.geometry_widgets:widget.refresh()
    def set_theme(self,palette):
        from .theme_binding import style_roles
        self.preferences=dict(self.main.preferences if self.main else self.preferences);self.app.refresh_vars();self.client.refresh_preferences();style_roles(self,palette)
        if self.panel is not None and hasattr(self.panel,'studio'):self.panel.studio.theme(palette)
    def document(self):
        if self.panel is None:return copy.deepcopy(self.saved)
        data=self.panel.document()
        if getattr(self.panel,'folder',None):data['qt_result_folder']=str(self.panel.folder)
        elif self.main and self.main._startup_pending and self.saved.get('qt_result_folder'):
            data['qt_result_folder']=self.saved['qt_result_folder']
        data['qt_view']=self.view;return data
    def restore(self,data,store):
        self.suspend_project();self.store=store;self.saved=copy.deepcopy(data or {});self.app.refresh_vars();self.restoring=True
        try:
            if self.panel is not None:self.panel.clear();self.apply_saved()
        finally:self.restoring=False
        self.revision+=1
    def apply_saved(self):
        if self.panel is None:return
        if hasattr(self.panel,'apply_document'):self.panel.apply_document(copy.deepcopy(self.saved))
        else:self.panel.restore(copy.deepcopy(self.saved))
        folder=self.saved.get('qt_result_folder')
        if folder and Path(folder).is_dir():
            load=lambda:getattr(self.panel,'request_load',self.panel.load)(folder)
            if not self.defer_startup_data('result',load):load()
        requested=self.saved.get('qt_view',self.view)
        if requested:self.view='';self.show_view(requested)
    def busy(self):return self.server.submission_pending
    def local_busy(self):
        visual={worker for preview in self.previews() for worker in (preview.worker,preview.crystal_reader)}
        return bool(self.local_computations.active()) or not self.client.idle() or any(not w.idle() for w in self.findChildren(LatestWorker) if w not in (self.server.sender,self.server.poller) and w not in visual)
    def cancel_local(self):
        self.local_computations.cancel();self.client.cancel()
        if self.panel is not None:self.panel.cancel_local()
        for worker in self.findChildren(LatestWorker):
            if worker not in (self.server.sender,self.server.poller):worker.cancel()
    def track_auxiliary(self,window):
        self.auxiliary_windows=[old for old in self.auxiliary_windows if isValid(old)]
        self.auxiliary_windows.append(window);return window
    def suspend_project(self):
        for window in tuple(self.auxiliary_windows):
            if isValid(window):window.close()
        if self.panel is not None:
            self.panel.scheduler.cancel_all()
            from PySide6.QtWidgets import QDialog
            for dialog in self.panel.findChildren(QDialog):
                if dialog.isWindow():dialog.close()
            if hasattr(self.panel,'studio'):self.panel.studio.suspend()
        self.cancel_local();self.ready_timer.stop()
        if self.app._wizard:self.app._wizard.close()
        for worker in self.findChildren(LatestWorker):worker.switch_project()
    def resume_project(self):self.refresh_catalog()
    def idle(self):
        return all(not isValid(window) or window.idle() for window in self.auxiliary_windows) and self.client.idle() and self.server.idle() and all(w.idle() for w in self.findChildren(LatestWorker)) and all(preview.idle() for preview in self.previews()) and (self.panel is None or self.panel.idle())
    def shutdown(self):
        if self._closed:return
        self.suspend_project();self._closed=True;self.app.scheduler.close();self.client.shutdown();self.server.close()
        if self.panel is not None:
            if hasattr(self.panel,'studio'):self.panel.studio.shutdown()
            self.panel.shutdown()
        for preview in self.previews():preview.dispose()
        for worker in self.findChildren(LatestWorker):worker.close()
