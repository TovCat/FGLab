"""Source Tk viewport toolbar geometry and colors, painted with Qt vectors."""
import numpy as np
from PySide6.QtCore import Qt,QTimer,Property,QPropertyAnimation,QEasingCurve,QEvent,QRectF,QSize,QPointF
from PySide6.QtGui import QPainter,QPainterPath,QColor,QPen,QCursor,QFont
from PySide6.QtWidgets import QWidget,QHBoxLayout,QToolButton,QMenu,QApplication
from fglab_core.camera import Camera
from .icons import icon

def corner_path(rect,radii):
    x,y,w,h=rect.x(),rect.y(),rect.width(),rect.height();tl,tr,br,bl=radii;p=QPainterPath();p.moveTo(x+tl,y);p.lineTo(x+w-tr,y);p.quadTo(x+w,y,x+w,y+tr);p.lineTo(x+w,y+h-br);p.quadTo(x+w,y+h,x+w-br,y+h);p.lineTo(x+bl,y+h);p.quadTo(x,y+h,x,y+h-bl);p.lineTo(x,y+tl);p.quadTo(x,y,x+tl,y);p.closeSubpath();return p

class ToolbarPaper(QWidget):
    def __init__(self,parent,grip=False,*,outlined=False):super().__init__(parent);self.grip=grip;self.outlined=outlined;self.groups=[];QHBoxLayout(self).setContentsMargins(0,0,0,0)
    def paintEvent(self,event):
        p=QPainter(self)
        if self.outlined:p.fillRect(self.rect(),QColor('#FFFFFF'))
        p.setRenderHint(QPainter.RenderHint.Antialiasing);p.setBrush(QColor('#FFFFFF'))
        p.setPen(QPen(QColor('#DCE5E3'),1) if self.outlined else Qt.PenStyle.NoPen);p.drawPath(corner_path(QRectF(.5,.5,self.width()-1,self.height()-1),(0,12,0 if self.grip else 12,14 if self.grip else 12)))
        p.setBrush(QColor('#FDFEFE'));p.setPen(QPen(QColor('#DFE6E5'),1))
        for rect in self.groups:p.drawRoundedRect(QRectF(*rect),10,10)

class SceneButton(QToolButton):
    def paintEvent(self,event):
        super().paintEvent(event)
        if self.property('caret'):
            p=QPainter(self);color='#A0ADAE' if not self.isEnabled() else '#446069';icon('mol_caret',color,12,self.devicePixelRatioF()).paint(p,self.width()-11,24,7,7)

class AxesOverlay(QWidget):
    """World orientation, fixed to the canvas; independent of data and zoom."""
    def __init__(self,viewport):
        super().__init__(viewport);self.viewport=viewport
        self.setFixedSize(86,86);self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()
    def reposition(self):
        self.move(12,max(0,self.viewport.height()-self.height()-12))
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor('#DCE5E3'),1));p.setBrush(QColor('#FDFEFE'));p.drawRoundedRect(QRectF(0.5,.5,85,85),9,9)
        r=self.viewport.camera.rotation();origin=QPointF(43,43);font=QFont(p.font());font.setPixelSize(12);font.setBold(True);p.setFont(font)
        occupied=[]
        for i in sorted(range(3),key=lambda j:r[2,j]):
            x,y=r[0,i],-r[1,i];tip=origin+QPointF(25*x,25*y);ink=QColor(('#B73045','#08704F','#235CA5')[i])
            p.setPen(QPen(ink,2));p.drawLine(origin,tip);p.setBrush(ink);p.drawEllipse(tip,2.5,2.5)
            positions=[origin+QPointF(33*x,33*y),QPointF(44,10),QPointF(72,18),QPointF(14,68),QPointF(70,71)]
            label=next((v for v in positions if all(abs(v.x()-q.x())>13 or abs(v.y()-q.y())>13 for q in [origin,*occupied])),positions[-1])
            occupied.append(label);p.setPen(ink);p.drawText(QRectF(label.x()-7,label.y()-8,14,16),Qt.AlignmentFlag.AlignCenter,'XYZ'[i])

