"""Non-destructive chemical and diagram warnings, keyed by visible atom ID."""
import itertools
import numpy as np
from .model import BOND_LENGTH

def diagnose(s):
    if not s.atoms:return {}
    issues={}
    def add(ids,message):
        for i in ids:
            a=s.atom(i);key=a.parent or a.id
            if message not in issues.setdefault(key,[]):issues[key].append(message)
    # RDKit handles charge-dependent/hypervalent chemistry; do not mistake
    # implicit hydrogens for missing neighbours in a skeletal drawing.
    try:
        from rdkit import Chem,rdBase
        from .chemistry import raw_molecule
        with rdBase.BlockLogs():
            mol=raw_molecule(s)
            for problem in Chem.DetectChemistryProblems(mol):
                ids=[s.ids[problem.GetAtomIdx()]] if hasattr(problem,'GetAtomIdx') else [s.ids[i] for i in problem.GetAtomIndices()] if hasattr(problem,'GetAtomIndices') else s.ids
                add(ids,'Несогласованная валентность, заряд или ароматичность')
    except (ValueError,RuntimeError):pass
    from .groups import resolve
    for a in s.atoms:
        if a.label:
            try:resolve(a.label)
            except ValueError:add([a.id],'Неизвестная метка: '+a.label)
        n=len(s.neighbours(a.id));valence=sum(b.order for b in s.bonds if a.id in (b.a,b.b))+a.hydrogens
        if n>12:add([a.id],'Более 12 связей у атома')
        if a.element=='C' and (n>4 or valence+a.radicals>4):add([a.id],'Углерод: превышена валентность с учётом радикальных электронов')
        if a.radicals and a.element in ('N','O','F','Cl','Br','I'):
            maximum={'N':4 if a.charge>0 else 3,'O':3 if a.charge>0 else 1 if a.charge<0 else 2,'F':1,'Cl':1,'Br':1,'I':1}[a.element]
            if valence+a.radicals>maximum:add([a.id],'Радикальная метка не согласуется с нарисованными связями и H')
    ids=s.visible_ids;positions={i:s.pos(i) for i in ids}
    xy=np.array([positions[i] for i in ids]).reshape(-1,2)
    rows,cols=np.where(np.triu(np.sum((xy[:,None]-xy[None])**2,axis=-1)<(.35*BOND_LENGTH)**2,1))
    for row,col in zip(rows,cols):add([ids[row],ids[col]],'Атомы расположены слишком близко')
    bonds=[b for b in s.bonds if b.a in positions and b.b in positions]
    for b in bonds:
        a,z=positions[b.a],positions[b.b];d=z-a;length=np.linalg.norm(d)
        if length<.45*BOND_LENGTH or length>2.2*BOND_LENGTH:add([b.a,b.b],'Необычная длина связи в рисунке')
        if length<1e-8:continue
        t=(xy-a)@d/(length*length);close=np.linalg.norm(xy-(a+t[:,None]*d),axis=1)<.12*BOND_LENGTH
        for k in np.flatnonzero(close & (t>.08) & (t<.92)):
            if ids[k] not in (b.a,b.b):add([ids[k],b.a,b.b],'Связь проходит через другой атом')
    for i in ids:
        near=[j for j in s.neighbours(i) if j in positions]
        for a,b in itertools.combinations(near,2):
            u,v=positions[a]-positions[i],positions[b]-positions[i];norm=np.linalg.norm(u)*np.linalg.norm(v)
            if norm>1e-8 and u@v/norm>.999:add([i,a,b],'Связи совпадают по направлению')
    return issues
