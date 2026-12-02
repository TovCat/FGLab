"""Vector Qt counterparts of the existing wizard cards, segments and chips."""
from PySide6.QtCore import Qt, Signal, QRectF, QVariantAnimation, QEasingCurve,QEvent
from PySide6.QtGui import QPainter, QColor, QPen, QFont
from PySide6.QtWidgets import QWidget,QAbstractButton,QLineEdit,QVBoxLayout,QPushButton,QHBoxLayout
from fglab_core.molecule_catalog import suggestions
from .wizard_studio import colors_for


class ChoiceCard(QAbstractButton):
    def __init__(self,text,parent=None,*,subtitle=''):
        super().__init__(parent);self.setText(text);self.setCheckable(True)
        self.subtitle=subtitle;self.setAccessibleName(text)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus);self.setMinimumHeight(54);self.setMinimumWidth(0)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        studio=colors_for(self)
        if studio is not None:
            self.paint_studio(p,studio);return
        colors=self.palette();accent=colors.highlight().color();ink=colors.buttonText().color()
        bg=colors.button().color()
        if self.isChecked():bg=QColor(accent);bg.setAlpha(64)
        if not self.isEnabled():ink=colors.color(colors.ColorGroup.Disabled,colors.ColorRole.Text)
        p.setBrush(bg);p.setPen(QPen(accent if self.isChecked() or self.hasFocus() else colors.mid().color(),2 if self.isChecked() else 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1,1,-1,-1),9,9)
        box=QRectF(15,(self.height()-27)/2,27,27)
        p.setBrush(accent if self.isChecked() else colors.base().color());p.drawRoundedRect(box,6,6)
        if self.isChecked():
            p.setPen(QPen(colors.highlightedText().color(),2.3))
            from PySide6.QtCore import QPointF
            p.drawPolyline([QPointF(box.x()+6,box.y()+14),QPointF(box.x()+11,box.y()+19),QPointF(box.x()+21,box.y()+8)])
        font=QFont(self.font());font.setPixelSize(14);font.setBold(True);p.setFont(font);p.setPen(ink)
        text=p.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,max(1,self.width()-70))
        p.drawText(QRectF(54,0,self.width()-64,self.height()),Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft,text)
    def paint_studio(self,p,c):
        box=QRectF(self.rect()).adjusted(.5,.5,-.5,-.5)
        on=self.isChecked();enabled=self.isEnabled();ink=c['ink'] if enabled else c['dim']
        pen=QPen(QColor((c['accent'] if on or self.hasFocus() else c['border']) if enabled else c['disabled_border']))
        if not enabled:pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(QColor((c['selected'] if on or self.isDown() else c['hover'] if self.underMouse() else c['raised']) if enabled else c['disabled_bg']))
        p.drawRoundedRect(box,9,9)
        dot=QRectF(12,(self.height()-17)/2,17,17)
        p.setPen(QPen(QColor(c['accent'] if on else c['muted']),1.5));p.setBrush(Qt.BrushStyle.NoBrush);p.drawEllipse(dot)
        if on:
            p.setBrush(QColor(c['accent']));p.setPen(Qt.PenStyle.NoPen);p.drawEllipse(dot.adjusted(4,4,-4,-4))
        font=QFont(self.font());font.setPixelSize(13);font.setWeight(QFont.Weight.DemiBold);p.setFont(font);p.setPen(QColor(ink))
        width=max(0,self.width()-51)
        narrow=bool(self.subtitle) and p.fontMetrics().horizontalAdvance(self.text())>width
        if narrow:
            p.drawText(QRectF(40,0,width,self.height()),Qt.AlignmentFlag.AlignVCenter|Qt.TextFlag.TextWordWrap,self.text())
        else:
            p.drawText(QRectF(40,8 if self.subtitle else 0,width,19 if self.subtitle else self.height()),
                       Qt.AlignmentFlag.AlignVCenter,p.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,width))
            if self.subtitle:
                font.setWeight(QFont.Weight.Normal);font.setPixelSize(11);p.setFont(font);p.setPen(QColor(c['muted']))
                p.drawText(QRectF(40,29,width,15),Qt.AlignmentFlag.AlignVCenter,
                           p.fontMetrics().elidedText(self.subtitle,Qt.TextElideMode.ElideRight,width))
    def keyPressEvent(self,e):
        if e.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):self.click();return
        super().keyPressEvent(e)
    def enterEvent(self,e):self.update();super().enterEvent(e)
    def leaveEvent(self,e):self.update();super().leaveEvent(e)


