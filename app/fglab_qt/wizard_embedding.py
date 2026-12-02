"""Select project-owned CIF and its crystallographically independent molecule."""
from pathlib import Path
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QComboBox
from .file_dialogs import get_open_file_name
from .geometry_imports import GeometryCombo, request
from .workers import LatestWorker

def independent_molecules(path,block):
    from fglab_core.crystal import read_crystal, independent_instances
    crystal=read_crystal(path,block)
    return [(f'{i+1} · {species.formula}',ident) for i,(species,ident) in
            enumerate(zip(crystal.species,independent_instances(crystal)))]

def setup(form,group):
    form.cif=GeometryCombo();form.central=QComboBox()
    form.cif.setObjectName('setting_embedding_cif');form.central.setObjectName('setting_embedding_central')
    form.cif.setToolTip('Выберите CIF из проекта или загрузите новый файл.')
    form.central.setToolTip('Кристаллографически независимая центральная молекула.')
    form.grids[group].add_field('CIF окружения',form.cif,wide=True)
    form.grids[group].add_field('Молекула',form.central,wide=True)
    host=form.owner.host
    store=getattr(host,'store',None)
    main=host.window() if host is not None else None
    data=form.data
    worker=LatestWorker(form.owner)  # parsing can finish after the form is closed
    alive=True
    def dispose(*args):
        nonlocal alive
        alive=False;worker.close()
        if worker.idle():worker.deleteLater()
    form.destroyed.connect(dispose)
    worker.settled.connect(lambda:worker.deleteLater() if not alive and worker.idle() else None)
    def reload(reset):
        current=data.get('embedding_cif','')
        records=[(r['name'],str(r['path'])) for r in (store.geometries() if store else [])
                 if Path(r['path']).suffix.lower()=='.cif']
        if current and not any(p==current for _,p in records):records.append((Path(current).name,current))
        with QSignalBlocker(form.cif):
            form.cif.clear()
            for name,path in records:form.cif.addItem(name,path)
            form.cif.setCurrentIndex(form.cif.findData(current))
        form.cif.ensure_import_action()
        form.central.setToolTip('Кристаллографически независимая центральная молекула.')
        form.central.clear();form.central.addItem('Чтение CIF…' if current else 'Сначала выберите CIF')
        form.central.setEnabled(False)
        if current:
            block=data.get('embedding_block','')
            worker.submit(lambda cancel:independent_molecules(current,block))
        else:worker.cancel()
        if reset:form.changed.emit()
    def loaded(rows):
        if not alive:return
        current=data['embedding_central']
        with QSignalBlocker(form.central):
            form.central.clear()
            for name,ident in rows:form.central.addItem(name,ident)
            i=next((i for i in range(form.central.count()) if str(form.central.itemData(i))==str(current)),0)
            form.central.setCurrentIndex(i);form.central.setEnabled(len(rows)>1)
        if rows and data['embedding_central']!=form.central.currentData():
            data['embedding_central']=form.central.currentData();form.changed.emit()
    def failed(error):
        if not alive:return
        form.central.clear();form.central.addItem('Не удалось прочитать CIF')
        form.central.setToolTip(str(error))
    worker.ready.connect(loaded);worker.failed.connect(failed)
    def pick(path):
        if not path or path==data['embedding_cif']:return
        data.update(embedding_cif=path,embedding_block='',embedding_central=0);reload(True)
    def importer():
        if main is not None and hasattr(main,'molecule') and hasattr(main,'_project_switching'):
            return request(main,{'.cif'},lambda path,link:pick(str(path)),context=lambda:(alive,form.owner.current_instance(),id(form.owner.form)))
        path,_=get_open_file_name(form.owner,'Открыть CIF','','Кристаллографический CIF (*.cif)')
        if path:pick(path)
    form.cif.set_importer(importer)
    form.cif.activated.connect(lambda i:None if form.cif.is_import(i) else pick(form.cif.itemData(i)))
    def selected(i):
        if form.central.isEnabled() and form.central.itemData(i) is not None:
            data['embedding_central']=form.central.itemData(i);form.changed.emit()
    form.central.activated.connect(selected)
    reload(False)
