"""Pair-additive attachment energy and a reusable periodic energy model.

E_latt=sum(unordered periodic bonds)/N. A molecular slice of thickness L*d_hkl
contains L*N whole molecules per primitive 2D cell (COM assignment). E_slice
counts ONLY bonds with both endpoints in that same slice, with the identical
per-molecule normalization. E_att=E_latt-E_slice, kJ per mole of molecules.
No cleavage-area normalization, interface-crossing multiplicity, surface
relaxation or Wulff interpretation is introduced. Growth rate is |E_att|.
References: Hartman/Perdok, Acta Cryst. 8 (1955); Hartman/Bennema,
J. Crystal Growth 49 (1980) 145–156. r2SCAN-3c: JCP154 (2021)064103.
"""
from dataclasses import dataclass
from pathlib import Path
from copy import deepcopy
from datetime import datetime,timezone
import csv,hashlib,json,shutil
import numpy as np
from .models import InputError,HARTREE_KJMOL,integer_value
from .crystal_contacts import com_sphere,mass_center
from .contacts import canonical
from .crystal_analysis import signature,facets,morphology,build_morphology
from .project_store import atomic_json
from .projects import create_result_folder,project_name
from .task_messages import event
from .geometry_memory import require_memory

@dataclass
class CrystalInteractionEnergyModel:
    structure_signature:str
    method:dict
    engine_version:str
    radius_a:float
    pairs:list
    normalization:str='unordered periodic bond once per unit cell; kJ/mol of molecular pairs'
    version:str='pair-energy-1'
    def to_dict(self):
        from dataclasses import asdict
        return asdict(self)

def energy_settings(settings):
    from .orca_input import identity
    s={**settings,'functional':settings.get('ae_functional','r2scan-3c'),'basis':settings.get('ae_basis','def2-tzvp'),'solvent':'gas'}
    method=identity(s);cp=bool(settings.get('ae_counterpoise',False))
    if method.get('composite') and cp:raise InputError('R2SCAN-3C включает gCP: отключите дополнительный CP.')
    return s,{'theory':method,'counterpoise':cp,'states':settings.get('ae_molecular_states',{}),'dimer_multiplicity':int(settings.get('dimer_multiplicity',1))}

def periodic_pairs(crystal,radius):
    pairs={}
    for i,a in enumerate(crystal.instances):
        _,rows=com_sphere(crystal,i,radius)
        ea=crystal.species[a.species].elements
        for row in rows:
            j=row['instance'];b=crystal.instances[j];key=canonical(i,j,row['shift'])
            if key in pairs:continue
            eb=crystal.species[b.species].elements;other=b.xyz+np.array(row['translation_a']);center=mass_center(ea,a.xyz)
            require_memory((len(a.xyz)+len(other))*96,'Энергетическая сеть кристалла')
            pairs[key]={'key':list(key),'i':i,'j':j,'shift':row['shift'],'distance_a':row['distance_a'],'species_i':a.species,'species_j':b.species,
                        'xyz_a':a.xyz.tolist(),'xyz_b':other.tolist(),'displacement_a':(np.array(row['center_a'])-center).tolist()}
    return sorted(pairs.values(),key=lambda p:tuple(p['key']))

def compatible_model(source,crystal,settings,required_radius=None):
    if not source:return None
    try:
        saved=json.loads((Path(source)/'interaction-energies.json').read_text(encoding='utf8'));_,method=energy_settings(settings)
        if saved['version']!='pair-energy-1' or saved['structure_signature']!=signature(crystal) or saved['method']!=method:return None
        if required_radius is not None and saved['radius_a']+1e-8<float(required_radius):return None
        if not all(np.isfinite(p['energy']['total_kjmol']) for p in saved['pairs']):return None
        expected={tuple(p['key']) for p in periodic_pairs(crystal,required_radius or saved['radius_a'])}
        if not expected<={tuple(p['key']) for p in saved['pairs']}:return None
        return saved
    except (OSError,ValueError,KeyError,TypeError):return None

