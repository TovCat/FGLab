"""Shared Python runtime. ORCA is detected separately and is never compiled."""
from pathlib import Path
import os,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))

def data_root():
    return Path(os.environ.get('FGLAB_ENGINE_HOME') or Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local/share'))/'FGLab'/'engines').resolve()

def check(python,log=print):
    import subprocess
    # Scientific children need no QApplication, platform plugin or GUI heap.
    code="import os,sys;from pathlib import Path;p=Path(sys.executable).parent;handles=[os.add_dll_directory(str(x)) for x in (p/'Library/bin',p/'DLLs',p) if os.name=='nt' and x.is_dir()];import numpy,scipy,gemmi,rdkit,psutil,ijson;print('SCIENTIFIC_RUNTIME_OK')"
    try:
        result=subprocess.run([str(python),'-I','-X','utf8','-c',code],capture_output=True,text=True,encoding='utf8',errors='replace',timeout=60)
        return result.returncode==0,result.stdout+result.stderr
    except (OSError,subprocess.TimeoutExpired) as error:return False,str(error)

def ensure(log=print):
    from client_runtime import ensure as client_ensure
    python=client_ensure();return python,{'python':python,'backend':'ORCA external'}

if __name__=='__main__':
    import subprocess,json
    if '--check' in sys.argv:
        ok,info=check(sys.executable);print(info);raise SystemExit(0 if ok else 1)
    python,info=ensure();print('FGLAB_PYTHON '+python,flush=True)
    if '--launch' in sys.argv or '--doctor' in sys.argv:raise SystemExit(subprocess.call([python,'-I','-X','utf8',str(Path(__file__).with_name('main.py'))]+(['--doctor'] if '--doctor' in sys.argv else [])))
