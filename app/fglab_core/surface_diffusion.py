"""GUI-independent mapped-field diffusion; unchanged scientific algorithm."""
import numpy as np

def smooth(triangles,values,sigma_a,preserve_seams=False):
    from .surface_decoration import smooth_field
    t=np.asarray(triangles,float);v=np.asarray(values,float);sigma=float(sigma_a)
    if sigma==0:return v.copy()
    if not len(t):return v.copy()
    from .geometry_memory import require_memory
    require_memory(t.nbytes*8+v.nbytes*4,'Сглаживание окраски поверхности')
    coordinates=t.reshape(-1,3);key=np.round(coordinates,9)
    if preserve_seams:key=np.column_stack((key,np.round(v.reshape(len(coordinates),-1),12)))
    _,first,index=np.unique(key,axis=0,return_index=True,return_inverse=True);points=coordinates[first];faces=index.reshape(-1,3)
    data=v.reshape(len(index),-1);raw=np.zeros((len(points),data.shape[1]));count=np.bincount(index);np.add.at(raw,index,data);raw/=count[:,None]
    out=np.column_stack([smooth_field(points,faces,raw[:,j],sigma) for j in range(raw.shape[1])])
    return out[index].reshape(v.shape)
