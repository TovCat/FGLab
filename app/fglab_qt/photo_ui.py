from .control_states import paper_disabled
from .geometry_imports import GeometryCombo,command_row
"""Adaptive Rail B v2: one scientific canvas and persistent context drawers."""
from PySide6.QtCore import Qt,QTimer,QEvent,QPropertyAnimation,QEasingCurve,QRect
from PySide6.QtGui import QPainter,QColor,QPen,QShortcut,QKeySequence
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QComboBox,QScrollArea,QStackedWidget,QTextBrowser,QGridLayout,QFrame,QToolButton,QApplication)
from .interaction import reduced_motion
from .icons import icon
from fglab_core.photophysics_operations import OPERATIONS
GROUPS=(('Электронные состояния',('gs_opt','vertical','opt','freq')),('Спектры',('abs','fluor','phosp')),('Переходы и скорости',('soc','isc','risc','ic')),('Пересечения',('ci','mecp')))

class MessageLabel(QLabel):
    def setText(self,text):super().setText(text);self.setVisible(bool(text))

class OperationButton(QPushButton):
    def __init__(self,rail,kind):
        super().__init__(OPERATIONS[kind][1]);self.rail=rail;self.kind=kind;self.setFixedHeight(31);self.setMinimumWidth(204);self.setAccessibleName(self.text());self.setCursor(Qt.CursorShape.PointingHandCursor)
    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing);colors=self.rail.colors
        if self.underMouse() and self.isEnabled():p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(colors['toolHover']));p.drawRoundedRect(self.rect(),7,7)
        if self.hasFocus():p.setPen(QPen(QColor(colors['accent']),1));p.setBrush(Qt.BrushStyle.NoBrush);p.drawRoundedRect(self.rect().adjusted(1,1,-1,-1),6,6)
        p.setOpacity(1 if self.isEnabled() else .42);self.icon().paint(p,QRect(8,7,17,17))
        if self.rail.width()>120:
            p.setPen(QColor(colors['ink']));font=self.font();font.setPixelSize(12);p.setFont(font);p.drawText(QRect(35,0,self.width()-51,31),Qt.AlignmentFlag.AlignVCenter,p.fontMetrics().elidedText(self.text(),Qt.TextElideMode.ElideRight,self.width()-51))
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(colors['good'] if self.isEnabled() else colors['bad']));p.drawEllipse(self.width()-8,13,5,5)

class AdaptiveRail(QScrollArea):
    def __init__(self,work,owner):
        super().__init__(work);self.owner=owner;self.opened=False;self.pinned=False;self.colors={};self.setObjectName('photoRail');self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded);self.setWidgetResizable(False)
        inner=QWidget();column=QVBoxLayout(inner);column.setContentsMargins(9,11,9,13);column.setSpacing(3);owner.operation_buttons={}
        for n,(_,kinds) in enumerate(GROUPS):
            if n:
                line=QFrame();line.setFrameShape(QFrame.Shape.HLine);line.setFixedHeight(1);column.addSpacing(7);column.addWidget(line);column.addSpacing(7)
            for kind in kinds:
                button=OperationButton(self,kind);button.clicked.connect(lambda checked=False,k=kind:owner.launch_operation(k));button.installEventFilter(self);column.addWidget(button);owner.operation_buttons[kind]=button
        column.addStretch();inner.setFixedWidth(224);inner.setMinimumHeight(522);self.setWidget(inner)
        self.animation=QPropertyAnimation(self,b'geometry',self);self.animation.setDuration(200);self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.leave_timer=QTimer(self);self.leave_timer.setSingleShot(True);self.leave_timer.setInterval(130);self.leave_timer.timeout.connect(self.maybe_close)
    def expand(self,on):
        self.leave_timer.stop();self.opened=bool(on);self.animation.stop();end=QRect(1,1,224 if on else 62,max(1,self.parentWidget().height()-2));self.raise_()
        if reduced_motion(self):self.setGeometry(end)
        else:self.animation.setStartValue(self.geometry());self.animation.setEndValue(end);self.animation.start()
    def maybe_close(self):
        focus=QApplication.focusWidget()
        from .interaction import rail_should_close
        if rail_should_close(self,self.leave_timer,pinned=self.pinned,keyboard_focus=bool(focus and self.isAncestorOf(focus))):self.expand(False)
    def enterEvent(self,event):self.expand(True);super().enterEvent(event)
    def leaveEvent(self,event):self.leave_timer.start();super().leaveEvent(event)
    def mousePressEvent(self,event):self.pinned=not self.pinned;self.expand(self.pinned);super().mousePressEvent(event)
    def eventFilter(self,widget,event):
        if event.type()==QEvent.Type.FocusIn:self.expand(True)
        elif event.type()==QEvent.Type.FocusOut:self.leave_timer.start()
        elif event.type()==QEvent.Type.KeyPress and event.key()==Qt.Key.Key_Escape:self.pinned=False;self.owner.diagram.setFocus();self.expand(False);return True
        return False

