"""Screen-space feedback shared by the 2D editor and live 3D viewports."""
from PySide6.QtCore import Qt, QEvent, QPointF, QRectF, QSize, QTimer, Property, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QCursor
from PySide6.QtWidgets import QWidget, QToolButton, QLabel, QGridLayout, QApplication
from .icons import icon


def selection_pen():
    pen=QPen(QColor('#3e98a1'),1.2);pen.setDashPattern([3,2]);return pen


def selection_frame(painter, start, end):
    painter.save();painter.setPen(selection_pen());painter.setBrush(QColor(55,160,168,22))
    painter.drawRect(QRectF(start,end).normalized());painter.restore()


class SelectionOverlay(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.points=()
        self.hide()

    def update_outline(self, points):
        self.points=tuple(points)
        if not self.points:self.hide();return
        if self.geometry()!=self.parentWidget().rect():self.setGeometry(self.parentWidget().rect())
        if self.isHidden():self.show();self.raise_()
        self.update()

    def paintEvent(self, event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(selection_pen());painter.setBrush(QColor(55,160,168,22))
        painter.drawPolygon(QPolygonF([QPointF(*p) for p in self.points]))


SKETCH_HELP=(
    ('ЛКМ','Рисование · протягивание — связь'),
    ('Выбор','Щелчок — атом · протягивание — рамка'),
    ('Колесо','Масштаб'),
    ('СКМ / ПКМ','Протягивание — перемещение холста'),
    ('Shift','Свободный угол связи'),
)
EDITOR_HELP=(
    ('ЛКМ','Выбор атома · протягивание — рамка'),
    ('Alt + ЛКМ / ПКМ','Вращение'),
    ('СКМ','Перемещение'),
    ('Колесо','Масштаб'),
    ('Delete','Удалить выделенные атомы'),
)
SCENE_HELP=(
    ('ЛКМ','Протягивание — вращение'),
    ('СКМ','Перемещение'),
    ('Колесо','Масштаб'),
    ('ПКМ','Меню холста'),
)


class GestureHelp(QToolButton):
    """A fixed anchor with a clipped white hover card, without native tooltips."""
    def __init__(self, canvas, rows, *, top=12, left=False, outlined=True):
        from .view_toolbar import ToolbarPaper
        super().__init__(canvas);self.top=top;self.left=left;self.rows=rows;self._progress=0.;self.target=False
        self.setFixedSize(30,29);self.setObjectName('canvasHelp');self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName('Жесты холста');self.setIconSize(QSize(17,17))
        self.setIcon(icon('studio_help','#446069',17,self.devicePixelRatioF()))
        border='1px solid #dce5e3' if outlined else '0'
        focus='border-color:#709ff8;' if outlined and top<40 else 'background:#eef4f2;'
        self.setStyleSheet(f'QToolButton#canvasHelp{{background:#fff;border:{border};outline:0;border-radius:7px;padding:0;}}'
                           'QToolButton#canvasHelp:hover{background:#eef4f2;}QToolButton#canvasHelp:pressed{background:#dce9e4;}'
                           f'QToolButton#canvasHelp:focus{{{focus}}}')
        self.popup=ToolbarPaper(canvas,outlined=outlined);self.popup.setObjectName('canvasGesturePaper');self.popup.hide()
        self.body=QWidget(self.popup);self.grid=QGridLayout(self.body);self.grid.setContentsMargins(13,10,13,10);self.grid.setHorizontalSpacing(12);self.grid.setVerticalSpacing(6)
        self.grid.setColumnStretch(1,1);self.labels=[]
        self.animation=QPropertyAnimation(self,b'progress',self);self.animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.hide_timer=QTimer(self);self.hide_timer.setSingleShot(True);self.hide_timer.setInterval(100);self.hide_timer.timeout.connect(self.hide_if_outside)
        self.popup.installEventFilter(self);canvas.installEventFilter(self)
        self.set_rows(rows);self.reposition()
    def get_progress(self):return self._progress
    def set_progress(self,value):self._progress=float(value);self.layout_popup()
    progress=Property(float,get_progress,set_progress)
    def set_rows(self, rows):
        self.rows=rows;self.setAccessibleDescription(' · '.join(f'{key}: {value}' for key,value in rows))
        self.setToolTip('Жесты холста')
        for label in self.labels:self.grid.removeWidget(label);label.deleteLater()
        self.labels=[]
        for i,(key,value) in enumerate(rows):
            for j,text in enumerate((key,value)):
                label=QLabel(text,self.body);label.setTextFormat(Qt.TextFormat.PlainText)
                label.setStyleSheet('QLabel{background:transparent;color:'+('#446069;font-weight:600' if not j else '#52676b')+';font-size:12px;border:0;padding:0;}')
                self.grid.addWidget(label,i,j);self.labels.append(label)
        self.layout_popup()
    def reposition(self):
        position=(12 if self.left else max(0,self.parentWidget().width()-12-self.width()),self.top)
        if (self.x(),self.y())!=position:self.move(*position)
        self.raise_();self.layout_popup()
    def layout_popup(self):
        if self._progress==0.:
            self.popup.hide();return
        available=max(1,self.parentWidget().width()-66)
        width=min(self.body.sizeHint().width(),available)
        narrow=width<315
        for i,label in enumerate(self.labels):
            if i%2:label.setWordWrap(narrow)
        self.body.setFixedWidth(width);self.grid.activate()
        height=max(self.body.sizeHint().height(),self.grid.totalHeightForWidth(width))
        self.body.setFixedHeight(height);visible=round(width*self._progress)
        self.popup.setGeometry(self.x()+self.width()+6 if self.left else max(0,self.x()-6-visible),min(self.y(),max(0,self.parentWidget().height()-height-12)),visible,height)
        self.body.move(0 if self.left else visible-width,0)
        self.popup.setVisible(visible>0)
        if visible:self.popup.raise_();self.raise_()
    def reveal(self,on):
        from .interaction import reduced_motion
        self.hide_timer.stop();target=1. if on else 0.
        if reduced_motion(self):self.animation.stop();self.target=bool(on);self.set_progress(target);return
        if self.target==bool(on) and (self.animation.state()==QPropertyAnimation.State.Running or self._progress==target):return
        self.target=bool(on);self.animation.stop();self.animation.setDuration(round(180*max(.2,abs(target-self._progress))))
        self.animation.setStartValue(self._progress);self.animation.setEndValue(target);self.animation.start()
    def hide_if_outside(self):
        point=QCursor.pos()
        for widget in (self,self.popup):
            if widget.isVisible() and widget.rect().contains(widget.mapFromGlobal(point)):return
        self.reveal(False)
    def event(self,event):
        if event.type()==QEvent.Type.ToolTip:return True
        if event.type()==QEvent.Type.Enter:self.reveal(True)
        elif event.type()==QEvent.Type.Leave:self.hide_timer.start()
        elif event.type()==QEvent.Type.FocusIn and event.reason() in (Qt.FocusReason.TabFocusReason,Qt.FocusReason.BacktabFocusReason):self.reveal(True)
        elif event.type()==QEvent.Type.FocusOut:self.hide_timer.start()
        elif event.type()==QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Space):self.reveal(not self.target);return True
            if event.key()==Qt.Key.Key_Escape:self.reveal(False);self.parentWidget().setFocus();return True
        return super().event(event)
    def eventFilter(self, target, event):
        if target is self.parentWidget():
            if event.type() in (QEvent.Type.Resize,QEvent.Type.Show):self.reposition()
            elif event.type()==QEvent.Type.Leave:self.hide_timer.start()
            elif event.type()==QEvent.Type.Hide:self.animation.stop();self.hide_timer.stop();self.target=False;self.set_progress(0.)
        elif target is self.popup:
            if event.type()==QEvent.Type.Enter:self.hide_timer.stop()
            elif event.type()==QEvent.Type.Leave:self.hide_timer.start()
        return super().eventFilter(target,event)
