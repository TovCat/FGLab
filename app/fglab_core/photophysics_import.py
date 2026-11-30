"""Adopt compatible saved molecular results without a new quantum calculation."""
from pathlib import Path
import copy,json,re
import numpy as np
from .photophysics_model import *
from .photophysics_workflow import settings_for
from .spectroscopy_cache import digest
from .vibronic_calculation import checked_hessian

def import_result(study,folder,cancel=None):
    from .docking import Molecule
    from .orca_policy import require_molecular_result
    from .orca_output import read_hessian
    from .photophysics_kinetics import cancelled
    folder=Path(folder).resolve();summary=json.loads((folder/'summary.json').read_text(encoding='utf8'));require_molecular_result(summary)
    if (folder/'STATUS.txt').is_file() and (folder/'STATUS.txt').read_text().strip()!='COMPLETE':raise InputError('Импорт молекулярного результата требует завершённого расчёта; частичное фотофизическое исследование открывается через study.json.')
    study=copy.deepcopy(study);elements=summary['elements'];xyz=np.asarray(summary['geometry_a']);original=study['molecule']
    if elements!=original['elements']:raise InputError('Атомный порядок / элементы результата отличаются от молекулы исследования.')
    data=dict(summary['settings']);data['output']='';s=settings_for(data,Molecule(elements,xyz));model=ensure_model(study,s.to_dict());m=study['models'][model];source=signature({'study':study['id'],'imported_summary':digest(folder/'summary.json')})[:32]
    if source in study['nodes']:return study
    gid=next((k for k,g in study['geometries'].items() if g['elements']==elements and np.allclose(g['xyz_a'],xyz,atol=1e-7)),None)
    if gid is None:gid=add_geometry(study,elements,xyz,'imported','Импорт '+folder.name,source)
    es=summary.get('excited_optimization');vib=summary.get('vibronic');touched=set();mapping={}
    def gs_at(geometry,e,minimum_ok=False):
        st=ground(study,model,geometry,source);assign_energy(study,st,geometry,e,source);st['root_mappings'][geometry]={'root':0,'confidence':'native ground result','node':source}
        if minimum_ok and geometry not in st['minima']:st['minima'].append(geometry)
        if not m['reference_geometry']:m['reference_geometry']=geometry;st['active_geometry']=geometry
        mapping['S0']=st['id'];touched.add(st['id']);return st
    def frequencies(state,geometry,path,normal=None):
        if not path or not Path(path).is_file():return
        h=checked_hessian(Path(path),elements,study['geometries'][geometry]['xyz_a']);valid=geometry in state['minima'] and not np.any(h['frequencies_cm1']<0)
        state['frequencies'][geometry]={'path':str(path),'sha256':digest(path),'normal_modes':str(normal or ''),'frequencies_cm1':h['frequencies_cm1'].tolist(),'masses_u':h['masses_u'].tolist(),'minimum_verified':bool(valid),'node':source,'settings':s.to_dict()};study['geometries'][geometry]['minimum_verified']=bool(valid)
    if es:
        initial=add_geometry(study,elements,es['initial_geometry_a'],'imported','S₀ reference · '+folder.name,source);gs=gs_at(initial,es['initial_ground_energy_hartree'],es.get('initial_ground_minimum_same_theory',False));spin=es['spin'];root=es['requested_root'];label=('S' if spin=='singlet' else 'T')+str(root);state=study['states'][add_state(study,model,label,root,spin,initial,source)]
        before=next(r for r in es['initial_states'] if r['spin']==spin and r['index']==root);state['vertical']=before;assign_energy(study,state,initial,es['energies']['initial_excited_total_hartree'],source);assign_energy(study,state,gid,es['energies']['final_excited_total_hartree'],source);state['minima'].append(gid);state['active_geometry']=gid;state['root_mappings'][gid]={'root':es['tracking']['final_root'],'confidence':'native FOLLOWIROOT' if es.get('tracking_reliable') else 'needs review','node':source};state['identity_status']='tracked' if es.get('tracking_reliable') else 'needs review';state['relaxations']=[{'from_geometry':initial,'to_geometry':gid,'source_node':source,'tracking':es['tracking'],'energies':es['energies'],'coordinate_changes':es.get('coordinate_changes',[]),'rate_s1':None}];mapping[label]=state['id'];touched.add(state['id']);reference=initial
    elif vib:
        gs=gs_at(gid,summary['energy_hartree'],vib.get('ground_minimum_confirmed',False));reference=gid
        for row in vib.get('vertical_states',[]):
            if row['spin']!='singlet':continue
            label='S'+str(row['index']);state=study['states'][add_state(study,model,label,row['index'],'singlet',gid,source)];state['vertical']=row;assign_energy(study,state,gid,summary['energy_hartree']+row['energy_ev']/HARTREE_V,source);mapping[label]=state['id'];touched.add(state['id'])
        frequencies(gs,gid,folder/'gs-frequency/job.hess',folder/'vibronic-modes/GS/normal_modes.npz')
        for root,info in vib.get('states',{}).items():
            label='S'+root
            if label not in mapping or info.get('kind')!='full AH':continue
            st=study['states'][mapping[label]];en=info.get('energies',{});geometry=add_geometry(study,elements,info['geometry_a'],'optimized',label+' AH (import)',source,st['id']);st['minima'].append(geometry);st['active_geometry']=geometry;st['identity_status']='tracked';st['root_mappings'][geometry]={'root':info['tracking']['final_root'],'confidence':'native FOLLOWIROOT','node':source};assign_energy(study,st,geometry,en['final_excited_total_hartree'],source);frequencies(st,geometry,folder/f'ES-{root}/frequency/job.hess',folder/f'vibronic-modes/ES-{root}/normal_modes.npz')
            st['minimum_properties']={geometry:{k:v for k,v in en.items() if isinstance(v,(float,int,str))}}
            diag=info.get('fluor_native',{}).get('native_scalars',{});kr=diag.get('radiative_rate_s-1')
            if kr is not None:transition(study,st['id'],gs['id'],'fluorescence',kr,{'kind':'imported_ORCA_ESD','description':str(folder),'node':source},source_geometry=geometry,target_geometry=gid,temperature_k=vib['settings']['esd_temp_k'])
    else:
        if summary.get('energy_hartree') is None:raise InputError('В результате нет основной электронной энергии.')
        gs=gs_at(gid,summary['energy_hartree'],bool(summary.get('optimized')));reference=gid
        for row in summary.get('excited_states',[]):
            if row['spin'] not in ('singlet','triplet'):continue
            label=('S' if row['spin']=='singlet' else 'T')+str(row['index']);st=study['states'][add_state(study,model,label,row['index'],row['spin'],gid,source)];st['vertical']=row;assign_energy(study,st,gid,summary['energy_hartree']+row['energy_ev']/HARTREE_V,source);mapping[label]=st['id'];touched.add(st['id'])
        path=next((p for p in (folder/'orca_state/job.hess',folder/'quantum/job.hess') if p.is_file()),None)
        if summary.get('ir'):frequencies(gs,gid,path,folder/'normal_modes.npz')
    # Reproduce native vertical absorption channels when adopting project data.
    for key in touched:
        st=study['states'][key]
        if st['label']=='S0' or st['spin']!='singlet' or not st.get('vertical'):continue
        ref=st['reference_geometry'];gs=study['states'][m['ground_state']]
        if ref not in gs['energies']:continue
        transition(study,gs['id'],key,'absorption',None,{'kind':'imported_ORCA_TDDFT','description':'Native vertical oscillator strength; no decay-rate inference','node':source},source_geometry=ref,target_geometry=ref,oscillator_strength=st['vertical'].get('oscillator_strength'))
    artifacts=[]
    for p in folder.rglob('*'):
        cancelled(cancel)
        if p.is_file() and p.suffix in ('.json','.hess','.npz','.out','.gbw','.wfx','.nto'):artifacts.append({'path':str(p),'sha256':digest(p)})
    version=re.search(r'(\d+\.\d+\.\d+)',str(summary.get('engine','')))
    study['nodes'][source]={'id':source,'kind':'imported','title':'Импорт '+folder.name,'model':model,'contract':{'source_sha256':digest(folder/'summary.json')},'parameters':{},'dependencies':[],'status':'completed','folder':str(folder),'orca_version':version[1] if version else None,'relative_cost':0,'outputs':{'geometry':reference,'states':mapping,'analysis_folder':str(folder)},'artifacts':artifacts}
    study.setdefault('sources',[]).append({'source_folder':str(folder),'summary_sha256':digest(folder/'summary.json'),'node':source});study['_delta']={'states':list(touched),'models':[model],'nodes':[source]};study['revision']+=1
    return study
