"""Recover completed quantum work after a failed transport postprocessing stage."""
from pathlib import Path
import hashlib,json
import numpy as np

IGNORED={'transport_stage','project_root','output','project_name','cores','memory_gb','memory_per_core_mb','temperature_k','plane','central'}
def signature(crystal,settings):
    geometry={'cell':crystal.cell.tolist(),'species':[s.elements for s in crystal.species],'sites':[{'species':m.species,'xyz':m.xyz.tolist()} for m in crystal.instances]}
    return hashlib.sha256(json.dumps({'engine':'ORCA','algorithm':'own-basis-DIPRO-1','geometry':geometry,'settings':{k:v for k,v in settings.items() if k not in IGNORED}},sort_keys=True).encode()).hexdigest()

def recover(crystal,settings,pairs):
    root=Path(settings['output']);wanted={tuple(p['key']):p for p in pairs};expected=signature(crystal,settings)
    roots=[root]
    project=settings.get('project_root')
    if project and Path(project)/'results'!=root:roots.append(Path(project)/'results')
    candidates=[p for directory in roots if directory.is_dir() for p in directory.iterdir() if p.is_dir()]
    for folder in sorted(candidates,key=lambda p:p.stat().st_mtime_ns,reverse=True):
        try:
            old=json.loads((folder/'input.json').read_text());prepared=json.loads((folder/'prepared_transport.json').read_text());records=json.loads((folder/'couplings.partial.json').read_text())
            if {k:v for k,v in old['settings'].items() if k not in IGNORED}!={k:v for k,v in settings.items() if k not in IGNORED}:continue
            if len(records)!=len(wanted) or {tuple(r['key']) for r in records}!=set(wanted):continue
            shifts=[];sites=set()
            for r in records:
                p=wanted[tuple(r['key'])]
                if any(r[k]!=p[k] for k in ('i','j','species_i','species_j','shift')):raise ValueError('Different pair identities')
                for key in ('xyz_a','xyz_b','displacement_a'):
                    a,b=np.asarray(r[key],float),np.asarray(p[key],float)
                    if a.shape!=b.shape or not np.isfinite(a).all() or not np.allclose(a,b,atol=1e-8,rtol=0):raise ValueError('Different geometry')
                shifts.append(r['shift']);sites.update((r['i'],r['j']))
                for carrier in ('hole','electron'):
                    c=r['couplings'][carrier];v=float(c['V_signed_ev']);absolute=float(c['V_abs_ev'])
                    if not np.isfinite([v,absolute]).all() or absolute<0 or not np.isclose(abs(v),absolute,atol=1e-12,rtol=1e-8):raise ValueError('Invalid coupling')
            if prepared.get('request_signature')!=expected:continue
            for carrier in ('hole','electron'):
                values=np.asarray(prepared['lambda_ev'][carrier],float)
                if values.shape!=(len(crystal.species),) or not np.isfinite(values).all() or np.any(values<=0):raise ValueError('Invalid lambda')
                if settings.get('reorganization_method')=='four_point_crystal' and any(float(settings.get('lambda_'+c+'_ev',0))<=0 for c in ('hole','electron')):
                    site_lambda=np.asarray(prepared['lambda_site_ev'][carrier],float)
                    if site_lambda.shape!=(len(crystal.instances),) or not np.isfinite(site_lambda).all() or np.any(site_lambda<=0):raise ValueError('Invalid embedded site lambda')
                if settings.get('site_energies'):
                    energy=np.asarray(prepared['site_model']['carriers'][carrier]['energies_ev'],float)
                    if energy.shape!=(len(crystal.instances),) or not np.isfinite(energy).all():raise ValueError('Invalid site energies')
            if bool(prepared['site_model'] is not None)!=bool(settings.get('site_energies',False)):continue
            return {'folder':str(folder),'prepared':prepared,'records':records}
        except (OSError,ValueError,TypeError,KeyError,np.linalg.LinAlgError):continue
    return None
