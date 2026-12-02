"""Validated ORCA 6 inputs. Native calculations only; no Python QC emulation."""
import math,re
import numpy as np
from .models import InputError
from .catalog import method_name,basis_name
from .orca_defaults import omitted

def get(settings,key,default=None):return settings.get(key,default) if isinstance(settings,dict) else getattr(settings,key,default)
def token(value):
    value=str(value).strip()
    if not value or not re.fullmatch(r'[A-Za-z0-9_+*().,=/\-]+',value):raise InputError('Недопустимое имя метода/базиса ORCA: '+value)
    return value

def identity(s):
    method=method_name(get(s,'functional','b3lyp/g'))
    if method.endswith('-3c') and method!='r2scan-3c' or method in ('gfn2-xtb','goat'):raise InputError('Этот композитный/поисковый протокол ещё не имеет собственного input contract FGLab; произвольный базис не подставляется.')
    # ORCA's default B3LYP uses VWN5; /G selects VWN3, the traditional
    # Gaussian B3LYP profile. Never equate these frequency calibrations.
    if method in ('gfn-ff','native-gfn2-xtb','native-spgfn2-xtb'):return {'engine':'ORCA','method':method,'basis':'built-in','acceleration':'native','grid':'native','solvent':'gas','solvation_model':'none','composite':True,'geometry_preparation':True}
    if method=='wb97x-d':raise InputError('ORCA не предоставляет прежний ωB97X-D под этим именем. Выберите нативный ωB97X-D3, ωB97X-D3BJ или ωB97X-V явно: это разные функционалы, автоматическая подмена недопустима.')
    aliases={'b3lyp-d3bj':'B3LYP D3BJ','b3lyp/g-d3bj':'B3LYP/G D3BJ','pbe0-d3bj':'PBE0 D3BJ','r2scan-d4':'R2SCAN D4','pbe-d3bj':'PBE D3BJ','svwn':'LDA','m06-l':'M06L','m06-2x':'M062X','wb97x-d3':'wB97X-D3'}
    native=aliases.get(method,token(method))
    if method=='r2scan-3c':
        return {'engine':'ORCA','method':'R2SCAN-3C','basis':'def2-mTZVPP','acceleration':'native','grid':'native','solvent':get(s,'solvent','gas'),'solvation_model':get(s,'solvation_model','cpcm'),'composite':True}
    accel=get(s,'orca_acceleration','rijcosx')
    if accel not in ('none','rijcosx','rij','rijk'):raise InputError('Неизвестный алгоритм RI ORCA.')
    # Pure DFT has no exact exchange; use RI-J rather than COSX.
    pure=method in ('pbe','pbe-d3bj','bp86','blyp','svwn','revpbe','tpss','m06-l','m06l','r2scan','r2scan-d4','rscan','scanfunc','revtpss','b97-d','b97-d3','b97m-v','b97m-d4')
    actual='rij' if accel=='rijcosx' and pure else accel
    return {'engine':'ORCA','method':native,'basis':token(basis_name(get(s,'basis','def2-svp'))),'acceleration':'default' if omitted(s,'orca_acceleration') else actual,'grid':'default' if omitted(s,'orca_grid') else int(get(s,'orca_grid',3 if get(s,'density_grid','fine')=='ultrafine' else 2)),'solvent':get(s,'solvent','gas'),'solvation_model':get(s,'solvation_model','cpcm')}

SCF_CONVERGENCE={'normal':'NormalSCF','strong':'StrongSCF','tight':'TightSCF','verytight':'VeryTightSCF'}
SCF_SOLVERS={'auto':[], 'diis':['NoSOSCF','NoTRAH'], 'soscf':['SOSCF','NoTRAH'], 'trah':['TRAH']}
SCF_AIDS={'normal':'NormalConv','slow':'SlowConv','veryslow':'VerySlowConv'}
def scf_options(s):
    convergence=get(s,'scf_convergence','verytight') or 'normal';solver=get(s,'scf_solver','auto') or 'auto';aid=get(s,'scf_convergence_aid','normal') or 'normal'
    from .models import integer_value
    iterations=None if omitted(s,'scf_maxiter') else integer_value(get(s,'scf_maxiter',300),'Итерации SCF')
    if convergence not in SCF_CONVERGENCE or solver not in SCF_SOLVERS or aid not in SCF_AIDS or iterations is not None and iterations<1:raise InputError('Неверные параметры SCF ORCA.')
    return [option for key,options in (('scf_convergence',[SCF_CONVERGENCE[convergence]]),('scf_convergence_aid',[SCF_AIDS[aid]]),('scf_solver',SCF_SOLVERS[solver])) if not omitted(s,key) for option in options],iterations

