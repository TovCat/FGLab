"""Bounded, explicit ORCA 6 output adapters (Hartree, angstrom, a.u.)."""
from pathlib import Path
import json,re
import numpy as np
from .models import InputError,BOHR,HARTREE_V
N=r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[EeDd][-+]?\d+)?'
def num(x):return float(x.replace('D','E').replace('d','e'))

class OrcaError(InputError):
    def __init__(self,message,kind='engine_error',output=None):
        super().__init__(message);self.kind=kind;self.output=str(output or '')

def failure(tail,code,path):
    tests=[('chelpg_file',r'cannot open file[\s\S]{0,500}\.pc_chelpg','Ошибка обмена файлами CHELPG в ORCA; используйте отдельную последовательную стадию CHELPG'),('maxcore',r'not enough memory|out of memory|increase.*maxcore|error.*memory','Недостаточно памяти ORCA (%MaxCore)'),('td_convergence',r'(?:RPA/?TD-DFT|TD-DFT|TDDFT|CIS).*?(?:did not converge|not converged)','TD-DFT/RPA (Davidson) не сошёлся; проверьте MaxDim и MaxIter TD-решателя, это не критерии геометрии'),('scf_convergence',r'SCF NOT CONVERGED|SCF.*DID NOT CONVERGE|SCF failed','SCF ORCA не сошёлся'),('optimization_convergence',r'optimization.*(?:did not converge|not converged|maximum number)','Оптимизация ORCA не сошлась'),('mpi',r'(?:mpiexec|mpirun).*?(?:not found|not recognized|не является|command not found)|unable to start.*mpi|error.*(?:mpiexec|mpirun)','Не удалось запустить MPI ORCA'),('disk',r'no space left|disk full|cannot write|could not write','Не удалось записать файлы ORCA'),('input',r'UNRECOGNIZED OR DUPLICATED|Unknown identifier|INPUT ERROR|Unrecognized symbol','ORCA отклонила входные параметры')]
    for kind,pattern,message in tests:
        if re.search(pattern,tail,re.I):return OrcaError(message+f'; код {code}. Журнал: {path}\n'+tail[-2500:],kind,path)
    return OrcaError(f'ORCA не завершила расчёт нормально; код {code}. Журнал: {path}\n'+tail[-2500:],'engine_error',path)

