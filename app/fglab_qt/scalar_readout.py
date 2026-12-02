"""Small non-interactive surface value readout on a retained SceneViewport."""
from PySide6.QtCore import QObject,Qt,QTimer
from PySide6.QtWidgets import QLabel
from .workers import LatestWorker

class ScalarReadout(QObject):
    def __init__(self,view):
        super().__init__(view);self.view=view;self.key=None;self.point=None;self.index=None;self.queued=False
        self.label=QLabel(view);self.label.setObjectName('surfaceValue');self.label.setTextFormat(Qt.TextFormat.PlainText)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label.setStyleSheet('QLabel#surfaceValue {background:#fff;color:#29404a;border:1px solid #d6e1de;border-radius:6px;padding:4px 8px;font-size:12px;}')
        self.label.setAccessibleName('Значение в точке на поверхности')
        self.label.hide();self.worker=LatestWorker(self);self.worker.ready.connect(self.ready)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(22);self.timer.timeout.connect(self.refresh)
        self.document=None

    def bind(self,document):
        layer=(document.get('probe') or document.get('scalar')) if document else None
        mesh=document.get('mesh') if document else None
        active=bool(layer and mesh is not None and len(mesh[0]))
        if not active:
            if self.key is not None:self.worker.cancel()
            self.document=None;self.key=None;self.index=None;self.queued=False;self.label.hide();return
        key=layer.get('probe_key') or (id(mesh[0]),id(layer['values']))
        if key!=self.key:
            self.worker.cancel();self.index=None;self.queued=False
        self.key=key;self.document=(mesh[0],layer)
        self.label.show();self.label.raise_();self.refresh()

    def move(self,x,y):
        self.point=(x,y)
        if self.key is not None and not self.timer.isActive():self.timer.start()

    def leave(self):
        self.point=None;self.timer.stop()
        if self.key is not None:self.set_text(None)

    def ready(self,item):
        key,index=item
        if key==self.key:self.index=index;self.refresh()

    def refresh(self):
        if self.key is None:return
        found=None
        if self.point is not None:
            if self.index is not None:
                found=self.index.at(self.view.camera,self.point,(self.view.width(),self.view.height()))
            elif not self.queued:
                self.queued=True
                key=self.key;mesh,layer=self.document
                def build(cancel):
                    from fglab_core.scalar_probe import MeshProbe
                    return key,MeshProbe(mesh,layer['values'],layer.get('units',''),layer.get('unit_ids'),cancel)
                self.worker.submit(build)
        self.set_text(found)

    def set_text(self,found):
        if found is None:text='Значение: —'
        else:
            value,units=found;number=f'{value:.6g}'
            text=f'Значение: {number} {units}'.rstrip()
        if self.label.text()!=text:self.label.setText(text);self.label.adjustSize()
        self.place()

    def place(self):
        self.label.move(max(0,self.view.width()-self.label.width()-12),max(0,self.view.height()-self.label.height()-12))

    def close(self):
        self.timer.stop();self.label.hide();self.worker.close()
