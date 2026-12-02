"""Rounded Studio row with scrollable contents kept inside its border."""
from PySide6.QtCore import Qt,QSize,QEvent
from PySide6.QtWidgets import QWidget,QHBoxLayout,QScrollArea,QFrame
from PySide6.QtGui import QPainter,QPainterPath,QColor,QPen
from PySide6.QtCore import QRectF

class StudioBar(QWidget):
    def __init__(self,height):
        super().__init__();self.setObjectName('studioBar');self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground);self.setFixedHeight(height)
        outer=QHBoxLayout(self);outer.setContentsMargins(8,3,8,3);outer.setSpacing(0)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded);self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.host=QWidget();self.host.setObjectName('studioBarContent');self.row=QHBoxLayout(self.host);self.row.setContentsMargins(0,0,0,0);self.row.setSpacing(3)
        self.scroll.setWidget(self.host);outer.addWidget(self.scroll)
    def set_theme(self,p,chemical=False):
        from .theme_binding import style,style_roles
        fill=p['studioPanel'] if chemical else p['studioBar']
        style(self,f"QWidget#studioBar {{background:{fill};border:1px solid {p['studioBarBorder']};border-radius:7px;}}")
        style(self.scroll,f'QScrollArea {{background:{fill};border:0;}} QScrollBar:horizontal {{height:6px;}}')
        self.scroll.viewport().setObjectName('studioScrollViewport');style(self.scroll.viewport(),'QWidget#studioScrollViewport {background:'+fill+';}');style(self.host,'QWidget#studioBarContent {background:'+fill+';}')

def separator(row):
    host=QWidget();host.setFixedSize(19,23);layout=QHBoxLayout(host);layout.setContentsMargins(9,0,9,0)
    line=QFrame();line.setObjectName('studioSeparator');line.setFixedWidth(1);layout.addWidget(line);row.addWidget(host)

class ViewportEdge(QWidget):
    """Paint only card edges; never mask or recreate a native GL context."""
    def __init__(self,viewport):
        super().__init__(viewport);self.fill='#151a22';self.edge='#dfe6e6';self.square_right=False;self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        if hasattr(viewport,'allocationChanged'):viewport.allocationChanged.connect(self.allocate)
        else:viewport.installEventFilter(self)
        if hasattr(viewport,'framePrepared'):viewport.framePrepared.connect(self.raise_)
        self.allocate()
    def eventFilter(self,widget,event):
        if event.type() in (QEvent.Type.Resize,QEvent.Type.Show):self.allocate()
        return False
    def allocate(self):self.setGeometry(self.parentWidget().rect());self.raise_();self.update()
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect=QRectF(self.rect()).adjusted(.5,.5,-.5,-.5);from .view_toolbar import corner_path
        rounded=corner_path(rect,(9,0,0,9) if self.square_right else (9,9,9,9));outside=QPainterPath();outside.addRect(QRectF(self.rect()))
        painter.fillPath(outside.subtracted(rounded),QColor(self.fill));painter.setPen(QPen(QColor(self.edge),1));painter.drawPath(rounded)
