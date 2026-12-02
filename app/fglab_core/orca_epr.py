"""Native ORCA 6.1 magnetic input and strict, unit-bearing text extraction."""
from pathlib import Path
import re
import numpy as np
from .models import InputError
from .orca_output import N,num
from .epr_isotopes import NOMINAL,isotope
from .spectroscopy_parameters import numbers,object_json
GE=2.00231930436256

def nuclei(s,elements):
    if isinstance(s,dict):
        from types import SimpleNamespace
        s=SimpleNamespace(**s)
    defaults=object_json(s.epr_isotopes,'Изотопы элементов');overrides=object_json(s.epr_atom_isotopes,'Изотопы атомов')
    for e,m in defaults.items():isotope(e,int(m))
    for key,m in overrides.items():
        ids=numbers(key,'Номер атома изотопа',1,len(elements))
        if len(ids)!=1:raise InputError('В atom isotopes каждый ключ — один номер атома от 1.')
        isotope(elements[ids[0]-1],int(m))
    if s.epr_nuclei_mode=='all':ids=[i for i,e in enumerate(elements) if e in NOMINAL]
    elif s.epr_nuclei_mode=='elements':ids=[i for i,e in enumerate(elements) if e in s.epr_elements.replace(',',' ').split()]
    elif s.epr_nuclei_mode=='atoms':ids=[v-1 for v in numbers(s.epr_atoms,'Ядра HFC',1,len(elements))]
    else:raise InputError('Выберите все магнитные ядра, элементы или атомы.')
    out=[]
    for i in ids:
        e=elements[i];mass=int(overrides.get(str(i+1),defaults.get(e,NOMINAL.get(e,0))))
        info=isotope(e,mass)
        if info['spin']>0:out.append({'atom_index':i,'element':e,'isotope':mass,**info})
    if not out:raise InputError('В выбранном наборе нет поддерживаемых магнитных изотопов.')
    return out

def lines(s,elements,options):
    if isinstance(s,dict):
        from types import SimpleNamespace
        s=SimpleNamespace(**s)
    from .orca_defaults import omitted
    yes=lambda b:str(bool(b)).lower()
    out=['%eprnmr',' GTensor '+yes(options.get('g',False)),' gtensor_1el2el '+yes(s.epr_print_contributions),' do_giao_soc2el '+yes(s.epr_soc2el)]
    if not omitted(s,'epr_origin'):out.append(f' Ori {s.epr_origin}')
    if not omitted(s,'epr_printlevel'):out.append(f' PrintLevel {s.epr_printlevel}')
    if options.get('hfc'):
        groups={}
        for r in nuclei(s,elements):groups.setdefault((r['element'],r['isotope']),[]).append(r['atom_index']+1)
        flags=[name for key,name in [('epr_aiso','aiso'),('epr_adip','adip'),('epr_aorb','aorb')] if getattr(s,key)]
        for (element,mass),ids in groups.items():out.append(' Nuclei = '+','.join(map(str,ids))+' { '+', '.join(flags+[f'ist={mass}'])+' }')
    if options.get('zfs'):out.extend([f' DTensor {s.epr_dtensor}',f' DSS {s.epr_dss}',f' DSOC {s.epr_dsoc}'])
    if s.cp_custom:
        for key,native in [('cp_solver','Solver'),('cp_tolerance','Tol'),('cp_maxiter','MaxIter'),('cp_maxdiis','MaxDIIS'),('cp_shift','LevelShift')]:
            if not omitted(s,key):out.append(f' {native} {getattr(s,key)}')
    return out+['end']

def _matrix(lines,start):
    rows=[]
    for line in lines[start:start+12]:
        parts=line.strip().split()
        # Native tensor rows may carry X/Y/Z labels, but never a numeric index.
        if parts and parts[0].upper() in ('X','Y','Z'):parts=parts[1:]
        if len(parts)==3 and all(re.fullmatch(N,p) for p in parts):rows.append([num(p) for p in parts])
        elif rows:break
        if len(rows)==3:return np.asarray(rows)
    return None

