"""Opt-in cold-process scenario used by the existing interface-test runner."""
from collections import Counter
import json
import os
from pathlib import Path
import platform
from time import perf_counter_ns
from heapq import heappush, heapreplace

from PySide6 import __version__ as pyside_version
from PySide6.QtCore import QEvent, QObject, QTimer, qVersion
from PySide6.QtWidgets import QApplication

from . import __version__
from . import ui_metrics
from startup_trace import trace_path


class StartupProfile(QObject):
    def __init__(self, app, session):
        super().__init__(app)
        self.session = Path(session)
        self.capture = self.session/'capture'
        self.capture.mkdir(parents=True, exist_ok=True)
        self.shots = self.capture/'screenshots'
        self.shots.mkdir(exist_ok=True)
        self.config = json.loads((self.session/'session.json').read_text(encoding='utf8'))
        self.rows, self.resources, self.lag, self.captures = [], [], [], []
        self.visits = Counter()
        self.sequence = 0
        self.last = perf_counter_ns()
        self.timer = QTimer(self)
        self.timer.setInterval(20)
        self.timer.timeout.connect(self.tick)
        self.timer.start()
        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(500)
        self.heartbeat.timeout.connect(self.checkpoint)
        self.heartbeat.start()
        self.window = None
        self.gl = {}
        self.gl_frame_context = None
        self.context = {}
        self.first_gl = None
        self.slow_spans = []
        self.startup_details = []
        self.span_seq = 0
        self.mark('process')

    def sample(self,kind,name,*,source,details=None,**extra):
        if kind=='gl_environment':
            self.gl.update(details or {})
        elif kind=='gl_frame_context':
            self.gl_frame_context = details

    def rendered(self,widget,started,**details):
        if self.first_gl is None:
            self.first_gl=dict(details, milliseconds=(perf_counter_ns()-started)/1e6,
                               source='paintGL CPU callback (not GPU or DWM timing)')

    def duration(self,kind,name,start,*,source,context,status,**extra):
        if kind=='qt_startup_detail':
            self.startup_details.append(dict(name=name,milliseconds=(perf_counter_ns()-start)/1e6,status=status))
            return
        if kind not in ('qt_route_prepare','gl_cpu_render','qt_agg_draw'):return
        elapsed=(perf_counter_ns()-start)/1e6
        if elapsed<25:return
        route=getattr(self,'route',None)
        self.span_seq+=1
        timed=dict(kind=kind,name=name,route=route,visit=(self.visits[route]+1) if route else None,
                   milliseconds=elapsed,source=source,status=status)
        if (kind=='gl_cpu_render' and name in ('ScientificGL.submit_frame','ScientificGL.allocate_frame')
                and self.gl_frame_context):
            timed['frame'] = dict(self.gl_frame_context)
        row=(elapsed,self.span_seq,timed)
        if len(self.slow_spans)<48:heappush(self.slow_spans,row)
        elif elapsed>self.slow_spans[0][0]:heapreplace(self.slow_spans,row)

    def mark(self, stage):
        row = {'stage': stage,'widgets': len(QApplication.allWidgets()),'rss_mib': None,'threads': None}
        try:
            import psutil
            proc = psutil.Process()
            row['rss_mib'] = proc.memory_info().rss / (1024*1024)
            row['threads'] = proc.num_threads()
        except ImportError:
            pass
        self.resources.append(row)

    def tick(self):
        now = perf_counter_ns()
        self.lag.append(max(0., (now-self.last)/1e6-20))
        self.last = now
        self.sequence += 1
        if (self.session/'CANCEL').exists() and self.window is not None:
            self.abort('Тест остановлен пользователем.', 0)

    def checkpoint(self):
        self.atomic(self.session/'heartbeat.json', {'sequence':self.sequence,'profile':'startup.preload','scene':getattr(self,'route','Запуск'),'samples':len(self.rows)})

    @staticmethod
    def atomic(path, data):
        tmp=path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
        tmp.replace(path)

    def snapshot(self, name, widget):
        if not self.config.get('profile_screenshots'):
            return
        from .interface_capture import screen_image
        try:
            image, details = screen_image(widget)
            file = self.shots/f'{name}.png'
            if not image.save(str(file)):
                raise OSError('Не удалось сохранить PNG.')
            self.captures.append(dict(key=name,title=name,status='captured',file=f'screenshots/{file.name}',capture=details))
        except (RuntimeError,OSError) as error:
            self.captures.append(dict(key=name,title=name,status='skipped',reason=str(error)))

    def chooser(self, choice):
        self.window=choice.owner
        self.choice=choice
        self.fixture=self.config.get('startup_dataset',{'kind':'temporary empty project','sha256':None})
        self.mark('chooser')
        self.snapshot('chooser',choice)
        copied=self.config.get('startup_project_copy')
        action=(lambda:choice.load_project_path(Path(copied)/'project.fglab.json')) if copied else choice.start_without_project
        QTimer.singleShot(0,self,action)

    def preflight(self):
        self.mark('before-main-show')
        self.snapshot('preload',self.choice)

    def ready(self, window):
        self.mark('main')
        self.snapshot('first-main',window)
        self.window=window
        routes=tuple(window.pages)
        self.routes=iter(routes*3)
        self.route_started=0
        self.route=None
        self.pending_paint=None
        self.deadline=QTimer(self);self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(lambda:self.abort('Режим не подготовлен: '+str(self.route)))
        window.navigation.committed.connect(self.committed)
        QTimer.singleShot(80,self,self.next_route)

    def next_route(self):
        self.route=next(self.routes,None)
        if self.route is None:
            self.finish()
            return
        self.route_started=perf_counter_ns()
        self.deadline.start(12_000)
        self.window.select_route(self.route)

    def committed(self,route,key):
        if route != self.route or self.pending_paint is not None:
            return
        self.pending_paint=self.window.pages[route]
        self.pending_paint.installEventFilter(self)
        self.pending_paint.update()

    def eventFilter(self,widget,event):
        if widget is self.pending_paint and event.type()==QEvent.Type.Paint:
            widget.removeEventFilter(self)
            self.pending_paint=None
            QTimer.singleShot(0,self,self.route_painted)
        return False

    def route_painted(self):
        self.deadline.stop()
        self.visits[self.route]+=1
        n=self.visits[self.route]
        self.rows.append(dict(route=self.route,visit=n,milliseconds=(perf_counter_ns()-self.route_started)/1e6,
                              source='Qt route commit + QWidget Paint'))
        if n==1:
            self.snapshot('mode-first-'+self.route,self.window)
        QTimer.singleShot(20,self,self.next_route)

    def abort(self, error, exit_code=1):
        if getattr(self,'closed',False):
            return
        self.captures.append(dict(key='startup.preload',title='Холодный запуск',status='error',reason=str(error)))
        self.finish(status='interrupted',exit_code=exit_code)

    def finish(self,status='complete',exit_code=0):
        self.closed=True
        self.timer.stop();self.heartbeat.stop()
        if hasattr(self,'deadline'):self.deadline.stop()
        self.mark('after-routes')
        trace=trace_path()
        rows=[]
        if trace.is_file():
            for line in trace.read_text(encoding='utf8').splitlines():
                try:rows.append(json.loads(line))
                except ValueError:continue
        for phase in ('A','B'):
            path=self.capture/f'startup_phase_{phase.lower()}.jsonl'
            path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows if r['phase']==phase),encoding='utf8')
        summaries={phase:next((r.get('total_ms') for r in reversed(rows) if r['phase']==phase and r.get('phase_complete')),None)
                   for phase in ('A','B')}
        lag=sorted(self.lag)
        w=self.window
        screen=w.screen() if w is not None else None
        system=dict(platform=platform.platform(),cpu=platform.processor() or None,qt=qVersion(),pyside=pyside_version,
                    python=platform.python_version(), theme=w.preferences.get('gui_theme','') if w else '',
                    dpi=screen.logicalDotsPerInch() if screen else None,
                    renderer=self.gl or ('forced CPU' if os.environ.get('FGLAB_3D_CPU')=='1' else 'not observed'),
                    size=[w.width(),w.height()] if w else None, qpa=QApplication.platformName())
        try:
            import psutil
            system['ram_mib']=psutil.virtual_memory().total/(1024*1024)
        except ImportError:pass
        startup=dict(schema=1,version=__version__,sample_id=self.session.name, mode=w.startup.mode if w and w.startup else None,
                     project_fixture=getattr(self,'fixture',None),first_gl=self.first_gl,
                     window_construct_ms=sum(r.get('duration_ms',0) for r in rows if r['task'] in ('A05','A06','A07') and r['status']=='done'),
                     commit=os.environ.get('FGLAB_BUILD_COMMIT'),
                     source='separate Qt client process; no native bootstrap',phases_ms=summaries,
                     system=system, routes=self.rows, resources=self.resources,
                     startup_details=self.startup_details,
                     slow_spans=[row[2] for row in sorted(self.slow_spans,reverse=True)],
                     eventloop={'samples':len(lag),**{f'p{p}_ms':lag[round((len(lag)-1)*p/100)] if lag else None for p in (95,99)}})
        self.atomic(self.capture/'startup_summary.json',startup)
        self.atomic(self.capture/'manifest.json',dict(schema=3,version=__version__,data_source='project_copy' if self.config.get('startup_project_copy') else 'synthetic_demo',
                    scientific_validation=False,status=status,system=system,captures=self.captures,startup=startup))
        ui_metrics.active=None
        if w is not None:
            w._skip_project_prompt=True
            w.close()
        else:QApplication.instance().exit(exit_code)
