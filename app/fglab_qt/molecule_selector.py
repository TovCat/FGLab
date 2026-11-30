"""Native Qt per-molecule project geometry selector."""
from pathlib import Path
from PySide6.QtCore import QSignalBlocker
from .geometry_selector import GeometrySelector,MOLECULE_FORMATS
class MoleculeSelector(GeometrySelector):
    def __init__(self,parent,services,path_value,index_value,command,allow_none=False):
        self.index_variable=index_value;self.allow_none=allow_none;self.cache={};super().__init__(parent,services,path_value,MOLECULE_FORMATS,command);index_value.changed.connect(self.sync)
    def refresh(self,records=None):
        files=[row for row in (self.app.store.geometries() if records is None else records) if Path(row['path']).suffix.lower() in self.extensions];self.rows=[{'path':'','molecule_index':0,'name':'(нет)'}] if self.allow_none else [];self.labels=['(нет)'] if self.allow_none else []
        for row in files:
            name=row['name']+(' · '+row['sha256'][:8] if sum(a['name']==row['name'] for a in files)>1 else '')
            try:count=len(self.molecules_for(row['path']))
            except (ImportError,OSError,ValueError,RuntimeError):count=1
            for i in range(count):self.rows.append({**row,'molecule_index':i});self.labels.append(name+(f' - {"молекула" if Path(row["path"]).suffix.lower()==".cif" else "геометрия"} {i+1}' if count>1 else ''))
        live={row['path'] for row in files}
        for key in list(self.cache):
            if key[0] not in live:self.cache.pop(key,None)
        with QSignalBlocker(self):self.clear();self.addItems(self.labels)
        self.sync();self.ensure_import_action()
    def sync(self,*unused):
        with QSignalBlocker(self):self.setCurrentIndex(next((i for i,row in enumerate(self.rows) if Path(row['path'])==Path(self.path_variable.get()) and row['molecule_index']==self.index_variable.get()),-1))
    def select(self,index):
        if self.is_import(index) or not 0<=index<len(self.rows):return
        row=self.rows[index];self.path_variable.set(row['path']);self.index_variable.set(row['molecule_index'])
        if self.command:self.command(row['molecule_index'])
    def import_path(self,path):
        self.path_variable.set(str(path));self.index_variable.set(0);self.refresh()
        if self.command:self.command(0)

    def molecules_for(self, path):
        from fglab_core.molecule_io import load_molecules
        p = Path(path)
        stat = p.stat()
        key = (str(p), stat.st_size, stat.st_mtime_ns)
        if key not in self.cache:
            for old in list(self.cache):
                if old[0] == key[0]:
                    self.cache.pop(old, None)
            molecules = load_molecules(p)

            def cost(rows):
                return sum((getattr(m.xyz, 'nbytes', 0) + len(m.elements) * 16 for m in rows))
            size = cost(molecules)
            budget = 64 * 1024 * 1024
            while self.cache and (len(self.cache) >= 32 or sum((cost(v) for v in self.cache.values())) + size > budget):
                self.cache.pop(next(iter(self.cache)))
            if size > budget:
                return molecules
            self.cache[key] = molecules
        value = self.cache.pop(key)
        self.cache[key] = value
        return value
