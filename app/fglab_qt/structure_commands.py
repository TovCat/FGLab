"""Toolkit-independent editing commands over the existing Structure model."""
import numpy as np
from structure_editor import editing, groups
from structure_editor.model import Structure

BONDS={'single':(1.,'plain'),'double':(2.,'plain'),'triple':(3.,'plain'),'wedge':(1.,'up'),'hash':(1.,'down')}

def apply(s, tool, start, end, point, start_point=None, edge=None, symbol='C', group='CF3', flip=False):
    """One gesture, one caller-owned history transaction. Return selected IDs."""
    if tool in BONDS:
        order,style=BONDS[tool]
        if edge is not None and start is None and end is None:
            s.set_bond(*edge,order,style);return []
        if start is None:start=s.add_atom(symbol,start_point if start_point is not None else point)
        if end is not None and end!=start:s.set_bond(start,end,order,style)
        else:s.extend(start,symbol,order,style,target=point if start_point is not None else None)
    elif tool=='atom':
        if start is None:s.add_atom(symbol,point)
        else:editing.replace_elements(s,[start],symbol)
    elif tool=='group':groups.insert(s,group,point,anchor=start)
    elif tool in ('erase','delete'):
        if start is not None:s.delete([start])
        elif edge:s.bonds=[b for b in s.bonds if {b.a,b.b}!=set(edge)]
    elif tool in ('plus','minus','radical') and start is not None:
        atom=s.atom(start)
        if tool=='radical':atom.radicals=(atom.radicals+1)%3
        else:atom.charge+=1 if tool=='plus' else -1
    elif tool in ('benzene','cyclopentadiene') or tool.startswith('ring'):
        size=6 if tool=='benzene' else 5 if tool=='cyclopentadiene' else int(tool[4:])
        s.ring(size,point,anchor=start,edge=edge,aromatic=tool=='benzene',diene=tool=='cyclopentadiene')
    else:raise ValueError('Для инструмента нужен атом или другой способ взаимодействия.')
    return []


def clipboard_text(s, selection):
    import json
    if not selection:raise ValueError('Сначала выделите фрагмент.')
    return 'FGLab-2D-Clipboard\n'+json.dumps(s.subset(selection).data(),ensure_ascii=False,allow_nan=False)


def molblock(text):
    from rdkit import Chem,rdBase
    # A clipboard SD record may contain a data section; only its first
    # structure block is used, with its native bond orders and stereochemistry.
    import re
    match=re.search(r'^M  END\s*$',text,re.MULTILINE)
    if not match or not ('V2000' in text or 'V3000' in text):return None
    with rdBase.BlockLogs():
        try:return Chem.MolFromMolBlock(text[:match.end()].rstrip()+'\n',sanitize=True,removeHs=False)
        except (ValueError,RuntimeError):return None


def paste(s, text, center, count):
    import json
    from structure_editor.chemistry import from_smiles
    if len(text)>5_000_000:raise ValueError('Фрагмент буфера превышает 5 МБ.')
    if text.startswith('FGLab-2D-Clipboard\n'):
        fragment=Structure.from_data(json.loads(text.partition('\n')[2]))
    elif text.startswith('FGLab-3D-Clipboard\n'):
        from geometry_editor.model import Molecule
        from geometry_editor.chemistry import to_rdkit
        from structure_editor.chemistry import from_rdkit
        model=Molecule.from_data(json.loads(text.partition('\n')[2]))
        fragment=from_rdkit(to_rdkit(model,check_charge=False),model.name)
    else:
        model=molblock(text)
        if model is not None:
            from structure_editor.chemistry import from_rdkit
            fragment=from_rdkit(model,'Из буфера обмена')
        else:fragment=from_smiles(text.strip())
    if not fragment.visible_ids:raise ValueError('Буфер содержит пустую структуру.')
    xy=np.array([fragment.pos(i) for i in fragment.visible_ids]);offset=np.asarray(center)+[.55*count,-.55*count]-(xy.min(0)+xy.max(0))/2
    mapping=s.append(fragment,offset)
    return [mapping[i] for i in fragment.visible_ids]


from functools import lru_cache

@lru_cache(maxsize=16)
def _classification(text):
    if not text or len(text)>5_000_000:return None
    if text.startswith(('FGLab-2D-Clipboard\n','FGLab-3D-Clipboard\n')):
        import json
        try:
            kind,_,raw=text.partition('\n')
            if kind=='FGLab-2D-Clipboard':m=Structure.from_data(json.loads(raw))
            else:
                from geometry_editor.model import Molecule
                m=Molecule.from_data(json.loads(raw))
            return '2d' if kind=='FGLab-2D-Clipboard' and m.atoms else '3d' if m.atoms else None
        except (ValueError,TypeError,KeyError,AttributeError):return None
    if '\n' in text:
        molecule=molblock(text)
        return 'mol' if molecule is not None and molecule.GetNumAtoms() else None
    if len(text)>10000 or any(c.isspace() for c in text):return None
    from rdkit import Chem, rdBase
    with rdBase.BlockLogs():
        try:
            mol=Chem.MolFromSmiles(text)
            return 'smiles' if mol is not None and mol.GetNumAtoms() else None
        except (ValueError,RuntimeError):return None

def clipboard_kind(text):
    if not (('V2000' in text or 'V3000' in text) and '\n' in text):text=text.strip()
    # Do not keep multi-megabyte structures alive as cache keys.
    return _classification.__wrapped__(text) if len(text)>4096 else _classification(text)
