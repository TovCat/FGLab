"""One queued molecular group: shared geometry, independent property models.

Algorithms remain in molecule_calc. The group owns sequencing/provenance only.
"""
from dataclasses import replace
from pathlib import Path
import copy,json,time,uuid
from concurrent.futures import CancelledError
from .models import InputError
from .molecule_settings import MoleculeSettings,CALCULATIONS
FORMAT='FGLab-molecule-workflow';SCHEMA=1
PROPERTIES={'charges':'Заряды','ip_ea':'IP/EA','polarizability':'Поляризуемость','reorganization':'Энергия реорганизации','pes':'Скан PES','uv':'УФ-спектр','vibronic':'Вибронный спектр','excited_opt':'Оптимизация возбужденного состояния','ir':'ИК-спектр','nmr':'ЯМР','epr':'ЭПР'}
THEORY_KEYS=('functional','basis','solvent','solvation_model','orca_acceleration','orca_grid','scf_convergence','scf_maxiter','scf_solver','scf_convergence_aid','opt_convergence','opt_maxiter')
from .molecule_advanced import OPT_KEYS
THEORY_KEYS=THEORY_KEYS+tuple(k for k in OPT_KEYS if k not in THEORY_KEYS)
RESOURCE_KEYS=('cores','memory_per_core_mb','memory_gb','output','project_root','project_name')

class WorkflowInputError(InputError):
    def __init__(self,error,step,instance=None,field=None):
        super().__init__(str(error))
        self.step=step
        self.instance=instance
        self.field=field


def build(molecule,geometry_settings,optimize,properties,geometry_reference=None,*,single_point=False):
    """Validate the exact plan shown by the client; no engine invocation."""
    data={'format':FORMAT,'schema_version':SCHEMA,'molecule':molecule.to_dict(),'settings':dict(geometry_settings),'optimize':bool(optimize),'single_point':bool(single_point and not optimize),'properties':copy.deepcopy(properties),'geometry_reference':geometry_reference}
    _,common,steps=validate(data)
    data['settings']=common.to_dict();data['properties']=[{'id':key,'instance_id':row.get('instance_id',f'{key}__{i+1}'),'settings':s.to_dict(),'geometry_target':row.get('geometry_target','optimized' if optimize else 'initial')} for i,(row,(key,s)) in enumerate(zip(properties,steps))]
    return data

def validate(data):
    from .docking import Molecule
    if data.get('format')!=FORMAT or data.get('schema_version')!=SCHEMA:raise InputError('Неверный формат группы молекулярных расчётов.')
    if not isinstance(data.get('optimize'),bool):raise InputError('Выберите вариант геометрии.')
    molecule=Molecule.from_dict(data['molecule']);common=MoleculeSettings(**data['settings']);common.calculation='orbitals';common.optimize_geometry=data['optimize'];common.validate(molecule)
    rows=data.get('properties',[])
    if not isinstance(rows,list) or not rows and not data['optimize'] and not data.get('single_point'):raise InputError('Выберите хотя бы одно свойство или оптимизацию геометрии.')
    steps=[];seen=set()
    for row in rows:
        key=row['id']
        if key not in PROPERTIES:raise InputError('Свойство отсутствует в каталоге.')
        instance=str(row.get('instance_id',f'{key}__{len(steps)+1}'))
        if not instance or len(instance)>100 or instance in seen:raise InputError('Идентификаторы экземпляров расчётов должны различаться.')
        target=row.get('geometry_target','optimized' if data['optimize'] else 'initial')
        if target not in ('initial','optimized') or target=='optimized' and not data['optimize']:raise InputError('Для оптимизированной геометрии сначала нужна оптимизация.')
        settings=dict(row['settings']);settings.update({k:getattr(common,k) for k in RESOURCE_KEYS});settings.update(charge=common.charge,multiplicity=common.multiplicity,calculation=key)
        # Properties always start from the chosen common geometry. A minimum
        # is additionally needed by the thermochemical/reorganization cycle.
        settings['optimize_geometry']=key in ('reorganization','excited_opt') or key=='ir' and bool(settings.get('ir_thermochemistry')) or key=='ip_ea' and bool(settings.get('adiabatic'))
        try:item=MoleculeSettings(**settings).validate(molecule)
        except InputError as error:
            raise WorkflowInputError(error,2,instance,getattr(error,'field',None)) from error
        steps.append((key,item));seen.add(instance)
    return molecule,common,steps

