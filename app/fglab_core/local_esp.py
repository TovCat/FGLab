"""Molecular SCF ESP from Gaussian AO density: analytic Coulomb integrals.

No periodic Poisson box, fitted charges, RI density or quantum-engine call.
Units inside the integrals are bohr; output is Eh/e. Hermite Gaussian
coefficients include the full Gaussian-product factor in all three axes.
"""
from functools import lru_cache
import math
import numpy as np
from scipy.special import hyp1f1
from .models import BOHR,InputError

@lru_cache(maxsize=8192)
def hermite(i,j,t,Q,a,b):
    p=a+b;q=a*b/p
    if t<0 or t>i+j:return 0.
    if i==j==t==0:return math.exp(-q*Q*Q)
    if j==0:return hermite(i-1,j,t-1,Q,a,b)/(2*p)-q*Q/a*hermite(i-1,j,t,Q,a,b)+(t+1)*hermite(i-1,j,t+1,Q,a,b)
    return hermite(i,j-1,t-1,Q,a,b)/(2*p)+q*Q/b*hermite(i,j-1,t,Q,a,b)+(t+1)*hermite(i,j-1,t+1,Q,a,b)

def boys(n,T):return hyp1f1(n+.5,n+1.5,-T)/(2*n+1)

def coulomb(p,P,points,terms):
    d=P-points;T=p*np.einsum('ij,ij->i',d,d);memo={}
    def r(t,u,v,n):
        key=(t,u,v,n)
        if key in memo:return memo[key]
        if t:out=d[:,0]*r(t-1,u,v,n+1)+(t-1)*r(t-2,u,v,n+1) if t>1 else d[:,0]*r(0,u,v,n+1)
        elif u:out=d[:,1]*r(t,u-1,v,n+1)+(u-1)*r(t,u-2,v,n+1) if u>1 else d[:,1]*r(t,0,v,n+1)
        elif v:out=d[:,2]*r(t,u,v-1,n+1)+(v-1)*r(t,u,v-2,n+1) if v>1 else d[:,2]*r(t,u,0,n+1)
        else:out=(-2*p)**n*boys(n,T)
        memo[key]=out;return out
    out=np.zeros(len(points))
    for (t,u,v),c in terms:out+=c*r(t,u,v,0)
    return out*(2*np.pi/p)

class ElectrostaticPotential:
    def __init__(self,wave,result,log=lambda _:None):
        import gemmi
        self.xyz=wave.xyz/BOHR;self.z=np.array([gemmi.Element(e).atomic_number for e in result['elements']],float)
        expected=self.z.sum()-float(result.get('charge',0));actual=wave.occ.sum()
        if abs(actual-expected)>1e-5:raise InputError('ESP: сохранённая MO-плотность не содержит все электроны (ECP / неполные MO). Нужны эффективные заряды ядер; полный Z здесь использовать нельзя.')
        # Shell blocks avoid allocating the full AO density matrix. Only occupied
        # coefficients and one small angular block are resident.
        self.distributions=[]
        for ia,(sa,ea) in enumerate(wave.shells):
            A,la,aa,ca=ea;na=2*la+1
            for sb,eb in wave.shells[:ia+1]:
                B,lb,bb,cb=eb;nb=2*lb+1;block=(wave.coeff[sa:sa+na]*wave.occ)@wave.coeff[sb:sb+nb].T
                if sa!=sb:block*=2
                poly={}
                for i in range(na):
                    for j in range(nb):
                        weight=block[i,j]
                        if weight==0:continue
                        for pa,x in wave.basis[sa+i][1]:
                            for pb,y in wave.basis[sb+j][1]:poly[(pa,pb)]=poly.get((pa,pb),0.)+weight*x*y
                if not poly:continue
                for ai,a in enumerate(aa):
                    for bi,b in enumerate(bb):
                        p=float(a+b);P=(a*A+b*B)/p;terms={};scale=ca[ai]*cb[bi]
                        for (pa,pb),weight in poly.items():
                            axes=[[(t,hermite(pa[k],pb[k],t,float(A[k]-B[k]),float(a),float(b))) for t in range(pa[k]+pb[k]+1)] for k in range(3)]
                            for t,x in axes[0]:
                                for u,y in axes[1]:
                                    for v,z in axes[2]:terms[(t,u,v)]=terms.get((t,u,v),0.)+scale*weight*x*y*z
                        nonzero=tuple((k,v) for k,v in terms.items() if v!=0)
                        if nonzero:self.distributions.append((p,P,nonzero))
            if ia%16==0:log(f'ESP: Gaussian shell blocks {ia+1}/{len(wave.shells)}')
        hermite.cache_clear()
    def values(self,points_a):
        points=np.asarray(points_a,float)/BOHR;out=np.zeros(len(points))
        for z,R in zip(self.z,self.xyz):
            distance=np.linalg.norm(points-R,axis=1)
            # A point nucleus is singular at its exact position. The finite CUBE
            # sentinel affects only r < 1e-10 bohr, never a molecular surface.
            out+=z/np.maximum(distance,1e-10)
        for p,P,terms in self.distributions:out-=coulomb(p,P,points,terms)
        return out
