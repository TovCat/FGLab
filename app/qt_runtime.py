"""Qt runtime isolation and a real native-module probe; bootstrap imports stdlib only."""
import argparse
import json
import ntpath
import os
from pathlib import Path
import sys
import traceback

SUPPORTED_MIN=(6,8)
SUPPORTED_MAX=(6,13)
QT_ENV=('QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH','QML2_IMPORT_PATH','QML_IMPORT_PATH')

def windows_environment(environment,prefix):
    """Use DLL directories from one prefix, never from inherited Conda/Qt installs."""
    env=dict(environment);prefix=ntpath.normpath(str(prefix))
    system=env.get('SystemRoot',env.get('SYSTEMROOT',env.get('WINDIR',r'C:\Windows')))
    directories=[prefix,ntpath.join(prefix,'DLLs'),ntpath.join(prefix,'Library','bin'),
                 ntpath.join(prefix,'Scripts'),ntpath.join(system,'System32'),system,
                 ntpath.join(system,'System32','Wbem'),ntpath.join(system,'System32','WindowsPowerShell','v1.0')]
    env.setdefault('FGLAB_SCIENTIFIC_PATH',env.get('PATH',''))
    env['PATH']=';'.join(dict.fromkeys(directories))
    for key in (*QT_ENV,'PYTHONHOME','PYTHONPATH','CONDA_DLL_SEARCH_MODIFICATION_ENABLE'):
        env.pop(key,None)
    env['QT_API']='pyside6'
    return env

def configure_process():
    if any(k.startswith(('PyQt5','PyQt6','PySide2')) for k in sys.modules):raise RuntimeError('FGLab Qt requires a clean PySide6 process.')
    if 'tkinter' in sys.modules:raise RuntimeError('Start Qt separately from the legacy Tk client.')
    if os.name=='nt':
        clean=windows_environment(os.environ,sys.prefix)
        for key in (*QT_ENV,'PYTHONHOME','PYTHONPATH','CONDA_DLL_SEARCH_MODIFICATION_ENABLE'):
            os.environ.pop(key,None)
        os.environ.update(clean)
    os.environ['QT_API']='pyside6'

