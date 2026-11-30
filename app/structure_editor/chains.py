"""A carbon-chain gesture stays a proposal until mouse release."""
import numpy as np
from .model import BOND_LENGTH,MAX_ATOMS


def rotate(v,angle):
    c,t=np.cos(angle),np.sin(angle);return np.array([[c,-t],[t,c]])@v


def straight(s,start,target,anchor=None,previous=()):
    start=np.asarray(start,float);delta=np.asarray(target,float)-start;distance=np.linalg.norm(delta)
    if distance<BOND_LENGTH*(.5 if len(previous)>1 else .65):return [start]
    aim=delta/distance
    first=s.directions(anchor) if anchor is not None else np.array([[np.cos(a),np.sin(a)] for a in np.arange(12)*np.pi/6])
    # Alternating +/-60-degree turns give 120-degree carbon angles.
    pairs=[(d,rotate(d,sign*np.pi/3)) for d in first for sign in (1,-1)]
    def score(pair):
        axis=pair[0]+pair[1]
        return float(axis@aim/np.linalg.norm(axis))
    # Equivalent forward axes can start on opposite sides of the chain.
    # Give them a deterministic order, then retain the current zigzag until
    # the pointer deliberately leaves its angular sector.
    d,e=max(pairs,key=lambda pair:round(score(pair),10))
    if len(previous)>1:
        old_d=(previous[1]-start)/BOND_LENGTH
        same=[pair for pair in pairs if np.linalg.norm(pair[0]-old_d)<1e-6]
        if len(previous)>2:same=[pair for pair in same if np.linalg.norm(pair[1]-(previous[2]-previous[1])/BOND_LENGTH)<1e-6]
        if same:
            old=max(same,key=score)
            if score(old)>=score((d,e))-.022:d,e=old
    axis=(d+e)/np.linalg.norm(d+e);count=max(1,int(round(max(0,delta@axis)/(BOND_LENGTH*np.sqrt(3)/2))))
    old_count=len(previous)-1
    if old_count>0 and abs(delta@axis/(BOND_LENGTH*np.sqrt(3)/2)-old_count)<.62:count=old_count
    capacity=MAX_ATOMS-len(s.atoms)-(0 if anchor is not None else 1);count=min(count,capacity)
    result=[start]
    for i in range(count):result.append(result[-1]+BOND_LENGTH*(d if i%2==0 else e))
    return result


def follow(s,points,target,anchor=None):
    result=[np.array(p,float) for p in points];target=np.asarray(target,float)
    available=MAX_ATOMS-len(s.atoms)-(0 if anchor is not None else 1)
    # Retrace an existing segment before considering a new turn. The wider
    # backward threshold avoids append/pop jitter at a zigzag corner.
    while len(result)>1:
        a,b=result[-2:];v=b-a;t=float((target-a)@v/max(v@v,1e-12))
        if not (-.25<t<.5 and np.linalg.norm(target-(a+np.clip(t,0,1)*v))<.45*BOND_LENGTH):break
        result.pop()
    occupied=[s.pos(i) for i in s.visible_ids if i!=anchor]
    while len(result)-1<available and np.linalg.norm(target-result[-1])>BOND_LENGTH*.92:
        delta=target-result[-1]
        if len(result)==1:
            directions=s.directions(anchor) if anchor is not None else np.array([[np.cos(a),np.sin(a)] for a in np.arange(12)*np.pi/6])
        else:
            old=(result[-1]-result[-2])/BOND_LENGTH;directions=np.array([rotate(old,np.pi/3),rotate(old,-np.pi/3)])
        candidates=sorted(directions,key=lambda d:-float(d@delta));next_point=None
        for d in candidates:
            p=result[-1]+BOND_LENGTH*d
            if d@delta<BOND_LENGTH*.45:continue
            old=np.asarray(occupied+result[:-1]).reshape(-1,2)
            if len(old) and np.linalg.norm(old-p,axis=1).min()<BOND_LENGTH*.4:continue
            next_point=p;break
        if next_point is None:break
        result.append(next_point)
    return result


def commit(s,points,anchor=None,sealed=None):
    ids=[] if anchor is None else [anchor]
    todo=points if anchor is None else points[1:]
    for k,p in enumerate(todo):
        if sealed and k==len(todo)-1:
            ids.append(ids[sealed['index']] if sealed['kind']=='cycle' else sealed['id']);continue
        existing=[i for i in s.visible_ids if not s.atom(i).label and i not in ids and np.linalg.norm(s.pos(i)-p)<BOND_LENGTH*.16]
        ids.append(existing[0] if existing else s.add_atom('C',p))
    for a,b in zip(ids,ids[1:]):s.set_bond(a,b)
    return ids


