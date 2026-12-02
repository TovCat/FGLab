"""Local paper/teal skin and small, scroll-safe auxiliary dialogs."""
from .control_states import paper_disabled
from pathlib import Path
from PySide6.QtCore import Qt, QSize, QObject, QEvent
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QGroupBox, QLabel, QPushButton, QScrollArea, QTabWidget,
    QComboBox, QAbstractSpinBox, QSizePolicy, QLineEdit)
from .molecule_result_studio import colors, preferences, bind_combo
from .theme_binding import style
from .theme_assets import control_arrows

MOLECULE_MODES={'ball_stick':'Шары и стержни','wire':'Проволочная модель','spacefill':'Ван-дер-ваальсовы сферы'}

class ThemeOnShow(QObject):
    def eventFilter(self,watched,event):
        if event.type()==QEvent.Type.Show and getattr(watched,'_compact_colors',None)!=colors(preferences(watched)):skin(watched)
        return False


def skin(dialog):
    c = colors(preferences(dialog))
    dialog._compact_colors = c
    if not hasattr(dialog,'_compact_theme_filter'):
        dialog._compact_theme_filter=ThemeOnShow(dialog);dialog.installEventFilter(dialog._compact_theme_filter)
    dialog._studio_combo_colors = c
    arrows=control_arrows(QApplication.instance(),c['muted'],c['dim'])
    dialog.setObjectName('compactDialog')
    p = QPalette(dialog.palette())
    for role, key in ((p.ColorRole.Window, 'bg'), (p.ColorRole.WindowText, 'ink'),
                      (p.ColorRole.Base, 'paper'), (p.ColorRole.Text, 'ink'),
                      (p.ColorRole.AlternateBase, 'panel'),
                      (p.ColorRole.Highlight, 'selected'),
                      (p.ColorRole.HighlightedText, 'ink')):
        p.setColor(role, QColor(c[key]))
    dialog.setPalette(p)
    dialog._fglab_caption_palette = dict(caption='#1b2431', captionInk='#edf3f8')
    style(dialog, f'''
      QDialog#compactDialog {{background:{c['bg']};color:{c['ink']};}}
      QWidget#compactBody,QWidget#compactPage {{background:{c['bg']};}}
      QLabel {{color:{c['ink']};background:transparent;}}
      QLabel[compactMuted="true"] {{color:{c['muted']};font-size:11px;}}
      QLabel[compactError="true"] {{color:#a04449;font-size:11px;}}
      QGroupBox {{background:{c['paper']};color:{c['ink']};border:1px solid {c['rule']};border-radius:7px;margin-top:9px;padding:11px 11px 10px;}}
      QGroupBox::title {{subcontrol-origin:margin;left:11px;padding:0 4px;color:{c['muted']};font-size:12px;}}
      QLineEdit,QComboBox,QAbstractSpinBox {{background:{c['paper']};color:{c['ink']};border:1px solid {c['border']};border-radius:6px;min-height:30px;padding:0 8px;font-size:12px;}}
      QLineEdit:focus,QComboBox:focus,QAbstractSpinBox:focus {{border-color:{c['accent']};}}
      QLineEdit:disabled,QComboBox:disabled,QAbstractSpinBox:disabled {{color:{c['dim']};background:{c['panel']};}}
      QAbstractSpinBox {{padding-right:21px;}}
      QAbstractSpinBox[plainNumber="true"] {{padding:0 8px;}}
      QAbstractSpinBox::up-button {{subcontrol-origin:border;subcontrol-position:top right;width:18px;border:0;border-left:1px solid {c['rule']};border-top-right-radius:5px;background:{c['panel']};}}
      QAbstractSpinBox::down-button {{subcontrol-origin:border;subcontrol-position:bottom right;width:18px;border:0;border-left:1px solid {c['rule']};border-bottom-right-radius:5px;background:{c['panel']};}}
      QAbstractSpinBox::up-arrow {{image:url("{arrows['up']}");width:11px;height:11px;}}
      QAbstractSpinBox::down-arrow {{image:url("{arrows['down']}");width:11px;height:11px;}}
      QComboBox {{combobox-popup:0;padding-right:23px;}}
      QPushButton {{background:{c['paper']};color:{c['ink']};border:1px solid {c['border']};border-radius:6px;min-height:30px;padding:0 12px;font-size:12px;outline:0;}}
      QPushButton:hover {{background:{c['hover']};}}
      QPushButton:focus {{border-color:{c['accent']};}}
      QPushButton:pressed {{background:{c['selected']};}}
      QPushButton[compactPrimary="true"] {{background:{c['accent']};color:#ffffff;border-color:{c['accent']};}}
      QPushButton[compactPrimary="true"]:hover {{background:{c['action']};}}
      QPushButton:disabled {{background:{c['panel']};color:{c['dim']};border-color:{c['rule']};}}
      QPushButton[compactLink="true"] {{background:transparent;border:0;color:{c['accent']};padding:0;text-align:left;}}
      QPushButton[compactLink="true"]:hover {{text-decoration:underline;}}
      QWidget#compactFooter {{background:{c['panel']};border-top:1px solid {c['rule']};}}
      QTabWidget::pane {{border:0;background:{c['bg']};}}
      QScrollArea {{border:0;background:{c['bg']};}}
      QCheckBox {{color:{c['ink']};spacing:8px;font-size:12px;}}
      QCheckBox::indicator {{width:13px;height:13px;background:{c['paper']};border:1px solid {c['border']};border-radius:2px;}}
      QCheckBox::indicator:checked {{background:{c['accent']};border-color:{c['accent']};image:url("{(Path(__file__).with_name('assets')/'nci-check.svg').as_posix()}");}}
      QCheckBox::indicator:disabled {{background:{c['panel']};border-color:{c['rule']};}}
      QPlainTextEdit {{background:{c['paper']};color:{c['ink']};border:1px solid {c['rule']};border-radius:6px;padding:8px;}}
      QScrollBar:vertical {{background:{c['bg']};width:10px;margin:0;}}
      QScrollBar:horizontal {{background:{c['bg']};height:10px;margin:0;}}
      QScrollBar::handle {{background:{c['scroll']};border:0;border-radius:4px;min-height:24px;min-width:24px;}}
      QScrollBar::add-line,QScrollBar::sub-line {{width:0;height:0;}}
      QScrollBar::add-page,QScrollBar::sub-page {{background:transparent;}}
      QSlider::groove:horizontal {{background:{c['rule']};height:4px;border:0;border-radius:2px;}}
      QSlider::sub-page:horizontal {{background:{c['accent']};border-radius:2px;}}
      QSlider::handle:horizontal {{width:13px;margin:-5px 0;background:{c['accent']};border:0;border-radius:6px;}}
      QSlider::sub-page:horizontal:disabled {{background:{c['border']};}}
      QSlider::handle:horizontal:disabled {{background:{c['dim']};}}
      QTableView {{background:{c['paper']};alternate-background-color:{c['paper']};color:{c['ink']};border:1px solid {c['rule']};border-radius:6px;selection-background-color:{c['selected']};selection-color:{c['ink']};gridline-color:{c['rule']};}}
      QTableView::item {{padding:5px 8px;border:0;border-bottom:1px solid {c['rule']};}}
      QTableView::item:hover {{background:{c['hover']};}}
      QHeaderView::section {{background:{c['panel']};color:{c['muted']};font-size:11px;border:0;border-bottom:1px solid {c['border']};padding:7px 10px;}}
      QLineEdit#coordinateValue {{font-size:16px;min-height:32px;}}
      QPushButton[coordinateStep="true"] {{min-height:32px;font-size:18px;padding:0;}}
    '''+paper_disabled(c['paper'],'QDialog#compactDialog QPushButton','QDialog#compactDialog QToolButton'))
    for box in dialog.findChildren(QComboBox):
        box.setMinimumWidth(0)
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(6)
        bind_combo(box, c)
    for spin in dialog.findChildren(QAbstractSpinBox):
        spin.setMinimumWidth(0)
        # A dialog opened while scrolling must not accidentally change a value.
        spin.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return c


