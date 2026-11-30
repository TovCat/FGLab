"""Transactional fragment selection, proper rotations and graph joins."""
from dataclasses import dataclass
import numpy as np
from .model import Structure,Bond,BOND_LENGTH
from . import chemistry


def branch(s,anchor,end):
    if not s.bond(anchor,end):raise ValueError('Выберите существующую связь.')
    todo=[end];seen={end}
    for ident in todo:
        for other in s.neighbours(ident):
            if {ident,other}=={anchor,end}:continue
            if other==anchor:raise ValueError('У циклической связи нет отдельной ветви.')
            if other not in seen:seen.add(other);todo.append(other)
    return s.expand_ids(seen)


def inside_polygon(point,polygon):
    p=np.asarray(point,float);vertices=np.asarray(polygon,float)
    if len(vertices)<3:return False
    inside=False
    for a,b in zip(vertices,np.roll(vertices,1,axis=0)):
        d=b-a;length=d@d
        if length and np.linalg.norm(a+np.clip((p-a)@d/length,0,1)*d-p)<1e-7:return True
        if (a[1]>p[1])!=(b[1]>p[1]) and p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0]:inside=not inside
    return inside


def replace_elements(s,ids,symbol):
    ids=[i for i in ids if i in s.visible_ids]
    s.delete([a.id for a in s.atoms if a.parent in ids])
    for ident in ids:
        a=s.atom(ident)
        if a.element!=symbol:a.hydrogens=0
        a.element=symbol;a.label=''
    return len(ids)


def nearby_pairs(s,moving,tolerance=.22*BOND_LENGTH):
    moving=set(moving);source=[i for i in s.visible_ids if i in moving];target=[i for i in s.visible_ids if i not in moving];candidates=[]
    if source and target:
        source_set,target_set=set(source),set(target)
        from scipy.spatial import cKDTree
        positions={a.id:np.array([a.x,a.y]) for a in s.atoms}
        left=np.array([positions[i] for i in source]);right=np.array([positions[i] for i in target])
        tree=cKDTree(right)
        for i,neighbours in enumerate(tree.query_ball_point(left,tolerance)):
            for j in neighbours:
                distance=float(np.linalg.norm(left[i]-right[j]))
                if distance<tolerance:candidates.append((distance,source[i],target[j]))
    pairs=[];used=set()
    for _,a,b in sorted(candidates):
        if a not in used and b not in used:pairs.append((a,b));used.update((a,b))
    return pairs


def _stereo(s):
    Chem,_=chemistry.rdkit();mol=chemistry.to_rdkit(s)
    atoms={a.id:mol.GetAtomWithIdx(i).GetProp('_CIPCode') for i,a in enumerate(s.atoms) if mol.GetAtomWithIdx(i).HasProp('_CIPCode')}
    bonds={tuple(sorted((s.atoms[b.GetBeginAtomIdx()].id,s.atoms[b.GetEndAtomIdx()].id))):str(b.GetStereo()) for b in mol.GetBonds() if b.GetStereo() in (Chem.BondStereo.STEREOE,Chem.BondStereo.STEREOZ)}
    return atoms,bonds


