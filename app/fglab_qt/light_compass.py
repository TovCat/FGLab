"""Transient antialiased light-source indicator, following the existing easing."""
import math,time
from PySide6.QtCore import Qt,QTimer,QPointF,QRectF
from PySide6.QtGui import QPainter,QColor,QPen,QPolygonF
from PySide6.QtWidgets import QWidget
class LightCompass(QWidget):
    def __init__(self,parent):
        super().__init__(parent);self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);self.setFixedSize(88,88);self.angle=0.;self.target=0.;self.elevation=0.;self.last=0.;self.timer=QTimer(self);self.timer.setInterval(16);self.timer.timeout.connect(self.frame);self.hide()
    def point(self,azimuth,elevation):
        self.target=math.radians(azimuth);self.elevation=elevation;self.last=time.monotonic();self.move(max(0,self.parentWidget().width()-self.width()-12),12);self.show();self.raise_()
        if not self.timer.isActive():self.timer.start();self.frame()
    def frame(self):
        if time.monotonic()-self.last>1.:self.hide();self.timer.stop();return
        delta=(self.target-self.angle+math.pi)%(2*math.pi)-math.pi;self.angle+=delta*.38;self.update()
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing);painter.setPen(QPen(QColor('#364455'),1));painter.setBrush(QColor('#1d2430'));painter.drawRect(self.rect().adjusted(0,0,-1,-1));painter.setPen(QPen(QColor('#536276'),1,Qt.PenStyle.DotLine));painter.setBrush(Qt.BrushStyle.NoBrush);painter.drawEllipse(QRectF(8,8,72,72))
        def p(x,y):return QPointF(44+x*math.cos(self.angle)-y*math.sin(self.angle),44-x*math.sin(self.angle)-y*math.cos(self.angle))
        painter.setPen(QPen(QColor('#709ff8'),1));painter.setBrush(QColor('#365274'));painter.drawPolygon(QPolygonF([p(3,-6),p(30,-18),p(30,18),p(3,6)]));painter.setPen(QPen(QColor('#ebf1f9'),2,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin));painter.setBrush(Qt.BrushStyle.NoBrush);painter.drawPolygon(QPolygonF([p(-18,-6),p(3,-6),p(3,6),p(-18,6)]));painter.setPen(QPen(QColor('#ebf1f9'),3,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap));painter.drawLine(p(3,-9),p(3,9));painter.setPen(QColor('#a8b5c6'));painter.drawText(QRectF(0,69,88,18),Qt.AlignmentFlag.AlignCenter,f'{self.elevation:.0f}°')