class PhotoStage(QWidget):
    def __init__(self,owner):
        super().__init__();self.owner=owner;self.setObjectName('photoStage');self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True);self.open_key='diagram'
        body=QVBoxLayout(self);body.setContentsMargins(0,0,0,0);body.setSpacing(0)
        self.deck=QStackedWidget();body.addWidget(self.deck,1)
        self.diagram_page=QWidget();self.deck.addWidget(self.diagram_page)
        owner.content=QStackedWidget();owner.content.setObjectName('photoDrawer');self.deck.addWidget(owner.content)
        self.diagram_page.installEventFilter(self)
        self.dock=QWidget(self);self.dock.setObjectName('photoDock');body.addWidget(self.dock)
        self.dock_layout=QGridLayout(self.dock);self.dock_layout.setContentsMargins(5,5,5,5);self.dock_layout.setSpacing(4);self.dock_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter);self.dock_buttons={};self._columns=0
        for title,key,glyph in [('Диаграмма','diagram','photo_ui:ph-fit'),('Спектры','spectra','photo_ui:ph-bars'),('Кинетика / PLQY','kinetics','photo_ui:op-ic'),('Результаты','results','photo_ui:ph-table'),('Задачи','tasks','photo_ui:ph-tasks')]:
            b=QPushButton(title);font=b.font();font.setPointSizeF(8.625);b.setFont(font);b.setCheckable(True);b.setChecked(key=='diagram');b.setIcon(icon(glyph,'#425860',16));b.setFixedHeight(31);b.clicked.connect(lambda checked=False,k=key:self.navigate(k));b.installEventFilter(self);self.dock_buttons[key]=b
        self.reflow()
        self.escape=QShortcut(QKeySequence('Escape'),self)
        self.escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.escape.setEnabled(False);self.escape.activated.connect(self.return_to_diagram)
        self.level_controls=QWidget(self.diagram_page);self.level_controls.setObjectName('photoControls');row=QHBoxLayout(self.level_controls);row.setContentsMargins(5,5,5,5);row.setSpacing(5);row.addWidget(QLabel('Уровни'));owner.spin_buttons={}
        for label,key in [('S','singlets'),('T','triplets')]:
            b=QPushButton(label);b.setFixedSize(30,29);b.setCheckable(True);b.setChecked(True);b.toggled.connect(lambda on,k=key:owner.set_control(k,on));row.addWidget(b);owner.spin_buttons[key]=b
        fit=QPushButton();fit.setIcon(icon('photo_ui:ph-fit','#4d666d',17));fit.setFixedSize(30,29);fit.setToolTip('Вписать диаграмму');fit.clicked.connect(self.fit);row.addWidget(fit)
        self.filters=QWidget(self.diagram_page);self.filters.setObjectName('photoControls');row=QHBoxLayout(self.filters);row.setContentsMargins(5,5,5,5);row.setSpacing(3);owner.filter_buttons={}
        for label in ('Все','Излучательные','Безызлучательные'):
            b=QPushButton(label);b.setCheckable(True);b.setChecked(label=='Все');b.setFixedHeight(30);b.clicked.connect(lambda checked=False,k=label:self.filter(k));row.addWidget(b);owner.filter_buttons[label]=b
        owner.unit_combo=QComboBox();owner.unit_combo.addItems(['eV','cm-1','Hartree']);owner.unit_combo.setFixedSize(64,30);owner.unit_combo.currentTextChanged.connect(lambda value:owner.set_control('unit',value));row.addWidget(owner.unit_combo)
    def filter(self,key):
        for name,b in self.owner.filter_buttons.items():b.setChecked(name==key)
        self.owner.set_control('filter',key)
    def fit(self):
        self.owner.diagram.zoom=1.;self.owner.diagram.redraw();self.owner.diagram.horizontalScrollBar().setValue(0);self.owner.diagram.verticalScrollBar().setValue(0)
    def navigate(self,key):
        self.owner.show_view(key)
        self.dock_buttons[key].setChecked(True)
    def return_to_diagram(self):
        self.navigate('diagram');self.dock_buttons['diagram'].setFocus()
    def open(self,key):
        self.open_key=key;self.escape.setEnabled(key!='diagram')
        if key!='diagram':self.owner.diagram.timer.stop()
        for name,button in self.dock_buttons.items():button.setChecked(name==key)
        self.deck.setCurrentIndex(0 if key=='diagram' else 1)
        if key!='diagram':self.owner.content.setCurrentWidget(self.owner.drawer_pages[key])
        else:self.allocate_diagram()
    def reflow(self):
        widths=[b.sizeHint().width() for b in self.dock_buttons.values()]
        columns=5 if self.width()>=sum(widths)+26 else 3 if self.width()>=3*max(widths)+18 else 2
        if columns==self._columns:return
        self._columns=columns
        for i,button in enumerate(self.dock_buttons.values()):
            self.dock_layout.removeWidget(button);self.dock_layout.addWidget(button,i//columns,i%columns)
    def allocate_diagram(self):
        if not hasattr(self,'filters') or not hasattr(self.owner,'diagram'):return
        area=self.diagram_page.rect();diagram=self.owner.diagram
        if diagram.geometry()!=area:diagram.setGeometry(area)
        self.level_controls.adjustSize();self.level_controls.move(12,12)
        self.filters.adjustSize()
        x=area.width()-self.filters.width()-12
        self.filters.move(max(12,x),12 if x>=self.level_controls.width()+20 else self.level_controls.height()+16)
        self.level_controls.raise_();self.filters.raise_()
    def eventFilter(self,widget,event):
        if widget is self.diagram_page and event.type()==QEvent.Type.Resize:self.allocate_diagram()
        if widget in getattr(self,'dock_buttons',{}).values() and event.type()==QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return,Qt.Key.Key_Enter):
            widget.click();return True
        return super().eventFilter(widget,event)
    def resizeEvent(self,event):
        self.reflow();super().resizeEvent(event)

