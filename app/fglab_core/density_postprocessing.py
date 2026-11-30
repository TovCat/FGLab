"""Client-process real-space analysis of a saved, validated ORCA SCF state."""
from pathlib import Path
import hashlib,json,math,shutil
import numpy as np
from .models import InputError
from .project_store import atomic_json
from .density_properties import Evaluator,FIELDS

REFERENCES=[
 {'title':'Multiwfn: A multifunctional wavefunction analyzer','doi':'10.1002/jcc.22885'},
 {'title':'A simple measure of electron localization','doi':'10.1063/1.458517'},
 {'title':'Chemical content of the kinetic energy density','doi':'10.1016/S0166-1280(00)00477-2'},
 {'title':'Revealing noncovalent interactions','doi':'10.1021/ja100936w'},
 {'title':'Interaction Region Indicator: A Simple Real Space Function Clearly Revealing Both Chemical Bonds and Weak Interactions','doi':'10.1002/cmtd.202100007'},
 {'title':'Simultaneous Visualization of Covalent and Noncovalent Interactions Using Regions of Density Overlap','doi':'10.1021/ct500490b'},
 {'title':'Density functional approach to the frontier-electron theory of chemical reactivity','doi':'10.1021/ja00326a036'},
 {'title':'New dual descriptor for chemical reactivity','doi':'10.1021/jp046577a'},
 {'title':'Average local ionization energies on molecular surfaces','doi':'10.1139/v90-220'},
 {'title':'ChemTools: open-source wavefunction-analysis reference','url':'https://chemtools.org/'}]


def snapshot(data,stage,cancel):
    from .client_fields import stat_key,ready
    from .scf_payload_cache import digest
    if not data.get('folder'):return
    source=Path(data['folder']);before=stat_key(source)
    if not ready(source):raise InputError('Сначала подготовьте данные волновой функции в режиме Молекула → Изоповерхности.')
    frozen=stage/'references'/'density-state';hashes={}
    for name in ('wavefunction.json','orca_state/job.json','orca_state/request.json','orca_state/environment.pc'):
        if cancel.is_set():raise InputError('Подготовка локального анализа отменена.')
        if not (source/name).is_file() and name.endswith(('request.json','environment.pc')):continue
        file=frozen/name;file.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source/name,file);hashes[name]=digest(file)
    if data.get('domain') in ('charges','bond-orders','aromaticity') and (source/'summary.json').is_file():shutil.copy2(source/'summary.json',frozen/'native-summary.json')
    if before!=stat_key(source):raise InputError('Волновая функция изменилась при копировании. Повторите запрос.')
    if data.get('fukui_states'):
        data['source_fukui_states']=dict(data['fukui_states']);data['settings']['_fukui_states']={}
        for key,location in data['fukui_states'].items():
            origin=Path(location);before_state=stat_key(origin);dest=stage/'references'/('fukui-'+key)
            if not ready(origin):raise InputError('Не подготовлен JSON состояния Fukui '+key)
            for name in ('wavefunction.json','orca_state/job.json','orca_state/request.json','orca_state/environment.pc'):
                src=origin/name
                if not src.is_file():continue
                if cancel.is_set():raise InputError('Подготовка Fukui отменена.')
                file=dest/name;file.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(src,file);hashes[key+'/'+name]=digest(file)
            if before_state!=stat_key(origin):raise InputError('Зарядовое состояние изменилось при копировании.')
            data['settings']['_fukui_states'][key]=str(dest)
    from .density_grid_cache import snapshot as grid_snapshot
    grid_snapshot(data,stage,cancel)
    data.update(folder=str(frozen),source_wavefunction=str(source),source_sha256=hashes)


def mask_fields(fields,evaluation,settings):
    valid=evaluation['valid'].copy()
    if 'rdg' in fields:valid&=evaluation['density']<=float(settings.get('rho_max',.05))
    if 'iri' in fields:valid&=evaluation['density']>=float(settings.get('iri_rho_floor',5e-5))
    return valid