def tensor(matrix,unit,principal=None,axes=None):
    a=np.asarray(matrix,float)
    if a.shape!=(3,3) or not np.isfinite(a).all():raise InputError('Неполный или нечисловой магнитный тензор ORCA.')
    # g principal values follow sqrt(g^T g); iso always Tr(g)/3.
    val,vec=np.linalg.eigh(a.T@a) if unit=='dimensionless' else np.linalg.eigh((a+a.T)/2)
    derived=np.sqrt(np.maximum(val,0)) if unit=='dimensionless' else val
    if principal is None:principal=derived
    if axes is None:
        # Align derived axes to native principal-value ordering; no identity
        # axes are invented when the native orientation table is absent.
        import itertools
        permutation=min(itertools.permutations(range(3)),key=lambda order:sum(abs(float(principal[i])-derived[k]) for i,k in enumerate(order)))
        axes=vec[:,permutation]
    axes=np.asarray(axes,float);principal=np.asarray(principal,float).reshape(3)
    if axes.shape!=(3,3) or not np.isfinite(axes).all() or not np.isfinite(principal).all() or not np.allclose(axes.T@axes,np.eye(3),atol=5e-4):raise InputError('Некорректные главные значения / оси магнитного тензора.')
    return {'matrix':a.tolist(),'unit':unit,'isotropic':float(np.trace(a)/3),'principal_values':principal.tolist(),'principal_axes':axes.tolist()}

def parse(path,elements,*,want_g=False,expected=(),want_zfs=False):
    # Keep property blocks only; long SCF/response iteration logs stream past.
    relevant=[];remaining=0
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            if re.search(r'The g-matrix|Nucleus\s+\d+|D[- ]tensor|ZERO.FIELD.SPLITTING',line,re.I):remaining=200
            if remaining:relevant.append(line);remaining-=1
    text=''.join(relevant);ls=text.splitlines();out={'source':'native ORCA eprnmr text','hfc':[]}
    if want_g:
        hits=[i for i,line in enumerate(ls) if re.search(r'The g-matrix\s*:',line,re.I)]
        a=_matrix(ls,hits[-1]+1) if hits else None
        if a is None:raise InputError('ORCA не записала полный g-тензор; см. '+str(path))
        principal=None;axes=None
        for i,line in enumerate(ls[(hits[-1] if hits else 0):],hits[-1] if hits else 0):
            m=re.search(r'g\(tot\)\s+('+N+r')\s+('+N+r')\s+('+N+r')',line,re.I)
            if m:principal=[num(v) for v in m.groups()]
            if 'Orientation:' in line and principal is not None:
                axes=_matrix(ls,i+1);break
        record=tensor(a,'dimensionless',principal,axes);record['delta_g_iso']=record['isotropic']-GE;out['g']=record
    headers=list(re.finditer(r'Nucleus\s+(\d+)\s*([A-Z][a-z]?)\s*:.*?(?:ISTP\s*=\s*(\d+)).*?I\s*=\s*('+N+r')',text))
    for j,h in enumerate(headers):
        i=int(h[1]);e=h[2];mass=int(h[3]);block=text[h.end():headers[j+1].start() if j+1<len(headers) else len(text)]
        if i>=len(elements) or elements[i]!=e:raise InputError('Нумерация / элементы HFC не совпадают с исходной геометрией.')
        bl=block.splitlines();at=next((k for k,l in enumerate(bl) if re.search(r'Raw HFC matrix.*MHz',l,re.I)),None)
        if at is None:continue
        a=_matrix(bl,at+1)
        if a is None:raise InputError('Неполная HFC-матрица для атома '+str(i+1))
        t=tensor(a,'MHz');t.update(atom_index=i,element=e,isotope=mass,spin=num(h[4]),components={})
        for line in bl:
            m=re.search(r'(A\((?:FC|SD|ORB\+DIA|ORB|DIA|Tot)\))\s+('+N+r')\s+('+N+r')\s+('+N+r')',line,re.I)
            if m:t['components'][m[1]]=[num(v) for v in m.groups()[1:]]
            m=re.search(r'A\(iso\)\s*=\s*('+N+')',line,re.I)
            if m:t['isotropic']=num(m[1]);t['isotropic_source']='native A(iso)'
        if 'A(Tot)' in t['components']:t['principal_values']=t['components']['A(Tot)']
        for k,line in enumerate(bl):
            if 'Orientation:' in line:
                axes=_matrix(bl,k+1)
                if axes is not None:t['principal_axes']=axes.tolist()
                break
        if not np.isfinite(t['isotropic']):raise InputError('Нечисловой Aiso ORCA.')
        out['hfc'].append(t)
    found={(r['atom_index'],r['isotope']) for r in out['hfc']}
    missing={(r['atom_index'],r['isotope']) for r in expected}-found
    if missing:raise InputError('ORCA не записала запрошенные HFC атомов '+', '.join(str(i+1) for i,m in sorted(missing))+'. Нативный вывод сохранён: '+str(path))
    if want_zfs:
        # Require the final tensor, never sum unlabelled SO/SS submatrices.
        candidates=[]
        for i,line in enumerate(ls):
            if re.search(r'(?:total|final|raw).*D[- ]tensor|D[- ]tensor.*(?:total|final)|^\s*The D[- ]tensor\s*:',line,re.I):
                a=_matrix(ls,i+1)
                if a is not None:candidates.append((a,line))
        units=re.search(r'(?:D[- ]tensor|ZERO.FIELD.SPLITTING)[\s\S]{0,350}?(cm\*\*-1|cm\^-1|cm-1|MHz)',text,re.I)
        d=re.search(r'^\s*D\s*(?:=|:)\s*('+N+r')\s*(cm\*\*-1|cm\^-1|cm-1|MHz)',text,re.M|re.I)
        e=re.search(r'^\s*E\s*(?:=|:)\s*('+N+r')\s*(cm\*\*-1|cm\^-1|cm-1|MHz)',text,re.M|re.I)
        if not candidates or not (units or d):raise InputError('Нативный ZFS-тензор/единицы не распознаны; исходный вывод сохранён, нули не подставляются.')
        unit=(units[1] if units else d[2]);t=tensor(candidates[-1][0],unit)
        if d:t['D']=num(d[1]);t['D_unit']=d[2]
        if e:t['E']=num(e[1]);t['E_unit']=e[2]
        out['zfs']=t
    return out

