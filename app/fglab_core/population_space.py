"""Streaming molecular quadrature for fuzzy populations and mean-field DI.

Atomic overlap matrices use occupied orbitals only. No normalization of the
electron count or substitution of Mayer indices for real-space DI is made.
"""
import numpy as np
from .models import BOHR,InputError

def radii(elements):
    import gemmi
    # Multiwfn modified CSD: main group radii in each row replaced by group 14.
    result=[]
    for e in elements:
        z=gemmi.Element(e).atomic_number
        if 3<=z<=10:e='C'
        elif 11<=z<=18:e='Si'
        elif 19<=z<=20 or 31<=z<=36:e='Ge'
        elif 37<=z<=38 or 49<=z<=54:e='Sn'
        elif 55<=z<=56 or 81<=z<=86:e='Pb'
        result.append(.76 if e=='C' else gemmi.Element(e).covalent_r)
    return np.array(result)

def weights(points,centers,rs=None):
    from scipy.spatial.distance import cdist
    distance=cdist(points,centers);separation=cdist(centers,centers);out=np.ones((len(points),len(centers)))
    for a in range(len(centers)):
        for b in range(a):
            if separation[a,b]<1e-8:raise InputError('Совпадающие ядра в атомном разбиении.')
            mu=np.clip((distance[:,a]-distance[:,b])/separation[a,b],-1,1)
            if rs is not None:
                u=(rs[a]-rs[b])/(rs[a]+rs[b]);correction=np.clip(u/(u*u-1),-.5,.5);mu+=correction*(1-mu*mu)
            for _ in range(3):mu=1.5*mu-.5*mu**3
            out[:,a]*=.5*(1-mu);out[:,b]*=.5*(1+mu)
    norm=out.sum(1)
    return np.divide(out,norm[:,None],out=np.zeros_like(out),where=norm[:,None]>1e-290)

def hirshfeld_weights(points_bohr,elements,centers):
    from .atomic_reference import reference
    d=np.linalg.norm(points_bohr[:,None,:]-centers[None,:,:],axis=2);log=np.empty(d.shape)
    for i,e in enumerate(elements):
        r,rho=reference(e);log[:,i]=np.interp(d[:,i],r,np.log(rho))
    log-=log.max(1)[:,None];out=np.exp(log);return out/out.sum(1)[:,None]

def integrate(matrices,partition,settings,log=print,need_aom=True):
    from .geometry_memory import require_memory
    w=matrices.wave;centers=w.xyz/BOHR;elements=matrices.result['elements'];rs=radii(elements);n=len(elements)
    ia=np.flatnonzero(matrices.qa>1e-10);ib=np.flatnonzero(matrices.qb>1e-10);qa=matrices.qa[ia];qb=matrices.qb[ib]
    require_memory(n*(len(ia)**2+len(ib)**2)*8*3,'Атомные overlap-матрицы')
    nr=int(settings.get('population_radial',64));nt=int(settings.get('population_polar',14));tolerance=float(settings.get('population_tolerance',.005))
    if nr<8 or nt<4 or not np.isfinite(tolerance) or tolerance<=0:raise InputError('Квадратура: радиальных узлов ≥8, полярных ≥4, допуск >0.')
    previous=None;last=None
    for refinement in range(3 if settings.get('population_refine',True) else 1):
        radial_count=nr+24*refinement;polar_count=nt+6*refinement
        require_memory(radial_count*128+2*polar_count**2*(128+len(elements)*64),'Квадратура атомных популяций')
        roots,rw=np.polynomial.legendre.leggauss(radial_count);t=(roots+1)/2;r=t/(1-t);radial=rw*.5*r*r/(1-t)**2
        z,zw=np.polynomial.legendre.leggauss(polar_count);phi=np.arange(2*polar_count)*np.pi/polar_count
        directions=np.stack(np.broadcast_arrays(np.sqrt(1-z*z)[:,None]*np.cos(phi),np.sqrt(1-z*z)[:,None]*np.sin(phi),z[:,None]+np.zeros(len(phi))),axis=-1).reshape(-1,3);angular=np.repeat(zw,len(phi))*np.pi/polar_count
        aom_a=np.zeros((n,len(ia),len(ia))) if need_aom else None;aom_b=np.zeros((n,len(ib),len(ib))) if need_aom else None;pop=np.zeros(n);spin=np.zeros(n);block=min(w.block_size(settings.get('memory_gb',1)),len(directions));total=radial_count*len(directions)*n;done=0
        for atom,center in enumerate(centers):
            for radius,rweight in zip(r,radial):
                p=center+radius*directions
                for start in range(0,len(p),block):
                    x=p[start:start+block];spatial=weights(x,centers,rs);quad=spatial[:,atom]*rweight*angular[start:start+len(x)];target=spatial if partition=='becke' else hirshfeld_weights(x,elements,centers)
                    mo=w.values(x*BOHR);a=mo[:,ia]*np.sqrt(qa);b=mo[:,ib]*np.sqrt(qb);ra=np.einsum('pi,pi->p',a,a);rb=np.einsum('pi,pi->p',b,b);pop+=target.T@(quad*(ra+rb));spin+=target.T@(quad*(ra-rb))
                    if need_aom:
                        for ident in range(n):
                            weight=quad*target[:,ident];aom_a[ident]+=a.T@(weight[:,None]*a);aom_b[ident]+=b.T@(weight[:,None]*b)
                    done+=len(x)
            log(f'FGLAB_GRID {done}/{total}');log(f'Атомная квадратура: центр {atom+1}/{n}, уточнение {refinement+1}.')
        error=float(pop.sum()-matrices.electrons);change=float(np.max(abs(pop-previous))) if previous is not None else None
        overlap=max(float(np.max(abs(aom_a.sum(0)-np.diag(qa)))) if len(ia) else 0,float(np.max(abs(aom_b.sum(0)-np.diag(qb)))) if len(ib) else 0) if need_aom else 0.
        converged=abs(error)<=tolerance and overlap<=tolerance and (change is None or change<=tolerance)
        last={'populations_e':pop.tolist(),'spin_populations_e':spin.tolist(),'quadrature':{'radial':radial_count,'polar':polar_count,'azimuth':2*polar_count,'points':total,'electron_error_e':error,'atom_change_e':change,'occupied_overlap_error':overlap,'converged':converged,'tolerance_e':tolerance,'normalization_applied':False},'partition':partition,'radii_a':rs.tolist() if partition=='becke' else None}
        if matrices.all_electron:last['charges_e']=(matrices.z-pop).tolist();last['sum_charge_e']=float((matrices.z-pop).sum())
        if need_aom:
            di=2*(np.einsum('aij,bij->ab',aom_a,aom_a)+np.einsum('aij,bij->ab',aom_b,aom_b));last['localization_e']=(np.diag(di)/2).tolist();np.fill_diagonal(di,0);last['matrix']=di.tolist()
        if converged:break
        previous=pop.copy()
    return last
