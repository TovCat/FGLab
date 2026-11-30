"""Best-effort cleanup of diagnostics after a normal GUI shutdown only."""
from pathlib import Path
import os,shutil,tempfile,time

def alive(pid):
    try:
        pid=int(pid)
        if pid<=0:return False
        if os.name=='nt':
            import ctypes
            from ctypes import wintypes
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            kernel.OpenProcess.restype=wintypes.HANDLE
            handle=kernel.OpenProcess(0x1000,False,pid)
            if not handle:return ctypes.get_last_error()==5
            try:
                code=wintypes.DWORD();return bool(kernel.GetExitCodeProcess(wintypes.HANDLE(handle),ctypes.byref(code))) and code.value==259
            finally:kernel.CloseHandle(wintypes.HANDLE(handle))
        os.kill(pid,0);return True
    except (OSError,ValueError,TypeError):return False


def cleanup(roots=None,now=None):
    now=time.time() if now is None else now;errors=[]
    if roots is None:
        roots=[Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local/share'))/'FGLab',Path(tempfile.gettempdir())/'FGLab']
        from bootstrap import LOG
        if LOG is not None:roots.append(LOG.parent)
    for root in set(Path(p).absolute() for p in roots):
        if not root.is_dir() or root.is_symlink():continue
        # Never walk installed packages, projects, caches or user-selected files.
        for parent in (root,root/'engine-checks'):
            if not parent.is_dir() or parent.is_symlink():continue
            for directory in parent.iterdir():
                if not directory.name.startswith(('engine-check-','engine_check','occ-check-')) or not directory.is_dir() or directory.is_symlink():continue
                try:
                    marker=directory/'.probe-pid'
                    if marker.is_file() and alive(marker.read_text().strip()):continue
                    shutil.rmtree(directory)
                except OSError as error:errors.append(str(error))
        candidates=list(root.glob('*.log'))+list((root/'engines').glob('*.log'))
        logs=root/'logs'
        if logs.is_dir() and not logs.is_symlink():candidates.extend(logs.glob('*.log'))
        for path in candidates:
            try:
                if not path.is_symlink() and path.is_file() and now-path.stat().st_mtime>3*86400:
                    path.unlink()
                    companion=path.with_suffix('.log.progress')
                    if companion.is_file() and not companion.is_symlink():companion.unlink()
            except OSError as error:errors.append(str(error))
    return errors
