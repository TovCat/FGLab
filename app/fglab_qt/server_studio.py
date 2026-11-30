"""Palette and layout helpers local to the independent server window."""
from .control_states import paper_disabled
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout, QLabel, QWidget
from fglab_core.gui_themes import palette
from .theme_binding import style
from .theme_assets import control_arrows
from .icons import icon


def label(text='',role=''):
    result=QLabel(text);result.setTextFormat(Qt.TextFormat.PlainText)
    if role:result.setProperty('serverText',role)
    return result


def column(widget,margins=(8,8,8,8),spacing=7):
    layout=QVBoxLayout(widget);layout.setContentsMargins(*margins);layout.setSpacing(spacing);return layout


def row(widget=None,spacing=7):
    layout=QHBoxLayout(widget);layout.setContentsMargins(0,0,0,0);layout.setSpacing(spacing);return layout


def card(title=''):
    widget=QWidget();widget.setProperty('serverCard',True);layout=column(widget,(10,9,10,9))
    if title:layout.addWidget(label(title,'serverHeading'))
    return widget,layout


def skin(window):
    p=palette(window.preferences)
    graphite=p['paperWorkbench']
    c=dict(bg=p['shell'],card=p['panel'],input=p['raised'],muted=p['muted'],ink=p['ink'],
           rule=p['outline'],selected=p['selected'],accent=p['accent'],accent_ink=p['accentInk'],log='#14212c')
    if graphite:c.update(bg='#f1f5f3',card='#ffffff',input='#fafcfb',muted='#516b73',
                         ink='#253841',rule='#dbe5e1',selected='#e4f2ee',accent='#176e70',accent_ink='#ffffff')
    # Unstyled viewports, spacers, splitter handles and disabled notebook
    # pages otherwise inherit the application's dark Window/Base brushes.
    from PySide6.QtGui import QPalette,QColor
    pal=QPalette(window.work_area.palette())
    for role,key in [('Window','bg'),('Base','card'),('AlternateBase','input'),('Text','ink'),('WindowText','ink'),('Button','input'),('ButtonText','ink'),('Highlight','selected'),('HighlightedText','ink'),('Mid','rule'),('Dark','rule'),('Light','input')]:
        pal.setColor(getattr(QPalette.ColorRole,role),QColor(c[key]))
    window.work_area.setPalette(pal);window.work_area.setAutoFillBackground(True)
    css=f'''
    QWidget#serverMast {{background:{p['header']};border-bottom:1px solid {p['outline']};}}
    QWidget#serverStudio QPushButton#serverMastAction {{background:{p['raised']};border:1px solid {p['outline']};padding:0;}}
    QWidget#serverStudio QPushButton#serverMastAction:hover {{background:{p['selected']};}}
    QWidget#serverMast QLabel[serverText="serverLed"] {{color:{p['good']};font-size:10px;}}
    QWidget#serverMast QLabel[serverText="serverBrand"] {{color:{p['ink']};background:transparent;}}
    QWidget#serverMast QLabel[serverText="serverVersion"] {{color:{p['muted']};background:transparent;}}
    QWidget#serverStudio QSplitter::handle {{background:{c['bg']};}}
    QWidget#serverStudio QHeaderView,QWidget#serverStudio QTabBar {{background:{c['card']};}}
    QWidget#serverStudio QTableCornerButton::section {{background:{c['input']};border:0;}}
    QWidget#serverStudio QTableView::item {{border:0;border-bottom:1px solid {c['rule']};}}
    QWidget#serverStudio QCheckBox,QWidget#serverStudio QLabel {{background:transparent;}}
    QWidget#serverStudio QScrollBar {{background:{c['bg']};}}
    QWidget#serverStudio QScrollBar::handle {{background:{c['rule']};border-radius:4px;}}
    
    QWidget#serverStudio {{background:{c['bg']};}}
    QWidget[serverPage="true"] {{background:{c['bg']};}}
    QWidget#serverRail {{background:{p['sidebar']};border-right:1px solid {p['outline']};}}
    QLabel[serverText] {{background:transparent;color:{c['ink']};}}
    QLabel[serverText="serverBrand"] {{font-size:17px;font-weight:650;color:{p['ink']};padding:7px 4px;}}
    QLabel[serverText="serverVersion"] {{color:{p['muted']};font-size:11px;padding-left:6px;}}
    QLabel[serverText="serverTitle"] {{font-size:25px;font-weight:650;}}
    QLabel[serverText="serverHeading"] {{font-size:15px;font-weight:650;}}
    QLabel[serverText="serverMetric"] {{font-size:15px;font-weight:650;}}
    QLabel[serverText="serverSubtle"] {{color:{c['muted']};}}
    QWidget#serverStudio QLabel[serverText="serverBanner"] {{background:{c['selected']};border-radius:6px;padding:6px;}}
    QWidget[serverCard="true"] {{background:{c['card']};border:1px solid {c['rule']};border-radius:8px;}}
    QPushButton[serverNav="true"] {{text-align:left;color:{p['ink']};background:transparent;border:1px solid transparent;
                                    padding:7px;border-radius:6px;}}
    QPushButton[serverNav="true"]:checked {{background:{p['selected']};border-left:3px solid {p['accent']};}}
    QPushButton[serverNav="true"]:hover {{background:{p['navHover']};}}
    QPushButton[serverNav="true"]:focus {{border-color:{p['accent']};}}
    QWidget#serverStudio QPushButton,QWidget#serverStudio QLineEdit,QWidget#serverStudio QComboBox {{
        color:{c['ink']};background:{c['input']};border:1px solid {c['rule']};border-radius:6px;padding:4px 7px;min-height:20px;}}
    QWidget#serverStudio QPushButton:hover,QWidget#serverStudio QPushButton:pressed {{background:{c['selected']};}}
    QWidget#serverStudio QPushButton:focus,QWidget#serverStudio QLineEdit:focus,QWidget#serverStudio QComboBox:focus {{border-color:{c['accent']};}}
    QWidget#serverStudio QPushButton:disabled {{color:{c['muted']};background:{c['bg']};}}
    QWidget#serverStudio QPushButton[serverPrimary="true"]:enabled {{background:{c['accent']};color:{c['accent_ink']};border-color:{c['accent']};font-weight:650;}}
    QWidget#serverStudio QPushButton[serverPrimary="true"]:hover {{border-color:{c['ink']};}}
    QWidget#serverStudio QPushButton[serverNav="true"] {{color:{p['ink']};background:transparent;border:1px solid transparent;}}
    QWidget#serverStudio QPushButton[serverNav="true"]:checked {{background:{p['selected']};border-left:3px solid {p['accent']};}}
    QWidget#serverStudio QPushButton[serverNav="true"]:hover {{background:{p['navHover']};}}
    QWidget#serverStudio QPushButton[serverNav="true"]:focus {{border-color:{p['accent']};}}
    QWidget#serverStudio QLabel,QWidget#serverStudio QCheckBox {{color:{c['ink']};}}
    QWidget#serverRail QLabel[serverText="serverBrand"] {{color:{p['ink']};}}
    QWidget#serverRail QLabel[serverText="serverVersion"] {{color:{p['muted']};}}
    QWidget#serverStudio QTabBar::tab:hover {{background:{c['selected']};}}
    QWidget#serverStudio QTabWidget::pane {{border:1px solid {c['rule']};}}
    QWidget#serverStudio QTableView,QWidget#serverStudio QListWidget,QWidget#serverStudio QPlainTextEdit {{
        background:{c['card']};alternate-background-color:{c['input']};color:{c['ink']};border:1px solid {c['rule']};
        selection-background-color:{c['selected']};selection-color:{c['ink']};gridline-color:{c['rule']};}}
    QWidget#serverStudio QHeaderView::section {{background:{c['input']};color:{c['muted']};padding:5px;border:0;border-bottom:1px solid {c['rule']};}}
    QWidget#serverStudio QTableView::item:selected {{background:{c['selected']};color:{c['ink']};}}
    QWidget#serverStudio QScrollArea {{background:{c['bg']};border:0;}}
    QWidget#serverStudio QWidget[serverSheet="true"] {{background:{c['card']};color:{c['ink']};}}
    QWidget#serverStudio QWidget[serverSheet="true"] QLabel {{background:transparent;color:{c['ink']};}}
    QWidget#serverStudio QTabBar::tab {{background:{c['bg']};color:{c['ink']};padding:6px 12px;border:1px solid {c['rule']};}}
    QWidget#serverStudio QTabBar::tab:selected {{background:{c['selected']};color:{c['ink']};border-bottom:2px solid {c['accent']};}}
    QWidget#serverStudio QPlainTextEdit#serverTaskLog {{background:{c['log']};color:#dbe9ee;selection-background-color:#40647c;selection-color:white;}}
    '''
    style(window.centralWidget(),css+paper_disabled(c['card'],'QWidget[serverPage="true"] QPushButton','QWidget[serverCard="true"] QPushButton'))
    window.wordmark.set_colors(p['wordmark'],p['wordmarkAccent'])
    for key,button in window.mast_buttons.items():button.setIcon(icon('server_'+key,p['ink'],16,window.devicePixelRatioF()))
    for b in window.nav.values():
        b.setIcon(icon('server_'+b.property('serverIcon'),p['muted'],18,window.devicePixelRatioF()))
        b.setIconSize(QSize(18,18))
    from PySide6.QtWidgets import QComboBox
    from .combo_style import bind
    roles=dict(paper=c['input'],border=c['rule'],ink=c['ink'],dim=c['muted'],accent=c['accent'],
               hover=c['selected'],selected=c['selected'],panel=c['card'])
    for combo in window.findChildren(QComboBox):bind(combo,QApplication.instance(),p,result_colors=roles)
    from .window_chrome import apply
    apply(window,p)
