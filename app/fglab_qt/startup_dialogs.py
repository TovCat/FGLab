"""Minimal native Qt project choice; real ProjectSession and original file formats."""
from .file_dialogs import get_open_file_name
from pathlib import Path
from PySide6.QtWidgets import QDialog, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QLineEdit, QStackedWidget, QFileDialog, QAbstractItemView, QStyledItemDelegate,QStyle,QStyleOptionViewItem
from fglab_qt.message_boxes import MessageBox as QMessageBox
from PySide6.QtCore import Qt,QTimer,QPropertyAnimation,QEasingCurve,QRect,QEvent
from PySide6.QtGui import QShortcut,QKeySequence,QFont,QFontMetrics
from .workers import LatestWorker
from .atom_table import ClearableTable
from .table import SnapshotTable
from .interaction import reduced_motion

class NameField(QLineEdit):
    def keyPressEvent(self,event):
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):self.returnPressed.emit();event.accept();return
        super().keyPressEvent(event)

class RecentProjectTable(ClearableTable):
    hovered_row=-1
    def mouseMoveEvent(self,event):
        self.hover(self.indexAt(event.position().toPoint()).row())
        super().mouseMoveEvent(event)
    def viewportEvent(self,event):
        if event.type() in (QEvent.Type.Leave,QEvent.Type.Hide):self.hover(-1)
        return super().viewportEvent(event)
    def hover(self,row):
        if row!=self.hovered_row:
            self.hovered_row=row
            self.viewport().update()


class RecentProjectDelegate(QStyledItemDelegate):
    def paint(self,painter,option,index):
        options=QStyleOptionViewItem(option)
        if index.row()==self.parent().hovered_row:options.state|=QStyle.StateFlag.State_MouseOver
        options.state&=~QStyle.StateFlag.State_HasFocus
        super().paint(painter,options,index)


