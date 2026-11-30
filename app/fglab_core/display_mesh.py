"""Optional display mesh simplification, with topology guard and full fallback.

Scientific geometry/samples are read-only. Voxel clustering is a viewport LOD,
not a replacement for recalculating a Hirshfeld grid at a different spacing.
"""
import numpy as np


def topology(faces,vertices):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    edges=faces[:,[[0,1],[1,2],[2,0]]].reshape(-1,2)
    signs=np.where(edges[:,0]<edges[:,1],1,-1);edges=np.sort(edges,axis=1)
    unique,inverse,counts=np.unique(edges,axis=0,return_inverse=True,return_counts=True)
    closed=bool(len(counts) and np.all(counts==2) and np.all(np.bincount(inverse,weights=signs)==0))
    graph=coo_matrix((np.ones(len(unique)),(unique[:,0],unique[:,1])),shape=(vertices,vertices))
    components,labels=connected_components(graph,directed=False)
    return closed,(components,vertices-len(unique)+len(faces)),labels


def simplify(vertices,faces,normals,step_a):
    v=np.asarray(vertices);f=np.asarray(faces);n=np.asarray(normals);step=float(step_a)
    original=(v,f,n,None,{'requested_a':step,'effective_a':0.,'original_faces':len(f),'display_faces':len(f)})
    if step<=0 or not len(f):return original
    closed,shape,components=topology(f,len(v))
    if not closed:return original
    for attempt in range(5):
        spacing=step/2**attempt
        _,inverse=np.unique(np.c_[components,np.floor((v-v.min(axis=0))/spacing).astype(np.int64)],axis=0,return_inverse=True)
        count=int(inverse.max())+1
        if count==len(v):return original
        weight=np.bincount(inverse);points=np.column_stack([np.bincount(inverse,weights=v[:,axis])/weight for axis in range(3)])
        faces2=inverse[f];valid=(faces2[:,0]!=faces2[:,1])&(faces2[:,1]!=faces2[:,2])&(faces2[:,2]!=faces2[:,0]);faces2=faces2[valid]
        if not len(faces2):continue
        _,first=np.unique(np.sort(faces2,axis=1),axis=0,return_index=True);faces2=faces2[np.sort(first)]
        # Remove orphaned clusters only if none of the source samples depend
        # on them; otherwise retry a finer approximation.
        if len(np.unique(faces2))!=count:continue
        ok,other,_=topology(faces2,count)
        if not ok or other!=shape:continue
        tri=points[faces2];cross=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]);nn=np.zeros_like(points)
        for axis in range(3):np.add.at(nn,faces2[:,axis],cross)
        lengths=np.linalg.norm(nn,axis=1,keepdims=True)
        if np.any(lengths<1e-12):continue
        nn/=lengths
        info={'requested_a':step,'effective_a':spacing,'original_faces':len(f),'display_faces':len(faces2)}
        return points,faces2,nn,inverse,info
    return original


def aggregate(values,inverse,count):
    if inverse is None:return np.asarray(values)
    return np.bincount(inverse,weights=values,minlength=count)/np.bincount(inverse,minlength=count)
