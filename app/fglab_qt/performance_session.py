"""Opt-in performance sessions: scripted cold/warm runs, or normal work."""
from datetime import datetime
import json
from pathlib import Path
from time import perf_counter_ns
from PySide6.QtCore import QObject,QStandardPaths,QTimer,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPushButton,QCheckBox
from .auxiliary_dialog import present
from .message_boxes import MessageBox
from .workers import LatestWorker
from . import __version__,ui_metrics


def directories(kind):
    stamp=datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f')+'_'+kind
    local=QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation) or str(Path.home()/'.fglab')
    docs=QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
    return Path(local)/'PerformanceTests'/stamp,Path(docs)/'FGLab/PerformanceTests'/stamp


def result(main,paths,hint=''):
    box=MessageBox(main);box.setWindowTitle('Тест производительности')
    box.setText('Отчёты сохранены.' if paths else 'Не удалось создать отчёт.')
    box.setInformativeText('\n'.join(str(p) for p in paths)+('\n'+hint if hint else ''))
    if paths:
        button=box.addButton('Открыть папку',MessageBox.ButtonRole.ActionRole)
        box.buttonClicked.connect(lambda b:QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths[0].parent))) if b is button else None)
    box.addButton('Закрыть',MessageBox.ButtonRole.RejectRole)
    main._performance_result=box;box.show()


class LivePerformance(QObject):
    def __init__(self,main):
        from .ui_profiler import UiProfiler
        super().__init__(main);self.main=main;self.saving=False;self.root,self.export=directories('session')
        self.folder=self.root/'session';self.started=perf_counter_ns()
        from startup_trace import trace_path
        self.startup=trace_path()
        self.recorder=UiProfiler(self.folder/'performance','live',{'kind':'current_session'},self.started,main.preferences)
        self.recorder.begin_scene('live',main.navigation.active or '',1);self.recorder.target_window(main)
        main.navigation.committed.connect(self.route)
        self.timeout=QTimer(self);self.timeout.setSingleShot(True);self.timeout.timeout.connect(self.stop);self.timeout.start(30*60*1000)
        self.writer=LatestWorker(self);self.writer.ready.connect(self.saved);self.writer.failed.connect(self.failed)
        main.footer.setText('Запись производительности · Проект и приложение → Остановить запись')
        self.action=getattr(main,'performance_action',None)
        if self.action is not None:self.action.setText('Остановить запись производительности…')

    def route(self,route,key):
        self.recorder.context=('live',key or route)
        self.recorder.visible_paints.clear()
        self.recorder.sample('scenario','navigation_committed',source='NavigationService')

    def is_recording(self):return not self.recorder.stop_event.is_set()

    def stop(self):
        if not self.is_recording():return
        self.timeout.stop();self.main.navigation.committed.disconnect(self.route)
        self.recorder.end_scene();self.recorder.close();self.saving=True
        if self.action is not None:self.action.setText('Тест производительности…')
        self.main.footer.setText('Сохранение профиля производительности…')
        from PySide6.QtCore import qVersion
        manifest=dict(schema=3,version=__version__,data_source='current_session',scientific_validation=False,
                      captures=[],status='complete',system=dict(platform=self.recorder.environment['os'],qt=qVersion(),
                      theme=self.main.preferences.get('gui_theme','')),performance=dict(schema=1,preset='live',screenshots=False))
        def package(cancel):
            import shutil
            from .interface_capture import write_bundle
            self.recorder.wait()
            manifest['performance'].update(dropped=self.recorder.dropped,writer_error=self.recorder.error)
            if self.startup.is_file():
                with self.startup.open('rb') as src:
                    (self.folder/'startup-current.jsonl').write_bytes(src.read(2*1024**2))
            path=Path(write_bundle(self.folder,manifest))
            try:
                self.export.mkdir(parents=True,exist_ok=True);target=self.export/'FGLab-performance-session.zip'
                temporary=target.with_suffix('.tmp');shutil.copyfile(path,temporary);temporary.replace(target)
                return target
            except OSError:return path
        self.writer.submit(package)

    def saved(self,path):
        self.saving=False;self.main.footer.setText('Профиль производительности сохранён.')
        result(self.main,[path],'Метрики удалённого сервера ограничены состояниями, полученными клиентом.')

    def failed(self,error):
        self.saving=False
        result(self.main,[],str(error)+'\n'+str(self.root))


