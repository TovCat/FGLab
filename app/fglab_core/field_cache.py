"""Exact field-grid requests bound to the actual saved wavefunction bytes."""
from pathlib import Path
import hashlib,json,math
from .scf_payload_cache import digest

def request(folder,spacing_a,kind,spin=None,index=None):
    spacing_a=float(spacing_a)
    if not math.isfinite(spacing_a) or not .08<=spacing_a<=.5:raise ValueError('Шаг Cube: 0.08…0.5 Å.')
    folder=Path(folder);hex_step=spacing_a.hex();token=f'{spacing_a:.6g}_'+hashlib.sha256(hex_step.encode()).hexdigest()[:12]
    if kind in ('orbital-local','density-local','alpha_density-local','beta_density-local','esp-local'):
        stamp={'algorithm':'FGLab-ORCA-JSON-fields-4','kind':kind,'spacing_a_hex':hex_step,'wavefunction':{name:digest(folder/name) for name in ('wavefunction.json','orca_state/job.json')}}
        token+='_'+hashlib.sha256(json.dumps(stamp,sort_keys=True).encode()).hexdigest()[:12]
        if kind=='orbital-local':stamp.update(spin=spin,index=int(index));return folder/'orbital_cubes'/f'{spin}_{index}_{token}_local.cube',stamp
        if kind!='density-local':return folder/'fields'/(kind+'_'+token+'.cube'),stamp
        return folder/'fields'/('density_'+token),stamp
    stamp={'algorithm':'FGLab-ORCA-fields-1','kind':kind,'spacing_a_hex':hex_step,
           'wavefunction':{name:digest(folder/name) for name in ('wavefunction.json','orca_state/job.gbw')}}
    if kind=='orbital':
        stamp.update(spin=spin,index=int(index));target=folder/'orbital_cubes'/f'{spin}_{index}_{token}.cube'
    elif kind=='density_esp':target=folder/'fields'/token
    elif kind=='density-native':target=folder/'fields'/('native_density_'+token)
    else:raise ValueError('Неизвестный тип Cube.')
    return target,stamp

def marker(target):
    target=Path(target);return target.with_suffix('.cube.cache.json') if target.suffix=='.cube' else target/'field-cache.json'

def outputs(target,stamp=None):
    target=Path(target)
    if (stamp or {}).get('kind') in ('density-local','density-native'):return [target/'Dt.cube',target/'Ds.cube']
    return [target] if target.suffix=='.cube' else [target/'Dt.cube',target/'ESP.cube',target/'Ds.cube']

def cached(target,stamp):
    try:
        data=json.loads(marker(target).read_text(encoding='utf8'))
        return data.get('request')==stamp and all(p.is_file() and p.stat().st_size>0 and data.get('sha256',{}).get(p.name)==digest(p) for p in outputs(target,stamp))
    except (OSError,ValueError,TypeError,AttributeError):return False

def complete(target,stamp):
    from .project_store import atomic_json
    atomic_json(marker(target),{'request':stamp,'sha256':{p.name:digest(p) for p in outputs(target,stamp)}})
