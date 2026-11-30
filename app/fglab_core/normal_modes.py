"""Portable modes and harmonic reorganization, with explicit mass conventions."""
from pathlib import Path
import numpy as np
from .models import BOHR,InputError
AMU_KG=1.66053906660e-27
HBAR_J_S=1.054571817e-34
J_PER_EV=1.602176634e-19
C_CM_S=2.99792458e10

def checked(elements,geometry,masses,frequencies,q):
    r,m,f,q=map(lambda x:np.asarray(x,float),(geometry,masses,frequencies,q));n=len(elements)
    if r.shape!=(n,3) or m.shape!=(n,) or f.ndim!=1 or q.shape!=(3*n,len(f)) or not all(np.isfinite(x).all() for x in (r,m,f,q)) or np.any(m<=0):raise InputError('Повреждены геометрия, массы или нормальные моды.')
    if len(f) and not np.allclose(q.T@q,np.eye(len(f)),atol=1e-5):raise InputError('Нормальные моды должны быть ортонормированы в массово-взвешенных координатах.')
    return r,m,f,q

def save(analysis,molecule,folder,frequencies):
    elements=[molecule.symbol(i) for i in range(molecule.natom())];r=np.asarray(molecule.geometry(),float)*BOHR;m=np.array([molecule.mass(i) for i in range(molecule.natom())])
    q=np.asarray(analysis['q'].data,float);r,m,f,q=checked(elements,r,m,frequencies,q)
    # q columns: unit mass-weighted eigenvectors. Cartesian display shape has
    # the same relative atomic amplitudes, normalized to max atom displacement 1.
    cart=(q/np.repeat(np.sqrt(m),3)[:,None]).T.reshape(-1,len(m),3)
    maximum=np.linalg.norm(cart,axis=2).max(axis=1);cart/=np.maximum(maximum,1e-30)[:,None,None]
    np.savez_compressed(Path(folder)/'normal_modes.npz',schema=np.array(1),elements=np.asarray(elements),geometry_a=r,masses_u=m,frequencies_cm1=f,q_mass_weighted=q,display_vectors=cart)
    return 'normal_modes.npz'

def load(path):
    with np.load(path,allow_pickle=False) as a:
        if int(a['schema'])!=1:raise InputError('Неизвестный формат нормальных мод.')
        elements=a['elements'].tolist();r,m,f,q=checked(elements,a['geometry_a'],a['masses_u'],a['frequencies_cm1'],a['q_mass_weighted'])
        cart=np.array(a['display_vectors'],float)
    if cart.shape!=(len(f),len(m),3) or not np.isfinite(cart).all():raise InputError('Повреждены векторы колебаний.')
    return dict(elements=elements,geometry_a=r,masses_u=m,frequencies_cm1=f,q=q,vectors=cart)

def align(moving,target,masses):
    a,b,m=map(lambda x:np.asarray(x,float),(moving,target,masses));ca=np.average(a,axis=0,weights=m);cb=np.average(b,axis=0,weights=m)
    u,_,v=np.linalg.svd((a-ca).T@(m[:,None]*(b-cb)));rot=u@np.diag([1,1,np.linalg.det(u@v)])@v
    return (a-ca)@rot+cb

def huang_rhys(modes,other_geometry,soft_cutoff_cm1=1.):
    """One well: lambda_k = .5 omega_k² ΔQ_k²; S_k = lambda_k/(hbar omega_k).

    ΔQ is projected in sqrt(u)*angstrom. Units are converted to SI once;
    unscaled harmonic frequencies are used. Imaginary vibrational modes reject
    a purported minimum; modes at/below soft_cutoff_cm1 are reported but excluded.
    """
    r,m,f,q=checked(modes['elements'],modes['geometry_a'],modes['masses_u'],modes['frequencies_cm1'],modes['q'])
    other=np.asarray(other_geometry,float)
    if other.shape!=r.shape or not np.isfinite(other).all():raise InputError('Несовместимые геометрии для Huang–Rhys.')
    if np.any(f<0):raise InputError('Huang–Rhys требует минимум без мнимых колебательных мод.')
    delta=align(other,r,m)-r;projection=q.T@(delta*np.sqrt(m)[:,None]).ravel();omega=2*np.pi*C_CM_S*f
    lam=.5*omega**2*projection**2*AMU_KG*1e-20/J_PER_EV;quantum=HBAR_J_S*omega/J_PER_EV
    cutoff=float(soft_cutoff_cm1)
    if not np.isfinite(cutoff) or cutoff<0:raise InputError('Huang–Rhys: отсечка мягких мод должна быть конечной и неотрицательной.')
    valid=f>cutoff;lam=np.where(valid,lam,0.);s=np.divide(lam,quantum,out=np.zeros_like(lam),where=valid)
    return {'lambda_ev':float(lam.sum()),'soft_cutoff_cm1':cutoff,'frequency_scale':1.,'excluded_soft_modes':np.flatnonzero(~valid).tolist(),'alignment':'mass-weighted proper Kabsch; same atom order; no permutation','rms_displacement_a':float(np.sqrt(np.average(np.sum(delta**2,axis=1),weights=m))),'modes':[{'index':i+1,'frequency_cm1':float(freq),'delta_Q_sqrt_u_a':float(d),'S':float(ss),'lambda_ev':float(ll),'included':bool(ok)} for i,(freq,d,ss,ll,ok) in enumerate(zip(f,projection,s,lam,valid))]}
