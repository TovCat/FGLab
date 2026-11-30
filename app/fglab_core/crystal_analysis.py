"""BFDH and probe-envelope rugosity, independent of GUI and quantum engines.

Cell vectors are rows; reciprocal vectors omit 2*pi. BFDH distances are
inverse effective d-spacings, NOT surface energies. Probe-based SAR (FGLab)
uses a periodic upper envelope, not full SASA or a claim of CSD equivalence.
References: Donnay & Harker, Am. Mineral. 22 (1937), 446–467;
Brocca et al., Commun. Chem. (2026), doi:10.1038/s42004-026-02104-5.
"""
from dataclasses import dataclass,asdict,field
from pathlib import Path
from datetime import datetime,timezone
import hashlib,itertools,json,math,shutil
import numpy as np
import gemmi
from scipy.spatial import HalfspaceIntersection,ConvexHull,cKDTree,QhullError
from .models import InputError,integer_value
from .surfaces import normalized_hkl,miller_basis,miller_slab
from .geometry_memory import require_memory
from .project_store import atomic_json
from .projects import create_result_folder,project_name
from .task_messages import event

VERSION='1.0'

@dataclass
class CrystalFacet:
    hkl:tuple
    family_id:str
    symmetry_equivalents:list
    normal_cartesian:list
    d_spacing_a:float
    effective_d_spacing_a:float
    allowed_order:int
    plane_basis:list
    morphology_area:float=0.
    morphology_area_fraction:float=0.
    facet_vertices:list=field(default_factory=list)
    termination_ids:list=field(default_factory=list)

def signature(crystal):
    data={'cell':crystal.cell.tolist(),'operations':crystal.symmetry_operations,
          'molecules':[{'species':m.species,'xyz':m.xyz.tolist()} for m in crystal.instances],
          'elements':[s.elements for s in crystal.species]}
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()

def symmetry(crystal,mode):
    if mode not in ('spacegroup','bravais_friedel'):raise InputError('Симметрия: spacegroup или bravais_friedel.')
    if mode=='bravais_friedel':return None
    if not crystal.symmetry_operations:raise InputError('Нет операций симметрии; выберите явно упрощённый Bravais–Friedel.')
    return gemmi.GroupOps([gemmi.Op(v) for v in crystal.symmetry_operations])

def family(hkl,ops):
    return sorted({normalized_hkl(*op.apply_to_hkl(hkl)) for op in ops}) if ops else [tuple(hkl)]

def facets(crystal,settings):
    maximum=integer_value(settings.get('max_index',2),'Максимальный индекс')
    count=integer_value(settings.get('max_families',32),'Число семейств')
    minimum=float(settings.get('min_spacing_a',0))
    if maximum<1 or count<1 or not np.isfinite(minimum) or minimum<0:raise InputError('Некорректный диапазон граней.')
    require_memory((2*maximum+1)**3*160,'Каталог граней')
    ops=symmetry(crystal,settings.get('symmetry','spacegroup'));catalog={}
    include={normalized_hkl(*v) for v in settings.get('include_hkl',[])}
    exclude={normalized_hkl(*v) for v in settings.get('exclude_hkl',[])}
    candidates=itertools.chain(itertools.product(range(-maximum,maximum+1),repeat=3),include)
    for h in candidates:
        if not any(h):continue
        h=normalized_hkl(*h)
        if h in exclude:continue
        eq=family(h,ops);key=tuple(eq[0])
        if key in catalog:continue
        d=1/np.linalg.norm(np.linalg.solve(crystal.cell,h))
        if d<minimum and not include.intersection(eq):continue
        order=1
        if ops:
            while ops.is_systematically_absent([order*v for v in h]):
                order+=1
                if order>gemmi.Op.DEN:raise InputError('Не найден допустимый порядок отражения '+str(h))
        catalog[key]=(d/order,eq,order,bool(include.intersection(eq)))
    selected=sorted(catalog.values(),key=lambda v:(not v[3],-v[0],v[1][0]))
    selected=[v for i,v in enumerate(selected) if i<count or v[3]]
    output=[]
    for effective,eq,order,_ in selected:
        fid=' '.join(map(str,eq[0]))
        for h in eq:
            if h in exclude:continue
            basis,n,d=miller_basis(h,crystal.cell)
            output.append(CrystalFacet(h,fid,[list(v) for v in eq],n.tolist(),d,effective,order,(basis[:2]@crystal.cell).tolist()))
    if len(output)<4:raise InputError('Недостаточно ориентаций для замкнутой морфологии.')
    return output

