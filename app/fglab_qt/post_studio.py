"""Local postprocessing shell; the scientific canvas remains a native widget."""
from .control_states import paper_disabled
from PySide6.QtCore import Qt, QEvent, QRect, QPropertyAnimation, QEasingCurve, QTimer, QSize
from PySide6.QtGui import QColor, QPainter, QPen, QPalette
from PySide6.QtWidgets import (QApplication, QWidget, QScrollArea, QPushButton, QLabel, QLineEdit, QCheckBox, QToolButton,
                               QBoxLayout, QVBoxLayout, QHBoxLayout, QFrame, QSizePolicy)
from .icons import icon
from .interaction import reduced_motion
from .theme_binding import style
from .post_state import TOOLS

def caption(text='', role=''):
    label=QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    if role:label.setProperty('postText',role)
    label.setWordWrap(True)
    return label

def row(widget=None, spacing=6):
    layout=QHBoxLayout(widget);layout.setContentsMargins(0,0,0,0);layout.setSpacing(spacing)
    return layout

def column(widget=None, margins=(0,0,0,0), spacing=6):
    layout=QVBoxLayout(widget);layout.setContentsMargins(*margins);layout.setSpacing(spacing)
    return layout

def section(title):
    box=QWidget();box.setProperty('postSection',True)
    layout=column(box,(9,7,9,8),5);layout.addWidget(caption(title,'heading'))
    return box,layout

def button(text, slot, parent=None):
    result=QPushButton(text,parent);result.setProperty('postButton',True);result.setCursor(Qt.CursorShape.PointingHandCursor)
    result.clicked.connect(lambda checked=False:slot());return result

class RailButton(QPushButton):
    def __init__(self,rail,title,glyph):
        super().__init__(title);self.rail=rail;self.glyph=glyph
        self.setFixedHeight(39);self.setToolTip(title);self.setAccessibleName(title)
        self.setCursor(Qt.CursorShape.PointingHandCursor);self.installEventFilter(rail)

    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        c=self.rail.colors
        stroke=c['accent'] if self.isChecked() or self.hasFocus() else 'transparent'
        fill=c['selected'] if self.isChecked() else c['navHover'] if self.underMouse() or self.isDown() else 'transparent'
        width=min(self.width(),max(30,self.rail.width()-18))
        painter.setPen(QPen(QColor(stroke)));painter.setBrush(QColor(fill))
        painter.drawRoundedRect(QRect(0,1,width-1,self.height()-3),7,7)
        self.icon().paint(painter,QRect(11,9,20,20))
        if self.rail.width()>85:
            painter.setPen(QColor(c['ink']))
            font=self.font();font.setWeight(font.Weight.DemiBold if self.isChecked() else font.Weight.Normal)
            painter.setFont(font)
            painter.save();painter.setClipRect(QRect(42,0,max(0,width-46),self.height()))
            painter.drawText(QRect(42,0,self.width()-48,self.height()),Qt.AlignmentFlag.AlignVCenter,self.text())
            painter.restore()

