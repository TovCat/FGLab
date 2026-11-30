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


def paste(s, text, center, count):
    import json
    from structure_editor.chemistry import from_smiles
    if len(text)>5_000_000:raise ValueError('Фрагмент буфера превышает 5 МБ.')
    fragment=Structure.from_data(json.loads(text.partition('\n')[2])) if text.startswith('FGLab-2D-Clipboard\n') else from_smiles(text.strip())
    if not fragment.visible_ids:raise ValueError('Буфер содержит пустую структуру.')
    xy=np.array([fragment.pos(i) for i in fragment.visible_ids]);offset=np.asarray(center)+[.55*count,-.55*count]-(xy.min(0)+xy.max(0))/2
    mapping=s.append(fragment,offset)
    return [mapping[i] for i in fragment.visible_ids]
