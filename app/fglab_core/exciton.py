"""Queued ORCA producer, immutable state caches and reusable exciton analysis.

One signed transition per independent molecule is rotated by the actual
crystallographic operation (including improper operations). The common COM
sphere enumerator supplies both aggregate sites and periodic transport edges.
"""
from dataclasses import asdict
from pathlib import Path
from datetime import datetime,timezone
import hashlib,json,shutil
import numpy as np
from .models import InputError,integer_value
from .project_store import atomic_json
from .projects import create_result_folder,project_name
from .task_messages import event
from .crystal_contacts import mass_center,com_sphere
from .exciton_model import ExcitonSite,coupling,aggregate,transfer_rate,kmc,validate_transition_charges

def validate(settings):
    for key,default,strict in [('cluster_radius_a',15,True),('neighbor_radius_a',15,True),('epsilon_opt',1,True),('dipole_length_a',3,True),('linewidth_ev',.1,True),('disorder_mev',0,False),('transport_disorder_mev',0,False),('temperature_k',300,True),('lambda_exciton_ev',.2,True),('overlap_sigma_ev',.1,True),('stokes_shift_ev',.2,False),('time_ps',100,True),('kr_s1',0,False),('knr_s1',0,False),('kq_s1',0,False)]:
        v=float(settings.get(key,default))
        if not np.isfinite(v) or (v<=0 if strict else v<0):raise InputError('Некорректный параметр экситонной модели: '+key)
    for key,default in [('nroots',8),('disorder_samples',1),('max_events',1000000),('trajectories',128)]:
        v=integer_value(settings.get(key,default),key)
        if v<(2 if key=='trajectories' else 1):raise InputError('Некорректный целый параметр: '+key)
    for key,options,default in [('coupling',('point','extended','auto','transition_charges'),'point'),('rate_model',('marcus','forster'),'marcus'),('initial',('site','uniform'),'site'),('line_shape',('gaussian','lorentzian'),'gaussian'),('polarization',('isotropic','x','y','z'),'isotropic')]:
        if settings.get(key,default) not in options:raise InputError('Неизвестное значение параметра '+key)

def electronic_key(species,settings,version):
    from .orca_input import identity
    keys={k:settings.get(k,d) for k,d in [('tda',True),('nroots',8),('td_maxiter',100),('td_tolerance',1e-5)]}
    return hashlib.sha256(json.dumps({'engine':'ORCA','version':version,'method':identity(settings),'settings':keys,'elements':species.elements,'geometry_a':species.xyz.tolist(),'charge':species.charge,'multiplicity':species.multiplicity},sort_keys=True).encode()).hexdigest()

def molecular_states(crystal,settings,folder,source=None,log=print):
    from .orca_backend import calculate
    from .orca_output import transition_states
    from .orca_runtime import discover
    nroots=integer_value(settings.get('nroots',8),'Число корней')
    if nroots<1:raise InputError('Количество состояний должно быть ≥1.')
    saved={}
    if source:
        saved=json.loads((Path(source)/'states.json').read_text(encoding='utf8'))
        if saved.get('format')!='FGLab-exciton-states':raise InputError('Неизвестный формат переходных данных.')
    # Analysis of a saved result does not require an ORCA installation.
    version=saved.get('engine_version') if saved else discover().version;all_states={}
    for si,species in enumerate(crystal.species):
        key=electronic_key(species,settings,version);old=saved.get('molecules',{}).get(str(si))
        if old and old['key']==key:
            log(f'Молекула {si+1}: сохранённые переходные свойства ORCA, без SCF/TDDFT.');all_states[str(si)]=old;continue
        if source:raise InputError(f'Молекула {si+1}: электронные параметры/геометрия не совпадают с сохранёнными. Запустите новый TDDFT/TDA.')
        event(log,'phase',phase='excited_states',message=f'ORCA TDDFT/TDA: независимая молекула {si+1}/{len(crystal.species)}')
        native=calculate(species.elements,species.xyz,species.charge,species.multiplicity,settings,Path(folder)/f'quantum-{si+1}',log,uv=('singlet',nroots))
        states=transition_states(Path(native['folder'])/'orca.out',species.multiplicity,nroots)
        all_states[str(si)]={'key':key,'elements':species.elements,'geometry_a':species.xyz.tolist(),'charge':species.charge,'multiplicity':species.multiplicity,'states':states,'diagnostics':{k:native[k] for k in ('spin_s2','scf_iterations','version') if k in native}}
        atomic_json(Path(folder)/'states.json',{'format':'FGLab-exciton-states','schema_version':1,'engine_version':version,'molecules':all_states})
    result={'format':'FGLab-exciton-states','schema_version':1,'engine_version':version,'molecules':all_states}
    atomic_json(Path(folder)/'states.json',result);return result

