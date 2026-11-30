"""Current ORCA result boundary; no conversion of old engine payloads."""
from .models import InputError

MESSAGE='Результаты прежних движков/Psi4 не поддерживаются. Выполните новый расчёт ORCA.'

def reject_removed_backend(data):
    if isinstance(data,dict):
        for key,value in data.items():
            if key in {'engine','backend','quantum_backend','nf_density_mode'} and isinstance(value,str) and 'psi4' in value.lower():raise InputError(MESSAGE)
            if key=='format' and isinstance(value,str) and value.startswith('SurfaceLab'):raise InputError(MESSAGE)
            if isinstance(value,(dict,list)):reject_removed_backend(value)
    elif isinstance(data,list):
        for item in data:
            if isinstance(item,(dict,list)):reject_removed_backend(item)

def require_molecular_result(summary):
    reject_removed_backend(summary)
    if summary.get('format')!='FGLab-molecule-result' or summary.get('schema_version')!=2 or not str(summary.get('engine','')).startswith('ORCA'):
        raise InputError('Требуется текущий результат расчёта молекулы FGLab/ORCA (schema 2). '+MESSAGE)