class FloatingViewToolbar(QWidget):
    def __init__(self,viewport):
        super().__init__(viewport);self.viewport=viewport;self._progress=0.;self.target=False;self._layout_size=None;self.setMouseTracking(True);self.body=ToolbarPaper(self);self.buttons={};self.menu=QMenu(self)
        for title,value in [('Вдоль X/a','x'),('Вдоль Y/b','y'),('Вдоль Z/c','z'),('Вдоль −X/−a','-x'),('Вдоль −Y/−b','-y'),('Вдоль −Z/−c','-z')]:self.menu.addAction(title,lambda checked=False,v=value:self.set_view(v))
        self.actions=[('fit','Центрировать (F)',viewport.fit_scene),('view','Вид',self.show_menu),('axes','Показать оси',self.axes),('render','Отрисовка',lambda:getattr(viewport,'drawing_requested',lambda:None)()),('number','Нумерация атомов',self.numbers),('png','Экспорт в PNG',lambda:getattr(viewport,'export_requested',lambda:None)())]
        for key,title,call in self.actions:
            b=SceneButton(self.body);b.setObjectName('scene_'+key);b.setToolTip(title);b.setFocusPolicy(Qt.FocusPolicy.StrongFocus);b.setProperty('sceneTool',True);b.setProperty('caret',key in ('view','render'));b.clicked.connect(call);b.installEventFilter(self);self.buttons[key]=b
        self.axes_overlay=AxesOverlay(viewport)
        self.buttons['axes'].setCheckable(True);self.buttons['axes'].toggled.connect(self.refresh_icons)
        viewport.framePrepared.connect(self.axes_overlay.update)
        self.buttons['number'].setCheckable(True);self.buttons['number'].setChecked(viewport.numbering);self.buttons['number'].toggled.connect(self.refresh_icons)
        if hasattr(viewport,'numberingChanged'):viewport.numberingChanged.connect(self.sync_numbering)
        self.grip_paper=ToolbarPaper(self,True);self.grip_paper.setFixedSize(44,40);self.grip=QToolButton(self.grip_paper);self.grip.setGeometry(0,0,44,40);self.grip.setIcon(icon('mol_toolbar','#50656B',18,self.devicePixelRatioF()));self.grip.setIconSize(QSize(18,18));self.grip.setToolTip('Показать инструменты холста');self.grip.setStyleSheet('QToolButton {background:transparent;border:0;padding:0;} QToolButton:focus {background:#EAF1F2;border:0;}');self.grip.clicked.connect(self.open_grip);self.grip.installEventFilter(self);self.overflow=QMenu(self);self.overflow_actions={}
        for key,title,call in self.actions:
            action=self.overflow.addAction(title);self.overflow_actions[key]=action
            if key=='number':action.setCheckable(True);action.triggered.connect(lambda checked:(self.buttons['number'].setChecked(checked),self.numbers()))
            elif key=='axes':action.setCheckable(True);action.triggered.connect(lambda checked:(self.buttons['axes'].setChecked(checked),self.axes()))
            elif key=='view':action.setMenu(self.menu)
            else:action.triggered.connect(call)
        self.animation=QPropertyAnimation(self,b'progress',self);curve=QEasingCurve(QEasingCurve.Type.BezierSpline);curve.addCubicBezierSegment(QPointF(1/3,0),QPointF(2/3,1),QPointF(1,1));self.animation.setEasingCurve(curve)
        self.hide_timer=QTimer(self);self.hide_timer.setSingleShot(True);self.hide_timer.setInterval(90);self.hide_timer.timeout.connect(self.hide_if_outside);viewport.installEventFilter(self)
        self.keyboard_focus=False
        self.menu.aboutToHide.connect(self.defer_hide);self.overflow.aboutToHide.connect(self.defer_hide);self.refresh_icons();self.reposition();self.show();self.raise_();self.set_theme(__import__('fglab_core.gui_themes',fromlist=['palette']).palette(viewport.preferences))
    def get_progress(self):return self._progress
    def set_progress(self,value):self._progress=value;self.reposition()
    progress=Property(float,get_progress,set_progress)
    def sync_numbering(self,on):
        self.buttons['number'].setChecked(on);self.overflow_actions['number'].setChecked(on)
    def refresh_icons(self,*args):
        for key,b in self.buttons.items():
            checked=key in ('number','axes') and b.isChecked();ink='#2F5A86' if key=='fit' else '#1D6758' if checked else '#446069';ink=ink if b.isEnabled() else '#A0ADAE';b.setIcon(icon('mol_'+key,ink,17,self.devicePixelRatioF()));b.setIconSize(QSize(17,17))
    def reposition(self):
        available=max(44,self.viewport.width()-24);tiny=available<240;content=min(292,available);self.axes_overlay.reposition()
        if content!=self._layout_size:
            self._layout_size=content;ratio=content/292;self.body.setFixedSize(content,62);boxes=[];groups=[];x=9
            for count in (2,2,2):
                width=10+count*34+(count-1)*6;left=round(x*ratio);right=round((x+width)*ratio);groups.append((left,9,right-left,44))
                for j in range(count):
                    a=round((x+5+j*40)*ratio);b=round((x+39+j*40)*ratio);boxes.append((a,14,b-a,34))
                x+=width+8
            for button,box in zip(self.buttons.values(),boxes):button.setGeometry(*box)
            self.body.groups=groups;self.body.update()
        target=44 if tiny else content;width=round(44+(target-44)*self._progress);height=40 if tiny else round(40+22*self._progress);self.setGeometry(self.viewport.width()-12-width,12 if self._progress==0 else round(12-6*(1-self._progress)),width,height);self.body.move(width-content,0);self.grip_paper.move(max(0,width-44),0);self.grip_paper.setVisible(tiny or self._progress==0);self.body.setVisible(not tiny and self._progress>0);self.raise_()
        help_button=getattr(self.viewport,'gesture_help',None)
        if help_button is not None:
            help_button.top=81;help_button.reposition()
    def open_grip(self):
        if self.viewport.width()-24>=240:self.reveal(True);return
        for key,action in self.overflow_actions.items():action.setEnabled(self.buttons[key].isEnabled());action.setChecked(self.buttons[key].isChecked()) if action.isCheckable() else None
        self.overflow.popup(self.grip.mapToGlobal(self.grip.rect().bottomLeft()))
    def reveal(self,on):
        self.hide_timer.stop();target=1. if on else 0.
        from .interaction import reduced_motion
        if reduced_motion(self):
            self.animation.stop();self.target=bool(on);self.set_progress(target);return
        if bool(on)==self.target and (self.animation.state()==QPropertyAnimation.State.Running or abs(self._progress-target)<1e-5):return
        self.target=bool(on);self.animation.stop();self.animation.setDuration(round(220*max(.2,abs(target-self._progress))));self.animation.setStartValue(self._progress);self.animation.setEndValue(target);self.animation.start()
    def defer_hide(self):
        if not self.hide_timer.isActive():self.hide_timer.start()
    def hide_if_outside(self):
        focus=QApplication.focusWidget()
        if self.menu.isVisible() or self.overflow.isVisible():return
        point=QCursor.pos()
        if self.rect().contains(self.mapFromGlobal(point)):return
        if self.keyboard_focus and focus is not None and self.isAncestorOf(focus) and self.viewport.rect().contains(self.viewport.mapFromGlobal(point)):return
        self.keyboard_focus=False
        self.reveal(False)
    def eventFilter(self,watched,event):
        if watched is self.viewport:
            if event.type()==QEvent.Type.Resize:self.reposition()
            elif event.type()==QEvent.Type.Leave:
                if not self.viewport.rect().contains(self.viewport.mapFromGlobal(QCursor.pos())):self.keyboard_focus=False
                self.defer_hide()
            elif event.type()==QEvent.Type.Hide:self.animation.stop();self.hide_timer.stop();self._progress=0.;self.target=False;self.keyboard_focus=False;self.reposition()
        elif event.type()==QEvent.Type.FocusIn:
            self.keyboard_focus=event.reason() in (Qt.FocusReason.TabFocusReason,Qt.FocusReason.BacktabFocusReason,Qt.FocusReason.ShortcutFocusReason)
            self.reveal(True)
        elif event.type()==QEvent.Type.EnabledChange:self.refresh_icons()
        elif event.type()==QEvent.Type.FocusOut:self.defer_hide()
        elif event.type()==QEvent.Type.KeyPress:
            if event.key()==Qt.Key.Key_Escape:self.keyboard_focus=False;self.viewport.setFocus();self.reveal(False);return True
            if event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right):
                buttons=list(self.buttons.values());index=buttons.index(watched) if watched in buttons else -1;buttons[(index+(1 if event.key()==Qt.Key.Key_Right else -1))%len(buttons)].setFocus(Qt.FocusReason.TabFocusReason);return True
        return super().eventFilter(watched,event)
    def enterEvent(self,event):self.reveal(True);super().enterEvent(event)
    def leaveEvent(self,event):self.defer_hide();super().leaveEvent(event)
    def follow_cursor(self,point):
        if point.x()>=self.viewport.width()-70 and point.y()<=52:self.reveal(True)
        elif self._progress and not self.geometry().adjusted(-5,-5,5,6).contains(point.toPoint()):self.defer_hide()
    def show_menu(self):self.menu.popup(self.buttons['view'].mapToGlobal(self.buttons['view'].rect().bottomLeft()))
    def set_view(self,axis):
        camera=self.viewport.camera
        if axis=='home':camera.orientation=Camera().orientation.copy();self.viewport.fit_scene()
        else:
            cell=getattr(self.viewport,'crystal_cell',None);basis=np.asarray(cell) if cell is not None else np.eye(3);index='xyz'.index(axis[-1]);direction=basis[index]*(-1 if axis.startswith('-') else 1);up=basis[1] if index==2 else basis[2];camera.look_along(direction,up);self.viewport.prepare()
    def axes(self):
        visible=self.buttons['axes'].isChecked();self.axes_overlay.setVisible(visible)
        if visible:self.axes_overlay.raise_();self.axes_overlay.update();self.raise_()
    def numbers(self):self.viewport.numbering=self.buttons['number'].isChecked();self.viewport.prepare()
    def set_theme(self,p):
        # This is the white scientific-canvas toolbar from Tk in every GUI theme.
        from .theme_binding import style,style_roles
        style(self,"QToolButton[sceneTool=true] {background:transparent;border:0;outline:0;border-radius:7px;padding:0;} QToolButton#scene_fit {background:#ECF4FF;} QToolButton[sceneTool=true]:hover,QToolButton[sceneTool=true]:focus {background:#EEF4F2;} QToolButton[sceneTool=true]:pressed {background:#DCE9E4;} QToolButton[sceneTool=true]:checked {background:#DAEFE7;}");self.refresh_icons()
        for key,action in self.overflow_actions.items():action.setIcon(icon('mol_'+key,p['ink'],17,self.devicePixelRatioF()))