def parse(path,natoms,*,require_opt=False,noiter=False):
    result={'charges':{},'states':[],'engine':'ORCA','optimized':False};energy=None;normal=False;tail=[];population=None;orbital_spin=None;orbital_rows={'alpha':[],'beta':[]};capture=None;matrix=[];bond_kind=None;quad=False
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            tail.append(line)
            if len(tail)>300:tail=tail[-150:]
            if 'ORCA TERMINATED NORMALLY' in line:normal=True
            if 'THE OPTIMIZATION HAS CONVERGED' in line:result['optimized']=True
            m=re.search(r'Program Version\s+(\S+)',line)
            if m:result['version']=m[1]
            m=re.search(r'FINAL SINGLE POINT ENERGY\s+('+N+')',line)
            if m:energy=num(m[1])
            m=re.search(r'Expectation value of\s*<?S\*\*2>?\s*:?\s*('+N+')',line,re.I)
            if m:result['spin_s2']=num(m[1])
            m=re.search(r'Total Dipole Moment\s*:\s*('+N+r')\s+('+N+r')\s+('+N+')',line,re.I)
            if m:result['dipole_au']=[num(v) for v in m.groups()]
            for header,method in [('MULLIKEN ATOMIC CHARGES','mulliken'),('LOEWDIN ATOMIC CHARGES','lowdin'),('CHELPG Charges','chelpg'),('MBIS ANALYSIS','mbis')]:
                if re.fullmatch(r'\s*'+re.escape(header)+r'(?:\s+AND\s+SPIN\s+POPULATIONS)?\s*:?\s*',line,re.I):population=method;result['charges'][method]=[]
            if population:
                m=re.match(r'^\s*\d+\s+[A-Za-z]+\s*:?\s+('+N+')',line)
                if m:result['charges'][population].append(num(m[1]))
                if len(result['charges'][population])==natoms:population=None
            if 'SPIN UP ORBITALS' in line:orbital_spin='alpha'
            if 'SPIN DOWN ORBITALS' in line:orbital_spin='beta'
            if 'ORBITAL ENERGIES' in line:orbital_spin='alpha';orbital_rows={'alpha':[],'beta':[]}
            if orbital_spin:
                m=re.match(r'^\s*(\d+)\s+('+N+r')\s+('+N+r')\s+('+N+r')\s*$',line)
                if m:orbital_rows[orbital_spin].append((int(m[1]),num(m[2]),num(m[3])))
                elif not line.strip() and orbital_rows[orbital_spin]:orbital_spin=None
            if 'LOEWDIN BOND ORDERS' in line:bond_kind='wiberg_lowdin';result[bond_kind]={'entries':[],'definition':'ORCA native Loewdin bond orders','units':'dimensionless','output_threshold':'native print threshold'}
            if 'Mayer bond orders' in line or 'MAYER BOND ORDERS' in line:bond_kind='mayer';result[bond_kind]={'entries':[],'definition':'ORCA native Mayer bond orders','units':'dimensionless','output_threshold':'native print threshold'}
            if bond_kind:
                for m in re.finditer(r'B\(\s*(\d+)-[A-Za-z]+\s*,\s*(\d+)-[A-Za-z]+\s*\)\s*:\s*('+N+')',line):result[bond_kind]['entries'].append([int(m[1])+1,int(m[2])+1,num(m[3])])
            if 'QUADRUPOLE MOMENT' in line:quad=True
            if quad and (m:=re.search(r'Total\s+(?:quadrupole\s*)?(?:moment)?\s*:?\s*('+N+r')\s+('+N+r')\s+('+N+r')\s+('+N+r')\s+('+N+r')\s+('+N+')',line,re.I)):
                xx,yy,zz,xy,xz,yz=map(num,m.groups());result['quadrupole']={'values':[[xx,xy,xz],[xy,yy,yz],[xz,yz,zz]],'units':'e bohr^2','origin_a':[0.,0.,0.],'definition':'ORCA native Cartesian second electric moment (printed convention)'};quad=False
            if 'STATIC POLARIZABILITY TENSOR (Dipole/Dipole)' in line:capture='polarizability';matrix=[]
            elif capture:
                vals=re.findall(N,line)
                if len(vals)==3:matrix.append([num(v) for v in vals])
                if len(matrix)==3:result['polarizability_au']=matrix;capture=None
    text=''.join(tail)
    if not normal:raise failure(text,0,path)
    if energy is None or not np.isfinite(energy):raise OrcaError('ORCA не записала конечную итоговую энергию: '+str(path),'missing_energy',path)
    if require_opt and not result['optimized']:raise OrcaError('ORCA завершилась без сходимости оптимизации: '+str(path),'optimization_convergence',path)
    result['energy_hartree']=energy
    for method,q in list(result['charges'].items()):
        if len(q)!=natoms or not np.isfinite(q).all():del result['charges'][method]
    if orbital_rows['alpha']:
        restricted=not orbital_rows['beta']
        if restricted:orbital_rows['beta']=list(orbital_rows['alpha'])
        result['orbitals']={spin:{'energies_hartree':[e for i,o,e in rows],'indices_0based':[i for i,o,e in rows],'occupancies':[o/2 if restricted else o for i,o,e in rows],'occupied':sum(o>1e-6 for i,o,e in rows)} for spin,rows in orbital_rows.items()}
        result['orbitals'].update(restricted=restricted,open_shell=not restricted)
    return result

def read_xyz(path):
    with Path(path).open(encoding='utf8') as f:
        n=int(f.readline());f.readline();lines=[f.readline().split() for _ in range(n)]
    if any(len(x)<4 for x in lines):raise InputError('Повреждён ORCA XYZ: '+str(path))
    return [x[0] for x in lines],np.array([[num(v) for v in x[1:4]] for x in lines])

