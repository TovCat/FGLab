"""Streaming Gaussian Cube reader and blockwise marching tetrahedra."""
from dataclasses import dataclass
from pathlib import Path
import math
import numpy as np
from .models import BOHR,InputError

def scalar_values(stream,total):
    """Read arbitrary whitespace and Fortran exponents with bounded text memory."""
    import warnings
    from .geometry_memory import require_memory
    require_memory(4*1024**2,'Рабочий блок чтения CUBE')
    from .memory_budget import empty
    values=empty(total,dtype=float);offset=0;carry=''
    while True:
        block=stream.read(65536);text=carry+block;tokens=text.split();carry=''
        if block and text and not text[-1].isspace():
            carry=tokens.pop() if tokens else text
            if len(carry)>256:raise InputError('Повреждённое число Cube.')
        if tokens:
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter('error',DeprecationWarning)
                    chunk=np.fromstring(' '.join(tokens).replace('D','E').replace('d','e'),sep=' ')
            except (ValueError,DeprecationWarning) as error:raise InputError('Повреждённое поле Cube.') from error
            if len(chunk)!=len(tokens) or offset+len(chunk)>total or not np.isfinite(chunk).all():raise InputError('Повреждённое поле Cube.')
            values[offset:offset+len(chunk)]=chunk;offset+=len(chunk)
        if not block:break
    if offset!=total:raise InputError('Повреждённое поле Cube.')
    return values

@dataclass
class Cube:
    elements:list
    xyz:np.ndarray
    origin:np.ndarray
    axes:np.ndarray
    values:np.ndarray

def read_cube(file):
    file=Path(file)
    import gemmi
    with file.open(encoding='ascii') as stream:
        stream.readline();stream.readline();header=stream.readline().split()
        natoms=int(header[0]);origin=np.array(header[1:4],float)
        if len(header)>4 and int(header[4])!=1:raise InputError('Требуется одно скалярное поле Cube.')
        counts=[];axes=[]
        for _ in range(3):
            row=stream.readline().split();counts.append(int(row[0]));axes.append([float(v) for v in row[1:4]])
        if not all(v>0 for v in counts) and not all(v<0 for v in counts):raise InputError('Несовместимые единицы Cube.')
        scale=BOHR if counts[0]>0 else 1.;counts=tuple(abs(v) for v in counts)
        import math
        total=math.prod(int(v) for v in counts)
        if min(counts)<2:raise InputError('Cube: минимум 2 узла по оси.')
        axes=np.asarray(axes)*scale;origin*=scale
        if origin.shape!=(3,) or axes.shape!=(3,3) or not np.isfinite(origin).all() or not np.isfinite(axes).all() or abs(np.linalg.det(axes))<1e-12:raise InputError('Некорректная сетка Cube.')
        elements=[];xyz=[]
        for _ in range(abs(natoms)):
            row=stream.readline().split();number=int(row[0])
            if not 1<=number<=118:raise InputError('Неизвестный атом Cube.')
            elements.append(gemmi.Element(number).name);xyz.append([float(v) for v in row[2:5]])
        if natoms<0:
            orbitals=stream.readline().split()
            if not orbitals or int(orbitals[0])!=1 or len(orbitals)!=2:raise InputError('Многоорбитальные Cube не поддерживаются. Выберите одну орбиталь.')
        values=scalar_values(stream,total)
    xyz=np.asarray(xyz,float).reshape(-1,3)*scale
    if not np.isfinite(xyz).all():raise InputError('Некорректная геометрия Cube.')
    return Cube(elements,xyz,origin,axes,values.reshape(tuple(counts)))

