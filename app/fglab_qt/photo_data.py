"""Detached project reads for the Qt photophysics workspace."""
import copy
from pathlib import Path
from fglab_core.photophysics_model import create,merge,load,check
from fglab_core.photophysics_geometry import ground_variant,seed,optimized

def catalog(store,cancel):
    from fglab_core.molecule_io import load_molecules
    rows=[]
    for row in store.geometries():
        if cancel.is_set():break
        try:
            molecules=load_molecules(row['path'])
            for index,molecule in enumerate(molecules):rows.append({**row,'index':index,'caption':row['name']+(f' · {index+1}' if len(molecules)>1 else '')})
        except (OSError,ValueError,IndexError):continue
    return rows

def variants(store,row):
    from fglab_core.molecule_variants import choices
    from fglab_core.molecule_context import geometry_key
    from fglab_core.molecule_io import load_molecules
    records=[r for r in store.calculations() if row['id'] in r.get('geometry_context',{}).get('geometry_ids',[])]
    if Path(row['path']).suffix.lower()=='.cif':
        m=load_molecules(row['path'])[row['index']];key=geometry_key(m.elements,m.xyz)
        records=[r for r in records if not r.get('geometry_context',{}).get('input_geometry_key') or r['geometry_context']['input_geometry_key']==key]
    return [r for r in choices(records,store.root) if r['id']=='input' or ground_variant(r)],records

def context(store,row,variant,studies,settings,cancel):
    from fglab_core.photophysics_project import geometry_context
    from fglab_core.photophysics_workflow import settings_for
    from fglab_core.molecule_context import metadata
    from fglab_core.molecule_variants import matches
    from fglab_core.photophysics_import import import_result
    molecule,binding=geometry_context(store,row['path'],row['index'],variant)
    binding['ground_optimized']=bool(variant and ground_variant(variant))
    study=next((copy.deepcopy(s) for s in studies.values() if s.get('binding',{}).get('key')==binding['key']),None)
    if study is None:
        data=copy.deepcopy(settings)
        if binding['ground_optimized']:data.update(metadata(variant['record']['folder'])['settings'])
        data.update(charge=binding['charge'],multiplicity=binding['multiplicity']);data=settings_for(data,molecule).to_dict()
        study=create(molecule,data,molecule.name);study['binding']=binding
        if binding['ground_optimized']:seed(study,variant['record'])
    else:study['binding'].update(binding)
    errors=[]
    if optimized(study):
        _,records=variants(store,row);seen=study.setdefault('auto_project_imports',{})
        for record in sorted(records,key=lambda r:Path(r['folder']).stat().st_mtime_ns):
            if cancel.is_set():break
            if record['kind']!='molecule' or not matches(record,binding['variant_id']):continue
            folder=Path(record['folder'])
            try:
                data=metadata(folder);stamp=(folder/'summary.json').stat().st_mtime_ns
                if seen.get(str(folder))==stamp or data.get('optimized') or data.get('photophysics',{}).get('study_id')==study['id']:continue
                if not any(data.get(k) for k in ('excited_states','ir','vibronic','excited_optimization')):continue
                study=import_result(study,folder,cancel);study.setdefault('auto_project_imports',{})[str(folder)]=stamp;seen=study['auto_project_imports']
            except (OSError,ValueError,KeyError) as error:errors.append(str(error))
    return study,errors

def checkpoints(store,studies,seen,cancel):
    result=copy.deepcopy(studies);stamps=dict(seen)
    for path in (store.root/'results').glob('*/study.json'):
        if cancel.is_set():break
        stamp=(path.stat().st_mtime_ns,path.stat().st_size)
        if stamps.get(str(path))==stamp:continue
        data=load(path)
        if data['id'] in result:result[data['id']]=merge(result[data['id']],data)
        stamps[str(path)]=stamp
    return result,stamps