def build(owner,diagram_class):
    root=QVBoxLayout(owner);root.setContentsMargins(16,13,16,9);root.setSpacing(9)
    top=QHBoxLayout();top.setSpacing(9);owner.source=GeometryCombo();owner.derived=QComboBox();owner.model_choice=QComboBox();owner.context_captions=[]
    for title,combo,stretch in [('СТАРТОВАЯ ГЕОМЕТРИЯ',owner.source,10),('ПРОИЗВОДНАЯ ГЕОМЕТРИЯ',owner.derived,10),('ЭЛЕКТРОННАЯ МОДЕЛЬ',owner.model_choice,8)]:
        box=QWidget();column=QVBoxLayout(box);column.setContentsMargins(0,0,0,0);column.setSpacing(5);label=QLabel(title);label.setFixedHeight(12);owner.context_captions.append(label);column.addWidget(label);combo.setFixedHeight(33);combo.setMinimumWidth(0);column.addWidget(combo);top.addWidget(box,stretch)
    owner.source.currentIndexChanged.connect(owner.source_changed);owner.derived.currentIndexChanged.connect(owner.bind_context);owner.model_choice.currentIndexChanged.connect(owner.choose_model)
    owner.import_button=QPushButton('Импорт ORCA');owner.import_button.setToolTip('Импортировать результаты ORCA');owner.import_button.clicked.connect(owner.import_results)
    owner.export_button=QPushButton('Экспорт');owner.export_button.clicked.connect(lambda:owner.export_diagram());owner.export_button.setToolTip('Экспорт диаграммы в SVG / PNG')
    for b in (owner.import_button,owner.export_button):b.setFixedHeight(33);top.addWidget(b,0,Qt.AlignmentFlag.AlignBottom)
    root.addLayout(top)
    owner.work=QWidget();owner.work.setObjectName('photoWork');row=QHBoxLayout(owner.work);row.setContentsMargins(1,1,1,1);row.setSpacing(0);stub=QWidget();stub.setFixedWidth(62);row.addWidget(stub)
    owner.stage=PhotoStage(owner);owner.diagram=diagram_class(owner);owner.diagram.setParent(owner.stage.diagram_page);owner.diagram.prepared.connect(owner.framePrepared);owner.diagram.lower();row.addWidget(owner.stage,1)
    owner.right=QWidget();owner.right.setObjectName('photoInspector');owner.right.setFixedWidth(289);outer_right=QVBoxLayout(owner.right);outer_right.setContentsMargins(0,0,0,0);outer_right.setSpacing(0)
    header=QWidget();header.setObjectName('photoInspectorHead');head=QVBoxLayout(header);head.setContentsMargins(14,14,14,11);head.setSpacing(6)
    caption=QLabel('ИНСПЕКТОР');caption.setObjectName('photoEyebrow');head.addWidget(caption);owner.inspector_title=QLabel('');owner.inspector_title.setObjectName('photoTitle');head.addWidget(owner.inspector_title);outer_right.addWidget(header)
    body=QWidget();right=QVBoxLayout(body);right.setContentsMargins(12,12,12,12);right.setSpacing(10);outer_right.addWidget(body,1)
    owner.minimum_chip=QLabel();owner.minimum_chip.setObjectName('photoChip');owner.minimum_chip.hide();right.addWidget(owner.minimum_chip,0,Qt.AlignmentFlag.AlignLeft)
    owner.inspector=QTextBrowser();owner.inspector.setFrameShape(QFrame.Shape.NoFrame);owner.inspector.setOpenExternalLinks(False);owner.inspector.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);right.addWidget(owner.inspector)
    actions=QWidget();grid=QGridLayout(actions);grid.setContentsMargins(0,0,0,0);grid.setSpacing(6);owner.context_buttons={}
    for n,(kind,title) in enumerate([('opt','Оптимизировать'),('freq','Частоты'),('fluor','Флуоресценция'),('abs','Поглощение')]):
        b=QPushButton(title);b.setFixedHeight(31);b.clicked.connect(lambda checked=False,k=kind:owner.launch_operation(k));grid.addWidget(b,n//2,n%2);owner.context_buttons[kind]=b
    right.addWidget(actions)
    owner.preview_button=QPushButton('Показать геометрию');owner.preview_button.clicked.connect(owner.toggle_geometry);right.addWidget(owner.preview_button)
    owner.detail_button=QPushButton('Подробно / root mapping');owner.detail_button.clicked.connect(lambda:owner.show_view('results',address=True));right.addWidget(owner.detail_button)
    owner.channel_button=QPushButton('Канал / происхождение');owner.channel_button.clicked.connect(lambda:owner.show_view('kinetics',address=True));right.addWidget(owner.channel_button)
    from .molecular_viewport import MolecularViewport
    owner.preview=MolecularViewport(preferences=owner.preferences);owner.preview.setFixedHeight(220);owner.preview.hide();right.addWidget(owner.preview);right.addStretch()
    row.addWidget(owner.right);root.addWidget(owner.work,1);owner.rail=AdaptiveRail(owner.work,owner);owner.left=owner.rail
    owner.status=MessageLabel();owner.status.setWordWrap(True);right.addWidget(owner.status);owner.status.hide()
    # Status is displayed only for a real error/message, never as a reserved row.
    owner.tables={};owner.models={};owner._table_sync=False;owner._make_tables();owner.drawer_pages={}
    for key,page in owner.pages.items():
        if key=='diagram':continue
        owner.content.removeWidget(page)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame)
        page.setMinimumHeight(max(335 if key in ('spectra','kinetics') else 185,page.minimumSizeHint().height()))
        scroll.setWidget(page);page.show();owner.content.addWidget(scroll);owner.drawer_pages[key]=scroll
    owner.rail.setGeometry(1,1,62,owner.work.height()-2);owner.work.installEventFilter(owner)


