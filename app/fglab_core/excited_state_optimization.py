"""Native S_n/T_n optimization and explicitly separated vertical/adiabatic data."""
from pathlib import Path
from dataclasses import replace
import re
import numpy as np
from .models import HARTREE_V,InputError
from .orca_output import N,num
from .project_store import atomic_json

def tracking(path,initial_root,spin):
    root=initial_root;changes=[];warnings=[];cycle=0
    with Path(path).open(encoding='utf8',errors='replace') as f:
        for line in f:
            m=re.search(r'GEOMETRY OPTIMIZATION CYCLE\s+(\d+)',line)
            if m:cycle=int(m[1])
            m=re.search(r'(?:The\s+)?IROOT\s+now\s+is\s*:?\s*(?:\.\.\.)?\s*(\d+)',line,re.I)
            if m:
                value=int(m[1])
                if value!=root:changes.append({'step':cycle,'from_root':root,'to_root':value,'spin':spin});root=value
            if re.search(r'(?:WARNING|FAILED|AMBIGUOUS|LOW OVERLAP|NOT RELIABLE|COULD NOT|CANNOT).*?(?:ROOT|FOLLOW|OVERLAP)|(?:ROOT|FOLLOW).*?(?:FAILED|NOT RELIABLE|LOW OVERLAP)',line,re.I):warnings.append(line.strip())
    return {'initial_root':initial_root,'final_root':root,'spin':spin,'changes':changes,'warnings':list(dict.fromkeys(warnings))}

def cycle_energies(path,rows,initial_root,spin):
    cycle=None;root=initial_root;ground=None;energies={};selected_spin='singlet';native_total=None;by_step={r['step']:r for r in rows}
    def finish():
        if cycle not in by_step:return
        row=by_step[cycle];row['ground_energy_hartree']=ground;row['selected_root']=root
        excitation=energies.get((spin,root))
        total=native_total if native_total is not None else ground+excitation/HARTREE_V if ground is not None and excitation is not None else None
        row['energy_hartree']=total;row['energy_kind']='excited-state total (native total or native SCF + selected TD excitation)' if total is not None else 'unavailable'
    with Path(path).open(encoding='utf8',errors='replace') as f:
        for line in f:
            m=re.search(r'GEOMETRY OPTIMIZATION CYCLE\s+(\d+)',line)
            if m:finish();cycle=int(m[1]);ground=None;energies={};native_total=None
            m=re.search(r'IROOT\s+now\s+is\s*:?\s*(?:\.\.\.)?\s*(\d+)',line,re.I)
            if m:root=int(m[1])
            if 'EXCITED STATES' in line:
                if 'TRIPLETS' in line:selected_spin='triplet'
                elif 'SINGLETS' in line:selected_spin='singlet'
            m=re.search(r'FINAL SINGLE POINT ENERGY\s+('+N+')',line)
            if m:ground=num(m[1])
            m=re.search(r'STATE\s+(\d+)\s*:\s*E=\s*'+N+r'\s*au\s+('+N+r')\s*eV',line)
            if m:energies[(selected_spin,int(m[1]))]=num(m[2])
            m=re.search(r'(?:Total energy of (?:the )?excited state|E\((?:TD-DFT|TDDFT|CIS|TDA)\))\s*[:=]\s*('+N+')',line,re.I)
            if m:native_total=num(m[1])
    finish();return rows

def coordinate_changes(elements,initial,final):
    from .docking import find_bonds
    from .pes import coordinate
    graph=[set() for _ in elements];bonds=find_bonds(elements,initial);out=[]
    def add(kind,ids):
        try:
            before=coordinate(initial,list(ids),kind);after=coordinate(final,list(ids),kind);delta=after-before
            if kind=='dihedral':delta=(delta+180)%360-180
            out.append({'kind':kind,'atoms':[int(i)+1 for i in ids],'initial':before,'final':after,'change':delta,'unit':'angstrom' if kind=='bond' else 'degree'})
        except (ValueError,FloatingPointError):pass
    for a,b in bonds:graph[a].add(int(b));graph[b].add(int(a));add('bond',(int(a),int(b)))
    for b,neighbors in enumerate(graph):
        neighbors=sorted(neighbors)
        for i,a in enumerate(neighbors):
            for c in neighbors[i+1:]:add('angle',(a,b,c))
    seen=set()
    for b,c in bonds:
        for a in graph[b]-{int(c)}:
            for d in graph[c]-{int(b),a}:
                ids=(a,int(b),int(c),d);key=min(ids,ids[::-1])
                if key not in seen:add('dihedral',ids);seen.add(key)
    return out