def merge_pairs(s,pairs):
    """Return a checked copy. Stationary IDs survive; errors never touch s."""
    pairs=[(a,b) for a,b in pairs if a!=b]
    if not pairs:raise ValueError('Нет совпадающих атомов для склейки.')
    if len({a for a,b in pairs})!=len(pairs) or len({b for a,b in pairs})!=len(pairs) or {a for a,b in pairs}&{b for a,b in pairs}:raise ValueError('Неоднозначное соответствие атомов при склейке.')
    for a,b in pairs:
        x,y=s.atom(a),s.atom(b)
        if x.parent or y.parent or x.label or y.label:raise ValueError('Перед склейкой раскройте сокращённую группу.')
        if (x.element,x.charge,x.radicals,x.hydrogens)!=(y.element,y.charge,y.radicals,y.hydrogens):raise ValueError('Конфликт элементов, заряда, H или радикальных меток в точке склейки.')
    from .rings import _aromatic_edges,_kekulize
    old_atoms,old_stereo=_stereo(s);merged={i for pair in pairs for i in pair}
    if any(i in old_atoms for i in merged) or any(set(pair)&merged for pair in old_stereo):raise ValueError('Точка склейки содержит заданную стереохимию. Выберите другой атом или связь.')
    aromatic=_aromatic_edges(s);mapping=dict(pairs);out=s.copy();out.atoms=[a for a in out.atoms if a.id not in mapping];out.bonds=[];records={}
    for b in s.bonds:
        a,z=mapping.get(b.a,b.a),mapping.get(b.b,b.b)
        if a==z:continue
        key=tuple(sorted((a,z)));is_aromatic=tuple(sorted((b.a,b.b))) in aromatic
        if key in records:
            old,was_aromatic=records[key]
            if old.order!=b.order and not (was_aromatic and is_aromatic):raise ValueError('У совмещаемых связей различная кратность.')
            if old.style!=b.style or old.stereo!=b.stereo and not(was_aromatic and is_aromatic):raise ValueError('Конфликт стереообозначений у совмещаемых связей.')
        else:records[key]=(Bond(a,z,b.order,b.style,b.stereo),is_aromatic)
    out.bonds=[b for b,ar in records.values()]
    for a in out.atoms:a.parent=mapping.get(a.parent,a.parent)
    aromatic={tuple(sorted((mapping.get(a,a),mapping.get(b,b)))) for a,b in aromatic if mapping.get(a,a)!=mapping.get(b,b)}
    if aromatic:_kekulize(out,aromatic)
    if any(len(out.neighbours(i))>12 for i in out.ids):raise ValueError('Не больше 12 связей вокруг одного атома.')
    out.validate();chemistry.to_rdkit(out)
    new_atoms,new_bonds=_stereo(out)
    # Conservative: even a CIP priority change is reported instead of silently
    # accepting a potentially inverted surviving stereocenter.
    if any(new_atoms.get(i)!=code for i,code in old_atoms.items() if i not in merged) or any(new_bonds.get(pair)!=code for pair,code in old_stereo.items()):raise ValueError('Склейка меняет заданную стереохимию или приоритеты CIP. Операция отменена.')
    return out


@dataclass
class JoinProposal:
    structure:Structure
    pairs:list
    preview:list
    connection:str="merge"


def _join(s,source,target,flip=False):
    if source[0]!=target[0]:raise ValueError('Совмещайте атом с атомом или связь со связью.')
    skind,sv=source;_,tv=target
    src=[sv] if skind=='atom' else list(sv);dst=[tv] if skind=='atom' else list(tv)
    if set(src)&set(dst):raise ValueError('Выберите разные атомы или связи.')
    component=next(set(c) for c in s.components() if src[0] in c);same=bool(component&set(dst));candidates=[]
    variants=[dst]*12 if skind=='atom' and not same else [dst] if skind=='atom' else [dst,dst[::-1],dst,dst[::-1]]
    for orient,ends in enumerate(variants):
        out=s.copy();pairs=list(zip(src,ends));original={i:out.pos(i) for i in component}
        if same:
            if any(np.linalg.norm(out.pos(a)-out.pos(b))>.4*BOND_LENGTH for a,b in pairs):continue
        elif skind=='atom':
            p=out.pos(src[0]);a=out.pos(ends[0]);angle=orient*np.pi/6;c,t=np.cos(angle),np.sin(angle);rotation=np.array([[c,-t],[t,c]])
            for i in component:atom=out.atom(i);atom.x,atom.y=map(float,a+rotation@(original[i]-p))
        else:
            p,q=out.pos(src[0]),out.pos(src[1]);a,b=out.pos(ends[0]),out.pos(ends[1]);u=q-p;v=b-a
            if min(np.linalg.norm(u),np.linalg.norm(v))<1e-6:continue
            angle=np.arctan2(v[1],v[0])-np.arctan2(u[1],u[0]);c,t=np.cos(angle),np.sin(angle);matrix=np.array([[c,-t],[t,c]])*np.linalg.norm(v)/np.linalg.norm(u)
            if orient>=2:
                # Alternative edge pairing without placing an achiral ring on
                # top of its neighbour. merge_pairs independently rejects any
                # reflection that changes assigned stereochemistry.
                unit=v/np.linalg.norm(v);matrix=(2*np.outer(unit,unit)-np.eye(2))@matrix
            for i in component:atom=out.atom(i);atom.x,atom.y=map(float,a+matrix@(original[i]-p))
        preview=[(out.pos(b.a),out.pos(b.b)) for b in out.bonds if b.a in component and b.b in component]
        moving=set(component)-set(src);fixed=set(out.visible_ids)-component-set(ends)
        moved=[out.pos(i) for i in moving if i in out.visible_ids];stationary=[out.pos(j) for j in fixed]
        penalty=float(np.maximum(0,.65*BOND_LENGTH-np.linalg.norm(np.array(moved)[:,None]-np.array(stationary)[None],axis=-1)).sum()) if moved and stationary else 0.
        if skind=='atom' and not same:
            for i in s.neighbours(src[0]):
                for j in s.neighbours(ends[0]):
                    u=out.pos(i)-out.pos(src[0]);v=out.pos(j)-out.pos(ends[0]);angle=np.arccos(np.clip(u@v/max(np.linalg.norm(u)*np.linalg.norm(v),1e-9),-1,1));penalty+=.3*(angle-2*np.pi/3)**2
        candidates.append((penalty,orient,out,pairs,preview))
    good=[];errors=[]
    for penalty,orient,out,pairs,preview in sorted(candidates,key=lambda c:(c[0],c[1])):
        try:merged=merge_pairs(out,pairs)
        except ValueError as error:errors.append(error);continue
        try:proposal=finish(JoinProposal(merged,pairs,preview),s,source,target)
        except ValueError as error:errors.append(error);continue
        good.append(proposal)
        if skind=='atom':return good[0]
    if not good:
        if errors:raise errors[0]
        raise ValueError('Внутри одной молекулы сначала сблизьте совмещаемые атомы; отдельные фрагменты выравниваются автоматически.')
    return good[1 if flip and len(good)>1 else 0]


