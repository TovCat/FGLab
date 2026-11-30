"""Publish an external result directory only after the complete copy is ready."""
from pathlib import Path
from concurrent.futures import CancelledError
import shutil,uuid,json,os
from .project_store import paths,atomic_json

def import_atomic(store,source,cancel):
    source=Path(source).resolve()
    if source.is_relative_to(store.root):return source
    from .result_models import read_summary
    read_summary(source) # validate ORCA provenance before copying anything
    ident=uuid.uuid4().hex;stage=store.root/'jobs'/('import-'+ident);target=store.root/'results'/(source.name[:40]+'-'+ident)
    def check():
        if cancel.is_set():raise CancelledError()
    def copy(src,dst):
        check()
        with open(src,'rb') as inp,open(dst,'wb') as out:
            while True:
                check();chunk=inp.read(8*1024*1024)
                if not chunk:break
                out.write(chunk)
        shutil.copystat(src,dst);return dst
    try:
        shutil.copytree(source,stage,copy_function=copy)
        for file in stage.rglob('*.json'):
            check()
            try:
                data=json.loads(file.read_text(encoding='utf8'));updated=paths(data,source,target)
                if updated!=data:atomic_json(file,updated)
            except (ValueError,UnicodeError):continue
        check()
        # UUID target never replaces a named pre-existing calculation.
        if target.exists():raise FileExistsError(target)
        os.rename(stage,target);return target
    finally:
        if stage.exists():shutil.rmtree(stage,ignore_errors=True)
