"""Ring proposals reuse matching vertices, including a third fusion atom."""
from dataclasses import dataclass, replace
import numpy as np
from .model import BOND_LENGTH


def free_valence(s,ident):
    a=s.atom(ident)
    valence={'C':4,'N':3+(a.charge>0),'O':2+(a.charge>0),'S':2,'P':3,'B':3}.get(a.element,1)
    return valence-sum(s.bond(ident,n).order for n in s.neighbours(ident))-a.hydrogens-a.radicals


def _ring_environment(s, seeds):
    """Fused rings containing a touched atom, with one shell to retain external bond orders.

    Bridge detection requires connectivity only, not a chemically valid canvas.
    The boundary atoms are neighbours, not modified reaction centres.
    """
    from .model import Structure
    adjacency={a.id:[] for a in s.atoms}
    for bond in s.bonds:
        adjacency[bond.a].append(bond.b);adjacency[bond.b].append(bond.a)
    time={};low={};bridges=set()
    core=set(seeds)
    for root in core:
        if root in time:continue
        time[root]=low[root]=len(time)
        stack=[(root,None,iter(adjacency[root]))]
        while stack:
            i,parent,neighbours=stack[-1]
            j=next(neighbours,None)
            if j is None:
                stack.pop()
                if parent is not None:
                    low[parent]=min(low[parent],low[i])
                    if low[i]>time[parent]:bridges.add((min(i,parent),max(i,parent)))
            elif j!=parent:
                if j in time:low[i]=min(low[i],time[j])
                else:
                    time[j]=low[j]=len(time)
                    stack.append((j,i,iter(adjacency[j])))
    todo=list(core)
    while todo:
        i=todo.pop()
        for j in adjacency[i]:
            if j not in core and (min(i,j),max(i,j)) not in bridges:
                core.add(j);todo.append(j)
    bonds=[b for b in s.bonds if b.a in core or b.b in core]
    wanted=core|{i for b in bonds for i in (b.a,b.b)}
    local=Structure();local.next_id=s.next_id
    # Abbreviation ownership/labels belong to the drawing, not the atom valence.
    local.atoms=[replace(a,label='',parent=0) for a in s.atoms if a.id in wanted]
    local.bonds=[replace(b) for b in bonds]
    return local


def _aromatic_edges(s):
    if not s.atoms:return set()
    from . import chemistry
    from rdkit import rdBase
    try:
        with rdBase.BlockLogs():mol=chemistry.to_rdkit(s)
        return {tuple(sorted((s.atoms[b.GetBeginAtomIdx()].id,s.atoms[b.GetEndAtomIdx()].id))) for b in mol.GetBonds() if b.GetIsAromatic()}
    except ValueError:return set()


def _carbon_matching(s,edges,preferred):
    """Hexagonal fusion can have an odd number of carbons (phenalene).

    Keep a closed-shell explicit graph with one peripheral CH2 instead of
    silently creating a radical or duplicating a coincident corner.
    """
    vertices={i for edge in edges for i in edge}
    if len(vertices)%2==0 or any(s.atom(i).element!='C' or s.atom(i).charge or s.atom(i).radicals or s.atom(i).hydrogens for i in vertices):return False
    adjacency={i:[] for i in vertices}
    for a,b in edges:adjacency[a].append(b);adjacency[b].append(a)
    colors={}
    for start in vertices:
        if start in colors:continue
        colors[start]=0;todo=[start]
        for i in todo:
            for j in adjacency[i]:
                if j in colors and colors[i]==colors[j]:return False
                if j not in colors:colors[j]=1-colors[i];todo.append(j)
    candidates=sorted((i for i in vertices if len(s.neighbours(i))==2),key=lambda i:(i not in preferred,-i))
    for saturated in candidates:
        matching={}
        def augment(i,seen):
            for j in adjacency[i]:
                if j==saturated or j in seen:continue
                seen.add(j)
                if j not in matching or augment(matching[j],seen):matching[j]=i;return True
            return False
        for i in sorted(vertices):
            if i!=saturated and colors[i]==0:augment(i,set())
        if len(matching)*2!=len(vertices)-1:continue
        doubles={tuple(sorted((a,b))) for a,b in matching.items()}
        for a,b in edges:
            bond=s.bond(a,b);bond.order=2. if (a,b) in doubles else 1.;bond.stereo='auto'
        return True
    return False

