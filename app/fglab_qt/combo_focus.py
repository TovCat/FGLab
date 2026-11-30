from PySide6.QtCore import QEvent,QObject,Qt

class FocusInput(QObject):
    def eventFilter(self,combo,event):
        kind=event.type()
        if kind==QEvent.Type.FocusIn and event.reason() in (Qt.FocusReason.TabFocusReason,Qt.FocusReason.BacktabFocusReason):keyboard=True
        elif kind==QEvent.Type.KeyPress:keyboard=True
        elif kind==QEvent.Type.MouseButtonPress:keyboard=False
        else:return False
        if keyboard!=bool(combo.property('keyboardFocus')):
            combo.setProperty('keyboardFocus',keyboard)
            combo.style().unpolish(combo);combo.style().polish(combo);combo.update()
        return False
