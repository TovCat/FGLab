"""Settings-only theme roles and section widgets."""
from .control_states import paper_disabled
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from fglab_core.gui_themes import palette
from .theme_binding import style
from .theme_assets import control_arrows


def column(widget,margins=(0,0,0,0),spacing=7):
    box=QVBoxLayout(widget);box.setContentsMargins(*margins);box.setSpacing(spacing)
    return box


def text(value='',role='body',wrap=True):
    label=QLabel(value)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap);label.setProperty('settingText',role)
    return label


def section(page,title,note=''):
    frame=QFrame();frame.setProperty('settingCard',True)
    from PySide6.QtWidgets import QSizePolicy
    frame.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Maximum)
    box=column(frame,(13,10,13,11),7);box.setAlignment(Qt.AlignmentFlag.AlignTop)
    box.addWidget(text(title,'section'))
    if note:box.addWidget(text(note,'muted'))
    page.addWidget(frame)
    return box


def code(widget):
    widget.setReadOnly(True)
    widget.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))


def apply(dialog,preferences):
    from PySide6.QtWidgets import QApplication
    p=palette(preferences);light=p['paperWorkbench'] or (preferences.get('gui_theme')=='teal' and preferences.get('gui_light_panels',True))
    c=dict(rail=p['sidebar'],railInk=p['ink'],railMuted=p['muted'],railField=p['raised'],
           railBorder=p['outline'],nav=p['selected'],railHover=p['navHover'],navMark=p['accent'],
           paper=p['shell'],card=p['panel'],field=p['raised'],footer=p['panel'],ink=p['ink'],
           muted=p['muted'],rule=p['outline'],border=p['outline'],focus=p['accent'],selected=p['selected'],
           action=p['action'],actionInk=p['actionInk'],actionHover=p['actionHover'],bad=p['bad'],dim=p['disabled'])
    if light:
        c.update(paper='#f4f6f3',card='#ffffff',field='#ffffff',footer='#fafcfb',ink='#283e46',
                 muted='#4b656d',rule='#dce6e1',border='#cbdad4',focus='#297a74',selected='#e5f1ec',
                 action='#346c76',actionInk='#f4fffc',actionHover='#42818a',bad='#8c382e',dim='#64787b')
    arrows=control_arrows(QApplication.instance(),c['muted'],c['dim'])
    style(dialog,f'''
    QDialog#settingsStudio {{background:{c['paper']};}}
    QDialog#settingsStudio QWidget#settingsRail {{background:{c['rail']};border-right:1px solid {c['railBorder']};}}
    QDialog#settingsStudio QWidget#settingsRight,QDialog#settingsStudio QWidget#settingsPage,
    QDialog#settingsStudio QScrollArea#settingsScroll,QDialog#settingsStudio QWidget#settingsScrollViewport {{background:{c['paper']};border:0;}}
    QDialog#settingsStudio QWidget#settingsFooter {{background:{c['footer']};border-top:1px solid {c['rule']};}}
    QDialog#settingsStudio QFrame[settingCard="true"] {{background:{c['card']};border:1px solid {c['rule']};border-radius:8px;}}
    QDialog#settingsStudio QLabel[settingText] {{background:transparent;color:{c['ink']};}}
    QDialog#settingsStudio QLabel[settingText="muted"] {{color:{c['muted']};}}
    QDialog#settingsStudio QLabel[settingText="error"] {{color:{c['bad']};}}
    QDialog#settingsStudio QLabel[settingText="title"] {{font-size:24px;font-weight:650;}}
    QDialog#settingsStudio QLabel[settingText="section"] {{font-size:15px;font-weight:650;}}
    QDialog#settingsStudio QLabel[settingText="strong"] {{font-size:15px;font-weight:650;}}
    QDialog#settingsStudio QWidget[settingBadge="true"] {{background:{c['selected']};border-radius:6px;}}
    QDialog#settingsStudio QLabel[settingText="summary"] {{color:{c['ink']};background:{c['selected']};padding:8px;border-radius:6px;font-weight:600;}}
    QDialog#settingsStudio QLabel[settingText="rail"] {{color:{c['railMuted']};font-size:11px;font-weight:600;}}
    QDialog#settingsStudio QLineEdit#settingsSearch {{color:{c['railInk']};background:{c['railField']};border:1px solid {c['railBorder']};border-radius:6px;padding:3px 6px;min-height:27px;}}
    QDialog#settingsStudio QLineEdit#settingsSearch:focus {{border-color:{c['navMark']};}}
    QDialog#settingsStudio QListWidget#settingsNavigation {{background:transparent;color:{c['railInk']};border:0;outline:0;}}
    QDialog#settingsStudio QListWidget#settingsNavigation::item {{padding:6px 8px;border:1px solid transparent;border-radius:6px;}}
    QDialog#settingsStudio QListWidget#settingsNavigation::item:selected {{background:{c['nav']};color:{c['railInk']};border-color:{c['railBorder']};border-left:3px solid {c['navMark']};}}
    QDialog#settingsStudio QListWidget#settingsNavigation::item:hover:!selected {{background:{c['railHover']};}}
    QDialog#settingsStudio QListWidget#settingsMatches {{background:{c['card']};color:{c['ink']};border:1px solid {c['rule']};border-radius:7px;outline:0;}}
    QDialog#settingsStudio QListWidget#settingsMatches::item {{padding:5px 10px;border-radius:4px;border-bottom:1px solid {c['rule']};}}
    QDialog#settingsStudio QListWidget#settingsMatches::item:selected,QDialog#settingsStudio QListWidget#settingsMatches::item:hover {{background:{c['selected']};color:{c['ink']};}}
    QDialog#settingsStudio QLineEdit[settingControl="true"],QDialog#settingsStudio QComboBox[settingControl="true"],
    QDialog#settingsStudio QPlainTextEdit[settingControl="true"],QDialog#settingsStudio QTreeWidget[settingControl="true"],
    QDialog#settingsStudio QPushButton[settingControl="true"] {{
        background:{c['field']};color:{c['ink']};border:1px solid {c['border']};border-radius:6px;min-height:27px;padding:0px 8px;}}
    QDialog#settingsStudio QLineEdit[settingControl="true"]:focus,QDialog#settingsStudio QComboBox[settingControl="true"]:focus,
    QDialog#settingsStudio QPushButton[settingControl="true"]:focus,QDialog#settingsStudio QCheckBox[settingControl="true"]:focus {{border-color:{c['focus']};}}
    QDialog#settingsStudio QComboBox[settingControl="true"] {{padding-right:24px;combobox-popup:0;}}
    QDialog#settingsStudio QComboBox[settingControl="true"]::drop-down {{subcontrol-origin:padding;subcontrol-position:right;width:22px;border:0;}}
    QDialog#settingsStudio QComboBox[settingControl="true"]::down-arrow {{image:url("{arrows['down']}");width:12px;height:12px;}}
    QDialog#settingsStudio QComboBox[settingControl="true"]::down-arrow:disabled {{image:url("{arrows['down_disabled']}");}}
    QDialog#settingsStudio QPushButton[settingControl="true"]:hover {{background:{c['selected']};}}
    QDialog#settingsStudio QPushButton[settingControl="true"]:pressed {{border-color:{c['focus']};background:{c['selected']};}}
    QDialog#settingsStudio QPushButton[settingControl="true"]:checked {{background:{c['selected']};color:{c['ink']};}}
    QDialog#settingsStudio QPushButton#settingsSave {{background:{c['action']};color:{c['actionInk']};font-weight:650;}}
    QDialog#settingsStudio QPushButton#settingsSave:hover {{background:{c['actionHover']};}}
    QDialog#settingsStudio QPushButton[settingControl="true"]:disabled,QDialog#settingsStudio QLineEdit[settingControl="true"]:disabled,
    QDialog#settingsStudio QCheckBox[settingControl="true"]:disabled {{color:{c['dim']};background:{c['paper']};}}
    QDialog#settingsStudio QCheckBox[settingControl="true"] {{color:{c['ink']};spacing:7px;border:1px solid transparent;padding:2px;}}
    QDialog#settingsStudio QCheckBox[settingControl="true"]::indicator {{width:13px;height:13px;background:{c['field']};border:1px solid {c['border']};border-radius:4px;}}
    QDialog#settingsStudio QCheckBox[settingControl="true"]::indicator:checked {{background:{c['focus']};border:3px solid {c['field']};width:9px;height:9px;}}
    QDialog#settingsStudio QCheckBox[settingControl="true"]::indicator:!disabled:hover {{border-color:{c['focus']};}}
    QDialog#settingsStudio QCheckBox[settingControl="true"]::indicator:disabled {{border-color:{c['rule']};}}
    QDialog#settingsStudio QCheckBox[settingControl="true"]::indicator:checked:disabled {{background:{c['dim']};border-color:{c['field']};}}
    QDialog#settingsStudio QSlider::groove:horizontal {{height:4px;border-radius:2px;background:{c['border']};}}
    QDialog#settingsStudio QSlider::sub-page:horizontal {{height:4px;border-radius:2px;background:{c['focus']};}}
    QDialog#settingsStudio QSlider::handle:horizontal {{width:12px;height:12px;margin:-5px 0;background:{c['field']};border:1px solid {c['focus']};border-radius:6px;}}
    QDialog#settingsStudio QSlider::handle:horizontal:hover,QDialog#settingsStudio QSlider::handle:horizontal:focus {{background:{c['selected']};}}
    QDialog#settingsStudio QTreeWidget[settingControl="true"]::item:selected {{background:{c['selected']};color:{c['ink']};}}
    '''+paper_disabled(c['field'],'QDialog#settingsStudio QPushButton[settingControl="true"]','QDialog#settingsStudio QPushButton#settingsSave'))
    dialog._fglab_caption_palette={'caption':p['sidebar'],'captionInk':p['ink']}
    dialog._settings_colors=c
    return c,p


