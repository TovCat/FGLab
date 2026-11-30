"""Compact, non-modal live drawing controls."""
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog,QCheckBox,QComboBox,QLineEdit,QLabel,QHBoxLayout
from fglab_core.molecular_style import MODES
from . import compact_dialog as compact


class MoleculeDrawingDialog(QDialog):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.setWindowTitle('Настройки отрисовки')
        root,column=compact.body(self);self.book=compact.SectionBook();column.addLayout(self.book.choose_row());column.addWidget(self.book)
        group=compact.group('Молекула');self.book.addTab(group,'Молекула');form=compact.form();group.layout().addLayout(form)
        current=owner.document['style'] if getattr(owner,'document',None) is not None else vars(owner)
        self.mode=QComboBox()
        for title,value in MODES.items():self.mode.addItem(compact.MOLECULE_MODES.get(value,title),value)
        self.mode.setCurrentIndex(self.mode.findData(current.get('molecule_style','ball_stick')));form.addRow('Представление',self.mode)
        self.scale=QLineEdit(f"{current.get('atom_scale',1.):g}");self.scale.setToolTip('Множитель радиуса атомов от 0,05 до 5.');form.addRow('Радиусы атомов ×',self.scale)
        checks=QHBoxLayout();self.hydrogens=QCheckBox('Скрыть водороды');self.hydrogens.setChecked(current.get('hide_hydrogens',False));checks.addWidget(self.hydrogens)
        self.numbers=QCheckBox('Номера атомов');self.numbers.setChecked(bool(getattr(owner,'numbering',False)));checks.addWidget(self.numbers);group.layout().addLayout(checks)
        self.mode.setToolTip('Выберите модель отображения молекулы.');self.hydrogens.setToolTip('Скрыть атомы водорода на текущем холсте.');self.numbers.setToolTip('Показать номера атомов на текущем холсте.')
        self.message=QLabel();self.message.setProperty('compactError',True);self.message.setWordWrap(True);self.message.hide();column.addWidget(self.message)
        self.mode.currentIndexChanged.connect(lambda:self.scale.setEnabled(self.mode.currentData()=='ball_stick'));self.scale.setEnabled(self.mode.currentData()=='ball_stick')
        self._opening=(self.mode.currentData(),self.scale.text(),self.hydrogens.isChecked(),self.numbers.isChecked())
        self.preview_timer=QTimer(self);self.preview_timer.setSingleShot(True);self.preview_timer.setInterval(25);self.preview_timer.timeout.connect(self.preview)
        for signal in (self.mode.currentIndexChanged,self.scale.textChanged,self.hydrogens.toggled,self.numbers.toggled):signal.connect(lambda *_:self.preview_timer.start())
        self.apply_button,self.cancel_button=compact.footer(self,root,apply=self.apply,reset=self.reset,apply_text='Готово')
        self.cancel_button.hide()
        compact.fit(self,460)

    def reset(self):
        mode,scale,hide,numbers=self._opening;self.mode.setCurrentIndex(self.mode.findData(mode));self.scale.setText(scale);self.hydrogens.setChecked(hide);self.numbers.setChecked(numbers);self.message.hide()

    def preview(self):
        self.preview_timer.stop()
        try:
            value=float(self.scale.text().replace(',','.'))
            if not np.isfinite(value) or not .05<=value<=5:raise ValueError('Множитель радиуса: 0,05…5.')
            self.owner.apply_display_style(molecule_style=self.mode.currentData(),atom_scale=value,hide_hydrogens=self.hydrogens.isChecked(),numbering=self.numbers.isChecked());self.message.hide();return True
        except ValueError as error:self.message.setText(str(error));self.message.show();return False

    def apply(self):
        if self.preview():self.accept()

    def reject(self):
        if self.preview_timer.isActive():self.preview()
        super().reject()