def calculate_model(crystal,settings,folder,source=None,log=print,cached_only=False):
    radius=float(settings.get('ae_radius_a',14));native,method=energy_settings(settings)
    cached=compatible_model(source,crystal,settings,radius)
    if cached:
        log('Периодические энергии взяты из сохранённого совместимого результата; ORCA не запускается.')
        return cached
    if cached_only:raise InputError('Нет полной совместимой энергетической сети нужного радиуса. Запустите AE через сервер.')
    from .orca_runtime import discover
    from .pair_symmetry import pair_orbits
    from .orca_backend import calculate
    from .quantum_pairs import supermolecule
    version=discover().version;pairs=periodic_pairs(crystal,radius)
    if not pairs:raise InputError('Нет молекулярных пар в энергетической сфере.')
    states=settings.get('ae_molecular_states',{});monomers={}
    for i,s in enumerate(crystal.species):
        state=states.get(str(i),{'charge':0,'multiplicity':1});s.charge=int(state['charge']);s.multiplicity=int(state['multiplicity'])
        if s.charge or s.multiplicity!=1:raise InputError('Первая AE-модель поддерживает нейтральные замкнутооболочечные молекулы. Для ионов нужны дальнодействующие суммы; для радикалов — заданная спиновая модель димеров.')
    groups=pair_orbits(crystal,pairs)
    previous=compatible_model(source,crystal,settings);reuse={tuple(p['key']):p for p in previous['pairs']} if previous and previous['engine_version']==version else {}
    partial=Path(folder)/'pair-cache.json'
    old_cache={}
    if source and (Path(source)/'pair-cache.json').is_file():
        record=json.loads((Path(source)/'pair-cache.json').read_text(encoding='utf8'))
        if record.get('signature')==signature(crystal) and record.get('method')==method and record.get('engine_version')==version:old_cache=record['energies']
    cache=dict(old_cache)
    # Monomers need no pair-specific ghost basis when CP is disabled.
    if not method['counterpoise']:
        for si,s in enumerate(crystal.species):
            key='monomer-'+str(si)
            if key not in cache:
                event(log,'phase',phase='ae-pairs',message=f'ORCA: мономер {si+1}/{len(crystal.species)}')
                cache[key]=calculate(s.elements,s.xyz,s.charge,s.multiplicity,native,Path(folder)/key,log)['energy_hartree']
                atomic_json(partial,{'signature':signature(crystal),'method':method,'engine_version':version,'energies':cache})
            monomers[si]=cache[key]
    for index,group in enumerate(groups):
        p=pairs[group['representative']];members=[pairs[k] for k in group['members']];key=','.join(map(str,p['key']))
        energy=next((reuse[tuple(q['key'])]['energy'] for q in members if tuple(q['key']) in reuse),None) or cache.get(key)
        if energy is None:
            a={'elements':crystal.species[p['species_i']].elements,'xyz_a':p['xyz_a']};b={'elements':crystal.species[p['species_j']].elements,'xyz_a':p['xyz_b']}
            target=Path(folder)/f'pair-{index:05d}'
            if method['counterpoise']:energy=supermolecule(a,b,native,target,True)
            else:
                e=calculate(a['elements']+b['elements'],a['xyz_a']+b['xyz_a'],0,1,native,target,log)['energy_hartree'];mono=[monomers[p['species_i']],monomers[p['species_j']]]
                energy={'total_kjmol':(e-sum(mono))*HARTREE_KJMOL,'dimer_hartree':e,'monomers_hartree':mono,'counterpoise':False,'method':'fixed geometry ORCA; native composite corrections, if applicable'}
            cache[key]=energy
            atomic_json(partial,{'signature':signature(crystal),'method':method,'engine_version':version,'energies':cache})
        for q in members:q.update(energy=energy,symmetry_group=index,symmetry_multiplicity=len(members))
        event(log,'progress',phase='ae-pairs',completed=index+1,total=len(groups),unit='уникальных пар',message=f'Энергетическая сеть: {len(pairs)} рёбер, {len(groups)} независимых пар')
    model=CrystalInteractionEnergyModel(signature(crystal),method,version,radius,pairs).to_dict();model['symmetry_operations']=crystal.symmetry_operations;model['unique_pairs']=len(groups)
    atomic_json(Path(folder)/'interaction-energies.json',model);return model

