"""Project-owned geometry choices using the shared native import command."""
from .file_dialogs import get_open_file_name
from pathlib import Path
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QFileDialog
from shiboken6 import isValid
from fglab_core.project_geometry import FORMATS
from .geometry_imports import GeometryCombo,request
from .message_boxes import MessageBox
MOLECULE_FORMATS=FORMATS-{'.cube','.cub','.f2d'}

class GeometrySelector(GeometryCombo):
    def __init__(self,parent,services,path_value,extensions=None,command=None,allow_import=True):
        super().__init__(parent);self.app=services;self.path_variable=path_value;self.extensions=set(extensions or FORMATS);self.command=command;self.rows=[];self.labels=[];self.combo=self;self.allow_import=allow_import
        services.geometry_widgets.append(self);path_value.changed.connect(self.sync);self.activated.connect(self.select)
        if allow_import:self.set_importer(self.import_external)
        if not self.app.defer_startup_data(('geometry-selector',id(self)),self.refresh):self.refresh()
    def refresh(self,records=None):
        if not isValid(self):return
        self.rows=[r for r in (self.app.store.geometries() if records is None else records) if Path(r['path']).suffix.lower() in self.extensions]
        current=self.path_variable.get()
        if current and Path(current).is_file() and not any(Path(r['path'])==Path(current) for r in self.rows):self.rows.append({'id':None,'name':Path(current).name,'path':str(current),'sha256':''})
        counts={r['name']:sum(a['name']==r['name'] for a in self.rows) for r in self.rows};self.labels=[r['name']+(' · '+r.get('sha256','')[:8] if counts[r['name']]>1 else '') for r in self.rows]
        with QSignalBlocker(self):
            self.clear()
            for label,row in zip(self.labels,self.rows):self.addItem(label,str(row['path']))
        self.sync();self.ensure_import_action()
    def sync(self,*unused):
        with QSignalBlocker(self):self.setCurrentIndex(next((i for i,r in enumerate(self.rows) if Path(r['path'])==Path(self.path_variable.get())), -1))
    def select(self,index):
        if self.is_import(index) or not 0<=index<len(self.rows):return
        path=str(self.rows[index]['path']);self.path_variable.set(path)
        if self.command:self.command(path)
    def import_external(self):return import_external_file(self.app,self.extensions,self.import_path)
    def import_path(self,path):
        self.path_variable.set(str(path));self.refresh()
        if self.command:self.command(str(path))

def import_external_file(services,extensions,callback,title='Открыть геометрию'):
    if services.busy:return
    extensions=set(extensions)
    if services.main:return request(services.main,extensions,lambda path,link:(callback(path),services.project_geometry_selection.set(path)))
    filename=get_open_file_name(services.window(),title,'',f"Геометрии ({' '.join('*'+suffix for suffix in sorted(extensions))})")[0]
    if not filename:return
    try:
        if Path(filename).suffix.lower() not in extensions:raise ValueError('Выберите поддерживаемый формат.')
        path=services.own_input(filename);callback(path);services.project_geometry_selection.set(path);services.autosave_project();return path
    except Exception as error:MessageBox.warning(services.window(),title,str(error))
