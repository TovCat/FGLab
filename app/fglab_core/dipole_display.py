"""Display anchors translate a saved dipole; they never redefine ionic moments."""
from functools import lru_cache
import numpy as np

ANCHORS=(('mass','Центр масс'),('charge','Центр зарядов'),('geometry','Геометрический центр'))

def anchor(elements,xyz,choice='mass'):
    import gemmi
    xyz=np.asarray(xyz,float)
    if choice=='mass':weights=[gemmi.Element(e).weight for e in elements]
    elif choice=='charge':weights=[gemmi.Element(e).atomic_number for e in elements]
    elif choice=='geometry':return xyz.mean(axis=0)
    elif choice.startswith('atom:'):return xyz[int(choice.split(':')[1])].copy()
    else:raise ValueError('Неизвестное начало дипольной стрелки.')
    return np.average(xyz,axis=0,weights=weights)

@lru_cache(maxsize=32)
def cached_mesh(endpoints):
    from .render_mesh import arrow_mesh
    # Molecular cylinders have a 0.055 Å radius in the scientific renderer.
    return arrow_mesh(np.asarray(endpoints,float).reshape(2,3),shaft_radius=.068)

def mesh(dipole):
    if dipole is None:return np.empty((0,3,3)),np.empty((0,3,4)),np.empty((0,3,3))
    return cached_mesh(tuple(np.asarray(dipole,float).reshape(-1)))
