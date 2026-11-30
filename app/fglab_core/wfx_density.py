"""Analytic postprocessing of ORCA WFX, independent of quantum engines.

WFX coefficients multiply *unnormalized* Cartesian primitives. The exporter
has already expanded spherical shells and included primitive normalization.
All internal coordinates and derivatives here use bohr. No SCF is performed.
"""
from pathlib import Path
import re,math
import numpy as np
from .models import InputError,BOHR

POWERS=[(0,0,0),(1,0,0),(0,1,0),(0,0,1),(2,0,0),(0,2,0),(0,0,2),(1,1,0),(1,0,1),(0,1,1),
        (3,0,0),(0,3,0),(0,0,3),(2,1,0),(2,0,1),(0,2,1),(1,2,0),(1,0,2),(0,1,2),(1,1,1),
        (4,0,0),(0,4,0),(0,0,4),(3,1,0),(3,0,1),(1,3,0),(0,3,1),(1,0,3),(0,1,3),(2,2,0),(2,0,2),(0,2,2),(2,1,1),(1,2,1),(1,1,2)]

def section(text,name):
    m=re.search(r'<\s*'+re.escape(name)+r'\s*>(.*?)<\s*/\s*'+re.escape(name)+r'\s*>',text,re.S|re.I)
    if not m:raise InputError('WFX: отсутствует '+name)
    return m[1]

