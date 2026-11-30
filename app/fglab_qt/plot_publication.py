"""Physical dimensions, preview and clipboard export for Plot Studio."""
from dataclasses import replace
from io import BytesIO
from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QApplication,QCheckBox,QComboBox,QDialog,QDoubleSpinBox,QFileDialog,
    QFormLayout,QHBoxLayout,QLabel,QPushButton,QSpinBox,QVBoxLayout)

from fglab_core.export_render import atomic_image
from fglab_core.plot_export import Publication


class PublicationDialog(QDialog):
    def __init__(self, studio, model, graph):
        super().__init__(studio)
        self.studio, self.model = studio,model
        from .workers import LatestWorker
        self.worker=LatestWorker(self)
        self.worker.ready.connect(self.preview_ready)
        self.worker.failed.connect(self.preview_failed)
        self.finished.connect(self.dispose)
        self.studio.export_dialogs.add(self)
        self._disposing=False
        self.preview_timer=QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(180)
        self.preview_timer.timeout.connect(self.preview)
        self.setWindowTitle('Рисунок для публикации')
        self.resize(650,630)
        layout = QVBoxLayout(self)
        name = QLabel()
        name.setTextFormat(Qt.TextFormat.PlainText)
        name.setText(f'График: {graph}')
        layout.addWidget(name)
        form = QFormLayout()
        layout.addLayout(form)
        self.width, self.height, self.margin = (QDoubleSpinBox() for _ in range(3))
        for field,label,value in ((self.width,'Ширина, мм',model.size[0]/model.dpi*25.4),
                                  (self.height,'Высота, мм',model.size[1]/model.dpi*25.4)):
            field.setRange(5,1000)
            field.setValue(value)
            form.addRow(label,field)
        self.dpi = QSpinBox()
        self.dpi.setRange(36,1200)
        self.dpi.setValue(300)
        form.addRow('Разрешение, DPI',self.dpi)
        self.crop = QCheckBox('Обрезать до содержимого')
        form.addRow(self.crop)
        self.margin.setRange(0,50)
        self.margin.setValue(2)
        self.margin.setEnabled(False)
        self.crop.toggled.connect(self.margin.setEnabled)
        form.addRow('Поле после обрезки, мм',self.margin)
        self.transparent = QCheckBox('Прозрачный фон')
        form.addRow(self.transparent)
        self.format = QComboBox()
        self.format.addItems(('PNG','SVG','PDF','TIFF'))
        form.addRow('Формат',self.format)
        from .plot_profiles import ProfilePicker
        self.profile=ProfilePicker(self,self.settings,lambda:self.format.currentText())
        self.profile.applied.connect(self.apply_profile)
        layout.addWidget(self.profile)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.picture = QLabel('Предпросмотр')
        self.picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.picture.setMinimumHeight(230)
        layout.addWidget(self.picture,1)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        for title,handler in (('Обновить предпросмотр',self.preview),('Копировать',self.copy),
                              ('Сохранить…',self.save),('Закрыть',self.reject)):
            button = QPushButton(title)
            button.clicked.connect(handler)
            actions.addWidget(button)
        for field in (self.width,self.height,self.margin,self.dpi):
            field.valueChanged.connect(self.describe)
        self.crop.toggled.connect(self.describe)
        self.transparent.toggled.connect(self.describe)
        self.describe()

    def apply_profile(self,options,extension):
        self.width.setValue(options.width_mm)
        self.height.setValue(options.height_mm)
        self.dpi.setValue(options.dpi)
        self.crop.setChecked(options.crop)
        self.margin.setValue(options.margin_mm)
        self.transparent.setChecked(options.transparent)
        self.format.setCurrentText(extension)

    def settings(self):
        return Publication(self.width.value(),self.height.value(),self.dpi.value(),
                           self.crop.isChecked(),self.margin.value(),self.transparent.isChecked())

    def describe(self):
        try:
            s = self.settings()
            w,h = (round(i*s.dpi/25.4) for i in (s.width_mm,s.height_mm))
            note = ' · после обрезки размер зависит от содержимого' if s.crop else ''
            self.status.setText(f'Страница: {w} × {h} пикселей{note}.')
        except ValueError as exc:
            self.status.setText(str(exc))
        self.picture.setText('Подготовка предпросмотра…')
        self.worker.cancel()
        self.preview_timer.start()

    def preview(self):
        if self._disposing:
            return
        try:
            s = self.settings()
            nominal=min(120,int(25.4*650/max(s.width_mm,s.height_mm)))
            settings=replace(s,dpi=max(36,nominal))
            model=self.model
            def render(cancel):
                from fglab_core.plot_analysis import checkpoint
                checkpoint(cancel)
                data=BytesIO()
                model.save(data,model.state,publication=settings,format='png')
                checkpoint(cancel)
                return data.getvalue()
            self.worker.submit(render)
        except (ValueError,MemoryError) as exc:
            self.preview_failed(exc)

    def preview_ready(self,data):
        image=QPixmap()
        image.loadFromData(data,'PNG')
        self.picture.setPixmap(image.scaled(max(100,self.picture.width()),max(100,self.picture.height()),
            Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))

    def preview_failed(self,error):
        self.picture.setText('Предпросмотр недоступен')
        self.status.setText(str(error))

    def dispose(self,*args):
        self._disposing=True
        self.preview_timer.stop()
        self.worker.close()
        if self.worker.idle():
            self.studio.export_dialogs.discard(self)
            self.deleteLater()
        else:
            QTimer.singleShot(25,self.dispose)

    def copy(self):
        try:
            ext = self.format.currentText().lower()
            if ext not in ('png','svg'):
                raise ValueError('Для копирования выберите PNG или SVG.')
            data = BytesIO()
            self.model.save(data,self.model.state,publication=self.settings(),format=ext)
            mime = QMimeData()
            if ext=='svg':
                mime.setData('image/svg+xml',data.getvalue())
            else:
                mime.setImageData(QImage.fromData(data.getvalue(),'PNG'))
            QApplication.clipboard().setMimeData(mime)
            self.status.setText(f'{ext.upper()} скопирован.')
        except (ValueError,MemoryError) as exc:
            self.status.setText(str(exc))

    def save(self):
        try:
            options = self.settings()
            ext = self.format.currentText().lower()
            path,_ = QFileDialog.getSaveFileName(self,'Сохранить рисунок','Рисунок.'+ext,f'{ext.upper()} (*.{ext})')
            if not path:
                return
            name = Path(path)
            if name.suffix.lower() != '.'+ext:
                name = name.with_suffix('.'+ext)
                if name.exists():
                    from PySide6.QtWidgets import QMessageBox
                    if QMessageBox.question(self,'Заменить файл?',name.name)!=QMessageBox.StandardButton.Yes:
                        return
            model = self.model
            self.studio.background(lambda cancel:atomic_image(name,
                lambda target:model.save(target,model.state,publication=options),cancel),'Экспорт рисунка…')
            self.accept()
        except (OSError,ValueError,MemoryError) as exc:
            self.status.setText(str(exc))
