"""Indexed, consistently oriented meshes without coordinate smoothing.

Welding identifies shared coordinates to 1e-9 A; no Laplacian smoothing,
shrinkage, decimation or extrapolation of the scientific surface is applied.
"""
import numpy as np
from scipy.sparse import csr_matrix
from .models import InputError
from .geometry_memory import require_memory


def point_inside(point,triangles):
    # Ray parity for nested closed shells; irrational-looking directions avoid
    # regular grid diagonals. Majority handles a ray through an edge/vertex.
    answers=[]
    for direction in ([1.,.371390676,.173205081],[.271828182,1.,.141421356],[.314159265,.161803399,1.]):
        hits=0;direction=np.asarray(direction)
        for start in range(0,len(triangles),32768):
            t=triangles[start:start+32768];e1=t[:,1]-t[:,0];e2=t[:,2]-t[:,0]
            h=np.cross(direction,e2);a=np.einsum('ij,ij->i',e1,h);ok=np.abs(a)>1e-13
            inv=np.divide(1.,a,out=np.zeros_like(a),where=ok);s=point-t[:,0]
            u=inv*np.einsum('ij,ij->i',s,h);q=np.cross(s,e1);v=inv*(q@direction)
            distance=inv*np.einsum('ij,ij->i',e2,q)
            hits+=int(np.count_nonzero(ok&(u>=0)&(v>=0)&(u+v<=1)&(distance>1e-9)))
        answers.append(hits%2)
    return sum(answers)>=2


def prepare_mesh(triangles):
    t=np.asarray(triangles,float).reshape(-1,3,3)
    if not len(t) or not np.isfinite(t).all():raise InputError('Поверхность не содержит конечных треугольников.')
    require_memory(t.nbytes*5,'Проверка и индексация поверхности')
    cross=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);valid=np.linalg.norm(cross,axis=1)>1e-14
    removed=int((~valid).sum());t=t[valid]
    if not len(t):raise InputError('Поверхность содержит только вырожденные треугольники.')
    _,first,inverse=np.unique(np.round(t.reshape(-1,3),9),axis=0,return_index=True,return_inverse=True)
    vertices=t.reshape(-1,3)[first];faces=inverse.reshape(-1,3)
    distinct=(faces[:,0]!=faces[:,1])&(faces[:,1]!=faces[:,2])&(faces[:,2]!=faces[:,0])
    removed+=int(np.count_nonzero(~distinct));faces=faces[distinct]
    if not len(faces):raise InputError('После объединения совпадающих вершин нет невырожденных граней.')
    used,inverse=np.unique(faces,return_inverse=True);vertices=vertices[used];faces=inverse.reshape(-1,3)
    edges=faces[:,[[0,1],[1,2],[2,0]]].reshape(-1,2);face_ids=np.repeat(np.arange(len(faces)),3)
    direction=np.where(edges[:,0]<edges[:,1],1,-1);edges.sort(axis=1)
    order=np.lexsort((edges[:,1],edges[:,0]));e=edges[order]
    starts=np.r_[0,np.flatnonzero(np.any(e[1:]!=e[:-1],axis=1))+1];counts=np.diff(np.r_[starts,len(e)])
    boundary=int(np.count_nonzero(counts==1));nonmanifold=int(np.count_nonzero(counts>2))
    paired=starts[counts==2];a,b=order[paired],order[paired+1];fa,fb=face_ids[a],face_ids[b]
    parity=-direction[a]*direction[b]
    graph=csr_matrix((np.r_[parity,parity],(np.r_[fa,fb],np.r_[fb,fa])),shape=(len(faces),len(faces)))
    signs=np.zeros(len(faces),np.int8);components=[];consistent=True
    for seed in range(len(faces)):
        if signs[seed]:continue
        signs[seed]=1;stack=[seed];members=[]
        while stack:
            i=stack.pop();members.append(i)
            for k in range(graph.indptr[i],graph.indptr[i+1]):
                j=graph.indices[k];expected=signs[i]*graph.data[k]
                if not signs[j]:signs[j]=expected;stack.append(j)
                elif signs[j]!=expected:consistent=False
        components.append(np.asarray(members,int))
    negative=signs<0;faces[negative]=faces[negative][:,[0,2,1]]
    origin=vertices.mean(axis=0);volume=0.
    for ids in components:
        p=vertices[faces[ids]]-origin
        signed=float(np.einsum('ij,ij->i',p[:,0],np.cross(p[:,1],p[:,2])).sum()/6)
        if signed<0:faces[ids]=faces[ids][:,[0,2,1]]
        volume+=abs(signed)
    if len(components)>1 and boundary==0 and nonmanifold==0 and consistent:
        volume=0.;shells=[vertices[faces[ids]] for ids in components]
        for ids,shell in zip(components,shells):
            point=shell[0,0];depth=0
            for other in shells:
                if other is shell:continue
                if np.all(point>=other.min(axis=(0,1))) and np.all(point<=other.max(axis=(0,1))) and point_inside(point,other):depth+=1
            p=shell-origin;signed=float(np.einsum('ij,ij->i',p[:,0],np.cross(p[:,1],p[:,2])).sum()/6)
            if depth%2:faces[ids]=faces[ids][:,[0,2,1]];signed=-signed
            volume+=signed
    tri=vertices[faces];cross=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]);area=np.linalg.norm(cross,axis=1)/2
    normals=np.zeros_like(vertices)
    for i in range(3):np.add.at(normals,faces[:,i],cross)
    normals/=np.maximum(np.linalg.norm(normals,axis=1)[:,None],1e-30)
    closed=boundary==0 and nonmanifold==0 and consistent
    metrics={'area_a2':float(area.sum()),'volume_a3':float(volume) if closed else None,'closed':bool(closed),
             'boundary_edges':boundary,'nonmanifold_edges':nonmanifold,'orientable':bool(consistent),
             'components':len(components),'degenerate_triangles_removed':removed}
    return vertices,faces,normals,metrics


def contact_distances(points,elements,xyz,external_elements,external_xyz):
    """Evaluate d_norm at actual vertices, not by averaging face colours."""
    import gemmi
    from scipy.spatial import cKDTree
    points=np.asarray(points,float);di,inside=cKDTree(xyz).query(points);de,outside=cKDTree(external_xyz).query(points)
    ri=np.array([gemmi.Element(e).vdw_r for e in elements])[inside]
    re=np.array([gemmi.Element(e).vdw_r for e in external_elements])[outside]
    return (di-ri)/ri+(de-re)/re


def vertex_rgba(colors,count):
    c=np.asarray(colors,float)
    if c.shape==(count,4):return np.repeat(c[:,None,:],3,axis=1)
    if c.shape!=(count,3,4):raise ValueError('Цвета поверхности должны соответствовать граням или вершинам.')
    return c


def shade_colors(colors,normals,direction):
    colors=np.asarray(colors).copy()
    if normals is not None:colors[...,:3]*=(.78+.22*np.abs(np.asarray(normals)@np.asarray(direction)))[...,None]
    return colors
