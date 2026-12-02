"""Native ESD input and spectrum extraction. No modelled FC/HT amplitudes."""
from pathlib import Path
import math,re
import numpy as np
from .models import InputError
from .spectroscopy_parameters import numbers

def lines(s,options):
    if isinstance(s,dict):
        from types import SimpleNamespace
        s=SimpleNamespace(**s)
    out=['%ESD',f' ESDFLAG {options["kind"].upper()}',f' GSHESSIAN "{options.get("gs","gs.hess")}"']
    if options.get('es'):out.append(f' ESHESSIAN "{options["es"]}"')
    if s.esd_method!='AH' and not options.get('prepared'):out.append(' HESSFLAG '+s.esd_method)
    out.append(' STATES '+','.join(map(str,options['states'])))
    mapping={'esd_doht':'DOHT','esd_usej':'USEJ','esd_samefreq':'SAMEFREQ','esd_temp_k':'TEMP','esd_scaling':'SCALING','esd_tcut_cm1':'TCUTFREQ','esd_ifreq':'IFREQFLAG','esd_coordsys':'COORDSYS','esd_fastder':'FASTDER','esd_centraldiff':'CENTRALDIFF','esd_stda':'STDA','esd_delq':'DELQ','esd_approxaden':'APPROXADEN','esd_geomstep':'GEOMSTEP','esd_stepscaling':'STEPSCALING','esd_uffreqerr':'UPDATEFREQERR','esd_uf_dele':'UF_DELE','esd_writehess':'WRITEHESS','esd_convder':'CONVDER','esd_useb':'USEB','esd_printlevel':'PRINTLEVEL','esd_printvib':'PRINTVIB','esd_tdip_scaling':'TDIPSCALING','esd_lines':'LINES','esd_resolution_cm1':'SPECRES'}
    from .orca_defaults import omitted
    for key,native in mapping.items():
        if omitted(s,key):continue
        if key in ('esd_uffreqerr','esd_uf_dele') and (s.esd_method not in ('UFBS','UFAS') or options.get('prepared')):continue
        value=getattr(s,key);value=str(value).lower() if isinstance(value,bool) else str(value);out.append(f' {native} {value}')
    out.extend([' UNIT WN',f' SPECRANGE {s.esd_min_cm1:.12g},{s.esd_max_cm1:.12g}',f' LINEW {s.esd_lorentz_fwhm_cm1/2:.12g}',f' INLINEW {s.esd_gauss_fwhm_cm1/(2*math.sqrt(2*math.log(2))):.12g}'])
    if not s.esd_auto_grid:out.extend([f' NPOINTS {s.esd_npoints}',f' MAXTIME {s.esd_maxtime_au:.12g}'])
    if options.get('modes') or s.esd_modes:out.append(' MODELIST '+','.join(map(str,options.get('modes') or numbers(s.esd_modes,'MODELIST'))))
    if s.esd_single_modes:out.append(' SINGLEMODE '+','.join(map(str,numbers(s.esd_single_modes,'SINGLEMODE'))))
    if s.esd_stepconstr:out.append(' STEPCONSTR '+','.join(str(i-1) for i in numbers(s.esd_stepconstr,'STEPCONSTR')))
    if s.esd_custom_dele:out.append(f' DELE {s.esd_dele_cm1:.12g}')
    if s.esd_custom_tdip:out.append(' TDIP '+','.join(re.split(r'[\s,]+',s.esd_tdip_au)))
    return out+['end']

def read_spectrum(path):
    """Two streaming passes avoid a Python object per grid point."""
    header=[];count=0;columns=None
    def numeric(line):
        parts=line.replace(',',' ').split()
        if not parts:return None
        try:row=[float(v.replace('D','E')) for v in parts]
        except ValueError:return None
        return row if len(row)>=2 else None
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            row=numeric(line)
            if row is None:
                if line.strip() and len(header)<20:header.append(line.strip())
                continue
            if columns is None:columns=len(row)
            if len(row)!=columns:raise InputError('Непрямоугольный ESD-спектр: '+str(path))
            count+=1
    if count<2:raise InputError('Неполный нативный ESD-спектр: '+str(path))
    from .geometry_memory import require_memory
    from .memory_budget import empty
    require_memory(count*columns*8*2,'Нативная сетка вибронного спектра')
    data=empty((count,columns));index=0
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            row=numeric(line)
            if row is not None:
                if index>=count or len(row)!=columns:raise InputError('Спектральный файл изменился во время чтения.')
                data[index]=row;index+=1
    if index!=count:raise InputError('Спектральный файл изменился во время чтения.')
    if not np.isfinite(data).all() or np.any(data[:,0]<=0):raise InputError('Некорректные энергии / интенсивности ESD: '+str(path))
    if np.all(np.diff(data[:,0])<0):data=data[::-1]
    elif not np.all(np.diff(data[:,0])>0):data=data[np.argsort(data[:,0])]
    if np.any(np.diff(data[:,0])<=0):raise InputError('Повторные точки спектральной сетки ESD.')
    cols=['wavenumber_cm1','total','FC','HT'][:columns];cols+=['native_'+str(i+1) for i in range(len(cols),columns)]
    return data,cols,header

