"""Native Qt event/document host for the original 2D gesture algorithms."""
from types import SimpleNamespace
import numpy as np
from PySide6.QtCore import Qt,QPointF,QPoint
from structure_editor import render,editing
from structure_editor.drawing import Prepared
from structure_editor.model import Structure
from .sketch_gestures import SketchGestures,BONDS,RINGS

class _SelectionPanel:
    def __init__(self,canvas):
        self.canvas=canvas;self.status=SimpleNamespace(set=canvas.instructionChanged.emit)
        self.issues={}
    @property
    def s(self):return self.canvas.structure
    @property
    def history(self):return self.canvas.history
    @property
    def selection(self):return list(self.canvas.selection)
    @selection.setter
    def selection(self,value):self.canvas.select(value)
    @property
    def tool(self):return self.canvas.tool
    @tool.setter
    def tool(self,value):self.canvas.tool=value;self.canvas.toolChanged.emit(value)
    @property
    def element(self):return self.canvas.element
    @property
    def group(self):return self.canvas.group
    @property
    def chem(self):return self.canvas.details
    def refresh_tools(self):self.canvas.toolChanged.emit(self.tool)
    def changed(self,autosave=True):self.canvas._edited() if autosave else self.canvas.update()
    def error(self,error):self.canvas.error.emit(str(error))
    def edit(self,operation):
        try:
            with self.history.edit():operation()
            self.changed()
        except (ValueError,TypeError) as error:self.error(error)

