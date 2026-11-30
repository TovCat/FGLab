"""Root geometry commands, project-owned inputs and stale-request guards."""
from .file_dialogs import get_open_file_name
from pathlib import Path
import uuid
from PySide6.QtCore import Qt,QTimer,QSignalBlocker
from PySide6.QtWidgets import QComboBox, QFileDialog
from fglab_qt.message_boxes import MessageBox as QMessageBox
LOAD_ROLE=int(Qt.ItemDataRole.UserRole)+71
class GeometryCombo(QComboBox):
    def __init__(self,parent=None):
        super().__init__(parent);self.importer=None;self.import_label='Загрузить файл…';self.last_index=-1;self.pending=False;self.refresh_timer=QTimer(self);self.refresh_timer.setSingleShot(True);self.refresh_timer.timeout.connect(self.ensure_import_action)
        self.model().rowsInserted.connect(lambda *a:self.refresh_timer.start(0));self.model().rowsRemoved.connect(lambda *a:self.refresh_timer.start(0));self.currentIndexChanged.connect(self.remember);self.activated.connect(self.activate_import)
    def set_importer(self,callback,label=None):self.importer=callback;self.import_label=label or self.import_label;self.ensure_import_action()
    def is_import(self,index):return index>=0 and bool(self.itemData(index,LOAD_ROLE))
    def remember(self,index):
        if not self.is_import(index):self.last_index=index
    def ensure_import_action(self):
        if self.importer is None or any(self.is_import(i) for i in range(self.count())):return
        with QSignalBlocker(self):
            previous=self.currentIndex();self.addItem(self.import_label);self.setItemData(self.count()-1,True,LOAD_ROLE);self.setCurrentIndex(previous)
    def showPopup(self):self.ensure_import_action();super().showPopup()
    def activate_import(self,index):
        if not self.is_import(index):return
        with QSignalBlocker(self):self.setCurrentIndex(self.last_index if self.last_index<self.count()-1 else -1)
        if self.importer and not self.pending:
            self.pending=True
            try:self.importer()
            finally:self.pending=False

def command_row(combo,index):return isinstance(combo,GeometryCombo) and combo.is_import(index)
def request(main,extensions,callback,path=None,context=None):
    if main._project_switching or main._closing:return
    extensions=set(extensions)
    if path is None:path=get_open_file_name(main,'Загрузить геометрию в проект','',f"Геометрии ({' '.join('*'+x for x in sorted(extensions))})")[0]
    if not path:return
    file=Path(path);store=main.molecule.store;identity=store.identity;token=uuid.uuid4().hex
    if not hasattr(main,'_geometry_imports'):main._geometry_imports={}
    main._geometry_imports[token]=(identity,callback,context,context() if context else None)
    def read():
        from fglab_core.project_geometry import file_link
        if not file.is_file() or file.suffix.lower() not in extensions:raise ValueError('Выберите поддерживаемый файл геометрии.')
        if file.suffix.lower()=='.cif':
            from fglab_core.crystal import read_crystal
            if not read_crystal(file).instances:raise ValueError('CIF не содержит молекул.')
        else:
            from fglab_core.molecule_io import load_molecules
            if not load_molecules(file):raise ValueError('Файл не содержит геометрии.')
        owned=store.import_input(file);link=file_link(store,owned,'Геометрия');return token,identity,str(link['path'] if link else owned),link
    main.footer.setText('Загрузка геометрии…');main.project_session.submit('geometry-import:'+token,read);return token

def completed(main,packet):
    token,identity,path,link=packet;entry=getattr(main,'_geometry_imports',{}).pop(token,None)
    if not entry or identity!=main.molecule.store.identity or main._closing:return
    main.refresh_project_catalogs()
    if entry[2] is None or entry[2]()==entry[3]:entry[1](path,link)
    main.schedule_autosave();main.footer.setText('Геометрия добавлена в проект')
def configure_roots(main):
    from fglab_core.project_geometry import FORMATS
    formats=FORMATS-{'.cube','.cub','.f2d'}
    def molecule(path,link):main.molecule._imported_source_path=path;main.molecule.refresh()
    def photo(path,link):main.photophysics._imported_source_path=path;main.photophysics.refresh_catalog()
    main.molecule.source.set_importer(lambda:request(main,formats,molecule,context=lambda:main.molecule.source_id));main.photophysics.source.set_importer(lambda:request(main,formats,photo,context=lambda:main.photophysics.source_id))
    main.crystal.source.set_importer(lambda:request(main,{'.cif'},lambda p,l:main.crystal.imported(('imported',main.molecule.store.identity,main.crystal.cif.get(),p)),context=lambda:main.crystal.cif.get()))
    main.surface.source.set_importer(lambda:request(main,{'.cif'},lambda p,l:main.surface.import_file(p,'cif'),context=lambda:(main.surface.scenario,main.surface.values['cif'])))
    main.surface.guest.set_importer(lambda:request(main,formats,lambda p,l:main.surface.import_file(p,'guest'),context=lambda:(main.surface.scenario,main.surface.values['cif'],main.surface.dock_values.get('guest',''))))
