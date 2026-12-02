"""Detached molecule preparation and result reads. No UI or engine invocation."""
import copy
import json
import math
import os
from pathlib import Path
import shutil
import uuid



def read_source_snapshot(path):
    from geometry_editor.io import load_file
    molecules,_=load_file(path)
    if len(molecules)!=1:
        raise ValueError('Файл содержит несколько молекул. Выберите нужную в 3D-редакторе и нажмите «К расчёту».')
    return molecules[0].data()


def ensure_project_manifest(store):
    if store.manifest.exists():return
    from fglab_core.models import Settings
    from fglab_core.projects import project_document
    store.write(project_document(Settings(project_name='FGLab',output=str(store.root/'results'))))




def persist_calculation(plan, store):
    """One ordered write after explicit Run, preserving the existing formats."""
    from geometry_editor.model import Molecule
    from geometry_editor.io import save_project
    from fglab_core.project_store import atomic_json
    from fglab_core.project_geometry import file_link
    data = copy.deepcopy(plan['request'])
    job = store.job()
    reference = copy.deepcopy(data.get('geometry_reference'))
    existing = next((row for row in store.geometries()
                     if row['id'] in (reference or {}).get('geometry_ids', [])), None)
    if existing:
        owned = Path(existing['path'])
        link = file_link(store, owned, 'Молекула')
    else:
        source = job/'geometry.fgeom'
        save_project(Molecule.from_data(plan['snapshot']), source)
        owned = store.import_input(source)
        link = file_link(store, owned, 'Молекула')
        source.unlink()
    data['molecule']['source'] = str(owned)
    for settings in [data['settings'],*[r['settings'] for r in data['properties']]]:
        for key in ('embedding_cif','nmr_reference_file'):
            if settings.get(key) and Path(settings[key]).is_file():settings[key]=str(store.import_input(settings[key]))
    data['geometry_reference'] = reference or {'category': 'input', 'geometry_ids': [link['id']], 'variant_id': None}
    atomic_json(job/'request.json', data)
    ensure_project_manifest(store)
    return {'request': str(job/'request.json'), 'log': str(job/'process.log'),
            'source': str(owned), 'geometry_id': link['id'], 'project': store.identity}


def read_result(folder, original=None):
    from fglab_core.orca_policy import require_molecular_result
    from fglab_core.result_capabilities import capabilities
    from geometry_editor.model import Molecule
    import numpy as np
    folder = Path(folder).resolve()
    from fglab_core.result_models import read_summary
    summary = read_summary(folder)
    require_molecular_result(summary)
    if (folder/'optimization-history.jsonl').is_file():
        from fglab_core.optimization_history import load
        summary['optimization_history'] = load(folder)
    elements = summary['elements']
    xyz = np.asarray(summary['geometry_a'], dtype=float)
    if not elements or xyz.shape != (len(elements), 3) or not np.isfinite(xyz).all():
        raise ValueError('Результат содержит некорректные координаты.')
    m = Molecule.from_data(original) if original else Molecule()
    if m.elements == elements:
        for atom, point in zip(m.atoms, xyz):
            atom.xyz = point.tolist()
    else:
        m = Molecule()
        for element, point in zip(elements, xyz):
            m.add_atom(element, point)
        # Existing editor geometry importer preserves its established bond
        # inference for coordinate-only ORCA results.
        m.perceive_connectivity()
    m.name = str(summary.get('molecule', folder.name))
    settings = summary.get('settings', {})
    m.charge = int(settings.get('charge', 0))
    m.multiplicity = int(settings.get('multiplicity', 1))
    m.validate()
    ir = summary.get('ir')
    if not ir and (folder/'ir.json').is_file():
        ir = json.loads((folder/'ir.json').read_text(encoding='utf8'))
    curve = None
    if ir:
        frequencies=np.asarray(ir['frequencies_cm1'],float)
        intensities=ir.get('intensities_kmmol')
        if frequencies.ndim!=1 or not np.isfinite(frequencies).all():raise ValueError('Некорректные частоты ИК.')
        if intensities is not None:
            intensity=np.asarray(intensities,float)
            if intensity.shape!=frequencies.shape or not np.isfinite(intensity).all():raise ValueError('Некорректные интенсивности ИК.')
    if ir and ir.get('intensities_kmmol') is not None and any(f > 0 for f in ir.get('frequencies_cm1', [])):
        from fglab_core.spectra import ir_curve
        curve = ir_curve(ir['frequencies_cm1'], ir['intensities_kmmol'])
    from fglab_core.result_models import stamp
    revision = stamp(folder)
    return {'folder': str(folder), 'revision': revision, 'summary': summary, 'molecule': m,
            'capabilities': capabilities(summary, folder), 'ir_curve': curve,
            'rows': result_rows(summary),'ir_data':ir}


def result_rows(summary):
    """All scalar observables remain accessible, without dumping huge arrays."""
    rows = []
    def visit(value, prefix='', depth=0):
        if depth > 12:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                visit(item, (prefix+' / ' if prefix else '')+str(key), depth+1)
        elif isinstance(value, list):
            if len(value) <= 12 and all(isinstance(v, (int, float)) for v in value):
                rows.append((prefix, ', '.join(f'{v:.4f}' for v in value)))
        elif value is not None:
            precision=10 if prefix.endswith('energy_hartree') else 4
            text = f'{value:.{precision}f}' if isinstance(value, float) and math.isfinite(value) else str(value)
            rows.append((prefix, text[:2000]))
    visit(summary)
    return tuple(rows)