def descriptions(data):
    molecule,common,steps=validate(data)
    lines=[f'Геометрия: {molecule.name} · {len(molecule.elements)} атомов',f'Состояние: заряд {common.charge:+d}, мультиплетность {common.multiplicity}']
    def level(s):
        from .orca_input import identity
        m=identity(s);medium='gas' if s.solvent=='gas' else f'{s.solvent} ({s.solvation_model.upper()})';return f"{m['method']} / {m['basis']} · {medium} · {s.scf_convergence} SCF"
    lines.append('1. '+('Оптимизация: '+level(common)+f' · {common.opt_convergence} Opt' if data['optimize'] else ('SCF на начальной геометрии: '+level(common) if data.get('single_point') else 'Использовать начальную геометрию')))
    for i,(key,s) in enumerate(steps,2):
        ordinal=sum(k==key for k,_ in steps[:i-1]);title=PROPERTIES[key]+(f' №{ordinal}' if sum(k==key for k,_ in steps)>1 else '')
        target=data['properties'][i-2].get('geometry_target','optimized' if data['optimize'] else 'initial');lines.append(f'{i}. {title}: '+level(s)+' · '+('оптимизированная геометрия' if target=='optimized' else 'начальная геометрия'))
        if key=='charges':
            lines.append('   '+s.charge_method.upper())
        if key=='uv':
            lines.append(f'   {"TDA" if s.tda else "TDDFT/TDHF"}: S={s.singlets}, T={s.triplets}'+('; NTO' if s.td_nto else ''))
            if s.solvent!='gas':lines.append('   '+('Равновесный отклик' if s.td_cpcmeq else 'Неравновесный отклик')+('; LRCPCM выключен' if not s.td_lrcpcm else ''))
        if key in ('reorganization','ip_ea'):
            lines.append('   Состояния: '+{'both':'катион и анион','hole':'катион','electron':'анион'}[s.cycle_carriers])
        if key=='ir':
            lines.append('   '+('Частоты + ΔG° образования; газовый минимум → '+('Quasi-RRHO' if s.freq_quasirrho else 'RRHO')+' → свободные атомы.' if s.ir_thermochemistry else 'Частоты на выбранной геометрии; без дополнительной оптимизации.'))
            if not s.ir_thermochemistry and (not data['optimize'] or any(getattr(common,k)!=getattr(s,k) for k in ('functional','basis','solvent','solvation_model'))):lines.append('   Внимание: стационарность на уровне частот не подтверждена; мнимые/низкие моды требуют проверки.')
            from .frequency_scaling import selection,match_label
            scaling=selection(s);lines.append(f"   Масштаб ИК {scaling['spectrum']['value']:.6g} ({match_label(scaling['spectrum']['match'])}); термохимия {scaling['thermochemistry']['value']:.6g} ({match_label(scaling['thermochemistry']['match'])}).")
            lines.append('   '+('NumFreq' if s.frequency_method=='numerical' else 'Freq')+('; активности Raman' if s.ir_raman else ''))
        if key=='vibronic':lines.append(f'   ORCA_ESD {s.esd_spectrum.upper()} · {s.esd_method} · GS Opt={s.esd_gs_optimize} · roots {s.esd_states} / FLUOR S{s.esd_fluor_root} · '+('FC+HT' if s.esd_doht else 'FC'))
        if key=='epr':lines.append(f'   g={s.epr_gtensor}, HFC={s.epr_hfc}, ZFS={s.epr_zfs}, spin density={s.epr_spin_density}; S={(s.multiplicity-1)/2:g}')
        if key=='nmr':lines.append('   GIAO · '+s.nmr_nuclei+('; SSALL J' if s.nmr_j else '')+' · TMS '+s.nmr_reference+f' · {s.nmr_frequency_mhz:g} MHz')
        if key=='excited_opt':lines.append('   '+('S' if s.excited_spin=='singlet' else 'T')+str(s.excited_root)+f' / {s.excited_roots} roots; FollowIRoot={s.excited_follow}')
        if key=='uv' and s.td_soc:lines.append('   Нативный SOC / QDPT; spin-free данные сохраняются отдельно.')
        if s.optimize and key!='excited_opt':lines.append('   Требуется минимум на этом уровне; совпадающий минимум первого шага используется повторно.')
        if key=='pes':
            from .pes import KINDS
            label,n,unit,_=KINDS[s.pes_coordinate];lines.append(f'   {label}: атомы {s.pes_atoms}; {s.pes_steps+1} точек; шаг {s.pes_step:g} {unit}; '+('relaxed ORCA constraints' if s.pes_relaxed else 'жёсткий скан'))
    lines.append(f'Ресурсы всей группы: {common.cores} CPU · {common.memory_per_core_mb:g} МБ/ядро · резерв {common.memory_gb:.3f} ГиБ.')
    return '\n'.join(lines)

