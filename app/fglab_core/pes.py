"""Bond, angle and dihedral PES: native ORCA energies/constraints, durable points."""
from pathlib import Path
import csv,re,math
import numpy as np
from .models import HARTREE_KJMOL,InputError,integer_value
KINDS={'bond':('Связь',2,'Å','B'),'angle':('Валентный угол',3,'°','A'),'dihedral':('Двугранный угол',4,'°','D')}

class PESInputError(InputError):
    def __init__(self,message,field):
        super().__init__(message)
        self.field=field


def parse_atoms(text,n,kind='dihedral'):
    if kind not in KINDS:raise InputError('Выберите координату PES: связь, угол или двугранный угол.')
    count=KINDS[kind][1];tokens=re.split(r'[\s,;]+',str(text).strip())
    if len(tokens)!=count:raise InputError(f'Для этой координаты нужны {count} номера атомов (1…N).')
    atoms=[integer_value(v,'Номер атома')-1 for v in tokens]
    if len(set(atoms))!=count or min(atoms)<0 or max(atoms)>=n:raise InputError('Нужны различные номера в пределах молекулы.')
    return atoms

def dihedral(xyz,atoms):
    p=np.asarray(xyz,float)[atoms];axis=p[2]-p[1];norm=np.linalg.norm(axis)
    if norm<1e-8:raise InputError('Нулевая длина центральной связи.')
    axis/=norm;v=p[0]-p[1];w=p[3]-p[2];v-=v@axis*axis;w-=w@axis*axis
    if min(np.linalg.norm(v),np.linalg.norm(w))<1e-7:raise InputError('Коллинеарные атомы: двугранный угол не определён.')
    return float(np.degrees(np.arctan2(np.cross(axis,v)@w,v@w)))

def coordinate(xyz,atoms,kind):
    p=np.asarray(xyz,float)[atoms]
    if kind=='dihedral':return dihedral(xyz,atoms)
    if kind=='bond':return float(np.linalg.norm(p[1]-p[0]))
    u=p[0]-p[1];v=p[2]-p[1];length=np.linalg.norm(u)*np.linalg.norm(v)
    if length<1e-12:raise InputError('Нулевая связь в валентном угле.')
    return float(np.degrees(np.arccos(np.clip(u@v/length,-1,1))))

def topology(elements,xyz,atoms):
    from .docking import find_bonds
    bonds={frozenset((int(a),int(b))) for a,b in find_bonds(elements,xyz,scale=1.25)}
    if any(frozenset((a,b)) not in bonds for a,b in zip(atoms,atoms[1:])):raise InputError('Атомы координаты должны быть последовательно связаны; проверьте номера.')
    return bonds

def moving_group(elements,xyz,atoms,kind):
    bonds=topology(elements,xyz,atoms);a,b=atoms if kind=='bond' else atoms[1:3];adj=[set() for _ in elements]
    for pair in bonds:
        i,j=tuple(pair)
        if {i,j}=={a,b}:continue
        adj[i].add(j);adj[j].add(i)
    group={b};pending=[b]
    while pending:
        for j in adj[pending.pop()]-group:group.add(j);pending.append(j)
    if a in group:raise InputError('Независимое жёсткое изменение кольца невозможно. Включите оптимизацию остальных координат (ORCA constraints).')
    if kind=='dihedral' and (atoms[3] not in group or atoms[0] in group):raise InputError('Неверная топология двугранного угла.')
    return sorted(group)

def rotation_group(elements,xyz,atoms):
    dihedral(xyz,atoms);return moving_group(elements,xyz,atoms,'dihedral')

def set_coordinate(xyz,atoms,group,target,kind):
    xyz=np.array(xyz,float,copy=True);current=coordinate(xyz,atoms,kind)
    if kind=='bond':
        axis=xyz[atoms[1]]-xyz[atoms[0]]
        if current<1e-8:raise InputError('Нулевая длина связи.')
        xyz[group]+=(target-current)*axis/current;return xyz
    origin=xyz[atoms[1]].copy()
    if kind=='dihedral':axis=xyz[atoms[2]]-origin
    else:
        u=xyz[atoms[0]]-origin;v=xyz[atoms[2]]-origin;axis=np.cross(u,v)
        if np.linalg.norm(axis)<1e-9:axis=np.cross(v,np.eye(3)[np.argmin(abs(v))])
    axis/=np.linalg.norm(axis);theta=np.radians(target-current);points=xyz[group]-origin
    xyz[group]=origin+points*np.cos(theta)+np.cross(axis,points)*np.sin(theta)+(points@axis)[:,None]*axis*(1-np.cos(theta))
    if coordinate_error(coordinate(xyz,atoms,kind),target,kind)>1e-6:raise InputError('Не удалось построить координату PES.')
    return xyz

def rotate_to(xyz,atoms,group,target):return set_coordinate(xyz,atoms,group,target,'dihedral')
def coordinate_error(value,target,kind):return abs((value-target+180)%360-180) if kind=='dihedral' else abs(value-target)

