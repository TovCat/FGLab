"""Static DIPRO, electrostatic site energies and periodic Marcus transport.

The network tensor solves the periodic cell corrector, retaining correlations
between inequivalent sites. A central-site short-time tensor is also saved
for comparison with CrystalCoupling. No MD or dynamic-disorder model is used.
"""
from pathlib import Path
import itertools,json,math,traceback,os
import numpy as np
from scipy.special import erfc
from .models import BOHR,HARTREE_V,InputError
from .contacts import all_contacts,neighbors
from .project_store import atomic_json
from .projects import create_result_folder,project_name
from .task_messages import event
from .sources import SOURCE_LABELS

KB_EV=8.617333262145e-5
HBAR_EV=6.582119569e-16
COULOMB_EV_A=14.3996454784255

def validate_request(settings,crystal):
    """Reject malformed jobs before any expensive SCF/geometry/queue work."""
    from .models import integer_value
    for key,default,low,high in (('cores',2,1,os.cpu_count() or 1),('central',0,0,len(crystal.instances)-1)):
        v=integer_value(settings.get(key,default),key)
        if not low<=v<=high:raise InputError('Некорректный параметр транспорта: '+key)
    for key,default,low,high in (('memory_gb',2.,.5,512),('temperature_k',300.,1,2000),('lambda_hole_ev',0.,0,float('inf')),('lambda_electron_ev',0.,0,float('inf'))):
        value=float(settings.get(key,default))
        if not np.isfinite(value) or not low<=value<=high:raise InputError('Некорректный параметр транспорта: '+key)
    if settings.get('reorganization_method','four_point') not in ('four_point','four_point_crystal','huang_rhys'):raise InputError('Неверный метод реорганизации.')
    radius=float(settings.get('embedding_cutoff_a',8.))
    if not np.isfinite(radius) or not 2<=radius<=30:raise InputError('Радиус окружения: 2…30 Å.')
    if settings.get('embedding_charge_method','chelpg') not in ('chelpg','mbis','mulliken','lowdin'):raise InputError('Неверный метод зарядов окружения.')
    if settings.get('plane','ab') not in ('ab','ac','bc'):raise InputError('Плоскость: ab, ac или bc.')
    if not isinstance(settings.get('site_energies',False),bool):raise InputError('Site energies: требуется true / false.')
    if settings.get('site_energies',False):
        if settings.get('site_charge_method','chelpg') not in ('mbis','chelpg','mulliken','lowdin'):raise InputError('Site energies: неизвестный метод атомных зарядов.')
        kmax=integer_value(settings.get('ewald_kmax',5),'Предел k Эвальда')
        if not 1<=kmax<=18:raise InputError('Предел k Эвальда: 1…18; контрольная сумма использует k+2 ≤ 20.')
        for key,default in (('ewald_real_cut_a',18.),('site_tolerance_ev',.005)):
            value=float(settings.get(key,default))
            if not np.isfinite(value) or value<=0:raise InputError('Некорректный параметр site energies: '+key)

def marcus_rate(coupling_ev,lambda_ev,temperature_k,delta_g_ev=0.):
    v,lam,t,dg=map(float,(coupling_ev,lambda_ev,temperature_k,delta_g_ev))
    if not np.isfinite([v,lam,t,dg]).all() or lam<=0 or t<=0:raise InputError('Маркус: нужны конечные V, ΔG, λ>0 и T>0.')
    if not v:return 0.
    thermal=KB_EV*t;lograte=math.log(2*np.pi/HBAR_EV)+2*math.log(abs(v))-.5*math.log(4*np.pi*lam*thermal)-(lam+dg)**2/(4*lam*thermal)
    if lograte>700:raise InputError('Скорость Маркуса выходит за численный диапазон.')
    return math.exp(lograte) if lograte>-745 else 0.

def plane_basis(cell,plane):
    if plane not in ('ab','ac','bc'):raise InputError('Плоскость: ab, ac или bc.')
    a,b=np.array(cell)[['abc'.index(c) for c in plane]];x=a/np.linalg.norm(a);y=b-b@x*x;y/=np.linalg.norm(y)
    return np.array([x,y])

