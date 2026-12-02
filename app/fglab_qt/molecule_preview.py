"""Native molecular-view contracts over the single shared Qt scene backend."""
import numpy as np
from PySide6.QtCore import Qt,Signal,QEvent,QTimer
from PySide6.QtWidgets import QWidget,QLabel,QVBoxLayout,QFileDialog
from shiboken6 import isValid
from fglab_core.scene import MolecularScene
from fglab_core.scene_snapshot import capture
from fglab_qt.scene_viewport import SceneViewport
from fglab_qt.workers import LatestWorker
from fglab_core.scene_snapshot import prepare
from .qt_state import field

class MoleculePreview(QWidget):
    framePrepared=Signal()
    def __init__(self,parent,app,compact_toolbar=False,toolbar_parent=None,external_view=None):
        super().__init__(parent);self.app=app;self._drawing_source=0;self.gl_view=None;self.molecule=None;self.origin=np.zeros(3);self.xyz=np.empty((0,3));self.bonds=np.empty((0,2),int);self.scene=MolecularScene();self.selected=[];self.groups={};self.parts=None;self.surface_probe=None;self.iso=None;self.colored_surface=None;self.surface_normals=None;self.surface_scalar=None;self.surface_style='solid';self.surface_display='transparent';self.surface_alpha=.65;self.surface_blur=0.;self.molecule_style='ball_stick';self.atom_scale=1.;self.hide_hydrogens=False;self.atom_colors=None;self.dipole=None;self.vector_mesh=None;self.world_lines=None;self.world_labels=[];self.extra_world_lines=None;self.extra_world_labels=[];self.network_layer=None;self.network_radius_scale=1.;self.network_component='total_kjmol';self.show_crystal_axes=False;self.crystal_context=None;self.crystal_provider=None;self.crystal_scope={'scope':'molecule','repeats':[1,1,1],'radius':8.};self.visible_instances=[];self.picking=False;self.on_pick=None;self.on_drag=None;self.on_rotate=None;self.on_view_key=None;self.potential_provider=None;self.drawing_extras=None;self.information_provider=None;self.network_information_provider=None;self.network_parameters_provider=None;self.iso_provider=None;self.hirshfeld_active=False;self.seamless_surfaces=False;self.uniform_surface_phase=None;self.selection_labels=True
        self.numbering=field(False,self);self.numbering.changed.connect(lambda *args:self.redraw());self.view=external_view if external_view is not None else SceneViewport(self,getattr(app,'preferences',{}));QVBoxLayout(self).setContentsMargins(0,0,0,0);
        if external_view is None:self.layout().addWidget(self.view)
        self._snapshot_timer=QTimer(self);self._snapshot_timer.setSingleShot(True)
        self._snapshot_timer.timeout.connect(self._capture_latest);self._snapshot_wait=0
        self._external_active=True;self._external_callbacks=None;self._render_enabled=True;self._render_dirty=False
        if external_view is not None:self._external_callbacks=(self.view.drawing_requested,self.view.export_requested,self.view.fit_callback,self.view.toolbar.set_view,self.view.input.on_drag,self.view.input.on_rotate,self.view.input.on_focus)
        self.external_view=external_view;self.plot=self.view;self.camera=self.view.camera;self.toolbar=self.view.toolbar;self.hint=QLabel(self);self.hint.hide();self.view.scene_picker=True;self.view.sceneClicked.connect(self.pick_gl);self.view.framePrepared.connect(self.framePrepared);self.view.drawing_requested=self.drawing;self.view.export_requested=self.save_png;self.worker=LatestWorker(self);self.worker.ready.connect(self._prepared);self.worker.failed.connect(self._snapshot_failed);self.crystal_reader=LatestWorker(self);self.crystal_reader.ready.connect(self._crystal_ready);self.crystal_reader.failed.connect(lambda error:self.app.log('Кристалл: '+str(error)));self._crystal_signature=None;self._revision=0;self.numbering.set(self.view.numbering);self.view.numberingChanged.connect(self.numbering.set);self.view.input.on_drag=self.geometry_drag;self.view.input.on_rotate=self.geometry_rotate;self.view.input.on_focus=self.focus_at;self.view.installEventFilter(self)
        if self.view.gl:self.view.gl.installEventFilter(self)
        self.view.fit_callback=self.fit_view;self.toolbar.set_view=self.set_view;self.view.sceneHovered.connect(lambda point:self.hover_scene(*point))
    def show(self,molecule=None,preserve_view=None,bonds=None,groups=None,parts=None,origin=None,*,retain_drawing=False):
        if molecule is None:return super().show()
        from fglab_core.docking import find_bonds
        same=self.molecule is not None and self.molecule.elements==molecule.elements;preserve=same if preserve_view is None else bool(preserve_view and self.molecule is not None)
        if not retain_drawing and self.molecule is not None:
            self.invalidate_drawing()
        if not preserve:self.origin=np.asarray(molecule.xyz.mean(0) if origin is None else origin,float).copy();self.selected=[]
        self.molecule=molecule;self.xyz=np.asarray(molecule.xyz)-self.origin;self.bonds=np.asarray(find_bonds(molecule.elements,molecule.xyz) if bonds is None else bonds,int).reshape(-1,2);self.groups=groups if groups is not None else self.connected_groups();self.parts=[]
        for elements,points,bb,pose in parts or ():
            pose=np.asarray(pose,float).copy();pose[:3,3]-=self.origin;self.parts.append((list(elements),np.asarray(points,float).copy(),np.asarray(bb,int).copy(),pose))
        self.surface_scalar=None;self.surface_probe=None;self.surface_normals=None;self.surface_style='solid';self.uniform_surface_phase=None
        self.front_surface_only=False;self.saved_surface_id=None;self.scene.set_guest(molecule.elements,self.xyz,self.bonds,self.selected);self.iso=None;self.colored_surface=None;self.scene.set_isosurfaces([],[]);self.scene.custom_mesh=None;self.scene.dipole=None;self.dipole=None
        if not preserve:self.camera.fit(self.xyz,max(.1,self.view.width()/max(1,self.view.height())))
        self._initial_view=self.camera.snapshot();self._awaiting_first_surface=not preserve;self.refresh_appearance();self._detect_crystal(molecule)
        from fglab_core.view_layers import sync_layers
        sync_layers(self)
    def _detect_crystal(self,molecule):
        from pathlib import Path
        path=Path(molecule.source) if molecule.source else None
        if path is None:return # Scientific callers may supply their own crystal context.
        if path.suffix.lower()!='.cif':
            self.crystal_reader.cancel();self._crystal_signature=None;self.crystal_context=None;self.crystal_provider=None;self.show_crystal_axes=False;return
        try:stamp=(str(path.resolve()),path.stat().st_size,path.stat().st_mtime_ns)
        except OSError:return
        if stamp==self._crystal_signature:return
        self._crystal_signature=stamp
        def read(cancel):
            from fglab_core.crystal import read_crystal
            return stamp,read_crystal(path)
        self.crystal_reader.submit(read)
    def _crystal_ready(self,packet):
        stamp,crystal=packet
        if stamp!=self._crystal_signature or self.molecule is None:return
        self._display_crystal=crystal;self.crystal_context=(crystal,0)
        from .scientific_drawing import crystal_controls
        self.crystal_provider=lambda body:crystal_controls(self,body)
    def apply_crystal_scope(self,index,scope,repeats,radius,radius_mode=None):
        from fglab_core.crystal_geometry import geometry
        crystal=self.crystal_context[0];self.crystal_scope={'scope':scope,'repeats':list(repeats),'radius':float(radius),'radius_mode':radius_mode or 'com'};self.crystal_context=crystal,index
        callback=getattr(self,'on_crystal_scope',None)
        if callback:callback()
        else:
            molecule,bonds,groups,members=geometry(crystal,index,return_instances=True,**self.crystal_scope);self.visible_instances=members;self.show(molecule,bonds=bonds,groups=groups,preserve_view=True,retain_drawing=True)
        self.crystal_context=crystal,index
        from .scientific_drawing import crystal_controls
        self.crystal_provider=lambda body:crystal_controls(self,body)
        from fglab_core.view_layers import sync_layers
        sync_layers(self);self.fit_view()
    def refresh_appearance(self):
        if self.molecule is None:return
        self.scene.atom_colors=self.atom_colors;self.scene.molecule_style=self.molecule_style;self.scene.atom_scale=self.atom_scale;self.scene.hide_hydrogens=self.hide_hydrogens;self.scene.sphere_detail=int(self.app.preferences.get('atom_detail',24));self.scene.set_guest(self.molecule.elements,self.xyz,self.bonds,self.selected);self.scene.numbering=self.numbering.get();self.scene.selection_labels=self.selection_labels;self.redraw()
    def activate(self):
        self._external_active=True;self.view.scene_picker=True;self.view.drawing_requested=self.drawing;self.view.export_requested=self.save_png;self.view.fit_callback=self.fit_view;self.view.toolbar.set_view=self.set_view;self.view.input.on_drag=self.geometry_drag;self.view.input.on_rotate=self.geometry_rotate;self.view.input.on_focus=self.focus_at
    def deactivate(self):
        if self.external_view is None:return
        self.invalidate_drawing();self._external_active=False;self._snapshot_timer.stop();self.worker.cancel();self.view.scene_picker=False
        if self._external_callbacks:
            self.view.drawing_requested,self.view.export_requested,self.view.fit_callback,self.view.toolbar.set_view,self.view.input.on_drag,self.view.input.on_rotate,self.view.input.on_focus=self._external_callbacks
    def set_render_enabled(self,on):
        if on==self._render_enabled:return
        self._render_enabled=on;self.view._render_enabled=on
        if not on:
            self._render_dirty |= self._revision != getattr(self,'_applied_revision',-1)
            self._snapshot_timer.stop();self.worker.cancel()
        elif self._render_dirty:
            self.redraw()
        else:self.view.prepare()
    def redraw(self):
        if not self._external_active:return
        if not isValid(self) or self.worker.clock.closed:return
        if not self._render_enabled:self._render_dirty=True;return
        self._render_dirty=True;self._revision+=1
        if not self._snapshot_timer.isActive():self._snapshot_timer.start(0)
    def _capture_latest(self):
        from fglab_core.memory_budget import MemoryBudgetExceeded
        if not self._external_active or not self._render_enabled or self.worker.clock.closed:return
        self.scene.front_surface_only=getattr(self,'front_surface_only',False) and self.surface_display=='transparent'
        revision=self._revision;self.scene.camera=self.camera;self.scene.world_lines=self.world_lines;self.scene.world_labels=self.world_labels;self.scene.numbering=self.numbering.get();self.scene.set_vectors(self.vector_mesh);self.scene.dipole=self.dipole; 
        try:document=capture(self.scene,self)
        except MemoryBudgetExceeded as exc:
            self._snapshot_failed(exc);return
        self._render_dirty=False;document['parts']=self.parts or [];blur=self.surface_blur
        self.worker.submit(lambda cancel:(revision,prepare(document,blur,cancel,detached=True)))
    def _snapshot_failed(self,exc):
        from fglab_core.memory_budget import MemoryBudgetExceeded
        if isinstance(exc,MemoryBudgetExceeded) and self._render_enabled and self._external_active and not self.worker.clock.closed:
            self._render_dirty=True
            if not self._snapshot_wait:
                self.view.memoryStatusChanged.emit('3D · ожидание памяти для обновления сцены.')
                self.app.log(str(exc))
            self._snapshot_wait=min(4000,2*self._snapshot_wait or 500)
            self._snapshot_timer.start(self._snapshot_wait);return
        self.app.log(str(exc))
    def _prepared(self,packet):
        revision,document=packet
        if revision!=self._revision or not self._external_active or not self._render_enabled:return
        if self._snapshot_wait:self.view.memoryStatusChanged.emit('');self._snapshot_wait=0
        self.view.bind_document(document);self.view.numbering=self.numbering.get();self._applied_revision=revision
    def clear(self,retain_backend=True):
        self.invalidate_drawing();self.front_surface_only=False;self.saved_surface_id=None
        self._snapshot_timer.stop();self._render_dirty=False
        if self._snapshot_wait:self._snapshot_wait=0;self.view.memoryStatusChanged.emit('')
        self.worker.cancel();self.crystal_reader.cancel();self._crystal_signature=None;self.crystal_context=None;self.crystal_provider=None;self.show_crystal_axes=False;self.visible_instances=[];self._revision+=1;self.molecule=None;self.selected=[];self.groups={};self.iso=None;self.colored_surface=None;self.surface_scalar=None;self.surface_probe=None;self.vector_mesh=None;self.dipole=None;self.world_lines=None;self.world_labels=[];self.extra_world_lines=None;self.scene=MolecularScene();self.scene.camera=self.camera;self.view.clear()
    def prepare_frame(self):
        callback=getattr(self,'on_prepare_frame',None)
        if callback:callback()
        self.view.prepare()
    def viewport(self):return max(1,self.view.width()),max(1,self.view.height())
    def set_selection(self,ids):
        self.selected=[int(i) for i in ids if self.molecule is not None and 0<=i<len(self.xyz)]
        if self._external_active and getattr(self,'_applied_revision',-1)==self._revision and self.worker.idle() and self.view.document is not None:
            self.scene.set_guest(self.molecule.elements,self.xyz,self.bonds,self.selected);self.view.set_document_selection(self.selected)
        else:self.refresh_appearance()
    def set_picking(self,value):self.picking=bool(value)
    def pick_gl(self,point,y=None):
        if self.molecule is None:return
        x,y=point if y is None else (point,y);callback=getattr(self,'on_scene_click',None)
        if callback and callback(x,y):return
        hit=self.atom_at(x,y)
        if hit is None:self.set_selection([]);return
        if self.picking and self.on_pick:self.on_pick(hit)
        else:self.set_selection([i for i in self.selected if i!=hit] if hit in self.selected else self.selected+[hit])
    def drawing_context(self):return self._drawing_source
    def invalidate_drawing(self):
        self._drawing_source+=1
        window=getattr(self,'drawing_window',None)
        if window is not None and isValid(window) and not window._committing:window.abandon()

    def drawing(self):
        from .scientific_drawing import show_drawing
        return show_drawing(self)
    def save_png(self):
        file=QFileDialog.getSaveFileName(self,'Сохранить в PNG','FGLab-3D.png','PNG (*.png)')[0]
        if file:self.export_png(file)
    def export_png(self,file):self.view.exporter.start(file)
    def idle(self):return not self._snapshot_timer.isActive() and self.worker.idle() and self.crystal_reader.idle() and self.view.idle()
    def dispose(self):
        self.invalidate_drawing();self._snapshot_timer.stop();self.worker.close();self.crystal_reader.close()
        if self.external_view is None:self.view.worker.close();self.view.release_renderer()
    def closeEvent(self,event):self.dispose();super().closeEvent(event)
    def default_hint(self):self.hint.hide()
    def set_status(self,text):
        self.hint.setText(text)
        if self.external_view is None:
            if self.layout().indexOf(self.hint)<0:self.layout().insertWidget(0,self.hint)
            self.hint.show()
        else:self.app.status.set(text)
    def eventFilter(self,watched,event):
        if getattr(self,'_external_active',False) and watched in (getattr(self,'view',None),getattr(getattr(self,'view',None),'gl',None)) and event.type()==QEvent.Type.KeyPress:
            from fglab_qt.keyboard import physical_key
            key='tab' if event.key()==Qt.Key.Key_Tab else 'home' if event.key()==Qt.Key.Key_Home else physical_key(event).lower()
            if key and not event.modifiers()&Qt.KeyboardModifier.ControlModifier:self.key_view(key);return key in ('tab','home','f','x','y','z','c')
        return super().eventFilter(watched,event)
    def hover_scene(self,x,y):
        callback=getattr(self,'on_scene_hover',None)
        if callback and self._external_active:callback(x,y)

    def set_isosurfaces(self,positive,negative,alpha=.45,normals=None):
        if self.molecule is None:return
        import numpy as np
        self.iso=(np.asarray(positive).reshape(-1,3,3)-self.origin,np.asarray(negative).reshape(-1,3,3)-self.origin,alpha)
        self.colored_surface=None;self.uniform_surface_phase=None;self.surface_normals=normals;self.surface_scalar=None;self.surface_probe=None
        if self.gl_view:
            try:self.gl_view.current();self.gl_view.scene.custom_mesh=None;self.gl_view.scene.set_isosurfaces(*self.iso,normals=normals)
            except Exception as error:self.failed(error)
        elif hasattr(self,'scene'):self.scene.set_isosurfaces(*self.iso,normals=normals)
        self._fit_first_surface()
        self.redraw()

    def update_positions(self,xyz):
        """Update one frame without refitting camera or re-inferring bonds."""
        import numpy as np
        xyz=np.asarray(xyz,float)
        if self.molecule is None or xyz.shape!=self.molecule.xyz.shape or not np.isfinite(xyz).all():raise ValueError('Некорректный кадр геометрии.')
        self.molecule.xyz=xyz.copy();self.xyz=xyz-self.origin;self.refresh_appearance()

    def set_vectors(self,vectors,multiplier=1.,origins=None):
        import numpy as np
        from matplotlib.colors import to_rgba
        from fglab_core.view_layers import sync_layers
        v=np.asarray(vectors,float);a=self.molecule.xyz if origins is None else np.asarray(origins,float);scale=float(multiplier)
        if v.shape!=self.molecule.xyz.shape or a.shape!=v.shape or not np.isfinite(v).all() or not np.isfinite(a).all() or not np.isfinite(scale) or not 0<=scale<=100:raise ValueError('Некорректные векторы смещения или множитель.')
        from fglab_core.render_mesh import arrow_mesh
        key=(tuple(a.ravel()),tuple((v*scale).ravel()),tuple(np.asarray(self.origin if self.origin is not None else [0,0,0])))
        if getattr(self,'_vector_key',None)!=key:
            origin=np.asarray(self.origin if self.origin is not None else [0,0,0]);packets=[arrow_mesh((start-origin,start-origin+d)) for start,d in zip(a,v*scale) if np.linalg.norm(d)>1e-10]
            self.vector_mesh=tuple(np.concatenate([p[k] for p in packets]) for k in range(3)) if packets else (np.empty((0,3,3)),np.empty((0,3,4)),np.empty((0,3,3)));self._vector_key=key
        self.extra_world_lines=None
        sync_layers(self)

    def set_dipole(self,vector,scale=1.,origin=None):
        if self.molecule is None:return
        import numpy as np
        scale=float(scale)
        if not np.isfinite(scale) or not 0<=scale<=100:raise ValueError('Множитель диполя: 0…100 Å/D.')
        start=self.molecule.xyz.mean(axis=0)-self.origin if origin is None else np.asarray(origin)-self.origin
        self.dipole=(start,start+np.asarray(vector,float)*scale)
        if self.gl_view:self.gl_view.scene.dipole=self.dipole
        elif hasattr(self,'scene'):self.scene.set_dipole(self.dipole)
        self.redraw()

    def set_colored_surface(self,triangles,colors,normals=None,style='solid',uniform_phase=None,*,scalar=None,probe=None):
        import numpy as np
        from fglab_core.surface_mesh import vertex_rgba
        self.surface_scalar=scalar;self.surface_probe=probe
        self.uniform_surface_phase=uniform_phase
        tri=np.asarray(triangles).reshape(-1,3,3)-self.origin
        c=vertex_rgba(colors,len(tri)) if np.asarray(colors).ndim==3 else np.asarray(colors).reshape(-1,4)
        self.colored_surface=(tri,c);self.surface_normals=normals;self.surface_style=style;self.iso=None
        if self.gl_view:
            try:
                self.gl_view.current();scene=self.gl_view.scene;scene.set_isosurfaces([],[])
                scene.custom_mesh=self.colored_surface;scene.custom_normals=normals;scene.surface_style=style
            except Exception as error:self.failed(error)
        else:self.scene.set_colored_surface(tri,c,normals,style)
        self._fit_first_surface();self.redraw()

    def clear_surface(self):
        empty=(self.iso is None and self.colored_surface is None and self.surface_scalar is None and
               not getattr(self,'front_surface_only',False) and self.surface_normals is None and
               not self.gl_view and not len(getattr(self.scene,'planes',())))
        self.front_surface_only=False;self.saved_surface_id=None
        if empty:return
        self.iso=None;self.colored_surface=None;self.surface_normals=None;self.uniform_surface_phase=None;self.surface_scalar=None;self.surface_probe=None
        if self.gl_view:
            self.gl_view.current();self.gl_view.scene.set_isosurfaces([],[]);self.gl_view.scene.custom_mesh=None
        elif hasattr(self,'scene'):self.scene.set_isosurfaces([],[])
        self.redraw()
        window=getattr(self,'drawing_window',None)
        if window is not None and isValid(window):window.refreshed_surface()

    def _fit_first_surface(self):
        if getattr(self,'_awaiting_first_surface',False):
            if self.camera.snapshot()==self._initial_view:self.fit_view()
            self._awaiting_first_surface=False

    def fit_view(self):
        if self.molecule is None or not len(self.xyz):return
        import numpy as np
        from fglab_core.molecular_style import atom_radii
        radius=max(atom_radii(self.molecule.elements,self.molecule_style,self.atom_scale),default=0)
        arrays=[self.xyz,np.array([self.xyz.min(axis=0)-radius,self.xyz.max(axis=0)+radius])]
        if self.iso is not None:arrays.extend(t.reshape(-1,3) for t in self.iso[:2])
        if self.colored_surface is not None:arrays.append(self.colored_surface[0].reshape(-1,3))
        if self.dipole is not None:arrays.append(np.asarray(self.dipole))
        if getattr(self,'cylinder_layer',None) is not None and len(self.cylinder_layer[0]):
            points=self.cylinder_layer[0].reshape(-1,3);radius=float(max(self.cylinder_layer[1]));arrays.append(np.array([points.min(axis=0)-radius,points.max(axis=0)+radius]))
        if getattr(self,'world_lines',None) is not None and len(self.world_lines[0]):arrays.append(self.world_lines[0].reshape(-1,3))
        w,h=self.viewport();self.camera.fit(np.vstack(arrays),w/h);self._camera_frame()

    def _camera_frame(self):
        # SceneViewport uses the current camera even if a new model is pending.
        if self._external_active and self._render_enabled and self.view.document is not None:self.view.prepare()

    def focus_groups(self):return self.groups

    def focus_indices(self,indices,pivot_only=False):
        if self.molecule is None:return
        import numpy as np
        ids=np.asarray(list(indices),int);ids=ids[(ids>=0)&(ids<len(self.xyz))]
        if not len(ids):return
        xyz=self.xyz[ids]
        if pivot_only:self.camera.set_pivot((xyz.min(axis=0)+xyz.max(axis=0))*.5)
        else:
            w,h=self.viewport();self.camera.fit(xyz,w/h)
            if len(ids)==1:self.camera.half_height=max(self.camera.half_height,2.5)
        self._camera_frame()

    def focus_selection(self,pivot_only=False,all_atoms=False):
        if self.molecule is None:return
        ids=range(len(self.xyz)) if all_atoms or not self.selected else self.selected
        self.focus_indices(ids,pivot_only)

    def set_view(self,axis):
        from fglab_core.camera import Camera
        import numpy as np
        context=getattr(self,'crystal_context',None)
        cell=context[0].cell if context else getattr(self,'_crystal_cell',None)
        if axis=='home':self.camera.orientation=Camera().orientation.copy();self.fit_view()
        else:
            index='xyz'.index(axis[-1]);basis=np.eye(3) if cell is None else np.asarray(cell)
            direction=basis[index]*(-1 if axis.startswith('-') else 1)
            up=basis[1] if index==2 else basis[2]
            self.camera.look_along(direction,up);self._camera_frame()

    def key_view(self,key):
        callback=getattr(self,'on_view_key',None)
        if callback and callback(key):return
        key='home' if key==0x24 else chr(key).lower() if isinstance(key,int) and 32<=key<=126 else str(key).lower()
        if key=='f':self.fit_view()
        elif key in ('x','y','z'):self.set_view(key)
        elif key=='home' or key=='36':self.set_view('home')
        elif key=='c':self.focus_selection(pivot_only=True)

    def connected_groups(self):
        graph=[[] for _ in self.xyz]
        for i,j in self.bonds:graph[i].append(j);graph[j].append(i)
        seen=set();groups={}
        for start in range(len(graph)):
            if start in seen:continue
            stack=[start];seen.add(start);ids=[]
            while stack:
                i=stack.pop();ids.append(i)
                for j in graph[i]:
                    if j not in seen:seen.add(j);stack.append(j)
            # A large lattice can have thousands of components: avoid an unusable menu.
            if len(groups)<24:groups['Молекула '+str(len(groups)+1)]=sorted(ids)
        return groups

    def view_state(self):
        if self.molecule is None:return None
        return {'hide_hydrogens':self.hide_hydrogens,'camera':self.camera.snapshot(),'origin_a':self.origin.tolist(),'selected':list(self.selected)}

    def restore_view(self,state):
        if not state or self.molecule is None:return
        import numpy as np
        try:
            origin=np.asarray(state['origin_a'],float)
            if origin.shape!=(3,) or not np.isfinite(origin).all():raise ValueError('Некорректное начало координат вида.')
            self.hide_hydrogens=bool(state.get('hide_hydrogens',False))
            self.camera.restore(state['camera'])
            shift=origin-self.origin;self.camera.center+=shift;self.camera.pivot+=shift
            self.set_selection(state.get('selected',[]));self.redraw()
        except (KeyError,TypeError,ValueError) as error:self.app.log('Сохранённый 3D-вид пропущен: '+str(error))

    def atom_at(self,x,y):
        import numpy as np
        from fglab_core.camera import pick_atom
        w,h=self.viewport()
        from fglab_core.molecular_style import atom_radii
        ids=np.flatnonzero(np.array(self.molecule.elements)!='H') if self.hide_hydrogens else np.arange(len(self.xyz))
        hit=pick_atom(self.camera,self.xyz[ids],x,y,w,h,atom_radii([self.molecule.elements[i] for i in ids],self.molecule_style,self.atom_scale))
        return int(ids[hit]) if hit is not None else None

    def focus_at(self,x,y):
        if self.molecule is None:return
        index=self.atom_at(x,y)
        if index is not None:self.focus_indices([index])

    def geometry_drag(self,dx,dy):
        if self.on_drag and not self.app.busy:self.on_drag(dx,dy);return True
        return False

    def geometry_rotate(self,dx,dy):
        if self.on_rotate and not self.app.busy:self.on_rotate(dx,dy)