class ProjectChoice(QDialog):
    def __init__(self,main,initial=False):
        # On Windows a dialog owned by the hidden main HWND has no independent
        # taskbar entry. On startup this is the application's first real window.
        if initial:
            super().__init__(None,Qt.WindowType.Window|Qt.WindowType.WindowTitleHint|
                Qt.WindowType.WindowSystemMenuHint|Qt.WindowType.WindowMinimizeButtonHint|
                Qt.WindowType.WindowCloseButtonHint)
            self.setWindowIcon(main.windowIcon())
        else:
            super().__init__(main)
            self.setWindowModality(Qt.WindowModality.WindowModal)
        self.owner=main;self.app=main.transport.app;self.initial=initial;self.preferences=main.preferences;self.main_ready=False;self.pending=False;self._finished=False;self.startup_records=[];self.startup_paths={};self._open_action=None
        self.setWindowTitle('FGLab · Выбор проекта');self.setFixedWidth(690);self.resize(690,298)
        self.worker=LatestWorker(self);self.worker.ready.connect(self.projects_ready);self.worker.failed.connect(lambda error:self.projects_ready([]))
        self.animation=QPropertyAnimation(self,b'geometry',self);self.animation.setDuration(220);self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(0)
        bar=QWidget();bar.setObjectName('chooserTabs');bar.setFixedHeight(49);tabs=QHBoxLayout(bar);tabs.setContentsMargins(20,11,20,0);tabs.setSpacing(4);self.tabs=[]
        for index,title in enumerate(('Новый проект','Недавние проекты')):
            b=QPushButton(title);b.setCheckable(True);b.setChecked(index==0);b.setFixedHeight(38);b.clicked.connect(lambda checked=False,i=index:self.select_tab(i));tabs.addWidget(b);self.tabs.append(b)
        tabs.addStretch();root.addWidget(bar);self.startup_book=QStackedWidget();root.addWidget(self.startup_book,1)
        self.startup_new=QWidget();column=QVBoxLayout(self.startup_new);column.setContentsMargins(24,23,24,23);column.setSpacing(0);label=QLabel('Название проекта');label.setFixedHeight(15);column.addWidget(label);column.addSpacing(9)
        self.new_name=NameField('Новый проект');self.new_name_entry=self.new_name;self.new_name.setFixedHeight(40);self.new_name.returnPressed.connect(self.start_new);column.addWidget(self.new_name);column.addSpacing(19)
        actions=QHBoxLayout();actions.setSpacing(8);self.buttons={}
        for title,call in [('Без проекта',self.start_without_project),('Сохранить',self.start_new),('Сохранить в другой папке',self.choose_new_directory)]:
            b=QPushButton(title);b.setFixedHeight(36);b.clicked.connect(lambda checked=False,f=call:f());actions.addWidget(b);self.buttons[title]=b
        self.buttons['Без проекта'].setProperty('chooserPrimary',True);actions.addStretch();column.addLayout(actions);column.addStretch();self.startup_book.addWidget(self.startup_new)
        self.startup_open=QWidget();column=QVBoxLayout(self.startup_open);column.setContentsMargins(24,23,24,23);column.setSpacing(14)
        self.startup_projects=RecentProjectTable();self.startup_projects.setItemDelegate(RecentProjectDelegate(self.startup_projects));self.model=SnapshotTable(('Проект','Папка'),parent=self.startup_projects);self.startup_projects.setModel(self.model);self.startup_projects.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.startup_projects.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.startup_projects.verticalHeader().hide();self.startup_projects.verticalHeader().setDefaultSectionSize(43);self.startup_projects.horizontalHeader().setStretchLastSection(True);self.startup_projects.setColumnWidth(0,330);self.startup_projects.setTextElideMode(Qt.TextElideMode.ElideRight);column.addWidget(self.startup_projects,1)
        self.startup_projects.setObjectName('recentProjects');self.startup_projects.setMouseTracking(True)
        self.startup_projects.selectionModel().selectionChanged.connect(self.selection_changed);self.startup_projects.doubleClicked.connect(lambda index:self.open_selected_project());self.open_shortcut=QShortcut(QKeySequence('Return'),self.startup_projects);self.open_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);self.open_shortcut.activated.connect(self.open_selected_project)
        actions=QHBoxLayout();actions.setSpacing(8);self.startup_open_button=QPushButton('Открыть');self.startup_open_button.setEnabled(False);self.startup_open_button.clicked.connect(self.open_selected_project);actions.addWidget(self.startup_open_button);other=QPushButton('Открыть из другой папки');other.clicked.connect(self.load_project);actions.addWidget(other);actions.addStretch()
        for b in (self.startup_open_button,other):b.setFixedHeight(36)
        column.addLayout(actions);self.startup_book.addWidget(self.startup_open)
        if self.initial:
            from .startup_splash import ProgressStrip
            self.open_status=QLabel('Открытие проекта…');self.open_status.hide()
            self.open_status.setContentsMargins(24,0,24,12);root.addWidget(self.open_status)
            self.loading=QWidget();layout=QVBoxLayout(self.loading);layout.setContentsMargins(24,23,24,23)
            self.loading_label=QLabel();self.loading_label.setWordWrap(True);layout.addStretch();layout.addWidget(self.loading_label)
            self.loading_strip=ProgressStrip(self.loading);self.loading_strip.setAccessibleName('Подготовка рабочего окна');layout.addWidget(self.loading_strip)
            self.loading_actions=QWidget();buttons=QHBoxLayout(self.loading_actions);buttons.setContentsMargins(0,0,0,0)
            retry=QPushButton('Повторить');retry.clicked.connect(lambda:self.owner.startup.retry());buttons.addWidget(retry)
            back=QPushButton('Выбор проекта');back.clicked.connect(self.back_to_projects);buttons.addWidget(back)
            close=QPushButton('Закрыть');close.clicked.connect(self.exit);buttons.addWidget(close);buttons.addStretch()
            layout.addWidget(self.loading_actions);layout.addStretch();self.loading_actions.hide();self.startup_book.addWidget(self.loading)
        from fglab_core.gui_themes import palette
        p=palette(self.preferences)
        from fglab_core.gui_themes import mix,readable
        hover=mix(p['panel'],p['accent'],.22);chosen=mix(p['panel'],p['accent'],.52)
        self.setStyleSheet(f'''QDialog {{background:{p['panel']};color:{p['ink']};}}
          QTableView#recentProjects::item {{border-bottom:1px solid {p['outline']};padding:0 10px;}}
          QTableView#recentProjects::item:hover:!selected {{background:{hover};color:{readable(p['ink'],hover)};}}
          QTableView#recentProjects::item:selected {{background:{chosen};color:{readable(p['ink'],chosen)};border-bottom-color:{p['accent']};}}
          QWidget#chooserTabs {{border-bottom:1px solid {p['outline']};}}
          QWidget#chooserTabs QPushButton {{background:transparent;color:{p['muted']};border:0;border-bottom:2px solid transparent;border-radius:0;padding:0 14px 11px;font-size:12px;}}
          QWidget#chooserTabs QPushButton:checked {{color:{p['ink']};border-bottom-color:{p['accent']};font-weight:650;}}
          QLabel {{color:{p['muted']};font-size:12px;}}
          QLineEdit {{background:{p['raised']};color:{p['ink']};border:1px solid {p['outline']};border-radius:7px;padding:0 13px;}}
          QPushButton {{font-size:13px;padding:0 13px;}}
          QPushButton[chooserPrimary="true"] {{background:{p['action']};color:{p['actionInk']};border-color:{p['actionBorder']};font-weight:670;}}
          QPushButton[chooserPrimary="true"]:hover {{background:{p['actionHover']};}}
        ''')
        for button in self.tabs:
            button.ensurePolished();font=QFont(button.font());font.setWeight(QFont.Weight.DemiBold);button.setMinimumWidth(QFontMetrics(font).horizontalAdvance(button.text())+30)
        if not self.initial:
            main.project_session.completed.connect(self.completed);main.project_session.failed.connect(self.failed)
        self.refresh_startup_projects()
    def present(self):
        if not self.isVisible():self.center()
        if self.isMinimized():self.showNormal()
        else:self.show()
        self.raise_();self.activateWindow()
    def center(self):
        area=self.screen().availableGeometry();self.move(area.center()-self.rect().center())
    def select_tab(self,index):
        for i,b in enumerate(self.tabs):b.setChecked(i==index)
        self.startup_book.setCurrentIndex(index);self.animation.stop();height=407 if index else 298;end=QRect(self.x(),self.y()+(self.height()-height)//2,690,height)
        if reduced_motion(self):self.setGeometry(end)
        else:self.animation.setStartValue(self.geometry());self.animation.setEndValue(end);self.animation.start()
        if index:self.refresh_startup_projects()
    @property
    def busy(self):return self.pending or self.owner._project_switching
    def project_directory(self):return str(Path(self.preferences['projects_directory']).expanduser())
    def refresh_startup_projects(self):
        directory=self.project_directory()
        def read(cancel):
            from fglab_core.project_browser import projects
            return projects(directory)
        self.worker.submit(read)
    def projects_ready(self,rows):
        if self._finished:return
        selection=self.startup_projects.selectionModel().selectedRows();old=self.startup_paths.get(str(selection[0].row())) if selection else None
        self.startup_records=rows;self.startup_paths={str(i):r['path'] for i,r in enumerate(rows)}
        self.model.bind_snapshot(list(self.startup_paths),[(r['name'],str(r['path'].parent)) for r in rows])
        chosen=next((i for i,r in enumerate(rows) if r['path']==old),None)
        if chosen is not None:self.startup_projects.selectRow(chosen)
        self.selection_changed()
    def selection_changed(self,*args):self.startup_open_button.setEnabled(bool(self.startup_projects.selectionModel().selectedRows()) and not self.busy)
    def start_without_project(self):self.start_new(temporary=True)
    def start_new(self,temporary=False,directory=None):
        if self.busy:return
        name='' if temporary else self.new_name.text().strip()
        if not temporary and not name:QMessageBox.warning(self,'Новый проект','Введите название проекта.');return
        self.begin_open(lambda:self.owner.create_project(temporary,name,directory or self.project_directory()))
    def choose_new_directory(self):
        if not self.new_name.text().strip():QMessageBox.warning(self,'Новый проект','Введите название проекта.');return
        folder=QFileDialog.getExistingDirectory(self,'Папка для нового проекта',self.project_directory())
        if folder:self.start_new(directory=folder)
    def open_selected_project(self):
        rows=self.startup_projects.selectionModel().selectedRows()
        if rows:self.load_project_path(self.startup_paths[str(rows[0].row())])
    def load_project(self):
        file=get_open_file_name(self,'Открыть проект',self.project_directory(),'FGLab (project.fglab.json)')[0]
        if file:self.load_project_path(file)
    def load_project_path(self,path):
        if self.busy:return
        self.begin_open(lambda:self.owner.open_project(str(path)))
    def begin_open(self,action):
        self._open_action=action
        self.pending=True
        if self.initial:
            self.animation.stop();self.owner.startup.begin()
        else:self.setEnabled(False)
        try:action()
        except Exception as error:
            if self.initial:self.owner.startup.fail(error)
            else:self.failed('open',error)
            return
        if not self.owner._project_switching:
            if self.initial:self.back_to_projects()
            else:self.pending=False;self.setEnabled(True)
    def retry_open(self):
        if self._open_action:self.begin_open(self._open_action)
    def back_to_projects(self):
        self.owner.startup.cancel()
        self.pending=False
        for tab in self.tabs:tab.setEnabled(True)
        self.open_status.hide()
        self.startup_new.setEnabled(True);self.startup_open.setEnabled(True)
        self.select_tab(1 if self.tabs[1].isChecked() else 0)
    def show_progress(self,event):
        if self.owner.startup.preloaded:
            if self.startup_book.currentWidget() is self.loading:
                self.startup_book.setCurrentIndex(1 if self.tabs[1].isChecked() else 0)
            for tab in self.tabs:tab.setEnabled(False)
            self.startup_new.setEnabled(False);self.startup_open.setEnabled(False)
            self.open_status.show()
            return
        self.startup_book.setCurrentWidget(self.loading)
        for tab in self.tabs:tab.setEnabled(False)
        self.loading_actions.hide()
        self.loading_label.setText(event['label'])
        value=event['percent']
        self.loading_strip.setAccessibleDescription(f"{value}% · {event['label']}")
        units=len(self.owner.startup.progress.tasks)-len(self.owner.startup.progress.skipped)
        self.loading_strip.set_value(value, busy=event['status']=='running',
            segment=(100+units-1)//units)
    def startup_error(self,error,path):
        self.open_status.hide()
        self.startup_book.setCurrentWidget(self.loading)
        task=self.owner.startup.task
        label=self.owner.startup.progress.tasks[task]
        self.loading_label.setText(label+' — '+error)
        self.loading_label.setToolTip('Журнал запуска: '+str(path))
        self.loading_strip.set_value(self.loading_strip.percent)
        self.loading_actions.show()
    def completed(self,kind,value):
        if self.pending and kind in ('new','open'):self.pending=False;self.enter_main()
    def failed(self,kind,error):
        if self.pending and kind in ('new','open'):self.pending=False;self.setEnabled(True);QMessageBox.warning(self,'Проект',str(error))
    def enter_main(self):
        if not self.owner.isVisible():self.owner.show()
        self.finish();self.owner.raise_();self.owner.activateWindow()
    def reject(self):self.exit()
    def exit(self):
        if self.pending and not self.initial:return
        self.finish()
        if self.initial:self.owner.close()
    def finish(self):
        if self._finished:return
        self._finished=True;self.animation.stop();self.hide();self.worker.close()
        if self.initial:self.loading_strip.timer.stop()
        else:self.owner.project_session.completed.disconnect(self.completed);self.owner.project_session.failed.disconnect(self.failed)
        self.cleanup=QTimer(self);self.cleanup.setInterval(20);self.cleanup.timeout.connect(self.dispose);self.cleanup.start()
    def dispose(self):
        if self.worker.idle():self.cleanup.stop();self.deleteLater()
    def closeEvent(self,event):
        if self.pending and not self.initial:event.ignore();return
        if not self._finished:self.exit()
        event.accept()


def show(main,initial=False,before_show=None):
    from shiboken6 import isValid
    old=getattr(main,'project_choice',None)
    if old is not None and isValid(old) and not old._finished:old.present();return old
    main.project_choice=ProjectChoice(main,initial)
    if before_show:before_show(main.project_choice)
    main.project_choice.present();return main.project_choice

def show_about(main):
    from .about_dialog import AboutDialog
    from shiboken6 import isValid
    old=getattr(main,'about_window',None)
    if old is not None and isValid(old):old.show();old.raise_();return old
    win=AboutDialog(main);main.about_window=win;win.show();return win