def _snap(s,points,target,anchor,radius,allow_shift=False):
    """Return a sealed proposal only on an explicit pointer target."""
    target=np.asarray(target,float);tip=points[-1]
    # Prefer retracing over closure when the mouse travels back along the
    # incoming segment; a genuine cycle continues forward around a turn.
    incoming=tip-points[-2] if len(points)>1 else np.array([1.,0.])
    def forward(point):
        delta=np.asarray(point)-tip;distance=np.linalg.norm(delta)
        return .45*BOND_LENGTH<distance<1.65*BOND_LENGTH and delta@incoming>-.85*distance*max(np.linalg.norm(incoming),1e-9)
    for k,p in enumerate(points[:-2]):
        if np.linalg.norm(target-p)<=radius and forward(p):
            result=points+[np.asarray(p).copy()]
            return result,dict(kind='cycle',index=k,resume=[p.copy() for p in points],back=tip.copy(),end=np.asarray(p).copy())
    candidates=[a for a in s.atoms if not a.parent and not a.label and np.linalg.norm(np.array([a.x,a.y])-target)<=radius]
    if not candidates:return None
    atom=min(candidates,key=lambda a:np.linalg.norm(np.array([a.x,a.y])-target));point=np.array([atom.x,atom.y]);distance=np.linalg.norm(point-tip)
    if atom.id==anchor:
        if len(points)<3 or not forward(point):return None
        return points+[point],dict(kind='atom',id=atom.id,resume=[p.copy() for p in points],back=tip.copy(),end=point)
    if len(s.neighbours(atom.id))>=12 or distance>1.65*BOND_LENGTH and not (allow_shift and anchor is None):return None
    if len(points)<2:return None
    resume=[p.copy() for p in points]
    if anchor is None:
        # Match a real endpoint by translating the whole free chain. Its
        # internal lengths and 120-degree turns remain exact.
        if distance<.45*BOND_LENGTH:
            result=[p+(point-tip) for p in points];back=result[-2]
        else:
            directions=[rotate(incoming/max(np.linalg.norm(incoming),1e-9),a) for a in (np.pi/3,-np.pi/3)]
            direction=max(directions,key=lambda d:d@(point-tip));end=tip+BOND_LENGTH*direction
            result=[p+(point-end) for p in points+[end]];back=result[-2]
    else:
        # The existing anchor stays fixed. Snap only the last endpoint.
        result=points[:-1]+[point] if distance<.45*BOND_LENGTH else points+[point];back=result[-2]
    if anchor is None:
        old=result[-2]-point;options=[];occupied=np.array([s.pos(i) for i in s.visible_ids if i!=atom.id]).reshape(-1,2)
        for direction in s.directions(atom.id):
            angle=np.arctan2(direction[1],direction[0])-np.arctan2(old[1],old[0]);candidate=[point+rotate(p-point,angle) for p in result]
            collision=float(np.maximum(0,.4*BOND_LENGTH-np.linalg.norm(np.array(candidate[:-1])[:,None]-occupied[None],axis=-1)).sum()) if len(occupied) else 0.
            options.append((100*collision+abs(np.arctan2(np.sin(angle),np.cos(angle))),candidate))
        result=min(options,key=lambda row:row[0])[1];back=result[-2]
    return result,dict(kind='atom',id=atom.id,resume=resume,back=back.copy(),end=point)


def advance(s,points,target,anchor=None,sealed=None,radius=.3*BOND_LENGTH,free=True):
    """Advance, snap, freeze; reverse motion explicitly reopens a sealed tail."""
    points=[np.array(p,float) for p in points];target=np.asarray(target,float)
    if sealed:
        back=np.asarray(sealed['back']);end=np.asarray(sealed['end']);direction=back-end;length=np.linalg.norm(direction)
        projection=float((target-end)@direction/max(length,1e-9))
        lateral=np.linalg.norm(target-end-projection*direction/max(length,1e-9))
        if np.linalg.norm(target-back)<.55*BOND_LENGTH or projection>.55*length and lateral<.55*BOND_LENGTH:
            return [p.copy() for p in sealed['resume']],None
        return points,sealed
    snapped=_snap(s,points,target,anchor,radius) if free else None
    if snapped:return snapped
    if free:
        # A fast backward pointer jump may skip several tail segments. Only
        # trim at an explicit old vertex after ruling out a valid ring closure.
        for k,p in enumerate(points[:-1]):
            if np.linalg.norm(target-p)<=radius:return points[:k+1],None
    result=follow(s,points,target,anchor) if free else straight(s,points[0],target,anchor,points)
    snapped=_snap(s,result,target,anchor,radius,allow_shift=True) if free else None
    return snapped if snapped else (result,None)
