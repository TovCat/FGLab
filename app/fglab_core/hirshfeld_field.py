"""Read-only, shared radial reference tables for parallel point blocks."""
import numpy as np
from scipy.spatial.distance import cdist
from .models import BOHR

class RadialTable:
    """Same piecewise-linear log density; O(1) interval lookup on log grids.

    Thakkar and HF tables use geometric radii (optionally preceded by zero).
    Irregular reference tables retain NumPy interpolation. There is no density
    cutoff, resampling, or change of the radial model.
    """
    def __init__(self,radius,rho):
        self.radius=np.asarray(radius);self.values=np.log(rho);r=self.radius
        self.offset=1 if r[0]==0 else 0;positive=r[self.offset:]
        self.regular=len(positive)>=32 and positive[0]>0 and np.allclose(positive,np.geomspace(positive[0],positive[-1],len(positive)),rtol=5e-13,atol=0)
        if self.regular:
            self.logfirst=np.log(positive[0]);self.logstep=(np.log(positive[-1])-self.logfirst)/(len(positive)-1)
            self.slopes=np.diff(self.values)/np.diff(r)
    def __call__(self,distance):
        r=self.radius;y=self.values
        if not self.regular:return np.interp(distance,r,y,left=y[0],right=-745)
        index=np.floor(np.clip((np.log(np.maximum(distance,r[self.offset]))-self.logfirst)/self.logstep+self.offset,0,len(r)-2)).astype(np.int64)
        # Correct round-off exactly at tabulated radii, keeping the same segment.
        index-=distance<r[index];np.maximum(index,0,out=index)
        index+=distance>r[index+1];np.minimum(index,len(r)-2,out=index)
        value=y[index]+(distance-r[index])*self.slopes[index]
        value[distance<r[0]]=y[0];value[distance>r[-1]]=-745
        return value


class Promolecule:
    def __init__(self,elements,xyz,references):
        xyz=np.asarray(xyz);elements=np.asarray(elements);self.groups=[]
        for element in sorted(set(elements)):
            radius,rho=references[element]
            self.groups.append((xyz[elements==element].copy(),RadialTable(radius,rho)))
    def __call__(self,points):
        points=np.asarray(points);result=np.zeros(len(points))
        for centers,table in self.groups:
            for start in range(0,len(points),2048):
                block=points[start:start+2048];value=np.zeros(len(block))
                for j in range(0,len(centers),128):
                    distance=cdist(block,centers[j:j+128])/BOHR
                    value+=np.exp(table(distance)).sum(axis=1)
                result[start:start+len(block)]+=value
        return result


def workers_for_grid(cores,memory_gb,count,block_points):
    from .compute_blocks import worker_count
    return worker_count(cores,block_points*96+32*1024**2,jobs=(count+block_points-1)//block_points,memory_gb=memory_gb,reserve_bytes=0)
