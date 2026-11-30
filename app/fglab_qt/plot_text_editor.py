"""Small Qt typography editor opened next to a plotted text artist."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QFont, QFontMetrics, QPalette, QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QFontComboBox,
    QHBoxLayout, QLabel, QMenu, QStyle, QStyleOptionViewItem, QStyledItemDelegate, QTextEdit, QToolButton, QVBoxLayout)

ALIGN = QTextCharFormat.VerticalAlignment
SCRIPT = {'sub': ALIGN.AlignSubScript, 'super': ALIGN.AlignSuperScript}


class FontPreview(QStyledItemDelegate):
    def sizeHint(self,option,index):
        size=super().sizeHint(option,index)
        size.setWidth(max(300,size.width()))
        return size

    def paint(self,painter,option,index):
        row=QStyleOptionViewItem(option)
        self.initStyleOption(row,index)
        family=row.text
        row.font=option.font
        row.fontMetrics=QFontMetrics(row.font)
        left=round(row.rect.width()*.59)
        row.text=row.fontMetrics.elidedText(family,Qt.TextElideMode.ElideRight,max(1,left-7))
        row.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem,row,painter,row.widget)
        sample=QRect(row.rect.x()+left,row.rect.y(),row.rect.width()-left,row.rect.height())
        role=QPalette.ColorRole.HighlightedText if row.state&QStyle.StateFlag.State_Selected else QPalette.ColorRole.Text
        painter.save()
        painter.setClipRect(sample)
        sample_font=QFont(option.font)
        sample_font.setFamily(family)
        painter.setFont(sample_font)
        painter.setPen(row.palette.color(role))
        painter.drawText(sample,Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,'Abc Яя 123')
        painter.restore()


class PlotTextEditor(QDialog):
    def __init__(self,parent,text,family,size,scripts):
        super().__init__(parent,Qt.WindowType.Tool)
        self.setWindowTitle('Текст на графике')
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        layout=QVBoxLayout(self)
        row=QHBoxLayout()
        layout.addLayout(row)
        self.family=family
        self.fonts=QFontComboBox()
        self.fonts.setAccessibleName('Шрифт')
        self.fonts.setToolTip('Установленные шрифты. Образец справа показан своим шрифтом.')
        self.fonts.setItemDelegate(FontPreview(self.fonts))
        self.fonts.setCurrentFont(QFont(family))
        self.fonts.setMinimumWidth(156)
        self.fonts.view().setMinimumWidth(330)
        row.addWidget(self.fonts,1)
        self.size=QDoubleSpinBox()
        self.size.setAccessibleName('Размер шрифта в пунктах')
        self.size.setRange(min(1,size),max(144,size))
        self.size.setDecimals(2)
        self.size.setValue(size)
        self.points=size
        self.size.setSuffix(' пт')
        row.addWidget(self.size)
        self.input=QTextEdit()
        self.input.setAcceptRichText(False)
        self.input.setAccessibleName('Текст надписи')
        self.input.setPlainText(text)
        self.input.setFixedHeight(80)
        self.input.setTabChangesFocus(True)
        self.tools={}
        for glyph,caption,callback in (
            ('A−','Уменьшить шрифт',lambda:self.size.stepDown()),
            ('A+','Увеличить шрифт',lambda:self.size.stepUp()),
            ('x₂','Подстрочный',lambda:self.toggle_script('sub')),
            ('x²','Надстрочный',lambda:self.toggle_script('super'))):
            button=QToolButton()
            button.setText(glyph)
            button.setToolTip(caption)
            button.setAccessibleName(caption)
            button.setCheckable(glyph.startswith('x'))
            button.clicked.connect(callback)
            self.tools[glyph]=button
            row.addWidget(button)
        symbols=QToolButton()
        symbols.setText('Ω')
        symbols.setAccessibleName('Научные символы')
        symbols.setToolTip('Вставить научный символ')
        menu=QMenu(symbols)
        for group,characters in (('Греческие','α β γ δ ε θ λ μ ν π ρ σ τ φ χ ψ ω Δ Λ Ω'),
                                 ('Математика и единицы','± × ÷ ∑ ∫ ∞ √ ≤ ≥ ≠ ≈ ° Å · ¹ ² ³ ₂ ₃')):
            submenu=menu.addMenu(group)
            for character in characters.split():
                submenu.addAction(character,lambda checked=False,c=character:self.input.insertPlainText(c))
        symbols.setMenu(menu)
        symbols.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        row.addWidget(symbols)
        layout.addWidget(self.input)
        self.error=QLabel()
        self.error.setWordWrap(True)
        self.error.hide()
        layout.addWidget(self.error)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Применить')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        shortcut=QShortcut(QKeySequence('Ctrl+Return'),self)
        shortcut.activated.connect(self.accept)
        for start,end,mode in scripts:
            cursor=QTextCursor(self.input.document())
            cursor.setPosition(len(text[:start].encode('utf-16-le'))//2)
            cursor.setPosition(len(text[:end].encode('utf-16-le'))//2,QTextCursor.MoveMode.KeepAnchor)
            self.format_cursor(cursor,SCRIPT[mode])
        self.input.currentCharFormatChanged.connect(self.refresh_script_buttons)
        self.fonts.currentFontChanged.connect(self.change_font)
        self.size.valueChanged.connect(self.change_size)
        self.preview_font()
        self.resize(455,160)

    def change_font(self,font):
        self.family=font.family()
        self.preview_font()

    def change_size(self,points):
        self.points=points
        self.preview_font()

    def preview_font(self):
        font=QFont(self.family)
        font.setPointSizeF(max(1,self.size.value()))
        self.input.document().setDefaultFont(font)

    @staticmethod
    def format_cursor(cursor,mode):
        style=QTextCharFormat()
        style.setVerticalAlignment(mode)
        cursor.mergeCharFormat(style)

    def toggle_script(self,kind):
        cursor=self.input.textCursor()
        mode=SCRIPT[kind]
        if cursor.charFormat().verticalAlignment()==mode:
            mode=ALIGN.AlignNormal
        self.format_cursor(cursor,mode)
        self.input.setTextCursor(cursor)
        self.refresh_script_buttons(self.input.currentCharFormat())

    def refresh_script_buttons(self,style):
        self.tools['x₂'].setChecked(style.verticalAlignment()==SCRIPT['sub'])
        self.tools['x²'].setChecked(style.verticalAlignment()==SCRIPT['super'])

    def values(self):
        text=self.input.toPlainText()
        scripts=[]
        modes={value:key for key,value in SCRIPT.items()}
        block=self.input.document().begin()
        position=0
        while block.isValid():
            it=block.begin()
            while not it.atEnd():
                fragment=it.fragment()
                end=position+len(fragment.text())
                mode=modes.get(fragment.charFormat().verticalAlignment())
                if mode is not None and end>position:
                    if scripts and scripts[-1][1:]==[position,mode]:
                        scripts[-1][1]=end
                    else:
                        scripts.append([position,end,mode])
                position=end
                it+=1
            block=block.next()
            position+=1
        return text,self.family,self.points,scripts

    def accept(self):
        try:
            self.commit(*self.values())
        except (ValueError,RuntimeError) as error:
            self.error.setText(str(error))
            self.error.show()
            self.adjustSize()
            return
        super().accept()