def morphology(crystal,settings):
    catalog=facets(crystal,settings)
    method='BFDH' if settings.get('symmetry','spacegroup')=='spacegroup' else 'Bravais–Friedel (no extinction correction)'
    return build_morphology(catalog,[1/f.effective_d_spacing_a for f in catalog],settings,method)

def build_morphology(catalog,rates,settings,method):
    """Common halfspace geometry; rates may come from geometry or energies."""
    normals=np.array([f.normal_cartesian for f in catalog]);dist=np.asarray(rates,float)
    if dist.shape!=(len(catalog),) or not np.isfinite(dist).all() or np.any(dist<=0):raise InputError('Для замкнутой морфологии нужны конечные положительные скорости всех граней.')
    # A strictly interior origin is known; Qhull detects unbounded/degenerate sets.
    try:
        vertices=HalfspaceIntersection(np.column_stack([normals,-dist]),np.zeros(3)).intersections
        if not np.isfinite(vertices).all():raise ValueError('неограниченный многогранник')
        hull=ConvexHull(vertices)
    except (QhullError,ValueError) as error:raise InputError('Морфология не замкнута: расширьте диапазон/число семейств. '+str(error).splitlines()[0]) from error
    if hull.volume<=0:raise InputError('Нулевой объём морфологии.')
    volume=float(settings.get('volume',1))
    if not np.isfinite(volume) or volume<=0:raise InputError('Нормированный объём должен быть > 0.')
    scale=(volume/hull.volume)**(1/3);present=[]
    tolerance=max(dist)*1e-7
    for f,n,r in zip(catalog,normals,dist):
        polygon=vertices[abs(vertices@n-r)<tolerance]
        if len(polygon)<3:continue
        center=polygon.mean(0);u=np.array(f.plane_basis[0]);u/=np.linalg.norm(u);v=np.cross(n,u)
        p=polygon-center;polygon=polygon[np.argsort(np.arctan2(p@v,p@u))]*scale
        area=sum(np.linalg.norm(np.cross(polygon[i]-polygon[0],polygon[i+1]-polygon[0]))/2 for i in range(1,len(polygon)-1))
        if area<1e-12:continue
        f.facet_vertices=polygon.tolist();f.morphology_area=float(area);present.append(f)
    total=sum(f.morphology_area for f in present)
    if not np.isclose(total,hull.area*scale**2,rtol=1e-5):raise InputError('Нарушено замыкание площадей морфологии.')
    for f in present:f.morphology_area_fraction=f.morphology_area/total
    points=vertices*scale;_,axes=np.linalg.eigh(np.cov(points.T));sizes=np.ptp(points@axes,axis=0)
    output=[asdict(f)|{'growth_rate':float(dist[catalog.index(f)])} for f in present]
    return {'facets':output,'volume':volume,'total_area':total,
            'dimensions':sizes.tolist(),'dimension_ratios':(sizes/sizes.min()).tolist(),
            'scale':'arbitrary normalized units; areas are not angstrom squared',
            'method':method,
            'candidate_count':len(catalog),'family_count':len({f.family_id for f in present})}