def input_previews(data):
    """Native input templates; optimization-dependent coordinates are explicit."""
    from .orca_input import render
    molecule,common,steps=validate(data);resources={'ranks_per_worker':common.cores,'maxcore_mb_per_rank':int(common.memory_per_core_mb)};out=[]
    geometry_stage=data['optimize'] or data.get('single_point',False)
    all_steps=([('Геометрия',common)] if data['optimize'] or data.get('single_point') else [])+[(PROPERTIES[k],s) for k,s in steps]
    seen_titles={}
    for step_index,(title,s) in enumerate(all_steps):
        kind=s.calculation;uv=('triplet' if s.triplets else 'singlet',max(s.singlets,s.triplets)) if kind in ('uv','excited_opt') else None
        actual=replace(s,solvent='gas') if kind=='ir' and s.ir_thermochemistry else s
        property_row=data['properties'][step_index-int(geometry_stage)] if title!='Геометрия' else {}
        target=property_row.get('geometry_target','optimized' if data['optimize'] else 'initial')
        note='# FGLab: предварительный шаблон; координаты подставляются после оптимизации.\n' if data['optimize'] and title!='Геометрия' and target=='optimized' else '# FGLab: начальная геометрия; ресурсы могут быть уменьшены сервером.\n'
        if kind=='pes':note+='# PES: отдельные native ORCA input для каждой точки; B/A/D constraint при relaxed.\n'
        if kind=='reorganization':note+='# Реорганизация: шаблон исходного состояния; катион/анион и дополнительные точки создаются циклом FGLab.\n'
        if kind=='ir' and s.ir_thermochemistry:note+='# ΔG°: газовые частоты и отдельные атомные референсы того же уровня; растворная поправка отдельным SP.\n'
        constraint=None
        if kind=='pes' and s.pes_relaxed:
            from .pes import parse_atoms,coordinate
            atoms=parse_atoms(s.pes_atoms,len(molecule.elements),s.pes_coordinate);constraint=(atoms,coordinate(molecule.xyz,atoms,s.pes_coordinate))
        deferred=kind=='charges' and s.charge_method=='chelpg' and common.cores>1
        native_charges=s.charge_method if kind=='charges' and not deferred else None
        from .orca_epr import separate_hfc
        nmr_options=None
        if kind=='nmr' and s.nmr_shifts:
            from .nmr_calculation import j_selection
            jn=j_selection(s,molecule.elements)[1] if s.nmr_j else ''
            nmr_options={'mode':'shield','nuclei':''.join(e for e in 'HC' if e in molecule.elements and (e in s.nmr_nuclei or e in jn))}
        text=render(molecule.elements,molecule.xyz,s.charge,s.multiplicity,actual,resources,optimize=s.optimize or kind=='pes' and s.pes_relaxed,frequency=kind=='ir',charges=native_charges,polarizability=kind=='polarizability',uv=uv,constraint=constraint,nmr=nmr_options,epr={'g':s.epr_gtensor,'hfc':s.epr_hfc and not separate_hfc(s),'zfs':s.epr_zfs} if kind=='epr' else None)
        ordinal=seen_titles.get(title,0)+1;seen_titles[title]=ordinal;instance_title=title+f' №{ordinal}' if any(PROPERTIES.get(k)==title for k,_ in steps) else title
        out.append((instance_title,note+text))
        if kind=='vibronic':
            from .spectroscopy_previews import previews
            out.pop();out.extend([(instance_title+' · '+stage,note+text) for stage,text in previews(molecule,s,resources)])
        if kind=='epr' and separate_hfc(s):
            hs=replace(s,functional=s.epr_hfc_functional,basis=s.epr_hfc_basis)
            out.append((instance_title+' · HFC',note+render(molecule.elements,molecule.xyz,s.charge,s.multiplicity,hs,resources,epr={'g':False,'hfc':True,'zfs':False})))
        if kind=='epr' and s.epr_spin_density:
            from .orbital_store import plot_block
            out.append((instance_title+' · SpinDens','# Copy the converged EPR GBW to state.gbw before the NoIter stage.\n'+render(molecule.elements,molecule.xyz,s.charge,s.multiplicity,s,resources,restart=True,plots=plot_block(molecule.xyz,s.epr_spin_spacing_a,[' SpinDens("Ds.cube");']))))
        if kind=='excited_opt':
            optimized_template=out.pop();sp=replace(s,calculation='uv',optimize_geometry=False,td_soc=False)
            text=render(molecule.elements,molecule.xyz,s.charge,s.multiplicity,sp,resources,uv=uv)
            out.extend([(instance_title+' · исходный TD-SP',note+text),optimized_template,(instance_title+' · итоговый TD-SP','# FGLab: coordinates replaced by converged excited-state geometry; all roots recalculated.\n'+text)])
        if kind=='nmr':
            from .nmr_calculation import tms_geometry,j_selection,eligible_pairs
            if s.nmr_shifts and s.nmr_reference=='auto':
                el,xyz=tms_geometry();ref=replace(s,charge=0,multiplicity=1,nmr_nuclei='HC')
                out.append((instance_title+' · TMS Opt',render(el,xyz,0,1,ref,resources,optimize=True)))
                out.append((instance_title+' · TMS GIAO','# Coordinates replaced by optimized TMS geometry.\n'+render(el,xyz,0,1,ref,resources,nmr={'mode':'shield','nuclei':'HC'})))
            if s.nmr_j and eligible_pairs(molecule.elements,molecule.xyz,s,*j_selection(s,molecule.elements)):
                js=replace(s,functional=s.nmr_j_functional,basis=s.nmr_j_basis) if s.nmr_j_own_theory else s
                out.append((instance_title+' · J',render(molecule.elements,molecule.xyz,s.charge,s.multiplicity,js,resources,nmr={'mode':'coupling','pairs':j_selection(s,molecule.elements)[0],'nuclei':j_selection(s,molecule.elements)[1]})))
        if deferred:
            serial={**resources,'ranks_per_worker':1}
            text=render(molecule.elements,molecule.xyz,s.charge,s.multiplicity,actual,serial,charges='chelpg',restart=True)
            out.append((title+' · CHELPG','# CHELPG follow-up: copy converged GBW from previous stage to state.gbw; NoIter, serial.\n'+text))
    return out