def selected_states(crystal,states,settings):
    selected=[];root_map=settings.get('selected_roots',{});charge_map=settings.get('transition_data',{});charges={}
    for si,species in enumerate(crystal.species):
        root=integer_value(root_map.get(str(si),settings.get('root',1)),'Корень');states_list=states['molecules'][str(si)]['states'];state=next((s for s in states_list if s['index']==root),None)
        if state is None:raise InputError(f'Молекула {si+1}: нет корня {root}.')
        selected.append(state)
        entry=charge_map.get(str(si))
        if entry:
            if entry.get('kind') not in ('transition_charges','tresp','transition_esp'):raise InputError('Принимаются только переходные заряды/TrESP/transition ESP с указанным происхождением.')
            if entry.get('root')!=root or not entry.get('provenance'):raise InputError('Укажите корень и происхождение переходных зарядов.')
            if entry.get('elements')!=species.elements or not np.allclose(entry.get('geometry_a'),species.xyz,atol=1e-5):raise InputError('Переходные заряды: не совпали координаты/порядок атомов.')
            if entry['kind']=='transition_esp':
                from .exciton_model import tresp_fit
                q,diagnostics=tresp_fit(species.xyz,entry['points_a'],entry['potential_au'],state['transition_dipole_au'])
            else:q=entry['charges_e']
            validate_transition_charges(species.xyz,q,state['transition_dipole_au']);charges[si]=q
    if settings.get('coupling')=='transition_charges' and len(charges)!=len(crystal.species):raise InputError('Для всех молекулярных типов нужны проверенные переходные заряды; CHELPG основного состояния не подходит.')
    return selected,charges

def site(crystal,index,shift,selected,settings):
    instance=crystal.instances[index];species=crystal.species[instance.species];xyz=instance.xyz+np.asarray(shift)@crystal.cell;s=selected[instance.species]
    energy=float(s['energy_ev'])+float(settings.get('site_shifts_ev',{}).get(str(instance.species),0))
    mu=np.asarray(s['transition_dipole_au'])@instance.rotation
    result=asdict(ExcitonSite(index,tuple(map(int,shift)),instance.species,tuple(mass_center(species.elements,xyz)),energy,tuple(mu)))
    result.update(xyz_a=xyz.tolist(),elements=species.elements,root=s['index']);return result

def cluster(crystal,selected,settings):
    central=integer_value(settings.get('central',0),'Центральная молекула')
    _,rows=com_sphere(crystal,central,float(settings.get('cluster_radius_a',15)),True)
    return [site(crystal,r['instance'],r['shift'],selected,settings) for r in rows]

