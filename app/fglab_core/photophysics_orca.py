"""Typed ORCA 6.1 photophysics operations; reuse the one subprocess boundary."""
from pathlib import Path
import math,re
import numpy as np
from .models import InputError
from .orca_output import N,num
from .orca_esd import lines as molecular_esd_lines,read_spectrum,diagnostics
from .spectra import EV_CM
CM1_HARTREE=219474.6313632

def extend_input(text,s,operation):
    from types import SimpleNamespace
    from .molecule_settings import MoleculeSettings
    if isinstance(s,dict):s=MoleculeSettings(**{k:v for k,v in s.items() if k in MoleculeSettings.__dataclass_fields__})
    op=operation['operation'];allowed=('isc','risc','ic','phosp','ci','sf_ci','sf_sp','mecp')
    if op not in allowed:raise InputError('Неизвестная нативная фотофизическая операция.')
    ls=text.splitlines();extra=[];td=[];keywords=[]
    if op in ('isc','risc','ic','phosp'):
        flag='ISC' if op in ('isc','risc') else 'IC' if op=='ic' else 'PHOSP';keywords+=['ESD('+flag+')']
        template=molecular_esd_lines(s,{'kind':'abs','states':[1],'gs':'gs.hess'})
        extra=['%ESD',' ESDFLAG '+flag]
        extra+=[line for line in template[1:-1] if not any(line.strip().startswith(k) for k in ('ESDFLAG','GSHESSIAN','ESHESSIAN','HESSFLAG','STATES','MODELIST','SINGLEMODE','DELE','TDIP','WRITEHESS'))]
        extra+=[' WRITEHESS false']
        if op in ('isc','risc'):extra+=[' ISCISHESSIAN "initial.hess"',' ISCFSHESSIAN "final.hess"']
        else:extra+=[' GSHESSIAN "gs.hess"',(' TSHESSIAN "ts.hess"' if op=='phosp' else ' ESHESSIAN "es.hess"')]
        gap=float(operation['dele_cm1'])
        if not math.isfinite(gap):raise InputError('DELE должен быть конечным, в cm⁻¹, без ZPE; RISC может быть отрицательным.')
        extra.append(f' DELE {gap:.14g}')
        if op in ('isc','risc') and not s.esd_doht:
            value=operation.get('socme_au')
            if value is None or not math.isfinite(float(value)) or float(value)<0:raise InputError('ISC FC требует явный агрегированный SOCME, Hartree.')
            extra+=[f' SOCME {float(value):.14g},0.0'];keywords+=['NOITER']
            if not operation.get('rate_only'):raise InputError('FC-ISC с готовыми SOC/Hessians должен быть помечен rate_only.')
        elif op in ('isc','risc'):
            td+=[f' SROOT {int(operation["sroot"])}',f' TROOT {int(operation["troot"])}',f' TROOTSSL {int(operation["sublevel"])}',' DOSOC TRUE']
            keywords+=['SOMF(1X)']
        elif op=='ic':td+=[f' IROOT {int(operation["root"])}',' NACME TRUE',' ETF '+str(bool(operation.get('etf',True))).lower()]
        else:
            td+=[f' IROOT {int(operation["soc_root"])}',' DOSOC TRUE'];keywords+=['SOMF(1X)']
        extra+=['end']
    elif op in ('ci','sf_ci','sf_sp'):
        i,j=int(operation['iroot']),int(operation.get('jroot',0))
        if i<1 or op!='sf_sp' and j<1 or op!='sf_sp' and i==j:raise InputError('CI: два разных возбуждённых native roots ≥1.')
        td +=[f' IROOT {i}']+([f' JROOT {j}'] if op!='sf_sp' else [])
        if op.startswith('sf'):td+=[' SF TRUE']
        elif operation.get('spin')=='triplet':td+=[' IROOTMULT TRIPLET']
        if op!='sf_sp':
            method=operation.get('method','UBP')
            if method not in ('UBP','GP_NONACME','GRADIENT_PROJECTION'):raise InputError('Неверный алгоритм CI.')
            if op.startswith('sf') and method=='GRADIENT_PROJECTION':raise InputError('SF-TDA CI использует UBP / GP_NONACME; NACME между этими корнями не подтверждён адаптером.')
            keywords+=['CI-OPT'];extra+=['%CONICAL',f' METHOD {method}',f' ETOL {float(operation.get("etol_hartree",1e-4)):.12g}','end']
    elif op=='mecp':
        mult=int(operation['second_multiplicity'])
        if mult<1 or mult==s.multiplicity:raise InputError('MECP требует двух разных спиновых поверхностей.')
        keywords+=['SurfCrossOpt']
        if operation.get('effective_hessian'):keywords+=['SurfCrossNumFreq']
        extra+=['%MECP',f' Mult {mult}','end']
    ls[0]+=' '+' '.join(keywords)
    if td:
        try:start=next(i for i,l in enumerate(ls) if l.lower()=='%tddft');end=next(i for i in range(start+1,len(ls)) if ls[i].strip().lower()=='end')
        except StopIteration:raise InputError('Фотофизический adapter требует явный TDDFT block.')
        prohibited=('iroot ','irootmult ','followiroot ','jroot ','sroot ','troot ','trootssl ','dosoc ','nacme ','etf ','sf ')
        base=[line for line in ls[start+1:end] if not line.strip().lower().startswith(prohibited)]
        ls[start+1:end]=base+td
    coordinate=next(i for i,line in enumerate(ls) if line.startswith('* xyz '));ls[coordinate:coordinate]=extra
    if operation.get('rate_only'):ls=[l for l in ls if not l.startswith('%elprop')]
    return '\n'.join(ls)+'\n'