class VerticalChoice(QWidget):
    changed=Signal(object)
    def __init__(self,options,parent=None):
        super().__init__(parent);self.options=dict(options);self.value=next(iter(self.options))
        self.buttons=[];self.cards={}
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(6)
        for key,title in options:
            card=ChoiceCard(title,self);card.setToolTip(title)
            card.clicked.connect(lambda checked=False,v=key:self.choose(v));layout.addWidget(card)
            self.cards[key]=card;self.buttons.append(card)
        self.set_value(self.value)
    def set_value(self,value,animate=True):
        if value not in self.cards:return
        self.value=value
        for key,card in self.cards.items():card.setChecked(key==value)
    def choose(self,value):
        if value not in self.cards or not self.isEnabled():return
        changed=value!=self.value
        self.set_value(value)
        if changed:self.changed.emit(value)


class StepButton(QAbstractButton):
    def __init__(self,index,title,parent):
        super().__init__(parent);self.index=index;self.setText(title);self.setCheckable(True)
        self.setFixedHeight(38);self.setMinimumWidth(0);self.done=False
        self.setToolTip(title);self.setAccessibleName(f'{index+1}. {title}');self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c=self.window()._wizard_colors['chrome'];active=self.isChecked();enabled=self.isEnabled()
        if active or enabled and (self.underMouse() or self.hasFocus()):
            p.setBrush(QColor(c['selected'] if active else c['hover']))
            p.setPen(QPen(QColor(c['accent'] if active or self.hasFocus() else c['rule'])))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),9,9)
        badge=QRectF(9,7,24,24)
        pen=QPen(QColor(c['accent'] if active else c['border']))
        if not enabled and not active:pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(QColor(c['action'] if active else c['raised'] if enabled else c['header']))
        p.drawRoundedRect(badge,7,7)
        f=QFont(self.font());f.setPixelSize(12);f.setWeight(QFont.Weight.DemiBold);p.setFont(f)
        completed=self.done and enabled
        p.setPen(QColor(c['action_ink'] if active else c['teal'] if completed else c['muted'] if enabled else c['dim']))
        p.drawText(badge,Qt.AlignmentFlag.AlignCenter,'✓' if completed else str(self.index+1))
        if not active:f.setWeight(QFont.Weight.Normal);p.setFont(f)
        p.setPen(QColor(c['ink'] if active else c['muted'] if enabled else c['dim']))
        area=self.rect().adjusted(42,0,-6,0);p.drawText(area,Qt.AlignmentFlag.AlignVCenter,p.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,area.width()))
    def enterEvent(self,e):self.update();super().enterEvent(e)
    def leaveEvent(self,e):self.update();super().leaveEvent(e)
    def keyPressEvent(self,e):
        if e.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):self.click();return
        super().keyPressEvent(e)


class SegmentButton(QPushButton):
    """Paint the capsule itself; a rectangular child must not cover its ring."""
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);colors=self.palette()
        studio=colors_for(self)
        if studio is not None:
            on=self.isChecked();enabled=self.isEnabled()
            edge=studio['disabled_border'] if not enabled else studio['accent'] if self.hasFocus() else studio['border']
            pen=QPen(QColor(edge))
            if not enabled:pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(QColor(studio['disabled_bg'] if not enabled else studio['selected'] if on or self.isDown() else studio['hover'] if self.underMouse() else studio['field']))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),6,6)
            font=QFont(self.font());font.setPixelSize(12);p.setFont(font);p.setPen(QColor(studio['dim'] if not enabled else studio['ink'] if on else studio['muted']))
            area=self.rect().adjusted(4,0,-4,0)
            label=self.text()
            if p.fontMetrics().horizontalAdvance(label)>area.width() and ' ' in label:
                p.drawText(area,Qt.AlignmentFlag.AlignCenter|Qt.TextFlag.TextWordWrap,label)
            else:
                if p.fontMetrics().horizontalAdvance(label)>area.width() and len(label)>15:
                    label={'Оптимизированная':'После оптимизации'}.get(label,label)
                if p.fontMetrics().horizontalAdvance(label)>area.width() and ' ' in label:
                    p.drawText(area,Qt.AlignmentFlag.AlignCenter|Qt.TextFlag.TextWordWrap,label)
                else:p.drawText(area,Qt.AlignmentFlag.AlignCenter,p.fontMetrics().elidedText(label,Qt.TextElideMode.ElideRight,max(0,area.width())))
            return
        enabled=self.isEnabled();fill=colors.highlight().color() if self.isChecked() else colors.button().color()
        if self.isDown():fill=colors.dark().color()
        elif self.underMouse() and enabled and not self.isChecked():fill=colors.light().color()
        ink=colors.buttonText().color() if enabled else colors.color(colors.ColorGroup.Disabled,colors.ColorRole.ButtonText)
        edge=colors.link().color() if enabled and (self.isChecked() or self.hasFocus()) else colors.mid().color()
        p.setPen(QPen(edge,1.5 if self.hasFocus() else 1));p.setBrush(fill)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.75,.75,-.75,-.75),18,18)
        p.setPen(ink);p.setFont(self.font());text=p.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,max(0,self.width()-22))
        p.drawText(self.rect().adjusted(9,0,-9,0),Qt.AlignmentFlag.AlignCenter,text)
    def enterEvent(self,event):self.update();super().enterEvent(event)
    def leaveEvent(self,event):self.update();super().leaveEvent(event)


