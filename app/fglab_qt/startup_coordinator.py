"""Project-bound startup tasks. Only the first published page prepares a frame."""
from time import perf_counter_ns
import traceback

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QApplication

from startup_trace import B, Progress, trace_path

PANELS = dict(zip(('B03', 'B04', 'B05', 'B06'),
                  ('transport', 'exciton', 'intermol', 'postprocessing')))


class StartupCoordinator(QObject):
    def __init__(self, window, choice, mode='eager', *, profile=None, preloaded=False):
        super().__init__(window)
        self.window, self.choice, self.mode, self.profile = window, choice, mode, profile
        self.preloaded = preloaded
        self.generation = 0
        self.progress = None
        self.store = None
        self.task = None
        self.deferred = {}
        self.route = None
        self.page = None
        self.waiting = False
        self.failed = False
        self.paint_queued = False
        self.handing_off = False
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.frame_timeout)
        window.navigation.committed.connect(self.committed)

    @property
    def active(self):
        return self.progress is not None and not self.failed

    def begin(self):
        self.generation += 1
        self.store = None
        self.route=self.page=None
        self.waiting=self.paint_queued=self.handing_off=False
        self.deferred.clear()
        self.failed = False
        self.started = perf_counter_ns()
        skipped=(*PANELS,'B07') if self.preloaded else tuple(PANELS) if self.mode=='lazy' else ()
        self.progress = Progress('B', B, self.choice.show_progress, mode=self.mode,
                                 project_generation=self.generation,
                                 skipped=skipped)
        self.task = 'B01'
        self.progress.emit(self.task, 'running')
        for task in skipped:
            self.progress.emit(task,'skipped',reason='prepared before project choice' if self.preloaded else 'explicit lazy startup')
        return self.generation

    def valid(self, generation, identity=None):
        return (generation == self.generation and not self.window._closing
                and (identity is None or identity == self.window.molecule.store.identity))

    def open_done(self, store):
        self.store = store
        self.progress.context['project_id'] = store.identity
        self.progress.emit('B01', 'done')
        self.task = 'B02'
        self.progress.emit(self.task, 'running')

    def applied(self):
        self.progress.emit('B02', 'done')
        self.preload_started = perf_counter_ns()
        self.next_task()

    def defer(self, key, operation):
        if not self.active:
            return False
        self.deferred[key] = operation
        return True

    def next_task(self):
        generation, identity = self.generation, self.store.identity
        self.task = next(task for task in B if task not in self.progress.done | self.progress.skipped)
        task = self.task
        self.progress.emit(task, 'running')
        # Return to Qt between complete GUI construction tasks.
        QTimer.singleShot(0, self, lambda: self.run(generation, identity, task))

    def run(self, generation, identity, task):
        if not self.valid(generation, identity) or not self.active:
            return
        w = self.window
        details = {}
        try:
            if task in PANELS:
                page = w.native_modes[PANELS[task]]
                page.ensure_ui()
                details = {'route': PANELS[task], 'build_count': page.ui_build_count}
            elif task == 'B07':
                w.polymer.ensure_ui()
                for route in ('structure','geometry','molecule','photophysics','crystal','surface'):
                    if w.pages[route].layout() is None:
                        raise RuntimeError('Нет рабочей формы: ' + route)
            elif task == 'B08':
                for route, page in w.pages.items():
                    theme = getattr(page, '_deferred_theme', None)
                    if theme is not None and (route not in w.native_modes or page.panel is not None):
                        page.set_theme(theme)
                        page._deferred_theme = None
                w.finish_startup_project_baseline()
            elif task == 'B09':
                if self.mode == 'eager' and any(page.panel is None for page in w.native_modes.values()):
                    raise RuntimeError('Не все рабочие формы подготовлены.')
                self.route = w._startup_route
                w.navigation.stage_initial(self.route.split('.')[0])
                details = {'preload_ms': (perf_counter_ns() - self.preload_started) / 1e6,
                           'widgets': len(QApplication.allWidgets())}
            elif task == 'B10':
                self.handing_off = True
                self.waiting = True
                w.centralWidget().setEnabled(False)
                if self.profile is not None:self.profile.preflight()
                w.show()
                self.timeout.start(11_000)
                w.select_route(self.route)
                return
        except Exception as error:
            self.fail(error)
            return
        self.progress.emit(task, 'done', **details)
        self.next_task()

    def committed(self, route, key):
        if not self.waiting or not self.valid(self.generation, key.project):
            return
        if route != self.route.split('.')[0]:
            return
        self.page = self.window.pages[route]
        self.page.installEventFilter(self)
        self.page.update()

    def eventFilter(self, obj, event):
        if (obj is self.page and self.waiting and not self.paint_queued
                and event.type() == QEvent.Type.Paint and obj.isVisible()
                and min(obj.width(), obj.height()) > 0):
            self.paint_queued = True
            generation, identity = self.generation, self.store.identity
            QTimer.singleShot(0, self, lambda: self.finish(generation, identity))
        return False

    def finish(self, generation, identity):
        if not self.waiting or not self.valid(generation, identity):
            return
        self.timeout.stop()
        self.page.removeEventFilter(self)
        self.waiting = False
        self.progress.emit('B10', 'done', route=self.route, source='Qt route commit + QWidget Paint',
                           total_ms=(perf_counter_ns()-self.started)/1e6)
        w = self.window
        operations = tuple(self.deferred.values())
        self.deferred.clear()
        self.progress = None
        w._startup_pending = False
        w._project_switching = False
        w.centralWidget().setEnabled(True)
        self.choice.enter_main()
        if self.profile is None:w.start_background_services()
        w.resume_startup_data(identity, operations)
        if self.profile is not None:self.profile.ready(w)

    def frame_timeout(self):
        self.fail(TimeoutError('Рабочий режим не подготовил первый вид: ' + str(self.route)))

    def fail(self, error):
        self.timeout.stop()
        if self.page is not None:
            self.page.removeEventFilter(self)
        self.waiting = self.paint_queued = self.handing_off = False
        self.failed = True
        self.progress.emit(self.task, 'failed', error=str(error), traceback=''.join(traceback.format_exception(error)))
        self.window.navigation.cancel_pending()
        self.window._route_probe.stop()
        self.window.hide()
        self.window._project_switching = False
        self.window.centralWidget().setEnabled(True)
        self.choice.startup_error(str(error), trace_path())
        if self.profile is not None:self.profile.abort(error)

    def retry(self):
        if not self.failed:
            return
        if self.task in ('B01', 'B02'):
            self.choice.retry_open()
            return
        self.failed = False
        self.window._project_switching = True
        self.next_task()

    def cancel(self):
        if self.progress is not None:
            self.progress.emit(self.task, 'cancelled', reason='startup closed')
        self.generation += 1
        self.timeout.stop()
        self.waiting = False
        self.deferred.clear()
        self.progress = None
