"""Text entry for numeric fields without mouse-wheel steps or arrow buttons."""
from PySide6.QtCore import QEvent,QObject
from PySide6.QtWidgets import QAbstractSpinBox


class _IgnoreWheel(QObject):
    def eventFilter(self,widget,event):
        if event.type()==QEvent.Type.Wheel:
            event.ignore()  # a surrounding scroll area may still scroll
            return True
        return False


def plain_number(widget):
    if not hasattr(widget,'_ignore_wheel'):
        widget._ignore_wheel=_IgnoreWheel(widget)
        widget.installEventFilter(widget._ignore_wheel)
    widget.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    widget.setProperty('plainNumber',True)
    return widget
