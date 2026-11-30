"""Read native SOC/QDPT output. Never invent intensities or ISC rates."""
from pathlib import Path
import math,re
from .orca_output import N,num
from .models import InputError

def parse(path,require_transitions=True):
    transitions=[];couplings=[];compositions=[];table=False;extended=False;coupling=False;composition=False;state=None;cartesian=True;eigen=False;eigenvalues=[];components=[];stabilization=None
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            upper=line.upper()
            m=re.search(r'SOC stabilization of the ground state\s*:\s*('+N+')',line,re.I)
            if m:stabilization=num(m[1])
            if 'EIGENVALUES OF THE SOC MATRIX' in upper:eigen=True
            if eigen:
                m=re.match(r'^\s*(\d+)\s*:\s*('+N+r')\s+('+N+r')\s*$',line)
                if m:eigenvalues.append({'index':int(m[1]),'energy_cm1':num(m[2]),'energy_ev':num(m[3])})
            if 'WEIGHT' in upper and 'ROOT' in upper and 'SPIN' in upper and 'IMAG' in upper:composition=True;eigen=False
            if ('SOC CORRECTED ABSORPTION SPECTRUM VIA TRANSITION ELECTRIC DIPOLE MOMENTS' in upper or 'SPIN ORBIT CORRECTED ABSORPTION SPECTRUM VIA TRANSITION ELECTRIC DIPOLE MOMENTS' in upper):
                table=True;extended='EXTENDED' in upper;continue
            if table and ('SPECTRUM' in upper or 'SOC MATRIX' in upper or 'TIMINGS' in upper):table=False
            if table:
                old=re.match(r'^\s*0\s+(\d+)\s+('+N+r')\s+('+N+r')\s+('+N+r')\s+('+N+r')\s+('+N+r')\s+('+N+r')\s+('+N+r')\s*$',line)
                if old:
                    index=int(old[1]);cm,wave,fosc,d2,dx,dy,dz=map(num,old.groups()[1:]);ev=cm/8065.543937
                    transitions.append({'spin':'soc','index':index,'energy_ev':ev,'wavelength_nm':wave,'oscillator_strength':fosc,'initial_state':0,'initial_average_multiplicity':None,'average_multiplicity':None,'dipole_squared_au':d2,'dipole_components_au':[dx,dy,dz],'complex_components':False})
                m=re.match(r'\s*(\d+)-('+N+r')\s*\S*\s+->\s*(\d+)-('+N+r')\s*\S*\s+(.+)',line)
                if m and int(m[1])==0:
                    values=re.findall(N,m[5])
                    if len(values)>=8:
                        ev,cm,wave,fosc,d2,*dipoles=map(num,values)
                        if ev<=0 or fosc<0 or not all(math.isfinite(x) for x in (ev,cm,wave,fosc,d2,*dipoles)):raise InputError('Некорректные SOC-переходы ORCA.')
                        row={'spin':'soc','index':int(m[3]),'energy_ev':ev,'wavelength_nm':wave,'oscillator_strength':fosc,'initial_state':int(m[1]),'initial_average_multiplicity':num(m[2]),'average_multiplicity':num(m[4]),'dipole_squared_au':d2,'dipole_components_au':dipoles,'complex_components':extended}
                        old=next((i for i,r in enumerate(transitions) if r['index']==row['index']),None)
                        if old is None:transitions.append(row)
                        elif extended:transitions[old]=row
            if 'SOCME BETWEEN TRIPLETS AND SINGLETS' in upper:coupling=True;cartesian=True;continue
            if coupling and 'MS=' in upper:cartesian=False
            if coupling and re.search(r'\bZ\s+X\s+Y\b',upper):cartesian=True
            if coupling:
                m=re.match(r'^\s*(\d+)\s+(\d+)\s+(.*)',line)
                if m:
                    pairs=re.findall(r'\(\s*('+N+r')\s*,\s*('+N+r')\s*\)',m[3])
                    if len(pairs)==3 and cartesian:
                        zxy=[[num(a),num(b)] for a,b in pairs];couplings.append({'triplet':int(m[1]),'singlet':int(m[2]),'components_zxy_cm1':zxy,'norm_cm1':math.sqrt(sum(a*a+b*b for a,b in zxy))})
                elif couplings and line.strip() and not any(t in upper for t in ('---','ROOT','REAL','IMAG','CM-1','<')):coupling=False
            if any(t in upper for t in ('COMPOSITION OF SOC','COMPOSITION OF SPIN-ORBIT','EIGENVECTORS OF SOC')):composition=True
            if composition:
                # Preserve exact native labels/weights rather than guessing their
                # normalization or interpreting unavailable S/T coefficients.
                m=re.search(r'(?:STATE|ROOT)\s+(\d+)',upper)
                if m:state=int(m[1])
                if line.strip():compositions.append({'state':state,'native_line':line.strip()})
                m=re.match(r'^\s*('+N+r')\s+('+N+r')\s+('+N+r')\s*:\s*(\d+)\s+('+N+r')\s+('+N+r')\s*$',line)
                if m and state is not None:components.append({'state':state,'weight':num(m[1]),'coefficient_real':num(m[2]),'coefficient_imag':num(m[3]),'spin_free_root':int(m[4]),'spin':num(m[5]),'ms':num(m[6])})
                if 'SPECTRUM' in upper:composition=False
    if require_transitions and not transitions:raise InputError('ORCA не напечатала нативные SOC-corrected переходы. Результат не заменяется spin-free спектром: '+str(path))
    transitions.sort(key=lambda r:r['index'])
    return {'engine':'ORCA QDPT / TDDFT SOC','transitions':transitions,'couplings':couplings,'composition_native':compositions,'state_components':components,'eigenvalues':eigenvalues,'ground_stabilization_cm1':stabilization,'units':{'energy':'eV','matrix_elements':'cm-1'},'interpretation':'Native SOC intensities; no ISC rates inferred.','source':'orca.out'}
