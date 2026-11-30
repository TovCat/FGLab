"""Stable, inexpensive submission similarity; never runs scientific kernels."""
from pathlib import Path
import hashlib,json

IGNORED={'instance_id','cores','memory_gb','memory_per_core_mb','output','project_root','project_name','scf_storage'}

def signature(kind,data):
    if kind=='doctor':return None
    def digest_file(path):
        h=hashlib.sha256()
        with path.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
        return h.hexdigest()
    def clean(value,key=''):
        if isinstance(value,dict):return {k:clean(v,k) for k,v in value.items() if k not in IGNORED}
        if isinstance(value,list):return [clean(v) for v in value]
        if isinstance(value,str):
            try:
                p=Path(value)
                if p.is_file():return {'file_sha256':digest_file(p)}
                if p.is_dir() and key in {'folder','source_folder','source_surface','reference_folder'}:
                    summary=p/'summary.json'
                    return {'result_sha256':digest_file(summary)} if summary.is_file() else str(p.resolve())
            except (OSError,ValueError):pass
        return value
    if kind=='molecule':
        # Deliberately similar rather than byte-identical: same structure, task,
        # electronic model/state, medium and optimization intent. Minor property
        # options may differ; the user explicitly chooses whether to continue.
        molecule=data.get('molecule',{});settings=data.get('settings',{})
        geometry={'elements':molecule.get('elements'),'xyz_a':molecule.get('xyz_a')}
        try:
            xyz=geometry['xyz_a'];origin=xyz[0];geometry['xyz_a']=[[round(float(v)-float(origin[k]),8) for k,v in enumerate(row)] for row in xyz]
        except (IndexError,TypeError,ValueError):pass
        from .orca_input import identity
        from .molecule_settings import MoleculeSettings
        if data.get('format')=='FGLab-molecule-workflow':
            value={'kind':kind,'molecule':geometry,'optimize':data['optimize'],'settings':clean(settings),'properties':clean(data['properties'])}
            return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()).hexdigest()
        options={k:v for k,v in settings.items() if k in MoleculeSettings.__dataclass_fields__}
        intent=MoleculeSettings(**options).optimize
        value={'kind':kind,'molecule':geometry,'method':identity(settings),'calculation':settings.get('calculation'),'charge':int(settings.get('charge',0)),'multiplicity':int(settings.get('multiplicity',1)),'optimize':intent}
    else:value={'kind':kind,'data':clean(data)}
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()).hexdigest()
