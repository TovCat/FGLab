"""Standard-library-only bootstrap, persistent crash log and isolated engine probes."""
import os
import sys
import threading
from pathlib import Path
from datetime import datetime

LOG = None
_LOG_STREAM = None
_DLL_HANDLES = []
_LOG_LOCK = threading.Lock()

def stage(message):
    line = f'{datetime.now().isoformat(timespec="milliseconds")} [PID {os.getpid()}] {message}\n'
    if _LOG_STREAM is not None:
        with _LOG_LOCK:
            _LOG_STREAM.write(line)
            _LOG_STREAM.flush()

def setup():
    global LOG, _LOG_STREAM
    import tempfile
    requested = os.environ.get('FGLAB_LOG')
    candidates = ([Path(requested)] if requested else []) + [
        Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'FGLab' / 'last_error.log',
        Path(tempfile.gettempdir()) / 'FGLab' / 'last_error.log',
    ]
    last_error = None
    for path in candidates:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            _LOG_STREAM = path.open('a', encoding='utf-8', buffering=1)
            LOG = path
            os.environ['FGLAB_LOG'] = str(path)
            break
        except OSError as exc:
            last_error = exc
    if LOG is None:
        raise OSError(f'Cannot create startup journal: {last_error}')
    if sys.stderr is None:
        sys.stderr = _LOG_STREAM
    if sys.stdout is None:
        sys.stdout = _LOG_STREAM
    import faulthandler
    faulthandler.enable(file=sys.stderr, all_threads=True)
    stage(f'Python bootstrap entered: {sys.version.split()[0]}; executable={sys.executable}')
    runtime = Path(sys.executable).resolve().parent
    if os.name == 'nt':
        paths = [runtime / 'Library' / 'bin', runtime, runtime / 'DLLs']
        for path in paths:
            if path.is_dir():
                _DLL_HANDLES.append(os.add_dll_directory(str(path)))
        os.environ['PATH'] = os.pathsep.join(str(p) for p in paths) + os.pathsep + os.environ.get('PATH', '')
        stage('Bundled Python DLL directories registered')
    stage('Bootstrap completed')

def probe(name):
    stage(f'BEGIN probe {name}')
    if name == 'python':
        import json
        import struct
        print(json.dumps({'python': sys.version, 'bits': struct.calcsize('P') * 8,
                          'executable': sys.executable, 'journal': str(LOG)}, ensure_ascii=False), flush=True)
    elif name == 'qt':
        from qt_runtime import probe as qt_probe
        import json
        result=qt_probe();print(json.dumps(result,ensure_ascii=False),flush=True)
        if result['status']!='ok':raise RuntimeError(result.get('error','Qt runtime probe failed.'))
    elif name == 'numpy':
        import numpy as np
        a = np.array([[2., 1.], [1., 3.]])
        np.testing.assert_allclose(a @ np.linalg.inv(a), np.eye(2), atol=1e-12)
        print(f'NumPy {np.__version__}; BLAS/LAPACK operation OK', flush=True)
    elif name == 'scipy':
        import numpy as np
        import scipy
        from scipy.linalg import solve
        np.testing.assert_allclose(solve([[2., 1.], [1., 3.]], [1., 2.]), [.2, .6])
        print(f'SciPy {scipy.__version__}; linear solve OK', flush=True)
    elif name == 'gemmi':
        import gemmi
        cell = gemmi.UnitCell(10, 11, 12, 90, 95, 100)
        assert cell.volume > 0
        print(f'Gemmi {gemmi.__version__}; unit cell OK', flush=True)
    elif name == 'orca':
        import tempfile
        from fglab_core.orca_backend import calculate
        parent=LOG.parent if LOG else Path(tempfile.gettempdir())/'FGLab';parent.mkdir(parents=True,exist_ok=True)
        directory=Path(tempfile.mkdtemp(prefix='orca-check-',dir=parent))
        result=calculate(['H','H'],[[0.,0.,0.],[0.,0.,.74]],0,1,{'functional':'hf','basis':'sto-3g','cores':1,'memory_gb':.5,'orca_acceleration':'none'},directory)
        energy=result['energy_hartree']
        if not -1.5<energy<-.5:raise RuntimeError('Unexpected H2 energy: '+str(energy))
        print('ORCA '+str(result.get('version'))+' H2 SCF OK; E='+str(energy),flush=True)
    elif name == 'occ':
        import tempfile
        from fglab_core.occ_engine import probe as probe_occ
        parent=LOG.parent/'engine-checks';parent.mkdir(parents=True,exist_ok=True)
        directory=Path(tempfile.mkdtemp(prefix='occ-check-',dir=parent))
        (directory/'.probe-pid').write_text(str(os.getpid()))
        print(probe_occ(directory),flush=True)
    stage(f'PASS probe {name}')

