"""Molecular coordinate imports; explicit atoms only, angstrom throughout."""
from pathlib import Path
import re
import numpy as np
import gemmi
from .models import InputError

FORMATS='*.fgeom *.cif *.xyz *.mol2 *.mol *.sdf'

def _element(value):
    value=value.split('.')[0]
    try:e=gemmi.Element(value).name
    except (RuntimeError,ValueError):raise InputError('Неизвестный химический элемент: '+value)
    if gemmi.Element(e).atomic_number<1:raise InputError('Неизвестный химический элемент: '+value)
    return e

def load_molecules(filename):
    from .docking import Molecule
    path=Path(filename).resolve()
    if path.suffix.lower()=='.fgeom':
        from geometry_editor.io import load_file
        geometries,_=load_file(path)
        from .molecule_graph import from_editor
        results=[Molecule(m.elements,m.xyz,m.name,str(path)) for m in geometries]
        for result,m in zip(results,geometries):result.graph=from_editor(m)
        return results
    if path.suffix.lower()=='.cif':
        from .crystal import read_crystal
        c=read_crystal(path)
        return [Molecule(s.elements[:],s.xyz.copy(),f'{path.stem} · {i+1}: {s.formula}',str(path),c.warnings[:],c.disorder_info) for i,s in enumerate(c.species)]
    try:text=path.read_text(encoding='utf-8-sig')
    except UnicodeDecodeError:text=path.read_text(encoding='latin-1')
    records=[]
    try:
        suffix=path.suffix.lower()
        if suffix=='.xyz':
            lines=text.splitlines();i=0
            while i<len(lines):
                if not lines[i].strip():i+=1;continue
                n=int(lines[i].strip())
                if not 1<=n<=5000 or i+n+2>len(lines):raise ValueError('Число атомов XYZ')
                name=lines[i+1].strip() or path.stem
                rows=[line.split() for line in lines[i+2:i+n+2]]
                records.append((name,[_element(r[0]) for r in rows],[[float(v.replace('D','E').replace('d','e')) for v in r[1:4]] for r in rows]))
                i+=n+2
        elif suffix=='.mol2':
            chunks=text.split('@<TRIPOS>MOLECULE')[1:]
            for chunk in chunks:
                lines=chunk.strip().splitlines();name=lines[0].strip() or path.stem;n=int(lines[1].split()[0])
                if not 1<=n<=5000:raise ValueError('Число атомов MOL2')
                atom_section=chunk.split('@<TRIPOS>ATOM',1)[1].split('@<TRIPOS>',1)[0]
                rows=[line.split() for line in atom_section.splitlines() if line.strip() and not line.lstrip().startswith('#')]
                if len(rows)!=n or len({r[0] for r in rows})!=n:raise ValueError('Таблица атомов MOL2')
                records.append((name,[_element(r[5]) for r in rows],[[float(v) for v in r[2:5]] for r in rows]))
        elif suffix in ('.mol','.sdf'):
            for chunk in text.split('$$$$'):
                if not chunk.strip():continue
                lines=chunk.splitlines()
                while lines and not lines[0].strip() and len(lines)>4 and 'V2000' not in lines[3]:lines.pop(0)
                if len(lines)<4 or 'V3000' in lines[3]:raise InputError('MOL/SDF: поддерживается V2000; для V3000 экспортируйте XYZ или MOL2.')
                n=int(lines[3][:3]);rows=lines[4:4+n]
                if not 1<=n<=5000 or len(rows)!=n:raise ValueError('Таблица атомов MOL/SDF')
                records.append((lines[0].strip() or path.stem,[_element(r[31:34].strip()) for r in rows],[[float(r[a:a+10]) for a in (0,10,20)] for r in rows]))
        else:raise InputError('Выберите CIF, XYZ, MOL2, MOL или SDF.')
        if not records or len(records)>1000:raise ValueError('Нет молекул или слишком много геометрий')
        molecules=[]
        for i,(name,elements,xyz) in enumerate(records,1):
            if suffix=='.xyz' and len(records)==1:name=path.stem
            warnings=[]
            if 'H' not in elements:warnings.append('В файле нет явных H. Водороды не достраиваются автоматически; проверьте состав молекулы.')
            if suffix in ('.mol2','.mol','.sdf'):warnings.append('Заряд и мультиплетность задайте явно; частичные заряды и типы связей из файла не заменяют SCF.')
            molecules.append(Molecule(elements,np.asarray(xyz,float),name if len(records)==1 else f'{i}: {name}',str(path),warnings))
        if suffix in ('.sdf','.mol','.mol2'):
            from .molecule_graph import attach_imported
            attach_imported(molecules,path)
        return molecules
    except (ValueError,IndexError,KeyError,RuntimeError) as error:
        raise InputError(f'Некорректный {path.suffix.upper()}: {error}') from error
