"""Persistent content identities and geometry-to-calculation relations.

Input paths/result layouts remain compatible with previous releases. Registry
paths are relative on disk. Links are frozen from job inputs, not GUI state.
"""
from pathlib import Path
import hashlib,json
FORMATS={'.f2d','.fgeom','.cif','.xyz','.mol2','.mol','.sdf','.cube','.cub'}

def registry(store,include_missing=False):
    from .project_store import atomic_json,paths
    index=store.root/'geometry-index.json'
    try:old=paths(json.loads(index.read_text(encoding='utf8')),Path('.'),store.root)
    except (OSError,ValueError):old={'schema':1,'geometries':[]}
    entries={r['id']:{**r,'available':False} for r in old.get('geometries',[]) if isinstance(r,dict) and 'id' in r}
    previous=getattr(store,'_geometry_hashes',{});cache={}
    for file in sorted((store.root/'inputs').rglob('*')):
        if not file.is_file() or file.suffix.lower() not in FORMATS or file.is_symlink() or not file.resolve().is_relative_to(store.root/'inputs'):continue
        stat=file.stat();key=(str(file),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
        if key in previous:cache[key]=previous[key]
        else:
            h=hashlib.sha256()
            with file.open('rb') as stream:
                for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
            cache[key]=h.hexdigest()
        sha=cache[key];gid='g_'+sha
        row=entries.get(gid,{'id':gid,'sha256':sha,'name':file.name,'path':str(file),'available':False})
        if not row['available']:row.update(path=str(file),available=True,name=file.name)
        entries[gid]=row
    store._geometry_hashes=cache  # only versions still on disk
    data={'schema':1,'geometries':list(entries.values())}
    if data!=old:atomic_json(index,paths(data,store.root,Path('.')))
    return [r for r in data['geometries'] if include_missing or r['available']]

def file_link(store,file,role,expected_sha=None,records=None):
    if not file:return None
    records=registry(store,True) if records is None else records
    if expected_sha:
        hit=next((r for r in records if r['sha256']==expected_sha),None)
        if hit:return {**hit,'role':role}
    try:path=Path(file).resolve()
    except (OSError,ValueError):return None
    hit=next((r for r in records if Path(r['path']).resolve()==path and r['available']),None)
    if hit:return {**hit,'role':role} if not expected_sha or hit['sha256']==expected_sha else None
    if path.is_file() and path.suffix.lower() in FORMATS:
        if expected_sha:
            sha=hashlib.sha256(path.read_bytes()).hexdigest()
            if sha!=expected_sha:return None
        owned=store.import_input(path);refreshed=registry(store,True);records[:]=refreshed
        sha=hashlib.sha256(owned.read_bytes()).hexdigest()
        return {**next(r for r in records if r['sha256']==sha),'role':role}
    return None

def snapshots(folder):
    for name in ('summary.json','input.json','settings.json','summary.partial.json'):
        try:
            data=json.loads((Path(folder)/name).read_text(encoding='utf8'))
            if isinstance(data,dict):yield {'settings':data} if name=='settings.json' else data
        except (OSError,ValueError):continue

def document_links(store,data,seen=None,records=None):
    from .provenance import geometry_sources
    seen=set() if seen is None else seen;result=[];records=registry(store,True) if records is None else records
    def add(link):
        if link and not any(r['id']==link['id'] and r['role']==link['role'] for r in result):result.append(link)
    for source in geometry_sources(data):
        file=source['file'];path=Path(file)
        if path.is_dir() and str(path.resolve()) not in seen:
            seen.add(str(path.resolve()))
            for snapshot in snapshots(path):
                for link in document_links(store,snapshot,seen,records):add(link)
        else:add(file_link(store,file,source['role'],data.get('source_cif_sha256') if source['role']=='Кристалл' else None,records))
    # Field/orbital tasks reference the saved SCF folder.
    folder=data.get('folder')
    if folder and Path(folder).is_dir() and str(Path(folder).resolve()) not in seen:
        seen.add(str(Path(folder).resolve()))
        for snapshot in snapshots(folder):
            for link in document_links(store,snapshot,seen,records):add(link)
    return result

def save_links(store,folder,links):
    from .project_store import atomic_json,paths
    folder=Path(folder)
    if not folder.is_dir():return
    data={'schema':1,'geometries':links}
    atomic_json(folder/'project-geometry.json',paths(data,store.root,Path('.')))

def calculation_links(store,folder,records=None):
    from .project_store import paths
    folder=Path(folder);file=folder/'project-geometry.json';records=registry(store,True) if records is None else records
    if file.exists():
        try:
            data=paths(json.loads(file.read_text(encoding='utf8')),Path('.'),store.root)
            links=data['geometries']
            # Keep stable identity, even when the original input has been deleted.
            if links:
                restored=[]
                for link in links:
                    current=file_link(store,link.get('path'),link.get('role','Геометрия'),link.get('sha256'),records)
                    restored.append(current or link)
                return restored
        except (OSError,ValueError,KeyError):pass
    links=[];data=list(snapshots(folder))
    for snapshot in data:
        for link in document_links(store,snapshot,records=records):
            if not any(r['id']==link['id'] and r['role']==link['role'] for r in links):links.append(link)
    if not links:
        # Old results can lack a filename yet retain exact calculation geometry.
        # Expose an explicitly derived XYZ, never invent an original CIF.
        for snapshot in data:
            molecule=snapshot.get('molecule');h=snapshot.get('hirshfeld',{})
            if isinstance(molecule,dict):elements=molecule.get('elements');xyz=molecule.get('xyz',molecule.get('xyz_a'))
            else:elements=h.get('elements');xyz=h.get('source_geometry_a',h.get('geometry_a'))
            if elements and xyz is not None and len(elements)==len(xyz):
                import numpy as np
                xyz=np.asarray(xyz,float)
                if xyz.shape!=(len(elements),3) or not np.isfinite(xyz).all():continue
                file=store.root/'jobs'/(folder.name+'-saved-geometry.xyz');file.write_text(str(len(elements))+'\nDerived from saved calculation '+folder.name+'\n'+'\n'.join(e+' '+' '.join(f'{v:.15g}' for v in row) for e,row in zip(elements,xyz))+'\n',encoding='utf8')
                link=file_link(store,file,'Сохранённая расчётная геометрия',records=records);link['derived_from']=str(folder);links=[link];break
    if links:save_links(store,folder,links)
    return links
