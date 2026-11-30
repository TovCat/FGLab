"""Periodic table of the drawing tool; the active symbol uses a persistent outline."""
import gemmi
from geometry_editor.element_names import ELEMENT_NAMES
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog,QGridLayout,QLabel,QPushButton
from .original_editor_contract import PERIODS
from . import compact_dialog as compact
from .theme_binding import style

class PeriodicTable(QDialog):
    def __init__(self,editor):
        super().__init__(editor);self.editor=editor;self.setWindowTitle('Таблица элементов')
        root,column=compact.body(self);column.setAlignment(Qt.AlignmentFlag.AlignTop)
        from PySide6.QtWidgets import QWidget
        group=QWidget();column.addWidget(group)
        layout=QGridLayout(group);layout.setContentsMargins(0,0,0,0);layout.setSpacing(2);layout.setRowMinimumHeight(8,6)
        self.elements={}
        def caption(text,r,c):
            label=QLabel(text);label.setProperty('compactMuted',True);label.setAlignment(Qt.AlignmentFlag.AlignCenter);layout.addWidget(label,r,c)
        for col in range(1,19):caption(str(col),0,col)
        rows=[*PERIODS,[],[(i,i-56) for i in range(58,72)],[(i,i-88) for i in range(90,104)]]
        for row,items in enumerate(rows,1):
            if row<=7:caption(str(row),row,0)
            elif row in (9,10):
                caption('Ce–Lu' if row==9 else 'Th–Lr',row,0)
            for number,col in items:
                symbol=gemmi.Element(number).name;b=QPushButton(symbol)
                b.setFixedSize(31,27);b.setCheckable(True);b.setAutoDefault(False)
                b.setAccessibleName(f'{ELEMENT_NAMES.get(symbol,symbol)} ({symbol}), Z = {number}');b.setToolTip(b.accessibleName())
                b.clicked.connect(lambda checked=False,s=symbol:self.choose(s));layout.addWidget(b,row,col);self.elements[symbol]=b
        self.close_button,cancel=compact.footer(self,root,apply_text='Закрыть');cancel.hide()
        self.close_button.setText('Закрыть');self.close_button.setToolTip('Закрыть таблицу элементов.')
        self.sync();compact.fit(self,672)

    def sync(self):
        symbol=self.editor.viewport.symbol
        for name,b in self.elements.items():b.setChecked(name==symbol)
        c=compact.colors(compact.preferences(self))
        for b in self.elements.values():
            style(b,f"""QPushButton {{padding:0;min-height:24px;max-height:24px;font-size:12px;background:{c['paper']};color:{c['ink']};border:1px solid {c['rule']};border-radius:5px;}}
            QPushButton:hover {{background:{c['selected']};}}
            QPushButton:checked {{background:{c['selected']};color:{c['ink']};border:2px solid {c['accent']};font-weight:650;}}
            QPushButton:focus {{border-color:{c['accent']};}}""")

    def choose(self,symbol):
        self.editor.set_drawing_element(symbol);self.accept()
