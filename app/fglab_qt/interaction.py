"""Shared shell motion and input-transparent, stable native tooltips."""
import os,time
from .event_router import subscribe,unsubscribe
from PySide6.QtCore import Qt,QObject,QEvent,QPoint,QPropertyAnimation,QEasingCurve,QTimer,QParallelAnimationGroup
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QWidget,QMenu,QApplication,QLabel,QToolTip

def reduced_motion(widget=None):
    if os.environ.get('FGLAB_REDUCED_MOTION')=='1':return True
    prefs={}
    while widget is not None:
        if hasattr(widget,'preferences'):prefs=widget.preferences
        widget=widget.parentWidget()
    if prefs.get('gui_reduced_motion',False):return True
    if os.name=='nt':
        import ctypes
        value=ctypes.c_int(1)
        if ctypes.windll.user32.SystemParametersInfoW(0x1042,0,ctypes.byref(value),0):return not value.value
    return False

def rail_should_close(rail,timer,*,pinned=False,keyboard_focus=False):
    """Retain the expanded rail through a 25-logical-pixel leave margin."""
    from PySide6.QtGui import QCursor
    if not rail.opened or not rail.isVisible() or pinned or keyboard_focus:return False
    point=rail.mapFromGlobal(QCursor.pos())
    if rail.rect().contains(point):return False
    if rail.rect().adjusted(-25,-25,25,25).contains(point):
        # There are no mouse events on the rail once the pointer reaches the
        # margin. Poll only while in that strip, with the existing leave delay.
        timer.start();return False
    return True


class ShellBody(QWidget):
    """Slide the one real navigation tree; resize scientific views only at commit."""
    def __init__(self,parent=None):
        super().__init__(parent);self.opened=True;self.target=True;self.sidebar=None
        self.animation=None
    def set_content(self,sidebar,workspace,restore=None):
        self.sidebar=sidebar;self.workspace=workspace;self.restore=restore;sidebar.setParent(self);workspace.setParent(self)
        self.animation=QPropertyAnimation(sidebar,b'pos',self);self.animation.setEasingCurve(QEasingCurve.Type.OutCubic);self.animation.finished.connect(self.finish)
        self.arrange()
        if restore:restore.hide()
    def set_open(self,on,animate=True):
        self.target=bool(on);self.animation.stop();self.sidebar.show();self.sidebar.raise_()
        if self.restore:self.restore.hide()
        if not animate or reduced_motion(self):self.finish();return
        self.animation.setDuration(210);self.animation.setStartValue(self.sidebar.pos());self.animation.setEndValue(QPoint(0 if on else -self.sidebar.width(),0));self.animation.start()
    def finish(self):
        self.opened=self.target;self.sidebar.setVisible(self.opened);self.arrange()
        if self.restore:
            self.restore.move(0,15);self.restore.setVisible(not self.opened);self.restore.raise_()
            if not self.opened and self.isVisible():self.restore.setFocus()
            elif self.isVisible() and self.sidebar.focusProxy():self.sidebar.focusProxy().setFocus()
    def arrange(self):
        if self.sidebar is None:return
        left=self.sidebar.width() if self.opened else 0
        self.workspace.setGeometry(left,0,max(1,self.width()-left),self.height())
        self.sidebar.resize(self.sidebar.width(),self.height())
        if self.animation.state()!=QPropertyAnimation.State.Running:self.sidebar.move(0 if self.opened else -self.sidebar.width(),0)
        self.sidebar.raise_()
    def resizeEvent(self,event):self.arrange();super().resizeEvent(event)