def height_statistics(height,lattice):
    """Two periodic triangles per oblique grid cell, exact projected area."""
    z=np.asarray(height);nx,ny=z.shape;a,b=np.asarray(lattice)/np.array([[nx],[ny]])
    z10=np.roll(z,-1,0)-z;z01=np.roll(z,-1,1)-z;z11=np.roll(np.roll(z,-1,0),-1,1)-z
    def vectors(d,step):return np.stack([np.full(z.shape,step[0]),np.full(z.shape,step[1]),d],axis=-1)
    va,vb,vc=vectors(z10,a),vectors(z01,b),vectors(z11,a+b)
    area=float((np.linalg.norm(np.cross(va,vc),axis=-1)+np.linalg.norm(np.cross(vc,vb),axis=-1)).sum()/2)
    projected=abs(float(np.linalg.det(lattice)));delta=z-z.mean();rq=float(np.sqrt(np.mean(delta**2)))
    return {'sar':area/projected,'area_a2':area,'projected_area_a2':projected,'rq_a':rq,
            'ra_a':float(np.mean(abs(delta))),'rt_a':float(np.ptp(z)),'min_a':float(z.min()),'max_a':float(z.max()),'mean_a':float(z.mean()),
            'skewness':float(np.mean(delta**3)/rq**3) if rq>1e-10 else 0.,
            'kurtosis':float(np.mean(delta**4)/rq**4) if rq>1e-10 else 0.,'kurtosis_convention':'ordinary, not excess'}

def probe_surface(crystal,hkl,offset,settings):
    """First vertical contact of a probe with whole-molecule vdW spheres.

    Spatial queries bound each point's neighbourhood; no points*atoms dense
    distance matrix. Expand the slab until every lateral ray is covered and
    deeper molecules cannot change its upper envelope.
    """
    step=float(settings.get('grid_step_a',.3));probe=float(settings.get('probe_radius_a',1.2))
    if not np.isfinite([step,probe,offset]).all() or step<=0 or probe<0 or not 0<=offset<1:raise InputError('Проверьте шаг сетки, радиус пробы и offset [0,1).')
    basis,normal,spacing=miller_basis(hkl,crystal.cell)
    extent=max(float(np.ptp(m.xyz@normal)) for m in crystal.instances)
    layers=max(2,math.ceil((extent+8+2*probe)/spacing)+1)
    # miller_slab uses the application's common COM cut and primitive 2D cell.
    if layers>100:raise InputError('Для такой малой d требуется >100 слоёв; используйте меньшие индексы Миллера.')
    slab=miller_slab(crystal,hkl,layers=layers,termination=offset);lattice=slab.lattice
    shape=np.maximum(2,np.ceil(np.linalg.norm(lattice,axis=1)/step).astype(int));nx,ny=map(int,shape)
    require_memory(nx*ny*112,'Карта высот Rugosity')
    uv=np.stack(np.meshgrid(np.arange(nx)/nx,np.arange(ny)/ny,indexing='ij'),-1).reshape(-1,2)@lattice
    xyz=np.vstack([x@slab.frame for _,x in slab.molecules]);elements=[e for i,_ in slab.molecules for e in crystal.species[crystal.instances[i].species].elements]
    radii=np.array([gemmi.Element(e).vdw_r for e in elements])+probe
    if np.any(radii<=0):raise InputError('Не задан vdW-радиус элемента.')
    # Periodic repeats: reciprocal bounds include atom extent and sphere reach.
    inv=np.linalg.inv(lattice);fraction=xyz[:,:2]@inv;reach=radii.max()*np.linalg.norm(inv,axis=0)
    lo=np.floor(-fraction.max(0)-reach).astype(int);hi=np.ceil(1-fraction.min(0)+reach).astype(int)
    shifts=np.array(list(itertools.product(*(range(a,b+1) for a,b in zip(lo,hi)))))
    require_memory(len(shifts)*len(xyz)*72+nx*ny*48,'Периодическая топография')
    images=np.concatenate([xyz+np.r_[s@lattice,0] for s in shifts]);rr=np.tile(radii,len(shifts));tree=cKDTree(images[:,:2]);z=np.full(len(uv),-np.inf)
    for start in range(0,len(uv),2048):
        points=uv[start:start+2048];neighbours=tree.query_ball_point(points,float(rr.max()))
        for k,ids in enumerate(neighbours):
            if not ids:continue
            ids=np.asarray(ids);d2=np.sum((images[ids,:2]-points[k])**2,axis=1);inside=d2<=rr[ids]**2
            ids=ids[inside];d2=d2[inside]
            if len(ids):z[start+k]=np.max(images[ids,2]+np.sqrt(np.maximum(0,rr[ids]**2-d2))-probe)
    if not np.isfinite(z).all():raise InputError('Слэб не перекрывает часть лучей: увеличьте радиус пробы или проверьте пористость структуры.')
    deepest=max(float(x.mean(0)@normal) for _,x in slab.molecules[-len(crystal.instances):])
    if deepest+extent+float(radii.max())-probe>=z.min()-1e-7:raise InputError('Недостаточная глубина слэба для карты высот; увеличьте период/проверьте структуру.')
    height=z.reshape(nx,ny);stats=height_statistics(height,lattice)
    # A termination identity uses actual topography modulo a vertical shift,
    # never just equality of its SAR. The full map is also saved for inspection.
    fractional=xyz[:,:2]@inv%1
    geometry=sorted((e,*np.round(uv,7),round(float(v[2]-xyz[:,2].max()),7)) for e,uv,v in zip(elements,fractional,xyz))
    identity=hashlib.sha256(json.dumps(geometry).encode()).hexdigest()
    return {'height_a':height,'lattice_a':lattice,'frame':slab.frame,'atoms_a':xyz,
            'elements':elements,'cut_height_a':slab.cut_height_a,'identity':identity,
            'statistics':stats,'metadata':slab.metadata()}

