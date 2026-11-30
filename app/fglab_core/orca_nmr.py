"""Dedicated streaming ORCA shielding, J and native spin-Hamiltonian line parsers."""
from pathlib import Path
import math,re
from .orca_output import N,num
from .models import InputError

def shieldings(path,elements,nuclei='HC'):
    rows={};summary=False;current=None
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            if 'CHEMICAL SHIELDING SUMMARY' in line.upper():summary=True;continue
            if summary:
                m=re.match(r'^\s*(\d+)\s+([A-Z][a-z]?)\s+('+N+r')(?:\s+('+N+r'))?',line)
                if m:
                    i=int(m[1]);e=m[2]
                    if i>=len(elements) or elements[i]!=e:raise InputError('Порядок атомов в ЯМР ORCA не совпадает с геометрией.')
                    if e in nuclei:rows[i]={'atom_index':i,'element':e,'isotope':1 if e=='H' else 13,'shielding_ppm':num(m[3])}
                elif rows and line.strip() and not set(line.strip())<=set('-= ') and not any(w in line for w in ('Nucleus','Isotropic','Anisotropy','ppm')):summary=False
            m=re.match(r'^\s*Nucleus\s+(\d+)\s*([A-Z][a-z]?)\s*:',line)
            if m:current=int(m[1])
            m=re.search(r'Isotropic shielding\s*[:=]\s*('+N+r')',line,re.I)
            if m and current is not None and current<len(elements) and elements[current] in nuclei:
                e=elements[current];rows[current]={'atom_index':current,'element':e,'isotope':1 if e=='H' else 13,'shielding_ppm':num(m[1])}
    structured=shieldings_json(Path(path).with_name('job.property.json'),elements,nuclei)
    if structured:rows={r['atom_index']:r for r in structured}
    expected={i for i,e in enumerate(elements) if e in nuclei}
    if set(rows)!=expected or any(not math.isfinite(r['shielding_ppm']) for r in rows.values()):raise InputError('Неполный набор экранирований ORCA: '+str(path))
    return [rows[i] for i in sorted(rows)]

def couplings(path,elements):
    rows={};pair=None;matrix=False;columns=[]
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            m=re.search(r'(?:NUCLEUS|Nucleus)\s+(\d+)\s*([A-Z][a-z]?).*?(?:NUCLEUS|Nucleus)\s+(\d+)\s*([A-Z][a-z]?)',line)
            if m:
                a,b=int(m[1]),int(m[3]);pair=tuple(sorted((a,b))) if a!=b else None
            if pair and re.search(r'(?:Total|TOTAL).*?(?:isotropic|ISOTROPIC).*?[:=]',line):
                match=re.search(r'[:=]\s*('+N+')',line)
                if match:rows[pair]=num(match[1])
            if 'SUMMARY OF ISOTROPIC COUPLING CONSTANTS' in line.upper():matrix=True;continue
            if matrix:
                parts=line.split()
                # ORCA prints paginated matrix blocks with atom labels 0C / 1H.
                labels=[re.fullmatch(r'(\d+)([A-Z][a-z]?)',p) for p in parts]
                if parts and all(labels):columns=[int(m[1]) for m in labels];continue
                match=re.match(r'^\s*(\d+)([A-Z][a-z]?)\s+(.*)',line)
                if match and columns:
                    i=int(match[1]);values=match[3].split()
                    if len(values)>=len(columns):
                        for j,token in zip(columns,values):
                            try:v=num(token)
                            except ValueError:continue
                            if i!=j:rows[tuple(sorted((i,j)))]=v
                elif rows and 'SPECTRUM' in line:matrix=False
    structured=couplings_json(Path(path).with_name('job.property.json'),elements)
    if structured is not None:rows=structured
    result=[]
    for (i,j),value in sorted(rows.items()):
        if not (0<=i<len(elements) and 0<=j<len(elements)) or not math.isfinite(value):raise InputError('Некорректные индексы / величины J ORCA.')
        result.append({'atom_i':i,'atom_j':j,'element_i':elements[i],'element_j':elements[j],'j_hz':value})
    return result

