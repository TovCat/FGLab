"""ORCA ESD pipeline: exact GS Hessian, explicit AH or native approximate PES."""
from pathlib import Path
from dataclasses import replace
import json,shutil
import numpy as np
from scipy.integrate import trapezoid
from .models import InputError,HARTREE_V
from .project_store import atomic_json
from .spectroscopy_cache import StageRunner
from .spectroscopy_parameters import numbers,METHODS
from .orca_esd import read_spectrum,diagnostics,frequency_controls

def checked_hessian(path,elements,xyz,other=None):
    from .orca_output import read_hessian,aligned_hessian
    h=aligned_hessian(read_hessian(path),elements,xyz)
    if not np.isfinite(h['masses_u']).all() or np.any(h['masses_u']<=0):raise InputError('Некорректные массы гессиана.')
    if other is not None and not np.allclose(h['masses_u'],other['masses_u'],atol=1e-6):raise InputError('GS/ES гессианы используют разные изотопные массы.')
    return h

def portable_modes(path,folder,s,log):
    from .orca_output import read_hessian
    from .molecular_properties import vibrations
    h=read_hessian(path);folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    # Use the existing Hessian normal-mode conversion/animation format.
    if path.name!='job.hess':
        native=folder/'native';native.mkdir(exist_ok=True);shutil.copy2(path,native/'job.hess')
    else:native=path.parent
    packet={'folder':str(native),'elements':h['elements'],'geometry_a':h['geometry_a'].tolist()}
    vibrations(packet,replace(s,frequency_scale=1.,ir_raman=False),folder,log)
    return str((folder/'normal_modes.npz').name)

