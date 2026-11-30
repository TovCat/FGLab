"""Hirshfeld weight=1/2 surfaces from spherical free-atom HF densities.

The default uses OCC Thakkar Slater reference atoms; the older calculated HF
reference remains available for reproducing previous FGLab calculations. Fingerprints are area
weighted and contacts use nearest internal/external nuclei.
"""
from pathlib import Path
import itertools,json,math,time
import numpy as np
from scipy.spatial.distance import cdist
from scipy.spatial import cKDTree
from .models import BOHR,InputError
from .task_messages import event
from .geometry_memory import require_memory
from .memory_budget import empty as managed_empty

def atomic_density(element,basis,folder,cores=1,memory_gb=2):
    from .catalog import basis_name
    basis=basis_name(basis)
    from .thermo_data import ATOMS
    from .orca_backend import calculate
    from .wfx_density import Density
    if element not in ATOMS:raise InputError('Нет заданного основного спина свободного атома '+element+' для поверхности Хиршфельда.')
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    import hashlib
    from .orca_runtime import discover
    key=hashlib.sha256((element+'|'+basis+'|ORCA-'+discover().version+'-HF-spherical-200-800-v1').encode()).hexdigest();cache=folder/(key+'.npz')
    if cache.exists():
        with np.load(cache,allow_pickle=False) as d:return d['radius_bohr'],d['density']
    result=calculate([element],[[0.,0.,0.]],0,ATOMS[element].multiplicity,{'functional':'hf','basis':basis,'cores':cores,'memory_gb':memory_gb},folder/key,export=True)
    density=Density(Path(result['folder'])/'job.wfx');radii=np.geomspace(1e-5,30.,800);z,weights=np.polynomial.legendre.leggauss(10);phi=np.arange(20)*2*np.pi/20
    directions=np.stack(np.broadcast_arrays(np.sqrt(1-z*z)[:,None]*np.cos(phi),np.sqrt(1-z*z)[:,None]*np.sin(phi),z[:,None]+np.zeros(20)),axis=-1).reshape(-1,3);weights=np.repeat(weights/40,20);rho=np.empty(len(radii))
    for i,radius in enumerate(radii):rho[i]=density.evaluate(directions*radius*BOHR)@weights
    from scipy.integrate import trapezoid
    rho=np.maximum(rho,1e-300);integral=float(trapezoid(4*np.pi*radii*radii*rho,radii))
    if abs(integral-density.electrons)/density.electrons>.01:raise InputError('Радиальная плотность ORCA не прошла проверку числа электронов.')
    np.savez_compressed(cache,radius_bohr=radii,density=rho);return radii,rho


def promolecule(points,elements,xyz,references):
    from .hirshfeld_field import Promolecule
    return Promolecule(elements,xyz,references)(points)


def environment(crystal,index,tail_a=8.,padding_a=3.):
    central=crystal.instances[index];low=central.xyz.min(axis=0)-padding_a-tail_a;high=central.xyz.max(axis=0)+padding_a+tail_a
    inv=np.linalg.inv(crystal.cell);corners=np.array(list(itertools.product(*zip(low,high))))@inv
    radius=max(np.linalg.norm(m.xyz-m.xyz.mean(axis=0),axis=1).max() for m in crystal.instances)
    margin=radius*np.linalg.norm(inv,axis=0);lo=np.floor(corners.min(axis=0)-margin).astype(int)-1;hi=np.ceil(corners.max(axis=0)+margin).astype(int)+1
    xyz=[];elements=[];count=0
    for shift in itertools.product(*(range(a,b+1) for a,b in zip(lo,hi))):
        for j,instance in enumerate(crystal.instances):
            if j==index and shift==(0,0,0):continue
            p=instance.xyz+np.array(shift)@crystal.cell
            keep=np.all((p>=low)&(p<=high),axis=1)
            retained=p[keep]
            if len(retained):
                require_memory(retained.nbytes+len(retained)*64,'Окружение Хиршфельда')
                xyz.append(retained);count+=len(retained)
            elements.extend(e for e,k in zip(crystal.species[instance.species].elements,keep) if k)
    if not xyz:raise InputError('Не найдены атомы окружения для Хиршфельда.')
    require_memory(count*3*8,'Сборка окружения Хиршфельда')
    return elements,np.concatenate(xyz)

