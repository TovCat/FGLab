"""NCI scalar fields in atomic units; coordinates at module boundaries are Å.

RDG and Hessian refer to TOTAL electron density, never a spin/orbital density.
The ORCA WFX path evaluates analytic primitive derivatives. Imported cubes use explicit
fourth-order finite differences, with a two-node invalid boundary halo.
"""
from pathlib import Path
import hashlib,json,math
import numpy as np
from .models import BOHR,InputError
from .cube import Cube,read_cube
from .geometry_memory import require_memory
from .memory_budget import empty as managed_empty,full as managed_full

def grid(xyz,step=.1,padding=3.,check_memory=True):
    xyz=np.asarray(xyz,float);step=float(step);padding=float(padding)
    if xyz.ndim!=2 or xyz.shape[1]!=3 or not len(xyz) or not np.isfinite(xyz).all() or not np.isfinite([step,padding]).all() or step<=0 or padding<=0:raise InputError('Некорректная геометрия или параметры сетки NCI.')
    low=xyz.min(0)-padding;shape=tuple(math.ceil(float(v))+1 for v in (xyz.max(0)+padding-low)/step);count=math.prod(shape)
    if min(shape)<5:raise InputError('NCI: требуется минимум 5 узлов по оси для производных плотности.')
    if check_memory:require_memory(min(count,65536)*40,'Рабочий блок NCI')
    return low,np.eye(3)*step,shape

def points(origin,axes,shape,start,stop):
    indices=np.column_stack(np.unravel_index(np.arange(start,stop,dtype=np.int64),shape))
    return origin+np.einsum('pi,ij->pj',indices,axes,optimize=False)

def middle_eigenvalue(hessian):
    """Middle eigenvalue of real symmetric 3x3 matrices, without LAPACK.

    Scaled cyclic Jacobi rotations use only elementwise NumPy operations.
    This avoids additional NumPy BLAS/LAPACK calls in the postprocessing worker.
    """
    h=np.asarray(hessian,float)
    if h.shape[-2:]!=(3,3) or not np.isfinite(h).all():raise InputError('Для NCI нужен конечный гессиан 3×3.')
    a=h*.5+h.swapaxes(-1,-2)*.5
    scale=np.max(abs(a),axis=(-2,-1));a=np.divide(a,scale[...,None,None],out=np.zeros_like(a),where=scale[...,None,None]!=0)
    for sweep in range(12):
        for i,j in ((0,1),(0,2),(1,2)):
            b=a[...,i,j].copy();delta=(a[...,j,j]-a[...,i,i])*.5
            denominator=delta+np.copysign(np.hypot(delta,b),delta)
            t=np.divide(b,denominator,out=np.zeros_like(b),where=denominator!=0)
            cosine=1/np.sqrt(1+t*t);sine=t*cosine;k=3-i-j
            ai=a[...,k,i].copy();aj=a[...,k,j].copy()
            a[...,i,i]-=t*b;a[...,j,j]+=t*b;a[...,i,j]=a[...,j,i]=0.
            a[...,k,i]=a[...,i,k]=cosine*ai-sine*aj
            a[...,k,j]=a[...,j,k]=sine*ai+cosine*aj
        off=np.maximum.reduce([abs(a[...,0,1]),abs(a[...,0,2]),abs(a[...,1,2])])
        if np.all(off<=np.finfo(float).eps):break
    else:raise InputError('Не сошлась диагонализация гессиана NCI.')
    return np.sort(np.diagonal(a,axis1=-2,axis2=-1),axis=-1)[...,1]*scale

def rdg(rho,gradient,hessian,floor=1e-8):
    rho=np.asarray(rho,float);gradient=np.asarray(gradient,float);hessian=np.asarray(hessian,float)
    if gradient.shape!=rho.shape+(3,) or hessian.shape!=rho.shape+(3,3):raise InputError('Несовместимые размерности производных плотности.')
    valid=np.isfinite(rho)&np.isfinite(gradient).all(-1)&np.isfinite(hessian).all((-2,-1))&(rho>=floor)
    s=np.full(rho.shape,1e6);signed=np.zeros(rho.shape)
    if valid.any():
        s[valid]=np.linalg.norm(gradient[valid],axis=-1)/(2*(3*np.pi**2)**(1/3)*rho[valid]**(4/3))
        middle=middle_eigenvalue(hessian[valid])
        signed[valid]=np.sign(middle)*rho[valid]
    return s,signed,valid