def properties(path,result,target_geometry=None):
    """Structured property file is authoritative over rounded print tables."""
    if not Path(path).is_file():return result
    data=json.loads(Path(path).read_text(encoding='utf8'));geometries=data.get('Geometries',[])
    if not geometries:return result
    selected=len(geometries)-1
    if target_geometry is not None:
        expected,xyz=target_geometry;xyz=np.asarray(xyz,float);matches=[]
        for i,g in enumerate(geometries):
            c=g.get('Geometry',{}).get('Coordinates',{})
            if c.get('Type')!='Cartesians':continue
            atoms=c.get('Cartesians',[]);elements=[canonical_element(a[0]) for a in atoms];coords=np.array([a[1:4] for a in atoms],float)
            units=c.get('Units');factor=BOHR if units in ('a.u.','Bohr','bohr') else 1. if units in ('Angs','Angstrom','angstrom') else None
            if factor is None:raise InputError('Неизвестные единицы ORCA property geometry: '+str(units))
            if elements==list(expected) and coords.shape==xyz.shape and np.allclose(coords*factor,xyz,rtol=0,atol=2e-5):matches.append(i)
        if not matches:raise InputError('В ORCA ESD property JSON нет записи исходной геометрии с тем же составом и порядком атомов.')
        selected=matches[-1]
        # ESD GBW and printed final SCF may belong to an internal displaced
        # geometry. They are never exported as the reference wavefunction.
        for key in ('orbitals','dipole_au','quadrupole','polarizability_au','mayer','wiberg_lowdin'):result.pop(key,None)
        result['charges']={};result['wavefunction_frame_verified']=False
    geometry=geometries[selected]
    result['property_geometry_index']=selected;result['property_geometry_count']=len(geometries)
    def value(name):
        item=geometry.get(name,{})
        if isinstance(item,list):
            scf=[v for v in item if isinstance(v,dict) and v.get('Method')=='SCF'];return scf[-1] if scf else (item[-1] if item else {})
        return item
    def vector(item,key,size):
        a=np.asarray(item[key],float).reshape(-1)
        if a.shape!=(size,) or not np.isfinite(a).all():raise InputError('ORCA property JSON: некорректное свойство '+key)
        return a
    for key,method in [('Mulliken_Population_Analysis','mulliken'),('Loewdin_Population_Analysis','lowdin'),('MBIS_Population_Analysis','mbis')]:
        item=value(key)
        if isinstance(item,dict) and 'AtomicCharges' in item:result['charges'][method]=vector(item,'AtomicCharges',int(item['NAtoms'])).tolist()
    if target_geometry is not None:
        energy=value('Energy')
        if energy.get('Method')!='SCF' or 'totalEnergy' not in energy:raise InputError('В исходной геометрии ESD нет SCF энергии.')
        result['energy_hartree']=float(np.asarray(energy['totalEnergy']).reshape(-1)[0])
    item=value('SCF_Dipole_Moment') or value('Dipole_Moment')
    if isinstance(item,dict) and 'dipoleTotal' in item:result['dipole_au']=vector(item,'dipoleTotal',3).tolist()
    item=value('SCF_Quadrupole_Moment') or value('Quadrupole_Moment')
    if isinstance(item,dict) and 'quadTotal' in item:
        xx,yy,zz,xy,xz,yz=vector(item,'quadTotal',6);result['quadrupole']={'values':[[xx,xy,xz],[xy,yy,yz],[xz,yz,zz]],'units':'e bohr^2','origin_a':[0.,0.,0.],'definition':'ORCA native Cartesian electric quadrupole; no traceless conversion'}
    item=value('SCF_Polarizability')
    if isinstance(item,dict) and 'rawCartesian' in item:result['polarizability_au']=vector(item,'rawCartesian',9).reshape(3,3).tolist()
    coordinates=geometry.get('Geometry',{}).get('Coordinates',{})
    if coordinates.get('Type')=='Cartesians':
        atoms=coordinates['Cartesians'];elements=[a[0] for a in atoms];xyz=np.array([a[1:4] for a in atoms],float);units=coordinates.get('Units')
        if units in ('a.u.','Bohr','bohr'):xyz*=BOHR
        elif units not in ('Angs','Angstrom','angstrom'):raise InputError('Неизвестные единицы ORCA property geometry: '+str(units))
        result['native_geometry']={'elements':elements,'geometry_a':xyz.tolist()}
    result['property_source']='ORCA property JSON with explicit component units'
    return result

