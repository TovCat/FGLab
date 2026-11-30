"""Crystal promolecular level sets, periodic candidates, geometric shielding."""
import numpy as np
from .models import InputError
from .crystal_contacts import mass_center as center,com_sphere
from .nci_fields import sample

class Surface:
    def __init__(self,origin,axes,weight,vertices,faces,normals,metrics):
        self.origin=origin;self.axes=axes;self.weight=weight;self.vertices=vertices;self.faces=faces;self.normals=normals;self.metrics=metrics;self._triangles=vertices[faces];self._inverse=np.linalg.inv(axes)
        t=self._triangles;cross=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]);self.metrics['area_a2']=float(np.linalg.norm(cross,axis=1).sum()/2)
        local=t-vertices.mean(0);self.metrics['volume_a3']=abs(float(np.einsum('ij,ij->i',local[:,0],np.cross(local[:,1],local[:,2])).sum()/6))
    @property
    def triangles(self):
        if self._triangles is None:self._triangles=self.vertices[self.faces]
        return self._triangles
    def values(self,p,shift=None):
        from scipy.ndimage import map_coordinates
        local=np.asarray(p)-self.origin-(np.asarray(shift) if shift is not None else 0)
        coords=np.einsum('pi,ij->pj',local,self._inverse,optimize=False)
        return map_coordinates(self.weight,coords.T,order=1,mode='constant',cval=0.,prefilter=False)
    def save(self,path):np.savez_compressed(path,origin=self.origin,axes=self.axes,weight=self.weight,vertices_a=self.vertices,faces=self.faces,vertex_normals=self.normals)

def build(crystal,index,level,settings,references,log=print):
    from .hirshfeld import environment,weight_grid,enclosed_boundary
    from .hirshfeld_field import Promolecule
    from .cube import Cube,isosurface
    from .surface_mesh import prepare_mesh
    from .hirshfeld_refine import refine
    instance=crystal.instances[index];elements=crystal.species[instance.species].elements;spacing=settings['hirshfeld_step_a'];padding=3.
    while True:
        outer,xyz_e=environment(crystal,index,tail_a=settings['nf_environment_tail_a'],padding_a=padding)
        if enclosed_boundary(instance.xyz,spacing,elements,outer,xyz_e,references,padding,level):break
        padding*=1.5
        log(f'NF-HSA: расширение области поверхности, отступ {padding:g} Å')
    axes,weight=weight_grid(instance.xyz,spacing,elements,outer,xyz_e,references,log,padding_a=padding,cores=settings['cores'],memory_gb=settings['memory_gb'])
    origin=np.array([a[0] for a in axes]);matrix=np.eye(3)*spacing
    tri=isosurface(Cube(elements,instance.xyz,origin,matrix,weight),level,max_grid=None,max_triangles=None)
    vertices,faces,normals,metrics=prepare_mesh(tri)
    if not metrics['closed']:raise InputError('NF-HSA: незамкнутая поверхность Хиршфельда не используется для экранирования/площадей.')
    vertices,normals,info=refine(vertices,faces,axes,weight,spacing,normals,level=level)
    tri=vertices[faces];metrics['area_a2']=float(np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1).sum()/2)
    metrics.update(level=level,refinement=info,padding_a=padding,shape=list(weight.shape),step_a=spacing,environment_tail_a=settings['nf_environment_tail_a'])
    return Surface(origin,matrix,weight,vertices,faces,normals,metrics)

def symmetry_copy(surface,crystal,source,target):
    if source==target:return surface
    from .surface_transforms import transform,transformed_mesh
    rotation,translation=transform(crystal,source,target)
    vertices,faces,normals=transformed_mesh(surface.vertices,surface.faces,surface.normals,rotation,translation)
    return Surface(surface.origin@rotation+translation,surface.axes@rotation,surface.weight,vertices,faces,normals,{**surface.metrics,'symmetry_source':source,'symmetry_rotation':rotation.tolist(),'symmetry_translation_a':translation.tolist()})

def sphere(crystal,index,radius):
    origin,rows=com_sphere(crystal,index,radius)
    for row in rows:row.update(retained=True,blocked_by=[])
    return origin,rows

def intersections(start,end,triangles,bounds=None):
    start=np.asarray(start);end=np.asarray(end);d=end-start;t=np.asarray(triangles)
    if not len(t):return np.empty((0,3))
    low,high=(t.min((0,1)),t.max((0,1))) if bounds is None else bounds
    if np.any(np.maximum(start,end)<low) or np.any(np.minimum(start,end)>high):return np.empty((0,3))
    hits=[]
    for offset in range(0,len(t),32768):
        part=t[offset:offset+32768];e1=part[:,1]-part[:,0];e2=part[:,2]-part[:,0];p=np.cross(d,e2);det=np.einsum('ij,ij->i',e1,p);ok=abs(det)>1e-12;inv=np.divide(1.,det,out=np.zeros(len(det)),where=ok);v=start-part[:,0];u=inv*np.einsum('ij,ij->i',v,p);q=np.cross(v,e1);w=inv*(q@d);distance=inv*np.einsum('ij,ij->i',e2,q)
        valid=ok&(u>=-1e-10)&(w>=-1e-10)&(u+w<=1+1e-10)&(distance>1e-7)&(distance<1-1e-7)
        hits.extend(distance[valid])
    return start+np.unique(np.round(hits,10))[:,None]*d if hits else np.empty((0,3))

def screen(origin,rows,surfaces):
    # Simultaneous screening: excluded candidates remain potential occluders.
    # Cache mesh bounds once, then reject nonintersecting boxes in O(candidates)
    # before scanning any triangles. No mesh approximation or nearest-only rule.
    if not rows:return rows
    meshes={j:surface.triangles for j,surface in surfaces.items()}
    bounds={j:(t.min((0,1)),t.max((0,1))) for j,t in meshes.items()}
    shifts=np.asarray([r['translation_a'] for r in rows])
    low=np.asarray([bounds[r['instance']][0] for r in rows])+shifts
    high=np.asarray([bounds[r['instance']][1] for r in rows])+shifts
    origin=np.asarray(origin)
    for target_index,target in enumerate(rows):
        direction=np.asarray(target['center_a'])-origin;enter=np.zeros(len(rows));leave=np.ones(len(rows));possible=np.ones(len(rows),bool)
        for axis,d in enumerate(direction):
            if abs(d)<1e-15:possible &= (origin[axis]>=low[:,axis])&(origin[axis]<=high[:,axis])
            else:
                a=(low[:,axis]-origin[axis])/d;b=(high[:,axis]-origin[axis])/d
                enter=np.maximum(enter,np.minimum(a,b));leave=np.minimum(leave,np.maximum(a,b))
        possible &= enter<=leave;possible[target_index]=False;target['blocked_by']=[]
        for other_index in np.flatnonzero(possible):
            other=rows[other_index];shift=shifts[other_index];j=other['instance']
            points=intersections(origin-shift,np.asarray(target['center_a'])-shift,meshes[j],bounds[j])+shift
            if len(points):target['blocked_by'].append({'id':other['id'],'points_a':points.tolist()})
        target['retained']=not bool(target['blocked_by'])
    return rows
