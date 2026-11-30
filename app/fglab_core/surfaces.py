"""Primitive Miller-plane cells and whole-molecule, mass-selected slabs.

Cell vectors are rows, so r = f @ cell and the reciprocal normal is
solve(cell, (h,k,l)). An integer unimodular basis avoids missing images or
inventing a nonprimitive surface cell, including on triclinic crystals.
"""
from dataclasses import dataclass
from math import gcd
import numpy as np
import gemmi
from .models import InputError,integer_value

def normalized_hkl(h,k,l):
    values=tuple(integer_value(v,label) for v,label in zip((h,k,l),('h','k','l')))
    divisor=gcd(gcd(abs(values[0]),abs(values[1])),abs(values[2]))
    if not divisor:raise InputError('Индексы (0 0 0) не задают плоскость.')
    if max(map(abs,values))>10000:raise InputError('Модуль индексов HKL: не более 10000.')
    return tuple(v//divisor for v in values)

def center_of_mass(elements,xyz):
    masses=np.array([gemmi.Element(e).weight for e in elements],float)
    if not np.isfinite(masses).all() or np.any(masses<=0):raise InputError('Неизвестная атомная масса.')
    return np.average(np.asarray(xyz,float),axis=0,weights=masses)

def _bezout(a,b):
    """Nonnegative gcd and signed Bezout coefficients (including zeros)."""
    old,r=abs(a),abs(b);x0,x1=1,0;y0,y1=0,1
    while r:
        q=old//r;old,r=r,old-q*r;x0,x1=x1,x0-q*x1;y0,y1=y1,y0-q*y1
    return old,x0*(1 if a>=0 else -1),y0*(1 if b>=0 else -1)

def miller_basis(hkl,cell):
    """Rows u,v span the complete integer kernel; h.w=1 and |det|=1."""
    h,k,l=normalized_hkl(*hkl);cell=np.asarray(cell,float)
    if cell.shape!=(3,3) or not np.isfinite(cell).all() or abs(np.linalg.det(cell))<1e-8:
        raise InputError('Некорректная кристаллическая ячейка.')
    g,a,b=_bezout(h,k)
    if g:
        _,p,q=_bezout(g,l)
        u=np.array([k//g,-h//g,0],dtype=np.int64)
        v=np.array([a*l,b*l,-g],dtype=np.int64)
        w=np.array([a*p,b*p,q],dtype=np.int64)
    else:
        u=np.array([1,0,0],dtype=np.int64);v=np.array([0,l,0],dtype=np.int64);w=np.array([0,0,l],dtype=np.int64)
    # Gauss reduction in the actual Cartesian metric, with integer operations.
    for _ in range(128):
        uc,vc=u@cell,v@cell
        if vc@vc < uc@uc-1e-12:u,v=v,u;continue
        multiple=int(np.rint((uc@vc)/(uc@uc)))
        if not multiple:break
        v=v-multiple*u
    else:raise InputError('Не удалось сократить базис поверхности.')
    if u[np.flatnonzero(u)[0]]<0:u=-u
    normal=np.linalg.solve(cell,np.array([h,k,l],float));spacing=1/np.linalg.norm(normal);normal*=spacing
    # Choose a positive planar Y. The displayed frame can later reverse side.
    if np.dot(np.cross(u@cell,v@cell),normal)<0:v=-v
    return np.vstack([u,v,w]),normal,float(spacing)

@dataclass
class MillerSlab:
    frame:np.ndarray
    lattice:np.ndarray
    molecules:list       # (original instance index, translated laboratory xyz)
    hkl:tuple
    basis:np.ndarray
    spacing_a:float
    cut_height_a:float   # projection on the outward normal, laboratory origin
    termination:float
    layers:int
    def metadata(self):
        return {'hkl':list(self.hkl),'integer_basis_rows':self.basis.tolist(),
                'interplanar_spacing_a':self.spacing_a,'cut_height_lab_a':self.cut_height_a,
                'termination':self.termination,
                'selection':'whole molecules; mass COM strictly below cut; lower COM boundary included',
                'thickness_a':self.layers*self.spacing_a}

def miller_slab(crystal,hkl,side=1,layers=1,termination=0):
    hkl=normalized_hkl(*hkl);side=integer_value(side,'Сторона');layers=integer_value(layers,'Слои')
    try:termination=float(termination)
    except (TypeError,ValueError) as error:raise InputError('Сдвиг среза: число 0…1.') from error
    if side not in (-1,1) or not 1<=layers<=100 or not np.isfinite(termination) or not 0<=termination<1:
        raise InputError('Проверьте сторону, слои (1…100) и сдвиг среза (0 ≤ сдвиг < 1).')
    basis,normal,spacing=miller_basis(hkl,crystal.cell)
    ez=normal*side;ex=basis[0]@crystal.cell;ex=ex/np.linalg.norm(ex);ey=np.cross(ez,ex)
    frame=np.column_stack([ex,ey,ez])
    if (basis[1]@crystal.cell)@ey<0:basis[1]*=-1
    lattice=(basis[:2]@crystal.cell@frame)[:,:2]
    inv_cell=np.linalg.inv(crystal.cell);inv_lattice=np.linalg.inv(lattice)
    outward_shift=side*(basis[2]@crystal.cell);molecules=[]
    for layer in range(layers):
        for index,instance in enumerate(crystal.instances):
            species=crystal.species[instance.species]
            com=center_of_mass(species.elements,instance.xyz)
            depth=float((com@inv_cell@hkl-termination)*side)
            nearest=round(depth)
            if abs(depth-nearest)<1e-10:depth=float(nearest)
            # One image per bulk instance in [-1,0), repeated inward. At a
            # top-boundary tie, choose its next inward image, not a duplicate.
            shift=(-np.floor(depth)-1-layer)*outward_shift
            xyz=instance.xyz+shift
            uv=center_of_mass(species.elements,xyz)@frame[:,:2]@inv_lattice
            near=np.rint(uv);uv=np.where(abs(uv-near)<1e-10,near,uv)
            xyz=xyz-(np.floor(uv)@basis[:2])@crystal.cell
            molecules.append((index,xyz))
    slab=MillerSlab(frame,lattice,molecules,hkl,basis,spacing,side*termination*spacing,termination,layers)
    return slab
