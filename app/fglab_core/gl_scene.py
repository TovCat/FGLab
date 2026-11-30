"""Single OpenGL 3.3 Core scene backend; CPU rasterizer remains separate."""
import ctypes as ct
import time
from collections import OrderedDict
from contextlib import nullcontext
from functools import lru_cache
import numpy as np
from matplotlib.colors import to_rgba
from .scene import PALETTE
from .surface_colors import COLORS as ISOSURFACE_COLORS
from .camera import Camera,bounds_corners,pick_atom
from .gl_core import CoreGL,Resources,Program,attribute
from .gl_buffers import Mesh,Instances,Lines
from .gl_targets import Targets
from . import gl_shaders as S

@lru_cache(maxsize=3)
def unit_sphere(detail):
    theta=np.linspace(0,2*np.pi,detail*2+1);phi=np.linspace(0,np.pi,detail+1)
    p=np.stack(np.broadcast_arrays(np.sin(phi)[:,None]*np.cos(theta)[None,:],
        np.sin(phi)[:,None]*np.sin(theta)[None,:],np.cos(phi)[:,None]+np.zeros_like(theta)[None,:]),axis=-1)
    triangles=np.concatenate([np.stack([p[:-1,:-1],p[1:,:-1],p[1:,1:]],axis=2).reshape(-1,3,3),
                              np.stack([p[:-1,:-1],p[1:,1:],p[:-1,1:]],axis=2).reshape(-1,3,3)])
    area=np.linalg.norm(np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0]),axis=1)
    return triangles[area>1e-12].reshape(-1,3)

def sphere_mesh(elements,xyz,selected=(),detail=24,mode='ball_stick',scale=1.,atom_colors=None):
    triangles=unit_sphere(detail);selected=set(selected)
    radii={'H':.26,'C':.37,'N':.34,'O':.33,'S':.4,'P':.4,'F':.32,'Cl':.39,'Br':.41,'I':.44}
    if not len(xyz):return np.empty((0,3),np.float32),np.empty((0,4),np.float32),np.empty((0,3),np.float32)
    from .molecular_style import atom_radii
    radius=atom_radii(elements,mode,scale)
    vertices=(np.asarray(xyz)[:,None,:]+triangles[None,:,:]*radius[:,None,None]).reshape(-1,3)
    colors=np.repeat(np.array([to_rgba('#fff000' if i in selected else (atom_colors[i] if atom_colors is not None and atom_colors[i] is not None else PALETTE.get(e,'#a174c2'))) for i,e in enumerate(elements)]),len(triangles),axis=0)
    return np.asarray(vertices,np.float32),np.asarray(colors,np.float32),np.tile(triangles,(len(xyz),1)).astype(np.float32)