def iter_isosurface(cube,level,max_grid=None,block_cells=32768):
    """Yield exact marching-tetrahedra triangles in bounded cell blocks.

    max_grid=None uses every supplied sample; block_cells bounds temporary
    work memory only, not the grid size or number of output triangles.
    """
    level=float(level)
    if not np.isfinite(level) or level==0:raise InputError('Изозначение должно быть конечным и ненулевым.')
    if max_grid is not None and max_grid<=0:raise ValueError('max_grid must be positive or None')
    stride=1 if max_grid is None else max(1,int(np.ceil((cube.values.size/max_grid)**(1/3))))
    values=cube.values[::stride,::stride,::stride];axes=cube.axes*stride
    corners=np.array([[0,0,0],[1,0,0],[1,1,0],[0,1,0],[0,0,1],[1,0,1],[1,1,1],[0,1,1]])
    dims=np.array(values.shape)-1
    if min(dims)<1:return
    total=math.prod(int(n) for n in dims)
    for start in range(0,total,block_cells):
        ids=np.arange(start,min(start+block_cells,total),dtype=np.int64)
        base=np.column_stack(np.unravel_index(ids,tuple(dims)))
        cell_values=np.stack([values[tuple((base+c).T)] for c in corners],axis=1)
        keep=(cell_values.min(axis=1)<=level)&(cell_values.max(axis=1)>=level)
        base=base[keep];cell_values=cell_values[keep]
        tetrahedra=((0,5,1,6),(0,1,2,6),(0,2,3,6),(0,3,7,6),(0,7,4,6),(0,4,5,6));edges=np.array([(0,1),(0,2),(0,3),(1,2),(1,3),(2,3)])
        output=[]
        for tetra in tetrahedra:
            v=cell_values[:,tetra];points=cube.origin+(base[:,None,:]+corners[list(tetra)][None,:,:])@axes
            inside=v>=level;cross=inside[:,edges[:,0]]!=inside[:,edges[:,1]];count=cross.sum(axis=1)
            for n in (3,4):
                take=np.where(count==n)[0]
                if not len(take):continue
                a=v[take][:,edges[:,0]];b=v[take][:,edges[:,1]];mask=cross[take]
                ratio=np.divide(level-a,b-a,out=np.zeros_like(a),where=abs(b-a)>1e-30)
                p=points[take];intersections=p[:,edges[:,0]]+ratio[:,:,None]*(p[:,edges[:,1]]-p[:,edges[:,0]])
                polygon=intersections[mask].reshape(-1,n,3)
                if n==4:
                    center=polygon.mean(axis=1);x=polygon[:,0]-center;x/=np.maximum(np.linalg.norm(x,axis=1)[:,None],1e-30)
                    normal=np.cross(polygon[:,1]-polygon[:,0],polygon[:,2]-polygon[:,0]);normal/=np.maximum(np.linalg.norm(normal,axis=1)[:,None],1e-30);y=np.cross(normal,x)
                    rel=polygon-center[:,None,:];angle=np.arctan2(np.einsum('nji,ni->nj',rel,y),np.einsum('nji,ni->nj',rel,x));order=np.argsort(angle,axis=1)
                    polygon=np.take_along_axis(polygon,order[:,:,None],axis=1);output.extend([polygon[:,[0,1,2]],polygon[:,[0,2,3]]])
                else:output.append(polygon)
        for triangles in output:
            if len(triangles):yield triangles


def isosurface(cube,level,max_grid=None,max_triangles=None):
    """Full supplied grid by default; working allocations follow available RAM."""
    from .geometry_memory import require_memory
    blocks=[];count=0
    for triangles in iter_isosurface(cube,level,max_grid):
        count+=len(triangles)
        if max_triangles is not None and count>max_triangles:
            raise InputError('Слишком сложная изоповерхность. Увеличьте изозначение или шаг Cube.')
        require_memory(triangles.nbytes,'Треугольники изоповерхности')
        from .memory_budget import copy_array,empty
        blocks.append(copy_array(triangles,disk=True) if count*72>=16*1024**2 else triangles)
    if not blocks:return np.empty((0,3,3))
    result=empty((count,3,3));start=0
    for part in blocks:result[start:start+len(part)]=part;start+=len(part)
    return result

def surface_colors(triangles,cube,limit=None):
    """Sample ESP at density-mesh centroids using trilinear interpolation."""
    from scipy.ndimage import map_coordinates
    from matplotlib import colormaps,colors
    centers=np.asarray(triangles).mean(axis=1)
    coordinates=(centers-cube.origin)@np.linalg.inv(cube.axes)
    if np.any(coordinates<-.001) or np.any(coordinates>np.array(cube.values.shape)-1+.001):raise InputError('Сетка ESP не покрывает поверхность плотности.')
    values=map_coordinates(cube.values,coordinates.T,order=1,mode='nearest')
    limit=float(limit) if limit is not None else max(float(np.max(abs(values))),1e-6)
    if not np.isfinite(limit) or limit<=0:raise InputError('Предел шкалы ESP должен быть положительным.')
    return colormaps['coolwarm_r'](colors.Normalize(-limit,limit)(values)),values,limit
