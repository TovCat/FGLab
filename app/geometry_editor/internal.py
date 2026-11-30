"""Explicit, transactional internal-coordinate edits from an immutable snapshot.

Modes refer to this edit, independently of the optimization frozen flags.
Groups are graph components after cutting the relevant boundary bonds. A group
cannot contain another selected moving/fixed branch (axis atoms are exempt).
"""
import math
import numpy as np
from .model import Molecule,unit

FIX='фиксировать'
TRANSLATE_GROUP='транслировать группу'
TRANSLATE_ATOM='транслировать атом'
ROTATE_GROUP='вращать группу'
ROTATE_ATOM='вращать атом'
OPTIONS={2:((TRANSLATE_GROUP,TRANSLATE_ATOM,FIX),)*2,
         3:((FIX,ROTATE_GROUP,ROTATE_ATOM,TRANSLATE_GROUP),(TRANSLATE_ATOM,TRANSLATE_GROUP,FIX),(FIX,ROTATE_GROUP,ROTATE_ATOM,TRANSLATE_GROUP)),
         4:((ROTATE_GROUP,ROTATE_ATOM,FIX),)*2}
BOUNDS={2:(.1,100.),3:(.1,179.9),4:(-180.,180.)}

def _component(m,start,cuts):
    seen={start};stack=[start];cuts={frozenset(x) for x in cuts}
    while stack:
        a=stack.pop()
        for b in m.neighbours(a):
            if frozenset((a,b)) not in cuts and b not in seen:seen.add(b);stack.append(b)
    return seen

def partition_groups(m,seeds,blocked=()):
    import heapq
    blocked=set(blocked);owners={};best={};queue=[]
    positions={a.id:np.asarray(a.xyz) for a in m.atoms}
    neighbours={ident:[] for ident in positions};seeds=set(seeds)
    for bond in m.bonds:neighbours[bond.a].append(bond.b);neighbours[bond.b].append(bond.a)
    for seed in seeds:heapq.heappush(queue,(0,0.,seed,seed))
    while queue:
        distance,geometric,seed,atom=heapq.heappop(queue);rank=(distance,geometric,seed)
        if atom in blocked or atom in best and best[atom]<=rank:continue
        best[atom]=rank;owners[atom]=seed
        for nxt in neighbours[atom]:
            if nxt in blocked or nxt in seeds and nxt!=seed:continue
            heapq.heappush(queue,(distance+1,float(np.linalg.norm(positions[nxt]-positions[seed])),seed,nxt))
    return {seed:{a for a,owner in owners.items() if owner==seed} for seed in seeds}

def motion_sets(m,ids,modes,*,partition=None):
    n=len(ids)
    if n not in OPTIONS or len(ids)!=len(set(ids)) or len(modes)!=len(OPTIONS[n]):raise ValueError('Выберите разные атомы по порядку.')
    for i in ids:m.atom(i)
    if any(mode not in allowed for mode,allowed in zip(modes,OPTIONS[n])):raise ValueError('Недопустимый режим движения.')
    if all(mode==FIX for mode in modes):raise ValueError('Хотя бы один атом должен оставаться подвижным.')
    indices=(0,1) if n==2 else (0,1,2) if n==3 else (0,3)
    seeds=ids if n!=4 else [ids[0],ids[3]]
    if partition is None:partition=partition_groups(m,seeds,ids[1:3] if n==4 else ())
    groups=[]
    for index,mode in zip(indices,modes):
        if mode==FIX:groups.append(set());continue
        if mode in (ROTATE_ATOM,TRANSLATE_ATOM):group={ids[index]}
        else:group=partition[ids[index]]
        if set(ids).intersection(group)!={ids[index]}:raise ValueError('Группа захватывает другой выбранный атом: выберите движение одного атома или другую ветвь.')
        if any(group&other for other in groups):raise ValueError('Подвижные группы пересекаются; выберите движение одного атома.')
        groups.append(group)
    return groups

