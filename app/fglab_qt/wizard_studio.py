"""Presentation primitives for the native Molecule Wizard v3."""
from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (
    QApplication, QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListView, QLayout,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)
from .icons import icon
from .theme_assets import control_arrows

def column(parent, margins=(0, 0, 0, 0), spacing=9):
    layout=QVBoxLayout(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


def text(value='', role='muted', *, wrap=False):
    label=QLabel(value)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setProperty('wizText',role)
    label.setWordWrap(wrap)
    return label


def button(title, role='soft', action=None, *, glyph=None):
    result=QPushButton(title)
    result.setProperty('wizButton',role)
    result.setAutoDefault(False)
    if glyph:
        result.setProperty('wizIcon',glyph)
        result.setIconSize(QSize(16,16))
    if action is not None:result.clicked.connect(action)
    return result


def panel(parent=None, role='panel', margins=(14,14,14,14)):
    frame=QFrame(parent)
    frame.setProperty('wizBox',role)
    if role in ('rail','geometryRail'):frame.setProperty('wizTone','chrome')
    return frame,column(frame,margins)


def heading(layout, title, *right, role='heading'):
    row=QHBoxLayout()
    label=text(title,role)
    row.addWidget(label,1)
    for widget in right:row.addWidget(widget)
    layout.addLayout(row)
    return label


def divider(layout):
    line=QFrame()
    line.setObjectName('wizRule')
    line.setFixedHeight(1)
    layout.addWidget(line)


class CompactRow(QWidget):
    """The same controls can wrap on smaller windows without changing ownership."""
    def __init__(self, threshold, parent=None, *, spacing=9):
        super().__init__(parent)
        self.threshold=threshold
        self.row=QHBoxLayout(self)
        self.row.setContentsMargins(0,0,0,0)
        self.row.setSpacing(spacing)
        self.row.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    def resizeEvent(self,event):
        direction=QHBoxLayout.Direction.TopToBottom if event.size().width()<self.threshold else QHBoxLayout.Direction.LeftToRight
        if self.row.direction()!=direction:
            self.row.setDirection(direction)
            self.row.invalidate()
            self.updateGeometry()
        super().resizeEvent(event)


class FieldGrid(QObject):
    """Use a shared label row and a shared input row for each group of fields."""
    def __init__(self, parent, count=3, *, layout=None, min_column_width=171):
        if layout is not None:
            host=QWidget(parent);layout.addWidget(host)
            parent=host
        super().__init__(parent)
        self.host=parent
        parent.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum)
        self.maximum=count;self.min_column_width=min_column_width
        self.count=count
        self.controls=[]
        self.layout=QGridLayout(parent)
        self.layout.setContentsMargins(0,0,0,0)
        self.layout.setHorizontalSpacing(11)
        self.layout.setVerticalSpacing(6)
        self.layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        for i in range(count):self.layout.setColumnStretch(i,1)
        self.row=self.col=0
        parent.installEventFilter(self)

    def add(self, widget, *, wide=False):
        self._add(widget,None,wide)

    def add_field(self,title,control,*,wide=False,toggle=False,caption=None,tip=None,flexible=False):
        label=field_label(title,control,toggle=toggle,caption=caption,tip=tip,flexible=flexible)
        self._add(control,label,wide)
        return label

    def _add(self,widget,label,wide):
        entry=(widget,label,wide)
        self.controls.append(entry)
        self.place(*entry)

    def place(self,widget,label,wide):
        if wide and self.col:self.row+=1;self.col=0
        span=self.count if wide else 1
        row=2*self.row
        if label is None:
            self.layout.addWidget(widget,row,self.col,2,span,Qt.AlignmentFlag.AlignTop)
        else:
            self.layout.addWidget(label,row,self.col,1,span)
            self.layout.addWidget(widget,row+1,self.col,1,span,Qt.AlignmentFlag.AlignTop)
        self.col+=span
        if self.col>=self.count:self.row+=1;self.col=0

    def eventFilter(self,widget,event):
        if event.type()==QEvent.Type.Resize:
            width=event.size().width()
            spacing=self.layout.horizontalSpacing()
            count=min(self.maximum,max(1,(width+spacing)//(self.min_column_width+spacing)))
            if count!=self.count:
                self.count=count;self.row=self.col=0
                for i in range(self.maximum):self.layout.setColumnStretch(i,int(i<count))
                for control,label,wide in self.controls:
                    self.layout.removeWidget(control)
                    if label is not None:self.layout.removeWidget(label)
                for entry in self.controls:self.place(*entry)
        return False

def field_label(title,control,*,toggle=False,caption=None,tip=None,flexible=False):
    label=text(caption or title,'field',wrap=True)
    label.setAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignBottom)
    label.setMinimumWidth(0)
    policy=label.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
    label.setSizePolicy(policy)
    buddy=getattr(control,'entry',control)
    label.setBuddy(buddy)
    hint=f'{title}\n{tip}' if tip and tip!=title else title
    for widget in (label,control,buddy):widget.setToolTip(hint)
    control.setAccessibleName(title)
    control.setMinimumWidth(0)
    control.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred if flexible else QSizePolicy.Policy.Fixed)
    if not flexible:control.setFixedHeight(34)
    if toggle:
        control.setProperty('wizToggle',True)
        def display(on):control.setText('Включено' if on else 'Выключено')
        display(control.isChecked());control.toggled.connect(display)
    return label


