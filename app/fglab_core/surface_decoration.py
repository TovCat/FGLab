"""Display-only diffusion and CrystalExplorer's zero-centred RGB colour rule."""
import numpy as np

def smooth_field(vertices,faces,values,sigma_a=.08,return_info=False):
    """Display-only, regularised implicit heat diffusion on each mesh shell.

    Sub-grid slivers must not dominate the Laplacian: cap inverse-square
    conductance at the median edge scale. Retry a smaller radius if the
    iterative solver fails; a bounded convex local filter is the last resort.
    Scientific samples, coordinates, areas and fingerprints remain untouched.
    """
    from scipy.sparse import coo_matrix,diags,eye
    from scipy.sparse.linalg import cg
    v=np.asarray(vertices,float);f=np.asarray(faces,int);raw=np.asarray(values,float)
    sigma=float(sigma_a);info={'requested_a':sigma,'effective_a':sigma,'fallback':False}
    if not np.isfinite(sigma) or sigma<0:raise ValueError('Сглаживание: неотрицательное значение Å.')
    if v.shape!=(len(raw),3) or raw.ndim!=1 or not np.isfinite(v).all() or not np.isfinite(raw).all():raise ValueError('Некорректное поле поверхности.')
    if f.ndim!=2 or f.shape[1]!=3 or (f.size and (f.min()<0 or f.max()>=len(v))):raise ValueError('Некорректные грани поверхности.')
    def result(out):return (out,info) if return_info else out
    if sigma==0 or len(v)<2 or not f.size:return result(raw.copy())
    edges=np.unique(np.sort(np.concatenate([f[:,[0,1]],f[:,[1,2]],f[:,[2,0]]]),axis=1),axis=0)
    edges=edges[edges[:,0]!=edges[:,1]]
    if not len(edges):return result(raw.copy())
    a,b=edges.T;length2=np.sum((v[a]-v[b])**2,axis=1)
    positive=length2[length2>np.finfo(float).eps]
    scale=float(np.median(positive)) if len(positive) else 1.
    w=1/np.maximum(length2,scale)
    adjacency=coo_matrix((np.r_[w,w],(np.r_[a,b],np.r_[b,a])),shape=(len(v),len(v))).tocsr()
    degree=np.asarray(adjacency.sum(axis=1)).ravel();laplacian=diags(degree)-adjacency
    for attempt in range(4):
        effective=sigma/(2**attempt);t=.5*effective**2
        operator=eye(len(v),format='csr')+t*laplacian
        out,code=cg(operator,raw,x0=raw.copy(),M=diags(1/operator.diagonal()),rtol=1e-7,atol=1e-10,maxiter=400)
        if code==0 and np.isfinite(out).all():
            info.update(effective_a=effective,fallback=attempt>0)
            return result(np.clip(out,float(raw.min()),float(raw.max())))
    # Guaranteed finite, maximum-principle preserving fallback: one lazy
    # diffusion step, with reduced effective radius and no cross-shell edges.
    t=min(.5*(sigma/8)**2,.45/max(float(degree.max()),1e-30))
    out=raw+t*(adjacency@raw-degree*raw)
    info.update(effective_a=float(np.sqrt(2*t)),fallback=True)
    return result(np.clip(out,float(raw.min()),float(raw.max())))

def ce_range(values):
    raw=np.asarray(values,float)
    if not raw.size or not np.isfinite(raw).all():raise ValueError('Пустое или неконечное поле d_norm.')
    low,high=float(raw.min()),float(raw.max())
    return low,high

def ce_colors(values,limits=None,alpha=1.):
    values=np.asarray(values,float);low,high=ce_range(values) if limits is None else map(float,limits)
    if not np.isfinite([low,high]).all() or low>high or (limits is not None and low==high):raise ValueError('Шкала d_norm: минимум должен быть меньше максимума.')
    # Match triColorMap's internal guards, but retain the actual extrema in
    # the displayed range, including a wholly positive/negative field.
    negative=low if low<0 else -.0001;positive=high if high>0 else .0001
    red=values<0;factor=np.clip(np.where(red,values/negative,values/positive),0,1)
    colors=np.ones(values.shape+(4,));colors[...,3]=alpha
    colors[...,0]=np.where(red,1,1-factor);colors[...,1]=1-factor;colors[...,2]=np.where(red,1-factor,1)
    return colors,(low,high)
