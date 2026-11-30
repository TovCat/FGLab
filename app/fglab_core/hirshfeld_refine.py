"""Sub-voxel level-set refinement and continuous density-field normals."""
import numpy as np
from scipy.ndimage import spline_filter,map_coordinates


def refine(vertices,faces,axes,weight,spacing,normals,max_iterations=22,level=.5):
    """Refine each marching-tetrahedra intersection on its original grid edge.

    Cubic B-splines reconstruct the sampled weight, not the coordinates of the
    mesh. Bracketed roots retain shared edges and avoid folding the tiny sliver
    triangles that unconstrained normal projection can produce. Normals come
    from the continuous field. Displacement is bounded by half a grid step.
    """
    v=np.asarray(vertices,float);f=np.asarray(faces,int)
    from .geometry_memory import require_memory
    require_memory(len(v)*400,'Уточнение поля поверхности Хиршфельда')
    from .memory_budget import empty
    coeff=empty(weight.shape);spline_filter(weight,order=3,mode='mirror',output=coeff);origin=np.array([a[0] for a in axes]);h=float(spacing);epsilon=.02
    def sample(p):return map_coordinates(coeff,((p-origin)/h).T,order=3,mode='mirror',prefilter=False)
    def gradient(p):
        return np.column_stack([(sample(p+epsilon*h*axis)-sample(p-epsilon*h*axis))/(2*epsilon*h) for axis in np.eye(3)])
    initial=float(np.sqrt(np.mean((sample(v)-level)**2)))
    grid=(v-origin)/h;nearest=np.rint(grid);active=abs(grid-nearest)>1e-10
    lo=np.where(active,np.floor(grid),nearest);hi=lo+active
    # All edges of the current Freudenthal decomposition have equal fractional
    # coordinates on their active axes. Unexpected input stays at its original
    # position; it still receives continuous field normals.
    fraction=np.where(active,grid-lo,np.nan)
    low=np.min(np.where(active,fraction,np.inf),axis=1);high=np.max(np.where(active,fraction,-np.inf),axis=1)
    p0=origin+lo*h;p1=origin+hi*h;f0=sample(p0)-level;f1=sample(p1)-level
    ok=(f0*f1<=0)&np.any(active,axis=1)&((high-low)<1e-7)
    left=np.zeros(len(v));right=np.ones(len(v))
    for _ in range(max_iterations):
        mid=(left+right)*.5;error=sample(p0+mid[:,None]*(p1-p0))-level
        same=(error>=0)==(f0>=0);left=np.where(same,mid,left);right=np.where(same,right,mid)
    points=p0+((left+right)*.5)[:,None]*(p1-p0);points[~ok]=v[~ok]
    delta=points-v;length=np.linalg.norm(delta,axis=1,keepdims=True);delta*=np.minimum(1.,.5*h/np.maximum(length,1e-20))
    before=v[f];cross0=np.cross(before[:,1]-before[:,0],before[:,2]-before[:,0]);reference=np.einsum('ij,ij->i',cross0,cross0)
    damping=1.
    for _ in range(20):
        candidate=v+delta*damping;tri=candidate[f];cross=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
        bad=(reference>1e-24)&(np.einsum('ij,ij->i',cross,cross0)<=1e-10*reference)
        if not np.any(bad):break
        damping*=.5
    else:candidate=v.copy();damping=0.
    nn=-gradient(candidate);length=np.linalg.norm(nn,axis=1,keepdims=True);valid=length[:,0]>1e-12;nn[valid]/=length[valid];nn[~valid]=normals[~valid]
    info={'method':f'cubic w={level:g} roots on original grid edges; continuous field normals',
          'initial_rms_weight':initial,'final_rms_weight':float(np.sqrt(np.mean((sample(candidate)-level)**2))),
          'max_displacement_a':float(np.max(np.linalg.norm(candidate-v,axis=1))),'damping':damping,
          'vertices_refined':int(np.count_nonzero(ok)),'vertices_total':len(v)}
    return candidate,nn,info


def smooth_normals(vertices,faces,normals,passes=2):
    """Legacy display-only lighting filter; coordinates and d_norm untouched."""
    from scipy.sparse import coo_matrix
    f=np.asarray(faces);n=np.asarray(normals,float).copy();edges=np.unique(np.sort(f[:,[[0,1],[1,2],[2,0]]].reshape(-1,2),axis=1),axis=0)
    a,b=edges.T;keep=np.sum(n[a]*n[b],axis=1)>.8;a,b=a[keep],b[keep]
    graph=coo_matrix((np.ones(2*len(a)),(np.r_[a,b],np.r_[b,a])),shape=(len(n),len(n))).tocsr();degree=np.asarray(graph.sum(axis=1)).ravel()
    for _ in range(passes):
        n=.5*n+.5*(graph@n)/np.maximum(degree[:,None],1);n/=np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-30)
    return n
