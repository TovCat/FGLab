"""Native ORCA charges and densities for periodic electrostatics."""
from pathlib import Path
import hashlib,json,shutil
import numpy as np
import gemmi
from .models import BOHR,InputError
from .sources import normalize_source,source_label
from .project_store import atomic_json

def charges_from_result(result,method,total_charge):
    values=result.get('charges',{}).get(method)
    if values is None:raise InputError('ORCA не записала заряды '+method)
    q=np.array(values,float);drift=float(q.sum())-total_charge
    if q.shape!=(len(result['elements']),) or not np.isfinite(q).all() or abs(drift)>max(1e-4,len(q)*1e-6):raise InputError('Несогласованная сумма атомных зарядов ORCA.')
    return q,{'method':method.upper(),'engine':'ORCA native population/ESP fitting','raw_sum_charge_e':float(q.sum()),'sum_charge_e':float(q.sum()),'uniform_correction_per_atom_e':0.,'sum_residual_e':drift}

def scf_cache_key(s,settings,version):
    from .orca_input import identity,get
    payload={'engine':'ORCA','version':version,'algorithm':'ORCA-WFX-Becke-v1','geometry':s.xyz.tolist(),'elements':s.elements,'charge':s.charge,'multiplicity':s.multiplicity,'method':identity(settings),'settings':{k:get(settings,k) for k in ('mode','density_grid','cube_step_a','cube_overage_a','chelpg_step_a','chelpg_overage_a','mbis_d_convergence','charges_only')}}
    return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()

def load_result(path):
    p=Path(path)
    with np.load(p/'density.npz',allow_pickle=False) as d:result={'density_points_a':d['points_a'],'electron_weights':d['electron_weights'],'charges':d['charges'],'nuclear_charges':d['nuclear_charges']}
    result['info']=json.loads((p/'complete.json').read_text(encoding='utf8'));return result

def run_scf(s,settings,directory,cache_root,log):
    from .orca_runtime import discover
    from .orca_backend import calculate
    from .wfx_density import Density
    from .density_quadrature import integrate
    from .orca_input import get
    from .nci_fields import grid,points,write_cube
    from .memory_budget import empty
    p=Path(directory).resolve();p.mkdir(parents=True,exist_ok=True);version=discover().version;key=scf_cache_key(s,settings,version);cache=Path(cache_root)/key;source=normalize_source(settings.mode);only=get(settings,'charges_only',False)
    required=['density.npz','complete.json']+([] if only else ['Dt.cube'])
    from .scf_payload_cache import digest
    if all((cache/name).is_file() for name in required):
        try:
            metadata=json.loads((cache/'complete.json').read_text());hashes=metadata['cache_artifacts']
            if metadata['engine']=='ORCA' and all(hashes.get(n)==digest(cache/n) for n in required if n!='complete.json'):
                for n in required:shutil.copy2(cache/n,p/n)
                return load_result(p)
        except (OSError,KeyError,ValueError):pass
    result=calculate(s.elements,s.xyz,s.charge,s.multiplicity,settings,p/'quantum',log,charges=None if source=='density' else source,export=not only)
    q,charge_info=(np.empty(0),None) if source=='density' else charges_from_result(result,source,s.charge)
    xyz,w,quad=np.empty((0,3)),np.empty(0),None
    if not only:
        density=Density(Path(result['folder'])/'job.wfx');xyz,w,quad=integrate(density,settings.density_grid,log)
        origin,axes,shape=grid(s.xyz,settings.cube_step_a,settings.cube_overage_a,check_memory=False);values=empty(shape);flat=values.reshape(-1);block=density.block_size()
        import math
        for start in range(0,math.prod(shape),block):flat[start:start+block]=density.evaluate(points(origin,axes,shape,start,min(start+block,math.prod(shape))))
        write_cube(p/'Dt.cube',s.elements,s.xyz,origin,axes,values,'ORCA WFX total electron density; e/bohr^3')
    nuclear=np.array([gemmi.Element(e).atomic_number for e in s.elements],float);np.savez_compressed(p/'density.npz',points_a=xyz,electron_weights=w,charges=q,nuclear_charges=nuclear)
    if source!='density':np.savetxt(p/'charges.tsv',np.column_stack([np.arange(1,len(q)+1),q]),delimiter='\t',header='index charge_e')
    info={'engine':'ORCA','orca_version':version,'energy_hartree':result['energy_hartree'],'functional':settings.functional,'basis':settings.basis,'charge':s.charge,'multiplicity':s.multiplicity,'elements':s.elements,'geometry_a':s.xyz.tolist(),'source':source,'source_label':source_label(source),'density_quadrature':quad,'charge_diagnostics':charge_info,'cache_key':key,'method_identity':result['method_identity'],'cache_artifacts':{n:digest(p/n) for n in required if n!='complete.json'}}
    if source=='chelpg':info['chelpg']=charge_info
    atomic_json(p/'complete.json',info);cache.mkdir(parents=True,exist_ok=True)
    for n in required:shutil.copy2(p/n,cache/n)
    return load_result(p)
