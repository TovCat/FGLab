"""Publish local field artifacts into their owning quantum result, not as a new calculation."""
from pathlib import Path
import json, os, shutil
from .models import InputError
from .project_store import atomic_json
from .field_cache import marker

def ready(folder):
    folder = Path(folder)
    try:
        doc = json.loads((folder / 'wavefunction.json').read_text(encoding='utf8'))
        return bool(doc['result'].get('viewer_export', {}).get('available')) and (folder / 'orca_state/job.json').is_file()
    except (OSError, ValueError, KeyError):
        return False

def stat_key(folder):
    result = {}
    for name in ('wavefunction.json', 'orca_state/job.json'):
        p = Path(folder) / name
        s = p.stat()
        result[name] = [s.st_size, s.st_mtime_ns, getattr(s, 'st_ino', 0)]
    return result

def snapshot(data, stage, cancel):
    from .field_cache import request, cached
    source = Path(data['folder'])
    before = stat_key(source)
    mode = data['mode']
    target, stamp = request(source, data['spacing_a'], mode + '-local' if mode != 'density' else 'density-local', data.get('spin'), data.get('index'))
    frozen = stage / 'references' / 'wavefunction'
    if cached(target, stamp):
        data['cache_stamp'] = stamp
        return {'source': str(source), 'target': str(target), 'stat': before, 'cached': True}
    for name in ('wavefunction.json', 'orca_state/job.json'):
        if cancel.is_set():
            raise InputError('Локальный запрос отменён.')
        file = frozen / name
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / name, file)
    if before != stat_key(source):
        raise InputError('Волновая функция изменилась при подготовке; повторите построение.')
    data.update(folder=str(frozen), cache_stamp=stamp)
    return {'source': str(source), 'target': str(target), 'stat': before}

def publish(folder, data, task):
    source = Path(task['field_snapshot']['source'])
    target = Path(task['field_snapshot']['target'])
    owner = Path(task['project'])
    if not source.is_relative_to(owner) or not source.is_dir():
        raise InputError('Исходный результат удалён из проекта.')
    if stat_key(source) != task['field_snapshot']['stat']:
        raise InputError('Исходная волновая функция изменилась; устаревшее поле не опубликовано.')
    if task['field_snapshot'].get('cached'):
        return target
    meta = json.loads((folder / 'local-field.json').read_text(encoding='utf8'))
    hashes = meta['output_sha256']
    target.parent.mkdir(parents=True, exist_ok=True)
    if data['mode'] != 'density':
        name = 'orbital.cube' if data['mode'] == 'orbital' else 'scalar.cube'
        os.replace(folder / name, target)
        atomic_json(marker(target), {'request': data['cache_stamp'], 'sha256': {target.name: hashes[name]}})
        atomic_json(target.with_suffix('.field.json'), meta)
    else:
        target.mkdir(exist_ok=True)
        for name in ('Dt.cube', 'Ds.cube'):
            os.replace(folder / name, target / name)
        atomic_json(marker(target), {'request': data['cache_stamp'], 'sha256': hashes})
        atomic_json(target / 'local-field.json', meta)
    return target
