"""Declared height-map assets shared by cache selection and immutable snapshots."""
from pathlib import Path
import copy,json,shutil,zipfile
from .models import InputError
from .project_store import atomic_json


def relative(root,value):
    root=Path(root).resolve();part=Path(value)
    if not value or part.is_absolute() or '..' in part.parts:raise ValueError('Некорректный относительный путь к карте Rugosity.')
    path=(root/part).resolve()
    if not path.is_relative_to(root) or path==root:raise ValueError('Карта Rugosity вне папки результата.')
    return path


def valid_surface(folder,record):
    try:
        directory=relative(folder,record['directory']);samples=record['samples']
        if not samples:return False
        for name in {r['array_file'] for r in samples}:
            path=relative(directory,name)
            with zipfile.ZipFile(path) as archive:
                if not {'height_a.npy','lattice_a.npy','frame.npy','atoms_a.npy'}.issubset(archive.namelist()):return False
        return True
    except (OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile):return False


def available(folder,summary):
    return {key:row for key,row in summary.get('rugosity',{}).items() if valid_surface(folder,row)}


def snapshot_assets(origin,target,cancel):
    """Metadata alone is not a reusable scientific cache. Copy its actual assets."""
    origin=Path(origin);target=Path(target);file=target/'summary.json'
    if not file.is_file():return
    summary=json.loads(file.read_text(encoding='utf8'))
    if summary.get('format')!='FGLab-crystal-analysis':return
    rows={}
    for key,row in available(origin,summary).items():
        if cancel.is_set():raise InputError('Копирование карт Rugosity отменено.')
        source=relative(origin,row['directory']);destination=relative(target,row['directory'])
        def copy_file(a,b):
            if cancel.is_set():raise InputError('Копирование карт Rugosity отменено.')
            return shutil.copy2(a,b)
        try:
            for name in {r['array_file'] for r in row['samples']}:
                a=relative(source,name);b=relative(destination,name);b.parent.mkdir(parents=True,exist_ok=True);copy_file(a,b)
        except OSError:continue # deleted/unavailable cache is recomputed, never a successful hit
        if valid_surface(target,row):rows[key]=copy.deepcopy(row)
    summary['rugosity']=rows;atomic_json(file,summary)
