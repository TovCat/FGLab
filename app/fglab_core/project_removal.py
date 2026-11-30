"""Project-scoped CIF cascade, including legacy, failed and derived jobs."""
from pathlib import Path
import hashlib,json,os,shutil,uuid

META=('project-geometry.json','summary.json','summary.partial.json','framework.partial.json','input.json','settings.json')


def objects(folder,root):
    from .project_store import paths
    for name in META:
        p=folder/name
        if not p.is_file() or p.is_symlink():continue
        try:
            value=json.loads(p.read_text(encoding='utf8'))
            if isinstance(value,dict):yield paths(value,Path('.'),root)
        except (OSError,ValueError):continue


def strings(value):
    if isinstance(value,str):yield value
    elif isinstance(value,dict):
        for v in value.values():yield from strings(v)
    elif isinstance(value,list):
        for v in value:yield from strings(v)


def canonical(path):
    try:return os.path.normcase(str(Path(path).resolve()))
    except (OSError,ValueError):return ''


def cif_plan(store,path):
    root=store.root;target=Path(path).resolve()
    if target.suffix.lower()!='.cif':raise ValueError('Каскадное удаление предназначено для CIF.')
    geometries=store.geometries(include_missing=True)
    row=next((r for r in geometries if canonical(r['path'])==canonical(target)),None)
    if row is None:raise ValueError('CIF не принадлежит текущему проекту.')
    sha=row['sha256'];gid=row['id'];inputs=[]
    # One catalogue identity can have several byte-identical imported copies.
    for item in store.inputs():
        p=Path(item['path'])
        if p.suffix.lower()=='.cif' and hashlib.sha256(p.read_bytes()).hexdigest()==sha:inputs.append(p)
    if any(not p.is_relative_to(root/'inputs') for p in inputs):raise ValueError('Некорректная папка геометрии проекта.')
    all_folders=[p for p in (root/'results').iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(('_','.'))]
    data={p:list(objects(p,root)) for p in all_folders};known={canonical(target),*[canonical(p) for p in inputs]};affected=set();known_dirs=set()
    def associated(values):
        for value in values:
            links=value.get('geometries') or []
            if any(isinstance(link,dict) and (link.get('id')==gid or link.get('sha256')==sha) for link in links):return True
            if value.get('source_cif_sha256')==sha:return True
            for text in strings(value):
                key=canonical(text)
                if key in known or any(key.startswith(d+os.sep) for d in known_dirs):return True
        return False
    # Follow references to an SCF, surface or any other already affected result.
    while True:
        new={p for p,values in data.items() if p not in affected and associated(values)}
        if not new:break
        affected.update(new);known.update(canonical(p) for p in new);known_dirs.update(canonical(p) for p in new)
    jobs=[]
    for p in (root/'jobs').iterdir():
        if p.is_symlink():continue
        if p.is_dir() and associated(objects(p,root)):jobs.append(p)
    return {'geometry_id':gid,'sha256':sha,'target':target,'inputs':sorted(inputs),'calculations':sorted(affected),'jobs':sorted(jobs)}


def remove_cif(store,path,document):
    from .project_store import atomic_json,paths
    from .project_inventory import without_references
    plan=cif_plan(store,path);cleaned=document
    for target in [plan['target'],*plan['inputs'],*plan['calculations'],*plan['jobs']]:cleaned=without_references(cleaned,target)
    index=store.root/'geometry-index.json';manifest=store.manifest;backup={p:p.read_bytes() if p.exists() else None for p in (index,manifest)}
    old=paths(json.loads(index.read_text(encoding='utf8')),Path('.'),store.root)
    old['geometries']=[r for r in old.get('geometries',[]) if r.get('id')!=plan['geometry_id']]
    staging=store.root/'.deleted'/uuid.uuid4().hex;staging.mkdir(parents=True);moved=[]
    try:
        for i,target in enumerate([*plan['inputs'],*plan['calculations'],*plan['jobs']]):
            held=staging/str(i);target.rename(held);moved.append((target,held))
        atomic_json(index,paths(old,store.root,Path('.')));store._geometry_hashes={};store.write(cleaned)
    except BaseException:
        for target,held in reversed(moved):held.rename(target)
        for p,data in backup.items():
            if data is None:p.unlink(missing_ok=True)
            else:p.write_bytes(data)
        shutil.rmtree(staging,ignore_errors=True);raise
    shutil.rmtree(staging)
    # Remove empty import buckets, leaving unrelated files untouched.
    for p in plan['inputs']:
        try:p.parent.rmdir()
        except OSError:pass
    try:staging.parent.rmdir()
    except OSError:pass
    return store.read()
