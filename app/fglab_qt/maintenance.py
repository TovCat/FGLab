"""Nonblocking runtime checks and the original opt-in package update flow."""
import json,os,sys,tempfile
from pathlib import Path
from .auxiliary_dialog import present
from PySide6.QtCore import QObject,QProcess,QTimer,Qt,Signal
from PySide6.QtWidgets import QDialog,QDialogButtonBox,QLabel,QPlainTextEdit,QVBoxLayout
from fglab_qt.message_boxes import MessageBox as QMessageBox

class PackageUpdateDialog(QDialog):
    def __init__(self, owner, updates):
        super().__init__(owner)
        self.setWindowTitle('Обновления пакетов')
        root=QVBoxLayout(self)
        label=QLabel(f'Доступно обновлений: {len(updates)}. Обновить пакеты и перезапустить FGLab?')
        label.setWordWrap(True);root.addWidget(label)
        self.packages=QPlainTextEdit()
        self.packages.setAccessibleName('Список обновляемых пакетов')
        self.packages.setReadOnly(True)
        self.packages.setPlainText('\n'.join(f"{p['name']}: {p['old']} → {p['new']}" for p in updates))
        self.packages.setMinimumSize(0,60);root.addWidget(self.packages,1)
        self.actions=QDialogButtonBox()
        self.install=self.actions.addButton('Обновить и перезапустить',QDialogButtonBox.ButtonRole.AcceptRole)
        later=self.actions.addButton('Позже',QDialogButtonBox.ButtonRole.RejectRole)
        later.setDefault(True);self.actions.accepted.connect(self.accept);self.actions.rejected.connect(self.reject)
        root.addWidget(self.actions)
        area=owner.screen().availableGeometry()
        self.resize(min(580,max(280,area.width()-48)),min(460,max(175,area.height()-80)))
        self.setMaximumHeight(max(self.minimumSizeHint().height(),area.height()-55))
        present(self,(min(510,max(280,area.width()-48)),min(390,153+21*min(len(updates),10))))
        self.move(area.center()-self.rect().center())


class Maintenance(QObject):
    checkChanged=Signal()
    def __init__(self,window):
        super().__init__(window);self.owner=window;self.closed=False;self.temp=None;self.operation=None;self.plan=None;self.check_state=None;self.checking=False
        self.process=QProcess(self);self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels);self.process.readyReadStandardOutput.connect(self.drain);self.process.finished.connect(self.finished);self.process.errorOccurred.connect(self.failed)
        self.kill=QTimer(self);self.kill.setSingleShot(True);self.kill.setInterval(750);self.kill.timeout.connect(self.process.kill)
        self.offer_timer=QTimer(self);self.offer_timer.setInterval(1000);self.offer_timer.timeout.connect(self.offer)
    def idle(self):return self.process.state()==QProcess.ProcessState.NotRunning and not self.kill.isActive()
    def start(self):
        after_update=bool(os.environ.pop('FGLAB_AFTER_UPDATE',None))
        self.run({'operation':'collect','check_updates':not after_update and self.owner.preferences.get('update_check_on_startup',True)})
    def check_now(self):
        if self.plan is not None or os.environ.get('FGLAB_INTERFACE_DEMO')=='1':return False
        return self.run({'operation':'check','check_updates':True})
    def run(self,data):
        if self.closed or not self.idle():return False
        from fglab_core.project_store import atomic_json
        self.operation=data['operation']
        try:
            self.temp=tempfile.TemporaryDirectory(prefix='fglab-maintenance-')
            root=Path(self.temp.name);atomic_json(root/'request.json',data)
        except OSError as error:
            if self.temp:self.temp.cleanup();self.temp=None
            self.check_state={'state':'storage_error','detail':str(error)};self.checkChanged.emit();return False
        self.checking=bool(data.get('check_updates'))
        self.process.start(sys.executable,['-I','-X','utf8','-u',str(Path(__file__).resolve().parents[1]/'runtime_maintenance.py'),str(root/'request.json'),str(root/'reply.json')])
        self.checkChanged.emit();return True
    def drain(self):
        from bootstrap import stage
        value=bytes(self.process.readAllStandardOutput()).decode('utf8',errors='replace')
        if value:stage(value.rstrip())
    def failed(self,error):
        if error==QProcess.ProcessError.FailedToStart:self.finished(-1,QProcess.ExitStatus.CrashExit)
    def finished(self,code,status):
        self.kill.stop();self.drain();data={}
        try:
            if self.temp:
                reply=Path(self.temp.name)/'reply.json'
                if not self.closed and code==0 and reply.is_file():data=json.loads(reply.read_text(encoding='utf8'))
        except (OSError,ValueError) as error:
            from bootstrap import stage
            stage('Runtime maintenance: '+str(error))
        finally:
            if self.temp:self.temp.cleanup();self.temp=None
        if self.closed:return
        if self.checking:
            self.checking=False
            self.check_state=data.get('check',{'state':'error','detail':'Проверка прервана или не запустилась.'})
            self.checkChanged.emit()
        else:self.checkChanged.emit()
        for error in data.get('errors',[]):
            from bootstrap import stage
            stage(error)
        if self.operation=='update':
            if data.get('update_started'):self.owner.close()
            else:QMessageBox.warning(self.owner,'Обновление пакетов','Обновление не запущено. Подробности в журнале запуска.')
        elif data.get('updates'):self.plan=data['updates'];self.offer_timer.start();self.checkChanged.emit()
    def offer(self):
        w=self.owner
        if self.closed:self.offer_timer.stop();return
        if not w.isVisible() or not w.idle() or w.local_busy() or w._project_switching:return
        self.offer_timer.stop();plan=self.plan
        try:
            dialog=PackageUpdateDialog(w,plan['updates'])
            try:
                if dialog.exec()!=QDialog.DialogCode.Accepted:return
            finally:dialog.deleteLater()
            if self.closed or not w.idle() or w.local_busy() or w._project_switching:return
            if not w.drawing.can_close() or not w.geometry.confirm_discard():return
            from fglab_core.gui_themes import palette
            colors=palette(w.preferences);colors['brandInk']=colors['wordmark']
            self.run({'operation':'update','plan':dict(plan,theme=colors),'owner_pid':os.getpid()})
        finally:
            self.plan=None;self.checkChanged.emit()
    def close(self):
        self.closed=True;self.offer_timer.stop()
        if self.process.state()!=QProcess.ProcessState.NotRunning:self.process.terminate();self.kill.start()
        elif self.temp:self.temp.cleanup();self.temp=None
