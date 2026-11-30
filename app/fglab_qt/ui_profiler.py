"""Measurements for the isolated InterfaceCapture tour, not screen presentation."""
from collections import Counter
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
from queue import Empty, Full, Queue
from threading import Event, Thread, Lock, get_native_id
from time import perf_counter_ns

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, qVersion
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

from . import __version__, ui_metrics

# Caps apply across scenes and surviving partial reports, including when a
# user selects a project much bigger than the demonstration dataset.
SCENARIOS = {
    'live': {'repeats':1,'timeout_s':1800,'scene_limit':1,'rotate_steps':0},
    'quick': {'repeats': 2, 'timeout_s': 180, 'scene_limit': 26, 'rotate_steps': 3},
    'full': {'repeats': 3, 'timeout_s': 900, 'scene_limit': 144, 'rotate_steps': 5},
    'stress': {'repeats': 6, 'timeout_s': 900, 'scene_limit': 152, 'rotate_steps': 18},
}
MAX_SAMPLES = 30000
TICK_MS = 25
RESOURCE_PERIOD_S = .5

def sha_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()

class ProfilingApplication(QApplication):
    """Time selected delivered events without instrumenting normal sessions."""
    def notify(self, receiver, event):
        recorder=ui_metrics.active
        if recorder is None or not isinstance(recorder,UiProfiler) or not isinstance(receiver,QWidget):
            return super().notify(receiver,event)
        typ=event.type()
        if typ==QEvent.Type.Paint and recorder.target is not None and receiver.isVisible():
            name=type(receiver).__name__
            if name in ('CPUViewport','MolecularViewport','SceneViewport','SurfaceViewport',
                        'ScientificGL','ScientificCanvas','StructureCanvas'):
                start=perf_counter_ns()
                try:
                    return super().notify(receiver,event)
                finally:
                    recorder.duration('qt_paint_handler',name,start,source='QApplication.notify')
        if typ in (QEvent.Type.MouseButtonPress,QEvent.Type.MouseButtonRelease,QEvent.Type.MouseMove):
            for name,action in tuple(recorder.actions.items()):
                if action['target'] is receiver and action['injection'].startswith('QTest') and not action.get('received'):
                    action['received']=True
                    recorder.action_phase(name,'event_received')
        return super().notify(receiver,event)

