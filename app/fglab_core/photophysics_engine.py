"""Native DAG execution. Server owns ORCA; the client owns kinetics/diagrams."""
from pathlib import Path
from dataclasses import replace
import copy,json,math,shutil,time
import numpy as np
from .models import InputError,HARTREE_V
from .photophysics_model import *
from .photophysics_workflow import settings_for
from .project_store import atomic_json,paths
from .spectroscopy_cache import StageRunner,digest
from .orca_output import excited_states,read_hessian
from .vibronic_calculation import checked_hessian,portable_modes
from .orca_esd import read_spectrum,diagnostics,frequency_controls
from .photophysics_orca import characters,rate,crossing,CM1_HARTREE

class PhotophysicsEngine:
    def __init__(self,data,folder,log):
        from .docking import Molecule
        if data.get('format')!='FGLab-photophysics-request' or data.get('schema')!=1:raise InputError('Неверный запрос фотофизики.')
        self.study=copy.deepcopy(check(data['study']));self.s=settings_for(data['settings'],Molecule.from_dict(self.study['molecule']));self.folder=Path(folder).resolve();self.log=log;self.plan=data['plan'];self.model=data['model'];self.runner=StageRunner(self.folder,log,self.s.esd_reuse);self.touched=set();self.changed_models=set();self.current=None
        from .orca_runtime import discover
        self.installation=discover()
        import re
        version=re.match(r'(\d+)\.(\d+)',self.installation.version)
        if not version or tuple(map(int,version.groups()))<(6,1):raise InputError('Фотофизика требует ORCA 6.1 / 6.1.1.')
        self.study['models'][self.model]['orca_versions']=list(dict.fromkeys(self.study['models'][self.model].get('orca_versions',[])+[self.installation.version]))
        self.validate_graph();self.materialize();self.study['source_folder']=str(self.folder);self.study['_delta']={'states':[],'models':[],'nodes':[]}
    def validate_graph(self):
        seen=set()
        for k in self.plan:
            n=self.study['nodes'].get(k)
            if not n or n['model']!=self.model:raise InputError('DAG ссылается на неизвестную / несовместимую задачу.')
            if any(d not in seen for d in n['dependencies']):raise InputError('Зависимости DAG должны предшествовать потребителю.')
            if n['kind']!='imported' and signature(n['contract'])[:32]!=k:raise InputError('Контракт задачи изменён без инвалидизации DAG.')
            seen.add(k)
    def materialize(self):
        # Copy every prior node once. Native JSON still contains pre-freeze
        # paths, so relocate those too, after checking the original integrity.
        mapping={};original_artifacts={}
        for key,node in self.study['nodes'].items():
            old=node.get('folder')
            if not old or not Path(old).is_dir():continue
            destination=self.folder/'reused'/key;destination.parent.mkdir(parents=True,exist_ok=True);shutil.copytree(old,destination,ignore=shutil.ignore_patterns('__pycache__','scratch','*.tmp'),dirs_exist_ok=True);mapping[old]=str(destination)
            for artifact in node.get('artifacts',[]):
                source=Path(artifact['path'])
                if source.suffix=='.json' and source.is_file():original_artifacts[str(source)]=artifact['sha256']
        originals={}
        for old,new in mapping.items():
            for file in Path(new).rglob('result.json'):
                try:
                    value=json.loads(file.read_text(encoding='utf8'));prior=value.get('folder')
                    if prior and Path(prior).is_absolute():
                        originals[prior]=str(file.parent);anchor=Path(prior)
                        for _ in file.parent.relative_to(new).parts:anchor=anchor.parent
                        originals[str(anchor)]=new
                except (OSError,ValueError):continue
        all_mapping={**originals,**mapping};changed={}
        from .project_store import atomic_json
        for old,new in mapping.items():
            for file in Path(new).rglob('*.json'):
                try:
                    before=json.loads(file.read_text(encoding='utf8'));after=before
                    for source,target in sorted(all_mapping.items(),key=lambda item:-len(item[0])):after=paths(after,Path(source),Path(target))
                    if after!=before:
                        source=Path(old)/file.relative_to(new);expected=original_artifacts.get(str(source))
                        trusted=expected is not None and source.is_file() and digest(source)==expected
                        atomic_json(file,after)
                        if trusted:changed[str(file)]=digest(file)
                except (OSError,ValueError):continue
        for old,new in sorted(mapping.items(),key=lambda v:-len(v[0])):self.study=paths(self.study,Path(old),Path(new))
        for node in self.study['nodes'].values():
            for artifact in node.get('artifacts',[]):
                if artifact['path'] in changed:artifact['sha256']=changed[artifact['path']]
    def save(self,status='RUNNING'):
        self.study['_delta']={'states':sorted(self.touched),'models':sorted(self.changed_models),'nodes':[k for k in self.plan if self.study['nodes'][k]['status'] in ('completed','failed')]};self.study['revision']+=1
        save(self.folder/'study.json',self.study);atomic_json(self.folder/'summary.json',{'format':FORMAT,'schema':SCHEMA,'study_id':self.study['id'],'name':self.study['name'],'settings':self.s.to_dict(),'states':len(self.study['states']),'transitions':len(self.study['transitions']),'plan':self.plan,'status':status,'study_file':'study.json'});(self.folder/'STATUS.txt').write_text(status+'\n')
    def result_state(self,ref):return state_at(self.study,ref)
    def geo(self,ref):return geometry_at(self.study,ref)
    def calculate(self,elements,xyz,charge,mult,s,folder,log=None,**kw):return self.runner.calculate(elements,xyz,charge,mult,s,folder,log,**kw)
    def native(self,g,s=None,name='quantum',**kw):
        s=s or self.s
        return self.calculate(g['elements'],g['xyz_a'],s.charge,s.multiplicity,s,self.node_folder/name,**kw)
    def validate_cached(self,node):
        if node.get('status')!='completed' or node.get('orca_version') not in (None,self.installation.version):return False
        try:return bool(node.get('artifacts')) and all(Path(a['path']).is_file() and digest(a['path'])==a['sha256'] for a in node['artifacts'])
        except OSError:return False
    def execute(self):
        from .task_messages import event
        self.save()
        for position,key in enumerate(self.plan):
            node=self.study['nodes'][key];self.current=key
            if self.validate_cached(node):self.log('Фотофизика: совместимая завершённая задача '+node['title']);continue
            if any(self.study['nodes'][d]['status']!='completed' for d in node['dependencies']):raise InputError('Предшествующая задача не завершена.')
            if node.get('folder'):node.setdefault('attempts',[]).append({'folder':node['folder'],'status':node['status'],'outputs':copy.deepcopy(node.get('outputs',{})),'error':node.get('error')})
            self.node_folder=self.folder/'nodes'/key;self.node_folder.mkdir(parents=True,exist_ok=True);node.update(status='running',folder=str(self.node_folder),started=time.time(),error=None);self.save()
            event(self.log,'phase',phase='photophysics',completed=position,total=len(self.plan),unit='этапов',message=node['title'])
            try:
                outputs=getattr(self,'do_'+node['kind'])(node);node.update(outputs=outputs,status='completed',finished=time.time(),orca_version=self.installation.version)
                atomic_json(self.node_folder/'node-result.json',outputs)
                files={p.resolve() for p in self.node_folder.rglob('*') if p.is_file() and p.suffix not in ('.tmp','.lock')}
                def referenced(value):
                    if isinstance(value,dict):
                        for child in value.values():referenced(child)
                    elif isinstance(value,list):
                        for child in value:referenced(child)
                    elif isinstance(value,str) and len(value)<4096:
                        try:
                            file=Path(value)
                            if file.is_absolute() and file.is_file():files.add(file.resolve())
                        except (OSError,ValueError):pass
                referenced(outputs)
                node['artifacts']=[{'path':str(p),'sha256':digest(p)} for p in sorted(files)]
                self.save()
            except BaseException as error:
                node.update(status='failed',error=str(error),finished=time.time());self.save('FAILED');raise
        self.save('COMPLETE');return self.folder
    def do_imported(self,node):
        raise InputError('Импортированные артефакты недоступны / изменены. Повторно импортируйте исходный результат либо выполните новые расчёты; импорт не подменяется SCF.')
    def do_gs_opt(self,node):
        g=self.geo(node['parameters']['geometry']);s=replace(self.s,calculation='orbitals',td_soc=False)
        result=self.native(g,s,optimize=True);gid=add_geometry(self.study,g['elements'],result['geometry_a'],'optimized','S₀ минимум (частоты не проверены)',node['id']);state=ground(self.study,self.model,gid,node['id']);state['minima'].append(gid);state['active_geometry']=gid;state['root_mappings'][gid]={'root':0,'confidence':'ground state','node':node['id']};assign_energy(self.study,state,gid,result['energy_hartree'],node['id']);self.study['models'][self.model]['reference_geometry']=gid
        from .optimization_history import import_orca
        import_orca(result['folder'],self.node_folder,'S0',s,result);self.touched.add(state['id']);self.changed_models.add(self.model)
        self.molecular_result(result,self.node_folder,'orbitals',settings=s,optimized=True)
        return {'geometry':gid,'state':state['id'],'native_result':result,'energy_hartree':result['energy_hartree'],'analysis_folder':str(self.node_folder)}
    def do_vertical(self,node):
        g=self.geo(node['parameters']['geometry']);s=replace(self.s,calculation='uv',td_soc=False);result=self.native(g,s,uv=('triplet' if s.triplets else 'singlet',max(s.singlets,s.triplets)));native=Path(result['folder']);rows=[]
        for spin,count in [('singlet',s.singlets),('triplet',s.triplets)]:
            if count:rows+=excited_states(native/'orca.out',spin,count)
        geo=g['id'];m=self.study['models'][self.model];m['reference_geometry']=geo;gs=ground(self.study,self.model,geo,node['id']);assign_energy(self.study,gs,geo,result['energy_hartree'],node['id']);gs['active_geometry']=geo;self.touched.add(gs['id']);mapping={'S0':gs['id']};char=characters(native/'orca.out')
        for row in rows:
            label=('S' if row['spin']=='singlet' else 'T')+str(row['index']);same=[st for st in self.study['states'].values() if st['model']==self.model and st['label']==label and st['reference_geometry']==geo and st.get('vertical') and abs(st['vertical']['energy_ev']-row['energy_ev'])<1e-5]
            # Same-root reuse is confined to the identical reference geometry,
            # theory and native energy. Near-degenerate states stay ambiguous.
            degenerate=any(other is not row and other['spin']==row['spin'] and abs(other['energy_ev']-row['energy_ev'])<1e-4 for other in rows)
            if len(same)==1 and not degenerate:state=same[0]
            else:state=self.study['states'][add_state(self.study,self.model,label,row['index'],row['spin'],geo,node['id'],char.get((row['spin'],row['index'])))]
            state['vertical']=copy.deepcopy(row);state['root_mappings'][geo]={'root':row['index'],'confidence':'native root at identical TD reference geometry' if not degenerate else 'near-degenerate: review character','node':node['id']};assign_energy(self.study,state,geo,result['energy_hartree']+row['energy_ev']/HARTREE_V,node['id']);state['character'].update(char.get((row['spin'],row['index']),{}));mapping[label]=state['id'];self.touched.add(state['id'])
            if row['spin']=='singlet':transition(self.study,gs['id'],state['id'],'absorption',None,{'kind':'ORCA_TDDFT','description':'Vertical absorption oscillator strength, not a dark decay rate','node':node['id']},source_geometry=geo,target_geometry=geo,oscillator_strength=row.get('oscillator_strength'))
            state['nto_files']=[str(p) for p in native.glob('*.nto')]
        self.changed_models.add(self.model);self.molecular_result(result,self.node_folder,'uv',settings=s,excited_states=rows)
        return {'geometry':geo,'states':mapping,'native_result':result,'analysis_folder':str(self.node_folder)}
    def do_opt(self,node):
        from .excited_state_optimization import run as optimize
        from .docking import Molecule
        p=node['parameters'];state=self.result_state(p['state']);g=self.geo(p['geometry'])
        if state['label']=='S0':
            # Manual GS optimization still uses the shared native optimizer.
            return self.do_gs_opt({**node,'parameters':{'geometry':g['id']}})
        valid=state.get('root_mappings',{}).get(g['id'])
        if not valid or 'review' in valid['confidence']:raise InputError('У выбранного состояния нет подтверждённого root на исходной геометрии. Сначала сопоставьте его явно.')
        root=valid['root'];roots=max(self.s.singlets,self.s.triplets,self.s.excited_roots,root);s=replace(self.s,calculation='excited_opt',excited_spin=state['spin'],excited_root=root,excited_roots=roots,excited_follow=True,td_soc=False)
        from .excited_solver import configure
        s=configure(s)
        mol=Molecule(g['elements'],np.asarray(g['xyz_a']),state['label'])
        result,info=optimize(mol,s,self.node_folder,self.log,calculate_fn=self.calculate)
        gid=add_geometry(self.study,g['elements'],info['final_geometry_a'],'optimized',state['label']+' минимум (частоты не проверены)',node['id'],state['id']);state['minima'].append(gid);state['active_geometry']=gid;state['root_mappings'][gid]={'root':info['tracking']['final_root'],'confidence':'native FOLLOWIROOT' if info['tracking_reliable'] else 'needs review','node':node['id']};assign_energy(self.study,state,gid,info['energies']['final_excited_total_hartree'],node['id']);state['identity_status']='tracked' if info['tracking_reliable'] else 'needs review'
        state.setdefault('relaxations',[]).append({'from_geometry':g['id'],'to_geometry':gid,'source_node':node['id'],'tracking':info['tracking'],'energies':info['energies'],'coordinate_changes':info['coordinate_changes'],'rate_s1':None});self.touched.add(state['id']);self.molecular_result(result,self.node_folder,'excited_opt',settings=s,excited_optimization=info,optimized=info['validated_stationary_state'])
        if not info['tracking_reliable']:raise InputError('ORCA завершила оптимизацию, но идентификация состояния ненадёжна. Геометрия/траектория сохранены; производные скорости не вычисляются.')
        return {'state':state['id'],'geometry':gid,'tracking':info['tracking'],'native_result':result,'analysis_folder':str(self.node_folder)}
    def do_freq(self,node):
        from .molecular_properties import vibrations
        from .excited_state_optimization import tracking
        p=node['parameters'];state=self.result_state(p['state']);g=self.geo(p['geometry']);mapping=state['root_mappings'].get(g['id'])
        if not mapping or 'review' in mapping['confidence']:raise InputError('Частоты требуют установленного состояния на этой геометрии.')
        if state['label']=='S0':s=replace(self.s,calculation='ir',frequency_scale=1.,frequency_scale_auto=False,thermochemistry_scale=1.,ir_raman=False,td_soc=False);uv=None
        else:s=replace(self.s,calculation='excited_opt',frequency_method='numerical',frequency_scale=1.,ir_raman=False,excited_spin=state['spin'],excited_root=mapping['root'],excited_roots=max(self.s.singlets,self.s.triplets,self.s.excited_roots,mapping['root']),excited_follow=True,td_soc=False,freq_increment_bohr=self.s.esd_es_increment_bohr,freq_central_diff=self.s.esd_es_central_diff,freq_num_trans_invar=self.s.esd_es_trans_invar);uv=(state['spin'],s.excited_roots)
        prior=state['frequencies'].get(g['id'])
        if prior and Path(prior['path']).is_file() and digest(prior['path'])==prior['sha256']:
            names=('functional','basis','solvent','solvation_model','frequency_method','freq_project_tr','freq_trans_invar','freq_increment_bohr','freq_central_diff','freq_num_trans_invar')
            same=all(prior.get('settings',{}).get(k)==s.to_dict()[k] for k in names)
            native_result=Path(prior['path']).parent/'result.json'
            if same and native_result.is_file():
                self.log('Фотофизика: совместимый импортированный / ранее рассчитанный Hessian '+state['label']);self.derive_minima()
                return {'state':state['id'],'geometry':g['id'],'hessian':prior,'native_result':json.loads(native_result.read_text()),'reused_hessian':True,'analysis_folder':self.study['nodes'][prior['node']]['folder']}
        result=self.native(g,s,frequency=True,uv=uv);path=Path(result['folder'])/'job.hess';h=checked_hessian(path,g['elements'],g['xyz_a']);ir=vibrations(result,s,self.node_folder,self.log)
        if uv:
            track=tracking(Path(result['folder'])/'orca.out',mapping['root'],state['spin'])
            if track['changes'] or track['warnings']:raise InputError('Смена / неоднозначность root во время NumFreq; Hessian не допущен к кинетике.')
        minimum_ok=g['id'] in state['minima'] and not bool(np.any(h['frequencies_cm1']<0))
        if g.get('state_id')==state['id'] or state['label']=='S0':self.study['geometries'][g['id']]['minimum_verified']=minimum_ok
        row={'path':str(path),'sha256':digest(path),'normal_modes':str(self.node_folder/'normal_modes.npz'),'frequencies_cm1':h['frequencies_cm1'].tolist(),'masses_u':h['masses_u'].tolist(),'minimum_verified':minimum_ok,'node':node['id'],'settings':s.to_dict()};state['frequencies'][g['id']]=row;self.touched.add(state['id'])
        if np.any(h['frequencies_cm1']<0):self.study['warnings'].append(state['label']+': мнимые частоты; скорости на этой PES заблокированы.')
        if state['label']=='S0':assign_energy(self.study,state,g['id'],result['energy_hartree'],node['id'])
        self.derive_minima()
        self.molecular_result(result,self.node_folder,'ir',settings=s,ir=ir,optimized=g['id'] in state['minima'])
        return {'state':state['id'],'geometry':g['id'],'hessian':row,'native_result':result,'analysis_folder':str(self.node_folder)}
    def derive_minima(self):
        from .normal_modes import align
        m=self.study['models'][self.model];ground_state=self.study['states'].get(m['ground_state']);ref=m['reference_geometry']
        if not ground_state:return
        gf=ground_state['frequencies'].get(ref)
        if not gf or not gf['minimum_verified']:return
        gh=read_hessian(gf['path']);e0=ground_state['energies'][ref]['hartree']
        for state in self.study['states'].values():
            if state['model']!=self.model or state['label']=='S0':continue
            for gid in state['minima']:
                ef=state['frequencies'].get(gid)
                if not ef or not ef['minimum_verified'] or gid not in state['energies']:continue
                eh=read_hessian(ef['path']);delta=align(eh['geometry_a'],gh['geometry_a'],gh['masses_u'])-gh['geometry_a'];q=gh['q'].T@(delta*np.sqrt(gh['masses_u'])[:,None]).ravel();adiabatic=(state['energies'][gid]['hartree']-e0)*HARTREE_V
                value={'adiabatic_ev':adiabatic,'E00_ev':adiabatic+.5*(eh['frequencies_cm1'].sum()-gh['frequencies_cm1'].sum())/EV_CM,'definition':'two verified harmonic minima; electronic gap + raw scale=1 ZPE difference, not a free energy','rmsd_a':float(np.sqrt(np.average(np.sum(delta*delta,axis=1),weights=gh['masses_u']))),'gs_deltaQ_sqrt_u_a':q.tolist()}
                relaxation=next((r for r in reversed(state.get('relaxations',[])) if r['to_geometry']==gid),None)
                if relaxation:
                    en=relaxation['energies'];value['vertical_emission_ev']=en.get('vertical_reverse_gap_ev');value['excited_reorganization_ev']=en.get('excited_relaxation_ev');value['ground_reorganization_ev']=(en['final_ground_total_hartree']-e0)*HARTREE_V;value['total_reorganization_ev']=value['ground_reorganization_ev']+en['excited_relaxation_ev']
                state.setdefault('minimum_properties',{})[gid]=value;self.touched.add(state['id'])
                if value['rmsd_a']>.5:self.study['warnings'].append(state['label']+': RMSD >0.5 Å; гармоническая модель требует проверки.')
    def frequency(self,key,require_minimum=True):
        out=self.study['nodes'][key]['outputs'];row=out['hessian'];g=self.study['geometries'][out['geometry']];state=self.study['states'][out['state']]
        if require_minimum and not row['minimum_verified']:raise InputError(state['label']+': для скорости нужны подтверждённый минимум и отсутствие мнимых частот.')
        h=checked_hessian(Path(row['path']),g['elements'],g['xyz_a']);return state,g,row,h
    def do_spectrum(self,node):
        p=node['parameters'];state=self.result_state(p['state']);gs,g,gh,raw=self.frequency(p['gs_frequency'],False);kind=p['mode']
        if state['spin']!='singlet':raise InputError('Для триплетного испускания выберите PHOSP с SOC, а не FLUOR.')
        mapping=state['root_mappings'].get(g['id'])
        if not mapping or 'review' in mapping['confidence']:raise InputError('Нет подтверждённого синглетного корня на GS-геометрии.')
        root=mapping['root'];files={'gs.hess':gh['path']};options={'kind':kind,'states':[root],'gs':'gs.hess'};es=None
        if self.s.esd_method=='AH':
            es,eg,eh,eraw=self.frequency(p['es_frequency'],True)
            if es['id']!=state['id']:raise InputError('ES Hessian принадлежит другому состоянию.')
            if es['root_mappings'][eg['id']]['root']!=root:raise InputError('Корень AH изменил номер; необходима явная проверка сопоставления ESD.')
            if not np.allclose(raw['masses_u'],eraw['masses_u'],atol=1e-6):raise InputError('GS / ES изотопные массы различны.')
            files['es.hess']=eh['path'];options['es']='es.hess'
        s=replace(self.s,calculation='vibronic',td_soc=False,esd_writehess=False)
        result=self.native(g,s,name='esd',uv=('singlet',max(s.singlets,root)),esd=options,extra_files=files,frequency_extra=frequency_controls(s));payload=self.spectral_payload(node,result,kind,root,gs,g,gh,es)
        if kind=='fluor':
            parsed=rate(Path(result['folder'])/'orca.out','fluorescence');active_geo=state['active_geometry'];confidence=self.s.esd_method=='AH'
            if not confidence:
                file=Path(result['folder'])/'job.ES.hess'
                if file.is_file():
                    native_h=read_hessian(file);active_geo=add_geometry(self.study,g['elements'],native_h['geometry_a'],'approximate',state['label']+' '+s.esd_method,node['id'],state['id']);payload['approximate_geometry']=active_geo
            transition(self.study,state['id'],gs['id'],'fluorescence',parsed['rate_s1'],{'kind':'ORCA_ESD','description':'Native '+s.esd_method+' fluorescence; '+str(parsed['source_output']),'node':node['id']},source_geometry=active_geo,target_geometry=g['id'],temperature_k=s.esd_temp_k,identity_confirmed=confidence,details=parsed)
        atomic_json(self.node_folder/'vibronic.json',payload);self.touched.add(state['id']);self.molecular_result(self.study['nodes'][p['gs_frequency']]['outputs']['native_result'],self.node_folder,'vibronic',vibronic=payload)
        return {'state':state['id'],'geometry':state['active_geometry'],'spectrum':payload,'analysis_folder':str(self.node_folder)}
    def spectral_payload(self,node,result,kind,root,gs,g,gh,es=None):
        electronic=self.result_state(node['parameters']['state']);folder=Path(result['folder']);records=[]
        for i,path in enumerate(sorted(folder.glob('job.spectrum*'))):
            a,columns,header=read_spectrum(path);dest=self.node_folder/f'spectrum-{kind}-{i}.csv';np.savetxt(dest,a,delimiter=',',header=','.join(columns),comments='');records.append({'kind':kind,'roots':[root],'file':dest.name,'native_file':str(path),'columns':columns,'native_header':header,'label':kind.upper()+' '+str(root)+' '+path.name,'total':path.name=='job.spectrum'})
        if not records:raise InputError('ORCA не записала спектр '+kind+'; стадия не считается завершённой.')
        modes=[]
        for label,state in [('GS',gs),('ES',es)]:
            if state is None:continue
            f=state.get('frequencies',{}).get(state['active_geometry'])
            if f:
                destination=self.node_folder/'modes'/label;portable_modes(Path(f['path']),destination,self.s,self.log);modes.append({'label':label,'folder':'modes/'+label,'kind':'native state Hessian'})
        diag=diagnostics(folder/'orca.out');payload={'format':'FGLab-vibronic','schema':1,'method':self.s.esd_method,'method_description':'Photophysics native ORCA_ESD · '+self.s.esd_method,'settings':self.s.to_dict(),'elements':g['elements'],'geometry_a':g['xyz_a'],'spectra':records,'ground_minimum_confirmed':gh.get('minimum_verified',False),'states':{str(root):{kind+'_native':diag,'energies':electronic.get('minimum_properties',{}).get(electronic['active_geometry'],{}),'gs_normal_displacements_sqrt_u_a':electronic.get('minimum_properties',{}).get(electronic['active_geometry'],{}).get('gs_deltaQ_sqrt_u_a',[])}},'modes':modes,'vertical_states':[],'warnings':diag['warnings'],'native_runs':[{'kind':kind,'diagnostics':diag}],'intensity_convention':{'abs':'molar extinction; no density Jacobian','fluor':'arbitrary spectral density','phosp':'arbitrary spectral density; sublevel weighting recorded separately'},'assignments':'No individual-band quantum assignments inferred from path-integral ESD.'}
        for state in self.study['states'].values():
            if state['model']==self.model and state.get('vertical'):payload['vertical_states'].append(state['vertical'])
        atomic_json(self.node_folder/'vibronic.json',payload);return payload
    def do_soc(self,node):
        from .orca_soc import parse
        p=node['parameters'];g=self.geo(p['geometry']);s=replace(self.s,calculation='uv',td_soc=True,soc_printlevel=4)
        result=self.native(g,s,uv=('triplet',max(s.singlets,s.triplets)));soc=parse(Path(result['folder'])/'orca.out',require_transitions=False)
        if not soc['couplings']:raise InputError('ORCA не записала SOCME; величины не заменяются нулями.')
        atomic_json(self.node_folder/'soc.json',soc);self.molecular_result(result,self.node_folder,'uv',soc=soc,excited_states=excited_states(Path(result['folder'])/'orca.out','singlet',s.singlets))
        return {'geometry':g['id'],'soc':soc,'native_result':result,'analysis_folder':str(self.node_folder)}
    def pair_data(self,node):
        p=node['parameters'];a,ag,ah,am=self.frequency(p['initial_frequency']);b,bg,bh,bm=self.frequency(p['final_frequency']);source=self.result_state(p['source']);target=self.result_state(p['target'])
        if a['id']!=source['id'] or b['id']!=target['id']:raise InputError('Hessian / физическое состояние не совпадают с каналом.')
        if not np.allclose(am['masses_u'],bm['masses_u'],atol=1e-6):raise InputError('Изотопные массы двух PES различаются.')
        if source['model']!=target['model']:raise InputError('Несогласованные электронные модели канала.')
        gap=(source['energies'][ag['id']]['hartree']-target['energies'][bg['id']]['hartree'])*CM1_HARTREE
        return source,target,ag,bg,ah,bh,gap
    def root_at(self,state,geometry,override=None,confirmed=False):
        row=state['root_mappings'].get(geometry)
        if row and row['confidence'] not in ('needs review','near-degenerate: review character'):return row['root'],True
        if override is not None and confirmed:return int(override),True
        return state['root'],False
    def do_isc(self,node):return self.spin_rate(node,'isc')
    def do_risc(self,node):return self.spin_rate(node,'risc')
    def spin_rate(self,node,kind):
        a,b,ag,bg,ah,bh,gap=self.pair_data(node);p=node['parameters'];opts=p['options'];so=self.study['nodes'][p['soc_node']]['outputs'];sg=self.study['geometries'][so['geometry']]
        singlet=a if a['spin']=='singlet' else b;triplet=b if b['spin']=='triplet' else a
        if singlet['spin']!='singlet' or triplet['spin']!='triplet':raise InputError('ISC adapter поддерживает только S↔T.')
        sr,sm=self.root_at(singlet,sg['id'],opts.get('sroot_override'),opts.get('mapping_confirmed'));tr,tm=self.root_at(triplet,sg['id'],opts.get('troot_override'),opts.get('mapping_confirmed'))
        entry=next((r for r in so['soc']['couplings'] if r['singlet']==sr and r['triplet']==tr),None)
        if entry is None:raise InputError('Нет SOCME выбранной S/T-пары на этой геометрии.')
        components=np.asarray(entry['components_zxy_cm1']);socnorm=float(np.linalg.norm(components));details=[];files={'initial.hess':ah['path'],'final.hess':bh['path']};s=replace(self.s,td_soc=False,esd_writehess=False,esd_doht=bool(opts.get('doht',self.s.esd_doht)))
        if self.s.esd_doht and not s.esd_doht:self.study['warnings'].append('T→S₀ без излучения: FC-модель с готовым SOCME; HT для S₀ не заявлен этим адаптером.')
        if s.esd_doht:
            # Native HT differentiates at the final geometry; no silent
            # interpretation of GS-reference indices at another geometry.
            sg=bg;sr,sm=self.root_at(singlet,bg['id'],opts.get('sroot_override'),opts.get('mapping_confirmed'));tr,tm=self.root_at(triplet,bg['id'],opts.get('troot_override'),opts.get('mapping_confirmed'))
            if not sm or not tm:raise InputError('ISC HT на конечной геометрии требует подтверждённого SROOT/TROOT. Укажите сопоставление в настройках канала; FC при reference-геометрии остаётся отдельной моделью.')
            for sublevel in (-1,0,1):
                op={'operation':kind,'dele_cm1':gap,'sroot':sr,'troot':tr,'sublevel':sublevel,'rate_only':False}
                result=self.native(sg,s,name='HT-'+str(sublevel),uv=('triplet',max(s.singlets,s.triplets,sr,tr)),photo=op,extra_files=files,frequency_extra=frequency_controls(s));details.append(rate(Path(result['folder'])/'orca.out',kind))
            value=sum(r['rate_s1'] for r in details)/(3 if a['spin']=='triplet' else 1);aggregation='sum final triplet sublevels' if a['spin']=='singlet' else 'equal equilibrium average of initial triplet sublevels'
        else:
            effective=socnorm/CM1_HARTREE/(np.sqrt(3) if a['spin']=='triplet' else 1)
            op={'operation':kind,'dele_cm1':gap,'socme_au':effective,'rate_only':True};result=self.native(bg,s,name='FC-rate',photo=op,extra_files=files);parsed=rate(Path(result['folder'])/'orca.out',kind);details=[parsed];value=parsed['rate_s1'];aggregation='SOC effective sqrt(sum |SOC|²)' + (' / sqrt(3) for equilibrated initial triplet' if a['spin']=='triplet' else '')
        process='triplet_nr' if a['spin']=='triplet' and b['label']=='S0' else 'risc' if a['spin']=='triplet' else 'isc'
        record=transition(self.study,a['id'],b['id'],process,value,{'kind':'ORCA_ESD','description':'Native '+kind.upper()+'; '+aggregation,'node':node['id']},source_geometry=ag['id'],target_geometry=bg['id'],temperature_k=s.esd_temp_k,identity_confirmed=sm and tm,details={'sublevels':details,'aggregation':aggregation,'soc_geometry':sg['id'],'soc_norm_cm1':socnorm,'dele_cm1_without_zpe':gap,'condon_approximation':not s.esd_doht})
        if not(sm and tm):self.study['warnings'].append('SOC/ISC root assignment unverified: '+a['label']+' → '+b['label']+'; rate excluded from quantitative kinetics.')
        if not s.esd_doht and socnorm<5:self.study['warnings'].append('SOC <5 cm⁻¹: FC-ISC может существенно недооценивать вибронный вклад; рассмотрите HT с проверкой состояний.')
        return {'channel':record['id'],'rate':record,'geometry':ag['id'],'native_result':result}
    def do_ic(self,node):
        a,b,ag,bg,ah,bh,gap=self.pair_data(node)
        if a['spin']!='singlet' or b['label']!='S0':raise InputError('Нативный ESD(IC) реализован для Sn→S0; не для произвольных Sn→Sm.')
        root,known=self.root_at(a,bg['id'])
        if not known:raise InputError('Нет установленного корня Sn на S0-геометрии для NACME.')
        s=replace(self.s,calculation='uv',td_soc=False,esd_writehess=False);op={'operation':'ic','dele_cm1':gap,'root':root,'etf':node['parameters']['options'].get('etf',True)}
        result=self.native(bg,s,name='IC',uv=('singlet',max(s.singlets,root)),photo=op,extra_files={'gs.hess':bh['path'],'es.hess':ah['path']},frequency_extra=frequency_controls(s));parsed=rate(Path(result['folder'])/'orca.out','ic');parsed.update(dele_cm1_without_zpe=gap,tda=s.tda,etf=op['etf'])
        if s.tda:self.study['warnings'].append('ESD(IC) использует явно выбранную TDA; full TDDFT + ETF рекомендуется ORCA.')
        record=transition(self.study,a['id'],b['id'],'ic',parsed['rate_s1'],{'kind':'ORCA_ESD','description':'Native IC / NACME, ETF='+str(op['etf']),'node':node['id']},source_geometry=ag['id'],target_geometry=bg['id'],temperature_k=s.esd_temp_k,details=parsed)
        return {'channel':record['id'],'rate':record,'geometry':ag['id'],'native_result':result}
    def do_phosp(self,node):
        from .photophysics_kinetics import triplet_average
        a,b,ag,bg,ah,bh,gap=self.pair_data(node)
        if a['spin']!='triplet' or b['label']!='S0':raise InputError('PHOSP adapter: Tn→S0.')
        p=node['parameters'];opts=p['options'];soc=self.study['nodes'][p['soc_node']]['outputs']['soc'];roots=opts.get('soc_roots') or [];confirmed=opts.get('soc_roots_confirmed',False)
        if not roots:
            candidates={}
            # Require actual spin-free triplet character, not simply the first
            # three eigenstates of an arbitrary SOC calculation.
            for row in soc.get('state_components',[]):
                if abs(row['spin']-1)<1e-6 and row['spin_free_root']==a['root']:candidates[row['state']]=candidates.get(row['state'],0)+row['weight']
            roots=[k for k,v in candidates.items() if v>=.7]
            confirmed=len(roots)==3
        if len(roots)!=3 or len(set(roots))!=3:raise InputError('PHOSP требует три подтверждённых SOC roots данного триплета. Укажите их в настройках канала после анализа SOC/QDPT; первые три уровня автоматически не предполагаются.')
        if opts.get('soc_roots') and not confirmed:raise InputError('Подтвердите соответствие трёх SOC eigenstates выбранному триплету.')
        results=[];s=replace(self.s,calculation='uv',td_soc=False,esd_writehess=False)
        for root in roots:
            op={'operation':'phosp','dele_cm1':gap,'soc_root':int(root)};result=self.native(bg,s,name='sublevel-'+str(root),uv=('triplet',max(s.singlets,s.triplets)),photo=op,extra_files={'gs.hess':bh['path'],'ts.hess':ah['path']},frequency_extra=frequency_controls(s));results.append(rate(Path(result['folder'])/'orca.out','phosp'))
        eigen={r['index']:r['energy_cm1'] for r in soc.get('eigenvalues',[])};energies=None
        if opts.get('sublevel_mode')=='boltzmann':
            if any(int(r) not in eigen for r in roots):raise InputError('Для теплового усреднения нужны нативные энергии именно выбранных SOC-подуровней.')
            energies=[eigen[int(r)] for r in roots]
        average=triplet_average([r['rate_s1'] for r in results],s.esd_temp_k,energies);average.update(soc_roots=roots,sublevels=results,dele_cm1_without_zpe=gap,refraction='native ORCA factor retained once; no external multiplication')
        record=transition(self.study,a['id'],b['id'],'phosphorescence',average['rate_s1'],{'kind':'ORCA_ESD','description':'Native PHOSP; three matched SOC sublevels, '+average['model'],'node':node['id']},source_geometry=ag['id'],target_geometry=bg['id'],temperature_k=s.esd_temp_k,identity_confirmed=bool(confirmed),details=average)
        # Keep all native spectra and construct the same weighted observable.
        spectra=[]
        for root,weight in zip(roots,average['weights']):
            native=self.node_folder/('sublevel-'+str(root));a_grid,cols,head=read_spectrum(native/'job.spectrum');spectra.append((a_grid,weight))
        axis=spectra[0][0][:,0]
        if any(arr.shape!=spectra[0][0].shape or not np.allclose(arr[:,0],axis) for arr,w in spectra):raise InputError('Сетки PHOSP-подуровней различны; усреднение без согласования не выполняется.')
        combined=spectra[0][0].copy();combined[:,1:]=sum(arr[:,1:]*w for arr,w in spectra);dest=self.node_folder/'phosphorescence.csv';np.savetxt(dest,combined,delimiter=',',header=','.join(cols),comments='');payload={'format':'FGLab-vibronic','schema':1,'method':'AH','method_description':'Native PHOSP · weighted triplet sublevels','settings':s.to_dict(),'elements':bg['elements'],'geometry_a':bg['xyz_a'],'spectra':[{'kind':'phosp','roots':roots,'file':dest.name,'columns':cols,'label':'PHOSP · weighted','total':True}],'states':{},'modes':[],'warnings':[],'triplet_average':average}
        for label,hess in [('GS',bh),('TS',ah)]:
            mode_folder=self.node_folder/'modes'/label;portable_modes(Path(hess['path']),mode_folder,s,self.log);payload['modes'].append({'label':label,'folder':'modes/'+label,'kind':'native '+label+' Hessian'})
        payload['states']={str(a['root']):{'energies':a.get('minimum_properties',{}).get(ag['id'],{}),'phosp_native':average}};payload['ground_minimum_confirmed']=bh['minimum_verified'];atomic_json(self.node_folder/'vibronic.json',payload)
        self.molecular_result(self.study['nodes'][p['gs_frequency']]['outputs']['native_result'],self.node_folder,'vibronic',vibronic=payload)
        return {'channel':record['id'],'rate':record,'spectrum':payload,'analysis_folder':str(self.node_folder),'geometry':ag['id']}
    def do_ci(self,node):
        p=node['parameters'];a=self.result_state(p['source']);b=self.result_state(p['target']);g=self.geo(p['geometry']);opts=p['options'];sf=a['label']=='S0' or b['label']=='S0'
        if a['spin']!=b['spin']:raise InputError('CI требует двух состояний одной мультиплетности; используйте MECP для разных спиновых PES.')
        if sf:
            if not opts.get('sf_roots_confirmed'):raise InputError('S0/Sn CI требует SF-TDA от триплетного референса и явного подтверждения двух singlet-like SF roots; обычная TDDFT топология S0/S1 не используется.')
            i,j=int(opts.get('sf_iroot',1)),int(opts.get('sf_jroot',3));s=replace(self.s,calculation='uv',multiplicity=3,tda=True,td_soc=False)
        else:i,j=a['root'],b['root'];s=replace(self.s,calculation='uv',td_soc=False)
        op={'operation':'sf_ci' if sf else 'ci','iroot':i,'jroot':j,'spin':a['spin'],'method':opts.get('method','UBP'),'etol_hartree':float(opts.get('etol_hartree',1e-4))};uv=('singlet' if sf else a['spin'],max(self.s.singlets,self.s.triplets,i,j))
        if sf:
            initial=self.native(g,s,name='SF-reference',uv=uv,photo={'operation':'sf_sp','iroot':i});chars=characters(Path(initial['folder'])/'orca.out');singlets={r['native_root'] for r in chars.values() if r['spin']=='singlet' and (r.get('native_multiplicity')==1 or r.get('spin_s2',100)<.3)}
            if not {i,j}<=singlets:raise InputError('Выбранные SF roots не распознаны как два singlet-like состояния; проверьте SF-reference/orca.out.')
        result=self.native(g,s,name='crossing',optimize=True,uv=uv,photo=op);data=crossing(Path(result['folder'])/'orca.out');final={**g,'xyz_a':result['geometry_a']}
        evaluation=self.native(final,s,name='crossing-evaluation',uv=uv,photo={'operation':'sf_sp','iroot':i} if sf else None);chars=characters(Path(evaluation['folder'])/'orca.out');spin='singlet' if sf else a['spin'];one,two=chars.get((spin,i)),chars.get((spin,j))
        if sf and any(r and not (r.get('native_multiplicity')==1 or r.get('spin_s2',100)<.3) for r in (one,two)):raise InputError('SF crossing потерял singlet-like характер; сохраните и проверьте native output.')
        if not one or not two:raise InputError('Не прочитаны энергии обеих CI поверхностей на итоговой геометрии.')
        energies=[evaluation['energy_hartree']+r['energy_hartree_vs_reference'] for r in (one,two)];data.update(absolute_energies_hartree=energies,method='SF-TDA / triplet reference' if sf else 'TDDFT/TDA excited-state pair',energy_model_separate=sf,algorithm=op['method'],etol_hartree=op['etol_hartree'],gap_validated=abs(energies[0]-energies[1])<=op['etol_hartree'])
        if not sf:
            levels=[state['energies'].get(state['active_geometry'],{}).get('hartree') for state in (a,b)];data['difference_to_active_minima_ev']=[None if e is None else (sum(energies)/2-e)*HARTREE_V for e in levels]
        else:data['reference_note']='SF energy scale is separate; canonical TDDFT minimum energies are not subtracted.'
        gid=add_geometry(self.study,g['elements'],result['geometry_a'],'crossing','CI '+a['label']+'/'+b['label'],node['id']);key=uid('crossing');self.study['crossings'][key]={'id':key,'model':self.model,'kind':'CI','states':[a['id'],b['id']],'geometry':gid,'source_node':node['id'],**data};return {'crossing':key,'geometry':gid,'native_result':result}
    def do_mecp(self,node):
        p=node['parameters'];a=self.result_state(p['source']);b=self.result_state(p['target']);g=self.geo(p['geometry']);opts=p['options']
        if {a['label'],b['label']}!={'S0','T1'}:raise InputError('Подтверждённый DFT MECP adapter — только низшие S0/T1 спиновые поверхности, не произвольные TDDFT Sn/Tm.')
        s=replace(self.s,calculation='orbitals',multiplicity=1,td_soc=False);op={'operation':'mecp','second_multiplicity':3,'effective_hessian':bool(opts.get('effective_hessian',False))};result=self.native(g,s,name='MECP',optimize=True,photo=op);data=crossing(Path(result['folder'])/'orca.out');fg={**g,'xyz_a':result['geometry_a']};energies=[]
        for mult in (1,3):energies.append(self.native(fg,replace(s,multiplicity=mult),name='PES-'+str(mult))['energy_hartree'])
        data.update(absolute_energies_hartree=energies,method='lowest RKS/UKS spin surfaces; not a general excited-state MECP',energy_model_separate=True,effective_hessian_requested=op['effective_hessian'],gap_validated=abs(energies[0]-energies[1])<=float(opts.get('etol_hartree',1e-4)),reference_note='UKS T1 energy is not equated to spin-adapted TDDFT T1; no barrier-to-rate conversion.')
        gid=add_geometry(self.study,g['elements'],result['geometry_a'],'crossing','MECP S0/T1 (RKS/UKS)',node['id']);key=uid('crossing');self.study['crossings'][key]={'id':key,'model':self.model,'kind':'MECP','states':[a['id'],b['id']],'geometry':gid,'source_node':node['id'],**data};return {'crossing':key,'geometry':gid,'native_result':result}
    def molecular_result(self,result,folder,calculation,settings=None,**properties):
        from . import __version__
        from .orbital_store import save as save_orbitals
        folder=Path(folder);s=replace(settings or self.s,calculation=calculation);summary={'format':'FGLab-molecule-result','schema_version':2,'version':__version__,'engine':'ORCA '+result.get('version',self.installation.version),'calculation':calculation,'settings':s.to_dict(),'elements':result['elements'],'geometry_a':result['geometry_a'],'energy_hartree':result.get('energy_hartree'),'molecule':self.study['name'],'source':self.study['molecule'].get('source',''),'photophysics':{'study_id':self.study['id'],'node_id':self.current},'optimized':False,**properties}
        from .photophysics_project import result_reference
        project=next((p for p in folder.parents if p.name=='results'),None)
        state_ref=self.study['nodes'][self.current]['parameters'].get('state')
        if state_ref:
            summary['electronic_state']=self.result_state(state_ref)['label']
        elif self.study['nodes'][self.current]['kind']=='gs_opt':summary['electronic_state']='S0'
        if project is not None:
            reference=result_reference(self.study,self.study['nodes'][self.current],result,folder,project.parent)
            # A new optimum must establish its own variant; other results link
            # to the exact optimum already registered in the common catalogue.
            if self.study['nodes'][self.current]['kind'] not in ('opt','gs_opt'):summary['property_geometry_reference']=reference
            elif reference.get('geometry_ids'):summary['geometry_reference']=reference
        if result.get('orbitals'):
            from .molecule_calc import frontier_orbitals
            summary['orbitals']=frontier_orbitals(copy.deepcopy(result));save_orbitals(result,folder)
        atomic_json(folder/'input.json',{'molecule':self.study['molecule'],'geometry_reference':self.study.get('binding',{}).get('geometry_reference')});atomic_json(folder/'summary.json',summary);(folder/'STATUS.txt').write_text('COMPLETE\n')
        from .molecule_calc import write_results
        write_results(folder,summary)

def run(data,log=print):
    from .projects import create_result_folder
    from .task_messages import event
    folder=create_result_folder(data['settings']['output'],'photophysics').resolve();folder.mkdir(parents=True,exist_ok=True);atomic_json(folder/'input.json',data)
    with (folder/'run.log').open('w',encoding='utf8',buffering=1) as journal:
        def report(line):journal.write(str(line)+'\n');log(line)
        engine=PhotophysicsEngine(data,folder,report)
        try:engine.execute()
        except BaseException:
            import traceback
            (folder/'error.txt').write_text(traceback.format_exc(),encoding='utf8');raise
    log('PHOTOPHYSICS_DONE '+str(folder));event(log,'finish',status='completed',message='Фотофизическая ветвь завершена; кинетика пересчитывается клиентом.');return folder
