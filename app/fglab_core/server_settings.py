"""Persistent per-server execution limits; running allocations remain immutable."""
import json,os,math
from pathlib import Path
from .models import integer_value,InputError

def defaults():
    from .memory_budget import system_available
    available=system_available()
    return {'history_days':30,'cores':os.cpu_count() or 1,'memory_gb':max(.5,round((available or 4*1024**3)/1024**3*.8,2))}

def validate(data):
    cores=integer_value(data['cores'],'Ядра сервера');memory=float(data['memory_gb'])
    if not 1<=cores<=(os.cpu_count() or 1):raise InputError('Лимит ядер сервера должен быть в пределах доступных логических CPU.')
    if not math.isfinite(memory) or memory<.5:raise InputError('Лимит памяти сервера: конечное число не меньше 0.5 ГиБ.')
    days=integer_value(data.get('history_days',30),'Срок истории')
    if days not in (7,30,90):raise InputError('Срок истории: 7, 30 или 90 дней.')
    return {'cores':cores,'memory_gb':memory,'history_days':days}

def load(root):
    try:return validate(json.loads((Path(root)/'server-settings.json').read_text(encoding='utf8')))
    except (OSError,ValueError,KeyError,TypeError):return defaults()

def save(root,data):
    from .project_store import atomic_json
    value=validate(data);atomic_json(Path(root)/'server-settings.json',value);return value
