"""Use the existing presentation palettes; never mutate scientific palettes."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette, QPainter
from PySide6.QtWidgets import QWidget, QProxyStyle, QStyle, QStyleFactory, QStyleOptionComboBox, QAbstractItemView, QComboBox, QPushButton, QToolButton, QCheckBox
from fglab_core.gui_themes import palette


class StudioFocusStyle(QProxyStyle):
    def drawControl(self,element,option,painter,widget=None):
        if (element==QStyle.ControlElement.CE_ComboBoxLabel and isinstance(widget,QComboBox)
                and widget.property('moleculeResultControl') and not widget.property('keyboardFocus')):
            option=QStyleOptionComboBox(option);option.state &= ~QStyle.StateFlag.State_HasFocus
        super().drawControl(element,option,painter,widget)

    def drawPrimitive(self,element,option,painter,widget=None):
        # Buttons get a solid focus border from the Studio skin on every
        # platform; prevent the platform style adding a second, dotted frame.
        if element==QStyle.PrimitiveElement.PE_FrameFocusRect and isinstance(widget,(QPushButton,QToolButton)):return
        if element==QStyle.PrimitiveElement.PE_FrameFocusRect and isinstance(widget,QCheckBox) and not option.state & QStyle.StateFlag.State_KeyboardFocusChange:return
        if element==QStyle.PrimitiveElement.PE_FrameFocusRect:
            view=widget if isinstance(widget,QAbstractItemView) else widget.parentWidget() if widget else None
            if isinstance(view,QAbstractItemView) and view.selectionBehavior()==QAbstractItemView.SelectionBehavior.SelectRows:return
            if isinstance(widget,QComboBox) and widget.property('moleculeResultControl'):return
        super().drawPrimitive(element,option,painter,widget)


def apply(application, preferences):
    if not getattr(application,'_fglab_native_effects',False):
        application._fglab_native_effects=True
        application.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo,False)
        base=QStyleFactory.create(application.style().objectName())
        if base is not None:application.setStyle(StudioFocusStyle(base))
    p = palette(preferences)
    colors = QPalette()
    roles = {'Window': 'shell', 'WindowText': 'ink', 'Base': 'raised',
             'AlternateBase': 'panel', 'Text': 'ink', 'Button': 'raised',
             'ButtonText': 'ink', 'Highlight': 'selected', 'HighlightedText': 'selectionInk',
             'ToolTipBase': 'panel', 'ToolTipText': 'ink', 'Mid':'outline', 'Midlight':'muted', 'Light':'hover', 'Dark':'selected', 'Link':'accent', 'LinkVisited':'disabled'}
    for role, name in roles.items():
        colors.setColor(getattr(QPalette.ColorRole, role), QColor(p[name]))
    for role in ('Text', 'ButtonText', 'WindowText'):
        colors.setColor(QPalette.ColorGroup.Disabled, getattr(QPalette.ColorRole, role), QColor(p['disabled']))
    if application.palette()!=colors:application.setPalette(colors)
    font = QFont();font.setFamilies(['Segoe UI Variable Text','Segoe UI','Arial','DejaVu Sans'])
    font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    font.setPixelSize(13)
    if application.font()!=font:application.setFont(font)
    # Local roles, with native QWidget focus/keyboard semantics retained.
    css='''
      QPushButton {background:palette(base);color:palette(window-text);padding:6px 10px;border:1px solid palette(mid);border-radius:7px;outline:0;}
      QPushButton:hover {background: palette(light);}
      QPushButton:pressed, QPushButton:checked {background: palette(highlight);color:palette(highlighted-text);}
      QPushButton:focus {border-color: palette(link);}
      QPushButton:disabled {color: palette(link-visited);}
      QToolButton {background:palette(base);color:palette(window-text);border:1px solid palette(mid);border-radius:6px;padding:0px;outline:0;}
      QToolButton:hover {background:palette(light);}
      QToolButton:pressed,QToolButton:checked {background:palette(highlight);color:palette(highlighted-text);}
      QToolButton:focus {border-color:palette(link);}
      QToolButton:disabled {color:palette(link-visited);}
      QPushButton[wizardSegment="true"] {border-radius:4px;font-size:14px;padding:4px 8px;}
      QPushButton[wizardSegment="true"]:checked {border-radius:20px;border:2px solid palette(link);background:palette(highlight);}
      QPushButton[suggestionChip="true"] {border-radius:12px;padding:0px 10px;font-size:12px;}
      QAbstractItemView {background:palette(alternate-base);color:palette(window-text);border:1px solid palette(mid);selection-background-color:palette(highlight);selection-color:palette(window-text);}
      QHeaderView::section {background:palette(base);color:palette(midlight);padding:4px 6px;border:0;border-bottom:1px solid palette(mid);}
      QTableCornerButton::section {background:palette(base);border:0;border-bottom:1px solid palette(mid);}
      QPushButton[studioRole] {background:palette(button);color:palette(button-text);border-color:palette(mid);font-size:11px;padding:0px 7px;}
      QPushButton[studioRole]:hover {background:palette(light);}
      QPushButton[studioRole]:pressed {background:palette(dark);}
      QPushButton[studioRole]:checked {background:palette(highlight);color:palette(highlighted-text);border-color:palette(link);}
      QPushButton[studioRole="element"] {padding:0px;font-size:11px;background:palette(button);}
      QPushButton[studioRole="primary"] {background:palette(button);color:palette(button-text);border-color:palette(mid);}
      QPushButton[studioRole="primary"]:hover {background:palette(light);}
      QPushButton[transferRole] {background:palette(button);color:palette(button-text);border-color:palette(mid);font-size:12px;padding:0px 10px;min-height:32px;}
      QPushButton[transferRole]:hover {background:palette(light);}
      QPushButton[transferRole="primary"] {background:palette(button);color:palette(button-text);border-color:palette(mid);}
      QPushButton[transferRole="primary"]:hover {background:palette(light);}
      QLineEdit,QAbstractSpinBox,QComboBox {background:palette(base);color:palette(window-text);border:1px solid palette(mid);border-radius:6px;padding:5px 6px;selection-background-color:palette(highlight);}
      QComboBox {combobox-popup:0;}
      QLineEdit:focus,QAbstractSpinBox:focus,QComboBox:focus {border-color:palette(link);}
      QLineEdit:disabled,QAbstractSpinBox:disabled,QComboBox:disabled {color:palette(link-visited);}
      QGroupBox {border:1px solid palette(mid);border-radius:7px;margin-top:14px;padding:10px 8px 8px 8px;}
      QGroupBox::title {subcontrol-origin:margin;left:9px;color:palette(midlight);}
      QTabWidget::pane {border:1px solid palette(mid);}
      QTabBar::tab {background:palette(alternate-base);color:palette(midlight);padding:7px 12px;}
      QTabBar::tab:selected {background:palette(highlight);color:palette(window-text);}
      QToolButton#appMenu::menu-indicator {image:none;width:0px;height:0px;}
      QMenu {background:palette(alternate-base);color:palette(window-text);border:1px solid palette(mid);padding:4px;}
      QMenu::item {background:transparent;color:palette(window-text);padding:6px 25px 6px 22px;}
      QMenu::item:selected {background:palette(highlight);color:palette(highlighted-text);}
      QMenu::item:disabled {color:palette(link-visited);}
      QMenu::separator {height:1px;background:palette(mid);margin:4px 6px;}
      QComboBox QAbstractItemView {background:palette(alternate-base);color:palette(window-text);selection-background-color:palette(highlight);selection-color:palette(window-text);outline:0;}
      QToolTip {background:palette(alternate-base);color:palette(window-text);border:1px solid palette(mid);padding:5px;}
      QSplitter::handle {background: palette(mid);}
      QAbstractScrollArea::corner {background:palette(window);border:0px;}
      QScrollBar:vertical {background:palette(window);width:12px;margin:12px 0px;border:0px;}
      QScrollBar:horizontal {background:palette(window);height:12px;margin:0px 12px;border:0px;}
      QScrollBar::handle:vertical {background:palette(mid);min-height:28px;border:2px solid palette(window);border-radius:5px;}
      QScrollBar::handle:horizontal {background:palette(mid);min-width:28px;border:2px solid palette(window);border-radius:5px;}
      QScrollBar::handle:hover {background:palette(midlight);}
      QScrollBar::handle:pressed {background:palette(link);}
      QScrollBar::handle:disabled {background:palette(base);}
      QScrollBar::sub-line:vertical {background:palette(base);border:0px;height:12px;subcontrol-position:top;subcontrol-origin:margin;}
      QScrollBar::add-line:vertical {background:palette(base);border:0px;height:12px;subcontrol-position:bottom;subcontrol-origin:margin;}
      QScrollBar::sub-line:horizontal {background:palette(base);border:0px;width:12px;subcontrol-position:left;subcontrol-origin:margin;}
      QScrollBar::add-line:horizontal {background:palette(base);border:0px;width:12px;subcontrol-position:right;subcontrol-origin:margin;}
      QScrollBar::sub-line:hover,QScrollBar::add-line:hover {background:palette(light);}
      QScrollBar::sub-line:pressed,QScrollBar::add-line:pressed {background:palette(highlight);}
      QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
      QSlider::groove:horizontal {height:4px;background:palette(base);border:1px solid palette(mid);border-radius:2px;}
      QSlider::groove:vertical {width:4px;background:palette(base);border:1px solid palette(mid);border-radius:2px;}
      QSlider::sub-page:horizontal,QSlider::add-page:vertical {background:palette(link);border-radius:2px;}
      QSlider::handle:horizontal {width:14px;margin:-6px 0px;background:palette(midlight);border:1px solid palette(mid);border-radius:7px;}
      QSlider::handle:vertical {height:14px;margin:0px -6px;background:palette(midlight);border:1px solid palette(mid);border-radius:7px;}
      QSlider::handle:hover,QSlider::handle:pressed {background:palette(link);}
      QSlider::handle:disabled {background:palette(link-visited);}
      QSlider::handle:focus {border-color:palette(link);}    '''
    # Keep the application QSS invariant; setStyleSheet on QApplication
    # repolishes all loaded workspaces, even when a palette alone changed.
    css+='QPushButton:disabled,QToolButton:disabled {color:palette(link-visited);}'
    from .theme_binding import ControlSkin
    skin=getattr(application,'_fglab_control_skin',None)
    if skin is None:skin=ControlSkin(application);application._fglab_control_skin=skin
    if application.styleSheet()!=css:application.setStyleSheet(css)
    skin.palette_changed(p)
    from .interaction import install_tooltips
    install_tooltips(application,p)
    return p


class StatusDot(QWidget):
    def __init__(self, color, diameter=7, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.setFixedSize(diameter, diameter)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(self.color)
        painter.setBrush(self.color)
        painter.drawEllipse(self.rect().adjusted(1, 1, -1, -1))
