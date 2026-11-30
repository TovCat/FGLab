from copy import deepcopy
from types import SimpleNamespace
from PySide6.QtCore import Qt,QEvent,QTimer
from PySide6.QtWidgets import QWidget,QVBoxLayout
from .scene_viewport import SceneViewport

class GLBridge:
    def __init__(self,owner):self.owner=owner
    @property
    def scene(self):return self.owner.view.gl.scene
    def current(self):
        gl=self.owner.view.gl
        if gl is None or not gl.isValid():raise ValueError('Контекст предпросмотра ещё не готов.')
        gl.makeCurrent()
    def request_draw(self):
        view=self.owner.view;gl=view.gl
        if gl and gl.scene:
            self.owner.document=dict(self.owner.document,light=deepcopy(gl.scene.light_settings));view.document=self.owner.document
            from PySide6.QtGui import QOpenGLContext
            if QOpenGLContext.currentContext() is gl.context():
                gl.scene.gl.glBindFramebuffer(0x8d40,int(gl.defaultFramebufferObject()));gl.doneCurrent()
            gl.invalidate_frame()

class ExportViewport(QWidget):
    def __init__(self,parent,size):
        super().__init__(parent);self.preview_size=size;self.loaded=False;self.locked=True;self.document=None;self.view=SceneViewport(self,preferences=getattr(getattr(parent.window(),'app',None),'preferences',{}));QVBoxLayout(self).setContentsMargins(0,0,0,0);self.layout().addWidget(self.view);self.camera=self.view.camera;self.scene=SimpleNamespace(light_settings={});self.canvas=SimpleNamespace(draw_idle=self.redraw);self._bridge=GLBridge(self);self.view.toolbar.hide();self.view.installEventFilter(self)
        if self.view.gl:self.view.gl.installEventFilter(self);self.view.gl.contextInitialized.connect(self.enable_quality)
        self.view.backendChanged.connect(lambda *a:self.enable_quality())
    @property
    def native(self):return self._bridge if self.view.backend=='gpu' and self.view.gl and self.view.gl.scene is not None else None
    def enable_quality(self):
        callback=getattr(self,'quality_changed',None)
        if callback:callback()
    def load(self,document,restore=True):
        self.document=document;self.scene.light_settings=deepcopy(document['light'])
        if restore:self.camera.restore(document['camera'])
        self.view.bind_document(document);self.loaded=True
    def redraw(self):
        if self.document is None:return
        self.document=dict(self.document,light=deepcopy(self.scene.light_settings));self.view.bind_document(self.document)
    def lock(self,value):self.locked=bool(value);self.view.input.cancel()
    def eventFilter(self,widget,event):
        if widget in (getattr(self,'view',None),getattr(getattr(self,'view',None),'gl',None)) and self.locked and event.type() in (QEvent.Type.MouseButtonPress,QEvent.Type.MouseButtonRelease,QEvent.Type.MouseMove,QEvent.Type.MouseButtonDblClick,QEvent.Type.Wheel,QEvent.Type.KeyPress):return True
        return super().eventFilter(widget,event)
    def idle(self):return self.view.idle()
    def close(self):self.view.worker.close();self.view.release_renderer()