class OpenGLScene:
    def __init__(self,gl,current=None,resolver=None):
        self.gl=CoreGL(gl,current,resolver=resolver);g=self.gl;self.resources=Resources(g);self.programs=[];self._bases={};self._part_cache={};self._host_group=self._guest_group=None;self._parts=[];self._closed=False;self.diagnostics=None;self.targets=None
        self.camera=Camera();self.pose=np.eye(4,dtype=np.float32);self.width=self.height=1
        self.host_elements=[];self.guest_elements=[];self.host_xyz=np.empty((0,3));self.guest_xyz=np.empty((0,3));self.host_selected=[];self.selected=[];self.outlines=[]
        self.bond_detail=12;self.render_scale=1.;self._surface_prepared=None;self.molecule_style='ball_stick';self.atom_scale=1.;self.hide_hydrogens=False;self.atom_colors=None;self.sphere_detail=24;self.hide_axes=False;self.numbering=False;self.selection_labels=True;self.label_cache=OrderedDict()
        self.host=self.guest=None;self._host_key=self._guest_key=None;self.host_builds=self.guest_builds=self.primitive_builds=self.surface_builds=self.opaque_builds=self.surface_sorts=self.preparation_finishes=0;self._pending_preparation=True
        self.bounds=self._guest_bounds=self._iso_bounds=self._mesh_bounds=self._cylinder_bounds=np.empty((0,3));self._custom_mesh=None;self.custom_normals=None;self.surface_style='solid';self.isosurfaces=[];self.iso_normals=None;self._surface_data=None;self._surface_style=None;self._surface_dirty=True;self._surface_normal_id=None
        self.dipole=None;self.vector_mesh=None;self.world_lines=None;self.world_labels=[];self._vector_key=self._dipole_key=None
        from .antialias import AdaptiveAA
        self.aa=AdaptiveAA();self.renderer=g.string(0x1f01);self._timer=0;self._query_pending=False;self._frames=0
        try:
            from .gl_diagnostics import Diagnostics
            self.diagnostics=Diagnostics(g)
            for vertex,fragment,geometry in [(S.MESH_VERTEX,S.FRAGMENT,None),(S.INSTANCE_VERTEX,S.FRAGMENT,None),(S.LINE_VERTEX,S.FRAGMENT,S.LINE_GEOMETRY),(S.SCREEN_VERTEX,S.COMPOSITE,None),(S.LABEL_VERTEX,S.LABEL_FRAGMENT,None)]:self.programs.append(Program(g,vertex,fragment,geometry))
            self.mesh_program,self.instance_program,self.line_program,self.composite_program,self.label_program=self.programs
            self.empty_vao=self.resources.new('VertexArrays');self.label_vao=self.resources.new('VertexArrays');self.label_vbo=self.resources.new('Buffers');self._timer=self.resources.new('Queries')
            self.surface_opaque=Mesh(self.resources);self.surface_transparent=Mesh(self.resources);self.vector_gpu=Mesh(self.resources);self.dipole_gpu=Mesh(self.resources);self.lines_gpu=Lines(self.resources);self.wire_gpu=Lines(self.resources);self.leader_gpu=Lines(self.resources)
            self.targets=Targets(self.resources);self._network=None;self._selection=None
            g.glEnable(0x0b71);g.glDepthFunc(0x0203);g.check('initialization');self.diagnostics.stage('shaders and resources initialized')
        except Exception:self.close();raise
    def _guard(self):
        self.gl.check_owner()
        if self._closed:raise RuntimeError('OpenGL-сцена уже закрыта.')
    def _base(self,kind,detail):
        key=(kind,detail)
        if key not in self._bases:
            if kind=='sphere':xyz=norm=np.asarray(unit_sphere(detail),np.float32)
            else:
                from .render_mesh import cylinder_mesh
                t,_,n=cylinder_mesh([[[0,0,0],[0,0,1]]],[1.],[[1,1,1,1]],detail=detail);xyz=t.reshape(-1,3);norm=n.reshape(-1,3)
            # Admission can be denied before any GPU handles are allocated.
            packet=Mesh.prepare(xyz,np.ones((len(xyz),4),np.float32),norm)
            base=Mesh(self.resources);base.upload_prepared(packet);self._bases[key]=base;self.primitive_builds+=1
        return self._bases[key]
    def _release_group(self,group):
        if group:
            for item in group:item.close()
    def _molecule(self,group,elements,xyz,bonds,selected=(),host=False):
        from .molecular_style import atom_radii
        xyz=np.asarray(xyz,float).reshape(-1,3);bonds=np.asarray(bonds,int).reshape(-1,2)
        if len(elements)!=len(xyz) or not np.isfinite(xyz).all() or (len(bonds) and (np.min(bonds)<0 or np.max(bonds)>=len(xyz))):raise ValueError('Некорректная молекулярная геометрия OpenGL.')
        sphere=self._base('sphere',self.sphere_detail);cylinder=self._base('cylinder',self.bond_detail)
        if group is None or group[0].base is not sphere or group[1].base is not cylinder:
            self._release_group(group);group=(Instances(self.resources,sphere),Instances(self.resources,cylinder))
        colors=self.atom_colors if self.atom_colors is not None and len(self.atom_colors)==len(xyz) else None;selected=set(selected);ids=[i for i,e in enumerate(elements) if not self.hide_hydrogens or e!='H'] if self.molecule_style!='wire' else []
        radius=atom_radii(elements,self.molecule_style,self.atom_scale);mat=np.tile(np.eye(4,dtype=np.float32),(len(ids),1,1))
        if ids:mat[:,:3,:3]*=radius[ids,None,None];mat[:,:3,3]=xyz[ids]
        rgba=np.array([to_rgba('#fff000' if i in selected else colors[i] if colors is not None and colors[i] is not None else PALETTE.get(elements[i],'#a174c2')) for i in ids]).reshape(-1,4);group[0].update(mat,rgba)
        if self.molecule_style=='spacefill':bonds=np.empty((0,2),int)
        if self.hide_hydrogens and len(bonds):bonds=bonds[np.all(np.asarray(elements)[bonds]!='H',axis=1)]
        bondcolors=np.array([to_rgba(colors[a] if colors is not None and colors[a] is not None and np.array_equal(colors[a],colors[b]) else '#849fa7' if host else '#374e5b') for a,b in bonds]).reshape(-1,4)
        self._cylinders(group[1],xyz[bonds],np.full(len(bonds),.025 if self.molecule_style=='wire' else .035 if host else .055),bondcolors)
        return group
    @staticmethod
    def _cylinders(batch,lines,radii,colors):
        lines=np.asarray(lines,float).reshape(-1,2,3);radii=np.asarray(radii,float);colors=np.asarray(colors,float).reshape(-1,4)
        if radii.shape!=(len(lines),) or len(colors)!=len(lines) or not np.isfinite(lines).all() or not np.isfinite(radii).all() or np.any(radii<0):raise ValueError('Некорректные цилиндры OpenGL.')
        axis=lines[:,1]-lines[:,0];length=np.linalg.norm(axis,axis=1);valid=(length>1e-10)&(radii>0);axis=axis[valid];length=length[valid];radii=radii[valid];direction=axis/length[:,None]
        ref=np.tile([0.,0.,1.],(len(axis),1));ref[abs(direction[:,2])>=.9]=[0,1,0];u=np.cross(direction,ref);u/=np.maximum(np.linalg.norm(u,axis=1)[:,None],1e-30);v=np.cross(direction,u)
        mat=np.tile(np.eye(4,dtype=np.float32),(len(axis),1,1));mat[:,:3,0]=u*radii[:,None];mat[:,:3,1]=v*radii[:,None];mat[:,:3,2]=axis;mat[:,:3,3]=lines[valid,0];batch.update(mat,colors[valid])
    def set_host(self,elements,xyz,bonds,outlines=()):
        self._guard();self.host_bonds=np.asarray(bonds,int).reshape(-1,2).copy();self._host_group=self._molecule(self._host_group,elements,xyz,bonds,host=True);self.host=True;self.host_xyz=np.asarray(xyz,float).reshape(-1,3).copy();self.host_elements=list(elements);self.host_selected=[];self.outlines=list(outlines);self.host_builds+=1;self._pending_preparation=True
        self.bounds=bounds_corners(np.vstack([self.host_xyz,*[b for b,c in outlines]])) if len(xyz) or outlines else np.empty((0,3))
    def set_guest(self,elements,xyz,bonds,selected=()):
        self._guard();self.guest_bonds=np.asarray(bonds,int).reshape(-1,2).copy();self.part_inputs=[]
        for group,pose in self._part_cache.values():self._release_group(group)
        self._part_cache.clear();self._parts=[];self._guest_group=self._molecule(self._guest_group,elements,xyz,bonds,selected);self.guest=True;self.guest_elements=list(elements);self.guest_xyz=np.asarray(xyz,float).reshape(-1,3).copy();self.selected=list(selected);self._guest_bounds=bounds_corners(self.guest_xyz);self.guest_builds+=1;self._pending_preparation=True
    def set_guest_parts(self,parts,selected=()):
        self._guard();self.part_inputs=[(list(e),np.asarray(x).copy(),np.asarray(b,int).reshape(-1,2).copy(),np.asarray(p).copy()) for e,x,b,p in parts];self._release_group(self._guest_group);self._guest_group=None;self.guest=None;self._parts=[];world=[];offset=0;self.guest_elements=[];active=set()
        for slot,(elements,xyz,bonds,pose) in enumerate(parts):
            old=self._part_cache.get(slot);group=self._molecule(old[0] if old else None,elements,xyz,bonds,[i-offset for i in selected if offset<=i<offset+len(xyz)])
            pose=np.asarray(pose,np.float32)
            if pose.shape!=(4,4) or not np.isfinite(pose).all():raise ValueError('Некорректная поза фрагмента.')
            self._part_cache[slot]=(group,pose);self._parts.append((group,pose));active.add(slot);world.append(np.asarray(xyz)@pose[:3,:3].T+pose[:3,3]);self.guest_elements.extend(elements);offset+=len(xyz)
        for slot in set(self._part_cache)-active:self._release_group(self._part_cache.pop(slot)[0])
        self.guest_xyz=np.vstack(world) if world else np.empty((0,3));self.selected=list(selected);self.pose=np.eye(4,dtype=np.float32);self._guest_bounds=bounds_corners(self.guest_xyz);self._pending_preparation=True
    def project_guest(self):return self.camera.project(self.guest_xyz@self.pose[:3,:3].T+self.pose[:3,3],self.width,self.height)
    def pick_atom(self,x,y):return pick_atom(self.camera,self.guest_xyz@self.pose[:3,:3].T+self.pose[:3,3],x,y,self.width,self.height)
    def set_isosurfaces(self,positive,negative,alpha=.45,normals=None):
        self._guard();self.isosurfaces=[(np.ascontiguousarray(p,np.float32).reshape(-1,3,3),to_rgba(color,alpha)) for p,color in ((positive,ISOSURFACE_COLORS['positive']),(negative,ISOSURFACE_COLORS['negative']))];self.iso_normals=None if normals is None else np.asarray(normals,np.float32).reshape(-1,3,3);self._iso_bounds=bounds_corners(np.concatenate([t.reshape(-1,3) for t,c in self.isosurfaces]));self._surface_data=None;self.invalidate_surface_list()
    @property
    def custom_mesh(self):return self._custom_mesh
    @custom_mesh.setter
    def custom_mesh(self,value):
        self._custom_mesh=None if value is None else (np.ascontiguousarray(value[0],np.float32).reshape(-1,3,3),np.ascontiguousarray(value[1],np.float32));self.custom_normals=None;self.surface_style='solid';self._mesh_bounds=np.empty((0,3)) if value is None else bounds_corners(self._custom_mesh[0].reshape(-1,3));self._surface_data=None;self.invalidate_surface_list()
    def invalidate_surface_list(self):self._surface_prepared=None;self._surface_dirty=True;self._pending_preparation=True
    def surface_arrays(self):
        from .surface_mesh import vertex_rgba
        from .render_mesh import triangle_normals
        if self._surface_data is None or self._surface_style!=self.surface_style or self._surface_normal_id!=id(self.custom_normals):
            self._surface_style=self.surface_style;self._surface_normal_id=id(self.custom_normals);tri=[];col=[];normal=[];start=0
            for t,c in self.isosurfaces:
                if not len(t):continue
                tri.append(t);col.append(np.tile(c,(len(t),3,1)));normal.append(triangle_normals(t) if self.iso_normals is None else self.iso_normals[start:start+len(t)]);start+=len(t)
            if self.custom_mesh is not None and self.surface_style!='wireframe':
                t,c=self.custom_mesh;tri.append(t);col.append(vertex_rgba(c,len(t)));normal.append(triangle_normals(t) if self.custom_normals is None else np.asarray(self.custom_normals))
            t=np.concatenate(tri) if tri else np.empty((0,3,3),np.float32);c=np.concatenate(col) if col else np.empty((0,3,4),np.float32);n=np.concatenate(normal) if normal else np.empty((0,3,3),np.float32)
            if n.shape!=t.shape:raise ValueError('Несогласованные нормали изоповерхности.')
            self._surface_data=(t,c,n,np.all(c[...,3]>=.999,axis=1));self._surface_dirty=True;self.surface_builds+=1
        return self._surface_data
    def _prepare_surfaces(self):
        t,c,n,opaque=self.surface_arrays()
        changed=self._surface_dirty
        if changed:
            for slot,(batch,mask) in enumerate(((self.surface_opaque,opaque),(self.surface_transparent,~opaque))):
                if self._surface_prepared is not None:batch.upload_prepared(self._surface_prepared[slot])
                else:batch.update(t[mask].reshape(-1,3),c[mask].reshape(-1,4),n[mask].reshape(-1,3))
            self._surface_dirty=False;self.opaque_builds+=1
        if changed and self.custom_mesh is not None and self.surface_style=='wireframe':
            from .surface_mesh import vertex_rgba
            t,c=self.custom_mesh;c=vertex_rgba(c,len(t));edges=np.array([0,1,1,2,2,0]);self.wire_gpu.update(t[:,edges].reshape(-1,2,3),c[:,edges].reshape(-1,2,4),np.full(len(t)*3,.7*self.render_scale))
        elif self.custom_mesh is None or self.surface_style!='wireframe':self.wire_gpu.count=0
    def set_cylinders(self,lines,radii,colors):
        self._guard();self.cylinder_input=(np.asarray(lines).reshape(-1,2,3).copy(),np.asarray(radii).copy(),np.asarray(colors).reshape(-1,4).copy())
        if self._network is None:self._network=Instances(self.resources,self._base('cylinder',24))
        self._cylinders(self._network,lines,radii,colors);self._cylinder_radius=float(np.max(radii)) if len(radii) else 0.;self._cylinder_bounds=bounds_corners(np.asarray(lines).reshape(-1,3));self._pending_preparation=True
    def _matrices(self):
        bounds=[self.bounds,self._guest_bounds@self.pose[:3,:3].T+self.pose[:3,3],self._iso_bounds,self._mesh_bounds,self._cylinder_bounds]
        if self.dipole is not None:bounds.append(np.asarray(self.dipole))
        if self.world_lines is not None:bounds.append(np.asarray(self.world_lines[0]).reshape(-1,3))
        if self.vector_mesh is not None:bounds.append(np.asarray(self.vector_mesh[0]).reshape(-1,3))
        from .molecular_style import atom_radii
        radius=max(float(np.max(atom_radii(e,self.molecule_style,self.atom_scale))) if e else 0. for e in (self.host_elements,self.guest_elements));radius=max(radius,getattr(self,'_cylinder_radius',0.))
        b=np.concatenate(bounds);c=self.camera;c.update_depth(b);c.distance+=max(0.,radius-1.)
        z=(b-c.center)@c.rotation()[2]-c.distance if len(b) else np.array([-c.distance-10,-c.distance+10]);margin=max(.5,radius+.05,float(np.ptp(z))*.02);near=max(.001,float(-z.max()-margin));far=max(near+1,float(-z.min()+margin));self.depth_range=(near,far)
        hh=c.half_height;hw=hh*self.width/self.height;p=np.diag([1/hw,1/hh,-2/(far-near),1]).astype(np.float32);p[2,3]=-(far+near)/(far-near);return p,c.matrix()
    def _model(self,program,model):
        program.matrix('model',model)
        if program is not self.line_program:
            normal=np.eye(4);normal[:3,:3]=np.linalg.inv((self.view@model)[:3,:3]).T;program.matrix('normal_model',normal)
    def _program(self,program,model,pass_kind,line=False):
        program.use();program.matrix('projection',self.projection);program.matrix('view',self.view);self._model(program,model);program.integer('pass_kind',pass_kind);program.integer('line_mode',int(line));light=getattr(self,'light_settings',{});program.vector('light_direction',light.get('direction',[.35,.45,1.]));program.scalar('ambient_strength',light.get('ambient',.55));program.scalar('diffuse_strength',.45*light.get('brightness',1.))
        if line:program.pair('viewport',self.width,self.height)
    @staticmethod
    def _drawing(batch,kind):
        return batch is not None and batch.count and (batch.has_opaque if kind==0 else batch.has_transparent)
    def _pass(self,kind):
        identity=np.eye(4,dtype=np.float32)
        drawing=self._drawing
        # Skip entire shader families if the pass would submit no primitives.
        groups=[(self._host_group,identity)]
        if self._parts:groups.extend(self._parts)
        elif self._guest_group:groups.append((self._guest_group,self.pose))
        groups.append(((self._network,self._selection),identity))
        active=[([b for b in group if drawing(b,kind)],pose) for group,pose in groups if group]
        active=[(b,pose) for b,pose in active if b]
        if active:
            first,*rest=active
            self._program(self.instance_program,first[1],kind)
            for batch in first[0]:batch.draw(kind)
            for batches,pose in rest:
                self._model(self.instance_program,pose)
                for batch in batches:batch.draw(kind)
        meshes=(self.surface_opaque,self.surface_transparent,self.vector_gpu,self.dipole_gpu)
        meshes=[b for b in meshes if drawing(b,kind)]
        if meshes:
            self._program(self.mesh_program,identity,kind)
            for batch in meshes:batch.draw(kind)
        if self.lines_gpu.count or self.wire_gpu.count:
            self._program(self.line_program,identity,kind,True);self.lines_gpu.draw(kind)
            if self.wire_gpu.count:
                # Only a true mesh overlay gets a small depth bias. No global offset.
                self.gl.glEnable(0x8037);self.gl.glPolygonOffset(-1,-1);self.wire_gpu.draw(kind);self.gl.glDisable(0x8037)

    def _measure(self,name):
        hook=getattr(self,'measure',None)
        return hook('gl_cpu_render',name) if hook is not None else nullcontext()

    def _blank(self,output_fbo):
        # A blank opaque viewport has no edges to multisample. Keep the AA
        # policy intact for the next real scene. Only Qt's resolved FBO opts in.
        g=self.gl
        g.glBindFramebuffer(0x8d40,output_fbo)
        g.glViewport(0,0,self.width,self.height)
        g.glDisable(0x0b71);g.glDisable(0x0be2)
        g.glColorMask(1,1,1,1);g.glClearColor(1,1,1,1);g.glClear(0x4000)
        self._read_fbo=output_fbo;g.check('blank frame')
        self._pending_preparation=False;self.aa.actual=0
        self.diagnostics.stage('blank frame cleared',framebuffer=None,depth_format=None,
                               gpu_bytes_estimate=self.resources.bytes)
    @property
    def vector_mesh(self):return self._vector_mesh
    @vector_mesh.setter
    def vector_mesh(self,value):
        if value is not getattr(self,'_vector_mesh',None):self._vector_dirty=True
        self._vector_mesh=value
    def _prepare_dynamic(self):
        if self.vector_mesh is not None and getattr(self,'_vector_dirty',True):
            v,c,n=self.vector_mesh;self.vector_gpu.update(np.asarray(v).reshape(-1,3),np.asarray(c).reshape(-1,4),np.asarray(n).reshape(-1,3));self._vector_dirty=False
        elif self.vector_mesh is None:self.vector_gpu.count=0
        if self.dipole is not None:
            key=np.asarray(self.dipole).tobytes()
            if key!=self._dipole_key:
                from .dipole_display import mesh
                v,c,n=mesh(self.dipole);self.dipole_gpu.update(v.reshape(-1,3),c.reshape(-1,4),n.reshape(-1,3));self._dipole_key=key
        else:self.dipole_gpu.count=0;self._dipole_key=None
        lines=[];colors=[];widths=[]
        if self.world_lines is not None:
            a,b,c=self.world_lines;lines.extend(a);colors.extend(b);widths.extend(np.asarray(c)*self.render_scale)
        for border,color in self.outlines:
            p=np.asarray(border);segments=np.stack((p[:-1],p[1:]),axis=1);lines.extend(segments);colors.extend([to_rgba(color)]*len(segments));widths.extend([1.5*self.render_scale]*len(segments))
        self.lines_gpu.update(np.asarray(lines).reshape(-1,2,3),np.asarray(colors).reshape(-1,4),np.asarray(widths))
        ids=np.asarray(self.host_selected,int);ids=ids[(ids>=0)&(ids<len(self.host_xyz))]
        if self.hide_hydrogens:ids=ids[np.asarray(self.host_elements)[ids]!='H']
        if len(ids):
            if self._selection is None:self._selection=Instances(self.resources,self._base('sphere',12))
            m=np.tile(np.eye(4),(len(ids),1,1));m[:,:3,:3]*=8*self.render_scale*self.camera.half_height/self.height;m[:,:3,3]=self.host_xyz[ids];self._selection.update(m,np.tile(to_rgba('#fff000'),(len(ids),1)))
        elif self._selection:self._selection.count=0
    def draw(self,width,height,output_fbo=0,*,resolved_blank=False):
        self._guard();start=time.perf_counter();self.width=max(1,int(width));self.height=max(1,int(height));g=self.gl
        callback=getattr(self,'before_draw',None)
        if callback:callback()
        self._guard()
        self.diagnostics.stage('CPU scene prepared')
        if resolved_blank and output_fbo and not (
            len(self.host_xyz) or len(self.guest_xyz) or self.isosurfaces or self.custom_mesh is not None
            or self.dipole is not None or self.vector_mesh is not None or self.world_lines is not None
            or self.outlines or self.world_labels or (self._network and self._network.count)
        ):
            with self._measure('OpenGLScene.clear_empty'):
                self._blank(output_fbo)
            return
        with self._measure('OpenGLScene.prepare_drawables'):
            self._prepare_surfaces();self._prepare_dynamic();self.projection,self.view=self._matrices()
        self.aa.cap(self.targets.maximum)
        batches=[self.surface_transparent,self.vector_gpu,self.dipole_gpu,self._network,self._selection]
        for group in (self._host_group,self._guest_group,*[g for g,p in self._parts]):
            if group:batches.extend(group)
        transparent=bool(self.lines_gpu.count or self.wire_gpu.count or any(b is not None and b.count and getattr(b,'has_transparent',False) for b in batches))
        with self._measure('OpenGLScene.ensure_targets'):
            try:changed=self.targets.ensure(self.width,self.height,self.aa.level or 1,transparent,restore_fbo=output_fbo)
            except (MemoryError,OSError,ValueError) as error:
                if not self.aa.level:raise
                self.aa.fail(error);changed=self.targets.ensure(self.width,self.height,1,transparent,restore_fbo=output_fbo)
        if changed:self.aa.reset_timing()
        if self.aa.level and self.aa.level<self.aa.requested and self.aa.reason.startswith('Автоматически') and self.targets.shape[2]>self.aa.level:
            self.aa.level=0;self.aa.actual=0;self.aa.reason='Автоматически выключено: меньшая кратность недоступна';self.targets.ensure(self.width,self.height,1,transparent,restore_fbo=output_fbo)
        self.aa.actual=self.targets.shape[2] if self.aa.level else 0;self.diagnostics.stage('GPU buffers uploaded',framebuffer=self.targets.shape,depth_format='DEPTH_COMPONENT24',near_far=self.depth_range,gpu_bytes_estimate=self.resources.bytes)
        # Nonblocking timer query: never glFinish / blocking query-result reads.
        if self._query_pending:
            ready=ct.c_int();g.glGetQueryObjectiv(self._timer,0x8867,ct.byref(ready))
            if ready.value:
                ns=ct.c_uint64();g.glGetQueryObjectui64v(self._timer,0x8866,ct.byref(ns));self.aa.observe(ns.value/1e6);self.diagnostics.info['gpu_render_ms']=ns.value/1e6;self._query_pending=False
        measure=not self._query_pending and self._frames%4==0
        if measure:g.glBeginQuery(0x88bf,self._timer)
        try:
            with self._measure('OpenGLScene.opaque_pass'):
                g.glViewport(0,0,self.width,self.height);self.targets.opaque();self._pass(0)
            self.diagnostics.stage('opaque pass submitted')
            if transparent:
                if getattr(self,'front_surface_only',False) and self.surface_transparent.count:
                    # Share the nearest shell depth between both OIT attachments.
                    g.glColorMask(0,0,0,0)
                    try:
                        self._program(self.mesh_program,np.eye(4,dtype=np.float32),1)
                        self.surface_transparent.draw(1)
                    finally:g.glColorMask(1,1,1,1)
                for kind in (1,2):self.targets.transparent(kind);self._pass(kind)
            self.diagnostics.stage('OIT passes submitted')
            with self._measure('OpenGLScene.resolve'):
                self.targets.composite(self.composite_program,self.empty_vao,output_fbo)
            self._read_fbo=output_fbo
            if not getattr(self,'hide_annotations',False):self.annotations();self.world_annotations()
        finally:
            if measure:g.glEndQuery(0x88bf);self._query_pending=True
        g.glBindVertexArray(0);g.glUseProgram(0);g.check('frame');self._pending_preparation=False;self._frames+=1;self.aa.frames+=1;self.diagnostics.frame((time.perf_counter()-start)*1000,self.resources,triangles=(self.surface_opaque.count+self.surface_transparent.count)//3)
    def _label(self,key,image,x,y):
        g=self.gl;r=self.resources;h,w=image.shape[:2]
        if key not in self.label_cache:
            image=np.ascontiguousarray(image,np.uint8)
            if max(w,h)>self.targets.max_size or image.shape!=(h,w,4):raise ValueError('Некорректная текстура подписи.')
            size=image.nbytes;r.reserve(size);t=r.new('Textures');g.glBindTexture(0x0de1,t);g.glPixelStorei(0x0cf5,1);g.glTexImage2D(0x0de1,0,0x8058,w,h,0,0x1908,0x1401,image.ctypes.data);g.glTexParameteri(0x0de1,0x2801,0x2601);g.glTexParameteri(0x0de1,0x2800,0x2601);g.check('label texture');r.external+=size;self.label_cache[key]=(t,w,h,size)
            while len(self.label_cache)>256:
                _,(old,_,_,n)=self.label_cache.popitem(last=False);r.delete('Textures',old);r.external-=n
        self.label_cache.move_to_end(key);t,w,h,_=self.label_cache[key];x-=w/2;y=self.height-y-h/2
        a=np.array([[x,y,0,0],[x+w,y,1,0],[x+w,y+h,1,1],[x,y,0,0],[x+w,y+h,1,1],[x,y+h,0,1]],np.float32);r.buffer(self.label_vbo,0x8892,a);g.glBindVertexArray(self.label_vao);g.glBindBuffer(0x8892,self.label_vbo);attribute(g,0,2,16,0);attribute(g,1,2,16,8);p=self.label_program;p.use();p.pair('viewport',self.width,self.height);p.integer('image',0);g.glActiveTexture(0x84c0);g.glBindTexture(0x0de1,t);g.glDisable(0x0b71);g.glEnable(0x0be2);g.glBlendFunc(0x0302,0x0303);g.glDrawArrays(4,0,6)
    def annotations(self):
        from .annotations import visible_labels,font_image,label_positions,label_candidates
        if not self.numbering and (not self.selected or not self.selection_labels):return
        pixels,depth=self.project_guest();indices=list(range(len(pixels))) if self.numbering else self.selected
        if self.hide_hydrogens:indices=[i for i in indices if self.guest_elements[i]!='H']
        radii=np.full(len(pixels),self.height*.37/(2*self.camera.half_height))
        if self.hide_hydrogens:radii[np.asarray(self.guest_elements)=='H']=0
        visible=visible_labels(pixels,depth,radii,label_candidates(pixels,indices,self.width,self.height,selected=self.selected));images={i:font_image(str(i+1),i in self.selected) for i in visible};positions=label_positions(pixels,visible,{i:(images[i].shape[1],images[i].shape[0]) for i in visible})
        leaders=[]
        for i in visible:
            if np.linalg.norm(positions[i]-pixels[i])>8:leaders.append([[pixels[i,0],self.height-pixels[i,1],0],[positions[i][0],self.height-positions[i][1],0]])
        if leaders:
            self.leader_gpu.update(leaders,np.tile(to_rgba('#8399a4'),(len(leaders),1)),np.ones(len(leaders)));p=self.line_program;p.use();projection=np.diag([2/self.width,2/self.height,1,1]);projection[:2,3]=-1;p.matrix('projection',projection);p.matrix('view',np.eye(4));p.matrix('model',np.eye(4));p.integer('line_mode',1);p.integer('pass_kind',3);p.pair('viewport',self.width,self.height);self.gl.glDisable(0x0b71);self.gl.glEnable(0x0be2);self.gl.glBlendFunc(0x0302,0x0303);self.leader_gpu.draw()
        for i in visible:
            x,y=positions[i];h,w=images[i].shape[:2]
            if x-w/2>=0 and y-h/2>=0 and x+w/2<=self.width and y+h/2<=self.height:self._label(('atom',i,i in self.selected),images[i],x,y)
    def world_annotations(self):
        from .annotations import font_image
        for point,name,color in self.world_labels:
            p,_=self.camera.project(np.asarray([point]),self.width,self.height);x,y=p[0]
            if 0<=x<self.width and 0<=y<self.height:
                image=font_image(name);self._label(('world',name),image,x+3+image.shape[1]/2,y-3-image.shape[0]/2)
    def pixels(self):
        self._guard();g=self.gl;pixels=np.empty((self.height,self.width,4),np.uint8);g.glBindFramebuffer(0x8d40,getattr(self,'_read_fbo',0));g.glPixelStorei(0x0d05,1);g.glReadPixels(0,0,self.width,self.height,0x1908,0x1401,pixels.ctypes.data);g.check('readback');return pixels[::-1].copy()
    def close(self):
        if self._closed:return
        self._guard();self._closed=True;self.aa.close()
        if self.targets:self.targets.release()
        for p in self.programs:p.close()
        self.resources.close();self._part_cache.clear();self._parts=[];self._bases.clear();self.label_cache.clear()
        if self.diagnostics:self.diagnostics.close()
    def context_deleted(self):
        # DestroyWindow can invalidate the DC before Tk's Destroy binding runs.
        # WGL context deletion releases its GL namespace without a drawable.
        self._closed=True;self.aa.close();self.resources.context_deleted()
        if self.diagnostics and not self.diagnostics.stream.closed:self.diagnostics.close()