class PostRail(QScrollArea):
    """Animate the overlay only. Its permanent 62 px slot never changes."""
    def __init__(self, parent, owner):
        super().__init__(parent);self.owner=owner;self.opened=False;self.colors={}
        self.viewport().setObjectName('postRailViewport');self.setObjectName('postRail');self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        inner=QWidget();inner.setObjectName('postRailInner');inner.setFixedWidth(224)
        layout=column(inner,(9,8,9,8),4);self.buttons={}
        for key,(title,glyph) in TOOLS.items():
            b=RailButton(self,title,glyph);b.setCheckable(True);layout.addWidget(b)
            b.clicked.connect(lambda checked=False,k=key:owner.select_tool(k));self.buttons[key]=b
        layout.addStretch()
        self.library=RailButton(self,'Результаты проекта','open')
        self.library.clicked.connect(owner.open_library);layout.addWidget(self.library)
        inner.setMinimumHeight(324);self.setWidget(inner)
        self.animation=QPropertyAnimation(self,b'geometry',self)
        self.animation.setDuration(190);self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.leave_timer=QTimer(self);self.leave_timer.setSingleShot(True);self.leave_timer.setInterval(130)
        self.leave_timer.timeout.connect(self.maybe_close)
        self.keyboard_focus=False;self.suppress_hover=False

    def size_target(self):
        width=min(224,self.parentWidget().width()) if self.opened else 62
        return QRect(0,0,max(1,width),max(1,self.parentWidget().height()))

    def relayout(self):
        self.animation.stop();self.setGeometry(self.size_target())
        self.widget().setFixedHeight(max(324,self.viewport().height()))
        self.raise_()

    def expand(self,on):
        self.leave_timer.stop()
        if self.opened==bool(on) and self.geometry()==self.size_target():return
        self.opened=bool(on);self.animation.stop();self.raise_()
        target=self.size_target()
        if reduced_motion(self):self.setGeometry(target)
        else:
            self.animation.setStartValue(self.geometry());self.animation.setEndValue(target);self.animation.start()

    def enterEvent(self,event):
        self.leave_timer.stop()
        if not self.suppress_hover:self.expand(True)
        super().enterEvent(event)

    def leaveEvent(self,event):
        self.suppress_hover=False;self.leave_timer.start();super().leaveEvent(event)

    def maybe_close(self):
        from .interaction import rail_should_close
        if rail_should_close(self,self.leave_timer,keyboard_focus=self.keyboard_focus):self.expand(False)

    def eventFilter(self,widget,event):
        if event.type()==QEvent.Type.FocusIn:
            self.keyboard_focus=event.reason()!=Qt.FocusReason.MouseFocusReason
            if self.keyboard_focus:self.suppress_hover=False;self.expand(True)
        elif event.type()==QEvent.Type.FocusOut:
            self.keyboard_focus=False;self.leave_timer.start()
        elif event.type()==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape:
            self.keyboard_focus=False;self.suppress_hover=True;self.owner.views.tabBar().setFocus()
            self.expand(False);return True
        return super().eventFilter(widget,event)

    def theme(self,p):
        self.colors=p
        style(self,f"QWidget#postRail,QWidget#postRailViewport,QWidget#postRailInner {{background:{p['sidebar']};}}")
        for b in (*self.buttons.values(),self.library):
            b.setIcon(icon(b.glyph,p['navInk'],20,self.devicePixelRatioF()));b.update()

