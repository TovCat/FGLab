"""Finite linear homopolymers. Explicit graph, rigid local frames, Å/degrees.

Building is not a polymerization reaction or an energy minimization. Every link
replaces explicitly identified leaving atoms; no bond perception is performed.
"""
import copy, hashlib, json
import numpy as np
from geometry_editor.model import Molecule, Atom, Bond, unit, rotation


def identity(document):
    return hashlib.sha256(json.dumps(document,sort_keys=True,allow_nan=False,separators=(',',':')).encode()).hexdigest()


def leaving(m,anchor,explicit=None,order=1):
    ns=m.neighbours(anchor)
    if explicit:
        ids=set(map(int,explicit))
        if anchor in ids or not ids.issubset(m.ids):raise ValueError('Некорректная уходящая группа.')
        roots=[i for i in ns if i in ids]
        if not roots:raise ValueError('Уходящая группа не соединена с центром.')
        entire=set().union(*(m.side(anchor,root) for root in roots))
        if entire!=ids:raise ValueError('Укажите всю терминальную уходящую группу; циклический фрагмент удалить нельзя.')
        if sum(m.bond(anchor,root).order for root in roots)!=order:raise ValueError('Удаляемые связи должны освобождать валентность выбранной межзвенной связи.')
        return sorted(ids),roots
    hs=[i for i in ns if m.atom(i).element=='H' and len(m.neighbours(i))==1]
    if len(hs)!=order:raise ValueError('У центра '+str(anchor)+' нет однозначного набора терминальных H для этой кратности. Укажите уходящие H/группы явно.')
    return hs,hs


def outward(m,anchor,roots):return unit(np.mean([m.pos(i) for i in roots],axis=0)-m.pos(anchor))


def frame(direction,reference):
    x=unit(direction);y=np.asarray(reference)-np.dot(reference,x)*x
    if np.linalg.norm(y)<1e-8:y=np.eye(3)[np.argmin(abs(x))]-x*np.eye(3)[np.argmin(abs(x))].dot(x)
    y=unit(y);return np.column_stack((x,y,np.cross(x,y)))


def prepare(document,rule):
    from geometry_editor.chemistry import to_rdkit
    m=Molecule.from_data(document);mol=to_rdkit(m)
    if len(m.component(m.ids[0]))!=len(m.atoms):raise ValueError('Повторяющееся звено должно быть одним связным графом.')
    if any(a.GetNumImplicitHs() for a in mol.GetAtoms()):raise ValueError('Достройте явные H в редакторе перед построением цепи.')
    h,t=int(rule['head']),int(rule['tail'])
    if h==t or any(m.atom(i).element=='H' for i in (h,t)):raise ValueError('Выберите два разных тяжёлых атома Head и Tail.')
    order=int(rule.get('bond_order',1))
    if order not in (1,2,3):raise ValueError('Кратность межзвенной связи: 1, 2 или 3.')
    lh,rh=leaving(m,h,rule.get('head_leaving'),order);lt,rt=leaving(m,t,rule.get('tail_leaving'),order)
    if set(lh)&set(lt) or h in lt or t in lh:raise ValueError('Уходящие группы перекрываются с центрами соединения.')
    length=float(rule.get('length_a',1.47));torsion=float(rule.get('torsion_deg',180))
    if not np.isfinite([length,torsion]).all() or not .4<length<4:raise ValueError('Проверьте длину связи и торсион.')
    return m,h,t,lh,rh,lt,rt,length,torsion


