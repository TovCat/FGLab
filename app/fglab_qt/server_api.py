"""Qt server startup with the unchanged singleton, RPC and scientific scheduler."""
from pathlib import Path
import os,subprocess,sys,time
from fglab_core import server_queue as rpc
request=rpc.request
KINDS=rpc.KINDS
TERMINAL=rpc.TERMINAL
VERSION=rpc.VERSION

def ensure_server(app_root,timeout=20,root=None):
    root=Path(root or rpc.home())
    try:
        info=request('ping',root=root)
        if info['version']!=VERSION:
            request('show',root=root);raise RuntimeError('Завершите сервер предыдущей версии после окончания его задач.')
        return info
    except (OSError,ValueError):pass
    root.mkdir(parents=True,exist_ok=True);env=os.environ.copy();env['FGLAB_SERVER_HOME']=str(root)
    if env.get('FGLAB_SCIENTIFIC_PATH'):env['PATH']=env['FGLAB_SCIENTIFIC_PATH']
    for key in ('QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH','QML_IMPORT_PATH','QML2_IMPORT_PATH','FGLAB_STARTUP_LOG','FGLAB_STARTUP_PROGRESS','FGLAB_CAPTURED_STDIO'):env.pop(key,None)
    python=Path(sys.executable)
    if os.name=='nt' and python.with_name('pythonw.exe').is_file():python=python.with_name('pythonw.exe')
    with (root/'startup.log').open('ab') as output:
        subprocess.Popen([str(python),'-I','-X','utf8',str(Path(app_root)/'app/qt_main.py'),'--server'],stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,env=env,close_fds=True,**rpc.detached())
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:return request('ping',timeout=.5,root=root)
        except (OSError,ValueError):time.sleep(.1)
    raise RuntimeError('FGLab-Server не запустился. Журнал: '+str(root/'startup.log'))