class SketchHost(SketchGestures):
    def __init__(self,canvas):
        self.canvas=canvas;self.panel=_SelectionPanel(canvas)
        self.gesture=None;self.preview=None;self.preview_label=None;self.pointer=None
        self.hover_ids=[];self.context_hover=None;self.join_source=None;self.join_target_atom=None
        self.join_proposal=None;self.join_flip=False;self._join_key=None
        self.delete_before=None;self._motion_event=None
        self._revision=0;self._prepared_key=None;self._prepared=None
        self._ring_pick_key=None;self._ring_pick_cache={}
    @property
    def scale(self):return self.canvas.scale
    @property
    def offset(self):return self.canvas.offset
    @offset.setter
    def offset(self,value):self.canvas.offset=np.asarray(value,float)
    def focus_canvas(self):self.canvas.setFocus()
    def screen(self,point):return np.asarray(point)*[self.scale,-self.scale]+self.offset
    def world(self,x,y):return self.canvas.world(QPointF(x,y))
    def invalidate(self):self._revision+=1;self._prepared_key=None;self.canvas._pictures.clear()
    def redraw(self):
        if self.gesture and self.gesture['op'] in ('move','rotate','erase'):self.canvas._pictures.clear()
        self.canvas.update()
    def drawing(self):
        # Gestures update this retained geometry by the incremental transform.
        # Rebuilding after mutating atoms would then apply that transform twice.
        key=(id(self.panel.s),self._revision,self.scale)
        if key!=self._prepared_key:
            self._prepared=Prepared(self.panel.s,self.scale,self.panel.chem,measure=self.canvas.measure);self._prepared_key=key
        return self._prepared
    def hit_atom(self,x,y,exclude=None):
        d=self.drawing();ids=d.index.visible_ids
        if not ids:return None
        distances=np.linalg.norm(self.screen(d.xy)-[x,y],axis=1)
        if exclude in ids:distances[ids.index(exclude)]=np.inf
        index=int(np.argmin(distances))
        if distances[index]<=max(5,min(12,self.scale*.35)):return ids[index]
        for ident,label in d.labels.items():
            if ident==exclude:continue
            p=self.screen(d.index.pos(ident));lo,top,hi,bottom=label.bounds
            if p[0]+lo<=x<=p[0]+hi and p[1]+top<=y<=p[1]+bottom:return ident
        return None
    def hit_bond(self,x,y):
        d=self.drawing()
        if not d.edges:return None
        a=self.screen(d.starts);v=self.screen(d.ends)-a
        t=np.clip(np.sum((np.array([x,y])-a)*v,axis=1)/np.maximum(np.sum(v*v,axis=1),1e-9),0,1)
        distance=np.linalg.norm(a+t[:,None]*v-[x,y],axis=1);i=int(np.argmin(distance))
        return d.edges[i] if distance[i]<max(10,min(15,self.scale*.4)) else None
    def bounds(self):return render.frame(self.drawing().index,self.panel.selection,self.screen,self.scale,self.panel.chem,self.drawing())
    def set_hover(self,ids):
        ids=list(dict.fromkeys(self.context_hover if self.context_hover is not None else ids))
        if self.hover_ids!=ids:self.hover_ids=ids;self.canvas.update()
    def context_highlight(self,point):
        a=self.hit_atom(point.x(),point.y());b=None if a is not None else self.hit_bond(point.x(),point.y())
        self.context_hover=[a] if a is not None else [b.a,b.b] if b is not None else []
        self.set_hover(self.context_hover)
    def hover(self,event):
        self.pointer=(event.x,event.y)
        if self.delete_before is not None:self.delete_motion(event);return
        if self.gesture:return
        a=self.hit_atom(event.x,event.y);b=None if a is not None else self.hit_bond(event.x,event.y);tool=self.panel.tool
        if tool=='join':self.join_hover(a,b);return
        ids=([a] if a is not None else [b.a,b.b] if b is not None and (tool in RINGS or tool in BONDS or tool in ('erase','select')) else []) if tool not in ('lasso','pivot') else []
        if tool in RINGS:
            placement=self.ring_target(event,a,b)
            ids=placement.shared if placement is not None else ([a] if a is not None else [])
        if tool=='chain' and b is not None:ids=[]
        self.set_hover(ids)
        if a is not None and a in self.panel.issues:self.panel.status.set('; '.join(self.panel.issues[a]))
    def edit_label(self,ident):self.canvas.edit_inline_label(ident)
    def context_menu(self,event):self.canvas.contextRequested.emit(QPoint(round(event.x),round(event.y)))
    def cancel(self,clear_join=True):
        self.canvas.close_inline_label()
        self.finish_delete()
        g=self.gesture
        if g and g.get('before') and g['op'] in ('move','rotate','erase'):
            self.panel.history.structure=Structure.from_data(g['before']);self.invalidate()
        self.gesture=None;self.preview=None;self.preview_label=None;self._motion_event=None
        if clear_join:self.join_source=None;self.join_target_atom=None;self.join_proposal=None;self._join_key=None;self.join_flip=False
        self.set_hover([]);self.redraw()
    def delete_press(self):
        if self.panel.tool in ('select','lasso'):
            if self.canvas.selection:
                with self.panel.history.edit():self.panel.s.delete(self.canvas.selection)
                self.canvas.select([]);self.panel.changed()
            return
        if self.delete_before is None:
            self.cancel();self.delete_before=self.panel.s.data();self.canvas._before=self.delete_before
        if self.pointer:self.erase_at(*self.pointer)
    def delete_motion(self,event):
        point=np.array([event.x,event.y]);old=np.asarray(self.pointer) if self.pointer else point
        for xy in np.linspace(old,point,max(1,int(np.linalg.norm(point-old)/4))+1):self.erase_at(*xy)
        self.pointer=tuple(point)
    def finish_delete(self):
        before=self.delete_before;self.delete_before=None
        if before is not None:
            self.panel.history.record(before);self.canvas._before=None;self.panel.changed()

    @staticmethod
    def event(event):
        modifiers=event.modifiers();state=(1 if modifiers&Qt.KeyboardModifier.ShiftModifier else 0)|(4 if modifiers&Qt.KeyboardModifier.ControlModifier else 0)|(8 if modifiers&Qt.KeyboardModifier.AltModifier else 0)
        p=event.position();return SimpleNamespace(x=p.x(),y=p.y(),state=state)
