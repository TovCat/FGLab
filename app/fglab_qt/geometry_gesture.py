"""Toolkit-independent 3D gestures; preview is detached until one history commit."""
import numpy as np
from geometry_editor.model import Molecule
from fglab_core.camera import pick_atom

class GeometryGesture:
    def __init__(self,molecule,camera,size,selection,mode,point,button=1,shift=False,ctrl=False,alt=False,symbol='C',order=1,visible_ids=None):
        self.camera=camera;self.size=size
        self.selection=list(selection);self.original_selection=list(selection);self.start=np.asarray(point,float);self.last=self.start.copy()
        self.button=button;self.shift=shift;self.ctrl=ctrl;self.symbol=symbol;self.order=order;self.changed=False;self.points=[tuple(point)];self.preview=None
        if visible_ids is not None:self.visible_ids=set(visible_ids)
        self.op='pan' if button==2 or ctrl and button==3 else 'orbit' if alt or button==3 else mode
        self.before=molecule.data() if self.op in ('draw','move','erase') else None
        self.model=molecule.copy() if self.before is not None else molecule
        self.atom=self.hit_atom(point)
        if self.op=='move' and self.atom is None:self.op='orbit';self.before=None;self.model=molecule
        if self.op=='orbit':
            from geometry_editor.view_geometry import mass_center
            self.camera.set_pivot(mass_center(self.model))
        if self.op=='move' and self.atom not in self.selection:self.selection=[self.atom]
        if self.op=='erase':self.erase(point)
        if self.op=='draw':
            p=self.model.pos(self.atom) if self.atom is not None else self.world(point);self.preview=(p,p)
    def world(self,point,plane=None):
        w,h=self.size;base=self.camera.center if plane is None else np.asarray(plane)
        projected,_=self.camera.project([base],w,h)
        return base+self.camera.rotation().T@np.array([(point[0]-projected[0,0])*2*self.camera.half_height/h,-(point[1]-projected[0,1])*2*self.camera.half_height/h,0.])
    def hit_atom(self,point):
        ids=self.model.ids;xyz=self.model.xyz
        if hasattr(self,'visible_ids'):
            keep=np.array([i in self.visible_ids for i in ids],bool);xyz=xyz[keep];ids=[i for i,on in zip(ids,keep) if on]
        i=pick_atom(self.camera,xyz,*point,*self.size)
        return ids[i] if i is not None else None
    def hit_bond(self,point):
        best=None;distance=9.;p=np.asarray(point)
        for b in self.model.bonds:
            if hasattr(self,'visible_ids') and (b.a not in self.visible_ids or b.b not in self.visible_ids):continue
            xy,_=self.camera.project([self.model.pos(b.a),self.model.pos(b.b)],*self.size);d=xy[1]-xy[0]
            t=np.clip((p-xy[0])@d/max(d@d,1e-9),0,1);dist=np.linalg.norm(xy[0]+t*d-p)
            if dist<distance:best=b;distance=dist
        return best
    def erase(self,point):
        ident=self.hit_atom(point)
        if ident is not None:self.model.delete([ident])
        else:
            b=self.hit_bond(point)
            if b is not None:self.model.bonds.remove(b)
    def motion(self,point):
        point=np.asarray(point,float);delta=point-self.last
        if np.linalg.norm(point-self.start)>4:self.changed=True
        if self.op=='orbit':self.camera.arcball(self.last,point,*self.size)
        elif self.op=='pan':self.camera.pan(*delta,self.size[1])
        elif self.op=='move' and self.changed:
            self.model.translate(self.selection,self.camera.rotation().T@np.array([delta[0],-delta[1],0.])*2*self.camera.half_height/self.size[1])
            from geometry_editor.view_geometry import mass_center
            self.camera.set_pivot(mass_center(self.model))
        elif self.op=='erase':
            for t in np.linspace(0,1,max(2,int(np.linalg.norm(delta)/4)+1))[1:]:self.erase(self.last+t*delta)
        elif self.op=='lasso' and np.linalg.norm(point-self.points[-1])>3:self.points.append(tuple(point))
        elif self.op=='draw':
            start=self.model.pos(self.atom) if self.atom is not None else self.world(self.start);target=self.hit_atom(point)
            self.preview=(start,self.model.pos(target) if target is not None else self.world(point,start))
        self.last=point
    def outline(self):
        if self.op=='lasso':return self.points+[tuple(self.last),self.points[0]]
        if self.op=='rectangle' or self.op=='select' and self.changed:
            a,b=self.start;x,y=self.last;return [(a,b),(x,b),(x,y),(a,y),(a,b)]
        return []
    def finish(self,point):
        m=self.model;a=self.atom;point=np.asarray(point,float)
        if self.op=='select' and not self.changed:
            if a is None:
                b=self.hit_bond(point);ids=[b.a,b.b] if b else []
                self.selection=[] if set(ids)==set(self.selection) else ids
            else:self.selection=[i for i in self.selection if i!=a] if a in self.selection else self.selection+[a]
        elif self.op=='orbit' and not self.changed and self.button==1 and a is None:self.selection=[]
        elif self.op=='draw':
            if self.changed:
                if a is None:a=m.add_atom(self.symbol,self.world(self.start))
                target=self.hit_atom(point)
                if target is None:target=m.add_atom(self.symbol,self.world(point,m.pos(a)))
                if target!=a:m.set_bond(a,target,self.order)
                self.selection=[target]
            elif a is not None:m.atom(a).element=self.symbol
            else:
                b=self.hit_bond(point)
                if b:b.order={1:2,2:3,3:1}[b.order]
                else:self.selection=[m.add_atom(self.symbol,self.world(point))]
        elif self.op in ('rectangle','lasso','select'):
            xy,_=self.camera.project(m.xyz,*self.size)
            if self.op!='lasso':hit=np.all((xy>=np.minimum(self.start,point))&(xy<=np.maximum(self.start,point)),axis=1)
            else:
                from matplotlib.path import Path
                polygon=self.points+[tuple(point)];hit=Path(polygon).contains_points(xy,radius=.5) if len(polygon)>=3 else np.zeros(len(xy),bool)
            ids=[a.id for a,on in zip(m.atoms,hit) if on];self.selection=list(dict.fromkeys(self.selection+ids)) if self.shift else ids
            if hasattr(self,'visible_ids'):self.selection=[i for i in self.selection if i in self.visible_ids]
        elif self.op=='erase':self.erase(point)
        existing=set(m.ids);self.selection=[i for i in self.selection if i in existing]
        if self.before is None:return None
        m.validate()
        return m if m.data()!=self.before else None