def diagnostics(path):
    warnings=[];scalars={};hr=[];rate_parts={};hr_active=False;hr_rows=False;hr_column=None;hr_columns=None
    from .orca_output import N,num
    patterns=[('K_squared',r'K\s*\*\s*K\s*(?:=|:)\s*('+N+')'),('geometry_rmsd_a',r'RMSD.*?(?:=|:)\s*('+N+r')\s*(?:Ang|A|Å)'),('radiative_rate_s-1',r'(?:radiative rate|k[_ ]?r(?:ad)?|The calculated fluorescence rate constant is)\s*(?:=|:)?\s*('+N+r')\s*(?:s\^-1|s-1|1/s)'),('E00_cm1',r'(?:0-0 energy|E\(0-0\))\s*(?:=|:)\s*('+N+r')\s*cm')]
    with Path(path).open(encoding='utf8',errors='replace') as stream:
        for line in stream:
            if re.search(r'Huang[-– ]Rhys\s+factors',line,re.I):hr_active=True;hr_rows=False;hr_column=None;hr_columns=None
            elif hr_active:
                stripped=line.strip();fields=re.split(r'\s{2,}|\t+',stripped)
                if len(fields)>1 and any(re.fullmatch(r'(?:mode|number|index|#)',v,re.I) for v in fields):
                    target=next((j for j,v in enumerate(fields) if re.fullmatch(r'(?:S|HR|Huang[-– ]Rhys(?: factor)?)',v,re.I)),None)
                    if target is not None:hr_column=target;hr_columns=len(fields)
                tokens=stripped.split()
                if tokens and tokens[0].isdigit() and all(re.fullmatch(N,v) for v in tokens):
                    if hr_column is not None and len(tokens)==hr_columns:index=int(tokens[0]);value=num(tokens[hr_column])
                    elif len(tokens)==2:index=int(tokens[0]);value=num(tokens[1])
                    else:index=None;value=None
                    if index is not None and value>=0 and np.isfinite(value):hr.append({'mode':index,'huang_rhys':value});hr_rows=True
                elif hr_rows and stripped and not set(stripped)<=set('-= '):hr_active=False
            if re.search(r'WARNING|imaginary|K\s*\*\s*K.*(?:>|large)|not converg|harmonic.*(?:fail|invalid)',line,re.I):warnings.append(line.strip())
            for label,pattern in patterns:
                m=re.search(pattern,line,re.I)
                if m:scalars[label]=num(m[1])
            m=re.search(r'Last element of the correlation function:\s*('+N+r')\s*,\s*('+N+')',line,re.I)
            if m:
                amplitude=abs(complex(num(m[1]),num(m[2])));scalars['correlation_tail_amplitude']=amplitude
                if amplitude>1e-3:warnings.append('Корреляционная функция не затухла до 1e-3: увеличьте MAXTIME и проверьте NPOINTS / форму линии.')
            m=re.search(r'(?:mode\s+(\d+).*?Huang[- ]Rhys\s*(?:factor)?\s*[:=]\s*('+N+'))',line,re.I)
            if m:hr.append({'mode':int(m[1]),'huang_rhys':num(m[2])})
            m=re.search(r'('+N+r')%\s+from FC.*?('+N+r')%\s+from HT',line,re.I)
            if m:rate_parts={'FC_percent':num(m[1]),'HT_percent':num(m[2])}
    if scalars.get('radiative_rate_s-1',0)>0:scalars['radiative_lifetime_s']=1/scalars['radiative_rate_s-1']
    if scalars.get('K_squared',0)>7:warnings.append('K² > 7: гармоническое приближение может быть непригодно.')
    if scalars.get('geometry_rmsd_a',0)>.5:warnings.append('Большой RMSD между поверхностями: проверьте гармоническое приближение.')
    return {'warnings':list(dict.fromkeys(warnings)),'native_scalars':scalars,'native_huang_rhys':hr,'native_rate_contributions':rate_parts,'convergence_checked':'correlation tail printed by ORCA; absence is not proof of convergence'}

def transform(axis,intensity,unit,*,density=False):
    w=np.asarray(axis,float);y=np.asarray(intensity,float)
    if unit=='WN':x=w;j=np.ones_like(w)
    elif unit=='EV':x=w/8065.544005;j=np.full_like(w,8065.544005)
    elif unit=='NM':x=1e7/w;j=1e7/(x*x)
    else:raise InputError('Ось: WN, EV или NM.')
    out=y*j if density else y;order=np.argsort(x);return x[order],out[order]

def frequency_controls(s):
    from dataclasses import replace
    from .molecule_advanced import frequency_lines
    # Excited-state Hessians use native numerical gradients; this is not a
    # change of electronic theory. GS Freq / NumFreq remains independent.
    state=replace(s,frequency_method='numerical',frequency_scale=1.,freq_increment_bohr=s.esd_es_increment_bohr,freq_central_diff=s.esd_es_central_diff,freq_num_trans_invar=s.esd_es_trans_invar)
    out=frequency_lines(state)
    if s.esd_method in ('HHBS','HHAS'):out.insert(-1,' Hybrid_Hess {'+' '.join(str(i-1) for i in numbers(s.esd_hybrid_atoms,'Hybrid Hessian'))+'} end')
    return out
