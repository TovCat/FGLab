"""Stdlib-only single-molecule settings; quantum modules load in workers."""
from dataclasses import dataclass,asdict,field
from pathlib import Path
import math,os
from .models import InputError,integer_value

CALCULATIONS={'photophysics':'Фотофизика','vibronic':'Вибронные спектры','epr':'ЭПР','nmr':'ЯМР-спектр','excited_opt':'Оптимизация возбуждённого состояния','charges':'Заряды','orbitals':'Орбитали','uv':'УФ-спектр','gibbs':'Энергия Гиббса образования','pes':'Скан PES','ir':'ИК-спектр','ip_ea':'Потенциал ионизации и сродство к электрону','polarizability':'Поляризуемость','reorganization':'Энергия реорганизации'}
UV_FUNCTIONALS=('pbe0','b3lyp','pbe','cam-b3lyp','wb97x','hf')
SOLVENTS={'gas':'Газовая фаза', 'Water':'Вода', 'Methanol':'Метанол', 'Ethanol':'Этанол',
         'Acetonitrile':'Ацетонитрил', 'Dimethylsulfoxide':'ДМСО', 'Acetone':'Ацетон',
         'Methylenechloride':'Дихлорметан', 'Chloroform':'Хлороформ', 'Tetrahydrofurane':'ТГФ',
         'Toluene':'Толуол', 'Benzene':'Бензол', 'Cyclohexane':'Циклогексан', 'N-heptane':'н-Гептан'}
MOLECULE_FILETYPES=[('FGEOM, CIF, XYZ, MOL2, MOL/SDF V2000','*.fgeom *.cif *.xyz *.mol2 *.mol *.sdf'),
                   ('Кристаллографический CIF','*.cif'),('Координаты XYZ','*.xyz'),
                   ('Tripos MOL2','*.mol2'),('MDL MOL / SDF (V2000)','*.mol *.sdf'),('Все файлы','*.*')]

