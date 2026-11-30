"""Project-local reuse of a completed potential for the same physical request."""
from dataclasses import fields
from pathlib import Path
import hashlib,json
from .models import Settings

IGNORED={'cif','output','project_name','cores','memory_gb','cube_step_a','cube_overage_a'}

def identity(values,source=None,crystal=None):
    from .catalog import method_name,basis_name
    from .sources import normalize_source,inactive_parameters
    from .crystal import read_crystal
    from .surfaces import normalized_hkl
    values=dict(values);path=Path(source or values['cif'])
    if crystal is None:crystal=read_crystal(path,values.get('block',''),float(values.get('bond_scale',1.18)))
    defaults=Settings().to_dict();defaults.update({k:v for k,v in values.items() if k in defaults})
    # Before .24, an omitted termination policy meant an explicit numeric cut.
    if 'termination_mode' not in values:defaults['termination_mode']='manual'
    defaults['mode']=normalize_source(defaults['mode']);defaults['functional']=method_name(defaults['functional']);defaults['basis']=basis_name(defaults['basis'])
    defaults['block']=crystal.block
    defaults['molecular_states']=defaults['molecular_states'] or [[s.charge,s.multiplicity] for s in crystal.species]
    if defaults['surface']=='hkl':defaults['h'],defaults['k'],defaults['l']=normalized_hkl(defaults['h'],defaults['k'],defaults['l'])
    else:defaults['h']=defaults['k']=defaults['l']=0
    if defaults['termination_mode']=='auto':defaults['termination']=0.
    inactive=inactive_parameters(defaults['mode'])
    signature={f.name:defaults[f.name] for f in fields(Settings) if f.name not in IGNORED|inactive}
    # JSON int/float spelling must not distinguish physically equal inputs.
    for f in fields(Settings):
        if f.name in signature and f.type in (int,float):signature[f.name]=f.type(signature[f.name])
    signature['source_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    return {'schema':2,'engine':'ORCA','density_pipeline':'native-ORCA-WFX-Becke-v1','parameters':signature}

def stored_identity(folder):
    folder=Path(folder)
    marker=folder/'potential-request.json'
    if marker.is_file():
        data=json.loads(marker.read_text(encoding='utf8'))
        if data.get('schema')!=2:raise ValueError('Unknown potential request schema')
        return data
    summary=json.loads((folder/'summary.json').read_text(encoding='utf8'))
    source=folder/'input.cif'
    return identity(summary['settings'],source if source.is_file() else None)

def find_latest(store,settings):
    wanted=identity(settings.to_dict());candidates=[]
    for record in store.calculations():
        if record['kind']!='potential' or record['status'] not in ('CONVERGED','COMPLETE','COMPLETED'):continue
        folder=Path(record['folder'])
        try:
            summary=json.loads((folder/'summary.json').read_text(encoding='utf8'))
            if not summary.get('convergence',{}).get('converged',False) or stored_identity(folder)!=wanted:continue
            from .maps import PotentialMap
            PotentialMap.load(folder) # Never reuse an absent or corrupt field.
            candidates.append((max((folder/'summary.json').stat().st_mtime,(folder/'potential.npz').stat().st_mtime),folder))
        except (OSError,ValueError,KeyError,TypeError):continue
    return max(candidates,key=lambda row:(row[0],str(row[1])))[1] if candidates else None
