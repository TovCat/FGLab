"""Qt Plot Studio using the original document, artists, schema and interactions."""
from pathlib import Path
import math
import numpy as np
from PySide6.QtCore import Qt,QTimer,QItemSelectionModel,QModelIndex,Signal,QEvent,QPoint
from PySide6.QtGui import QStandardItemModel,QStandardItem,QKeySequence,QShortcut,QAction
from PySide6.QtWidgets import (QMainWindow,QWidget,QHBoxLayout,QVBoxLayout,QSplitter,
    QTreeView,QStackedWidget,QFormLayout,QLineEdit,QCheckBox,QComboBox,QPushButton,
    QLabel,QScrollArea,QTabWidget,QFileDialog,QMenu,QDialog,QListWidget,
    QAbstractItemView,QMessageBox,QInputDialog,QToolButton,QTreeWidget,QTreeWidgetItem,QSizePolicy,QProgressBar)
from fglab_core.plot_adapter import PlotAdapter,TextFrame,DecorationFrame
from fglab_core.plot_document import PlotObject
from fglab_core.plot_fields import SCHEMA,MAP,KIND
from fglab_core.plot_interaction import PlotInteraction
from .plots import ScientificCanvas
from .workers import LatestWorker
from .color_picker import ColorPicker as QColorDialog
from .icons import icon
from .plot_desktop import ProjectDesktop
from .plot_widgets import StrokeChoice,workspace_icon
from .plot_worksheet import ImportDialog,WorksheetPane
from fglab_core.plot_worksheet_session import ProjectSession, MAX_GRAPHS


class StudioCanvas(ScientificCanvas):
    def wheelEvent(self,event):
        if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            return super().wheelEvent(event)
        from matplotlib.backend_bases import MouseEvent
        steps=event.angleDelta().y()/120 or event.pixelDelta().y()/40
        if steps:
            MouseEvent('scroll_event',self,*self.mouseEventCoords(event),step=steps,
                       modifiers=['ctrl'],guiEvent=event)._process()
        event.accept()

    def draw(self):
        figure=self.figure
        figure._studio_screen=True
        try:
            return super().draw()
        finally:
            figure._studio_screen=False


class ObjectTree(QTreeView):
    clearRequested=Signal()
    toggleRequested=Signal(object)
    def mousePressEvent(self,event):
        self._toggle=None
        index=self.indexAt(event.position().toPoint())
        if not index.isValid():self.clearRequested.emit();return
        if index.column()==1:self.toggleRequested.emit(index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole));return
        if not event.modifiers() and len(self.selectionModel().selectedRows())==1 and self.selectionModel().isSelected(index):self._toggle=event.position()
        super().mousePressEvent(event)
    def mouseReleaseEvent(self,event):
        super().mouseReleaseEvent(event)
        if self._toggle is not None and (event.position()-self._toggle).manhattanLength()<4:self.clearRequested.emit()
        self._toggle=None


class PropertyEntry(QLineEdit):
    def focusInEvent(self,event):
        self.draft_epoch=self.binding_epoch
        super().focusInEvent(event)


class PropertyEditors(dict):
    """Build each object inspector once, when it is first needed."""
    def __init__(self,studio):
        super().__init__()
        self.studio=studio

    def __missing__(self,kind):
        fields=SCHEMA[kind]
        self.studio.build_editor(kind,fields+(MAP if kind=='scatter' else []))
        return self[kind]