def weight_grid(central_xyz,spacing,elements,outer,xyz_e,references,log=print,block_points=65536,padding_a=3.,cores=1,memory_gb=2,stats=None):
    """Evaluate every requested node without materializing the full XYZ grid."""
    spacing=float(spacing)
    if not np.isfinite(spacing) or spacing<=0:raise InputError('Шаг должен быть положительным конечным числом.')
    low=np.asarray(central_xyz).min(axis=0)-padding_a;high=np.asarray(central_xyz).max(axis=0)+padding_a
    counts=tuple(int(np.floor((b-a+spacing*.1)/spacing))+1 for a,b in zip(low,high))
    if min(counts)<2:raise InputError('Выбранный шаг не создаёт объёмную сетку поверхности.')
    count=math.prod(counts)
    # Multiple balanced tasks per worker, including modest molecular grids.
    import os
    requested=max(1,min(int(cores),os.cpu_count() or 1))
    if requested>1:block_points=min(block_points,max(2048,math.ceil(count/(requested*4*2048))*2048))
    require_memory(sum(counts)*8+block_points*96,'Рабочие блоки Хиршфельда')
    axes=[a+np.arange(n)*spacing for a,n in zip(low,counts)]
    from .hirshfeld_field import Promolecule,workers_for_grid
    from .compute_blocks import bounded_map
    inside_field=Promolecule(elements,central_xyz,references);outside_field=Promolecule(outer,xyz_e,references)
    workers=workers_for_grid(cores,memory_gb,count,block_points)
    weight=managed_empty(counts,float);flat=weight.reshape(-1)
    if stats is not None:stats.update(workers=workers,block_points=block_points)
    event(log,'phase',phase='hirshfeld',message=f'Сетка Хиршфельда: {counts[0]} × {counts[1]} × {counts[2]} = {count} узлов; потоков: {workers}; без прореживания')
    def block(start):
        stop=min(start+block_points,count);indices=np.unravel_index(np.arange(start,stop),counts)
        points=np.column_stack([axis[i] for axis,i in zip(axes,indices)]);internal=inside_field(points);external=outside_field(points)
        return start,stop,internal/np.maximum(internal+external,1e-300)
    completed=0
    def accept(value):
        nonlocal completed
        start,stop,data=value;flat[start:stop]=data;completed+=stop-start
        event(log,'progress',phase='hirshfeld',completed=completed,total=count,unit='узлов',message=f'Плотность Хиршфельда: {completed}/{count}')
    for result in bounded_map(block,range(0,count,block_points),workers,scratch_bytes=block_points*96+32*1024**2):accept(result)
    return axes,weight