def lines(path,elements,references=None):
    rows=[];element=None;native_reference=None
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            m=re.search(r'NMR Peaks for atom type\s+(\d+)',line,re.I)
            if m:
                element={1:'H',6:'C'}.get(int(m[1]));ref=re.search(r'ref value\s+('+N+r')\s+ppm',line,re.I);native_reference=num(ref[1]) if ref else None
                continue
            m=re.match(r'^\s*(\d+)\s+('+N+r')\s+('+N+r')\s*$',line)
            if m and element:
                i=int(m[1]);shift,intensity=num(m[2]),num(m[3])
                if i>=len(elements) or elements[i]!=element or not all(math.isfinite(v) for v in (shift,intensity)) or intensity<0:raise InputError('Некорректные линии orca_nmrspectrum.')
                correction=0.
                if references is not None and element in references:
                    if native_reference is None:raise InputError('В nmr-spectrum нет явного референса для '+element)
                    correction=float(references[element])-native_reference
                rows.append({'atom_index':i,'element':element,'shift_ppm':shift+correction,'intensity':intensity,'native_shift_ppm':shift,'native_reference_ppm':native_reference,'reference_correction_ppm':correction})
    return rows

def property_items(path,name):
    if not path.is_file():return
    import ijson
    with path.open('rb') as stream:
        yield from ijson.items(stream,'Geometries.item.'+name+'.item',use_float=True)

def shieldings_json(path,elements,nuclei):
    import gemmi
    rows=[]
    for item in property_items(path,'Chemical_Shift'):
        if item.get('Method')!='SCF':continue
        current=[]
        for i,z,value in zip(item.get('NUC',[]),item.get('Elems',[]),item.get('siso',[])):
            i=int(i)
            if not 0<=i<len(elements) or gemmi.Element(elements[i]).atomic_number!=z:raise InputError('Индексы ядер Chemical_Shift JSON не совпадают с геометрией.')
            e=elements[i]
            if e in nuclei:current.append({'atom_index':i,'element':e,'isotope':1 if e=='H' else 13,'shielding_ppm':float(value)})
        if current:rows=current
    return rows

def couplings_json(path,elements):
    import gemmi
    rows=None
    for item in property_items(path,'Spin_Spin_Coupling'):
        if item.get('Method')!='SCF':continue
        current={};pairs=item.get('pairsInfo',[]);values=item.get('pairsTotalSSCIso',[])
        if len(pairs)!=len(values):raise InputError('Неполные J-пары ORCA JSON.')
        for pair,value in zip(pairs,values):
            i,zi,j,zj=map(int,pair)
            if not 0<=i<len(elements) or not 0<=j<len(elements) or gemmi.Element(elements[i]).atomic_number!=zi or gemmi.Element(elements[j]).atomic_number!=zj:raise InputError('Индексы ядер Spin_Spin_Coupling JSON не совпадают с геометрией.')
            current[tuple(sorted((i,j)))]=float(value[0] if isinstance(value,list) else value)
        rows=current
    return rows


def display_lines(data,folder):
    """Re-reference saved native lines; no empirical alignment to table peaks."""
    reference=(data.get('reference') or {}).get('shieldings_ppm',{});result=[]
    for sim in data.get('simulations',[]):
        file=(Path(folder)/sim['folder']/'nmrspectrum.out').resolve()
        if not file.is_relative_to(Path(folder).resolve()) or not file.is_file():return list(data['lines'])
        element=sim['element'];parsed=[r for r in lines(file,data['elements'],reference) if r['element']==element]
        for row in parsed:row['atom_indices']=next((g for g in data.get('equivalent_groups',[]) if row['atom_index'] in g),[row['atom_index']])
        result+=parsed
    return result or list(data['lines'])
