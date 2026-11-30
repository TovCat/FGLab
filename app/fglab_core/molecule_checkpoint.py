"""Durable converged geometry independent of every subsequent property stage."""
from pathlib import Path
from dataclasses import replace
import json,hashlib,shutil
import numpy as np
from .project_store import atomic_json
from .models import InputError

def publish(result,settings,parent,log=print,initial_xyz=None,electronic_state=None):
    if not result.get('optimized'):raise InputError('Нельзя сохранять несошедшуюся оптимизацию как готовую геометрию.')
    from .projects import create_result_folder
    from .molecule_context import read,geometry_key
    from .molecule_calc import frontier_orbitals,write_results
    from .orbital_store import save
    from .optimization_history import import_orca
    from .geometry_optimization import conditions,grid
    from .docking import write_xyz
    parent=Path(parent).resolve();source=read(parent/'input.json');molecule=dict(source.get('molecule',{}));reference=dict(source.get('geometry_reference') or {})
    if not reference.get('input_geometry_key'):reference['input_geometry_key']=geometry_key(molecule.get('elements',result['elements']),molecule.get('xyz_a',initial_xyz if initial_xyz is not None else result['geometry_a']))
    molecule.update(elements=result['elements'],xyz_a=np.asarray(initial_xyz if initial_xyz is not None else molecule.get('xyz_a',result['geometry_a'])).tolist())
    state=replace(settings,calculation='orbitals',optimize_geometry=True)
    fingerprint=hashlib.sha256(json.dumps([geometry_key(result['elements'],result['geometry_a']),state.functional,state.basis,state.solvent,state.charge,state.multiplicity,electronic_state],sort_keys=True).encode()).hexdigest();index=read(parent/'geometry-checkpoints.json');prior=index.get(fingerprint)
    if prior and Path(prior,'summary.json').is_file() and Path(prior,'STATUS.txt').read_text().strip()=='COMPLETE':return Path(prior)
    folder=create_result_folder(parent.parent,parent.name+'_optimized').resolve();(folder/'STATUS.txt').write_text('RUNNING\n')
    summary={'format':'FGLab-molecule-result','schema_version':2,'engine':'ORCA '+result.get('version',''),'calculation':'orbitals','settings':state.to_dict(),'elements':result['elements'],'geometry_a':result['geometry_a'],'energy_hartree':result['energy_hartree'],'optimized':True,'molecule':molecule.get('name',parent.name),'source':molecule.get('source',''),'checkpoint_of':str(parent),'optimization':{'kind':'optimized','engine':'ORCA','convergence':state.opt_convergence,'method_identity':result.get('method_identity',{})},'method_identity':result.get('method_identity',{}),'memory_policy':result.get('resources',{}),'minimum_frequency_verified':False}
    if electronic_state:
        summary['electronic_state']=electronic_state
        if electronic_state.startswith(('S','T','ES ')):summary.update(energy_kind='SCF reference at optimized excited geometry; not an excited-state total',observables_state='S0 reference at excited-state geometry')
        else:summary.update(energy_kind='electronic total',observables_state=electronic_state)
    # Geometry is the primary result. Optional wavefunction export is not allowed
    # to erase a successfully converged geometry.
    atomic_json(folder/'input.json',{'format':'FGLab-molecule','schema_version':2,'molecule':molecule,'settings':state.to_dict(),'geometry_reference':reference})
    write_xyz(folder/'optimized.xyz',result['elements'],result['geometry_a'],'Converged ORCA geometry; Hessian not verified')
    warnings=[];native=Path(result['folder'])
    try:summary['optimization']['conditions']=conditions(state,grid(state))
    except (OSError,ValueError,RuntimeError) as error:warnings.append('Геометрия сохранена; метаданные условий: '+str(error))
    try:
        save(result,folder,log=log,prepare_viewer=False)
        if result.get('orbitals'):summary['orbitals']=frontier_orbitals(result)
        if result.get('dipole_au') is not None:summary['dipole_debye']=(np.asarray(result['dipole_au'])*2.541746473).tolist()
        summary['electronic_properties']={k:{'charges_e':v} for k,v in result.get('charges',{}).items()}
    except (OSError,ValueError,RuntimeError) as error:warnings.append('Геометрия сохранена; экспорт дополнительных данных: '+str(error))
    history=folder/'native-optimization';history.mkdir(exist_ok=True)
    try:
        for name in ('orca.out','job.xyz','job_trj.xyz','job.inp','request.json','result.json'):
            if (native/name).is_file():shutil.copy2(native/name,history/name)
        import_orca(history,folder,'optimization',state,result)
    except (OSError,ValueError,RuntimeError) as error:warnings.append('Геометрия сохранена; история: '+str(error))
    if warnings:summary['warnings']=warnings
    atomic_json(folder/'summary.json',summary);write_results(folder,summary);(folder/'STATUS.txt').write_text('COMPLETE\n');index[fingerprint]=str(folder);atomic_json(parent/'geometry-checkpoints.json',index);log('MOLECULE_DONE '+str(folder));log('Сохранена сошедшаяся геометрия независимо от последующих свойств: '+str(folder));return folder

def recover(parent,settings,log=print):
    """Recover native Opt convergence even if a later native export failed."""
    from .orca_output import N,num,read_xyz
    from .molecule_context import read
    import re
    parent=Path(parent);saved=[]
    if read(parent/'geometry-checkpoints.json'):return list(read(parent/'geometry-checkpoints.json').values())
    for native in (parent/'quantum-opt',parent/'quantum',parent/'gs-optimization'):
        if not (native/'orca.out').is_file() or not (native/'job.xyz').is_file():continue
        energy=None;converged_energy=None;version=''
        with (native/'orca.out').open(encoding='utf-8',errors='replace') as stream:
            for line in stream:
                m=re.search(r'FINAL SINGLE POINT ENERGY\s+('+N+')',line)
                if m:energy=num(m[1])
                if 'THE OPTIMIZATION HAS CONVERGED' in line:converged_energy=energy
                m=re.search(r'Program Version\s+(\S+)',line)
                if m:version=m[1]
        request=read(native/'request.json')
        if not request.get('optimize') or request.get('uv') or converged_energy is None:continue
        elements,xyz=read_xyz(native/'job.xyz');packet={'optimized':True,'elements':elements,'geometry_a':xyz.tolist(),'energy_hartree':converged_energy,'version':version,'folder':str(native),'charge':settings.charge,'multiplicity':settings.multiplicity}
        native_result=read(native/'result.json')
        if native_result.get('optimized') and native_result.get('elements')==elements and np.allclose(native_result.get('geometry_a',[]),xyz,atol=1e-6):packet={**native_result,**packet}
        saved.append(str(publish(packet,settings,parent,log,request.get('geometry_a'))))
    return saved
