"""Validated ORCA property/optimizer controls. Defaults preserve native workflows."""
import math,re
from .models import InputError,integer_value
from .orca_defaults import omitted
DEFAULTS={
 'chelpg_radii':'BW','chelpg_dipole':False,'mbis_largeprint':False,'mbis_origin':'CenterOfEachAtom','mbis_origin_xyz':'0 0 0',
 'td_energy_tolerance':1e-6,'td_maxdim':5,'td_nguessmat':512,'td_print_threshold':.01,'td_nto':False,'td_nto_states':'','td_nto_threshold':1e-4,'td_lrcpcm':True,'td_cpcmeq':False,'td_ewin_custom':False,'td_ewin_min':-3.,'td_ewin_max':3.,
 'freq_increment_bohr':.005,'freq_central_diff':True,'freq_project_tr':True,'freq_trans_invar':True,'freq_num_trans_invar':True,'freq_quasirrho':False,'freq_qrrho_ref_cm1':100.,'freq_cutoff_cm1':1.,'freq_temperature_k':298.15,'freq_pressure_atm':.986923266716,'ir_raman':False,
 'cp_custom':False,'cp_solver':'Pople','cp_tolerance':1e-3,'cp_maxiter':128,'cp_maxdiis':12,'cp_shift':.3,'cp_grid_x':1,'cp_grid_xc':1,'cp_intacc_x':3.067,'cp_intacc_xc':3.467,'cp_cosx_alg':0,
 'cycle_carriers':'both','hr_soft_mode_cm1':1.,
 'pes_custom_start':False,'pes_start_value':0.,'pes_use_end':False,'pes_end_value':180.,'pes_reuse_previous':True,'pes_tolerance':0.,
 'opt_coordsys':'redundant','opt_step':'rfo','opt_cartfallback':True,'opt_inhess':'default','opt_maxstep':.3,'opt_trust':-.3,'opt_calc_hess':False,'opt_recalc_hess':0,'opt_hessian_update':'BFGS','opt_custom_tolerances':False,'opt_tol_e':5e-6,'opt_tol_maxg':3e-4,'opt_tol_rmsg':1e-4,'opt_tol_maxd':4e-3,'opt_tol_rmsd':2e-3,
}
OPT_KEYS=tuple(k for k in DEFAULTS if k.startswith('opt_'))
CP_KEYS=tuple(k for k in DEFAULTS if k.startswith('cp_'))
FREQ_KEYS=tuple(k for k in DEFAULTS if k.startswith('freq_'))

def get(s,key):return s.get(key,DEFAULTS[key]) if isinstance(s,dict) else getattr(s,key,DEFAULTS[key])
def boolean(s,key):
    value=get(s,key)
    if not isinstance(value,bool):raise InputError(key+': требуется true/false.')
    return 'true' if value else 'false'
def vector(text):
    try:value=[float(v) for v in re.split(r'[\s,;]+',str(text).strip())]
    except ValueError:raise InputError('Начало координат MBIS: три числа в Å.')
    if len(value)!=3 or not all(math.isfinite(v) for v in value):raise InputError('Начало координат MBIS: три конечных числа в Å.')
    return value

