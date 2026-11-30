"""Independent Becke quadrature for periodic electrostatic postprocessing."""
import numpy as np
from .models import BOHR,InputError
from .memory_budget import empty

def partition(points,centers,owner):
    from scipy.spatial.distance import cdist
    distances=cdist(points,centers);r=cdist(centers,centers);n=len(centers);weights=np.ones((len(points),n))
    for a in range(n):
        for b in range(a):
            if r[a,b]<1e-8:raise InputError('Совпавшие ядра в квадратуре.')
            mu=np.clip((distances[:,a]-distances[:,b])/r[a,b],-1,1)
            for _ in range(3):mu=1.5*mu-.5*mu**3
            weights[:,a]*=.5*(1-mu);weights[:,b]*=.5*(1+mu)
    total=weights.sum(axis=1)
    return np.divide(weights[:,owner],total,out=np.zeros_like(total),where=total>1e-300)

def integrate(density,grid='fine',log=print):
    centers=density.xyz
    for refinement in range(3):
        nr=(80 if grid=='fine' else 110)+40*refinement;nt=(18 if grid=='fine' else 26)+8*refinement;np_=2*nt
        roots,rw=np.polynomial.legendre.leggauss(nr);t=(roots+1)/2;radius=t/(1-t);radial=rw/2*radius**2/(1-t)**2
        z,zw=np.polynomial.legendre.leggauss(nt);phi=np.arange(np_)*2*np.pi/np_;directions=np.stack(np.broadcast_arrays(np.sqrt(1-z*z)[:,None]*np.cos(phi),np.sqrt(1-z*z)[:,None]*np.sin(phi),z[:,None]+np.zeros(np_)),axis=-1).reshape(-1,3);angular=np.repeat(zw,np_)*2*np.pi/np_
        size=len(centers)*nr*len(directions);points=empty((size,3));weights=empty(size);offset=0;block=density.block_size()
        for atom,center in enumerate(centers):
            for radius_,rw_ in zip(radius,radial):
                local=center+radius_*directions
                for start in range(0,len(local),block):
                    p=local[start:start+block];n=len(p);rho=density.evaluate(p*BOHR);w=rho*partition(p,centers,atom)*rw_*angular[start:start+n]
                    points[offset:offset+n]=p*BOHR;weights[offset:offset+n]=w;offset+=n
        raw=float(weights.sum());ne=density.electrons
        if abs(raw-ne)/max(ne,1)<5e-4:
            weights*=ne/raw
            return points,weights,{'algorithm':'Becke3 Gauss-Legendre radial/polar, uniform azimuth','radial_points':nr,'polar_points':nt,'azimuth_points':np_,'raw_integral_e':raw,'expected_e':ne,'relative_normalization':ne/raw-1,'points':size,'density':'native ORCA WFX analytic primitives'}
        log(f'Проверка квадратуры WFX: {raw:.8f}/{ne:g}; сгущение сетки.')
        del points,weights
    raise InputError('Квадратура плотности не прошла проверку числа электронов; интеграл не будет подменён точечными зарядами.')
