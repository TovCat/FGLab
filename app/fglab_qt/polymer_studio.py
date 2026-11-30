"""Polymer work area and inspector; the native scene and forms remain mounted."""
from PySide6.QtWidgets import (QBoxLayout, QComboBox, QFrame, QLabel, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)
from .theme_binding import style
from .control_states import paper_disabled


def column(widget, margin=9, spacing=7):
    box = QVBoxLayout(widget)
    box.setContentsMargins(margin, margin, margin, margin)
    box.setSpacing(spacing)
    return box


def caption(value='', *, bold=False):
    from PySide6.QtCore import Qt
    label = QLabel(value)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    if bold:
        label.setProperty('polyHeading', True)
    return label


def card(title):
    widget = QFrame()
    widget.setProperty('polyCard', True)
    layout = column(widget)
    if title:
        layout.addWidget(caption(title, bold=True))
    return widget, layout


class StudioColumns(QWidget):
    def __init__(self):
        super().__init__()
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(8)
        self.work = QWidget()
        self.work.setMinimumWidth(0)
        self.work.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.center = column(self.work, 0)
        self.row.addWidget(self.work, 1)
        self.scroll = QScrollArea()
        self.scroll.setObjectName('polyInspector')
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        body = QWidget()
        self.side = column(body, 2)
        self.scroll.setWidget(body)
        self.row.addWidget(self.scroll)
        self._wide = None

    def resizeEvent(self, event):
        width, height = event.size().width(), event.size().height()
        sidebar = 328 if width >= 1000 else 304 if width >= 760 else 0
        if sidebar != self._wide:
            self._wide = sidebar
            if sidebar:
                self.row.setDirection(QBoxLayout.Direction.LeftToRight)
                self.scroll.setFixedWidth(sidebar)
            else:
                self.scroll.setMinimumWidth(0)
                self.scroll.setMaximumWidth(16777215)
                self.row.setDirection(QBoxLayout.Direction.TopToBottom)
        self.scroll.setMaximumHeight(16777215 if sidebar else max(158, height*2//5))
        super().resizeEvent(event)


def theme(panel, p):
    graphite = p['paperWorkbench']
    paper, card_color, ink, muted, rule, active, accent = (
        ('#edf2ef','#ffffff','#23363d','#52676b','#d6e1dc','#e5f2ed','#176e72') if graphite else
        (p['shell'],p['panel'],p['ink'],p['muted'],p['outline'],p['selected'],p['accent']))
    from .icons import icon
    for i,key in enumerate(('link','list','plot')):panel.tabs.setTabIcon(i,icon('work:'+key,muted,16,panel.devicePixelRatioF()))
    panel.tabs.tabBar().setExpanding(False)
    for button,key in [(panel.choose_repeat,'plus'),(panel.series_button,'arrow')]:
        color='#ffffff' if graphite else p['accentInk']
        button.setIcon(icon('work:'+key,color,15,panel.devicePixelRatioF()))
    style(panel, f'''
      QWidget#polyContext {{background:{p['panel']};border:1px solid {p['outline']};border-radius:6px;}}
      QWidget#polyContext QLabel {{color:{p['ink']};background:transparent;}}
      QWidget#polyBody,QScrollArea#polyInspector,QScrollArea#polyInspector QWidget {{background:{paper};}}
      QWidget#polyBody QLabel {{color:{ink};background:transparent;}}
      QWidget#polyBody QLabel[polyHeading="true"] {{font-size:15px;font-weight:650;}}
      QWidget#polyBody QFrame[polyCard="true"],QScrollArea#polyInspector QFrame[polyCard="true"] {{
        background:{card_color};border:1px solid {rule};border-radius:8px;
      }}
      QLabel#polyContextKind {{font-size:11px;}}
      QTabWidget#polyTabs {{background:{paper};}}
      QTabWidget#polyTabs > QTabBar {{background:{paper};}}
      QTabWidget#polyTabs::pane {{border:0;}}
      QTabWidget#polyTabs > QTabBar::tab {{padding:8px 15px;background:{paper};color:{muted};border-bottom:2px solid {rule};}}
      QTabWidget#polyTabs > QTabBar::tab:selected {{color:{ink};border-color:{accent};font-weight:650;}}
      QWidget#polyBody QPushButton {{color:{ink};background:{card_color};border:1px solid {rule};border-radius:5px;padding:4px 7px;}}
      QWidget#polyBody QPushButton:hover:enabled,QWidget#polyBody QPushButton:checked {{background:{active};border-color:{accent};}}
      QWidget#polyBody QPushButton:focus {{border-color:{accent};}}
      QWidget#polyBody QPushButton:disabled {{color:{muted};background:{paper};}}
      QWidget#polyBody QPushButton[polyPrimary="true"]:enabled {{color:{'#ffffff' if graphite else p['accentInk']};background:{accent};border-color:{accent};}}
      QWidget#polyBody QPushButton[polyPrimary="true"]:hover:enabled {{border-color:{ink};}}
      QWidget#polyBody QCheckBox {{color:{ink};}}
      QWidget#polyBody QLineEdit,QWidget#polyBody QAbstractSpinBox {{color:{ink};background:{card_color};border:1px solid {rule};border-radius:5px;}}
      QWidget#polyBody QAbstractSpinBox QLineEdit {{color:{ink};background:transparent;border:0;}}
      QWidget#polyBody QLineEdit:focus {{border-color:{accent};}}
    '''+paper_disabled(card_color,'QWidget#polyBody QPushButton','QWidget#polyBody QToolButton'))
    panel._studio_combo_colors=dict(paper=card_color,border=rule,ink=ink,dim=muted,accent=accent,
                                   hover=active,selected=active,panel=card_color)
    bind_combos(panel.findChildren(QComboBox),p,card_color,ink,muted,rule,active,accent)
    if panel.result_widget:theme_result(panel.result_widget,p)

def bind_combos(combos,p,card_color,ink,muted,rule,active,accent):
    from PySide6.QtWidgets import QApplication
    from .combo_style import bind
    colors=dict(paper=card_color,border=rule,ink=ink,dim=muted,accent=accent,hover=active,selected=active,panel=card_color)
    for combo in combos:
        bind(combo,QApplication.instance(),p,result_colors=colors)


def theme_result(view,p):
    graphite=p['paperWorkbench']
    card_color,ink,muted,rule,active,accent=(
        ('#f7faf8','#23363d','#52676b','#d5e2dc','#def0e8','#357d73') if graphite else
        (p['panel'],p['ink'],p['muted'],p['outline'],p['selected'],p['accent']))
    for title,button in getattr(view,'result_commands',{}).items():
        from .icons import icon
        button.setIcon(icon('work:'+title,'#ffffff' if button.property('polyPrimary') and graphite else muted,14,view.devicePixelRatioF()))
    style(view.table,f"""
        QTreeWidget {{background:{card_color};color:{ink};border:1px solid {rule};
                      selection-background-color:{active};selection-color:{ink};}}
        QHeaderView::section {{background:{active};color:{ink};border:0;padding:6px;}}
        QTreeWidget::item:selected {{background:{active};color:{ink};}}
        QTreeWidget::item {{height:25px;padding:2px 4px;}}
    """)
    bind_combos((view.source_choice,view.property_choice),p,card_color,ink,muted,rule,active,accent)
