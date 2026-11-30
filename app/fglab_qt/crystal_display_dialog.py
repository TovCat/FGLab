"""Native crystal display choices, including original independent instances."""
import math
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog,QHBoxLayout,QLabel,QComboBox,QLineEdit,QCheckBox
from fglab_core.crystal import independent_instances
from . import compact_dialog as compact
class CrystalDisplayDialog(QDialog):
    pending=None
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.crystal=owner._result_crystal;self.setWindowTitle('Настройки отрисовки · Кристалл');self.rows=[];root,column=compact.body(self);group=compact.group('Кристаллическое окружение');column.addWidget(group);form=compact.form();group.layout().addLayout(form);settings=owner.scope or {'index':0,'scope':'molecule','repeats':[1,1,1],'radius':8.,'radius_mode':'com'};self.representatives=independent_instances(self.crystal)
        self.scope=QComboBox()
        for title,key in [('Одна молекула','molecule'),('Элементарные ячейки','cells'),('Молекулы в радиусе','radius')]:self.scope.addItem(title,key)
        self.scope.setCurrentIndex(self.scope.findData(settings['scope']));self.scope.currentIndexChanged.connect(self.refresh);form.addRow('Область',self.scope);self.number=QComboBox();self.number.addItems([str(i+1) for i in range(len(self.representatives))]);self.number.setCurrentIndex(self.crystal.instances[settings['index']].species);form.addRow('Молекула',self.number);row=QHBoxLayout();row.setSpacing(6);self.repeats=[]
        for label,value in zip('abc',settings['repeats']):row.addWidget(QLabel(label));field=QLineEdit(str(value));field.setMaximumWidth(70);self.repeats.append(field);row.addWidget(field)
        form.addRow('Повторы ячеек',row);self.radius=QLineEdit(str(settings['radius']));form.addRow('Радиус, Å',self.radius);self.criterion=QComboBox()
        for title,key in [('Центры масс','com'),('Атомы от центра молекулы','atom'),('Минимальный атомный контакт','contact')]:self.criterion.addItem(title,key)
        self.criterion.setCurrentIndex(self.criterion.findData(settings.get('radius_mode','com')));form.addRow('Критерий',self.criterion);self.axes=QCheckBox('Оси a, b, c');self.axes.setChecked(owner.show_axes.get());form.addRow(self.axes);self.message=QLabel();self.message.setProperty('compactError',True);self.message.setWordWrap(True);self.message.hide();column.addWidget(self.message);self.apply_button,self.cancel_button=compact.footer(self,root,apply=self.apply,apply_text='Готово');self.cancel_button.hide();self.refresh();compact.fit(self,460)
        self.preview_timer=QTimer(self);self.preview_timer.setSingleShot(True);self.preview_timer.setInterval(50);self.preview_timer.timeout.connect(self.preview)
        for control in (self.scope,self.number,self.criterion,self.axes,self.radius,*self.repeats):
            signal=control.currentIndexChanged if isinstance(control,QComboBox) else control.toggled if isinstance(control,QCheckBox) else control.editingFinished
            signal.connect(lambda *_:self.preview_timer.start())
    def refresh(self,*args):
        key=self.scope.currentData();self.radius.setEnabled(key=='radius');self.criterion.setEnabled(key=='radius')
        for field in self.repeats:field.setEnabled(key=='cells')
    def preview(self):
        self.preview_timer.stop()
        try:
            if self.crystal is not self.owner._result_crystal:raise ValueError('Выбрана другая структура. Откройте окно заново.')
            scope={'index':self.representatives[self.number.currentIndex()],'scope':self.scope.currentData(),'repeats':[int(f.text()) for f in self.repeats],'radius':float(self.radius.text().replace(',','.')),'radius_mode':self.criterion.currentData()}
            if min(scope['repeats'])<1 or not math.isfinite(scope['radius']) or scope['radius']<=0:raise ValueError('Радиус и повторы должны быть положительными конечными числами.')
            self.owner.scope=scope;self.owner.show_axes_widget.setChecked(self.axes.isChecked());self.owner.show_atoms_widget.setChecked(True);self.owner.render_morphology();self.owner.changed.emit();self.message.hide();return True
        except (ValueError,IndexError) as error:self.message.setText(str(error));self.message.show();return False
    def apply(self):
        if self.preview():self.accept()
    def idle(self):return True
    def shutdown(self):self.close()
