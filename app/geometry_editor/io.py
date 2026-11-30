"""Lossless project files and explicit structure exchange."""
from pathlib import Path
import json
import os
import re
import tempfile
import numpy as np
from .model import Molecule

def atomic_text(path,text):
    path=Path(path); temp=None
    try:
        with tempfile.NamedTemporaryFile('w',encoding='utf8',dir=path.parent,prefix=path.name+'.',suffix='.tmp',delete=False,newline='\n') as f:
            temp=f.name; f.write(text); f.flush(); os.fsync(f.fileno())
        os.replace(temp,path)
    finally:
        if temp and Path(temp).exists(): Path(temp).unlink()

def save_project(m,path):
    m.validate(); atomic_text(path,json.dumps(m.data(),ensure_ascii=False,indent=2,allow_nan=False)+'\n')

def load_file(path):
    path=Path(path)
    if path.stat().st_size>30_000_000: raise ValueError('Файл слишком большой для прототипа (>30 МБ).')
    suffix=path.suffix.lower(); notes=[]
    if suffix=='.fgeom': return [Molecule.from_data(json.loads(path.read_text(encoding='utf-8-sig')))],notes
    if suffix=='.cif':
        from fglab_core.crystal import blocks_in_file,read_crystal
        results=[]
        for block in blocks_in_file(path):
            crystal=read_crystal(path,block); notes.extend(crystal.warnings)
            for i,s in enumerate(crystal.species):
                m=Molecule(); m.name=f'{path.stem} / {block} / {i+1}: {s.formula}'
                for e,xyz,label in zip(s.elements,s.xyz,s.labels): m.atom(m.add_atom(e,xyz)).label=label
                m.perceive_connectivity(); m.provenance=f'{path.name}; CIF block {block}, species {i+1}'
                results.append(m)
        notes.append('CIF: восстановлены целые молекулы кодом FGLab. Порядки связей предположительно одинарные; распознайте или задайте их. Периодическая ячейка в редактор не переносится.')
        if not results: raise ValueError('Нет молекул в CIF.')
        return results,notes
    text=path.read_text(encoding='utf-8-sig',errors='replace')
    if suffix=='.xyz':
        lines=text.splitlines(); i=0; results=[]
        while i<len(lines):
            if not lines[i].strip(): i+=1; continue
            try:
                n=int(lines[i]); title=lines[i+1]
                if not 1<=n<=2000 or i+n+2>len(lines): raise ValueError('Число атомов XYZ.')
                m=Molecule(); m.name=title.split(' | charge=',1)[0][:512] or path.stem
                for line in lines[i+2:i+2+n]:
                    cols=line.split()
                    if len(cols)<4: raise ValueError('Строка атома XYZ.')
                    m.add_atom(cols[0],[float(x.replace('D','E').replace('d','e')) for x in cols[1:4]])
                for key,attr in [('charge','charge'),('multiplicity','multiplicity')]:
                    matches=re.findall(r'\b'+key+r'=([+-]?\d+)',title)
                    if matches: setattr(m,attr,int(matches[-1]))
                m.perceive_connectivity(); m.provenance=path.name; results.append(m.validate()); i+=n+2
            except (IndexError,TypeError) as e: raise ValueError('Повреждённый XYZ.') from e
            if len(results)>200: raise ValueError('Слишком много кадров XYZ (>200).')
        if not results: raise ValueError('XYZ пуст.')
        notes.append('XYZ содержит координаты; связность оценена по расстояниям. Порядки связей и формальные заряды требуют проверки.')
        return results,notes
    from .chemistry import rdkit,from_rdkit
    Chem,_=rdkit()
    if suffix=='.sdf':
        import io
        mols=list(Chem.ForwardSDMolSupplier(io.BytesIO(text.encode('utf8')),removeHs=False,sanitize=True,strictParsing=True))
    elif suffix=='.mol': mols=[Chem.MolFromMolBlock(text,removeHs=False,sanitize=True,strictParsing=True)]
    elif suffix=='.mol2': mols=[Chem.MolFromMol2Block('@<TRIPOS>MOLECULE'+block,removeHs=False,sanitize=True) for block in text.split('@<TRIPOS>MOLECULE')[1:]]
    else: raise ValueError('Форматы: .fgeom, XYZ, CIF, MOL, SDF, MOL2.')
    results=[]
    if not mols:raise ValueError('В файле нет молекул.')
    for mol in mols:
        if mol is None: raise ValueError('RDKit не смог прочитать структуру. Проверьте файл.')
        name=mol.GetProp('_Name') if mol.HasProp('_Name') else path.stem
        if not mol.GetConformer().Is3D(): notes.append('Входные координаты помечены как 2D. Для расчётов нужна проверенная 3D-геометрия.')
        m=from_rdkit(mol,name); m.provenance=path.name; results.append(m)
    return results,notes

def export_xyz(m,path):
    if not m.atoms: raise ValueError('Молекула пуста.')
    m.validate(); title=m.name.replace('\n',' ').replace('\r',' ')
    text=f'{len(m.atoms)}\n{title} | charge={m.charge} multiplicity={m.multiplicity} units=angstrom\n'
    text+=''.join(f'{a.element:2s} {a.xyz[0]: .10f} {a.xyz[1]: .10f} {a.xyz[2]: .10f}\n' for a in m.atoms)
    atomic_text(path,text)

def export_mol(m,path):
    from .chemistry import rdkit,to_rdkit
    Chem,_=rdkit(); mol=to_rdkit(m); mol.SetProp('_Name',m.name)
    if m.multiplicity!=1: raise ValueError('Сохраните открытооболочечное состояние в .fgeom и XYZ: MOL/SDF-экспорт 0.1 рассчитан на синглеты.')
    text=Chem.MolToMolBlock(mol,forceV3000=len(m.atoms)>999)
    if Path(path).suffix.lower()=='.sdf': text+='\n>  <FGLAB_CHARGE>\n'+str(m.charge)+'\n\n>  <FGLAB_MULTIPLICITY>\n'+str(m.multiplicity)+'\n\n$$$$\n'
    atomic_text(path,text)
