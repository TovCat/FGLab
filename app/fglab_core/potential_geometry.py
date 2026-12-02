"""Display-only slab geometry and periodic potential meshes, in angstrom/volt."""
from dataclasses import replace
import numpy as np
from .models import BOHR,Settings
from .geometry_memory import require_memory

def slab_geometry(crystal,settings,m=1,n=1):
    from .electrostatics import make_slab
    from .docking import Molecule,find_bonds
    m,n=int(m),int(n)
    if min(m,n)<1:raise ValueError('Повторы должны быть положительными.')
    count=sum(len(i.xyz) for i in crystal.instances)*settings.layers*m*n
    require_memory(count*200,'Геометрия поверхности')
    # This uses exactly the production slab builder, with zero dummy charges;
    # it never calls SCF, density quadrature or the electrostatic solver.
    s=replace(settings,mode='chelpg',repeats_x=1,repeats_y=1,nx=2,ny=2)
    slab=make_slab(crystal,[{'charges':np.zeros(len(sp.elements))} for sp in crystal.species],s)
    lattice=slab.lattice*BOHR;elements=[];xyz=[];bonds=[];offset=0
    species_bonds=[find_bonds(sp.elements,sp.xyz) for sp in crystal.species]
    # The production slab is infinite in-plane. Oblique normal translations
    # and whole molecules crossing a CIF boundary can select a neighbouring
    # planar image. Register each whole molecule to the map's [0,1)^2 motif.
    # Only integer in-plane translations are applied: the PBC field is identical.
    motif=[]
    for species,points in slab.molecules:
        uv=(np.mean(points,axis=0)@slab.frame)[:2]@np.linalg.inv(lattice)
        planar=np.floor(uv+1e-10)@lattice
        motif.append((species,points-np.r_[planar,0.]@slab.frame.T))
    for i in range(m):
        for j in range(n):
            shift=np.r_[i*lattice[0]+j*lattice[1],0.]@slab.frame.T
            for species,points in motif:
                e=crystal.species[species].elements;elements.extend(e);xyz.append(points+shift);bonds.extend((species_bonds[species]+offset).tolist());offset+=len(e)
    return Molecule(elements,np.vstack(xyz),'Поверхность кристалла',''),np.asarray(bonds,int).reshape(-1,2),slab

def plane_mesh(data,frame,probe_z_a,m=1,n=1,relief=0.,alpha=.65,resolution=None,*,vertex_samples=False):
    """The mesh covers exactly the repeated parallelogram, never its bounding box.

    Sampling only affects display. Stored map values and ASCII stay untouched.
    Relief is explicitly an illustration: Å per volt, along the outward normal.
    """
    from matplotlib import colormaps,colors
    m,n=int(m),int(n);gain=float(relief);alpha=float(alpha);frame=np.asarray(frame,float)
    if min(m,n)<1 or not np.isfinite([gain,alpha,probe_z_a]).all() or gain<0 or not 0<=alpha<=1:raise ValueError('Неверные параметры отображения потенциала.')
    if frame.shape!=(3,3) or not np.isfinite(frame).all() or not np.allclose(frame.T@frame,np.eye(3),atol=1e-6):raise ValueError('Некорректная система координат поверхности.')
    nx,ny=resolution or (min(160,max(24,len(data.x)*m)),min(160,max(24,len(data.y)*n)))
    u,v=np.meshgrid(np.linspace(0,m,nx),np.linspace(0,n,ny),indexing='ij');xy=np.stack([u,v],axis=-1)@data.lattice
    values=data.sample_points(xy);points=np.concatenate([xy,(float(probe_z_a)+gain*values)[...,None]],axis=-1)@frame.T
    normals=np.cross(np.gradient(points,axis=0),np.gradient(points,axis=1));normals/=np.maximum(np.linalg.norm(normals,axis=-1,keepdims=True),1e-30)
    flipped=float(np.linalg.det(data.lattice)*np.linalg.det(frame))<0
    if flipped:normals*=-1
    limit=max(float(np.max(abs(data.field))),float(np.max(abs(data.original))),1e-9)
    rgba=colormaps['RdBu_r'](colors.Normalize(-limit,limit)(values));rgba[...,3]=alpha
    def triangulate(a):
        t=np.concatenate([np.stack([a[:-1,:-1],a[1:,:-1],a[1:,1:]],axis=2).reshape(-1,3,a.shape[-1]),np.stack([a[:-1,:-1],a[1:,1:],a[:-1,1:]],axis=2).reshape(-1,3,a.shape[-1])])
        return t[:,[0,2,1]] if flipped else t
    return triangulate(points),triangulate(rgba),triangulate(normals),triangulate(values[...,None])[...,0] if vertex_samples else values
