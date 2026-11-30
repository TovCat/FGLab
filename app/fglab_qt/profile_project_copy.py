"""Read a bounded saved snapshot into a private profiling project."""
import hashlib
import json
import os
from pathlib import Path

MAX_BYTES = 512 * 1024**2
MAX_FILES = 15000
MAX_JSON_BYTES = 16 * 1024**2
EXCLUDED = {'jobs','.work','scratch','.deleted','__pycache__','.runtime'}

def project_copy(source, target):
    from fglab_core.project_store import paths
    source = Path(source).resolve()
    target = Path(target).resolve()
    if target.is_relative_to(source):
        raise ValueError('Каталог проверки находится внутри рабочего проекта.')
    manifest = source/'project.fglab.json'
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError('Сохранённый проект недоступен.')
    if manifest.stat().st_size > MAX_JSON_BYTES:
        raise ValueError('Снимок проекта превышает 16 МиБ.')
    before = manifest.read_bytes()
    files, size = [], 0
    for folder, dirs, entries in os.walk(source):
        folder = Path(folder)
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED and not (folder/d).is_symlink())
        for name in sorted(entries):
            file = folder/name
            if file.is_symlink() or not file.is_file():
                continue
            size += file.stat().st_size
            files.append(file)
            if len(files)>MAX_FILES or size>MAX_BYTES:
                raise ValueError('Проект превышает предел временной копии (512 МиБ / 15000 файлов).')
    target.mkdir()
    digest = hashlib.sha256()
    copied=0
    skipped_json=0
    for file in files:
        relative = file.relative_to(source)
        dest = target/relative
        dest.parent.mkdir(parents=True,exist_ok=True)
        digest.update(relative.as_posix().encode())
        with file.open('rb') as original,dest.open('wb') as stream:
            for block in iter(lambda:original.read(1024*1024),b''):
                copied+=len(block)
                if copied>MAX_BYTES:
                    raise ValueError('Проект вырос во время копирования и превысил 512 МиБ.')
                digest.update(block)
                stream.write(block)
        if dest.suffix.lower()=='.json':
            if dest.stat().st_size>MAX_JSON_BYTES:
                skipped_json+=1
                continue
            try:
                value = json.loads(dest.read_text(encoding='utf-8'))
                updated = paths(value,source,target)
                if value != updated:
                    dest.write_text(json.dumps(updated,ensure_ascii=False),encoding='utf-8')
            except (UnicodeError,ValueError):
                if file == manifest:
                    raise
    if manifest.read_bytes() != before:
        raise ValueError('Проект изменился во время копирования. Повторите тест после сохранения.')
    return {'kind':'project_copy','sha256':digest.hexdigest(),'file_count':len(files),'bytes':copied,'unmapped_large_json_files':skipped_json}
