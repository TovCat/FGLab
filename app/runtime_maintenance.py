"""Detached environment preparation. No GUI or quantum calculations."""
from pathlib import Path
import json,sys,time
sys.path.insert(0,str(Path(__file__).resolve().parent))

def prepare_occ(log=print):
    from ensure_runtime import data_root
    from fglab_core.server_queue import Singleton
    while True:
        try:lease=Singleton(data_root()/'occ-install.lock');break
        except RuntimeError:time.sleep(.1)
    try:
        from optional_engines import ensure_occ
        return ensure_occ(log)
    finally:lease.close()

def collect(check_updates=True,log=print,*,manual=False):
    result={'updates':None,'errors':[]}
    if not manual:
        try:result['occ']=str(prepare_occ(log))
        except Exception as error:result['errors'].append('OCC: '+str(error))
    if check_updates:
        from fglab_core.server_queue import Singleton
        from ensure_runtime import data_root
        try:lease=Singleton(data_root()/'package-check.lock')
        except RuntimeError:return dict(result,check={'state':'busy'})
        except OSError as error:return dict(result,check={'state':'storage_error','detail':str(error)})
        try:
            from package_updates import check_if_due
            checked=check_if_due(log,manual=manual)
            result['updates']=checked.pop('plan',None);result['check']=checked
        except Exception as error:result['check']={'state':'error','detail':str(error)}
        finally:lease.close()
    return result

def main():
    request,reply=map(Path,sys.argv[1:3]);data=json.loads(request.read_text(encoding='utf8'))
    if data.get('operation')=='update':
        from package_updates import launch
        path,pid=launch(data['plan'],parent_pid=data['owner_pid']);result={'update_started':True,'journal':str(path),'pid':pid}
    else:result=collect(data.get('check_updates',True),manual=data.get('operation')=='check')
    from fglab_core.project_store import atomic_json
    atomic_json(reply,result)

if __name__=='__main__':main()
