"""Native internal-coordinate editor with original side modes and one undo."""
import math
from copy import deepcopy
from PySide6.QtCore import QTimer,Qt
from PySide6.QtWidgets import QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QLineEdit,QSlider,QComboBox,QDialogButtonBox,QPushButton
from geometry_editor import internal
from geometry_editor.model import Molecule
from . import compact_dialog as compact

TITLES={2:'Изменение длины связи',3:'Изменение угла',4:'Изменение торсиона'}

class CoordinateValue(QLineEdit):
    def __init__(self,text,unit):
        super().__init__(text);self.setObjectName('coordinateValue');self.setFixedHeight(34)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter);self.setTextMargins(0,0,27,0)
        self.unit=QLabel(unit,self);self.unit.setProperty('compactMuted',True)
        self.unit.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.unit.setAlignment(Qt.AlignmentFlag.AlignCenter)
    def resizeEvent(self,event):
        super().resizeEvent(event);self.unit.setGeometry(self.width()-28,1,25,self.height()-2)

class CoordinateDialog(QDialog):
    def __init__(self,editor,ids):
        super().__init__(editor);self.editor=editor;self.ids=tuple(ids);self.n=len(ids);self.revision=editor.revision;self.baseline=editor.m.copy();self.result=None;self._sync=False;self._committing=False
        self._lease=object();self._last_value=None;self._last_modes=None;self._groups=None;self._previewed=False
        self.setWindowTitle(TITLES[self.n]);self.setModal(True);root,column=compact.body(self)
        coordinate=compact.group({2:'Длина связи',3:'Валентный угол',4:'Двухгранный угол'}[self.n]);column.addWidget(coordinate)
        chain=QLabel(' — '.join(f'{editor.m.atom(i).element}{i}' for i in ids));chain.setProperty('compactMuted',True);coordinate.layout().addWidget(chain)
        self.initial=self.baseline.measure(ids);self.lo,self.hi=internal.BOUNDS[self.n]
        if self.n==2:self.lo=max(.1,min(.5,self.initial*.5));self.hi=min(100.,max(4.,self.initial*2))
        self.value=CoordinateValue(f'{self.initial:.12g}','Å' if self.n==2 else '°');self.value.setToolTip('Введите точное значение в Å или градусах.');line=QHBoxLayout();line.setSpacing(6)
        self.minus=QPushButton('−');self.plus=QPushButton('+')
        for button,direction,title in ((self.minus,-1,'Уменьшить'),(self.plus,1,'Увеличить')):
            button.setProperty('coordinateStep',True);button.setFixedSize(34,34);button.setAutoRepeat(True);button.setAutoDefault(False)
            step='0,01 Å' if self.n==2 else '1°';button.setToolTip(title+' значение на '+step+'.');button.clicked.connect(lambda checked=False,d=direction:self.nudge(d))
        line.addWidget(self.minus);line.addWidget(self.value,1);line.addWidget(self.plus);coordinate.layout().addLayout(line)
        self.slider=QSlider(Qt.Orientation.Horizontal);self.slider.setRange(0,10000);self.slider.setValue(round((self.initial-self.lo)/(self.hi-self.lo)*10000));self.slider.setToolTip('Изменить значение координаты на основном холсте.');coordinate.layout().addWidget(self.slider)
        fragments=compact.group('Перемещение фрагментов');form=compact.form();fragments.layout().addLayout(form);column.addWidget(fragments);self.modes=[]
        indices=(0,1) if self.n==2 else (0,1,2) if self.n==3 else (0,3)
        self._partition=internal.partition_groups(self.baseline,[ids[i] for i in indices],ids[1:3] if self.n==4 else ())
        for i,default in enumerate(internal.defaults(self.baseline,ids,partition=self._partition)):
            choices=QComboBox();choices.addItems(internal.OPTIONS[self.n][i]);choices.setCurrentText(default);choices.setToolTip('Способ перемещения атома и связанного с ним фрагмента.');self.modes.append(choices);a=self.baseline.atom(ids[indices[i]]);form.addRow(f'Атом {a.element}{a.id}',choices);choices.currentTextChanged.connect(self.schedule)
        self.message=QLabel();self.message.setWordWrap(True);self.message.setProperty('compactError',True);self.message.hide();column.addWidget(self.message)
        foot=QWidget();foot.setObjectName('compactFooter');actions=QVBoxLayout(foot);actions.setContentsMargins(12,9,12,9)
        self.buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Apply|QDialogButtonBox.StandardButton.Cancel);apply=self.buttons.button(QDialogButtonBox.StandardButton.Apply);apply.setText('Применить');apply.setProperty('compactPrimary',True);apply.setToolTip('Применить изменение одним шагом истории.');apply.clicked.connect(self.apply);cancel=self.buttons.button(QDialogButtonBox.StandardButton.Cancel);cancel.setText('Отмена');cancel.setToolTip('Вернуть исходную геометрию и закрыть окно.');self.buttons.rejected.connect(self.reject);actions.addWidget(self.buttons);root.addWidget(foot);self.compact_footer=foot
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(16);self.timer.timeout.connect(self.preview)
        self.slider.valueChanged.connect(self.slide);self.value.textEdited.connect(self.schedule);self.editor.changed.connect(self.context_changed);self._context_connected=True
        self.update_plan(tuple(w.currentText() for w in self.modes))
        self.value.returnPressed.connect(self.apply);compact.fit(self,390)
    def nudge(self,direction):
        try:
            value=float(self.value.text().replace(',','.'))
            if not math.isfinite(value):raise ValueError('Введите конечное значение.')
            lo,hi=internal.BOUNDS[self.n];step=.01 if self.n==2 else 1.
            value=min(hi,max(lo,value+direction*step));self.value.setText(f'{value:.12g}');self.schedule()
        except ValueError:
            self.preview()
    def schedule(self,*args):
        if not self._sync and not self.timer.isActive():self.timer.start()
    def slide(self,value):
        if self._sync:return
        self._sync=True;self.value.setText(f'{self.lo+(self.hi-self.lo)*value/10000:.12g}');self._sync=False;self.schedule()
    def preview(self):
        self.timer.stop()
        try:
            if self.editor.revision!=self.revision:raise ValueError('Геометрия была изменена; откройте координату заново.')
            value=float(self.value.text().replace(',','.'))
            if not math.isfinite(value):raise ValueError('Введите конечное значение.')
            modes=tuple(w.currentText() for w in self.modes)
            self.update_plan(modes)
            key=(value,modes)
            if self.result is None or key!=self._last_value:
                self.result=internal.apply_motion(deepcopy(self.baseline),self.ids,value,modes,self._groups)
                self._last_value=key;self._previewed=True
                self.editor.viewport.bind_coordinate_preview(self.result,self._lease)
            if not self.lo<=value<=self.hi:self.lo,self.hi=internal.BOUNDS[self.n]
            self._sync=True;self.slider.setValue(round((value-self.lo)/(self.hi-self.lo)*10000));self._sync=False
            self.message.clear();self.message.hide();self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(True)
        except (ValueError,TypeError) as error:
            self.result=None;self.message.setText(str(error));self.message.show();self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(False)
    def update_plan(self,modes):
        if modes==self._last_modes:return
        self._groups=internal.motion_sets(self.baseline,self.ids,modes,partition=self._partition)
        self._last_modes=modes
        for index,combo in enumerate(self.modes):
            for row in range(combo.count()):
                combo.model().item(row).setEnabled(internal.permitted(self.baseline,self.ids,modes,index,combo.itemText(row),partition=self._partition))
    def apply(self):
        self.preview()
        if self.result is None:return
        self._committing=True
        ok=self.editor.edit(TITLES[self.n],lambda:setattr(self.editor.history,'molecule',self.result.copy()))
        if ok:self.accept()
        self._committing=False
    def context_changed(self):
        if not self._committing and self.editor.revision!=self.revision:self.reject()
    def reject(self):
        self.timer.stop()
        if self._previewed:self.editor.viewport.bind(self.editor.m,False)
        super().reject()
    def done(self,result):
        self.timer.stop()
        if self._context_connected:
            try:self.editor.changed.disconnect(self.context_changed)
            except RuntimeError:pass
            self._context_connected=False
        super().done(result)
