from .file_dialogs import get_open_file_name
from .geometry_imports import GeometryCombo,command_row
"""Native Qt Crystal workbench over the existing crystal/AE engines."""
import copy,json,time,uuid
from pathlib import Path
from types import SimpleNamespace
import numpy as np
from PySide6.QtCore import Qt,QTimer,Signal,QUrl,QItemSelectionModel,QFileSystemWatcher
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QCheckBox, QSplitter, QStackedWidget, QScrollArea, QDialog, QTextBrowser, QAbstractItemView, QFileDialog, QMenu, QSpinBox, QHeaderView
from fglab_qt.message_boxes import MessageBox as QMessageBox
from matplotlib.figure import Figure
from .workers import LatestWorker
from .scene_viewport import SceneViewport
from .plots import ScientificCanvas
from .table import SnapshotTable
from .atom_table import ClearableTable
from .wizard_forms import variables
from .icons import icon
from .server_jobs import ServerJobs
from .client_executor import ClientExecutor
from .original_crystal import (DEFAULTS,OriginalCrystalPresentation,hkl_key,context,
    source_status,read_result,canonical,same_settings,parse_settings,STATUS)
from .crystal_scene import morphology_scene,morphology_frame,surface_scene
from fglab_core.crystal import read_crystal

class CrystalWorkspace(QWidget,OriginalCrystalPresentation):
    changed=Signal()
    framePrepared=Signal()
    statusChanged=Signal(str)
    routeRequested=Signal(str)
    surfaceRequested=Signal(object)
    def __init__(self,parent=None,preferences=None):
        super().__init__(parent);self.preferences=dict(preferences or {});self.store=None;self.project_document=lambda:{};self.ready=True;self.revision=0;self.view_revision=0;self.result_revision='';self.source_id='';self.variant_id='';self.view='morphology';self.folder=None;self.summary=None;self.crystal=None;self._result_crystal=None;self.binding=None;self.selected_hkl=None;self.selected_facet=None;self.selected_offset=0;self.selected_terminations={};self.task_records=[];self._native_settings={};self._workspace_state={};self._source_state='unbound';self._source_reason='';self._result_status='UNKNOWN';self._parameters_stale=False;self.contact_details='';self.dialogs=[];self._sync=False;self._table_sync=False;self._follow_job=None;self._seen={};self._submit_dialog=None;self._morph_packet=None;self._surface=None;self._surface_mesh=None;self._surface_key=None;self._hovered=None;self._scene_signature=None;self._surface_signature=None;self.scope=None
        self.settings_data=copy.deepcopy(DEFAULTS);self.values=variables(self.settings_data);self.controls={'cif':'','display_model':'bfdh','color_mode':'Авто','comparison':'Площади BFDH / AE','overlay_bfdh':False,'show_atoms':False,'show_edges':True,'show_hkl':True,'show_axes':True,'inspector_title':'Кристалл','compare_hint':''}
        for k,v in variables(self.controls).items():setattr(self,k,v)
        self.catalog_worker=LatestWorker(self);self.reader=LatestWorker(self);self.scene_worker=LatestWorker(self);self.surface_worker=LatestWorker(self);self.watch=LatestWorker(self);self.catalog_worker.ready.connect(self.catalog_ready);self.reader.ready.connect(self.data_ready);self.scene_worker.ready.connect(self.scene_ready);self.surface_worker.ready.connect(self.surface_ready);self.watch.ready.connect(self.watch_ready)
        for worker in self.workers:worker.failed.connect(self.failure)
        self.server=ServerJobs(self);self.server.submitted.connect(self.submitted);self.server.similar.connect(self.duplicate);self.server.failed.connect(self.submit_failed);self.server.finished.connect(lambda job:self.poll(force=True))
        self.source_watch=QFileSystemWatcher(self);self.source_watch.fileChanged.connect(lambda path:self.poll(force=True))
        self.client=ClientExecutor(self);self.client.statusChanged.connect(self.set_status);self.client.failed.connect(self.failure)
        from . import crystal_studio
        crystal_studio.shell(self);self.pages={};self._plots={};self.views=SimpleNamespace(select=self.select_embedded)
        self.build_morphology();self.build_surface();self.build_comparison();self.create_information()
        self.inspector_title.changed.connect(lambda:self.face_title.setText(self.inspector_title.get()));self.compare_hint.changed.connect(lambda:self.compare_label.setText(self.compare_hint.get()));self.refresh_controls();self.poll_timer=QTimer(self);self.poll_timer.setInterval(1000);self.poll_timer.timeout.connect(self.poll);self.poll_timer.start()
        self.morph_preview.drawing_requested=self.display_settings;self.morph_preview.export_requested=self.export_view;self.surface_preview.export_requested=self.export_view;self.surface_preview.drawing_requested=self.surface_preview.show_drawing
        self.morph_preview.scene_picker=True
        for preview in (self.morph_preview,self.surface_preview):preview.failed.connect(self.failure);preview.exporter.completed.connect(lambda path:self.set_status('Экспорт завершён.'))
    @property
    def workers(self):return (self.catalog_worker,self.reader,self.scene_worker,self.surface_worker,self.watch)
    @property
    def viewport(self):return self.surface_preview if self.view=='surface' else self.morph_preview
    @property
    def render_backend(self):return 'qpainter' if self.view=='comparison' else self.viewport.backend
    def build_morphology(self):
        from .crystal_studio import morphology
        morphology(self)
    def build_surface(self):
        from .crystal_studio import surface
        surface(self)
    def build_comparison(self):
        page=QWidget();layout=QVBoxLayout(page);layout.setContentsMargins(0,0,0,0);head=QWidget();head.setObjectName('crystalLightHead');head.setFixedHeight(55);bar=QHBoxLayout(head);bar.setContentsMargins(15,8,15,8);self.compare_choice=QComboBox();self.compare_choice.addItems(['Площади BFDH / AE','Сходимость AE']);self.compare_choice.currentTextChanged.connect(self.comparison_changed);bar.addWidget(self.compare_choice);bar.addStretch();layout.addWidget(head);self.compare_label=QLabel();self.compare_label.setWordWrap(True);layout.addWidget(self.compare_label);self.compare_plot_page=QWidget();QVBoxLayout(self.compare_plot_page);layout.addWidget(self.compare_plot_page,1);self.add_page('comparison',page);self._plot_context='comparison';self.plot_page=self.compare_plot_page
    def add_page(self,key,page):self.pages[key]=page;self.content.addWidget(page)
    def create_information(self):
        from .crystal_studio import information
        information(self)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'morph_inspector'):
            from .crystal_studio import resize
            resize(self)
    def set_theme(self,p):
        self._studio_palette=dict(p)
        from .crystal_studio import theme
        theme(self,p)
    def update_inspector(self):
        OriginalCrystalPresentation.update_inspector(self)
        from .crystal_studio import inspector
        inspector(self)
        for label in self.info_sources.values():label.setText(Path(self.cif.get()).name if self.cif.get() else '')
    def set_status(self,text):self.status_label.setText(str(text));self.statusChanged.emit(str(text))
    def failure(self,error):self.set_status(str(error))
    def show_information(self,key):self.update_inspector();self.info_windows[key].show();self.info_windows[key].raise_()
    def replace_information(self,key,text):
        if self._information_texts.get(key)==text:return
        self._information_texts[key]=text;(self.face_details if key=='faces' else self.crystal_details).setPlainText(text)
    def note(self,text):self.replace_information('faces' if self.face() else 'crystal',text)
    def refresh_controls(self):
        valid=bool(self.cif.get()) and (self.summary is None or self._source_state=='current')
        for key in ('bfdh','ae','rugosity'):self.buttons[key][0].setEnabled(valid)
        for key in ('faces','crystal'):self.buttons[key][0].setEnabled(self.crystal is not None)
        self.export_button.setEnabled(self.summary is not None);self.calculate_button.setEnabled(valid)
        if hasattr(self,'open_surface_button'):
            self.open_surface_button.setEnabled(self.face() is not None);self.normal_button.setEnabled(self.face() is not None)
    def open_surface(self):
        face=self.face()
        if not face:return
        source=str(self.folder/'source.cif') if self.folder else self.cif.get();surface=(self.summary or {}).get('rugosity',{}).get(self.selected_hkl);offset=surface['samples'][self.selected_offset]['offset'] if surface else 0.
        self.surfaceRequested.emit((source,face['hkl'],offset))
    def prepare(self):
        if self.view=='comparison':self.draw_comparison()
        elif self.view=='surface':self.surface_preview.prepare()
        else:self.morph_preview.prepare()
    def show_view(self,key):
        if key not in self.pages:return
        if key!=self.view:self.view_revision+=1
        self.view=key;self.content.setCurrentWidget(self.pages[key]);self.preview=self.viewport
        from .crystal_studio import sync_views
        sync_views(self)
        if key=='surface':self.show_rugosity()
        elif key=='comparison':self.draw_comparison()
        else:self.morph_preview.prepare()
    def select_embedded(self,page):
        key='comparison' if page is self.compare_plot_page else 'surface' if page in (self.surface_plot_page,self.surface_preview) else 'morphology'
        if self.view!=key:self.view=key;self.content.setCurrentWidget(self.pages[key]);self.routeRequested.emit(key)
        from .crystal_studio import sync_views
        sync_views(self)
    def camera_changed(self):self.view_revision+=1
    def visual_changed(self,key,value):
        self.controls[key]=value
        if not self._sync:self.render_morphology();self.changed.emit()
    def model_changed(self,value):
        self.controls['display_model']=value
        if self._sync:return
        if self.selected_hkl and self.oriented_face(self.selected_hkl) is None:self.selected_hkl=None;self.selected_facet=None
        self._scene_signature=None;self.render();self.changed.emit()
    def surface_mode_changed(self,value):
        self.settings_data['view']=value
        if not self._sync:self.show_rugosity();self.changed.emit()
    def comparison_changed(self,value):self.controls['comparison']=value;self.draw_comparison()
    def plot(self):
        key=self._plot_context;page=self.surface_plot_page if key=='surface' else self.compare_plot_page;self.plot_page=page
        if key not in self._plots:
            figure=Figure(figsize=(5,4));canvas=ScientificCanvas(figure,self);page.layout().addWidget(canvas);canvas.mpl_connect('button_press_event',self.plot_pick if key=='surface' else lambda event:None);canvas.mpl_connect('draw_event',lambda event,k=key:self.framePrepared.emit() if self.view==('surface' if k=='surface' else 'comparison') else None);self._plots[key]=(figure,canvas)
        self.figure,self.plot_canvas=self._plots[key];self.figure.clear();return self.figure.add_subplot(111)
    def empty_comparison(self,text):self.compare_hint.set(text);axis=self.plot();axis.set_axis_off();self.plot_canvas.draw_idle()
    def draw_comparison(self):
        self._plot_context='comparison'
        mode=self.comparison.get()
        face=self.selected_hkl if mode=='Сходимость AE' else None
        cached=getattr(self,'_comparison_prepared',None)
        if cached and cached[0] is self.summary and cached[1:]==(mode,face):
            self.figure,self.plot_canvas=self._plots['comparison']
            self.plot_page=self.compare_plot_page;self.plot_canvas.draw_idle()
            return
        self.compare_hint.set('')
        if mode=='Сходимость AE':self.show_ae_convergence()
        else:self.compare_areas()
        self._comparison_prepared=(self.summary,mode,face)
    def refresh_catalog(self, *, restore_only=False):
        if self.store is None:return
        store=self.store;source=self.cif.get()
        def read(cancel):
            from fglab_core.project_geometry import calculation_links
            geometries=store.geometries(include_missing=True);rows=[r for r in geometries if Path(r['path']).suffix.lower()=='.cif'];source_id=next((r['id'] for r in rows if Path(r['path']).resolve()==Path(source).resolve()),None) if source else None;records=[]
            if source and Path(source).is_file() and not any(Path(r['path']).resolve()==Path(source).resolve() for r in rows):rows.append({'id':None,'name':Path(source).name,'path':source})
            for row in store.calculations():
                if cancel.is_set():return store.identity,source,rows,[],restore_only
                if row['kind']!='crystal-analysis':continue
                links=calculation_links(store,row['folder'],geometries)
                if source_id and links and source_id not in [r['id'] for r in links]:continue
                records.append(row)
            return store.identity,source,rows,records,restore_only
        self.catalog_worker.submit(read)
    def catalog_ready(self,packet):
        identity,source,rows,records,*flags=packet
        restore_only=bool(flags and flags[0])
        if self.store is None or identity!=self.store.identity or source!=self.cif.get():return
        self._sync=True;self.source.clear()
        for r in rows:self.source.addItem(r.get('name',r.get('label',Path(r['path']).name)),r)
        index=next((i for i,r in enumerate(rows) if source and Path(r['path']).resolve()==Path(source).resolve()),-1 if restore_only else 0);self.source.setCurrentIndex(index);self.result_choice.clear();self.folders=[]
        for row in records:self.folders.append(Path(row['folder']));self.result_choice.addItem(row.get('name',row.get('label',Path(row['folder']).name))+' · '+STATUS.get(str(row['status']).lower(),'завершено' if str(row['status']).lower()=='complete' else str(row['status']).lower()),str(row['folder']))
        self.result_choice.setCurrentIndex(self.folders.index(self.folder) if self.folder in self.folders else -1);self._sync=False
        if rows and index>=0 and (not source or self.crystal is None):
            actual=rows[index]['path'];self.controls['cif']=actual;self.source_id=rows[index]['id']
            if self.folder:self.load(self.folder)
            elif records:self.load(records[0]['folder'])
            else:self.inspect()
        self.refresh_controls()
    def source_selected(self,index):
        if command_row(self.source,index):return
        if self._sync or index<0:return
        row=self.source.itemData(index)
        if row['path']==self.cif.get() and self.crystal is not None and self._source_state=='current':return
        self.controls['cif']=row['path'];self.source_id=row['id'];self._follow_job=None;self.folder=None;self.summary=None;self.crystal=None;self._result_crystal=None;self.binding=None;self.selected_hkl=None;self.selected_facet=None;self._morph_packet=None;self._surface=None;self._surface_mesh=None;self._surface_key=None;self._scene_signature=None;self._surface_signature=None;self.scene_worker.cancel();self.surface_worker.cancel();self.morph_preview.clear();self.surface_preview.clear();self.show_rugosity();self.inspect();self.refresh_catalog()
    def inspect(self):
        if not self.cif.get() or self.store is None:return
        store=self.store;source=self.cif.get();symmetry=self.settings_data['symmetry']
        self.reader.submit(lambda cancel:('source',store.identity,source,read_crystal(source,allow_p1=symmetry=='bravais_friedel'),context(store,source)))
    def data_ready(self,packet):
        if packet[0]=='imported':self.imported(packet);return
        kind,identity,source,*data=packet
        if self.store is None or identity!=self.store.identity or source!=self.cif.get():return
        if kind=='export':self.set_status('Экспорт завершён.');return
        if kind=='source':
            crystal,binding=data;self.crystal=crystal;self._result_crystal=crystal;self.binding=binding;self._source_state='current';self._source_reason='Источник и вариант структуры совпадают.'
        elif kind=='loaded':
            folder,summary,state,binding,crystal,validity,partial=data;self.folder=Path(folder);self.summary=summary;self._result_status=state;self.binding=binding;self._result_crystal=crystal;self.crystal=crystal;self._source_state,self._source_reason=validity;self.variant_id=str(folder);self.result_revision=str((Path(folder)/'summary.json').stat().st_mtime_ns) if (Path(folder)/'summary.json').exists() else str(time.time_ns());self._scene_signature=None;self._surface_signature=None
            actual=binding.get('source',str(Path(folder)/'source.cif')) if binding else str(Path(folder)/'source.cif')
            if actual!=self.cif.get():self.controls['cif']=actual;self.source_id=(binding or {}).get('geometry_id') or '';self.refresh_catalog()
            if not partial:
                self.restore_settings(summary.get('settings',{}));self.controls['display_model']=self._workspace_state.pop('display_model',None) or ('ae' if summary.get('attachment_energy') else 'bfdh');self._sync=True;self.model_choice.setCurrentText(self.display_model.get());self._sync=False;self._parameters_stale=False
        self.revision+=1;self.render();self.refresh_controls();self.changed.emit()
        watched=self.source_watch.files()
        if watched:self.source_watch.removePaths(watched)
        path=(self.binding or {}).get('source',self.cif.get())
        if path and Path(path).is_file():self.source_watch.addPath(path)
    def load(self,folder,*,partial=False,follow=False):
        if not follow:self._follow_job=None
        folder=Path(folder);store=self.store;source=self.cif.get();old_binding=copy.deepcopy(self.binding)
        def read(cancel):
            from fglab_core.project_geometry import calculation_links
            from fglab_core.crystal_analysis import signature
            summary,state,binding=read_result(folder);crystal=read_crystal(folder/'source.cif',allow_p1=summary.get('settings',{}).get('symmetry')=='bravais_friedel')
            if not binding:
                link=next((r for r in calculation_links(store,folder) if Path(r.get('path','')).suffix.lower()=='.cif' and r.get('id')),None)
                if link:binding={'source':link['path'],'geometry_id':link['id'],'source_sha256':link['sha256']}
                elif source and Path(source).is_file() and signature(read_crystal(source,allow_p1=summary.get('settings',{}).get('symmetry')=='bravais_friedel'))==summary.get('source_signature'):binding=context(store,source)
            return 'loaded',store.identity,source,str(folder),summary,state,binding,crystal,source_status(store,binding),partial
        self.reader.submit(read)
    def choose_history(self,index):
        if command_row(self.result_choice,index):return
        folder=self.result_choice.itemData(index)
        if folder:self.load(folder)
    def choose_result(self):
        folder=QFileDialog.getExistingDirectory(self,'Открыть результат')
        if folder:self.load(folder)
    def import_cif(self):
        if callable(getattr(self.source,'importer',None)):self.source.importer()
        else:self.import_cif_file()
    def import_cif_file(self):
        path=get_open_file_name(self,'Открыть CIF','','CIF (*.cif)')[0]
        if not path:return
        store=self.store;source=self.cif.get();symmetry=self.settings_data['symmetry']
        def read(cancel):
            read_crystal(path,allow_p1=symmetry=='bravais_friedel')
            return 'imported',store.identity,source,str(store.import_input(path))
        self.reader.submit(read)
    def imported(self,packet):
        if packet[0]!='imported':return
        _,identity,source,path=packet
        if self.store.identity!=identity or source!=self.cif.get():return
        self.controls['cif']=path;self.folder=None;self.summary=None;self.crystal=None;self._result_crystal=None;self.selected_hkl=None;self._scene_signature=None;self._surface_signature=None;self._morph_packet=None;self._surface=None;self._surface_mesh=None;self.scene_worker.cancel();self.surface_worker.cancel();self.morph_preview.clear();self.surface_preview.clear();self.show_rugosity();self.inspect();self.refresh_catalog();self.changed.emit()
    def restore_settings(self,settings):
        for key,value in settings.items():
            if key not in self.settings_data:continue
            if key=='ae_selected_offsets':value=json.dumps(value)
            elif key in ('include_hkl','exclude_hkl') and isinstance(value,list):value='; '.join(hkl_key(h) for h in value)
            elif key=='ae_counterpoise':value='да' if value else 'нет'
            self.settings_data[key]=value
        self._native_settings={k:v for k,v in settings.items() if k not in self.settings_data};self._sync=True;self.surface_view.setCurrentText(self.settings_data['view']);self.particle_choice.setCurrentText(self.settings_data['particle_mode']);self._sync=False
    def render(self):
        self.render_morphology()
        if self.view=='surface':self.show_rugosity()
        elif self.view=='comparison':self.draw_comparison()
        self.update_inspector();self.refresh_controls()
    def render_morphology(self):
        crystal=self._result_crystal;faces=self.active_morphology()['facets']
        if not faces or crystal is None:
            self._morph_packet=None;self.morph_preview.clear();self.fill_facets();return
        visual={k:self.controls[k] for k in ('show_atoms','show_edges','show_hkl','show_axes','overlay_bfdh','color_mode')};summary=self.summary;model=self.display_model.get();selected=self.selected_hkl;hovered=self._hovered;scope=copy.deepcopy(self.scope);sig=(self.result_revision,model,selected,canonical(visual),canonical(scope),hovered if model!='bfdh' else None)
        if sig==self._scene_signature:self.fill_facets();return
        self._scene_signature=sig;self.scene_worker.submit(lambda cancel:(sig,morphology_scene(crystal,summary,model,visual,selected,hovered,scope,cancel)))
    def scene_ready(self,packet):
        sig,data=packet
        if sig!=self._scene_signature:return
        self._morph_packet=data;self.morph_preview.frame_provider=lambda camera,document:morphology_frame(data,camera);fit=self.morph_preview.document is None or self.morph_preview.document.get('combined',(np.empty(0),))[0].size==0;self.morph_preview.bind_document(data['document'],fit);self.restore_camera('morphology');self.fill_facets()
        self.morph_preview.crystal_cell=data['cell']
    def oriented_face(self,key):
        if not self.summary:return None
        face=next((f for f in self.active_morphology()['facets'] if hkl_key(f['hkl'])==key),None)
        if face:return face
        if key in self.summary.get('rugosity',{}) and self._result_crystal is not None:
            from fglab_core.surfaces import miller_basis
            h=list(map(int,key.split()));_,normal,d=miller_basis(tuple(h),self._result_crystal.cell);return {'hkl':h,'normal_cartesian':normal.tolist(),'d_spacing_a':d,'surface_only':True}
        return None
    def face(self):return self.oriented_face(self.selected_hkl) if self.selected_hkl else None
    def select_face(self,key):
        if key and self.oriented_face(key) is None:return
        changed=key!=self.selected_hkl;self.selected_hkl=key;self.selected_facet=next((i for i,f in enumerate(self.active_morphology()['facets']) if hkl_key(f['hkl'])==key),None);self._hovered=None;self.contact_details=''
        if key:self.settings_data['hkl']=key
        if changed:self.selected_offset=0
        self.render();self.changed.emit()
    def fill_facets(self):
        headers=self.morphology_headers() if self.summary else ['hkl','d, Å','Площадь','Доля, %'];faces=list(self.active_morphology()['facets']);rug=(self.summary or {}).get('rugosity',{});rows=[self.morphology_row(f,rug.get(hkl_key(f['hkl']),{}).get('minimum')) for f in faces]
        for key,surface in rug.items():
            if key in [hkl_key(f['hkl']) for f in faces]:continue
            f=self.oriented_face(key);faces.append(f);rows.append([key,f"{f['d_spacing_a']:.4f}",'—','—','—','—','—'] if len(headers)==7 else [key,'Поверхность',f"{f['d_spacing_a']:.4f}",'—','—','—','—',f"{surface['minimum']:.4f}"])
        self._table_sync=True
        if tuple(headers)!=self.table_model.columns:
            self.table_model=SnapshotTable(headers,parent=self.table);self.table.setModel(self.table_model);self.table.selectionModel().selectionChanged.connect(self.table_pick)
        self.table_model.bind_snapshot([hkl_key(f['hkl']) for f in faces],rows);self.table.clearSelection()
        if self.selected_hkl in self.table_model.ids:self.table.selectionModel().select(self.table_model.index(self.table_model.ids.index(self.selected_hkl),0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self._table_sync=False
    def table_pick(self,*args):
        if self._table_sync:return
        rows=self.table.selectionModel().selectedRows();self.select_face(self.table_model.ids[rows[0].row()] if rows else None)
    def facet_at(self,point):
        if not self._morph_packet:return None
        from matplotlib.path import Path as PlotPath
        p=self._morph_packet;matches=[];direction=self.morph_preview.camera.rotation()[2]
        for i,face in enumerate(p['faces']):
            if np.dot(face['normal_cartesian'],direction)<=1e-9:continue
            pixels,depth=self.morph_preview.camera.project(p['polygons'][i],self.morph_preview.width(),self.morph_preview.height())
            if PlotPath(pixels).contains_point(point):matches.append((float(depth.mean()),i))
        return max(matches)[1] if matches else None
    def scene_pick(self,point):
        index=self.facet_at(point);key=hkl_key(self._morph_packet['faces'][index]['hkl']) if index is not None else None;self.select_face(None if key==self.selected_hkl else key)
    def scene_hover(self,point):
        index=self.facet_at(point)
        if index==self._hovered:return
        self._hovered=index
        if self.display_model.get()!='bfdh':self.render_morphology()
        if index is not None:
            face=self._morph_packet['faces'][index];self.set_status(f"Грань {face['hkl']} · d={face['d_spacing_a']:.4f} Å")
    def show_rugosity(self,*args):
        if not hasattr(self,'surface_face_choice') or self._sync:return
        surfaces=(self.summary or {}).get('rugosity',{});self.surface_face_choice.blockSignals(True);self.surface_face_choice.clear()
        for key in surfaces:self.surface_face_choice.addItem(key,key)
        self.surface_face_choice.setCurrentIndex(self.surface_face_choice.findData(self.selected_hkl));self.surface_face_choice.blockSignals(False);self._surface=surfaces.get(self.selected_hkl)
        if not self._surface or not self._surface.get('samples'):
            self.surface_worker.cancel();self.offset_choice.clear();self.surface_preview.clear();self._surface_signature=None;self._surface_mesh=None;self._surface_key=None;self._plot_context='surface';axis=self.plot();axis.set_axis_off();self.plot_canvas.draw_idle()
            from .crystal_studio import surface_available
            surface_available(self,False);return
        key=self.selected_hkl;self._surface_key=key;self.selected_offset=min(self.selected_terminations.get(key,self.selected_offset),len(self._surface['samples'])-1);self.offset_choice.clear()
        for row in self._surface['samples']:self.offset_choice.addItem(f"{row['offset']:.4f} · SAR {row['sar']:.4f}")
        self.offset_choice.setCurrentIndex(self.selected_offset);repeats=tuple(v.value() for v in self.surface_repeats);mode=self.settings_data['view'];signature=(str(self.folder),self.result_revision,key,self.selected_offset,repeats,mode)
        if signature==self._surface_signature:return
        from .crystal_studio import surface_available
        surface_available(self,False)
        self._surface_signature=signature;crystal=self._result_crystal;folder=self.folder;surface=copy.deepcopy(self._surface);index=self.selected_offset;self.surface_worker.submit(lambda cancel:(signature,surface_scene(crystal,folder,surface,key,index,repeats,mode,cancel)))
    def surface_ready(self,packet):
        sig,data=packet
        if sig!=self._surface_signature:return
        document,uv,zz,r=data;self._surface_mesh=document['mesh'][0];self.surface_preview.bind_document(document,True);self.restore_camera('surface');self._plot_context='surface';axis=self.plot()
        if self.settings_data['view']=='Карта высот':image=axis.pcolormesh(uv[...,0],uv[...,1],zz,shading='auto',cmap='viridis');self.figure.colorbar(image,ax=axis,label='Высота, Å');axis.set_aspect('equal');axis.set_xlabel('u, Å');axis.set_ylabel('v, Å')
        else:
            records=self._surface['samples'];offsets=[s['offset'] for s in records];sars=[s['sar'] for s in records];axis.plot(offsets,sars,'o-');minimum=int(np.argmin(sars));axis.scatter([offsets[minimum]],[sars[minimum]],color='green',label='Минимум',zorder=3);axis.scatter([r['offset']],[r['sar']],color='orange',label='Выбрано',zorder=4,s=60,edgecolors='white',linewidths=.8);axis.set_xlabel('Offset / d');axis.set_ylabel('Probe-based SAR');axis.legend()
        self.figure.tight_layout();self.plot_canvas.draw_idle();self.update_inspector()
        from .crystal_studio import surface_available
        surface_available(self,True)
    def select_offset(self,index):
        if not self._surface or not 0<=index<len(self._surface['samples']):return
        self.selected_offset=index;self.selected_terminations[self._surface_key]=index;self.show_rugosity();self.changed.emit()
    def plot_pick(self,event):
        if event.xdata is not None and self._surface and self.settings_data['view']!='Карта высот':self.select_offset(int(np.argmin([abs(r['offset']-event.xdata) for r in self._surface['samples']])))
    def align(self):
        face=self.face()
        if face:self.viewport.camera.look_along(face['normal_cartesian']);self.viewport.prepare()
    def restore_camera(self,key):
        state=self._workspace_state.get('cameras',{}).pop(key,None)
        if state:
            preview=self.viewport_for(key);camera=copy.deepcopy(state.get('camera',state));origin=np.asarray(state.get('origin_a',[0,0,0]),float)
            for name in ('center','pivot'):
                if name in camera:camera[name]=(np.asarray(camera[name])+origin).tolist()
            preview.camera.restore(camera);preview.prepare()
    def viewport_for(self,key):return self.surface_preview if key=='surface' else self.morph_preview
    def open_operation(self,kind):
        if not self.cif.get() or not Path(self.cif.get()).is_file():self.failure(ValueError('Выберите CIF проекта.'));return
        if self.summary and self._source_state!='current':self.failure(ValueError(self._source_reason+' Выберите актуальную структуру проекта.'));return
        from .crystal_dialog import CrystalOperationDialog
        window=CrystalOperationDialog(self,kind);self.dialogs.append(window)
        if hasattr(self,'_studio_palette'):window.set_theme(self._studio_palette)
        window.show();return window
    def launch_operation(self,operation,dialog):
        if operation['source']!=self.cif.get():raise ValueError('Выбрана другая структура. Повторите запуск.')
        if operation.get('reuse_result'):self._workspace_state['display_model']='ae' if operation['kind']=='ae' else 'bfdh';self.load(operation['reuse_result']);dialog.accept();return
        settings=copy.deepcopy(operation['settings']);data={'cif':operation['source'],'settings':settings,'crystal_context':operation['context']}
        if operation.get('facets') is not None:data['facets']=operation['facets']
        if operation.get('source_folder'):data['source_folder']=operation['source_folder']
        self.restore_settings(settings);self._parameters_stale=bool(self.summary and not same_settings(self.summary.get('settings',{}),settings,operation['kind']));self.binding=operation['context'];self._source_state='current';self._source_reason='Источник и вариант структуры совпадают.';record={'id':uuid.uuid4().hex,'operation':operation['title'],'kind':operation['kind'],'state':'queued','message':'Подготовка запуска','submitted':time.time(),'context':operation['context'],'executor':operation['executor']};self.task_records.append(record)
        if operation['executor']=='client':
            identity=self.store.identity
            def finished(folder):
                record.update(state='completed',message='Результат сохранён',folder=str(folder))
                if self.store.identity!=identity:return
                if self._follow_job==record['id']:self.load(folder,follow=True)
                self.refresh_catalog();self.changed.emit()
            def failed(error):record.update(state='failed',message=str(error));self.changed.emit()
            def cancelled():record.update(state='cancelled',message='Локальная задача отменена');self.changed.emit()
            try:ident=self.client.submit('crystal-analysis',operation['local_operation'],data,finished,on_error=failed,on_cancelled=cancelled)
            except Exception:
                self.task_records.remove(record);raise
            record.update(id=ident,state='running');self._follow_job=ident;dialog.accept()
        else:
            if self.server.submission_pending:raise ValueError('Дождитесь передачи предыдущего расчёта.')
            self._submit_dialog=dialog;self._submitted_record=record;self._submitted_data=data;dialog.busy=True;dialog.launch_button.setEnabled(False);self.server.submit_data('crystal-analysis',data,self.store,self.project_document(),operation['title'])
        self.changed.emit();self.update_inspector()
    def submitted(self,job):
        record=self._submitted_record;record.update(id=job['id'],state=job['state'],message='Передано FGLab-Server',job=copy.deepcopy(job));self._follow_job=job['id']
        if self._submit_dialog:self._submit_dialog.accept()
        self._submit_dialog=None;self.changed.emit();self.poll()
    def duplicate(self,rows):self.server.confirm_duplicate(QMessageBox.question(self,'Похожий расчёт','В очереди уже есть похожий расчёт. Запустить ещё один?')==QMessageBox.StandardButton.Yes)
    def submit_failed(self,error):
        if hasattr(self,'_submitted_record'):self._submitted_record.update(state='failed',message=str(error))
        if self._submit_dialog:self._submit_dialog.failure(error)
        self._submit_dialog=None;self.failure(error);self.changed.emit()
    def poll(self,force=False):
        if self.store is None or not self.watch.idle():return
        if not self.server.known and not force:return
        store=self.store;identity=store.identity;binding=copy.deepcopy(self.binding);jobs=copy.deepcopy(self.server.known);seen=dict(self._seen)
        for row in self.task_records:
            job=jobs.get(row['id'])
            if job:row.update(state=job['state'],job=job,message=job.get('error') or job.get('resource_wait') or row.get('message',''))
        def read(cancel):
            updates=[]
            for ident,job in jobs.items():
                folders=[Path(p) for p in job.get('result_paths',[])]
                marker=job.get('markers',{}).get('CRYSTAL_ANALYSIS_DONE')
                if marker:folders.append(Path(marker))
                root=Path(job.get('stage') or Path(job['base'])/'project')/'results'
                if root.is_dir():folders.extend(p for p in root.iterdir() if p.is_dir())
                for folder in dict.fromkeys(folders):
                    file=folder/('summary.json' if (folder/'summary.json').is_file() else 'summary.partial.json')
                    try:
                        stamp=(file.stat().st_mtime_ns,(folder/'STATUS.txt').stat().st_mtime_ns if (folder/'STATUS.txt').exists() else None)
                        if seen.get(str(file))==stamp:continue
                        summary,state,_=read_result(folder);updates.append((ident,str(file),stamp,str(folder),state))
                    except (OSError,ValueError):continue
            return identity,binding,source_status(store,binding) if binding else None,updates
        self.watch.submit(read)
    def watch_ready(self,packet):
        identity,binding,validity,updates=packet
        if self.store is None or identity!=self.store.identity:return
        if binding==self.binding and validity and validity!=(self._source_state,self._source_reason):self._source_state,self._source_reason=validity;self.update_inspector();self.refresh_controls()
        for ident,file,stamp,folder,state in updates:
            self._seen[file]=stamp
            if ident==self._follow_job:self.load(folder,partial=state not in ('COMPLETE','COMPLETED'),follow=True)
        if updates:self.changed.emit();self.refresh_catalog()
    def cancel_local(self):
        self.client.cancel('crystal-analysis')
        for row in self.task_records:
            if row['executor']=='client' and row['state'] in ('queued','running'):row.update(state='cancelled',message='Локальная задача отменена')
        self.changed.emit()
    def viewport_menu(self,position):
        from .illustration import open_scene
        menu=QMenu(self);menu.addAction('Импортировать',lambda:open_scene(self.morph_preview));menu.addAction('Центрировать',self.morph_preview.fit_scene);menu.addAction('Отрисовка',self.display_settings);menu.addAction('Сохранить в PNG',self.export_view);self._viewport_menu=menu;menu.popup(self.morph_preview.mapToGlobal(position))
    def display_settings(self):
        if self._result_crystal is None:return
        from .crystal_display_dialog import CrystalDisplayDialog
        window=CrystalDisplayDialog(self);self.dialogs.append(window);window.show()
    def export_menu(self):
        menu=QMenu(self)
        for title,call in [('Численные данные',self.export_data),('Текущий 3D · PNG',self.export_view),('График · PNG/SVG',self.export_plot),('Геометрия сцены · OBJ',self.export_obj)]:menu.addAction(title,call)
        self._export_menu=menu;menu.popup(self.export_button.mapToGlobal(self.export_button.rect().bottomLeft()))
    def export_data(self):
        if not self.folder:return
        directory=QFileDialog.getExistingDirectory(self,'Каталог экспорта')
        if not directory:return
        folder=self.folder;identity=self.store.identity;source=self.cif.get();details=self.crystal_details.toPlainText()+'\n\n'+self.face_details.toPlainText()
        def write(cancel):
            import shutil
            target=Path(directory)/folder.name;target.mkdir(exist_ok=True)
            if target.resolve()==folder.resolve():raise ValueError('Выберите каталог вне исходного результата.')
            for p in folder.iterdir():
                if cancel.is_set():raise InterruptedError('Экспорт отменён.')
                if p.is_file() and p.suffix in {'.json','.csv','.npz','.cif'}:shutil.copy2(p,target/p.name)
            for p in folder.glob('facet_*'):
                if p.is_dir():shutil.copytree(p,target/p.name,dirs_exist_ok=True)
            (target/'analysis.txt').write_text(details,encoding='utf8');return 'export',identity,source,str(target)
        self.reader.submit(write)
    def export_obj(self):
        mesh=self._surface_mesh if self.view=='surface' else self._morph_packet['triangles'] if self._morph_packet else None
        if mesh is None:return
        path=QFileDialog.getSaveFileName(self,'Геометрия сцены','crystal.obj','Wavefront OBJ (*.obj)')[0]
        if path:
            with open(path,'w',encoding='utf8') as file:
                file.write('# FGLab: morphology arbitrary scale / rugosity angstrom\n')
                for p in mesh.reshape(-1,3):file.write('v '+' '.join(map(str,p))+'\n')
                for i in range(len(mesh)):file.write(f'f {3*i+1} {3*i+2} {3*i+3}\n')
    def export_plot(self):
        key='surface' if self.view=='surface' else 'comparison'
        if key not in self._plots:return
        path=QFileDialog.getSaveFileName(self,'Экспорт графика','crystal.png','PNG (*.png);;SVG (*.svg)')[0]
        if path:self._plots[key][0].savefig(path,dpi=200,bbox_inches='tight')
    def export_view(self):
        if self.viewport.document is None:return
        path=QFileDialog.getSaveFileName(self,'Сохранить в PNG','crystal.png','PNG (*.png)')[0]
        if not path:return
        self.viewport.exporter.start(path)
    def document(self):
        state=copy.deepcopy(self._workspace_state);state.update(page=self.view,display_model=self.display_model.get(),cameras={key:{'hide_hydrogens':False,'camera':self.viewport_for(key).camera.snapshot(),'origin_a':[0,0,0],'selected':[]} for key in ('morphology','surface')},sidebar_width=self.split.sizes()[0],surface_split=self.surface_split.sizes())
        return copy.deepcopy({'cif':self.cif.get(),'settings':self.settings_data,'native_settings':self._native_settings,'workspace':state,'binding':self.binding,'selected_hkl':self.selected_hkl,'selected_facet':self.selected_facet,'selected_offset':self.selected_offset,'selected_terminations':self.selected_terminations,'tasks':self.task_records,'visual':{k:self.controls[k] for k in ('overlay_bfdh','show_atoms','show_edges','show_hkl','show_axes')},'folder':str(self.folder) if self.folder else None,'color_mode':self.color_mode.get()})
    def restore(self,data,store):
        self.suspend_project();self.store=store;data=copy.deepcopy(data or {});self.settings_data.clear();self.settings_data.update(DEFAULTS);self.settings_data.update(data.get('settings',{}));self._native_settings=data.get('native_settings',{});self._workspace_state=data.get('workspace',{});self.controls['cif']=data.get('cif','');self.controls['display_model']=self._workspace_state.get('display_model','bfdh');self.controls.update(data.get('visual',{}));self.controls['color_mode']=data.get('color_mode','Авто');self.binding=data.get('binding');self.selected_hkl=data.get('selected_hkl');self.selected_facet=data.get('selected_facet');self.selected_offset=int(data.get('selected_offset',0));self.selected_terminations=data.get('selected_terminations',{});self.task_records=data.get('tasks',[]);self.folder=Path(data['folder']) if data.get('folder') else None;self.summary=None;self.crystal=None;self._result_crystal=None;self._scene_signature=None;self._surface_signature=None;self._morph_packet=None;self._follow_job=None;self._seen={};self._sync=True;self.model_choice.setCurrentText(self.display_model.get());self.colors.setCurrentText(self.color_mode.get());self.particle_choice.setCurrentText(self.settings_data['particle_mode'])
        for key in ('overlay_bfdh','show_atoms','show_edges','show_hkl','show_axes'):getattr(self,key+'_widget').setChecked(self.controls[key])
        self._sync=False;self.server.known={r['id']:r['job'] for r in self.task_records if r.get('executor')=='server' and r.get('job')}
        for row in self.task_records:
            if row['executor']=='client' and row['state'] in ('running','queued'):row.update(state='cancelled',message='Локальная задача была прервана закрытием клиента')
        self.view=self._workspace_state.get('page','morphology');self.content.setCurrentWidget(self.pages.get(self.view,self.pages['morphology']));self.split.setSizes([174,1006]);self.surface_split.setSizes(self._workspace_state.get('surface_split',[520,480]));self.render()
        if not (getattr(self,'startup_owner',None) and self.startup_owner.defer_startup_data('crystal.resume',lambda:self.resume_project(restore_only=True))):self.resume_project()
    def suspend_project(self):
        self.poll_timer.stop();self.server.timer.stop();self.server.poller.cancel();self.client.cancel()
        watched=self.source_watch.files()
        if watched:self.source_watch.removePaths(watched)
        for worker in self.workers:worker.switch_project()
        for window in self.dialogs:window.shutdown()
        for window in self.info_windows.values():window.hide()
    def resume_project(self, *, restore_only=False):
        self.poll_timer.start();self.server.timer.start();self.refresh_catalog(restore_only=restore_only)
    def busy(self):return self.server.submission_pending or any(getattr(d,'pending',None) is not None for d in self.dialogs)
    def idle(self):return all(w.idle() for w in self.workers) and self.client.idle() and self.server.idle() and self.morph_preview.idle() and self.surface_preview.idle() and all(d.idle() for d in self.dialogs)
    def shutdown(self):
        self.poll_timer.stop();self.server.close();self.client.shutdown()
        for worker in self.workers:worker.close()
        for window in self.dialogs:window.shutdown()
        for window in self.info_windows.values():window.close()
        for preview in (self.morph_preview,self.surface_preview):preview.worker.close();preview.release_renderer()