def validate(s):
    # All controls remain typed in result snapshots, including disabled defaults.
    active=set()
    if s.calculation=='charges':
        if s.charge_method=='chelpg':active.update(k for k in DEFAULTS if k.startswith('chelpg_'))
        if s.charge_method=='mbis':active.update(k for k in DEFAULTS if k.startswith('mbis_'))
    if s.calculation in ('uv','excited_opt','vibronic','photophysics'):active.update(k for k in DEFAULTS if k.startswith('td_'))
    frequencies=s.calculation in ('ir','gibbs','vibronic','photophysics') or s.calculation=='reorganization' and s.reorganization_method=='huang_rhys'
    if frequencies:active.update(FREQ_KEYS)
    if s.calculation=='ir':active.add('ir_raman')
    if frequencies or s.calculation in ('polarizability','nmr','epr'):active.update(CP_KEYS)
    if s.calculation in ('ip_ea','reorganization'):active.add('cycle_carriers')
    if s.calculation=='reorganization' and s.reorganization_method=='huang_rhys':active.add('hr_soft_mode_cm1')
    if s.calculation=='pes':active.update(k for k in DEFAULTS if k.startswith('pes_'))
    if s.optimize or s.calculation=='vibronic' or s.calculation=='pes' and s.pes_relaxed:active.update(OPT_KEYS)
    if not get(s,'mbis_largeprint'):active.difference_update(('mbis_origin','mbis_origin_xyz'))
    if get(s,'mbis_origin')!='CenterXYZ':active.discard('mbis_origin_xyz')
    if s.frequency_method!='numerical':active.difference_update(('freq_increment_bohr','freq_central_diff','freq_num_trans_invar'))
    if not get(s,'freq_quasirrho'):active.discard('freq_qrrho_ref_cm1')
    if not get(s,'cp_custom'):active.difference_update(k for k in CP_KEYS if k!='cp_custom')
    if not get(s,'opt_custom_tolerances'):active.difference_update(k for k in OPT_KEYS if k.startswith('opt_tol_'))
    if not get(s,'td_nto'):active.difference_update(('td_nto_states','td_nto_threshold'))
    if not get(s,'td_ewin_custom'):active.difference_update(('td_ewin_min','td_ewin_max'))
    if not get(s,'pes_custom_start'):active.discard('pes_start_value')
    if not get(s,'pes_use_end'):active.discard('pes_end_value')
    for key,default in DEFAULTS.items():
        value=get(s,key) if key in active else default
        if isinstance(default,bool):
            if not isinstance(value,bool):raise InputError(key+': требуется true/false.')
        elif isinstance(default,int):value=integer_value(value,key)
        elif isinstance(default,float):
            value=float(value)
            if not math.isfinite(value):raise InputError(key+': требуется конечное число.')
        else:value=str(value).strip()
        setattr(s,key,value)
    enums={'chelpg_radii':('BW','COSMO'),'mbis_origin':('CenterOfEachAtom','CenterOfCoords','CenterOfMass','CenterOfNucCharge','CenterXYZ'),'cp_solver':('Pople','DIIS','CG'),'cycle_carriers':('both','hole','electron'),'opt_coordsys':('redundant','cartesian'),'opt_step':('rfo','qn'),'opt_inhess':('default','unit','Lindh','Almloef','Swart','Schlegel'),'opt_hessian_update':('BFGS','Powell')}
    for key,choices in enums.items():
        if getattr(s,key) not in choices:raise InputError('Неизвестный параметр '+key+'.')
    positive=('td_energy_tolerance','td_maxdim','td_nguessmat','td_nto_threshold','freq_increment_bohr','freq_qrrho_ref_cm1','freq_temperature_k','freq_pressure_atm','cp_tolerance','cp_maxiter','cp_maxdiis','cp_grid_x','cp_grid_xc','cp_intacc_x','cp_intacc_xc','opt_maxstep','opt_tol_e','opt_tol_maxg','opt_tol_rmsg','opt_tol_maxd','opt_tol_rmsd')
    for key in positive:
        if getattr(s,key)<=0:raise InputError(key+': значение должно быть положительным.')
    for key in ('td_print_threshold','freq_cutoff_cm1','cp_shift','hr_soft_mode_cm1','pes_tolerance','opt_recalc_hess'):
        if getattr(s,key)<0:raise InputError(key+': значение должно быть неотрицательным.')
    if s.cp_cosx_alg not in (0,1,2):raise InputError('CP-SCF COSX: 0, 1 или 2.')
    if s.opt_trust==0:raise InputError('Радиус Trust ORCA должен быть ненулевым.')
    if s.td_ewin_min>=s.td_ewin_max:raise InputError('Нижняя граница окна TD должна быть меньше верхней.')
    if s.mbis_origin=='CenterXYZ':vector(s.mbis_origin_xyz)
    if s.td_nto_states:
        try:states=[integer_value(v,'NTO state') for v in re.split(r'[\s,;]+',s.td_nto_states)]
        except ValueError:raise InputError('NTO: номера состояний через пробел или запятую.')
        if len(set(states))!=len(states) or min(states)<1 or max(states)>max(int(s.singlets),int(s.triplets)):raise InputError('NTO: различные номера в пределах запрошенных состояний.')
        s.td_nto_states=','.join(map(str,states))
    if s.opt_coordsys=='cartesian' and s.opt_inhess=='Lindh':raise InputError('Модель Lindh требует внутренних координат.')
    if s.calculation=='pes' and s.pes_relaxed and s.opt_coordsys=='cartesian':raise InputError('PES B/A/D constraints требуют внутренних координат ORCA.')
    if s.calculation=='ir' and s.ir_thermochemistry or s.calculation=='gibbs':
        if not math.isclose(s.freq_temperature_k,298.15,abs_tol=1e-8) or not math.isclose(s.freq_pressure_atm,.986923266716,abs_tol=1e-8):raise InputError('ΔG° образования с JANAF: 298.15 K и 1 бар (0.986923266716 атм).')
        if not s.freq_project_tr:raise InputError('Для газового цикла образования требуется ProjectTR.')
    if s.calculation=='reorganization' and s.reorganization_method=='huang_rhys' and not s.freq_project_tr:raise InputError('Huang–Rhys: требуется удаление трансляций и вращений (ProjectTR).')
    return s

