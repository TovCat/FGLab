"""Full Cube grid, consistent winding and continuous field-gradient lighting.

Coordinates stay on the original piecewise-linear isosurface. Only display
normals and interpolated display colours are smoothed; the field is untouched.
"""
import numpy as np
from scipy.ndimage import map_coordinates
from .cube import isosurface
from .models import InputError


def mesh(cube,level):
    t=isosurface(cube,level,max_grid=None,max_triangles=None)
    if not len(t):return t,t.copy()
    cross=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);t=t[np.linalg.norm(cross,axis=1)>1e-14]
    if not len(t):return t,t.copy()
    from .geometry_memory import require_memory
    require_memory(t.nbytes*6,'Топология изоповерхности')
    _,first,inverse=np.unique(np.round(t.reshape(-1,3),9),axis=0,return_index=True,return_inverse=True)
    vertices=t.reshape(-1,3)[first];coordinates=(vertices-cube.origin)@np.linalg.inv(cube.axes)
    # Gradient components in index space, then convert to Cartesian for any
    # affine (including non-orthogonal) Cube axes. Never smooth coordinates.
    from .memory_budget import empty
    from .geometry_memory import require_memory
    import itertools
    require_memory(len(vertices)*120+4*1024**2,'Нормали изоповерхности')
    sampled=[];shape=cube.values.shape
    for axis in range(3):
        gradient=empty(shape,np.float32)
        for start in itertools.product(*(range(0,n,48) for n in shape)):
            target=tuple(slice(i,min(i+48,n)) for i,n in zip(start,shape))
            halo=tuple(slice(max(0,q.start-1),min(shape[d],q.stop+1)) for d,q in enumerate(target))
            crop=tuple(slice(q.start-h.start,q.stop-h.start) for q,h in zip(target,halo))
            tile=np.asarray(cube.values[halo],np.float32)
            gradient[target]=np.gradient(tile,axis=axis,edge_order=1)[crop]
        sampled.append(map_coordinates(gradient,coordinates.T,order=1,mode='nearest'));del gradient
    g=np.column_stack(sampled)@np.linalg.inv(cube.axes).T
    outward=-np.sign(float(level))*g;length=np.linalg.norm(outward,axis=1)
    good=length>1e-14;outward[good]/=length[good,None]
    faces=inverse.reshape(-1,3);cross=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);flip=np.einsum('ij,ij->i',cross,outward[faces].mean(axis=1))<0
    t[flip]=t[flip][:,[0,2,1]];faces[flip]=faces[flip][:,[0,2,1]]
    if not good.all():
        fallback=np.zeros_like(outward);cross=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0])
        for i in range(3):np.add.at(fallback,faces[:,i],cross)
        fallback/=np.maximum(np.linalg.norm(fallback,axis=1,keepdims=True),1e-30);outward[~good]=fallback[~good]
    return t,np.asarray(outward[faces],float)


def vertex_colors(triangles,cube,limit):
    from matplotlib import colormaps,colors
    limit=float(limit)
    if not np.isfinite(limit) or limit<=0:raise InputError('Предел шкалы ESP должен быть положительным.')
    points=np.asarray(triangles);coordinates=(points.reshape(-1,3)-cube.origin)@np.linalg.inv(cube.axes)
    if np.any(coordinates<-.001) or np.any(coordinates>np.array(cube.values.shape)-1+.001):raise InputError('Сетка ESP не покрывает поверхность плотности.')
    values=map_coordinates(cube.values,coordinates.T,order=1,mode='nearest').reshape(points.shape[:-1])
    return colormaps['coolwarm_r'](colors.Normalize(-limit,limit)(values)),values,limit