def _kekulize(s,edges,preferred=()):
    from . import chemistry
    from rdkit import rdBase
    try:
        if edges<=_aromatic_edges(s) and all(abs(b.order-1.5)>.01 for b in s.bonds):return
    except ValueError:pass
    Chem,_=chemistry.rdkit();mol=chemistry.raw_molecule(s);index={a.id:i for i,a in enumerate(s.atoms)}
    for a,b in edges:
        bond=mol.GetBondBetweenAtoms(index[a],index[b]);bond.SetBondType(Chem.BondType.AROMATIC);bond.SetIsAromatic(True)
        mol.GetAtomWithIdx(index[a]).SetIsAromatic(True);mol.GetAtomWithIdx(index[b]).SetIsAromatic(True)
    from rdkit import rdBase
    try:
        with rdBase.BlockLogs():Chem.SanitizeMol(mol);Chem.Kekulize(mol,clearAromaticFlags=True)
    except Exception as error:
        if _carbon_matching(s,edges,preferred):
            try:
                with rdBase.BlockLogs():chemistry.to_rdkit(s)
                return
            except ValueError:pass
        raise ValueError('Цикл не помещается с корректной валентностью. Выберите другой атом или связь.') from error
    for b in mol.GetBonds():
        a,z=s.atoms[b.GetBeginAtomIdx()].id,s.atoms[b.GetEndAtomIdx()].id
        bond=s.bond(a,z);bond.order=b.GetBondTypeAsDouble()
        if tuple(sorted((a,z))) in edges:bond.stereo='auto'


def _matches(s,points,fixed):
    # Reusing a merely nearby atom would deform a rigid rotated polygon.
    # Exact shared vertices still close fused rings despite floating error.
    ids=[];used=set();atoms=[a for a in s.atoms if not a.parent and not a.label and a.element=='C'];xy=np.array([[a.x,a.y] for a in atoms]).reshape(-1,2)
    for k,p in enumerate(points):
        ident=fixed.get(k)
        if ident is None and len(atoms):
            distance=np.linalg.norm(xy-p,axis=1)
            candidates=[j for j in np.flatnonzero(distance<BOND_LENGTH*1e-6) if atoms[j].id not in used]
            if candidates:ident=atoms[min(candidates,key=lambda j:distance[j])].id
        ids.append(ident)
        if ident is not None:used.add(ident)
    return ids


def _score(s,points,ids,point):
    old={i for i in ids if i is not None};pairs=list(zip(ids,ids[1:]+ids[:1]))
    if all(a is not None and b is not None and s.bond(a,b) for a,b in pairs):return -1e6
    center=points.mean(axis=0);r=np.linalg.norm(points-center,axis=1).min()
    others=np.array([s.pos(i) for i in s.visible_ids if i not in old]).reshape(-1,2)
    score=3*len(old)
    if len(others):
        # Exact vertex matches are desirable. Atoms in the face interior or
        # close to an unmatched corner are not a valid fusion.
        score-=25*np.count_nonzero(np.linalg.norm(others-center,axis=1)<r*.85)
        for p,i in zip(points,ids):
            if i is None:score-=8*np.count_nonzero(np.linalg.norm(others-p,axis=1)<BOND_LENGTH*.65)
        score+=min(2.,float(np.min(np.linalg.norm(points[:,None]-others[None],axis=-1))))
    score+=float((np.asarray(point)-center)@(center-points[:2].mean(axis=0)))*.001
    return score