def read_hessian(path):
    # ORCA .hess uses $tag sections and column-blocked matrices. Cartesian
    # normal modes are converted to orthonormal mass-weighted vectors below.
    text=Path(path).read_text(encoding='utf8');sections={m[1].lower():m[2] for m in re.finditer(r'^\$(\w+)\s*\n(.*?)(?=^\$|\Z)',text,re.M|re.S)}
    def table(name):
        lines=sections[name].strip().splitlines();size=int(lines[0].split()[0]);a=np.zeros((size,size));columns=[]
        for line in lines[1:]:
            p=line.split()
            if not p:continue
            if all(re.fullmatch(r'\d+',x) for x in p):columns=list(map(int,p));continue
            if len(p)==len(columns)+1 and p[0].isdigit():a[int(p[0]),columns]=[num(x) for x in p[1:]]
        return a
    atoms=sections['atoms'].strip().splitlines();n=int(atoms[0]);rows=[x.split() for x in atoms[1:1+n]];elements=[canonical_element(x[0]) for x in rows];masses=np.array([num(x[1]) for x in rows]);xyz=np.array([[num(x) for x in r[2:5]] for r in rows])*BOHR
    freq=np.array([num(line.split()[1]) for line in sections['vibrational_frequencies'].strip().splitlines()[1:] if len(line.split())>=2])
    cart=table('normal_modes');q=cart*np.repeat(np.sqrt(masses),3)[:,None];norm=np.linalg.norm(q,axis=0);nonzero=norm>1e-10
    # Projected translations/rotations are reported as exactly zero modes.
    selected=nonzero & (np.abs(freq)>1e-4);q=q[:,selected]/norm[selected];freq=freq[selected]
    if not np.allclose(q.T@q,np.eye(len(freq)),atol=2e-4):raise InputError('Нормальные моды ORCA не ортонормированы в массовой метрике.')
    ir=None
    if 'ir_spectrum' in sections:
        vals=[line.split() for line in sections['ir_spectrum'].strip().splitlines()[1:]]
        # Format: frequency, total intensity, Tx, Ty, Tz, [norm].
        if len(vals)==len(selected):ir=np.array([num(v[1]) for v in vals])[selected]
    factor=num(sections.get('frequency_scale_factor','1').split()[0])
    if not np.isfinite(factor) or factor<=0:raise InputError('Некорректный масштаб частот в гессиане ORCA.')
    return dict(elements=elements,geometry_a=xyz,masses_u=masses,frequencies_cm1=freq,q=q,intensities=ir,hessian=table('hessian'),native_frequency_scale=factor)

def ops_row(line):
    """ORCA 6 OPS labels, with attached or whitespace-separated symmetry."""
    m=re.match(r'^\s*(\d+)-('+N+r')[A-Za-z0-9\'"+\-]*(?:\s+[A-Za-z]\S*)?\s+->\s+(\d+)-('+N+r')[A-Za-z0-9\'"+\-]*(?:\s+[A-Za-z]\S*)?\s+(.+)$',line)
    if not m:return None
    try:values=[num(v) for v in m[5].split()]
    except ValueError:return None
    if len(values)<4:return None
    return {'initial':int(m[1]),'initial_multiplicity':num(m[2]),'index':int(m[3]),'multiplicity':num(m[4]),'values':values}

def excited_states(path,spin,count):
    states={};absorption=False;current_spin='singlet';old_rows=[]
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        return _excited_lines(stream,path,spin,count)

def _excited_lines(stream,path,spin,count):
    states={};absorption=False;current_spin='singlet';old_rows=[]
    for line in stream:
        if 'EXCITED STATES' in line:
            if 'TRIPLETS' in line:current_spin='triplet'
            elif 'SINGLETS' in line:current_spin='singlet'
        m=re.search(r'STATE\s+(\d+)\s*:\s*E=\s*('+N+r')\s*au\s+('+N+r')\s*eV',line)
        if m:
            mult=re.search(r'\bMult\s+(\d+)',line);which=('triplet' if int(mult[1])==3 else 'singlet') if mult else current_spin
            ev=num(m[3]);states[(which,int(m[1]))]={'spin':which,'index':int(m[1]),'energy_ev':ev,'wavelength_nm':1239.841984332/ev,'oscillator_strength':0. if which=='triplet' else None}
        if 'SOC CORRECTED' in line:absorption=False
        elif 'ABSORPTION SPECTRUM VIA TRANSITION ELECTRIC DIPOLE MOMENTS' in line:absorption=True
        elif absorption and 'SPECTRUM' in line:absorption=False
        if absorption:
            # ORCA 6.1: initial label -> root-multiplicity label, eV, cm-1,
            # nm, fosc. These labels disambiguate singlet/triplet root numbers.
            row=ops_row(line)
            if row and row['initial']==0 and row['multiplicity'] in (1.,3.):
                which='triplet' if row['multiplicity']==3 else 'singlet';ev=row['values'][0];idx=row['index'];states[(which,idx)]={'spin':which,'index':idx,'energy_ev':ev,'wavelength_nm':row['values'][2],'oscillator_strength':row['values'][3] if which=='singlet' else 0.}
            else:
                p=line.split()
                if len(p)>=8 and p[0].isdigit():
                    try:old_rows.append((int(p[0]),num(p[1]),num(p[2]),num(p[3])))
                    except ValueError:pass
    if old_rows:
        shift=1 if min(x[0] for x in old_rows)==0 else 0
        for idx,cm,wave,fosc in old_rows:
            match=states.get(('singlet',idx+shift))
            if match:match['oscillator_strength']=fosc
    selected=[s for (which,index),s in sorted(states.items()) if which==spin and index<=count]
    if len(selected)!=count or any(s['oscillator_strength'] is None or s['energy_ev']<=0 for s in selected):raise InputError(f'ORCA: неполные энергии/силы осциллятора {spin}. Журнал: {path}')
    return selected

