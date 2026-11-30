"""Bounded reads for the server inspector."""
import csv
import json
from datetime import datetime
from pathlib import Path


def read_log(job,offset=0,stream=None,limit=262144):
    offset=max(0,int(offset));path=Path(job['base'])/'console.log'
    try:
        with path.open('rb') as src:
            import os
            stat=os.fstat(src.fileno())
            identity=[stat.st_dev,stat.st_ino]
            reset=offset>stat.st_size or (stream is not None and stream!=identity)
            if reset:offset=0
            src.seek(offset);raw=src.read(limit)
    except FileNotFoundError:return {'text':'','offset':0,'reset':bool(offset),'stream':None,'more':False}
    if raw:
        try:text=raw.decode('utf8')
        except UnicodeDecodeError:
            import codecs
            decoder=codecs.getincrementaldecoder('utf8')('replace')
            terminal=job['state'] in ('completed','cancelled','failed','publish_failed','interrupted','publishing')
            text=decoder.decode(raw,final=terminal and offset+len(raw)>=stat.st_size)
            pending,_=decoder.getstate()
            if pending:raw=raw[:-len(pending)]
    else:text=''
    end=offset+len(raw)
    return {'text':text,'offset':end,'reset':reset,'stream':identity,'more':end<stat.st_size and bool(raw)}


def inspect_job(job,p):
    from .server_publication import owned_project,retry_reason
    base=Path(job['base'])
    saved=job.get('result_project') if job['state']!='publish_failed' else None
    project=saved or job['project']
    project_id=job.get('result_project_id' if saved else 'project_id')
    project_available=owned_project(Path(project),project_id) if project_id else Path(project).is_dir()
    result_paths=[str(p) for p in map(Path,job.get('result_paths') or []) if p.is_dir()] if project_available else []
    try:staged=sum(p.is_dir() for p in (Path(job['stage'])/'results').iterdir())
    except (KeyError,OSError):staged=0
    value={'job':job,'present_results':len(result_paths),'staged_results':staged,'paths':{'project':project if project_available else None,
            'working':str(base) if base.is_dir() else None,
            'result':result_paths[0] if len(result_paths)==1 else str(Path(saved)/'results') if saved and result_paths else None,
            'log':str(base/'console.log') if (base/'console.log').is_file() else None},
            'retry_reason':retry_reason(job)}
    value['log']=read_log(job,p.get('offset',0),p.get('stream'))
    if p.get('configure'):
        try:value['input']=json.loads((base/'input.json').read_text(encoding='utf8'))
        except (OSError,ValueError):value['input']={}
    return value


def csv_cell(value):
    import re
    string='' if value is None else str(value)
    # Titles are free text, so omit an embedded absolute path as well.
    pattern=r'(?i)[a-z]:[\\/][^\n\r,;]+|(?<![\w/])/(?:[^/\s,;]+/)+[^\n\r,;]+'
    string=re.sub(pattern,'<путь>',string)
    return "'"+string if string.lstrip().startswith(('=','+','-','@')) or string.startswith(('\t','\r','\n')) else string


def export_history(path,fetch):
    with open(path,'w',encoding='utf-8-sig',newline='') as stream:
        out=csv.writer(stream)
        out.writerow(('ID','Задача','Тип','Состояние','Поступила','Началась','Завершилась','CPU запрошено','CPU выделено','Доставка'))
        before=None
        while True:
            packet=fetch(before)
            for row in packet['jobs']:
                times=[datetime.fromtimestamp(row[k]).isoformat(timespec='seconds') if row.get(k) else '' for k in ('submitted','started','ended')]
                out.writerow([csv_cell(v) for v in (row['id'],row['title'],row['kind'],row['state'],*times,
                    (row.get('requested_resources') or {}).get('cores'),(row.get('allocation') or {}).get('cores'),row.get('delivery'))])
            before=packet['next']
            if not before:break