def defaults(m,ids,*,partition=None):
    preferred={2:(FIX,TRANSLATE_GROUP),3:(FIX,FIX,ROTATE_GROUP),4:(FIX,ROTATE_GROUP)}[len(ids)]
    try:motion_sets(m,ids,preferred,partition=partition);return preferred
    except ValueError:return {2:(FIX,TRANSLATE_ATOM),3:(FIX,FIX,ROTATE_ATOM),4:(FIX,ROTATE_ATOM)}[len(ids)]

def permitted(m,ids,modes,index,candidate,*,partition=None):
    proposed=list(modes);proposed[index]=candidate
    try:motion_sets(m,ids,proposed,partition=partition);return True
    except ValueError:return False

def transform(snapshot,ids,value,modes):
    m=Molecule.from_data(snapshot)
    return apply_motion(m,ids,value,modes,motion_sets(m,ids,modes))

def apply_motion(m,ids,value,modes,groups):
    """Apply a validated plan from the same, unchanged reference geometry."""
    n=len(ids);value=float(value);lo,hi=BOUNDS[n]
    if not math.isfinite(value) or not lo<=value<=hi:raise ValueError(f'Допустимый диапазон: {lo:g}…{hi:g}.')
    old=m.measure(ids)
    if abs(value-old)<1e-10:return m
    if n==2:
        axis=unit(m.pos(ids[1])-m.pos(ids[0]));count=sum(bool(g) for g in groups)
        for sign,g in zip((-1,1),groups):
            if g:m.translate(g,axis*sign*(value-old)/count)
    elif n==3:
        a,b,c=[m.pos(i) for i in ids];u=a-b;v=c-b;axis=np.cross(u,v)
        if np.linalg.norm(axis)<1e-9:axis=np.cross(unit(u),np.eye(3)[np.argmin(abs(unit(u)))])
        axis=unit(axis);remaining=value-old;count=sum(bool(g) for g in groups)
        if groups[1]:
            # Central motion preserves the ratio AB/BC and the endpoint positions.
            # Bond lengths can change: two fixed endpoints and a moving vertex
            # cannot in general preserve both lengths while changing the angle.
            intermediate=old+remaining/count
            direction=unit(c-a);length=np.linalg.norm(c-a)
            ratio=np.linalg.norm(a-b)/np.linalg.norm(c-b)
            bc=length/math.sqrt((ratio-1)**2+2*ratio*(1-math.cos(math.radians(intermediate))))
            ab=ratio*bc;x=(ab*ab-bc*bc+length*length)/(2*length)
            normal=b-a-direction*((b-a)@direction)
            if np.linalg.norm(normal)<1e-9:normal=np.cross(axis,direction)
            new_b=a+direction*x+unit(normal)*math.sqrt(max(0.,ab*ab-x*x))
            m.translate(groups[1],new_b-b);b=new_b
            remaining=value-m.measure(ids)
        endpoints=sum(bool(groups[i]) for i in (0,2))
        for index,sign in ((0,-1),(2,1)):
            g=groups[index]
            if not g:continue
            delta=sign*remaining/endpoints;point=m.pos(ids[index])
            if modes[index]==TRANSLATE_GROUP:
                from .model import rotation
                target=b+rotation(axis,delta)@(point-b);m.translate(g,target-point)
            else:m.rotate(g,b,axis,delta)
    else:
        delta=(value-old+180)%360-180;count=sum(bool(g) for g in groups)
        origin=m.pos(ids[1]);axis=m.pos(ids[2])-origin
        for sign,g in zip((-1,1),groups):
            if g:m.rotate(g,origin,axis,sign*delta/count)
    m.validate();measured=m.measure(ids)
    error=abs((measured-value+180)%360-180) if n==4 else abs(measured-value)
    if error>1e-5:raise ValueError('Эта комбинация не позволяет корректно изменить координату.')
    return m