def periodic_tensor(nsites,edges,energies,temperature):
    """Backward-compatible three-array API; disconnected gauges are independent."""
    from .transport_network import solve
    return solve(nsites,edges,energies,temperature)[:3]

def ewald_potential(points,xyz,charges,cell,real_cut=18.,kmax=5):
    """3D tinfoil Ewald potential, neutral cell; units eV per elementary charge."""
    points,xyz,charges,cell=map(lambda v:np.asarray(v,float),(points,xyz,charges,cell))
    from .models import integer_value
    kmax=integer_value(kmax,'Предел k Эвальда');real_cut=float(real_cut)
    if points.ndim!=2 or points.shape[1]!=3 or xyz.ndim!=2 or xyz.shape[1]!=3 or charges.shape!=(len(xyz),) or cell.shape!=(3,3) or not all(np.isfinite(v).all() for v in (points,xyz,charges,cell)) or abs(np.linalg.det(cell))<1e-12:raise InputError('Некорректная геометрия или заряды Эвальда.')
    if abs(charges.sum())>1e-5:raise InputError('Для site energies нужна нейтральная периодическая ячейка.')
    if not np.isfinite(real_cut) or real_cut<=0 or not 1<=kmax<=20:raise InputError('Неверные параметры Эвальда.')
    inv=np.linalg.inv(cell);volume=abs(np.linalg.det(cell));alpha=np.sqrt(np.pi)/min(np.linalg.norm(cell,axis=1))
    xyz=(xyz@inv%1)@cell;points=(points@inv%1)@cell
    limits=np.ceil(real_cut*np.linalg.norm(inv,axis=0)).astype(int)+1
    result=np.zeros(len(points))
    # Bound target/source products as well as the reciprocal source phases.
    # Keep the former arithmetic path for ordinary systems.
    source_block=max(1,min(len(xyz),1024));target_block=256
    for shift in itertools.product(*(range(-v,v+1) for v in limits)):
        image=xyz+np.array(shift)@cell
        for start in range(0,len(points),target_block):
            for first in range(0,len(xyz),source_block):
                distance=np.linalg.norm(points[start:start+target_block,None,:]-image[None,first:first+source_block,:],axis=-1);good=(distance>1e-8)&(distance<=real_cut)
                kernel=np.zeros_like(distance);kernel[good]=erfc(alpha*distance[good])/distance[good]
                result[start:start+len(kernel)]+=kernel@charges[first:first+source_block]
    # Remove reciprocal self Gaussian at any coincident source/target site.
    for start in range(0,len(points),target_block):
        for first in range(0,len(xyz),source_block):
            d=points[start:start+target_block,None,:]-xyz[None,first:first+source_block,:];d-=np.rint(d@inv)@cell;coincide=np.linalg.norm(d,axis=-1)<1e-8
            result[start:start+len(d)]-=2*alpha/np.sqrt(np.pi)*(coincide@charges[first:first+source_block])
    indices=np.array([v for v in itertools.product(range(-kmax,kmax+1),repeat=3) if v!=(0,0,0)])
    k=2*np.pi*indices@inv.T;k2=np.einsum('ij,ij->i',k,k);factor=4*np.pi/volume*np.exp(-k2/(4*alpha**2))/k2
    # kmax=20 has 68,920 vectors. A full N×K complex array can exceed RAM.
    if len(xyz)*len(k)<=131072 and min(len(points),256)*len(k)<=131072:
        structure=np.exp(-1j*(xyz@k.T)).T@charges
        for start in range(0,len(points),256):result[start:start+256]+=np.real(np.exp(1j*(points[start:start+256]@k.T))@(factor*structure))
    else:
        for first in range(0,len(k),512):
            kk=k[first:first+512];structure=np.zeros(len(kk),complex)
            for source in range(0,len(xyz),256):structure+=np.exp(-1j*(xyz[source:source+256]@kk.T)).T@charges[source:source+256]
            for start in range(0,len(points),target_block):result[start:start+target_block]+=np.real(np.exp(1j*(points[start:start+target_block]@kk.T))@(factor[first:first+512]*structure))
    return result*COULOMB_EV_A