def run(data,log=print):
    if data.get('domain')=='fukui-condensed':
        from .fukui import FukuiEvaluator,REFERENCES as FUKUI_REFS
        settings=data['settings'];ev=FukuiEvaluator(data['folder'],settings,log);packet=ev.condensed(settings.get('analysis_method','lowdin'));out=Path(settings['output'])/'fukui-condensed';out.mkdir(parents=True,exist_ok=True)
        packet.update(elements=ev.result['elements'],geometry_a=ev.result['geometry_a'],method=settings.get('analysis_method','lowdin'),fukui=packet.pop('values'),warnings=ev.warnings,references={'fukui':FUKUI_REFS})
        atomic_json(out/'population.json',packet);atomic_json(out/'summary.json',{'format':'FGLab-density-postprocessing','schema':1,'mode':'fukui-condensed','field':'fukui_plus','elements':packet['elements'],'geometry_a':packet['geometry_a'],'source_wavefunction':data.get('source_wavefunction'),'settings':{k:v for k,v in settings.items() if k not in ('output','_fukui_states')},'source_fukui_states':data.get('source_fukui_states',{}),'geometry_reference':data.get('geometry_reference',{}),'source_sha256':data.get('source_sha256',{}),'warnings':ev.warnings});(out/'STATUS.txt').write_text('COMPLETE\n');return out
    if data.get('domain') in ('charges','bond-orders','aromaticity'):
        from .population_analysis import run as analyze
        return analyze(data,log)
    from .nci_fields import grid,points,write_cube
    from .memory_budget import empty
    from .geometry_memory import require_memory
    settings=data['settings'];domain=data['domain'];field=data.get('field','density');overlay=data.get('overlay');selected=[field]+([overlay] if overlay else [])
    if domain not in ('line','plane','isosurface','topology') or any(q not in FIELDS for q in selected):raise InputError('Неизвестный режим постпроцессинга.')
    floor=float(settings.get('rho_floor',1e-10));regularizer=float(settings.get('elf_regularizer',1e-5));maxrho=float(settings.get('rho_max',.05))
    if not np.isfinite([floor,regularizer,maxrho]).all() or floor<=0 or regularizer<0 or maxrho<=floor:raise InputError('Проверьте пороги плотности и регуляризатор ELF.')
    ev=Evaluator(data['folder'],selected,settings,log);result=ev.result;out=Path(settings['output'])/'density-analysis';out.mkdir(parents=True,exist_ok=True)
    exponent=float(settings.get('iri_exponent',1.1))
    if not np.isfinite(exponent) or exponent<=0:raise InputError('Показатель IRI должен быть положительным конечным числом.')
    request={k:v for k,v in data.items() if k not in ('folder','settings','grid_source')};request['settings']={k:v for k,v in settings.items() if k!='output'}
    summary={'format':'FGLab-density-postprocessing','schema':1,'mode':domain,'field':field,'overlay':overlay,'elements':result['elements'],'geometry_a':result['geometry_a'],'source_wavefunction':data.get('source_wavefunction'),'source_sha256':data.get('source_sha256',{}),'geometry_reference':data.get('geometry_reference',{}),'execution_location':'client','density_model':'real SCF/KS molecular orbitals; ECP cores not reconstructed','derivatives':'analytic real Gaussian; internal bohr; public coordinates angstrom','settings':request['settings'],'request':request,'algorithm_version':'FGLab-SCF-real-space-2','topology_parameters':{'newton_trust_a':.25,'duplicate_radius_a':.001,'relative_gradient_tolerance_bohr_inv':1e-5,'seed_grid_offsets':[0,.5],'pair_seed_cutoff_a':4.,'path_integrator':'normalized-gradient midpoint RK2'},'references':REFERENCES,'warnings':list(ev.warnings),'units':{k:FIELDS[k][1] for k in selected}}
    if domain=='topology':
        from .density_topology import search
        topology=search(ev,settings,log);atomic_json(out/'topology.json',topology);summary.update(topology_counts=topology['counts'],warnings=topology['warnings']);atomic_json(out/'summary.json',summary);(out/'STATUS.txt').write_text('COMPLETE\n',encoding='ascii');return out
    if domain=='line':
        a,b=np.asarray(data['points_a'],float)
        if not np.isfinite([a,b]).all() or np.linalg.norm(b-a)<1e-8:raise InputError('Линия требует двух различных конечных точек.')
        n=int(settings.get('line_points',400))
        if n<2:raise InputError('Для линии нужно не менее двух точек.')
        require_memory(n*100,'Выборка по линии');x=np.linspace(0,np.linalg.norm(b-a),n);p=a+x[:,None]/x[-1]*(b-a);shape=(n,);extra={'distance_a':x,'points_a':p}
    elif domain=='plane':
        a,b,c=np.asarray(data['points_a'],float);u=b-a;v=c-a
        if not np.isfinite([a,b,c]).all() or np.linalg.norm(u)<1e-8 or np.linalg.norm(np.cross(u,v))<1e-8:raise InputError('Плоскость требует трёх неколлинеарных точек.')
        u/=np.linalg.norm(u);v-=np.dot(v,u)*u;v/=np.linalg.norm(v);size=float(settings.get('plane_width_a',10));n=int(settings.get('plane_points',140))
        if not np.isfinite(size) or size<=0 or n<2:raise InputError('Размер плоскости > 0; число точек ≥ 2.')
        require_memory(n*n*100,'Выборка по плоскости');x=np.linspace(-size/2,size/2,n);xx,yy=np.meshgrid(x,x,indexing='ij');p=(a+xx[...,None]*u+yy[...,None]*v).reshape(-1,3);shape=(n,n);extra={'axis_a':x,'origin_a':a,'u':u,'v':v}
    else:
        origin,axes,shape=grid(result['geometry_a'],float(settings.get('spacing_a',.15)),float(settings.get('padding_a',3)));p=None;extra={'origin_a':origin,'axes_a':axes}
    count=math.prod(shape);cached=None
    if domain=='isosurface':
        from .density_grid_cache import load,identity
        summary['grid_identity']=identity(summary);cached=load(data,summary,shape,log)
    gradient=empty(shape+(2,)) if domain=='plane' and settings.get('sample_gradient') else None
    if cached:
        values,valid,mapped=cached;summary['reused_grid']=data.get('reused_grid_origin')
    elif domain=='isosurface' and data.get('grid_source'):
        log('Сохранённая сетка несовместима или повреждена; поле будет пересчитано.')
    else:
        values=empty(shape);mapped=empty(shape) if overlay else None;valid=empty(shape,bool)
        for start in range(0,count,ev.block):
            stop=min(count,start+ev.block);coords=p[start:stop] if p is not None else points(origin,axes,shape,start,stop);packet=ev.evaluate(coords);good=mask_fields(selected,packet,settings)
            for key in selected:good&=np.isfinite(packet[key])
            values.flat[start:stop]=packet[field];valid.flat[start:stop]=good
            if overlay:mapped.flat[start:stop]=packet[overlay]
            if gradient is not None:gradient.reshape(-1,2)[start:stop]=np.column_stack((packet['gradient']@u,packet['gradient']@v))
            log(f'FGLAB_GRID {stop}/{count}')
    summary['valid_samples']=int(np.count_nonzero(valid))
    if not summary['valid_samples']:summary['warnings'].append('При выбранных отсечках нет допустимых точек. Измените область или пороги плотности.')
    if domain!='isosurface':
        # NaN marks undefined tails and genuine ESP nuclear singularities.
        values[~valid]=np.nan
        if overlay:mapped[~valid]=np.nan
        if gradient is not None:gradient[~valid]=np.nan
        np.savez_compressed(out/'sampling.npz',values=values,valid=valid,**({'mapped':mapped} if overlay else {}),**({'density_gradient':gradient} if gradient is not None else {}),**extra)
        summary['sample_shape']=shape
    else:
        from .cube import Cube
        from .orbital_mesh import mesh
        level=float(settings.get('isovalue',FIELDS[field][2]))
        if not np.isfinite(level) or level==0:raise InputError('Изозначение должно быть конечным и ненулевым.')
        fill=1e6 if field in ('rdg','iri') else 0.
        np.savez_compressed(out/'domain-mask.npz',valid=valid);summary.update(domain_mask_file='domain-mask.npz',masked_cube_value=fill)
        if not cached:
            for first in range(0,count,65536):
                q=slice(first,min(first+65536,count));view=values.reshape(-1)[q];view[~valid.reshape(-1)[q]]=fill
        np.save(out/'field.npy',values,allow_pickle=False)
        write_cube(out/'field.cube',result['elements'],result['geometry_a'],origin,axes,values,FIELDS[field][0].encode('ascii','replace').decode(),header='FGLab real-space postprocessing')
        triangles=[];normals=[];phase=[]
        signed=field in ('orbital','spin','laplacian','lagrangian','kinetic_k','esp','signed','deformation') or field.startswith('fukui_')
        for iso in ([level,-level] if signed and settings.get('both_signs',True) and level>0 else [level]):
            t,norm=mesh(Cube(result['elements'],np.asarray(result['geometry_a']),origin,axes,values),iso)
            # Reject cells touching masked tails; do not draw artificial mask edges.
            good=np.ones(len(t),bool)
            for first in range(0,len(t),4096):
                q=(t[first:first+4096].reshape(-1,3)-origin)@np.linalg.inv(axes);ij=np.floor(q).astype(int);ok=np.ones(len(q),bool)
                import itertools
                for delta in itertools.product((0,1),repeat=3):
                    idx=ij+delta;inside=np.all((idx>=0)&(idx<shape),axis=1);safe=np.clip(idx,0,np.asarray(shape)-1);ok&=inside&valid[tuple(safe.T)]
                good[first:first+4096]=ok.reshape(-1,3).all(1)
            triangles.append(t[good]);normals.append(norm[good]);phase.append(np.full(np.count_nonzero(good),np.sign(iso)))
        t=np.concatenate(triangles);norm=np.concatenate(normals);ph=np.concatenate(phase);mv=empty((len(t),3)) if overlay else None
        if overlay:
            for start in range(0,len(t),max(1,ev.block//3)):
                stop=min(len(t),start+max(1,ev.block//3));packet=ev.evaluate(t[start:stop].reshape(-1,3));mv[start:stop]=packet[overlay].reshape(-1,3)
            if not cached:mapped[~valid]=0
            np.save(out/'mapped.npy',mapped,allow_pickle=False);write_cube(out/'mapped.cube',result['elements'],result['geometry_a'],origin,axes,mapped,'Mapped '+overlay,header='FGLab mapped property')
        np.savez_compressed(out/'mesh.npz',triangles=t,normals=norm,phase=ph,**({'values':mv} if overlay else {}));summary.update(grid_shape=shape,origin_a=origin.tolist(),axes_a=axes.tolist(),triangles=len(t),isovalue=level)
        from .density_grid_cache import grid_hashes
        summary['grid_sha256']=grid_hashes(out,overlay)
        if not len(t):summary['warnings'].append('Изоповерхность отсутствует в допустимой области при выбранном изозначении.')
        if field.startswith('fukui_'):
            from .models import BOHR
            summary['finite_box_integral']=float(np.sum(values)*abs(np.linalg.det(axes))/BOHR**3);summary['integral_note']='Конечная рамка и отсечка плотности: ожидается 1 для f+/f-/f0 и 0 для dual только в пределе полного пространства; значения не нормированы.'
    summary['settings'].pop('_fukui_states',None);summary['source_fukui_states']=data.get('source_fukui_states',{})
    if field=='iri':summary['warnings'].append('IRI использует плотность/производные в a.u.; a='+str(exponent)+'. Низкоплотностные хвосты маскированы выбранным порогом.')
    if field in ('promolecule','deformation') or overlay in ('promolecule','deformation'):
        from . import atomic_reference
        table_file=Path(atomic_reference.__file__).with_name('data')/'thakkar_original.json';summary['atomic_reference']={'model':'neutral spherical Thakkar HF atoms; not reoptimized in the molecular DFT model','sha256':hashlib.sha256(table_file.read_bytes()).hexdigest()}
        summary['warnings'].append('Промолекула — сумма нейтральных сферических атомных HF-плотностей Thakkar. Δρ — перераспределение относительно этого референса, не плотность переноса заряда между фрагментами.')
    if field=='dori':summary['warnings'].append('DORI показывает перекрывание плотностей, а не энергию связи. В стационарной точке используется предел DORI=1 при ненулевом гессиане.')
    atomic_json(out/'request.json',request);atomic_json(out/'summary.json',summary);(out/'STATUS.txt').write_text('COMPLETE\n',encoding='ascii');return out
