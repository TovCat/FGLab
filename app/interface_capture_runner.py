"""Separate UI-only demo process. Never a quantum worker or normal project."""
from pathlib import Path
import argparse,faulthandler,json,sys,tempfile,time,traceback
PROCESS_ORIGIN = time.perf_counter_ns()
faulthandler.enable(all_threads=True)
ROOT=Path(__file__).resolve().parent;sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--session',type=Path,required=True);args=parser.parse_args();config=json.loads(args.session.read_text(encoding='utf-8'));session=Path(config['session']);(session/'temp').mkdir(exist_ok=True);tempfile.tempdir=str(session/'temp')
    if config.get('profile')=='startup.preload':
        return startup_preload(session,config)
    from fglab_qt.runtime import configure
    configure()
    import cairocffi,cairosvg  # Fail before constructing painters if runtime is incomplete.
    from fglab_core.project_store import atomic_json
    from PySide6.QtCore import QTimer,QObject,QEvent,Qt
    from PySide6.QtWidgets import QApplication,QWidget
    from fglab_qt.main_window import MainWindow
    from fglab_qt.interface_capture import InterfaceCapture
    from fglab_qt.interface_demo import DemoSession
    import os
    os.environ['FGLAB_INTERFACE_DEMO']='1'
    profile_key=config.get('profile')
    profiler=None
    copy_root=None
    if profile_key and not config['demo']:
        from fglab_qt.profile_project_copy import project_copy
        copy_root=session/'temp/project-copy'
        dataset=project_copy(config['project_source'],copy_root)
    atomic_json(session/'preferences.json',config['preferences'])
    if profile_key:
        from fglab_qt.ui_profiler import ProfilingApplication
        app=ProfilingApplication([sys.argv[0]])
    else:
        app=QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName('FGLab');app.setOrganizationName('FGLab')
    from fglab_qt import __version__
    app.setApplicationVersion(__version__)
    from fglab_core.colors import set_colors
    from fglab_core.surface_colors import set_colors as set_surface_colors
    set_colors(config['preferences']['atom_colors']);set_surface_colors(config['preferences']['isosurface_colors'])
    if profile_key:
        from fglab_qt.ui_profiler import UiProfiler,sha_file
        if config['demo']:
            from hashlib import sha256
            files=[Path(__file__).resolve().parent/'fglab_qt'/name for name in tuple(p.name for p in sorted((ROOT/'fglab_qt').glob('interface_demo*.py')))]
            files+=sorted((ROOT/'fglab_qt/assets/demo_data').glob('*.cif'))
            dataset={'kind':'synthetic_demo','sha256':sha256(''.join(sha_file(f) for f in files).encode()).hexdigest()}
        profiler=UiProfiler(session/'capture/performance',profile_key,dataset,PROCESS_ORIGIN,config['preferences'])
    w=MainWindow(ROOT.parent,config['preferences']);w._skip_project_prompt=True;w.resize(1440,871);w.setWindowTitle('FGLab · ДЕМО-ДАННЫЕ · тест интерфейса');w.server_timer.stop();w.server_probe.close();w.autosave_timer.stop()
    class DemoTitles(QObject):
        def eventFilter(self,obj,event):
            if event.type() in (QEvent.Type.Show,QEvent.Type.WindowTitleChange) and isinstance(obj,QWidget) and obj.isWindow() and obj.windowType()!=Qt.WindowType.ToolTip and '[ДЕМО]' not in obj.windowTitle():obj.setWindowTitle('[ДЕМО] '+obj.windowTitle())
            return False
    if profiler:
        profiler.duration('qt_window_proxy','MainWindow',PROCESS_ORIGIN,source='child entry',phase='constructed')
    if config['demo']:
        titles=DemoTitles(app);app.installEventFilter(titles)
        demo=DemoSession(w,session);w._demo_session=demo
    else:
        demo=None
        from fglab_qt.projects import load_project
        w.apply_project(load_project(copy_root))
    plan=None
    if config.get('scene_keys'):
        from fglab_qt.interface_capture_catalog import scenes
        keys=set(config['scene_keys']);plan=[s for s in scenes(w,demo=bool(demo)) if s.key in keys]
        if keys!={s.key for s in plan}:raise ValueError('Неизвестные сцены теста: '+str(keys-{s.key for s in plan}))
    capture=InterfaceCapture(w,session/'capture',scenes=plan,notify=False,timeout_ms=20000,prepare_scene=demo.prepare if demo else None,demo=bool(demo),capture_data=demo.describe if demo else None,profiler=profiler,profile_passive=config.get('profile_passive',False),profile_screenshots=config.get('profile_screenshots',True))
    def exception(kind,error,tb):
        traceback.print_exception(kind,error,tb)
        if capture.active:
            capture.record('error',(capture.current.key if capture.current else 'qt-callback')+'/callback','Ошибка обработчика Qt',reason=str(error),traceback=''.join(traceback.format_exception(kind,error,tb)))
            capture.close_scene();capture.phase='next'
    sys.excepthook=exception
    timer=QTimer(w);timer.setInterval(500)
    def heartbeat():
        capture.journal.put(session/'heartbeat.json',{'sequence':time.monotonic_ns(),'phase':capture.phase,'scene':capture.current.title if capture.current else None,'captured':sum(r['status']=='captured' for r in capture.records),'profile':profile_key,'samples':profiler.count if profiler else 0})
        if (session/'CANCEL').exists() and capture.active:capture.cancel()
    timer.timeout.connect(heartbeat);heartbeat();timer.start()
    def finished(report):
        timer.stop()
        try:atomic_json(session/'finished.json',{'status':report['status'],'archive':capture.archive})
        except OSError as error:print('Журнал завершения:',error,file=sys.stderr)
        if demo:
            for worker in demo.workers.values():worker.close()
        w.geometry.saved_signature=w.geometry.m.signature();w.drawing.saved_signature=w.drawing.canvas.structure.signature();w.shutdownCompleted.connect(app.quit);w.close()
    capture.finished.connect(finished);w.show();QTimer.singleShot(500,capture.start)
    try:
        return app.exec()
    finally:
        if profiler and not profiler.stop_event.is_set():
            profiler.close()
            profiler.wait()
        if copy_root:
            import shutil
            shutil.rmtree(copy_root,ignore_errors=True)

def startup_preload(session,config):
    import os, shutil
    from fglab_core.project_store import atomic_json
    os.environ['FGLAB_INTERFACE_DEMO']='1'
    os.environ['FGLAB_CONFIG_FILE']=str(session/'preferences.json')
    atomic_json(session/'preferences.json',config['preferences'])
    target=None
    try:
        if not config.get('demo',True):
            from fglab_qt.profile_project_copy import project_copy
            target=session/'temp/project-copy'
            config['startup_dataset']=project_copy(config['project_source'],target)
            config['startup_project_copy']=str(target)
        atomic_json(session/'session.json',config)
        from qt_main import main as run
        return run(['--startup-profile',str(session),'--startup-mode',config.get('startup_mode','eager')])
    finally:
        if target:shutil.rmtree(target,ignore_errors=True)


if __name__=='__main__':
    try:sys.exit(main())
    except Exception:traceback.print_exc();sys.exit(2)
