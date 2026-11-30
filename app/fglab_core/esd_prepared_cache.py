"""Reuse native ES/GS Hessians including dipole derivatives for one known root.

PES identity keeps the coordinate/derivative/mode/theory contract and excludes
only temperature, contour and Fourier sampling. An approximate PES remains
labelled approximate even when ORCA reads the prepared Hessian directly.
Combined native multi-root runs are not assigned one ambiguous ES Hessian.
"""
from pathlib import Path
from dataclasses import replace
import hashlib,json,shutil
import numpy as np
from .spectroscopy_cache import contract,digest
from .project_store import atomic_json

def location(elements,xyz,s,options,files,extra):
    from .orca_runtime import discover,configuration
    state=replace(s,esd_temp_k=298.15,esd_lines='LORENTZ',esd_lorentz_fwhm_cm1=100.,esd_gauss_fwhm_cm1=588.705,esd_min_cm1=1000.,esd_max_cm1=50000.,esd_resolution_cm1=1.,esd_auto_grid=True,esd_printlevel=3,esd_printvib=False,esd_writehess=False)
    c=contract(elements,xyz,s.charge,s.multiplicity,state,{'uv':('singlet',s.esd_roots),'esd':options,'extra_files':files,'frequency_extra':extra},discover().version)
    c['prepared_pes_schema']=1
    key=hashlib.sha256(json.dumps(c,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return configuration().parent/'esd-prepared'/key,c

def load(cache,c,elements,xyz):
    path=cache/'prepared.json'
    if not path.is_file():return None
    try:
        from .vibronic_calculation import checked_hessian
        from .orca_output import read_hessian
        row=json.loads(path.read_text())
        if row['contract']!=c or not all((cache/n).is_file() and digest(cache/n)==sha for n,sha in row['files'].items()):return None
        gs=checked_hessian(cache/'GS.hess',elements,xyz);es=read_hessian(cache/'ES.hess')
        if es['elements']!=elements or not np.allclose(es['masses_u'],gs['masses_u'],atol=1e-6):return None
        return {'gs.hess':cache/'GS.hess','es.hess':cache/'ES.hess'}
    except (OSError,ValueError,KeyError):return None

def use(elements,xyz,s,options,files,extra,target,log):
    if len(options['states'])!=1:return None,None
    from .nmr_calculation import reference_lock
    cache,c=location(elements,xyz,s,dict(options),dict(files),extra)
    with reference_lock(cache.parent/(cache.name+'.lock')):
        prepared=load(cache,c,elements,xyz) if s.esd_reuse else None
        if prepared:
            # Copy under the result before releasing the cache lock: another
            # worker may refresh the cache, but never this job's dependencies.
            target=Path(target);target.mkdir(parents=True,exist_ok=True)
            for name,source in prepared.items():
                local=target/('prepared-'+name);shutil.copy2(source,local);files[name]=local
            options.update(es='es.hess',prepared=True)
            atomic_json(target/'prepared-pes.json',{'contract':c,'source':'compatible native prepared Hessians including derivatives','original_method':s.esd_method,'approximate':s.esd_method!='AH'})
            log('ESD: повторно используются нативные GS/ES гессианы и производные; координаты, корень и метод '+s.esd_method+' совпадают.')
    return cache,c

def publish(cache,c,target,elements,xyz,original_gs):
    if cache is None:return
    target=Path(target);es=target/'job.ES.hess';gs=target/'job.GS.hess'
    if not es.is_file():return
    if not gs.is_file():gs=Path(original_gs)
    from .vibronic_calculation import checked_hessian
    from .orca_output import read_hessian
    from .nmr_calculation import reference_lock
    try:
        gh=checked_hessian(gs,elements,xyz);eh=read_hessian(es)
        if eh['elements']!=elements or not np.allclose(eh['masses_u'],gh['masses_u'],atol=1e-6):return
    except (OSError,ValueError,KeyError):return
    with reference_lock(cache.parent/(cache.name+'.lock')):
        cache.mkdir(parents=True,exist_ok=True);(cache/'prepared.json').unlink(missing_ok=True)
        shutil.copy2(gs,cache/'GS.hess');shutil.copy2(es,cache/'ES.hess')
        atomic_json(cache/'prepared.json',{'contract':c,'files':{name:digest(cache/name) for name in ('GS.hess','ES.hess')}})
