"""Compact About overview and lazy, local license reader."""
import json
import platform
import sys
from pathlib import Path
import PySide6
from PySide6.QtCore import Qt, QRectF, qVersion
from PySide6.QtGui import QColor, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import (QDialog, QWidget, QVBoxLayout, QLabel, QPushButton,
    QGridLayout, QFrame, QComboBox, QPlainTextEdit)
from shiboken6 import isValid
from fglab_core import __version__
from . import compact_dialog as compact


class BrandPanel(QWidget):
    def __init__(self, root, version, parent=None):
        super().__init__(parent)
        self.logo = QPixmap(str(root / 'app/assets/startup-logo.png'))
        self._scaled_logo=None;self._scaled_size=None
        self.version = version
        self.setFixedHeight(190)
        self.setAccessibleName('Логотип FGLab')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        background = QColor('#080d16')
        painter.fillRect(self.rect(), background)
        target = QRectF((self.width() - 240) / 2, 6, 240, 160)
        size=(round(target.width()*self.devicePixelRatioF()),round(target.height()*self.devicePixelRatioF()))
        if self._scaled_size!=size:
            self._scaled_size=size
            image=self.logo.toImage().scaled(*size,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
            self._scaled_logo=QPixmap.fromImage(image)
        painter.drawPixmap(target,self._scaled_logo,QRectF(self._scaled_logo.rect()))
        # Match the HTML's soft logo edge using widget painting; the source
        # asset and the startup screen are not modified.
        painter.save()
        painter.translate(target.center())
        painter.scale(1, target.height() / target.width())
        gradient = QRadialGradient(0, 0, target.width() * .59)
        gradient.setColorAt(0, QColor(8, 13, 22, 0))
        gradient.setColorAt(.52, QColor(8, 13, 22, 0))
        gradient.setColorAt(.94, background)
        painter.fillRect(QRectF(-120, -120, 240, 240), gradient)
        painter.restore()
        painter.setPen(QColor('#aebfce'))
        font = painter.font();font.setPixelSize(11);painter.setFont(font)
        painter.drawText(self.rect().adjusted(0, 0, 0, -7),
                         Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom,
                         self.version)


class LicensesDialog(QDialog):
    def __init__(self, main, parent):
        super().__init__(parent)
        self.setWindowTitle('Компоненты и лицензии')
        root, column = compact.body(self, scroll=False)
        self.choice = QComboBox()
        self.choice.setToolTip('Выберите компонент для чтения его лицензии.')
        column.addWidget(self.choice)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setToolTip('Текст лицензии выбранного компонента из состава приложения.')
        column.addWidget(self.text, 1)
        app_root = Path(main.root_path)
        application_license = app_root / 'LICENSE.txt'
        if application_license.is_file():
            self.choice.addItem('FGLab · LICENSE.txt', str(application_license))
        licenses = app_root / 'licenses'
        if licenses.is_dir():
            for file in sorted(licenses.rglob('*')):
                if (file.is_file() and file.suffix.lower() not in ('.rtf', '.docx', '.doc', '.pdf')
                        and file.name.upper().startswith(('LICENSE', 'LICENCE', 'COPYING', 'COPYRIGHT', 'NOTICE'))):
                    self.choice.addItem(file.relative_to(licenses).as_posix(), str(file))
        self.choice.currentIndexChanged.connect(self.read_license)
        self.read_license()
        compact.fit(self, 570, 470)

    def read_license(self, *unused):
        filename = self.choice.currentData()
        if not filename:
            self.text.setPlainText('В составе этой сборки файлы лицензий не найдены.')
            return
        try:
            self.text.setPlainText(Path(filename).read_text(encoding='utf-8', errors='replace'))
        except OSError as error:
            self.text.setPlainText('Не удалось прочитать файл лицензии: ' + str(error))


class AboutDialog(QDialog):
    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.setWindowTitle('О программе · FGLab')
        root, column = compact.body(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        try:
            self.build = json.loads((main.root_path / 'app/build-info.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.build = {}
        date = self.build.get('compiled_at', '')
        version = __version__ + ' · Qt' + (' · ' + date if date else '')
        self.brand = BrandPanel(main.root_path, version)
        column.addWidget(self.brand)
        overview = QWidget();layout = QVBoxLayout(overview)
        layout.setContentsMargins(21, 15, 21, 16);layout.setSpacing(6)
        tagline = QLabel('Молекулы · кристаллы · материалы')
        tagline.setStyleSheet('font-weight:600;font-size:13px;')
        layout.addWidget(tagline)
        description = QLabel('Исследование молекулярных структур и свойств.')
        description.setWordWrap(True);description.setProperty('compactMuted', True)
        layout.addWidget(description);layout.addSpacing(6)
        name = QLabel('Коскин И. П.');name.setStyleSheet('font-weight:600;font-size:12px;')
        layout.addWidget(name)
        place = QLabel('н. с. ЛОЭ · НИОХ СО РАН');place.setProperty('compactMuted', True)
        layout.addWidget(place);layout.addSpacing(6)
        line = QFrame();line.setFrameShape(QFrame.Shape.HLine);layout.addWidget(line)
        layout.addSpacing(5)
        environment = QLabel('Окружение');environment.setStyleSheet('font-weight:600;font-size:12px;')
        layout.addWidget(environment)
        grid = QGridLayout();grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12);grid.setVerticalSpacing(5)
        self.environment_labels = {}
        for index, title in enumerate(('Система', 'Python', 'Интерфейс', '3D', 'Движки')):
            label = QLabel(title);label.setProperty('compactMuted', True)
            value = QLabel();value.setWordWrap(True);value.setStyleSheet('font-size:12px;')
            grid.addWidget(label, index, 0);grid.addWidget(value, index, 1)
            self.environment_labels[title] = value
        grid.setColumnStretch(1, 1);layout.addLayout(grid);layout.addSpacing(5)
        self.licenses_button = QPushButton('Компоненты и лицензии ↗')
        self.licenses_button.setProperty('compactLink', True)
        self.licenses_button.setToolTip('Показать файлы лицензий компонентов приложения.')
        self.licenses_button.clicked.connect(self.show_licenses)
        layout.addWidget(self.licenses_button, 0, Qt.AlignmentFlag.AlignLeft)
        column.addWidget(overview)
        self.refresh_environment()
        compact.fit(self, 440)

    def refresh_environment(self):
        viewport = getattr(getattr(self.main, 'geometry', None), 'viewport', None)
        backend = getattr(viewport, 'backend', '')
        renderer = {'cpu': 'CPU', 'gpu': 'OpenGL'}.get(backend, 'Выбирается автоматически')
        values = (platform.system() + ' ' + platform.release() + ' · ' + platform.machine(),
                  platform.python_version() + (' · изолированная среда' if sys.prefix != sys.base_prefix else ''),
                  'Qt ' + qVersion() + ' / PySide6 ' + PySide6.__version__,
                  renderer, 'ORCA · OCC (внешние)')
        for label, value in zip(self.environment_labels.values(), values):
            label.setText(value)

    def showEvent(self, event):
        self.refresh_environment()
        super().showEvent(event)

    def show_licenses(self):
        old = getattr(self, 'licenses_dialog', None)
        if old is None or not isValid(old):
            old = self.licenses_dialog = LicensesDialog(self.main, self)
        old.show();old.raise_();old.activateWindow()
