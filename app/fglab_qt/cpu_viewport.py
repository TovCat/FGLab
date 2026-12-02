"""CPU scientific viewport, reusable without a GL context."""
import numpy as np
from PySide6.QtCore import Qt,Signal,QTimer,QPointF
from PySide6.QtGui import QImage,QPainter,QPen,QPolygonF
from PySide6.QtWidgets import QWidget
from geometry_editor.model import Molecule
from fglab_core.camera import Camera,pick_atom
from .ui_metrics import measured
from .workers import LatestWorker

class CPUViewport(QWidget):
    allocationChanged=Signal()
    selectionChanged=Signal(object)
    framePrepared=Signal()
    failed=Signal(object)
    preparationStarted=Signal()
    modelEdited=Signal(object,str)
    atomPicked=Signal(int)
    pickingCancelled=Signal()
    contextRequested=Signal(object)
    numberingChanged=Signal(bool)
    @property
    def numbering(self):return self._numbering
    @numbering.setter
    def numbering(self,value):
        changed=bool(value)!=getattr(self,'_numbering',None);self._numbering=bool(value)
        if changed:self.numberingChanged.emit(bool(value))
    @property
    def molecule(self):return self._molecule
    @molecule.setter
    def molecule(self,value):
        # Bound models are private snapshots. All editor mutations replace
        # this snapshot; camera/selection changes must not serialize it again.
        self._molecule=value;self._model_signature=None
    def model_signature(self):
        if self._model_signature is None:self._model_signature=self.molecule.signature()
        return self._model_signature
    def __init__(self,parent=None):
        super().__init__(parent);self.molecule=Molecule();self.camera=Camera();self.selected=[];self.numbering=True
        self.atom_colors=None;self.extra_world_labels=[];self.dipole=None;self.vector_endpoints=[]
        self.worker=LatestWorker(self);self.worker.ready.connect(self.accept);self.worker.failed.connect(self.failed);self.worker.settled.connect(self._cpu_settled);self._cpu_waiting=None;self._cpu_active=False;self._cpu_geometry=None
        self.image=None;self.pending=None;self.drag=None;self.frame_revision=0;self.frame_key=None;self._press=None
        self.view_revision=0;self.render_requests=0
        self.mode="select";self.symbol="C";self.order=1;self.gesture=None;self.preview=None;self.outline=[];self.internal_pick=False
        self.setMinimumSize(150,150);self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self._flush_frame);self._interactive_frame=False
    def request_frame(self):
        if not getattr(self,'_released',False) and not self.timer.isActive():self.timer.start(16)
    def _flush_frame(self):
        self._interactive_frame=True
        try:self.prepare()
        finally:self._interactive_frame=False
    def idle(self):return self.worker.idle() and not self.timer.isActive() and (self._cpu_waiting is None or self.worker.clock.closed)
    def _queue_cpu(self,key,render):
        if self.worker.clock.closed:return
        self._cpu_waiting=(key,render)
        if not self._cpu_active:self._cpu_settled()
    def _cpu_settled(self):
        self._cpu_active=False
        packet,self._cpu_waiting=self._cpu_waiting,None
        if packet and not self.worker.clock.closed and not getattr(self,'_released',False):
            self._cpu_active=True;self.worker.submit(packet[1])
    def bind(self,molecule,fit=False):
        self.timer.stop();self.molecule=molecule.copy();ids=set(molecule.ids)
        self.selected=[i for i in self.selected if i in ids];self.frame_revision+=1
        if fit:self.camera.fit(molecule.xyz,max(.1,self.width()/max(1,self.height())))
        self.prepare()
    def bind_coordinate_preview(self,model,lease):
        # The dialog creates this snapshot solely for this value; subsequent
        # previews and the final commit replace it without mutating the frame.
        self.molecule=model;self.frame_revision+=1
        self._model_signature=('coordinate-preview',lease,self.frame_revision)
        self.request_frame()
    @measured('qt_cpu_prepare')
    def prepare(self):
        camera=Camera();camera.restore(self.camera.snapshot())
        size=(max(1,round(self.width()*self.devicePixelRatioF())),max(1,round(self.height()*self.devicePixelRatioF())))
        selected=tuple(self.selected);numbering=self.numbering;feedback=self.feedback_key();preview=self.preview
        atom_colors=None if self.atom_colors is None else tuple(self.atom_colors)
        labels=tuple((tuple(p),str(t),str(c)) for p,t,c in self.extra_world_labels)
        dipole=None if self.dipole is None else tuple(tuple(p) for p in self.dipole)
        vectors=tuple((tuple(a),tuple(b)) for a,b in self.vector_endpoints)
        style=(getattr(self,'molecule_style','ball_stick'),getattr(self,'atom_scale',1.),getattr(self,'hide_hydrogens',False))
        axes=getattr(self,'show_world_axes',False)
        signature=(self.model_signature(),camera.snapshot(),size,selected,numbering,feedback,atom_colors,labels,dipole,vectors,(*style,axes))
        if signature==self.frame_key and self.image is not None:
            self.framePrepared.emit();return
        if signature==self.pending and not self.worker.idle():return
        if self._cpu_geometry is None or self._cpu_geometry[0]!=(self.model_signature(),style):
            from geometry_editor.view_geometry import bond_lines
            m=self.molecule
            lines,colors=bond_lines(m,camera,hide_hydrogens=style[2])
            if style[0]=='spacefill':lines,colors=np.empty((0,2,3)),[]
            self._cpu_geometry=((self.model_signature(),style),m,lines,colors)
        _,m,lines,colors=self._cpu_geometry
        self.view_revision+=1;self.render_requests+=1;self.preparationStarted.emit()
        self.pending=signature
        def render(cancel):
            from .editor_cpu import picture
            image=picture(m,camera,lines,colors,*size,selected,numbering,preview,atom_colors=atom_colors,world_labels=labels,dipole=dipole,world_vectors=vectors,molecule_style=style[0],atom_scale=style[1],hide_hydrogens=style[2],world_axes=axes)
            return signature,image.size,image.tobytes()
        self._queue_cpu(signature,render)
    def accept(self,value):
        key,size,data=value
        compatible=self.pending is not None and key[:1]+key[2:]==self.pending[:1]+self.pending[2:]
        if self.pending is not None and len(key)==len(self.pending)==11:
            old,new=key[0],self.pending[0]
            if (isinstance(old,tuple) and isinstance(new,tuple) and old[:1]==('coordinate-preview',)
                    and old[:2]==new[:2] and key[1:]==self.pending[1:]):compatible=True
        if key!=self.pending and not compatible:return
        self.image=QImage(data,*size,3*size[0],QImage.Format.Format_RGB888).copy()
        self.frame_key=key;self.update()
        if key==self.pending:self.framePrepared.emit()
    def resizeEvent(self,event):
        super().resizeEvent(event);self.timer.start(20);self.allocationChanged.emit()
    def paintEvent(self,event):
        painter=QPainter(self);painter.fillRect(self.rect(),Qt.GlobalColor.white)
        if self.image is not None:painter.drawImage(self.rect(),self.image)
    def set_outline(self,points):
        self.outline=points
        overlay=getattr(self,'_selection_overlay',None)
        if overlay is None and points:
            from .canvas_feedback import SelectionOverlay
            overlay=self._selection_overlay=SelectionOverlay(self)
        if overlay is not None:overlay.update_outline(points)
    def feedback_key(self):
        return tuple(np.asarray(self.preview).reshape(-1)) if self.preview is not None else ()
    def mousePressEvent(self,event):
        if getattr(self,'editing_locked',False):return
        from .geometry_gesture import GeometryGesture
        self.setFocus()
        button={Qt.MouseButton.LeftButton:1,Qt.MouseButton.RightButton:3,Qt.MouseButton.MiddleButton:2}.get(event.button())
        if button is None:return
        mods=event.modifiers();point=(event.position().x(),event.position().y())
        visible={a.id for a in self.molecule.atoms if a.element!='H'} if getattr(self,'hide_hydrogens',False) else None
        self.gesture=GeometryGesture(self.molecule,self.camera,(self.width(),self.height()),self.selected,self.mode,point,button,bool(mods&Qt.KeyboardModifier.ShiftModifier),bool(mods&Qt.KeyboardModifier.ControlModifier),bool(mods&Qt.KeyboardModifier.AltModifier),self.symbol,self.order,visible)
    def mouseMoveEvent(self,event):
        g=self.gesture
        if g is None:return
        try:
            g.motion((event.position().x(),event.position().y()))
            if g.op in ('select','rectangle','lasso'):
                if not self.internal_pick:self.set_outline(g.outline() if g.changed else [])
                return
            if g.op in ('move','erase'):self.molecule=g.model.copy()
            self.selected=g.selection[:]
            self.preview=g.preview;self.request_frame()
        except ValueError as error:self.cancel_gesture();self.failed.emit(error)
    def mouseReleaseEvent(self,event):
        g=self.gesture
        if g is None:return
        expected={Qt.MouseButton.LeftButton:1,Qt.MouseButton.RightButton:3,Qt.MouseButton.MiddleButton:2}.get(event.button())
        if expected!=g.button:return
        self.gesture=None;self.preview=None;self.set_outline([])
        if g.button==3 and not g.changed and np.linalg.norm(np.array([event.position().x(),event.position().y()])-g.start)<=4 and not g.ctrl and not g.shift:
            self.contextRequested.emit(event.position().toPoint());self.prepare();return
        try:
            point=(event.position().x(),event.position().y());g.motion(point)
            if self.internal_pick and g.op=='select':
                if g.atom is not None and not g.changed:self.atomPicked.emit(g.atom)
                elif not g.changed:self.pickingCancelled.emit()
                self.prepare();return
            changed=g.finish(point);self.selected=g.selection[:]
            if changed is not None:self.modelEdited.emit(changed,{'move':'Перемещение мышью','erase':'Ластик','draw':'Рисование'}.get(g.op,'Изменить геометрию'))
            self.selectionChanged.emit(tuple(self.selected));self.prepare()
        except (ValueError,TypeError) as error:
            if g.before is not None:self.molecule=Molecule.from_data(g.before)
            self.selected=g.original_selection;self.prepare();self.failed.emit(error)
    def cancel_gesture(self):
        if self.gesture is not None:
            if self.gesture.before is not None:self.molecule=Molecule.from_data(self.gesture.before)
            self.selected=self.gesture.original_selection[:]
        self.gesture=None;self.preview=None;self.set_outline([]);self.prepare()
    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape:
            self.cancel_gesture();self.internal_pick=False;self.pickingCancelled.emit()
        elif event.key()==Qt.Key.Key_Delete and self.selected:
            if getattr(self,'editing_locked',False):return
            m=self.molecule.copy();m.delete(self.selected);self.selected=[];self.modelEdited.emit(m,'Удалить атомы');self.selectionChanged.emit(())
        else:super().keyPressEvent(event)
    def wheelEvent(self,event):self.camera.zoom(event.angleDelta().y()/120);self.request_frame()

