"""Neutral spherical Slater reference densities from OCC's Thakkar dataset.

The separately licensed, unmodified source table is in data/thakkar_original.json.
No molecular SCF, fitted rescaling or element substitution is involved.
"""
from pathlib import Path
from functools import lru_cache
import json,math
import numpy as np
from .models import InputError

@lru_cache(maxsize=1)
def table():return json.loads(Path(__file__).with_name('data').joinpath('thakkar_original.json').read_text())

def density(element,radius_bohr):
    if element not in table():raise InputError('Нет нейтральной атомной плотности Thakkar для '+element+'. Выберите прежнюю модель HF.')
    r=np.asarray(radius_bohr,float);result=np.zeros_like(r)
    if not np.isfinite(r).all() or (r<0).any():raise ValueError('Радиус должен быть неотрицательным.')
    for sh in table()[element]:
        n=np.asarray(sh['n']);z=np.asarray(sh['z']);c=np.asarray(sh['c'])
        # Normalized STO radial primitive N r^(n-1) exp(-z r), as in OCC.
        norm=np.array([(2*zz)**(nn+.5)/math.sqrt(math.factorial(2*int(nn))) for nn,zz in zip(n,z)])
        primitive=np.power(r[...,None],n-1)*np.exp(-r[...,None]*z)*norm
        orbital=primitive@c.T;result+=(orbital*orbital)@np.asarray(sh['occ'])/(4*np.pi)
    return result

@lru_cache(maxsize=103)
def reference(element):
    # Log interpolation is stable in the tail; the same tabulated radial model
    # is evaluated more accurately than the single-precision OCC lookup table.
    r=np.r_[0.,np.geomspace(1e-7,80.,8192)]
    rho=np.maximum(density(element,r),1e-300)
    r.setflags(write=False);rho.setflags(write=False);return r,rho

def normalized_crystal(crystal):
    """Normalize only the Hirshfeld working copy, never the project geometry."""
    from copy import deepcopy
    from .docking import find_bonds
    result=deepcopy(crystal);lengths={'B':1.180,'C':1.083,'N':1.009,'O':.983};count=0
    for instance in result.instances:
        elements=result.species[instance.species].elements;original=instance.xyz.copy()
        bonds=find_bonds(elements,original)
        for h,element in enumerate(elements):
            if element!='H':continue
            neighbors=[int(b if a==h else a) for a,b in bonds if (a==h or b==h) and elements[int(b if a==h else a)]!='H']
            if len(neighbors)!=1:continue
            heavy=neighbors[0];target=lengths.get(elements[heavy]);v=original[h]-original[heavy];distance=np.linalg.norm(v)
            if target and distance>1e-10:instance.xyz[h]=original[heavy]+v*(target/distance);count+=1
    return result,count
