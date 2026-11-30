"""Stdlib-only finalization after a server worker was interrupted."""
from pathlib import Path
import json
from .project_store import atomic_json


def interrupted(folder,cancelled=False):
    folder=Path(folder);file=folder/'polymer-series.json'
    if not file.is_file():return
    manifest=json.loads(file.read_text(encoding='utf8'))
    if manifest.get('status')!='running':return
    manifest['status']='interrupted' if cancelled else 'error';manifest['reason']='Серверный процесс остановлен; завершённые этапы сохранены. Продолжение запускается только вручную.'
    for point in manifest.get('points',[]):
        if point.get('status')!='running':continue
        point['status']='interrupted';point['error']=manifest['reason'];point['folders']=list(dict.fromkeys(point.get('folders',[])+[str(f.parent.relative_to(folder)) for f in (folder/('n-'+str(point['n']))).rglob('summary.json') if (f.parent/'STATUS.txt').is_file() and (f.parent/'STATUS.txt').read_text().strip()=='COMPLETE']))
    atomic_json(file,manifest);summary=json.loads((folder/'summary.json').read_text());summary.update(manifest);atomic_json(folder/'summary.json',summary);(folder/'STATUS.txt').write_text('INTERRUPTED\n',encoding='ascii')