def enclosed_boundary(xyz,spacing,elements,outer,xyz_e,refs,padding,level=.5):
    from .hirshfeld_field import Promolecule
    inside_field=Promolecule(elements,xyz,refs);outside_field=Promolecule(outer,xyz_e,refs)
    low=xyz.min(axis=0)-padding;high=xyz.max(axis=0)+padding
    counts=[int(np.floor((b-a+spacing*.1)/spacing))+1 for a,b in zip(low,high)]
    require_memory(sum(counts)*8+65536*96,'Граница Хиршфельда')
    axes=[a+np.arange(n)*spacing for a,n in zip(low,counts)]
    for fixed in range(3):
        dims=[d for d in range(3) if d!=fixed];count=counts[dims[0]]*counts[dims[1]]
        for side in (axes[fixed][0],axes[fixed][-1]):
            for start in range(0,count,65536):
                ids=np.arange(start,min(count,start+65536));points=np.empty((len(ids),3));points[:,fixed]=side
                points[:,dims[0]]=axes[dims[0]][ids//counts[dims[1]]];points[:,dims[1]]=axes[dims[1]][ids%counts[dims[1]]]
                inside=inside_field(points);outside=outside_field(points)
                if (inside/np.maximum(inside+outside,1e-300)>=level-1e-7).any():return False
    return True

def run(crystal,index,settings,folder,log=print,references=None):
    import gemmi
    from .catalog import basis_name
    settings={**settings,'basis':basis_name(settings['basis'])}
    from .cube import Cube,isosurface
    folder=Path(folder);index=int(index);spacing=float(settings.get('hirshfeld_step_a',.2))
    if not np.isfinite(spacing) or spacing<=0:raise InputError('Шаг поверхности Хиршфельда должен быть положительным конечным числом.')
    if not 0<=index<len(crystal.instances):raise InputError('Выберите молекулу ячейки.')
    source_xyz=crystal.instances[index].xyz.copy();normalized=0
    if settings.get('hirshfeld_normalize_h',True):
        from .atomic_reference import normalized_crystal
        crystal,normalized=normalized_crystal(crystal)
    central=crystal.instances[index];elements=crystal.species[central.species].elements
    refs=dict(references or {});padding=3.;model=settings.get('hirshfeld_density','thakkar')
    if model not in ('thakkar','hf'):raise InputError('Неизвестная модель атомной плотности.')
    # Check the boundary before allocating a full grid. Sparse test crystals can
    # extend past 3 A (benzene's 9 A cell is one example).
    while True:
        outer,xyz_e=environment(crystal,index,tail_a=10.,padding_a=padding)
        for element in sorted(set(elements+outer)-set(refs)):
            event(log,'phase',phase='hirshfeld',message=('Таблица Thakkar: ' if model=='thakkar' else 'Свободный атом HF: ')+element)
            if model=='thakkar':
                from .atomic_reference import reference
                refs[element]=reference(element)
            else:
                import os
                if os.environ.get('FGLAB_CLIENT_COMPUTE')=='1':raise InputError('Атомные HF-таблицы не подготовлены сервером: '+element)
                refs[element]=atomic_density(element,settings['basis'],folder/'free_atoms',settings['cores'],settings['memory_gb'])
        if enclosed_boundary(central.xyz,spacing,elements,outer,xyz_e,refs,padding):break
        padding*=1.5
        event(log,'phase',phase='hirshfeld',message=f'Расширение области поверхности: отступ {padding:g} Å')
    started=time.monotonic();execution={}
    axes,weight=weight_grid(central.xyz,spacing,elements,outer,xyz_e,refs,log,padding_a=padding,cores=int(settings.get('cores',1)),memory_gb=float(settings.get('memory_gb',2)),stats=execution)
    execution['density_seconds']=time.monotonic()-started
    cube=Cube(elements,central.xyz,np.array([a[0] for a in axes]),np.eye(3)*spacing,weight)
    boundary=cube.values
    if any(np.max(face)>.5 for face in (boundary[0],boundary[-1],boundary[:,0],boundary[:,-1],boundary[:,:,0],boundary[:,:,-1])):raise InputError('Поверхность достигает границы сетки; изолированная молекула не ограничена заданным окружением.')
    triangles=isosurface(cube,.5,max_grid=None,max_triangles=None)
    grid_shape=weight.shape;del cube,boundary
    require_memory(len(triangles)*220,'Анализ поверхности Хиршфельда')
    if not len(triangles):raise InputError('Не найдена замкнутая поверхность Хиршфельда.')
    from .surface_mesh import prepare_mesh,contact_distances
    vertices,faces,normals,metrics=prepare_mesh(triangles)
    from .hirshfeld_refine import refine
    event(log,'phase',phase='surface-refine',message='Уточнение уровня w=0.5 и нормалей непрерывного поля')
    vertices,normals,refinement=refine(vertices,faces,axes,weight,spacing,normals);del weight
    triangles=vertices[faces];cross=np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0]);metrics['area_a2']=float(np.linalg.norm(cross,axis=1).sum()/2)
    centered=triangles-vertices.mean(axis=0)
    if metrics['closed']:metrics['volume_a3']=abs(float(np.einsum('ij,ij->i',centered[:,0],np.cross(centered[:,1],centered[:,2])).sum()/6))
    if not metrics['closed']:raise InputError('Получена незамкнутая поверхность Хиршфельда: '+str(metrics['boundary_edges'])+' граничных рёбер. Уменьшите шаг сетки; неполная поверхность не используется для процентов и объёма.')
    vertex_dnorm=contact_distances(vertices,elements,central.xyz,outer,xyz_e)
    centers=triangles.mean(axis=1);di,inside=cKDTree(central.xyz).query(centers);de,outside=cKDTree(xyz_e).query(centers)
    ri=np.array([gemmi.Element(elements[i]).vdw_r for i in inside]);re=np.array([gemmi.Element(outer[i]).vdw_r for i in outside]);dnorm=(di-ri)/ri+(de-re)/re
    area=np.linalg.norm(np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0]),axis=1)/2
    from .fingerprint import FingerprintData,contact_codes
    types,codes=contact_codes(inside,outside,elements,outer)
    fingerprint=FingerprintData(di,de,area,codes,types)
    hist,xe,ye=fingerprint.hist,fingerprint.x_edges,fingerprint.y_edges
    total=float(area.sum());contacts=fingerprint.percent
    np.savez_compressed(folder/'hirshfeld.npz',triangles_a=triangles,d_norm=dnorm,d_i=di,d_e=de,area_a2=area,fingerprint=hist,x_edges=xe,y_edges=ye,inner_atom=inside,outer_atom=outside,external_xyz_a=xyz_e,contact_code=codes,contact_types=np.asarray(types,dtype='U16'),vertices_a=vertices,faces=faces,vertex_normals=normals,vertex_d_norm=vertex_dnorm)
    return {'surface_refinement':refinement,'execution':execution,'area_a2':total,'volume_a3':metrics['volume_a3'],'mesh_topology':metrics,'contacts_percent_reciprocal':fingerprint.percentages('combined'),'contacts_percent':contacts,'triangles':len(triangles),'step_a':spacing,'source_geometry_a':source_xyz.tolist(),'hydrogen_normalization':{'enabled':bool(settings.get('hirshfeld_normalize_h',True)),'atoms':normalized,'lengths_a':{'B-H':1.180,'C-H':1.083,'N-H':1.009,'O-H':.983}},'grid_padding_a':padding,'atomic_density':('OCC Thakkar neutral Slater (H exponent 1.24)' if model=='thakkar' else 'spherical free-atom HF/'+settings['basis']),'atomic_spherical_quadrature':('analytic spherical STO; log interpolation on 8193 radii' if model=='thakkar' else '10 Gauss-Legendre cos(theta) × 20 azimuthal points; 800 radial nodes'),'environment_tail_a':10.,'fingerprint_fraction_in_0_4_a':float(area[(di<=4)&(de<=4)].sum()/total),'fingerprint_fraction_displayed':float(hist.sum()/total),'fingerprint_bounds_auto':True,'contact_types':types,'grid_shape':list(grid_shape),'grid_points':math.prod(grid_shape),'mesh_sampling':'exact requested spacing; no point or triangle cap','elements':elements,'geometry_a':central.xyz.tolist(),'external_elements':outer,'model':'Hirshfeld w=ρ_pro(molecule)/ρ_pro(crystal)=0.5; area-weighted fingerprint; nearest atom contacts; fixed neutral free-atom densities'}
