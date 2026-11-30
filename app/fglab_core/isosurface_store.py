"""Project-owned immutable meshes, indexed by source geometry/optimized variant."""
from pathlib import Path
import hashlib,json,shutil,time,uuid,os
import numpy as np
from .project_store import atomic_json

def owner_key(panel):
    ids=[]
    row=next((r for r in panel.catalog.rows if r['path']==panel.geometry_source.get() and r['molecule_index']==panel.geometry_index.get()),None)
    if row:ids=[row['id'],panel.geometry_index.get(),panel.derivative_key.get()]
    elif panel.summary:
        from .molecule_context import geometry_key
        ids=[geometry_key(panel.summary['elements'],panel.summary['geometry_a']),panel.derivative_key.get()]
    if not ids:return None
    return hashlib.sha256(json.dumps(ids).encode()).hexdigest()[:32]
def listing(root,owner):
    if not owner:return []
    rows=[]
    for p in (Path(root)/'surfaces'/owner).glob('*/surface.json'):
        try:
            d=json.loads(p.read_text());d['directory']=str(p.parent)
            if (p.parent/'mesh.npz').is_file():rows.append(d)
        except (OSError,ValueError):continue
    return sorted(rows,key=lambda r:r['created'])
def save(root,owner,request,packet,style):
    if not owner:raise ValueError('Не определена геометрия проекта для изоповерхности.')
    root=Path(root).resolve();elements,xyz,pos,neg,normals,colors,values=packet
    spec={k:v for k,v in request.items() if k not in ('serial','folder','native')};source=Path(request['folder']).resolve();spec['source_result']=source.relative_to(root).as_posix()
    from .molecule_property_catalog import signature
    spec['electronic_state_identity']=signature({'folder':str(source)})
    from .scf_payload_cache import digest
    native=source/'orca_state/job.json'
    if not native.is_file():native=source/'orca_state/job.gbw'
    spec['wavefunction_sha256']=digest(native) if native.is_file() else None
    stamp=hashlib.sha256(json.dumps({k:v for k,v in spec.items() if k!='source_result'},sort_keys=True).encode()).hexdigest();old=next((r for r in listing(root,owner) if r.get('request_hash')==stamp),None)
    if old:return old
    ident=uuid.uuid4().hex;directory=root/'surfaces'/owner/ident;pending=directory.with_name('.'+ident);pending.mkdir(parents=True)
    try:
        np.savez_compressed(pending/'mesh.npz',elements=np.asarray(elements),geometry_a=xyz,positive=pos,negative=neg,normals=normals,values=values if values is not None else np.empty((0,)),schema=np.array(1))
        doc={'format':'FGLab-isosurface','schema':1,'id':ident,'owner':owner,'created':time.time(),'label':request['label'],'request':spec,'request_hash':stamp,'style':dict(style)};atomic_json(pending/'surface.json',doc);os.replace(pending,directory);return {**doc,'directory':str(directory)}
    finally:
        if pending.exists():shutil.rmtree(pending)
def load(row):
    from .memory_budget import load_npz_array
    file=Path(row['directory'])/'mesh.npz';arrays={k:load_npz_array(file,k) for k in ('elements','geometry_a','positive','negative','normals','values')}
    return (arrays['elements'].tolist(),arrays['geometry_a'],arrays['positive'],arrays['negative'],arrays['normals'],None,arrays['values'] if arrays['values'].size else None)
def delete(root,owner,ident):
    if not owner or len(ident)!=32 or any(c not in '0123456789abcdef' for c in ident):raise ValueError('Некорректный идентификатор поверхности.')
    directory=Path(root).resolve()/'surfaces'/owner/ident
    if directory.is_symlink():raise ValueError('Недопустимая ссылка поверхности.')
    shutil.rmtree(directory)
def update_style(row,style):
    path=Path(row['directory'])/'surface.json';doc=json.loads(path.read_text());doc['style']=dict(style);atomic_json(path,doc);row['style']=dict(style)
