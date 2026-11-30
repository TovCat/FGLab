"""Bounded, topology-preserving relief of clashes introduced by a join.

Only proper in-plane rotations about acyclic single bonds are considered.
Rings, bond orders, atom identities and assigned stereo are never rebuilt.
"""
import numpy as np
from .model import BOND_LENGTH


def score(s,threshold=.65):
    atoms=[a for a in s.atoms if not a.parent];xy=np.array([[a.x,a.y] for a in atoms]).reshape(-1,2);index={a.id:i for i,a in enumerate(atoms)}
    distance=np.linalg.norm(xy[:,None]-xy[None],axis=-1);mask=np.triu(np.ones(distance.shape,bool),1)
    for b in s.bonds:
        if b.a in index and b.b in index:mask[index[b.a],index[b.b]]=mask[index[b.b],index[b.a]]=False
    close=mask & (distance<threshold*BOND_LENGTH);rows,cols=np.where(close)
    penalty=float(((threshold*BOND_LENGTH-distance[close])/BOND_LENGTH).sum());involved={atoms[i].id for i in np.r_[rows,cols]}
    # An atom crossing the middle of a bond is also an overlap even if the
    # endpoints themselves are sufficiently far apart.
    for b in s.bonds:
        if b.a not in index or b.b not in index:continue
        a,z=xy[index[b.a]],xy[index[b.b]];v=z-a;length=v@v
        if length<1e-10:continue
        t=(xy-a)@v/length;d=np.linalg.norm(xy-a-t[:,None]*v,axis=1)
        hits=np.flatnonzero((t>.12)&(t<.88)&(d<.12*BOND_LENGTH))
        for k in hits:
            if atoms[k].id not in (b.a,b.b):penalty+=1.;involved.update((atoms[k].id,b.a,b.b))
    return penalty,involved


def relieve(s,locked,movable):
    from .editing import branch,_stereo
    best=s;value,involved=score(best)
    if value<1e-8:return best
    original_stereo=_stereo(s);locked=set(locked);movable=set(movable)
    for _ in range(3):
        candidates=[]
        for b in best.bonds:
            if b.order!=1 or b.style!='plain':continue
            for anchor,end in ((b.a,b.b),(b.b,b.a)):
                try:ids=set(branch(best,anchor,end))
                except ValueError:continue
                if ids & locked or not ids<=movable or not ids & involved:continue
                candidates.append((len(ids),anchor,ids))
        winner=None;winner_score=value
        for _,anchor,ids in sorted(candidates,key=lambda c:c[0])[:12]:
            origin=best.pos(anchor)
            for angle in (np.pi/3,-np.pi/3,2*np.pi/3,-2*np.pi/3,np.pi):
                out=best.copy();c,t=np.cos(angle),np.sin(angle);rotation=np.array([[c,-t],[t,c]])
                for atom in out.atoms:
                    if atom.id in ids:atom.x,atom.y=map(float,origin+rotation@(np.array([atom.x,atom.y])-origin))
                penalty,_=score(out)
                if penalty>=winner_score-1e-8:continue
                try:
                    if _stereo(out)!=original_stereo:continue
                except ValueError:continue
                winner,winner_score=out,penalty
                if penalty<1e-8:break
            if winner_score<1e-8:break
        if winner is None:break
        best=winner;value,involved=score(best)
        if value<1e-8:break
    # Leave a crowded but readable diagram editable. Reject a true atom
    # collision or atom-on-bond overlap instead of silently stacking groups.
    if score(best,.35)[0]>1e-8:raise ValueError('При соединении накладываются атомы или группы. Переместите фрагмент либо смените ориентацию (Tab).')
    return best