def control(widget):
    widget.setProperty('settingControl',True)
    return widget


class ThemeSample(QFrame):
    def __init__(self, choose):
        from PySide6.QtWidgets import QPushButton
        super().__init__()
        def swatch(title,role):
            w=QPushButton(title);w.setToolTip('Изменить цвет: '+title.replace('\n',' / '));w.clicked.connect(lambda:choose(role));return w
        self.setFixedHeight(119)
        area=column(self,(0,0,0,0),0)
        self.head=swatch('FGLab   ·   Предпросмотр темы','sidebar')
        area.addWidget(self.head)
        from PySide6.QtWidgets import QHBoxLayout
        row=QHBoxLayout();row.setContentsMargins(0,0,0,0);row.setSpacing(0)
        self.rail=swatch('Панели','panel')
        self.rail.setFixedWidth(103);row.addWidget(self.rail)
        self.paper=swatch('Фон приложения','shell')
        row.addWidget(self.paper,1);area.addLayout(row,1)

    def recolor(self,p,overrides=None):
        overrides=overrides or {}
        mixed=p['paperWorkbench']
        for widget,bg,ink,pad in ((self.head,'header','wordmark',7),
            (self.rail,'workCard' if mixed and 'panel' not in overrides else 'panel','workInk' if mixed else 'muted',8),
            (self.paper,'workPaper' if mixed and 'shell' not in overrides else 'shell','workInk' if mixed else 'ink',12)):
            from fglab_core.gui_themes import readable
            style(widget,f'QPushButton {{background:{p[bg]};color:{readable(p[ink],p[bg])};padding:{pad}px;text-align:left;border:1px solid transparent;border-radius:0;}} QPushButton:hover,QPushButton:focus {{border-color:{p["accent"]};}}')
        style(self,f'ThemeSample {{border:1px solid {p["outline"]};}}')


class SettingsColumns(QWidget):
    """Stack sections inside the vertical scroll area at compact widths."""
    def __init__(self):
        super().__init__()
        from PySide6.QtWidgets import QBoxLayout, QSizePolicy
        self.row=QBoxLayout(QBoxLayout.Direction.LeftToRight,self)
        self.row.setContentsMargins(0,0,0,0);self.row.setSpacing(10)
        self.row.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Maximum)

    def minimumSizeHint(self):
        from PySide6.QtCore import QSize
        return QSize(0,super().minimumSizeHint().height())

    def resizeEvent(self,event):
        from PySide6.QtWidgets import QBoxLayout
        vertical=event.size().width()<610
        direction=QBoxLayout.Direction.TopToBottom if vertical else QBoxLayout.Direction.LeftToRight
        if self.row.direction()!=direction:
            self.row.setDirection(direction)
            for i,stretch in enumerate((13,10)):self.row.setStretch(i,0 if vertical else stretch)
            self.updateGeometry()
        super().resizeEvent(event)
