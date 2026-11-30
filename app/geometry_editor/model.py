"""Editable molecular graph. All coordinates are Cartesian angstroms.

Incomplete chemistry is allowed while drawing. Invalid numeric/topological data
is never allowed; chemical sanitization is a separate operation.
"""
from dataclasses import dataclass, asdict
from collections import Counter
from contextlib import contextmanager
import copy
import json
import math
import numpy as np
import gemmi

FORMAT = 'fglab-geometry'

def integer(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('Требуется целое число.')
    return value

def element(value):
    if not isinstance(value, str): raise ValueError('Некорректный элемент.')
    e = gemmi.Element(value)
    if not 1 <= e.atomic_number <= 118: raise ValueError('Неизвестный элемент: '+value)
    return e.name

def vector(value):
    a = np.asarray(value, float)
    if a.shape != (3,) or not np.isfinite(a).all() or abs(a).max() > 1e6:
        raise ValueError('Координаты: три конечных числа в пределах ±10⁶ Å.')
    return a

def unit(v):
    n = np.linalg.norm(v)
    if not math.isfinite(n) or n < 1e-9: raise ValueError('Совпадающие атомы или неопределённое направление.')
    return np.asarray(v)/n

def rotation(axis, degrees):
    x,y,z = unit(axis); a = math.radians(degrees); c,s = math.cos(a),math.sin(a)
    k = np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
    return c*np.eye(3)+(1-c)*np.outer([x,y,z],[x,y,z])+s*k

@dataclass
class Atom:
    id: int
    element: str
    xyz: list
    charge: int = 0
    frozen: bool = False
    label: str = ''
    radicals: int = 0

@dataclass
class Bond:
    a: int
    b: int
    order: float = 1.

class Molecule:
    def __init__(self):
        self.name = 'Новая молекула'
        self.atoms = []; self.bonds = []; self.charge = 0; self.multiplicity = 1
        self.next_id = 1
        self.provenance = ''
        self.auto_hydrogens = set()

    @classmethod
    def from_scene_graph(cls, elements, coordinates, edges):
        """Build the editable guest topology from zero-based display indices in O(V+E)."""
        from operator import index
        m = cls()
        ids = [m.add_atom(e, p) for e, p in zip(elements, coordinates, strict=True)]
        seen = set()
        for left, right in edges:
            a, b = index(left), index(right)
            if not (0 <= a < len(ids) and 0 <= b < len(ids)) or a == b:
                raise ValueError('Некорректные индексы связи в сцене.')
            pair = (min(a, b), max(a, b))
            if pair not in seen:
                m.bonds.append(Bond(ids[a], ids[b]))
                seen.add(pair)
        return m

    @property
    def xyz(self): return np.asarray([a.xyz for a in self.atoms],float).reshape(-1,3)
    @property
    def elements(self): return [a.element for a in self.atoms]
    @property
    def ids(self): return [a.id for a in self.atoms]
    @property
    def formula(self):
        c = Counter(self.elements)
        return ''.join(e+(str(c[e]) if c[e]>1 else '') for e in sorted(c,key=lambda e:(0 if e=='C' else 1 if e=='H' else 2,e))) or '—'
    def atom(self, atom_id):
        for a in self.atoms:
            if a.id == atom_id: return a
        raise ValueError(f'Атом {atom_id} не найден.')
    def pos(self, atom_id): return np.array(self.atom(atom_id).xyz,float)
    def bond(self,a,b): return next((e for e in self.bonds if {e.a,e.b}=={a,b}),None)
    def neighbours(self,a): return [e.b if e.a==a else e.a for e in self.bonds if a in (e.a,e.b)]

    def validate(self):
        ids = [integer(a.id) for a in self.atoms]
        if len(set(ids))!=len(ids) or any(i<1 for i in ids): raise ValueError('Некорректные идентификаторы атомов.')
        for a in self.atoms:
            a.element=element(a.element); a.xyz=vector(a.xyz).tolist(); integer(a.charge)
            if abs(a.charge)>20 or not isinstance(a.frozen,bool): raise ValueError('Некорректное состояние атома.')
            if not isinstance(a.label,str) or len(a.label)>128: raise ValueError('Некорректная метка атома.')
            if not 0<=integer(a.radicals)<=2:raise ValueError('Некорректное число неспаренных электронов.')
        pairs=set();id_set=set(ids)
        for b in self.bonds:
            integer(b.a); integer(b.b)
            pair=tuple(sorted((b.a,b.b)))
            if b.a not in id_set or b.b not in id_set or b.a==b.b or pair in pairs or b.order not in (1,2,3):
                raise ValueError('Некорректная связь.')
            pairs.add(pair)
        integer(self.charge); integer(self.multiplicity); integer(self.next_id)
        if self.next_id<=max(ids,default=0) or not -100<=self.charge<=100 or not 1<=self.multiplicity<=99:
            raise ValueError('Некорректный заряд, мультиплетность или счётчик атомов.')
        if not isinstance(self.name,str) or len(self.name)>512 or not isinstance(self.provenance,str):
            raise ValueError('Некорректное название/происхождение.')
        return self

    def data(self):
        return dict(format=FORMAT,version=1,units='angstrom',name=self.name,atoms=[asdict(a) for a in self.atoms],
                    bonds=[asdict(b) for b in self.bonds],charge=self.charge,multiplicity=self.multiplicity,
                    next_id=self.next_id,provenance=self.provenance,
                    **({'auto_hydrogens':sorted(self.auto_hydrogens.intersection(self.ids))} if self.auto_hydrogens else {}))
    @classmethod
    def from_data(cls,d):
        if d.get('format')!=FORMAT or d.get('version')!=1 or d.get('units')!='angstrom':
            raise ValueError('Неизвестный формат/версия проекта или единицы координат.')
        m=cls()
        try:
            m.atoms=[Atom(**a) for a in d['atoms']]; m.bonds=[Bond(**b) for b in d['bonds']]
            for key in ('name','charge','multiplicity','next_id','provenance'): setattr(m,key,d[key])
        except (KeyError,TypeError) as e: raise ValueError('Повреждённый проект геометрии.') from e
        values=d.get('auto_hydrogens',[])
        if not isinstance(values,list) or any(type(i) is not int for i in values):raise ValueError('Некорректные метки насыщения H.')
        m.auto_hydrogens=set(values).intersection(a.id for a in m.atoms if a.element=='H')
        if any(b.order==1.5 for b in m.bonds):
            from rdkit import Chem
            graph=Chem.RWMol();indices={}
            for atom in m.atoms:
                a=Chem.Atom(atom.element);a.SetFormalCharge(atom.charge);a.SetNumRadicalElectrons(atom.radicals);indices[atom.id]=graph.AddAtom(a)
            for bond in m.bonds:
                kind={1:Chem.BondType.SINGLE,1.5:Chem.BondType.AROMATIC,2:Chem.BondType.DOUBLE,3:Chem.BondType.TRIPLE}.get(bond.order)
                if kind is None:raise ValueError('Некорректная кратность связи.')
                graph.AddBond(indices[bond.a],indices[bond.b],kind)
            try:
                mol=graph.GetMol();Chem.SanitizeMol(mol);Chem.Kekulize(mol,clearAromaticFlags=True)
                for bond,converted in zip(m.bonds,mol.GetBonds()):bond.order=converted.GetBondTypeAsDouble()
            except Exception as error:raise ValueError('Не удалось преобразовать старые ароматические связи в одинарные/двойные.') from error
        return m.validate()
    def copy(self): return self.from_data(self.data())
    def signature(self): return json.dumps(self.data(),sort_keys=True,allow_nan=False)

    def add_atom(self,e,xyz,charge=0):
        a=Atom(self.next_id,element(e),vector(xyz).tolist(),integer(charge))
        self.next_id+=1; self.atoms.append(a); return a.id
    def set_bond(self,a,b,order=1):
        self.atom(a); self.atom(b)
        if a==b or order not in (1,2,3): raise ValueError('Некорректная связь.')
        old=self.bond(a,b)
        if old: old.order=float(order)
        else: self.bonds.append(Bond(a,b,float(order)))
    def delete(self,ids):
        ids=set(ids); self.auto_hydrogens.difference_update(ids); self.atoms=[a for a in self.atoms if a.id not in ids]
        self.bonds=[b for b in self.bonds if b.a not in ids and b.b not in ids]
    def component(self,start,cut=None):
        self.atom(start); seen={start}; stack=[start]
        while stack:
            i=stack.pop()
            for j in self.neighbours(i):
                if cut and {i,j}==set(cut): continue
                if j not in seen: seen.add(j); stack.append(j)
        return seen
    def side(self,fixed,moving):
        if not self.bond(fixed,moving): raise ValueError('Для изменения нужны последовательно связанные атомы.')
        side=self.component(moving,(fixed,moving))
        if fixed in side: raise ValueError('Связь входит в цикл. Изменение отдельной стороны кольца недоступно в 0.1.')
        return side
    def translate(self,ids,delta):
        delta=vector(delta)
        for i in ids: self.atom(i).xyz=vector(self.pos(i)+delta).tolist()
    def rotate(self,ids,origin,axis,angle):
        r=rotation(axis,angle); origin=vector(origin)
        for i in ids: self.atom(i).xyz=vector(origin+r@(self.pos(i)-origin)).tolist()
    def measure(self,ids):
        p=[self.pos(i) for i in ids]
        if len(p)==2: return float(np.linalg.norm(p[1]-p[0]))
        if len(p)==3: return math.degrees(math.acos(np.clip(unit(p[0]-p[1])@unit(p[2]-p[1]),-1,1)))
        if len(p)==4:
            b=unit(p[2]-p[1]); v=p[0]-p[1]; w=p[3]-p[2]
            v=unit(v-(v@b)*b); w=unit(w-(w@b)*b)
            return math.degrees(math.atan2(np.cross(b,v)@w,v@w))
        raise ValueError('Выберите по порядку 2, 3 или 4 атома.')
    def set_internal(self,ids,value):
        value=float(value)
        if not math.isfinite(value): raise ValueError('Требуется конечное число.')
        if len(set(ids))!=len(ids): raise ValueError('Выберите разные атомы.')
        if len(ids)==2:
            a,b=ids
            if not .1<=value<=100: raise ValueError('Длина: 0.1…100 Å.')
            side=self.side(a,b); self.translate(side,unit(self.pos(b)-self.pos(a))*(value-self.measure(ids)))
        elif len(ids)==3:
            a,b,c=ids
            if not self.bond(a,b) or not .1<=value<=179.9: raise ValueError('Угол: 0.1…179.9°, нужны связи 1–2–3.')
            side=self.side(b,c)
            if a in side: raise ValueError('Выбранные ветви соединены циклом.')
            u=self.pos(a)-self.pos(b); v=self.pos(c)-self.pos(b); axis=np.cross(u,v)
            if np.linalg.norm(axis)<1e-9: axis=np.cross(unit(u),np.eye(3)[np.argmin(abs(unit(u)))])
            self.rotate(side,self.pos(b),axis,value-self.measure(ids))
        elif len(ids)==4:
            a,b,c,d=ids
            if not self.bond(a,b) or not self.bond(c,d): raise ValueError('Нужны связи 1–2–3–4.')
            side=self.side(b,c)
            if a in side or d not in side: raise ValueError('Неоднозначные стороны торсиона.')
            self.rotate(side,self.pos(b),self.pos(c)-self.pos(b),value-self.measure(ids))
        else: raise ValueError('Выберите по порядку 2, 3 или 4 атома.')
    def perceive_connectivity(self):
        from scipy.spatial import cKDTree
        radii=np.array([gemmi.Element(e).covalent_r for e in self.elements])
        if not len(radii): return
        self.bonds=[]
        for i,j in sorted(cKDTree(self.xyz).query_pairs(2*radii.max()*1.18)):
            d=np.linalg.norm(self.xyz[i]-self.xyz[j])
            if .45<d<=1.18*(radii[i]+radii[j]): self.set_bond(self.atoms[i].id,self.atoms[j].id)
    def diagnostics(self):
        notes=[]; xyz=self.xyz
        if len(xyz)>1:
            from scipy.spatial import cKDTree
            pairs=sorted(cKDTree(xyz).query_pairs(.65))
            if pairs: notes.append('Слишком близкие атомы (<0.65 Å): '+', '.join(f'{self.atoms[i].id}–{self.atoms[j].id}' for i,j in pairs[:6]))
        ne=sum(gemmi.Element(e).atomic_number for e in self.elements)-self.charge
        if self.atoms and (ne<1 or ne<self.multiplicity-1 or (ne-self.multiplicity+1)%2):
            notes.append('Заряд и мультиплетность несовместимы с числом электронов.')
        if sum(a.charge for a in self.atoms)!=self.charge: notes.append('Сумма формальных зарядов атомов отличается от общего заряда.')
        limits={'H':1,'C':4,'N':4,'O':3,'F':1,'Cl':1,'Br':1,'I':1}
        bad=[a.id for a in self.atoms if sum(b.order for b in self.bonds if a.id in (b.a,b.b))>limits.get(a.element,8)]
        if bad: notes.append('Проверьте валентность атомов: '+', '.join(map(str,bad[:10])))
        return notes

class History:
    def __init__(self,molecule): self.molecule=molecule; self.undo_stack=[]; self.redo_stack=[]
    @contextmanager
    def edit(self,label):
        before=self.molecule.data()
        try:
            yield self.molecule
            self.molecule.validate()
        except Exception:
            self.molecule=Molecule.from_data(before); raise
        self.record(before,label)
    def record(self,before,label):
        if before!=self.molecule.data():
            self.undo_stack.append((label,copy.deepcopy(before))); self.undo_stack=self.undo_stack[-100:]; self.redo_stack=[]
    def undo(self):
        if not self.undo_stack: return
        label,data=self.undo_stack.pop(); self.redo_stack.append((label,self.molecule.data())); self.molecule=Molecule.from_data(data)
    def redo(self):
        if not self.redo_stack: return
        label,data=self.redo_stack.pop(); self.undo_stack.append((label,self.molecule.data())); self.molecule=Molecule.from_data(data)