def rugosity(crystal,hkl,settings,folder,log=print):
    samples=integer_value(settings.get('offset_samples',8),'Число срезов')
    if samples<1:raise InputError('Число срезов должно быть положительным.')
    offsets=[float(settings.get('offset',0))] if settings.get('termination_mode','scan')=='manual' else np.arange(samples)/samples
    records=[];unique={};folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    for index,offset in enumerate(offsets):
        event(log,'phase',phase='rugosity',message=f'Грань {hkl}: срез {index+1}/{len(offsets)}')
        packet=probe_surface(crystal,hkl,float(offset),settings);identity=packet['identity'];same=unique.get(identity)
        name=f'offset-{index:04d}.npz'
        if same is None:
            np.savez_compressed(folder/name,**{k:v for k,v in packet.items() if k in ('height_a','lattice_a','frame','atoms_a')},elements=np.array(packet['elements']))
            unique[identity]=len(records)
        else:name=records[same]['array_file']
        records.append({'offset':float(offset),'id':identity,'unique':same is None,'array_file':name,**packet['statistics'],'cut_height_a':packet['cut_height_a'],'metadata':packet['metadata']})
        event(log,'progress',phase='rugosity',completed=index+1,total=len(offsets),unit='срезов',message=f'Грань {hkl}')
    distinct=[r for r in records if r['unique']];values=[r['sar'] for r in distinct]
    return {'hkl':list(hkl),'method':'Probe-based SAR (FGLab)','samples':records,'unique_count':len(distinct),
            'minimum':float(min(values)),'maximum':float(max(values)),'mean':float(np.mean(values)),'std':float(np.std(values))}

def particle(morphology_result,surfaces,mode='smoothest',selected=None):
    if mode not in ('smoothest','mean','selected'):raise InputError('Неизвестный режим Particle Rugosity.')
    rows=[];covered=0.;value=0.;selected=selected or {}
    for facet in morphology_result['facets']:
        key=' '.join(map(str,facet['hkl']));surface=surfaces.get(key)
        if surface is None:continue
        if mode=='selected':
            index=int(selected.get(key,0))
            if not 0<=index<len(surface['samples']):raise InputError('Неизвестное завершение '+key)
            sar=surface['samples'][index]['sar']
        else:sar=surface['mean'] if mode=='mean' else surface['minimum']
        w=facet['morphology_area_fraction'];covered+=w;value+=w*sar
        rows.append({'hkl':facet['hkl'],'family':facet['family_id'],'weight':w,'sar':sar,'contribution':w*sar})
    return {'mode':mode,'value':value if np.isclose(covered,1) else None,'partial_sum':value,'covered_fraction':covered,'contributions':rows,
            'interpretation':'geometric descriptor; smoothest is an optimistic sampled termination, not an equilibrium prediction'}