def colors_for(widget):
    colors=getattr(widget.window(),'_wizard_colors',None)
    if colors is None:return None
    node=widget
    while node is not None:
        if node.property('wizTone')=='chrome':return colors['chrome']
        node=node.parentWidget()
    return colors


def update_button_icon(button):
    glyph=button.property('wizIcon')
    colors=colors_for(button)
    if not glyph or colors is None:return
    dpr=button.devicePixelRatioF()
    result=QIcon(icon(glyph,colors['ink'],16,dpr))
    result.addPixmap(icon(glyph,colors['dim'],16,dpr).pixmap(QSize(16,16),dpr),QIcon.Mode.Disabled)
    button.setIcon(result)


class CatalogList(QListWidget):
    """Native extended selection plus the row actions from the approved mockup."""
    def __init__(self):
        super().__init__()
        self.setObjectName('wizCatalog')
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSpacing(3)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.viewport().installEventFilter(self)

    def eventFilter(self,watched,event):
        if watched is self.viewport() and event.type()==QEvent.Type.Resize:
            self.fit_rows(event.size().width())
        return super().eventFilter(watched,event)

    def fit_rows(self,width):
        width=max(50,width-2*self.spacing())
        for i in range(self.count()):
            row=self.itemWidget(self.item(i))
            if row is not None:row.setMaximumWidth(width)

    def row_widget(self, item, title, *, number=None, action=None):
        row=QFrame();row.setProperty('wizCatalogRow','catalog' if number is None else 'selected')
        box=QHBoxLayout(row);box.setContentsMargins(8,2,7,2);box.setSpacing(6)
        if number is not None:
            badge=text(str(number),'badge');badge.setAlignment(Qt.AlignmentFlag.AlignCenter);badge.setFixedSize(24,24);box.addWidget(badge)
        labels=QWidget();labels.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        col=column(labels,spacing=3)
        name=text(title,'item',wrap=True);name.setMinimumWidth(0)
        name.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);col.addWidget(name)
        labels.setMinimumWidth(0);labels.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        box.addWidget(labels,1)
        add=number is None
        control=button('','add' if add else 'remove',action,glyph='work:plus' if add else 'work:x')
        action_text=('Добавить: ' if add else 'Убрать: ')+title
        control.setToolTip(action_text);control.setAccessibleName(action_text);control.setFixedSize(28,26)
        box.addWidget(control)
        item.setSizeHint(QSize(0,36))
        self.setItemWidget(item,row)
        update_button_icon(control)
        row.setMaximumWidth(max(50,self.viewport().width()-2*self.spacing()))


