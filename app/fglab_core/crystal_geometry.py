"""GUI-independent crystal display-scope geometry; complete molecules."""
import itertools
import numpy as np

def geometry(crystal,index=0,scope='molecule',repeats=(1,1,1),radius=8.,contact_radius=None,return_instances=False,radius_mode=None):
    from .docking import Molecule,find_bonds
    from .geometry_memory import require_memory
    from .models import integer_value
    radius_mode=radius_mode or ('com' if contact_radius is None else 'contact' if contact_radius else 'atom')
    if radius_mode not in ('com','atom','contact'):raise ValueError('Неизвестный критерий радиуса.')
    contact_radius=radius_mode=='contact'
    index=int(index)
    if not 0<=index<len(crystal.instances):raise ValueError('Выберите молекулу ячейки.')
    central=crystal.instances[index];center=central.xyz.mean(axis=0)
    if scope=='molecule':candidates=[((0,0,0),index)]
    elif scope=='cells':
        repeats=[integer_value(n,'Количество ячеек') for n in repeats]
        if min(repeats)<1:raise ValueError('Количество ячеек должно быть положительным.')
        atoms=sum(len(i.xyz) for i in crystal.instances);require_memory(int(np.prod(repeats))*atoms*160,'Кристалл для отображения')
        shifts=itertools.product(*(range(-(n//2),n-n//2) for n in repeats));candidates=((s,j) for s in shifts for j in range(len(crystal.instances)))
    elif scope=='radius':
        radius=float(radius)
        if not np.isfinite(radius) or radius<=0:raise ValueError('Радиус должен быть положительным.')
        from .crystal_contacts import periodic_sphere
        _,rows=periodic_sphere(crystal,index,radius,radius_mode,include_central=True)
        candidates=((r['shift'],r['instance']) for r in rows)
    else:raise ValueError('Неизвестный вид кристалла.')
    elements=[];points=[];bonds=[];groups={};offset=0;members=[]
    bond_cache={}
    for shift,j in candidates:
        instance=crystal.instances[j];xyz=instance.xyz+np.asarray(shift)@crystal.cell
        members.append({'index':j,'shift':list(shift),'offset':offset,'count':len(xyz)})
        e=crystal.species[instance.species].elements
        if j not in bond_cache:bond_cache[j]=find_bonds(e,instance.xyz)
        b=bond_cache[j];points.append(xyz);elements.extend(e);bonds.extend((b+offset).tolist())
        if len(groups)<24:groups[f'{j+1} · {tuple(shift)}']=range(offset,offset+len(e))
        offset+=len(e);require_memory(offset*160,'Кристалл для отображения')
    if not points:raise ValueError('В выбранную область не попало ни одной молекулы.')
    result=(Molecule(elements,np.vstack(points),'Кристалл',''),np.asarray(bonds,int).reshape(-1,2),groups)
    return (*result,members) if return_instances else result
