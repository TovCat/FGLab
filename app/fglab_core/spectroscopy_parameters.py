"""Typed contracts for native ESD/EPR and independent experimental settings."""
import json,math,re
from .models import InputError,integer_value
DEFAULTS={
 'esd_spectrum':'both','esd_method':'VG','esd_states':'1','esd_fluor_root':1,'esd_roots':5,'esd_doht':False,'esd_usej':False,'esd_samefreq':True,'esd_temp_k':298.15,'esd_scaling':1.,'esd_tcut_cm1':100.,'esd_ifreq':'LEAVE','esd_coordsys':'INT','esd_modes':'','esd_mode_action':'LEAVE','esd_single_modes':'',
 'esd_lines':'LORENTZ','esd_lorentz_fwhm_cm1':100.,'esd_gauss_fwhm_cm1':588.705,'esd_min_cm1':1000.,'esd_max_cm1':50000.,'esd_resolution_cm1':1.,'esd_auto_grid':True,'esd_npoints':131072,'esd_maxtime_au':12000.,'esd_unit':'WN',
 'esd_es_increment_bohr':.005,'esd_es_central_diff':True,'esd_es_trans_invar':True,
 'esd_fastder':True,'esd_centraldiff':True,'esd_stda':False,'esd_delq':.01,'esd_approxaden':False,'esd_geomstep':'AUGHESS','esd_stepscaling':1.,'esd_uffreqerr':.2,'esd_uf_dele':.0001,'esd_writehess':False,'esd_convder':False,'esd_useb':True,'esd_hybrid_atoms':'','esd_stepconstr':'','esd_printlevel':3,'esd_printvib':False,'esd_reuse':True,
 'esd_custom_dele':False,'esd_dele_cm1':20000.,'esd_custom_tdip':False,'esd_tdip_au':'0 0 0','esd_tdip_scaling':1.,'esd_allow_gs_imaginary':False,'esd_imaginary_tol_cm1':20.,'esd_gs_optimize':True,
 'epr_gtensor':True,'epr_hfc':True,'epr_spin_density':False,'epr_zfs':False,'epr_nuclei_mode':'all','epr_elements':'H C N O F P S Si B Cl Br Al Na Mg Cu','epr_atoms':'','epr_isotopes':'{}','epr_atom_isotopes':'{}','epr_aiso':True,'epr_adip':True,'epr_aorb':False,'epr_hfc_own':False,'epr_hfc_functional':'pbe0','epr_hfc_basis':'def2-tzvp',
 'epr_origin':'GIAO','epr_print_contributions':False,'epr_soc2el':False,'epr_soc_operator':'SOMF(1X)','epr_relativistic':'none','epr_dtensor':'ssandso','epr_dss':'uno','epr_dsoc':'cp','epr_printlevel':2,'epr_spin_contamination_tol':.1,'epr_spin_spacing_a':.18,
 'epr_frequency_ghz':9.5,'epr_field_center_mt':0.,'epr_field_width_mt':20.,'epr_points':4096,'epr_linewidth_mt':.1,'epr_line_shape':'lorentzian','epr_derivative':True,'epr_normalize':True,'epr_vertical_scale':1.,'epr_sample':'major','epr_enrichment':'{}','epr_equivalence':'auto','epr_equiv_groups':'','epr_line_merge_mhz':.000001,'epr_max_lines':100000,
}
METHODS={'VG':'VG: гессиан S₀, один шаг и равные частоты; быстрый скрининг','VGFC':'VGFC: VG и приближённая адиабатическая энергия','AHAS':'AHAS: шаг по S₀-гессиану, затем ES-гессиан; средняя стоимость','AH':'AH: полная ES-оптимизация и два гессиана; высокая стоимость','VH':'VH: ES-гессиан на S₀-геометрии, затем шаг','HHBS':'HHBS: гибридный гессиан до шага','HHAS':'HHAS: гибридный гессиан после шага','UFBS':'UFBS: обновление частот до шага','UFAS':'UFAS: обновление частот после шага'}

def numbers(text,title,minimum=1,maximum=None):
    try:ids=[int(v) for v in re.split(r'[\s,;]+',str(text).strip()) if v]
    except ValueError:raise InputError(title+': целые номера через пробел или запятую.')
    if len(set(ids))!=len(ids) or any(i<minimum or maximum is not None and i>maximum for i in ids):raise InputError(title+': неверные или повторные номера.')
    return ids

def object_json(text,title):
    try:value=json.loads(text)
    except (ValueError,TypeError):raise InputError(title+': нужен JSON-объект.')
    if not isinstance(value,dict):raise InputError(title+': нужен JSON-объект.')
    return value

