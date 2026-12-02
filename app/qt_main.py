"""Qt client entry; scientific command-line workers remain in main.py."""
from pathlib import Path
import os
import sys
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='FGLab')
    parser.add_argument('--smoke-test', action='store_true')
    parser.add_argument('--server', action='store_true')
    parser.add_argument('--startup-mode', choices=('eager','lazy'),
                        default=os.environ.get('FGLAB_STARTUP_MODE','eager'))
    parser.add_argument('--startup-profile', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.startup_profile:
        args.startup_profile=args.startup_profile.resolve()
        os.environ['FGLAB_STARTUP_TRACE']=str(args.startup_profile/'startup.jsonl')
        os.environ.pop('FGLAB_STARTUP_PROGRESS',None)
        os.environ.pop('FGLAB_BOOTSTRAP_COMPLETE',None)
    from startup_trace import A, CANVASES, FORMS, CANVAS_NAMES, Progress, trace_path
    from startup_progress import publish

    splash = None
    boot = os.environ.get('FGLAB_BOOTSTRAP_COMPLETE')
    native = bool(os.environ.get('FGLAB_STARTUP_PROGRESS'))
    canvas_routes=tuple(CANVAS_NAMES) if args.startup_mode=='eager' else (*CANVASES,'polymer')
    canvas_labels=tuple(CANVAS_NAMES[k] for k in canvas_routes)
    canvas_active=False
    canvas_done=0
    def observe(packet):
        nonlocal canvas_active,canvas_done
        value, label = packet['percent'], packet['label']
        if 'canvas' in packet:
            canvas_active=True;canvas_done=canvas_routes.index(packet['canvas'])
        elif canvas_active and packet['status']=='done':
            if packet['task']=='A06':canvas_done=len(CANVASES)
            if packet['task']=='A07':canvas_done=len(canvas_routes)
        if native and packet['status']!='skipped':
            publish(value,label,canvas_steps=canvas_labels if canvas_active else (),completed=canvas_done)
        if splash is not None:
            if canvas_active:splash.set_canvas_steps(canvas_labels,canvas_done)
            splash.update_stage(value,label,busy=packet['status']=='running')
    started = perf_counter_ns()
    progress = Progress('A',A,observe,done=('A01','A02') if boot=='installed' else ('A01',) if boot=='verified' else (),
                        skipped=() if boot=='installed' else ('A02',),
                        source='bootstrap' if boot else 'direct Python', mode=args.startup_mode)
    if not boot and not (args.server or args.smoke_test):
        progress.emit('A01','running')
    from fglab_qt.runtime import configure
    configure()
    if not boot and not (args.server or args.smoke_test):
        progress.emit('A01','done')
        progress.emit('A02','skipped',reason='direct Python runtime')
    if not (args.server or args.smoke_test):progress.emit('A03','running')
    from PySide6.QtCore import QCoreApplication,QEvent,QObject,QTimer
    from PySide6.QtWidgets import QApplication
    if args.server:
        from fglab_qt.server_window import run
        return run(ROOT.parent)
    # Detailed workloads use ProfilingApplication in interface_capture_runner.
    # StartupProfile observes its own Paint events; normal operation needs no
    # Python notify override on every input, layout and paint.
    app = QApplication([sys.argv[0]])
    app.setApplicationName('FGLab')
    app.setOrganizationName('FGLab')
    from fglab_qt import __version__
    app.setApplicationVersion(__version__)
    if not args.smoke_test:
        app.setQuitOnLastWindowClosed(False)
        if not native:
            from fglab_qt.startup_splash import StartupSplash
            splash = StartupSplash(ROOT.parent)
            splash.move(splash.screen().availableGeometry().center()-splash.rect().center())
            splash.rejected.connect(app.quit)
            splash.update_stage(progress.percent,A['A03'],busy=True)
            splash.show()

    profile=None
    if args.startup_profile:
        from fglab_qt.startup_profile import StartupProfile
        from fglab_qt import ui_metrics
        profile=StartupProfile(app,args.startup_profile)
        ui_metrics.active=profile

    window = None
    preferences = warning = None
    task = 'A03'

    def fail(error):
        import traceback
        traceback.print_exc()
        progress.emit(task,'failed',error=str(error),traceback=traceback.format_exc())
        if profile is not None:
            profile.abort(error);return
        if splash is None:
            print(f'FGLAB_STARTUP_ERROR {error}',flush=True)
            app.exit(1)
        else:splash.error(f'{error}\nЖурнал: {trace_path()}')

    def start(next_task, operation):
        nonlocal task
        task = next_task
        if not args.smoke_test:progress.emit(task,'running')
        def step():
            try:operation()
            except Exception as error:fail(error)
        QTimer.singleShot(0, app, step)

    def complete(name, **details):
        if not args.smoke_test:progress.emit(name,'done',**details)

    def imports():
        from fglab_qt import main_window  # critical imports before A03 completion
        complete('A03')
        start('A04',settings)

    def settings():
        nonlocal preferences,warning
        from fglab_core.preferences import load
        from fglab_core.colors import set_colors
        from fglab_core.surface_colors import set_colors as set_surface_colors
        preferences,warning=load()
        set_colors(preferences['atom_colors'])
        set_surface_colors(preferences['isosurface_colors'])
        complete('A04')
        start('A05',shell)

    def shell():
        nonlocal window
        from fglab_qt.main_window import MainWindow
        if args.smoke_test:
            window=MainWindow(ROOT.parent,preferences)
            window._skip_project_prompt=True
            window.shutdownCompleted.connect(app.quit)
            window.show()
            timer=QTimer(window);timer.setInterval(50)
            def announce():
                if window.navigation.active is not None and window.idle():
                    timer.stop()
                    publish(100,'FGLab готов')
                    print('FGLAB_GUI_READY',flush=True)
                    window.close()
            timer.timeout.connect(announce);timer.start()
            return
        window=MainWindow(ROOT.parent,preferences,defer_startup=True)
        assert next(window._construct_steps)=='A05'
        complete('A05')
        start('A06',editors)

    def editors():
        stage=next(window._construct_steps)
        if stage=='A06':
            complete('A06')
            start('A07',setup)
        else:
            progress.emit('A06','running',label=CANVASES[stage],canvas=stage,
                          step=(tuple(CANVASES).index(stage),len(CANVASES)))
            def step():
                try:editors()
                except Exception as error:fail(error)
            QTimer.singleShot(0,app,step)

    def setup():
        from fglab_qt.ui_metrics import span
        with span('qt_startup_detail','A07.shell_total'):
            for _ in window._construct_steps:pass
        window._construct_steps=None
        window.shutdownCompleted.connect(app.quit)
        if warning:window.footer.setText(warning)
        routes=iter(enumerate(FORMS if args.startup_mode=='eager' else ('polymer',)))
        form_count=len(FORMS) if args.startup_mode=='eager' else 1

        def preload():
            item=next(routes,None)
            if item is None:
                show_choice()
                return
            index,route=item
            progress.emit('A07','running',label=FORMS[route],canvas=route,step=(index,form_count))
            def build():
                try:
                    with span('qt_startup_detail','A07.form.'+route):
                        window.native_modes[route].ensure_ui()
                    preload()
                except Exception as error:fail(error)
            # A separate event turn gives the splash the status before that
            # form takes the GUI thread. No fixed presentation delays.
            QTimer.singleShot(0,app,build)

        def advance():
            try:preload()
            except Exception as error:fail(error)

        advance()

    def show_choice():
        from fglab_qt.startup_dialogs import ProjectChoice
        from fglab_qt.startup_coordinator import StartupCoordinator
        choice=ProjectChoice(window,initial=True)
        window.project_choice=choice
        window.startup=StartupCoordinator(window,choice,args.startup_mode,profile=profile,preloaded=args.startup_mode=='eager')
        class FirstPaint(QObject):
            def eventFilter(self,widget,event):
                if event.type()==QEvent.Type.Paint and widget.isVisible():
                    widget.removeEventFilter(self)
                    QTimer.singleShot(0,widget,first_paint)
                return False
        def first_paint():
            nonlocal splash
            complete('A08',source_detail='Qt chooser Paint',total_ms=(perf_counter_ns()-started)/1e6)
            print('FGLAB_GUI_READY',flush=True)
            if splash is not None:
                splash.hide();splash.accept();splash.deleteLater();splash=None
            if profile is not None:profile.chooser(choice)
        choice._startup_paint=FirstPaint(choice)
        choice.installEventFilter(choice._startup_paint)
        complete('A07',prepared={route:page.ui_build_count for route,page in window.native_modes.items()})
        start('A08',choice.present)

    def first_step():
        try:imports()
        except Exception as error:fail(error)
    QTimer.singleShot(0,app,first_step)
    try:
        return app.exec()
    finally:
        from fglab_qt.icons import icon
        if window is not None and window._construct_steps is None and window.idle():
            window.geometry.atom_dialog.close()
            window.deleteLater()
            QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        icon.cache_clear()


if __name__=='__main__':
    sys.exit(main())
