"""Native Qt 3D illustration wizard; complete-scene snapshots and existing exporters."""
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QShortcut,QKeySequence
from PySide6.QtWidgets import QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QSplitter,QScrollArea,QComboBox,QFileDialog
from .qt_state import field
from .qt_scheduler import Scheduler
from .selection_controls import bind_options
from .scene_export_editor import SceneExportEditor
from fglab_core.local_compute_control import register,outcome
class ExportWizard(QDialog):
    def __init__(self,owner,*,scene,services):
        super().__init__(owner);self.app=services;self.local_computations=services.local_computations;self.setWindowTitle('Иллюстрация · 3D-сцена');self.resize(1040,560);self.setMinimumSize(800,480);self.busy=False;self.closed=False;self._qt_released=False;self.editor=None;self.scheduler=Scheduler(self);self.status=field('',self);self.scale=field('1',self);self.resolution=field('',self);col=QVBoxLayout(self);col.setContentsMargins(8,6,8,8);split=QSplitter(Qt.Orientation.Horizontal);self.preview_host=QWidget();QVBoxLayout(self.preview_host).setContentsMargins(0,0,0,0);split.addWidget(self.preview_host);scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame);self.settings=QWidget();QVBoxLayout(self.settings);scroll.setWidget(self.settings);scroll.setMinimumWidth(300);split.addWidget(scroll);split.setStretchFactor(0,1);split.setStretchFactor(1,0);split.setSizes([700,320]);col.addWidget(split,1);self.editor=SceneExportEditor(self,scene);line=QHBoxLayout();self.settings.layout().addLayout(line);line.addWidget(QLabel('PNG'));line.addWidget(bind_options(QComboBox(),self.scale,['1','2','3','4']));resolution=QLabel();self.resolution.changed.connect(resolution.setText);line.addWidget(resolution);self.settings.layout().addStretch();footer=QHBoxLayout();col.addLayout(footer);button=QPushButton('Сбросить настройки');button.clicked.connect(self.editor.reset);footer.addWidget(button);status=QLabel();status.setWordWrap(True);self.status.changed.connect(status.setText);footer.addWidget(status,1);save=QPushButton('Сохранить');save.setProperty('transferRole','primary');save.clicked.connect(self.save);footer.addWidget(save);close=QPushButton('Закрыть');close.clicked.connect(self.close);footer.addWidget(close);self.scale.changed.connect(lambda *a:self.update_resolution());self.update_resolution();shortcut=QShortcut(QKeySequence.StandardKey.Save,self);shortcut.activated.connect(self.save);register(self,lambda obj:obj.busy,lambda obj:obj.editor.cancel(),app=services)
    def update_resolution(self):
        if self.editor is not None:self.resolution.set(' × '.join(str(int(v)*int(self.scale.get())) for v in self.editor.size)+' px')
    def error(self,error):outcome(self,'error',error);self.busy=False;self.status.set(str(error))
    def save(self):
        if self.busy:return
        path=QFileDialog.getSaveFileName(self,'Сохранить','','PNG (*.png)')[0]
        if not path:return
        if Path(path).suffix.lower()!='.png':self.error('Для 3D доступен только PNG.');return
        try:self.editor.save(path,int(self.scale.get()))
        except (ValueError,OSError,MemoryError) as error:self.error(error)
    def idle(self):
        if self.closed:return self._qt_released
        return not self.busy and (self.editor is None or self.editor.viewport.idle() and self.editor.task.idle())
    def close(self):
        if self.closed:return
        self.closed=True;self.hide()
        if self.editor:self.editor.close()
        self.scheduler.close();self.cleanup=QTimer(self);self.cleanup.setInterval(20);self.cleanup.timeout.connect(self.release);self.cleanup.start();self.release()
    def release(self):
        if self.editor is None or self.editor.viewport.idle() and self.editor.task.idle():self.cleanup.stop();self._qt_released=True;super().done(QDialog.DialogCode.Rejected);self.deleteLater()
    def reject(self):self.close()
    def closeEvent(self,event):self.close();event.accept()