def add_ring(s,size,point,anchor=None,edge=None,aromatic=False,spiro=True,direction=None,diene=False,side=None,stretch=1.):
    if size not in range(3,9) or aromatic and size!=6 or diene and size!=5:raise ValueError('Циклы: 3–8 атомов; бензол — 6, циклопентадиен — 5.')
    old_ids=set(s.ids);theta=2*np.pi/size;length=BOND_LENGTH;radius=length/(2*np.sin(np.pi/size))
    if edge is not None:
        a,b=edge;p,q=s.pos(a),s.pos(b);v=q-p;length=np.linalg.norm(v)
        if length<1e-6:raise ValueError('Совпадающие атомы связи.')
        normal=np.array([-v[1],v[0]])/length;mid=(p+q)/2;radius=length/(2*np.sin(np.pi/size));offset=length/(2*np.tan(np.pi/size));candidates=[]
        for sign in ((side,) if side is not None else (1,-1)):
            center=mid+sign*offset*normal;angle=np.arctan2(*(p-center)[::-1])
            points=np.array([center+radius*np.array([np.cos(angle+sign*k*theta),np.sin(angle+sign*k*theta)]) for k in range(size)])
            if stretch!=1.:
                # If a regular ring is blocked by a substituent, extend only
                # the perpendicular axis. The clicked bond and its atoms stay put.
                points+=np.outer((points-mid)@normal,normal)*(stretch-1.)
            ids=_matches(s,points,{0:a,1:b})
            score=_score(s,points,ids,point)
            if score<-1e5 and (aromatic or diene):
                bonds=[s.bond(ids[k],ids[(k+1)%size]) for k in range(size)]
                if all(b.order==1. and b.style=='plain' for b in bonds):score=3*size
            candidates.append((score-2*np.linalg.norm(np.asarray(point)-center)/length,points,ids))
        score,points,ids=max(candidates,key=lambda x:x[0])
        if score<-1e5:raise ValueError('Этот цикл уже нарисован. Выберите свободную сторону.')
    else:
        # A CH of an aromatic ring can only accept a single substituent bond.
        linked=anchor is not None and (not spiro or (aromatic or diene) and free_valence(s,anchor)<3)
        if anchor is not None and (aromatic or diene) and free_valence(s,anchor)<1:raise ValueError('У выбранного атома нет свободной валентности для цикла.')
        d=np.asarray(direction,float) if direction is not None else s.direction(anchor) if anchor is not None else np.array([1.,0.])
        if anchor is not None and not linked and len(s.neighbours(anchor))==1:
            d=s.pos(anchor)-s.pos(s.neighbours(anchor)[0])
        d=d/max(np.linalg.norm(d),1e-9);first=s.pos(anchor)+(length*d if linked else 0) if anchor is not None else np.asarray(point,float)
        center=first+radius*d;angle=np.arctan2(*(first-center)[::-1]);points=np.array([center+radius*np.array([np.cos(angle+k*theta),np.sin(angle+k*theta)]) for k in range(size)])
        ids=_matches(s,points,{0:anchor} if anchor is not None and not linked else {})
    shared={i for i in ids if i is not None}
    old_aromatic=_aromatic_edges(_ring_environment(s,shared)) if aromatic and shared else set()
    return _apply(s,size,points,ids,aromatic,diene,edge,anchor,linked if edge is None else False,old_aromatic,old_ids)


def _apply(s,size,points,ids,aromatic,diene,edge,anchor,linked,old_aromatic,old_ids):
    for k,ident in enumerate(ids):
        if ident is None:ids[k]=s.add_atom('C',points[k])
    for k in range(size):
        a,b=ids[k],ids[(k+1)%size]
        if s.bond(a,b) is None:s.set_bond(a,b)
    if edge is None and anchor is not None and linked:s.set_bond(anchor,ids[0])
    perimeter=[s.bond(ids[k],ids[(k+1)%size]) for k in range(size)]
    previous=[b.order for b in perimeter]
    if aromatic or diene:
        if aromatic:patterns=[(0,2,4),(1,3,5)]
        else:
            first=(0,2) if edge is not None or anchor is not None else (1,3)
            patterns=[first]+[(i,j) for i in range(5) for j in range(i+1,5) if j-i not in (1,4) and (i,j)!=first]
            if edge is None and anchor is not None:
                patterns=[(0,2),(2,4)]  # alpha carbon, either orientation
        # Prefer the clicked edge on a saturated bond, or retain existing
        # double bonds when extending an already unsaturated fragment.
        patterns.sort(key=lambda p:(-sum(previous[k]==2 for k in p),edge is not None and 0 not in p))
        for pattern in patterns:
            for k,bond in enumerate(perimeter):bond.order=2. if k in pattern else 1.
            if all(free_valence(s,i)>=0 for i in ids):break
        else:
            if diene:raise ValueError('Не хватает свободной валентности для двух двойных связей.')
            # The full fused system may admit a different Kekulé assignment.
            for bond,order in zip(perimeter,previous):bond.order=order
        for bond in perimeter:bond.style='plain';bond.stereo='auto'
    if aromatic:
        ring_set=set(ids)
        for b in s.bonds:
            if b.order!=2 or (b.a in ring_set)==(b.b in ring_set):continue
            inside,outside=(b.a,b.b) if b.a in ring_set else (b.b,b.a)
            x,y=s.atom(inside),s.atom(outside)
            if x.element==y.element=='C' and not(x.charge or y.charge or x.radicals or y.radicals or x.label or y.label) and len(s.neighbours(inside))==3 and len(s.neighbours(outside))==1:
                b.order=1.;b.stereo='auto'
        local=_ring_environment(s,ring_set)
        edges=old_aromatic|{tuple(sorted((ids[k],ids[(k+1)%size]))) for k in range(size)}
        _kekulize(local,edges,[i for i in ids if i not in old_ids])
        for a,b in edges:
            source=local.bond(a,b);target=s.bond(a,b)
            target.order=source.order;target.stereo=source.stereo
    s.validate();return ids