def environment_potentials(crystal,neutral_charges,real_cut=18,kmax=5):
    xyz=np.concatenate([m.xyz for m in crystal.instances]);q=np.concatenate([neutral_charges[m.species] for m in crystal.instances]);potential=ewald_potential(xyz,xyz,q,crystal.cell,real_cut,kmax);result=[];offset=0
    for instance in crystal.instances:
        n=len(instance.xyz);p=potential[offset:offset+n].copy();distance=np.linalg.norm(instance.xyz[:,None]-instance.xyz[None,:],axis=-1);kernel=np.divide(1.,distance,out=np.zeros_like(distance),where=distance>1e-8)
        p-=COULOMB_EV_A*(kernel@neutral_charges[instance.species]);result.append(p);offset+=n
    return result

def environment_shift(crystal,neutral_charges,delta_charges,real_cut=18,kmax=5):
    potentials=environment_potentials(crystal,neutral_charges,real_cut,kmax)
    return np.array([float(np.asarray(delta_charges[m.species])@p) for m,p in zip(crystal.instances,potentials)])

def site_models(crystal,settings,folder,log):
    """Permanent-charge response to charging a site; environment density is frozen."""
    from .orca_backend import calculate
    from .qc import charges_from_result
    method=settings.get('site_charge_method','chelpg')
    if method not in ('mbis','chelpg','mulliken','lowdin'):raise InputError('Неизвестный метод зарядов сайтов.')
    neutral=[];delta={'hole':[],'electron':[]};baseline={'hole':[],'electron':[]}
    for i,species in enumerate(crystal.species):
        energies={};charges={}
        for name,q,m in [('neutral',0,1),('hole',1,2),('electron',-1,2)]:
            result=calculate(species.elements,species.xyz,q,m,settings,Path(folder)/f'site_species_{i}'/name,log,charges=method)
            energies[name]=result['energy_hartree'];charges[name]=charges_from_result(result,method,q)[0]
        neutral.append(charges['neutral'])
        for name in ('hole','electron'):delta[name].append(charges[name]-charges['neutral']);baseline[name].append((energies[name]-energies['neutral'])*HARTREE_V)
    result={}
    event(log,'phase',phase='sites-lattice',completed=0,total=2,unit='сумм Эвальда',message='Кристаллическое окружение: основная и контрольная суммы для дырок и электронов')
    potentials=[]
    for stage,(scale,extra) in enumerate(((1.,0),(1.5,2))):
        potentials.append(environment_potentials(crystal,neutral,float(settings.get('ewald_real_cut_a',18))*scale,int(settings.get('ewald_kmax',5))+extra))
        event(log,'progress',phase='sites-lattice',completed=stage+1,total=2,unit='сумм Эвальда',message='Общее поле нейтрального окружения: '+('основная' if stage==0 else 'контрольная')+' сумма готова для обоих носителей')
    for carrier in ('hole','electron'):
        first,second=[np.array([float(np.asarray(delta[carrier][m.species])@p) for m,p in zip(crystal.instances,field)]) for field in potentials]
        residual=float(np.max(abs((second-second[0])-(first-first[0]))))
        if residual>float(settings.get('site_tolerance_ev',.005)):raise InputError(f'Site energies не сошлись: Δ={residual:g} eV; увеличьте сферу и kmax Эвальда.')
        result[carrier]={'electrostatic_shift_ev':second.tolist(),'intrinsic_charging_ev':baseline[carrier],'energies_ev':(second+np.array([baseline[carrier][m.species] for m in crystal.instances])).tolist(),'convergence_delta_ev':residual}
    return {'carriers':result,'neutral_charges_e':[q.tolist() for q in neutral],'delta_charges_e':{k:[q.tolist() for q in values] for k,values in delta.items()},'charge_method':method,'model':f'3D tinfoil Ewald; neutral cell; isolated self-molecule removed; frozen permanent {SOURCE_LABELS[method]} environment; no induced polarization or outer-sphere λ'}

