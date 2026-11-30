"""FGLab-Server Studio: native Qt presentation over the local queue contract."""
from collections import deque
from pathlib import Path
import json
import os
import re
import shutil
import time

from PySide6.QtCore import Qt, QTimer, Signal, QSignalBlocker, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QBoxLayout,
    QLabel, QPushButton, QCheckBox, QTabWidget, QFormLayout, QLineEdit, QComboBox, QStackedWidget,
    QSplitter, QHeaderView, QAbstractItemView, QFileDialog, QPlainTextEdit, QListWidget,
    QScrollArea, QMessageBox)

from .atom_table import ClearableTable
from .table import SnapshotTable
from .task_panel import TaskPanel
from .workers import LatestWorker
from .message_boxes import MessageBox
from .theme import apply
from .server_studio import skin, card, column, row, label
from fglab_core.server_queue import ACTIVE, TERMINAL, VERSION

NAMES={'starting':'Запуск','queued':'В очереди','running':'Выполняется','recovering':'Восстановлена',
       'completed':'Завершено','failed':'Ошибка расчёта','cancelled':'Отменено','publish_failed':'Ошибка переноса',
       'interrupted':'Прервано','publishing':'Переносится','stopping':'Останавливается'}
MODES={'running':'Запуск разрешён','paused':'Запуск на паузе','draining':'Завершение после очереди'}
DELIVERY={'publishing':'Переносится','retrying':'Повтор переноса','delivered':'Доставлено','failed':'Ошибка переноса','none':'Без переноса'}
SECTIONS=(('queue','Очередь','queue'),('history','История','history'),('resources','Ресурсы','cpu'),
          ('diagnostics','Диагностика','pulse'))


def stamp(value, short=False):
    return time.strftime('%d.%m %H:%M' if short else '%d.%m.%Y %H:%M:%S',time.localtime(value)) if value else '—'


def state(job):
    if job.get('delivery')=='retrying':return 'Повтор переноса'
    return NAMES.get('stopping' if job.get('cancel') and job['state'] in ACTIVE else job['state'],job['state'])


def resources(spec, full=True):
    if not spec:return '—'
    text=f"{spec.get('cores','—')} CPU · {spec.get('memory_gb',0):.2f} ГиБ"
    if full:text+=f" · %MaxCore {spec.get('memory_per_core_mb','—')} МБ"
    return text+(' · ядер выделено меньше' if spec.get('cores_reduced') else '')


class JobList(QWidget):
    def __init__(self,owner,history=False):
        super().__init__()
        self.owner=owner;self.history=history
        box=column(self);self.setProperty('serverCard',True)
        filters=row();box.addLayout(filters)
        self.query=QLineEdit();self.query.setPlaceholderText('Задача, проект, ID…');self.query.setClearButtonEnabled(True)
        filters.addWidget(self.query,1)
        self.filter=QComboBox();self.filter.setMinimumContentsLength(11)
        options=[('', 'Все исходы'),('completed','Завершённые'),('errors','Ошибки'),('cancelled','Отменённые')] if history else [
            ('','Все состояния'),('running','Активные'),('queued','Ожидающие'),('publishing','Перенос')]
        for key,text in options:self.filter.addItem(text,key)
        filters.addWidget(self.filter)
        self.tree=ClearableTable();self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.tree.verticalHeader().hide()
        self.tree.setShowGrid(False);self.tree.setAlternatingRowColors(True)
        self.model=SnapshotTable(('Задача','Состояние','CPU / ОЗУ','Время'),self.tree)
        self.tree.setModel(self.model);h=self.tree.horizontalHeader()
        h.setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        for i,w in enumerate((0,125,124,95)):
            if i:self.tree.setColumnWidth(i,w)
        box.addWidget(self.tree,1)
        bottom=row();box.addLayout(bottom)
        self.count=label('');bottom.addWidget(self.count,1)
        if history:
            self.prev=owner.button('‹ Назад',lambda:owner.turn_history(False))
            self.next=owner.button('Далее ›',lambda:owner.turn_history(True))
            bottom.addWidget(self.prev);bottom.addWidget(self.next)
        else:
            self.follow=QCheckBox('Следить за активной');self.follow.setChecked(True);bottom.addWidget(self.follow)
            self.follow.toggled.connect(owner.resume_follow)
        self.tree.selectionModel().selectionChanged.connect(lambda *a:owner.selection(self))
        self.query.textChanged.connect(lambda *a:owner.refresh_filter(self))
        self.filter.currentIndexChanged.connect(lambda *a:owner.refresh_filter(self))

    def resizeEvent(self,event):
        self.tree.setColumnHidden(2,self.width()<500);self.tree.setColumnHidden(3,self.width()<410)
        super().resizeEvent(event)

    def refresh_rows(self,rows,selected):
        tree=self.tree;bar=tree.verticalScrollBar();pos=bar.value()
        ids=[r['id'] for r in rows]
        with QSignalBlocker(tree.selectionModel()):
            self.model.bind_snapshot(ids,[(('↑  ' if r.get('priority') and r['state']=='queued' else '')+r['title'],
                state(r),resources(r.get('allocation') or r.get('requested_resources'),False),
                stamp(r.get('ended') if self.history else r.get('submitted'),True)) for r in rows])
            if selected in ids:
                if self.selected()!=selected:tree.selectRow(ids.index(selected))
            elif self.selected():tree.clearSelection()
            bar.setValue(pos)
        self.count.setText(f'Записей: {len(ids)}')

    def selected(self):
        indices=self.tree.selectionModel().selectedRows()
        return self.model.ids[indices[0].row()] if indices else None


