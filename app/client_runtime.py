"""Lightweight GUI environment; starting the client never builds a QC engine."""
from pathlib import Path
import json,os,shutil,subprocess,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from ensure_runtime import data_root
from startup_progress import Stage,publish
from startup_trace import record

def check(python, start=4, end=13):
    try:
        args=[str(python),'-I','-X','utf8',str(Path(__file__).with_name('qt_runtime.py')),'--probe','--progress',str(start),str(end)]
        if os.environ.get('FGLAB_STARTUP_LOG'):args+=['--report',os.environ['FGLAB_STARTUP_LOG']+'.qt-runtime.json']
        p=subprocess.run(args,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=60);return p.returncode==0,p.stdout+p.stderr
    except (OSError,subprocess.TimeoutExpired) as error:return False,str(error)
def ensure():
    root=data_root();env=root/'qt-client-0.8.0-73';python=env/('python.exe' if os.name=='nt' else 'bin/python')
    ok,info=check(python,14,17)
    if ok:
        return str(python)
    conda=os.environ.get('FGLAB_CONDA') or shutil.which('conda') or str(root.parent/'miniforge'/('Scripts/conda.exe' if os.name=='nt' else 'bin/conda'))
    config=json.loads(Path(__file__).resolve().parents[1].joinpath('source/runtime-dependencies.json').read_text())
    if env.exists() and not (env/'conda-meta/history').is_file():env.rename(env.with_name(env.name+'.incomplete-'+__import__('uuid').uuid4().hex))
    command=[conda,'install' if (env/'conda-meta/history').is_file() else 'create','-y','-p',str(env),'--override-channels','--strict-channel-priority','-c',config['channel'],*config['packages'],*config.get('windows_packages',[])]
    stage=Stage(17,23,'Установка зависимостей интерфейса', estimated=False)
    with subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding='utf8',errors='replace') as process:
        markers={'Collecting package metadata':'Получение списка пакетов',
                 'Solving environment':'Подбор совместимых версий',
                 'Downloading and Extracting Packages':'Загрузка и распаковка пакетов',
                 'Preparing transaction':'Подготовка установки',
                 'Verifying transaction':'Проверка установки',
                 'Executing transaction':'Установка пакетов'}
        for line in process.stdout:
            label=next((title for marker,title in markers.items() if marker in line),None)
            if label and label!=stage.label:
                stage.label=label
                publish(stage.value,label)
            stage.update(line)
            print(line,end='',flush=True)
        code=process.wait()
    if code:raise subprocess.CalledProcessError(code,command)
    publish(stage.value,'Проверка установленных зависимостей')

    ok,info=check(python,23,24)
    if not ok:raise RuntimeError(info)
    return str(python)
if __name__=='__main__':
    if '--check' in sys.argv:
        ok,info=check(sys.executable);print(info);sys.exit(0 if ok else 1)
    try:python=ensure()
    except Exception as error:
        record('A','A02','failed',0,'Подготовка Python и Qt',error=str(error))
        raise
    record('A','A02','done',12,'Подготовка Python и Qt')
    record('A','A01','done',25,'Проверка среды исполнения')
    publish(25,'Загрузка приложения')
    os.environ['FGLAB_BOOTSTRAP_COMPLETE']='installed'
    args=['--doctor'] if '--doctor' in sys.argv else []
    sys.exit(subprocess.call([python,'-I','-X','utf8','-u',str(Path(__file__).with_name('main.py')),*args]))