def geometry_lines(s):
    out=[f' cartfallback {boolean(s,"opt_cartfallback")}']
    for key,native in [('opt_coordsys','coordsys'),('opt_step','Step'),('opt_maxstep','MaxStep'),('opt_trust','Trust'),('opt_hessian_update','Update')]:
        if not omitted(s,key):out.append(f' {native} {get(s,key)}')
    if not omitted(s,'opt_inhess') and get(s,'opt_inhess')!='default':out.append(' InHess '+get(s,'opt_inhess'))
    if get(s,'opt_calc_hess'):out.append(' Calc_Hess true')
    if not omitted(s,'opt_recalc_hess') and int(get(s,'opt_recalc_hess')):out.append(f' Recalc_Hess {int(get(s,"opt_recalc_hess"))}')
    if get(s,'opt_custom_tolerances'):
        for key,native in [('opt_tol_e','TolE'),('opt_tol_maxg','TolMaxG'),('opt_tol_rmsg','TolRMSG'),('opt_tol_maxd','TolMaxD'),('opt_tol_rmsd','TolRMSD')]:
            if not omitted(s,key):out.append(f' {native} {float(get(s,key)):.12g}')
    return out

def response_lines(s):
    if not get(s,'cp_custom'):return []
    mapping={'cp_solver':'Z_Solver','cp_tolerance':'Z_Tol','cp_maxiter':'Z_MaxIter','cp_maxdiis':'Z_MaxDIIS','cp_shift':'Z_Shift','cp_grid_x':'Z_GridX','cp_grid_xc':'Z_GridXC','cp_intacc_x':'Z_IntAccX','cp_intacc_xc':'Z_IntAccXC','cp_cosx_alg':'Z_COSX_Alg'}
    return [f' {native} {get(s,key)}' for key,native in mapping.items() if not omitted(s,key)]

def frequency_lines(s):
    from .frequency_scaling import native_scale
    mode=s.get('frequency_scale_mode','') if isinstance(s,dict) else getattr(s,'frequency_scale_mode','')
    out=['%freq']
    if mode!='off':out.append(f' ScalFreq {native_scale(s):.12g}')
    for key,native in [('freq_quasirrho','QuasiRRHO'),('freq_project_tr','ProjectTR'),('freq_trans_invar','TransInvar')]:out.append(f' {native} {boolean(s,key)}')
    for key,native in [('freq_temperature_k','Temp'),('freq_pressure_atm','Pressure'),('freq_qrrho_ref_cm1','QRRHORefFreq'),('freq_cutoff_cm1','CutOffFreq')]:
        if not omitted(s,key):out.append(f' {native} {float(get(s,key)):.12g}')
    method=s.get('frequency_method','analytic') if isinstance(s,dict) else getattr(s,'frequency_method','analytic')
    if method=='numerical':
        if not omitted(s,'freq_increment_bohr'):out.append(f' Increment {float(get(s,"freq_increment_bohr")):.12g}')
        out.extend([f' CentralDiff {boolean(s,"freq_central_diff")}',f' NumHessTransInvar {boolean(s,"freq_num_trans_invar")}'])
    return out+['end']

def td_lines(s):
    out=[]
    for key,native in [('td_energy_tolerance','ETol'),('td_maxdim','MaxDim'),('td_nguessmat','NGuessMat'),('td_print_threshold','TPrint')]:
        if not omitted(s,key):out.append(f' {native} {get(s,key)}')
    out.append(' DoNTO '+boolean(s,'td_nto'))
    if get(s,'td_nto'):
        if not omitted(s,'td_nto_threshold'):out.append(f' NTOThresh {float(get(s,"td_nto_threshold")):.12g}')
        if get(s,'td_nto_states'):out.append(' NTOStates '+get(s,'td_nto_states'))
    if get(s,'td_ewin_custom'):out.append(f' EWin {float(get(s,"td_ewin_min")):.12g},{float(get(s,"td_ewin_max")):.12g}')
    solvent=s.get('solvent','gas') if isinstance(s,dict) else getattr(s,'solvent','gas')
    if solvent!='gas':out.extend([' LRCPCM '+boolean(s,'td_lrcpcm'),' CPCMEQ '+boolean(s,'td_cpcmeq')])
    return out
