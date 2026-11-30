"""Application colour picker; no changes reach callers until the user accepts."""
import re
from PySide6.QtCore import Qt,QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QSlider,QSpinBox,QPushButton,QLineEdit
from . import compact_dialog as compact

class ColorPicker(QDialog):
    swatches=('#ffffff','#87949a','#344957','#161e25','#176e79','#228e76','#436db1','#6657a8',
              '#ab4b8a','#cf4251','#ed745d','#dda346','#d5ba63','#aed3cc','#94bde3','#e9b9c1')

    def __init__(self,initial=None,parent=None,title='Выбор цвета'):
        super().__init__(parent);self.setWindowTitle(title)
        start=QColor(initial) if initial is not None else QColor('#ffffff')
        if not start.isValid():start=QColor('#ffffff')
        root=QVBoxLayout(self);root.setContentsMargins(16,14,16,14);root.setSpacing(9)
        row=QHBoxLayout();self.original=QPushButton(start.name().upper());self.original.setToolTip('Вернуть исходный цвет');self.original.clicked.connect(lambda:self.sync(start));row.addWidget(self.original)
        self.preview=QLabel();self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter);row.addWidget(self.preview,1);root.addLayout(row)
        grid=QGridLayout();grid.setSpacing(4);root.addLayout(grid)
        for i,hexcode in enumerate(self.swatches):
            button=QPushButton();button.setFixedSize(34,25);button.setAccessibleName(hexcode);button.setToolTip(hexcode.upper());self.chip(button,QColor(hexcode))
            button.clicked.connect(lambda _,h=hexcode:self.sync(QColor(h)));grid.addWidget(button,i//8,i%8)
        self.channels=[]
        for name in ('R','G','B'):
            row=QHBoxLayout();row.addWidget(QLabel(name));slider=QSlider(Qt.Orientation.Horizontal);spin=QSpinBox()
            for w in (slider,spin):w.setRange(0,255);w.setAccessibleName(name);row.addWidget(w)
            self.channels.append((slider,spin));channel=len(self.channels)-1
            for w in (slider,spin):w.valueChanged.connect(lambda value,k=channel:self.channel(k,value))
            root.addLayout(row)
        row=QHBoxLayout();row.addWidget(QLabel('HEX'));self.hex=QLineEdit();self.hex.setAccessibleName('HEX');self.hex.setMaxLength(7);self.hex.textEdited.connect(self.edited);row.addWidget(self.hex);root.addLayout(row)
        row=QHBoxLayout();row.addStretch();cancel=QPushButton('Отмена');cancel.clicked.connect(self.reject);row.addWidget(cancel);self.ok=QPushButton('Применить');self.ok.setDefault(True);self.ok.clicked.connect(self.accept);row.addWidget(self.ok);root.addLayout(row)
        compact.skin(self);self.chip(self.original,start);self.sync(start)

    @staticmethod
    def chip(widget,color):
        # Contrast on the actual swatch, independent of the shell theme.
        rgb=[x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4 for x in color.getRgbF()[:3]]
        ink='#111111' if sum(x*y for x,y in zip(rgb,(.2126,.7152,.0722)))>.20 else '#ffffff'
        rule=f'background:{color.name()};color:{ink};border:1px solid #74858b;border-radius:5px;padding:3px;'
        if isinstance(widget,QPushButton):
            widget.setStyleSheet(f'QPushButton {{{rule}}} QPushButton:hover,QPushButton:focus {{border:2px solid {ink};}} QPushButton:pressed {{border:3px solid {ink};}}')
        else:widget.setStyleSheet(rule)
    def edited(self,text):
        valid=bool(re.fullmatch(r'#?[0-9a-fA-F]{6}',text));self.ok.setEnabled(valid)
        if valid:self.sync(QColor('#'+text.lstrip('#')),write_hex=False)
    def channel(self,k,value):
        parts=list(self.value.getRgb()[:3]);parts[k]=value;self.sync(QColor(*parts))
    def sync(self,color,write_hex=True):
        self.value=QColor(color)
        for pair,value in zip(self.channels,color.getRgb()[:3]):
            for w in pair:
                with QSignalBlocker(w):w.setValue(value)
        if write_hex:self.hex.setText(color.name().upper())
        self.preview.setText(color.name().upper());self.chip(self.preview,color);self.ok.setEnabled(True)
    @classmethod
    def getColor(cls,initial=None,parent=None,title='Выбор цвета'):
        dialog=cls(initial,parent,title)
        try:return dialog.value if dialog.exec()==QDialog.DialogCode.Accepted else QColor()
        finally:dialog.deleteLater()
