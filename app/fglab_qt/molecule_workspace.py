from .geometry_imports import GeometryCombo,command_row
"""Retained geometry-owned molecule host using the original server workflow.

Result tools open separate windows; missing ports remain explicit in the parity
ledger. No quantum child process is owned by this client workspace.
"""
import copy
from pathlib import Path
from PySide6.QtCore import Signal, QUrl, Qt
from PySide6.QtGui import QDesktopServices, QPainter, QColor
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QStackedWidget, QTableView, QPlainTextEdit, QProgressBar, QFileDialog, QDialog, QCheckBox, QScrollArea
from fglab_qt.message_boxes import MessageBox as QMessageBox
from matplotlib.figure import Figure
from fglab_core.project_store import ProjectStore
from .workers import LatestWorker
from .scene_viewport import SceneViewport
from .molecule_dialog import MoleculeDialog
from .molecule_data import persist_calculation, read_result, read_source_snapshot
from .server_jobs import ServerJobs
from .plots import ScientificCanvas
from .table import SnapshotTable

RAIL = [('charges','Заряды / диполь'),('optimization','Оптимизация'),('pes','Скан PES'),
        ('fields','Изоповерхности'),('ir','ИК-спектр'),('uv','УФ-спектр'),
        ('nmr','ЯМР-спектр'),('epr','ЭПР'),('numeric','Прочие свойства')]