def run(molecule,s,folder,log,prepared_optimization=None,calculate_fn=None):
    from .orca_backend import calculate
    if calculate_fn is not None:calculate=calculate_fn
    from .orca_output import excited_states
    from .orca_trajectory import steps
    from .docking import write_xyz
    from .excited_solver import configure
    s=configure(s)
    folder=Path(folder);uv=('triplet' if s.excited_spin=='triplet' else 'singlet',s.excited_roots)
    vertical_settings=replace(s,calculation='uv',td_soc=False,optimize_geometry=False,singlets=s.excited_roots,triplets=s.excited_roots if s.excited_spin=='triplet' else 0)
    def vertical(xyz,name):
        result=calculate(molecule.elements,xyz,s.charge,s.multiplicity,vertical_settings,folder/name,log,uv=uv)
        states=[]
        for spin,count in [('singlet',vertical_settings.singlets),('triplet',vertical_settings.triplets)]:
            if count:states+=excited_states(Path(result['folder'])/'orca.out',spin,count)
        return result,states
    initial,initial_states=vertical(molecule.xyz,'initial-vertical')
    payload={'format':'FGLab-excited-optimization','schema':1,'spin':s.excited_spin,'requested_root':s.excited_root,'roots':s.excited_roots,'follow_root':s.excited_follow,'elements':molecule.elements,'initial_geometry_a':molecule.xyz.tolist(),'initial_states':initial_states,'initial_ground_energy_hartree':initial['energy_hartree'],'converged':False,'minimum_verified_by_frequencies':False,'settings':s.to_dict()}
    atomic_json(folder/'excited-optimization.partial.json',payload)
    try:optimized=calculate(molecule.elements,molecule.xyz,s.charge,s.multiplicity,s,folder/'quantum',log,optimize=True,uv=uv)
    except BaseException:
        path=folder/'quantum/orca.out'
        if path.is_file():
            payload['tracking']=tracking(path,s.excited_root,s.excited_spin);payload['history']=cycle_energies(path,steps(folder/'quantum',molecule.elements),s.excited_root,s.excited_spin)
            atomic_json(folder/'excited-optimization.partial.json',payload)
        raise
    native=Path(optimized['folder']);track=tracking(native/'orca.out',s.excited_root,s.excited_spin);history=cycle_energies(native/'orca.out',steps(native,molecule.elements),s.excited_root,s.excited_spin)
    if (folder/'input.json').is_file():
        from .molecule_checkpoint import publish
        label=('S' if s.excited_spin=='singlet' else 'T')+str(track['final_root']) if s.excited_follow and not track['warnings'] else 'ES (состояние требует проверки)'
        publish(optimized,s,folder,log,molecule.xyz,electronic_state=label)
    final,final_states=vertical(optimized['geometry_a'],'final-vertical');root=track['final_root']
    before=next((r for r in initial_states if r['spin']==s.excited_spin and r['index']==s.excited_root),None)
    after=next((r for r in final_states if r['spin']==s.excited_spin and r['index']==root),None)
    if before is None or after is None:raise InputError('Не найден выбранный корень в нативных вертикальных расчётах.')
    e0=initial['energy_hartree'];ef=final['energy_hartree'];exc_initial=e0+before['energy_ev']/HARTREE_V;exc_final=ef+after['energy_ev']/HARTREE_V
    energies={'vertical_absorption_ev':before['energy_ev'],'vertical_reverse_gap_ev':after['energy_ev'],'adiabatic_electronic_gap_ev':(exc_final-e0)*HARTREE_V,'excited_relaxation_ev':(exc_initial-exc_final)*HARTREE_V,'initial_excited_total_hartree':exc_initial,'final_excited_total_hartree':exc_final,'final_ground_total_hartree':ef}
    ground_minimum=False
    if prepared_optimization:
        import json
        prior=json.loads((Path(prepared_optimization)/'summary.json').read_text(encoding='utf8'))
        from .orca_input import identity
        ground_minimum=bool(prior.get('optimized') and not prior.get('electronic_state') and prior.get('method_identity')==identity(s) and np.allclose(prior['geometry_a'],molecule.xyz,atol=1e-7))
    if not ground_minimum:energies['initial_to_final_electronic_difference_ev']=energies.pop('adiabatic_electronic_gap_ev')
    if s.excited_spin=='singlet' and ground_minimum:energies['stokes_shift_ev']=before['energy_ev']-after['energy_ev']
    warnings=track['warnings'][:]
    if not s.excited_follow:warnings.append('FollowIRoot отключён: сохранение характера электронного состояния не гарантировано.')
    if energies['excited_relaxation_ev']<-1e-4:warnings.append('Энергия целевого возбуждённого состояния выросла: проверьте траекторию и характер корня.')
    reliable=bool(s.excited_follow and not warnings)
    payload['initial_ground_minimum_same_theory']=ground_minimum
    payload.update(final_geometry_a=optimized['geometry_a'],final_states=final_states,tracking=track,history=history,energies=energies,coordinate_changes=coordinate_changes(molecule.elements,molecule.xyz,np.asarray(optimized['geometry_a'])),converged=bool(optimized.get('optimized')),tracking_reliable=reliable,warnings=warnings,status='converged' if reliable else 'converged-needs-state-review',electronic_state=('S' if s.excited_spin=='singlet' else 'T')+str(s.excited_root))
    # An optimizer convergence is not a frequency-verified minimum and an
    # uncertain root must not be published as a validated electronic state.
    payload['validated_stationary_state']=payload['converged'] and reliable
    atomic_json(folder/'excited-optimization.json',payload)
    write_xyz(folder/'optimized.xyz',molecule.elements,optimized['geometry_a'],'FGLab '+payload['electronic_state']+' geometry; ORCA; Hessian not verified')
    for warning in warnings:log('Предупреждение возбужденного состояния: '+warning)
    # Saved orbitals/populations come from an explicit S0 single point on the
    # excited geometry, not an ambiguously labelled optimization density.
    return final,payload