class PlotStudio(PlotInteraction,QMainWindow):
    closedSignal=Signal()
    documentStateChanged=Signal()
    writeFinished=Signal(bool)
    def __init__(self,parent=None,figure=None,adapter=None,*,embedded=False):
        super().__init__(parent,Qt.WindowType.Widget if embedded else Qt.WindowType.Window)
        self.embedded=embedded
        self.parent_workspace=None
        self.plot_name='Иллюстрация'
        self.needs_first_save=False
        self._saving=False
        self.setWindowTitle('FGLab Plot Studio');self.resize(1200,760);self.setMinimumSize(420,300) if embedded else self.setMinimumSize(820,530)
        self.adapter=adapter or PlotAdapter(figure);self.document=self.adapter.document
        self.busy=False;self.closed=False;self.path=None;self.drag=None;self._sync=False;self._epoch=0
        self.session=ProjectSession.single(self.adapter)
        self._after_save=None;self._discard_close=False
        self._ids=[];self._active_editor=None;self._items={};self.draw_count=0
        self.worker=LatestWorker(self);self.worker.ready.connect(self.work_done);self.worker.failed.connect(self.work_failed)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.draw)
        self.analysis_dialogs=set()
        self.export_dialogs=set()
        self.compact=False
        self.compact_properties=False
        self.analysis_manager=None
        self.text_dialog=None
        self.analysis_roi=None;self.roi_band=None
        self.measurement=None
        self.saved_workspace=None
        self.setAcceptDrops(True)
        self.resize_timer=QTimer(self);self.resize_timer.setSingleShot(True);self.resize_timer.timeout.connect(self.layout_paper)
        root=QWidget();layout=QVBoxLayout(root);layout.setContentsMargins(6,4,6,4);layout.setSpacing(4);self.setCentralWidget(root)
        root.setObjectName('studioBody')
        self.setObjectName('studioFrame')
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
        brandbar=QWidget()
        brandbar.setObjectName('studioBrandBar')
        brand=QHBoxLayout(brandbar)
        brand.setContentsMargins(12,7,12,7)
        brand.setSpacing(13)
        wordmark=QLabel('FG<span style="color:#83a9f7">Lab</span>')
        wordmark.setObjectName('studioWordmark')
        brand.addWidget(wordmark)
        meta=QVBoxLayout()
        meta.setSpacing(2)
        name=QLabel('Plot Studio')
        name.setObjectName('studioProductName')
        self.project_label=QLabel('Рабочая область')
        self.project_label.setObjectName('studioProjectLabel')
        meta.addWidget(name)
        meta.addWidget(self.project_label)
        brand.addLayout(meta,1)
        self.doc_count=QLabel()
        self.doc_count.setObjectName('studioDocCount')
        brand.addWidget(self.doc_count)
        layout.addWidget(brandbar);brandbar.setVisible(not embedded)
        top=QHBoxLayout();self.tools={}
        for name,title,action in [('open','Открыть проект или график · Ctrl+O',self.open_document),('save','Сохранить документ · Ctrl+S',self.save_document),
                ('export','Экспорт PNG / SVG',self.export),('undo','Отменить · Ctrl+Z',self.undo),('redo','Повторить · Ctrl+Y',self.redo)]:
            b=QPushButton();b.setFixedSize(30,30);b.setIcon(icon(name,'#8da8b8',22,self.devicePixelRatioF()));b.setToolTip(title);b.setAccessibleName(title.split(' · ')[0]);top.addWidget(b);self.tools[name]=b
        self.graph_controls=[]
        for title,action in [('Сброс',self.reset),('Уместить',self.fit)]:
            b=QPushButton(title);b.setToolTip(title);b.clicked.connect(action);top.addWidget(b);self.graph_controls.append(b)
        self.mode=QComboBox();self.mode.addItems(['Выбор','Масштаб']);self.mode.setToolTip('Перетащите подпись, легенду или числа шкалы. Ctrl+ЛКМ — сдвиг, Ctrl+колесо — зум.');top.addWidget(self.mode);self.graph_controls.append(self.mode)
        self.scale=QComboBox();self.scale.addItems(['1','2','3','4']);self.scale.setCurrentText('2');self.scale.setToolTip('Множитель разрешения экспорта.');self.scale.hide()
        self.file_menu=file_menu=self.menuBar().addMenu('Файл')
        file_menu.setToolTipsVisible(True)
        file_menu.addAction('Импортировать несколько файлов…', lambda: self.import_data(batch=True))
        file_menu.addAction('Подготовить рисунок к публикации…',lambda:self.safe(self.publication))
        file_menu.addAction('Многопанельная фигура…',lambda:self.safe(self.publication_layout))
        file_menu.addAction('Пакетный экспорт…',lambda:self.safe(lambda:self.deliver('batch')))
        file_menu.addAction('Архив проекта…',lambda:self.safe(lambda:self.deliver('archive')))
        file_menu.addAction('Открыть архив проекта…',lambda:self.safe(self.open_transfer))
        theme_menu=file_menu.addMenu('Оформление и шаблоны')
        theme_menu.addAction('Сохранить шаблон без данных…',lambda:self.safe(lambda:self.graph_template('save')))
        theme_menu.addAction('Новый график по шаблону…',lambda:self.safe(lambda:self.graph_template('load')))
        theme_menu.addSeparator()
        theme_menu.addAction('Сохранить тему…',lambda:self.safe(lambda:self.graph_theme('save')))
        theme_menu.addAction('Применить тему…',lambda:self.safe(lambda:self.graph_theme('both')))
        theme_menu.addAction('Применить только к осям и странице…',lambda:self.safe(lambda:self.graph_theme('axes')))
        theme_menu.addAction('Применить только к кривым…',lambda:self.safe(lambda:self.graph_theme('series')))
        edit_menu=self.menuBar().addMenu('Правка')
        edit_menu.addAction('История проекта…',lambda:self.safe(lambda:self.workbench('history')))
        self.view_menu=view_menu=self.menuBar().addMenu('Вид')
        view_menu.addAction('Источники и зависимости…',lambda:self.workbench('relations'))
        view_menu.addAction('Найти команду…	Ctrl+K',lambda:self.workbench('commands'))
        help_menu=self.menuBar().addMenu('Справка')
        help_menu.addAction('Рабочие сценарии и клавиши…	F1',lambda:self.workbench('help'))
        self.commands={}
        for menu,key,title,shortcut,callback in (
                (file_menu,'open','Открыть проект или график…','Ctrl+O',self.open_document),
                (file_menu,'save','Сохранить','Ctrl+S',self.save_document),
                (file_menu,'save_as','Сохранить как…','Ctrl+Shift+S',self.save_as),
                (file_menu,'import','Импортировать данные…','Ctrl+I',self.import_data),
                (file_menu,'example','Открыть пример','',self.open_example),
                (file_menu,'export','Экспорт изображения…','',self.export),
                (file_menu,'export_data','Экспорт данных…','',lambda:self.worksheet.export_data()),
                (file_menu,'export_graph','Экспорт графика .fplot…','',self.export_graph_document),
                (edit_menu,'undo','Отменить','Ctrl+Z',self.undo),
                (edit_menu,'redo','Повторить','Ctrl+Y',self.redo)):
            action=QAction(title,self)
            action.triggered.connect(callback)
            if shortcut:
                action.setText(title+'	'+shortcut)
            menu.addAction(action)
            self.commands[key]=action
            if key in self.tools:
                self.tools[key].clicked.connect(action.trigger)
                action.changed.connect(lambda a=action,b=self.tools[key]:b.setEnabled(a.isEnabled()))
        analysis_menu=self.menuBar().addMenu('Анализ')
        analysis_menu.setToolTipsVisible(True)
        self.analysis_action=analysis_menu.addAction('Анализ…',lambda:self.safe(self.open_analysis))
        analysis_menu.addAction('Операции анализа…',self.open_analysis_manager)
        analysis_menu.addAction('Применить рецепт к листу…',lambda:self.safe(self.apply_analysis_recipe))
        analysis_menu.addAction('Пакетный анализ папки…',lambda:self.safe(self.batch_analysis))
        analysis_menu.addAction('Повторить незавершённые файлы…',lambda:self.safe(lambda:self.batch_analysis(retry=True)))
        analysis_menu.addAction('Пересчитать все операции…',lambda:self.safe(self.recompute_analysis))
        analysis_menu.addAction('Отчёт об анализе проекта…',lambda:self.safe(self.analysis_report))
        self.graph_controls[0].hide()
        edit_menu.addAction('Восстановить исходный график…',self.confirm_reset)
        self.graph_controls[1].setToolTip('Уместить измерения в видимой области.')
        for key in ('open','save','export'):self.tools[key].hide()
        for caption,callback,tip in [('Импорт',self.import_data,'Добавить лист из CSV, TSV, TXT или XLSX.'),
                ('Анализ',lambda:self.safe(lambda:self.open_analysis(from_table=self.pages.currentIndex()==1)),'Обработать данные выбранной серии.'),
                ('Экспорт',lambda:self.safe(self.worksheet.export_data if self.pages.currentIndex()==1 else self.publication),'Выбрать размер и формат рисунка.')]:
            btn=QPushButton(caption);btn.clicked.connect(lambda checked=False,run=callback:run());btn.setToolTip(tip)
            if caption=='Экспорт':self.context_export=btn
            if caption=='Анализ':
                self.analysis_action.changed.connect(lambda b=btn:b.setEnabled(self.analysis_action.isEnabled()))
                btn.setEnabled(self.analysis_action.isEnabled())
            top.addWidget(btn)
        top.addStretch()
        self.manager_on=QCheckBox('Объекты');self.manager_on.setChecked(not embedded);self.manager_on.setToolTip('Показать менеджер объектов.')
        self.properties_on=QCheckBox('Свойства');self.properties_on.setChecked(True);self.properties_on.setToolTip('Показать свойства выделения.')
        if embedded:
            for box in (self.manager_on,self.properties_on):
                box.setParent(root);box.hide()
                action=view_menu.addAction(box.text());action.setCheckable(True);action.setChecked(box.isChecked())
                action.toggled.connect(box.setChecked);box.toggled.connect(action.setChecked)
            self.direct_selection=view_menu.addAction('Выбирать другой объект одним щелчком')
            self.direct_selection.setCheckable(True)
        else:top.addWidget(self.manager_on);top.addWidget(self.properties_on)
        if embedded:
            from .plot_tasks import header
            self.menuBar().hide()
            self.legacy_toolbar=QWidget(root);self.legacy_toolbar.setLayout(top);self.legacy_toolbar.hide()
            header(self,layout)
        else:layout.addLayout(top)
        self.split=QSplitter();layout.addWidget(self.split,1)
        self.rail=QWidget()
        self.rail.setObjectName('studioRail')
        rail=QVBoxLayout(self.rail)
        rail.setContentsMargins(8,8,8,8)
        rail.setSpacing(6)
        section=QLabel('Документы')
        section.setProperty('railCaption',True)
        section.setFixedHeight(22)
        rail.addWidget(section)
        self.navigator=QTreeWidget()
        self.navigator.setObjectName('projectNavigator')
        self.navigator.setHeaderHidden(True)
        self.navigator.setMaximumHeight(190)
        self.navigator.setMinimumHeight(100)
        self.navigator.setAccessibleName('Графики и таблицы проекта')
        self.navigator.itemActivated.connect(self.open_workspace_item)
        self.navigator.itemClicked.connect(self.open_workspace_item)
        rail.addWidget(self.navigator)
        self.objects_caption=QLabel('Объекты графика')
        self.objects_caption.setProperty('railCaption',True)
        self.objects_caption.setFixedHeight(22)
        rail.addWidget(self.objects_caption)
        self.tree=ObjectTree();self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers);self.tree.setToolTip('Объекты иллюстрации; столбец ● переключает видимость.')
        self.tree_model=QStandardItemModel(self.tree);self.tree_model.setHorizontalHeaderLabels(['Объекты графика','●']);self.tree.setModel(self.tree_model)
        self.tree.setColumnWidth(0,175);self.tree.setColumnWidth(1,27);rail.addWidget(self.tree,1);self.split.addWidget(self.rail)
        self.center=QWidget();self.center.setObjectName('plotPaperArea');self.center.setStyleSheet('QWidget#plotPaperArea {background:#b5b9bc;}')
        self.pages=ProjectDesktop(self);self.pages.addTab(self.center,'График')
        self.setup_graph_navigation()
        self.worksheet=WorksheetPane(self);self.pages.addTab(self.worksheet,'Таблица');self.split.addWidget(self.pages)
        self.graph_picker.setAccessibleName('Активный график')
        self.tree.setAccessibleName('Объекты графика')
        self.center.installEventFilter(self)
        self.canvas=StudioCanvas(self.adapter.figure,self.center);self.canvas._fglab_export_disabled=True
        self.canvas.setAccessibleName('Холст графика')
        self.tool_mode=None
        self.placement=None
        self.placement_image=None
        self.placement_preview=None
        self.setup_canvas_tools()
        if embedded:
            from .plot_tasks import graphbar
            graphbar(self)
        self.welcome=QWidget(self.center)
        self.welcome.setObjectName('plotWelcome')
        welcome_layout=QVBoxLayout(self.welcome)
        welcome_layout.setContentsMargins(22,20,22,20)
        welcome_layout.addStretch()
        title=QLabel('Начните работу с данными')
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        welcome_layout.addWidget(title)
        for caption,key in (('Открыть проект','open'),('Импортировать данные','import'),('Открыть пример','example')):
            button=QPushButton(caption,self.welcome)
            button.clicked.connect(self.commands[key].trigger)
            welcome_layout.addWidget(button)
        welcome_layout.addStretch()
        self.canvas.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.canvas.customContextMenuRequested.connect(self.context)
        self.properties=QWidget()
        self.properties.setObjectName('studioInspector')
        pr=QVBoxLayout(self.properties)
        pr.setContentsMargins(8,8,8,8)
        inspector_label=QLabel('Свойства')
        inspector_label.setProperty('railCaption',True)
        pr.addWidget(inspector_label)
        self.heading=QLabel();self.heading.setTextFormat(Qt.TextFormat.PlainText);self.heading.setWordWrap(True);pr.addWidget(self.heading)
        self.property_stack=QStackedWidget();pr.addWidget(self.property_stack,1)
        self.empty_editor=QWidget();self.property_stack.addWidget(self.empty_editor)
        self.editors=PropertyEditors(self)
        # Cached inspectors are created on first selection of each object kind.
        self.sequence=QPushButton('Цветовая последовательность');self.sequence.setToolTip('Назначить выбранным кривым последовательность tab10.');self.sequence.clicked.connect(self.color_sequence);pr.addWidget(self.sequence)
        self.entries=QPushButton('Состав и порядок…');self.entries.setToolTip('Выбрать содержимое и порядок легенды.');self.entries.clicked.connect(self.legend_entries);pr.addWidget(self.entries)
        self.remove_legend_button=QPushButton('Удалить легенду');self.remove_legend_button.setToolTip('Удалить выбранную легенду.');self.remove_legend_button.clicked.connect(self.remove_legend);pr.addWidget(self.remove_legend_button)
        self.split.addWidget(self.properties);self.split.setSizes([185,770,240]);self.split.setStretchFactor(1,1)
        status_row=QHBoxLayout()
        self.status=QLabel('Готово');self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setAccessibleName('Состояние проекта')
        status_row.addWidget(self.status,1)
        self.progress=QProgressBar()
        self.progress.setRange(0,0)
        self.progress.setMaximumWidth(130)
        self.progress.setAccessibleName('Выполняется операция')
        self.progress.hide()
        status_row.addWidget(self.progress)
        self.cancel_button=QPushButton('Отменить операцию');self.cancel_button.clicked.connect(self.cancel)
        self.cancel_button.hide();status_row.addWidget(self.cancel_button);layout.addLayout(status_row)
        self.manager_on.toggled.connect(self.page_changed);self.properties_on.toggled.connect(self.page_changed)
        self.pages.currentChanged.connect(self.page_changed)
        self.pages.focus_button.setChecked(True)
        self.tree.clearRequested.connect(lambda:self.select([]));self.tree.toggleRequested.connect(self.toggle_tree_visibility)
        self.tree.selectionModel().selectionChanged.connect(self.tree_selected)
        self.tree.doubleClicked.connect(self.edit_tree_text)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu);self.tree.customContextMenuRequested.connect(self.context)
        self.cids=[self.canvas.mpl_connect(name,callback) for name,callback in [('button_press_event',self.press),('motion_notify_event',self.motion),('button_release_event',self.release),('scroll_event',self.scroll)]]
        self.session.on_change=self.project_changed
        self.shortcuts=[]
        for seq,action in [('Escape',self.escape),('F1',lambda:self.workbench('help'))]:
            shortcut=QShortcut(QKeySequence(seq),self);shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut);shortcut.activated.connect(action);self.shortcuts.append(shortcut)
        from .plot_keyboard import CanvasShortcuts
        commands=self.commands
        self.physical_shortcuts=CanvasShortcuts(self.canvas,{
            'Z':commands['undo'].trigger,'Y':commands['redo'].trigger,'S':commands['save'].trigger,
            'K':lambda:self.workbench('commands'),'O':commands['open'].trigger,'I':commands['import'].trigger,'G':self.group_shortcut,
            ('G',True):self.group_shortcut,('S',True):commands['save_as'].trigger,('Z',True):commands['redo'].trigger,
        },scope=self,global_control={'O','I','S','K'})
        self.refresh_tree();self.select([]);self.refresh_graphs();self.refresh_analysis()
        self.refresh_layers();self.pages.refresh(activate=True);self.page_changed();self.layout_paper();self.update_title();self.update_commands()

    def workbench(self,kind):
        from .plot_workbench import CommandPalette,RelationsDialog,HistoryDialog,show_help
        if self.embedded and kind=='commands':
            from .plot_tasks import catalog
            return catalog(self)
        if kind=='help':
            return show_help(self)
        dialog={'commands':CommandPalette,'relations':RelationsDialog,'history':HistoryDialog}[kind](self)
        dialog.exec()
        dialog.deleteLater()

    def setup_canvas_tools(self):
        self.canvas_tools=QWidget(self.center)
        self.canvas_tools.setObjectName('canvasTools')
        bar=QHBoxLayout(self.canvas_tools)
        bar.setContentsMargins(6,2,6,2)
        bar.setSpacing(4)
        self.layer_picker=QComboBox()
        self.layer_picker.setAccessibleName('Активный слой')
        self.layer_picker.setMaximumWidth(101)
        bar.addWidget(self.layer_picker)
        add=QToolButton()
        add.setText('+ Слой')
        add.setToolTip('Добавить слой с отдельными осями')
        add.clicked.connect(lambda:self.safe(self.add_layer))
        bar.addWidget(add)
        bar.addStretch()
        self.insert_tools=QWidget()
        items=QHBoxLayout(self.insert_tools)
        items.setContentsMargins(0,0,0,0)
        items.setSpacing(3)
        for mode,name in (('text','Добавить надпись'),('line','Провести отрезок'),
                ('arrow','Стрелка'),('rect','Прямоугольник'),('ellipse','Эллипс'),('picture','Загрузить изображение'),
                ('read','Читать координаты X/Y'), ('point','Ближайшее измерение')):
            button=QToolButton()
            button.setIcon(workspace_icon(mode))
            button.setAccessibleName(name)
            button.setToolTip(name)
            if mode=='text':
                choices=QMenu(button)
                for coords,label in (('text','В слое'),('text-data','По координатам данных'),('text-page','На странице')):
                    choices.addAction(label,lambda checked=False,m=coords:self.safe(lambda:self.arm_tool(m)))
                button.setMenu(choices)
                button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            else:
                button.clicked.connect(lambda checked=False,m=mode:self.safe(lambda:self.arm_tool(m)))
            items.addWidget(button)
        bar.addWidget(self.insert_tools)
        self.insert_tools.hide()
        toggle=QToolButton()
        toggle.setText('Инструменты ▾')
        toggle.setCheckable(True)
        toggle.toggled.connect(self.insert_tools.setVisible)
        toggle.toggled.connect(lambda expanded:toggle.setText('▴' if expanded else 'Инструменты ▾'))
        bar.addWidget(toggle)

    def refresh_layers(self):
        selected=self.layer_picker.currentData()
        self.layer_picker.clear()
        for obj in self.document.objects.values():
            if obj.kind=='layer':
                self.layer_picker.addItem(obj.name.replace('Layer ','Слой ',1) if obj.name.startswith('Layer ') and obj.name[6:].isdigit() else obj.name,obj.id)
        index=self.layer_picker.findData(selected)
        if index>=0:self.layer_picker.setCurrentIndex(index)

    def add_layer(self):
        from matplotlib.figure import Figure
        # Build the complete editable layer, including its axis-caption IDs.
        figure=Figure()
        figure.add_subplot().set(xlabel='X',ylabel='Y')
        template=PlotAdapter(figure,copy=False)
        try:
            layer=next(o for o in template.document.objects.values() if o.kind=='layer')
            page=next(o for o in self.document.objects.values() if o.kind=='page')
            layer.parent=page.id
            count=self.layer_picker.count()
            layer.name=f'Слой {count+1}'
            layer.properties['position']=[.49,.49,.44,.42] if count else [.13,.12,.78,.77]
            records={o.id:o.record() for o in template.document.objects.values() if o.kind not in ('page','legend')}
            self.document.changes(records,'Добавление слоя')
            self.layer_picker.setCurrentIndex(self.layer_picker.findData(layer.id))
            self.select([layer.id])
        finally:
            template.close()

    def arm_tool(self,mode):
        self.clear_tool()
        if mode=='picture':
            from PIL import Image,ImageOps
            path,_=QFileDialog.getOpenFileName(self,'Вложить изображение','','Изображения (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
            if not path:return
            if Path(path).stat().st_size>32*1024*1024:
                raise ValueError('Файл изображения больше 32 МБ.')
            try:
                with Image.open(path) as image:
                    if image.width*image.height>16_000_000:
                        raise ValueError('Изображение больше 16 миллионов пикселей.')
                    self.placement_image=np.asarray(ImageOps.exif_transpose(image).convert('RGBA')).copy()
            except Image.DecompressionBombError as error:
                raise ValueError('Изображение превышает допустимый размер.') from error
        self.tool_mode=mode
        self.canvas.setCursor(Qt.CursorShape.CrossCursor)
        self.status.setText('Щёлкните рядом с измерением · Esc завершает' if mode=='point' else
                            'Чтение X/Y · Esc завершает' if mode=='read' else
                            'Укажите положение внутри слоя · Esc отменяет')

    def tool_press(self,event):
        if not self.tool_mode or self.busy or event.button!=1:
            return False
        if self.tool_mode == 'point':
            self.safe(lambda: self.pick_measurement(event, show_menu=True))
            return True
        if self.tool_mode=='text-page':
            figure=self.adapter.figure
            page=next(o for o in self.document.objects.values() if o.kind=='page')
            self.placement=(page.id,figure,figure.transFigure.inverted().transform((event.x,event.y)))
            return True
        key=self.layer_picker.currentData()
        axes=self.adapter.artists.get(key)
        if axes is None or not axes.get_visible() or not axes.bbox.contains(event.x,event.y):
            self.status.setText('Укажите точку внутри выбранного слоя.')
            return True
        if self.tool_mode=='read':
            x,y=axes.transData.inverted().transform((event.x,event.y))
            self.status.setText(f'X = {x:.10g}  ·  Y = {y:.10g}')
            return True
        transform=axes.transData if self.tool_mode=='text-data' else axes.transAxes
        self.placement=(key,axes,transform.inverted().transform((event.x,event.y)))
        return True

    def pick_measurement(self, event, *, show_menu=False):
        axes = event.inaxes
        if axes is None:
            return
        candidates = []
        selected = set(self.selected())
        for binding in self.session.workbook.bindings:
            if binding.graph_id != self.session.active_id:
                continue
            curve = self.document.objects[binding.curve_id]
            if self.adapter.artists[self.document.parent_layer(curve)] is axes and self.adapter.artists[curve.id].get_visible():
                candidates.append(binding)
        preferred = [b for b in candidates if b.curve_id in selected]
        best = None
        for binding in preferred or candidates:
            sheet = self.session.workbook.sheet(binding.worksheet_id)
            x, y = (c.values[binding.start:binding.stop] for c in binding.columns(sheet))
            valid = np.isfinite(x) & np.isfinite(y)
            if axes.get_xscale() == 'log':
                valid &= x > 0
            if axes.get_yscale() == 'log':
                valid &= y > 0
            rows = np.flatnonzero(valid)
            coordinates = axes.transData.transform(np.column_stack((x[rows], y[rows])))
            distance = np.sum((coordinates - (event.x, event.y))**2, axis=1)
            inside = ((coordinates[:,0] >= axes.bbox.xmin) & (coordinates[:,0] <= axes.bbox.xmax) &
                      (coordinates[:,1] >= axes.bbox.ymin) & (coordinates[:,1] <= axes.bbox.ymax))
            hits = np.flatnonzero(inside & np.isfinite(distance))
            if not len(hits):
                continue
            i = hits[np.argmin(distance[hits])]
            row = rows[i]
            if best is None or distance[i] < best[0]:
                best = distance[i], binding, int(row)+(binding.start or 0), x[row], y[row]
        if best is None:
            self.status.setText('В этой области нет измерений связанных кривых.')
            return
        _, binding, row, x, y = best
        self.select([binding.curve_id])
        self.measurement = self.session.state, binding, row
        sheet = self.session.workbook.sheet(binding.worksheet_id)
        xc, yc = binding.columns(sheet)
        masked = row in dict(sheet.masks)
        self.status.setText(f'{sheet.name} · строка {row+1} · X={x:.10g} {xc.units} · Y={y:.10g} {yc.units}'
                            + (' · исключено' if masked else ''))
        if not show_menu:
            return
        from PySide6.QtGui import QCursor
        menu = QMenu(self)
        menu.addAction('Перейти к измерению в таблице', lambda: self.use_measurement('row'))
        menu.addAction('Копировать X и Y', lambda: self.use_measurement('copy'))
        title = 'Вернуть измерение в расчёт' if masked else 'Исключить измерение…'
        menu.addAction(title, lambda: self.safe(lambda: self.use_measurement('mask')))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(QCursor.pos())

    def use_measurement(self, action):
        if not self.measurement or self.measurement[0] != self.session.state or self.busy:
            return
        _, binding, row = self.measurement
        sheet = self.session.workbook.sheet(binding.worksheet_id)
        xc, yc = binding.columns(sheet)
        if action == 'row':
            self.worksheet.highlight_columns(sheet.id, (xc.id, yc.id), row, row+1)
        elif action == 'copy':
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(f'{sheet.name}\t{row+1}\t{xc.values[row]}\t{yc.values[row]}')
        else:
            reason = None
            if row not in dict(sheet.masks):
                from PySide6.QtWidgets import QInputDialog
                reason, ok = QInputDialog.getText(self, 'Исключение измерения', 'Причина', text='Исключено вручную')
                if not ok:
                    return
                reason = reason.strip()
            self.worksheet.change_mask(sheet, (row,), reason)

    def finish_tool(self,event):
        if self.placement is None or event.button!=1:
            return bool(self.tool_mode)
        from fglab_core.plot_objects import create_overlay
        key,axes,start=self.placement
        mode,image=self.tool_mode,self.placement_image
        self.clear_tool()
        if mode.startswith('text'):
            transform={'text':'axes','text-data':'data','text-page':'figure'}[mode]
            result=self.safe(lambda:create_overlay(self.document,key,'text',start,transform=transform))
        else:
            end=axes.transAxes.inverted().transform((event.x,event.y))
            if np.linalg.norm(end-start)<.004:end=None
            result=self.safe(lambda:create_overlay(self.document,key,mode,start,end,image=image))
        if result:
            self.select([result])
            if mode.startswith('text'):self.open_text_editor(result,'text')
        return True

    def clear_tool(self):
        self.tool_mode=self.placement=self.placement_image=None
        if self.placement_preview is not None:
            self.placement_preview.remove()
            self.placement_preview=None
            self.schedule_draw()
        self.canvas.unsetCursor()

    def preview_tool(self,event):
        if self.placement is None or self.tool_mode not in ('line','arrow','rect','ellipse'):
            return
        from matplotlib.lines import Line2D
        from matplotlib.patches import Rectangle,Ellipse
        _,axes,start=self.placement
        end=axes.transAxes.inverted().transform((event.x,event.y))
        artist=self.placement_preview
        if artist is None:
            style={'transform':axes.transAxes,'linestyle':'--','color':'#266caa','zorder':15}
            artist=Line2D([],[],**style) if self.tool_mode=='line' else (
                Rectangle((0,0),1,1,fill=False,**style) if self.tool_mode=='rect' else
                Ellipse((0,0),1,1,fill=False,**style))
            artist._studio_overlay=True
            axes.add_artist(artist)
            self.placement_preview=artist
        if self.tool_mode in ('line','arrow'):
            artist.set_data((start[0],end[0]),(start[1],end[1]))
        elif self.tool_mode=='rect':
            artist.set_bounds(*np.minimum(start,end),*np.abs(end-start))
        else:
            artist.set(center=(start+end)/2,width=abs(end[0]-start[0]),height=abs(end[1]-start[1]))
        self.schedule_draw()

    def setup_graph_navigation(self):
        panel=QWidget(self.pages)
        row=QHBoxLayout(panel);row.setContentsMargins(0,0,3,1);row.setSpacing(4)
        self.graph_picker=QComboBox(panel);self.graph_picker.setObjectName('projectGraphPicker')
        self.graph_picker.hide()
        self.graph_picker.setToolTip('Активный график проекта')
        self.graph_picker.currentIndexChanged.connect(self.graph_chosen)
        row.addWidget(self.graph_picker)
        button=QToolButton(panel);button.setText('Графики');button.setObjectName('projectGraphMenu')
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu=self.menuBar().addMenu('График') if self.embedded else QMenu(button)
        self.graph_new=menu.addAction('Новый график',lambda:self.safe(self.new_graph))
        menu.addAction('Переименовать график…',lambda:self.safe(self.rename_graph))
        self.graph_remove=menu.addAction('Удалить график…',lambda:self.safe(self.delete_graph))
        if self.embedded:panel.hide()
        else:button.setMenu(menu);row.addWidget(button)
        self.pages.setCornerWidget(panel,Qt.Corner.TopRightCorner)
        self._graph_labels=()

    def open_workspace_item(self,item,column=0):
        payload=item.data(0,Qt.ItemDataRole.UserRole)
        if self.busy or not payload:return
        kind,key=payload
        if kind=='graph':
            self.session.select_graph(key)
            self.pages.setCurrentIndex(0)
        else:
            self.worksheet.show_sheet(key)
            self.pages.setCurrentIndex(1)
        self.refresh_navigator()

    def refresh_navigator(self):
        if not hasattr(self,'worksheet'):return
        graphs=tuple((g.id,g.name) for g in self.session.graphs)
        sheets=tuple((s.id,s.name) for s in self.session.workbook.worksheets)
        signature=(graphs,sheets)
        if signature!=getattr(self,'_navigator_signature',None):
            self._navigator_signature=signature
            self.navigator.clear()
            self.navigator_items={}
            for kind,name,records in (('graph','Графики',graphs),('table','Таблицы',sheets)):
                parent=QTreeWidgetItem(self.navigator,[name])
                parent.setExpanded(True)
                for key,label in records:
                    item=QTreeWidgetItem(parent,[label])
                    item.setIcon(0,workspace_icon(kind))
                    item.setData(0,Qt.ItemDataRole.UserRole,(kind,key))
                    item.setToolTip(0,label)
                    self.navigator_items[kind,key]=item
        mode='table' if self.pages.currentIndex()==1 else 'graph'
        key=self.session.sheet if mode=='table' else self.session.active_id
        item=self.navigator_items.get((mode,key))
        if item:self.navigator.setCurrentItem(item)
        self.doc_count.setText(f'●  Графики {len(graphs)}   ·   Листы {len(sheets)}')
        self.navigator.setMaximumHeight(min(190,max(100,(len(graphs)+len(sheets)+2)*23)))

    def refresh_graphs(self):
        labels=tuple((graph.id,graph.name) for graph in self.session.graphs)
        self.graph_picker.blockSignals(True)
        if self._graph_labels!=labels:
            self.graph_picker.clear()
            for key,name in labels:
                self.graph_picker.addItem(name,key)
                self.graph_picker.setItemData(self.graph_picker.count()-1,name,Qt.ItemDataRole.ToolTipRole)
            self._graph_labels=labels
        self.graph_picker.setCurrentIndex(self.graph_picker.findData(self.session.active_id))
        self.graph_picker.setToolTip(self.session.graph().name)
        self.graph_picker.setAccessibleDescription(self.session.graph().name)
        self.graph_picker.blockSignals(False)
        self.graph_new.setEnabled(len(labels)<MAX_GRAPHS)
        self.graph_remove.setEnabled(len(labels)>1)
        self.refresh_navigator()

    def graph_chosen(self,index):
        if index>=0:
            self.session.select_graph(self.graph_picker.itemData(index))
            self.pages.setCurrentIndex(0)

    def new_graph(self):
        if self.busy:return
        self.session.create_graph()
        self.pages.setCurrentIndex(0)

    def rename_graph(self):
        graph=self.session.graph()
        name,ok=QInputDialog.getText(self,'Имя графика','Имя',text=graph.name)
        if ok:self.session.rename_graph(graph.id,name)

    def delete_graph(self):
        graph=self.session.graph()
        message=QMessageBox(self)
        message.setWindowTitle('Удалить график?')
        message.setTextFormat(Qt.TextFormat.PlainText)
        message.setText(f'Удалить «{graph.name}» из проекта?')
        message.setInformativeText('Данные в таблицах сохранятся. Действие можно отменить.')
        button=message.addButton('Удалить',QMessageBox.ButtonRole.DestructiveRole)
        message.addButton(QMessageBox.StandardButton.Cancel)
        message.exec()
        if message.clickedButton() is button:self.session.remove_graph(graph.id)

    def refresh_analysis(self):
        available=not self.busy and any(len(s.columns)>=2 and s.rows for s in self.session.workbook.worksheets)
        self.analysis_action.setEnabled(available)
        self.analysis_action.setToolTip('Выберите числовой источник X/Y.' if available else 'Импортируйте лист с двумя столбцами и данными.')
        if self.analysis_manager is not None:
            self.analysis_manager.refresh()

    def analysis_layers(self,sheet_id,x_id,graph_id=None):
        """Only Worksheet-backed primary X coordinates can prove equivalence."""
        layers={}
        graph=self.session.graph(graph_id)
        document=graph.document
        for binding in self.session.workbook.bindings:
            if (binding.graph_id,binding.worksheet_id,binding.x_id)!=(graph.id,sheet_id,x_id):
                continue
            curve=document.objects.get(binding.curve_id)
            if curve is None:
                continue
            layer=document.objects[document.parent_layer(curve)]
            if layer.properties.get('projection')=='rectilinear' and layer.properties.get('visible',True):
                axes=graph.adapter.artists[layer.id]
                xlabel=axes.get_xlabel()
                layers[layer.id]=(layer.name,xlabel)
        return layers

    def open_analysis(self,operation=None,*,from_table=False):
        from .plot_analysis_ui import AnalysisDialog
        selection=self.selected()
        binding=self.session.binding(selection[0]) if not from_table and len(selection)==1 else None
        dialog=AnalysisDialog(self,binding=binding,operation=operation)
        self.analysis_dialogs.add(dialog)
        dialog.open()
        return dialog

    def apply_analysis_recipe(self):
        from fglab_core.plot_recipes import instantiate, prepare_recipe, read_json, validate_recipe
        from PySide6.QtWidgets import QAbstractItemView, QDialogButtonBox, QListWidget, QListWidgetItem

        sheet = self.worksheet.model.sheet
        if sheet is None:
            raise ValueError('Откройте лист для анализа.')
        path,_ = QFileDialog.getOpenFileName(self,'Выбрать рецепт','','Рецепт (*.json)')
        if not path:
            return
        recipe = read_json(path)
        validate_recipe(recipe)
        dialog = QDialog(self)
        dialog.setWindowTitle('Сопоставление рецепта · '+sheet.name)
        layout = QVBoxLayout(dialog)
        def ref(value):
            return value['header'] if 'header' in value else f'шаг {value["step"]+1}, выход {value["output"]+1}'
        from PySide6.QtWidgets import QPlainTextEdit
        mapping = QPlainTextEdit('\n'.join(
            f'{i} · X: {ref(step["x"])} · Y: {ref(step["y"])}'
            for i,step in enumerate(recipe['steps'],1)))
        mapping.setReadOnly(True)
        layout.addWidget(mapping)
        layout.addWidget(QLabel('Выберите Y для повтора первого входа. Без выбора используются заголовки рецепта.'))
        targets = QListWidget()
        targets.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for c in sheet.columns:
            item = QListWidgetItem(c.name,targets)
            item.setData(Qt.ItemDataRole.UserRole,c.id)
        layout.addWidget(targets)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        chosen = tuple(item.data(Qt.ItemDataRole.UserRole) for item in targets.selectedItems())
        for target in chosen or (None,):
            instantiate(recipe['steps'],sheet,target)
        session = self.session
        self.background(lambda cancel:('worksheet',session,prepare_recipe(session,sheet,recipe,cancel,chosen),
                                       'Применение рецепта'), 'Выполнение рецепта…')

    def batch_analysis(self, retry=False):
        from fglab_core.plot_recipes import batch_files, read_json, retry_files, run_batch, validate_recipe

        path,_ = QFileDialog.getOpenFileName(self,'Выбрать журнал' if retry else 'Выбрать рецепт','','JSON (*.json)')
        if not path:
            return
        spec = read_json(path,64*1024**2 if retry else 4*1024**2)
        if retry:
            files,recipe,graphs = retry_files(spec),spec['recipe'],spec.get('graphs',True)
        else:
            recipe = spec
            validate_recipe(recipe)
            folder = QFileDialog.getExistingDirectory(self,'Папка исходных данных')
            if not folder:
                return
            files = batch_files(folder)
            graphs = QMessageBox.question(self,'Рисунки результатов',
                'Сохранять графики каждого шага в PNG?') == QMessageBox.StandardButton.Yes
        target = QFileDialog.getExistingDirectory(self,'Папка для нового пакетного результата')
        if not target:
            return
        self.background(lambda cancel:('batch-analysis',*run_batch(recipe,files,target,cancel,graphs=graphs)),
                        f'Пакетный анализ · {len(files)} файлов…')

    def analysis_report(self):
        from fglab_core.plot_recipes import project_report, write_json
        path,_ = QFileDialog.getSaveFileName(self,'Отчёт проекта','Анализ проекта.json','Отчёт (*.json)')
        if path:
            write_json(path,project_report(self.session.workbook))
            self.status.setText('Отчёт анализа сохранён.')

    def recompute_analysis(self):
        session = self.session
        book = session.workbook
        if not book.operations:
            raise ValueError('В проекте пока нет операций анализа.')
        self.background(lambda cancel:('worksheet',session,session.prepare_all_analysis(cancel),
                                       'Пересчёт всех операций'), 'Пересчёт всех операций…')

    def open_analysis_manager(self):
        from .plot_analysis_ui import AnalysisManager
        if self.analysis_manager is None:
            self.analysis_manager=AnalysisManager(self)
        self.analysis_manager.refresh()
        self.analysis_manager.show()
        self.analysis_manager.raise_()

    def start_analysis_roi(self,dialog,graph_id,layer):
        if self.session.active_id!=graph_id:
            dialog.receive_range(None)
            return
        self.pages.setCurrentIndex(0)
        self.cancel_canvas_drag()
        self.analysis_roi=(dialog,self.adapter.artists[layer],None)
        self.canvas.setCursor(Qt.CursorShape.CrossCursor)
        self.canvas.setFocus()
        self.status.setText('Перетащите указатель между границами X. Esc — отмена.')

    def end_analysis_roi(self,limits=None,*,restore=True):
        if self.analysis_roi is None:return
        dialog,_,_=self.analysis_roi
        self.analysis_roi=None
        self.clear_roi_band()
        self.canvas.unsetCursor()
        self.status.setText('Готово')
        if restore:dialog.receive_range(limits)

    def press(self,event):
        if self.analysis_roi is None:
            if self.tool_press(event):return
            from fglab_core.plot_interaction import has_control
            if event.button==1 and event.dblclick and not self.busy and not has_control(event):
                key,part=self.hit_target(event)
                if part in ('text','axis-label','title'):
                    self.open_text_editor(key,part)
                    return
            return super().press(event)
        dialog,axes,_=self.analysis_roi
        if event.button==1 and event.inaxes is axes and event.xdata is not None:
            self.analysis_roi=(dialog,axes,float(event.xdata))

    def edit_tree_text(self,index):
        key=index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        obj=self.document.objects.get(key)
        if index.column()==0 and obj is not None and obj.kind=='text':
            self.open_text_editor(key,'text')

    def open_text_editor(self,key,part):
        from PySide6.QtWidgets import QApplication
        from .plot_text_editor import PlotTextEditor
        if self.busy or self.text_dialog is not None:
            return
        self.cancel_canvas_drag()
        obj=self.document.objects[key]
        artist=self.adapter.artists[key]
        title=part=='title'
        if title:
            artist=artist.title
        field='title' if title else 'text'
        size='titlesize' if title else 'fontsize'
        script_field='title_scripts' if title else 'scripts'
        font=artist.get_fontfamily()[0]
        dialog=PlotTextEditor(self,obj.properties[field],font,obj.properties[size],obj.data.get(script_field,[]))
        self.text_dialog=dialog
        document=self.document

        def commit(content,family,points,scripts):
            if self.busy or self.document is not document or key not in document.objects:
                raise ValueError('Этот объект уже недоступен.')
            current=document.objects[key]
            data=current.data.copy()
            if scripts:
                data[script_field]=scripts
            else:
                data.pop(script_field,None)
            props={field:content,size:points}
            if title and family!=font:
                data['title_font']=family
            elif not title:
                props['fontfamily']=family
            document.changes({key:{'properties':props,'data':data}},'Редактирование текста')

        dialog.commit=commit
        dialog.finished.connect(lambda _:setattr(self,'text_dialog',None))
        self.select([key])
        box=artist.get_window_extent(self.canvas.get_renderer())
        ratio=self.canvas.device_pixel_ratio
        origin=self.canvas.mapToGlobal(QPoint(round(box.x0/ratio),
                                              round(self.canvas.height()-box.y0/ratio)+8))
        screen=QApplication.screenAt(origin) or self.screen()
        bounds=screen.availableGeometry()
        dialog.adjustSize()
        dialog.move(max(bounds.left(),min(origin.x(),bounds.right()-dialog.width())),
                    max(bounds.top(),min(origin.y(),bounds.bottom()-dialog.height())))
        dialog.open()
        dialog.input.setFocus()
        dialog.input.selectAll()

    def scroll(self,event):
        if self.analysis_roi is None:
            super().scroll(event)

    def clear_roi_band(self):
        if self.roi_band is not None:
            self.roi_band.remove()
            self.roi_band=None
            self.schedule_draw()

    def cancel_canvas_drag(self):
        if self.drag is not None:
            self.canvas.unsetCursor()
        super().cancel_canvas_drag()

    def paint_drag(self,drag):
        if drag['kind'] not in ('axis-label','text','title','decoration','resize') or not self.canvas.isVisible():
            return False
        artist=drag['artist']
        cache=drag.get('blit')
        if cache is None:
            self.timer.stop()
            frame=next((a for a in self.adapter.selection_artists if getattr(a,'target',None) is artist),None)
            if frame is None:
                frame=(DecorationFrame(artist) if drag['kind'] in ('decoration','resize') else TextFrame(artist))
                frame.set_figure(self.adapter.figure)
            visible=frame.get_visible()
            try:
                frame.set_visible(False)
                artist.set_visible(False)
                self.canvas.draw()
                renderer=self.canvas.get_renderer()
                cache=drag['blit']=(renderer,self.canvas.copy_from_bbox(self.adapter.figure.bbox),frame)
            finally:
                frame.set_visible(visible)
                artist.set_visible(True)
        renderer,background,frame=cache
        if renderer is not self.canvas.get_renderer():
            drag.pop('blit',None)
            return False
        self.canvas.restore_region(background)
        artist.draw(renderer)
        frame.draw(renderer)
        self.canvas.blit()
        return True

    def motion(self,event):
        if self.analysis_roi is None:
            if self.tool_mode:
                self.preview_tool(event)
                return
            super().motion(event)
            if self.drag and self.drag.get('active'):
                kind=self.drag['kind']
                if kind=='scale':
                    cursor=Qt.CursorShape.SizeHorCursor if 'x' in self.drag['view'] else Qt.CursorShape.SizeVerCursor
                else:
                    cursor={'pan':Qt.CursorShape.ClosedHandCursor,'zoom':Qt.CursorShape.CrossCursor}.get(
                        kind,Qt.CursorShape.SizeAllCursor)
                self.canvas.setCursor(cursor)
            return
        dialog,axes,start=self.analysis_roi
        if start is None or event.inaxes is not axes or event.xdata is None:
            return
        from matplotlib.patches import Rectangle
        if self.roi_band is None:
            self.roi_band=Rectangle((start,0),0,1,transform=axes.get_xaxis_transform(),
                                    facecolor='#4b9bdd',edgecolor='#236290',alpha=.28,zorder=7)
            self.roi_band._studio_overlay=True
            axes.add_artist(self.roi_band)
        low,high=sorted((start,float(event.xdata)))
        self.roi_band.set_x(low);self.roi_band.set_width(high-low)
        sheet=self.session.workbook.sheet(dialog.sheet.currentData())
        units=sheet.column(dialog.x.currentData()).units
        self.status.setText(f'Диапазон X {low:.8g} … {high:.8g} {units} · Esc — отмена')
        self.schedule_draw()

    def release(self,event):
        if self.analysis_roi is None:
            if self.finish_tool(event):return
            super().release(event)
            if self.drag is None:self.canvas.unsetCursor()
            return
        _,axes,start=self.analysis_roi
        end=event.xdata
        if start is not None and event.inaxes is axes and end is not None and math.isfinite(end) and end!=start:
            self.end_analysis_roi(tuple(sorted((start,float(end)))))
        else:
            self.status.setText('Перетащите указатель внутри выбранных осей. Esc — отмена.')

    def page_changed(self,*args):
        self.cancel_canvas_drag()
        graph=self.pages.currentIndex()==0
        self.session.page='graph' if graph else 'table'
        self.context_export.setToolTip('Выбрать размер и формат рисунка.' if graph else 'Экспортировать данные таблицы в CSV, TSV или XLSX.')
        if self.embedded:
            self.context_export.setText('Экспорт')
        self.rail.setVisible(self.manager_on.isChecked());self.tree.setVisible(graph and self.manager_on.isChecked())
        self.objects_caption.setVisible(graph and self.manager_on.isChecked())
        self.refresh_navigator()
        self.properties.setVisible(graph and self.properties_on.isChecked() and (not self.embedded or bool(self.selected())))
        for widget in (self.properties_on,*self.graph_controls):widget.setEnabled(graph)
        if graph:
            self.refresh_welcome()
            self.resize_timer.start(0)
            self.schedule_draw()

    def build_editor(self,kind,fields):
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        editor=QWidget();outer=QVBoxLayout(editor);outer.setContentsMargins(3,3,3,3)
        tabs=None;forms={};controls={};labels={}
        if kind in ('axis','line','errorbar'):
            tabs=QTabWidget();outer.addWidget(tabs)
            for title in (('Шкала','Оси','Текст','Сетка') if kind=='axis' else ('Линия','Маркеры','Заливка')):
                page=QWidget();form=QFormLayout(page);form.setContentsMargins(3,3,3,3);tabs.addTab(page,title);forms[title]=form
        else:forms['all']=QFormLayout();outer.addLayout(forms['all'])
        for label,key,typ in fields:
            if key in controls or (kind=='axis' and key in ('label','labelsize','fontfamily','fontweight','fontstyle')):
                continue
            if kind=='axis':category='Шкала' if key in ('minimum','maximum','auto','scale','inverted','original_ticks','step','minor','format') else 'Сетка' if key.startswith('grid') or key=='minor_grid' else 'Текст' if key in ('label','labelsize','fontfamily','fontweight','fontstyle','ticksize','tickfamily','tickweight','tickstyle','rotation','pad') else 'Оси'
            else:category='Маркеры' if key.startswith('marker') else 'Заливка' if key.startswith('fill') else 'Линия'
            form=forms[category if tabs else 'all']
            if typ=='bool':w=QCheckBox();w.clicked.connect(lambda checked=False,k=key,s=scroll:self.edit(k,s))
            elif typ=='width':
                from .plot_widgets import LineWidthChoice
                w=LineWidthChoice();w.activated.connect(lambda index,k=key,s=scroll:self.edit(k,s))
            elif key in ('linestyle','marker') and isinstance(typ,list):
                w=StrokeChoice(typ,key)
                w.activated.connect(lambda index,k=key,s=scroll:self.edit(k,s))
            elif isinstance(typ,list):
                w=QComboBox();w.addItems(typ);w.setEditable(True);w.activated.connect(lambda index,k=key,s=scroll:self.edit(k,s))
                w.lineEdit().editingFinished.connect(lambda k=key,s=scroll:self.edit(k,s))
            elif typ=='color':w=QPushButton();w.clicked.connect(lambda checked=False,k=key,s=scroll:self.choose_color(k,s))
            else:
                w=PropertyEntry();w.binding_epoch=0;w.draft_epoch=0
                w.editingFinished.connect(lambda k=key,s=scroll,field=w:self.edit(k,s,field.draft_epoch))
            w.setToolTip(label+'.');w.setMinimumWidth(65);w.setMaximumWidth(145)
            caption=QLabel(label);caption.setWordWrap(True);form.addRow(caption,w)
            controls[key]=(w,typ);labels[key]=caption
        outer.addStretch();scroll.setWidget(editor);self.property_stack.addWidget(scroll)
        self.editors[kind]=(scroll,controls,labels)

    def selected(self):return self._ids[:]
    def eventFilter(self,widget,event):
        if widget is self.center:
            if event.type()==QEvent.Type.MouseButtonPress and event.button()==Qt.MouseButton.LeftButton:self.select([])
            elif event.type()==QEvent.Type.Resize:self.resize_timer.start(35)
        return super().eventFilter(widget,event)
    def group_shortcut(self):
        from PySide6.QtWidgets import QApplication
        if self.pages.currentIndex()!=0:return
        command=self.document.ungroup if QApplication.keyboardModifiers()&Qt.KeyboardModifier.ShiftModifier else self.document.group
        self.safe(lambda:command(self.selected()))
    def interaction_mode(self):return self.mode.currentText()
    def safe(self,call):
        if self.busy:self.status.setText('Дождитесь завершения операции.');return
        try:return call()
        except (ValueError,TypeError,KeyError,OSError,MemoryError) as error:self.status.setText(str(error));self.show_properties()

    def select(self,ids):
        if self.busy:return
        self._epoch+=1;self._ids=[k for k in ids if k in self.document.objects];self._sync=True
        selection=self.tree.selectionModel();selection.clearSelection()
        for key in self._ids:
            if key in self._items:
                index=self._items[key][0].index();selection.select(index,QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
                parent=index.parent()
                while parent.isValid():self.tree.expand(parent);parent=parent.parent()
                self.tree.scrollTo(index)
        self._sync=False
        self.adapter.highlight(self._ids);self.show_properties();self.schedule_draw()

    def tree_selected(self,*args):
        if self._sync or self.busy:return
        self.select([i.data(Qt.ItemDataRole.UserRole) for i in self.tree.selectionModel().selectedRows(0)])

    def refresh_tree(self):
        self._sync=True
        # Preserve QModelIndexes/expanded branches for unchanged objects.
        topology=tuple((k,o.parent) for k,o in self.document.objects.items())
        expanded={k for k,(item,_) in self._items.items() if self.tree.isExpanded(item.index())}
        if topology!=getattr(self,'_topology',None):
            self._topology=topology
            self.tree_model.removeRows(0,self.tree_model.rowCount());self._items={}
        for key in list(self._items):
            if key not in self.document.objects:
                item=self._items.pop(key)[0];(item.parent() or self.tree_model.invisibleRootItem()).removeRow(item.row())
        created=[]
        for key,o in self.document.objects.items():
            parent=self._items[o.parent][0] if o.parent in self._items else self.tree_model.invisibleRootItem()
            if key not in self._items:
                item=QStandardItem();visible=QStandardItem();item.setData(key,Qt.ItemDataRole.UserRole)
                self._items[key]=(item,visible);parent.appendRow([item,visible])
                created.append(key)
            item,visible=self._items[key];old_parent=item.parent() or self.tree_model.invisibleRootItem()
            if old_parent is not parent:
                row=old_parent.takeRow(item.row());parent.appendRow(row)
            item.setText(o.name or KIND.get(o.kind,o.kind))
            item.setToolTip(o.properties['text'] or item.text() if o.kind=='text' else item.text())
            visible.setData('Видимость',Qt.ItemDataRole.AccessibleDescriptionRole)
            values=[self.document.objects[k].properties.get('visible',True) for k in self.document.members([key])] if o.kind=='group' else []
            visible.setText('◐' if values and any(values) and not all(values) else '●' if (all(values) if values else o.properties.get('visible',True)) else '○')
        # Groups can be appended after their children in PlotDocument order.
        for key,o in self.document.objects.items():
            if o.parent in self._items:
                item=self._items[key][0];parent=self._items[o.parent][0];old=item.parent() or self.tree_model.invisibleRootItem()
                if old is not parent:parent.appendRow(old.takeRow(item.row()))
        for key in expanded|set(created):
            if key in self._items:self.tree.setExpanded(self._items[key][0].index(),True)
        for key in self._ids:
            if key in self._items:self.tree.selectionModel().select(self._items[key][0].index(),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
        self._sync=False

    def show_properties(self):
        ids=self.document.members(self.selected());objects=[self.document.objects[k] for k in ids]
        if self.embedded:self.properties.setVisible(bool(objects) and self.properties_on.isChecked() and self.pages.currentIndex()==0)
        legend=len(objects)==1 and objects[0].kind=='legend'
        self.sequence.setVisible(len(objects)>1);self.entries.setVisible(legend);self.remove_legend_button.setVisible(legend)
        if not objects:
            self._active_editor=None;self.property_stack.setCurrentWidget(self.empty_editor);self.heading.setText('');return
        first=objects[0];editor,controls,labels=self.editors[first.kind if first.kind in SCHEMA else 'unsupported'];self._active_editor=editor
        self.heading.setText(KIND.get(first.kind,first.kind)+(f' · {len(objects)}' if len(objects)>1 else f' · {first.name}'));self.heading.setToolTip(self.heading.text());self.property_stack.setCurrentWidget(editor)
        for key,(w,typ) in controls.items():
            common=all(key in o.properties for o in objects);w.setVisible(common);labels[key].setVisible(common)
            if not common:continue
            value=first.properties[key];same=all(o.properties[key]==value for o in objects)
            text=' '.join(map(str,value)) if typ=='vector' else format(value,'.4g') if key in ('minimum','maximum') else str(value)
            text=text if same else '';w.setProperty('display_value',text)
            if isinstance(w,QCheckBox):w.setChecked(bool(value) if same else False)
            elif isinstance(w,QComboBox):w.setCurrentText(text)
            elif isinstance(w,QLineEdit):w.setText(text);w.binding_epoch=self._epoch
            else:w.setText(text or 'Исходный')
            locked=first.kind=='axis' and bool(first.data.get('render_only'))
            linked=first.kind=='axis' and (first.data.get('linked') or self.adapter.artists[first.id][0].name!='rectilinear')
            w.setEnabled(not locked and not (linked and key in ('minimum','maximum','scale','auto','inverted','spine_position')))

    def edit(self,key,editor,epoch=None,value=None):
        if self.busy or editor is not self._active_editor or epoch is not None and epoch!=self._epoch:return
        fields=next(v[1] for v in self.editors.values() if v[0] is editor);w,typ=fields[key]
        raw=value if value is not None else w.isChecked() if typ=='bool' else w.currentData() if isinstance(w,StrokeChoice) else w.currentText() if isinstance(w,QComboBox) else w.text()
        if value is None and str(raw)==w.property('display_value'):return
        def apply():
            if raw is None or raw=='' and typ not in ('str',list):return
            parsed=bool(raw) if typ=='bool' else float(str(raw).replace(',','.')) if typ in ('float','width') else int(raw) if typ=='int' else [float(x) for x in raw.split()] if typ=='vector' else raw
            if isinstance(parsed,(int,float)) and not np.isfinite(parsed):raise ValueError('Введите конечное число.')
            if key in ('alpha','fill_alpha','marker_alpha') and not 0<=parsed<=1:raise ValueError('Прозрачность: 0–1.')
            if key in ('width','height') and all(self.document.objects[k].kind=='shape' for k in self.selected()):
                pass
            elif key in ('linewidth','markersize','markeredgewidth','error_width','capsize','ticksize','labelsize','fontsize','width','height','dpi','columns','grid_width','headsize') and parsed<0:raise ValueError('Значение не может быть отрицательным.')
            if key=='position' and (len(parsed)!=4 or not np.isfinite(parsed).all() or min(parsed[2:])<=0):raise ValueError('Положение: x y ширина высота, размеры >0.')
            if key=='auto' and parsed:
                limits=self.adapter.fit_limits()
                patches={}
                for ident in self.document.members(self.selected()):
                    obj=self.document.objects[ident]
                    if obj.kind=='axis' and not obj.data.get('linked'):
                        values=limits.get(ident,{}).get('properties',{})
                        patches[ident]={'properties':{**values,'auto':True},
                                        'data':{**obj.data,'stored_auto_limits':True}}
                self.document.changes(patches,'Автоматические пределы')
                return
            self.document.style(self.selected(),{key:parsed},merge=(tuple(self.document.members(self.selected())),key))
        self.safe(apply)

    def choose_color(self,key,editor):
        if editor is not self._active_editor:return
        epoch=self._epoch;fields=next(v[1] for v in self.editors.values() if v[0] is editor)
        chosen=QColorDialog.getColor(parent=self)
        if chosen.isValid():self.edit(key,editor,epoch,chosen.name())

    def project_changed(self,deltas):
        if self.closed:return
        self.refresh_graphs();self.worksheet.refresh();self.refresh_analysis();self.update_title();self.update_commands()
        for dialog in tuple(self.analysis_dialogs):
            if not dialog._finished:
                dialog.project_changed()
        active=self.session.graph().adapter
        if active is not self.adapter:
            self.switch_adapter(active)
            self.pages.refresh(deltas)
            return
        delta=next((item for item in deltas if item.document is self.document),None)
        if delta is not None:
            if not delta.data_only:
                self._ids=[k for k in self._ids if k in self.document.objects]
                self.refresh_tree();self.refresh_layers();self.show_properties();self.resize_timer.start(30)
            self.schedule_draw()

        self.pages.refresh(deltas)

    def set_theme(self,palette):
        from .plot_worksheet import style_data_table
        self._grid_theme=palette
        style_data_table(self.worksheet.view,palette)
        for key,sub in self.pages.documents.items():
            if key[0]=='table':style_data_table(sub.preview,palette)
        for name,button in self.tools.items():button.setIcon(icon(name,palette['ink'],22,self.devicePixelRatioF()))
        self.welcome.setStyleSheet(f"QWidget#plotWelcome {{background:{palette['shell']};border-radius:6px;}}")
        self.center.setStyleSheet(f"QWidget#plotPaperArea {{background:{palette['shell']};}}")
        self.setStyleSheet(f"""
          QWidget#plotTaskHeader {{background:{palette['panel']};border:1px solid {palette['outline']};border-radius:8px;}}
          QLabel#bookCaption {{font-size:17px;font-weight:650;color:{palette['ink']};}}
          QPushButton#plotPrimary {{background:{palette['action']};color:{palette['actionInk']};}}
          QMainWindow#studioFrame,QWidget#studioBody {{background:{palette['shell']};color:{palette['ink']};}}
          QWidget#studioBrandBar {{background:{palette['sidebar']};border-bottom:1px solid {palette['outline']};}}
          QLabel#studioWordmark {{font-size:27px;font-weight:760;}}
          QLabel#studioProductName {{font-size:14px;font-weight:650;}}
          QLabel#studioProjectLabel,QLabel[railCaption="true"] {{color:{palette['muted']};font-size:11px;}}
          QLabel[railCaption="true"] {{font-weight:650;}}
          QLabel#studioDocCount {{color:{palette['good']};}}
          QWidget#studioRail,QWidget#studioInspector {{background:{palette['panel']};color:{palette['ink']};}}
          QTreeWidget#projectNavigator {{background:{palette['panel']};border:0;}}
          QMdiArea#documentArea {{background:{palette['shell']};}}
          QWidget#canvasTools {{background:{palette['panel']};border-bottom:1px solid {palette['outline']};}}
        """)
        from PySide6.QtGui import QBrush,QColor
        self.pages.area.setBackground(QBrush(QColor(palette['shell'])))

    def schedule_draw(self):
        if not self.timer.isActive():self.timer.start(25)
    def draw(self):
        if not self.closed and self.center.isVisible():
            self.draw_count+=1;self.canvas.invalidate_frame();self.canvas.draw_idle()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'pages') and hasattr(self.pages,'focus_button'):
            compact=self.width()<1000
            if compact and not self.compact:
                self.compact_properties=self.properties_on.isChecked()
                self.properties_on.setChecked(False)
            elif self.compact and not compact:
                self.properties_on.setChecked(self.compact_properties)
            self.compact=compact
        if hasattr(self,'resize_timer'):
            self.cancel_canvas_drag();self.resize_timer.start(35)
    def refresh_welcome(self):
        empty=(not self.path and len(self.session.graphs)==1 and not self.session.workbook.worksheets
               and not any(o.kind in ('line','scatter','bar','errorbar','map','contour','collection','text','unsupported','shape','picture')
                           and o.data.get('transform')!='axis-label' for o in self.document.objects.values()))
        self.canvas.setVisible(not empty)
        self.welcome.setVisible(empty)
        if empty:
            self.welcome.setGeometry(self.center.rect())

    def layout_paper(self):
        self.refresh_welcome()
        page=next(o for o in self.document.objects.values() if o.kind=='page').properties
        header=self.task_bar_height(self.center.width()) if self.embedded else 36
        self.canvas_tools.setGeometry(0,0,self.center.width(),header)
        self.canvas_tools.raise_()
        w=max(2,self.center.width());h=max(2,self.center.height()-header);aspect=page['width']/page['height']
        if w/h>aspect:w=max(2,round(h*aspect))
        else:h=max(2,round(w/aspect))
        self.canvas.setGeometry((self.center.width()-w)//2,header+(self.center.height()-header-h)//2,w,h)
        dpi=max(1,w/page['width']);f=self.adapter.figure
        if abs(f.dpi-dpi)>.001 or abs(f.bbox.width-w)>.5 or abs(f.bbox.height-h)>.5:
            f.set_dpi(dpi);f.set_size_inches(w/dpi,h/dpi,forward=False);self.schedule_draw()

    def toggle_tree_visibility(self,key):self.select([key]);self.toggle_visibility()
    def toggle_visibility(self):
        ids=self.document.members(self.selected())
        state=not all(self.document.objects[k].properties.get('visible',True) for k in ids)
        self.safe(lambda:self.document.style(ids,{'visible':state}))
    def color_sequence(self):
        from matplotlib import colormaps
        from matplotlib.colors import to_hex
        ids=[k for k in self.document.members(self.selected()) if self.document.objects[k].kind in ('line','scatter','bar','errorbar')]
        self.safe(lambda:self.document.changes({k:{'properties':{'color':to_hex(colormaps['tab10'](i%10))}} for i,k in enumerate(ids)},'Цветовая последовательность'))
    def reorder(self,delta):
        self.safe(lambda:self.document.changes({k:{'properties':{'zorder':self.document.objects[k].properties.get('zorder',2)+delta}} for k in self.document.members(self.selected()) if 'zorder' in self.document.objects[k].properties},'Порядок отрисовки'))
    def undo(self):self.cancel_canvas_drag();self.safe(self.document.undo)
    def redo(self):self.cancel_canvas_drag();self.safe(self.document.redo)
    def confirm_reset(self):
        if QMessageBox.question(self,'Восстановить исходный график','Восстановить исходное оформление и убрать добавленные объекты?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)==QMessageBox.StandardButton.Yes:self.reset()

    def reset(self):self.safe(self.session.reset_plot)
    def remove_legend(self):self.safe(lambda:self.document.changes({k:None for k in self.selected() if self.document.objects[k].kind=='legend'},'Удаление легенды'))
    def add_legend(self):
        ids=self.selected()
        if len(ids)!=1 or self.document.objects[ids[0]].kind not in ('page','layer'):return
        parent=ids[0];existing=next((o for o in self.document.objects.values() if o.kind=='legend' and o.parent==parent),None)
        if existing:self.safe(lambda:self.document.style([existing.id],{'visible':True}));self.select([existing.id]);return
        import uuid
        o=PlotObject(uuid.uuid4().hex,'legend',parent,'Легенда',{'visible':True,'fontsize':10.,'fontfamily':'DejaVu Sans','fontweight':'normal','location':1,'columns':1,'frame':True,'facecolor':'#ffffff','edgecolor':'#cccccc','alpha':.8,'borderpad':.4,'selected':'','order':'','anchor':''})
        self.safe(lambda:self.document.changes({o.id:o.record()},'Добавление легенды'));self.select([o.id])

    def context(self,point):
        if self.sender() is self.tree:
            index=self.tree.indexAt(point)
            key=index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole) if index.isValid() else None
            if key not in self.selected():self.select([key] if key else [])
        else:
            from matplotlib.backend_bases import MouseEvent
            factor=self.canvas.device_pixel_ratio
            event=MouseEvent('button_press_event',self.canvas,point.x()*factor,
                             (self.canvas.height()-point.y())*factor,button=3)
            key,part=self.hit_target(event)
            if key is not None:self.select([key])
        origin=self.sender().mapToGlobal(point)
        menu=QMenu(self)
        if len(self.selected())==1:
            menu.addAction('Свойства объекта…',lambda:self.object_popup(origin))
        for title,action in [('Показать / скрыть',self.toggle_visibility),('Группировать',lambda:self.safe(lambda:self.document.group(self.selected()))),('Разгруппировать',lambda:self.safe(lambda:self.document.ungroup(self.selected()))),('На передний план',lambda:self.reorder(1)),('На задний план',lambda:self.reorder(-1)),('Добавить легенду',self.add_legend),('Состав легенды',self.legend_entries)]:menu.addAction(title,action)
        members=self.document.members(self.selected())
        linked={key for key in members if self.session.binding(key)}
        if len(members)==1 and linked:
            menu.addAction('Анализ…',lambda:self.safe(self.open_analysis))
            menu.addAction('Показать источник в таблице',lambda:self.safe(
                lambda:self.worksheet.highlight_source(self.session.binding(members[0]))))
            if self.session.binding(members[0]).roi:
                menu.addAction('Удалить сохранённую область X', lambda:self.safe(
                    lambda:self.session.set_roi(self.session.binding(members[0]), None)))
            menu.addAction('Изменить источник…',lambda:self.safe(
                lambda:self.worksheet.choose_curve_source(members[0])))
        if linked:
            menu.addAction('Удалить связанные кривые',lambda:self.safe(lambda:self.session.remove_curves(members)))
        overlays=[key for key in members if self.document.objects[key].kind in ('shape','picture') or
                  self.document.objects[key].kind=='text' and
                  self.document.objects[key].data.get('transform')!='axis-label']
        if overlays:
            menu.addAction('Удалить объект',lambda:self.safe(lambda:self.document.changes(
                {key:None for key in overlays},'Удаление объекта')))
        menu.exec(origin)

    def object_popup(self,origin):
        if not self.selected():return
        dialog=QDialog(self)
        dialog.setWindowTitle(self.heading.text())
        layout=QVBoxLayout(dialog)
        sizes=self.split.sizes()
        layout.addWidget(self.properties)
        self.properties.show()
        dialog.resize(310,430)
        bounds=self.screen().availableGeometry()
        origin.setX(max(bounds.left(),min(origin.x(),bounds.right()-dialog.width())))
        origin.setY(max(bounds.top(),min(origin.y(),bounds.bottom()-dialog.height())))
        dialog.move(origin)
        try:
            dialog.exec()
        finally:
            self.split.addWidget(self.properties)
            self.split.setSizes(sizes)
            self.page_changed()
            dialog.deleteLater()

    def legend_entries(self):
        ids=self.selected()
        if len(ids)!=1 or self.document.objects[ids[0]].kind!='legend':return
        key=ids[0];node=self.document.objects[key];layer=self.document.parent_layer(node);epoch=self._epoch
        rows=[o for o in self.document.objects.values() if o.kind in ('line','scatter','bar','errorbar') and self.document.parent_layer(o)==layer]
        order=node.properties.get('order','').split();rows.sort(key=lambda o:order.index(o.id) if o.id in order else len(order))
        dialog=QDialog(self);dialog.setWindowTitle('Состав и порядок легенды');layout=QVBoxLayout(dialog);box=QListWidget();box.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        for o in rows:
            box.addItem(o.name);box.item(box.count()-1).setData(Qt.ItemDataRole.UserRole,o.id)
            box.item(box.count()-1).setSelected(not node.properties['selected'] or o.id in node.properties['selected'].split())
        layout.addWidget(box);buttons=QHBoxLayout();layout.addLayout(buttons)
        def move(delta):
            indexes=box.selectedIndexes()
            if len(indexes)!=1:return
            i=indexes[0].row();j=max(0,min(box.count()-1,i+delta));item=box.takeItem(i);box.insertItem(j,item);item.setSelected(True)
        for title,action in [('↑',lambda:move(-1)),('↓',lambda:move(1)),('Применить',dialog.accept)]:
            b=QPushButton(title);b.setToolTip(title);b.clicked.connect(action);buttons.addWidget(b)
        if dialog.exec()==QDialog.DialogCode.Accepted and self._epoch==epoch and key in self.document.objects:
            chosen=' '.join(box.item(i).data(Qt.ItemDataRole.UserRole) for i in range(box.count()) if box.item(i).isSelected())
            self.safe(lambda:self.document.style([key],{'selected':chosen or '__none__','order':' '.join(box.item(i).data(Qt.ItemDataRole.UserRole) for i in range(box.count()))}))
        dialog.deleteLater()

    def background(self,operation,message):
        if self.busy:return
        self.cancel_canvas_drag()
        self.clear_tool()
        self.busy=True;self.status.setText(message);self.cancel_button.show();self.update_commands();self.worker.submit(operation)
    def update_commands(self):
        self.progress.setVisible(self.busy)
        for widget in (self.graph_picker,self.graph_new,self.graph_remove,self.canvas_tools,
                       self.property_stack,self.worksheet):
            widget.setEnabled(not self.busy)
        self.refresh_analysis()
        for key in ('open','save','save_as','import','example','export','export_graph'):
            self.commands[key].setEnabled(not self.busy)
        self.commands['export_data'].setEnabled(not self.busy and bool(self.session.workbook.worksheets))
        for key,command in (('undo',self.session.history[self.session.cursor-1] if self.session.cursor else None),
                            ('redo',self.session.history[self.session.cursor] if self.session.cursor<len(self.session.history) else None)):
            title='Отменить' if key=='undo' else 'Повторить'
            self.commands[key].setText(title+(' · '+command.label if command else '')+
                                       ('	Ctrl+Z' if key=='undo' else '	Ctrl+Y'))
            if key in self.tools:
                self.tools[key].setToolTip(self.commands[key].text().replace('	',' · '))
        self.commands['undo'].setEnabled(not self.busy and self.session.cursor>0)
        self.commands['redo'].setEnabled(not self.busy and self.session.cursor<len(self.session.history))

    @property
    def dirty(self):
        return self.needs_first_save or self.session.dirty or (
            self.saved_workspace is not None and self.pages.snapshot() != self.saved_workspace)

    def update_title(self):
        name=Path(self.path).name if self.path else 'Без имени'
        self.setWindowTitle(f'FGLab Plot Studio · {name}{" *" if self.dirty else ""}')
        self.project_label.setText(f'Рабочая область · {name}')
        if self.embedded:
            title=self.session.workbook.name if not self.path else Path(self.path).stem
            self.book_title.setText(title);self.book_title.setToolTip(str(self.path or title))
        self.project_label.setToolTip(name)
        self.documentStateChanged.emit()

    def work_done(self,value):
        self.busy=False;self.cancel_button.hide()
        if self.closed:return
        self.status.setText('Готово')
        if value and value[0]=='open':
            _,project,path=value
            self.replace_project(ProjectSession(project))
            self.path=path
        elif value and value[0]=='saved':
            _,path,state,layout=value
            self.path=path
            self.saved_workspace=layout
            self.needs_first_save=False
            if self.session.state==state:self.session.mark_saved()
            self.worksheet.refresh()
        elif value and value[0]=='worksheet':
            _,session,prepared,label=value
            if session is self.session:self.safe(lambda:session.apply_sheet(prepared,label))
        elif value and value[0]=='batch-import':
            _, session, sheets, errors = value
            if session is self.session:
                for sheet in sheets:
                    try:
                        session.put(sheet, 'Импорт данных')
                    except (ValueError, MemoryError) as error:
                        errors.append(f'{sheet.name}: {error}')
                if errors:
                    QMessageBox.warning(self, 'Импорт нескольких файлов', '\n'.join(errors))
        elif value and value[0]=='batch-analysis':
            _,folder,rows=value
            ok=sum(row['status']=='ok' for row in rows)
            QMessageBox.information(self,'Пакетный анализ',f'Обработано: {ok} из {len(rows)}.\nЖурнал: {folder / "run.json"}')
        elif value and value[0]=='analysis':
            _,session,(prepared,add)=value
            if session is self.session:self.safe(lambda:session.apply_sheet(prepared,'Пересчёт анализа',add=add))
        elif value and value[0]=='curves':
            _,session,sheet,layer,style,graph_id,new,prepared=value
            if session is self.session:
                self.safe(lambda:self.finish_curves(session.apply_curves(sheet,layer,style,graph_id,new,prepared),graph_id))
        self.update_title();self.update_commands();self.refresh_welcome()
        if value and value[0]!='worksheet':self.schedule_draw()
        if value and value[0]=='table-export':self.status.setText(f'Данные экспортированы · {Path(value[1]).name}')
        elif value and value[0]=='delivery':
            folder=Path(value[1])
            if folder.is_dir() and (folder/'exports.json').exists():
                from fglab_core.plot_recipes import read_json
                report=read_json(folder/'exports.json')
                entries=report['files']
                ok=sum(row['status']=='готово' for row in entries)
                self.status.setText(f'Экспортировано {ok} из {len(entries)} · {folder}')
                if ok!=len(entries):
                    QMessageBox.warning(self,'Пакетный экспорт',
                        '\n'.join(row['file']+' · '+row.get('error',row['status'])
                                  for row in entries if row['status']!='готово')+
                        '\nПолный отчёт сохранён в exports.json.')
            else:
                self.status.setText(f'Архив сохранён · {folder.name}')
        elif self.session.history_trimmed:
            self.status.setText(f'Готово · ранние действия вне бюджета истории ({self.session.history_trimmed})')
        if self._saving:
            self._saving=False;self.writeFinished.emit(bool(value and value[0]=='saved'))
        if value and value[0]=='saved' and self._after_save:
            action,self._after_save=self._after_save,None
            action()

    def work_failed(self,error):
        self.busy=False;self._after_save=None;self.cancel_button.hide()
        self.status.setText(str(error));self.update_commands()
        if self._saving:self._saving=False;self.writeFinished.emit(False)

    def save_to(self,path,*,export_graph=False):
        if self.busy:return False
        self.cancel_canvas_drag()
        from fglab_core.plot_codec import freeze,write_snapshot
        from fglab_core.plot_project import GraphSnapshot,save_project,snapshot_arrays
        path=str(path)
        project=Path(path).suffix.lower()=='.fplotproj'
        book=self.session.workbook
        if (book.worksheets or len(self.session.graphs)>1) and not (project or export_graph):
            raise ValueError('Для сохранения проекта выберите .fplotproj.')
        if export_graph and project:
            raise ValueError('Для экспорта графика выберите .fplot.')
        state=self.session.state
        page,sheet,active=self.session.page,self.session.sheet,self.session.active_id
        if project:
            workspace=self.pages.snapshot()
            snapshots=tuple(GraphSnapshot(g.id,g.name,freeze(g.adapter)) for g in self.session.graphs)
        else:
            snapshot=freeze(self.adapter)
        context=self.book_context()
        def write(cancel):
            if project:save_project(snapshots,book,path,active,page,sheet,cancel,workspace=workspace,project_context=context)
            else:write_snapshot(snapshot_arrays(snapshot),path,cancel)
            return None if export_graph else ('saved',path,state,workspace if project else None)
        self._saving=not export_graph
        self.background(write,'Сохранение…')
        return True

    def save_document(self):
        if self.busy:return False
        if self.parent_workspace and not self.path:
            return self.parent_workspace.save_default(self)
        needs_project=bool(self.session.workbook.worksheets) or len(self.session.graphs)>1 or self.session.graph().name!='График 1'
        if self.path and (not needs_project or Path(self.path).suffix.lower()=='.fplotproj'):
            return bool(self.safe(lambda:self.save_to(self.path)))
        return self.save_as()

    def save_as(self):
        if self.busy:return False
        ext='.fplotproj'
        target=Path(self.path).with_suffix(ext) if self.path else Path('Проект'+ext)
        path,_=QFileDialog.getSaveFileName(self,'Сохранить как',str(target),'FGLab PlotProject (*.fplotproj)')
        path=self.confirm_suffix(path,ext)
        return bool(path and self.safe(lambda:self.save_to(path)))

    def confirm_suffix(self,path,extension):
        if not path:
            return None
        original=Path(path)
        if original.suffix.lower()==extension:
            return original
        target=original.with_suffix(extension)
        if original.suffix or target.exists():
            message=f'Будет использовано имя «{target.name}».'
            if target.exists():
                message+=' Существующий файл будет заменён.'
            if QMessageBox.question(self,'Подтвердить имя файла',message)!=QMessageBox.StandardButton.Yes:
                return None
        return target

    def export_graph_document(self):
        if self.busy:return
        path,_=QFileDialog.getSaveFileName(self,'Экспорт графика','Иллюстрация.fplot','FGLab PlotDocument (*.fplot)')
        path=self.confirm_suffix(path,'.fplot')
        if path:self.safe(lambda:self.save_to(path,export_graph=True))

    def open_example(self,*,new_tab=True):
        if self.busy:return
        if self.parent_workspace and new_tab:
            return self.parent_workspace.new().open_example(new_tab=False)
        def open_sample():
            from fglab_core.plot_workbook import Column, Worksheet, Workbook
            from fglab_core.plot_worksheet_session import GraphDocument, ProjectData
            x=np.linspace(350,750,401)
            y=np.exp(-((x-520)/34)**2)+.26*np.exp(-((x-590)/38)**2)+.015*np.sin(x)
            sheet=Worksheet('Пример спектра',(Column('Длина волны',x,units='нм',role='X'),
                                             Column('Интенсивность',y,units='отн. ед.',role='Y')))
            graph=GraphDocument.blank('Спектр')
            session=ProjectSession(ProjectData((graph,),Workbook(worksheets=(sheet,)),graph.id))
            layer=next(o.id for o in graph.document.objects.values() if o.kind=='layer')
            session.add_curve(sheet,*[c.id for c in sheet.columns],layer,'Line')
            session.mark_saved()
            self.path=None
            self.replace_project(session)
            if self.parent_workspace:
                self.plot_name='Пример спектра';self.needs_first_save=True;self.parent_workspace.save_default(self)
            self.status.setText('Пример спектра · выберите кривую или откройте «Анализ».')
        self.proceed_unsaved(open_sample)

    def book_context(self):
        if self.parent_workspace:
            store=self.parent_workspace.main.molecule.store
            return store.root,store.identity

    def open_from(self,path):
        from fglab_core.plot_codec import load
        from fglab_core.plot_project import load_project
        from fglab_core.plot_worksheet_session import GraphDocument,ProjectData
        from fglab_core.plot_workbook import Workbook
        path=Path(path)
        context=self.book_context()
        def read(cancel):
            if path.suffix.lower()=='.fplotproj':
                result=load_project(path,cancel,project_context=context)
                if result is None:return None
            else:
                graph=GraphDocument('График 1',load(path))
                result=ProjectData((graph,),Workbook(),graph.id)
            if cancel.is_set():
                for graph in result.graphs:graph.adapter.close()
                return None
            return 'open',result,str(path)
        self.background(read,'Открытие…')

    def ask_unsaved(self):
        message=QMessageBox(self);message.setWindowTitle('Несохранённые изменения')
        message.setText('Сохранить изменения в текущем документе?')
        message.setStandardButtons(QMessageBox.StandardButton.Save|QMessageBox.StandardButton.Discard|
                                   QMessageBox.StandardButton.Cancel)
        message.button(QMessageBox.StandardButton.Save).setText('Сохранить')
        message.button(QMessageBox.StandardButton.Discard).setText('Не сохранять')
        message.button(QMessageBox.StandardButton.Cancel).setText('Отмена')
        message.setDefaultButton(QMessageBox.StandardButton.Save)
        return QMessageBox.StandardButton(message.exec())

    def proceed_unsaved(self,action):
        choice=self.ask_unsaved() if self.dirty else QMessageBox.StandardButton.Discard
        if choice==QMessageBox.StandardButton.Save:
            if self.save_document():self._after_save=action
        elif choice==QMessageBox.StandardButton.Discard:
            action()

    def open_transfer(self):
        path,_=QFileDialog.getOpenFileName(self,'Открыть архив проекта','','Архив передачи (*.zip)')
        if not path:
            return
        parent=QFileDialog.getExistingDirectory(self,'Папка восстановления проекта')
        if not parent:
            return
        def open_archive():
            from fglab_core.plot_delivery import restore_transfer
            from fglab_core.plot_project import load_project
            def read(cancel):
                restored=restore_transfer(path,parent,cancel)
                data=load_project(restored,cancel)
                return ('open',data,str(restored)) if data is not None else None
            self.background(read,'Проверка и восстановление архива…')
        self.proceed_unsaved(open_archive)

    def open_document(self):
        if self.parent_workspace:return self.parent_workspace.open_dialog()
        if self.busy:return
        path,_=QFileDialog.getOpenFileName(self,'Открыть документ','','FGLab (*.fplot *.fplotproj)')
        if path:self.proceed_unsaved(lambda:self.open_from(path))

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and all(url.isLocalFile() for url in event.mimeData().urls()):
            if all(Path(url.toLocalFile()).suffix.lower() in ('.csv','.tsv','.txt','.xlsx','.fplot','.fplotproj')
                   for url in event.mimeData().urls()):
                event.acceptProposedAction()

    def dropEvent(self, event):
        if self.busy:
            return
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if len(paths) == 1 and Path(paths[0]).suffix.lower() in ('.fplot','.fplotproj'):
            if self.parent_workspace:self.parent_workspace.open_path(paths[0])
            else:self.proceed_unsaved(lambda: self.open_from(Path(paths[0])))
        elif paths and all(Path(p).suffix.lower() in ('.csv','.tsv','.txt','.xlsx') for p in paths):
            self.import_data(paths=paths)
        else:
            return
        event.acceptProposedAction()

    def import_data(self, *, batch=False, paths=None):
        if self.busy:
            return
        if paths is None:
            filters = 'Таблицы (*.csv *.tsv *.txt *.xlsx);;Все файлы (*)'
            if batch:
                paths,_ = QFileDialog.getOpenFileNames(self, 'Импорт нескольких файлов', '', filters)
            else:
                name,_ = QFileDialog.getOpenFileName(self, 'Импорт данных', '', filters)
                paths = [name] if name else []
        if not paths:
            return
        dialog = ImportDialog(self, Path(paths[0]))
        if dialog.exec() == QDialog.DialogCode.Accepted:
            sheet = dialog.result_sheet
            def apply():
                self.session.put(sheet,'Импорт данных')
                self.pages.setCurrentIndex(1)
                self.worksheet.show_sheet(sheet.id)
                self.worksheet.view.setFocus()
            self.safe(apply)
            if len(paths) > 1:
                self.import_remaining(paths[1:], dialog.options(), bool(sheet.source), dialog.excel)
        dialog.dispose()

    def import_remaining(self, paths, options, linked, excel):
        from fglab_core.plot_table_import import read_input, read_source
        session = self.session
        def prepare(cancel):
            sheets, errors = [], []
            for name in paths:
                if cancel.is_set():
                    break
                path = Path(name)
                try:
                    if (path.suffix.lower() == '.xlsx') != excel:
                        raise ValueError('Для разных форматов выберите отдельные профили.')
                    if linked:
                        sheet = read_source(path, options, cancel)
                    else:
                        parsed = read_input(path, options, cancel)
                        if parsed is None:
                            break
                        if parsed.rejected or parsed.worksheet is None:
                            raise ValueError('Нет корректной таблицы или есть ошибочные строки.')
                        sheet = parsed.worksheet
                    if len(sheets) >= 32 or sum(s.rows * len(s.columns) for s in sheets) + sheet.rows * len(sheet.columns) > 8_000_000:
                        errors.append('Достигнут лимит размера книги. Остальные файлы не загружены.')
                        break
                    sheets.append(sheet)
                except (OSError, ValueError, MemoryError) as error:
                    errors.append(f'{path.name}: {error}')
            return 'batch-import', session, sheets, errors
        self.background(prepare,'Импорт нескольких файлов…')

    def finish_curves(self, ids, graph_id):
        if graph_id!=self.session.active_id:self.session.select_graph(graph_id)
        self.pages.setCurrentIndex(0)
        self.select(ids)

    def build_from_sheet(self,sheet,x,y,layer,style,start,stop,target):
        from fglab_core.plot_workbook import new_id
        from fglab_core.plot_worksheet_session import series_size
        session=self.session
        graph_id=target or new_id()
        new=target is None
        if series_size(sheet,start,stop)*len(y)>=150_000:
            def prepare(cancel):
                values=session.prepare_curves(sheet,x,y,style,start,stop,graph_id,cancel)
                return 'curves',session,sheet,layer,style,graph_id,new,values
            self.background(prepare,'Подготовка кривых…')
        else:
            values=session.prepare_curves(sheet,x,y,style,start,stop,graph_id)
            self.finish_curves(session.apply_curves(sheet,layer,style,graph_id,new,values),graph_id)

    def change_sheet(self, factory, label, *, work=0):
        session=self.session
        if work>=150_000 or session.workbook.operations:
            self.background(lambda cancel:('worksheet',session,session.prepare_sheet(factory(),cancel),label),
                            'Пересчёт таблицы и кривых…')
        else:
            session.put(factory(),label)

    def replace_adapter(self,adapter):
        self.replace_project(ProjectSession.single(adapter))

    def replace_project(self,session):
        self.worker.switch_project()
        self.busy=False
        self._after_save=None
        self.path=None
        self.needs_first_save=False
        self.saved_workspace=None
        self.cancel_button.hide()
        self.end_analysis_roi(restore=False)
        for dialog in tuple(self.analysis_dialogs):dialog.reject()
        for dialog in tuple(self.export_dialogs):dialog.reject()
        old=self.session
        self.session=session;session.on_change=self.project_changed
        self.worksheet.active_sheet=session.sheet;self.worksheet.refresh()
        self.worksheet.view.clearSelection();self.worksheet.view.setCurrentIndex(QModelIndex())
        self.pages.setCurrentIndex(1 if session.page=='table' else 0)
        self.refresh_graphs();self.switch_adapter(session.graph().adapter);self.refresh_analysis()
        self.pages.refresh(activate=True)
        def restore_workspace():
            if self.session is session:
                self.pages.restore(session.workspace)
                if self.path and Path(self.path).suffix.lower()=='.fplotproj':
                    self.saved_workspace=self.pages.snapshot()
                    self.update_title()
        QTimer.singleShot(0,restore_workspace)
        old.close()
        self.update_title();self.update_commands();self.refresh_welcome()

    def switch_adapter(self,adapter):
        if self.text_dialog is not None:self.text_dialog.reject()
        self.end_analysis_roi()
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        self.cancel_canvas_drag();self.clear_tool();self._epoch+=1
        for cid in self.cids:self.canvas.mpl_disconnect(cid)
        FigureCanvasAgg(self.adapter.figure)
        self.adapter=adapter;self.document=adapter.document
        self._ids=[key for key in adapter.selection if key in self.document.objects]
        self._sync=True
        self.tree_model.removeRows(0,self.tree_model.rowCount());self._items={}
        self.canvas.figure=adapter.figure;adapter.figure.set_canvas(self.canvas);self.canvas.invalidate_frame()
        self.cids=[self.canvas.mpl_connect(name,callback) for name,callback in [('button_press_event',self.press),('motion_notify_event',self.motion),('button_release_event',self.release),('scroll_event',self.scroll)]]
        self.refresh_tree();self.refresh_layers();self.show_properties()
        self.layout_paper()
        self.schedule_draw()

    def export_model(self):
        self.cancel_canvas_drag()
        from fglab_core.plot_export import PlotModel
        ids=self.adapter.detach_selection()
        band=self.roi_band
        if band is not None:band.set_visible(False)
        try:
            model=PlotModel(self.adapter.figure);page=next(o for o in self.document.objects.values() if o.kind=='page').properties
            model.original.set_dpi(page['dpi']);model.original.set_size_inches(page['width'],page['height'],forward=False)
            model.dpi=page['dpi'];model.size=tuple(round(page[k]*page['dpi']) for k in ('width','height'))
        finally:
            self.adapter.highlight(ids)
            if band is not None:band.set_visible(True)
        return model

    def graph_template(self,mode):
        from fglab_core.plot_theme import graph_template,template_adapter
        from fglab_core.plot_recipes import read_json,write_json
        if mode=='save':
            path,_=QFileDialog.getSaveFileName(self,'Шаблон графика','График.fglabtemplate.json','JSON (*.json)')
            if path:
                write_json(path,graph_template(self.adapter))
        else:
            path,_=QFileDialog.getOpenFileName(self,'Новый график по шаблону','','JSON (*.json)')
            if path:
                adapter=template_adapter(read_json(path))
                try:
                    self.session.create_graph(adapter)
                except Exception:
                    adapter.close()
                    raise
                self.pages.setCurrentIndex(0)

    def graph_theme(self,mode):
        if self.busy:
            return
        from fglab_core.plot_recipes import read_json,write_json
        from fglab_core.plot_theme import apply_theme,graph_theme
        if mode=='save':
            path,_=QFileDialog.getSaveFileName(self,'Сохранить тему','Тема.fglabtheme.json','JSON (*.json)')
            if path:
                write_json(path,graph_theme(self.document))
        else:
            path,_=QFileDialog.getOpenFileName(self,'Применить тему','','JSON (*.json)')
            if path:
                count=apply_theme(self.document,read_json(path),axes=mode!='series',series=mode!='axes')
                self.status.setText(f'Тема графика · объектов сопоставлено: {count}')

    def publication_layout(self):
        if not self.busy:
            from .plot_layout_ui import LayoutDialog
            dialog = LayoutDialog(self)
            dialog.exec()
            dialog.deleteLater()

    def deliver(self,mode):
        if not self.busy:
            from .plot_delivery_ui import DeliveryDialog
            dialog = DeliveryDialog(self,mode)
            dialog.exec()
            dialog.deleteLater()

    def publication(self):
        from .plot_publication import PublicationDialog
        dialog = PublicationDialog(self,self.export_model(),self.session.graph().name)
        dialog.exec()

    def export_to(self,path,scale=1):
        if self.busy:return
        from fglab_core.export_render import atomic_image
        model = self.export_model()
        self.background(lambda cancel:atomic_image(path,lambda p:model.save(p,model.state,scale),cancel),'Экспорт…')

    def export(self):
        if self.busy:return
        path,format_filter=QFileDialog.getSaveFileName(self,'Экспорт изображения','Иллюстрация.png','PNG (*.png);;SVG (*.svg)')
        path=self.confirm_suffix(path,'.svg' if format_filter.startswith('SVG') else '.png')
        if path:self.safe(lambda:self.export_to(path,int(self.scale.currentText())))
    def escape(self):
        if self.analysis_roi is not None:self.end_analysis_roi()
        elif self.tool_mode:self.clear_tool()
        elif self.drag is not None:self.cancel_canvas_drag()
        elif self.busy:self.cancel()
        elif self.pages.currentIndex()==0:self.select([])

    def cancel(self):
        self.worker.cancel();self.busy=False;self._after_save=None
        if self._saving:self._saving=False;self.writeFinished.emit(False)
        self.cancel_button.hide();self.status.setText('Отменено.');self.update_commands()
    def idle(self):return self.worker.idle() and all(d.worker.idle() for d in (*self.analysis_dialogs,*self.export_dialogs))
    def closeEvent(self,event):
        if self.text_dialog is not None:self.text_dialog.reject()
        self.cancel_canvas_drag()
        self.clear_tool()
        if self.closed:event.accept();return
        if not self._discard_close and self.dirty:
            event.ignore()
            if self.busy:self.status.setText('Дождитесь завершения операции.')
            else:
                def finish():
                    self._discard_close=True
                    self.close()
                QTimer.singleShot(0,lambda:self.proceed_unsaved(finish))
            return
        self.closed=True;self.timer.stop();self.resize_timer.stop();self.worker.close()
        self.end_analysis_roi(restore=False)
        for dialog in tuple(self.analysis_dialogs):dialog.reject()
        for dialog in tuple(self.export_dialogs):dialog.reject()
        if self.analysis_manager is not None:self.analysis_manager.close()
        for cid in self.cids:self.canvas.mpl_disconnect(cid)
        self.session.close();event.accept()
        self.closedSignal.emit()
