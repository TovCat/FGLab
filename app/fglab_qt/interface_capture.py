"""Opt-in UI evidence tour. Screen composites on Windows; no scientific jobs."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from collections import deque
import html
import json
import os
import platform
import time
import traceback
import zipfile

from PySide6.QtCore import QObject,QTimer,QEvent,Qt,QStandardPaths,QRect,QPoint,Signal,QUrl,QModelIndex
from PySide6.QtGui import QGuiApplication,QDesktopServices
from PySide6.QtWidgets import QApplication, QWidget, QDialog, QTabWidget, QScrollArea, QMessageBox as QtMessageBox
from fglab_qt.message_boxes import MessageBox as QMessageBox
from shiboken6 import isValid

@dataclass
class Scene:
    key: str
    title: str
    open: object
    route: str = ''
    requires: object = None
    variants: object = None
    cleanup: object = None

class Unavailable(RuntimeError):
    profile_status="skipped"
    """The current real/demo dataset does not cover this view."""

def object_path(widget,root):
    parts=[]
    while widget is not None and widget is not root:
        parent=widget.parentWidget()
        siblings=parent.findChildren(QWidget,options=Qt.FindChildOption.FindDirectChildrenOnly) if parent else []
        peers=[w for w in siblings if type(w) is type(widget)]
        parts.append(f'{type(widget).__name__}:'+('@'+widget.objectName() if widget.objectName() else '#'+str(peers.index(widget) if widget in peers else 0)))
        widget=parent
    return '/'.join(reversed(parts))

def resolve_widget(root,path):
    node=root
    for part in path.split('/') if path else ():
        kind,token=part.split(':',1);children=node.findChildren(QWidget,options=Qt.FindChildOption.FindDirectChildrenOnly);peers=[w for w in children if type(w).__name__==kind]
        candidates=[w for w in peers if w.objectName()==token[1:]] if token.startswith('@') else peers[int(token[1:]):int(token[1:])+1]
        if not candidates:raise Unavailable('Элемент окна перестроен и больше недоступен: '+path)
        node=candidates[0]
    return node

def select_tab(root,path,index):
    book=resolve_widget(root,path)
    if index>=book.count() or not book.isTabEnabled(index):raise Unavailable('Вкладка недоступна в этом состоянии.')
    book.setCurrentIndex(index)

def scroll_to(root,path,value):resolve_widget(root,path).verticalScrollBar().setValue(value)

def tab_context(widget,root):
    """Restore enclosing tabs before a queued nested control is resolved."""
    parents=[];parent=widget.parentWidget()
    while parent is not None and parent is not root:
        if isinstance(parent,QTabWidget) and parent.tabBar().isVisible():parents.append((object_path(parent,root),parent.currentIndex()))
        parent=parent.parentWidget()
    return [lambda p=path,i=index:select_tab(root,p,i) for path,index in reversed(parents)]

def visible_content(root):
    """Bounded structural evidence of real models/Artists, never invented pixels."""
    from PySide6.QtWidgets import QAbstractItemView,QHeaderView
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from PySide6.QtCore import QAbstractListModel
    tables=[];plots=[];errors=[]
    for widget in root.findChildren(QWidget):
        if not widget.isVisibleTo(root):continue
        if isinstance(widget,QAbstractItemView) and not isinstance(widget,QHeaderView) and widget.model() is not None:
            model=widget.model()
            try:
                # QAbstractListModel's one-column override is private in some
                # PySide builds. Its public contract still fixes one column.
                columns=1 if isinstance(model,QAbstractListModel) else model.columnCount(QModelIndex())
                tables.append({'type':type(widget).__name__,'rows':model.rowCount(QModelIndex()),'columns':columns})
            except (TypeError,RuntimeError) as error:errors.append({'type':type(widget).__name__,'reason':str(error)})
        elif isinstance(widget,FigureCanvasQTAgg):
            plots.append({'axes':[{'has_data':bool(ax.has_data()),'lines':len(ax.lines),'collections':len(ax.collections),'images':len(ax.images)} for ax in widget.figure.axes]})
    return {'tables':tables,'plots':plots,'inspection_errors':errors}

def visible(widget,root):
    return isValid(widget) and widget.isVisibleTo(root) and not widget.visibleRegion().isEmpty()

def screen_image(widget):
    """Capture physical compositor pixels, including WGL and native chrome."""
    if QGuiApplication.platformName() in ('offscreen','minimal'):
        image=widget.grab()
        return image,{'method':'offscreen-widget-grab','native_windows_evidence':False,'cropped':False,'client_rect_pixels':[0,0,image.width(),image.height()]}
    screen=widget.screen()
    if screen is None:raise RuntimeError('Окно не связано с монитором.')
    if os.name=='nt':
        import ctypes
        from ctypes import wintypes
        user32=ctypes.windll.user32
        user32.GetForegroundWindow.restype=wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
        user32.GetWindowThreadProcessId.restype=wintypes.DWORD
        hwnd=user32.GetForegroundWindow();pid=wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        if pid.value!=os.getpid():raise RuntimeError('Приложение перекрыто другим окном. Верните фокус FGLab и повторите тест.')
        try:ctypes.windll.dwmapi.DwmFlush()
        except OSError:pass
    frame=widget.frameGeometry();bounds=screen.geometry();area=frame.intersected(bounds)
    if area.isEmpty():raise RuntimeError('Окно находится вне выбранного монитора.')
    composite=screen.grabWindow(0)
    if composite.isNull():raise RuntimeError('Windows не разрешила получить снимок экрана.')
    # Pixel dimensions, rather than the application's logical DPI, account for
    # mixed-DPI monitors and the platform plugin's returned pixmap convention.
    sx=composite.width()/bounds.width();sy=composite.height()/bounds.height()
    crop=QRect(round((area.x()-bounds.x())*sx),round((area.y()-bounds.y())*sy),round(area.width()*sx),round(area.height()*sy))
    image=composite.copy(crop)
    if image.isNull():raise RuntimeError('Не удалось выделить область окна на снимке.')
    client=QRect(widget.mapToGlobal(QPoint(0,0)),widget.size()).intersected(area)
    x=round((client.x()-area.x())*sx);y=round((client.y()-area.y())*sy)
    right=round((client.x()+client.width()-area.x())*sx);bottom=round((client.y()+client.height()-area.y())*sy)
    return image,{'method':'screen-composite','native_windows_evidence':os.name=='nt','cropped':area!=frame,'screen':screen.name(),'pixel_scale':[sx,sy],'client_rect_pixels':[x,y,right-x,bottom-y]}

def checkpoint(folder,report):
    path=Path(folder)/'manifest.json';temporary=path.with_suffix('.json.tmp')
    temporary.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(path)

def write_bundle(folder,report):
    """Only filesystem work; safe in the existing bounded worker pool."""
    folder=Path(folder)
    if report.get('performance'):
        from .ui_profile_report import write_report
        summary=write_report(folder,report)
        report['performance'].update(status=summary['status'],samples=summary['samples'])
    checkpoint(folder,report)
    rows=[]
    for row in report['captures']:
        esc=lambda s:html.escape(str(s),quote=True)
        if row['status']=='captured':
            detail=f'<a href="{esc(row["file"])}"><img loading="lazy" src="{esc(row["file"])}" alt="{esc(row["title"])}"></a>'
            detail+=('<p>Неполное состояние.</p>' if row.get('evidence')=='partial' else '')+'<details><summary>Данные и виджеты</summary><pre>'+esc(json.dumps({'data_state':row.get('data_state'),'content':row.get('content')},ensure_ascii=False,indent=2))+'</pre></details>'
        else:detail=f'<p class="note">{esc(row.get("reason",""))}</p>'
        rows.append(f'<section><h2>{esc(row["title"])}</h2><p>{esc(row["key"])} · {esc(row["status"])}</p>{detail}</section>')
    counts={k:sum(r['status']==k for r in report['captures']) for k in ('captured','observed','skipped','error')}
    page='''<!doctype html><html lang="ru"><meta charset="utf-8"><title>FGLab — Тест интерфейса</title>
<style>body{font:15px system-ui;margin:32px;background:#151c27;color:#eef2f8;max-width:1500px}h1{font-size:25px}h2{font-size:18px}section{padding:20px;margin:18px 0;background:#202b3b;border-radius:10px}img{max-width:100%;height:auto;border:1px solid #48576a}p{color:#b8c6d8}.note{white-space:pre-wrap}a{color:#9bc7ff}</style>'''
    page+=f'<h1>FGLab {html.escape(report["version"])} — Тест интерфейса</h1><p>Снимки: {counts["captured"]} · Без снимка: {counts["observed"]} · Пропуски: {counts["skipped"]} · Ошибки: {counts["error"]}</p>'
    page+=f'<p>{html.escape(report["system"]["platform"])} · Qt {html.escape(report["system"]["qt"])} · {html.escape(report["system"]["theme"])} · {html.escape(report["status"])}</p>'
    data_notice='ДЕМО-ДАННЫЕ: условные электронные числа и аналитические примеры. Это проверка интерфейса, не научной точности. ORCA/OCC не запускались.' if report.get('data_source')=='synthetic_demo' else 'Текущие данные проекта. Новые расчёты не запускались.'
    if report.get('data_source')=='current_session':
        data_notice='Запись рабочего сеанса. Метрики сервера ограничены состояниями, полученными клиентом.'
    if report.get('performance'):
        page+='<p><a href="performance/report.html">Производительность</a></p>'
    if (folder/'startup-current.jsonl').is_file():
        page+='<p><a href="startup-current.jsonl">Этапы запуска текущего сеанса</a></p>'
    if report.get('startup'):
        boot=report['startup']
        def metric(value):return 'не измерено' if value is None else f'{value:.1f} мс'
        page+='<section><h2>Загрузка</h2><p>До выбора проекта: '+metric(boot['phases_ms']['A'])+' · После выбора: '+metric(boot['phases_ms']['B'])+'</p>'
        page+='<p><a href="startup_phase_a.jsonl">Фаза A</a> · <a href="startup_phase_b.jsonl">Фаза B</a> · <a href="startup_summary.json">Все метрики</a></p></section>'
        page+='<section><h2>Первый вход в режимы</h2><table><tr><th>Режим</th><th>Первый вход</th><th>Повторные входы</th></tr>'
        routes={}
        for row in boot['routes']:routes.setdefault(row['route'],[]).append(row['milliseconds'])
        for route,values in routes.items():
            page+=f'<tr><td>{html.escape(route)}</td><td>{metric(values[0])}</td><td>{", ".join(map(metric,values[1:]))}</td></tr>'
        page+='</table><p>Qt: фиксация перехода и Paint.</p></section>'
    page+='<p>'+data_notice+'</p><p>Подробности и состояние данных каждого кадра: manifest.json. Пропуски и ошибки не считаются успешной проверкой.</p>'+''.join(rows)+'</html>'
    (folder/'index.html').write_text(page,encoding='utf-8')
    archive=folder.with_suffix('.zip');temporary=archive.with_suffix('.zip.tmp')
    with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for file in sorted(folder.rglob('*')):
            if file.is_file():z.write(file,folder.name+'/'+file.relative_to(folder).as_posix())
    temporary.replace(archive)
    return str(archive)

def retire_capture_window(window):
    """A synthetic window dies after its detached operations have settled."""
    if getattr(window,'_capture_retiring',False):return
    window._capture_retiring=True
    if hasattr(window,'dispose'):window.dispose()
    elif hasattr(window,'shutdown'):window.shutdown()
    from .workers import LatestWorker
    workers=window.findChildren(LatestWorker)
    for worker in workers:worker.close()
    def release_when_idle():
        if all(not isValid(w) or w.idle() for w in workers):window.deleteLater()
        else:QTimer.singleShot(25,window,release_when_idle)
    release_when_idle()


class InterfaceCapture(QObject):
    finished=Signal(object)
    def __init__(self,main,folder,scenes=None,*,notify=True,settle_ms=450,timeout_ms=12000,prepare_scene=None,demo=False,capture_data=None,profiler=None,profile_passive=False,profile_screenshots=True):
        super().__init__(main);self.main=main;self.folder=Path(folder);self.notify=notify;self.settle=settle_ms/1000;self.timeout=timeout_ms/1000
        self.scenes=scenes;self.active=False;self.phase='idle';self.current=None;self.target=None;self.queue=deque();self.seen=set();self.records=[];self.owned=[];self.archive=None
        self.timer=QTimer(self);self.timer.setInterval(80);self.timer.timeout.connect(self.tick)
        self.modal_watch=QTimer(self);self.modal_watch.setInterval(80);self.modal_watch.timeout.connect(self.watch_modal)
        self.report={};self._restoring=False;self._saving=False;self._cancelled=False;self._advancing=False
        self.profiler=profiler
        self.profile_passive=bool(profile_passive)
        self.profile_screenshots=bool(profile_screenshots)
        from .capture_journal import CaptureJournal
        self.journal=CaptureJournal()
        if profiler:
            from .interface_profile_actions import ProfileActions
            self.profile_actions=ProfileActions(self)
        self._injecting=False
        self._profile_capture_bytes=0
        self._profile_capture_limit_reported=False
        self.prepare_scene=prepare_scene;self.demo=bool(demo);self._factory_epoch=0;self.capture_data=capture_data
    def start(self):
        from . import __version__
        from PySide6.QtCore import qVersion
        self.folder.mkdir(parents=True,exist_ok=bool(self.profiler));(self.folder/'screenshots').mkdir()
        self.active=True;self.main._interface_capture=self
        self.old_route=self.main.navigation.active or 'structure';self.old_views={k:getattr(p,'view',getattr(p,'_view','')) for k,p in self.main.pages.items()}
        self.old_footer=self.main.footer.text();self.old_expanded={k:i.isExpanded() for k,i in self.main.items.items()}
        self.old_tabs=[(t,t.currentIndex()) for t in self.main.findChildren(QTabWidget)]
        self.old_scrolls=[(a,a.verticalScrollBar().value()) for a in self.main.findChildren(QScrollArea)]
        self.old_autosave=self.main.autosave_timer.isActive();self.main.autosave_timer.stop()
        self.old_windows=[w for w in QApplication.topLevelWidgets() if w is not self.main and w.isVisible() and w.windowType()!=Qt.WindowType.ToolTip]
        self.report={'schema':2,'version':__version__,'data_source':'synthetic_demo' if self.demo else 'current_interface','scientific_validation':False,'started_at':datetime.now().astimezone().isoformat(),'status':'running','captures':self.records,
          'system':{'platform':platform.platform(),'python':platform.python_version(),'qt':qVersion(),'qt_platform':QGuiApplication.platformName(),'theme':str(self.main.preferences.get('gui_theme','')),'screens':[
          {'name':s.name(),'geometry':[s.geometry().x(),s.geometry().y(),s.geometry().width(),s.geometry().height()],'available':[s.availableGeometry().width(),s.availableGeometry().height()],'dpr':s.devicePixelRatio(),'logical_dpi':s.logicalDotsPerInch(),'physical_dpi':s.physicalDotsPerInch()} for s in QGuiApplication.screens()]}}
        if self.profiler:
            self.main.navigation.committed.connect(self.profile_actions.route_committed)
            self.report['schema']=3
            self.report['data_source']=self.profiler.environment['dataset']['kind']
            self.report['performance']={'schema':1,'preset':self.profiler.preset,'status':'running','screenshots':self.profile_screenshots}
        from .interface_capture_catalog import scenes as catalog
        plan=list(self.scenes if self.scenes is not None else catalog(self.main,demo=self.demo))
        # Already-open result windows are evidence too; hide them during the tour
        # and restore them afterwards rather than closing or applying their drafts.
        existing=[Scene('open-window-'+str(i),w.windowTitle() or type(w).__name__,lambda w=w:w) for i,w in enumerate(self.old_windows) if not isinstance(w,QtMessageBox)]
        if self.profiler:
            from .interface_profile_actions import plan as profile_plan
            config=self.profiler.plan
            plan=profile_plan(plan,self.profiler.preset,config['repeats'],config['scene_limit'],self)
            self.report['performance']['scene_keys']=[s.key for s in plan]
        self.plan=deque(existing+plan)
        self.report['planned']=[{'key':scene.key,'title':scene.title,'route':scene.route} for scene in self.plan]
        for w in self.old_windows:w.hide()
        from PySide6.QtWidgets import QToolTip
        QToolTip.hideText();self.main.project_menu.hide();self.main.showMaximized();self.main.raise_();self.main.activateWindow()
        QApplication.instance().installEventFilter(self);self.phase='next';self.timer.start();self.modal_watch.start()
    def eventFilter(self,obj,event):
        if not self.active or self._injecting:return False
        if event.type()==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape:self.cancel();return True
        if event.type()==QEvent.Type.ShortcutOverride:event.accept();return True
        if event.type()==QEvent.Type.Shortcut:return True
        if event.type() in (QEvent.Type.MouseButtonPress,QEvent.Type.MouseButtonRelease,QEvent.Type.MouseButtonDblClick,QEvent.Type.Wheel,QEvent.Type.KeyPress,QEvent.Type.KeyRelease):return True
        return False
    def record(self,status,key,title,**extra):
        row={'status':status,'key':key,'title':title,**extra};self.records.append(row)
        # Preserve partial evidence even if the application/driver terminates later.
        self.checkpoint()
    def checkpoint(self):
        if self.report:
            report={**self.report,'captures':list(self.records)}
            if 'performance' in report:report['performance']=dict(report['performance'])
            self.journal.put(self.folder/'manifest.json',report)
    def readiness_diagnostics(self):
        route=self.current.route.partition('.')[0] if self.current else '';owner=self.main.pages.get(route);views=[]
        for preview in getattr(owner,'previews',lambda:[])():
            view=preview.view;gl=getattr(view,'gl',None)
            views.append({'visible':preview.isVisibleTo(owner),'size':[view.width(),view.height()],'backend':view.backend,'pending':repr(view.pending)[:800],'frame':repr(view.frame_key)[:800],'GL_initialized':bool(gl and gl.scene is not None),'GL_valid':bool(gl and gl.isValid()),'fallback':getattr(view,'fallback_reason','')})
        return {'active':self.main.navigation.active,'pending':repr(self.main.navigation.pending)[:1200],'owner_idle':bool(owner is None or not hasattr(owner,'idle') or owner.idle()),'views':views}
    def ready(self):
        if self.main.navigation.pending is not None:return False
        from PySide6.QtCore import QAbstractAnimation
        root=self.main.pages.get(self.current.route.partition('.')[0],self.main)
        if any(a.loopCount()!=-1 and a.state()==QAbstractAnimation.State.Running for a in root.findChildren(QAbstractAnimation)):return False
        route=self.current.route.partition('.')[0]
        if route and self.main.navigation.active!=route:return False
        owner=self.main.pages.get(route)
        if owner and hasattr(owner,'idle') and not owner.idle():return False
        if self.target is not None and self.target is not self.main:
            idle=getattr(self.target,'idle',None)
            if callable(idle) and not idle():return False
            for name in ('worker','reader','offset_worker','advisor_worker'):
                worker=getattr(self.target,name,None)
                if worker and hasattr(worker,'idle') and not worker.idle():return False
        return True
    def tick(self):
        # Factories can open nested modal event loops. Never invoke the same
        # factory again from its timer; the independent modal watcher can close it.
        if not self.active or self._advancing:return
        self._advancing=True
        try:self.advance()
        except Exception as error:
            key=self.current.key if self.current else self.phase
            try:self.record('error',key,self.current.title if self.current else 'Тест интерфейса',reason=str(error),traceback=traceback.format_exc(),**self.error_details(error))
            except OSError:self._cancelled=True;self.finish();return
            self.close_scene();self.phase='next'
        finally:self._advancing=False
    @staticmethod
    def error_details(error):
        budget=getattr(error,'budget',None)
        return {'memory_budget':dict(budget)} if isinstance(budget,dict) else {}
    def watch_modal(self):
        if not self.active:return
        try:self.unexpected_message()
        except Exception as error:
            dialog=QApplication.activeModalWidget()
            if isinstance(dialog,QtMessageBox):dialog.reject()
            try:self.record('error','modal-capture','Съёмка сообщения',reason=str(error))
            except OSError:self.cancel()
    def unexpected_message(self):
        # Route construction may raise a modal error in a nested Qt event loop.
        # Preserve that evidence and reject the message; never accept a prompt.
        dialog=QApplication.activeModalWidget()
        if not isinstance(dialog,QtMessageBox) or dialog is self.target or self.current is None:return False
        now=time.monotonic();pending=getattr(self,'_unexpected',None)
        if pending is None or pending[0] is not dialog:self._unexpected=(dialog,now);return True
        if now-pending[1]<self.settle:return True
        target,variant=self.target,getattr(self,'variant','')
        try:
            self.target=dialog;self.variant='Сообщение приложения';self.capture()
            self.record('error',self.current.key+'/message',self.current.title,reason=dialog.text())
        finally:
            self.target=target;self.variant=variant;self._unexpected=None;dialog.reject()
        return True
    def advance(self):
        now=time.monotonic()
        if self.phase=='next':
            self.close_scene()
            if not self.plan:self.finish();return
            self.current=self.plan.popleft();self.report['current_scene']={'key':self.current.key,'title':self.current.title};self.checkpoint();self.target=None;self.queue.clear();self.seen.clear();self._visits=0
            self.main.footer.setText('Тест интерфейса · '+self.current.title+' · Esc — остановить')
            self.deadline=now+self.timeout;self.after=now+self.settle
            self.phase='prepare'
            if self.profiler:self.profile_actions.begin(self.current)
            return
        if now>self.deadline:
            self.record('error',self.current.key,self.current.title,reason='Интерфейс не успел подготовиться за отведённое время.',readiness=self.readiness_diagnostics())
            self.close_scene();self.phase='next';return
        if self.phase=='prepare':
            if self.prepare_scene and not self.prepare_scene(self.current):return
            self.phase='route';self.deadline=now+self.timeout;self.after=now+self.settle
            if self.current.route:
                if self.profiler:
                    self.profile_actions.route_started=True
                    page=self.main.pages.get(self.current.route.partition('.')[0])
                    self.profiler.begin_action('route',page,'NavigationService request')
                self.main.select_route(self.current.route)
                if self.profiler:self.profiler.action_phase('route','request_return')

            return
        if self.phase=='route':
            if (not self.profiler or self.profile_passive) and now<self.after:return
            if not self.ready():return
            if self.profiler:self.profile_actions.ready()
            if now<self.after:return
            if self.current.requires:
                reason=self.current.requires()
                if reason:self.record('skipped',self.current.key,self.current.title,reason=str(reason));self.phase='next';return
            self.before=set(QApplication.topLevelWidgets());self.before_visible={w for w in self.before if w.isVisible()};self._open_done=False;self._open_result=None;self.phase='opening';epoch=self._factory_epoch
            QTimer.singleShot(0,self,lambda:self.open_factory(epoch));return
        if self.phase=='opening':
            # An ordinary Qt action can use exec()/getInt(). Capture the real
            # modal form inside its nested event loop, then reject it at cleanup.
            modal=QApplication.activeModalWidget()
            if isinstance(modal,QDialog) and not isinstance(modal,QtMessageBox) and modal not in self.before:self.target=modal
            elif not self._open_done:return
            else:self.target=self._open_result if isinstance(self._open_result,QWidget) else None
            if self.target is None:
                created=[w for w in QApplication.topLevelWidgets() if w not in self.before_visible and w.isWindow() and w.isVisible() and w.windowType()!=Qt.WindowType.ToolTip]
                if created:self.target=created[-1]
                else:
                    # Native Qt form adapters publish after their construction
                    # callback returns. Let that queued layout/Show run first.
                    if now-getattr(self,'_open_returned',now)<max(.6,self.settle):return
                    self.record('skipped',self.current.key,self.current.title,reason='Окно недоступно в текущем состоянии проекта.');self.phase='next';return
            if self.target is not self.main and self.target not in self.old_windows:self.owned.append(self.target)
            if self.profiler:self.profiler.target_window(self.target)
            self.target.show();self.target.raise_()
            if self.target.windowType()!=Qt.WindowType.Popup:self.target.activateWindow()
            self.root=self.main.pages.get(self.current.route.partition('.')[0],self.target) if self.target is self.main else self.target
            self.queue.append(('Основной вид',[],[],'Основной вид'))
            if self.profile_screenshots and self.current.variants and (not self.profiler or self.profile_passive or self.profiler.preset!='quick'):
                for title,commands in self.current.variants(self.target):self.queue.append((title,commands,[],title))
            self._interaction_done=False
            self.next_variant();return
        if self.phase=='interacting':
            if not self.ready():return
            command=next(self._interactions,None)
            if command is not None:command();return
            self._interaction_done=True;self.after=now+self.settle;self.phase='settle';return
        if self.phase=='settle':
            if now<self.after or not self.ready() or not self.target.isVisible():return
            if self.profiler and not self.profile_passive and not self._interaction_done:
                self._interactions=iter(self.profile_actions.interaction())
                self.phase='interacting';return
            self.capture()
            if self.profile_screenshots and (not self.profiler or self.profile_passive or (self.profiler.preset!='quick' and self.profile_actions.visits[self.current.key]==1)):
                self.expand()
            self.next_variant()
        if self.phase=='applying':
            if self._commands_to_apply:
                try:
                    command=self._commands_to_apply.popleft()
                    if self.profiler:self.profile_actions.dispatch('variant',self.root,command,'InterfaceCapture variant')
                    else:command()
                except Unavailable as error:self.record('skipped',self.current.key+'/variant',self.current.title+' · '+self.variant,reason=str(error));self.next_variant()
                return
            self.after=now+self.settle;self.phase='settle'
    def open_factory(self,epoch):
        if not self.active or epoch!=self._factory_epoch:return
        from .ui_metrics import span
        try:
            with span('qt_window_proxy','scene.open'):result=self.current.open()
        except Exception as error:
            if epoch!=self._factory_epoch:return
            for window in QApplication.topLevelWidgets():
                if window not in self.before and window.isWindow() and (window.isVisible() or getattr(window,"_fglab_capture_owned",False)):self.owned.append(window)
            self.record('skipped' if isinstance(error,Unavailable) else 'error',self.current.key,self.current.title,reason=str(error),traceback=traceback.format_exc(),**self.error_details(error));self.close_scene();self.phase='next';return
        if epoch==self._factory_epoch and self.active:self._open_result=result;self._open_done=True;self._open_returned=time.monotonic()
    def next_variant(self):
        if not self.queue:self.close_scene();self.phase='next';return
        if self._visits>=160:
            self.record('skipped',self.current.key+'/limit',self.current.title,reason='Достигнут предел 160 состояний окна.');self.queue.clear();return self.next_variant()
        self.variant,self.commands,self.restore_commands,self.scope=self.queue.popleft()
        self._commands_to_apply=deque(self.commands)
        self.target.raise_();QWidget.update(self.target);self.after=time.monotonic()+self.settle;self.deadline=time.monotonic()+self.timeout;self.phase='applying'
    def capture(self):
        from .ui_metrics import span
        self._visits+=1
        if self.profiler and (self._profile_capture_bytes>=96*1024**2 or sum(r['status']=='captured' for r in self.records)>=240):
            if not self._profile_capture_limit_reported:
                self._profile_capture_limit_reported=True
                self.record('skipped','profile-screenshot-limit','Снимки интерфейса',
                            reason='Достигнут предел снимков: 240 файлов или 96 МиБ.')
            return
        state=self.capture_data(self.current) if self.capture_data else None
        content=visible_content(self.target)
        backends={}
        for key,page in self.main.pages.items():
            if key==self.main.navigation.active:
                try:backends[key]=page.render_backend
                except AttributeError:backends[key]='qpainter'
        if self.profiler:
            for preview in getattr(self.main.pages.get(self.main.navigation.active),'previews',lambda:[])():
                if preview.isVisible():
                    backends[f'{self.main.navigation.active}.{len(backends)}']=preview.view.backend
        reason=self.evidence_issue(state,content)
        evidence={'evidence':'partial' if reason else 'ready','renderers':backends,'data_state':state,'content':content}
        if os.name=='nt':
            evidence['native_caption']={'main':getattr(self.main,'_fglab_caption_result',None),
                                        'target':getattr(self.target,'_fglab_caption_result',None)}
        if self.profiler and not self.profile_screenshots:
            ratio=self.target.devicePixelRatioF()
            self.record('observed',self.current.key,self.current.title,pixels=[round(self.target.width()*ratio),round(self.target.height()*ratio)],**evidence)
        else:
            with span('screenshot','screen_image'):image,meta=screen_image(self.target)
            number=sum(r['status']=='captured' for r in self.records)+1
            safe=''.join(c if c.isascii() and (c.isalnum() or c in '-_') else '-' for c in self.current.key)
            name=f'screenshots/{number:04d}-{safe[:80]}.png';path=self.folder/name
            with span('screenshot','png_save'):
                if not image.save(str(path),'PNG'):raise OSError('Не удалось сохранить '+str(path))
            if self.profiler:self._profile_capture_bytes+=path.stat().st_size
            frame=self.target.frameGeometry()
            self.record('captured',self.current.key,self.current.title+' · '+self.variant,file=name,pixels=[image.width(),image.height()],dpr=image.devicePixelRatio(),window_title=self.target.windowTitle(),geometry=[frame.x(),frame.y(),frame.width(),frame.height()],**evidence,**meta)
        if reason:
            error=getattr(self.main.surface,'_scene_failure',None) if self.current.route.startswith('surface.') else None
            self.record('error',self.current.key+'/data',self.current.title,reason=reason,data_state=state,**self.error_details(error))

    def evidence_issue(self,state,content):
        if state is not None and not state.get('populated',True):
            return 'Демонстрационные данные не отображены.'
        key=self.current.key
        if self.demo and key in ('molecule-analysis-ir','molecule-analysis-uv','molecule-analysis-vibronic','molecule-analysis-nmr','molecule-analysis-pes') and not any(
                ax['has_data'] for plot in content['plots'] for ax in plot['axes']):
            return 'В окне результата не виден график с данными.'
        if key.startswith('workspace-surface.') and getattr(self.main.surface,'_scene_failure',None):
            return str(self.main.surface._scene_failure)
        return ''

    def expand(self):
        prefix=list(self.commands);new=[]
        for book in self.root.findChildren(QTabWidget):
            if not visible(book,self.root) or not book.tabBar().isVisible():continue
            path=object_path(book,self.root);original=book.currentIndex();self.seen.add(('tab',self.scope,path,original))
            for i in range(book.count()):
                token=('tab',self.scope,path,i)
                if token in self.seen or not book.isTabEnabled(i) or not book.isTabVisible(i):continue
                self.seen.add(token);new.append((self.variant+' / '+book.tabText(i),prefix+tab_context(book,self.root)+[lambda p=path,i=i:select_tab(self.root,p,i)],[],self.scope))
        for area in self.root.findChildren(QScrollArea):
            if not visible(area,self.root):continue
            bar=area.verticalScrollBar();maximum=bar.maximum()
            if maximum<=0:continue
            path=object_path(area,self.root);self.seen.add(('scroll',self.scope,path,bar.value()))
            # Consecutive overlapping views cover long parameter forms, without
            # enumerating rows in scientific result tables.
            stride=max(100,round(area.viewport().height()*.85));positions=list(range(0,maximum+1,stride))+[maximum]
            for value in positions[:24]:
                token=('scroll',self.scope,path,value)
                if token in self.seen:continue
                self.seen.add(token);new.append((self.variant+f' / прокрутка {value}',prefix+tab_context(area,self.root)+[lambda p=path,v=value:scroll_to(self.root,p,v)],[],self.scope))
        self.queue.extendleft(reversed(new))
    def close_scene(self):
        self._factory_epoch+=1
        if self.current and self.current.cleanup and self.target is not None and isValid(self.target):
            try:self.current.cleanup(self.target)
            except Exception as e:self.record('error',self.current.key+'/cleanup',self.current.title,reason=str(e))
        # Cancellation can happen between return from the factory and adoption
        # by the next timer tick. An explicit ownership tag distinguishes
        # transient dialogs from cached children and user-owned windows.
        pending=[w for w in QApplication.topLevelWidgets() if getattr(w,'_fglab_capture_owned',False) and
                 w not in getattr(self,'before',()) and not getattr(w,'_capture_retiring',False)]
        for window in dict.fromkeys([*self.owned,*pending]):
            if not isValid(window):continue
            if isinstance(window,QDialog):window.reject()
            else:window.close()
            if isValid(window) and getattr(window,'_fglab_capture_owned',False):
                retire_capture_window(window)
        self.owned.clear()
        self._open_result=None;self.root=None;self.before=set();self.before_visible=set()
        self.commands=[];self.restore_commands=[];self._commands_to_apply=deque()
        if self.target is not None and isValid(self.target) and self.target in self.old_windows:self.target.hide()
        if self.profiler and self.current is not None:self.profiler.end_scene()
        self.target=None;self.current=None
    def cancel(self):
        if self.active:
            dialog=QApplication.activeModalWidget()
            if isinstance(dialog,QtMessageBox) and dialog is not self.target:dialog.reject()
            self._cancelled=True;self.finish()
    def finish(self):
        if not self.active:return
        self.timer.stop();self.modal_watch.stop();self.active=False
        QApplication.instance().removeEventFilter(self)
        def restore(key,operation):
            try:operation()
            except Exception as error:self.records.append({'status':'error','key':'restore-'+key,'title':'Восстановление интерфейса','reason':str(error)})
        restore('scene',self.close_scene)
        for book,index in self.old_tabs:
            if isValid(book) and index<book.count():restore('tab',lambda b=book,i=index:b.setCurrentIndex(i))
        for area,value in self.old_scrolls:
            if isValid(area):restore('scroll',lambda a=area,v=value:a.verticalScrollBar().setValue(v))
        for key,view in self.old_views.items():
            page=self.main.pages.get(key)
            if view and hasattr(page,'show_view'):
                try:page.show_view(view)
                except Exception as error:self.records.append({'status':'error','key':'restore-'+key,'title':'Восстановление вида','reason':str(error)})
        for key,expanded in self.old_expanded.items():restore('navigation',lambda k=key,e=expanded:self.main.items[k].setExpanded(e))
        view=self.old_views.get(self.old_route,'');restore('route',lambda:self.main.select_route(self.old_route+('.'+view if view and self.old_route not in ('molecule','polymer','structure','geometry') else '')))
        for window in self.old_windows:
            if isValid(window):restore('window',window.show)
        borrowed=getattr(self,'_bench_wizard',None)
        if borrowed:
            wizard,draft,snapshot=borrowed;self._bench_wizard=None
            def restore_wizard():
                wizard.restore(draft)
                if snapshot:wizard.bind(snapshot,self.main.molecule.store.root)
            restore('wizard',restore_wizard)
        self.report['current_scene']=None;self.report['status']='cancelled' if self._cancelled else 'complete_with_errors' if any(r['status']=='error' for r in self.records) else 'complete';self.report['finished_at']=datetime.now().astimezone().isoformat()
        self.main.footer.setText('Тест интерфейса · Сохранение пакета…')
        from .workers import LatestWorker
        self.writer=LatestWorker(self);self.writer.ready.connect(self.saved);self.writer.failed.connect(self.save_failed);self._saving=True
        report=self.report;folder=self.folder;profiler=self.profiler
        if profiler:
            self.main.navigation.committed.disconnect(self.profile_actions.route_committed)
            self.profile_actions.finalize()
            profiler.close()
            report['performance']['dropped']=profiler.dropped
        def write(cancel):
            self.journal.wait()
            if profiler:
                profiler.wait()
                if profiler.error:report['performance']['writer_error']=profiler.error
            return write_bundle(folder,report)
        self.writer.submit(write)
    def saved(self,path):
        self.archive=path;self._saving=False;self.main._interface_capture=None
        if self.old_autosave:self.main.autosave_timer.start(400)
        self.main.footer.setText('Снимки интерфейса: '+path);self.finished.emit(self.report)
        if self.notify:
            box=QMessageBox(self.main);box.setWindowTitle('Тест интерфейса');count=sum(r['status']=='captured' for r in self.records);skipped=sum(r['status']=='skipped' for r in self.records);errors=sum(r['status']=='error' for r in self.records)
            box.setText(f'Сохранено снимков: {count}\nПропущено окон: {skipped}\nОшибок: {errors}\n\nПакет для передачи агенту:\n{path}')
            open_button=box.addButton('Открыть папку',QMessageBox.ButtonRole.ActionRole);box.addButton('Закрыть',QMessageBox.ButtonRole.RejectRole)
            box.buttonClicked.connect(lambda b:QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder))) if b is open_button else None);self.result_box=box;box.show()
    def save_failed(self,error):
        self._saving=False;self.main._interface_capture=None
        if self.old_autosave:self.main.autosave_timer.start(400)
        self.main.footer.setText('Не удалось собрать ZIP: '+str(error));self.finished.emit(self.report)
        if self.notify:QMessageBox.warning(self.main,'Тест интерфейса','ZIP не создан: '+str(error)+'\nPNG и промежуточный отчёт: '+str(self.folder))

def start_current(main):
    old=getattr(main,'_interface_capture',None)
    if old is not None and (old.active or old._saving):return old
    if main._project_switching or main._closing or not main.idle():
        main.footer.setText('Тест интерфейса: дождитесь завершения текущих операций и повторите запуск.');return None
    try:
        root=QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        parent=Path(root)/'FGLab'/'InterfaceTests';parent.mkdir(parents=True,exist_ok=True)
        stamp=datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f')
        runner=InterfaceCapture(main,parent/stamp);main._interface_capture=runner;runner.start()
    except Exception as error:
        runner=getattr(main,'_interface_capture',None)
        if runner is not None and runner.active and hasattr(runner,'old_tabs'):
            runner.cancel()
        else:main._interface_capture=None
        QMessageBox.warning(main,'Тест интерфейса','Не удалось начать съёмку: '+str(error));return None
    return runner

def start(main):
    from .interface_capture_process import choose
    return choose(main)