parse_text=parse

def parse(path,elements,*,want_g=False,expected=(),want_zfs=False):
    """Prefer verified ORCA 6.1.1 SCF JSON A/G schema, enrich from text."""
    from .orca_nmr import property_items
    import gemmi
    file=Path(path).with_name('job.property.json');structured={};hfc=[]
    for item in property_items(file,'G_Tensor'):
        if item.get('Method')!='SCF':continue
        if 'g_matrix' not in item:continue
        r=tensor(item['g_matrix'],'dimensionless',np.asarray(item['g_Tot']).reshape(3) if 'g_Tot' in item else None,item.get('orientation'))
        r['delta_g_iso']=r['isotropic']-GE;r['native_iso']=item.get('g_iso');r['source']='ORCA 6.1.1 G_Tensor JSON';r['components']={k:item[k] for k in ('g_DSO','g_PSO','g_RMC','g_elec','Delta_g') if k in item};structured['g']=r
    for item in property_items(file,'A_Tensor'):
        if item.get('Method')!='SCF':continue
        count=len(item.get('NUC',[]))
        if any(len(item.get(k,[]))!=count for k in ('Elem','Isotope','I','ARaw','AEigenvalues','orientation','AIso')):raise InputError('Неполные HFC-массивы ORCA JSON.')
        current=[]
        for j,index in enumerate(item['NUC']):
            i=int(index)
            if i<0 or i>=len(elements) or gemmi.Element(elements[i]).atomic_number!=int(item['Elem'][j]):raise InputError('Индексы / элементы HFC JSON не соответствуют молекуле.')
            mass=float(item['Isotope'][j]);I=float(item['I'][j]);iso=float(item['AIso'][j])
            if not all(np.isfinite(v) for v in (mass,I,iso)) or mass!=round(mass):raise InputError('Некорректный изотоп / spin / Aiso ORCA JSON.')
            r=tensor(item['ARaw'][j],'MHz',np.asarray(item['AEigenvalues'][j]).reshape(3),item['orientation'][j]);r.update(atom_index=i,element=elements[i],isotope=int(mass),spin=I,isotropic=iso,isotropic_source='native ORCA 6.1.1 A_Tensor JSON',components={})
            current.append(r)
        if current:hfc=current
    expected_left=[r for r in expected if (r['atom_index'],r['isotope']) not in {(v['atom_index'],v['isotope']) for v in hfc}]
    out=parse_text(path,elements,want_g=want_g and 'g' not in structured,expected=expected_left,want_zfs=want_zfs)
    for row in hfc:
        text=next((r for r in out['hfc'] if (r['atom_index'],r['isotope'])==(row['atom_index'],row['isotope'])),None)
        if text:row['components']=text['components']
    if hfc:out['hfc']=hfc
    out.update(structured)
    return out

def separate_hfc(s):
    from .orca_input import identity
    values=dict(s) if isinstance(s,dict) else s.to_dict()
    return bool(values.get('epr_hfc') and values.get('epr_hfc_own') and identity(values)!=identity({**values,'functional':values['epr_hfc_functional'],'basis':values['epr_hfc_basis']}))
