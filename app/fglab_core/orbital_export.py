"""One server-side GBW→JSON conversion; no SCF or geometry change."""
from pathlib import Path
import json
from .models import InputError
from .project_store import atomic_json
from .scf_payload_cache import digest

def has_viewer_json(path):
    if not Path(path).is_file():return False
    from .orca_local_fields import first
    try:
        basis=first(path,'Molecule.Atoms.item',{}).get('Basis');mo=first(path,'Molecule.MolecularOrbitals.MOs.item',{}).get('MOCoefficients')
        return bool(basis) and bool(mo)
    except (OSError,ValueError,TypeError,AttributeError):return False

def prepare(result,log=print):
    if __import__('os').environ.get('FGLAB_CLIENT_COMPUTE')=='1':raise InputError('Конвертация GBW выполняется только сервером; локальный просмотр использует готовый JSON.')
    from .orca_backend import discover,execute
    from .orca_local_fields import first,OVERLAP_PREFIXES
    folder=Path(result['folder']);gbw=folder/'job.gbw';jsonfile=folder/'job.json';stamp=folder/'viewer-export.json'
    if not gbw.is_file():raise InputError('Не сохранён GBW для подготовки локальной визуализации.')
    gbwsha=digest(gbw)
    old={}
    if stamp.is_file():
        try:old=json.loads(stamp.read_text())
        except (ValueError,OSError):pass
    if old.get('schema')==3 and old.get('source_gbw_sha256')==gbwsha and jsonfile.is_file() and old.get('json_sha256')==digest(jsonfile):
        result['orbitals']=old['orbitals'];return old
    if old.get('source_gbw_sha256') not in (None,gbwsha) or not has_viewer_json(jsonfile):
        inst=discover();atomic_json(folder/'job.json.conf',{'MOCoefficients':True,'Basisset':True,'1elIntegrals':['S'],'JSONFormats':['json']});log('Подготовка локального просмотра: ORCA GBW → JSON (MO, basis, overlap); без SCF.');execute([inst.utility('orca_2json'),'job.gbw'],folder,'export-json.out',inst)
    if not jsonfile.is_file():raise InputError('orca_2json не создала job.json. Журнал: '+str(folder/'export-json.out'))
    if not has_viewer_json(jsonfile):
        from .orca_local_fields import first
        missing=[]
        if not first(jsonfile,'Molecule.Atoms.item',{}).get('Basis'):missing.append('Basis (Basisset=true)')
        if not first(jsonfile,'Molecule.MolecularOrbitals.MOs.item',{}).get('MOCoefficients'):missing.append('MOCoefficients')
        raise InputError('orca_2json: отсутствуют '+', '.join(missing)+'. Проверьте export-json.out и job.json.conf в '+str(folder)+'.')
    from .orca_mo_layout import inventory
    orbitals=inventory(jsonfile,result)['orbitals'];result['orbitals']=orbitals
    doc={'orbitals':orbitals,'format':'FGLab-viewer-export','schema':3,'source_gbw_sha256':gbwsha,'json_sha256':digest(jsonfile),'file':'orca_state/job.json','available':True,'contains':['MO','basis']+(['S'] if any(first(jsonfile,p) is not None for p in OVERLAP_PREFIXES) else []),'scientific_model':'native SCF spatial wavefunction; no excited-state/correlated density implied'};atomic_json(stamp,doc);return doc

def prepare_saved(folder,cores=1,memory_gb=2,memory_per_core_mb=512):
    from .orbital_store import load,save
    result=load(folder);result['viewer_export']=prepare(result);save(result,folder,prepare_viewer=False)
    summary=Path(folder)/'summary.json'
    if summary.is_file():
        from .molecule_calc import frontier_orbitals
        doc=json.loads(summary.read_text(encoding='utf8'));doc['orbitals']=frontier_orbitals(result);atomic_json(summary,doc)
    return Path(folder)