def rate(path,process):
    labels={'fluorescence':r'fluorescence','phosp':r'phosphorescence','ic':r'internal conversion','isc':r'(?:intersystem crossing|ISC)','risc':r'(?:intersystem crossing|ISC|RISC)'};found=[];indices=[];refraction=False
    with Path(path).open(encoding='utf8',errors='replace') as f:
        for line in f:
            m=re.search(r'(?:calculated\s+)?'+labels[process]+r'\s+rate(?:\s+constant)?\s*(?:is|=|:)\s*('+N+r')\s*(?:s[-^]?1|s\*\*-1|1/s)',line,re.I)
            if m:found.append(num(m[1]))
            if re.search(r'rate.*multiplied.*(?:refractive|index)|square of the refractive index',line,re.I):refraction=True
    if not found or any(not math.isfinite(v) or v<0 for v in found):raise InputError('ORCA не записала конечную скорость '+process+' в s⁻¹: '+str(path))
    return {'rate_s1':found[-1],'native_process':process,'source_output':str(path),'refractive_factor_applied_by_orca':refraction,'external_refractive_factor_applied':False,'diagnostics':diagnostics(path)}

def no_scf_result(path,version):
    normal=False;finished=False
    with Path(path).open(encoding='utf8',errors='replace') as f:
        for line in f:
            normal|='ORCA TERMINATED NORMALLY' in line;finished|='ORCA ESD FINISHED WITHOUT ERROR' in line
    if not normal or not finished:raise InputError('Нативная ESD-постобработка не завершилась нормально; SCF-энергия не подставляется.')
    return {'engine':'ORCA','version':version,'optimized':False,'postprocessing_only':True,'energy_kind':'no SCF energy requested; supplied Hessians/SOC/DELE'}

def characters(path):
    """Native configurations and transition dipoles, with geometry-local meaning."""
    rows={};spin='singlet';current=None
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            if 'EXCITED STATES' in line:
                if 'TRIPLETS' in line:spin='triplet'
                elif 'SINGLETS' in line:spin='singlet'
            m=re.search(r'STATE\s+(\d+)\s*:\s*E=\s*('+N+r')\s*au\s+('+N+r')\s*eV',line)
            if m:
                mult=re.search(r'\bMult\s+(\d+)',line);which=('singlet' if mult[1]=='1' else 'triplet') if mult else spin;current=(which,int(m[1]));rows[current]={'native_root':int(m[1]),'spin':which,'energy_hartree_vs_reference':num(m[2]),'energy_ev':num(m[3]),'configurations':[],'native_multiplicity':int(mult[1]) if mult else None}
                s2=re.search(r'<S\*\*2>\s*=\s*('+N+')',line)
                if s2:rows[current]['spin_s2']=num(s2[1])
            if current and re.search(r'\d+[ab]?\s*->\s*\d+[ab]?\s*:',line):rows[current]['configurations'].append(line.strip())
            from .orca_output import ops_row
            r=ops_row(line)
            if r and r['initial']==0 and r['multiplicity'] in (1.,3.):
                k=('singlet' if r['multiplicity']==1 else 'triplet',r['index']);item=rows.get(k)
                if item and len(r['values'])>=8:item.update(transition_dipole_au=r['values'][5:8],oscillator_strength=r['values'][3])
    return rows

def crossing(path):
    gap=None;history=[];cycle=0;converged=False
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            m=re.search(r'GEOMETRY OPTIMIZATION CYCLE\s+(\d+)',line)
            if m:cycle=int(m[1])
            m=re.search(r'(?:E\s*diff\.?\s*\(\s*CI\s*\)|Energy difference between both states)\s*[:=]?\s*('+N+')',line,re.I)
            if m:gap=num(m[1]);history.append({'step':cycle,'gap_hartree':gap})
            if 'THE OPTIMIZATION HAS CONVERGED' in line:converged=True
    if gap is None:raise InputError('ORCA не напечатала зазор CI/MECP; пересечение не объявляется найденным.')
    return {'converged':converged,'gap_hartree':gap,'gap_ev':gap*27.211386245988,'gap_history':history,'source_output':str(path),'kinetic_rate_s1':None,'interpretation':'Potential crossing pathway; no kinetic rate follows from crossing energy alone.'}