def run(molecule,s,folder,log,prepared_optimization=None):
    from .orca_output import excited_states,read_hessian
    from .orca_input import identity
    from .docking import Molecule,write_xyz
    from .orca_runtime import discover
    import re
    installation=discover();version=re.match(r'(\d+)\.(\d+)',installation.version)
    if not version or tuple(map(int,version.groups()))<(6,1):raise InputError('Вибронный workflow требует ORCA 6.1 / 6.1.1.')
    installation.utility('orca_esd')
    folder=Path(folder);runner=StageRunner(folder,log,s.esd_reuse);warnings=[]
    state=replace(s,optimize_geometry=False,td_soc=False,frequency_scale=1.,ir_raman=False,td_cpcmeq=True)
    xyz=np.asarray(molecule.xyz);stationary=False
    if prepared_optimization:
        previous=json.loads((Path(prepared_optimization)/'summary.json').read_text())
        from .geometry_optimization import conditions,grid
        old=previous.get('optimization',{})
        from .orca_optimization import satisfies
        stationary=bool(previous.get('optimized') and not previous.get('electronic_state') and old.get('conditions')==conditions(state,grid(state)) and satisfies(old.get('convergence'),state.opt_convergence) and np.allclose(previous['geometry_a'],xyz,atol=1e-7))
    if s.esd_gs_optimize and not stationary:
        opt=runner.calculate(molecule.elements,xyz,s.charge,1,state,folder/'gs-optimization',optimize=True)
        if (folder/'input.json').is_file():
            from .molecule_checkpoint import publish
            publish(opt,state,folder,log,xyz)
        xyz=np.asarray(opt['geometry_a']);stationary=True
    if not stationary:warnings.append('Минимум S₀ на выбранном уровне не подтверждён. Интерпретация гармонических спектров требует проверки стационарности.')
    gs=runner.calculate(molecule.elements,xyz,s.charge,1,state,folder/'gs-frequency',frequency=True)
    gsfile=Path(gs['folder'])/'job.hess';gh=checked_hessian(gsfile,molecule.elements,xyz)
    for key in ('esd_modes','esd_single_modes'):numbers(getattr(s,key),key,1,len(gh['frequencies_cm1']))
    bad=gh['frequencies_cm1'][gh['frequencies_cm1']<-s.esd_imaginary_tol_cm1]
    if len(bad) and not s.esd_allow_gs_imaginary:raise InputError('S₀ имеет существенные мнимые моды '+str(bad.tolist())+' cm⁻¹. ESD остановлен; GS гессиан и лог сохранены. Экспертное разрешение задаётся явно.')
    if np.any(gh['frequencies_cm1']<0):warnings.append('В S₀ есть мнимые моды; IFREQFLAG='+s.esd_ifreq+'. Положительные частоты не подставляются молча.')
    if np.any((gh['frequencies_cm1']>0)&(gh['frequencies_cm1']<s.esd_tcut_cm1)):warnings.append('Есть мягкие моды ниже TCUTFREQ; проверьте зависимость результата от отсечки и гармонического приближения.')
    modes_root=folder/'vibronic-modes';portable_modes(gsfile,modes_root/'GS',s,log)
    td=runner.calculate(molecule.elements,xyz,s.charge,1,state,folder/'vertical-td',uv=('singlet',s.esd_roots));vertical=excited_states(Path(td['folder'])/'orca.out','singlet',s.esd_roots)
    selected=numbers(s.esd_states,'ESD STATES',1,s.esd_roots);rootset=set(selected if s.esd_spectrum in ('abs','both') else [])
    if s.esd_spectrum in ('fluor','both'):rootset.add(s.esd_fluor_root)
    if not s.esd_doht and any(r['index'] in rootset and r['oscillator_strength']<1e-4 for r in vertical):warnings.append('Выбран слабый/запрещённый переход: FC-only может не воспроизвести интенсивность. HT автоматически не включён.')
    if s.esd_fluor_root>1 and s.esd_spectrum in ('fluor','both'):warnings.append('Флуоресценция из Sₙ, n>1: необходимо обосновать населённость и отслеживание состояния; правило Каши обычно предполагает S₁.')
    payload={'format':'FGLab-vibronic','schema':1,'settings':s.to_dict(),'method':s.esd_method,'method_description':METHODS[s.esd_method],'ground_minimum_confirmed':stationary,'elements':molecule.elements,'geometry_a':xyz.tolist(),'masses_u':gh['masses_u'].tolist(),'vertical_states':vertical,'spectra':[],'states':{},'native_runs':[],'modes':[{'label':'GS','folder':'vibronic-modes/GS','kind':'ground Hessian'}],'warnings':warnings,'stages':'spectroscopy-stages.json','intensity_convention':{'abs':'native molar extinction L mol-1 cm-1; no density Jacobian','fluor':'native arbitrary spectral density per cm-1; apply Jacobian when changing coordinates'},'assignments':'Native path-integral spectra do not provide unique quantum assignments for individual bands.'}
    def save():atomic_json(folder/'vibronic.partial.json',payload)
    save();esfiles={};esinfo={}
    if s.esd_method=='AH':
        from .excited_state_optimization import run as optimize_excited
        for root in sorted(rootset):
            esstate=replace(state,calculation='excited_opt',excited_spin='singlet',excited_root=root,excited_roots=s.esd_roots,excited_follow=True)
            esmol=Molecule(molecule.elements,xyz,molecule.name,molecule.source,molecule.warnings,molecule.disorder_info)
            ef=folder/f'ES-{root}';ef.mkdir(exist_ok=True)
            ref,info=optimize_excited(esmol,esstate,ef,log,calculate_fn=runner.calculate)
            # ESD with two fixed Hessians cannot infer a different state's identity.
            if not info['tracking_reliable'] or info['tracking']['final_root']!=root:raise InputError(f'S{root}: неоднозначное root following / изменение корня. ESD с неподтверждённой ES-поверхностью не запускается; траектория сохранена.')
            log(f'S{root}: нативный NumFreq по TDDFT-поверхности; аналитический гессиан S₀ не подставляется.')
            freqstate=replace(esstate,frequency_method='numerical',freq_increment_bohr=s.esd_es_increment_bohr,freq_central_diff=s.esd_es_central_diff,freq_num_trans_invar=s.esd_es_trans_invar)
            efreq=runner.calculate(molecule.elements,info['final_geometry_a'],s.charge,1,freqstate,ef/'frequency',frequency=True,uv=('singlet',s.esd_roots))
            from .excited_state_optimization import tracking
            frequency_tracking=tracking(Path(efreq['folder'])/'orca.out',root,'singlet')
            if frequency_tracking['changes'] or frequency_tracking['warnings']:raise InputError(f'S{root}: root following при NumFreq неоднозначен; гессиан не передаётся в ESD. Нативные файлы сохранены.')
            file=Path(efreq['folder'])/'job.hess';eh=checked_hessian(file,molecule.elements,info['final_geometry_a'],gh)
            if np.any(eh['frequencies_cm1']<-s.esd_imaginary_tol_cm1):raise InputError(f'S{root}: существенные мнимые моды; AH не является проверенным минимумом.')
            if np.any(eh['frequencies_cm1']<0):payload['warnings'].append(f'S{root}: малые мнимые моды; минимум не подтверждён строго, E00 не вычисляется.')
            portable_modes(file,modes_root/f'ES-{root}',s,log);payload['modes'].append({'label':f'S{root}','folder':f'vibronic-modes/ES-{root}','kind':'optimized AH Hessian'})
            energies=dict(info['energies'])
            if stationary and not np.any(gh['frequencies_cm1']<0) and not np.any(eh['frequencies_cm1']<0):
                # Same Hamiltonian, two stationary surfaces and native frequencies.
                ee=info['energies']['final_excited_total_hartree'];e0=gs['energy_hartree']
                energies['adiabatic_electronic_gap_ev']=(ee-e0)*HARTREE_V
                energies['E00_ev']=energies['adiabatic_electronic_gap_ev']+.5*(np.maximum(eh['frequencies_cm1'],0).sum()-np.maximum(gh['frequencies_cm1'],0).sum())/8065.544005
                energies['E00_definition']='electronic two-minimum gap + harmonic ZPE difference, raw scale=1; positive modes only; not temperature-dependent free energy'
            from .normal_modes import align
            aligned=align(np.asarray(info['final_geometry_a']),xyz,gh['masses_u']);delta=aligned-xyz
            rms=float(np.sqrt(np.average(np.sum(delta*delta,axis=1),weights=gh['masses_u'])))
            displacements=gh['q'].T@(delta*np.sqrt(gh['masses_u'])[:,None]).ravel()
            if rms>.5:payload['warnings'].append(f'S{root}: массово-взвешенный RMSD = {rms:.3f} Å; большие изменения геометрии могут нарушать гармоническую модель.')
            if stationary:
                energies['ground_reorganization_ev']=(info['energies']['final_ground_total_hartree']-gs['energy_hartree'])*HARTREE_V
                energies['total_reorganization_ev']=energies['ground_reorganization_ev']+energies['excited_relaxation_ev']
                if min(energies['ground_reorganization_ev'],energies['excited_relaxation_ev'])<-1e-4:payload['warnings'].append(f'S{root}: отрицательный вклад реорганизации; проверьте минимумы и характер состояния.')
            payload['states'][str(root)]={'frequency_tracking':frequency_tracking,'frequency_minimum_verified':not bool(np.any(eh['frequencies_cm1']<0)),'gs_normal_displacements_sqrt_u_a':displacements.tolist(),'geometry_rmsd_a':rms,'energies':energies,'tracking':info['tracking'],'geometry_a':info['final_geometry_a'],'kind':'full AH'};esfiles[root]=file;esinfo[root]=info;save()
    jobs=[]
    if s.esd_spectrum in ('abs','both'):jobs.extend([('abs',[r]) for r in selected] if s.esd_method=='AH' else [('abs',selected)])
    if s.esd_spectrum in ('fluor','both'):jobs.append(('fluor',[s.esd_fluor_root]))
    for kind,roots in jobs:
        name=kind+'-'+'-'.join(map(str,roots));target=folder/('esd-'+name);options={'kind':kind,'states':roots,'gs':'gs.hess'};files={'gs.hess':gsfile};extra=frequency_controls(s)
        if s.esd_modes and s.esd_mode_action=='REMOVE':
            removed=set(numbers(s.esd_modes,'MODELIST'));options['modes']=[i for i in range(1,len(gh['frequencies_cm1'])+1) if i not in removed]
            if not options['modes']:raise InputError('MODELIST не может удалить все вибрационные моды.')
        if s.esd_method=='AH':options['es']='es.hess';files['es.hess']=esfiles[roots[0]]
        esd_state=replace(state,calculation='vibronic')
        from .esd_prepared_cache import use,publish
        pes_cache,pes_contract=use(molecule.elements,xyz,esd_state,options,files,extra,target,log)
        native=runner.calculate(molecule.elements,xyz,s.charge,1,esd_state,target,uv=('singlet',s.esd_roots),esd=options,extra_files=files,frequency_extra=extra)
        publish(pes_cache,pes_contract,target,molecule.elements,xyz,gsfile)
        diag=diagnostics(target/'orca.out');payload['warnings']+=diag['warnings'];payload['native_runs'].append({'kind':kind,'roots':roots,'diagnostics':diag,'folder':str(target.relative_to(folder))})
        if len(roots)==1:payload['states'].setdefault(str(roots[0]),{})[kind+'_native']=diag
        candidates=sorted(target.glob('job.spectrum*'))
        if not candidates and not s.esd_writehess:raise InputError('ORCA завершила процесс, но ESD-спектр отсутствует. Стадия не считается успешным спектральным расчётом: '+str(target))
        for i,path in enumerate(candidates):
            data,columns,header=read_spectrum(path)
            if data[:,1].min() < -max(abs(data[:,1]).max(),1e-30)*.001:payload['warnings'].append('Нативный полный спектр содержит заметные отрицательные интенсивности: проверьте корреляционную функцию, сетку и ширину линий.')
            destination=folder/f'vibronic-{name}-{i}.csv';np.savetxt(destination,data,delimiter=',',header=','.join(columns),comments='')
            integrals={columns[j]:float(trapezoid(data[:,j],data[:,0])) for j in range(1,data.shape[1])}
            payload['spectra'].append({'component_integrals_per_cm1':integrals,'component_integral_fractions':{k:value/integrals['total'] for k,value in integrals.items()} if integrals.get('total') else {},'kind':kind,'roots':roots,'native_file':str(path.relative_to(folder)),'file':destination.name,'columns':columns,'native_header':header,'label':kind.upper()+' '+path.name,'total':path.name=='job.spectrum'})
        hessians=[p for p in target.glob('job.*.hess') if p.name in ('job.ES.hess','job.GS.hess')]
        if options.get('prepared') and not (target/'job.ES.hess').exists():hessians.append(target/'es.hess')
        for file in hessians:
            label=name+'-'+file.stem;h=read_hessian(file)
            if h['elements']!=molecule.elements or not np.allclose(h['masses_u'],gh['masses_u'],atol=1e-6):raise InputError('Приближённый гессиан изменил порядок атомов / массы.')
            portable_modes(file,modes_root/label,s,log);payload['modes'].append({'label':label,'folder':'vibronic-modes/'+label,'kind':s.esd_method+' native approximate Hessian; not an optimized AH surface'+('; root identity unspecified in combined native run' if len(roots)>1 else f'; S{roots[0]}')})
        save()
    # AH roots were evaluated independently; sum only absorption, never
    # assume thermal populations of different emitting singlet roots.
    totals=[r for r in payload['spectra'] if r['kind']=='abs' and r['total']]
    if len(totals)>1:
        arrays=[read_spectrum(folder/r['file'])[0] for r in totals];axis=arrays[0][:,0]
        if not all(np.allclose(a[:,0],axis) if a.shape[0]==len(axis) else False for a in arrays):raise InputError('Сетки отдельных AH-корней различаются; автоматическая сумма без согласования сеток не выполняется.')
        n=min(a.shape[1] for a in arrays);summed=np.column_stack([axis,sum(a[:,1:n] for a in arrays)]);np.savetxt(folder/'vibronic-abs-total.csv',summed,delimiter=',',header=','.join(totals[0]['columns'][:n]),comments='')
        payload['spectra'].insert(0,{'kind':'abs','roots':selected,'file':'vibronic-abs-total.csv','columns':totals[0]['columns'][:n],'label':'ABS · все AH-корни','total':True,'sum':'independent fixed-AH roots on identical native grid'})
    maxima={}
    for kind in ('abs','fluor'):
        spec=next((r for r in payload['spectra'] if r['kind']==kind and r['total']),None)
        if spec:
            a=read_spectrum(folder/spec['file'])[0];maxima[kind+'_maximum_cm1']=float(a[np.argmax(a[:,1]),0])
    if len(maxima)==2:maxima['peak_stokes_shift_cm1']=maxima['abs_maximum_cm1']-maxima['fluor_maximum_cm1']
    payload.update(maxima=maxima,status='hessians-only' if s.esd_writehess else 'complete',warnings=list(dict.fromkeys(payload['warnings'])))
    if not s.esd_auto_grid:
        dt=s.esd_maxtime_au/s.esd_npoints;nyquist=1/(2*2.4188843265864e-17*dt*2.99792458e10)
        payload['sampling']={'dt_au':dt,'nyquist_cm1':nyquist,'manual':True}
        if nyquist<s.esd_max_cm1:payload['warnings'].append('Ручная временная сетка может быть слишком грубой для выбранного диапазона: проверьте алиасинг, увеличьте NPOINTS вместе с MAXTIME.')
    write_xyz(folder/'geometry.xyz',molecule.elements,xyz,'FGLab ESD GS input, angstrom');atomic_json(folder/'vibronic.json',payload);return gs,payload