def periodic_edges(crystal,selected,settings,charges,log=print):
    sites=[site(crystal,i,(0,0,0),selected,settings) for i in range(len(crystal.instances))];edges=[];seen={}
    for i,a in enumerate(sites):
        _,rows=com_sphere(crystal,i,float(settings.get('neighbor_radius_a',15)))
        for row in rows:
            j=row['instance'];shift=tuple(row['shift']);forward=(i,j,*shift);reverse=(j,i,*(-v for v in shift));key=min(forward,reverse)
            if key in seen:continue
            b=site(crystal,j,shift,selected,settings);value,method=coupling(a,b,settings,charges);seen[key]=value
            delta=b['energy_ev']-a['energy_ev'];r=np.subtract(b['center_a'],a['center_a']);distance=float(np.linalg.norm(r))
            edges.extend([{'i':i,'j':j,'shift':list(shift),'displacement_a':r.tolist(),'distance_a':distance,'coupling_ev':value,'method':method,'rate':transfer_rate(value,delta,settings)},
                          {'i':j,'j':i,'shift':[-v for v in shift],'displacement_a':(-r).tolist(),'distance_a':distance,'coupling_ev':value,'method':method,'rate':transfer_rate(value,-delta,settings)}])
        log(f'Периодическая сеть: сайт {i+1}/{len(sites)}, {len(edges)} направленных переходов')
    sigma=float(settings.get('transport_disorder_mev',0))/1000
    if sigma:
        import itertools
        repeats=np.asarray(settings.get('transport_supercell',[2,2,2]),int)
        if repeats.shape!=(3,) or np.any(repeats<1):raise InputError('Суперячейка беспорядка: три положительных целых числа.')
        from .geometry_memory import require_memory
        require_memory(int(np.prod(repeats))*(len(sites)*1024+len(edges)*768),'Периодизованный беспорядок KMC')
        shifts=list(itertools.product(*(range(int(n)) for n in repeats)));index={shift:i for i,shift in enumerate(shifts)};expanded=[]
        rng=np.random.default_rng(int(settings.get('seed',2026)));n=len(sites)
        for shift in shifts:
            for s in sites:
                new=dict(s);translation=np.asarray(shift)@crystal.cell;new.update(center_a=(np.asarray(s['center_a'])+translation).tolist(),xyz_a=(np.asarray(s['xyz_a'])+translation).tolist(),shift=list(shift),energy_ev=float(s['energy_ev']+rng.normal(0,sigma)));expanded.append(new)
        expanded_edges=[]
        for si,shift in enumerate(shifts):
            for e in edges:
                dest=np.asarray(shift)+e['shift'];wrapped=tuple(dest%repeats);cell_shift=np.floor_divide(dest,repeats);i=si*n+e['i'];j=index[wrapped]*n+e['j'];new=dict(e)
                new.update(i=i,j=j,shift=cell_shift.tolist(),rate=transfer_rate(e['coupling_ev'],expanded[j]['energy_ev']-expanded[i]['energy_ev'],settings));expanded_edges.append(new)
        sites,edges=expanded,expanded_edges
        log('KMC: одна фиксированная реализация Gaussian disorder в периодической суперячейке '+str(repeats.tolist())+'. Проверяйте сходимость по размеру и seed.')
    return sites,edges

def run(data,log=print):
    if data.get('stage')=='kmc':return run_kmc(data,log)
    from .crystal import read_crystal
    from .interaction import checked_state
    from .crystal_analysis import signature
    settings=dict(data.get('settings',{}));validate(settings);crystal=read_crystal(data['cif'],data.get('block',''))
    states_request=settings.get('molecular_states',{})
    for si,s in enumerate(crystal.species):
        request=states_request.get(str(si),{'charge':0,'multiplicity':1});s.charge=integer_value(request['charge'],'Заряд');s.multiplicity=integer_value(request['multiplicity'],'Мультиплетность')
        checked_state(s.elements,s.charge,s.multiplicity,'Экситоны')
    folder=create_result_folder(settings['output'],project_name(data['cif'])+'_exciton');shutil.copy2(data['cif'],folder/'source.cif');atomic_json(folder/'input.json',data)
    (folder/'STATUS.txt').write_text('RUNNING')
    summary={'format':'FGLab-exciton','schema_version':1,'method_version':'1.0','created':datetime.now(timezone.utc).isoformat(),'settings':settings,
             'source_cif':str(folder/'source.cif'),'source_signature':signature(crystal),'cell_a':crystal.cell.tolist(),'warnings':list(crystal.warnings),
             'approximations':['Independent local Frenkel excitations; Coulomb coupling excludes exchange and charge-transfer mixing.','Absorption from vertical excitations, not photoluminescence.','Finite aggregate spectrum; transport network is periodic.']}
    if any(s.multiplicity>1 for s in crystal.species):summary['warnings'].append('Открытые оболочки: локальные возбуждения независимы; межрадикальный обмен и совокупная спиновая структура не моделируются. Проверьте <S²> в ORCA.')
    try:
        states=molecular_states(crystal,settings,folder,data.get('source_folder'),log);summary['engine']='ORCA '+states['engine_version'];atomic_json(folder/'summary.partial.json',summary)
        if data.get('stage','all')!='states':
            selected,charges=selected_states(crystal,states,settings);sites=cluster(crystal,selected,settings)
            if not sites:raise InputError('Пустой агрегат.')
            summary['sites']=sites;summary['selected_states']=selected
            if data.get('stage')!='rates':
                event(log,'phase',phase='spectrum',message=f'Гамильтониан Френкеля: {len(sites)} сайтов')
                spectral=aggregate(sites,settings,charges,log);summary['pairs']=spectral.pop('pairs');np.savez_compressed(folder/'spectrum.npz',**spectral)
                summary['spectroscopy']={'site_count':len(sites),'state_count':len(spectral['energies_ev']),'mean_pr':float(np.mean(spectral['participation_ratio']))}
                atomic_json(folder/'summary.partial.json',summary)
            if data.get('stage','all') in ('all','transport','rates'):
                event(log,'phase',phase='transport',message='Периодическая сеть и KMC без распада')
                periodic,edges=periodic_edges(crystal,selected,settings,charges,log);summary['periodic_sites']=periodic;summary['periodic_edges']=edges
                repeats=np.asarray(settings.get('transport_supercell',[2,2,2])) if float(settings.get('transport_disorder_mev',0)) else np.ones(3)
                summary['transport_cell_a']=(repeats[:,None]*crystal.cell).tolist()
                summary['transport_disorder']={'sigma_mev':settings.get('transport_disorder_mev',0),'supercell':repeats.tolist(),'seed':settings.get('seed',2026),'ensemble':'one static periodized realization; vary seed and supercell size for convergence'}
                if data.get('stage')!='rates':summary['transport']=kmc(len(periodic),edges,settings,folder,log)
        if data.get('stage')=='rates':
            from .exciton_result_layers import retain_spectrum
            retain_spectrum(data.get('source_folder'),folder,summary)
        atomic_json(folder/'summary.json',summary);export_tables(folder,summary);(folder/'STATUS.txt').write_text('COMPLETE');return folder
    except BaseException:
        (folder/'STATUS.txt').write_text('INCOMPLETE');raise

