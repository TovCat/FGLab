"""Complete contact spheres of reference-cell molecules; Cartesian displacements."""
import itertools
import numpy as np
from scipy.spatial import cKDTree
from .models import InputError

def canonical(i,j,shift):
    shift=tuple(map(int,shift));return min((int(i),int(j),*shift),(int(j),int(i),*(-v for v in shift)))

class ContactSearch:
    """Share lattice bounds and screen cell images before touching atom arrays."""
    def __init__(self,crystal,cutoff):
        self.crystal=crystal;self.cutoff=float(cutoff)
        if not np.isfinite(self.cutoff) or self.cutoff<=0:raise InputError('Радиус контакта должен быть положительным.')
    def neighbors(self,index):
        from .crystal_contacts import periodic_sphere
        from .geometry_memory import require_memory
        c=self.crystal;index=int(index);origin,rows=periodic_sphere(c,index,self.cutoff,'contact')
        center=c.instances[index];xyz=center.xyz;result=[]
        for row in rows:
            j=row['instance'];instance=c.instances[j];shift=row['shift'];distance=row['distance_a']
            if distance<.35:raise InputError('Межмолекулярный контакт короче 0.35 Å; проверьте CIF и разупорядоченность.')
            other=instance.xyz+row['translation_a'];displacement=other.mean(0)-origin
            require_memory((len(xyz)+len(other))*160,'Контакты кристалла')
            result.append({'i':index,'j':j,'shift':shift,'key':list(canonical(index,j,shift)),'distance_a':distance,'displacement_a':displacement.tolist(),'species_i':center.species,'species_j':instance.species,'xyz_a':xyz.tolist(),'xyz_b':other.tolist()})
        return sorted(result,key=lambda p:(p['distance_a'],p['j'],p['shift']))

def neighbors(crystal,index,cutoff=4.):return ContactSearch(crystal,cutoff).neighbors(index)

def all_contacts(crystal,cutoff=4.):
    result={};search=ContactSearch(crystal,cutoff)
    for i in range(len(crystal.instances)):
        for p in search.neighbors(i):result.setdefault(tuple(p['key']),p)
    return list(result.values())
