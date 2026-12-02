"""Source Surface auxiliary controls hosted by Qt, without Tk windows."""
from dataclasses import fields
from .auxiliary_dialog import present
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QGroupBox,QLabel,
    QLineEdit,QComboBox,QPushButton,QSlider,QTableWidget,QTableWidgetItem,QDialogButtonBox)
from fglab_core.models import Settings,integer_value
from fglab_core.sources import precision_sections,source_label
from .wizard_forms import scroll_page

def own_dialog(dialog,dialogs):
    """Native Surface windows are destroyed on close, rather than accumulated."""
    dialogs.append(dialog)
    def finished(*unused):
        if dialog in dialogs:dialogs.remove(dialog)
        dialog.deleteLater()
    dialog.finished.connect(finished)
    dialog.show()
    return dialog

class PrecisionDialog(QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.setWindowTitle('Точность · Потенциал');self.owner=owner;self.resize(540,650);self.setMinimumSize(480,380);self.root=QVBoxLayout(self);self.caption=QLabel();self.root.addWidget(self.caption);self.scroll,self.content=scroll_page();self.root.addWidget(self.scroll,1);self.controls={};self.rebuild();done=QPushButton('Готово');done.clicked.connect(self.accept);self.root.addWidget(done)
    def rebuild(self):
        self.caption.setText('Источник: '+source_label(self.owner.values['mode']));layout=self.content.layout()
        while layout.count():
            item=layout.takeAt(0)
            if item.widget():item.widget().deleteLater()
        self.controls={}
        for title,rows in precision_sections(self.owner.values['mode']):
            group=QGroupBox(title);form=QFormLayout(group)
            for label,key,choices in rows:
                field=QComboBox() if choices else QLineEdit()
                if choices:field.addItems(choices);field.setCurrentText(str(self.owner.values[key]));field.currentTextChanged.connect(lambda value,k=key:self.owner.set_value(k,value))
                else:field.setText(str(self.owner.values[key]));field.textEdited.connect(lambda value,k=key:self.owner.set_value(k,value))
                form.addRow(label,field);self.controls[key]=field
            layout.addWidget(group)
        layout.addStretch()

class RotationDialog(QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.setWindowTitle('Вращение гостя');self.owner=owner;root=QVBoxLayout(self);self.fields={};self.sliders={};self.syncing=False
        for axis,key in zip('XYZ',('rx_deg','ry_deg','rz_deg')):
            row=QHBoxLayout();row.addWidget(QLabel(axis+'°'));slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(-1800,1800);slider.setMinimumWidth(210);entry=QLineEdit();entry.setFixedWidth(86);row.addWidget(slider,1);row.addWidget(entry);minus=QPushButton('−');plus=QPushButton('+');minus.setFixedWidth(30);plus.setFixedWidth(30);row.addWidget(minus);row.addWidget(plus);root.addLayout(row);self.fields[key]=entry;self.sliders[key]=slider
            slider.valueChanged.connect(lambda value,k=key:self.slide(k,value/10));entry.editingFinished.connect(lambda k=key:self.edit(k));minus.clicked.connect(lambda checked=False,k=key:owner.nudge(k,-1));plus.clicked.connect(lambda checked=False,k=key:owner.nudge(k,1))
        row=QHBoxLayout();row.addWidget(QLabel('Шаг, °'));self.step=QLineEdit(str(owner.dock_values['angle_step']));self.step.textEdited.connect(lambda v:owner.set_value('angle_step',v,True));row.addWidget(self.step);reset=QPushButton('Сбросить вращение');reset.clicked.connect(owner.reset_rotation);row.addWidget(reset);root.addLayout(row);done=QPushButton('Готово');done.clicked.connect(self.accept);root.addWidget(done);self.sync();present(self,(480,228),primary=done)
    def sync(self):
        if self.owner.state is None:return
        self.syncing=True
        for key,entry in self.fields.items():
            value=getattr(self.owner.state.pose,key);entry.setText(f'{value:.15g}');self.sliders[key].setValue(round(((value+180)%360-180)*10))
        self.syncing=False
    def slide(self,key,value):
        if not self.syncing:self.owner.change_pose(key,value)
    def edit(self,key):
        if not self.syncing:self.owner.change_pose(key,self.fields[key].text())

class MolecularStatesDialog(QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.setWindowTitle('Заряд и спин молекул');self.resize(650,320);root=QVBoxLayout(self);self.table=QTableWidget(0,4);self.table.setHorizontalHeaderLabels(['Молекула','Формула','Заряд','Мультиплетность']);root.addWidget(self.table,1);self.message=QLabel();self.message.setWordWrap(True);root.addWidget(self.message)
        crystal=owner.crystal;self.table.setRowCount(len(crystal.species));states=owner.values['molecular_states']
        for i,species in enumerate(crystal.species):
            values=[i+1,species.formula,*(states[i] if i<len(states) else [species.charge,species.multiplicity])]
            for j,value in enumerate(values):
                item=QTableWidgetItem(str(value))
                if j<2:item.setFlags(item.flags()&~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(i,j,item)
        self.table.verticalHeader().hide();self.table.resizeColumnsToContents();self.table.horizontalHeader().setStretchLastSection(True);buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel);buttons.button(QDialogButtonBox.StandardButton.Save).setText('Сохранить');buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена');buttons.accepted.connect(self.apply);buttons.rejected.connect(self.reject);root.addWidget(buttons);present(self,(535,min(405,130+32*max(2,len(crystal.species)))),primary=buttons.button(QDialogButtonBox.StandardButton.Save))
    def apply(self):
        try:
            import copy
            from fglab_core.crystal import apply_states
            draft=[[integer_value(self.table.item(i,j).text(),'Заряд / спин') for j in (2,3)] for i in range(self.table.rowCount())];apply_states(copy.deepcopy(self.owner.crystal),draft);self.owner.values['molecular_states']=draft;self.owner.changed.emit();self.accept()
        except Exception as error:self.message.setText(str(error))

class PotentialDisplayDialog(QDialog):
    def __init__(self,owner):
        from PySide6.QtWidgets import QCheckBox
        from .scientific_drawing import number
        from . import compact_dialog as compact
        super().__init__(owner);self.setWindowTitle('Настройки отрисовки · Потенциал');self.owner=owner;root,column=compact.body(self);group=compact.group('Поверхность потенциала');column.addWidget(group);form=compact.form();group.layout().addLayout(form)
        self.alpha=QSlider(Qt.Orientation.Horizontal);self.alpha.setRange(5,100);self.alpha.setValue(round(owner.potential_alpha*100));row=QHBoxLayout();row.addWidget(self.alpha,1);self.alpha_label=QLabel(f'{self.alpha.value()}%');row.addWidget(self.alpha_label);form.addRow('Непрозрачность',row)
        self.relief=QCheckBox('Рельеф потенциала');self.relief.setChecked(owner.potential_relief);form.addRow(self.relief);self.gain=number(0,100,owner.potential_gain);self.gain.setEnabled(owner.potential_relief);form.addRow('Множитель, Å/В',self.gain)
        self.alpha.valueChanged.connect(lambda v:self.alpha_label.setText(f'{v}%'));self.relief.toggled.connect(self.gain.setEnabled)
        self.source=(getattr(owner,'data',None),getattr(owner,'folder',None))
        self.preview_timer=QTimer(self);self.preview_timer.setSingleShot(True);self.preview_timer.setInterval(45);self.preview_timer.timeout.connect(self.preview)
        for signal in (self.alpha.valueChanged,self.relief.toggled,self.gain.valueChanged):
            signal.connect(lambda *_:self.preview_timer.start())
        self.applied=None;done,cancel=compact.footer(self,root,apply=self.commit,apply_text='Готово');cancel.hide();compact.fit(self,460)

    def preview(self):
        self.preview_timer.stop();owner=self.owner
        if getattr(owner,'data',None) is not self.source[0] or getattr(owner,'folder',None)!=self.source[1]:return False
        draft=(self.alpha.value()/100,self.relief.isChecked(),self.gain.value())
        if draft!=self.applied:
            owner.potential_alpha,owner.potential_relief,owner.potential_gain=draft
            self.applied=draft;owner.schedule_potential();owner.changed.emit()
        return True

    def commit(self):
        if self.preview():self.accept()

    def reject(self):
        self.preview_timer.stop();super().reject()

    def update(self,key,value):setattr(self.owner,key,value);self.owner.schedule_potential();self.owner.changed.emit()
