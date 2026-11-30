"""Isolated demo tour: a stalled test window never owns the working project."""
from datetime import datetime
from pathlib import Path
import json,sys,time
from .auxiliary_dialog import present
from PySide6.QtCore import QObject,QTimer,QProcess,QProcessEnvironment,QStandardPaths,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QCheckBox,QPushButton,QApplication,QComboBox
from .message_boxes import MessageBox
from .workers import LatestWorker

class CaptureJob(QObject):
    def __init__(self,main,session,profile=None,project_source=None,*,export_dir=None,profile_screenshots=True,on_complete=None):
        super().__init__(main);self.main=main;self.session=Path(session);self.profile=profile;self.project_source=project_source;self.active=False;self.reason='';self.cancelled=False;self.sequence=None;self.last_tick=time.monotonic();self.started=self.last_tick;self._finishing=False
        self.export_dir=Path(export_dir) if export_dir else None;self.profile_screenshots=profile_screenshots;self.on_complete=on_complete
        self.process=QProcess(self);self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.setStandardOutputFile(str(self.session/'child.log'));self.process.finished.connect(self.finished);self.process.errorOccurred.connect(self.failed)
        self.timer=QTimer(self);self.timer.setInterval(500);self.timer.timeout.connect(self.poll)
        self.writer=LatestWorker(self);self.writer.ready.connect(self.saved);self.writer.failed.connect(self.save_failed)
        self.progress=QDialog(main);self.progress.setWindowTitle('Тест интерфейса · копия проекта' if project_source else 'Тест интерфейса · демо');layout=QVBoxLayout(self.progress);self.label=QLabel('Подготовка демонстрационных данных…');self.label.setWordWrap(True);layout.addWidget(self.label);stop=QPushButton('Остановить тест');stop.clicked.connect(self.cancel);layout.addWidget(stop);present(self.progress,(420,115))
        QApplication.instance().aboutToQuit.connect(self.shutdown)
    def start(self):
        self.session.mkdir(parents=True,exist_ok=True)
        from fglab_core.gl_safety import blocked
        safety_cpu=blocked()
        config={'schema':1,'session':str(self.session),'preferences':dict(self.main.preferences),'demo':True,'renderer_safety_inherited':safety_cpu}
        if self.profile:
            config.update(profile=self.profile,demo=self.project_source is None,project_source=self.project_source,profile_screenshots=self.profile_screenshots)
        (self.session/'session.json').write_text(json.dumps(config,ensure_ascii=False),encoding='utf-8')
        env=QProcessEnvironment.systemEnvironment();env.insert('FGLAB_CONFIG_FILE',str(self.session/'preferences.json'));env.insert('FGLAB_INTERFACE_DEMO','1')
        # Preserve an already latched CPU fallback without changing GPU prefs
        # or bypassing the main session's driver-crash safeguard in the child.
        if safety_cpu:env.insert('FGLAB_3D_CPU','1')
        for name in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):env.insert(name,'1')
        self.process.setProcessEnvironment(env);self.process.setProgram(sys.executable);self.process.setArguments(['-I','-X','utf8','-u',str(Path(__file__).resolve().parents[1]/'interface_capture_runner.py'),'--session',str(self.session/'session.json')])
        self.active=True;self.started=self.last_tick=time.monotonic();self.process.start();self.timer.start();self.main.footer.setText('Тест интерфейса · отдельное демо-окно')
    def poll(self):
        try:
            row=json.loads((self.session/'heartbeat.json').read_text(encoding='utf-8'))
            if row.get('sequence')!=self.sequence:self.sequence=row.get('sequence');self.last_tick=time.monotonic()
            text='Тест интерфейса · '+str(row.get('scene') or row.get('phase') or 'Подготовка')
            if row.get('profile'):
                text+=f" · {row['profile']} · измерений: {row.get('samples',0)}"
            self.label.setText(text);self.main.footer.setText(text)
        except (OSError,ValueError):pass
        now=time.monotonic();limit=120 if self.sequence is None else 45
        total=900
        if self.profile:
            from .ui_profiler import SCENARIOS
            total=360 if self.profile=='startup.preload' else SCENARIOS[self.profile]['timeout_s']
        if now-self.last_tick>limit or now-self.started>total:
            self.reason='Процесс теста перестал отвечать.' if now-self.last_tick>limit else 'Достигнуто предельное время теста.';self.process.kill()
        if self.cancelled and now-getattr(self,'cancel_time',now)>2:self.process.kill()
    def cancel(self):
        if not self.active:return
        self.cancelled=True;self.cancel_time=time.monotonic();self.reason='Тест остановлен пользователем.'
        try:(self.session/'CANCEL').touch()
        except OSError:self.process.kill()
        self.label.setText(self.reason)
    def shutdown(self):
        if self.process.state()!=QProcess.ProcessState.NotRunning:self.process.kill()
    def failed(self,error):
        if error==QProcess.ProcessError.FailedToStart:self.reason='Не удалось запустить отдельный процесс теста.';self.finished(-1,QProcess.ExitStatus.CrashExit)
    def finished(self,code=0,status=QProcess.ExitStatus.NormalExit):
        if self._finishing:return
        self._finishing=True;self.timer.stop();self.progress.hide()
        try:self.collect(code,status)
        except Exception as error:self.save_failed(error)
    def collect(self,code,status):
        manifest=self.session/'capture/manifest.json'
        missing=False
        try:
            report=json.loads(manifest.read_text(encoding='utf-8'))
            if not isinstance(report,dict) or not isinstance(report.get('captures'),list) or not isinstance(report.get('system'),dict):raise ValueError('Некорректный отчёт дочернего процесса.')
        except (OSError,ValueError):
            missing=True
            from . import __version__
            from PySide6.QtCore import qVersion
            report={'schema':2,'version':__version__,'data_source':'synthetic_demo','scientific_validation':False,'captures':[],'system':{'platform':sys.platform,'qt':qVersion(),'theme':self.main.preferences.get('gui_theme','')}}
        if missing or code or status!=QProcess.ExitStatus.NormalExit or self.cancelled or report.get('status')=='running':
            report['status']='cancelled' if self.cancelled else 'interrupted';report['captures'].append({'status':'error','key':'isolated-process','title':'Процесс проверки','reason':self.reason or f'Процесс завершён с кодом {code}.'})
        if self.profile:
            report['schema']=3
            report['data_source']='project_copy' if self.project_source else 'synthetic_demo'
            if self.profile!='startup.preload':report.setdefault('performance',{'schema':1,'preset':self.profile})
        report['process_exit_code']=code;report['finished_at']=datetime.now().astimezone().isoformat()
        folder=self.session/'capture';folder.mkdir(exist_ok=True);(folder/'screenshots').mkdir(exist_ok=True)
        diagnostics=folder/'diagnostics';diagnostics.mkdir(exist_ok=True)
        # Keep a bounded tail, including native/Qt errors just before a crash.
        for name in ('child.log','heartbeat.json','demo-data.json','finished.json'):
            try:
                with (self.session/name).open('rb') as source:
                    source.seek(max(0,source.seek(0,2)-262144));data=source.read(262144)
                (diagnostics/name).write_bytes(data)
            except OSError:pass
        graphics=diagnostics/'graphics'
        try:files=sorted((self.session/'graphics-sessions').glob('*'),key=lambda p:p.stat().st_mtime,reverse=True)[:32]
        except OSError:files=[]
        for file in files:
            if file.suffix not in ('.txt','.json','.failed') or not file.is_file():continue
            try:
                graphics.mkdir(exist_ok=True)
                with file.open('rb') as source:data=source.read(262144)
                (graphics/file.name).write_bytes(data)
            except OSError:pass
        from .interface_capture import write_bundle
        def package(cancel):
            import shutil
            path=Path(write_bundle(folder,report))
            if self.export_dir is not None:
                try:
                    target=self.export_dir/path.name
                    target.parent.mkdir(parents=True,exist_ok=True)
                    temporary=target.with_suffix('.zip.tmp')
                    shutil.copyfile(path,temporary);temporary.replace(target)
                    return target
                except OSError as error:
                    return path,str(error)
            return path
        self.writer.submit(package)
    def saved(self,path):
        copy_error=None
        if isinstance(path,tuple):path,copy_error=path
        self.active=False
        if self.on_complete is not None:self.on_complete(self,path,copy_error);return
        self.main.footer.setText('Тест интерфейса: '+str(path))
        report=json.loads((self.session/'capture/manifest.json').read_text(encoding='utf-8'));rows=report['captures'];counts={k:sum(r['status']==k for r in rows) for k in ('captured','observed','skipped','error')}
        box=MessageBox(self.main);box.setWindowTitle('Тест интерфейса · копия проекта' if self.project_source else 'Тест интерфейса · демо');box.setText(f"Снимки: {counts['captured']} · Без снимка: {counts['observed']} · Пропуски: {counts['skipped']} · Ошибки: {counts['error']}\n\n{path}");box.setInformativeText('Рабочий проект не изменён.' if self.project_source else 'Данные демонстрационные. Тест проверяет интерфейс, а не научную точность.');button=box.addButton('Открыть папку',MessageBox.ButtonRole.ActionRole);box.addButton('Закрыть',MessageBox.ButtonRole.RejectRole);box.buttonClicked.connect(lambda b:QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent))) if b is button else None);self.result_box=box
        if copy_error:box.setDetailedText('Копия в Документах не сохранена: '+copy_error)
        box.show()
    def save_failed(self,error):
        self.active=False
        if self.on_complete is not None:self.on_complete(self,None,str(error));return
        self.main.footer.setText('Снимки сохранены без ZIP: '+str(self.session));MessageBox.warning(self.main,'Тест интерфейса',str(error)+'\n'+str(self.session))

