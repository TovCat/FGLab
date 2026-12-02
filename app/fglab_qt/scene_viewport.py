"""Retained scientific scene host: existing Core renderer and CPU reserve."""
import copy
import numpy as np
from PySide6.QtCore import Qt,Signal,QPoint,QEvent
from fglab_core.camera import Camera,bounds_corners
from .ui_metrics import measured
from .molecular_viewport import MolecularViewport
from .state import ViewKey


def empty_document():
    from fglab_core.scene import MolecularScene
    from fglab_core.scene_snapshot import capture
    scene=MolecularScene();scene.camera=Camera();return capture(scene)

class SceneViewport(MolecularViewport):
    sceneClicked=Signal(object)
    sceneHovered=Signal(object)
    cameraChanged=Signal()
    drawingSourceChanged=Signal()
    def __init__(self,parent=None,preferences=None):
        self.document=None;self.scene_revision=0;self.drawing_revision=0;self.scalar_readout=None;self.frame_layers=None;self.frame_provider=None;self._scene_press=None;self.scene_picker=False;self._display_style_overrides={};self.show_crystal_axes=False
        super().__init__(parent,preferences);self.camera=Camera();self.mode='orbit';self.setMouseTracking(True)
        if self.gl:self.gl.setMouseTracking(True)
        from fglab_core.gui_themes import palette
        self.toolbar.set_theme(palette(self.preferences))
        self.selectionChanged.connect(self.scene_selection_changed)
        from .canvas_feedback import SCENE_HELP
        self.gesture_help.set_rows(SCENE_HELP)
        from fglab_core.view_input import ViewInput
        self.input=ViewInput(self.camera,lambda:(self.width(),self.height()),self.request_frame,self.native_click,self.focus_at)
        self.input.on_context=lambda x,y:self.contextRequested.emit(QPoint(round(x),round(y)))
    def show_drawing(self):
        if self.document is None:return super().show_drawing()
        from .drawing_options import show
        return show(self)
    def bind(self,molecule,fit=False):
        self.document=None;self.frame_provider=None;self.frame_layers=None
        self.drawing_revision+=1;self.drawingSourceChanged.emit()
        if self.scalar_readout:self.scalar_readout.bind(None)
        return super().bind(molecule,fit)
    def bind_document(self,document,fit=False,*,drawing_update=False):
        from geometry_editor.model import Molecule
        if self._display_style_overrides:document=dict(document,style=dict(document['style'],**self._display_style_overrides))
        if not drawing_update:
            m=Molecule.from_scene_graph(*document['guest'])
            ids=m.ids
            self.molecule=m;self.selected=[ids[i] for i in document['selected'] if 0<=i<len(ids)]
            self.drawing_revision+=1
        else:
            document=dict(document,selected=self.document['selected'],host_selected=self.document['host_selected'])
        self.document=document;self.scene_revision+=1;self.frame_revision+=1;self.pending=None
        if not drawing_update:self.drawingSourceChanged.emit()
        if self.scalar_readout is None and (document.get('probe') or document.get('scalar')):
            from .scalar_readout import ScalarReadout
            self.scalar_readout=ScalarReadout(self)
        if self.scalar_readout:self.scalar_readout.bind(document)
        if fit:self.fit_scene()
        else:self.prepare()
    def fit_scene(self):
        if self.document is not None:
            from fglab_core.molecular_style import atom_radii
            value=self.frame_document(include_world_axes=False);d=value[0] if isinstance(value,tuple) else value;parts=[]
            for key in ('host','guest'):
                elements,xyz,_=d[key]
                if len(xyz):
                    radius=max(atom_radii(elements,d['style']['molecule_style'],d['style']['atom_scale']),default=0);parts.extend([xyz,np.asarray([xyz.min(0)-radius,xyz.max(0)+radius])])
            if d['combined'][0].size:parts.append(d['combined'][0].reshape(-1,3))
            if d['dipole'] is not None:parts.append(np.asarray(d['dipole']))
            if len(d['cylinders'][0]):
                points=d['cylinders'][0].reshape(-1,3);radius=float(max(d['cylinders'][1]));parts.append(np.asarray([points.min(0)-radius,points.max(0)+radius]))
            if d['world_lines'] is not None and len(d['world_lines'][0]):parts.append(d['world_lines'][0].reshape(-1,3))
            if parts:self.camera.fit(np.vstack(parts),max(.1,self.width()/max(1,self.height())))
        self.prepare()
    def frame_document(self,include_axes=True,include_world_axes=True):
        if self.document is None:return super().frame_document()
        d=self.document
        value=self.frame_provider(self.camera,d) if self.frame_provider is not None else d
        d,part=value if isinstance(value,tuple) else (value,None)
        if self.frame_layers is not None:
            lines,labels=self.frame_layers(self.camera);d=dict(d,world_lines=lines,world_labels=labels)
        cell=getattr(self,'crystal_cell',None)
        if include_axes and self.show_crystal_axes and cell is not None:
            from fglab_core.view_layers import crystal_axes
            lines,colors,widths,labels=crystal_axes(cell);old=d['world_lines']
            if old is not None:lines,colors,widths=(np.concatenate((a,b)) for a,b in zip(old,(lines,colors,widths)))
            d=dict(d,world_lines=(lines,colors,widths),world_labels=[*d['world_labels'],*labels])
        if include_axes and include_world_axes and self.show_world_axes:
            from .world_axes import merged
            lines,labels=merged(d['world_lines'],d['world_labels'],self.camera.half_height)
            d=dict(d,world_lines=lines,world_labels=labels)
        return (d,part) if isinstance(value,tuple) else d
    def set_crystal_axes(self,on):
        self.show_crystal_axes=bool(on)
        if on:self.fit_scene()
        else:self.prepare()
    @measured('qt_scene_prepare')
    def prepare(self):
        if getattr(self,'_released',False) or not getattr(self,'_render_enabled',True):return
        if self.document is None:return super().prepare()
        ratio=self.devicePixelRatioF();size=(round(self.width()*ratio),round(self.height()*ratio))
        if min(size)<=0:return
        camera=self.camera.snapshot();value=self.frame_document();d,part=value if isinstance(value,tuple) else (value,None);d=dict(d,style=dict(d['style'],numbering=self.numbering));revision=(self.scene_revision,part);key=(revision,camera,size,self.numbering,tuple(d['selected']),tuple(d['host_selected']),getattr(self,'show_crystal_axes',False),self.show_world_axes)
        if key==self.frame_key and (self.backend=='gpu' or self.image is not None):self.framePrepared.emit();return
        if key==self.pending and (self.backend=='gpu' or not self.worker.idle()):return
        self.pending=key;self.view_revision+=1;self.render_requests+=1;self.preparationStarted.emit()
        if self.backend=='gpu' and self.gl is not None:
            from fglab_core.scene_snapshot import apply
            static=d
            def upload(scene):apply(scene,static,restore_camera=False);scene.hide_axes=True;scene.aa.configure(self.preferences)
            def setup(scene):
                scene.camera.restore(camera);scene.world_lines=d['world_lines'];scene.world_labels=d['world_labels'];scene.numbering=self.numbering
                # Selection changes instance colours/labels, not surface meshes.
                if list(scene.selected)!=d['selected']:
                    if d['parts']:scene.set_guest_parts(d['parts'],selected=d['selected'])
                    else:scene.set_guest(*d['guest'],selected=d['selected']);scene.pose=d['pose'].copy()
                scene.host_selected=list(d['host_selected'])
            self._gl_key=ViewKey('scene-session','scientific-scene',revision,'',size,ratio,0,'opengl',self.view_revision);self.gl.bind(self._gl_key,upload,revision,setup)
            if not self._interactive_frame:self.gl.prepare_current()
            return
        def render(cancel):
            from fglab_core.export_render import cpu_image
            image=cpu_image(d,camera,size,1.).convert('RGB');return key,image.size,image.tobytes()
        self._queue_cpu(key,render)
    def clear(self):
        from fglab_core.scene_snapshot import prepare
        self.frame_layers=None;self.frame_provider=None;self.bind_document(prepare(empty_document(),detached=True))
    def apply_display_style(self,**values):
        self._display_style_overrides.update(values)
        for name,value in values.items():setattr(self,name,value)
        if self.document is not None:self.document=dict(self.document,style=dict(self.document['style'],**values));self.scene_revision+=1
        self.prepare()
    def fallback(self,error):
        super().fallback(error)
        if self.document is not None:self.prepare()
    def mousePressEvent(self,event):
        if self.scalar_readout:self.scalar_readout.leave()
        self.setFocus();button={Qt.MouseButton.LeftButton:1,Qt.MouseButton.MiddleButton:2,Qt.MouseButton.RightButton:3}.get(event.button())
        if button is not None:
            mods=event.modifiers();self.input.press(event.position().x(),event.position().y(),button,bool(mods&Qt.KeyboardModifier.ControlModifier),bool(mods&Qt.KeyboardModifier.ShiftModifier),bool(mods&Qt.KeyboardModifier.AltModifier))
    def mouseMoveEvent(self,event):
        self.toolbar.follow_cursor(event.position())
        if self.input.button is not None:
            mods=event.modifiers();self.input.move(event.position().x(),event.position().y(),bool(mods&Qt.KeyboardModifier.ControlModifier),bool(mods&Qt.KeyboardModifier.ShiftModifier),bool(mods&Qt.KeyboardModifier.AltModifier));self.cameraChanged.emit()
        else:
            x,y=event.position().x(),event.position().y()
            if self.scalar_readout:self.scalar_readout.move(x,y)
            self.sceneHovered.emit((x,y))
    def mouseReleaseEvent(self,event):
        button={Qt.MouseButton.LeftButton:1,Qt.MouseButton.MiddleButton:2,Qt.MouseButton.RightButton:3}.get(event.button())
        if button is not None:self.input.release(event.position().x(),event.position().y(),button)
        if self.scalar_readout and self.rect().contains(event.position().toPoint()):self.scalar_readout.move(event.position().x(),event.position().y())
    def wheelEvent(self,event):
        self.input.wheel(event.angleDelta().y()/120);self.cameraChanged.emit()
        if self.scalar_readout:self.scalar_readout.move(event.position().x(),event.position().y())
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.scalar_readout:self.scalar_readout.place()
    def leaveEvent(self,event):
        if self.scalar_readout:self.scalar_readout.leave()
        super().leaveEvent(event)
    def hideEvent(self,event):
        if self.scalar_readout:self.scalar_readout.leave()
        super().hideEvent(event)
    def native_click(self,x,y):
        if self.scene_picker:self.sceneClicked.emit((x,y));return
        from fglab_core.camera import pick_atom
        from fglab_core.molecular_style import atom_radii
        style=self.document['style'] if self.document else {};ids=np.flatnonzero(np.asarray(self.molecule.elements)!='H') if style.get('hide_hydrogens',False) else np.arange(len(self.molecule.ids));hit=pick_atom(self.camera,self.molecule.xyz[ids],x,y,self.width(),self.height(),atom_radii([self.molecule.elements[i] for i in ids],style.get('molecule_style','ball_stick'),style.get('atom_scale',1.))) if len(ids) else None;atom=self.molecule.ids[int(ids[hit])] if hit is not None else None;self.selected=[] if atom is None else [i for i in self.selected if i!=atom] if atom in self.selected else self.selected+[atom];self.selectionChanged.emit(tuple(self.selected))
    def focus_at(self,x,y):
        from fglab_core.camera import pick_atom
        hit=pick_atom(self.camera,self.molecule.xyz,x,y,self.width(),self.height())
        if hit is not None:self.camera.fit(self.molecule.xyz[hit:hit+1],self.width()/max(1,self.height()));self.camera.half_height=max(self.camera.half_height,2.5);self.prepare()
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:self.input.press(event.position().x(),event.position().y(),1,double=True)
    def eventFilter(self,watched,event):
        if watched is self.gl and event.type()==QEvent.Type.MouseButtonDblClick:self.mouseDoubleClickEvent(event);return True
        return super().eventFilter(watched,event)
    def scene_selection_changed(self,ids):
        if self.document is None:return
        self.set_document_selection([self.molecule.ids.index(i) for i in ids if i in self.molecule.ids])
    def set_document_selection(self,indices):
        if self.document is None:return
        selected=[int(i) for i in indices if 0<=int(i)<len(self.molecule.ids)]
        self.selected=[self.molecule.ids[i] for i in selected];self.document=dict(self.document,selected=selected);self.prepare()
    def keyPressEvent(self,event):
        from .keyboard import physical_key
        if physical_key(event)=='F' and not event.modifiers()&Qt.KeyboardModifier.ControlModifier:self.fit_scene();event.accept()
        elif physical_key(event) in ('X','Y','Z') and not event.modifiers()&Qt.KeyboardModifier.ControlModifier:self.toolbar.set_view(physical_key(event).lower());event.accept()
        elif event.key()==Qt.Key.Key_Home:self.toolbar.set_view('home');event.accept()
        elif physical_key(event)=='C' and not event.modifiers()&Qt.KeyboardModifier.ControlModifier:
            ids=[self.molecule.ids.index(i) for i in self.selected if i in self.molecule.ids] or list(range(len(self.molecule.atoms)))
            if ids:points=self.molecule.xyz[ids];self.camera.set_pivot((points.min(0)+points.max(0))*.5);self.prepare()
            event.accept()
        elif event.key()==Qt.Key.Key_Delete:event.ignore()
        else:super().keyPressEvent(event)
    def complete_scene(self):
        d=copy.deepcopy(self.document);value=self.frame_document();frame=value[0] if isinstance(value,tuple) else value;d['world_lines']=copy.deepcopy(frame['world_lines']);d['world_labels']=copy.deepcopy(frame['world_labels']);d['camera']=self.camera.snapshot();d['size']=(self.width(),self.height());d['style']['numbering']=self.numbering;return d
    def idle(self):return super().idle() and (not hasattr(self,'exporter') or self.exporter.idle()) and (self.scalar_readout is None or self.scalar_readout.worker.idle())
    def release_renderer(self):
        if self.scalar_readout:self.scalar_readout.close()
        if hasattr(self,'exporter'):self.exporter.shutdown()
        super().release_renderer()
