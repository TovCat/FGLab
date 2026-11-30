"""Current fixed or periodic boundary geometry, independent of the kernel."""
from .models import InputError,integer_value

LABELS={'fixed':'Фиксированная граница','pbc':'PBC'}
def normalize(settings):
    mode=settings.boundary_mode
    if mode not in ('fixed','pbc'):raise InputError('Выберите фиксированную границу или PBC; старые режимы не поддерживаются.')
    settings.boundary_mode=mode;settings.periodic=mode=='pbc'
    settings.boundary_cells=integer_value(settings.boundary_cells,'Дополнительные ячейки')
    if settings.boundary_cells<0:raise InputError('Число дополнительных ячеек должно быть неотрицательным.')
    return settings

def central_repeats(state):
    m=integer_value(state.repeats_1,'Ячейки t₁');n=integer_value(state.repeats_2,'Ячейки t₂')
    if m<1 or n<1:raise InputError('Размер поверхности должен быть положительным.')
    return m,n

def cell_ranges(state,settings):
    m,n=central_repeats(state)
    pad=settings.boundary_cells if settings.boundary_mode=='fixed' else 0
    return range(-pad,m+pad),range(-pad,n+pad)

def scan_lattice(state,settings):
    import numpy as np
    repeats=central_repeats(state) if settings.boundary_mode=='fixed' else (1,1)
    return np.asarray(state.surface.lattice,float)*np.asarray(repeats)[:,None]

def describe(state,settings):
    import numpy as np
    m,n=central_repeats(state);periodic=settings.periodic
    a,b=cell_ranges(state,settings);count=len(a)*len(b)
    return {'mode':settings.boundary_mode,'periodic':periodic,
            'central_cells':[m,n],
            'padding_cells':settings.boundary_cells if settings.boundary_mode=='fixed' else 0,
            'interaction_cells':None if periodic else [len(a),len(b)],
            'cell_index_bounds':None if periodic else [[a.start,a.stop-1],[b.start,b.stop-1]],
            'pairs_per_point':None if periodic else count*len(state.surface.instances),
            'boundary_convergence_assessed':bool(periodic),
            'primitive_lattice_a':np.asarray(state.surface.lattice).tolist(),
            'scan_lattice_a':scan_lattice(state,settings).tolist()}

def label(state,settings):
    d=describe(state,settings)
    if settings.periodic:return '2D PBC'
    m,n=d['interaction_cells']
    return f'фиксированная граница {m}×{n}; дополнительных ячеек {d["padding_cells"]}; {d["pairs_per_point"]} пар на точку'