def probe_command(name):
    return [sys.executable, '-I', '-X', 'utf8', '-X', 'faulthandler', '-u',
            str(Path(__file__).with_name('main.py')), '--probe', name]

def run_probe(name, timeout=180, on_process=None, cancel_event=None):
    import subprocess
    stage(f'Launching isolated probe {name}')
    try:
        if cancel_event is not None and cancel_event.is_set():
            return False, f'{name}: cancelled'
        with subprocess.Popen(probe_command(name), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding='utf-8', errors='replace',
                              start_new_session=os.name!='nt' and on_process is not None,
                              creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0) as process:
            if on_process is not None:on_process(process)
            if cancel_event is not None and cancel_event.is_set():process.terminate()
            try:
                output,_ = process.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                from fglab_core.orca_runtime import terminate_tree
                terminate_tree(process)
                output,_ = process.communicate()
                stage(f'FAIL probe {name}: timeout {timeout}s; {output}')
                return False, f'{name}: timeout {timeout}s\n{output}'
            code = process.returncode & 0xffffffff
    finally:
        if on_process is not None:on_process(None)
    stage(f'Probe {name} exit=0x{code:08X}; output:\n{output}')
    return code == 0, f'{name}: 0x{code:08X}\n{output}'

def doctor():
    from fglab_core.task_messages import event
    failures = []
    names=('python', 'qt', 'numpy', 'scipy', 'gemmi', 'orca', 'occ')
    event(print,'plan',counts={'checks_total':len(names),'checks_done':0})
    event(print,'phase',phase='checks',completed=0,total=len(names),unit='проверок',message='Проверка библиотек и настоящих расчётов движков')
    for i,name in enumerate(names,1):
        event(print,'detail',message='Проверяется '+name)
        ok, report = run_probe(name)
        print(report, flush=True)
        if not ok:
            failures.append(name)
        event(print,phase='checks',completed=i,total=len(names),unit='проверок',counts={'checks_done':i},message=name+(': OK' if ok else ': ошибка'))
    print(f'Journal: {LOG}', flush=True)
    stage('Doctor completed; failures=' + ','.join(failures))
    event(print,'finish',status='failed' if failures else 'completed',message='Ошибки: '+', '.join(failures) if failures else 'Все проверки пройдены')
    return 1 if failures else 0

def report_exception():
    import traceback
    report = traceback.format_exc()
    stage('Python exception:\n' + report)
    print(report, file=sys.stderr, flush=True)
    if os.environ.get('FGLAB_WORKER_ERROR'):
        from fglab_core.project_store import atomic_json
        from fglab_core.task_messages import event
        error=sys.exc_info()[1];message=type(error).__name__+': '+str(error)
        try:atomic_json(os.environ['FGLAB_WORKER_ERROR'],{'exception':type(error).__name__,'message':str(error),'traceback':report})
        except OSError:pass # A full disk must not hide the original traceback.
        event(lambda line:print(line,flush=True),'finish',status='failed',message='Ошибка: '+message)
    if len(sys.argv) == 1 and os.name == 'nt' and not os.environ.get('FGLAB_CAPTURED_STDIO'):
        # Avoid loading Tk again while handling a possible Tk failure.
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, report + '\nЖурнал:\n' + str(LOG), 'FGLab', 16)

