"""Project names, collision-safe result folders, and readable project documents."""
from pathlib import Path,PureWindowsPath
import re
from .models import InputError

FORMAT = 'FGLab-project'

def project_name(cif, requested=''):
    stem = PureWindowsPath(cif).stem if '\\' in str(cif) else Path(cif).stem
    name = str(requested or stem or 'FGLab').strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).rstrip(' .')[:100].rstrip(' .')
    if not name or name in ('.', '..'): name = 'FGLab'
    if re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', name, re.I): name = '_'+name
    return name

def create_result_folder(root, name):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for number in range(1, 100000):
        folder = root / (name if number == 1 else f'{name}_{number}')
        try: folder.mkdir(); return folder
        except FileExistsError: continue
    raise InputError('Не удалось создать новую папку результатов проекта.')

def project_document(settings, docking=None, map_view=None, result=None):
    return {'format': FORMAT, 'schema_version': 2,
            'name': project_name(settings.cif, settings.project_name),
            'settings': settings.to_dict(), 'docking': docking,
            'map_view': map_view or {}, 'result': str(result) if result else None}

def unpack_project(document):
    from .models import Settings
    if not isinstance(document, dict): raise InputError('Некорректный файл проекта.')
    if document.get('format')==FORMAT:
        if document.get('schema_version') != 2: raise InputError('Неподдерживаемая версия проекта.')
        unknown=set(document['settings'])-set(Settings.__dataclass_fields__)
        if unknown:raise InputError('Проект содержит неподдерживаемые настройки: '+', '.join(sorted(unknown))+'. Создайте новый проект FGLab/ORCA.')
        settings = Settings(**document['settings'])
        return settings, document.get('docking'), document.get('map_view', {}), document.get('result')
    raise InputError('Поддерживается только текущий формат проекта FGLab/ORCA.')