def contract_ao(density,phi,first,second):
    """rho, first and second Cartesian derivatives in the AO coordinate units."""
    d=np.asarray(density,float);p=np.asarray(phi,float);g=np.asarray(first,float);h=np.asarray(second,float)
    if p.ndim!=2 or d.shape!=(p.shape[1],p.shape[1]) or g.shape!=(len(p),3,p.shape[1]) or h.shape!=(len(p),3,3,p.shape[1]):raise InputError('Несовместимые AO-производные.')
    if not np.allclose(d,d.T,atol=1e-10):raise InputError('Матрица полной плотности несимметрична.')
    # Do not replace with @, dot, tensordot or optimize=True: those may
    # dispatch to NumPy BLAS in a process already hosting the native engine.
    pd=np.einsum('pf,fg->pg',p,d,optimize=False)
    gd=np.einsum('pif,fg->pig',g,d,optimize=False)
    return np.sum(p*pd,axis=-1),2*np.einsum('pif,pf->pi',g,pd,optimize=False),2*(np.einsum('pijf,pf->pij',h,pd,optimize=False)+np.einsum('pif,pjf->pij',g,gd,optimize=False))

def finite_fields(cube,block_size=32768,cores=1,memory_gb=None):
    """Fourth-order derivatives in bounded tiles using SciPy's native C filters.

    Two-node halos guarantee identical stencils across tiles, including skew
    grids. Read-only rho is shared, not copied. Each worker owns its scratch.
    """
    from scipy.ndimage import correlate1d
    from .compute_blocks import worker_count,bounded_map
    import itertools
    r=np.asarray(cube.values,float)
    if r.ndim!=3 or min(r.shape)<5:raise InputError('Для производных CUBE нужно минимум 5 узлов по оси.')
    for start in range(0,r.size,65536):
        part=r.flat[start:start+65536]
        if not np.isfinite(part).all() or part.min()<-1e-10:raise InputError('Нужна неотрицательная полная плотность.')
    if int(block_size)<1:raise InputError('Размер блока должен быть положительным.')
    a=np.asarray(cube.axes)/BOHR;inverse=np.linalg.inv(a);shape=r.shape
    edge=max(1,int(round(int(block_size)**(1/3))))
    while edge**3>block_size:edge-=1
    tile_count=math.prod(math.ceil((n-4)/edge) for n in shape)
    scratch=(edge+4)**3*480
    workers=worker_count(cores,scratch,jobs=tile_count,memory_gb=memory_gb,reserve_bytes=0)
    s=managed_full(shape,1e6);signed=managed_full(shape,0.);valid=managed_full(shape,False,bool)
    first=np.array([1/12,-2/3,0,2/3,-1/12]);second=np.array([-1/12,4/3,-2.5,4/3,-1/12])
    def block(start):
        target=tuple(slice(i,min(i+edge,n-2)) for i,n in zip(start,shape))
        source=tuple(slice(q.start-2,q.stop+2) for q in target)
        tile=r[source];inside=(slice(2,-2),)*3;dims=tuple(q.stop-q.start for q in target)
        g=np.empty(dims+(3,));h=np.empty(dims+(3,3))
        for i in range(3):
            derivative=correlate1d(tile,first,axis=i,mode='constant')
            g[...,i]=derivative[inside]
            h[...,i,i]=correlate1d(tile,second,axis=i,mode='constant')[inside]
            for j in range(i):
                h[...,i,j]=correlate1d(derivative,first,axis=j,mode='constant')[inside]
                h[...,j,i]=h[...,i,j]
        gp=np.einsum('...i,ai->...a',g,inverse,optimize=False)
        hp=np.einsum('ai,...ij,bj->...ab',inverse,h,inverse,optimize=False)
        ss,rr,v=rdg(r[target],gp,hp)
        return target,ss,rr,v
    starts=itertools.product(*(range(2,n-2,edge) for n in shape))
    for target,ss,rr,v in bounded_map(block,starts,workers,scratch_bytes=scratch):
        s[target]=ss;signed[target]=rr;valid[target]=v
    return {'rho':r,'rdg':s,'signed':signed,'valid':valid}

