"""Private local-process entry point; all scientific algorithms are shared."""
from pathlib import Path
import json,os,sys,traceback
sys.path.insert(0,str(Path(__file__).resolve().parent))
os.environ['FGLAB_CLIENT_COMPUTE']='1'

def execute(operation,data,log=print):
    if operation=='polymer-geometry':
        from fglab_core.polymer_tasks import run
    elif operation=='density-postprocessing':
        from fglab_core.density_postprocessing import run
    elif operation=='orbital-field':
        from fglab_core.orca_local_fields import run
    elif operation in ('bfdh','rugosity'):
        from fglab_core.crystal_analysis import run
    elif operation=='ae-postprocess':
        from fglab_core.attachment_energy import run as ae_run
        return ae_run(data,log,cached_only=True)
    elif operation=='hirshfeld':
        from fglab_core.client_science import hirshfeld as run
    elif operation=='exciton':
        if data.get('stage') not in ('spectrum','rates'):raise ValueError('На клиенте разрешены спектр/скорости; TDDFT и KMC — серверные.')
        if not data.get('source_folder'):raise ValueError('Выберите рассчитанные локальные состояния.')
        from fglab_core.exciton import run
    elif operation=='charge-transport':
        from fglab_core.transport import reprocess as run
    else:raise ValueError('Неизвестная локальная операция.')
    return run(data,log)

if __name__=='__main__':
    from fglab_core.project_store import atomic_json
    source=Path(sys.argv[1]);reply=source.with_name('reply.json')
    try:
        request=json.loads(source.read_text(encoding='utf8'))
        # A self watchdog also covers restricted /proc namespaces where a
        # parent cannot attach psutil to the child's namespace PID.
        import threading,time
        done=threading.Event();limit=(1.5*float(request['data'].get('settings',{}).get('memory_gb',2))+1)*1024**3
        def monitor():
            while not done.wait(.2):
                try:
                    if os.name=='posix':
                        rows=dict(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines());rss=int(rows['VmRSS'].split()[0])*1024
                    else:
                        import psutil
                        info=psutil.Process().memory_info();rss=getattr(info,'private',info.rss)
                    if rss>limit:
                        atomic_json(reply,{'ok':False,'error':'Локальный расчёт превысил профиль памяти; уменьшите модель или увеличьте бюджет.'});os._exit(75)
                except (OSError,ValueError,KeyError):pass
        threading.Thread(target=monitor,daemon=True).start()
        try:folder=execute(request['operation'],request['data'],lambda line:print(line,flush=True))
        finally:done.set()
        atomic_json(reply,{'ok':True,'folder':str(folder)})
    except BaseException as error:
        traceback.print_exc();atomic_json(reply,{'ok':False,'error':str(error)});sys.exit(1)
