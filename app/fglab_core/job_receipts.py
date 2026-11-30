"""Queue completion receipts and standalone diagnostic submission; no GUI dependency."""
from pathlib import Path
import json
from . import server_queue as rpc

def job_updates(known):
    """Completion receipts outlive the bounded server view."""
    try:
        visible = [j for j in rpc.request('list', ids=list(known)) if j['id'] in known]
    except Exception:
        visible = []
    present = {j['id'] for j in visible}
    for ident, old in known.items():
        if ident in present or (old['state'] in rpc.TERMINAL and old['state']!='publish_failed'):
            continue
        try:
            job = json.loads((Path(old['base']) / 'completion.json').read_text(encoding='utf8'))
            if job['id'] == ident and job['state'] in rpc.TERMINAL and (job.get('project_id') == old.get('project_id')):
                visible.append(job)
        except (OSError, ValueError, KeyError, TypeError):
            pass
    return visible

def diagnostic(app_root):
    import time
    from .project_store import ProjectStore
    from .projects import project_document
    from .models import Settings
    from .temporary_projects import discard
    store = ProjectStore()
    document = project_document(Settings(project_name='Диагностика'))
    document['project_id'] = store.identity
    store.write(document)
    try:
        rpc.ensure_server(app_root)
        job = rpc.request('submit', job=dict(kind='doctor', data={}, project=str(store.root), temporary=True, document=document, title='Диагностика движков'))
        rpc.request('show')
        offset = 0
        while True:
            report = rpc.request('log', id=job['id'], offset=offset)
            offset = report['offset']
            if report['text']:
                print(report['text'], end='', flush=True)
            job = rpc.request('get', id=job['id'])
            if job['state'] in rpc.TERMINAL:
                report = rpc.request('log', id=job['id'], offset=offset)
                if report['text']:
                    print(report['text'], end='', flush=True)
                return 0 if job['state'] == 'completed' else 1
            time.sleep(0.5)
    finally:
        if store.root.exists():
            discard(store.root)