def slice_energies(crystal,pairs,hkl,offset=0.,layers=1,radius=None):
    """Exact whole-molecule slice membership in the common primitive basis.

    Integer plane coordinates avoid spurious orthogonal-cell assumptions.
    An unordered edge contributes once, including self-image edges. For L
    periods average its same-slice count over L reference copies.
    """
    layers=integer_value(layers,'Число периодов слоя')
    if layers<1 or not np.isfinite(offset) or not 0<=offset<1:raise InputError('Слой: L≥1, offset∈[0,1).')
    h=np.asarray(hkl,int);inv=np.linalg.inv(crystal.cell);centers=np.array([mass_center(crystal.species[m.species].elements,m.xyz) for m in crystal.instances]);heights=centers@inv@h
    def layer_id(z):
        x=(z-offset)/layers;near=np.rint(x);return np.floor(np.where(abs(x-near)<1e-10,near,x)).astype(int)
    base=layer_id(heights[:,None]+np.arange(layers));lattice=0.;slice_sum=0.;crossings=[]
    for index,p in enumerate(pairs):
        if radius is not None and p['distance_a']>radius+1e-8:continue
        e=float(p['energy']['total_kjmol']);i,j=p['i'],p['j'];step=int(np.dot(p['shift'],h));same=int(np.sum(base[i]==layer_id(heights[j]+np.arange(layers)+step)))
        lattice+=e;slice_sum+=e*same/layers
        if same<layers:crossings.append({'pair_index':index,'key':p['key'],'energy_kjmol':e,'cross_fraction':1-same/layers,'contribution_kjmol_per_molecule':e*(1-same/layers)/len(crystal.instances)})
    lattice/=len(crystal.instances);slice_sum/=len(crystal.instances)
    partition=(base-base[0,0]).tolist();identity=hashlib.sha256(json.dumps(partition).encode()).hexdigest()
    return {'offset':float(offset),'id':identity,'e_latt_kjmol':lattice,'e_slice_kjmol':slice_sum,'e_att_kjmol':lattice-slice_sum,
            'contacts':sorted(crossings,key=lambda p:-abs(p['contribution_kjmol_per_molecule'])),'molecules_per_surface_cell':layers*len(crystal.instances)}

def analyze(crystal,model,settings,log=print):
    radius=float(settings.get('ae_radius_a',14));minimum=float(settings.get('ae_min_radius_a',8));step=float(settings.get('ae_radius_step_a',2));tol=float(settings.get('ae_tolerance_kjmol',.5));layers=integer_value(settings.get('ae_layer_periods',1),'Периоды слоя')
    if not np.isfinite([radius,minimum,step,tol]).all() or not 0<minimum<=radius or step<=0 or tol<=0:raise InputError('Проверьте радиусы, шаг и допуск сходимости AE.')
    radii=list(np.arange(minimum,radius,step))+[radius];catalog=facets(crystal,settings);records={};rates=[]
    scan=settings.get('ae_termination_mode','selected')=='scan';samples=int(settings.get('ae_offset_samples',8))
    if samples<1:raise InputError('Число срезов должно быть ≥1.')
    for facet in catalog:
        key=' '.join(map(str,facet.hkl));offset=float(settings.get('ae_selected_offsets',{}).get(key,settings.get('ae_offset',0)));offsets=np.arange(samples)/samples if scan else [offset];unique={};terminations=[]
        for current in offsets:
            result=slice_energies(crystal,model['pairs'],facet.hkl,float(current),layers,radius)
            if result['id'] in unique:continue
            unique[result['id']]=True
            history=[{'radius_a':float(r),**{k:v for k,v in slice_energies(crystal,model['pairs'],facet.hkl,float(current),layers,r).items() if k in ('e_latt_kjmol','e_slice_kjmol','e_att_kjmol')}} for r in radii]
            last=history[-2:] if len(history)>1 else []
            delta=max(abs(last[1][k]-last[0][k]) for k in ('e_latt_kjmol','e_slice_kjmol','e_att_kjmol')) if last else None
            result.update(convergence=history,converged=bool(delta is not None and delta<=tol),last_shell_change_kjmol=delta,layer_thickness_a=layers*facet.d_spacing_a)
            terminations.append(result)
        # A scan must have an explicit reproducible selection policy.
        policy=settings.get('ae_termination_policy','slowest')
        if policy not in ('slowest','fastest'):raise InputError('Выбор AE-завершения: slowest / fastest.')
        selected=(min if policy=='slowest' else max)(terminations,key=lambda r:abs(r['e_att_kjmol']))
        if selected['e_att_kjmol']>=-1e-10:raise InputError(f'Грань {key}: AE неотрицательна или близка к нулю. Такая сеть не задаёт устойчивую кинетическую морфологию; проверьте теорию/радиус/срез.')
        records[key]={'hkl':list(facet.hkl),'family':facet.family_id,'d_spacing_a':facet.d_spacing_a,'selected':selected,'terminations':terminations};rates.append(abs(selected['e_att_kjmol']))
        event(log,'phase',phase='ae-morphology',message=f'Грань {key}: Eatt={selected["e_att_kjmol"]:.5g} kJ/mol; сходимость: {selected["converged"]}')
    shape=build_morphology(deepcopy(catalog),rates,settings,'Attachment Energy (pair-additive kinetic growth)')
    scale=max(rates)
    for face in shape['facets']:
        r=records[' '.join(map(str,face['hkl']))]['selected'];face.update(attachment_energy_kjmol=r['e_att_kjmol'],relative_growth_rate=abs(r['e_att_kjmol'])/scale,converged=r['converged'],layer_offset=r['offset'])
    return {'facets':records,'morphology':shape,'all_converged':all(r['selected']['converged'] for r in records.values()),'radii_a':radii,
            'normalization':'kJ/mol of molecules; E_latt=sum(unordered Eij)/N; E_slice uses same normalization over L*N molecules',
            'layer_definition':'whole molecules by COM; thickness L*d_hkl (not d_eff); common primitive Miller slice',
            'termination_policy':settings.get('ae_termination_policy','slowest') if scan else 'user selected',
            'limitations':['Pair additive fixed geometries; no many-body polarization/cooperativity.','Neutral closed-shell molecules only; no ionic Ewald tail.','Kinetic growth approximation, not equilibrium Wulff or cleavage energy.','No explicit solvent, relaxed surface or attachment barrier.','Last-shell convergence is a numerical diagnostic, not a rigorous tail error bound.']}

