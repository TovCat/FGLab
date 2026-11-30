"""Surface host/guest picking in the original combined atom index space."""
import numpy as np
from PySide6.QtCore import Qt
from .scene_viewport import SceneViewport
class SurfaceViewport(SceneViewport):
    def __init__(self,owner):self.owner=owner;super().__init__(preferences=owner.preferences)
    def points(self):
        if self.document is None:return [],np.empty((0,3))
        he,hx,_=self.document['host'];ge,gx,_=self.document['guest'];return list(he)+list(ge),np.vstack([hx,gx])
    def atom_at(self,x,y):
        from fglab_core.camera import pick_atom
        from fglab_core.molecular_style import atom_radii
        elements,xyz=self.points();style=self.document['style'];ids=np.flatnonzero(np.array(elements)!='H') if style['hide_hydrogens'] else np.arange(len(xyz));radii=np.asarray(atom_radii(elements,style['molecule_style'],style['atom_scale']));hit=pick_atom(self.camera,xyz[ids],x,y,self.width(),self.height(),radii[ids]) if len(ids) else None;return int(ids[hit]) if hit is not None else None
    def native_click(self,x,y):
        if self.owner.view in ('potential','energy'):return super().native_click(x,y)
        index=self.atom_at(x,y);selected=self.owner.selected
        if index is None:selected=[]
        elif index in selected:selected=[i for i in selected if i!=index]
        else:selected=selected+[index]
        self.owner.selected=selected;nh=len(self.document['host'][0]);self.document=dict(self.document,host_selected=[i for i in selected if i<nh],selected=[i-nh for i in selected if i>=nh]);self.selected=[self.molecule.ids[i] for i in self.document['selected']];self.scene_revision+=1;self.prepare();self.owner.changed.emit()
    def focus_indices(self,ids,pivot=False):
        _,xyz=self.points();ids=np.asarray(ids,dtype=int);ids=ids[(ids>=0)&(ids<len(xyz))]
        if not len(ids):return
        if pivot:self.camera.set_pivot((xyz[ids].min(0)+xyz[ids].max(0))*.5)
        else:self.camera.fit(xyz[ids],self.width()/max(1,self.height()));self.camera.half_height=max(2.5,self.camera.half_height) if len(ids)==1 else self.camera.half_height
        self.prepare();self.owner.changed.emit()
    def focus_at(self,x,y):
        index=self.atom_at(x,y)
        if index is not None:self.focus_indices([index])
    def keyPressEvent(self,event):
        from .keyboard import physical_key
        if self.owner.view not in ('potential','energy') and physical_key(event)=='C' and not event.modifiers()&Qt.KeyboardModifier.ControlModifier:
            self.focus_indices(self.owner.selected or list(range(len(self.points()[1]))),True);event.accept();return
        super().keyPressEvent(event)