def run(data,log=print):
    if data.get('settings',{}).get('morphology_model')=='ae':
        from .attachment_energy import run as ae_run
        return ae_run(data,log)
    from .crystal import read_crystal
    settings=dict(data.get('settings',{}));crystal=read_crystal(data['cif'],data.get('block',''),allow_p1=settings.get('symmetry')=='bravais_friedel');sha=signature(crystal)
    folder=create_result_folder(settings['output'],project_name(data['cif'])+'_crystal')
    shutil.copy2(data['cif'],folder/'source.cif');atomic_json(folder/'input.json',data);(folder/'STATUS.txt').write_text('RUNNING')
    summary={'format':'FGLab-crystal-analysis','schema_version':1,'method_version':VERSION,'created':datetime.now(timezone.utc).isoformat(),'settings':settings,
             'source_cif':str(folder/'source.cif'),'source_signature':sha,'cell_a':crystal.cell.tolist(),'warnings':list(crystal.warnings),'rugosity':{}}
    try:
        source=data.get('source_folder')
        if source:
            previous=json.loads((Path(source)/'summary.json').read_text(encoding='utf8'))
            keys=('probe_radius_a','grid_step_a','offset_samples','termination_mode')+(('offset',) if settings.get('termination_mode')=='manual' else ())
            if previous.get('source_signature')==sha and previous.get('method_version')==VERSION and all(previous['settings'].get(k)==settings.get(k) for k in keys):
                from .crystal_cache import available,relative
                valid=available(source,previous)
                for key,result in valid.items():
                    shutil.copytree(relative(source,result['directory']),relative(folder,result['directory']));summary['rugosity'][key]=result
                if len(valid)!=len(previous.get('rugosity',{})):summary['warnings'].append('Часть прежних карт Rugosity недоступна: они не переиспользованы; запрошенные грани пересчитаны.')
                log('Использованы карты высот из совпадающего сохранённого расчёта.')
        event(log,'phase',phase='morphology',message='BFDH: симметрия и пересечение полупространств')
        summary['morphology']=morphology(crystal,settings);atomic_json(folder/'summary.partial.json',summary)
        if settings.get('calculate_rugosity',False):
            if crystal.disorder_info.get('selections'):raise InputError('Rugosity требует явно упорядоченный CIF; автоматический выбор disorder-конфигурации не принимается.')
            requested=data.get('facets') or [f['hkl'] for f in summary['morphology']['facets']]
            for h in requested:
                h=normalized_hkl(*h);key=' '.join(map(str,h));sub='facet_'+'_'.join(map(str,h))
                if key not in summary['rugosity']:
                    result=rugosity(crystal,h,settings,folder/sub,log);result['directory']=sub;summary['rugosity'][key]=result
                summary['particle']=particle(summary['morphology'],summary['rugosity'],settings.get('particle_mode','smoothest'),settings.get('selected_terminations'))
                atomic_json(folder/'summary.partial.json',summary)
        for facet in summary['morphology']['facets']:
            surface=summary['rugosity'].get(' '.join(map(str,facet['hkl'])))
            if surface:facet['termination_ids']=list(dict.fromkeys(r['id'] for r in surface['samples']))
        summary.setdefault('particle',particle(summary['morphology'],summary['rugosity']))
        atomic_json(folder/'summary.json',summary);export_tables(folder,summary);(folder/'STATUS.txt').write_text('COMPLETE')
        return folder
    except BaseException:
        (folder/'STATUS.txt').write_text('INCOMPLETE');raise

def export_tables(folder,summary):
    import csv
    folder=Path(folder)
    with (folder/'facets.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['hkl','family','d_A','d_effective_A','allowed_order','area_arbitrary','area_fraction','SAR_min','SAR_mean'])
        for face in summary['morphology']['facets']:
            r=summary['rugosity'].get(' '.join(map(str,face['hkl'])),{})
            w.writerow([face['hkl'],face['family_id'],face['d_spacing_a'],face['effective_d_spacing_a'],face['allowed_order'],face['morphology_area'],face['morphology_area_fraction'],r.get('minimum'),r.get('mean')])
    with (folder/'terminations.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f);w.writerow(['hkl','offset_fraction','unique','SAR','Rq_A','Ra_A','Rt_A','skewness','kurtosis'])
        for key,surface in summary['rugosity'].items():
            for r in surface['samples']:w.writerow([key,r['offset'],r['unique'],r['sar'],r['rq_a'],r['ra_a'],r['rt_a'],r['skewness'],r['kurtosis']])
