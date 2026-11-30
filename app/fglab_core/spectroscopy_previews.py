"""Reviewable native templates; dependent coordinates/hessians are placeholders."""
from dataclasses import replace
from .orca_input import render
from .spectroscopy_parameters import numbers
from .orca_esd import frequency_controls

def previews(molecule,s,resources):
    def native(state,**kw):return render(molecule.elements,molecule.xyz,s.charge,s.multiplicity,state,resources,**kw)
    state=replace(s,optimize_geometry=False,frequency_scale=1.,td_soc=False,td_cpcmeq=True);out=[]
    if s.esd_gs_optimize:out.append(('S0 Opt',native(state,optimize=True)))
    out.append(('S0 Hessian','# Replace coordinates by S0 minimum; save job.hess as gs.hess.\n'+native(state,frequency=True)))
    out.append(('Vertical TD',native(state,uv=('singlet',s.esd_roots))))
    roots=numbers(s.esd_states,'STATES') if s.esd_spectrum in ('abs','both') else []
    if s.esd_spectrum in ('fluor','both'):roots=list(dict.fromkeys(roots+[s.esd_fluor_root]))
    if s.esd_method=='AH':
        for root in roots:
            es=replace(state,calculation='excited_opt',excited_root=root,excited_roots=s.esd_roots,excited_spin='singlet',excited_follow=True)
            out.append((f'S{root} Opt',native(es,optimize=True,uv=('singlet',s.esd_roots))))
            out.append((f'S{root} Hessian','# Replace coordinates by verified ES minimum. This is not a Hessian at the S0 geometry.\n'+native(replace(es,frequency_method='numerical',freq_increment_bohr=s.esd_es_increment_bohr,freq_central_diff=s.esd_es_central_diff,freq_num_trans_invar=s.esd_es_trans_invar),frequency=True,uv=('singlet',s.esd_roots))))
    jobs=[]
    if s.esd_spectrum in ('abs','both'):jobs+=[('abs',[r]) for r in numbers(s.esd_states,'STATES')] if s.esd_method=='AH' else [('abs',numbers(s.esd_states,'STATES'))]
    if s.esd_spectrum in ('fluor','both'):jobs.append(('fluor',[s.esd_fluor_root]))
    for kind,states in jobs:
        options={'kind':kind,'states':states,'gs':'gs.hess'}
        if s.esd_method=='AH':options['es']='es.hess'
        extra=frequency_controls(s)
        if s.esd_modes and s.esd_mode_action=='REMOVE':
            import numpy as np
            degrees=3*len(molecule.elements)-(5 if np.linalg.matrix_rank(molecule.xyz-molecule.xyz.mean(axis=0),tol=1e-6)<2 else 6)
            options['modes']=[i for i in range(1,degrees+1) if i not in numbers(s.esd_modes,'MODELIST')]
        out.append((kind.upper()+' ESD '+str(states),'# Always S0 coordinates, exactly matching gs.hess; es.hess belongs only to the selected root.\n'+native(state,uv=('singlet',s.esd_roots),esd=options,frequency_extra=extra)))
    return out
