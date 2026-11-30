"""Whole-molecule COM spheres shared by calculations and crystal display."""
import itertools,math
import numpy as np
from .models import InputError
from .geometry_memory import require_memory

def mass_center(elements,xyz):
    import gemmi
    return np.average(xyz,axis=0,weights=[gemmi.Element(e).weight for e in elements])

def periodic_sphere(crystal,index,radius,criterion='com',include_central=False):
    """One image enumerator, exact final test, independent of cell wrapping.

    COM is the common display/NF-HSA default. Atom/contact are explicit,
    genuinely different criteria, retained for existing saved requests.
    """
    from scipy.spatial import cKDTree
    radius=float(radius);index=int(index)
    if not np.isfinite(radius) or radius<=0:raise InputError('Радиус должен быть положительным и конечным.')
    if not 0<=index<len(crystal.instances):raise InputError('Выберите молекулу ячейки.')
    if criterion not in ('com','atom','contact'):raise InputError('Неизвестный критерий радиуса.')
    centers=[mass_center(crystal.species[m.species].elements,m.xyz) if criterion=='com' else m.xyz.mean(0) for m in crystal.instances]
    origin=centers[index];inverse=np.linalg.inv(crystal.cell);rows=[]
    radii=[float(np.linalg.norm(m.xyz-c,axis=1).max()) for m,c in zip(crystal.instances,centers)]
    tree=cKDTree(crystal.instances[index].xyz) if criterion=='contact' else None
    for j,(instance,c) in enumerate(zip(crystal.instances,centers)):
        bound=radius+(radii[j] if criterion!='com' else 0)+(radii[index] if criterion=='contact' else 0)
        fraction=(origin-c)@inverse;width=bound*np.linalg.norm(inverse,axis=0)
        lo=[math.ceil(float(v)-1e-10) for v in fraction-width];hi=[math.floor(float(v)+1e-10) for v in fraction+width]
        shifts=iter(itertools.product(*(range(a,b+1) for a,b in zip(lo,hi))))
        while True:
            batch=list(itertools.islice(shifts,8192))
            if not batch:break
            batch=np.asarray(batch,dtype=np.int64);translations=np.einsum('pi,ij->pj',batch,crystal.cell,optimize=False)
            distances=np.linalg.norm(c+translations-origin,axis=1)
            for k in np.flatnonzero(distances<=bound+1e-9):
                shift=batch[k];translation=translations[k]
                if not include_central and j==index and not np.any(shift):continue
                distance=float(distances[k])
                if criterion!='com':
                    xyz=instance.xyz+translation
                    distance=float(tree.query(xyz)[0].min()) if tree is not None else float(np.linalg.norm(xyz-origin,axis=1).min())
                if distance>radius+1e-9:continue
                if len(rows)%256==0:require_memory(256*1024,'Контактная сфера')
                rows.append({'id':f'm{j+1:04d}_'+('_'.join(str(int(x)) for x in shift)),'instance':j,'species':instance.species,'shift':shift.tolist(),'translation_a':translation.tolist(),'center_a':(c+translation).tolist(),'distance_a':distance})
    rows.sort(key=lambda r:(r['distance_a'],r['id']))
    return origin,rows


def com_sphere(crystal,index,radius,include_central=False):
    return periodic_sphere(crystal,index,radius,'com',include_central)