def studio_colors(preferences):
    from fglab_core.gui_themes import palette
    p=palette(preferences)
    def tokens(t):
        return dict(shell=t['shell'],header=t['header'],rail=t['sidebar'],panel=t['panel'],
                    raised=t['raised'],field=t['studioField'],border=t['outline'],ink=t['ink'],
                    muted=t['muted'],dim=t['disabled'],accent=t['accent'],selected=t['selected'],
                    action=t['action'],action_hover=t['actionHover'],action_ink=t['actionInk'],
                    hover=t['hover'],teal=t['good'],rule=t['outline'],tag=t['studioChip'],
                    disabled_bg=t['shell'],disabled_border=t['outline'])
    q=tokens(p)
    light=QColor(p['shell']).lightnessF()>=.65
    if p['paperWorkbench'] or light:
        q.update(shell='#e8efed',panel='#fafcfb',raised='#eef4f2',field='#ffffff',
                 border='#a6bdbb',ink='#203a3e',muted='#4e686a',dim='#556b6a',
                 accent='#247b74',selected='#d7ede8',action='#246d66',action_hover='#1c7d72',
                 action_ink='#ffffff',hover='#e3efec',teal='#247b74',rule='#c6d8d5',tag='#e9f5f2',
                 disabled_bg='#dce5e3',disabled_border='#899f9d')
    # A light workbench keeps solid navigation chrome, following the shell's
    # dark palette on mixed themes. All-dark themes keep their own tones.
    chrome=tokens(palette({'gui_theme':'graphite'})) if light else tokens(p)
    q['chrome']=chrome
    return q