class ResultButton(QPushButton):
    def nextCheckState(self):pass  # The open window owns this indicator.
    def paintEvent(self, event):
        super().paintEvent(event)
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(self.availability_color))
        painter.drawEllipse(10,(self.height()-8)//2,8,8)


class MoleculeWorkspace(QWidget):
    changed = Signal()
    resultsReady = Signal()
    framePrepared = Signal()
    statusChanged = Signal(str)

    def __init__(self, parent=None, preferences=None, store=None):
        super().__init__(parent)
        self.preferences=dict(preferences or {})
        self.store = store or ProjectStore()
        self.revision = 0
        self.result_revision = ''
        self.source_id = ''
        self.variant_id = ''
        self.snapshot = None
        self.result = None
        self.records = []
        self.analysis_windows={};self._spectrum_dialogs={};self._spectrum_results={}
        self._analysis_pending=None
        self._sources = {}
        from .molecule_data import SourceCatalog
        self.source_catalog=SourceCatalog()
        self._sync = False
        self._auto_folder = None
        self._restore_source_id = None
        self._variant_key = 'input'
        self.derivative_rows = []
        self._preparing_job = False
        self.worker = LatestWorker(self)
        self.worker.ready.connect(self.received)
        self.worker.failed.connect(self.failure)
        self.writer = LatestWorker(self)
        self.writer.ready.connect(self.launch)
        self.writer.failed.connect(self.write_failed)
        self.job = ServerJobs(self)
        self.job.submitted.connect(self.submitted)
        self.job.similar.connect(self.similar_jobs)
        self.job.failed.connect(self.write_failed)
        self.job.finished.connect(self.server_finished)
        self.job.delivered.connect(lambda job:self.refresh() if job.get('project_id')==self.store.identity else None)
        self.dialog = MoleculeDialog(self)
        self.dialog.runRequested.connect(self.start_plan)
        root = QVBoxLayout(self)
        root.setContentsMargins(16,13,16,14);root.setSpacing(10)
        self.new=self.button('Новый расчёт','Открыть мастер расчётов для выбранной геометрии.',self.open_calculation)
        self.new.setProperty('transferRole','primary')
        self.import_button=self.button('Загрузить результат','Импорт текстового вывода ORCA',lambda:self.import_result())
        self.import_button.setProperty('transferRole','normal')
        self.properties_button=self.button('Список свойств','Открыть доступные свойства и расчёты проекта.',self.show_properties)
        self.properties_button.setProperty('transferRole','normal')
        self.source=GeometryCombo();self.derived=QComboBox();self.derived.setEnabled(False)
        self.source.setToolTip('Стартовая геометрия проекта.');self.derived.setToolTip('Производная геометрия и её свойства.')
        from .studio_components import MoleculeHeader
        self.top=MoleculeHeader(self)
        root.addWidget(self.top)
        self.source.currentIndexChanged.connect(self.source_changed)
        self.derived.currentIndexChanged.connect(self.derived_changed)
        self.card=QWidget();self.card.setObjectName('moleculeCard');body=QHBoxLayout(self.card)
        body.setContentsMargins(1,1,1,1);body.setSpacing(0)
        self.rail_host = QWidget(); self.rail_host.setFixedWidth(220)
        rail_outer=QVBoxLayout(self.rail_host);rail_outer.setContentsMargins(0,0,1,0);rail_outer.setSpacing(0)
        self.rail_caption=QLabel('РЕЗУЛЬТАТЫ');self.rail_caption.setFixedHeight(32)
        rail_outer.addWidget(self.rail_caption)
        scroll=QScrollArea();self.rail_scroll=scroll;scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rail=QWidget();self.rail_content=rail;rail_layout=QVBoxLayout(rail);rail_layout.setContentsMargins(10,10,10,10);rail_layout.setSpacing(5)
        scroll.setWidget(rail);rail_outer.addWidget(scroll)
        self.rail = {}
        for key, title in RAIL:
            b = ResultButton(title); b.setCheckable(True);b.setFixedHeight(38);b.availability_color='#BF616A'
            b.setToolTip('Доступность определяется содержимым выбранного результата.')
            b.clicked.connect(lambda checked=False,k=key:self.select_analysis(k))
            rail_layout.addWidget(b); self.rail[key]=b
        rail_layout.addStretch(); body.addWidget(self.rail_host)
        self.content = QStackedWidget()
        self.viewport = SceneViewport(preferences=preferences)
        from PySide6.QtGui import QAction
        self.export_xyz_action=QAction('Сохранить координаты в XYZ…',self);self.export_xyz_action.triggered.connect(self.export_geometry)
        self.viewport.addAction(self.export_xyz_action)
        self.viewport.mode = 'orbit'; self.viewport.numbering = False
        self.viewport.framePrepared.connect(self.viewport_ready)
        self.viewport.failed.connect(self.failure)
        self.content.addWidget(self.viewport)
        from .atom_table import ClearableTable
        self.table = ClearableTable(); self.model = SnapshotTable(('Параметр','Значение'),self.table); self.table.setModel(self.model)
        self.table.horizontalHeader().setStretchLastSection(True); self.table.setColumnWidth(0,330)
        self.table.setToolTip('Сохранённые наблюдаемые и параметры выбранного расчёта.')
        self.content.addWidget(self.table)
        from .spectrum import SpectrumPanel
        self.spectrum=SpectrumPanel(group_bounds=True)
        self.figure=self.spectrum.figure;self.axis=self.spectrum.axis;self.line=self.spectrum.line;self.plot=self.spectrum.plot
        self.spectrum.changed.connect(self.spectrum_changed);self.spectrum.failed.connect(self.failure)
        self.content.addWidget(self.spectrum)
        from .uv_spectrum import UVSpectrumPanel
        self.uv_spectrum=UVSpectrumPanel();self.content.addWidget(self.uv_spectrum)
        self.uv_spectrum.changed.connect(self.spectrum_changed);self.uv_spectrum.failed.connect(self.failure)
        self.ir_vibrations=None
        self.spectrum.modeChanged.connect(self.select_ir_mode)
        body.addWidget(self.content,1); root.addWidget(self.card,1)
        self.status=QLabel('',self);self.status.hide()
        from .molecule_inventory import InventoryDialog
        self.properties_dialog=InventoryDialog(self)
        self.capability_table=self.properties_dialog.table;self.capability_model=self.properties_dialog.model
        self._availability()

    @staticmethod
    def button(text, tooltip, action):
        b = QPushButton(text); b.setToolTip(tooltip); b.clicked.connect(action); return b

    def set_theme(self, palette):
        from .theme_binding import style,style_roles
        self._palette = palette
        style(self.card,f"QWidget#moleculeCard {{background:{palette['toolbar']};border:1px solid {palette['editorBorder']};border-radius:7px;}}")
        style(self.rail_scroll,f"QScrollArea {{border:0;background:{palette['toolbar']};}} QScrollArea>QWidget>QWidget {{background:{palette['toolbar']};}}")
        self.rail_content.setObjectName('moleculeRail');style(self.rail_content,f"QWidget#moleculeRail {{background:{palette['toolbar']};}}")
        self.rail_host.setObjectName('moleculeRail')
        style(self.rail_host,f"QWidget#moleculeRail {{background:{palette['toolbar']};}}")
        style(self.rail_caption,f"font-size:10px;letter-spacing:1.2px;padding-left:12px;color:{palette['moleculeCaption']};border-bottom:1px solid {palette['moleculeRule']};")
        for caption in self.top.captions:style(caption,f"font-size:10px;letter-spacing:.8px;color:{palette['moleculeLabel']};")
        for combo in (self.source,self.derived):style(combo,f"QComboBox {{background:{palette['transfer']};color:{palette['transferInk']};border-color:{palette['transferBorder']};padding:0px 7px;font-size:13px;}} QComboBox QAbstractItemView {{background:{palette['panel']};color:{palette['ink']};selection-background-color:{palette['selected']};selection-color:{palette['ink']};}}")
        self._availability()
        style_roles(self,palette)

    def set_status(self, text):
        self.status.setText(text);self.statusChanged.emit(text.replace('\n',' · '))

    def bind_editor(self, snapshot):
        if self.busy():
            self.set_status('Дождитесь завершения текущего задания перед заменой геометрии.')
            return False
        from geometry_editor.model import Molecule
        self.worker.cancel()
        self.dialog.reject()
        self.snapshot = copy.deepcopy(snapshot)
        m = Molecule.from_data(snapshot)
        self.source_id = 'editor'
        self._sources['editor'] = {'name':m.name+' · редактор', 'snapshot':copy.deepcopy(snapshot)}
        self._sync = True
        self.source.clear()
        for key, value in self._sources.items(): self.source.addItem(value['name'],key)
        self.source.setCurrentIndex(self.source.findData('editor'))
        self._sync = False
        self.clear_result()
        self.viewport.bind(m,fit=True)
        self.refresh_derived()
        self.set_status(m.name)
        return True

    def bind_project_geometry(self,snapshot,link,index=0):
        if not self.bind_editor(snapshot):return False
        self._sources.pop('editor',None);key=link['id'] if index==0 else link['id']+'#molecule='+str(index);self._sources[key]={'name':snapshot['name'],'path':link['path'],'snapshot':copy.deepcopy(snapshot),'geometry_id':link['id'],'molecule_index':index}
        self.source_id=key;self._sync=True;self.source.clear()
        for key,value in self._sources.items():self.source.addItem(value['name'],key)
        self.source.setCurrentIndex(self.source.findData(self.source_id));self._sync=False;self.refresh();return True

    def clear_result(self):
        if self.source_id not in self._sources:self.reset_derived()
        self._analysis_pending=None
        if getattr(self,"native_analysis",None):self.native_analysis.reset()
        self.viewport.scene_picker=False
        for window in (*self.analysis_windows.values(),*self._spectrum_dialogs.values()):window.close()
        self._spectrum_results.clear()
        self.viewport.atom_colors=None;self.viewport.extra_world_labels=[];self.viewport.dipole=None
        self.result = None
        self.result_revision = self.variant_id = ''
        self.content.setCurrentWidget(self.viewport)
        self.model.bind_snapshot((),())
        self.spectrum.clear();self.uv_spectrum.clear()
        if self.ir_vibrations:self.ir_vibrations.clear()
        self.viewport.selected=[]; self.viewport.cancel_gesture()
        if self.snapshot:
            from geometry_editor.model import Molecule
            self.viewport.bind(Molecule.from_data(self.snapshot))
        self.revision += 1; self._availability(); self.changed.emit()

    def source_changed(self, index):
        if command_row(self.source,index):return
        if self._sync or index < 0: return
        source_id = self.source.itemData(index)
        self.worker.cancel()
        self.dialog.reject()
        self.source_id = source_id
        self.reset_derived()
        self.clear_result()
        self.snapshot = None
        self.new.setEnabled(False)
        source = self._sources[source_id]
        if source.get('snapshot'):
            self.apply_source(copy.deepcopy(source['snapshot']))
        else:
            root, identity, path = self.store.root,self.store.identity,source['path']
            def read(cancel):
                return ('source',identity,source_id,read_source_snapshot(path))
            self.worker.submit(read)

    def apply_source(self, snapshot):
        from geometry_editor.model import Molecule
        self.snapshot = snapshot
        self.viewport.bind(Molecule.from_data(snapshot),fit=True)
        self.new.setEnabled(not self.busy())
        self.refresh_derived()

    def source_geometry_id(self):return self._sources.get(self.source_id,{}).get('geometry_id',self.source_id)
    def geometry_records(self):
        from fglab_core.molecule_context import geometry_key
        source=self._sources.get(self.source_id,{});ident=self.source_geometry_id()
        key=None
        distinguish=Path(source.get('path','')).suffix.lower()=='.cif' or source.get('molecule_index',0)
        if self.snapshot and distinguish:
            from geometry_editor.model import Molecule
            m=Molecule.from_data(self.snapshot);key=geometry_key(m.elements,m.xyz)
        rows=[r for r in self.records if ident in r.get('geometry_context',{}).get('geometry_ids',[]) or any(l['id']==ident for l in r.get('geometry_links',[]))]
        if distinguish:rows=[r for r in rows if not r.get('geometry_context',{}).get('input_geometry_key') or r['geometry_context']['input_geometry_key']==key]
        return rows

    def active_records(self,rows=None):
        from fglab_core.molecule_variants import matches
        return [r for r in (self.geometry_records() if rows is None else rows) if matches(r,self._variant_key)]

    def reset_derived(self):
        from PySide6.QtCore import QSignalBlocker
        with QSignalBlocker(self.derived):self.derived.clear()
        self.derived.setEnabled(False)
        self.derivative_rows=[];self._variant_key='input'

    def refresh_derived(self, select=None, *, notify=True):
        if self.source_id not in self._sources or not any(key!='editor' for key in self._sources):
            self.reset_derived();return
        self.derived.setEnabled(True)
        from fglab_core.molecule_variants import choices
        from fglab_core.molecule_context import metadata
        old=self._variant_key;previous={r['id'] for r in self.derivative_rows}
        rows=choices(self.geometry_records(),self.store.root);ids={r['id'] for r in rows}
        selected_record=next((r for r in self.records if r['folder']==select),None)
        selected_key=select if select in ids else (selected_record or {}).get('geometry_context',{}).get('variant_id')
        added=[r['id'] for r in rows if r['id']!='input' and r['id'] not in previous]
        target=selected_key if selected_key in ids else added[-1] if added else old if old in ids else rows[-1]['id']
        self.derivative_rows=rows;self._sync=True;self.derived.clear()
        for row in rows:
            if row['id']=='input':caption='Неоптимизированная геометрия'
            else:
                data=row['record'].get('_metadata') or metadata(row['record']['folder']);settings=data.get('settings',{})
                method=settings.get('functional','');basis=settings.get('basis','');medium=settings.get('solvent','gas')
                from fglab_core.molecule_catalog import normalized
                imported=row['record'].get('geometry_context',{}).get('category')=='imported'
                caption=('Импорт ORCA · ' if imported else 'Оптимизированная · ')+method+(' / '+basis if basis and normalized(method)!='r2scan3c' else '')
                if medium!='gas':caption+=' · '+medium
                state=row['record'].get('geometry_context',{}).get('electronic_state','S0')
                if state!='S0':caption+=' · '+state
            self.derived.addItem(caption,row['id'])
        self.derived.setCurrentIndex(max(0,self.derived.findData(target)));self._sync=False
        if not notify:self._variant_key=target
        if notify and (target!=old or select):self.derived_changed(self.derived.currentIndex())

    def derived_changed(self, index):
        if self._sync:return
        key=self.derived.itemData(index) if index>=0 else 'input'
        self.worker.cancel();self.clear_result();self._variant_key=key or 'input'
        row=next((r for r in self.derivative_rows if r['id']==self._variant_key),None)
        folder=row['record']['folder'] if row and row['record'] else None
        if not folder:
            if self.snapshot:
                from geometry_editor.model import Molecule
                self.viewport.bind(Molecule.from_data(self.snapshot),fit=True)
            self._availability();return
        identity,source=self.store.identity,self.source_id;original=copy.deepcopy(self.snapshot)
        self.variant_id=folder;self.set_status('Чтение результата…')
        self.worker.submit(lambda cancel:('result',identity,source,folder,read_result(folder,original)))

    def refresh(self, *args):
        store=self.store
        def read(cancel):
            from fglab_core.molecule_context import metadata
            from fglab_core.result_capabilities import capabilities
            records=[r for r in store.calculations() if r['kind']=='molecule']
            for row in records:
                data=metadata(row['folder']);row['_metadata']=data;row['_capabilities']=capabilities(data,row['folder'])
            return ('catalog',store.identity,self.source_catalog.catalog(store.geometries()),records)
        self.worker.submit(read)

    def received(self, value):
        if value[1] != self.store.identity: return
        if value[0]=='owned':
            if value[2] != self.source_id or value[3] != self.variant_id: return
            self.snapshot=value[4]
            # A job directory identifies a result, never a geometry variant.
            self.refresh_derived(self._variant_key,notify=False)
            self.received(('result',value[1],value[2],value[3],value[5]))
        elif value[0]=='import':
            self._sources[value[3]]={'name':value[4]['name']+' · из результата','snapshot':value[4]}
            self._auto_folder=value[2]; self.refresh()
        elif value[0]=='export':self.set_status('Координаты сохранены: '+value[2])
        elif value[0]=='result':
            if value[2] != self.source_id or value[3] != self.variant_id: return
            self.result=value[4]; self.result_revision=str(value[4].get('revision',value[3]))
            self.viewport.bind(self.result['molecule'],fit=True)
            rows=self.result['rows']; self.model.bind_snapshot(tuple(range(len(rows))),rows)
            for key in ('ir','uv'):
                dialog=self._spectrum_dialogs.get(key)
                if dialog is None or not dialog.isVisible():self.bind_spectrum(key,self.result)
            self.revision+=1; self._availability(); self.changed.emit()
            self.set_status(self.result['molecule'].name)
            self.content.setCurrentWidget(self.viewport)
            self.resultsReady.emit()
            if self._analysis_pending:
                pending,self._analysis_pending=self._analysis_pending,None;self.show_analysis(pending[0],self.result,pending[1])
        elif value[0]=='source':
            if value[2]==self.source_id: self.apply_source(value[3])
        elif value[0]=='catalog':
            selected=self.source_id
            old_folder=self.derived.currentData()
            self._sources={key:row for key,row in self._sources.items() if not row.get('path')}
            for row in value[2]:self._sources[row['key']]=row
            self.records=value[3]
            restored,self._restore_source_id=self._restore_source_id,None
            if restored in self._sources:
                selected=restored
                if restored!='editor':self._sources.pop('editor',None)
            if self.properties_dialog.isVisible():self.properties_dialog.populate()
            target=self._auto_folder
            if target:
                record=next((r for r in self.records if r['folder']==target),None)
                if record:
                    ids=set(record.get('geometry_context',{}).get('geometry_ids',[]))|{r['id'] for r in record.get('geometry_links',[])}
                    candidates=[key for key,r in self._sources.items() if r.get('geometry_id',key) in ids]
                    wanted=record.get('geometry_context',{}).get('input_geometry_key')
                    from fglab_core.molecule_context import geometry_key
                    from geometry_editor.model import Molecule
                    selected=next((key for key in candidates if self._sources[key].get('snapshot') and geometry_key(Molecule.from_data(self._sources[key]['snapshot']).elements,Molecule.from_data(self._sources[key]['snapshot']).xyz)==wanted),candidates[0] if candidates else selected)
            imported=getattr(self,'_imported_source_path',None)
            if imported:selected=next((key for key,row in self._sources.items() if str(row.get('path'))==imported),selected);self._imported_source_path=None
            self._sync=True; self.source.clear()
            for key,row in self._sources.items(): self.source.addItem(row['name'],key)
            self.source.setCurrentIndex(self.source.findData(selected)); self._sync=False
            if selected not in self._sources and self.snapshot and not target:
                self.snapshot=None;self.source_id=None;self.clear_result()
                from geometry_editor.model import Molecule
                self.viewport.bind(Molecule())
            self.source_id=selected if selected in self._sources else None
            self._auto_folder=None
            if imported and selected in self._sources:
                self.source_changed(self.source.currentIndex());return
            # Loading the source and the result is one operation, so a result
            # never binds to another geometry's stale snapshot.
            if target:
                self.open_owned_result(target,selected)
            else: self.refresh_derived()

    def open_owned_result(self, folder, source_id):
        self.source_id=source_id
        record=next((r for r in self.records if r['folder']==folder),{})
        self._variant_key=record.get('geometry_context',{}).get('variant_id') or 'input'
        self.refresh_derived(self._variant_key,notify=False)
        source=self._sources.get(source_id,{})
        identity=self.store.identity
        self.variant_id=folder
        snapshot=copy.deepcopy(source.get('snapshot'))
        path=source.get('path')
        def read(cancel):
            original=snapshot or (read_source_snapshot(path) if path else None)
            return ('owned',identity,source_id,folder,original,read_result(folder,original))
        self.worker.submit(read)

    def import_result(self,filename=None):
        if self.busy():return
        from .file_dialogs import get_open_file_name
        path=filename or get_open_file_name(self,'Загрузить результат ORCA','','Вывод ORCA (*.out *.log *.txt);;Все файлы (*)')[0]
        if not path:return
        store=self.store
        def read(cancel):
            from fglab_core.orca_text_import import publish_output
            owned,geometry_id,snapshot=publish_output(path,store,cancel)
            return ('import',store.identity,owned,geometry_id,snapshot)
        self.set_status('Чтение вывода ORCA…')
        self.worker.submit(read)

    def open_calculation(self):
        if not self.snapshot or self.busy(): return
        snapshot = self.result['molecule'].data() if self.result else self.snapshot
        reference = copy.deepcopy(next((r.get('geometry_context') for r in self.records if self.result and r['folder']==self.result['folder']),None))
        if reference is None and self.source_id != 'editor':
            reference={'category':'input','geometry_ids':[self.source_geometry_id()],'variant_id':None}
            from fglab_core.molecule_context import geometry_key
            m=self.viewport.molecule;reference['input_geometry_key']=geometry_key(m.elements,m.xyz)
        self.dialog.bind(snapshot,self.store.root,resources={k:getattr(self,'preferences',{}).get(k,2 if k=='cores' else 512) for k in ('cores','memory_per_core_mb')},reference=reference,preserve_state=self.result is not None)
        if self.result and (self.result['summary'].get('optimized') or (reference or {}).get('category')=='optimized'):
            self.dialog.geometry_mode_changed('initial')
        if self.dialog.isMinimized():self.dialog.showNormal()
        else:self.dialog.show()
        self.dialog.raise_();self.dialog.activateWindow()

    def start_plan(self, plan):
        if self.busy(): return
        self._preparing_job=True
        self.new.setEnabled(False)
        self.set_status('Сохранение задания…')
        self._job_source_id=self.source_id;self._job_snapshot=copy.deepcopy(plan['snapshot'])
        store=self.store
        if hasattr(self,'project_session'):self.project_session.submit('molecule-job',lambda:persist_calculation(plan,store))
        else:self.writer.submit(lambda cancel:persist_calculation(plan,store))

    def launch(self, files):
        if files['project']!=self.store.identity:return
        self._preparing_job=False
        key=getattr(self,'_job_source_id',None) if self.source_geometry_id()==files['geometry_id'] else files['geometry_id']
        self._sources[key]={**self._sources.get(key,{}),'name':self._job_snapshot['name'],'path':files['source'],'snapshot':self._job_snapshot,'geometry_id':files['geometry_id']}
        self.source_id=key
        try:
            document=self.project_document() if hasattr(self,'project_document') else {}
            self.job.submit(files,self.store,document)
        except (OSError,RuntimeError,ValueError) as error:self.write_failed(error)

    def submitted(self,job):
        self._preparing_job=False;self.new.setEnabled(self.snapshot is not None)
        self.dialog.submission_finished();self.set_status('Группа '+job['id'][:8]+' принята сервером.');self.refresh()

    def similar_jobs(self,rows):
        text='\n'.join(row['title']+' · '+row['id'][:8]+' · '+row['state'] for row in rows[:8])
        answer=QMessageBox.question(self.dialog,'Похожий расчёт уже в очереди','На сервере уже есть похожий расчёт с той же геометрией и параметрами:\n\n'+text+'\n\nЗапустить ещё один похожий расчёт?')
        self.job.confirm_duplicate(answer==QMessageBox.StandardButton.Yes)

    def server_finished(self,job):
        if job.get('project_id')!=self.store.identity:return
        folder=job.get('markers',{}).get('MOLECULE_DONE')
        if folder:self._auto_folder=folder
        self.set_status('Группа '+job['id'][:8]+': '+job['state']+'.')
        # Successful earlier stages remain discoverable even if a later stage failed.
        self.refresh()

    def show_server(self):
        backend=self.job.backend;root=self.job.app_root
        def show(cancel):backend.ensure_server(root);backend.request('show');return None
        self.job.poller.submit(show)




    def write_failed(self, error):
        self._preparing_job=False
        self.new.setEnabled(self.snapshot is not None)
        self.dialog.submission_finished(error)
        self.failure(error)

    def failure(self, error): self.set_status(str(error))
    def show_log(self):self.show_server()
    def show_properties(self):
        if not self.properties_button.isEnabled():return
        self.refresh();self.properties_dialog.populate();self.properties_dialog.show();self.properties_dialog.raise_()
    def open_folder(self): QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.root)))
    def export_geometry(self):
        m=self.result['molecule'] if self.result else self.viewport.molecule
        if not m.atoms:return
        path,_=QFileDialog.getSaveFileName(self,'Сохранить координаты',m.name+'.xyz','XYZ (*.xyz)')
        if not path:return
        # Only serialization and I/O run here; viewport state is detached.
        snapshot=m.copy();identity=self.store.identity
        def write(cancel):
            from geometry_editor.io import export_xyz
            export_xyz(snapshot,Path(path))
            return ('export',identity,path)
        self.worker.submit(write)

    def supports(self, record, key):
        caps=record.get('_capabilities',{})
        if key=='numeric':
            data=record.get('_metadata',{});return data.get('calculation')=='orca_import' or any(data.get(k) for k in ('polarizability','charge_cycles','thermochemistry','solvation'))
        return caps.get(key,{}).get('status') in ('сохранено','без SCF')

    def _availability(self):
        caps=self.result['capabilities'] if self.result else {};p=getattr(self,'_palette',{})
        all_rows=self.geometry_records() if self.snapshot is not None else []
        records=self.active_records(all_rows)
        for key,b in self.rail.items():
            stored=any(self.supports(r,key) for r in records) or bool(self.result and (key=='numeric' and any(self.result['summary'].get(k) for k in ('polarizability','charge_cycles','thermochemistry','solvation')) or caps.get(key,{}).get('status') in ('сохранено','без SCF')))
            available=stored
            b.setEnabled(available);b.availability_color=p.get('moleculeGood','#67C7A3') if available else p.get('moleculeBad','#D97878')
            if p:
                b.setStyleSheet(f"QPushButton {{text-align:left;padding-left:27px;padding-right:4px;background:{p['tool']};color:{p['moleculeResultInk']};border:1px solid {p['toolBorder']};font-size:12px;}} QPushButton:hover {{background:{p['toolHover']};}} QPushButton:pressed,QPushButton:checked {{background:{p['toolActive']};border-color:{p['toolActiveBorder']};color:{p['moleculeActiveInk']};}} QPushButton:focus {{border-color:{p['accent']};}} QPushButton:disabled {{color:{p['moleculeResultInk']};}}")
            b.update();b.setToolTip('Открыть сохранённые данные.' if available else 'Данные сохранены; окно ещё требует переноса в Qt.' if stored else 'Для выбранной геометрии этих данных нет.')
        self.new.setEnabled(self.snapshot is not None and not self.busy())
        self.properties_button.setEnabled(bool(all_rows))
        self.export_xyz_action.setEnabled(bool(self.snapshot and self.snapshot.get('atoms')))
        self.properties_button.setToolTip('Открыть свойства и расчёты выбранной геометрии.' if all_rows else 'Для выбранной геометрии пока нет сохранённых расчётов.')

    def select_analysis(self, key):
        if not self.rail[key].isEnabled():return
        if key=='fields' and not self.result and self.snapshot:
            self.set_status('Для построения поля нужен результат ORCA с волновой функцией.');return
        if key=='numeric':
            from fglab_core.molecule_property_catalog import numeric_rows
            from .molecule_analysis import NumericDialog
            dialog=NumericDialog(self,numeric_rows(self.active_records()));self.retain_analysis(('numeric',self.source_id,self._variant_key),dialog);return
        records=[r for r in self.active_records() if self.supports(r,key)]
        if key=='optimization':
            selected=next((r['record'] for r in self.derivative_rows if r['id']==self._variant_key),None)
            records=[selected] if selected else []
        else:
            from fglab_core.molecule_property_catalog import unique
            records=unique(records,key)
        if len(records)>1:
            record=self.choose_result(records)
            if record is None:return
        else:record=records[0] if records else None
        if not record:
            if self.result:self.show_analysis(key,self.result)
            return
        if self.result and record['folder']==self.result['folder']:self.show_analysis(key,self.result,record);return
        self._analysis_pending=(key,record);identity,source,folder=self.store.identity,self.source_id,record['folder']
        self.variant_id=folder;original=copy.deepcopy(self.snapshot)
        self.worker.submit(lambda cancel:('result',identity,source,folder,read_result(folder,original)))

    def choose_result(self,records):
        from .atom_table import ClearableTable
        from .molecule_data import analysis_result_row
        from PySide6.QtWidgets import QHeaderView
        dialog=QDialog(self);dialog.setWindowTitle('Выберите результат')
        screen=(self.screen() or dialog.screen()).availableGeometry()
        dialog.resize(min(890,screen.width()-26),min(screen.height()-40,110+min(9,len(records))*32))
        layout=QVBoxLayout(dialog);table=ClearableTable()
        model=SnapshotTable(('Расчёт','Метод / базис','Среда','Заряд / спин · состояние'),table)
        model.bind_snapshot(range(len(records)),[analysis_result_row(r) for r in records])
        table.setModel(model);table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        table.setAlternatingRowColors(True);table.verticalHeader().hide()
        header=table.horizontalHeader()
        header.setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        for column in (1,2,3):header.setSectionResizeMode(column,QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(table)
        table.doubleClicked.connect(lambda index:dialog.accept())
        button=QPushButton('Открыть');button.setEnabled(False);button.clicked.connect(dialog.accept)
        table.selectionModel().selectionChanged.connect(lambda *_:button.setEnabled(table.selectionModel().hasSelection()))
        layout.addWidget(button,0,Qt.AlignmentFlag.AlignRight)
        from . import molecule_result_studio as studio
        studio.root_layout(dialog,layout);studio.primary(button);studio.apply(dialog,self.preferences)
        try:
            if dialog.exec()!=QDialog.DialogCode.Accepted:return None
            selected=table.selectionModel().selectedRows()
            return records[selected[0].row()] if selected else None
        finally:
            dialog.deleteLater()

    def track_analysis(self,key,window):
        if key not in self.rail or window is None:return
        self._rail_window=window;window.installEventFilter(self)
        for name,button in self.rail.items():button.setChecked(name==key and window.isVisible())
    def eventFilter(self,obj,event):
        from PySide6.QtCore import QEvent
        if obj is getattr(self,'_rail_window',None) and event.type()==QEvent.Type.Hide:
            self._rail_window=None
            for button in self.rail.values():button.setChecked(False)
        return super().eventFilter(obj,event)

    def retain_analysis(self,key,dialog):
        old=self.analysis_windows.get(key)
        if old and old is not dialog:
            dialog.deleteLater();old.show();old.raise_();self.track_analysis(key[0],old);return old
        self.analysis_windows[key]=dialog
        while len(self.analysis_windows)>8:
            token,window=next(iter(self.analysis_windows.items()));self.analysis_windows.pop(token);window.close()
            if hasattr(window,'dispose'):window.dispose()
            window.deleteLater()
        dialog.show();dialog.raise_();self.track_analysis(key[0],dialog);return dialog

    def show_analysis(self,key,result,record=None):
        if key.startswith('new:'):
            original=key[4:];mapping={'thermochemistry':'ir','charge_cycles':'ip_ea','solvation':'charges','orbitals':'charges'};property_key=mapping.get(original,original)
            from fglab_core.molecule_workflow import PROPERTIES
            if property_key not in PROPERTIES:return
            self.open_calculation();self.dialog.model.optimize=False;self.dialog.model.requested=[];instance=self.dialog.model.add(property_key)
            self.dialog.model.properties[instance].update({k:v for k,v in result['summary'].get('settings',{}).items() if k in self.dialog.model.properties[instance]})
            self.dialog.model.custom[instance]=True
            if original=='thermochemistry':self.dialog.model.properties[instance]['ir_thermochemistry']=True
            self.dialog.step=2;self.dialog.property_index=0;self.dialog.render();return
        if key=='summary':
            from fglab_core.molecule_summary import format_summary
            dialog=QDialog(self);dialog.setWindowTitle('Сводка и происхождение');dialog.resize(850,600);layout=QVBoxLayout(dialog);text=QPlainTextEdit();text.setReadOnly(True);text.setPlainText(format_summary(result['summary']));layout.addWidget(text);from . import molecule_result_studio as studio;studio.format_readonly(text);studio.root_layout(dialog,layout);studio.apply(dialog,self.preferences);self.retain_analysis(('summary',result['folder'],result.get('revision',())),dialog);return
        if key not in ('ir','uv','charges','optimization') or key=='optimization' and result['summary'].get('excited_optimization') or key=='uv' and any(result['summary'].get(k) for k in ('vibronic','excited_optimization','soc')):
            window=self.analysis_host().open(key,result);self.track_analysis(key,window);return
        if key in ('ir','uv'):
            panel=self.spectrum if key=='ir' else self.uv_spectrum
            dialog=self._spectrum_dialogs.get(key)
            if dialog is None:
                self.content.removeWidget(panel)
                dialog=QDialog(self);dialog.setWindowTitle('ИК-спектр' if key=='ir' else 'УФ-спектр')
                screen=dialog.screen().availableGeometry()
                dialog.resize(min(1180 if key=='ir' else 1050,screen.width()-24),min(750,screen.height()-56));layout=QVBoxLayout(dialog)
                if key=='ir':
                    from PySide6.QtWidgets import QSplitter
                    from .ir_vibration_preview import IRVibrationPreview
                    split=QSplitter();split.setChildrenCollapsible(False);split.addWidget(panel)
                    self.ir_vibrations=IRVibrationPreview(self.preferences,split)
                    split.setStretchFactor(0,7);split.setStretchFactor(1,3)
                    split.setSizes([740,340]);layout.addWidget(split)
                    dialog.finished.connect(self.ir_vibrations.pause)
                    dialog.idle=lambda:panel.idle() and self.ir_vibrations.idle()
                else:layout.addWidget(panel);dialog.idle=panel.idle
                from . import molecule_result_studio as studio
                studio.root_layout(dialog,layout);panel.use_molecule_result_studio();studio.apply(dialog,self.preferences)
                self._spectrum_dialogs[key]=dialog
            self.bind_spectrum(key,result)
            panel.show();dialog.show();dialog.raise_()
            self.track_analysis(key,dialog)
            return dialog
        if getattr(self,'native_analysis',None):
            self.native_analysis.reset();self.viewport.scene_picker=False;self.viewport.bind(result['molecule'])
        linked=tuple((record or {}).get('equivalent_folders',[])) if key=='charges' else ()
        stamp=tuple((f,tuple((Path(f)/n).stat().st_mtime_ns for n in ('summary.json','electronic-properties.json') if (Path(f)/n).is_file())) for f in linked)
        token=(key,result['folder'],result.get('revision',()),stamp);current=self.analysis_windows.get(token)
        if current:
            current.show();current.raise_();self.track_analysis(key,current);return
        if key=='charges':
            from .molecule_analysis import ChargesDialog
            if linked:
                from fglab_core.molecule_property_catalog import merged_charges,metadata
                summary=dict(result['summary'],electronic_properties=merged_charges(record))
                if summary.get('dipole_debye') is None:
                    for f in linked:
                        other=metadata(f)
                        if other.get('dipole_debye') is not None:
                            summary.update({k:v for k,v in other.items() if k.startswith('dipole_')});break
                result=dict(result,summary=summary)
            dialog=ChargesDialog(self,result)
        elif key=='optimization':
            from .molecule_analysis import OptimizationDialog
            dialog=OptimizationDialog(self,result)
        else:return
        self.retain_analysis(token,dialog)

    def bind_spectrum(self,key,result):
        identity=(self.store.identity,str(result['folder']),result.get('revision',()))
        if self._spectrum_results.get(key,(None,))[0]==identity:
            if key=='ir' and self.ir_vibrations:self.ir_vibrations.bind(result,identity)
            return
        self._spectrum_results[key]=(identity,result)
        (self.spectrum if key=='ir' else self.uv_spectrum).figure._fglab_result_folder=str(result['folder'])
        if key=='ir':
            self.spectrum.bind(result.get('ir_data'),result.get('ir_curve'),identity)
            if self.ir_vibrations:self.ir_vibrations.bind(result,identity)
        else:self.uv_spectrum.bind(result['summary'].get('excited_states'),identity=identity)

    def select_ir_mode(self,index):
        if self.ir_vibrations:self.ir_vibrations.select_spectrum_row(index)

    def open_vibrations(self):
        # The diagnostic capture and alternative result routes use this same
        # analysis window; opening a mode never rebinds the workspace canvas.
        result=self._spectrum_results.get('ir',(None,self.result))[1]
        if result is not None and result.get('ir_data'):
            return self.show_analysis('ir',result)

    def analysis_host(self):
        if not getattr(self,'native_analysis',None):
            from .molecular_analysis_host import MoleculeAnalysisHost
            self.native_analysis=MoleculeAnalysisHost(self)
        return self.native_analysis

    def cancel_local(self):
        if getattr(self,'native_analysis',None):
            self.native_analysis.cancel_local()
            if self.native_analysis.panel:self.native_analysis.panel.cancel_analysis()

    def local_busy(self):
        host=getattr(self,'native_analysis',None)
        return bool(host and (host.local_busy() or any(not w.idle() for w in host.findChildren(LatestWorker))))

    def prepare(self):
        if self.content.currentWidget()==self.viewport:
            self.viewport.prepare()
        else:
            if self.content.currentWidget() in (self.spectrum,self.uv_spectrum):
                plot=self.content.currentWidget().plot
                from .state import ViewKey
                ratio=plot.devicePixelRatioF()
                key=ViewKey(self.store.identity,'molecule-spectrum',self.revision,self.result_revision,
                    (round(plot.width()*ratio),round(plot.height()*ratio)),ratio,0,'qt-agg',0,self.source_id,self.variant_id)
                if not plot.prepare_frame(key):return
            self.framePrepared.emit()

    def viewport_ready(self):
        if self.content.currentWidget()==self.viewport:self.framePrepared.emit()
    def spectrum_changed(self):
        self.revision+=1;self.changed.emit()

    @property
    def render_backend(self):
        return self.viewport.backend if self.content.currentWidget()==self.viewport else 'qt-agg' if self.content.currentWidget() in (self.spectrum,self.uv_spectrum) else 'qt-model-view'

    def busy(self):return self._preparing_job or self.job.submission_pending or bool(getattr(self,"native_analysis",None) and self.native_analysis.busy())
    def idle(self):
        return (not getattr(self,"native_analysis",None) or self.native_analysis.idle()) and self.worker.idle() and self.writer.idle() and self.dialog.worker.idle() and self.dialog.advisor_worker.idle() and self.viewport.idle() and self.job.idle() and self.spectrum.idle() and self.uv_spectrum.idle() and (self.ir_vibrations is None or self.ir_vibrations.idle())

    def shutdown(self):
        if getattr(self,"native_analysis",None):self.native_analysis.shutdown()
        self.dialog.timer.stop();self.dialog.reject();self.properties_dialog.close()
        self.spectrum.shutdown();self.uv_spectrum.shutdown()
        if self.ir_vibrations:self.ir_vibrations.shutdown()
        for window in (*self.analysis_windows.values(),*self._spectrum_dialogs.values()):
            window.close()
            if hasattr(window,'dispose'):window.dispose()
        for worker in (self.worker,self.writer,self.dialog.worker,self.dialog.advisor_worker,self.viewport.worker):worker.close()
        self.job.close()
