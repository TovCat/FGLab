"""Choose publication outputs or archive the current project."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,QFileDialog,
    QFormLayout,QLabel,QListWidget,QListWidgetItem,QSpinBox,QVBoxLayout)

from fglab_core.plot_codec import freeze
from fglab_core.plot_delivery import batch_exports,transfer_archive
from fglab_core.plot_export import Publication
from fglab_core.plot_project import GraphSnapshot


class DeliveryDialog(QDialog):
    def __init__(self,studio,mode):
        super().__init__(studio)
        self.studio,self.mode = studio,mode
        self.setWindowTitle('Пакетный экспорт' if mode=='batch' else 'Архив проекта')
        self.resize(690,540 if mode=='batch' else 220)
        layout = QVBoxLayout(self)
        if mode=='batch':
            form = QFormLayout()
            layout.addLayout(form)
            self.width,self.height = QDoubleSpinBox(),QDoubleSpinBox()
            for field,label,value in ((self.width,'Ширина, мм',178),(self.height,'Высота, мм',120)):
                field.setRange(5,1000)
                field.setValue(value)
                form.addRow(label,field)
            self.dpi = QSpinBox()
            self.dpi.setRange(36,1200)
            self.dpi.setValue(300)
            form.addRow('DPI',self.dpi)
            self.extension = QComboBox()
            self.extension.addItems(('PDF','SVG','PNG','TIFF'))
            form.addRow('Графики',self.extension)
            self.crop=QCheckBox('Обрезать до содержимого')
            self.margin=QDoubleSpinBox()
            self.margin.setRange(0,50)
            self.margin.setValue(2)
            self.transparent=QCheckBox('Прозрачный фон')
            form.addRow(self.crop)
            form.addRow('Поле, мм',self.margin)
            form.addRow(self.transparent)
            from .plot_profiles import ProfilePicker
            self.profile=ProfilePicker(self,self.settings,lambda:self.extension.currentText())
            self.profile.applied.connect(self.apply_profile)
            layout.addWidget(self.profile)
            self.table_format=QComboBox()
            self.table_format.addItems(('CSV','XLSX'))
            form.addRow('Листы',self.table_format)
            self.items = QListWidget()
            layout.addWidget(self.items)
            for kind,objects in (('graph',studio.session.graphs),('worksheet',studio.session.workbook.worksheets)):
                for obj in objects:
                    item = QListWidgetItem()
                    item.setData(Qt.ItemDataRole.UserRole,(kind,obj))
                    item.setCheckState(Qt.CheckState.Checked)
                    self.items.addItem(item)
            self.items.itemChanged.connect(self.update_names)
            self.extension.currentTextChanged.connect(self.update_names)
            self.table_format.currentTextChanged.connect(self.update_names)
            self.update_names()
        else:
            label = QLabel('В ZIP войдут текущий проект, контрольные суммы и список связанных файлов.')
            label.setWordWrap(True)
            layout.addWidget(label)
            self.embed = QCheckBox('Вложить оригиналы связанных файлов')
            layout.addWidget(self.embed)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.export)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def settings(self):
        return Publication(self.width.value(),self.height.value(),self.dpi.value(),
                           self.crop.isChecked(),self.margin.value(),self.transparent.isChecked())

    def apply_profile(self,options,extension):
        self.width.setValue(options.width_mm)
        self.height.setValue(options.height_mm)
        self.dpi.setValue(options.dpi)
        self.crop.setChecked(options.crop)
        self.margin.setValue(options.margin_mm)
        self.transparent.setChecked(options.transparent)
        self.extension.setCurrentText(extension)

    def update_names(self):
        self.items.blockSignals(True)
        count = {'graph':0,'worksheet':0}
        for i in range(self.items.count()):
            item = self.items.item(i)
            kind,obj = item.data(Qt.ItemDataRole.UserRole)
            if item.checkState()==Qt.CheckState.Checked:
                count[kind]+=1
                ext = self.extension.currentText().lower() if kind=='graph' else self.table_format.currentText().lower()
                item.setText(f'{kind}-{count[kind]:03}.{ext} · {obj.name}')
            else:
                item.setText(obj.name)
        self.items.blockSignals(False)

    def export(self):
        studio = self.studio
        session = studio.session
        try:
            if self.mode=='batch':
                options = self.settings()
                chosen = [self.items.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.items.count())
                          if self.items.item(i).checkState()==Qt.CheckState.Checked]
                if not chosen:
                    raise ValueError('Отметьте графики или листы.')
                parent = QFileDialog.getExistingDirectory(self,'Папка пакетного экспорта')
                if not parent:
                    return
                graphs = tuple(GraphSnapshot(g.id,g.name,freeze(g.adapter)) for kind,g in chosen if kind=='graph')
                sheets = tuple(s for kind,s in chosen if kind=='worksheet')
                ext = self.extension.currentText().lower()
                table_ext=self.table_format.currentText().lower()
                def work(cancel):
                    return 'delivery',str(batch_exports(parent,graphs,sheets,options,ext,cancel,table_extension=table_ext))
            else:
                name,_ = QFileDialog.getSaveFileName(self,'Архив проекта','Проект.zip','ZIP (*.zip)')
                path = studio.confirm_suffix(name,'.zip')
                if path is None:
                    return
                graphs = tuple(GraphSnapshot(g.id,g.name,freeze(g.adapter)) for g in session.graphs)
                book,active,page,sheet = session.workbook,session.active_id,session.page,session.sheet
                workspace,embed = studio.pages.snapshot(),self.embed.isChecked()
                def work(cancel):
                    transfer_archive(path,graphs,book,active,page,sheet,workspace,embed,cancel)
                    return 'delivery',str(path)
            studio.background(work,'Экспорт…')
            self.accept()
        except (OSError,ValueError,MemoryError) as error:
            self.note.setText(str(error))
