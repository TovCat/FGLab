"""Compact history list with stable result identifiers."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QHBoxLayout,QLabel,QPushButton,QVBoxLayout
from .auxiliary_dialog import present
from .record_table import RecordTable


def select_history(owner,title,columns,rows,*,external=False,note='',extra=None):
    dialog=QDialog(owner);dialog.setWindowTitle(title)
    layout=QVBoxLayout(dialog)
    if note:
        hint=QLabel(note);hint.setWordWrap(True);layout.addWidget(hint)
    table=RecordTable(dialog,columns)
    for index,row in enumerate(rows):
        key=table.add_record(str(index),row)
        for j,text in enumerate(row,1):table.records[key].setToolTip(j,str(text))
    table.header().setStretchLastSection(True)
    layout.addWidget(table,1)
    row=QHBoxLayout();layout.addLayout(row)
    def choose(key):
        dialog.selection=key;dialog.accept()
    dialog.selection=None
    if external:
        b=QPushButton('Открыть папку…');b.clicked.connect(lambda:choose('external'));row.addWidget(b)
    if extra:
        b=QPushButton(extra);b.clicked.connect(lambda:choose('extra'));row.addWidget(b)
    row.addStretch()
    cancel=QPushButton('Отмена');cancel.clicked.connect(dialog.reject);row.addWidget(cancel)
    apply=QPushButton('Открыть');apply.setEnabled(False);row.addWidget(apply)
    table.recordSelected.connect(lambda keys:apply.setEnabled(bool(keys)))
    table.recordActivated.connect(lambda key:choose(int(key)))
    apply.clicked.connect(lambda:choose(int(table.selected_keys()[0])) if table.selected_keys() else None)
    present(dialog,(760,365),primary=apply)
    try:dialog.exec();return dialog.selection
    finally:dialog.deleteLater()