def validate(s,molecule):
    active={k for k in DEFAULTS if k.startswith('esd_')} if s.calculation in ('vibronic','photophysics') else {k for k in DEFAULTS if k.startswith('epr_')} if s.calculation=='epr' else set()
    if s.calculation in ('vibronic','photophysics'):
        if s.esd_auto_grid:active.difference_update(('esd_npoints','esd_maxtime_au'))
        if not s.esd_custom_dele:active.discard('esd_dele_cm1')
        if not s.esd_custom_tdip:active.discard('esd_tdip_au')
        if s.esd_method not in ('HHBS','HHAS'):active.discard('esd_hybrid_atoms')
    for key,default in DEFAULTS.items():
        value=getattr(s,key) if key in active else default
        if isinstance(default,bool):
            if not isinstance(value,bool):raise InputError(key+': true/false.')
        elif isinstance(default,int):value=integer_value(value,key)
        elif isinstance(default,float):
            value=float(value)
            if not math.isfinite(value):raise InputError(key+': конечное число.')
        else:value=str(value).strip()
        setattr(s,key,value)
    if s.calculation in ('vibronic','photophysics'):
        if s.calculation=='vibronic':s.td_cpcmeq=True # Native ESD uses equilibrium response; Photo validates its model explicitly.
        if len(molecule.elements)<2:raise InputError('Для вибронного спектра нужны колебательные степени свободы молекулы.')
        if not s.freq_project_tr:raise InputError('ESD требует ProjectTR: трансляции и вращения не являются вибрационными модами.')
        if s.multiplicity!=1:raise InputError('Вибронные ABS/FLUOR требуют закрытого синглетного референса.')
        from .molecule_spectroscopy import double_hybrid
        if double_hybrid(s.functional):raise InputError('Этот ESD-сценарий использует HF/TDDFT без double-hybrid; модель не подменяется.')
        if s.esd_spectrum not in ('abs','fluor','both') or s.esd_method not in METHODS:raise InputError('Выберите вид спектра и метод ESD.')
        roots=numbers(s.esd_states,'ESD STATES',1,s.esd_roots)
        if s.esd_spectrum in ('abs','both') and not roots:raise InputError('Выберите хотя бы один корень поглощения.')
        if not 1<=s.esd_fluor_root<=s.esd_roots:raise InputError('FLUOR root должен быть в пределах NRoots.')
        if s.esd_samefreq and s.esd_usej:raise InputError('SAMEFREQ использует J=1; снимите SAMEFREQ для вращений Душинского.')
        if s.esd_method in ('VG','VGFC') and (s.esd_usej or not s.esd_samefreq):raise InputError('VG/VGFC используют равные частоты и единичную J; выберите другой PES-метод для полного смешивания мод.')
        if s.esd_stda and (not s.esd_doht or s.functional.lower() in ('hf','pbe','bp86','blyp','r2scan')):raise InputError('sTDA derivatives требуют DOHT и совместимого гибридного функционала.')
        if s.esd_coordsys not in ('INT','CART','WINT','FCWL','FCWS') or s.esd_ifreq not in ('LEAVE','REMOVE','POSITIVE'):raise InputError('Выберите координаты / обработку мнимых частот ESD.')
        if s.esd_lines not in ('DELTA','LORENTZ','GAUSS','VOIGT') or s.esd_unit not in ('WN','EV','NM'):raise InputError('Неизвестный спектральный формат ESD.')
        if s.esd_roots<1 or s.esd_printlevel<0 or s.esd_imaginary_tol_cm1<0:raise InputError('ESD: NRoots ≥1, PRINTLEVEL и допуск мнимых частот ≥0.')
        if s.esd_temp_k<0 or s.esd_min_cm1<=0 or s.esd_max_cm1<=s.esd_min_cm1:raise InputError('ESD: T ≥ 0 K, положительный возрастающий диапазон cm⁻¹.')
        for key in ('esd_es_increment_bohr','esd_resolution_cm1','esd_scaling','esd_delq','esd_stepscaling','esd_uffreqerr','esd_uf_dele','esd_maxtime_au','esd_tdip_scaling'):
            if getattr(s,key)<=0:raise InputError(key+': положительное значение.')
        if s.esd_lorentz_fwhm_cm1<0 or s.esd_gauss_fwhm_cm1<0 or s.esd_tcut_cm1<0:raise InputError('ESD: ширина/отсечка неотрицательны.')
        if s.esd_geomstep not in ('QN','AUGHESS') or s.esd_mode_action not in ('LEAVE','REMOVE'):raise InputError('Неизвестная ESD-опция.')
        if s.esd_npoints<16 or s.esd_npoints&(s.esd_npoints-1):raise InputError('ESD NPOINTS должен быть степенью 2, не меньше 16.')
        for key in ('esd_modes','esd_single_modes'):numbers(getattr(s,key),key,1,3*len(molecule.elements))
        if s.esd_modes and s.esd_single_modes:raise InputError('Выберите MODELIST или SINGLEMODE, не оба.')
        if s.esd_method.startswith('HH') and not numbers(s.esd_hybrid_atoms,'Hybrid Hessian атомы',1,len(molecule.elements)):raise InputError('Выберите атомы гибридного гессиана.')
        numbers(s.esd_stepconstr,'Фиксированные атомы шага',1,len(molecule.elements))
        if s.esd_custom_dele and s.esd_dele_cm1<=0:raise InputError('Пользовательский DELE должен быть положительным, cm⁻¹.')
        if s.esd_custom_tdip:
            try:a=[float(v) for v in re.split(r'[\s,]+',s.esd_tdip_au)]
            except ValueError:raise InputError('TDIP: три вещественных или шесть Re/Im компонент, a.u.')
            if len(a) not in (3,6) or not all(math.isfinite(v) for v in a):raise InputError('TDIP: 3 или 6 конечных компонент.')
            if s.esd_doht:raise InputError('Пользовательский TDIP в этом workflow доступен только для FC-only; HT-производные должны соответствовать нативному диполю.')
        if not 0<float(s.excited_min_overlap)<=1 or float(s.excited_energy_window_ev)<=0:raise InputError('AH root following: overlap в (0,1], энергетическое окно >0 eV.')
        if s.calculation=='vibronic':s.singlets=s.esd_roots;s.triplets=0
    if s.calculation=='epr':
        if s.multiplicity<2:raise InputError('ЭПР требует открытой оболочки. Выберите физически допустимую мультиплетность; дублет автоматически не навязывается.')
        from .molecule_spectroscopy import double_hybrid
        if double_hybrid(s.functional) or s.epr_hfc_own and double_hybrid(s.epr_hfc_functional):raise InputError('Этот EPR workflow поддерживает HF/DFT без коррелированных/double-hybrid response.')
        if not any((s.epr_gtensor,s.epr_hfc,s.epr_zfs,s.epr_spin_density)):raise InputError('Выберите магнитное свойство или спиновую плотность.')
        if s.epr_printlevel<0 or s.epr_spin_contamination_tol<0 or s.epr_spin_spacing_a<=0:raise InputError('ЭПР: PRINTLEVEL и допуск S² ≥0, шаг CUBE >0.')
        if s.epr_zfs and s.multiplicity<3:raise InputError('ZFS недоступен при S=1/2.')
        if s.epr_origin not in ('GIAO','CenterOfMass','CenterOfElCharge','CenterOfNucCharge','CenterOfSpinDens'):raise InputError('Неизвестный gauge origin.')
        if s.epr_relativistic not in ('none','ZORA','DKH2','X2C') or s.epr_soc_operator not in ('SOMF(1X)','RI-SOMF(1X)','SOMF(4X)'):raise InputError('Выберите нативные релятивистские/SOC параметры.')
        if s.epr_relativistic!='none' and not any(t in s.basis.lower() for t in ('zora','dkh','x2c','sarc')):raise InputError('Релятивистский EPR требует явно согласованного базиса; автоматическая подмена базиса не выполняется.')
        if s.epr_dtensor not in ('ss','so','ssandso') or s.epr_dss not in ('direct','uno') or s.epr_dsoc not in ('cp','qro','pk','cvw'):raise InputError('Неизвестная модель ZFS.')
        if s.epr_hfc and not any((s.epr_aiso,s.epr_adip,s.epr_aorb)):raise InputError('Выберите AISO, ADIP или AORB.')
        if s.epr_zfs and s.epr_dsoc=='pk':
            from .orca_input import identity
            if identity(s)['acceleration']!='rij':raise InputError('DSOC PK определён для чистых функционалов; используйте CP для гибридов.')
        for basis in ([s.basis,s.epr_hfc_basis] if s.epr_hfc_own else [s.basis]):
            if 'epr-' in basis.lower() and any(e not in ('H','B','C','N','O','F') for e in molecule.elements):raise InputError('EPR-II/III ограничены H,B,C,N,O,F; выберите базис для всех элементов явно.')
        from .orca_epr import nuclei
        if s.epr_hfc:nuclei(s,molecule.elements)
        from .orca_input import identity
        if s.epr_hfc_own and s.epr_relativistic!='none' and not any(t in s.epr_hfc_basis.lower() for t in ('zora','dkh','x2c','sarc')):raise InputError('Отдельный HFC-базис должен быть согласован с релятивистским Hamiltonian.')
        if s.epr_hfc_own:identity(dict(s.to_dict(),functional=s.epr_hfc_functional,basis=s.epr_hfc_basis))
        if s.epr_frequency_ghz<=0 or s.epr_field_width_mt<=0 or s.epr_linewidth_mt<=0 or s.epr_points<64 or s.epr_max_lines<1:raise InputError('ЭПР: положительные частота, ширины и количество линий; сетка ≥64.')
        if s.epr_sample not in ('major','natural','custom') or s.epr_line_shape not in ('lorentzian','gaussian') or s.epr_equivalence not in ('auto','manual','none'):raise InputError('Неизвестная экспериментальная модель ЭПР.')
        if s.epr_line_merge_mhz<=0:raise InputError('Допуск слияния линий должен быть положительным.')
        object_json(s.epr_enrichment,'Изотопное обогащение')