class ServerWindow(QMainWindow):
    closed=Signal()

    def __init__(self,server,check_orca=True):
        super().__init__()
        self.server=server;self.setWindowTitle('FGLab-Server '+VERSION);self.resize(1240,800);self.setMinimumSize(790,620)
        from fglab_core.preferences import load
        self.preferences,_=load()
        self.route='queue';self.mode='running';self.jobs={};self.history={};self.selected=None
        self.remembered={'queue':None,'history':None};self.generation=0;self.offset=0;self.stream=None;self.tail=''
        self.configured=False;self.log_finished=False;self.events=deque(maxlen=180);self.event_revision=0;self.paths={}
        self.history_pages=[None];self.history_next=None;self.history_revision=0;self._resources_edited=False;self._days_edited=False
        self.closing=False;self._accept_close=False;self.doctor_id=None;self.doctor_notice=''
        body=QWidget();body.setObjectName('serverStudio');self.setCentralWidget(body)
        frame=column(body,(0,0,0,0),0)
        mast=QWidget();mast.setObjectName('serverMast');mast.setFixedHeight(53)
        head=row(mast,16);head.setContentsMargins(17,0,13,0)
        from .studio_components import Wordmark
        self.wordmark=Wordmark(suffix='-Server');head.addWidget(self.wordmark)
        head.addWidget(label('●','serverLed'));head.addWidget(label('Локальный сервер','serverVersion'))
        head.addStretch()
        self.mast_buttons={}
        for key,title,action in [('minimize','Свернуть окно',self.showMinimized),('power','Завершить сервер',self.close)]:
            button=self.button('',action);button.setObjectName('serverMastAction');button.setFixedSize(34,31)
            button.setToolTip(title);button.setAccessibleName(title);head.addWidget(button);self.mast_buttons[key]=button
        self.shutdown=self.mast_buttons['power'];frame.addWidget(mast)
        shell=row(spacing=0);frame.addLayout(shell,1)
        rail=QWidget();rail.setObjectName('serverRail');rail.setFixedWidth(172);shell.addWidget(rail)
        nav=column(rail,(10,14,10,12),7)
        self.nav={}
        for key,title,icon in SECTIONS:
            b=self.button(title,lambda key=key:self.select_route(key));b.setCheckable(True);b.setProperty('serverNav',True)
            b.setProperty('serverIcon',icon);nav.addWidget(b);self.nav[key]=b
        nav.addStretch();nav.addWidget(label('FGLab · '+VERSION,'serverVersion'))
        area=self.work_area=QWidget();area.setProperty('serverPage',True);outer=column(area,(18,14,18,9),9);shell.addWidget(area,1)
        titlebar=row();outer.addLayout(titlebar);self.title=label('Очередь','serverTitle');titlebar.addWidget(self.title,1)
        self.pause=self.button('Пауза запуска',self.toggle_pause);titlebar.addWidget(self.pause)
        self.pause.setProperty('serverPrimary',True)
        self.limits=self.button('Лимиты',lambda:self.select_route('resources'));titlebar.addWidget(self.limits)
        self.to_queue=self.button('К очереди',lambda:self.select_route('queue'));titlebar.addWidget(self.to_queue)
        self.csv=self.button('Скачать список',self.export_history);titlebar.addWidget(self.csv)
        self.banner=label('','serverBanner');self.banner.setWordWrap(True)
        self.cancel_drain=self.button('Отменить завершение',lambda:self.command('drain',on=False));banner=row()
        self.blocking=None;self.blocked_job=self.button('Показать задачу',self.show_blocker)
        self.blocked_job.hide();self.cancel_drain.hide();self.banner.hide()
        banner.addWidget(self.banner,1);banner.addWidget(self.blocked_job);banner.addWidget(self.cancel_drain);outer.addLayout(banner)
        self.dashboard=QWidget();metrics=row(self.dashboard);self.metrics={}
        for key,title in [('cpu','Ядра CPU'),('memory','Память'),('jobs','Задачи'),('mode','Режим запуска')]:
            frame,box=card();box.addWidget(label(title,'serverSubtle'))
            value=label('—','serverMetric');value.setWordWrap(True);box.addWidget(value);metrics.addWidget(frame,1);self.metrics[key]=value
        outer.addWidget(self.dashboard)
        self.book=QStackedWidget();outer.addWidget(self.book,1)
        self.queue_list=JobList(self);self.history_list=JobList(self,True)
        self.lists=QStackedWidget();self.lists.addWidget(self.queue_list);self.lists.addWidget(self.history_list)
        self.split=QSplitter();self.split.setChildrenCollapsible(False);self.split.addWidget(self.lists)
        self.inspect_frame=self.inspector();self.split.addWidget(self.scroll(self.inspect_frame))
        self.split.setStretchFactor(0,53);self.split.setStretchFactor(1,47)
        self.split.setSizes([510,455]);self.book.addWidget(self.split)
        self.book.addWidget(self.make_resources());self.book.addWidget(self.make_diagnostics())
        self.note=label('','serverSubtle');self.note.setWordWrap(True);outer.addWidget(self.note)
        self.reader=LatestWorker(self);self.reader.ready.connect(self.loaded);self.reader.failed.connect(self.error)
        self.commands=LatestWorker(self);self.commands.ready.connect(self.command_done);self.commands.failed.connect(self.error)
        self.orca=LatestWorker(self);self.orca.ready.connect(self.orca_ready);self.orca.failed.connect(lambda e:self.orca_ready(str(e)))
        self.timer=QTimer(self);self.timer.setInterval(500);self.timer.timeout.connect(self.poll)
        self.restart_timer=QTimer(self);self.restart_timer.setInterval(25);self.restart_timer.timeout.connect(self.finish_close)
        app=QApplication.instance();apply(app,self.preferences);skin(self)
        self.select_route('queue');self.timer.start()
        if check_orca:
            from fglab_core.orca_runtime import discover
            self.orca.submit(lambda cancel:discover(persist=False,cancel_event=cancel))

    @staticmethod
    def button(text,call):
        button=QPushButton(text);button.clicked.connect(lambda checked=False:call());return button

    def inspector(self):
        frame,box=card();frame.setMinimumWidth(340)
        self.job_title=label('Выберите задачу','serverHeading');self.job_title.setWordWrap(True);box.addWidget(self.job_title)
        self.empty_inspector=label('Выберите задачу в списке','serverSubtle');box.addWidget(self.empty_inspector);
        self.job_line=label('','serverSubtle');self.job_line.setWordWrap(True);box.addWidget(self.job_line)
        actions=row();box.addLayout(actions)
        self.open=self.button('Папка проекта',lambda:self.open_path('project'));actions.addWidget(self.open)
        self.priority=self.button('Поднять приоритет',self.toggle_priority);actions.addWidget(self.priority)
        self.stop_job=self.button('Остановить',self.cancel);actions.addWidget(self.stop_job);actions.addStretch()
        self.empty_space=QWidget();box.addWidget(self.empty_space,1)
        self.tabs=QTabWidget();box.addWidget(self.tabs,1)
        self.panel=TaskPanel(self.tabs,self);self.panel.enable_server_controls();self.panel.clear_server()
        self.panel.log_text.setMinimumHeight(62)
        self.tabs.addTab(self.panel,'Журнал')
        self.metrics_detail={}
        resource=QWidget();form=QFormLayout(resource);form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for key,title in [('request','Запрошено'),('allocation','Выделено'),('limits','Лимиты при старте'),('waiting','Ожидание'),
                          ('submitted','Поступила'),('started','Запущена'),('ended','Завершена'),('last','Последнее событие')]:
            value=label('—');value.setWordWrap(True);form.addRow(title,value);self.metrics_detail[key]=value
        self.tabs.addTab(self.scroll(resource),'Ресурсы')
        self.timeline=QListWidget();self.timeline.setWordWrap(True);self.tabs.addTab(self.timeline,'События')
        self.tabs.currentChanged.connect(self.render_events)
        result=QWidget();out=column(result,(9,10,9,9));self.result_head=label('—','serverHeading')
        self.result_info=label('');self.result_info.setWordWrap(True);self.result_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.result_head.setWordWrap(True);out.addWidget(self.result_head);out.addWidget(self.result_info)
        self.working=self.button('Рабочая папка',lambda:self.open_path('working'));out.addWidget(self.working,0,Qt.AlignmentFlag.AlignLeft)
        self.result_dir=self.button('Папка результата',lambda:self.open_path('result'));out.addWidget(self.result_dir,0,Qt.AlignmentFlag.AlignLeft)
        self.retry=self.button('Повторить перенос',self.retry_selected);out.addWidget(self.retry,0,Qt.AlignmentFlag.AlignLeft)
        self.retry_why=label('','serverSubtle');self.retry_why.setWordWrap(True);out.addWidget(self.retry_why);out.addStretch(1)
        self.tabs.addTab(self.scroll(result),'Результат')
        return frame

    @staticmethod
    def scroll(widget):
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        widget.setProperty('serverSheet',True);scroll.viewport().setProperty('serverSheet',True)
        scroll.setWidget(widget);return scroll

    @staticmethod
    def pair(layout, stretch=0):
        pair=QBoxLayout(QBoxLayout.Direction.LeftToRight);pair.setSpacing(9);layout.addLayout(pair,stretch)
        sections=[]
        for _ in range(2):
            widget=QWidget();pair.addWidget(widget,1,Qt.AlignmentFlag.AlignTop if not stretch else Qt.AlignmentFlag(0))
            sections.append(column(widget,(0,0,0,0),9))
        return pair,sections

    def make_resources(self):
        page=QWidget();page.setProperty('serverPage',True);layout=column(page,(0,0,0,0))
        self.resource_pair,(left,right)=self.pair(layout)
        frame,box=card('Лимиты сервера');left.addWidget(frame)
        form=QFormLayout();box.addLayout(form)
        self.cores=QLineEdit();self.memory=QLineEdit()
        self.cores.setMaximumWidth(210);self.memory.setMaximumWidth(210)
        form.addRow('Максимум ядер CPU',self.cores);form.addRow('Максимум ОЗУ, ГиБ',self.memory)
        actions=row();box.addLayout(actions)
        save=self.button('Применить',self.save_limits);save.setProperty('serverPrimary',True)
        actions.addWidget(save);actions.addWidget(self.button('Отмена',self.reset_limits));actions.addStretch()
        note=label('Лимиты применяются при следующих запусках. Активные задачи сохраняют выделенные ресурсы.','serverSubtle')
        note.setWordWrap(True);box.addWidget(note)
        frame,box=card('Резерв памяти');right.addWidget(frame)
        self.ram_info=label();self.disk_info=label();self.disk_info.setWordWrap(True)
        self.ram_info.setWordWrap(True);box.addWidget(self.ram_info)
        frame,box=card('Рабочее хранилище');right.addWidget(frame);box.addWidget(self.disk_info)
        box.addWidget(self.button('Открыть рабочую папку',lambda:self.open_url(str(self.server.root))),0,Qt.AlignmentFlag.AlignLeft)
        frame,box=card('Политика истории');left.addWidget(frame);actions=row();box.addLayout(actions)
        actions.addWidget(label('Показывать записи за'))
        self.days=QComboBox()
        for n in (7,30,90):self.days.addItem(str(n)+' дней',n)
        actions.addWidget(self.days);actions.addWidget(self.button('Применить',lambda:self.command('settings',scope='history',settings={'history_days':self.days.currentData()})));actions.addStretch()
        note=label('Срок отображения не удаляет результаты, журналы и квитанции.','serverSubtle');note.setWordWrap(True);box.addWidget(note)
        layout.addStretch()
        self.cores.textEdited.connect(self.edit_resources);self.memory.textEdited.connect(self.edit_resources)
        self.days.activated.connect(self.edit_history)
        self.actual_limits={}
        return self.scroll(page)

    def make_diagnostics(self):
        page=QWidget();page.setProperty('serverPage',True);layout=column(page,(0,0,0,0))
        self.diagnostic_pair,(left,right)=self.pair(layout,1)
        frame,box=card('Движки и среда');left.addWidget(frame)
        box.addWidget(label('Сервер на связи · локальный режим','serverSubtle'))
        self.orca_line=label('ORCA: установка не подтверждена');self.orca_line.setWordWrap(True);box.addWidget(self.orca_line)
        self.occ_line=label('OCC: проверка ещё не проводилась');box.addWidget(self.occ_line)
        self.diagnostic_status=label('Проверка ещё не проводилась');box.addWidget(self.diagnostic_status)
        self.env_line=label();self.env_line.setWordWrap(True);box.addWidget(self.env_line)
        self.doctor=self.button('Проверить движки',self.check_environment);self.copy=self.button('Копировать отчёт',lambda:QApplication.clipboard().setText(self.report))
        self.save_report=self.button('Сохранить TXT…',self.export_report)
        self.doctor.setProperty('serverPrimary',True);box.addWidget(self.doctor,0,Qt.AlignmentFlag.AlignLeft);left.addStretch()
        frame,box=card('Журналы сервера');right.addWidget(frame,1)
        self.diagnostic_log=QPlainTextEdit();self.diagnostic_log.setObjectName('serverTaskLog')
        self.diagnostic_log.setReadOnly(True);box.addWidget(self.diagnostic_log,1)
        actions=row();box.addLayout(actions);actions.addWidget(self.copy);actions.addWidget(self.save_report);actions.addStretch()
        self.report='';return self.scroll(page)

    def select_route(self,key):
        if self.route in self.remembered:self.remembered[self.route]=self.selected
        self.route=key
        for k,title,_ in SECTIONS:self.nav[k].setChecked(k==key)
        self.title.setText(next(title for k,title,_ in SECTIONS if k==key))
        self.dashboard.setVisible(key in ('queue','resources'));self.pause.setVisible(key=='queue');self.limits.setVisible(key=='queue');self.to_queue.setVisible(key=='resources');self.csv.setVisible(key=='history')
        self.book.setCurrentIndex(1 if key=='resources' else 2 if key=='diagnostics' else 0)
        if key in self.remembered:
            self.lists.setCurrentIndex(key=='history');self.choose(self.remembered[key])
        else:self.choose(None)
        self.poll()

    def resizeEvent(self,event):
        if hasattr(self,'split'):
            compact=event.size().width()<1000
            self.inspect_frame.setMinimumHeight(390 if compact else 0)
            direction=Qt.Orientation.Vertical if compact else Qt.Orientation.Horizontal
            if self.split.orientation()!=direction:
                self.split.setOrientation(direction)
                self.split.setSizes([135,410] if compact else [535,475])
            for pair in (self.resource_pair,self.diagnostic_pair):
                direction=QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight
                if pair.direction()!=direction:pair.setDirection(direction)
            if self.selected:self.show_job(self.current_job(),getattr(self,'current_retry_reason',''))
        super().resizeEvent(event)

    def settings(self):self.select_route('resources');return self

    def selection(self,view):
        if self.lists.currentWidget() is not view:return
        if not view.history:
            with QSignalBlocker(view.follow):view.follow.setChecked(False)
        self.choose(view.selected());self.poll()

    def choose(self,ident):
        if self.selected==ident:return
        self.generation+=1;self.selected=ident;self.offset=0;self.stream=None;self.tail=''
        self.configured=self.log_finished=False;self.paths={};self.events.clear();self.event_revision+=1
        if ident:self.panel.start('');self.panel.heading.hide()
        else:self.panel.clear_server()
        self.show_job(self.current_job())
        self.render_events()

    def current_job(self):
        return (self.history if self.route=='history' else self.jobs).get(self.selected)

    def resume_follow(self,*args):
        if not self.queue_list.follow.isChecked():return
        active=[j['id'] for j in self.jobs.values() if j['state'] in ACTIVE and self.visible(j)]
        if active and self.selected not in active:self.choose(active[0])
        elif not self.selected:
            first=next((j['id'] for j in self.jobs.values() if self.visible(j)),None)
            if first:self.choose(first)

    def visible(self,job):
        needle=self.queue_list.query.text().strip().casefold();kind=self.queue_list.filter.currentData()
        return needle in ' '.join((job['id'],job['title'],job['project'],job['kind'])).casefold() and (
            not kind or (job['state'] in ACTIVE if kind=='running' else job['state']==kind))

    def refresh_filter(self,view):
        if view.history:self.history_pages=[None];self.history_revision+=1
        else:self.draw_list()
        self.poll()

    def draw_list(self):
        if self.route=='queue':
            rows=[r for r in self.jobs.values() if self.visible(r)]
            if self.selected and self.selected not in {r['id'] for r in rows}:self.choose(None)
            self.resume_follow();self.queue_list.refresh_rows(rows,self.selected)
        elif self.route=='history':
            if self.selected and self.selected not in self.history:self.choose(None)
            self.history_list.refresh_rows(self.history.values(),self.selected)
            self.history_list.prev.setEnabled(len(self.history_pages)>1);self.history_list.next.setEnabled(bool(self.history_next))

    def turn_history(self,forward):
        if forward and self.history_next:self.history_pages.append(self.history_next)
        elif not forward and len(self.history_pages)>1:self.history_pages.pop()
        else:return
        self.history_revision+=1;self.poll()

    def poll(self):
        if self.closing or self._accept_close:return
        if self.server.show_event.is_set():
            self.server.show_event.clear();self.showNormal();self.raise_();self.activateWindow()
        if not self.reader.idle():return
        dispatch=self.server.dispatch
        ident,generation,offset,stream=self.selected,self.generation,self.offset,self.stream
        configure=not self.configured
        page=self.route;rev=self.history_revision
        filters=dict(query=self.history_list.query.text(),filter=self.history_list.filter.currentData(),before=self.history_pages[-1])
        disk=page=='resources' and time.monotonic()-getattr(self,'disk_checked',-100)>8
        diag=page=='diagnostics' and (not hasattr(self,'diag_checked') or time.monotonic()-self.diag_checked>3)
        root=self.server.root;doctor=self.doctor_id
        def work(cancel):
            result={'snapshot':dispatch({'command':'snapshot'}),'route':page,'revision':rev}
            if page=='history':result['history']=dispatch({'command':'history',**filters})
            if ident:
                try:result['inspect']=generation,dispatch({'command':'inspect','id':ident,'offset':offset,'stream':stream,'configure':configure})
                except (ValueError,OSError) as error:result['error']=str(error)
            if disk:
                usage=shutil.disk_usage(root);result['disk']=(usage.free/1024**3,usage.total/1024**3)
            if diag or doctor:
                from startup import saved_status
                def tail(path):
                    if not path.is_file():return ''
                    with path.open('rb') as f:
                        f.seek(max(0,path.stat().st_size-12000));return f.read().decode('utf8','replace')
                import platform, sys
                access='чтение и запись' if os.access(root,os.R_OK|os.W_OK) else 'нет доступа к чтению или записи'
                metadata=f"Python {platform.python_version()} · {platform.system()}\nРабочая папка: {access}"
                result['diagnostic']=(saved_status(),tail(root/'startup.log'),tail(root/'scheduler.log'),metadata)
                result['safe_roots']=[(j['project'],'<проект>') for j in result['snapshot']['jobs']]
            if doctor:result['doctor']=dispatch({'command':'get','id':doctor})
            return result
        self.reader.submit(work)

    def loaded(self,packet):
        if self.closing:return
        snap=packet['snapshot'];self.mode=snap['mode'];status=snap['resources'];self.actual_limits=status
        self.jobs={r['id']:r for r in snap['jobs']}
        if self.route=='history' and packet['route']=='history' and packet['revision']==self.history_revision:
            self.history={r['id']:r for r in packet['history']['jobs']};self.history_next=packet['history']['next']
        self.draw_list()
        self.show_overview(status,snap)
        if self.route=='resources':
            self.ram_info.setText(f"Резерв активных задач: {status['reserved_memory_gb']:.2f} ГиБ\nПроцесс сервера: {status['server_memory_gb']:.2f} ГиБ\nДля новых задач: {status['free_memory_gb']:.2f} ГиБ")
            if not self._resources_edited:self.reset_limits()
            if not self._days_edited:self.reset_history()
            if 'disk' in packet:
                self.disk_checked=time.monotonic();free,total=packet['disk']
                self.disk_info.setText(f"{self.server.root}\nСвободно {free:.1f} из {total:.1f} ГиБ")
        if 'diagnostic' in packet:self.show_diagnostics(*packet['diagnostic'],doctor=packet.get('doctor'),roots=packet.get('safe_roots',[]))
        if 'inspect' in packet:
            generation,info=packet['inspect']
            if generation==self.generation and info['job']['id']==self.selected:self.inspect(info)
        elif not self.selected:self.show_job(None)
        if packet.get('error'):self.note.setText(packet['error'])
        if snap['ready']:self.begin_close()

    def show_overview(self,s,snap):
        self.metrics['cpu'].setText(f"{s['used_cores']} / {s['cores']} · свободно {s['free_cores']}")
        self.metrics['memory'].setText(f"{s['reserved_memory_gb']:.2f} / {s['memory_gb']:.2f} ГиБ")
        self.metrics['jobs'].setText(f"{s['running']} активных · {sum(j['state']=='queued' for j in self.jobs.values())} ждут")
        self.metrics['mode'].setText(MODES[self.mode]);self.pause.setText('Возобновить запуск' if self.mode=='paused' else 'Пауза запуска')
        self.pause.setEnabled(self.mode!='draining')
        blocked=next((j for j in self.jobs.values() if j.get('resource_wait','') and 'одном ядре' in j['resource_wait']),None)
        text=''
        if self.mode=='paused':text='Запуск на паузе. Активные задачи продолжаются.'
        if self.mode=='draining':
            text='Новые заявки не принимаются.'
            if snap.get('preparing'):text+=f" Подготовка заявок: {snap['preparing']}."
            if blocked:text+=' Блокирует выход: '+blocked['title']+' · '+blocked['resource_wait']
        self.blocking=blocked['id'] if blocked and self.mode=='draining' else None
        self.blocked_job.setVisible(bool(self.blocking))
        self.banner.setText(text);self.banner.setVisible(bool(text));self.cancel_drain.setVisible(self.mode=='draining')

    def show_blocker(self):
        if not self.blocking:return
        self.select_route('queue')
        view=self.queue_list
        with QSignalBlocker(view.follow),QSignalBlocker(view.query),QSignalBlocker(view.filter):
            view.follow.setChecked(False);view.query.clear();view.filter.setCurrentIndex(0)
        self.choose(self.blocking);self.draw_list();self.poll()

    def inspect(self,info):
        job=info['job']
        queued=self.current_job()
        if queued and job['state']=='queued':job={**job,'resource_wait':queued.get('resource_wait')}
        reply=info['log'];self.paths=info['paths'];job={**job,'present_results':info['present_results'],'staged_results':info['staged_results']};self.show_job(job,info['retry_reason'])
        if reply['reset']:
            self.panel.start('');self.tail='';self.events.clear();self.event_revision+=1;self.log_finished=False
            self.configured=False
        if 'input' in info:
            self.panel.configure_request(job['kind'],info['input']);self.configured=True
        elif reply['reset'] and hasattr(self,'request_data'):
            self.panel.configure_request(job['kind'],self.request_data)
        if 'input' in info:self.request_data=info['input']
        self.offset=reply['offset'];self.stream=reply['stream'];self.panel.full_path=self.paths.get('log')
        if job.get('started') and not self.log_finished:
            self.panel.started=time.monotonic()-max(0,time.time()-job['started'])
        lines=(self.tail+reply['text']).split('\n');self.tail=lines.pop()
        if len(self.tail)>262144:
            lines.append(self.tail[:262144]);self.tail=self.tail[262144:]
        ended=job['state'] in TERMINAL or job['state']=='publishing'
        if ended and not reply.get('more') and self.tail:lines.append(self.tail);self.tail=''
        self.panel.state.status='stopping' if job.get('cancel') and not ended else self.panel.state.status
        for line in lines:self.consume_event(line)
        self.panel.append(lines)
        if ended and not self.log_finished and not reply.get('more'):
            outcome=job.get('compute_state',job['state'])
            code=job.get('returncode') or int(outcome!='completed')
            self.panel.finish(code,outcome=='cancelled');self.log_finished=True
            if job.get('started') and job.get('computed_at',job.get('ended')):
                self.panel.ended=self.panel.started+max(0,(job.get('computed_at') or job['ended'])-job['started'])
        if not job.get('started'):self.panel.started=None;self.panel.elapsed.clear()
        self.panel.update_elapsed()
        count_known=bool(job.get('started') and self.panel.state.total is not None)
        self.panel.progress.setTextVisible(count_known)
        self.panel.progress.setVisible(bool(job.get('started') and (not ended or count_known)))
        self.panel.counter.setVisible(count_known)
        self.panel.estimate.setVisible(bool(job.get('started') and not ended and self.panel.estimate.text()))
        self.panel.elapsed.setVisible(bool(job.get('started')))
        for widget in (self.panel.detail,self.panel.summary,self.panel.native_status):
            widget.setVisible(bool(widget.text()))
        if job['state'] in ('queued','starting') or job['state']=='publishing' or (job.get('cancel') and not ended):
            self.panel.phase.setText(state(job))
        self.panel.save.setEnabled(bool(self.panel.full_path))
        self.panel.stop.hide()
        if reply.get('more'):QTimer.singleShot(0,self,self.poll)
        self.render_events()

    def consume_event(self,line):
        from fglab_core.task_messages import event_payload,TaskState
        self.panel.consume(line)
        payload=event_payload(line)
        if payload is None:return
        try:e=json.loads(payload)
        except ValueError:return
        if not isinstance(e,dict) or e.get('kind') not in ('phase','finish','plan','detail'):return
        message=e.get('message') or TaskState.PHASES.get(e.get('phase'),e.get('phase',''))
        if not message:return
        at=e.get('timestamp');self.events.append((at if isinstance(at,(int,float)) and 0<at<1e12 else None,str(message)))
        self.event_revision+=1

    def render_events(self,*unused):
        if self.tabs.currentIndex()!=2:return
        job=self.current_job() or {};marker=(self.event_revision,job.get('state'),job.get('started'),job.get('ended'))
        if marker==getattr(self,'shown_events',None):return
        self.shown_events=marker;self.timeline.clear()
        rows=[(job.get(k),title) for k,title in [('submitted','Заявка принята'),('started','Процесс запущен'),('ended',state(job) if job else '')] if job.get(k)]
        rows+=list(self.events);rows.sort(key=lambda r:r[0] or 0)
        self.timeline.addItems([stamp(t)+'  '+message for t,message in rows])

    def show_job(self,job,reason=''):
        title=job['title'] if job else 'Задача'
        self.empty_inspector.setVisible(not job);self.empty_space.setVisible(not job)
        for widget in (self.job_line,self.tabs,self.open,self.stop_job):widget.setVisible(bool(job))
        self.job_title.setText(self.job_title.fontMetrics().elidedText(title,Qt.TextElideMode.ElideRight,max(170,self.job_title.width()-3)))
        self.job_title.setToolTip(title if job else '')
        self.job_line.setText((state(job)+'  ·  '+job['kind']+'  ·  '+job['id']) if job else '')
        self.current_retry_reason=reason
        self.tabs.setEnabled(bool(job));self.open.setEnabled(bool(self.paths.get('project') and job))
        queued=bool(job and job['state']=='queued')
        self.priority.setVisible(queued);self.priority.setText('Снять приоритет' if job and job.get('priority') else 'Поднять приоритет')
        stoppable=bool(job and job['state'] in ACTIVE|{'queued'} and not job.get('cancel'))
        self.stop_job.setEnabled(stoppable);self.stop_job.setText('Снять с очереди' if queued else 'Остановить')
        self.working.setEnabled(bool(job and self.paths.get('working')));self.result_dir.setEnabled(bool(job and self.paths.get('result')))
        self.retry.setVisible(bool(job and job['state']=='publish_failed'));self.retry.setEnabled(bool(job and not reason and self.paths.get('working')))
        self.retry_why.setText(reason if job and job['state']=='publish_failed' else '')
        job=job or {};self.result_head.setText(DELIVERY.get(job.get('delivery'),state(job) if job else '—'))
        self.result_info.setText('\n'.join(x for x in (
            'Расчёт: '+NAMES.get(job['compute_state'],job['compute_state']) if job.get('compute_state') else '',
            'Код: '+str(job['returncode']) if job.get('returncode') is not None else '',
            'Восстановленный проект' if job.get('recovered_project') else '',
            'Папок в проекте: '+str(job.get('present_results',0)) if job else '',
            'Папок в рабочей копии: '+str(job['staged_results']) if job.get('staged_results') and job.get('delivery')!='delivered' else '',
            job.get('delivery_error') or job.get('compute_error') or job.get('error') or '',
            self.paths.get('result') or self.paths.get('working') or ('Файлы недоступны.' if job else '')) if x))
        limit=job.get('server_limits_at_start')
        values=(resources(job.get('requested_resources')),resources(job.get('allocation')),
                f"{limit['cores']} CPU · {limit['memory_gb']} ГиБ" if limit else '—',job.get('resource_wait') or '—',
                *[stamp(job.get(f)) for f in ('submitted','started','ended')],self.events[-1][1] if self.events else '—')
        for widget,text in zip(self.metrics_detail.values(),values):
            if widget.text()!=text:widget.setText(text)

    def open_path(self,key):
        path=self.paths.get(key)
        if path:self.open_url(path)

    def open_url(self,path):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):self.note.setText('Не удалось открыть папку.')

    def toggle_pause(self):self.command('pause',on=self.mode!='paused')
    def toggle_priority(self):
        job=self.current_job()
        if job:self.command('priority',id=job['id'],on=not job.get('priority'))
    def cancel(self):
        if self.selected:self.command('cancel',id=self.selected)
    def retry_selected(self):
        if self.selected:self.command('retry-publish',id=self.selected)
    def edit_resources(self,*args):self._resources_edited=True
    def edit_history(self,*args):self._days_edited=True

    def reset_limits(self):
        s=self.actual_limits
        if 'cores' in s:
            self.cores.setText(str(s['cores']));self.memory.setText(str(s['memory_gb']))
        self._resources_edited=False
    def reset_history(self):
        self.days.setCurrentIndex(self.days.findData(self.actual_limits.get('history_days',30)));self._days_edited=False

    def save_limits(self):self.command('settings',scope='limits',settings={'cores':self.cores.text(),'memory_gb':self.memory.text()})

    def command(self,name,*,scope=None,**payload):
        if not self.commands.idle():return
        self.submit_command(scope or name,lambda:self.server.dispatch({'command':name,**payload}))

    def submit_command(self,name,call):
        if not self.commands.idle():return
        self.note.clear();self.commands.submit(lambda cancel:(name,call()))

    def command_done(self,packet):
        name,value=packet
        if name=='close-idle':
            if value:self.begin_close()
            else:self.offer_close()
        if name=='limits':self.actual_limits.update(value);self.reset_limits()
        if name=='history':self.actual_limits.update(value);self.reset_history();self.history_revision+=1;self.history_pages=[None]
        if name=='doctor':self.doctor_id=value['id'];self.doctor_notice='';self.doctor.setEnabled(False)
        if name=='export':self.note.setText('Сохранено: '+str(value))
        self.poll()

    def error(self,error):
        if not self.closing:
            self.note.setText(str(error))
            if not self.doctor_id:self.doctor.setEnabled(True)

    def export_history(self):
        path,_=QFileDialog.getSaveFileName(self,'История задач','FGLab-history.csv','CSV (*.csv)')
        if not path:return
        query,kind=self.history_list.query.text(),self.history_list.filter.currentData();dispatch=self.server.dispatch
        def save():
            from fglab_core.server_monitor import export_history
            days=dispatch({'command':'settings'})['history_days']
            export_history(path,lambda before:dispatch({'command':'history','days':days,'query':query,'filter':kind,'before':before,'limit':250}))
            return path
        self.submit_command('export',save)

    def orca_ready(self,value):
        self.orca_line.setText('ORCA '+value.version+' · драйвер распознан' if hasattr(value,'version') else 'ORCA: '+str(value))

    def check_environment(self):
        if self.doctor_id or not self.commands.idle():return
        self.doctor.setEnabled(False)
        def submit():
            from fglab_core.project_store import ProjectStore
            root=self.server.root/'diagnostics';store=ProjectStore(root,False)
            doc={'format':'FGLab-project','schema_version':2,'project_id':store.identity}
            store.write(doc)
            return self.server.dispatch({'command':'submit','job':dict(kind='doctor',data={},project=str(root),document=doc,title='Диагностика движков')})
        self.submit_command('doctor',submit)

    def show_diagnostics(self,status,startup,scheduler,metadata,doctor=None,roots=()):
        self.diag_checked=time.monotonic()
        if doctor and doctor['state'] in TERMINAL:
            if not status.get('job_id')==doctor['id']:self.doctor_notice=doctor.get('error') or state(doctor)
            self.doctor_id=None;self.doctor.setEnabled(True)
        text='Проверка выполняется…' if self.doctor_id else self.doctor_notice or (
            ('Проверка пройдена' if status['ok'] else 'Проверка завершилась с ошибкой')+' · '+status['time']
            if status.get('time') else 'Проверка ещё не проводилась')
        self.diagnostic_status.setText(text);self.env_line.setText(metadata)
        occ=re.search(r'^occ: 0x([0-9a-f]{8})\b',status.get('message') or '',re.I|re.M)
        self.occ_line.setText('OCC: '+('проверка пройдена' if int(occ[1],16)==0 else 'ошибка проверки') if occ else 'OCC: результат проверки недоступен')
        log='\n\n'.join(v for v in (status.get('message'),('Запуск сервера\n'+startup) if startup else '',('Планировщик\n'+scheduler) if scheduler else '') if v)
        if self.diagnostic_log.toPlainText()!=log and not self.diagnostic_log.textCursor().hasSelection():self.diagnostic_log.setPlainText(log)
        from .settings_report import sanitize
        roots=[*roots,(self.server.root,'<папка проектов>'),(Path.home(),'<домашняя папка>')]
        self.report=sanitize('\n'.join(('FGLab-Server '+VERSION,text,self.orca_line.text(),self.occ_line.text(),metadata,log)),roots)

    def export_report(self):
        path,_=QFileDialog.getSaveFileName(self,'Диагностика сервера','FGLab-Server.txt','Текст (*.txt)')
        if path:
            report=self.report
            def save():Path(path).write_text(report,encoding='utf8');return path
            self.submit_command('export',save)

    def offer_close(self):
        if self.mode=='draining':self.showMinimized();return
        box=MessageBox(self);box.setWindowTitle('FGLab-Server');box.setText(
            'На сервере есть заявки или результаты в переносе.'+(' Запуск возобновится при завершении после очереди.' if self.mode=='paused' else ''))
        drain=box.addButton('Завершить после очереди',QMessageBox.ButtonRole.AcceptRole)
        minimize=box.addButton('Свернуть',QMessageBox.ButtonRole.ActionRole);box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton()==drain:self.command('drain',on=True)
        elif box.clickedButton()==minimize:self.showMinimized()

    def begin_close(self):
        if self.closing:return
        self.closing=True;self.timer.stop()
        for worker in (self.reader,self.commands,self.orca):worker.cancel()
        self.restart_timer.start();self.finish_close()

    def finish_close(self):
        if not all(w.idle() for w in (self.reader,self.commands,self.orca)):return
        self.restart_timer.stop();self._accept_close=True;self.close()

    def closeEvent(self,event):
        if self._accept_close:event.accept();self.closed.emit();return
        event.ignore();self.command('close-idle')


def run(app_root,headless=False):
    from fglab_core.server_queue import LocalServer,request
    try:server=LocalServer(app_root)
    except RuntimeError:request('show');return 0
    try:
        if headless:
            while not (server.ready_to_exit.wait(.5) or server.stop.is_set()):pass
            return 0
        app=QApplication.instance() or QApplication([])
        window=ServerWindow(server);window.closed.connect(app.quit);window.show();app.processEvents()
        from startup_progress import publish
        publish(100,'Сервер FGLab готов');print('FGLAB_GUI_READY',flush=True);return app.exec()
    finally:server.close()
