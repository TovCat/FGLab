"""Machine-local renderer choice and crash latch before entering a native GPU driver.

A Python exception handler cannot recover a hung driver. GPU is the default.
A stale native-session marker uses CPU for that session, without editing preferences.
"""
from pathlib import Path
import atexit,json,os
_LOCKED=False
_MARKER=None

def root():
    from .preferences import config_path
    return config_path().parent/'graphics-sessions'

def alive(pid,birth="unknown"):
    from .memory_budget import alive as process_alive
    return process_alive(pid,birth)

def begin():
    global _LOCKED,_MARKER
    from .preferences import load
    if _LOCKED:raise OSError('GPU отключён после незавершённого сеанса. Используется CPU.')
    settings,_=load()
    if os.environ.get('FGLAB_3D_CPU')=='1' or settings.get('renderer_mode','gpu')!='gpu':raise OSError('Безопасная 3D-отрисовка CPU; OpenGL можно выбрать в Настройках → Графика.')
    if _MARKER is not None:return
    folder=root();folder.mkdir(parents=True,exist_ok=True)
    stale=[]
    for file in folder.glob('*.json'):
        try:row=json.loads(file.read_text(encoding='utf8'));pid=int(row['pid'])
        except (OSError,ValueError,KeyError,TypeError):continue
        if not alive(pid,row.get('birth','unknown')):stale.append(file)
    if stale:
        _LOCKED=True
        for file in stale:file.replace(file.with_suffix('.failed'))
        raise OSError('Предыдущий сеанс OpenGL завершился аварийно. В этом сеансе выбран CPU; настройки не изменены, диагностические маркеры сохранены.')
    from .memory_budget import identity
    _MARKER=folder/(str(os.getpid())+'.json');_MARKER.write_text(json.dumps({'pid':os.getpid(),'birth':identity(),'phase':'native OpenGL session'}),encoding='utf8');atexit.register(finish)

def finish():
    global _MARKER
    if _MARKER is not None:
        try:_MARKER.unlink(missing_ok=True)
        except OSError:pass
        _MARKER=None


def disable(error):
    global _LOCKED
    _LOCKED=True
    try:
        root().mkdir(parents=True,exist_ok=True);(root()/'last-error.txt').write_text(str(error),encoding='utf8')
    except (OSError,ValueError):pass


def blocked():return _LOCKED