def import_calculation(folder, store, cancel):
    """Stage copies under jobs; only a complete directory enters results.

    Reuses the production path/identity/link rules. An imported result without
    its original input gets an explicitly labelled saved geometry, not an
    invented original CIF or a different project's live editor snapshot.
    """
    from geometry_editor.io import save_project,load_file
    from fglab_core.project_store import atomic_json,paths
    from fglab_core.project_geometry import file_link,calculation_links
    from fglab_core.projects import project_name
    def check():
        if cancel.is_set(): raise InterruptedError('Импорт отменён.')
    check()
    folder=Path(folder).resolve()
    result=read_result(folder)
    check()
    if folder.is_relative_to(store.root/'results'):
        target=folder
    else:
        staging=store.job()/'import-pending'
        target=store.root/'results'/(project_name('',folder.name)+'-'+uuid.uuid4().hex[:8])
        def copy_file(source,destination):
            check()
            with open(source,'rb') as reader,open(destination,'wb') as writer:
                while True:
                    check()
                    data=reader.read(1024*1024)
                    if not data:break
                    writer.write(data)
            shutil.copystat(source,destination)
            return destination
        try:
            shutil.copytree(folder,staging,copy_function=copy_file)
            for file in staging.rglob('*.json'):
                check()
                try:
                    data=json.loads(file.read_text(encoding='utf8'))
                    updated=paths(data,folder,target)
                    if updated!=data:atomic_json(file,updated)
                except (ValueError,UnicodeError):continue
            check()
            os.replace(staging,target)
        finally:
            if staging.exists():shutil.rmtree(staging)
    links=calculation_links(store,target)
    link=next((r for r in links if r.get('available') and Path(r['path']).suffix.lower() in
               ('.fgeom','.xyz','.cif','.mol2','.mol','.sdf')),None)
    snapshot=None
    if link:
        molecules,_=load_file(link['path'])
        candidates=[m for m in molecules if m.elements==result['molecule'].elements]
        if len(candidates)==1:snapshot=candidates[0].data()
        # A multicomponent CIF can contain several identical molecules: do not
        # silently associate the calculation with its first extracted species.
    if snapshot is None:
        source=store.job()/'saved-geometry.fgeom'
        save_project(result['molecule'],source)
        link=file_link(store,source,'Сохранённая расчётная геометрия')
        link['derived_from']=str(target)
        store.bind_result(target,[*links,link])
        snapshot=result['molecule'].data()
    ensure_project_manifest(store)
    return str(target),link['id'],snapshot

class SourceCatalog:
    """Bounded detached import cache, keyed by the current file revision."""
    def __init__(self):
        from collections import OrderedDict
        from threading import RLock
        self.rows=OrderedDict();self.lock=RLock()
    def snapshots(self,path):
        p=Path(path);stat=p.stat();key=(str(p),stat.st_size,stat.st_mtime_ns)
        with self.lock:
            if key in self.rows:
                value=self.rows.pop(key);self.rows[key]=value;return value[0]
        from geometry_editor.io import load_file
        molecules,_=load_file(p);data=[m.data() for m in molecules];cost=sum(len(json.dumps(m))*4 for m in data)
        with self.lock:
            for old in list(self.rows):
                if old[0]==key[0]:self.rows.pop(old)
            while self.rows and (len(self.rows)>=32 or sum(v[1] for v in self.rows.values())+cost>64*1024**2):self.rows.popitem(last=False)
            if cost<=64*1024**2:self.rows[key]=(data,cost)
        return data
    def catalog(self,records):
        rows=[]
        for row in records:
            if Path(row['path']).suffix.lower() not in ('.fgeom','.xyz','.cif','.mol2','.mol','.sdf'):continue
            try:snapshots=self.snapshots(row['path'])
            except (OSError,ValueError,ImportError,RuntimeError):snapshots=[None] # Report invalid data on selection.
            for index,snapshot in enumerate(snapshots):
                key=row['id'] if index==0 else row['id']+'#molecule='+str(index)
                name=row['name']+(f' - молекула {index+1}' if len(snapshots)>1 else '')
                rows.append(dict(row,key=key,name=name,geometry_id=row['id'],molecule_index=index,snapshot=snapshot))
        return rows

def analysis_result_row(record):
    """Use the state actually calculated, not an excited root on its geometry alone."""
    import re
    from fglab_core.molecule_context import metadata
    data=record.get('_metadata') or metadata(record['folder'])
    settings=data.get('settings') or {}
    identity=data.get('method_identity') or {}
    charge=settings.get('charge',data.get('charge'))
    multiplicity=settings.get('multiplicity',data.get('multiplicity'))
    excited=data.get('excited_optimization') or {}
    state=data.get('electronic_state') or excited.get('electronic_state')
    if not state and data.get('calculation')=='excited_opt' and settings.get('excited_root'):
        family={'singlet':'S','triplet':'T'}.get(settings.get('excited_spin'))
        if family:state=family+str(settings['excited_root'])
    state=str(state or '').strip()
    if state.casefold() in ('','s0','ground','ground state','ground scf','основное состояние'):
        state=''
    # Spin of the reported spin-pure TD root can differ from its SCF reference.
    if re.fullmatch(r'[ST][1-9]\d*',state):multiplicity=1 if state[0]=='S' else 3
    try:charge=f'{int(charge):+d}' if int(charge) else '0'
    except (ValueError,TypeError):charge='—'
    state_text=f'q={charge} · 2S+1={multiplicity if multiplicity is not None else "—"}'
    if state:state_text+=' · '+state
    theory=(identity.get('method') or settings.get('functional') or '—')+' / '+(identity.get('basis') or settings.get('basis') or '—')
    medium=settings.get('solvent') or identity.get('solvent') or '—'
    return record['name'],theory,medium,state_text