class ProjectMenu(QMenu):
    def __init__(self,owner,button):
        super().__init__(owner);self.button=button;self.suppress_until=0
        self.slide=QPropertyAnimation(self,b'pos',self);self.slide.setDuration(180);self.slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.installEventFilter(self);self.aboutToHide.connect(self.slide.stop);self.closing=False;self.after_close=None
        self.close_group=QParallelAnimationGroup(self);self.close_slide=QPropertyAnimation(self,b'pos',self.close_group);self.close_fade=QPropertyAnimation(self,b'windowOpacity',self.close_group)
        self.close_group.addAnimation(self.close_slide);self.close_group.addAnimation(self.close_fade);self.close_group.finished.connect(self.closed)
        for animation in (self.close_slide,self.close_fade):animation.setDuration(140);animation.setEasingCurve(QEasingCurve.Type.OutCubic)
    def toggle(self):
        if self.isVisible():self.dismiss();return
        if time.monotonic()<self.suppress_until:return
        self.ensurePolished();self.adjustSize();anchor=self.button.mapToGlobal(QPoint(self.button.width(),self.button.height()+7));screen=self.button.screen().availableGeometry()
        x=max(screen.left()+4,min(anchor.x()-self.sizeHint().width(),screen.right()-self.sizeHint().width()-4))
        y=anchor.y()
        if y+self.sizeHint().height()>screen.bottom():y=self.button.mapToGlobal(QPoint(0,0)).y()-self.sizeHint().height()-7
        end=QPoint(x,max(screen.top()+4,y));self.close_group.stop();self.closing=False;self.setWindowOpacity(1);self.popup(end)
        if not reduced_motion(self):self.slide.setStartValue(end-QPoint(0,8));self.slide.setEndValue(end);self.slide.start()
    def eventFilter(self,widget,event):
        if event.type()==QEvent.Type.MouseButtonPress and not self.rect().contains(event.position().toPoint()):
            p=self.button.mapFromGlobal(event.globalPosition().toPoint())
            if self.button.rect().contains(p):self.suppress_until=time.monotonic()+.3
            self.dismiss();return True
        return False
    def dismiss(self,after=None):
        if self.closing:return
        self.slide.stop();self.after_close=after;self.closing=True
        if reduced_motion(self):self.closed();return
        self.close_slide.setStartValue(self.pos());self.close_slide.setEndValue(self.pos()-QPoint(0,8));self.close_fade.setStartValue(1.);self.close_fade.setEndValue(0.)
        if QApplication.platformName() in ('offscreen','minimal'):self.close_fade.setEndValue(1.)
        self.close_group.start()
    def closed(self):
        self.hide();self.closing=False;call,self.after_close=self.after_close,None
        if call:call()
    def keyPressEvent(self,event):
        if event.key()==Qt.Key.Key_Escape:self.dismiss();return
        if event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
            action=self.activeAction()
            if action and action.isEnabled() and not action.isSeparator():self.dismiss(action.trigger);return
        super().keyPressEvent(event)
    def mouseReleaseEvent(self,event):
        action=self.actionAt(event.position().toPoint())
        if event.button()==Qt.MouseButton.LeftButton and action and action.isEnabled() and not action.isSeparator():self.dismiss(action.trigger);return
        super().mouseReleaseEvent(event)

class StableTooltips(QObject):
    """No activation, pointer capture, fade surfaces or cursor-following relayout."""
    def __init__(self,application):
        super().__init__(application);self.owner=None;self.text='';self._hiding=False
        self.tip=QLabel(None,Qt.WindowType.ToolTip|Qt.WindowType.FramelessWindowHint|Qt.WindowType.WindowTransparentForInput)
        self.tip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents);self.tip.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.tip.setWordWrap(True);self.tip.setMaximumWidth(390);self.tip.setMargin(7)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.hide)
        application.setEffectEnabled(Qt.UIEffect.UI_FadeTooltip,False);application.setEffectEnabled(Qt.UIEffect.UI_AnimateTooltip,False)
        subscribe(self,QEvent.Type.ToolTip,QEvent.Type.MouseButtonPress,QEvent.Type.KeyPress,QEvent.Type.WindowDeactivate,QEvent.Type.Hide,QEvent.Type.Leave)
    def set_theme(self,p):self.tip.setStyleSheet(f"QLabel {{color:{p['ink']};background:{p['panel']};border:1px solid {p['outline']};border-radius:6px;font-size:12px;}}")
    def hide(self):
        from shiboken6 import isValid
        if self._hiding:return
        self._hiding=True
        try:
            self.owner=None;self.text='';self.timer.stop()
            if isValid(self.tip) and self.tip.isVisible():self.tip.hide()
        finally:self._hiding=False
    def eventFilter(self,widget,event):
        kind=event.type()
        if kind!=QEvent.Type.ToolTip and self.owner is None:return False
        from shiboken6 import isValid
        if not isValid(self.tip):return False
        if kind==QEvent.Type.ToolTip and isinstance(widget,QWidget):
            text=widget.toolTip()
            if not text:self.hide();return True
            QToolTip.hideText()
            if widget is not self.owner or text!=self.text:
                self.owner=widget;self.text=text;self.tip.setText(text);self.tip.adjustSize()
                p=event.globalPos()+QPoint(12,18);bounds=widget.screen().availableGeometry()
                self.tip.move(max(bounds.left()+4,min(p.x(),bounds.right()-self.tip.width()-4)),max(bounds.top()+4,min(p.y(),bounds.bottom()-self.tip.height()-4)))
                self.tip.show();self.timer.start(12000)
            return True
        if kind in (QEvent.Type.MouseButtonPress,QEvent.Type.KeyPress,QEvent.Type.WindowDeactivate) and widget is not self.tip:self.hide()
        elif widget is self.owner and kind in (QEvent.Type.Hide,QEvent.Type.Leave):
            if kind==QEvent.Type.Hide or not widget.rect().contains(widget.mapFromGlobal(QCursor.pos())):self.hide()
        return False

def install_tooltips(application,p):
    controller=getattr(application,'_stable_tooltips',None)
    if controller is None:controller=StableTooltips(application);application._stable_tooltips=controller
    controller.set_theme(p)