def loaded_qt_libraries():
    if os.name!='nt':return []
    import ctypes as c
    from ctypes import wintypes as w
    kernel=c.WinDLL('kernel32',use_last_error=True);psapi=c.WinDLL('psapi',use_last_error=True)
    kernel.GetCurrentProcess.restype=w.HANDLE
    psapi.EnumProcessModules.argtypes=[w.HANDLE,c.POINTER(w.HMODULE),w.DWORD,c.POINTER(w.DWORD)]
    kernel.GetModuleFileNameW.argtypes=[w.HMODULE,w.LPWSTR,w.DWORD]
    modules=(w.HMODULE*2048)();needed=w.DWORD()
    if not psapi.EnumProcessModules(kernel.GetCurrentProcess(),modules,c.sizeof(modules),c.byref(needed)):return []
    paths=[]
    for module in modules[:min(2048,needed.value//c.sizeof(w.HMODULE))]:
        buffer=c.create_unicode_buffer(32768)
        if kernel.GetModuleFileNameW(module,buffer,len(buffer)):
            name=ntpath.basename(buffer.value).lower()
            if name.startswith(('qt6','pyside6','shiboken6')):paths.append(buffer.value)
    return paths[:128]

def probe(report_path=None, progress=None):
    import platform
    result={'schema':1,'status':'starting','stage':'configure','executable':sys.executable,
            'prefix':sys.prefix,'base_prefix':sys.base_prefix,'loaded_qt_libraries':[],
            'OS':platform.platform(),'machine':platform.machine(),'Python':sys.version}
    stages=[
        ('configure','Изоляция Python'),
        ('Qt native imports','Проверка библиотек Qt'),
        ('Qt platform plugin','Проверка платформенного модуля Qt'),
        ('scientific imports and QtAgg','Загрузка научных библиотек'),
        ('QtAgg render','Проверка отрисовки графиков'),
        ('native image and SVG rendering','Проверка изображений и SVG'),
    ]
    def stage(name, notify=True):
        result['stage']=name
        if progress is not None and notify:
            from startup_progress import publish
            i=next(i for i,(key,_) in enumerate(stages) if key==name)
            lo,hi=progress
            publish(lo+(hi-lo)*i//(len(stages)-1),stages[i][1])
        if report_path:
            p=Path(report_path);p.parent.mkdir(parents=True,exist_ok=True)
            tmp=p.with_name(p.name+'.tmp');tmp.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8');tmp.replace(p)
    app=widget=canvas=None
    try:
        if not (3,11)<=sys.version_info[:2]<(3,14):raise RuntimeError('Supported Python versions: 3.11 through 3.13.')
        stage('configure');configure_process();stage('Qt native imports')
        import PySide6,shiboken6
        result.update(binding_version=PySide6.__version__,binding_path=PySide6.__file__,shiboken_path=shiboken6.__file__)
        version=tuple(int(v) for v in PySide6.__version__.split('.')[:2])
        if not SUPPORTED_MIN<=version<SUPPORTED_MAX:raise RuntimeError('Supported Qt bindings: 6.8 through 6.12.')
        if PySide6.__version__!=shiboken6.__version__:raise RuntimeError('PySide6 and shiboken6 versions differ.')
        if os.name=='nt' and not Path(PySide6.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
            raise RuntimeError('Qt is inherited from outside this Python prefix; mixed runtimes are not accepted.')
        from PySide6.QtCore import qVersion
        result['Qt_version']=qVersion()
        if tuple(map(int,qVersion().split('.')[:2]))!=version:raise RuntimeError('Qt DLL version differs from the binding version.')
        from PySide6.QtGui import QImage,QPainter,QColor
        from PySide6.QtWidgets import QApplication,QWidget
        from PySide6.QtSvg import QSvgRenderer
        from PySide6.QtSvgWidgets import QSvgWidget
        from PySide6.QtOpenGLWidgets import QOpenGLWidget
        stage('Qt platform plugin')
        app=QApplication.instance() or QApplication(['FGLab runtime check'])
        result['platform_plugin']=app.platformName()
        widget=QWidget();widget.resize(64,64);widget.ensurePolished()
        stage('scientific imports and QtAgg')
        import numpy as np,scipy.linalg,gemmi,cairosvg,cairocffi,psutil,ijson
        import openpyxl, matplotlib, scipy
        from packaging.version import Version
        for module,ver,low,high in [('openpyxl',openpyxl.__version__,'3.1.5','3.2'),('SciPy',scipy.__version__,'1.16.3','2'),('Matplotlib',matplotlib.__version__,'3.9','3.11')]:
            if not Version(low)<=Version(ver)<Version(high):raise RuntimeError(f'{module}: требуется >= {low}, < {high}; установлена {ver}.')
        from rdkit import Chem
        from PIL import Image
        scipy.linalg.svd(np.eye(2));assert Chem.MolFromSmiles('O') is not None
        stage('QtAgg render')
        from matplotlib.figure import Figure
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        figure=Figure(figsize=(1,1),dpi=50);figure.add_subplot().plot([0,1],[0,1]);canvas=FigureCanvasQTAgg(figure);canvas.draw()
        stage('native image and SVG rendering')
        image=QImage(16,16,QImage.Format.Format_ARGB32);image.fill(QColor('white'))
        renderer=QSvgRenderer(b'<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16"><rect width="16" height="16" fill="#00ff00"/></svg>')
        if not renderer.isValid():raise RuntimeError('SVG backend is unavailable.')
        painter=QPainter(image);renderer.render(painter);painter.end()
        if image.pixelColor(8,8).name()!='#00ff00':raise RuntimeError('Qt image/SVG render failed.')
        result['status']='ok';result['native_render']=True
    except Exception as error:
        result.update(status='failed',error=type(error).__name__+': '+str(error),traceback=traceback.format_exc())
    finally:
        try:result['loaded_qt_libraries']=loaded_qt_libraries()
        except Exception as error:result['dll_diagnostic_error']=str(error)
        if app is not None:
            from PySide6.QtCore import QCoreApplication,QEvent
            for obj in (canvas,widget):
                if obj is not None:obj.close();obj.deleteLater()
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        stage(result['stage'],notify=False)
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--probe',action='store_true');parser.add_argument('--report')
    parser.add_argument('--progress',type=int,nargs=2)
    args=parser.parse_args()
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    result=probe(args.report,args.progress)
    print(json.dumps(result,ensure_ascii=False),flush=True);sys.exit(0 if result['status']=='ok' else 1)