class SegmentedChoice(QWidget):
    changed=Signal(object)
    def __init__(self,options,parent=None,*,equal=False,compact=False):
        super().__init__(parent);self.options=options;self.value=options[0][0];self.equal=equal;self.compact=compact
        self.disabled_values=set();self.setFixedHeight(34 if compact else 42);self.setMinimumWidth(0);self.buttons=[]
        self.position=0.;self._ring=None;self._ring_from=None;self._ring_to=None;self.animation=QVariantAnimation(self);self.animation.setDuration(220)
        self.animation.setEasingCurve(QEasingCurve.Type.InOutCubic);self.animation.valueChanged.connect(self.frame)
        for value,title in options:
            button=SegmentButton(title,self);button.setCheckable(True);button.setToolTip(title);button.installEventFilter(self)
            button.clicked.connect(lambda checked=False,v=value:self.choose(v));self.buttons.append(button)
        self.layout_buttons()
    def choose(self,value):
        if not self.isEnabled() or value in self.disabled_values:return
        if value!=self.value:self.set_value(value);self.changed.emit(value)
        else:self.set_value(value)
    def set_value(self,value,animate=True):
        keys=[x[0] for x in self.options]
        if value not in keys:
            self.animation.stop();self.value=None;self._ring=None;self.layout_buttons();return
        previous=self.value;self.value=value;index=[x[0] for x in self.options].index(value)
        if value==previous and abs(self.position-index)<1e-6:
            self._ring=self.boxes(self.position)[index];self.layout_buttons();return
        self.animation.stop();target=float(index)
        self._start_position=self.position;self._target_position=target
        self._ring_from=self._ring or self.boxes(self.position)[keys.index(previous) if previous in keys else index]
        self._ring_to=self.boxes(target)[index]
        from .interaction import reduced_motion
        if animate and self.isVisible() and not reduced_motion(self):
            self.animation.setStartValue(0.);self.animation.setEndValue(1.);self.animation.start()
        else:self.position=target;self._ring=self._ring_to;self.layout_buttons()
    def set_option_enabled(self,value,enabled):
        self.disabled_values.discard(value) if enabled else self.disabled_values.add(value)
        self.layout_buttons()
    def frame(self,value):
        t=float(value);self.position=self._start_position+(self._target_position-self._start_position)*t
        self._ring=tuple(a+(b-a)*t for a,b in zip(self._ring_from,self._ring_to));self.layout_buttons()
    def resizeEvent(self,e):
        self.animation.stop();self.position=float(next((i for i,(v,_) in enumerate(self.options) if v==self.value),0));self._ring=None
        self.layout_buttons();super().resizeEvent(e)
    def boxes(self,position):
        if len(self.options)>2:
            count=len(self.options);gap=3.;width=max(1.,(self.width()-6-gap*(count-1))/count)
            return [(3+i*(width+gap),4,3+i*(width+gap)+width,self.height()-4) for i in range(count)]
        if getattr(self.window(),'_wizard_colors',None) is not None:
            available=max(8,self.width()-9)
            left=available/2 if self.equal else available*(1.32-.32*position)/2.32
            return [(3.,4.,3.+left,self.height()-4.),(6.+left,4.,6.+available,self.height()-4.)]
        available=max(40,self.width()-16)
        left=available/2 if self.equal else available*(1.5-.5*position)/2.5
        return [(4.,3.,4.+left,39.),(12.+left,3.,12.+available,39.)]
    def layout_buttons(self):
        if not self.buttons:return
        boxes=self.boxes(self.position)
        for i,(button,box) in enumerate(zip(self.buttons,boxes)):
            x0,y0,x1,y1=box;button.setGeometry(round(x0),round(y0),round(x1)-round(x0),round(y1)-round(y0))
            button.setChecked(self.options[i][0]==self.value);button.setEnabled(self.options[i][0] not in self.disabled_values);button.setProperty('wizardSegment',True)
        if self._ring is None and self.value is not None:self._ring=boxes[[x[0] for x in self.options].index(self.value)]
        self.update()
    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Left,Qt.Key.Key_Right):
            current=next((i for i,(v,_) in enumerate(self.options) if v==self.value),self.buttons.index(watched));delta=-1 if event.key()==Qt.Key.Key_Left else 1
            for step in range(1,len(self.options)+1):
                value=self.options[(current+delta*step)%len(self.options)][0]
                if value not in self.disabled_values:self.choose(value);break
            return True
        return super().eventFilter(watched,event)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        studio=colors_for(self)
        if studio is not None:
            p.setPen(QPen(QColor(studio['border'])));p.setBrush(QColor(studio['field']))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5),9,9)
            if self._ring is not None and self.isEnabled():
                x0,y0,x1,y1=self._ring
                p.setBrush(Qt.BrushStyle.NoBrush);p.setPen(QPen(QColor(studio['accent']),.8))
                p.drawRoundedRect(QRectF(x0-.5,y0-.5,x1-x0+1,y1-y0+1),7,7)
            return
        # The selected QPushButton is filled, and this capsule traces its outline.
        selected=next((b for i,b in enumerate(self.buttons) if self.options[i][0]==self.value),None)
        if selected:
            p.setBrush(Qt.BrushStyle.NoBrush);p.setPen(QPen(self.palette().highlight().color(),1.4))
            x0,y0,x1,y1=self._ring;p.drawRoundedRect(QRectF(x0,y0,x1-x0,y1-y0).adjusted(.5,-.5,-.5,.5),20,20)


