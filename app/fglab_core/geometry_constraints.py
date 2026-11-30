"""Typed constraints shared by molecular ORCA jobs and polymer preparation."""
import json,math


def parse(value,natoms):
    rows=json.loads(value) if isinstance(value,str) else value
    if not isinstance(rows,list):raise ValueError('Ограничения геометрии должны быть списком.')
    result=[]
    for row in rows:
        kind=row.get('type');ids=row.get('atoms',[])
        if kind not in ('C','B','A','D') or len(ids)!={'C':1,'B':2,'A':3,'D':4}[kind] or any(isinstance(i,bool) or not isinstance(i,int) or not 0<=i<natoms for i in ids) or len(set(ids))!=len(ids):raise ValueError('Некорректное ограничение геометрии ORCA.')
        number=None if kind=='C' else float(row['value'])
        if number is not None and not math.isfinite(number):raise ValueError('Неконечная координата ограничения.')
        result.append({'type':kind,'atoms':ids,'value':number})
    return result


def lines(rows):
    return [' { '+row['type']+' '+' '.join(map(str,row['atoms']))+('' if row['type']=='C' else f' {row["value"]:.10f}')+' C }' for row in rows]


def polymer(m,meta):
    rows=[{'type':'C','atoms':[i]} for i,a in enumerate(m.atoms) if a.frozen]
    if meta.get('branch','controlled')=='controlled':
        for a,b in meta['links']:
            if m.bond(a,b).order==3:continue
            left=[i for i in m.neighbours(a) if i!=b and m.atom(i).element!='H'];right=[i for i in m.neighbours(b) if i!=a and m.atom(i).element!='H']
            if not left or not right:raise ValueError('Недостаточно соседей для фиксации межзвенного торсиона.')
            ids=[left[0],a,b,right[0]];rows.append({'type':'D','atoms':[m.ids.index(i) for i in ids],'value':m.measure(ids)})
    return rows
