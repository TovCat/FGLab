"""Editable 2D chemistry graph; incomplete chemistry is valid while drawing.

Coordinates are diagram units, with a nominal bond length 1.5. They are never
interpreted as a planar 3D conformer. Hydrogens are implicit except where set.
"""
from dataclasses import dataclass,asdict
from contextlib import contextmanager
import json,math,hashlib
import numpy as np
from geometry_editor.model import element,integer
BOND_LENGTH=1.5
MAX_ATOMS=400
MAX_NEIGHBOURS=12

@dataclass
class Atom:
    id:int
    element:str
    x:float
    y:float
    charge:int=0
    hydrogens:int=0
    label:str=''
    parent:int=0
    radicals:int=0
    charge_angle:float|None=None  # radians in the diagram plane
    radical_angle:float|None=None

@dataclass
class Bond:
    a:int
    b:int
    order:float=1.
    style:str='plain'
    stereo:str='auto'

class Structure:
    def __init__(self):self.atoms=[];self.bonds=[];self.next_id=1;self.name='Новая структура'
    @property
    def ids(self):return [a.id for a in self.atoms]
    @property
    def visible_ids(self):return [a.id for a in self.atoms if not a.parent]
    @property
    def xy(self):return np.asarray([[a.x,a.y] for a in self.atoms],float).reshape(-1,2)
    def atom(self,ident):
        for a in self.atoms:
            if a.id==ident:return a
        raise ValueError('Атом не найден.')
    def pos(self,ident):a=self.atom(ident);return np.array([a.x,a.y])
    def bond(self,a,b):return next((v for v in self.bonds if {v.a,v.b}=={a,b}),None)
    def neighbours(self,a):return [b.b if b.a==a else b.a for b in self.bonds if a in (b.a,b.b)]
    def add_atom(self,e,xy,charge=0,hydrogens=0):
        if len(self.atoms)>=MAX_ATOMS:raise ValueError('В 2D-редакторе допускается до 400 атомов.')
        p=np.asarray(xy,float)
        if p.shape!=(2,) or not np.isfinite(p).all():raise ValueError('Некорректная позиция атома.')
        a=Atom(self.next_id,element(e),float(p[0]),float(p[1]),integer(charge),integer(hydrogens));self.atoms.append(a);self.next_id+=1;return a.id
    def set_bond(self,a,b,order=1.,style='plain',stereo='auto'):
        self.atom(a);self.atom(b)
        if stereo not in ('auto','unspecified') or stereo!='auto' and order!=2 or a==b or order not in (1.,1.5,2.,3.) or style not in ('plain','up','down') or style!='plain' and order!=1:raise ValueError('Некорректная связь.')
        old=self.bond(a,b)
        if old:old.a=a;old.b=b;old.order=float(order);old.style=style;old.stereo=stereo
        else:
            if len(self.neighbours(a))>=MAX_NEIGHBOURS or len(self.neighbours(b))>=MAX_NEIGHBOURS:raise ValueError('Не больше 12 связей вокруг одного атома.')
            self.bonds.append(Bond(a,b,float(order),style,stereo))
    def delete(self,ids):
        ids=set(self.expand_ids(ids));self.atoms=[a for a in self.atoms if a.id not in ids];self.bonds=[b for b in self.bonds if b.a not in ids and b.b not in ids]
    def expand_ids(self,ids):
        ids=set(ids);return [a.id for a in self.atoms if a.id in ids or a.parent in ids]
    def subset(self,ids):
        ids=set(self.expand_ids(ids));data=self.data();data['atoms']=[a for a in data['atoms'] if a['id'] in ids];data['bonds']=[b for b in data['bonds'] if b['a'] in ids and b['b'] in ids]
        for a in data['atoms']:
            if a['parent'] not in ids:a['parent']=0
        return Structure.from_data(data)
    def append(self,other,offset=(0,0)):
        other.validate();offset=np.asarray(offset,float);mapping={}
        for a in other.atoms:mapping[a.id]=self.add_atom(a.element,np.array([a.x,a.y])+offset,a.charge,a.hydrogens)
        for a in other.atoms:
            out=self.atom(mapping[a.id]);out.label=a.label;out.parent=mapping.get(a.parent,0);out.radicals=a.radicals;out.charge_angle=a.charge_angle;out.radical_angle=a.radical_angle
        for b in other.bonds:self.set_bond(mapping[b.a],mapping[b.b],b.order,b.style,b.stereo)
        self.validate();return mapping
    def validate(self):
        if len(self.atoms)>MAX_ATOMS:raise ValueError('Предел 2D-редактора: 400 атомов.')
        ids=self.ids
        if len(set(ids))!=len(ids) or any(integer(i)<1 for i in ids):raise ValueError('Повреждены идентификаторы атомов.')
        for a in self.atoms:
            a.element=element(a.element)
            if isinstance(a.x,bool) or isinstance(a.y,bool) or not np.isfinite([a.x,a.y]).all() or max(abs(a.x),abs(a.y))>1e6:raise ValueError('Некорректные координаты 2D.')
            if not -8<=integer(a.charge)<=8 or not 0<=integer(a.hydrogens)<=8:raise ValueError('Заряд атома: −8…8; явные H: 0…8.')
            if any(angle is not None and (not isinstance(angle,(int,float)) or not math.isfinite(angle)) for angle in (a.charge_angle,a.radical_angle)):raise ValueError("Некорректное положение знака.")
            if not 0<=integer(a.radicals)<=2:raise ValueError('Число неспаренных электронов на атоме: 0…2.')
            if not isinstance(a.label,str) or len(a.label)>32 or a.parent and (a.parent not in ids or a.parent==a.id or not self.atom(a.parent).label or self.atom(a.parent).parent):raise ValueError('Повреждено сокращение группы.')
        pairs=set()
        for b in self.bonds:
            pair=tuple(sorted((integer(b.a),integer(b.b))))
            if b.a not in ids or b.b not in ids or b.a==b.b or pair in pairs or b.stereo not in ('auto','unspecified') or b.stereo!='auto' and b.order!=2 or b.order not in (1.,1.5,2.,3.) or b.style not in ('plain','up','down') or b.style!='plain' and b.order!=1:raise ValueError('Повреждена связь 2D.')
            pairs.add(pair)
        if integer(self.next_id)<=max(ids,default=0) or not isinstance(self.name,str) or len(self.name)>512:raise ValueError('Некорректное состояние структуры.')
        return self
    def data(self):return dict(format='FGLab-structure2d',schema_version=1,units='diagram',name=self.name,atoms=[{k:v for k,v in asdict(a).items() if v is not None or k not in ('charge_angle','radical_angle')} for a in self.atoms],bonds=[asdict(b) for b in self.bonds],next_id=self.next_id)
    @classmethod
    def from_data(cls,data):
        if not isinstance(data,dict) or data.get('format')!='FGLab-structure2d' or data.get('schema_version')!=1 or data.get('units')!='diagram':raise ValueError('Неизвестный формат 2D-структуры.')
        s=cls()
        try:s.name=data['name'];s.next_id=data['next_id'];s.atoms=[Atom(**a) for a in data['atoms']];s.bonds=[Bond(**b) for b in data['bonds']];return s.validate()
        except (KeyError,TypeError,OverflowError) as error:raise ValueError('Повреждена 2D-структура.') from error
    def signature(self):return hashlib.sha256(json.dumps(self.data(),sort_keys=True,allow_nan=False).encode()).hexdigest()
    def copy(self):return self.from_data(self.data())
    def components(self):
        remaining=set(self.ids);groups=[]
        while remaining:
            todo=[remaining.pop()];group=[]
            while todo:
                i=todo.pop();group.append(i)
                for j in self.neighbours(i):
                    if j in remaining:remaining.remove(j);todo.append(j)
            groups.append(group)
        return groups
    def directions(self,anchor,order=1.):
        """Organic sketch angles, relative to the existing first bond."""
        p=self.pos(anchor);near=self.neighbours(anchor)
        if not near:
            angles=np.pi/6+np.arange(12)*np.pi/6;return np.column_stack([np.cos(angles),np.sin(angles)])
        old=np.arctan2(*((self.pos(near[0])-p)[::-1]))
        orders=[self.bond(anchor,n).order for n in near]
        linear=self.atom(anchor).element=='C' and (3 in orders or order==3 or order==2 and 2 in orders)
        if len(near)==1:
            angles=np.array([old+np.pi]) if linear else np.array([old+2*np.pi/3,old-2*np.pi/3])
        elif len(near)==2:
            ds=np.array([self.pos(i)-p for i in near]);ds/=np.maximum(np.linalg.norm(ds,axis=1)[:,None],1e-9);d=-ds.sum(axis=0)
            angles=np.array([np.arctan2(d[1],d[0])]) if np.linalg.norm(d)>1e-5 else np.array([old+np.pi/2,old-np.pi/2])
        elif len(near)==3:
            # Keep the first three substituents trigonal; place the fourth
            # between the second and third, opposite the first, not a square.
            angles=old+np.array([np.pi,np.pi/3,5*np.pi/3])
        else:
            if len(near)>=MAX_NEIGHBOURS:raise ValueError('Не больше 12 связей вокруг одного атома.')
            angles=old+np.arange(12)*np.pi/6
        # Never reuse an occupied ray, even for a manually distorted junction.
        existing=np.array([self.pos(i)-p for i in near]);lengths=np.linalg.norm(existing,axis=1);existing=existing[lengths>1e-8]/lengths[lengths>1e-8,None]
        candidates=np.column_stack([np.cos(angles),np.sin(angles)])
        free=np.max(candidates@existing.T,axis=1)<np.cos(np.pi/12) if len(existing) else np.ones(len(candidates),bool)
        if np.any(free):return candidates[free]
        # A 30° circle has space for twelve distinct substituents. Rotate the
        # lattice with the first bond, keeping established chemistry angles.
        angles=old+np.arange(12)*np.pi/6;candidates=np.column_stack([np.cos(angles),np.sin(angles)])
        free=np.max(candidates@existing.T,axis=1)<np.cos(np.pi/12)
        if not np.any(free):
            # A manually drawn junction need not align to the lattice. Use
            # the middle of its largest gap instead of reusing an old ray.
            occupied=np.sort(np.arctan2(existing[:,1],existing[:,0]));gaps=np.diff(np.r_[occupied,occupied[0]+2*np.pi]);i=int(np.argmax(gaps));angle=occupied[i]+gaps[i]/2
            return np.array([[np.cos(angle),np.sin(angle)]])
        return candidates[free]
    def direction(self,anchor,order=1.,preferred=None):
        p=self.pos(anchor);directions=self.directions(anchor,order)
        if preferred is not None:
            d=np.asarray(preferred,float);return directions[np.argmax(directions@d)]
        angles=np.arctan2(directions[:,1],directions[:,0])
        points=p+BOND_LENGTH*np.column_stack([np.cos(angles),np.sin(angles)])
        other=self.xy
        distances=np.linalg.norm(points[:,None,:]-other[None,:,:],axis=-1)
        scores=np.min(distances,axis=1)
        return directions[int(np.argmax(np.round(scores,6)))]
    def extend(self,anchor,e='C',order=1.,style='plain',target=None):
        p=self.pos(anchor)+BOND_LENGTH*self.direction(anchor,order) if target is None else np.asarray(target,float)
        new=self.add_atom(e,p);self.set_bond(anchor,new,order,style);return new
    def ring(self,size,point,anchor=None,edge=None,aromatic=False,spiro=True,direction=None,diene=False):
        from .rings import add_ring
        return add_ring(self,size,point,anchor,edge,aromatic,spiro,direction,diene)

class History:
    def __init__(self,structure=None):self.structure=structure or Structure();self.undo_stack=[];self.redo_stack=[]
    def record(self,before):
        if before!=self.structure.data():self.undo_stack.append(before);self.undo_stack=self.undo_stack[-100:];self.redo_stack=[]
    @contextmanager
    def edit(self):
        before=self.structure.data()
        try:yield self.structure;self.structure.validate()
        except BaseException:self.structure=Structure.from_data(before);raise
        self.record(before)
    def undo(self):
        if self.undo_stack:self.redo_stack.append(self.structure.data());self.structure=Structure.from_data(self.undo_stack.pop())
    def redo(self):
        if self.redo_stack:self.undo_stack.append(self.structure.data());self.structure=Structure.from_data(self.redo_stack.pop())