def run(data,log=print,cached_only=False):
    from .crystal import read_crystal
    crystal=read_crystal(data['cif'],data.get('block',''));settings=dict(data['settings'])
    radius=float(settings.get('ae_radius_a',14));minimum=float(settings.get('ae_min_radius_a',8));step=float(settings.get('ae_radius_step_a',2));tol=float(settings.get('ae_tolerance_kjmol',.5))
    if not np.isfinite([radius,minimum,step,tol]).all() or not 0<minimum<=radius or step<=0 or tol<=0:raise InputError('Проверьте радиусы и допуски AE перед запуском ORCA.')
    folder=create_result_folder(settings['output'],project_name(data['cif'])+'_attachment');shutil.copy2(data['cif'],folder/'source.cif');atomic_json(folder/'input.json',data);(folder/'STATUS.txt').write_text('RUNNING')
    summary={'format':'FGLab-crystal-analysis','schema_version':1,'method_version':'ae-1','created':datetime.now(timezone.utc).isoformat(),'settings':settings,'source_cif':str(folder/'source.cif'),'source_signature':signature(crystal),'cell_a':crystal.cell.tolist(),'warnings':list(crystal.warnings),'rugosity':{}}
    try:
        model=calculate_model(crystal,settings,folder,data.get('source_folder'),log,cached_only)
        atomic_json(folder/'interaction-energies.json',model);summary['interaction_model']={'file':'interaction-energies.json','radius_a':model['radius_a'],'engine':'ORCA '+model['engine_version'],'unique_pairs':model.get('unique_pairs')}
        summary['bfdh_morphology']=morphology(crystal,settings);atomic_json(folder/'summary.partial.json',summary)
        ae=analyze(crystal,model,settings,log);summary['attachment_energy']=ae;summary['morphology']=ae['morphology']
        if not ae['all_converged']:summary['warnings'].append('Предварительная AE-морфология: не все энергетические суммы сошлись по последней оболочке. Увеличьте максимальный радиус и повторите проверку.')
        atomic_json(folder/'summary.json',summary)
        with (folder/'attachment-energy.csv').open('w',encoding='utf-8-sig',newline='') as stream:
            w=csv.writer(stream);w.writerow(['hkl','d_A','offset','E_latt_kJ_per_mol_molecules','E_slice_kJ_per_mol_molecules','E_att_kJ_per_mol_molecules','converged','area_fraction'])
            areas={tuple(f['hkl']):f['morphology_area_fraction'] for f in ae['morphology']['facets']}
            for r in ae['facets'].values():
                s=r['selected'];w.writerow([r['hkl'],r['d_spacing_a'],s['offset'],s['e_latt_kjmol'],s['e_slice_kjmol'],s['e_att_kjmol'],s['converged'],areas.get(tuple(r['hkl']),0)])
        (folder/'STATUS.txt').write_text('COMPLETE');return folder
    except BaseException:
        (folder/'STATUS.txt').write_text('INCOMPLETE');raise
