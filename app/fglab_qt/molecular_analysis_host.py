"""Explicit Qt host for geometry-owned molecular analysis and field tasks."""
import copy,json,hashlib
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QPlainTextEdit,QDialog
from shiboken6 import isValid
from .workspace_base import ScientificWorkspace
from .panel_base import ScientificPanel
from .workers import LatestWorker
from .qt_state import field
from .molecule_preview import MoleculePreview
from .molecular_fields import MolecularFields
from .analysis_widgets import ResultToolDialog,button,choice
from .message_boxes import MessageBox
from .plots import ScientificCanvas
from . import molecule_result_studio as studio

class FieldLifetime:
    def __init__(self,panel,window):self.panel=panel;self.window=window
    def close(self):
        if self.panel.field_window is self.window:self.panel.close_fields()

class AnalysisPanel(ScientificPanel,MolecularFields):
    def __init__(self,host,app):
        super().__init__(host,app);self.host=host;self.preferences=host.preferences;self._auxiliary=[];self.analysis_windows={};self.retired=[];self._inventory_serial=0;self._mesh_serial=0;self.pes=None;self.cube=None;self.info=QLabel(self);self.info.hide();self.inventory_worker=LatestWorker(self);self.geometry_source=field('',self);self.geometry_index=field('0',self);self.derivative_key=field('input',self);self.preview=MoleculePreview(self,app,external_view=host.owner.viewport);self.preview.hide();self.preview.deactivate();self.shared_preview=self.preview;self.field_window=None;self.point=field('0',self);self.pes_window=None;self.mode_window=None;self._bound=None;self.analysis_capabilities={};self.hide()
    def field_controller(self,window):return FieldLifetime(self,window)
    @property
    def store(self):return self.app.store
    def bind_result(self,result):
        identity=(str(result['folder']),result.get('revision',()))
        if self._bound==identity:return
        self.reset();self._bound=identity;self.host.result=result;self.folder=Path(result['folder']);self.summary=copy.deepcopy(result['summary']);self.preferences=self.host.preferences;self.preview.activate();self.derivative_key.set(self.host.owner._variant_key);self.preview.show(self.molecule(),preserve_view=True)
        from fglab_core.result_capabilities import capabilities
        self.analysis_capabilities=capabilities(self.summary,self.folder);self.setup_fields();self.prepare_field_inventory()
    def surface_owner(self):
        owner=self.host.owner
        if owner.source_id and owner.source_id!='editor':ids=[owner.source_geometry_id(),owner._sources.get(owner.source_id,{}).get('molecule_index',0),owner._variant_key]
        elif self.summary:
            from fglab_core.molecule_context import geometry_key
            ids=[geometry_key(self.summary['elements'],self.summary['geometry_a']),owner._variant_key]
        else:return None
        return hashlib.sha256(json.dumps(ids).encode()).hexdigest()[:32]
    def prepare_field_inventory(self):
        if not self.folder or not (self.folder/'orca_state/job.json').is_file():return
        folder=self.folder;identity=self.app.store.identity;self._inventory_serial+=1;serial=self._inventory_serial
        def read(cancel):
            saved=json.loads((folder/'wavefunction.json').read_text(encoding='utf8'))['result']
            if saved.get('viewer_export',{}).get('schema')==3:return saved['orbitals']
            from fglab_core.orca_mo_layout import inventory
            return inventory(folder/'orca_state/job.json',saved)['orbitals']
        worker=self.inventory_worker;old=getattr(worker,'slots',None)
        if old:worker.ready.disconnect(old[0]);worker.failed.disconnect(old[1])
        def done(orbitals):
            if serial==self._inventory_serial and folder==self.folder and identity==self.app.store.identity:self._field_inventory_pending=False;self.summary['orbitals']=orbitals;self.refresh_fields()
        def failed(error):
            if serial==self._inventory_serial and identity==self.app.store.identity:self._field_inventory_pending=False;self.refresh_fields();self.app.log('Список орбиталей: '+str(error))
        self._field_inventory_pending=True;self.refresh_fields();worker.slots=done,failed;worker.ready.connect(done);worker.failed.connect(failed);worker.submit(read)
    def open_analysis(self,key):
        if self.summary is None:return
        from fglab_core.result_capabilities import NEW,UNAVAILABLE
        row=self.analysis_capabilities.get(key,{})
        if row.get('status')==NEW:return self.prepare_calculation(key)
        if row.get('status')==UNAVAILABLE:MessageBox.information(self,row['title'],row['reason']);return
        if key=='fields':self.field_window.present();return
        if key in ('charges','ir') or key=='optimization' and not self.summary.get('excited_optimization'):return self.host.owner.show_analysis(key,self.host.result)
        if key=='pes':return self.open_pes()
        if key=='orbitals':return self.orbitals_window()
        if key=='nmr':
            from .nmr_analysis import NMRView
            return self.build_analysis(key,'ЯМР-спектр',NMRView)
        if key=='epr':
            from .epr_analysis import EPRView
            return self.build_analysis(key,'ЭПР',EPRView)
        if key in ('uv','vibronic','optimization'):return self.open_uv(key)
        return self.summary_window(key)
    def build_analysis(self,key,title,constructor):
        win=self.analysis_windows.get(key)
        if win is not None and isValid(win):win.present();return win.controller
        win=ResultToolDialog(self,title);self.analysis_windows[key]=win;self._auxiliary.append(win)
        try:
            studio.root_layout(win,win.root)
            controller=constructor(self,win);win.controller=controller
            studio.apply(win,self.preferences);win.present();return controller
        except Exception:
            self.analysis_windows.pop(key,None);self._auxiliary.remove(win);win.dispose();self.retired.append(win);self.collect_retired();raise
    def orbitals_window(self):
        from .orbital_levels import OrbitalLevels
        return self.build_analysis('orbitals','Орбитальные уровни',OrbitalLevels)
    def prepare_calculation(self,key):return self.host.owner.show_analysis('new:'+key,self.host.result)
    def refresh_catalog(self):self.host.owner.refresh()
    def refresh_result_actions(self):self.host.owner._availability()
    def cancel_analysis(self):self.cancel_local();self._mesh_serial+=1
    def plot_canvas(self,parent,figure,toolbar=False,layout=None):
        if parent.layout() is None:QVBoxLayout(parent)
        while parent.layout().count():
            old=parent.layout().takeAt(0).widget()
            if old:old.hide();old.deleteLater()
        if layout=='constrained':figure.set_layout_engine('constrained')
        elif layout!='fixed':figure.tight_layout()
        figure._fglab_result_folder=getattr(self,'folder',None)
        canvas=ScientificCanvas(figure,parent);parent.layout().addWidget(canvas);canvas.draw_idle();return canvas
    def open_pes(self):
        if self.pes_window is not None and isValid(self.pes_window):self.pes_window.present();return
        win=ResultToolDialog(self,'PES');win.resize(1080,620);self.pes_window=win;self._auxiliary.append(win)
        studio.root_layout(win,win.root)
        row=QHBoxLayout();row.addWidget(QLabel('Геометрия точки'));self.point_choice=choice(self.point,[],self.show_pes_point);row.addWidget(self.point_choice)
        row.addStretch();row.addWidget(studio.primary(button('В расчёт',self.apply_geometry)))
        row.addWidget(studio.export_commands(win,[('XYZ',lambda:self.export_geometry(pes=True)),('CSV',self.export_pes),('PNG',lambda:self.export_plot('pes'))]))
        win.root.addWidget(studio.wrap(row))
        body=QHBoxLayout()
        self.pes_plot=QWidget();QVBoxLayout(self.pes_plot).setContentsMargins(0,0,0,0);body.addWidget(self.pes_plot,3)
        card=QWidget();column=QVBoxLayout(card);column.setContentsMargins(0,0,0,0);column.setSpacing(5)
        self.pes_caption=QLabel('Геометрия точки');column.addWidget(self.pes_caption)
        self.pes_preview=MoleculePreview(card,self.app);self.pes_preview.setMinimumWidth(225)
        column.addWidget(self.pes_preview,1);body.addWidget(card,2);win.root.addLayout(body,1)
        self.pes_info=QLabel();self.pes_info.setWordWrap(True);win.root.addWidget(self.pes_info)
        studio.apply(win,self.preferences);win.present();self.pes_preview.activate();self.load_pes_async()
    def apply_geometry(self):
        if self.pes is None:return
        from fglab_core.docking import write_xyz
        from fglab_core.project_geometry import file_link
        from geometry_editor.io import load_file
        mol=self.molecule(self.pes['geometry_a'][int(self.point.get())]);file=self.app.store.job()/(self.folder.name+'-PES-'+self.point.get()+'.xyz');write_xyz(file,mol.elements,mol.xyz,'FGLab: selected PES geometry');owned=self.app.store.import_input(file);link=file_link(self.app.store,owned,'Молекула');snapshot=load_file(owned)[0][0].data();owner=self.host.owner;owner.bind_project_geometry(snapshot,link);owner.open_calculation();model=owner.dialog.model;instance=model.add('pes');model.properties[instance].update(pes_atoms=' '.join(map(str,self.summary['pes']['atoms_1based'])),pes_coordinate=self.summary['pes']['coordinate']);owner.dialog.render()
    def open_vibrations(self):
        if not self.folder:return
        if self.mode_window is not None and isValid(self.mode_window):self.mode_window.resume();return self.mode_window
        if not (self.folder/'normal_modes.npz').is_file():MessageBox.information(self,'Колебания','В этом результате нет векторов нормальных мод.');return
        from .normal_mode_tool import NormalModeTool
        self.mode_window=NormalModeTool(self,self.app,self.folder,preview=self.preview,molecule_studio=True);self._auxiliary.append(self.mode_window);self.mode_window.show();return self.mode_window
    def stop_vibrations(self):
        if self.mode_window is not None and isValid(self.mode_window):self.mode_window.close()
    def open_uv(self,key):
        from .molecular_uv import MolecularUV
        controller=self.build_analysis('uv','УФ-спектр',MolecularUV)
        if controller:controller.select_analysis(key)
    def json_window(self,data,title):
        win=ResultToolDialog(self,title);text=QPlainTextEdit();text.setReadOnly(True);text.setPlainText(json.dumps(data,ensure_ascii=False,indent=2));win.root.addWidget(text);studio.root_layout(win,win.root);studio.format_readonly(text);studio.apply(win,self.preferences);self._auxiliary.append(win);win.show();return win
    def summary_window(self,key):
        data=self.summary if key=='summary' else self.summary.get(key,{})
        return self.json_window(data,self.analysis_capabilities.get(key,{}).get('title',key))
    def rerun_spectrum(self,summary,settings):
        if summary.get('photophysics') and self.app.main:return self.app.main.photophysics.rerun_spectrum(summary,settings)
        self.prepare_calculation('vibronic');dialog=self.host.owner.dialog
        if dialog.model.requested:dialog.model.properties[dialog.model.requested[-1]].update(settings);dialog.render()
    def reset(self):
        self.cancel_analysis();self.inventory_worker.cancel();self._inventory_serial+=1;self.app.client_compute.cancel('molecule-fields');self._field_request=None;self.scheduler.cancel_all();self.stop_vibrations()
        for win in self._auxiliary:
            if isValid(win):win.dispose();self.retired.append(win)
        self._auxiliary=[];self.analysis_windows={};self.field_window=None;self.pes_window=None;self.mode_window=None;self.preview.clear_surface();self.preview.set_selection([]);self.preview.deactivate();self.pes=None;self.summary=None;self.folder=None;self._bound=None
        for key in ('pes_figure','pes_canvas','pes_axes','pes_line','pes_active'):
            if hasattr(self,key):delattr(self,key)
        self.collect_retired()
    def collect_retired(self):
        pending=[]
        for win in self.retired:
            if not isValid(win):continue
            if all(worker.idle() for worker in win.findChildren(LatestWorker)) and all(preview.idle() for preview in win.findChildren(MoleculePreview)):win.deleteLater()
            else:pending.append(win)
        self.retired=pending
        if pending:QTimer.singleShot(30,self.collect_retired)
    def document(self):return {}
    def clear(self):self.reset()
    def idle(self):return super().idle() and self.inventory_worker.idle() and self.preview.idle() and all(worker.idle() for worker in self.findChildren(LatestWorker))
    def shutdown(self):self.reset();super().shutdown();self.inventory_worker.close();self.preview.deactivate();self.preview.worker.close();self.preview.crystal_reader.close()