class Benchmark(QObject):
    def __init__(self,main,screenshots=False):
        super().__init__(main);self.screenshots=screenshots;self.main=main;self.root,self.export=directories('benchmark')
        self.paths=[];self.errors=[];self.latest=None;self.profile=None
        self.stage('startup.preload')

    def stage(self,profile):
        from .interface_capture_process import CaptureJob
        self.profile=profile;name='01-startup' if profile=='startup.preload' else '02-workloads'
        job=CaptureJob(self.main,self.root/name,profile,export_dir=self.export/name,profile_screenshots=self.screenshots,on_complete=self.complete)
        self.latest=job;self.main._capture_job=job
        title='Холодный запуск клиента' if profile=='startup.preload' else 'Рабочие режимы и RDKit'
        job.progress.setWindowTitle('Тест производительности · '+title)
        job.label.setText(title)
        try:job.start()
        except (OSError,ValueError,RuntimeError) as error:
            job.progress.close();job.active=False;self.complete(job,None,str(error))

    def complete(self,job,path,error):
        if path:self.paths.append(path)
        if error:self.errors.append(error)
        if job.cancelled:self.errors.append('Тест остановлен; сохранены собранные данные.')
        else:
            try:
                manifest=json.loads((job.session/'capture/manifest.json').read_text(encoding='utf8'))
                status=manifest.get('performance',{}).get('status',manifest.get('status'))
                if status!='complete':self.errors.append(f'{self.profile}: {status}. Подробности в manifest.json.')
            except (ValueError,OSError):pass
        if self.profile=='startup.preload' and not job.cancelled:
            QTimer.singleShot(0,self,lambda:self.stage('full'));return
        self.profile=None;self.main.footer.setText('Тест производительности завершён.')
        result(self.main,self.paths,'\n'.join(self.errors))


def choose(main):
    live=getattr(main,'_live_performance',None)
    if live and live.is_recording():live.stop();return
    if live and live.saving:return
    capture=getattr(main,'_capture_job',None)
    if capture and capture.active:capture.progress.show();capture.progress.raise_();return capture
    old=getattr(main,'_performance_options',None)
    if old and old.isVisible():old.raise_();return old
    dialog=QDialog(main);main._performance_options=dialog;dialog.setWindowTitle('Тест производительности')
    layout=QVBoxLayout(dialog)
    shots=QCheckBox("Сохранить снимки экранов полного теста");shots.setToolTip("Снимки для визуального аудита увеличивают время теста.");layout.addWidget(shots)
    for caption,description,cls in (
        ('Запустить полный тест','Отдельный запуск клиента, проход по рабочим режимам и подготовка геометрии RDKit на тестовой молекуле.',Benchmark),
        ('Записать рабочую сессию','Работайте как обычно. Для сохранения отчёта выберите «Остановить запись» в меню. Предел записи — 30 минут.',LivePerformance),
    ):
        button=QPushButton(caption);layout.addWidget(button)
        info=QLabel(description);info.setWordWrap(True);layout.addWidget(info)
        def start(checked=False,cls=cls):
            dialog.accept()
            try:
                run=cls(main,shots.isChecked()) if cls is Benchmark else cls(main)
                if cls is LivePerformance:main._live_performance=run
                else:main._performance_benchmark=run
            except (OSError,RuntimeError,ValueError) as error:result(main,[],str(error))
        button.clicked.connect(start)
    close=QPushButton('Закрыть');close.clicked.connect(dialog.reject);layout.addWidget(close)
    present(dialog,(455,282));dialog.show();return dialog
