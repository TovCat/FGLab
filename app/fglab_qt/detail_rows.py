"""Small named data rows for the workbench inspectors and run summaries."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFormLayout,QLabel,QWidget


class DetailRows(QWidget):
    def __init__(self,keys,parent=None):
        super().__init__(parent)
        form=QFormLayout(self)
        form.setContentsMargins(0,0,0,0);form.setHorizontalSpacing(9);form.setVerticalSpacing(4)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.rows={}
        for name in keys:
            label=QLabel(name);value=QLabel()
            value.setTextFormat(Qt.TextFormat.PlainText);value.setWordWrap(True);value.setMinimumWidth(0)
            form.addRow(label,value);self.rows[name]=label,value

    def update_values(self,values):
        for name,(label,value) in self.rows.items():
            text=str(values.get(name,''))
            value.setText(text);value.setToolTip(text)
            label.setVisible(bool(text));value.setVisible(bool(text))

    def clear(self):self.update_values({})

    def text(self):
        return '\n'.join(f'{name}: {value.text()}' for name,(_,value) in self.rows.items() if value.text())