SOLVENT_NAMES={'Methylenechloride':'dichloromethane','Tetrahydrofurane':'THF','N-heptane':'heptane','Dimethylsulfoxide':'DMSO'}
def solvation(s):
    solvent=get(s,'solvent','gas')
    if str(solvent).casefold()=='gas':return []
    from .orca_solvents import keyword
    model=get(s,'solvation_model','cpcm')
    solvent=keyword(solvent,model)
    if model=='smd':return ['! SMD('+token(solvent)+')'] if ' ' not in solvent else ['%cpcm', ' smd true', f' SMDsolvent "{solvent}"', 'end']
    if model in ('cpcm','cosmo'):
        native='CPCMC' if model=='cosmo' else 'CPCM'
        if ' ' in solvent:return ['! '+native,'%cpcm',f' solvent "{solvent}"','end']
        return ['! '+native+'('+token(solvent)+')']
    raise InputError('Модель сольватации: CPCM, SMD или COSMO (CPCMC).')

def render(elements,xyz_a,charge,multiplicity,s,resources,*,optimize=False,frequency=False,charges=None,polarizability=False,uv=None,point_charges=False,ghosts=(),constraint=None,plots=None,restart=False,nmr=None,epr=None,esd=None,frequency_extra=None,photo=None):
    from .interaction import checked_state
    elements=list(elements);xyz=np.asarray(xyz_a,float)
    if xyz.shape!=(len(elements),3) or not np.isfinite(xyz).all():raise InputError('Некорректная геометрия ORCA.')
    real=[e for i,e in enumerate(elements) if i not in set(ghosts)]
    checked_state(real,charge,multiplicity,'ORCA')
    m=identity(s);grid=m['grid']
    if m.get('geometry_preparation'):
        from .polymer_native import render as preparation_input
        return preparation_input(elements,xyz,charge,multiplicity,s,resources,optimize,frequency=frequency,charges=charges,polarizability=polarizability,uv=uv,ghosts=ghosts,plots=plots,restart=restart,nmr=nmr,epr=epr,esd=esd,photo=photo)
    if not m.get('composite') and grid not in (1,2,3,'default'):raise InputError('ORCA DEFGRID: 1, 2 или 3.')
    if m.get('composite') and ghosts:raise InputError('R2SCAN-3C уже включает gCP; дополнительный Boys–Bernardi CP в этой модели не применяется.')
    from .molecule_advanced import get as advanced,boolean,vector,geometry_lines,response_lines,frequency_lines,td_lines
    scf_keywords,scf_iterations=scf_options(s)
    keywords=([m['method']] if m.get('composite') else [m['method'],m['basis']]+([] if grid=='default' else ['DEFGRID'+str(grid)]))+scf_keywords+['NoAutoStart','KeepDens']
    if m['acceleration']=='none':keywords+=['NoRI','NOCOSX']
    elif m['acceleration']=='rijcosx':keywords+=['RIJCOSX','def2/J']
    elif m['acceleration']=='rij':keywords+=['RI','def2/J']
    elif m['acceleration']=='rijk':keywords+=['RIJK','def2/JK']
    if multiplicity>1:keywords+=['UHF' if method_name(get(s,'functional',''))=='hf' else 'UKS']
    if optimize:
        from .orca_optimization import NATIVE
        convergence='normal' if omitted(s,'opt_convergence') else get(s,'opt_convergence','normal')
        if convergence not in NATIVE:raise InputError('Неизвестный критерий оптимизации ORCA.')
        keywords+=[NATIVE[convergence][0]]
    if frequency:keywords+=['NumFreq' if get(s,'frequency_method','analytic')=='numerical' else 'Freq']
    if charges=='chelpg':keywords+=['CHELPG']
    if charges=='mbis':keywords+=['MBIS']
    if esd:keywords+=['ESD('+esd['kind'].upper()+')']
    if get(s,'calculation')=='epr' and get(s,'epr_relativistic','none')!='none' and not epr:keywords+=[get(s,'epr_relativistic')]
    if epr:
        if not omitted(s,'epr_soc_operator'):keywords+=[get(s,'epr_soc_operator','SOMF(1X)')]
        if get(s,'epr_relativistic','none')!='none':keywords+=[get(s,'epr_relativistic')]
        if epr.get('zfs') and get(s,'epr_dsoc')=='qro':keywords+=['UNO']
    if restart:keywords+=['MORead','NoIter']
    lines=['! '+' '.join(keywords),f'%pal nprocs {resources["ranks_per_worker"]} end',f'%maxcore {resources["maxcore_mb_per_rank"]}',*([f'%scf MaxIter {scf_iterations} end'] if scf_iterations is not None else []),*solvation(s)]
    if restart:lines+=['%moinp "state.gbw"']
    if optimize:
        lines+=['%geom']
        if not omitted(s,'opt_maxiter'):lines.append(f' MaxIter {int(get(s,"opt_maxiter",100))}')
        geometry=geometry_lines(s)
        if point_charges:geometry=[line for line in geometry if not line.startswith(' coordsys')]+[' coordsys cartesian',' ProjectTR false']
        lines+=geometry
        from .geometry_constraints import parse as parse_constraints,lines as constraint_lines
        restrictions=parse_constraints(get(s,'geometry_constraints','[]'),len(elements))
        if constraint:
            ids,value=constraint;kind={2:'B',3:'A',4:'D'}.get(len(ids))
            if kind is None:raise InputError('Ограничение ORCA: 2, 3 или 4 атома.')
            restrictions.append({'type':kind,'atoms':list(ids),'value':float(value)})
        if restrictions:lines+=[' Constraints',*constraint_lines(restrictions),' end']
        if lines[-1]=='%geom':lines.pop()
        else:lines+=['end']
    if frequency:lines+=frequency_lines(s)
    if charges=='chelpg':
        options=[line for key,line in [('chelpg_step_a',f' Grid {float(get(s,"chelpg_step_a",.3) or .3):.9g}'),('chelpg_overage_a',f' RMax {float(get(s,"chelpg_overage_a",2.8) or 2.8):.9g}'),('chelpg_radii',' VDWRADII '+advanced(s,'chelpg_radii'))] if not omitted(s,key)]
        if boolean(s,'chelpg_dipole')=='true':options.append(' DIPOLE true')
        if options:lines+=['%chelpg',*options,'end']
    method_start=len(lines)
    if charges=='mbis':
        if not omitted(s,'mbis_d_convergence'):lines.append(f' MBIS_CHARGETHRESH {float(get(s,"mbis_d_convergence",1e-8)):.9g}')
        if boolean(s,'mbis_largeprint')=='true':lines.append(' MBIS_LARGEPRINT true')
        if not omitted(s,'mbis_origin'):lines.append(' MBIS_ORIGIN_MULT '+advanced(s,'mbis_origin'))
        if not omitted(s,'mbis_origin') and advanced(s,'mbis_origin')=='CenterXYZ':lines.append(' MBIS_ORIMULT_XYZ '+','.join(f'{v:.12g}' for v in vector(advanced(s,'mbis_origin_xyz'))))
    if frequency or polarizability or esd or photo:lines+=response_lines(s)
    if len(lines)>method_start:
        lines.insert(method_start,'%method');lines.append('end')
    lines+=['%elprop Origin 0,0,0 Dipole true Quadrupole true'+(' Polar true' if polarizability or frequency and advanced(s,'ir_raman') else '')+' end']
    # Keep one-electron charges available. ORCA's default print level may
    # enable bond-order analysis, so disable those flags explicitly.
    lines+=['%output JSONPropFile true Print[P_Mulliken] 1 Print[P_Loewdin] 1 Print[P_Mayer] 0 Print[P_BondOrder_L] 0 Print[P_BondOrder_M] 0 Print[P_FragBondOrder_L] 0 Print[P_FragBondOrder_M] 0 end']
    if uv:
        spin,count=uv;lines+=['%tddft',f' nroots {int(count)}',f' triplets {"true" if spin=="triplet" else "false"}',f' TDA {str(bool(get(s,"tda",False))).lower()}',*([f' MaxIter {int(get(s,"td_maxiter",100))}'] if not omitted(s,'td_maxiter') else []),*([f' RTol {float(get(s,"td_tolerance",1e-5)):.9g}'] if not omitted(s,'td_tolerance') else []),*td_lines(s),*__import__('fglab_core.molecule_spectroscopy',fromlist=['td_extra']).td_extra(s),'end']
    if frequency_extra:lines+=frequency_extra
    if esd:
        from .orca_esd import lines as esd_lines
        lines+=esd_lines(s,esd)
    if point_charges:lines+=['%pointcharges "environment.pc"']
    if plots:lines+=plots
    lines+=[f'* xyz {int(charge)} {int(multiplicity)}']
    ghosts=set(ghosts)
    for i,(element,r) in enumerate(zip(elements,xyz)):
        if not re.fullmatch('[A-Z][a-z]?',element):raise InputError('Некорректный элемент ORCA.')
        lines.append(element+(' :' if i in ghosts else '')+' '+' '.join(f'{v:.12f}' for v in r))
    lines+=['*']
    if nmr:
        from .molecule_spectroscopy import nmr_lines
        lines+=nmr_lines(s,**nmr)
    if epr:
        from .orca_epr import lines as epr_lines
        lines+=epr_lines(s,elements,epr)
    text='\n'.join(lines+[''])
    if photo:
        from .photophysics_orca import extend_input
        text=extend_input(text,s,photo)
    return text
