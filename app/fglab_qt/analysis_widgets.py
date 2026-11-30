"""Native controls and lifetime of non-modal molecular result tools."""
from .file_dialogs import get_open_file_name
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLineEdit,QComboBox,QCheckBox,QPushButton,QLabel,QFileDialog
from .qt_scheduler import Scheduler
from .selection_controls import bind_options

def entry(value):
    widget=QLineEdit(str(value.get()));widget.textEdited.connect(value.set)
    def changed(text):
        if widget.text()!=str(text):widget.setText(str(text))
    value.changed.connect(changed);return widget

def choice(value,options,callback=None):return bind_options(QComboBox(),value,[str(x) for x in options],callback)
def check(text,value,callback=None):
    widget=QCheckBox(text);widget.setChecked(bool(value.get()));widget.toggled.connect(value.set);value.changed.connect(widget.setChecked)
    if callback:widget.toggled.connect(lambda *a:callback())
    return widget

def button(text,callback):
    widget=QPushButton(text);widget.clicked.connect(lambda *a:callback());return widget

def label(value):
    widget=QLabel(str(value.get()));widget.setWordWrap(True);value.changed.connect(widget.setText);return widget

def save_file(parent=None,defaultextension='',initialfile='',filetypes=None,initialdir='',**unused):
    filter=';;'.join(f'{name} ({pattern})' for name,pattern in (filetypes or []));path=(initialdir+'/' if initialdir else '')+initialfile
    return QFileDialog.getSaveFileName(parent,'Сохранить',path,filter)[0]

def open_file(parent=None,filetypes=None,initialdir='',**unused):
    return get_open_file_name(parent,'Открыть',initialdir,';;'.join(f'{name} ({pattern})' for name,pattern in (filetypes or [])))[0]

class ResultToolDialog(QDialog):
    def __init__(self,parent,title):
        super().__init__(parent);self.setWindowTitle(title);self.resize(850,600);self.root=QVBoxLayout(self);self.root.setContentsMargins(8,8,8,8);self.controller=None;self.scheduler=Scheduler(self);self.disposed=False
    def closeEvent(self,event):
        if self.controller is not None and hasattr(self.controller,'close'):self.controller.close()
        self.hide();event.ignore()
    def reject(self):self.close()
    def present(self):
        if self.controller is not None and hasattr(self.controller,'resume') and getattr(self.controller,'closed',False):self.controller.resume()
        self.show();self.raise_();self.activateWindow()
    def dispose(self):
        if self.disposed:return
        self.close();self.disposed=True;self.scheduler.close()
        if self.controller is not None and hasattr(self.controller,'shutdown'):self.controller.shutdown()
        from .workers import LatestWorker
        for task in self.findChildren(LatestWorker):task.close()
        for viewport in self.findChildren(__import__('fglab_qt.scene_viewport',fromlist=['SceneViewport']).SceneViewport):viewport.worker.close();viewport.release_renderer()