class SuggestionEntry(QWidget):
    edited=Signal(str)
    def __init__(self,choices,parent=None,*,studio=False):
        super().__init__(parent);self.choices=choices;self._value='';self.chips=[];self._owned=False;self.studio=studio
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(5);root.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.entry=QLineEdit()
        if studio:self.entry.setMinimumHeight(34)
        root.addWidget(self.entry)
        self.host=QWidget();root.addWidget(self.host)
        self.entry.textEdited.connect(self.changed)
        for i in range(10):
            b=QPushButton(self.host);b.setProperty('wizChip' if studio else 'suggestionChip',True);b.setAutoDefault(False);b.setFixedHeight(23 if studio else 25)
            b.clicked.connect(lambda checked=False,k=i:self.pick(k));self.chips.append(b)
        self.refresh()
    def changed(self,text):self._value=text;self.refresh();self.edited.emit(text)
    def set_value(self,text):
        value=str(text)
        if value!=self._value:
            self._value=value;self.refresh()
        shown='(задано методом)' if self._owned else value
        if self.entry.text()!=shown:self.entry.setText(shown)
    def set_owned(self,owned):
        self._owned=owned
        text='(задано методом)' if owned else self._value
        if self.entry.text()!=text:self.entry.setText(text)
        self.entry.setEnabled(not owned);self.host.setEnabled(not owned)
    def choose_text(self,value):
        self.set_value(value);self.edited.emit(value);self.entry.setFocus()
    def pick(self,index):
        self.choose_text(self.items[index])
    def refresh(self):
        self.items=suggestions(self._value,self.choices)
        for i,b in enumerate(self.chips):
            b.setVisible(i<len(self.items))
            if i<len(self.items):b.setText(self.items[i]);b.setToolTip(self.items[i])
        self.layout_chips()
    def resizeEvent(self,event):self.layout_chips();super().resizeEvent(event)
    def layout_chips(self):
        width=max(1,self.width());x=y=0;h=23 if self.studio else 25
        for b in self.chips[:len(self.items)]:
            w=min(width,b.fontMetrics().horizontalAdvance(b.text())+(18 if self.studio else 22))
            if x and x+w>width:x=0;y+=h+5
            b.setGeometry(x,y,w,h);x+=w+5
        if self.host.height()!=y+h or self.host.minimumHeight()!=y+h:self.host.setFixedHeight(y+h)
