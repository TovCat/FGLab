"""Project-owned files, atomic manifests and recoverable calculation discovery."""
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
import json, os, shutil, tempfile, uuid
from datetime import datetime, timezone

def atomic_json(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.'+path.name,suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf8') as stream:
            json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.flush();os.fsync(stream.fileno())
        os.replace(tmp,path)
    finally:Path(tmp).unlink(missing_ok=True)

def paths(value,old,new):
    """Relocate only complete path prefixes; never replace arbitrary substrings."""
    if isinstance(value,dict):return {k:paths(v,old,new) for k,v in value.items()}
    if isinstance(value,list):return [paths(v,old,new) for v in value]
    if isinstance(value,str):
        if value==str(old):return str(new)
        for sep in ('/', '\\'):
            if value.startswith(str(old)+sep):return str(new)+value[len(str(old)):]
    return value

_catalog_read = ContextVar('fglab_catalog_read', default=None)

class ProjectStore:
    @property
    def _catalog_snapshot(self):
        active = _catalog_read.get()
        return active[1] if active is not None and active[0] is self else None
    @contextmanager
    def catalog_snapshot(self):
        if getattr(self,'_catalog_snapshot',None) is not None:yield;return
        token = _catalog_read.set((self, {}))
        try:yield
        finally:_catalog_read.reset(token)
    def __init__(self,root=None,temporary=None):
        self.root=Path(root).resolve() if root else Path(tempfile.mkdtemp(prefix='fglab-project-')).resolve()
        try:self.identity=json.loads((self.root/'project.fglab.json').read_text(encoding='utf8')).get('project_id') or uuid.uuid4().hex
        except (OSError,ValueError):self.identity=uuid.uuid4().hex
        self.temporary=(root is None) if temporary is None else temporary
        if self.temporary:
            from .temporary_projects import claim
            claim(self.root)
        for name in ('inputs','results','jobs'):(self.root/name).mkdir(parents=True,exist_ok=True)
    @property
    def manifest(self):return self.root/'project.fglab.json'
    def job(self):
        p=self.root/'jobs'/uuid.uuid4().hex;p.mkdir();return p
    def import_input(self,file):
        if not str(file).strip():raise ValueError('Файл не выбран: укажите CIF или файл молекулы.')
        p=Path(file).resolve()
        if p.is_dir():raise ValueError('Файл не выбран: выбрана папка вместо файла.')
        if p.is_relative_to(self.root/'inputs'):return p
        import hashlib
        h=hashlib.sha256()
        with p.open('rb') as stream:
            for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
        digest=h.hexdigest()[:12]
        target=self.root/'inputs'/digest/p.name
        target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists():shutil.copy2(p,target)
        return target
    def prepare_write(self,document):
        # Relative project-owned paths make a folder portable between computers.
        document=dict(document);document['project_id']=self.identity
        document=paths(document,self.root,Path('.'))
        document['geometry_catalog']=self.geometries(include_missing=True)
        document['project_layout']=3
        document['saved_at']=datetime.now(timezone.utc).isoformat()
        return document
    def write(self,document):
        atomic_json(self.manifest,self.prepare_write(document))
    def read(self):
        return paths(json.loads(self.manifest.read_text(encoding='utf8')),Path('.'),self.root)
    def geometries(self,include_missing=False):
        from .project_geometry import registry
        snapshot=getattr(self,'_catalog_snapshot',None)
        if snapshot is None:return registry(self,include_missing)
        if 'geometries' not in snapshot:snapshot['geometries']=registry(self,True)
        return [r for r in snapshot['geometries'] if include_missing or r['available']]
    def links_from_document(self,data):
        from .project_geometry import document_links
        return document_links(self,data)
    def bind_result(self,folder,links):
        from .project_geometry import save_links
        save_links(self,folder,links)
    def inputs(self):
        snapshot = self._catalog_snapshot
        if snapshot is not None and 'inputs' in snapshot:return snapshot['inputs']
        from .project_inventory import FILE_NAMES
        result = [{'path':str(p),'name':p.name,'size':p.stat().st_size,'description':FILE_NAMES.get(p.suffix.lower(),'Исходный файл проекта.')+'\nПуть: '+str(p)}
                for p in sorted((self.root/'inputs').rglob('*')) if p.is_file() and not p.is_symlink() and p.resolve().is_relative_to(self.root/'inputs')]
        if snapshot is not None:snapshot['inputs'] = result
        return result
    def calculations(self):
        snapshot=getattr(self,'_catalog_snapshot',None)
        if snapshot is not None and 'calculations' in snapshot:return snapshot['calculations']
        from .project_inventory import calculation_record
        records=[calculation_record(p) for p in sorted((self.root/'results').iterdir(),key=lambda p:p.stat().st_mtime,reverse=True)
                if p.is_dir() and not p.is_symlink() and not p.name.startswith(('_','.'))]
        from .photophysics_project import nested_results
        known={r['folder'] for r in records}
        records.extend(calculation_record(p) for p in nested_results(self.root) if str(p) not in known)
        from .polymer_results import nested_results as polymer_results
        known.update(r['folder'] for r in records)
        for p in polymer_results(self.root):
            if str(p) not in known:
                records.append(calculation_record(p));known.add(str(p))
        from .project_inventory import successful_record
        from .project_geometry import calculation_links
        geometries=self.geometries(include_missing=True)
        records=[r for r in records if successful_record(r)]
        for record in records:record['geometry_links']=calculation_links(self,record['folder'],geometries)
        from .molecule_context import attach_contexts
        result=attach_contexts(self,records)
        if snapshot is not None:snapshot['calculations']=result
        return result
    def import_result(self,folder):
        from .projects import create_result_folder
        folder=Path(folder).resolve()
        from .orca_policy import reject_removed_backend,require_molecular_result
        for name in ('summary.json','summary.partial.json'):
            if (folder/name).is_file():
                metadata=json.loads((folder/name).read_text(encoding='utf8'));reject_removed_backend(metadata)
                if metadata.get('format')=='FGLab-molecule-result':require_molecular_result(metadata)
                break
        if folder.is_relative_to(self.root):return folder
        target=create_result_folder(self.root/'results',folder.name)
        shutil.copytree(folder,target,dirs_exist_ok=True)
        for p in target.rglob('*.json'):
            try:
                data=json.loads(p.read_text(encoding='utf8'));updated=paths(data,folder,target)
                if updated!=data:atomic_json(p,updated)
            except (ValueError,UnicodeError):continue
        return target
    def remove(self,path,kind,document):
        from .project_inventory import without_references
        target=Path(path).resolve()
        if kind in ('input','geometry_missing') and target.suffix.lower()=='.cif':
            from .project_removal import remove_cif
            return remove_cif(self,target,document)
        allowed={r['path'] for r in self.inputs()} if kind=='input' else {r['folder'] for r in self.calculations()} if kind=='calculation' else set()
        if str(target) not in allowed:raise ValueError('Удалять можно только выбранный файл или расчёт текущего проекта.')
        cleaned=without_references(document,target);quarantine=self.root/'.deleted'/uuid.uuid4().hex
        quarantine.parent.mkdir(exist_ok=True);target.rename(quarantine)
        try:self.write(cleaned)
        except BaseException:quarantine.rename(target);raise
        if quarantine.is_dir():shutil.rmtree(quarantine)
        else:quarantine.unlink()
        return cleaned
    def relocate(self,destination,document):
        target=Path(destination).resolve()
        if target==self.root:self.write(document);self.temporary=False;return document
        if target.is_relative_to(self.root) or self.root.is_relative_to(target):raise ValueError('Новая папка проекта не должна содержать прежнюю папку или находиться внутри неё.')
        if target.exists() and any(target.iterdir()):raise ValueError('Выберите пустую папку для нового проекта.')
        old=self.root;target.mkdir(parents=True,exist_ok=True)
        try:
            shutil.copytree(old,target,dirs_exist_ok=True)
            moved=paths(document,old,target)
            for p in target.rglob('*.json'):
                try:
                    data=json.loads(p.read_text(encoding='utf8'));updated=paths(data,old,target)
                    if data!=updated:atomic_json(p,updated)
                except (ValueError,UnicodeError):continue
            destination_store=ProjectStore(target,False)
            destination_store.identity=self.identity
            destination_store.write(moved)
        except BaseException:
            # Preserve source on every failure; a partial target can be inspected.
            raise
        callback=getattr(self,'on_relocate',None)
        if callback:
            callback(old,target,self.identity)
            shutil.copytree(old/'results',target/'results',dirs_exist_ok=True)
            for p in (target/'results').rglob('*.json'):
                try:atomic_json(p,paths(json.loads(p.read_text(encoding='utf8')),old,target))
                except (ValueError,UnicodeError):continue
        was_temp=self.temporary;self.root=target;self.temporary=False
        if was_temp:shutil.rmtree(old)
        return moved
