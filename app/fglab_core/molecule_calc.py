"""Molecular workflows: native ORCA calculations and FGLab postprocessing."""
from pathlib import Path
import csv,json,time,traceback
import numpy as np
from .models import InputError,HARTREE_V
from .molecule_settings import MoleculeSettings,CALCULATIONS,SOLVENTS
from .projects import create_result_folder,project_name
from .task_messages import event,WRITE_LOCK
from .project_store import atomic_json


def frontier_orbitals(result):
    from .frontier import somo_orbitals
    orbitals=result.get('orbitals',{})
    if not orbitals:raise InputError('ORCA не записала энергии орбиталей.')
    for spin in ('alpha','beta'):
        o=orbitals[spin];energies=o['energies_hartree'];n=o['occupied']
        if n:o.update(homo_hartree=energies[n-1],homo_ev=energies[n-1]*HARTREE_V)
        if n<len(energies):o.update(lumo_hartree=energies[n],lumo_ev=energies[n]*HARTREE_V)
        if 0<n<len(energies):o['gap_ev']=(energies[n]-energies[n-1])*HARTREE_V
    orbitals['somo']=somo_orbitals(orbitals)
    return orbitals

def broaden_spectrum(states,width):
    """Gaussian FWHM in eV; only spin-allowed singlet oscillator strengths."""
    energies=[s['energy_ev'] for s in states]
    axis=np.linspace(max(.01,min(energies)-1),max(energies)+1,3000);intensity=np.zeros_like(axis)
    sigma=width/(2*np.sqrt(2*np.log(2)))
    for s in states:
        if s['spin']=='singlet':intensity+=s['oscillator_strength']*np.exp(-.5*((axis-s['energy_ev'])/sigma)**2)/(sigma*np.sqrt(2*np.pi))
    return axis,intensity


