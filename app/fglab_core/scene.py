"""Depth-correct batched fallback renderer; static surface geometry is cached."""
from .surface_colors import COLORS as ISOSURFACE_COLORS
import numpy as np
from matplotlib.artist import Artist
from matplotlib.colors import to_rgba
from matplotlib.path import Path
from matplotlib.transforms import IdentityTransform
from mpl_toolkits.mplot3d import proj3d

from .colors import PALETTE

def bond_segments(xyz,bonds):
    bonds=np.asarray(bonds,int).reshape(-1,2)
    if not len(bonds):return np.empty((0,2,3))
    endpoints=np.asarray(xyz)[bonds];steps=np.arange(4)/3
    split=endpoints[:,0,None,:]+(endpoints[:,1]-endpoints[:,0])[:,None,:]*steps[None,:,None]
    return np.stack([split[:,:-1],split[:,1:]],axis=2).reshape(-1,2,3)

def plane_triangles(border):
    border=np.asarray(border,float);a=border[1]-border[0];b=border[3]-border[0]
    n=min(32,max(2,int(np.ceil(max(np.linalg.norm(a),np.linalg.norm(b))/2))))
    u,v=np.meshgrid(np.linspace(0,1,n+1),np.linspace(0,1,n+1),indexing='ij')
    p=border[0]+u[...,None]*a+v[...,None]*b
    return np.concatenate([np.stack([p[:-1,:-1],p[1:,:-1],p[1:,1:]],axis=2).reshape(-1,3,3),
                           np.stack([p[:-1,:-1],p[1:,1:],p[:-1,1:]],axis=2).reshape(-1,3,3)])