def sample(origin,axes,values,p,cval=np.nan,order=1):
    from scipy.ndimage import map_coordinates
    p=np.asarray(p,float);coords=(p-np.asarray(origin))@np.linalg.inv(axes)
    return map_coordinates(values,coords.T,order=order,mode='constant',cval=cval,prefilter=False)

def write_cube(path,elements,xyz,origin,axes,values,title,transform=None,header='FGLab NF-HSA'):
    """Standard positive-count Gaussian CUBE, bohr axes; scalar values unscaled."""
    import gemmi
    path=Path(path);v=np.asarray(values);require_memory(min(v.size,65536)*32,'Запись CUBE')
    with path.open('w',encoding='ascii',newline='\n') as out:
        out.write(str(header)+'\n'+str(title).encode('ascii','replace').decode()+'\n')
        out.write(f'{len(elements):5d} '+' '.join(f'{x:.12g}' for x in np.asarray(origin)/BOHR)+'\n')
        for n,row in zip(v.shape,np.asarray(axes)/BOHR):out.write(f'{n:5d} '+' '.join(f'{x:.12g}' for x in row)+'\n')
        for e,row in zip(elements,np.asarray(xyz)/BOHR):out.write(f'{gemmi.Element(e).atomic_number:5d} 0.0 '+' '.join(f'{x:.12g}' for x in row)+'\n')
        flat=v.reshape(-1);limit=len(flat)//6*6
        for start in range(0,limit,6*4096):
            part=flat[start:min(limit,start+6*4096)]
            if transform is not None:part=transform(part,start)
            np.savetxt(out,part.reshape(-1,6),fmt='%.9e')
        if limit<len(flat):
            part=flat[limit:]
            if transform is not None:part=transform(part,limit)
            out.write(' '.join(f'{x:.9e}' for x in part)+'\n')

def geometry_digest(elements,xyz,charge,multiplicity):
    return hashlib.sha256(json.dumps({'elements':elements,'xyz_a':np.round(xyz,9).tolist(),'charge':charge,'multiplicity':multiplicity},sort_keys=True).encode()).hexdigest()


def nci_cube_filter(fields,settings,labels=None,retained=None):
    """Apply display cutoffs while writing, without another full scalar volume."""
    f={key:np.asarray(value).reshape(-1) for key,value in fields.items()}
    lab=None if labels is None else labels.reshape(-1)
    keep=None if retained is None else retained.reshape(-1)
    def transform(values,start):
        part=slice(start,start+len(values));rho=f['rho'][part];signed=f['signed'][part]
        valid=f['valid'][part]&(rho>=settings['nf_rho_min'])&(rho<=settings['nf_rho_max'])&(signed>=settings['nf_signed_min'])&(signed<=settings['nf_signed_max'])
        if lab is not None:valid &= (lab[part]==0)|keep[part]
        return np.where(valid,values,100.)
    return transform


def validate_fields(fields,shape):
    """Validate reused archives before any indexing/projection, in bounded blocks."""
    if any(np.shape(fields.get(k))!=tuple(shape) for k in ('rho','rdg','signed','valid')):raise InputError('Несовместимые размерности сохранённых полей NCI.')
    if fields['valid'].dtype!=np.dtype(bool):raise InputError('Повреждена маска достоверности NCI.')
    for key in ('rho','rdg','signed'):
        values=np.asarray(fields[key])
        if not np.issubdtype(values.dtype,np.floating):raise InputError('Некорректный тип сохранённого поля '+key)
        for start in range(0,values.size,65536):
            part=values.flat[start:start+65536]
            if not np.isfinite(part).all() or (key in ('rho','rdg') and np.any(part < (-1e-9 if key=='rho' else 0))):raise InputError('Повреждено сохранённое поле NCI: '+key)
