"""Observable-specific work estimates, never invented wall times or peak RAM."""
from pathlib import Path
import json
from functools import lru_cache

@lru_cache(maxsize=1)
def tables():return json.loads(Path(__file__).with_name('theory_basis_counts.json').read_text())
def estimate(kind,features,settings,options=None):
    import gemmi
    options=options or {};basis=settings.get('basis','').lower();record=tables().get(basis);elements=features.get('composition',{});nbf=None;interval=None
    if record and elements:
        numbers={str(gemmi.Element(e).atomic_number):n for e,n in elements.items()}
        if all(z in record['ao_counts'] for z in numbers):nbf=sum(n*record['ao_counts'][z] for z,n in numbers.items())
    if nbf is None and basis.startswith('ma-def2-'):
        base=tables().get(basis.replace('ma-',''));numbers={str(gemmi.Element(e).atomic_number):n for e,n in elements.items()}
        if base and all(z in base['ao_counts'] for z in numbers):
            lower=sum(n*base['ao_counts'][z] for z,n in numbers.items());interval=[lower,lower+16*sum(elements.values())]
    n=features.get('atoms',0);numeric=kind in ('vibronic','excited_opt') or kind in ('ir','gibbs') and options.get('frequency_method')=='numerical'
    nodes=[{'operation':'optimization','count':1,'scf_steps':'unknown'}] if kind=='geometry' else [{'operation':kind,'count':1}]
    if kind in ('ir','gibbs'):nodes=[{'operation':'compatible_minimum','reuse':'if exact protocol matches'},{'operation':'hessian','gradient_evaluations_approx':6*n if numeric else None,'derivative':'numerical' if numeric else 'analytic'}]
    if kind in ('ir','gibbs') and options.get('ir_thermochemistry'):
        nodes.insert(0,{'operation':'gas_minimum','count':1,'reuse':'if exact gas protocol matches'})
        nodes.append({'operation':'atomic_references','count':len(elements),'reuse':'compatible saved references'})
        if options.get('solvent','gas')!='gas':nodes.append({'operation':'solvation_single_point','count':1})
    if kind=='vibronic':
        from .spectroscopy_parameters import numbers
        try:
            selected=set(numbers(options.get('esd_states','1'),'STATES'));spectrum=options.get('esd_spectrum','both');roots=set(selected) if spectrum in ('abs','both') else set()
            if spectrum in ('fluor','both'):roots.add(int(options.get('esd_fluor_root',1)))
            ah=options.get('esd_method','VG')=='AH';count=len(roots)
            nodes=[{'operation':'ground_minimum','count':int(bool(options.get('esd_gs_optimize',True))),'reuse':'if exact protocol matches'}, {'operation':'ground_hessian','count':1}, {'operation':'vertical_td','count':1}]
            if ah:nodes.extend([{'operation':'excited_minima','count':count},{'operation':'excited_hessians','count':count,'excited_gradient_evaluations_approx':(6 if options.get('esd_es_central_diff',True) else 3)*n*count}])
            nodes.append({'operation':'esd','count':(len(selected) if ah else 1) * int(spectrum in ('abs','both'))+int(spectrum in ('fluor','both')),'method':options.get('esd_method','VG'),'internal_derivatives':'method dependent'})
        except (ValueError,TypeError):nodes=[{'operation':'esd','count':None,'note':'state selection not validated yet'}]
    if kind=='reorganization':
        carriers=2 if options.get('cycle_carriers','both')=='both' else 1
        nodes=[{'operation':'reference_and_ionic_minima','count':1+carriers,'scf_steps':'unknown'},{'operation':'unique_state_geometry_energies','count':1+3*carriers,'reuse':'minimum energies only if exact model matches'}]
        if options.get('reorganization_method')=='huang_rhys':
            nodes[1]['count']=1+2*carriers
            nodes.append({'operation':'hessians','count':1+carriers,'derivative':'method dependent'})
    if kind=='ip_ea':nodes=[{'operation':'delta_scf_states','count':3 if options.get('cycle_carriers','both')=='both' else 2},{'operation':'ionic_minima','count':(2 if options.get('cycle_carriers','both')=='both' else 1) if options.get('adiabatic',True) else 0}]
    if kind=='nmr':nodes=[{'operation':'shielding_and_reference','count':2 if options.get('nmr_reference','auto')=='auto' else 1},{'operation':'J','count':int(bool(options.get('nmr_j',False)))}]
    work='высокая' if numeric or kind in ('vibronic','reorganization') else 'умеренная'
    if nbf and nbf>1200:work='высокая'
    lower_nbf=nbf if nbf is not None else interval[0] if interval else None
    return {'class':work,'basis_functions':nbf,'basis_functions_interval':interval,'ao_source':record.get('source') if record else 'unknown / estimated' if interval else 'unknown','ao_count_is_orca_runtime_verified':False,'dense_8_matrix_lower_bound_mb':8*8*lower_nbf*lower_nbf/1024**2 if lower_nbf else None,'workflow':nodes,'wall_time_seconds':None,'peak_memory_mb':None,'calibration':'not_locally_calibrated','note':'AO из офлайн BSE (spherical); нижняя оценка плотных матриц — не пиковая память ORCA. Время и реальный пик не калиброваны.'}