def run(data,log=print):
    from .molecule_calc import run as calculate_property
    from .docking import Molecule
    from .project_store import atomic_json
    from .task_messages import event,event_payload
    molecule,common,steps=validate(data);output=Path(common.output);output.mkdir(parents=True,exist_ok=True)
    ident=uuid.uuid4().hex;started=time.time();folders=[];prepared=None;current=molecule
    manifest={'format':FORMAT,'schema_version':SCHEMA,'id':ident,'status':'running','started':started,'request':data,'stages':[]}
    geometry_stage=data['optimize'] or data.get('single_point',False)
    sequence=([('geometry',common)] if geometry_stage else [])+steps
    instances=(['geometry'] if geometry_stage else [])+[r.get('instance_id',f'{k}__{i+1}') for i,(r,(k,s)) in enumerate(zip(data['properties'],steps))]
    manifest['stages']=[{'id':instance,'calculation':key,'status':'pending','settings':s.to_dict(),'geometry_target':('initial' if key=='geometry' else data['properties'][i-int(geometry_stage)].get('geometry_target','optimized' if data['optimize'] else 'initial'))} for i,(instance,(key,s)) in enumerate(zip(instances,sequence))]
    def save():
        atomic_json(output.parent/('workflow-'+ident+'.json'),manifest)
        for folder in folders:atomic_json(folder/'workflow.json',manifest)
    def child_log(line):
        payload=event_payload(line)
        if payload:
            try:
                if json.loads(payload).get('kind')=='finish':return
            except ValueError:pass
        log(line)
    save()
    for index,(key,settings) in enumerate(sequence):
        row=manifest['stages'][index];row.update(status='running',started=time.time());before={p for p in output.iterdir() if p.is_dir()};save()
        event(log,'phase',phase='workflow',completed=index,total=len(sequence),unit='этапов',message=f'{index+1}/{len(sequence)} · '+(('Оптимизация' if data['optimize'] else 'Одноточечный SCF') if key=='geometry' else PROPERTIES[key]))
        try:
            use_optimized=key!='geometry' and row['geometry_target']=='optimized'
            if use_optimized and prepared is None:
                row.update(status='blocked',finished=time.time(),error='Оптимизированная геометрия недоступна.');save()
                log(row['error']);continue
            selected=current if use_optimized else molecule;reference=data.get('geometry_reference');minimum=prepared if use_optimized else None
            if minimum:
                from .molecule_context import optimized_reference
                reference=optimized_reference(minimum,output.parent,reference)
            folder=Path(calculate_property(selected,settings,child_log,geometry_reference=reference,prepared_optimization=minimum))
            folders.append(folder);summary=json.loads((folder/'summary.json').read_text());summary['workflow_instance']={'id':instances[index],'calculation':key,'geometry_target':row['geometry_target'],'ordinal':sum(k==key for k,_ in sequence[:index+1])};
            if key not in ('geometry','excited_opt','vibronic'):summary['property_geometry_reference']=reference or {'category':'input','geometry_ids':[],'variant_id':None}
            recommendation=data.get('recommendations',{}).get('geometry') if key=='geometry' else data.get('recommendations',{}).get('properties',{}).get(instances[index])
            if recommendation:
                record=copy.deepcopy(recommendation);record['executed_identity']=summary.get('method_identity');record['actual_engine']=summary.get('engine');record['effective_settings']=settings.to_dict();summary['theory_recommendation']=record;atomic_json(folder/'recommendation.json',record)
            atomic_json(folder/'summary.json',summary);row.update(status='completed',folder=str(folder),finished=time.time());save()
            if key=='geometry':
                import numpy as np
                current=Molecule(molecule.elements,np.asarray(summary['geometry_a']),molecule.name,molecule.source,molecule.warnings,molecule.disorder_info,copy.deepcopy(molecule.graph));prepared=folder
        except (MemoryError,InterruptedError,CancelledError,KeyboardInterrupt,SystemExit):
            row.update(status='interrupted',finished=time.time());manifest.update(status='interrupted',finished=time.time());save();raise
        except Exception as error:
            # Include failed/partial result folders in the portable group record.
            folders.extend(p for p in output.iterdir() if p.is_dir() and p not in before and p not in folders)
            row.update(status='failed',error=str(error),finished=time.time());save()
            log(f"Этап {row['id']} завершён с ошибкой: {error}")
    failed=[r for r in manifest['stages'] if r['status']!='completed']
    if failed:
        manifest.update(status='partial' if len(failed)<len(sequence) else 'failed',finished=time.time());save()
        raise InputError('Выполнено этапов: '+str(len(sequence)-len(failed))+'/'+str(len(sequence))+'. '+'; '.join(r['id']+': '+r['error'] for r in failed))
    manifest.update(status='completed',finished=time.time());save();event(log,'finish',status='completed',message='Группа молекулярных расчётов завершена.')
    return folders