def build(document,rule,n,*,max_atoms=None):
    from .geometry_memory import require_memory
    from geometry_editor.chemistry import to_rdkit
    n=int(n)
    if n<1:raise ValueError('Число звеньев должно быть положительным.')
    m,h,t,lh,rh,lt,rt,length,torsion=prepare(document,rule)
    estimate=n*len(m.atoms)
    if max_atoms is not None and estimate>int(max_atoms):raise ValueError('Достигнут заданный бюджет атомов серии.')
    require_memory(estimate*4096,'Построение олигомера')
    order=int(rule.get('bond_order',1));head_out=outward(m,h,rh);tail_out=outward(m,t,rt)
    core=[a for a in m.atoms if a.id not in set(lh+lt) and a.id!=h]
    reference=next((m.pos(a.id)-m.pos(h) for a in core if np.linalg.norm(np.cross(head_out,m.pos(a.id)-m.pos(h)))>1e-6),m.pos(t)-m.pos(h))
    source_frame=frame(head_out,reference);out=Molecule();out.name=m.name+' · n='+str(n);mapping=[];links=[];previous=None
    for k in range(n):
        if k==0:R=np.eye(3);shift=np.zeros(3)
        else:
            direction=previous['R']@tail_out
            target=previous['tail_xyz']+direction*length
            reference=rotation(direction,torsion)@(previous['R']@source_frame[:,1])
            R=frame(-direction,reference)@source_frame.T;shift=target-R@m.pos(h)
        removed=set((lh if k else [])+(lt if k<n-1 else []));ids={}
        for a in m.atoms:
            if a.id in removed:continue
            i=out.next_id;out.next_id+=1;ids[a.id]=i
            out.atoms.append(Atom(i,a.element,(R@m.pos(a.id)+shift).tolist(),a.charge,a.frozen,a.label,a.radicals))
            mapping.append({'id':i,'unit':k+1,'source_id':a.id,'role':'repeat'})
        for b in m.bonds:
            if b.a in ids and b.b in ids:out.bonds.append(Bond(ids[b.a],ids[b.b],b.order))
        if previous:
            out.bonds.append(Bond(previous['tail'],ids[h],order));links.append([previous['tail'],ids[h]])
            # The user angle denotes an actual four-atom dihedral, rather than
            # an arbitrary roll of the local frames. Align it before placing
            # the next unit, so the complete downstream chain follows it.
            a,b=previous['tail'],ids[h];left=[i for i in out.neighbours(a) if i!=b and out.atom(i).element!='H'];right=[i for i in out.neighbours(b) if i!=a and out.atom(i).element!='H']
            if left and right and order!=3:
                quad=[left[0],a,b,right[0]];axis=out.pos(b)-out.pos(a)
                if min(np.linalg.norm(np.cross(out.pos(left[0])-out.pos(a),axis)),np.linalg.norm(np.cross(out.pos(right[0])-out.pos(b),axis)))>1e-7:
                    delta=torsion-out.measure(quad);q=rotation(axis,delta);out.rotate(ids.values(),out.pos(a),axis,delta);R=q@R;shift=out.pos(b)-R@m.pos(h)
        previous={'tail':ids[t],'tail_xyz':R@m.pos(t)+shift,'R':R}
    # Ends normally retain the original terminal groups. Optional H caps replace
    # the entire designated leaving group, without changing the repeat graph.
    for side,anchor,group,root,k in [('head',h,lh,rh,1),('tail',t,lt,rt,n)]:
        cap=rule.get(side+'_cap','source')
        if cap not in ('source','H'):raise ValueError('Поддерживаются исходная концевая группа или H. Открытые радикальные концы задайте явно в редакторе.')
        if cap=='source':continue
        if order!=1:raise ValueError('При кратной межзвенной связи сохраняйте исходную концевую группу; один H не заполняет несколько валентностей.')
        selected={q['source_id']:q['id'] for q in mapping if q['unit']==k};a=selected[anchor];direction=outward(out,a,[selected[i] for i in root]);remove=[selected[i] for i in group]
        out.delete(remove);mapping=[q for q in mapping if q['id'] not in remove]
        if cap=='H':
            i=out.add_atom('H',out.pos(a)+direction*1.09);out.bonds.append(Bond(a,i,1));mapping.append({'id':i,'unit':k,'source_id':None,'role':side+'-cap'})
    out.charge=sum(a.charge for a in out.atoms);radicals=sum(a.radicals for a in out.atoms)
    out.multiplicity=1 if not radicals else radicals+1
    if n>1 and m.multiplicity!=1:raise ValueError('Спиновое сопряжение радикальных звеньев требует явного задания; автоматическая сборка не назначает мультиплетность цепи.')
    out.provenance='FGLab linear homopolymer; repeat '+identity(document)+'; rule '+identity(rule)
    out.validate();rd=to_rdkit(out)
    if any(a.GetNumImplicitHs() for a in rd.GetAtoms()) and rule.get('head_cap','source')!='none' and rule.get('tail_cap','source')!='none':raise ValueError('После соединения остались незаполненные валентности. Проверьте уходящие группы и концы.')
    from scipy.spatial import cKDTree
    pairs=cKDTree(out.xyz).query_pairs(.65);bonded={tuple(sorted((b.a,b.b))) for b in out.bonds};unit_of={r['id']:r['unit'] for r in mapping}
    clashes=[(out.ids[i],out.ids[j]) for i,j in pairs if unit_of[out.ids[i]]!=unit_of[out.ids[j]] and tuple(sorted((out.ids[i],out.ids[j]))) not in bonded]
    meta={'format':'FGLab-polymer-geometry','schema':1,'n':n,'repeat':document,'rule':copy.deepcopy(rule),'repeat_hash':identity(document),'rule_hash':identity(rule),'atom_map':mapping,'links':links,'branch':rule.get('branch','controlled'),'state':'generated','clashes':clashes,'torsions_deg':[torsion]*(n-1),'warnings':['Обнаружены близкие не связанные атомы: '+str(len(clashes))+'. Измените торсионы или выполните явную MM-подготовку.'] if clashes else []}
    return out,meta


def twist(m,meta,index,degrees):
    """Rotate the complete downstream bridge component, preserving each unit."""
    index=int(index);angle=float(degrees)
    if not 0<=index<len(meta['links']) or not np.isfinite(angle):raise ValueError('Выберите межзвенную связь и конечный угол.')
    a,b=meta['links'][index];side=m.side(a,b)
    if m.bond(a,b).order==3:raise ValueError('Для линейной тройной связи межзвенный торсион не определён.')
    if a in side:raise ValueError('Связь находится в цикле; поворот целого хвоста невозможен.')
    out=m.copy();previous=meta['torsions_deg'][index];out.rotate(side,out.pos(a),out.pos(b)-out.pos(a),angle-previous)
    info=copy.deepcopy(meta);info['torsions_deg'][index]=angle;info['state']='manual';return out,info


def as_calculation(m,source=''):
    from .docking import Molecule as CalculationMolecule
    from .molecule_graph import from_editor
    return CalculationMolecule(m.elements,m.xyz,m.name,str(source),graph=from_editor(m))