def export_tables(folder,summary):
    import csv
    folder=Path(folder)
    with (folder/'couplings.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['site_i','site_j','shift','distance_A','J_eV','method','rate_s-1'])
        for e in summary.get('periodic_edges',summary.get('pairs',[])):w.writerow([e['i'],e['j'],e['shift'],e['distance_a'],e['coupling_ev'],e['method'],e.get('rate','')])
    if (folder/'spectrum.npz').is_file():
        with np.load(folder/'spectrum.npz',allow_pickle=False) as s:
            np.savetxt(folder/'spectrum.csv',np.column_stack([s['grid_ev'],s['absorption'],s['absorption_std'],s['monomer_absorption']]),delimiter=',',header='energy_eV,aggregate_f_per_eV,std,monomer_f_per_eV',comments='')
            np.savetxt(folder/'states.csv',np.column_stack([s['energies_ev'],s['oscillator_strengths'],s['participation_ratio']]),delimiter=',',header='energy_eV,oscillator_strength,participation_ratio',comments='')
    if (folder/'transport.npz').is_file():
        with np.load(folder/'transport.npz',allow_pickle=False) as t:
            np.savetxt(folder/'diffusion.csv',t['tensor_cm2_s'],delimiter=',',header='D_cm2_s: Cartesian xyz rows/columns')
            np.savetxt(folder/'kinetics.csv',np.column_stack([t['times_s'],t['msd_a2'],t['mean_displacement_a']]),delimiter=',',header='time_s,central_MSD_A2,drift_x_A,drift_y_A,drift_z_A',comments='')

def run_kmc(data,log=print):
    """Server stage consumes an immutable already-built local rate network."""
    source=Path(data['source_folder']);summary=json.loads((source/'summary.json').read_text(encoding='utf8'))
    if summary.get('format')!='FGLab-exciton' or not summary.get('periodic_edges'):raise InputError('Для KMC сначала рассчитайте локальную сеть скоростей.')
    settings={**summary['settings'],**data['settings']};folder=create_result_folder(settings['output'],'exciton_kmc')
    for name in ('source.cif','states.json','spectrum.npz'):
        if (source/name).is_file():shutil.copy2(source/name,folder/name)
    atomic_json(folder/'input.json',data);(folder/'STATUS.txt').write_text('RUNNING')
    try:
        summary['settings']=settings;summary['source_cif']=str(folder/'source.cif');summary['source_folder']=str(source)
        summary['transport']=kmc(len(summary['periodic_sites']),summary['periodic_edges'],settings,folder,log)
        if data.get('stage')=='rates':
            from .exciton_result_layers import retain_spectrum
            retain_spectrum(data.get('source_folder'),folder,summary)
        atomic_json(folder/'summary.json',summary);export_tables(folder,summary);(folder/'STATUS.txt').write_text('COMPLETE');return folder
    except BaseException:(folder/'STATUS.txt').write_text('FAILED');raise