class MolecularScene(Artist):
    def __init__(self):
        super().__init__();self.seamless_surface=False;self.hide_hydrogens=False;self.atom_colors=None;self.aux_tri=np.empty((0,3,3));self.aux_colors=np.empty((0,3,4));self.aux_normals=np.empty((0,3,3));self._cylinder_key=None;self.molecule_style='ball_stick';self.atom_scale=1.;self.set_zorder(3);self.circle=Path.unit_circle();self._combined_mesh=None;self.host_cache=None;self.host_builds=0;self.host_selected=set()
        self.set_host([],np.empty((0,3)),[]);self.set_guest([],np.empty((0,3)),[]);self.set_dipole(None);self.set_vectors(None)
    def set_vectors(self,value):
        self.vector_tri,self.vector_colors,self.vector_normals=value if value is not None else (np.empty((0,3,3)),np.empty((0,3,4)),np.empty((0,3,3)))
        self._combined_mesh=None;self.host_cache=None;self.stale=True
    def set_dipole(self,value):
        from .dipole_display import mesh
        self.dipole_tri,self.dipole_colors,self.dipole_normals=mesh(value);self._combined_mesh=None;self.host_cache=None;self.stale=True
    def set_host(self,elements,xyz,bonds,outlines=()):
        bonds=np.asarray(bonds,int).reshape(-1,2)
        if self.hide_hydrogens and len(bonds):bonds=bonds[np.all(np.array(elements)[bonds]!='H',axis=1)]
        self.host_bonds=bonds.copy();self.outlines=list(outlines);self.host_elements=list(elements);self.host_xyz=np.asarray(xyz,float).reshape(-1,3);self.host_count=len(self.host_xyz)
        segments=[bond_segments(self.host_xyz,bonds)];widths=[np.full(len(segments[0]),.65)]
        colors=[np.tile(to_rgba('#809aa4',.8),(len(segments[0]),1))];planes=[];plane_colors=[]
        for border,color in outlines:
            border=np.asarray(border,float);triangles=plane_triangles(border)
            segments.append(np.stack([border[:-1],border[1:]],axis=1));widths.append(np.full(len(border)-1,1.2))
            colors.append(np.tile(to_rgba(color,.95),(len(border)-1,1)));planes.extend(triangles)
            plane_colors.extend([to_rgba(color,.28)]*len(triangles))
        self.host_segments=np.concatenate(segments);self.host_line_colors=np.concatenate(colors);self.host_line_widths=np.concatenate(widths)
        self.plane_vertex_colors=None;self.plane_normals=None;self.surface_style='solid'
        self.planes=np.asarray(planes,float).reshape(-1,3,3);self.plane_colors=np.asarray(plane_colors).reshape(-1,4)
        self.host_colors=np.array([to_rgba(PALETTE.get(e,'#a174c2'),.9) for e in elements]).reshape(-1,4)
        self.host_sizes=np.array([4 if e=='H' else 10 for e in elements],float)
        self._combined_mesh=None;self.host_cache=None;self.host_builds+=1;self.stale=True
    def set_guest(self,elements,xyz,bonds,selected=()):
        self.selected=list(selected);selected=set(selected);bonds=np.asarray(bonds,int).reshape(-1,2)
        if self.hide_hydrogens and len(bonds):bonds=bonds[np.all(np.array(elements)[bonds]!='H',axis=1)]
        self.guest_bonds=bonds.copy();self.guest_elements=list(elements);self.guest_xyz=np.asarray(xyz,float).reshape(-1,3);self.guest_segments=bond_segments(self.guest_xyz,bonds)
        self.xyz=np.concatenate([self.host_xyz,self.guest_xyz]);self.segments=np.concatenate([self.host_segments,self.guest_segments])
        self.colors=[to_rgba('#fff000') if i in self.host_selected else c for i,c in enumerate(self.host_colors)]+[to_rgba('#fff000' if i in selected else (self.atom_colors[i] if self.atom_colors is not None and len(self.atom_colors)==len(elements) and self.atom_colors[i] is not None else PALETTE.get(e,'#a174c2'))) for i,e in enumerate(elements)]
        self.sizes=np.r_[self.host_sizes,[45 if e=='H' else 110 for e in elements]]
        bond_colors=np.array([to_rgba(self.atom_colors[a] if self.atom_colors is not None and len(self.atom_colors)==len(elements) and self.atom_colors[a] is not None and np.array_equal(self.atom_colors[a],self.atom_colors[b]) else '#374e5b') for a,b in bonds]).reshape(-1,4)
        self.line_colors=np.concatenate([self.host_line_colors,np.repeat(bond_colors,3,axis=0)])
        self.line_widths=np.r_[self.host_line_widths,np.full(len(self.guest_segments),2.4)];self.stale=True
    def set_host_selection(self,indices):
        self.host_selected=set(indices)
        self.colors[:self.host_count]=[to_rgba('#fff000') if i in self.host_selected else c for i,c in enumerate(self.host_colors)]
        self.stale=True
    def set_isosurfaces(self,positive,negative,alpha=.45,normals=None):
        self.surface_style='solid'
        self.planes=np.concatenate([np.asarray(positive).reshape(-1,3,3),np.asarray(negative).reshape(-1,3,3)])
        self.plane_colors=np.array([to_rgba(ISOSURFACE_COLORS['positive'],alpha)]*len(positive)+[to_rgba(ISOSURFACE_COLORS['negative'],alpha)]*len(negative)).reshape(-1,4)
        from .render_mesh import triangle_normals
        self.plane_normals=triangle_normals(self.planes) if normals is None else np.asarray(normals);self.plane_vertex_colors=np.repeat(self.plane_colors[:,None,:],3,axis=1)
        self._combined_mesh=None;self.host_cache=None;self.stale=True
    def set_colored_surface(self,triangles,colors,normals=None,style='solid'):
        from .surface_mesh import vertex_rgba
        self.planes=np.asarray(triangles).reshape(-1,3,3)
        self.plane_vertex_colors=vertex_rgba(colors,len(self.planes)) if np.asarray(colors).ndim==3 else None
        self.plane_colors=np.asarray(colors).mean(axis=1) if self.plane_vertex_colors is not None else np.asarray(colors).reshape(-1,4)
        self.plane_normals=normals;self.surface_style=style;self._combined_mesh=None;self.host_cache=None;self.stale=True
    def set_cylinders(self,lines,radii,colors):
        from .render_mesh import cylinder_mesh
        self.cylinder_input=(np.asarray(lines).copy(),np.asarray(radii).copy(),np.asarray(colors).copy())
        key=(np.asarray(lines).tobytes(),np.asarray(radii).tobytes(),np.asarray(colors).tobytes())
        if key==self._cylinder_key:return
        self._cylinder_key=key;self.aux_tri,self.aux_colors,self.aux_normals=cylinder_mesh(lines,radii,colors);self._combined_mesh=None;self.host_cache=None;self.stale=True
    def set_geometry(self,elements,xyz,bonds,guest_elements=(),guest_xyz=None,guest_bonds=(),outlines=()):
        self.set_host(elements,xyz,bonds,outlines)
        self.set_guest(guest_elements,np.empty((0,3)) if guest_xyz is None else guest_xyz,guest_bonds)
    def project(self,xyz,matrix):
        if not len(xyz):return np.empty((0,2)),np.empty(0)
        x,y,z=proj3d.proj_transform(*xyz.T,matrix)
        return self.axes.transData.transform(np.column_stack([x,y])),z
    def draw(self,renderer):
        callback=getattr(self,'before_draw',None)
        if callback:callback()
        if not self.get_visible() or not len(self.xyz):return
        if self._combined_mesh is None:
            planes=np.r_[self.planes,self.aux_tri,self.dipole_tri,self.vector_tri];plane_colors=np.r_[self.plane_colors,self.aux_colors.mean(axis=1),self.dipole_colors.mean(axis=1),self.vector_colors.mean(axis=1)]
            plane_vertex_colors=None if not getattr(self,"front_surface_only",False) and self.plane_vertex_colors is None and not len(self.aux_tri) and not len(self.dipole_tri) and not len(self.vector_tri) else np.r_[np.repeat(self.plane_colors[:,None,:],3,axis=1) if self.plane_vertex_colors is None else self.plane_vertex_colors,self.aux_colors,self.dipole_colors,self.vector_colors]
            plane_normals=np.r_[np.zeros_like(self.planes) if self.plane_normals is None else self.plane_normals,self.aux_normals,self.dipole_normals,self.vector_normals]
            self._combined_mesh=(planes,plane_colors,plane_vertex_colors,plane_normals)
        planes,plane_colors,plane_vertex_colors,plane_normals=self._combined_mesh
        camera=getattr(self.axes,'_fglab_camera',None)
        if camera is not None:
            radii={'H':.26,'C':.37,'N':.34,'O':.33,'S':.4,'P':.4,'F':.32,'Cl':.39,'Br':.41,'I':.44}
            from .molecular_style import atom_radii
            world=atom_radii(self.host_elements+self.guest_elements,self.molecule_style,self.atom_scale)
            pixel=world*self.axes.bbox.height/(2*camera.half_height)
            self.sizes=np.pi*(np.maximum(pixel,1.2)/renderer.points_to_pixels(1))**2
            if self.molecule_style=='wire':self.sizes[:]=0
        matrix=self.axes.get_proj();key=(matrix.tobytes(),self.axes.bbox.bounds,renderer.points_to_pixels(1))
        if self.host_cache is None or self.host_cache[0]!=key:
            hp,hz=self.project(self.host_xyz,matrix);bp,bz=self.project(self.host_segments.reshape(-1,3),matrix)
            pp,pz=self.project(planes.reshape(-1,3),matrix)
            host_paths=[self.circle]*len(hp)+[Path(p) for p in bp.reshape(-1,2,2)]+[Path(np.r_[p,p[:1]]) for p in pp.reshape(-1,3,2)]
            self.host_cache=(key,hp,hz,bz.reshape(-1,2).mean(axis=1),pz.reshape(-1,3).mean(axis=1),host_paths,pp)
        _,hp,hz,bz,pz,host_paths,pp=self.host_cache
        gp,gz=self.project(self.guest_xyz,matrix);gbp,gbz=self.project(self.guest_segments.reshape(-1,3),matrix)
        paths=list(host_paths[:self.host_count])+[self.circle]*len(gp)+list(host_paths[self.host_count:self.host_count+len(bz)])+[Path(p) for p in gbp.reshape(-1,2,2)]+list(host_paths[self.host_count+len(bz):])
        depth=np.r_[hz,gz,bz,gbz.reshape(-1,2).mean(axis=1),pz]
        self.depth_order=np.argsort(depth,kind='stable')[::-1];n=len(paths);atoms=len(self.xyz)
        transforms=np.tile(np.eye(3),(n,1,1));radii=renderer.points_to_pixels(np.sqrt(self.sizes/np.pi))
        transforms[:atoms,0,0]=transforms[:atoms,1,1]=radii
        offsets=np.zeros((n,2));offsets[:atoms]=np.r_[hp,gp]
        faces=np.zeros((n,4));faces[:atoms]=self.colors;faces[atoms+len(self.segments):]=plane_colors
        edges=np.zeros((n,4));edges[:self.host_count]=to_rgba('#5b7885',.9);edges[self.host_count:atoms]=to_rgba('#203c4b');edges[atoms:atoms+len(self.segments)]=self.line_colors
        widths=np.r_[np.full(self.host_count,.2),np.full(atoms-self.host_count,.5),self.line_widths,np.zeros(len(pz))]
        if self.hide_hydrogens:
            hidden=np.flatnonzero(np.array(self.host_elements+self.guest_elements)=='H');faces[hidden]=0;edges[hidden]=0;widths[hidden]=0;self.sizes[hidden]=0
        if self.molecule_style=='wire':faces[:atoms]=0;edges[:atoms]=0;widths[:atoms]=0
        if self.molecule_style=='spacefill':edges[atoms:atoms+len(self.segments)]=0;widths[atoms:atoms+len(self.segments)]=0
        order=self.depth_order;gc=renderer.new_gc();gc.set_clip_rectangle(self.axes.bbox)
        first_surface=atoms+len(self.segments)
        if self.surface_style=='wireframe':
            wire_end=first_surface+len(plane_colors)-len(self.dipole_tri)-len(self.vector_tri)
            edges[first_surface:wire_end]=plane_colors[:wire_end-first_surface];widths[first_surface:wire_end]=.45;faces[first_surface:wire_end]=0
        try:
            if plane_vertex_colors is None or self.surface_style=='wireframe':
                renderer.draw_path_collection(gc,IdentityTransform(),[paths[i] for i in order],transforms[order],offsets[order],IdentityTransform(),faces[order],edges[order],widths[order],[(0,None)],np.ones(n,bool),[None],'screen')
            else:
                from .render_mesh import lit_colors
                colors=lit_colors(plane_vertex_colors,plane_normals,camera.rotation() if camera is not None else np.eye(3),getattr(self,'light_settings',None))
                projected=pp.reshape(-1,3,2)
                front=getattr(self,'front_surface_only',False) and len(self.planes)>0 and np.any(self.plane_colors[:,3]<.999)
                surface=(order>=first_surface).astype(np.uint8)
                if front:surface[order>=first_surface+len(self.planes)]=2
                starts=np.r_[0,np.flatnonzero(surface[1:]!=surface[:-1])+1,len(order)]
                if front:
                    from .surface_raster import front_layers,draw_layer
                    count=len(self.planes);z=self.project(self.planes.reshape(-1,3),matrix)[1].reshape(-1,3)
                    layers=front_layers(renderer,projected[:count],colors[:count],z,order,first_surface,starts)
                for a,b in zip(starts[:-1],starts[1:]):
                    ids=order[a:b]
                    if front and surface[a]==1:draw_layer(renderer,gc,layers.get(a))
                    elif surface[a]:
                        idx=ids-first_surface
                        if self.seamless_surface:
                            from .surface_raster import draw
                            draw(renderer,gc,projected[idx],colors[idx])
                        else:renderer.draw_gouraud_triangles(gc,projected[idx],colors[idx],IdentityTransform())
                    else:renderer.draw_path_collection(gc,IdentityTransform(),[paths[i] for i in ids],transforms[ids],offsets[ids],IdentityTransform(),faces[ids],edges[ids],widths[ids],[(0,None)],np.ones(len(ids),bool),[None],'screen')
        finally:gc.restore()
        self.stale=False
