"""Conda solver proposes ABI-compatible updates; installation needs consent."""
from pathlib import Path
import json,os,shutil,subprocess,sys,time

def environment_key():
    import hashlib
    spec=Path(__file__).resolve().parents[1]/'source/runtime-dependencies.json'
    return {'python':str(Path(sys.executable).resolve()),'prefix':str(Path(sys.prefix).resolve()),
            'spec_sha256':hashlib.sha256(spec.read_bytes()).hexdigest()}


def status(stamp=None,key=None):
    import math
    from fglab_core.preferences import config_path
    stamp=Path(stamp) if stamp is not None else config_path().with_name('package-update-check.json')
    try:
        saved=json.loads(stamp.read_text(encoding='utf8'))
        if saved.get('environment')!=(key if key is not None else environment_key()):return {}
        started=float(saved.get('attempt_at',saved.get('checked_at')))
        if not math.isfinite(started):return {}
        if saved.get('schema')==1:return {'attempt_at':started,'state':'legacy'}
        return saved
    except (OSError,ValueError,TypeError,AttributeError):return {}


def check_if_due(log=print,*,now=None,stamp=None,interval_hours=None,manual=False):
    """Record attempts before Conda. The caller owns the interprocess lease."""
    import math
    from fglab_core.preferences import load,config_path
    from fglab_core.project_store import atomic_json
    now=time.time() if now is None else float(now)
    hours=load()[0]['update_check_hours'] if interval_hours is None else float(interval_hours)
    if not math.isfinite(hours) or not 24<=hours<=8760:raise ValueError('Интервал проверки: 24…8760 часов.')
    stamp=Path(stamp) if stamp is not None else config_path().with_name('package-update-check.json')
    key=environment_key();old=status(stamp,key)
    if old and not manual and now-old['attempt_at']<hours*3600:
        log('Проверка обновлений пропущена по расписанию.')
        return {'state':'skipped','record':old}
    attempt={'schema':2,'environment':key,'attempt_at':now,'state':'checking'}
    try:atomic_json(stamp,attempt)
    except OSError as error:return {'state':'storage_error','detail':str(error)}
    plan=None
    try:
        plan=check(log)
        outcome='updates' if plan else 'current'
        detail=''
    except UpdateUnavailable as error:outcome,detail='unavailable',str(error)
    except Exception as error:outcome,detail='error',str(error)
    attempt.update(state=outcome,detail=detail,finished_at=time.time())
    try:atomic_json(stamp,attempt)
    except OSError as error:return {'state':'storage_error','detail':str(error)}
    return {'state':outcome,'record':attempt,'plan':plan}


class UpdateUnavailable(RuntimeError):
    pass

def manager():
    from ensure_runtime import data_root
    candidates=[os.environ.get('FGLAB_CONDA'),shutil.which('conda'),data_root().parent/'miniforge'/('Scripts/conda.exe' if os.name=='nt' else 'bin/conda')]
    for path in candidates:
        if not path or not Path(path).is_file():continue
        path=Path(path).resolve();base=path.parent.parent;python=base/('python.exe' if os.name=='nt' else 'bin/python')
        if path.suffix.lower() in ('.bat','.cmd'):path=base/'Scripts/conda.exe'
        if path.is_file() and python.is_file() and python.resolve()!=Path(sys.executable).resolve():return str(path),str(python)
    return None

def proposed_updates(payload,installed):
    if not payload.get('success',False):raise RuntimeError(payload.get('message','Conda не смогла проверить обновления.'))
    changes=[]
    for p in payload.get('actions',{}).get('LINK',[]):
        if p['name'] not in installed:continue
        old=installed[p['name']];before=old.get('build_string',old.get('build'));after=p.get('build_string',p.get('build'))
        if p['version']==old['version'] and (before is None or after is None or before==after):continue
        suffix=lambda version,build:version+(' ['+str(build)+']' if build is not None else '')
        changes.append({'name':p['name'],'old':suffix(old['version'],before),'new':suffix(p['version'],after)})
    return sorted(changes,key=lambda p:p['name'])