@dataclass
class Placement:
    structure:object
    ids:list
    shared:list
    edge:tuple
    center:object


def pick(s,size,point,aromatic=False,diene=False,tolerance=.95*BOND_LENGTH,cache=None,edge=None):
    """Pointer-directed, validated edge/three-vertex attachment proposal.

    Failed placements never advertise their edge endpoints as a valid target.
    Geometry and chemistry are cached per face by the caller's document revision.
    """
    cache={} if cache is None else cache;point=np.asarray(point,float);visible=set(s.visible_ids);options=[];seen=set()
    positions={a.id:np.array([a.x,a.y]) for a in s.atoms};theta=2*np.pi/size
    for bond in s.bonds:
        if bond.a not in visible or bond.b not in visible:continue
        if edge is not None and {bond.a,bond.b}!=set(edge):continue
        p,q=positions[bond.a],positions[bond.b];v=q-p;length=np.linalg.norm(v)
        if length<1e-8:continue
        t=np.clip((point-p)@v/(length*length),0,1)
        if np.linalg.norm(point-p-t*v)>tolerance:continue
        normal=np.array([-v[1],v[0]])/length;mid=(p+q)/2
        for sign in (1,-1):
            center=mid+sign*length/(2*np.tan(np.pi/size))*normal;key=(bond.a,bond.b,sign,size)
            if key in seen:continue
            seen.add(key)
            if edge is None and (point-mid)@(center-mid)<-BOND_LENGTH*.04:continue
            angle=np.arctan2(*(p-center)[::-1]);radius=length/(2*np.sin(np.pi/size))
            points=np.array([center+radius*np.array([np.cos(angle+sign*k*theta),np.sin(angle+sign*k*theta)]) for k in range(size)])
            count=sum(i is not None for i in _matches(s,points,{0:bond.a,1:bond.b}))
            options.append((np.linalg.norm(point-center)/length-.08*count,-count,key,bond,sign,center))
    # Prefer the regular polygon. Only try stretched alternatives if both
    # regular faces interfere with existing atoms (e.g. a zigzag CH2–CH2).
    ordered=sorted(options,key=lambda row:row[:2])
    stretches=(1.,1.16,1.32,1.55,1.85,2.15) if size>=5 else (1.,)
    for stretch in stretches:
        for _,__,face,bond,sign,center in ordered:
            key=(*face,stretch)
            if key not in cache:
                try:
                    out=s.copy();ids=add_ring(out,size,center,edge=(bond.a,bond.b),aromatic=aromatic,diene=diene,side=sign,stretch=stretch)
                    shared=[i for i in ids if i in visible]
                    new=[out.pos(i) for i in ids if i not in visible];other=[positions[i] for i in visible if i not in shared]
                    if new and other and np.min(np.linalg.norm(np.array(new)[:,None]-np.array(other)[None],axis=-1))<.35*BOND_LENGTH:raise ValueError('Наложение вершин цикла.')
                    if any(free_valence(out,i)<0 for i in shared):raise ValueError('Не хватает свободной валентности у общей вершины.')
                    coordinates=np.array([out.pos(i) for i in ids])
                    cache[key]=Placement(out,ids,shared,(bond.a,bond.b),coordinates.mean(axis=0))
                except ValueError:cache[key]=None
                if len(cache)>96:cache.pop(next(iter(cache)))
            if cache[key] is not None:return cache[key]
    return None


def methylene_pivot(s,selection):
    """The unique saturated CH2 vertex of an isolated selected cyclopentadiene."""
    ids=set(selection)
    if len(ids)!=5:return None
    atoms=[s.atom(i) for i in ids]
    if any(a.element!='C' or a.charge or a.radicals or a.label or a.parent for a in atoms):return None
    bonds=[b for b in s.bonds if b.a in ids and b.b in ids]
    if len(bonds)!=5 or sorted(b.order for b in bonds)!=[1.,1.,1.,2.,2.]:return None
    if any(len(s.neighbours(i))!=2 or not set(s.neighbours(i))<=ids for i in ids):return None
    seen=set();todo=[next(iter(ids))]
    while todo:
        i=todo.pop()
        if i not in seen:seen.add(i);todo.extend(set(s.neighbours(i))-seen)
    if seen!=ids:return None
    saturated=[i for i in ids if sum(s.bond(i,j).order for j in s.neighbours(i))==2]
    return s.pos(saturated[0]) if len(saturated)==1 else None
