"""Canvas shortcuts independent of the active Latin/Russian keyboard layout.

Intercept ShortcutOverride before Qt's layout-specific QShortcut resolver. Text
editors, including inline atom labels and combobox popups, keep their own keys.
"""
import sys
from .event_router import subscribe,unsubscribe
from PySide6.QtCore import QObject,QEvent,Qt
from PySide6.QtWidgets import QApplication,QWidget,QLineEdit,QTextEdit,QPlainTextEdit,QAbstractSpinBox,QComboBox

_RUSSIAN=dict(zip('йцукенгшщзхъфывапролджэячсмитьбюё','qwertyuiop[]asdfghjkl;\'zxcvbnm,.`'))

def physical_key(event):
    # Qt on Windows exposes VK_A..VK_Z regardless of the active layout. This
    # also handles Ctrl events whose text contains a control character.
    virtual=event.nativeVirtualKey()
    if sys.platform=='win32' and 65<=virtual<=90:return chr(virtual)
    for value in (event.text(),chr(event.key()) if 32<=event.key()<=0x10ffff else ''):
        value=_RUSSIAN.get(value.casefold(),value.casefold())
        if len(value)==1 and value.isascii() and value.isalnum():return value.upper()
    return ''

class CanvasShortcuts(QObject):
    def __init__(self,canvas,control,plain=None,scope=None,*,global_control=None):
        super().__init__(canvas);self.canvas=canvas;self.scope=scope or canvas;self.control=control;self.plain=plain or {};self.global_control=global_control
        subscribe(self,QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress)
    def eventFilter(self,widget,event):
        if event.type() not in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress):return False
        if not isinstance(widget,QWidget) or not (widget is self.scope or self.scope.isAncestorOf(widget)):return False
        modifiers=event.modifiers()
        if modifiers&(Qt.KeyboardModifier.AltModifier|Qt.KeyboardModifier.MetaModifier):return False
        control=bool(modifiers&Qt.KeyboardModifier.ControlModifier)
        key=physical_key(event)
        ancestor=widget
        while ancestor is not self.scope:
            if ancestor.isWindow():return False
            if isinstance(ancestor,(QLineEdit,QTextEdit,QPlainTextEdit,QAbstractSpinBox,QComboBox)):
                if not control or not self.global_control or key not in self.global_control:return False
            ancestor=ancestor.parentWidget()
        bindings=self.control if control else self.plain
        if self.global_control is not None:
            callback=bindings.get((key,True) if control and modifiers&Qt.KeyboardModifier.ShiftModifier else key)
        else:
            callback=bindings.get(event.key()) or bindings.get(key)
            if callback is None and not control and event.text() in ("+","-","."):callback=bindings.get(ord(event.text()))
        if callback is None:return False
        event.accept()
        if event.type()==QEvent.Type.KeyPress:callback()
        return True
