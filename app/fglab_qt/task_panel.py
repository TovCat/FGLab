"""Native Qt live task status, timing and full/simplified ORCA logs."""
from pathlib import Path
from collections import deque
import json,time,shutil
from PySide6.QtCore import Qt,QEvent,QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QProgressBar,QPushButton,QComboBox,QPlainTextEdit,QFileDialog,QApplication,QCheckBox,QLineEdit
from fglab_core.worker_events import SimpleLog
from fglab_core.task_timing import TaskTiming,duration
from fglab_core.task_messages import TaskState,PREFIX,event_payload
class TaskPanel(QWidget):
    def __init__(self,parent,app):
        super().__init__(parent);self.app=app;self.state=TaskState();self.started=self.ended=None;self.full_lines=deque(maxlen=4000);self.simple_lines=deque(maxlen=1500);self.interpreter=SimpleLog();self.full_path=None;self.timing=TaskTiming();self._dirty_simple=False;self._state_dirty=False;self._rendered_mode=None;col=QVBoxLayout(self);col.setContentsMargins(12,12,12,12);self.heading=QLabel('Нет текущей задачи');self.heading.setStyleSheet('font-size:18px;font-weight:650');col.addWidget(self.heading);self.summary=QLabel();col.addWidget(self.summary);self.phase=QLabel('Готово к работе');col.addWidget(self.phase);line=QHBoxLayout();col.addLayout(line);self.progress=QProgressBar();line.addWidget(self.progress,1);self.counter=QLabel();line.addWidget(self.counter);self.detail=QLabel();self.detail.setWordWrap(True);self.detail.setMinimumHeight(self.detail.fontMetrics().height()*2+6);col.addWidget(self.detail);line=QHBoxLayout();self.tools=line;col.addLayout(line);self.save=QPushButton('Сохранить лог');self.save.clicked.connect(self.save_log);line.addWidget(self.save);button=QPushButton('Копировать');button.clicked.connect(self.copy_log);line.addWidget(button);self.log_mode=QComboBox();self.log_mode.addItems(['Упрощённый лог','Полный лог']);self.log_mode.currentTextChanged.connect(self.render_log);self.log_mode.setToolTip('Сокращённый: этапы, критерии, результаты и ошибки ORCA. Полный: последние 4000 строк. Сохранение выгружает полный файл сервера.');line.addWidget(self.log_mode);self.elapsed=QLabel();line.addWidget(self.elapsed);line.addStretch();self.stop=QPushButton('Стоп');self.stop.clicked.connect(app.cancel);self.stop.setEnabled(False);line.addWidget(self.stop);self.estimate=QLabel();self.estimate.setWordWrap(True);col.addWidget(self.estimate);self.native_status=QLabel();self.native_status.setWordWrap(True);col.addWidget(self.native_status);self.log_text=QPlainTextEdit();self.log_text.setReadOnly(True);self.log_text.setMaximumBlockCount(4000);self.log_text.setStyleSheet('font-family:Consolas,monospace;font-size:12px;');self.log_text.installEventFilter(self);col.addWidget(self.log_text,1);self.log_text.selectionChanged.connect(self.selection_changed)
    def enable_server_controls(self):
        self.server_search=QLineEdit();self.server_search.setPlaceholderText('Поиск по журналу…');self.server_search.setClearButtonEnabled(True)
        self.server_follow=QCheckBox('Автопрокрутка');self.server_follow.setChecked(True)
        self.server_search.textChanged.connect(lambda *a:self.render_log(force=True))
        self.server_follow.toggled.connect(lambda *a:self.render_log())
        self.heading.hide();self.stop.hide();self.log_text.setObjectName('serverTaskLog')
        top=self.tools
        top.removeWidget(self.elapsed);top.removeWidget(self.stop);self.elapsed.setWordWrap(True)
        self.layout().insertWidget(2,self.elapsed)
        row=QHBoxLayout();row.addWidget(self.server_search,1);row.addWidget(self.server_follow)
        self.layout().insertLayout(self.layout().count()-1,row)
        self.layout().setContentsMargins(7,7,7,7);self.layout().setSpacing(5)
        self.detail.setMinimumHeight(0)
    def clear_server(self):
        self.start('');self.phase.setText('—');self.elapsed.clear();self.detail.clear()
        self.estimate.clear();self.native_status.clear();self.progress.setRange(0,1);self.progress.setValue(0);self.counter.clear()
        self.progress.hide();self.counter.hide()
    def eventFilter(self,obj,event):
        if obj is self.log_text and event.type()==QEvent.Type.KeyPress and event.modifiers()&Qt.KeyboardModifier.ControlModifier:
            if event.key() in (Qt.Key.Key_C,0x421) or event.text().lower() in ('c','с','\x03'):self.copy_log();return True
            if event.key() in (Qt.Key.Key_A,0x424) or event.text().lower() in ('a','ф','\x01'):self.log_text.selectAll();return True
        return False
    def copy_log(self):
        cursor=self.log_text.textCursor();QApplication.clipboard().setText(cursor.selectedText().replace('\u2029','\n') if cursor.hasSelection() else self.log_text.toPlainText())
    def selection_changed(self):
        if not self.log_text.textCursor().hasSelection() and self._dirty_simple:QTimer.singleShot(0,self,self.render_log)
    def configure_request(self,action,data):self.timing=TaskTiming(action,data);self.update_elapsed()
    def start(self,title):
        self.state.reset(title);self.started=time.monotonic();self.ended=None;self.full_lines.clear();self.simple_lines.clear();self.interpreter=SimpleLog();self.timing=TaskTiming();self.full_path=None;self._dirty_simple=True;self.stop.setEnabled(True);self.save.setEnabled(False);self.log_text.clear();self.refresh()
    def refresh(self):
        state=self.state;self.heading.setText(state.title);self.summary.setText(state.summary);names={'running':'Выполняется','cancelled':'Отменено','failed':'Ошибка','completed':'Завершено','preliminary':'Готово · предварительный результат','stopping':'Останавливается'};self.phase.setText(names.get(state.status,state.status)+' · '+TaskState.PHASES.get(state.phase,state.phase));self.counter.setText(state.counter);self.detail.setText(state.message)
        if state.total is None and state.status=='running':self.progress.setRange(0,0)
        else:self.progress.setRange(0,max(state.total or 1,1));self.progress.setValue(state.completed)
        self.update_elapsed()
    def update_elapsed(self):
        if self.started is not None:self.elapsed.setText('Прошло '+duration(int((self.ended or time.monotonic())-self.started)));self.estimate.setText(self.timing.text());self.native_status.setText(self.timing.native_message if self.ended is None else '')
    def consume(self,line):
        self.timing.accept(line);message=self.interpreter.parse(line)
        if message:self.simple_lines.append(message);self._dirty_simple=True
        if self.state.accept(line):self._state_dirty=True
        return line
    @staticmethod
    def full_display(line):
        payload=event_payload(line)
        if payload is None:
            from fglab_core.log_presentation import display
            return display(line)
        try:
            data=json.loads(payload)
            if not isinstance(data,dict) or data.get('schema')!=1:return line
            stamp=data.get('timestamp');prefix=time.strftime('%H:%M:%S',time.localtime(stamp)) if isinstance(stamp,(int,float)) and 0<stamp<1e12 else '';message=data.get('message')
            return '['+prefix+'] '+str(message) if message else line
        except (ValueError,TypeError,OverflowError,OSError):return line
    def render_log(self,*unused,force=False):
        mode=self.log_mode.currentText();cursor=self.log_text.textCursor()
        if not force and cursor.hasSelection() and self._rendered_mode==mode:self._dirty_simple=True;return
        self._rendered_mode=mode;self._dirty_simple=False;bar=self.log_text.verticalScrollBar();end=bar.value()>=bar.maximum()-2;position=bar.value();lines=self.full_lines if mode=='Полный лог' else self.simple_lines
        if hasattr(self,'server_search') and self.server_search.text().strip():
            term=self.server_search.text().strip().casefold();lines=[line for line in lines if term in line.casefold()]
        self.log_text.setPlainText('\n'.join(lines)+('\n' if lines else ''))
        if (self.server_follow.isChecked() if hasattr(self,'server_follow') else mode=='Упрощённый лог' or end):bar.setValue(bar.maximum())
        else:bar.setValue(position)
    def append(self,lines):
        if self._state_dirty:self._state_dirty=False;self.refresh()
        if not lines:return
        lines=[self.full_display(str(line)) for line in lines];self.full_lines.extend(lines)
        if hasattr(self,'server_search') and self.server_search.text().strip():
            self.render_log();return
        if self.log_mode.currentText()=='Упрощённый лог':
            if self._dirty_simple:self.render_log()
            return
        if self.log_text.textCursor().hasSelection():self._dirty_simple=True;return
        if self._dirty_simple:self.render_log();return
        bar=self.log_text.verticalScrollBar();position=bar.value();end=position>=bar.maximum()-2;self.log_text.appendPlainText('\n'.join(lines))
        if self.server_follow.isChecked() if hasattr(self,'server_follow') else end:bar.setValue(bar.maximum())
        elif hasattr(self,'server_follow'):bar.setValue(position)
    def finish(self,code,cancelled):
        self.ended=time.monotonic();self.timing.finish(not code and not cancelled and self.state.status not in ('failed','preliminary'))
        if cancelled and code:self.state.status='cancelled';self.state.message='Задача остановлена. Сохранённые точки остаются в папке результатов.'
        elif code:
            if self.state.status!='failed' or not self.state.message:self.state.message='Расчёт завершился с ошибкой. Подробности в полном логе ниже.'
            self.state.status='failed'
        elif self.state.status in ('running','stopping'):self.state.status='completed'
        terminal={'completed':'Расчёт успешно завершён.','preliminary':'Получен предварительный результат.','failed':self.state.message,'cancelled':'Расчёт остановлен пользователем.'}.get(self.state.status,self.state.message);self.consume(PREFIX+json.dumps({'schema':1,'kind':'finish','message':terminal},ensure_ascii=False));self.render_log();self.stop.setEnabled(False);self.save.setEnabled(True);self.refresh()
    def save_log(self):
        file=QFileDialog.getSaveFileName(self,'Сохранить лог','FGLab-task.log','Журнал (*.log)')[0]
        if file:
            if hasattr(self.app,'submit_command') and hasattr(self,'server_search'):
                source=self.full_path
                if source:self.app.submit_command('export',lambda:(shutil.copyfile(source,file),file)[1])
                return
            if self.full_path and Path(self.full_path).is_file():shutil.copyfile(self.full_path,file)
            else:Path(file).write_text('\n'.join(self.full_lines),encoding='utf8')