def transition_states(path,multiplicity,count):
    """Signed length-gauge transition vectors from ORCA 6.0/6.1 tables.

    Do not reconstruct a vector from oscillator strength: its direction and
    phase are essential to Frenkel coupling. UKS doublets retain D0->Dn.
    """
    table=False;rows={};old=[]
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            if 'SOC CORRECTED' in line:table=False;continue
            if 'ABSORPTION SPECTRUM VIA TRANSITION ELECTRIC DIPOLE MOMENTS' in line:table=True;continue
            if table and ('SPECTRUM' in line or 'CD SPECTRUM' in line):table=False
            if not table:continue
            row=ops_row(line)
            if row and row['initial']==0:
                root,mult=row['index'],row['multiplicity'];p=row['values']
                if mult!=multiplicity or len(p)<8:continue
                ev,cm,nm,fosc,d2,dx,dy,dz=p[:8]
                rows[root]={'index':root,'energy_ev':ev,'wavelength_nm':nm,'oscillator_strength':fosc,'transition_dipole_au':[dx,dy,dz],'multiplicity':mult}
            else:
                p=line.split()
                if len(p)==8 and p[0].isdigit():
                    try:old.append((int(p[0]),*map(num,p[1:])))
                    except ValueError:pass
    if not rows and old:
        shift=1 if min(r[0] for r in old)==0 else 0
        for root,cm,nm,fosc,d2,dx,dy,dz in old:
            rows[root+shift]={'index':root+shift,'energy_ev':cm/8065.543937,'wavelength_nm':nm,'oscillator_strength':fosc,'transition_dipole_au':[dx,dy,dz],'multiplicity':multiplicity}
    selected=[rows[i] for i in sorted(rows) if i<=count]
    if len(selected)!=count or any(s['energy_ev']<=0 or s['oscillator_strength']<0 or not np.isfinite([s['energy_ev'],s['oscillator_strength'],*s['transition_dipole_au']]).all() for s in selected):
        raise InputError('ORCA: нет полного набора знаковых переходных диполей. Не используются диполи основного состояния или модельные направления. Журнал: '+str(path))
    for s in selected:
        s['label']=('D' if multiplicity==2 else 'S' if multiplicity==1 else f'M{multiplicity}:')+'0 → '+str(s['index'])
        expected=2/3*(s['energy_ev']/27.211386245988)*sum(x*x for x in s['transition_dipole_au'])
        if abs(expected-s['oscillator_strength'])>max(2e-5,.03*max(expected,s['oscillator_strength'])):raise InputError('Несогласованные переходный диполь и fosc ORCA: '+str(path))
    return selected

