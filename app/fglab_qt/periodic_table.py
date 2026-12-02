"""Periodic table of the drawing tool; the active symbol uses a persistent outline."""
import gemmi
from geometry_editor.element_names import ELEMENT_NAMES
from PySide6.QtCore import Qt,Signal
from PySide6.QtGui import QPainter,QColor
from PySide6.QtWidgets import QDialog,QGridLayout,QLabel,QPushButton,QStyle,QStylePainter,QStyleOptionButton
from .original_editor_contract import PERIODS
from fglab_core.preferences import MAX_QUICK_ELEMENTS,DEFAULT_QUICK_ELEMENTS
from . import compact_dialog as compact
from .theme_binding import style

class ElementTile(QPushButton):
    pinRequested=Signal()
    pinned=False
    _pin_pressed=False
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.RightButton:
            self._pin_pressed=True;event.accept();return
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        if event.button()==Qt.MouseButton.RightButton:
            if self._pin_pressed and self.rect().contains(event.position().toPoint()):self.pinRequested.emit()
            self._pin_pressed=False;event.accept();return
        super().mouseReleaseEvent(event)
    def paintEvent(self,event):
        if not self.pinned:return super().paintEvent(event)
        opt=QStyleOptionButton();self.initStyleOption(opt);opt.text=''
        painter=QStylePainter(self);painter.drawControl(QStyle.ControlElement.CE_PushButton,opt)
        font=self.font();painter.setPen(opt.palette.buttonText().color());painter.setFont(font)
        painter.drawText(self.rect().adjusted(0,7,0,1),Qt.AlignmentFlag.AlignCenter,self.text())
        font.setPixelSize(8);painter.setFont(font);painter.setPen(QColor(self.star_ink))
        painter.drawText(self.rect().adjusted(0,1,0,0),Qt.AlignmentFlag.AlignHCenter|Qt.AlignmentFlag.AlignTop,'★')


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
                symbol=gemmi.Element(number).name;b=ElementTile(symbol)
                b.setFixedSize(31,28);b.setCheckable(True);b.setAutoDefault(False)
                b.setAccessibleName(f'{ELEMENT_NAMES.get(symbol,symbol)} ({symbol}), Z = {number}');b.setToolTip(b.accessibleName())
                b.setProperty('symbol',symbol);b.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
                b.pinRequested.connect(lambda s=symbol:self.pin(s))
                b.clicked.connect(lambda checked=False,s=symbol:self.choose(s));layout.addWidget(b,row,col);self.elements[symbol]=b
        self.close_button,cancel=compact.footer(self,root,apply_text='Закрыть');cancel.hide()
        bar=self.compact_footer.layout()
        self.reset_button=QPushButton('По умолчанию');self.reset_button.setAutoDefault(False)
        self.reset_button.setToolTip('Вернуть стандартный набор элементов на быстром доступе.')
        self.reset_button.clicked.connect(self.editor.reset_quick_elements);bar.insertWidget(0,self.reset_button)
        self.counter=QLabel();self.counter.setProperty('compactMuted',True);bar.insertWidget(1,self.counter)
        self.close_button.setText('Закрыть');self.close_button.setToolTip('Закрыть таблицу элементов.')
        self.sync();compact.fit(self,672)

    def sync(self):
        symbol=self.editor.viewport.symbol;count=len(self.editor.quick_elements)
        self.counter.setText(f'{count} / {MAX_QUICK_ELEMENTS} на панели')
        self.reset_button.setEnabled(tuple(self.editor.quick_elements)!=DEFAULT_QUICK_ELEMENTS)
        c=compact.colors(compact.preferences(self))
        for name,b in self.elements.items():
            pinned=name in self.editor.quick_elements
            b.pinned=pinned;b.star_ink=c['ink'];b.setChecked(name==symbol);b.update()
            b.setToolTip(b.accessibleName()+' · ПКМ: '+('убрать из панели' if pinned else 'панель заполнена' if count>=MAX_QUICK_ELEMENTS else 'добавить на панель'))
        if getattr(self,'_tile_theme',None)==c:return
        self._tile_theme=c
        for b in self.elements.values():
            style(b,f"""QPushButton {{padding:0;min-height:24px;max-height:24px;font-size:12px;background:{c['paper']};color:{c['ink']};border:1px solid {c['rule']};border-radius:5px;}}
            QPushButton:hover {{background:{c['selected']};}}
            QPushButton:checked {{background:{c['selected']};color:{c['ink']};border:2px solid {c['accent']};font-weight:650;}}
            QPushButton:focus {{border-color:{c['accent']};}}""")

    def pin(self,symbol):
        if symbol not in self.editor.quick_elements and len(self.editor.quick_elements)>=MAX_QUICK_ELEMENTS:
            self.counter.setText(f'Лимит: {MAX_QUICK_ELEMENTS}')
            return
        if self.editor.toggle_quick_element(symbol):self.sync()

    def choose(self,symbol):
        self.editor.set_drawing_element(symbol);self.accept()
