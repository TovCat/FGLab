"""Per-revision drawing index: no changes to the document or chemical model."""
import numpy as np
from . import labels

class Index:
    def __init__(self,structure):
        self.atoms=structure.atoms;self.bonds=structure.bonds;self._bonds={frozenset((b.a,b.b)):b for b in self.bonds}
        self._atoms={a.id:a for a in self.atoms};self._positions={a.id:np.array([a.x,a.y]) for a in self.atoms};self._neighbours={a.id:[] for a in self.atoms}
        for b in self.bonds:self._neighbours[b.a].append(b.b);self._neighbours[b.b].append(b.a)
        self.visible_ids=[a.id for a in self.atoms if not a.parent];self.visible_set=set(self.visible_ids);self._cycle_paths={}
    def atom(self,ident):return self._atoms[ident]
    def pos(self,ident):return self._positions[ident]
    def bond(self,a,b):return self._bonds.get(frozenset((a,b)))
    def neighbours(self,ident):return self._neighbours[ident]

class Prepared:
    def __init__(self,structure,scale,details,measure=None):
        self.index=Index(structure);self.scale=scale;self.details=details;self.measure=measure
        self.labels={i:label for i in self.index.visible_ids if (label:=labels.layout(self.index,i,scale,details,measure=measure)) is not None}
        self.xy=np.array([self.index.pos(i) for i in self.index.visible_ids]).reshape(-1,2)
        self.edges=[b for b in self.index.bonds if b.a in self.index.visible_set and b.b in self.index.visible_set]
        self.starts=np.array([self.index.pos(b.a) for b in self.edges]).reshape(-1,2);self.ends=np.array([self.index.pos(b.b) for b in self.edges]).reshape(-1,2)

    def translate(self,ids,delta):
        # Translation leaves label metrics, neighbours and cycle sides intact.
        for ident in ids:self.index._positions[ident]+=delta
        mask=np.array([i in ids for i in self.index.visible_ids]);self.xy[mask]+=delta
        self.starts[np.array([b.a in ids for b in self.edges],bool)]+=delta
        self.ends[np.array([b.b in ids for b in self.edges],bool)]+=delta

    def reposition(self,ids,points):
        ids=list(ids);changed=set(ids);positions=dict(zip(ids,points))
        for ident,point in positions.items():self.index._positions[ident]=np.array(point,float)
        for j,ident in enumerate(self.index.visible_ids):
            if ident in changed:self.xy[j]=positions[ident]
        for j,b in enumerate(self.edges):
            if b.a in changed:self.starts[j]=positions[b.a]
            if b.b in changed:self.ends[j]=positions[b.b]
        self.relabel(changed|{n for i in changed for n in self.index.neighbours(i)})

    def relabel(self,affected):
        for ident in affected:
            label=labels.layout(self.index,ident,self.scale,self.details,measure=self.measure)
            if label is None:self.labels.pop(ident,None)
            else:self.labels[ident]=label
