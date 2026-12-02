"""Optional engine settings. Typed fallback values never force a native keyword."""
KEYWORDS = {
    'scf_convergence','scf_solver','scf_convergence_aid','scf_maxiter','orca_grid','orca_acceleration',
    'opt_convergence','opt_maxiter','opt_coordsys','opt_step','opt_inhess','opt_maxstep','opt_trust',
    'opt_hessian_update','opt_recalc_hess','opt_tol_e','opt_tol_maxg','opt_tol_rmsg','opt_tol_maxd','opt_tol_rmsd',
    'cp_solver','cp_tolerance','cp_maxiter','cp_maxdiis','cp_shift','cp_grid_x','cp_grid_xc','cp_intacc_x','cp_intacc_xc','cp_cosx_alg',
    'chelpg_step_a','chelpg_overage_a','chelpg_radii','mbis_d_convergence','mbis_origin',
    'td_energy_tolerance','td_tolerance','td_maxiter','td_maxdim','td_nguessmat','td_print_threshold','td_nto_threshold','soc_printlevel',
    'excited_min_overlap','excited_energy_window_ev',
    'freq_increment_bohr','freq_qrrho_ref_cm1','freq_cutoff_cm1','freq_temperature_k','freq_pressure_atm',
    'nmr_tau','nmr_printlevel','nmr_j_radius_a','epr_origin','epr_printlevel',
    'esd_temp_k','esd_scaling','esd_tcut_cm1','esd_ifreq','esd_coordsys','esd_delq','esd_geomstep',
    'esd_stepscaling','esd_uffreqerr','esd_uf_dele','esd_printlevel','esd_tdip_scaling'
}

def get(data, key, fallback=None):
    return data.get(key,fallback) if isinstance(data,dict) else getattr(data,key,fallback)

def omitted(data,key):
    if key not in KEYWORDS:return False
    if key in ('td_maxdim','td_maxiter') and get(data,'excited_solver_defaults') and get(data,'calculation')=='excited_opt':
        return False
    if key in ('freq_temperature_k','freq_pressure_atm') and (get(data,'ir_thermochemistry') or get(data,'calculation')=='gibbs'):
        return False
    return key in (get(data,'orca_defaults',()) or ()) or get(data,key,object()) in ('',None)

def mark(data,key,use_default):
    keys=set(data.get('orca_defaults',()))
    (keys.add if use_default else keys.discard)(key)
    data['orca_defaults']=sorted(keys & KEYWORDS)

def visible(data,key,value):
    return '' if omitted(data,key) else value

def clean(settings,fallback):
    keys=settings.orca_defaults
    if not isinstance(keys,(list,tuple)):raise ValueError('Некорректный список параметров ORCA по умолчанию.')
    keys=set(k for k in keys if isinstance(k,str)) & KEYWORDS
    for key in KEYWORDS:
        if getattr(settings,key) in ('',None):keys.add(key)
    settings.orca_defaults=sorted(keys)
    for key in keys:
        if omitted(settings,key) or getattr(settings,key) in ('',None):
            setattr(settings,key,getattr(fallback,key))