def check(log=print):
    prefix=Path(sys.prefix);meta=prefix/'conda-meta'
    if not meta.is_dir():raise UpdateUnavailable('Среда не управляется Conda.')
    found=manager()
    if not found:raise UpdateUnavailable('Не найден отдельный Conda / Miniforge.')
    conda,supervisor=found
    config=json.loads(Path(__file__).resolve().parents[1].joinpath('source/runtime-dependencies.json').read_text())
    # Keep the supported Python/postprocessing profile; ORCA is independent.
    specs=[p for p in config['packages']+config.get('windows_packages',[]) if any(c in p for c in '=<>')]
    command=[conda,'install','-p',str(prefix),'--override-channels','-c',config['channel'],'--update-all',*specs]
    installed={}
    for file in meta.glob('*.json'):
        p=json.loads(file.read_text());installed[p['name']]=p
    log('Проверка доступных обновлений пакетов…')
    result=subprocess.run([*command,'--dry-run','--json'],capture_output=True,text=True,encoding='utf8',errors='replace',timeout=90,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    payload=json.loads(result.stdout)
    updates=proposed_updates(payload,installed)
    if not updates:log('Доступных обновлений в совместимом профиле нет.');return None
    # Use the solver's exact versions and builds, rather than solve again later.
    link=payload.get('actions',{}).get('LINK',[])
    exact=[p.get('channel','conda-forge')+'::'+p['name']+'='+p['version']+'='+p['build_string' if 'build_string' in p else 'build'] for p in link]
    return {'updates':updates,'supervisor':supervisor,'command':[conda,'install','-y','-p',str(prefix),'--override-channels','-c',config['channel'],*specs,*exact]}

def supervisor_environment(supervisor):
    # Do not feed target-environment DLL/Tcl paths into Miniforge base Python.
    env=os.environ.copy();base=Path(supervisor).resolve().parent
    if base.name=='bin':base=base.parent
    for key in ('PYTHONHOME','PYTHONPATH','TCL_LIBRARY','TK_LIBRARY','PSIDATADIR','CONDA_PREFIX','CONDA_DEFAULT_ENV','CONDA_PROMPT_MODIFIER','FGLAB_STARTUP_PROGRESS'):
        env.pop(key,None)
    target=Path(sys.prefix).resolve()
    keep=[]
    for entry in env.get('PATH','').split(os.pathsep):
        if not entry:continue
        try:
            if Path(entry).resolve().is_relative_to(target):continue
        except (OSError,ValueError):pass
        keep.append(entry)
    env['PATH']=os.pathsep.join([str(base),str(base/'Library/bin'),str(base/'DLLs'),str(base/'Scripts'),*keep]);env['PYTHONUTF8']='1';env['PYTHONIOENCODING']='utf-8'
    return env

def launch(plan,pump=lambda:None,timeout=30,parent_pid=None):
    from ensure_runtime import data_root
    from datetime import datetime
    import uuid
    path=data_root()/('update-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8]+'.json')
    path.parent.mkdir(parents=True,exist_ok=True)
    restart_python=Path(sys.executable)
    if os.name=='nt' and restart_python.with_name('pythonw.exe').is_file():restart_python=restart_python.with_name('pythonw.exe')
    payload={**plan,'handshake':True,'show_progress':os.name=='nt','parent_pid':os.getpid() if parent_pid is None else int(parent_pid),'restart':[str(restart_python),'-I','-X','utf8',str(Path(__file__).with_name('main.py'))]}
    path.write_text(json.dumps(payload),encoding='utf8')
    # No new console / Windows Terminal handoff, and no inherited broken pipes.
    # The detached supervisor and its Conda child write directly to a durable log.
    options={'stdin':subprocess.DEVNULL,'close_fds':True,'cwd':str(path.parent),'env':supervisor_environment(plan['supervisor'])}
    if os.name=='nt':options['creationflags']=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_BREAKAWAY_FROM_JOB
    else:options['start_new_session']=True
    with path.with_suffix('.log').open('ab',buffering=0) as output:
        process=subprocess.Popen([plan['supervisor'],'-I','-X','utf8',str(Path(__file__).with_name('update_runner.py')),str(path)],stdout=output,stderr=subprocess.STDOUT,**options)
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        pump()
        if path.with_suffix('.ready').is_file():
            path.with_suffix('.commit').write_text('approved',encoding='ascii')
            return path,process.pid
        if process.poll() is not None:break
        time.sleep(.05)
    path.with_suffix('.cancel').write_text('cancelled',encoding='ascii')
    try:detail=path.with_suffix('.log').read_text(encoding='utf8',errors='replace')[-4000:]
    except OSError:detail='Журнал недоступен.'
    raise RuntimeError('Обновление не запущено; FGLab продолжит работу.\n'+detail+'\nЖурнал: '+str(path.with_suffix('.log')))
