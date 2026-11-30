"""Resample a stored periodic potential without quantum chemistry or Poisson solve."""
from dataclasses import dataclass
from pathlib import Path
import json
import numpy as np
from scipy.ndimage import map_coordinates,spline_filter
from .models import InputError,integer_value

MAX_MAP_POINTS=2_000_000

def map_axes(lattice,repeats_1,repeats_2,nx,ny):
    repeats_1=integer_value(repeats_1,'Повторы 1');repeats_2=integer_value(repeats_2,'Повторы 2')
    nx=integer_value(nx,'Число точек X');ny=integer_value(ny,'Число точек Y')
    if not 1<=repeats_1<=1_000_000 or not 1<=repeats_2<=1_000_000:
        raise InputError('Число повторов: 1…1000000.')
    if nx<2 or ny<2 or nx*ny>MAX_MAP_POINTS:raise InputError('Сетка: не менее 2 точек по каждой оси и не более 2000000 всего.')
    v1,v2=np.asarray(lattice,float)*np.array([repeats_1,repeats_2])[:,None]
    corners=np.array([[0,0],v1,v2,v1+v2])
    return np.linspace(corners[:,0].min(),corners[:,0].max(),nx),np.linspace(corners[:,1].min(),corners[:,1].max(),ny)

@dataclass
class PotentialMap:
    field: np.ndarray
    lattice: np.ndarray
    x: np.ndarray
    y: np.ndarray
    original: np.ndarray
    summary: dict
    approximate: bool=False

    def __post_init__(self):
        # Immutable input avoids stale interpolation coefficients after a view
        # update. These arrays are samples of a stored calculation, not editors.
        self.field=np.array(self.field,copy=True);self.field.flags.writeable=False
        self.lattice=np.array(self.lattice,copy=True);self.lattice.flags.writeable=False
        self._inverse_lattice=np.linalg.inv(self.lattice);self._coefficients=None

    @classmethod
    def load(cls,directory):
        directory=Path(directory)
        summary=json.loads((directory/'summary.json').read_text(encoding='utf8'))
        with np.load(directory/'potential.npz',allow_pickle=False) as data:
            x,y,v=data['x'].copy(),data['y'].copy(),data['potential_v'].copy()
            lattice=np.asarray(data['lattice_a'] if 'lattice_a' in data else summary['planar_lattice_a'],float)
            field=data['periodic_field_v'].copy() if 'periodic_field_v' in data else None
        if x.ndim!=1 or y.ndim!=1 or v.shape!=(len(y),len(x)) or len(x)<2 or len(y)<2 or not np.isfinite(x).all() or not np.isfinite(y).all() or not (np.diff(x)>0).all() or not (np.diff(y)>0).all():
            raise InputError('Повреждена сетка карты потенциала.')
        if lattice.shape!=(2,2) or not np.isfinite(lattice).all() or abs(np.linalg.det(lattice))<1e-9:
            raise InputError('Некорректные векторы периодичности карты.')
        approximate=field is None
        if approximate:
            # The old Cartesian rectangle covers the entire primitive parallelogram.
            # Recover a periodic interpolant from that rectangle, with explicit quality notice.
            size=min(max(len(x),len(y),64),512)
            uv=np.stack(np.meshgrid(np.arange(size)/size,np.arange(size)/size,indexing='ij'),axis=-1)
            points=uv@lattice
            coordinates=np.stack([(points[...,1]-y[0])/(y[-1]-y[0])*(len(y)-1),
                                  (points[...,0]-x[0])/(x[-1]-x[0])*(len(x)-1)])
            if np.any(coordinates[0]<-1e-6) or np.any(coordinates[0]>len(y)-1+1e-6) or np.any(coordinates[1]<-1e-6) or np.any(coordinates[1]>len(x)-1+1e-6):
                raise InputError('Старая карта не покрывает целую периодическую ячейку.')
            field=map_coordinates(v,coordinates,order=3,mode='nearest')
        if field.ndim!=2 or min(field.shape)<2 or not np.isfinite(field).all() or not np.isfinite(v).all():
            raise InputError('Карта содержит некорректные значения.')
        return cls(field,lattice,x,y,v,summary,approximate)

    def sample_points(self,points):
        points=np.asarray(points,float)
        if points.shape[-1]!=2 or not np.isfinite(points).all():raise InputError('Неверные координаты карты.')
        uv=points@self._inverse_lattice
        if self._coefficients is None:self._coefficients=spline_filter(self.field,order=3,mode='grid-wrap')
        coordinates=(np.mod(uv.reshape(-1,2),1)*np.array(self.field.shape)).T
        return map_coordinates(self._coefficients,coordinates,order=3,mode='grid-wrap',prefilter=False,output=self.field.dtype).reshape(points.shape[:-1])

    def sample(self,x,y):
        xx,yy=np.meshgrid(x,y)
        return self.sample_points(np.stack([xx,yy],axis=-1))

    def expanded(self,repeats_1,repeats_2,nx,ny):
        x,y=map_axes(self.lattice,repeats_1,repeats_2,nx,ny)
        return x,y,self.sample(x,y)

    def preserving_step(self,repeats_1,repeats_2):
        x,y=map_axes(self.lattice,repeats_1,repeats_2,2,2)
        return (max(2,int(round((x[-1]-x[0])/(self.x[1]-self.x[0])))+1),
                max(2,int(round((y[-1]-y[0])/(self.y[1]-self.y[0])))+1))

def draw_cell_grid(ax,lattice,repeats_1,repeats_2,**kwargs):
    v1,v2=np.asarray(lattice)
    # Draw no more than ~200 boundaries for very large viewing regions.
    for count,edge,other in ((repeats_1,v1,v2*repeats_2),(repeats_2,v2,v1*repeats_1)):
        indices=sorted(set([0,count]+list(range(0,count+1,max(1,int(np.ceil(count/100)))))))
        for i in indices:
            segment=np.array([edge*i,edge*i+other])
            ax.plot(segment[:,0],segment[:,1],**kwargs)