class MoleculeAnalysisHost(ScientificWorkspace):
    panel_type=AnalysisPanel;kind='molecule-analysis';title='Молекула'
    def __init__(self,owner):
        self.owner=owner;super().__init__(main=getattr(owner,'main',None),preferences=owner.preferences,store=owner.store);self.setParent(owner);self.result=None;self.hide();self.statusChanged.connect(owner.set_status);self.changed.connect(owner.changed)
    def ensure_ui(self):
        if self.panel is None:self.panel=AnalysisPanel(self,self.app)
    def open(self,key,result):
        self.store=self.owner.store;self.preferences=dict(self.owner.preferences);self.app.refresh_vars();self.ensure_ui();self.panel.bind_result(result);opened=self.panel.open_analysis(key)
        from PySide6.QtWidgets import QDialog
        if isinstance(opened,QDialog):return opened
        return (self.panel.field_window if key=='fields' else self.panel.pes_window if key=='pes' else self.panel.analysis_windows.get('uv' if key in ('vibronic','optimization') else key))
    def finished(self,job):
        if job.get('project_id')!=self.store.identity:return
        markers=job.get('markers',{})
        if markers.get('PREPARE_FIELDS_DONE'):self.panel.prepared_fields_done(markers['PREPARE_FIELDS_DONE'])
        elif markers.get('ORBITAL_CUBE_DONE'):self.panel.native_orbital_done(markers['ORBITAL_CUBE_DONE'])
        elif markers.get('FIELD_CUBE_DONE'):self.panel.load_fields_safe(markers['FIELD_CUBE_DONE'])
        self.owner.server_finished(job)
    def reset(self):
        if self.panel:self.panel.reset()
        self.suspend_project()