def join(s,source,target,flip=False,force_bond=False):
    from rdkit import rdBase
    with rdBase.BlockLogs():
        if force_bond:
            if source[0]=='bond' and target[0]=='bond':return bridge(s,source[1],target[1],flip)
            if source[0]!='atom' or target[0]!='atom':raise ValueError('Протягивание начинается и заканчивается на атомах либо на двух связях.')
            return finish(link(s,source[1],target[1]),s,source,target)
        return finish(_join_or_link(s,source,target,flip),s,source,target)


def _join_or_link(s,source,target,flip=False):
    try:return _join(s,source,target,flip)
    except ValueError as original:
        if source[0]!='atom' or target[0]!='atom' or source[1]==target[1]:raise
        a,b=source[1],target[1];x,y=s.atom(a),s.atom(b)
        if (x.element,x.charge,x.radicals,x.hydrogens)!=(y.element,y.charge,y.radicals,y.hydrogens) or x.label or y.label or x.parent or y.parent:raise
        mol=chemistry.to_rdkit(s);index={atom.id:i for i,atom in enumerate(s.atoms)};left,right=mol.GetAtomWithIdx(index[a]),mol.GetAtomWithIdx(index[b])
        required=sum(bond.GetBondTypeAsDouble() for atom in (left,right) for bond in atom.GetBonds())+x.hydrogens
        allowed=max(left.GetTotalValence(),right.GetTotalValence())
        if required<=allowed+1e-8:raise original
        # A failed overlap is retried as a real single bond, never as a change
        # to atom identity, charge or assigned stereochemistry.
        atoms,stereo=_stereo(s)
        if a in atoms or b in atoms or any({a,b}&set(pair) for pair in stereo):raise original
        return link(s,a,b)


