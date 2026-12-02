"""One permanent Qt geometry host with shared camera and CPU/GL backends."""
import numpy as np
from PySide6.QtCore import Qt,QTimer,QEvent,Signal
from PySide6.QtWidgets import QApplication
from fglab_core.camera import Camera
from .ui_metrics import measured
from .cpu_viewport import CPUViewport
from .state import ViewKey

class MolecularViewport(CPUViewport):
    backendChanged=Signal(str)
    memoryStatusChanged=Signal(str)
    def __init__(self,parent=None,preferences=None):
        self.gl=None;self.backend='cpu';self.preferences=dict(preferences or {})
        super().__init__(parent)
        self.show_world_axes=False
        self.numbering=False
        self.molecule_style='ball_stick';self.atom_scale=1.;self.hide_hydrogens=False
        self.camera.look_along([0,0,1],[0,1,0]);self.camera.half_height=5.
        self._gl_key=None;self._geometry_cache=None;self._gl_geometry_revision=None
        self.fallback_reason='';self._released=False;self.fit_callback=None
        supported=QApplication.platformName() not in ('offscreen','minimal')
        if self.preferences.get('renderer_mode','gpu')!='cpu' and supported:self.enable_gpu()
        from .view_toolbar import FloatingViewToolbar
        from .scene_export import SceneExport
        self.toolbar=FloatingViewToolbar(self);self.setMouseTracking(True)
        from .canvas_feedback import GestureHelp,EDITOR_HELP
        self.gesture_help=GestureHelp(self,EDITOR_HELP,top=58,outlined=True)
        self.toolbar.reposition()
        if self.gl:self.gl.setMouseTracking(True)
        self.drawing_requested=self.show_drawing;self.export_requested=self.save_png
        self.exporter=SceneExport(self);self.exporter.failed.connect(self.failed)
        from .illustration import default_scene_menu
        self.contextRequested.connect(lambda point:default_scene_menu(self,point))
    def enable_gpu(self):
        if self.gl is not None:return
        from .gl_view import ScientificGL
        self.gl=ScientificGL(self);self.gl.setGeometry(self.rect());self.gl.installEventFilter(self)
        self.gl.framePrepared.connect(self.accept_gl)
        self.gl.backendFailed.connect(self.fallback,Qt.ConnectionType.QueuedConnection)
        self.gl.memoryStatusChanged.connect(self.memoryStatusChanged,Qt.ConnectionType.QueuedConnection)
        self.gl.allocationChanged.connect(self.schedule_prepare,Qt.ConnectionType.QueuedConnection)
        self.gl.contextInitialized.connect(self.schedule_prepare,Qt.ConnectionType.QueuedConnection)
        self.backend='gpu';self.gl.show();self.gl.raise_()
    def set_world_axes(self,visible):
        self.show_world_axes=bool(visible);self.prepare()
    def schedule_prepare(self):
        if not self._released and self.backend=='gpu':self.timer.start(0)
    def showEvent(self,event):
        super().showEvent(event)
        if self.backend=='gpu':QTimer.singleShot(150,self.check_context)
    def check_context(self):
        if self.backend=='gpu' and self.gl and self.isVisible() and not self.gl.isValid():
            self.fallback('Qt не создал действующий OpenGL-контекст.')
    @measured('qt_model_prepare')
    def prepare(self):
        if self._released:return
        if self.backend!='gpu' or self.gl is None:return super().prepare()
        from geometry_editor.view_geometry import bond_lines
        from matplotlib.colors import to_rgba
        m=self.molecule;ratio=self.devicePixelRatioF();size=(round(self.width()*ratio),round(self.height()*ratio))
        if min(size)<=0:return
        camera=self.camera.snapshot();selected=tuple(self.selected)
        model_key=self.model_signature()
        atom_colors=None if self.atom_colors is None else tuple(self.atom_colors)
        extra_labels=tuple((tuple(p),str(t),str(c)) for p,t,c in self.extra_world_labels)
        dipole=None if self.dipole is None else tuple(tuple(p) for p in self.dipole)
        vectors=tuple((tuple(a),tuple(b)) for a,b in self.vector_endpoints)
        if vectors!=getattr(self,'_vectors_key',None):
            from fglab_core.render_mesh import arrow_mesh
            packets=[arrow_mesh(p) for p in vectors]
            self._vectors_mesh=tuple(np.concatenate([p[k] for p in packets]) for k in range(3)) if packets else None
            self._vectors_key=vectors
        signature=(model_key,camera,size,selected,self.numbering,self.feedback_key(),atom_colors,extra_labels,dipole,vectors,self.molecule_style,self.atom_scale,self.hide_hydrogens,self.show_world_axes)
        if signature==self.frame_key and self.gl.frame_key==self._gl_key:
            self.framePrepared.emit();return
        if signature==self.pending and self.gl.model_key==self._gl_key:
            if not self._interactive_frame:self.gl.prepare_current()
            self.gl.update();return
        self.pending=signature;self.view_revision+=1;self.render_requests+=1;self.preparationStarted.emit()
        scene_revision=(model_key,selected,self.numbering,atom_colors,self.molecule_style,self.atom_scale,self.hide_hydrogens)
        if self._geometry_cache is None or self._gl_geometry_revision!=scene_revision:
            model=m
            lines,colors=bond_lines(model,self.camera,hide_hydrogens=self.hide_hydrogens)
            if self.molecule_style=='spacefill':lines,colors=np.empty((0,2,3)),[]
            rgba=np.array([to_rgba(c) for c in colors]).reshape(-1,4)
            ids=[i for i,a in enumerate(model.atoms) if a.id in selected]
            labels=[(np.asarray(a.xyz),f'{a.element}{a.id}'+(' ⊙' if a.frozen else ''),'#263c48') for a in model.atoms if (self.numbering or a.id in selected) and (not self.hide_hydrogens or a.element!='H')]
            self._base_labels=labels
            def upload(scene):
                scene.sphere_detail=self.preferences.get('atom_detail',24)
                scene.molecule_style=self.molecule_style;scene.atom_scale=self.atom_scale;scene.hide_hydrogens=self.hide_hydrogens
                scene.atom_colors=atom_colors
                scene.set_guest(model.elements,model.xyz,[],ids)
                scene.set_cylinders(lines,np.full(len(lines),.045),rgba)
                scene.world_labels=labels;scene.numbering=False;scene.selection_labels=False;scene.hide_axes=True
                scene.aa.configure(self.preferences)
            self._geometry_cache=upload;self._gl_geometry_revision=scene_revision
        self._gl_key=ViewKey('editor-session','geometry-viewport',self.frame_revision,'',size,ratio,0,'opengl',self.view_revision)
        def setup(scene):
            scene.camera.restore(camera)
            scene.dipole=None if dipole is None else np.asarray(dipole)
            scene.vector_mesh=self._vectors_mesh
            scene.world_labels=self._base_labels+list(extra_labels)
            feedback=[] if self.preview is None else [self.preview]
            scene.world_lines=(np.asarray(feedback).reshape(-1,2,3),np.tile(to_rgba('#168b88'),(len(feedback),1)),np.full(len(feedback),2.)) if feedback else None
            if self.show_world_axes:
                from .world_axes import merged
                scene.world_lines,scene.world_labels=merged(getattr(scene,'world_lines',None),scene.world_labels,self.camera.half_height)
        self.gl.bind(self._gl_key,self._geometry_cache,scene_revision,setup)
        if not self._interactive_frame:self.gl.prepare_current()
    def fit_scene(self):
        if self.fit_callback is not None:self.fit_callback();return
        from fglab_core.molecular_style import atom_radii
        xyz=self.molecule.xyz;parts=[xyz]
        if len(xyz):
            radius=max(atom_radii(self.molecule.elements,self.molecule_style,self.atom_scale),default=0)
            parts.append(np.asarray([xyz.min(0)-radius,xyz.max(0)+radius]))
        if self.dipole is not None:parts.append(np.asarray(self.dipole).reshape(-1,3))
        if self.vector_endpoints:parts.append(np.asarray(self.vector_endpoints).reshape(-1,3))
        self.camera.fit(np.vstack(parts),max(.1,self.width()/max(1,self.height())));self.prepare()
    def frame_document(self):
        from fglab_core.scene_snapshot import prepare
        from fglab_core.scene_snapshot import capture
        from fglab_core.scene import MolecularScene
        from geometry_editor.view_geometry import bond_lines
        from matplotlib.colors import to_rgba
        m=self.molecule;scene=MolecularScene();scene.camera=self.camera;scene.molecule_style=self.molecule_style;scene.atom_scale=self.atom_scale;scene.hide_hydrogens=self.hide_hydrogens;scene.atom_colors=self.atom_colors;scene.numbering=self.numbering;scene.selection_labels=False
        scene.set_guest(m.elements,m.xyz,[],[i for i,a in enumerate(m.atoms) if a.id in self.selected]);bond_model=m.copy()
        if self.hide_hydrogens:bond_model.delete([a.id for a in bond_model.atoms if a.element=='H'])
        lines,colors=bond_lines(bond_model,self.camera)
        if self.molecule_style=='spacefill':lines,colors=np.empty((0,2,3)),[]
        scene.set_cylinders(lines,np.full(len(lines),.045),np.array([to_rgba(c) for c in colors]).reshape(-1,4));scene.numbering=False;scene.world_labels=[(np.asarray(a.xyz),f'{a.element}{a.id}'+(' ⊙' if a.frozen else ''),'#263c48') for a in m.atoms if (self.numbering or a.id in self.selected) and (not self.hide_hydrogens or a.element!='H')]+list(self.extra_world_labels);scene.set_dipole(self.dipole)
        if self.vector_endpoints:
            from fglab_core.render_mesh import arrow_mesh
            packets=[arrow_mesh(p) for p in self.vector_endpoints];scene.set_vectors(tuple(np.concatenate([p[k] for p in packets]) for k in range(3)))
        if self.show_world_axes:
            from .world_axes import merged
            scene.world_lines,scene.world_labels=merged(getattr(scene,'world_lines',None),scene.world_labels,self.camera.half_height)
        document=prepare(capture(scene),detached=True);document['_world_numbering']=True;return document
    def show_drawing(self):
        from .view_dialog import MoleculeDrawingDialog
        old=getattr(self,'drawing_dialog',None)
        if old is not None:old.show();old.raise_();return old
        dialog=MoleculeDrawingDialog(self);self.drawing_dialog=dialog
        def finished(*args):self.drawing_dialog=None;dialog.deleteLater()
        dialog.finished.connect(finished);dialog.show();return dialog
    def apply_display_style(self,**values):
        for name,value in values.items():setattr(self,name,value)
        self.prepare()
    def save_png(self):
        from PySide6.QtWidgets import QFileDialog
        path=QFileDialog.getSaveFileName(self,'Сохранить в PNG','FGLab-3D.png','PNG (*.png)')[0]
        if path:
            try:self.exporter.start(path)
            except Exception as error:self.failed.emit(error)
    def mouseMoveEvent(self,event):
        self.toolbar.follow_cursor(event.position());super().mouseMoveEvent(event)
    def keyPressEvent(self,event):
        from .keyboard import physical_key
        if not event.modifiers()&Qt.KeyboardModifier.ControlModifier:
            key=physical_key(event)
            if key=='F':self.fit_scene();event.accept();return
            if key in ('X','Y','Z'):self.toolbar.set_view(key.lower());event.accept();return
            if event.key()==Qt.Key.Key_Home:self.toolbar.set_view('home');event.accept();return
        super().keyPressEvent(event)
    def accept_gl(self,key):
        if self.backend!='gpu' or key!=self._gl_key:return
        self.frame_key=self.pending;self.framePrepared.emit()
    def fallback(self,error):
        if self.backend=='cpu':return
        self.fallback_reason=str(error);self.backend='cpu';self._gl_key=None
        if self.gl:self.gl.hide();self.gl.release()
        self.pending=None;self.frame_key=None
        self.backendChanged.emit('CPU · '+str(error));super().prepare()
    def resizeEvent(self,event):
        if self.gl:self.gl.setGeometry(self.rect())
        super().resizeEvent(event)
    def eventFilter(self,watched,event):
        if watched is self.gl:
            handlers={QEvent.Type.MouseButtonPress:self.mousePressEvent,QEvent.Type.MouseMove:self.mouseMoveEvent,
                      QEvent.Type.MouseButtonRelease:self.mouseReleaseEvent,QEvent.Type.Wheel:self.wheelEvent,
                      QEvent.Type.KeyPress:self.keyPressEvent}
            if event.type() in handlers:
                handlers[event.type()](event);return True
        return super().eventFilter(watched,event)
    def release_renderer(self):
        if self._released:return
        self._released=True;self.timer.stop()
        self._cpu_waiting=None
        if hasattr(self,'exporter'):self.exporter.shutdown()
        if getattr(self,'drawing_dialog',None) is not None:self.drawing_dialog.close()
        if getattr(self,'_drawing_owner',None) is not None:self._drawing_owner.close()
        if self.gl:self.gl.release()
    def idle(self):return super().idle() and (not hasattr(self,'exporter') or self.exporter.idle()) and (not getattr(self,'_drawing_owner',None) or self._drawing_owner.worker.idle())