def theme(owner,p):
    from fglab_core.gui_themes import workbench_tone
    owner.palette=p;owner.rail.colors=p
    owner.setObjectName('photoWorkspace');owner.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
    owner.setStyleSheet(f'''QWidget#photoWorkspace {{background:{p['shell']};}}
      QWidget#photoWork {{border:1px solid {p['editorBorder']};border-radius:10px;background:{p['toolbar']};}}
      QWidget#photoInspector {{background:{p['studioPanel']};border-left:1px solid {p['studioPanelBorder']};}}
      QWidget#photoInspector QPushButton {{background:{p['studioControl']};color:{p['studioInk']};border-color:{p['studioControlBorder']};font-size:11px;padding:0 7px;}}
      QWidget#photoInspector QTextBrowser {{background:transparent;color:{p['ink']};border:0;font-size:12px;}}
      QWidget#photoInspectorHead {{border-bottom:1px solid {p['studioPanelBorder']};}}
      QLabel#photoChip {{background:#293f46;color:#bce6db;border:1px solid #47616a;border-radius:6px;padding:5px 8px;font-size:11px;}}
      QLabel#photoChip[verified="false"] {{background:#3a3029;border-color:#71563b;color:#e6c493;}}
      QLabel#photoEyebrow {{font-size:10px;font-weight:700;letter-spacing:1px;color:{p['studioHeading']};}}
      QLabel#photoTitle {{font-size:19px;font-weight:700;color:{p['ink']};}}
      QScrollArea#photoRail,QScrollArea#photoRail QWidget {{background:{p['toolbar']};border:0;}}
      QWidget#photoStage {{background:white;}}
      QWidget#photoControls,QWidget#photoDock {{background:{workbench_tone(p,'#f8fbfa','workPaper')};border:1px solid {workbench_tone(p,'#dce6e4','workRule')};border-radius:9px;}}
      QWidget#photoControls QLabel {{color:{workbench_tone(p,'#516770','muted')};font-size:11px;border:0;background:transparent;}}
      QWidget#photoControls QPushButton,QWidget#photoDock QPushButton {{background:transparent;color:{workbench_tone(p,'#425860','workInk')};border:1px solid transparent;border-radius:6px;padding:0 7px;}}
      QWidget#photoControls QPushButton {{font-size:11px;}}
      QWidget#photoControls QPushButton:checked,QWidget#photoDock QPushButton:checked {{background:{workbench_tone(p,'#e7f2ef','workSelected')};color:{workbench_tone(p,'#136f65','workAccent')};border-color:{workbench_tone(p,'#c6dbd7','workRule')};}}
      QWidget#photoControls QComboBox {{background:transparent;color:{workbench_tone(p,'#425860','workInk')};border:0;font-size:11px;padding:0 3px;}}
      QWidget#photoDrawer {{background:{workbench_tone(p,'#f8fbfa','workPaper')};color:{workbench_tone(p,'#41545e','workInk')};border:1px solid {workbench_tone(p,'#d7e4e0','workRule')};border-radius:10px;}}
      QWidget#photoDrawer QWidget {{background:{workbench_tone(p,'#f8fbfa','workPaper')};color:{workbench_tone(p,'#41545e','workInk')};}}
      QWidget#photoDrawer QLabel {{color:{workbench_tone(p,'#41545e','workInk')};}}
      QWidget#photoDrawer QTableView,QWidget#photoDrawer QHeaderView,QWidget#photoDrawer QTableView QWidget,QWidget#photoDrawer QTextBrowser {{background:{workbench_tone(p,'#f8fbfa','workPaper')};color:{workbench_tone(p,'#41545e','workInk')};border:1px solid {workbench_tone(p,'#dce7e3','workRule')};selection-background-color:{workbench_tone(p,'#d7e9e4','workSelected')};selection-color:{workbench_tone(p,'#244b48','workInk')};}}
      QWidget#photoDrawer QTableCornerButton::section {{background:{workbench_tone(p,'#f3f8f6','workPaper')};border:0;border-bottom:1px solid {workbench_tone(p,'#dce7e3','workRule')};}}
      QWidget#photoDrawer QHeaderView::section {{background:{workbench_tone(p,'#f3f8f6','workPaper')};color:{workbench_tone(p,'#60737b','muted')};border-bottom:1px solid {workbench_tone(p,'#dce7e3','workRule')};}}
      QWidget#photoDrawer QTabWidget::pane {{background:{workbench_tone(p,'#f8fbfa','workPaper')};border:0;}}
      QWidget#photoDrawer QAbstractScrollArea::corner {{background:{workbench_tone(p,'#f3f8f6','workPaper')};border:0;}}
      QWidget#photoDrawer QScrollArea,QWidget#photoDrawer QScrollArea > QWidget {{background:{workbench_tone(p,'#f8fbfa','workPaper')};border:0;}}
      QWidget#photoDrawer QScrollBar:horizontal {{background:{workbench_tone(p,'#eef5f3','workPaper')};height:8px;margin:0;}}
      QWidget#photoDrawer QScrollBar:vertical {{background:{workbench_tone(p,'#eef5f3','workPaper')};width:10px;margin:0;}}
      QWidget#photoDrawer QScrollBar::handle:horizontal {{background:{workbench_tone(p,'#b0c7c0','disabled')};border:0;min-width:25px;}}
      QWidget#photoDrawer QScrollBar::handle:vertical {{background:{workbench_tone(p,'#b0c7c0','disabled')};border:0;min-height:25px;}}
      QWidget#photoDrawer QScrollBar::handle:hover {{background:{workbench_tone(p,'#8eaca2','accent')};}}
      QWidget#photoDrawer QScrollBar::handle:pressed {{background:{workbench_tone(p,'#6d978a','accent')};}}
      QWidget#photoDrawer QScrollBar::add-page,QWidget#photoDrawer QScrollBar::sub-page {{background:{workbench_tone(p,'#eef5f3','workPaper')};}}
      QWidget#photoDrawer QScrollBar::add-line:horizontal,QWidget#photoDrawer QScrollBar::sub-line:horizontal {{width:0;}}
      QWidget#photoDrawer QScrollBar::add-line:vertical,QWidget#photoDrawer QScrollBar::sub-line:vertical {{height:0;}}
      QWidget#photoDrawer QTabBar::tab {{background:{workbench_tone(p,'#f3f8f6','workPaper')};color:{workbench_tone(p,'#60737b','muted')};}}
      QWidget#photoDrawer QTabBar::tab:selected {{background:{workbench_tone(p,'#dcece6','workSelected')};color:{workbench_tone(p,'#244b48','workInk')};}}
      QWidget#photoDrawer QPushButton {{background:{workbench_tone(p,'#eef5f3','workPaper')};color:{workbench_tone(p,'#425860','workInk')};border:1px solid {workbench_tone(p,'#cddadc','workRule')};}}
      QWidget#photoDrawer QLineEdit,QWidget#photoDrawer QComboBox {{background:{workbench_tone(p,'#fff','workCard')};color:{workbench_tone(p,'#425860','workInk')};border:1px solid {workbench_tone(p,'#cddadc','workRule')};}}

    '''+paper_disabled(workbench_tone(p,'#f8fbfa','workPaper'),'QWidget#photoControls QPushButton','QWidget#photoDock QPushButton','QWidget#photoDrawer QPushButton'))
    for label in owner.context_captions:label.setStyleSheet(f"font-size:10px;font-weight:700;letter-spacing:.75px;color:{p['studioHeading']};")
    for kind,b in owner.operation_buttons.items():b.setIcon(icon('photo_ui:op-'+kind,p['studioInk'],17,owner.devicePixelRatioF()));b.update()
    owner.import_button.setIcon(icon('photo_ui:ph-layers',p['ink'],15,owner.devicePixelRatioF()));owner.export_button.setIcon(icon('photo_ui:ph-export',p['ink'],15,owner.devicePixelRatioF()))
