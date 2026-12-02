"""Orthographic picking and barycentric interpolation of sampled surface data."""
import numpy as np


class MeshProbe:
    def __init__(self,triangles,values,units='',unit_ids=None,cancel=None):
        self.triangles=np.asarray(triangles);self.values=np.asarray(values)
        n=len(self.triangles)
        if self.triangles.shape!=(n,3,3) or self.values.shape not in ((n,3),(n,)):
            raise ValueError('Значения не совпадают с сеткой поверхности.')
        self.units=units
        self.unit_ids=None if unit_ids is None else np.asarray(unit_ids)
        if self.unit_ids is not None and self.unit_ids.shape!=(n,):raise ValueError('Единицы не совпадают с сеткой поверхности.')
        from .geometry_memory import require_memory
        require_memory(n*128,'Выбор точки на поверхности')
        self.order=np.arange(n,dtype=np.intp);self.nodes=[]
        if n:
            lo=self.triangles.min(axis=1);hi=self.triangles.max(axis=1);mid=(lo+hi)*.5
            def build(a,b):
                if cancel is not None and cancel.is_set():raise InterruptedError('Подготовка выбора точки отменена.')
                ids=self.order[a:b]
                lower=lo[ids].min(axis=0);upper=hi[ids].max(axis=0)
                node=len(self.nodes);self.nodes.append(None)
                if b-a<=64:
                    self.nodes[node]=(lower,upper,a,b,None);return node
                axis=int(np.argmax(upper-lower));half=(b-a)//2
                self.order[a:b]=ids[np.argpartition(mid[ids,axis],half)]
                left=build(a,a+half);right=build(a+half,b)
                self.nodes[node]=(lower,upper,left,right,True);return node
            build(0,n)

    def at(self,camera,point,size):
        if not self.nodes or min(size)<=0:return None
        x,y=point;w,h=size
        r=camera.rotation();scale=2*camera.half_height/h
        # The ray spans the whole scene. The largest camera-z wins.
        origin=camera.center+((x-w*.5)*r[0]+(h*.5-y)*r[1])*scale
        toward=r[2];parallel=np.abs(toward)<1e-12
        inv=np.divide(1.,toward,out=np.zeros(3),where=~parallel)
        def entry(node):
            lo,hi,*_=self.nodes[node]
            if np.any(parallel&((origin<lo-1e-10)|(origin>hi+1e-10))):return None
            a=(lo-origin)*inv;b=(hi-origin)*inv
            near=np.where(parallel,-np.inf,np.minimum(a,b)).max()
            front=np.where(parallel,np.inf,np.maximum(a,b)).min()
            return front if near<=front+1e-10 else None
        front=entry(0)
        if front is None:return None
        stack=[(front,0)];best=-np.inf;hit=None
        while stack:
            high,node=stack.pop()
            if high<best-1e-10:continue
            _,_,a,b,branch=self.nodes[node]
            if branch:
                children=[(p,i) for i in (a,b) if (p:=entry(i)) is not None and p>=best-1e-10]
                stack.extend(sorted(children));continue
            ids=self.order[a:b];triangle=self.triangles[ids]
            # Solve in the camera's image plane; true 3D depth follows from
            # the same barycentric weights even for steep or oblique faces.
            u=(triangle[:,1]-triangle[:,0])@r[:2].T
            v=(triangle[:,2]-triangle[:,0])@r[:2].T
            delta=(origin-triangle[:,0])@r[:2].T
            det=u[:,0]*v[:,1]-u[:,1]*v[:,0]
            good=np.abs(det)>1e-16
            b0=np.divide(delta[:,0]*v[:,1]-delta[:,1]*v[:,0],det,out=np.zeros(len(ids)),where=good)
            b1=np.divide(u[:,0]*delta[:,1]-u[:,1]*delta[:,0],det,out=np.zeros(len(ids)),where=good)
            idx=np.flatnonzero(good&(b0>=-1e-8)&(b1>=-1e-8)&(b0+b1<=1.+1e-8))
            if not len(idx):continue
            weights=np.column_stack((1-b0[idx]-b1[idx],b0[idx],b1[idx]))
            depth=np.einsum('ij,ij->i',weights,(triangle[idx]-origin)@toward)
            local=int(np.argmax(depth))
            if depth[local]>best:
                best=float(depth[local]);hit=(int(ids[idx[local]]),weights[local])
        if hit is None:return None
        index,weights=hit
        value=float(self.values[index]@weights if self.values.ndim==2 else self.values[index])
        unit=self.units if self.unit_ids is None else self.units[int(self.unit_ids[index])]
        return (value,unit) if np.isfinite(value) else None
