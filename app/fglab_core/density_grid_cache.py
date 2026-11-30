"""Exact reusable scalar grids, independent of isovalue and display settings."""
from pathlib import Path
import hashlib,json,shutil
import numpy as np

KEYS=('iri_exponent','iri_rho_floor','spacing_a','padding_a','rho_floor','rho_max','elf_regularizer','orbital_index','spin')

def identity(summary):
    settings=summary['settings'];values={k:str(settings.get(k,{'iri_exponent':1.1,'iri_rho_floor':5e-5,'spacing_a':.15,'padding_a':3,'rho_floor':1e-10,'rho_max':.05,'elf_regularizer':1e-5,'orbital_index':1,'spin':'alpha'}[k])) if k=='spin' else float(settings.get(k,{'iri_exponent':1.1,'iri_rho_floor':5e-5,'spacing_a':.15,'padding_a':3,'rho_floor':1e-10,'rho_max':.05,'elf_regularizer':1e-5,'orbital_index':1}[k])) for k in KEYS}
    packet={k:summary.get(k) for k in ('field','overlay','source_sha256','elements','geometry_a','algorithm_version')};packet['settings']=values
    return hashlib.sha256(json.dumps(packet,sort_keys=True,allow_nan=False).encode()).hexdigest()

def candidate(folder,summary):
    folder=Path(folder)
    return summary.get('mode')=='isosurface' and all((folder/name).is_file() for name in ('field.npy','domain-mask.npz','summary.json')) and (not summary.get('overlay') or (folder/'mapped.npy').is_file())

def grid_hashes(folder,overlay):
    """Digest grid payloads, independent of paths, meshes and display settings."""
    from .scf_payload_cache import digest
    return {name:digest(Path(folder)/name) for name in ('field.npy','domain-mask.npz')+(('mapped.npy',) if overlay else ())}


def snapshot(data,stage,cancel):
    source=data.pop('grid_source',None)
    if not source:return
    source=Path(source)
    try:
        summary=json.loads((source/'summary.json').read_text(encoding='utf-8-sig'))
        if not candidate(source,summary):return
        folder=stage/'references'/'density-grid';folder.mkdir(parents=True,exist_ok=True)
        for name in ('summary.json','field.npy','domain-mask.npz')+(('mapped.npy',) if summary.get('overlay') else ()):
            if cancel.is_set():return
            shutil.copy2(source/name,folder/name)
        data['grid_source']=str(folder);data['reused_grid_origin']=str(source)
    except (OSError,ValueError,KeyError,TypeError):return

def load(data,summary,shape,log):
    source=data.get('grid_source')
    if not source:return None
    try:
        folder=Path(source);old=json.loads((folder/'summary.json').read_text(encoding='utf-8-sig'))
        if identity(old)!=identity(summary) or not candidate(folder,old):return None
        from .memory_budget import load_npz_array
        valid=load_npz_array(folder/'domain-mask.npz','valid');values=np.load(folder/'field.npy',mmap_mode='r',allow_pickle=False);mapped=np.load(folder/'mapped.npy',mmap_mode='r',allow_pickle=False) if summary.get('overlay') else None
        if (values.shape!=tuple(shape) or valid.shape!=tuple(shape) or valid.dtype!=np.dtype(bool)
            or not np.issubdtype(values.dtype,np.floating) or (mapped is not None and
            (mapped.shape!=tuple(shape) or not np.issubdtype(mapped.dtype,np.floating)))):return None
        if old.get('grid_sha256'):
            if grid_hashes(folder,old.get('overlay'))!=old['grid_sha256']:return None
        else:
            # Older grids have no byte manifest. Refuse malformed values or
            # masks in the parts that the evaluator had marked as usable.
            for first in range(0,values.size,65536):
                q=slice(first,min(first+65536,values.size));live=valid.reshape(-1)[q]
                if not np.isfinite(values.reshape(-1)[q][live]).all():return None
                if mapped is not None and not np.isfinite(mapped.reshape(-1)[q][live]).all():return None
        log('Повторно используется сохранённая сетка свойства; строится новое изозначение.');return values,valid,mapped
    except (OSError,ValueError,KeyError,TypeError,EOFError):return None


def category_identity(summary):
    packet=dict(summary);packet['overlay']=None
    return identity(packet)