def run(molecule,settings,log=print,geometry_reference=None,prepared_optimization=None):
    from dataclasses import replace
    from .orca_backend import calculate
    from .docking import write_xyz
    from .molecular_properties import observables,vibrations,charge_cycles,polarizability
    settings.validate(molecule)
    folder=create_result_folder(settings.output,project_name(molecule.source,settings.project_name)+'_molecule').resolve()
    status=folder/'STATUS.txt';status.write_text('RUNNING\n');started=time.time();original_log=log;checkpoint=None;result=None
    with (folder/'run.log').open('w',encoding='utf8',buffering=1) as journal:
        def log(message):
            with WRITE_LOCK:journal.write(str(message)+'\n');original_log(str(message))
        try:
            from . import __version__
            log('Результаты молекулы: '+str(folder))
            atomic_json(folder/'input.json',{'format':'FGLab-molecule','schema_version':2,'molecule':molecule.to_dict(),'settings':settings.to_dict(),'geometry_reference':geometry_reference})
            write_xyz(folder/'input.xyz',molecule.elements,molecule.xyz,'FGLab input; angstrom')
            if settings.calculation in ('nmr','excited_opt','vibronic','epr'):
                if settings.calculation in ('vibronic','epr'):
                    if settings.calculation=='vibronic':
                        from .vibronic_calculation import run as scenario
                        result,payload=scenario(molecule,settings,folder,log,prepared_optimization)
                    else:
                        from .epr_calculation import run as scenario
                        result,payload=scenario(molecule,settings,folder,log)
                    property_key=settings.calculation;optimized=payload.get('ground_minimum_confirmed',False)
                elif settings.calculation=='nmr':
                    from .nmr_calculation import run as scenario
                    result,payload=scenario(molecule,settings,folder,log);property_key='nmr';optimized=False
                else:
                    from .excited_state_optimization import run as scenario
                    result,payload=scenario(molecule,settings,folder,log,prepared_optimization);property_key='excited_optimization';optimized=payload['validated_stationary_state']
                summary={'format':'FGLab-molecule-result','schema_version':2,'version':__version__,'engine':'ORCA '+result.get('version',''),'calculation':settings.calculation,'settings':settings.to_dict(),'energy_hartree':payload.get('energies',{}).get('final_excited_total_hartree',result['energy_hartree']),'elements':molecule.elements,'geometry_a':result['geometry_a'],'optimized':optimized,'optimization':{'kind':'excited' if settings.calculation=='excited_opt' else 'none','engine':'ORCA','electronic_state':payload.get('electronic_state')},'memory_policy':result['resources'],'method_identity':result['method_identity'],'molecule':molecule.name,'source':molecule.source,'cif_import':molecule.disorder_info,property_key:payload,'warnings':payload.get('warnings',[])}
                if settings.calculation=='excited_opt':summary.update(electronic_state=payload['electronic_state'],energy_kind='excited-state electronic total',observables_state='S0 reference at excited-state geometry',observables_energy_hartree=result['energy_hartree'])
                if prepared_optimization and settings.calculation in ('epr','nmr'):summary['source_folder']=str(prepared_optimization)
                if settings.calculation=='vibronic' and optimized:
                    from .geometry_optimization import conditions,grid
                    summary['optimization'].update(kind='optimized',conditions=conditions(settings,grid(settings)),convergence=settings.opt_convergence)
                observables(result,folder,summary,log)
                summary['elapsed_seconds']=time.time()-started;atomic_json(folder/'summary.json',summary);write_results(folder,summary);status.write_text('COMPLETE\n');log('MOLECULE_DONE '+str(folder));event(log,'finish',status='completed',message='Расчёт ORCA завершён.')
                return folder
            field=None;embedding=None
            if settings.calculation=='reorganization' and settings.reorganization_method=='four_point_crystal':
                from .crystal_embedding import prepare
                molecule,embedding=prepare(molecule,settings,folder,log);field=embedding['charges_q_xyz_bohr']
            thermochemistry=settings.calculation=='gibbs' or settings.calculation=='ir' and settings.ir_thermochemistry
            actual=replace(settings,solvent='gas') if thermochemistry else settings
            if settings.calculation=='pes':
                from .pes import run_scan
                pes,xyz=run_scan(molecule,actual,folder,log)
                summary={'format':'FGLab-molecule-result','schema_version':2,'version':__version__,'engine':'ORCA','calculation':'pes','settings':settings.to_dict(),'energy_hartree':min(pes['energies_hartree']),'elements':molecule.elements,'geometry_a':xyz.tolist(),'optimized':False,'molecule':molecule.name,'source':molecule.source,'pes':pes}
                return complete_scan(folder,status,summary,started,log)
            event(log,'phase',phase='optimize' if settings.optimize else 'scf',message='ORCA: '+CALCULATIONS[settings.calculation])
            from .geometry_optimization import grid,conditions,candidate
            requested_grid=grid(actual);cached=None
            if prepared_optimization and field is None and settings.optimize:
                source=Path(prepared_optimization);saved=json.loads((source/'summary.json').read_text());previous=saved.get('optimization',{})
                from .orca_optimization import satisfies
                if saved.get('optimized') and previous.get('conditions')==conditions(actual,requested_grid) and satisfies(previous.get('convergence'),settings.opt_convergence):
                    cached={'kind':'reused','source':str(source),'geometry_a':np.asarray(saved['geometry_a'])}
                    log('Мастер: повторная оптимизация не нужна; уровень, состояние, среда и критерии совпадают.')
            if cached is None:cached=candidate(molecule,actual,requested_grid,log)
            if cached and cached['kind']=='reused' and settings.calculation=='orbitals':
                import shutil
                source=Path(cached['source']);source=source if source.is_absolute() else Path(settings.project_root)/source
                previous=json.loads((source/'summary.json').read_text(encoding='utf8'))
                if np.allclose(previous['geometry_a'],cached['geometry_a'],atol=1e-8) and (source/'orca_state/job.gbw').is_file():
                    for name in ('wavefunction.json','optimized.xyz','optimization-history.jsonl'):
                        if (source/name).is_file():shutil.copy2(source/name,folder/name)
                    for name in ('orca_state','native-optimization'):
                        if (source/name).is_dir():shutil.copytree(source/name,folder/name)
                    previous.update(settings=settings.to_dict(),calculation='orbitals',source_folder=str(source),elapsed_seconds=time.time()-started)
                    atomic_json(folder/'summary.json',previous);write_results(folder,previous);status.write_text('COMPLETE\n');log('Оптимизация и SCF повторно не выполнялись: все параметры совпадают.');log('MOLECULE_DONE '+str(folder));return folder
            do_optimize=settings.optimize and not (cached and cached['kind']=='reused')
            initial=cached['geometry_a'] if cached else molecule.xyz
            native_uv=('triplet' if settings.triplets else 'singlet',max(settings.singlets,settings.triplets)) if settings.calculation=='uv' else None
            optimize_in_property=do_optimize and settings.calculation!='orbitals'
            if optimize_in_property:
                result=calculate(molecule.elements,initial,settings.charge,settings.multiplicity,actual,folder/'quantum-opt',log,optimize=True,point_charges=field,export=False)
                from .molecule_checkpoint import publish
                checkpoint=publish(result,actual,folder,log,initial);initial=np.asarray(result['geometry_a'])
                from .optimization_history import import_orca
                import_orca(folder/'quantum-opt',folder,'neutral',settings,result)
            result=calculate(molecule.elements,initial,settings.charge,settings.multiplicity,actual,folder/'quantum',log,optimize=do_optimize and not optimize_in_property,frequency=settings.calculation in ('ir','gibbs'),charges=settings.charge_method if settings.calculation=='charges' else None,polarizability=settings.calculation=='polarizability',point_charges=field,export=True,uv=native_uv if not do_optimize or optimize_in_property else None)
            xyz=np.asarray(result['geometry_a']);optimization={'kind':('reused' if cached and cached['kind']=='reused' else 'optimized') if settings.optimize else 'none','engine':'ORCA','convergence':settings.opt_convergence,'method_identity':result['method_identity'],'conditions':conditions(actual,requested_grid)}
            if cached:optimization['source']=cached['source']
            if do_optimize and not optimize_in_property:
                from .optimization_history import import_orca
                import_orca(folder/'quantum',folder,'neutral',settings,result)
            summary={'format':'FGLab-molecule-result','schema_version':2,'version':__version__,'engine':'ORCA '+result.get('version',''),'calculation':settings.calculation,'settings':settings.to_dict(),'energy_hartree':result['energy_hartree'],'elements':molecule.elements,'geometry_a':xyz.tolist(),'optimized':settings.optimize,'optimization':optimization,'memory_policy':result['resources'],'method_identity':result['method_identity'],'molecule':molecule.name,'source':molecule.source,'cif_import':molecule.disorder_info}
            if prepared_optimization and (not settings.optimize or cached and cached['kind']=='reused' and str(cached['source'])==str(prepared_optimization)):summary['source_folder']=str(prepared_optimization)
            if checkpoint:summary['source_folder']=str(checkpoint);summary['optimization']['source']=str(checkpoint)
            if embedding:summary['embedding']={k:v for k,v in embedding.items() if k!='charges_q_xyz_bohr'}
            if actual.solvent!='gas':summary['solvation']={'engine':'ORCA','model':actual.solvation_model,'solvent':actual.solvent,'native_analytic_gradients':True}
            atomic_json(folder/'optimization.json',optimization)
            write_xyz(folder/('optimized.xyz' if settings.optimize else 'geometry.xyz'),molecule.elements,xyz,'FGLab final geometry; angstrom')
            observables(result,folder,summary,log);atomic_json(folder/'summary.partial.json',summary)
            if settings.calculation in ('ir','gibbs'):summary['ir']=vibrations(result,settings,folder,log)
            if settings.calculation in ('ip_ea','reorganization'):summary['charge_cycles']=charge_cycles(result,settings,folder,log,point_charges=field)
            if settings.calculation=='charges':
                from .qc import charges_from_result
                q,info=charges_from_result(result,settings.charge_method,settings.charge)
                summary.update(charges_e=q.tolist(),charge_method=settings.charge_method,charge_diagnostics=info)
                np.savetxt(folder/'charges.tsv',np.column_stack([np.arange(1,len(q)+1),q]),header='index charge_e',delimiter='\t')
            if settings.calculation=='polarizability':summary['polarizability']=polarizability(result,folder)
            if settings.calculation=='uv':
                from .orca_output import excited_states
                td=result if not do_optimize or optimize_in_property else calculate(molecule.elements,xyz,settings.charge,settings.multiplicity,actual,folder/'td_response',log,uv=native_uv)
                states=[]
                for spin,count in [('singlet',settings.singlets),('triplet',settings.triplets)]:
                    if count:states.extend(excited_states(Path(td['folder'])/'orca.out',spin,count))
                summary['excited_states']=states
                if settings.td_soc:
                    from .orca_soc import parse as parse_soc
                    summary['soc']=parse_soc(Path(td['folder'])/'orca.out');atomic_json(folder/'soc.json',summary['soc'])
                    with (folder/'soc-transitions.csv').open('w',encoding='utf8',newline='') as f:
                        writer=csv.DictWriter(f,fieldnames=list(summary['soc']['transitions'][0]));writer.writeheader();writer.writerows(summary['soc']['transitions'])
                summary['spectrum_convention']='Native ORCA spin-free TDDFT/TDA; SOC-corrected transitions stored separately when requested; Gaussian FWHM in eV.'
                if settings.solvent!='gas':summary['uv_medium_response']={'lrcpcm':settings.td_lrcpcm,'equilibrium':settings.td_cpcmeq}
                if settings.td_nto:summary['nto']={'native_folder':str(td['folder']),'requested_states':settings.td_nto_states or 'all','threshold':settings.td_nto_threshold,'files':[str(p.relative_to(folder)) for p in Path(td['folder']).glob('*.nto')]}
                with (folder/'excited_states.csv').open('w',encoding='utf8',newline='') as f:
                    writer=csv.DictWriter(f,fieldnames=list(states[0]));writer.writeheader();writer.writerows(states)
                axis,intensity=broaden_spectrum(states,settings.broadening_ev);np.savetxt(folder/'uv_spectrum.dat',np.column_stack([axis,1239.841984332/axis,intensity]),header='energy_eV wavelength_nm intensity');render_spectrum(folder,axis,intensity,states)
            if thermochemistry:
                from .thermochemistry import run_cycle
                summary['thermochemistry']=run_cycle(result,settings,folder,log,summary['ir'])
            summary['elapsed_seconds']=time.time()-started;atomic_json(folder/'summary.json',summary);write_results(folder,summary);status.write_text('COMPLETE\n');log('MOLECULE_DONE '+str(folder));event(log,'finish',status='completed',message='Расчёт ORCA завершён.')
            return folder
        except BaseException:
            try:
                from .molecule_checkpoint import recover
                if checkpoint is None:recover(folder,actual if 'actual' in locals() else settings,log)
            except Exception as preservation_error:log('Не удалось сохранить сошедшуюся геометрию: '+str(preservation_error))
            if settings.optimize and (folder/'quantum/job_trj.xyz').is_file() and not (folder/'optimization-history.jsonl').is_file():
                from .optimization_history import import_orca
                import_orca(folder/'quantum',folder,'neutral',settings,{'optimized':False,'elements':molecule.elements})
            status.write_text('FAILED\n');(folder/'error.txt').write_text(traceback.format_exc(),encoding='utf8');raise

def complete_scan(folder,status,summary,started,log):
    summary['elapsed_seconds']=time.time()-started
    (folder/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    write_results(folder,summary);status.write_text('COMPLETE\n');log('Основные результаты: '+str(folder/'results.txt'));log('MOLECULE_DONE '+str(folder))
    event(log,'finish',status='completed',message='Скан PES завершён; все геометрии и энергии сохранены.')
    return folder

def write_results(folder,summary):
    from .molecule_summary import format_summary
    (folder/'results.txt').write_text(format_summary(summary),encoding='utf8')

def render_spectrum(folder,axis,intensity,states):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    figure=Figure(figsize=(8,5));FigureCanvasAgg(figure);ax=figure.add_subplot(111)
    ax.plot(axis,intensity,color='#176e79');ax.set(xlabel='Excitation energy / eV',ylabel='f-weighted density / eV',title='FGLab · UV absorption')
    singlets=[s for s in states if s['spin']=='singlet']
    ax.vlines([s['energy_ev'] for s in singlets],0,[s['oscillator_strength'] for s in singlets],color='#c6a534',alpha=.7)
    figure.tight_layout();figure.savefig(folder/'uv_spectrum.png',dpi=160)