class UiProfiler(QObject):
    def __init__(self, folder, preset, dataset, process_origin_ns, preferences):
        super().__init__()
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.preset = preset
        self.plan = SCENARIOS[preset]
        self.context = ('startup', '')
        self.origin = process_origin_ns
        self.wall = datetime.now().astimezone().isoformat()
        self.pid = os.getpid()
        self.queue = Queue(2048)
        self.stop_event = Event()
        self.lock = Lock()
        self.count = self.dropped = 0
        self.error = None
        self.visible_paints = Counter()
        self.actions = {}
        self.last_frame = {}
        self.target = None
        self.window_seen = set()
        self.main_painted=False
        self.tick_interval = TICK_MS * 1_000_000
        self.tick_at = perf_counter_ns() + self.tick_interval
        self._next_live_tick=0
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)
        screen = QGuiApplication.primaryScreen()
        manifest = Path(__file__).resolve().parents[2] / 'docs/source-sha256.json'
        self.environment = {
            'schema': 1, 'fglab_version': __version__,
            'source_manifest_sha256': sha_file(manifest) if manifest.is_file() else None,
            'os': platform.system(), 'os_release': platform.release(),
            'os_build': platform.version(), 'machine': platform.machine(),
            'windows_build':platform.win32_ver()[1] if os.name=='nt' else None,
            'cpu': os.environ.get('PROCESSOR_IDENTIFIER') or platform.processor() or None,
            'logical_cores': os.cpu_count(), 'python': platform.python_version(),
            'pyside': pyside_version, 'qt': qVersion(), 'qt_platform': QGuiApplication.platformName(),
            'display': {'logical_size': [screen.size().width(), screen.size().height()],
                        'dpr': screen.devicePixelRatio(), 'dpi': screen.logicalDotsPerInch()} if screen else None,
            'theme': preferences.get('gui_theme'),
            'renderer_requested': preferences.get('renderer_mode'),
            'gpu': [], 'power_plan': None, 'physical_present': 'not_measured',
            'preset': preset, 'plan': self.plan, 'dataset': dataset,
            'scientific_validation': False, 'pid': self.pid, 'monotonic_origin_ns': self.origin,
            'wall_time': self.wall, 'loop_tick_ms': TICK_MS, 'resource_interval_s': RESOURCE_PERIOD_S,
            'warmup': 'first route visit marked cold; repeated visits use same UI session',
            'windows_native': os.name == 'nt' and QGuiApplication.platformName() == 'windows',
        }
        self.worker = Thread(target=self.write_loop, name='FGLab-UI-metrics', daemon=True)
        self.worker.start()
        ui_metrics.active = self
        QApplication.instance().installEventFilter(self)
        self.timer.start()

    def sample(self, kind, name, *, source, context=None, at=None, **fields):
        now = perf_counter_ns() if at is None else at
        scene, route = context if context is not None else self.context
        with self.lock:
            if self.stop_event.is_set() or self.count >= MAX_SAMPLES:
                self.dropped += 1
                return
            row = {'measurement_kind': kind, 'name': name, 'source': source,
                   'timestamp_ns': now - self.origin, 'pid': self.pid, 'tid': get_native_id(),
                   'scene': scene, 'route': route, **fields}
            try:
                self.queue.put_nowait(row)
            except Full:
                self.dropped += 1
            else:
                self.count += 1

    def duration(self, kind, name, start, *, source, context=None, **fields):
        self.sample(kind, name, source=source, context=context, at=start,
                    value=round((perf_counter_ns()-start)/1e6, 6), unit='ms', **fields)

    def skip(self, name, reason, *, status='skipped'):
        self.sample('scenario_status', name, source='scenario_runner', status=status, reason=str(reason)[:500])

    def tick(self):
        now = perf_counter_ns()
        lag = max(0, now-self.tick_at)
        self.tick_at = now + self.tick_interval
        if self.preset=='live':
            if lag<self.tick_interval and now<self._next_live_tick:return
            self._next_live_tick=now+250_000_000
        self.sample('qt_event_loop_proxy', 'timer_drift', source='QTimer.PreciseTimer',
                    value=lag/1e6, unit='ms', missed_intervals=lag//self.tick_interval)

    def begin_scene(self, scene, route, visit):
        self.context = (scene, route)
        self.visible_paints.clear()
        self.last_frame.clear()
        self.target = None
        self.actions.clear()
        self.sample('scenario', 'begin', source='InterfaceCapture', visit=visit)

    def target_window(self, target):
        self.target = target
        self.sample('qt_object_count', 'live_widgets', source='QApplication.allWidgets',
                    value=len(QApplication.allWidgets()), unit='widgets')
        self.sample('qt_object_count', 'owned_qobjects', source='QObject.findChildren',
                    value=len(target.findChildren(QObject)), unit='objects')

    def begin_action(self, name, target, injection):
        start = perf_counter_ns()
        self.actions[name] = {'start': start, 'target': target, 'injection': injection}
        self.sample('qt_action', name, source=injection, phase='dispatch')
        return start

    def action_phase(self, name, phase, *, kind='qt_action'):
        action = self.actions.get(name)
        if action:
            self.duration(kind, name, action['start'], source=action['injection'], phase=phase)

    def finish_action(self, name):
        action = self.actions.pop(name, None)
        if action and not action.get('paint'):
            self.skip(name + '.paint', 'Нет подходящего события Qt Paint за окно наблюдения.')

    def eventFilter(self, widget, event):
        typ = event.type()
        if typ not in (QEvent.Type.Paint, QEvent.Type.Show) or not isinstance(widget, QWidget):
            return False
        if typ == QEvent.Type.Show and widget.isWindow():
            name = type(widget).__name__
            if name not in self.window_seen:
                self.window_seen.add(name)
                self.duration('qt_window_proxy', name, self.origin, source='QEvent.Show', phase='first_show')
            return False
        if typ != QEvent.Type.Paint or not widget.isVisible():
            return False
        name = type(widget).__name__
        if not self.main_painted and name=='MainWindow':
            self.main_painted=True
            self.duration('qt_paint_proxy',name,self.origin,source='QEvent.Paint entry',phase='first_main_paint')
        if self.target is not None and (widget is self.target or self.target.isAncestorOf(widget)):
            self.visible_paints[name] += 1
            if self.visible_paints[name] == 1:
                self.sample('qt_paint_proxy', name, source='QEvent.Paint entry', phase='first_for_widget_type')
        for key, action in tuple(self.actions.items()):
            target = action['target']
            if not action.get('paint') and target is not None and (widget is target or target.isAncestorOf(widget)):
                action['paint'] = True
                self.action_phase(key, 'first_paint_entry', kind='qt_paint_proxy')
        return False

    def rendered(self, widget, start, **details):
        key=id(widget)
        name=type(widget).__name__
        now = perf_counter_ns()
        self.duration('gl_cpu_render', name, start, source='ScientificGL', **details)
        previous = self.last_frame.get(key)
        self.last_frame[key] = now
        if previous is not None:
            self.sample('qt_gl_frame_interval', name, source='paintGL completion',
                        value=(now-previous)/1e6, unit='ms')

    def end_scene(self):
        for name, count in self.visible_paints.items():
            self.sample('qt_paint_proxy', name, source='QEvent.Paint entry', value=count, unit='events')
        for key in tuple(self.actions):
            self.finish_action(key)
        self.target = None

    def close(self):
        QApplication.instance().removeEventFilter(self)
        self.timer.stop()
        ui_metrics.active = None
        self.target = None
        self.actions.clear()
        self.stop_event.set()

    def wait(self):
        # Called by the existing report worker; never join on the GUI thread.
        self.worker.join(5)

    def write_loop(self):
        try:
            import psutil
            process = psutil.Process(self.pid)
            self.environment['ram_bytes'] = psutil.virtual_memory().total
            process.cpu_percent()
            psutil.cpu_percent()
            descendants={}
        except Exception as error:
            process = None
            self.skip('os_resources', type(error).__name__)
        try:
            (self.folder/'environment.json').write_text(json.dumps(self.environment, ensure_ascii=False), encoding='utf-8')
            with (self.folder/'samples.jsonl').open('w', encoding='utf-8') as stream:
                next_resource = perf_counter_ns() + int(RESOURCE_PERIOD_S*1e9)
                next_flush = perf_counter_ns() + 500_000_000
                while not self.stop_event.is_set() or not self.queue.empty():
                    try:
                        row = self.queue.get(timeout=.1)
                    except Empty:
                        row = None
                    if row is not None:
                        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(',', ':'))+'\n')
                    now = perf_counter_ns()
                    if now >= next_resource and process is not None and not self.stop_event.is_set():
                        next_resource = now + int(RESOURCE_PERIOD_S*1e9)
                        try:
                            mem = process.memory_info()
                            vm = psutil.virtual_memory()
                            from .memory_metrics import commit_headroom
                            children=[]
                            for child in process.children(recursive=True)[:64]:
                                try:
                                    with child.oneshot():
                                        key=(child.pid,child.create_time())
                                        previous=descendants.get(key)
                                        monitor=previous or child
                                        cpu=monitor.cpu_percent()
                                        m=child.memory_info()
                                        times=child.cpu_times()
                                        children.append(dict(pid=child.pid,name=child.name(),rss_bytes=m.rss,
                                                             private_bytes=getattr(m,'private',None),cpu_pct=cpu if previous else None,
                                                             cpu_time_s=times.user+times.system,threads=child.num_threads()))
                                        descendants[key]=monitor
                                except psutil.Error:continue
                            pids={r['pid'] for r in children}
                            descendants={k:v for k,v in descendants.items() if k[0] in pids}
                            try:
                                io=process.io_counters()
                                disk={'read_bytes':io.read_bytes,'write_bytes':io.write_bytes}
                            except (psutil.Error,AttributeError):disk={}
                            self.sample('os_process_resources','process_sample', source='psutil',
                                        process_io=disk,children=children,
                                        tree_rss_bytes=mem.rss+sum(c['rss_bytes'] for c in children),
                                        rss_bytes=mem.rss, private_bytes=getattr(mem, 'private', None),
                                        system_available_bytes=vm.available, windows_commit_available_bytes=commit_headroom(),
                                        cpu_process_pct=process.cpu_percent(), cpu_system_pct=psutil.cpu_percent(),
                                        threads=process.num_threads())
                        except psutil.Error as error:
                            self.skip('os_resources', type(error).__name__)
                            process = None
                    if now >= next_flush:
                        stream.flush()
                        next_flush = now + 500_000_000
        except (OSError, ValueError, TypeError) as error:
            self.error = str(error)