def link(s,a,b):
    if s.bond(a,b):raise ValueError('Эти атомы уже соединены.')
    out=s.copy();component=next(set(c) for c in s.components() if a in c)
    if b not in component:
        def outward(ident):
            vectors=[s.pos(i)-s.pos(ident) for i in s.neighbours(ident)];direction=-sum((v/max(np.linalg.norm(v),1e-9) for v in vectors),np.zeros(2))
            return direction/np.linalg.norm(direction) if np.linalg.norm(direction)>1e-8 else s.direction(ident)
        target=outward(b);source=outward(a);angle=np.arctan2(-target[1],-target[0])-np.arctan2(source[1],source[0]);c,t=np.cos(angle),np.sin(angle);rotation=np.array([[c,-t],[t,c]]);origin=s.pos(a);end=s.pos(b)+BOND_LENGTH*target
        for ident in component:atom=out.atom(ident);atom.x,atom.y=map(float,end+rotation@(s.pos(ident)-origin))
    before_atoms,before_bonds=_stereo(s);out.set_bond(a,b);out.validate();after_atoms,after_bonds=_stereo(out)
    if before_atoms!=after_atoms or any(after_bonds.get(pair)!=value for pair,value in before_bonds.items()):raise ValueError('Соединение меняет заданную стереохимию; операция отменена.')
    preview=[(out.pos(bond.a),out.pos(bond.b)) for bond in out.bonds if bond.a in component and bond.b in component or {bond.a,bond.b}=={a,b}]
    return JoinProposal(out,[],preview,'bond')


def finish(proposal,original,source,target):
    from .clashes import relieve
    src=[source[1]] if source[0]=='atom' else list(source[1]);dst=[target[1]] if target[0]=='atom' else list(target[1])
    moving=next(set(c) for c in original.components() if src[0] in c)
    mapping=dict(proposal.pairs);movable={mapping.get(i,i) for i in moving}|set(dst)
    out=relieve(proposal.structure,dst if proposal.connection=='merge' else src+dst,movable)
    proposal.structure=out
    source_edges=[b for b in original.bonds if b.a in moving and b.b in moving]
    proposal.preview=[(out.pos(mapping.get(b.a,b.a)),out.pos(mapping.get(b.b,b.b))) for b in source_edges]
    original_edges={tuple(sorted((mapping.get(b.a,b.a),mapping.get(b.b,b.b)))) for b in original.bonds}
    proposal.preview.extend((out.pos(b.a),out.pos(b.b)) for b in out.bonds if tuple(sorted((b.a,b.b))) not in original_edges)
    return proposal


def bridge(s,source,target,flip=False):
    """Two new single bonds, retaining all four vertices and both edges."""
    from .clashes import score
    src=list(source);dst=list(target)
    if len(set(src+dst))!=4 or not s.bond(*src) or not s.bond(*dst):raise ValueError('Выберите две разные связи отдельных фрагментов.')
    component=next(set(c) for c in s.components() if src[0] in c)
    if component & set(dst):raise ValueError('Протяните между связями двух отдельных фрагментов.')
    before=_stereo(s);candidates=[];errors=[]
    for reverse in (False,True):
        ends=dst[::-1] if reverse else dst
        u=s.pos(src[1])-s.pos(src[0]);v=s.pos(ends[1])-s.pos(ends[0]);length=np.linalg.norm(v)
        if min(length,np.linalg.norm(u))<1e-6:raise ValueError('Связь имеет нулевую длину.')
        angle=np.arctan2(v[1],v[0])-np.arctan2(u[1],u[0]);c,t=np.cos(angle),np.sin(angle);rotation=np.array([[c,-t],[t,c]])
        normal=np.array([-v[1],v[0]])/length
        for side in (1,-1):
            out=s.copy();start=s.pos(ends[0])+side*BOND_LENGTH*normal
            for atom in out.atoms:
                if atom.id in component:atom.x,atom.y=map(float,start+rotation@(s.pos(atom.id)-s.pos(src[0])))
            try:
                for a,b in zip(src,ends):out.set_bond(a,b)
                out.validate()
                if _stereo(out)!=before:raise ValueError('Соединение изменяет заданную стереохимию.')
                candidates.append((score(out)[0],out))
            except ValueError as error:errors.append(error)
    for _,out in sorted(candidates,key=lambda item:item[0])[int(bool(flip)):] + sorted(candidates,key=lambda item:item[0])[:int(bool(flip))]:
        try:return finish(JoinProposal(out,[],[],'bridge'),s,('bond',source),('bond',target))
        except ValueError as error:errors.append(error)
    raise errors[0] if errors else ValueError('Нет допустимого соединения двух связей.')
