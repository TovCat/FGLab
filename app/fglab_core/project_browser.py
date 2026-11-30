"""Shallow project discovery for the startup page, without loading geometries."""
from pathlib import Path
import json
from .projects import FORMAT


def projects(directory):
    root=Path(directory).expanduser()
    if not root.is_dir():return []
    result=[]
    for child in root.iterdir():
        path=child/'project.fglab.json' if child.is_dir() else child
        if path.suffix.lower()!='.json' or not path.is_file():continue
        try:
            if path.stat().st_size>10*1024**2:continue
            data=json.loads(path.read_text(encoding='utf8'))
            if not isinstance(data,dict):continue
            if data.get('format') not in (FORMAT) and not (data.get('project_layout') in (1,2,3) and isinstance(data.get('settings'),dict)):continue
            name=data.get('settings',{}).get('project_name') or data.get('name') or (child.stem if child.is_file() else child.name)
            result.append({'path':path,'name':str(name),'folder':child.name,'modified':path.stat().st_mtime})
        except (OSError,ValueError,AttributeError):continue
    return sorted(result,key=lambda v:(-v['modified'],v['name'].casefold(),str(v['path'])))
