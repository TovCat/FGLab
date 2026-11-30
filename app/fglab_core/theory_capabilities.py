"""Conservative operation gates, distinct from literature accuracy and execution."""
from .molecule_spectroscopy import double_hybrid

def check(kind,settings,features,options=None):
    options=options or {};method=str(settings.get('functional','')).lower();basis=str(settings.get('basis','')).lower();issues=[]
    if method.endswith('-3c') and method!='r2scan-3c':issues.append('Для этой 3c-модели нет отдельного фиксированного input contract FGLab.')
    if kind in ('nmr','excited_opt','vibronic','photophysics') and double_hybrid(method):issues.append('Требуемый response/gradient/Hessian не интегрирован для этого коррелированного метода.')
    if kind in ('ir','gibbs') and options.get('frequency_method','analytic')=='analytic':
        if double_hybrid(method) or settings.get('orca_acceleration')=='rijk':issues.append('Аналитический HF/DFT Hessian недоступен для этого пути. NumFreq — отдельный явный выбор с ценой ~6N gradients.')
    if kind in ('uv','excited_opt','vibronic','photophysics','nmr') and features.get('open_shell'):issues.append('Данный интерфейс FGLab требует замкнутооболочечный референс.')
    if kind=='epr' and basis in ('epr-ii','epr-iii') and not set(features.get('elements',[]))<=set('H B C N O F'.split()):issues.append('EPR-II/III не покрывает все элементы.')
    from .theory_cost import tables
    table=tables().get(basis)
    if table:
        import gemmi
        if any(str(gemmi.Element(e).atomic_number) not in table['ao_counts'] for e in features.get('elements',[])):issues.append('Выбранный базис не покрывает все элементы молекулы.')
    if kind=='nmr' and options.get('nmr_j') and settings.get('nmr_j_own_theory'):
        jtable=tables().get(str(settings.get('nmr_j_basis','')).lower())
        if jtable:
            import gemmi
            if any(str(gemmi.Element(e).atomic_number) not in jtable['ao_counts'] for e in features.get('elements',[])):issues.append('Отдельный базис J не покрывает все элементы молекулы; смешанный базис автоматически не подставляется.')
    return {'engine_documented_version':'6.1','fglab_integrated':not issues,'runtime_verified':None,'native_test_this_iteration':False,'issues':issues,'status':'integrated_not_runtime_verified' if not issues else 'unsupported_combination'}