class Stage(QWidget):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner
        layout=row(self,0);slot=QWidget();slot.setFixedWidth(62);layout.addWidget(slot)
        area=QWidget();area.setObjectName("postWork");layout.addWidget(area,1)
        self.flow=QBoxLayout(QBoxLayout.Direction.LeftToRight,area);self.flow.setContentsMargins(0,0,0,0);self.flow.setSpacing(7)
        self.center=QWidget();self.center.setMinimumWidth(0);self.center.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Expanding)
        self.center.installEventFilter(self)
        self.recipe=QWidget();self.recipe.setObjectName('postRecipe')
        self.flow.addWidget(self.center,1);self.flow.addWidget(self.recipe)
        self.rail=PostRail(self,owner)

    def resizeEvent(self,event):
        width=event.size().width()
        compact=width<650
        direction=QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight
        if direction!=self.flow.direction():self.flow.setDirection(direction)
        if compact:
            self.recipe.setMinimumWidth(0);self.recipe.setMaximumWidth(16777215)
            self.recipe.setMinimumHeight(188);self.recipe.setMaximumHeight(max(188,min(270,self.height()//2)))
        else:
            self.recipe.setMinimumHeight(0);self.recipe.setMaximumHeight(16777215)
            self.recipe.setFixedWidth(304 if width>=1020 else 268 if width>=790 else 242)
        self.rail.relayout()
        if hasattr(self.owner,'_domain_scalar'):self.owner.reflow_domains()
        super().resizeEvent(event)

    def eventFilter(self,widget,event):
        if widget is self.center and event.type()==QEvent.Type.Resize:
            self.owner.reflow_result_filter(event.size().width())
        return super().eventFilter(widget,event)

def apply_theme(panel,p):
    panel.rail.theme(p);panel.center_col.setContentsMargins(9,9,0,9);panel.center_col.setSpacing(0)
    if p['paperWorkbench']:
        c=dict(paper='#f6faf8',card='#ffffff',ink='#243c42',dim='#49636a',rule='#d3e1da',selected='#dfefe8',accent='#357d73',
               source=p['panel'])
    else:
        c=dict(paper=p['shell'],card=p['panel'],ink=p['ink'],dim=p['muted'],rule=p['outline'],selected=p['selected'],accent=p['accent'],source=p['panel'])
    panel.post_colors=c
    for view in (panel.results,panel.topology_table,panel.population_table):
        style(view,f"QTreeWidget{{background:{c['card']};color:{c['ink']};border:1px solid {c['rule']};"
                   f"selection-color:{c['ink']};selection-background-color:{c['selected']};}}"
                   f"QHeaderView::section{{background:{c['selected']};color:{c['ink']};border:0;padding:5px;}}")
        pal=view.palette()
        for role,name in (('Base','card'),('AlternateBase','paper'),('Text','ink'),('WindowText','ink'),
                          ('Highlight','selected'),('HighlightedText','ink')):
            pal.setColor(getattr(QPalette.ColorRole,role),QColor(c[name]))
        view.setPalette(pal)
    style(panel.chrome,f'''
      QWidget#postSource {{background:{c['source']}; border:1px solid {p['outline']}; border-radius:6px;}}
      QWidget#postSource QLabel {{color:{p['ink']};background:transparent;}}
      QWidget#postWork {{background:{c['paper']};border:1px solid {c['rule']};border-radius:7px;}}
      QWidget#postViewer,QWidget#postCatalog {{background:{c['paper']};border:1px solid {c['rule']};}}
      QWidget#postViewer {{border-top-left-radius:5px;border-top-right-radius:5px;}}
      QWidget#postViewerHead {{background:{c['card']};border-bottom:1px solid {c['rule']};}}
      QWidget#postCatalog {{border-top:0;border-bottom-left-radius:5px;border-bottom-right-radius:5px;}}
      QWidget#postRecipe {{background:{c['paper']};border-left:1px solid {c['rule']};}}
      QWidget#postRecipeHead {{background:{c['card']};border-bottom:1px solid {c['rule']};}}
      QWidget#postRecipeFooter {{background:{c['card']};border-top:1px solid {c['rule']};}}
      QWidget#postRecipeScroll,QWidget#postRecipeScroll QWidget#qt_scrollarea_viewport,QWidget#postRecipeScroll QWidget#postRecipeBody {{background:{c['paper']};}}
      QWidget[postSection="true"] {{background:{c['card']};border:1px solid {c['rule']};border-radius:6px;}}
      QWidget#postViewer QLabel[postText],QWidget#postCatalog QLabel[postText] {{background:transparent;color:{c['ink']};}}
      QWidget#postViewer QCheckBox {{color:{c['ink']};}}
      QWidget#postViewer QPushButton[postButton="true"],QWidget#postCatalog QPushButton,
      QWidget#postViewer QLineEdit[postControl="true"] {{
        background:{c['card']};color:{c['ink']};border:1px solid {c['rule']};border-radius:6px;
      }}
      QWidget#postViewer QPushButton[postButton="true"]:hover,QWidget#postCatalog QPushButton:hover,QWidget#postCatalog QPushButton:checked {{background:{c['selected']};}}
      QWidget#postCatalog QPushButton:checked {{border-color:{c['accent']};}}
      QWidget#postViewer QPushButton[postButton="true"]:focus,QWidget#postCatalog QPushButton:focus {{border-color:{c['accent']};}}
      QWidget#postViewer QPushButton[postButton="true"]:disabled,QWidget#postCatalog QPushButton:disabled {{color:{c['dim']};background:{c['paper']};}}
      QWidget#postCatalog QTreeWidget,QWidget#postViewer QTreeWidget {{background:{c['card']};color:{c['ink']};border:1px solid {c['rule']};}}
      QWidget#postViewer QHeaderView::section {{background:{c['selected']};color:{c['ink']};border-bottom:1px solid {c['rule']};}}
      QWidget#postViewer QLabel[postText="heading"],QWidget#postRecipe QLabel[postText="heading"],
      QWidget#postSource QLabel[postText="heading"],QWidget#postCatalog QLabel[postText="heading"] {{font-weight:650;}}
      QWidget#postViewer QLabel[postText],QWidget#postCatalog QLabel {{color:{c['ink']};}}
      QWidget QLabel[postText="title"] {{font-size:17px;font-weight:650;}}
      QLabel[postText="subtle"] {{color:{c['dim']};}}
      QWidget#postViewer QTabBar::tab {{background:{c['paper']};color:{c['dim']};padding:6px 9px;border-bottom:2px solid transparent;}}
      QWidget#postViewer QTabBar::tab:selected {{color:{c['ink']};font-weight:650;border-color:{c['accent']};}}
      QWidget#postViewer QTabBar::tab:hover {{background:{c['selected']};}}
      QWidget#postViewer QTabBar::tab:disabled {{color:{c['dim']};}}
      QWidget#postViewer QTabWidget::pane {{border:0;}}
    '''+paper_disabled(c['card'],'QWidget#postViewer QPushButton[postButton="true"]','QWidget#postCatalog QPushButton'))
    # Set text on the label itself: the application-wide skin may repolish
    # nested widgets on first Show or after a deferred theme change.
    for label in panel.stage.recipe.findChildren(QLabel):
        color=c['dim'] if label.property('postText')=='subtle' else c['ink']
        style(label,f"QLabel {{color:{color};background:transparent;}} QLabel:disabled {{color:{c['dim']};}}")
    for control in panel.stage.recipe.findChildren(QWidget):
        if not isinstance(control,(QLineEdit,QPushButton,QToolButton,QCheckBox)):continue
        if control is panel.build_button:continue
        if isinstance(control,QCheckBox):
            style(control,f"QCheckBox {{color:{c['ink']};}} QCheckBox:disabled {{color:{c['dim']};}}")
            continue
        name=control.metaObject().className()
        style(control,f'''{name} {{background:{c['card']};color:{c['ink']};border:1px solid {c['rule']};border-radius:6px;
            selection-color:{c['ink']};selection-background-color:{c['selected']};}}
            {name}:hover,{name}:checked {{background:{c['selected']};}}
            {name}:pressed {{background:{c['selected']};border-color:{c['accent']};}}
            {name}:focus,{name}:checked {{border-color:{c['accent']};}}
            {name}:disabled {{color:{c['dim']};background:{c['paper']};}}
            QPushButton[postCompact="true"] {{padding:4px 3px;}}''')
    from .combo_style import bind
    from PySide6.QtWidgets import QComboBox
    roles=dict(paper=c['card'],border=c['rule'],ink=c['ink'],dim=c['dim'],accent=c['accent'],
               hover=c['selected'],selected=c['selected'],panel=c['card'])
    for combo in (*panel.left.findChildren(QComboBox),panel.result_filter,panel.population_scheme):
        bind(combo,QApplication.instance(),p,result_colors=roles)
    style(panel.build_button,f"QPushButton{{background:{c['accent']};color:{'#ffffff' if p['paperWorkbench'] else p['accentInk']};border:1px solid {c['accent']};border-radius:6px;padding:6px;}} QPushButton:disabled{{color:{c['dim']};background:{c['selected']};}} QPushButton:focus{{border-color:{c['ink']};}}"+paper_disabled(c['card'],'QPushButton'))
    # Native canvas inherits no post-specific colors, view styles or settings.
    for b,glyph in panel.icon_buttons:
        b.setIcon(icon(glyph,p['navInk'],16,b.devicePixelRatioF()));b.setIconSize(QSize(16,16))