@dataclass
class MoleculeSettings:
    calculation:str='charges'
    geometry_constraints:str='[]'
    functional:str='B3LYP/G'
    basis:str='Def2TZVP'
    charge:int=0
    multiplicity:int=1
    cores:int=2
    memory_gb:float=2.
    memory_per_core_mb:float=512
    scf_storage:str='disk'
    scf_convergence:str='verytight'
    scf_maxiter:int=300
    scf_solver:str='auto'
    scf_convergence_aid:str='normal'
    orca_acceleration:str='rijcosx'
    orca_grid:int=2
    solvation_model:str='cpcm'
    charge_method:str='chelpg'
    mbis_d_convergence:float=1e-8
    chelpg_step_a:float=.3
    chelpg_overage_a:float=2.8
    optimize_geometry:bool|None=None
    project_root:str=''
    optimize_uv:bool=False
    opt_maxiter:int=100
    opt_convergence:str='normal'
    singlets:int=10
    triplets:int=0
    tda:bool=False
    td_maxiter:int=100
    td_tolerance:float=1e-5
    broadening_ev:float=.15
    density_grid:str='fine'
    solvent:str='gas'
    pes_atoms:str=''
    pes_steps:int=18
    pes_step:float=10.
    pes_coordinate:str='dihedral'
    pes_relaxed:bool=True
    reorganization_method:str='four_point'
    embedding_cif:str=''
    embedding_block:str=''
    embedding_central:int=0
    embedding_cutoff_a:float=8.
    embedding_charge_method:str='chelpg'
    cation_multiplicity:int=2
    anion_multiplicity:int=2
    adiabatic:bool=False
    field_step_au:float=.001
    frequency_scale:float=1.
    frequency_scale_auto:bool=True
    frequency_scale_mode:str=''
    thermochemistry_scale:float=1.
    frequency_method:str='analytic'
    ir_thermochemistry:bool=False
    symmetry_number:int=0
    electronic_degeneracy:int=0
    chelpg_radii:str='BW'
    chelpg_dipole:bool=False
    mbis_largeprint:bool=False
    mbis_origin:str='CenterOfEachAtom'
    mbis_origin_xyz:str='0 0 0'
    td_energy_tolerance:float=1e-06
    td_maxdim:int=5
    td_nguessmat:int=512
    td_print_threshold:float=0.01
    td_nto:bool=False
    td_nto_states:str=''
    td_nto_threshold:float=0.0001
    td_lrcpcm:bool=True
    td_cpcmeq:bool=False
    td_ewin_custom:bool=False
    td_ewin_min:float=-3.0
    td_ewin_max:float=3.0
    freq_increment_bohr:float=0.005
    freq_central_diff:bool=True
    freq_project_tr:bool=True
    freq_trans_invar:bool=True
    freq_num_trans_invar:bool=True
    freq_quasirrho:bool=False
    freq_qrrho_ref_cm1:float=100.0
    freq_cutoff_cm1:float=1.0
    freq_temperature_k:float=298.15
    freq_pressure_atm:float=0.986923266716
    ir_raman:bool=False
    cp_custom:bool=False
    cp_solver:str='Pople'
    cp_tolerance:float=0.001
    cp_maxiter:int=128
    cp_maxdiis:int=12
    cp_shift:float=0.3
    cp_grid_x:int=1
    cp_grid_xc:int=1
    cp_intacc_x:float=3.067
    cp_intacc_xc:float=3.467
    cp_cosx_alg:int=0
    cycle_carriers:str='both'
    hr_soft_mode_cm1:float=1.0
    pes_custom_start:bool=False
    pes_start_value:float=0.0
    pes_use_end:bool=False
    pes_end_value:float=180.0
    pes_reuse_previous:bool=True
    pes_tolerance:float=0.0
    opt_coordsys:str='redundant'
    opt_step:str='rfo'
    opt_cartfallback:bool=True
    opt_inhess:str='default'
    opt_maxstep:float=0.3
    opt_trust:float=-0.3
    opt_calc_hess:bool=False
    opt_recalc_hess:int=0
    opt_hessian_update:str='BFGS'
    opt_custom_tolerances:bool=False
    opt_tol_e:float=5e-06
    opt_tol_maxg:float=0.0003
    opt_tol_rmsg:float=0.0001
    opt_tol_maxd:float=0.004
    opt_tol_rmsd:float=0.002
    td_soc:bool=False
    soc_printlevel:int=3
    excited_spin:str='singlet'
    excited_root:int=1
    excited_roots:int=5
    excited_follow:bool=True
    excited_solver_defaults:bool=True
    excited_keep_first:bool=False
    excited_min_overlap:float=0.5
    excited_energy_window_ev:float=1.0
    nmr_nuclei:str='HC'
    nmr_shifts:bool=True
    nmr_j:bool=False
    nmr_frequency_mhz:float=400.0
    nmr_linewidth_hz:float=1.0
    nmr_equivalence:str='auto'
    nmr_equivalent_atoms:str=''
    nmr_hydrogen_groups:str=''
    nmr_equiv_tolerance_ppm:float=0.2
    nmr_reference:str='auto'
    nmr_reference_file:str=''
    nmr_ref_h:float=0.0
    nmr_ref_c:float=0.0
    nmr_j_own_theory:bool=True
    nmr_j_functional:str='b3lyp'
    nmr_j_basis:str='pcJ-1'
    nmr_j_pairs:str='auto'
    nmr_j_radius_a:float=5.0
    nmr_carbon_decoupled:bool=True
    nmr_coalescence_hz:float=0.01
    nmr_printlevel:int=2
    nmr_tau:str='Dobson'
    esd_spectrum:str='both'
    esd_method:str='VG'
    esd_states:str='1'
    esd_fluor_root:int=1
    esd_roots:int=5
    esd_doht:bool=False
    esd_usej:bool=False
    esd_samefreq:bool=True
    esd_temp_k:float=298.15
    esd_scaling:float=1.0
    esd_tcut_cm1:float=100.0
    esd_ifreq:str='LEAVE'
    esd_coordsys:str='INT'
    esd_modes:str=''
    esd_mode_action:str='LEAVE'
    esd_single_modes:str=''
    esd_lines:str='LORENTZ'
    esd_lorentz_fwhm_cm1:float=100.0
    esd_gauss_fwhm_cm1:float=588.705
    esd_min_cm1:float=1000.0
    esd_max_cm1:float=50000.0
    esd_resolution_cm1:float=1.0
    esd_auto_grid:bool=True
    esd_npoints:int=131072
    esd_maxtime_au:float=12000.0
    esd_unit:str='WN'
    esd_es_increment_bohr:float=.005
    esd_es_central_diff:bool=True
    esd_es_trans_invar:bool=True
    esd_fastder:bool=True
    esd_centraldiff:bool=True
    esd_stda:bool=False
    esd_delq:float=0.01
    esd_approxaden:bool=False
    esd_geomstep:str='AUGHESS'
    esd_stepscaling:float=1.0
    esd_uffreqerr:float=0.2
    esd_uf_dele:float=0.0001
    esd_writehess:bool=False
    esd_convder:bool=False
    esd_useb:bool=True
    esd_hybrid_atoms:str=''
    esd_stepconstr:str=''
    esd_printlevel:int=3
    esd_printvib:bool=False
    esd_reuse:bool=True
    esd_custom_dele:bool=False
    esd_dele_cm1:float=20000.0
    esd_custom_tdip:bool=False
    esd_tdip_au:str='0 0 0'
    esd_tdip_scaling:float=1.0
    esd_allow_gs_imaginary:bool=False
    esd_imaginary_tol_cm1:float=20.0
    esd_gs_optimize:bool=True
    epr_gtensor:bool=True
    epr_hfc:bool=True
    epr_spin_density:bool=False
    epr_zfs:bool=False
    epr_nuclei_mode:str='all'
    epr_elements:str='H C N O F P S Si B Cl Br Al Na Mg Cu'
    epr_atoms:str=''
    epr_isotopes:str='{}'
    epr_atom_isotopes:str='{}'
    epr_aiso:bool=True
    epr_adip:bool=True
    epr_aorb:bool=False
    epr_hfc_own:bool=False
    epr_hfc_functional:str='pbe0'
    epr_hfc_basis:str='def2-tzvp'
    epr_origin:str='GIAO'
    epr_print_contributions:bool=False
    epr_soc2el:bool=False
    epr_soc_operator:str='SOMF(1X)'
    epr_relativistic:str='none'
    epr_dtensor:str='ssandso'
    epr_dss:str='uno'
    epr_dsoc:str='cp'
    epr_printlevel:int=2
    epr_spin_contamination_tol:float=0.1
    epr_spin_spacing_a:float=0.18
    epr_frequency_ghz:float=9.5
    epr_field_center_mt:float=0.0
    epr_field_width_mt:float=20.0
    epr_points:int=4096
    epr_linewidth_mt:float=0.1
    epr_line_shape:str='lorentzian'
    epr_derivative:bool=True
    epr_normalize:bool=True
    epr_vertical_scale:float=1.0
    epr_sample:str='major'
    epr_enrichment:str='{}'
    epr_equivalence:str='auto'
    epr_equiv_groups:str=''
    epr_line_merge_mhz:float=1e-06
    epr_max_lines:int=100000
    output:str=''
    project_name:str=''
    orca_defaults:list=field(default_factory=list)
    def to_dict(self):return asdict(self)
    @property
    def optimize(self):
        if self.calculation in ('excited_opt','photophysics'):return True
        if self.optimize_geometry is not None:return self.optimize_geometry
        return self.calculation in ('orbitals','gibbs','ir','reorganization') or (self.calculation=='ip_ea' and self.adiabatic) or (self.calculation=='uv' and self.optimize_uv)
    def validate(self,molecule):
        from .docking import checked_xyz
        from .interaction import checked_state
        checked_xyz(molecule.elements,molecule.xyz)
        from .orca_defaults import clean
        clean(self, MoleculeSettings())
        from .geometry_constraints import parse as parse_constraints
        restrictions=parse_constraints(self.geometry_constraints,len(molecule.elements))
        if self.optimize and self.opt_coordsys=='cartesian' and any(r['type']!='C' for r in restrictions):raise InputError('Ограничения B/A/D требуют внутренних координат оптимизации ORCA; выберите redundant.')
        from .molecule_advanced import validate as validate_advanced
        if self.calculation=='excited_opt':self.singlets=self.excited_roots;self.triplets=self.excited_roots if self.excited_spin=='triplet' else 0
        if self.calculation=='excited_opt':
            from .excited_solver import prepare
            prepared=prepare(self.to_dict())
            for key in ('td_maxdim','td_maxiter','excited_solver_defaults'):setattr(self,key,prepared[key])
        validate_advanced(self)
        if self.calculation not in CALCULATIONS:raise InputError('Выберите расчёт одной молекулы.')
        self.charge,self.multiplicity=checked_state(molecule.elements,self.charge,self.multiplicity,'Молекула')
        from .spectroscopy_parameters import validate as validate_spectroscopy_new
        validate_spectroscopy_new(self,molecule)
        self.cores=integer_value(self.cores,'Ядра CPU')
        if not 1<=self.cores<=max(os.cpu_count() or 1,1):raise InputError('Некорректное количество ядер CPU.')
        from .task_resources import requested
        resources=requested({'cores':self.cores,'memory_per_core_mb':self.memory_per_core_mb});self.memory_per_core_mb=resources['memory_per_core_mb'];self.memory_gb=resources['memory_gb']
        self.orca_grid=integer_value(self.orca_grid,'DEFGRID')
        from .orca_input import identity
        identity(self)
        from .orca_input import scf_options
        _,limit=scf_options(self)
        if limit is not None:self.scf_maxiter=limit
        if self.solvation_model not in ('cpcm','smd','cosmo'):raise InputError('Модель среды: CPCM, SMD, COSMO.')
        for key in ('functional','basis'):
            value=str(getattr(self,key)).strip().lower()
            if not value or len(value)>100 or any(ord(c)<32 or c in '{};' for c in value):raise InputError('Введите корректные функционал и базис.')
            setattr(self,key,value)
        from .catalog import method_name,basis_name
        self.functional=method_name(self.functional);self.basis=basis_name(self.basis)
        if self.density_grid not in ('fine','ultrafine'):raise InputError('Выберите сетку SCF.')
        from .orca_solvents import resolve as resolve_solvent
        resolve_solvent(self.solvent,self.solvation_model)
        for key in ('optimize_uv','tda','pes_relaxed','adiabatic'):
            if not isinstance(getattr(self,key),bool):raise InputError(key+': требуется true/false.')
        if self.optimize_geometry is not None and not isinstance(self.optimize_geometry,bool):raise InputError('Оптимизация геометрии: требуется true/false.')
        if (self.calculation in ('gibbs','reorganization') or self.calculation=='ir' and self.ir_thermochemistry) and not self.optimize:raise InputError('Для этого расчёта нужна оптимизация исходного состояния.')
        if self.optimize or (self.calculation=='pes' and self.pes_relaxed):
            self.opt_maxiter=integer_value(self.opt_maxiter,'Максимум шагов оптимизации')
            if not 1<=self.opt_maxiter<=1000:raise InputError('Оптимизация: 1…1000 шагов.')
            if self.opt_convergence not in ('normal','tight','verytight'):raise InputError('Выберите критерий оптимизации.')
        if self.calculation=='pes':
            from .pes import validate_scan
            validate_scan(molecule,self)
        if self.calculation in ('ip_ea','reorganization'):
            if self.solvent!='gas':raise InputError('Эти ΔSCF/реорганизационные циклы FGLab определены для газовой фазы. Неравновесный отклик среды при вертикальном изменении заряда требует отдельной модели.')
            states=[('cation_multiplicity',1)] if self.cycle_carriers=='hole' else [('anion_multiplicity',-1)] if self.cycle_carriers=='electron' else [('cation_multiplicity',1),('anion_multiplicity',-1)]
            for key,delta in states:
                value=integer_value(getattr(self,key),key);checked_state(molecule.elements,self.charge+delta,value,key);setattr(self,key,value)
        if self.calculation=='reorganization':
            if self.reorganization_method in ('huang_rhys','four_point_crystal') and self.solvent!='gas':raise InputError('Huang–Rhys и фиксированное окружение в этой версии требуют газовой фазы.')
            if self.reorganization_method not in ('four_point','four_point_crystal','huang_rhys'):raise InputError('Выберите метод энергии реорганизации.')
            if self.reorganization_method=='four_point_crystal':
                if not self.embedding_cif or not Path(self.embedding_cif).is_file():raise InputError('Выберите CIF фиксированного зарядного окружения.')
                self.embedding_central=integer_value(self.embedding_central,'Центральная молекула (индекс от 0)')
                self.embedding_cutoff_a=float(self.embedding_cutoff_a)
                if self.embedding_central<0 or not math.isfinite(self.embedding_cutoff_a) or self.embedding_cutoff_a<=0:raise InputError('Окружение: индекс >=0; радиус >0 Å.')
                if self.embedding_charge_method not in ('chelpg','mbis','mulliken','lowdin'):raise InputError('Выберите метод зарядов окружения.')
            if self.reorganization_method=='huang_rhys' and len(molecule.elements)<2:raise InputError('Для Huang–Rhys нужны колебательные степени свободы молекулы.')
        if self.calculation=='polarizability':
            self.field_step_au=float(self.field_step_au)
            if not math.isfinite(self.field_step_au) or not 1e-5<=self.field_step_au<=.01:raise InputError('Шаг поля: 10⁻⁵…10⁻² а.е.')
        if self.calculation in ('gibbs','ir'):
            from .frequency_scaling import resolve
            resolve(self);self.thermochemistry_scale=float(self.thermochemistry_scale)
            if not math.isfinite(self.thermochemistry_scale) or not .5<=self.thermochemistry_scale<=1.5:raise InputError('Масштаб термохимии: 0.5…1.5.')
            self.frequency_scale=float(self.frequency_scale)
            if not math.isfinite(self.frequency_scale) or not .5<=self.frequency_scale<=1.5:raise InputError('Масштаб частот: 0.5…1.5.')
        if not isinstance(self.ir_thermochemistry,bool):raise InputError('Термохимия ИК: требуется true/false.')
        if self.frequency_method not in ('analytic','numerical'):raise InputError('Частоты: аналитический или численный гессиан.')
        if self.calculation=='gibbs' or self.calculation=='ir' and self.ir_thermochemistry:
            if self.charge!=0:raise InputError('Цикл образования в этой версии рассчитан для нейтральной молекулы. Для ионов нужен отдельный стандарт состояния электрона.')
            if len(molecule.elements)<2:raise InputError('Загрузите молекулу из двух или более атомов для оптимизации и анализа частот.')
            from .thermo_data import ATOMS
            missing=sorted(set(molecule.elements)-set(ATOMS))
            if missing:raise InputError('Нет термохимических данных JANAF для: '+', '.join(missing)+'. Поддерживаются '+', '.join(ATOMS)+'.')
            self.frequency_scale=float(self.frequency_scale)
            if not math.isfinite(self.frequency_scale) or not .5<=self.frequency_scale<=1.5:raise InputError('Масштаб частот: 0.5…1.5.')
            for key,hi in [('symmetry_number',120),('electronic_degeneracy',100)]:
                value=integer_value(getattr(self,key),key);setattr(self,key,value)
                if not 0<=value<=hi:raise InputError('Некорректное число симметрии или электронное вырождение; 0 означает автоматический выбор.')
        if self.calculation=='charges':
            if self.charge_method not in ('chelpg','mulliken','lowdin','mbis'):raise InputError('Выберите метод зарядов.')
            if self.charge_method=='mbis':
                self.mbis_d_convergence=float(self.mbis_d_convergence)
                if not math.isfinite(self.mbis_d_convergence) or not 1e-10<=self.mbis_d_convergence<=1e-4:raise InputError('Допуск MBIS: 10⁻¹⁰…10⁻⁴.')
            if self.charge_method=='chelpg':
                for key,lo,hi in [('chelpg_step_a',.1,.6),('chelpg_overage_a',2,6)]:
                    value=float(getattr(self,key));setattr(self,key,value)
                    if not math.isfinite(value) or not lo<=value<=hi:raise InputError('Некорректная CHELPG-сетка.')
        if self.calculation in ('uv','excited_opt','vibronic','photophysics'):
            if self.multiplicity!=1:raise InputError('В этом режиме нужны замкнутая оболочка и синглетное основное состояние для однозначного разделения S/T.')
            for key in ('singlets','triplets','td_maxiter'):setattr(self,key,integer_value(getattr(self,key),key))
            if self.singlets<0 or self.triplets<0 or self.singlets+self.triplets<1 or self.calculation not in ('vibronic','photophysics') and max(self.singlets,self.triplets)>200:raise InputError('Задайте 0…200 синглетов и триплетов, хотя бы одно состояние.')
            for key,lo,hi in [('td_tolerance',1e-8,1e-3),('broadening_ev',.001,2.)]:
                value=float(getattr(self,key));setattr(self,key,value)
                if not math.isfinite(value) or not lo<=value<=hi:raise InputError('Некорректный допуск или уширение УФ-спектра.')
            if not 1<=self.td_maxiter<=1000:raise InputError('TD: 1…1000 итераций.')
        from .molecule_spectroscopy import validate as validate_spectroscopy
        validate_spectroscopy(self,molecule)
        self.output=str(Path(self.output or Path.home()/'FGLab Results').expanduser().resolve())
        return self

