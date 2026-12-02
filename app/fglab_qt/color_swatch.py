"""Shared color preview for charge and surface scales."""
from PySide6.QtGui import QColor
from fglab_core.gui_themes import readable


def set_swatch(button,value):
    color=QColor(value).name()
    ink=readable('#ffffff',color)
    button.setText(color.upper())
    button.setStyleSheet(f'''
        QPushButton {{background:{color};color:{ink};border:1px solid {ink};border-radius:4px;padding:0 6px;}}
        QPushButton:hover,QPushButton:focus {{border:2px solid {ink};}}
    ''')
