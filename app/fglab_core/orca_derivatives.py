"""Analytic real-Gaussian MO derivatives in bohr, using validated ORCA AOs."""
import numpy as np
from .models import BOHR


def polynomial(d,terms,orders):
    out=np.zeros(len(d))
    for powers,c in terms:
        q=np.array(powers)-orders
        if np.any(q<0):continue
        coefficient=c
        for power,n in zip(powers,orders):
            for k in range(n):coefficient*=power-k
        out+=coefficient*np.prod(d**q,axis=1)
    return out


def orbitals(wave,points_a,order=2):
    points=np.asarray(points_a,float)/BOHR;n=len(points);m=wave.coeff.shape[1]
    values=np.zeros((n,m));grad=np.zeros((n,m,3));hess=np.zeros((n,m,3,3)) if order==2 else None
    for start,(center,l,exponents,radial) in wave.shells:
        d=points-center;r2=np.einsum('pi,pi->p',d,d);exp=np.exp(-r2[:,None]*exponents)
        r=exp@radial;r1=exp@(radial*exponents);rg=-2*d*r1[:,None]
        if order==2:
            r2=exp@(radial*exponents**2);rh=4*d[:,:,None]*d[:,None,:]*r2[:,None,None]-2*np.eye(3)*r1[:,None,None]
        count=2*l+1;coeff=wave.coeff[start:start+count]
        ao=np.empty((n,count));ag=np.empty((n,count,3));ah=np.empty((n,count,3,3)) if order==2 else None
        for k in range(count):
            terms=wave.basis[start+k][1];p=polynomial(d,terms,np.zeros(3,int));pg=np.stack([polynomial(d,terms,np.eye(3,dtype=int)[i]) for i in range(3)],axis=1)
            ao[:,k]=p*r;ag[:,k]=pg*r[:,None]+p[:,None]*rg
            if order==2:
                for i in range(3):
                    for j in range(i,3):
                        ph=polynomial(d,terms,np.eye(3,dtype=int)[i]+np.eye(3,dtype=int)[j]);ah[:,k,i,j]=ah[:,k,j,i]=ph*r+pg[:,i]*rg[:,j]+pg[:,j]*rg[:,i]+p*rh[:,i,j]
        values+=ao@coeff
        for i in range(3):
            grad[:,:,i]+=ag[:,:,i]@coeff
            if order==2:
                for j in range(3):hess[:,:,i,j]+=ah[:,:,i,j]@coeff
    return (values,grad,hess) if order==2 else (values,grad)