def run(data,log=print):
    from .crystal import read_crystal
    from .quantum_pairs import dipro
    from .orca_runtime import discover
    settings=dict(data['settings']);settings.update(quantum_engine='ORCA',orca_version=discover().version);data={**data,'settings':settings};crystal=read_crystal(data['cif'],data.get('block',''));validate_request(settings,crystal)
    from .transport_contacts import selected_pairs
    pairs=selected_pairs(crystal,settings)
    if not pairs:raise InputError('Нет димеров в контактной сфере.')
    from .transport_restart import recover,signature
    cached=recover(crystal,settings,pairs)
    folder=create_result_folder(settings['output'],project_name(data['cif'],settings.get('project_name',''))+'_transport').resolve();status=folder/'STATUS.txt';status.write_text('RUNNING\n');atomic_json(folder/'input.json',data);log('Результаты: '+str(folder))
    try:
        t=float(settings.get('temperature_k',300));central=int(settings.get('central',0));basis=plane_basis(crystal.cell,settings.get('plane','ab'))
        if not 1<=t<=2000 or not 0<=central<len(crystal.instances):raise InputError('Температура: 1…2000 K; проверьте центральную молекулу.')
        if cached:
            log('Повторно используется завершённая квантовая часть транспорта: '+cached['folder']+'; site energies, λ и DIPRO не пересчитываются.')
            site=cached['prepared']['site_model'];lambdas=cached['prepared']['lambda_ev'];site_lambdas=cached['prepared'].get('lambda_site_ev');records=cached['records']
            atomic_json(folder/'prepared_transport.json',{'site_model':site,'lambda_ev':lambdas,'lambda_site_ev':site_lambdas,'request_signature':signature(crystal,settings)})
            atomic_json(folder/'couplings.partial.json',records)
        else:
            site=site_models(crystal,settings,folder,log) if settings.get('site_energies',False) else None
            method=settings.get('reorganization_method','four_point');site_lambdas=None
            lambdas={carrier:[float(settings.get('lambda_'+carrier+'_ev',0))]*len(crystal.species) for carrier in ('hole','electron')};lambda_terms={}
            if any(value<=0 for values in lambdas.values() for value in values):
                from .molecule_calc import run as molecular_run
                from .molecule_settings import MoleculeSettings
                from .docking import Molecule
                embedded=method=='four_point_crystal'
                targets=crystal.instances if embedded else crystal.species
                if embedded:site_lambdas={carrier:[float(settings.get('lambda_'+carrier+'_ev',0))]*len(targets) for carrier in ('hole','electron')}
                for i,target_geometry in enumerate(targets):
                    species=crystal.species[target_geometry.species] if embedded else target_geometry
                    event(log,'phase',phase='reorganization',completed=i,total=len(targets),unit='молекул',message=f'Реорганизация {method}: {i+1}/{len(targets)}')
                    ms=MoleculeSettings(orca_acceleration=settings.get('orca_acceleration','rijcosx'),orca_grid=int(settings.get('orca_grid',2)),solvation_model=settings.get('solvation_model','cpcm'),calculation='reorganization',reorganization_method=method,functional=settings['functional'],basis=settings['basis'],cores=int(settings['cores']),memory_gb=float(settings['memory_gb']),output=str(folder/'reorganization'),project_root=settings.get('project_root',''),project_name=f'site_{i}' if embedded else f'species_{i}',embedding_cif=str(data['cif']) if embedded else '',embedding_block=data.get('block',''),embedding_central=i,embedding_cutoff_a=float(settings.get('embedding_cutoff_a',8)),embedding_charge_method=settings.get('embedding_charge_method','chelpg'))
                    target=molecular_run(Molecule(species.elements,target_geometry.xyz,f'Молекула {i+1}',''),ms,log);cycle=json.loads((target/'summary.json').read_text())['charge_cycles']
                    for carrier in ('hole','electron'):
                        values=site_lambdas if embedded else lambdas
                        if values[carrier][i]<=0:values[carrier][i]=cycle['lambda_'+carrier+'_ev']
                        lambda_terms[(i,carrier)]=cycle['states'][carrier]['lambda_terms_ev']
                    event(log,'progress',phase='reorganization',completed=i+1,total=len(targets),unit='молекул',message='Энергии реорганизации готовы')
                if embedded:
                    for si in range(len(crystal.species)):
                        first=next(i for i,m in enumerate(crystal.instances) if m.species==si)
                        for carrier in ('hole','electron'):lambdas[carrier][si]=site_lambdas[carrier][first]
            atomic_json(folder/'prepared_transport.json',{'site_model':site,'lambda_ev':lambdas,'lambda_site_ev':site_lambdas,'request_signature':signature(crystal,settings)})
            workers=min(int(settings['cores']),len(pairs),61 if os.name=='nt' else int(settings['cores']),max(1,int(float(settings['memory_gb'])/.5)));threads=max(1,int(settings['cores'])//workers);records=[]
            event(log,'phase',phase='coupling',completed=0,total=len(pairs),unit='димеров',message=f'DIPRO: {workers} процессов × {threads} потоков; матрицы ORCA экспортируются в NumPy')
            from .framework_jobs import completed
            jobs=[]
            for index,pair in enumerate(pairs):
                a={'elements':crystal.species[pair['species_i']].elements,'xyz_a':pair['xyz_a']};b={'elements':crystal.species[pair['species_j']].elements,'xyz_a':pair['xyz_b']}
                resources={**settings,'cores':threads,'memory_gb':float(settings['memory_gb'])/workers};jobs.append((a,b,resources,folder/f'dimer_{index:04d}'))
            try:
                for index,couplings in completed(jobs,{'workers':workers},worker=dipro):
                    records.append({**pairs[index],'couplings':couplings});atomic_json(folder/'couplings.partial.json',records);event(log,'progress',phase='coupling',completed=len(records),total=len(pairs),unit='димеров',message=f'DIPRO: {len(records)}/{len(pairs)}')
            except Exception as error:
                log('DIPRO завершился с ошибкой: '+str(error)+'. Сохранены site energies, энергии реорганизации и готовые димеры: '+str(folder))
                raise RuntimeError('Ошибка расчёта DIPRO; подробности в dipro.out в каталогах dimer_*. Подготовленные результаты: '+str(folder)) from error
        from . import __version__
        result={'version':__version__,'format':'FGLab-transport','engine':'ORCA','schema_version':1,'resumed_from':cached['folder'] if cached else None,'settings':settings,'cell_a':crystal.cell.tolist(),'species_elements':[s.elements for s in crystal.species],'source_cif':str(data['cif']),'pairs':records,'site_model':site,'lambda_ev':lambdas,'lambda_site_ev':site_lambdas,'carriers':{},'pair_lambda_model':'arithmetic mean of two-well molecular lambda; site-specific for crystal embedding; symmetric for detailed balance','tensor_model':'periodic continuous-time Markov hopping; cell corrector; central-site short-time tensor also included'}
        if settings.get('transport_stage')=='quantum':
            import shutil
            shutil.copy2(data['cif'],folder/'source.cif');result['source_cif']=str(folder/'source.cif');result['calculation_stage']='quantum';result['execution_location']='server-quantum'
            atomic_json(folder/'summary.json',result);status.write_text('COMPLETE\n');event(log,'finish',status='completed',message='Электронные данные готовы; скорости и сеть рассчитываются клиентом.');return folder
        result=analyze_prepared(result,crystal,settings,log)
        event(log,'phase',phase='export',message='Сохранение подвижности и диагностики подсетей')
        atomic_json(folder/'summary.json',result);status.write_text('COMPLETE\n');event(log,'finish',status='completed',message='Подвижность зарядов рассчитана.');return folder
    except BaseException:
        status.write_text('FAILED\n');(folder/'error.txt').write_text(traceback.format_exc(),encoding='utf8');raise

def analyze_prepared(result,crystal,settings,log=print):
    t=float(settings.get('temperature_k',300));central=int(settings.get('central',0));basis=plane_basis(crystal.cell,settings.get('plane','ab'))
    if not np.isfinite(t) or not 1<=t<=2000 or not 0<=central<len(crystal.instances):raise InputError('Температура: 1…2000 K; проверьте центральную молекулу.')
    site=result.get('site_model');lambdas=result['lambda_ev'];site_lambdas=result.get('lambda_site_ev');records=result['pairs'];result['carriers']={}
    event(log,'phase',phase='network',completed=0,total=2,unit='типов носителей',message='Скорости Маркуса, связность и корректор периодической сети')
    for carrier_index,carrier in enumerate(('hole','electron')):
        energies=np.array(site['carriers'][carrier]['energies_ev']) if site else np.zeros(len(crystal.instances));edges=[]
        for p in records:
            for reverse in (False,True):
                i,j=(p['j'],p['i']) if reverse else (p['i'],p['j']);si,sj=crystal.instances[i].species,crystal.instances[j].species
                lam=(site_lambdas[carrier][i]+site_lambdas[carrier][j])/2 if site_lambdas is not None else (lambdas[carrier][si]+lambdas[carrier][sj])/2
                dg=float(energies[j]-energies[i]);rate=marcus_rate(p['couplings'][carrier]['V_abs_ev'],lam,t,dg);displacement=np.array(p['displacement_a'])*(-1 if reverse else 1)
                edges.append({'i':i,'j':j,'displacement_a':displacement.tolist(),'rate':rate,'lambda_ev':lam,'delta_g_ev':dg,'V_ev':p['couplings'][carrier]['V_signed_ev']})
        from .transport_network import solve
        tensor,weights,corrector,network=solve(len(crystal.instances),edges,energies,t)
        if network['warning']:log('ВНИМАНИЕ: '+('Дырки: ' if carrier=='hole' else 'Электроны: ')+network['warning'])
        log(f"Сеть {carrier}: сайтов {len(crystal.instances)}, подсетей {network['component_count']}; нулевых скоростей {network['zero_rate_directed_edges']}/{len(edges)}.")
        mu=tensor*1e-16/(KB_EV*t);projected=basis@mu@basis.T
        local=.5*sum((e['rate']*np.outer(e['displacement_a'],e['displacement_a']) for e in edges if e['i']==central),start=np.zeros((3,3)))*1e-16/(KB_EV*t)
        angles=np.arange(361);u=np.column_stack([np.cos(np.deg2rad(angles)),np.sin(np.deg2rad(angles))]);curve=np.einsum('ni,ij,nj->n',u,projected,u)
        principal,axes=np.linalg.eigh(mu)
        result['carriers'][carrier]={'diffusion_tensor_cm2_s':(tensor*1e-16).tolist(),'principal_mobility_cm2_vs':principal.tolist(),'principal_axes_columns':axes.tolist(),'anisotropy':float(principal.max()/principal.min()) if principal.min()>1e-15 else None,'network':network,'edges':edges,'site_energies_ev':energies.tolist(),'equilibrium_weights':weights.tolist(),'mobility_tensor_cm2_vs':mu.tolist(),'projected_mobility_cm2_vs':projected.tolist(),'central_local_tensor_cm2_vs':local.tolist(),'corrector_a':corrector.tolist(),'angles_deg':angles.tolist(),'mobility_curve_cm2_vs':np.maximum(curve,0).tolist()}
        event(log,'progress',phase='network',completed=carrier_index+1,total=2,unit='типов носителей',message=('Дырки' if carrier=='hole' else 'Электроны')+': тензор рассчитан')
    return result

def reprocess(data,log=print):
    """Reuse saved quantum properties, recompute rates/tensor only on client."""
    import shutil,hashlib
    from copy import deepcopy
    from .crystal import read_crystal
    source=Path(data['source_folder']);old=json.loads((source/'summary.json').read_text(encoding='utf8'))
    if old.get('format')!='FGLab-transport' or old.get('engine')!='ORCA':raise InputError('Нужен сохранённый результат подвижности.')
    settings={**old['settings'],**data['settings']};crystal=read_crystal(data['cif'],data.get('block',''))
    from .transport_restart import IGNORED
    # Electronically relevant settings cannot change during local analysis.
    immutable=('functional','basis','reorganization_method','site_charge_method','embedding_cutoff_a','embedding_charge_method','ewald_real_cut_a','ewald_kmax','site_tolerance_ev','orca_acceleration','orca_grid','solvation_model')
    from .catalog import method_name,basis_name
    for key in immutable:
        normalize=method_name if key=='functional' else basis_name if key=='basis' else lambda v:v
        if normalize(settings.get(key))!=normalize(old['settings'].get(key)):raise InputError('Изменена квантовая настройка '+key+': нужен серверный расчёт.')
    if not np.allclose(crystal.cell,old['cell_a'],rtol=0,atol=1e-7):raise InputError('Сохранённая сеть относится к другой ячейке.')
    full=json.loads((source/'quantum-network.json').read_text(encoding='utf8')) if (source/'quantum-network.json').is_file() else old
    records=deepcopy(full['pairs']);old={**old,**{k:full[k] for k in ('lambda_ev','lambda_site_ev','site_model') if k in full}}
    for p in records:
        i,j=int(p['i']),int(p['j'])
        if not (0<=i<len(crystal.instances) and 0<=j<len(crystal.instances)):raise InputError('Число сайтов изменилось.')
        if not np.allclose(p['xyz_a'],crystal.instances[i].xyz,atol=1e-7,rtol=0) or not np.allclose(p['xyz_b'],crystal.instances[j].xyz+np.asarray(p['shift'])@crystal.cell,atol=1e-7,rtol=0):raise InputError('Электронная сеть относится к другой геометрии.')
    from .transport_contacts import selected_pairs
    wanted=selected_pairs(crystal,settings);lookup={tuple(p['key']):p for p in records};chosen=[]
    for pair in wanted:
        oldpair=lookup.get(tuple(pair['key']))
        if oldpair is None:raise InputError('Для выбранного перехода нет DIPRO: нужен серверный расчёт.')
        if any(not np.allclose(oldpair[k],pair[k],rtol=0,atol=1e-7) for k in ('xyz_a','xyz_b','displacement_a')):raise InputError('Координаты выбранного перехода не совпадают с сохранённой сетью.')
        chosen.append(oldpair)
    result=deepcopy(old);result.update(settings=settings,pairs=chosen,source_cif=data['cif'],resumed_from=str(source),execution_location='client',calculation_stage='analysis')
    if settings.get('site_energies',False) and result.get('site_model') is None:raise InputError('Site energies не были подготовлены сервером.')
    if not settings.get('site_energies',False):result['site_model']=None
    # Explicit positive manual lambda overrides; zero means retain calculated data.
    for carrier in ('hole','electron'):
        value=float(settings.get('lambda_'+carrier+'_ev',0))
        if value>0:
            result['lambda_ev'][carrier]=[value]*len(crystal.species)
            if result.get('lambda_site_ev') is not None:result['lambda_site_ev'][carrier]=[value]*len(crystal.instances)
    folder=create_result_folder(settings['output'],project_name(data['cif'])+'_transport_local');shutil.copy2(data['cif'],folder/'source.cif');atomic_json(folder/'input.json',data);(folder/'STATUS.txt').write_text('RUNNING')
    try:
        result=analyze_prepared(result,crystal,settings,log);result['source_cif']=str(folder/'source.cif');atomic_json(folder/'summary.json',result)
        # Keep the full reusable electronic network even when the view selects a subset.
        atomic_json(folder/'quantum-network.json',{'pairs':records,'lambda_ev':old['lambda_ev'],'lambda_site_ev':old.get('lambda_site_ev'),'site_model':old.get('site_model')})
        (folder/'STATUS.txt').write_text('COMPLETE');return folder
    except BaseException:(folder/'STATUS.txt').write_text('FAILED');raise