def form(parent=None):
    layout = QFormLayout(parent)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setHorizontalSpacing(10)
    layout.setVerticalSpacing(8)
    layout.setLabelAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
    layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    return layout


def group(title):
    box = QGroupBox(title)
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(8)
    layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    return box


def body(dialog, *, scroll=True):
    root = QVBoxLayout(dialog)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(0)
    content = QWidget()
    content.setObjectName('compactBody')
    column = QVBoxLayout(content)
    column.setContentsMargins(13, 13, 13, 13)
    column.setSpacing(10)
    if scroll:
        area = QScrollArea()
        area.setFrameShape(QScrollArea.Shape.NoFrame)
        area.setWidgetResizable(True)
        area.setWidget(content)
        root.addWidget(area, 1)
        dialog.compact_scroll = area
    else:
        root.addWidget(content, 1)
    return root, column


def footer(dialog, root, *, apply=None, reset=None, apply_text='Применить'):
    frame = QWidget()
    frame.setObjectName('compactFooter')
    row = QHBoxLayout(frame)
    row.setContentsMargins(13, 9, 13, 9)
    row.setSpacing(7)
    if reset:
        button = QPushButton('Сбросить')
        button.setToolTip('Вернуть параметры на момент открытия окна.')
        button.clicked.connect(reset)
        row.addWidget(button)
    row.addStretch()
    cancel = QPushButton('Отмена')
    cancel.setAutoDefault(False)
    cancel.setToolTip('Закрыть окно без применения изменений.')
    cancel.clicked.connect(dialog.reject)
    row.addWidget(cancel)
    button = QPushButton(apply_text)
    button.setProperty('compactPrimary', True)
    button.setToolTip('Применить выбранные параметры.')
    button.clicked.connect(apply or dialog.accept)
    row.addWidget(button)
    button.setDefault(True)
    root.addWidget(frame)
    dialog.compact_footer = frame
    return button, cancel


