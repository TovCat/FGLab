"""Theme-bound splitter grip for paired scientific views."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QSplitter, QSplitterHandle


class Grip(QSplitterHandle):
    def __init__(self,orientation,parent):
        super().__init__(orientation,parent)
        self.setToolTip('Потяните для изменения долей; двойной щелчок сбрасывает их.')

    def enterEvent(self,event):
        super().enterEvent(event);self.update()

    def leaveEvent(self,event):
        super().leaveEvent(event);self.update()

    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.splitter().reset_sizes();event.accept()
        else:super().mouseDoubleClickEvent(event)

    def paintEvent(self,event):
        splitter=self.splitter();p=QPainter(self)
        p.fillRect(self.rect(),splitter.paper);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        x,y=self.width()/2,self.height()/2
        vertical=self.orientation()==Qt.Orientation.Horizontal
        if vertical:
            p.fillRect(QRectF(int(x),0,1,self.height()),splitter.rule)
            track=QRectF(x-1.5,y-17,3,34)
        else:
            p.fillRect(QRectF(0,int(y),self.width(),1),splitter.rule)
            track=QRectF(x-17,y-1.5,34,3)
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(splitter.active if self.underMouse() else splitter.grip)
        p.drawRoundedRect(track,1.5,1.5)


class WorkbenchSplitter(QSplitter):
    reset=Signal()
    def __init__(self,sizes=(520,480)):
        super().__init__();self.default_sizes=sizes
        self.paper=QColor('#f5f8f7');self.rule=QColor('#dce5e3');self.grip=QColor('#8da5aa');self.active=QColor('#23837d')
        self.setHandleWidth(11);self.setChildrenCollapsible(False)

    def createHandle(self):return Grip(self.orientation(),self)

    def set_theme(self,p):
        self.paper=QColor(p['workPaper']);self.rule=QColor(p['workRule'])
        self.grip=QColor(p['muted']);self.active=QColor(p['workAccent'])
        for i in range(1,self.count()):self.handle(i).update()

    def reset_sizes(self):
        self.setSizes(self.default_sizes);self.reset.emit()