def apply_studio(dialog, preferences):
    p=studio_colors(preferences)
    c=lambda key:p[key]
    dark=p['chrome']
    d=lambda key:dark[key]
    arrows=control_arrows(QApplication.instance(),c('ink'),c('dim'))
    palette=QPalette(dialog.palette())
    for role,key in ((QPalette.ColorRole.Window,'shell'),(QPalette.ColorRole.Button,'raised'),
                     (QPalette.ColorRole.WindowText,'ink'),(QPalette.ColorRole.ButtonText,'ink'),
                     (QPalette.ColorRole.Text,'ink'),(QPalette.ColorRole.Base,'field'),
                     (QPalette.ColorRole.Mid,'border'),(QPalette.ColorRole.Midlight,'muted'),
                     (QPalette.ColorRole.Light,'hover'),(QPalette.ColorRole.Highlight,'selected'),
                     (QPalette.ColorRole.HighlightedText,'ink'),(QPalette.ColorRole.Link,'accent')):
        palette.setColor(role,QColor(c(key)))
    for role in (QPalette.ColorRole.WindowText,QPalette.ColorRole.ButtonText,QPalette.ColorRole.Text):
        palette.setColor(QPalette.ColorGroup.Disabled,role,QColor(c('dim')))
    dialog.setPalette(palette)
    dialog._fglab_caption_palette={'caption':d('header'),'captionInk':d('ink')}
    # Keep local vector/QSS controls in sync with the palette before widgets
    # are polished; custom painted cards read it on their first paint.
    dialog._wizard_colors=p
    dialog.setStyleSheet(f"""
    QDialog#moleculeWizard {{background:{c('shell')};color:{c('ink')};}}
    QFrame#wizSteps,QFrame#wizFooter {{background:{d('header')};border:0;border-bottom:1px solid {d('rule')};}}
    QFrame#wizFooter {{border-bottom:0;border-top:1px solid {d('rule')};}}
    QFrame[wizBox="panel"] {{background:{c('panel')};border:1px solid {c('rule')};border-radius:10px;}}
    QFrame[wizBox="control"],QFrame[wizBox="section"] {{background:{c('raised')};border:1px solid {c('rule')};border-radius:8px;}}
    QFrame[wizBox="rail"] {{background:{d('rail')};border:0;border-right:1px solid {d('rule')};}}
    QFrame[wizBox="geometryRail"] {{background:{d('rail')};border:1px solid {d('rule')};border-radius:10px;}}
    QCheckBox[wizToggle="true"] {{background:{c('field')};border:1px solid {c('border')};border-radius:7px;padding-left:10px;spacing:8px;color:{c('ink')};}}
    QCheckBox[wizToggle="true"]:focus {{border-color:{c('accent')};}}
    QCheckBox[wizToggle="true"]:disabled {{color:{c('dim')};background:{c('disabled_bg')};border:1px dashed {c('disabled_border')};}}
    QDialog#moleculeWizard QCheckBox::indicator {{border:1px solid {c('border')};background:{c('field')};border-radius:3px;width:13px;height:13px;}}
    QDialog#moleculeWizard QCheckBox::indicator:checked {{border:3px solid {c('field')};background:{c('accent')};width:9px;height:9px;}}
    QDialog#moleculeWizard QCheckBox:disabled {{color:{c('dim')};}}
    QDialog#moleculeWizard QCheckBox::indicator:disabled {{background:{c('disabled_bg')};border:1px dashed {c('disabled_border')};}}
    QDialog#moleculeWizard QCheckBox::indicator:hover {{border-color:{c('accent')};}}
    QFrame#wizRule {{background:{c('rule')};border:0;}}
    QLabel[wizText] {{background:transparent;color:{c('muted')};font-size:12px;}}
    QLabel[wizText="heading"],QLabel[wizText="title"],QLabel[wizText="item"] {{color:{c('ink')};font-weight:650;}}
    QLabel[wizText="heading"] {{font-size:15px;}}
    QLabel[wizText="title"] {{font-size:19px;}}
    QLabel[wizText="item"] {{font-size:13px;}}
    QLabel[wizText="section"] {{color:{c('ink')};font-size:12px;font-weight:650;border-left:3px solid {c('teal')};padding-left:8px;}}
    QLabel[wizText="detail"],QLabel[wizText="field"] {{font-size:12px;}}
    QLabel[wizText="badge"],QLabel[wizText="chip"] {{color:{c('ink')};background:{c('selected')};border:1px solid {c('border')};border-radius:6px;padding:4px 8px;}}
    QLabel[wizText="badge"] {{padding:0;font-weight:650;}}
    QLabel[wizText="field"]:disabled,QLabel[wizText="section"]:disabled {{color:{c('dim')};}}
    QPushButton[wizButton] {{background:transparent;color:{c('ink')};border:1px solid {c('border')};border-radius:8px;padding:0 12px;min-height:32px;}}
    QPushButton[wizButton]:hover {{background:{c('hover')};}}
    QPushButton[wizButton]:pressed {{background:{c('selected')};}}
    QPushButton[wizButton]:focus {{border-color:{c('accent')};}}
    QPushButton[wizButton="primary"] {{background:{c('action')};color:{c('action_ink')};border-color:{c('accent')};font-weight:650;}}
    QPushButton[wizButton="primary"]:hover {{background:{c('action_hover')};}}
    QPushButton[wizButton="close"] {{border-color:transparent;min-height:0;padding:0;font-size:22px;color:{c('muted')};}}
    QPushButton[wizButton="add"],QPushButton[wizButton="remove"] {{min-height:0;padding:0;}}
    QPushButton[wizButton="add"] {{background:{c('selected')};border-color:{c('accent')};}}
    QPushButton[wizButton="add"]:hover {{background:{c('hover')};}}
    QPushButton[wizButton="rail"] {{text-align:left;border-color:transparent;}}
    QPushButton[wizButton]:disabled {{color:{c('dim')};border:1px dashed {c('disabled_border')};background:{c('disabled_bg')};}}
    QFrame[wizCatalogRow] {{background:{c('raised')};border:1px solid {c('rule')};border-radius:8px;}}
    QFrame[wizCatalogRow]:hover {{border-color:{c('accent')};}}
    QListWidget#wizCatalog,QListWidget#wizNav {{background:transparent;border:0;outline:0;}}
    QListWidget#wizCatalog::item,QListWidget#wizCatalog::item:selected {{background:transparent;border:0;}}
    QListWidget#orcaStageList {{background:transparent;border:0;outline:0;}}
    QListWidget#orcaStageList::item {{background:{d('raised')};color:{d('ink')};border:1px solid {d('border')};padding:0 6px;border-radius:7px;}}
    QListWidget#orcaStageList::item:hover {{background:{d('hover')};}}
    QListWidget#orcaStageList::item:selected {{color:{d('ink')};background:{d('selected')};border-color:{d('accent')};}}
    QDialog#moleculeWizard QAbstractSpinBox[plainNumber="true"] {{padding:0 12px;}}
    QListWidget#wizNav::item {{border:1px solid transparent;border-radius:7px;padding:0 8px;color:{d('ink')};}}
    QListWidget#wizNav::item:selected {{background:{d('selected')};border-color:{d('accent')};}}
    QListWidget#wizNav::item:hover:!selected {{background:{d('raised')};}}
    QDialog#moleculeWizard QScrollBar:vertical {{background:{c('raised')};width:10px;margin:0;border:0;}}
    QDialog#moleculeWizard QScrollBar:horizontal {{background:{c('raised')};height:10px;margin:0;border:0;}}
    QDialog#moleculeWizard QScrollBar::handle {{background:{c('border')};min-width:24px;min-height:24px;border:0;border-radius:4px;}}
    QDialog#moleculeWizard QScrollBar::handle:hover {{background:{c('muted')};}}
    QDialog#moleculeWizard QScrollBar::add-line:vertical,QDialog#moleculeWizard QScrollBar::sub-line:vertical {{height:0;}}
    QDialog#moleculeWizard QScrollBar::add-line:horizontal,QDialog#moleculeWizard QScrollBar::sub-line:horizontal {{width:0;}}
    QDialog#moleculeWizard QScrollBar::add-page,QDialog#moleculeWizard QScrollBar::sub-page {{background:transparent;}}
    QListWidget#wizNav QScrollBar:vertical {{background:{d('rail')};width:10px;margin:0;}}
    QListWidget#wizNav QScrollBar::handle:vertical {{background:{d('dim')};min-height:20px;border-radius:4px;}}
    QListWidget#wizNav QScrollBar::handle:vertical:hover {{background:{d('muted')};}}
    [wizTone="chrome"] QLabel[wizText] {{color:{d('muted')};}}
    [wizTone="chrome"] QLabel[wizText="heading"] {{color:{d('ink')};}}
    [wizTone="chrome"] QFrame#wizRule {{background:{d('rule')};}}
    [wizTone="chrome"] QPushButton[wizButton] {{color:{d('ink')};border-color:{d('border')};}}
    [wizTone="chrome"] QPushButton[wizButton="rail"] {{border-color:transparent;}}
    [wizTone="chrome"] QPushButton[wizButton]:hover {{background:{d('hover')};}}
    [wizTone="chrome"] QPushButton[wizButton]:pressed {{background:{d('selected')};}}
    [wizTone="chrome"] QPushButton[wizButton]:focus {{border-color:{d('accent')};}}
    [wizTone="chrome"] QPushButton[wizButton="primary"] {{color:{d('action_ink')};background:{d('action')};border-color:{d('accent')};}}
    [wizTone="chrome"] QPushButton[wizButton="primary"]:hover {{background:{d('action_hover')};}}
    QPushButton#wizardAdvance[wizButton="primary"]:enabled {{border-color:transparent;}}
    QPushButton#wizardAdvance[wizButton="primary"]:focus:enabled {{border-color:transparent;background:{d('action_hover')};}}
    [wizTone="chrome"] QPushButton[wizButton]:disabled {{color:{d('dim')};border:1px dashed {d('disabled_border')};background:{d('disabled_bg')};}}
    QTabWidget[wizTabs="true"]::pane {{border:0;border-top:1px solid {c('rule')};background:transparent;}}
    QTabBar[wizTabs="true"]::tab {{background:{c('raised')};color:{c('muted')};border:1px solid transparent;border-bottom:2px solid {c('rule')};border-top-left-radius:6px;border-top-right-radius:6px;padding:7px 10px;margin:0 3px 0 0;}}
    QTabBar[wizTabs="true"]::tab:hover:!selected:!disabled {{background:{c('hover')};color:{c('ink')};}}
    QTabBar[wizTabs="true"]::tab:selected {{background:{c('selected')};color:{c('ink')};border-color:{c('border')};border-bottom-color:{c('accent')};font-weight:650;}}
    QTabBar[wizTabs="true"]::tab:focus:!disabled {{border-color:{c('accent')};}}
    QTabBar[wizTabs="true"]::tab:disabled {{background:{c('disabled_bg')};color:{c('dim')};border:1px dashed {c('disabled_border')};border-bottom:2px solid {c('rule')};}}
    QTabBar[wizTabs="true"]::scroller {{width:49px;}}
    QTabBar[wizTabs="true"] QToolButton {{background:{c('raised')};border:1px solid {c('border')};border-radius:6px;padding:0;margin:2px 1px;}}
    QTabBar[wizTabs="true"] QToolButton:hover {{background:{c('hover')};border-color:{c('accent')};}}
    QTabBar[wizTabs="true"] QToolButton:pressed {{background:{c('selected')};}}
    QTabBar[wizTabs="true"] QToolButton:disabled {{background:{c('disabled_bg')};border:1px dashed {c('disabled_border')};}}
    QTabBar[wizTabs="true"] QToolButton::left-arrow {{image:url("{arrows['left']}");width:12px;height:12px;}}
    QTabBar[wizTabs="true"] QToolButton::right-arrow {{image:url("{arrows['right']}");width:12px;height:12px;}}
    QTabBar[wizTabs="true"] QToolButton::left-arrow:disabled {{image:url("{arrows['left_disabled']}");}}
    QTabBar[wizTabs="true"] QToolButton::right-arrow:disabled {{image:url("{arrows['right_disabled']}");}}
    QScrollArea[wizScroll="true"],QWidget[wizPage="true"] {{background:transparent;border:0;}}
    QDialog#moleculeWizard QLineEdit,QDialog#moleculeWizard QSpinBox,QDialog#moleculeWizard QDoubleSpinBox,
    QDialog#moleculeWizard QComboBox,QPlainTextEdit[wizCode="true"] {{background:{c('field')};color:{c('ink')};border:1px solid {c('border')};border-radius:7px;padding:0 8px;}}
    QDialog#moleculeWizard QComboBox::drop-down {{background:transparent;border:0;subcontrol-position:center right;width:26px;}}
    QDialog#moleculeWizard QLineEdit:focus,QDialog#moleculeWizard QSpinBox:focus,
    QDialog#moleculeWizard QDoubleSpinBox:focus,QDialog#moleculeWizard QComboBox:focus {{border-color:{c('accent')};}}
    QDialog#moleculeWizard QLineEdit:disabled,QDialog#moleculeWizard QComboBox:disabled,
    QDialog#moleculeWizard QSpinBox:disabled,QDialog#moleculeWizard QDoubleSpinBox:disabled {{color:{c('dim')};background:{c('disabled_bg')};border:1px dashed {c('disabled_border')};}}
    QDialog#moleculeWizard QCheckBox#defaultResources {{background:transparent;color:{c('ink')};}}
    QDialog#moleculeWizard QWidget#taskListBody {{background:{c('field')};}}
    QPlainTextEdit[wizCode="true"] {{padding:10px;color:{c('ink')};}}
    QPushButton[wizChip="true"] {{background:{c('tag')};color:{c('ink')};border:1px solid {c('border')};border-radius:11px;padding:0 8px;font-size:11px;}}
    QPushButton[wizChip="true"]:hover {{background:{c('hover')};}}
    QPushButton[wizChip="true"]:focus {{border-color:{c('accent')};}}
    QPushButton[wizChip="true"]:disabled {{color:{c('dim')};background:{c('disabled_bg')};border:1px dashed {c('disabled_border')};}}
    """)
    for btn in dialog.findChildren(QPushButton):
        if btn.property('wizIcon'):update_button_icon(btn)
    return p


def style_tabs(book):
    book.setProperty('wizTabs',True)
    bar=book.tabBar()
    bar.setProperty('wizTabs',True)
    bar.setExpanding(False)
    book.setUsesScrollButtons(True)