def matrices(path):
    # ORCA matrix JSON can exceed several GiB. Stream rows rather than hold a
    # second full object graph of boxed Python floats beside the NumPy arrays.
    import ijson
    from .memory_budget import empty
    def items(prefix):
        with Path(path).open('rb') as stream:yield from ijson.items(stream,prefix,use_float=True)
    def first(prefix,default=None):return next(items(prefix),default)
    mol={'Atoms':list(items('Molecule.Atoms.item')),'HFTyp':first('Molecule.HFTyp','RHF')}
    if first('Molecule.MolecularOrbitals.EnergyUnit') not in ('Eh','Hartree','a.u.'):raise InputError('Неизвестные единицы орбиталей ORCA JSON.')
    if str(mol.get('HFTyp','')).upper().startswith('U'):raise InputError('DIPRO требует замкнутой оболочки.')
    c=None;energies=[];nocc=0
    for index,mo in enumerate(items('Molecule.MolecularOrbitals.MOs.item')):
        column=np.asarray(mo['MOCoefficients'],float)
        if c is None:c=empty((len(column),len(column)))
        if len(column)!=len(c) or index>=len(c):raise InputError('Несогласованные MO ORCA JSON.')
        c[:,index]=column;energies.append(float(mo['OrbitalEnergy']));nocc+=int(mo['Occupancy']>1e-6)
    if c is None:raise InputError('ORCA JSON не содержит MO.')
    c=c[:,:len(energies)];eps=np.array(energies);s=empty((len(c),len(c)));found=False
    for prefix in ('Molecule.S-Matrix.item','Molecule.1elIntegrals.S.item','1elIntegrals.S.item'):
        rows=0
        for row in items(prefix):
            if rows>=len(s) or len(row)!=len(s):raise InputError('Несогласованный overlap ORCA JSON.')
            s[rows]=row;rows+=1
        if rows:
            if rows!=len(s):raise InputError('Неполный overlap ORCA JSON.')
            found=True;break
    if not found:raise InputError('ORCA JSON не содержит AO overlap S.')
    if s.shape!=(c.shape[0],c.shape[0]) or not np.isfinite(s).all():raise InputError('ORCA JSON не содержит AO overlap S согласованного размера.')
    for start in range(0,c.shape[1],64):
        stop=min(start+64,c.shape[1]);gram=c.T@(s@c[:,start:stop]);expected=np.zeros_like(gram);expected[np.arange(start,stop),np.arange(stop-start)]=1.
        if not np.allclose(gram,expected,atol=2e-6):raise InputError('Нормировка MO/overlap ORCA JSON не согласована.')
    return c,eps,s,nocc,mol


def raman_activities(path):
    rows=[];active=False
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            if line.strip()=='RAMAN SPECTRUM':active=True;continue
            if not active:continue
            match=re.match(r'^\s*(\d+)\s*:?\s+('+N+r')\s+('+N+r')\s+('+N+r')\s*$',line)
            if match:rows.append({'mode_0based':int(match[1]),'frequency_cm1':num(match[2]),'activity_a4_u':num(match[3]),'depolarization':num(match[4])})
            elif rows and line.strip() and not set(line.strip())<={'-'}:break
    return rows


def canonical_element(symbol):
    import gemmi
    name=str(symbol).strip();element=gemmi.Element(name[0].upper()+name[1:].lower())
    if not element.atomic_number:raise InputError('Неизвестный элемент ORCA: '+str(symbol))
    return element.name

def aligned_hessian(modes,elements,xyz,tolerance=3e-5):
    """Reconcile case/rigid frame only; rotate ALL vectors, never permute atoms."""
    expected=[canonical_element(e) for e in elements];actual=[canonical_element(e) for e in modes['elements']];target=np.asarray(xyz,float);source=np.asarray(modes['geometry_a'],float)
    if actual!=expected or source.shape!=target.shape or target.shape!=(len(expected),3) or not np.isfinite(target).all():raise InputError('Гессиан ORCA: состав / порядок атомов не соответствует итоговой геометрии.')
    masses=np.asarray(modes['masses_u']);a=np.average(source,axis=0,weights=masses);b=np.average(target,axis=0,weights=masses);u,_,v=np.linalg.svd((source-a).T@(masses[:,None]*(target-b)));rot=u@np.diag([1,1,np.linalg.det(u@v)])@v
    error=float(np.max(np.linalg.norm((source-a)@rot+b-target,axis=1)))
    if error>tolerance:raise InputError(f'Гессиан ORCA: другая внутренняя геометрия (после совмещения максимум {error:.6g} Å; допуск {tolerance:g} Å). Проверьте соответствие job.hess и GBW.')
    out=dict(modes);out['elements']=expected;out['geometry_a']=target.copy();q=np.asarray(modes['q']);out['q']=(q.T.reshape(-1,len(expected),3)@rot).reshape(len(q.T),-1).T
    if 'hessian' in modes:
        h=np.asarray(modes['hessian']).reshape(len(expected),3,len(expected),3)
        out['hessian']=np.einsum('ab,iajc,cd->ibjd',rot,h,rot,optimize=True).reshape(3*len(expected),3*len(expected))
    out['geometry_alignment']={'max_residual_a':error,'rotation_rows':rot.tolist(),'translation_a':(b-a@rot).tolist(),'atom_permutation':False};return out
