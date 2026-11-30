"""Detached scientific field packets; no GUI notification or scheduling."""
from pathlib import Path
import numpy as np
from .cube import read_cube

def orbital_packet(file,level):
 from .orbital_mesh import mesh
 cube=read_cube(file);positive,pn=mesh(cube,level);negative,nn=mesh(cube,-level)
 if not len(positive) and not len(negative):raise ValueError('Изозначение вне диапазона поля.')
 boundary=max(float(np.max(abs(face))) for face in (cube.values[0],cube.values[-1],cube.values[:,0],cube.values[:,-1],cube.values[:,:,0],cube.values[:,:,-1]))
 return cube.elements,cube.xyz,positive,negative,np.concatenate([pn,nn]),boundary

def density_packet(folder,level,esp,limit):
 from .orbital_mesh import mesh,vertex_colors
 from matplotlib.colors import to_rgba
 from .surface_colors import COLORS
 folder=Path(folder);density=read_cube(folder/'Dt.cube');tri,normals=mesh(density,level)
 if not len(tri):raise ValueError('Изозначение вне диапазона плотности.')
 if esp:colors,_,_=vertex_colors(tri,read_cube(folder/'ESP.cube'),limit)
 else:colors=np.tile(to_rgba(COLORS['positive'],.72),(len(tri),3,1))
 colors[...,3]=.72
 return density.elements,density.xyz,tri,normals,colors

def surface_packet(file,level,signed,esp=None,limit=.05,alpha=.72,include_values=False):
 from .orbital_mesh import mesh,vertex_colors
 cube=read_cube(file);positive,pn=mesh(cube,level)
 negative,nn=mesh(cube,-level) if signed else (np.empty((0,3,3)),np.empty((0,3,3)))
 if not len(positive) and not len(negative):raise ValueError('Изозначение вне диапазона поля.')
 colors=None;values=None
 if esp is not None:
  overlay=read_cube(esp)
  if cube.elements!=overlay.elements or not np.allclose(cube.xyz,overlay.xyz,atol=2e-5):raise ValueError('Поле ESP относится к другой геометрии.')
  colors,values,_=vertex_colors(np.r_[positive,negative],overlay,limit);colors[...,3]=alpha
 packet=(cube.elements,cube.xyz,positive,negative,np.r_[pn,nn],colors)
 return packet+(values,) if include_values else packet