def validate_scan(molecule,settings):
    kind=settings.pes_coordinate
    if kind not in KINDS:raise PESInputError('Выберите координату PES: связь, угол или двугранный угол.','pes_coordinate')
    try:
        atoms=parse_atoms(settings.pes_atoms,len(molecule.elements),kind)
        topology(molecule.elements,molecule.xyz,atoms)
        if not settings.pes_relaxed:moving_group(molecule.elements,molecule.xyz,atoms,kind)
        initial=float(settings.pes_start_value) if settings.pes_custom_start else coordinate(molecule.xyz,atoms,kind)
    except InputError as error:
        raise PESInputError(str(error),'pes_atoms') from error
    settings.pes_atoms=' '.join(str(i+1) for i in atoms);settings.pes_steps=integer_value(settings.pes_steps,'Число шагов PES')
    if settings.pes_steps<1:raise InputError('PES: число шагов должно быть ≥1.')
    settings.pes_step=(float(settings.pes_end_value)-initial)/settings.pes_steps if settings.pes_use_end else float(settings.pes_step)
    if not math.isfinite(settings.pes_step) or settings.pes_step==0:raise InputError('PES: конечный ненулевой шаг; начало и конец должны различаться.')
    last=initial+settings.pes_steps*settings.pes_step
    if kind=='bond' and min(initial,last)<=0:raise InputError('Длина связи PES должна оставаться положительной.')
    if kind=='angle' and (min(initial,last)<=0 or max(initial,last)>180):raise InputError('Валентный угол PES должен оставаться в (0, 180°].')
    if kind=='dihedral' and abs(settings.pes_steps*settings.pes_step)>360.000001:raise InputError('PES: диапазон двугранного угла не более 360°.')
    return atoms

def run_scan(molecule,settings,folder,log):
    from .docking import write_xyz
    from .task_messages import event
    from .orca_backend import calculate
    atoms=validate_scan(molecule,settings);kind=settings.pes_coordinate;label,_,unit,_=KINDS[kind]
    group=None if settings.pes_relaxed else moving_group(molecule.elements,molecule.xyz,atoms,kind)
    initial=float(settings.pes_start_value) if settings.pes_custom_start else coordinate(molecule.xyz,atoms,kind);geometries=[];energies=[];actual=[];targets=[];folder=Path(folder);previous=molecule.xyz.copy()
    count=settings.pes_steps+1;event(log,'phase',phase='pes',completed=0,total=count,unit='точек',message='PES: '+label)
    log('PES: '+label+'; '+settings.pes_atoms+f'; исходная координата {initial:.6f} {unit}; '+('ORCA constraints' if settings.pes_relaxed else 'жёсткий скан'))
    with (folder/'pes.csv').open('w',encoding='utf8',newline='') as stream,(folder/'pes.xyz').open('w',encoding='utf8') as trajectory:
        writer=csv.writer(stream);writer.writerow(['point','target_'+('angstrom' if kind=='bond' else 'deg'),'actual_'+('angstrom' if kind=='bond' else 'deg'),'energy_Eh','delta_from_first_kJmol'])
        for i in range(count):
            target=initial+i*settings.pes_step
            xyz=(previous if settings.pes_reuse_previous else molecule.xyz) if settings.pes_relaxed else set_coordinate(molecule.xyz,atoms,group,target,kind)
            result=calculate(molecule.elements,xyz,settings.charge,settings.multiplicity,settings,folder/f'point_{i:04d}',log,optimize=settings.pes_relaxed,constraint=(atoms,target) if settings.pes_relaxed else None)
            energy=result['energy_hartree'];xyz=np.asarray(result['geometry_a']);value=coordinate(xyz,atoms,kind)
            if not np.isfinite(energy) or not np.isfinite(xyz).all():raise InputError('Неконечная энергия или геометрия PES.')
            if coordinate_error(value,target,kind)>(settings.pes_tolerance or (.002 if kind=='bond' else .05)):raise InputError('ORCA изменила фиксированную координату PES; точка не принята.')
            previous=xyz;targets.append(target);energies.append(float(energy));actual.append(value);geometries.append(xyz.copy())
            row=[i,target,value,float(energy),(energy-energies[0])*HARTREE_KJMOL];writer.writerow(row);stream.flush()
            trajectory.write(str(len(molecule.elements))+f'\nPES {kind} point {i}, coordinate {target:.8f} {unit}, E {energy:.12f} Eh\n')
            for e,r in zip(molecule.elements,xyz):trajectory.write(e+' '+' '.join(f'{v:.10f}' for v in r)+'\n')
            trajectory.flush();np.savez_compressed(folder/'pes.npz',coordinate_values=targets,actual_values=actual,energies_hartree=energies,geometry_a=geometries)
            log(f'PES {i}/{settings.pes_steps}: {target:.6f} {unit}; E={energy:.10f} Eh.');event(log,phase='pes',completed=i+1,total=count,unit='точек')
    best=int(np.argmin(energies));relative=(np.array(energies)-min(energies))*HARTREE_KJMOL
    import matplotlib;matplotlib.use('Agg')
    from matplotlib.figure import Figure
    fig=Figure(figsize=(8,5));ax=fig.add_subplot(111);ax.plot(targets,relative,'o-');ax.set(xlabel=label+' / '+unit,ylabel='Relative energy / kJ mol⁻¹');fig.tight_layout();fig.savefig(folder/'pes.png',dpi=180)
    write_xyz(folder/'minimum.xyz',molecule.elements,geometries[best],'PES sampled minimum; not necessarily a stationary point')
    return {'coordinate':kind,'coordinate_label':label,'coordinate_unit':unit,'atoms_1based':[v+1 for v in atoms],'coordinate_values':targets,'actual_values':actual,'energies_hartree':energies,'relative_kjmol':relative.tolist(),'points':len(energies),'minimum_point':best,'sampled_range_kjmol':float(relative.max()),'relaxed':settings.pes_relaxed,'reuse_previous_geometry':settings.pes_reuse_previous,'coordinate_tolerance':settings.pes_tolerance or (.002 if kind=='bond' else .05)},geometries[best]
