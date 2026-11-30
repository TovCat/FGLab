"""A startup gate runs installation and isolated engine tests before projects."""
from pathlib import Path
import json, os, queue, subprocess, sys, threading, time
from startup_progress import publish, read_progress

def status_path():
    from ensure_runtime import data_root
    return data_root() / 'last-check.json'

def saved_status():
    try:
        return json.loads(status_path().read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {'ok': False, 'message': 'Проверка ещё не проводилась.'}

def save_status(ok, message, job_id=None):
    p = status_path()
    from fglab_core.project_store import atomic_json
    atomic_json(p,{'ok':bool(ok),'message':message,'time':time.strftime('%Y-%m-%d %H:%M:%S'),'python':sys.executable,'job_id':job_id})
