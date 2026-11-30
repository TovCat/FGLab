"""Versioned and explicit NF-HSA prototype parameters."""
import math
from .models import InputError,integer_value
DEFAULTS={'orca_acceleration':'rijcosx','orca_grid':2,'solvation_model':'cpcm','nf_rdg_optimization':'full','nf_box_tolerance_a':2.5,'nf_weight_function':'none','nf_radius_a':8.,'nf_rdg_level':.5,'nf_rho_min':1e-6,'nf_rho_max':.05,'nf_signed_min':-.05,'nf_signed_max':.05,'nf_inner_weight':.6,'nf_grid_step_a':.1,'nf_grid_padding_a':3.,'nf_delta_a':.3,'nf_normal_step_a':.025,'nf_subdivisions':2,'nf_convergence':True,'nf_density_mode':'orca','nf_stage':'full','nf_dimer_multiplicity':0,'nf_environment_tail_a':10.,'hirshfeld_step_a':.2,'hirshfeld_density':'thakkar','hirshfeld_normalize_h':True,'functional':'b3lyp/g','basis':'def2-svp','cores':1,'memory_gb':2.}
def validate(settings):
    s={**DEFAULTS,**settings}
    s['orca_grid']=integer_value(s['orca_grid'],'ORCA DEFGRID')
    from .orca_input import identity
    identity(s)
    positive=('nf_box_tolerance_a','nf_radius_a','nf_rdg_level','nf_rho_min','nf_rho_max','nf_grid_step_a','nf_grid_padding_a','nf_normal_step_a','nf_environment_tail_a','hirshfeld_step_a','memory_gb')
    for k in (*positive,'nf_signed_min','nf_signed_max','nf_inner_weight','nf_delta_a'):
        try:s[k]=float(s[k])
        except (ValueError,TypeError):raise InputError('NF-HSA: требуется число: '+k)
        if not math.isfinite(s[k]) or (k in positive and s[k]<=0):raise InputError('NF-HSA: требуется конечное '+('положительное ' if k in positive else '')+'число: '+k)
    if not .5<s['nf_inner_weight']<1:raise InputError('Внутренняя отсечка HS должна быть между 0.5 и 1.')
    if s['nf_delta_a']<0:raise InputError('Расстояние NVI не может быть отрицательным.')
    if s['nf_rho_min']<1e-8:raise InputError('Порог плотности ниже точности вычисления RDG (1e-8 e/bohr³).')
    if s['memory_gb']<.5:raise InputError('Минимальный бюджет движка и служебных буферов — 0.5 ГиБ.')
    for k,lo in [('nf_subdivisions',1),('cores',1),('nf_dimer_multiplicity',0)]:
        s[k]=integer_value(s[k],k)
        if s[k]<lo:raise InputError('NF-HSA: недопустимое значение '+k)
    for k in ('nf_convergence','hirshfeld_normalize_h'):
        if not isinstance(s[k],bool):raise InputError('NF-HSA: нужен флаг '+k)
    if s['nf_density_mode'] not in ('orca','cube','reuse') or s['nf_stage'] not in ('full','screen'):raise InputError('NF-HSA: неизвестный этап/источник плотности.')
    if s['nf_rdg_optimization'] not in ('full','box') or s['nf_weight_function'] not in ('none','local_projection'):raise InputError('NF-HSA: неизвестная оптимизация RDG или весовая функция.')
    if s['hirshfeld_density'] not in ('thakkar','hf'):raise InputError('NF-HSA: неизвестная атомная модель.')
    if not s['nf_rho_min']<s['nf_rho_max'] or not s['nf_signed_min']<s['nf_signed_max']:raise InputError('Нижняя граница NCI должна быть меньше верхней.')
    from .catalog import method_name,basis_name
    s['functional']=method_name(str(s['functional']));s['basis']=basis_name(str(s['basis']))
    return s