def choose(main):
    old=getattr(main,'_capture_job',None)
    if old is not None and old.active:old.progress.show();old.progress.raise_();return old
    if old is not None:
        old.progress.close()
        if hasattr(old,'result_box'):old.result_box.close()
        old.deleteLater();main._capture_job=None
    dialog=QDialog(main);dialog.setWindowTitle('Тест интерфейса');layout=QVBoxLayout(dialog)
    demo=QCheckBox('Заполнить интерфейс демонстрационными данными');demo.setChecked(True);layout.addWidget(demo)
    note=QLabel('Демо откроется отдельно. Рабочий проект не изменится; ORCA и OCC запускаться не будут.');note.setWordWrap(True);layout.addWidget(note)
    demo.toggled.connect(lambda on:note.setText('Демо откроется отдельно. Рабочий проект не изменится; ORCA и OCC запускаться не будут.' if on else 'Будут сняты текущие окна и доступные результаты открытого проекта.'))
    profiling=QCheckBox('Собирать метрики производительности и отзывчивости')
    layout.addWidget(profiling)
    screenshots=QCheckBox('Также сохранять скриншоты');layout.addWidget(screenshots);screenshots.hide();profiling.toggled.connect(screenshots.setVisible)
    options=QLabel('Сценарий')
    preset=QComboBox()
    for text,key in [('Быстрый','quick'),('Полный','full'),('Нагрузочный','stress'),('Холодный запуск','startup.preload')]:
        preset.addItem(text,key)
    preset.setCurrentIndex(1)
    hint=QLabel()
    hint.setWordWrap(True)
    for widget in (options,preset,hint):
        layout.addWidget(widget)
        widget.hide()
        profiling.toggled.connect(widget.setVisible)
    def update_hint():
        descriptions={'quick':'Основные режимы и несколько действий.','full':'Все доступные окна и повторные входы.','stress':'Повторные входы, открытие окон, вращение и контроль ресурсов.','startup.preload':'Запуск в отдельном процессе, подготовка проекта и первый вход в каждый режим.'}
        text=descriptions[preset.currentData()]
        if not demo.isChecked():text+=' Используется временная копия сохранённого проекта.'
        hint.setText(text)
    preset.currentIndexChanged.connect(update_hint)
    demo.toggled.connect(update_hint)
    update_hint()
    row=QHBoxLayout();close=QPushButton('Закрыть');close.clicked.connect(dialog.reject);row.addWidget(close);run=QPushButton('Начать');run.setProperty('transferRole','primary');row.addWidget(run);layout.addLayout(row)
    present(dialog,(455,220),primary=run)
    def launch():
        dialog.accept()
        if not demo.isChecked() and not profiling.isChecked():
            from .interface_capture import start_current
            start_current(main);return
        root=QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation) or str(Path.home())
        local=QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation) or str(Path.home()/'.fglab')
        stamp=datetime.now().strftime('%Y-%m-%d_%H-%M-%S_%f_demo')
        session=Path(local)/'InterfaceTests'/stamp
        export_dir=Path(root)/'FGLab/InterfaceTests'/stamp
        project_source=None
        if not demo.isChecked():
            source=main.molecule.store.manifest
            if not source.is_file():
                MessageBox.warning(main,'Тест интерфейса','Сначала сохраните проект или выберите демонстрационные данные.')
                return
            project_source=str(source.parent)
        job=CaptureJob(main,session,preset.currentData() if profiling.isChecked() else None,project_source,export_dir=export_dir,profile_screenshots=not profiling.isChecked() or screenshots.isChecked());main._capture_job=job
        try:job.start()
        except (OSError,ValueError,RuntimeError) as error:job.active=False;MessageBox.warning(main,'Тест интерфейса','Не удалось начать тест: '+str(error))
    run.clicked.connect(launch);main._capture_options=dialog;dialog.show();return dialog
