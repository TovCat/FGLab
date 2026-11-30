"""Small workflow boundaries; numerical kernels and formats stay unchanged."""
from pathlib import Path
import hashlib,json,shutil
import numpy as np
from .models import InputError
from .project_store import atomic_json
from .projects import create_result_folder,project_name

def prepare_atomic_references(data,log=print):
    """Server-only quantum preparation; NO surface construction here."""
    from .crystal import read_crystal
    from .hirshfeld import atomic_density
    from .catalog import basis_name
    from .orca_runtime import discover
    c=read_crystal(data['cif'],data.get('block',''));s=data['settings'];basis=basis_name(s['basis']);folder=create_result_folder(s['output'],'atomic_references');arrays={}
    atomic_json(folder/'input.json',data);(folder/'STATUS.txt').write_text('RUNNING')
    try:
        for e in sorted({e for species in c.species for e in species.elements}):
            log('Подготовка сферической HF-плотности: '+e);r,rho=atomic_density(e,basis,folder/'free_atoms',int(s['cores']),float(s['memory_gb']));arrays[e+'_r']=r;arrays[e+'_rho']=rho
        np.savez_compressed(folder/'atomic-references.npz',**arrays)
        summary={'format':'FGLab-atomic-references','schema_version':1,'settings':s,'basis':basis,'elements':sorted({e for species in c.species for e in species.elements}),'engine':'ORCA '+discover().version,'source_cif':data['cif'],'table_sha256':hashlib.sha256((folder/'atomic-references.npz').read_bytes()).hexdigest()}
        atomic_json(folder/'summary.json',summary);(folder/'STATUS.txt').write_text('COMPLETE');return folder
    except BaseException:(folder/'STATUS.txt').write_text('FAILED');raise

def find_atomic_references(app,data):
    from .catalog import basis_name
    from .crystal import read_crystal
    c=read_crystal(data['cif'],data.get('block',''));elements={e for s in c.species for e in s.elements};basis=basis_name(data['settings']['basis'])
    for row in app.store.calculations():
        folder=Path(row['folder'])
        if row['format']=='FGLab-atomic-references':metadata=folder/'summary.json'
        elif (folder/'atomic-references.json').is_file():metadata=folder/'atomic-references.json'
        else:continue
        meta=json.loads(metadata.read_text(encoding='utf8'))
        if meta['basis']==basis and elements<=set(meta['elements']):return str(folder)
    return None

def hirshfeld(data,log=print):
    """Only weight field, surface and contact analysis. Native prep is forbidden."""
    from .crystal import read_crystal
    from .hirshfeld import run as surface
    from .hirshfeld_cache import identity,find_latest
    c=read_crystal(data['cif'],data.get('block',''));s=dict(data['settings']);s['hirshfeld_esp']=False;refs=None
    if s.get('hirshfeld_density','thakkar')=='hf':
        source=Path(data.get('reference_folder',''));metadata=source/'atomic-references.json' if (source/'atomic-references.json').is_file() else source/'summary.json';meta=json.loads(metadata.read_text(encoding='utf8'));file=source/'atomic-references.npz'
        from .catalog import basis_name
        if meta.get('format')!='FGLab-atomic-references' or meta['basis']!=basis_name(s['basis']) or hashlib.sha256(file.read_bytes()).hexdigest()!=meta['table_sha256']:raise InputError('Несовместимые/повреждённые атомные HF-таблицы.')
        with np.load(file,allow_pickle=False) as p:refs={e:(p[e+'_r'],p[e+'_rho']) for e in meta['elements']}
    folder=create_result_folder(s['output'],project_name(data['cif'])+'_hirshfeld');shutil.copy2(data['cif'],folder/'source.cif');frozen={**data,'settings':s,'cif':str(folder/'source.cif')};atomic_json(folder/'input.json',frozen);(folder/'STATUS.txt').write_text('RUNNING')
    try:
        if refs is not None:
            np.savez_compressed(folder/'atomic-references.npz',**{e+suffix:a for e,values in refs.items() for suffix,a in zip(('_r','_rho'),values)})
            atomic_json(folder/'atomic-references.json',{**meta,'table_sha256':hashlib.sha256((folder/'atomic-references.npz').read_bytes()).hexdigest()})
        atomic_json(folder/'hirshfeld-request.json',identity(data,c));result=surface(c,int(data.get('central',0)),s,folder,log,references=refs)
        summary={'format':'FGLab-intermolecular','schema_version':1,'mode':'hirshfeld','settings':s,'source_cif':str(folder/'source.cif'),'source_cif_sha256':hashlib.sha256((folder/'source.cif').read_bytes()).hexdigest(),'central':int(data.get('central',0)),'cell_a':c.cell.tolist(),'hirshfeld':result,'execution_location':'client'}
        atomic_json(folder/'summary.json',summary);(folder/'STATUS.txt').write_text('COMPLETE');return folder
    except BaseException:(folder/'STATUS.txt').write_text('FAILED');raise
