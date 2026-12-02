"""Display copies of calculated docking samples; never change boundary physics."""
import numpy as np
from .models import InputError,integer_value
from .geometry_memory import require_memory

class InteractionField:
    def __init__(self,summary,data):
        self.summary=summary;self.data=data;self.points=np.asarray(data['points'],float)
        s=summary['settings'];self.nx=int(s['nx']) if s.get('mode')=='scan' else 1;self.ny=int(s['ny']) if s.get('mode')=='scan' else 1
        self.lattice=np.asarray(data.get('lattice_a',summary.get('lattice_a')),float)
        if self.points.shape!=(self.nx*self.ny,4) or not np.isfinite(self.points).all():raise InputError('Повреждены координаты скана докинга.')
        if self.lattice.shape!=(2,2) or not np.isfinite(self.lattice).all() or abs(np.linalg.det(self.lattice))<1e-10:raise InputError('Нет корректной ячейки карты докинга.')
        self.periodic=bool(s.get('periodic',False));self._geometry=None;self._geometry_key=None
    def geometry(self,m=1,n=1):
        m=integer_value(m,'Копии t₁');n=integer_value(n,'Копии t₂')
        if m<1 or n<1:raise InputError('Число копий должно быть положительным.')
        count=self.nx*self.ny*m*n
        require_memory(count*240,'Копии карты докинга')
        if self._geometry_key==(m,n):return self._geometry
        ny,nx=self.ny,self.nx
        if self.periodic and nx>1 and ny>1:
            u,v=np.meshgrid(np.arange(nx*m+1)/nx,np.arange(ny*n+1)/ny);xy=np.stack([u,v],axis=-1)@self.lattice
            source=np.tile(np.arange(nx*ny).reshape(ny,nx),(n,m));source=np.pad(source,((0,1),(0,1)),mode='wrap')
            h,w=source.shape;ids=np.arange(h*w).reshape(h,w);faces=self._faces(ids);xy=xy.reshape(-1,2);source=source.ravel()
        else:
            # Finite calculations keep each tile disconnected: copying a map
            # must not turn a finite substrate into a periodic energy model.
            shifts=np.array([i*self.lattice[0]+j*self.lattice[1] for i in range(m) for j in range(n)])
            xy=(self.points[None,:,2:4]+shifts[:,None,:]).reshape(-1,2);source=np.tile(np.arange(nx*ny),m*n)
            base=self._faces(np.arange(nx*ny).reshape(ny,nx));faces=(base[None,:,:]+np.arange(m*n)[:,None,None]*(nx*ny)).reshape(-1,3)
        self._geometry=(xy,faces,source);self._geometry_key=(m,n);return self._geometry
    @staticmethod
    def _faces(ids):
        return np.concatenate([np.stack([ids[:-1,:-1],ids[:-1,1:],ids[1:,1:]],axis=-1).reshape(-1,3),np.stack([ids[:-1,:-1],ids[1:,1:],ids[1:,:-1]],axis=-1).reshape(-1,3)])
    def mesh(self,values,m=1,n=1,height=2.,gain=0.,alpha=.65,*,cmap=None,with_samples=False):
        from matplotlib import colormaps,colors
        xy,faces,source=self.geometry(m,n);require_memory(len(faces)*320+len(xy)*96,'3D-карта докинга');values=np.asarray(values,float);samples=values[source]
        vertices=np.column_stack([xy,float(height)+float(gain)*samples]);faces=faces[np.isfinite(samples[faces]).all(axis=1)]
        if not len(faces):
            result=(np.empty((0,3,3)),np.empty((0,3,4)),np.empty((0,3,3)))
            return (*result, np.empty((0,3))) if with_samples else result
        valid=values[np.isfinite(values)];lo,hi=float(valid.min()),float(valid.max())
        if lo==hi:lo-=1e-9;hi+=1e-9
        rgba=(colormaps['coolwarm'] if cmap is None else cmap)(colors.Normalize(lo,hi)(samples));rgba[:,3]=float(alpha)
        cross=np.cross(vertices[faces[:,1]]-vertices[faces[:,0]],vertices[faces[:,2]]-vertices[faces[:,0]])
        # The scene uses the surface-local frame with a right-handed xyz triad.
        if np.linalg.det(self.lattice)<0:faces=faces[:,[0,2,1]];cross=-cross
        normals=np.zeros_like(vertices)
        for i in range(3):np.add.at(normals,faces[:,i],cross)
        normals/=np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-30)
        result=vertices[faces],rgba[faces],normals[faces]
        return (*result,samples[faces]) if with_samples else result

def cell_segments(lattice,m,n,height=0.):
    lines=[];lattice=np.asarray(lattice)
    for count,edge,other in ((m,lattice[0],lattice[1]*n),(n,lattice[1],lattice[0]*m)):
        for i in sorted(set([0,count]+list(range(0,count+1,max(1,int(np.ceil(count/100))))))):lines.append(np.column_stack([np.array([edge*i,edge*i+other]),np.full(2,height)]))
    return np.asarray(lines,float).reshape(-1,2,3)