def fit(dialog, width=460, height=None):
    """Keep controls reachable on small screens without imposing a large minimum."""
    skin(dialog)
    dialog.ensurePolished()
    for child in dialog.findChildren(QWidget):child.ensurePolished()
    if dialog.layout():dialog.layout().activate()
    if hasattr(dialog,'compact_scroll'):dialog.compact_scroll.widget().layout().activate()
    screen = dialog.screen() or QApplication.primaryScreen()
    available = screen.availableGeometry()
    max_height = max(260, available.height() - 100)
    dialog.setMinimumWidth(min(width, 340))
    dialog.setMaximumHeight(max_height)
    if height is None:
        if hasattr(dialog, 'compact_scroll'):
            hint = dialog.compact_scroll.widget().sizeHint().height()
            foot = getattr(dialog, 'compact_footer', None)
            height = hint + (foot.sizeHint().height() if foot else 0) + 4
        else:
            height = dialog.sizeHint().height()
    dialog.resize(min(width, max(340, available.width() - 60)), min(max_height, height))


class SectionBook(QTabWidget):
    """Preserve the existing tab/provider API behind a compact section selector."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.tabBar().hide()
        self.selector = QComboBox()
        self.selector.setToolTip('Выберите группу параметров текущего холста.')
        self.selector.currentIndexChanged.connect(self.setCurrentIndex)
        self.currentChanged.connect(self.selector.setCurrentIndex)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def tabInserted(self, index):
        super().tabInserted(index)
        self.selector.insertItem(index, self.tabText(index))

    def sizeHint(self):
        widget = self.currentWidget()
        if isinstance(widget, QScrollArea) and widget.widget() is not None:
            return widget.widget().sizeHint() + QSize(0, 4)
        return widget.sizeHint() if widget is not None else QSize(350, 100)

    def minimumSizeHint(self):
        return QSize(0, 0)

    def choose_row(self):
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        label = QLabel('Раздел')
        label.setProperty('compactMuted', True)
        row.addWidget(label)
        row.addSpacing(12)
        row.addWidget(self.selector, 1)
        return row


def compact_form_dialog(dialog, width=460):
    """Restyle only an opted-in existing FormDialog, preserving its fields."""
    root = dialog.layout()
    head = dialog.findChild(QLabel, 'nciDialogHead')
    if head is not None:
        root.removeWidget(head);head.hide();head.deleteLater()
    previous = dialog.tabs
    book = SectionBook()
    while previous.count():
        page = previous.widget(0);title = previous.tabText(0)
        previous.removeTab(0);book.addTab(page, title)
        if isinstance(page, QScrollArea):
            area_body = page.widget();area_body.setObjectName('compactPage')
            area_body.layout().setContentsMargins(13, 0, 13, 13)
            old_card = area_body.findChild(QWidget, 'nciFormCard')
            if old_card is not None:
                card = group(title)
                fields = dialog.forms[title].parentWidget()
                fields.setParent(card);card.layout().addWidget(fields)
                area_body.layout().replaceWidget(old_card, card)
                old_card.hide();old_card.deleteLater()
    root.replaceWidget(previous, book);previous.hide();previous.deleteLater()
    dialog.tabs = dialog.parameter_notebook = book
    selector = QWidget();line = QVBoxLayout(selector)
    line.setContentsMargins(13, 13, 13, 6);line.addLayout(book.choose_row())
    root.insertWidget(0, selector)
    root.setContentsMargins(0, 0, 0, 0);root.setSpacing(0)
    for layout in dialog.forms.values():
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for i in range(layout.rowCount()):
            label = layout.itemAt(i, QFormLayout.ItemRole.LabelRole)
            if label and isinstance(label.widget(), QLabel):label.widget().setWordWrap(True);label.widget().setFixedWidth(138)
    for control in dialog.fields.values():
        if not isinstance(control,(QComboBox,QLineEdit)):continue
        control.setMinimumSize(0, 32);control.setMaximumSize(16777215, 32)
        control.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    for row in dialog.rows.values():
        row.setMinimumWidth(0);row.layout().setContentsMargins(0, 0, 0, 0)
        if row.layout().count()>1 and row.layout().itemAt(0).spacerItem():row.layout().takeAt(0)
        if row.layout().count():row.layout().setStretch(0,1)
    footer_widget = dialog.footer.parentWidget();footer_widget.setObjectName('compactFooter');dialog.compact_footer=footer_widget
    footer_widget.setFixedHeight(51);dialog.footer.setContentsMargins(13, 9, 13, 9)
    dialog.apply.setProperty('transferRole', None);dialog.apply.setProperty('compactPrimary', True)
    dialog.apply.setStyleSheet('');dialog.cancel.setStyleSheet('')
    opening=[]
    for control in dialog.fields.values():
        if isinstance(control,QComboBox):opening.append(lambda c=control,i=control.currentIndex():c.setCurrentIndex(i))
        elif hasattr(control,'isChecked'):opening.append(lambda c=control,v=control.isChecked():c.setChecked(v))
        else:opening.append(lambda c=control,t=control.text():c.setText(t))
    def reset():
        for restore in opening:restore()
        dialog.error_label.hide()
    reset_button=QPushButton('Сбросить');reset_button.setToolTip('Вернуть параметры на момент открытия окна.');reset_button.clicked.connect(reset);dialog.footer.insertWidget(0,reset_button)
    dialog.error_label.setStyleSheet('');dialog.error_label.setProperty('compactError', True)
    dialog.setMinimumSize(340, 0);dialog._compact_ready = True
    def resize_page():
        fit(dialog, width, book.sizeHint().height() + selector.sizeHint().height() + 62)
    book.currentChanged.connect(resize_page);resize_page()