class Density:
    def __init__(self,path):
        text=Path(path).read_text(encoding='utf8');convert=lambda key,dtype=float:np.array(section(text,key).replace('D','E').split(),dtype=dtype)
        core=re.search(r'<Number of Core Electrons>\s*(\d+)',text,re.I)
        if (core and int(core[1])>0) or re.search(r'<Additional Electron Density Function',text,re.I):raise InputError('WFX с ECP/EDF требует восстановления core density и не допускается для all-electron анализа.')
        self.xyz=convert('Nuclear Cartesian Coordinates').reshape(-1,3);self.z=convert('Atomic Numbers',int);self.nuclear=convert('Nuclear Charges')
        if not np.allclose(self.z,self.nuclear,atol=1e-8):raise InputError('Для анализа плотности требуется all-electron WFX.')
        self.centers=convert('Primitive Centers',int)-1;types=convert('Primitive Types',int);self.exponents=convert('Primitive Exponents');self.occ=convert('Molecular Orbital Occupation Numbers');self.eps=convert('Molecular Orbital Energies')
        powers=list(POWERS);angular=5
        while len(powers)<max(types):
            powers.extend((x,y,angular-x-y) for x in range(angular+1) for y in range(angular-x+1));angular+=1
        if np.any(types<1):raise InputError('WFX: индексы примитивов начинаются с 1.')
        self.powers=np.array([powers[t-1] for t in types]);n=len(types);m=len(self.occ)
        coefficients=section(text,'Molecular Orbital Primitive Coefficients')
        coefficients=re.sub(r'<MO Number>.*?</MO Number>',' ',coefficients,flags=re.S|re.I)
        self.coeff=np.fromstring(coefficients.replace('D','E'),sep=' ').reshape(m,n).T.copy()
        if any(len(a)!=n for a in (self.centers,self.exponents)) or len(self.eps)!=m or np.any(self.exponents<=0) or np.any(self.occ<0) or np.any(self.centers<0) or np.any(self.centers>=len(self.xyz)):raise InputError('Несогласованные размерности WFX.')
        if not all(np.isfinite(a).all() for a in (self.xyz,self.coeff,self.exponents,self.occ,self.eps)):raise InputError('Неконечные числа WFX.')
        self.electrons=float(self.occ.sum())
        self.assert_normalization()

    def assert_normalization(self):
        # Exact primitive overlaps validate normalization, type order and WFX
        # coefficient convention before any expensive spatial evaluation.
        norms=np.zeros(len(self.occ));count=len(self.centers)
        for start in range(0,count,64):
            stop=min(start+64,count);s=self.overlap_block(start,stop)
            norms+=np.sum(self.coeff[start:stop]*(s@self.coeff),axis=0)
        if not np.allclose(norms,1.,atol=2e-5):raise InputError('WFX: нормы орбиталей не равны 1. Нельзя надёжно вычислить плотность (ошибка экспорта/порядка примитивов).')

    def overlap_block(self,start,stop):
        a=self.exponents[start:stop,None];b=self.exponents[None,:];p=a+b
        A=self.xyz[self.centers[start:stop],None,:];B=self.xyz[self.centers][None,:,:];P=(a[:,:,None]*A+b[:,:,None]*B)/p[:,:,None]
        result=np.exp(-a*b/p*np.sum((A-B)**2,axis=2))
        for axis in range(3):
            acc=np.zeros_like(p)
            for i in range(int(self.powers[:,axis].max())+1):
                for j in range(int(self.powers[:,axis].max())+1):
                    la=self.powers[start:stop,axis,None];lb=self.powers[None,:,axis];k=i+j
                    if k%2:continue
                    ca=np.array([math.comb(int(l),i) if l>=i else 0 for l in la.ravel()])[:,None];cb=np.array([math.comb(int(l),j) if l>=j else 0 for l in lb.ravel()])[None,:]
                    moment=math.prod(range(1,k,2))*np.sqrt(np.pi)/(2**(k//2)*p**((k+1)/2))
                    acc+=ca*cb*(P[:,:,axis]-A[:,:,axis])**np.maximum(la-i,0)*(P[:,:,axis]-B[:,:,axis])**np.maximum(lb-j,0)*moment
            result*=acc
        return result

    def orbitals(self,points_a,derivative=0):
        p=np.asarray(points_a,float)/BOHR;d=p[:,None,:]-self.xyz[self.centers][None,:,:];a=self.exponents[None,:]
        factors=[]
        for axis in range(3):
            x=d[:,:,axis];l=self.powers[None,:,axis];g=np.exp(-a*x*x)
            base=x**l*g;first=(l*x**np.maximum(l-1,0)-2*a*x**(l+1))*g
            second=(l*(l-1)*x**np.maximum(l-2,0)-2*a*(2*l+1)*x**l+4*a*a*x**(l+2))*g
            factors.append((base,first,second))
        def component(orders):return (factors[0][orders[0]]*factors[1][orders[1]]*factors[2][orders[2]])@self.coeff
        values=component((0,0,0))
        if not derivative:return values
        grad=np.stack([component(tuple(int(j==i) for j in range(3))) for i in range(3)],axis=2)
        if derivative==1:return values,grad
        hess=np.empty((*values.shape,3,3))
        for i in range(3):
            for j in range(i,3):hess[:,:,i,j]=hess[:,:,j,i]=component(tuple(int(k==i)+int(k==j) for k in range(3)))
        return values,grad,hess

    def evaluate(self,points_a,derivative=0):
        occupied=self.occ
        if not derivative:
            mo=self.orbitals(points_a);return (mo*mo)@occupied
        mo,g,h=self.orbitals(points_a,2);rho=(mo*mo)@occupied;grad=2*np.einsum('pm,pmi,m->pi',mo,g,occupied);hess=2*(np.einsum('pmi,pmj,m->pij',g,g,occupied)+np.einsum('pm,pmij,m->pij',mo,h,occupied))
        return rho,grad,hess

    def block_size(self,derivative=0):
        # Bound intermediates by available RAM; no point-count ceiling.
        from .memory_budget import system_available
        available=system_available() or 512*1024**2
        per_point=8*(len(self.centers)*16+len(self.occ)*(20 if derivative else 4))
        return max(1,min(2048,int(available*.08/per_point)))

def fields(wfx,origin,axes,shape,log=print):
    from .nci_fields import points,rdg
    from .memory_budget import full
    density=Density(wfx);result={k:full(shape,False if k=='valid' else np.nan,bool if k=='valid' else np.float64) for k in ('rho','rdg','signed','valid')};flat={k:v.reshape(-1) for k,v in result.items()};total=math.prod(shape);block=density.block_size(2)
    for start in range(0,total,block):
        stop=min(start+block,total);r,g,h=density.evaluate(points(origin,axes,shape,start,stop),2);s,q,valid=rdg(r,g,h)
        for key,arr in [('rho',r),('rdg',s),('signed',q),('valid',valid)]:flat[key][start:stop]=arr
    return result
