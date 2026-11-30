"""Themed Qt messages, including on Windows with light native system dialogs."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication,QMessageBox as QtMessageBox
from fglab_core.gui_themes import palette

class MessageBox(QtMessageBox):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        # Per-message choice: file and colour dialogs retain their native APIs.
        self.setOption(QtMessageBox.Option.DontUseNativeDialog,True)
        self.apply_theme()
    def apply_theme(self):
        app=QApplication.instance();skin=getattr(app,'_fglab_control_skin',None);p=skin.colors if skin and skin.colors else palette()
        self.setStyleSheet(f'''QMessageBox {{background:{p['toolbar']};color:{p['ink']};}} QMessageBox QLabel {{background:transparent;color:{p['ink']};}} QMessageBox QTextEdit {{background:{p['raised']};color:{p['ink']};border:1px solid {p['outline']};}} QMessageBox QPushButton {{background:{p['raised']};color:{p['ink']};border:1px solid {p['outline']};border-radius:6px;padding:6px 14px;min-width:70px;}} QMessageBox QPushButton:hover {{background:{p['hover']};}} QMessageBox QPushButton:focus {{border-color:{p['accent']};}}''')
    @classmethod
    def _show(cls,icon,parent,title,text,buttons,defaultButton):
        box=cls(parent);box.setWindowTitle(str(title));box.setIcon(icon);box.setText(str(text));box.setStandardButtons(buttons)
        if defaultButton!=cls.StandardButton.NoButton:box.setDefaultButton(defaultButton)
        return cls.StandardButton(box.exec())
    @classmethod
    def warning(cls,parent,title,text,buttons=QtMessageBox.StandardButton.Ok,defaultButton=QtMessageBox.StandardButton.NoButton):return cls._show(cls.Icon.Warning,parent,title,text,buttons,defaultButton)
    @classmethod
    def critical(cls,parent,title,text,buttons=QtMessageBox.StandardButton.Ok,defaultButton=QtMessageBox.StandardButton.NoButton):return cls._show(cls.Icon.Critical,parent,title,text,buttons,defaultButton)
    @classmethod
    def information(cls,parent,title,text,buttons=QtMessageBox.StandardButton.Ok,defaultButton=QtMessageBox.StandardButton.NoButton):return cls._show(cls.Icon.Information,parent,title,text,buttons,defaultButton)
    @classmethod
    def question(cls,parent,title,text,buttons=QtMessageBox.StandardButton.Yes|QtMessageBox.StandardButton.No,defaultButton=QtMessageBox.StandardButton.NoButton):return cls._show(cls.Icon.Question,parent,title,text,buttons,defaultButton)
