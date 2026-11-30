"""Three-element startup surface; logs stay in the existing bootstrap journal."""
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtGui import QPixmap,QPainter,QLinearGradient,QColor
from PySide6.QtWidgets import QDialog,QVBoxLayout,QLabel,QWidget,QPushButton,QHBoxLayout
from startup_progress import read_progress
from .interaction import reduced_motion
import os

class SplashLogo(QWidget):
    def __init__(self,path):
        super().__init__();self.source=QPixmap(str(path));self._display=None;self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    def paintEvent(self,event):
        from PySide6.QtCore import QRectF
        if self.source.isNull():return
        factor=min(self.width()/self.source.width(),self.height()/self.source.height());width=round(self.source.width()*factor);height=round(self.source.height()*factor)
        key=(width,height,self.devicePixelRatioF())
        if self._display is None or self._display[0]!=key:
            dpr=self.devicePixelRatioF();image=QPixmap(round(width*dpr),round(height*dpr));image.setDevicePixelRatio(dpr);image.fill(Qt.GlobalColor.transparent)
            p=QPainter(image);p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform);p.drawPixmap(QRectF(0,0,width,height),self.source,QRectF(self.source.rect()))
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            # Blend the photographic background into the solid splash surface.
            for horizontal in (True,False):
                size=width if horizontal else height;gradient=QLinearGradient(0,0,size if horizontal else 0,0 if horizontal else size)
                for at,alpha in ((0,0),(.075,255),(.925,255),(1,0)):gradient.setColorAt(at,QColor(255,255,255,alpha))
                p.fillRect(QRectF(0,0,width,height),gradient)
            p.end();self._display=key,image
        p=QPainter(self);p.drawPixmap(round((self.width()-width)/2),round((self.height()-height)/2),self._display[1])

class ProgressStrip(QWidget):
    def __init__(self,parent=None):
        super().__init__(parent);self.setFixedHeight(5);self.percent=0;self.phase=0;self.busy=False;self.segment=0
        self.timer=QTimer(self);self.timer.setInterval(40);self.timer.timeout.connect(self.tick)
    def tick(self):self.phase=(self.phase+1)%100;self.update()
    def set_value(self,value, *, busy=False, segment=15):
        self.percent=value if value is not None else 0
        self.busy=(busy or value is None) and not reduced_motion(self)
        self.segment=min(100-self.percent,segment)
        if self.busy:
            if not self.timer.isActive():self.timer.start()
        else:self.timer.stop()
        self.update()
    def paintEvent(self,event):
        from PySide6.QtCore import QRectF
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor('#223044'));p.drawRoundedRect(self.rect(),2.5,2.5)
        width=self.width()*self.percent/100
        if width:
            gradient=QLinearGradient(0,0,width,0);gradient.setColorAt(0,QColor('#668fcc'));gradient.setColorAt(.55,QColor('#86b4ff'));gradient.setColorAt(1,QColor('#f2c56b'));p.setBrush(gradient);p.drawRoundedRect(QRectF(0,0,width,5),2.5,2.5)
        if self.busy and self.segment:
            available=self.width()*self.segment/100
            x=width+available*.65*self.phase/100
            p.setBrush(QColor(134,180,255,95));p.drawRoundedRect(QRectF(x,0,available*.35,5),2.5,2.5)

class StartupSplash(QDialog):
    def __init__(self,root,parent=None):
        super().__init__(parent);self.setWindowTitle('FGLab');self.setFixedSize(584,432);self.setStyleSheet('QDialog {background:#070c17;} QLabel {color:#a1b0c3;font-size:12px;}');self.percent=0;self._fglab_caption_palette={'caption':'#070c17','captionInk':'#a1b0c3'}
        from .window_chrome import apply
        apply(self,self._fglab_caption_palette)
        self.logo=SplashLogo(Path(root)/'app/assets/startup-logo.png');self.logo.setParent(self);self.logo.setGeometry(42,32,500,315)
        self.steps=[];self._steps_status=None
        self.strip=ProgressStrip(self);self.strip.setAccessibleName('Запуск FGLab');self.strip.setGeometry(42,355,500,5)
        self.status=QLabel('Подготовка интерфейса…',self);self.status.setAlignment(Qt.AlignmentFlag.AlignCenter);self.status.setGeometry(42,376,500,18)
        self.buttons=QWidget(self);self.buttons.setGeometry(140,397,304,31);bar=QHBoxLayout(self.buttons);bar.setContentsMargins(0,0,0,0);self.retry=QPushButton('Повторить');self.cancel=QPushButton('Закрыть');bar.addWidget(self.retry);bar.addWidget(self.cancel);self.buttons.hide();self.cancel.clicked.connect(self.reject);self.retry_action=None;self.retry.clicked.connect(self.retry_current)
        self.timer=QTimer(self);self.timer.setInterval(100);self.timer.timeout.connect(self.poll)
        if os.environ.get('FGLAB_STARTUP_PROGRESS'):self.timer.start()
        self.strip.set_value(None)
    def set_canvas_steps(self,names,completed):
        if self._steps_status==(names,completed):return
        self._steps_status=(names,completed);self.logo.setGeometry(42,20,500,198)
        rows=(len(names)+1)//2
        for i,name in enumerate(names):
            if i==len(self.steps):self.steps.append(QLabel(self))
            label=self.steps[i];label.setGeometry(58+245*(i//rows),225+19*(i%rows),237,18)
            label.setText(('✓' if i<completed else '›' if i==completed else '·')+'  '+name)
            label.setStyleSheet('color:'+('#83c8ad' if i<completed else '#e7f1ff' if i==completed else '#8190a5')+';')
            label.show()
    def poll(self):
        path=os.environ.get('FGLAB_STARTUP_PROGRESS');data=read_progress(path) if path else None
        if data:
            self.update_stage(*data)
    def update_stage(self,value,label,*,busy=False,segment=15):
        if value < self.percent:return
        self.percent=value;self.strip.set_value(value,busy=busy,segment=segment);self.strip.setAccessibleDescription(f"{value}% · {label}");self.status.setText(label);self.status.setToolTip(label)
    def error(self,message,retry=None):
        self.timer.stop();self.strip.set_value(self.percent);self.status.setText(str(message));self.status.setToolTip(str(message));self.buttons.show();self.retry.setEnabled(retry is not None)
        self.retry_action=retry
    def retry_current(self):
        if self.retry_action:
            self.percent=0;self.buttons.hide();self.strip.set_value(None);self.timer.start();self.retry_action()
    def done(self,result):self.timer.stop();self.strip.timer.stop();super().done(result)
