"""Qt controller for file-backed scientific result panels, without toolkit emulation."""
from pathlib import Path
import json,shutil
from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QPlainTextEdit,QFileDialog
from .panel_base import ScientificPanel
from .qt_state import field,fields
from .geometry_selector import GeometrySelector
from .record_table import RecordTable
from .molecule_preview import MoleculePreview
from .message_boxes import MessageBox

class ResearchPanel(ScientificPanel):
    kind='';title='';defaults={}
    def __init__(self,parent,services):
        super().__init__(parent,services);self.cif=field('',self);self.values=fields({k:str(v) for k,v in self.defaults.items()},self);self.crystal=None;self.figure=None;self.folders=[];self._pending_view=None;self._pending_sashes=None;self.brief=field('',self);self._ae_restoring=False
        self.source_choice=GeometrySelector(self,services,self.cif,{'.cif'},lambda path:self.inspect())
        self.preview=MoleculePreview(self,services,compact_toolbar=True)

    def build_details(self,parent,layout):
        self.table=RecordTable(parent)
        layout.addWidget(self.table)
        self.details=QPlainTextEdit(parent)
        self.details.setReadOnly(True)
        layout.addWidget(self.details)

    def refresh_catalog(self):
        from fglab_core.project_inventory import successful_record
        self.folders=[Path(record['folder']) for record in self.app.store.calculations() if record['kind']==self.kind and successful_record(record)]
    def show_latest(self):
        self.refresh_catalog()
        if self.folders:self.load(self.folders[0])
    def set_table(self,headers,rows):
        self.table.clear();self.table.set_columns([(f'c{i}',title) for i,title in enumerate(headers)])
        for i,row in enumerate(rows):self.table.add_record(str(i),row)
    def note(self,text):self.details.setPlainText(str(text));self.brief.set('\n'.join(str(text).splitlines()[:4]))
    def export_data(self):
        if not self.folder:return
        directory=QFileDialog.getExistingDirectory(self,'Каталог экспорта')
        if not directory:return
        def export():
            target=Path(directory)/self.folder.name;target.mkdir(exist_ok=True)
            for file in self.folder.iterdir():
                if file.is_file() and file.suffix in {'.json','.csv','.npz','.cif'}:shutil.copy2(file,target/file.name)
            for folder in self.folder.glob('facet_*'):
                if folder.is_dir():shutil.copytree(folder,target/folder.name,dirs_exist_ok=True)
            (target/'analysis.txt').write_text(self.details.toPlainText(),encoding='utf8');self.status.set('Экспортировано: '+str(target))
        self.guarded('Экспорт',export)
    def export_plot(self):
        if self.figure is None:return
        file=QFileDialog.getSaveFileName(self,'Экспорт графика','','PNG (*.png);;SVG (*.svg)')[0]
        if file:self.guarded('Экспорт графика',lambda:self.figure.savefig(file,dpi=200,bbox_inches='tight'))
    def export_view(self):
        if self.preview.molecule is None:return
        file=QFileDialog.getSaveFileName(self,'Экспорт 3D','','PNG (*.png)')[0]
        if file:self.guarded('Экспорт 3D',lambda:self.preview.export_png(file))
    def document(self):return {'cif':self.cif.get(),'settings':{k:v.get() for k,v in self.values.items()},'view':self.preview.view_state(),'sashes':self._pending_sashes}
    def apply_document(self,data):
        data=data or {};self._ae_restoring=True
        try:
            self.cif.set(data.get('cif',''))
            for key,value in data.get('settings',{}).items():
                if key in self.values:self.values[key].set(str(value))
            self._pending_view=data.get('view');self._pending_sashes=data.get('sashes');self.restore_saved_view()
        finally:self._ae_restoring=False
    def clear(self):
        self.cancel_local();self.app.client_compute.cancel(self.kind);self.folder=self.summary=self.crystal=None;self.cif.set('');self._pending_view=self._pending_sashes=None;self.status.set('');self._ae_restoring=True
        try:
            for key,value in self.defaults.items():self.values[key].set(str(value))
        finally:self._ae_restoring=False
        self.preview.clear();self.table.clear();self.note('')
        if self.figure is not None:self.figure.clear();self.plot_canvas.draw_idle()

    def inspect(self):
        if not self.cif.get():
            return
        source = self.cif.get()
        from fglab_core.crystal import read_crystal

        def apply(c):
            self.crystal = c
            self.inspect_result(c)
        self.background('Чтение CIF', lambda: read_crystal(source), apply)

    def load(self, folder, *, validated=None):
        if hasattr(self, 'cancel_local') and self.ready:
            self.cancel_local()
        timer = getattr(self, '_local_timer', None)
        if timer:
            self.scheduler.cancel(timer)
            self._local_timer = None
        self.folder = Path(folder)
        if not self.ready:
            return True
        source = self.folder

        def read():
            data = json.loads((source / 'summary.json').read_text(encoding='utf8'))
            if data.get('format') != self.result_format:
                raise ValueError('Выбран результат другого режима.')
            return data

        def apply(data):
            self.summary = data
            self._ae_restoring = True
            for key, value in data.get('settings', {}).items():
                if key in self.values:
                    if key == 'tda':
                        value = 'TDA' if value else 'TDDFT'
                    if key == 'disorder_equivalent':
                        value = 'same_type' if value else 'independent'
                    if key in ('central', 'start_site'):
                        value = int(value) + 1
                    if key == 'ae_selected_offsets':
                        value = json.dumps(value)
                    if key in ('include_hkl', 'exclude_hkl') and isinstance(value, list):
                        value = '; '.join((' '.join(map(str, h)) for h in value))
                    if key == 'ae_counterpoise':
                        value = 'да' if value else 'нет'
                    if key == 'transport_supercell':
                        value = ' '.join(map(str, value))
                    self.values[key].set(str(value))
            if (source / 'source.cif').is_file():
                self.cif.set(str(source / 'source.cif'))
            self._ae_restoring = False
            self._loading_result = True
            if hasattr(self, 'ae_box'):
                self.model_changed()
            self.apply_result(data)
        self.background('Открытие результата', read if validated is None else lambda:validated, apply)
        return True

    def restore_saved_view(self):
        if self._pending_view and self.preview.molecule is not None:
            self.preview.restore_view(self._pending_view)
            self._pending_view = None

    def submit(self, data):
        data['cif'] = self.cif.get()
        settings = data.setdefault('settings', {})
        settings.update(output=str(self.app.store.root / 'results'), cores=int(self.app.vars['cores'].get()), memory_gb=float(self.app.vars['memory_gb'].get()))
        directory = self.app.store.job()
        file = directory / 'input.json'
        file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
        self.app.launch(['--' + self.kind, str(file)], file)
