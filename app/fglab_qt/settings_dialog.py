"""Native settings; the draft and immediate actions have separate lifetimes."""
from .file_dialogs import get_open_file_name
from copy import deepcopy
from datetime import datetime
import json
import os
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSize, QSignalBlocker
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from .color_picker import ColorPicker as QColorDialog
from PySide6.QtWidgets import (QApplication, QDialog, QWidget, QHBoxLayout, QFormLayout, QGridLayout,
    QPushButton, QLineEdit, QComboBox, QCheckBox, QSlider, QScrollArea, QStackedWidget,
    QListWidget, QListWidgetItem, QFileDialog,  QPlainTextEdit, QSizePolicy, QInputDialog)

from . import settings_studio as studio
from .qt_state import field, fields
from .record_table import RecordTable
from .workers import LatestWorker
from fglab_core import preferences
from fglab_core.gui_themes import THEMES, LABELS, palette, selection, THEME_CHOICES, DEFAULT_LIGHT, CUSTOM_PALETTES, custom_default, validate as validate_gui
from fglab_core.antialias import MODES
from fglab_core.colors import SYMBOLS, DEFAULT_COLORS

SECTIONS = (
    ('gui','Интерфейс','Тема, цвета и движение','settings_display'),
    ('projects','Проекты','Папка для новых проектов','settings_folder'),
    ('parallel','Ресурсы расчётов','Значения по умолчанию для новых задач','settings_chip'),
    ('engine','ORCA','Установка расчётного движка','settings_flask'),
    ('graphics','3D и экспорт','Рендерер, сглаживание и цвета научных сцен','settings_cube'),
    ('updates','Обновления','Пакеты расчётной среды','settings_refresh'),
    ('diagnostics','Диагностика','Проверка среды и журнал','settings_pulse'),
)

# This index does not require eagerly constructing the controls on each page.
INDEX = {
    'gui': [('theme','Тема оформления','графит graphite paper teal палитра'),
            ('gui_colors','Свои палитры','цветовые роли цвета hex своя палитра'),('gui_reduced_motion','Уменьшить движение','анимация accessibility')],
    'projects': [('projects_directory','Папка новых проектов','каталог открыть выбрать')],
    'parallel': [('cores','Ядра CPU','потоки PAL ресурсы'),('memory_per_core_mb','Память на ядро','MaxCore RAM память резерв ГиБ'),
                 ('server','Локальный сервер','статус очередь активные задачи лимит')],
    'engine': [('orca_path','Путь к ORCA','orca.exe установка движок'),('orca_check','Проверить ORCA','версия диагностика')],
    'graphics': [('renderer_mode','Режим 3D-рендерера','OpenGL GPU CPU бэкенд'),
                 ('aa_mode','Сглаживание','MSAA SSAA AA'),('aa_adaptive','Адаптивное сглаживание','кадры'),
                 ('aa_frame_ms','Порог кадра','мс задержка fps'),('atom_detail','Детализация атомов','сфера треугольники'),
                 ('png_scale','Множитель PNG','быстрый экспорт разрешение'),
                 ('positive_iso','Фазы изоповерхностей','орбитали цвет'),
                 ('positive_charge','Цвета зарядов','палитра атомный заряд'),
                 ('atom_colors','Цвета атомов','элементы символ стандартные цвета CPK')],
    'updates': [('update_check_on_startup','Проверять при запуске','обновления Conda пакеты'),
                ('update_check_hours','Интервал проверки','часы расписание'),('updates_now','Проверить сейчас','последняя попытка')],
    'diagnostics': [('doctor','Проверить среду','doctor окружение диагностика'),('report','Отчёт диагностики','журнал копировать TXT')],
}


class SettingsDialog(QDialog):
    sections=SECTIONS

    def __init__(self,services):
        super().__init__(services.window())
        self.app=services
        self.original=deepcopy(preferences.validate(services.preferences))
        self.values=deepcopy(self.original)
        self.closed=self.saved=False
        self.gui_errors={};self.scientific_errors={}
        self._theme_dirty=False
        theme,self.gui_light=selection(self.original)
        self.gui_theme=field(theme,self)
        self.gui_palettes=deepcopy(self.original.get('gui_palettes',{}));self.gui_palette_name=self.original.get('gui_palette_name','')
        for name in CUSTOM_PALETTES:self.gui_palettes.setdefault(name,custom_default())
        self.theme_preview_timer=QTimer(self);self.theme_preview_timer.setSingleShot(True);self.theme_preview_timer.timeout.connect(self.flush_theme_preview)
        self.gui_colors=dict(self.original['gui_colors'])
        self.colors=dict(self.original['atom_colors'])
        self.isosurface_colors=dict(self.original['isosurface_colors'])
        self.charge_colors=dict(self.original['charge_colors'])
        names=('projects_directory','cores','memory_per_core_mb','aa_frame_ms','atom_detail','png_scale','update_check_hours')
        self.fields=fields({k:str(self.original[k]) for k in names},self)
        self.switches=fields({k:self.original[k] for k in ('gui_reduced_motion','update_check_on_startup','aa_adaptive')},self)
        self.renderer_mode=field(self.original['renderer_mode'],self)
        self.aa_mode=field(self.original['aa_mode'],self)
        self.orca_installation=self.read_orca()
        self.initial_orca_path=self.orca_installation.get('executable','')
        self.orca_path=field(self.initial_orca_path,self)
        self._orca_busy=False;self._save_after_check=False;self._remembered=False
        self.orca_path.changed.connect(self.orca_path_changed)
        self.orca_worker=LatestWorker(self)
        self.orca_worker.ready.connect(self.orca_checked);self.orca_worker.failed.connect(self.orca_failed)
        self.server_worker=LatestWorker(self)
        self.server_worker.ready.connect(self.server_ready);self.server_worker.failed.connect(self.server_failed)
        self._gui_rebuild=QTimer(self);self._gui_rebuild.setSingleShot(True)
        self._gui_rebuild.timeout.connect(self.rebuild_gui_colors)

        self.setObjectName('settingsStudio');self.setWindowTitle('Настройки · FGLab')
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(1110,714);self.setMinimumSize(710,460)
        root=QHBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(0)
        rail=QWidget();rail.setObjectName('settingsRail');rail.setFixedWidth(222);root.addWidget(rail)
        nav=studio.column(rail,(12,15,11,11),6)
        self.search=QLineEdit();self.search.setObjectName('settingsSearch')
        self.search.setPlaceholderText('Найти настройку…');self.search.setToolTip('Найти настройку (Ctrl+K)');self.search.setAccessibleName('Поиск настроек (Ctrl+K)')
        self.search.setClearButtonEnabled(True);nav.addWidget(self.search)
        shortcut=QShortcut(QKeySequence('Ctrl+K'),self);shortcut.activated.connect(self.search.setFocus)
        self.matches=QListWidget();self.matches.setObjectName('settingsMatches');self.matches.setWordWrap(True)
        self.matches.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.matches.itemActivated.connect(self.open_match);self.matches.itemClicked.connect(self.open_match)
        self.no_matches=studio.text('Ничего не найдено','muted');self.no_matches.hide()
        self.search.textChanged.connect(self.find);self.search.returnPressed.connect(self.open_first)
        down=QShortcut(QKeySequence(Qt.Key.Key_Down),self.search);down.setContext(Qt.ShortcutContext.WidgetShortcut);down.activated.connect(self.focus_matches)
        nav.addSpacing(8)
        self.groups=QListWidget();self.groups.setObjectName('settingsNavigation')
        self.groups.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.groups.setSpacing(3);self.groups.setIconSize(QSize(17,17));self.keys=[row[0] for row in self.sections]
        for key,title,desc,icon in self.sections:
            item=QListWidgetItem(title);item.setData(Qt.ItemDataRole.UserRole,key);item.setToolTip(title)
            item.setSizeHint(QSize(0,39));self.groups.addItem(item)
        nav.addWidget(self.groups,1)

        right=QWidget();right.setObjectName('settingsRight');root.addWidget(right,1)
        body=studio.column(right,spacing=0)
        self.content=QStackedWidget();body.addWidget(self.content,1)
        self.pages={};self.built=set();self.targets={};self.revealers={}
        for key,title,desc,icon in self.sections:
            scroll=QScrollArea();scroll.setObjectName('settingsScroll');scroll.setWidgetResizable(True)
            scroll.viewport().setObjectName('settingsScrollViewport')
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            host=QWidget();host.setObjectName('settingsPage')
            layout=studio.column(host,(24,20,24,18),11);layout.setAlignment(Qt.AlignmentFlag.AlignTop)
            layout.addWidget(studio.text(title,'title'));layout.addWidget(studio.text(desc,'muted'))
            scroll.setWidget(host);self.content.addWidget(scroll);self.pages[key]=layout

        self.search_page=QWidget();self.search_page.setObjectName('settingsPage')
        search_layout=studio.column(self.search_page,(24,20,24,18),11)
        search_layout.addWidget(studio.text('Поиск настроек','title'))
        search_layout.addWidget(self.no_matches);search_layout.addWidget(self.matches,1)
        self.content.addWidget(self.search_page)

        self.footer=QWidget();self.footer.setObjectName('settingsFooter');self.footer.setMinimumHeight(58)
        foot=QHBoxLayout(self.footer);foot.setContentsMargins(24,9,24,9);foot.setSpacing(8)
        self.message=studio.text('','error');self.message.setMinimumWidth(0)
        self.message.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        foot.addWidget(self.message,1)
        foot.addWidget(self.button('Отмена',self.reject))
        self.save_button=self.button('Сохранить и закрыть',self.save)
        self.save_button.setObjectName('settingsSave');foot.addWidget(self.save_button)
        body.addWidget(self.footer)
        self.groups.currentRowChanged.connect(self.select_page);self.setFocusProxy(self.groups)
        self.groups.itemClicked.connect(lambda item:self.search.clear())
        self.apply_theme(self.original)
        self.groups.setCurrentRow(self.keys.index('parallel'))
        if hasattr(self.app,'doctorChanged'):self.app.doctorChanged.connect(self.refresh_diagnostics)
        self.groups.setFocus()
        main=self.app.main
        self.maintenance=getattr(main,'maintenance',None)
        if self.maintenance:self.maintenance.checkChanged.connect(self.refresh_updates)
        self.viewport=self.find_viewport()
        if self.viewport:
            self.viewport.framePrepared.connect(self.refresh_renderer)
            self.viewport.backendChanged.connect(self.refresh_renderer)
            self.viewport.memoryStatusChanged.connect(self.refresh_renderer)
            gl=getattr(self.viewport,'gl',None)
            if gl:gl.contextInitialized.connect(self.refresh_renderer)

    def select(self,key):
        self.groups.setCurrentRow(self.keys.index(key))

    def select_page(self,index):
        if not 0<=index<len(self.keys) or self.closed:return
        key=self.keys[index]
        if self.search.text():self.search.clear()
        self.content.setCurrentIndex(index)
        if key not in self.built:
            getattr(self,'build_'+key)(self.pages[key]);self.built.add(key)
        if key=='graphics' and hasattr(self,'viewport'):self.refresh_renderer()
        if key=='updates':self.refresh_updates()
        if key=='diagnostics':self.refresh_diagnostics()
        if key=='engine':
            self.orca_installation=self.read_orca();self.display_orca()

    def apply_theme(self,prefs):
        c,p=studio.apply(self,prefs)
        from .icons import icon
        from PySide6.QtGui import QIcon
        for i,(_,_,_,symbol) in enumerate(self.sections):
            dpr=self.devicePixelRatioF();mark=QIcon(icon(symbol,c['railMuted'],17,dpr))
            mark.addPixmap(icon(symbol,c['navMark'],17,dpr).pixmap(QSize(17,17),dpr),QIcon.Mode.Selected)
            self.groups.item(i).setIcon(mark)
        if hasattr(self,'sample'):self.sample.recolor(p,prefs.get('gui_colors'))
        self.style_combos()
        from .window_chrome import apply
        apply(self,p)

    def style_combos(self):
        from .combo_style import bind
        c=self._settings_colors
        roles=dict(paper=c['field'],border=c['border'],ink=c['ink'],dim=c['dim'],accent=c['focus'],
                   hover=c['selected'],selected=c['selected'],panel=c['card'])
        for box in self.findChildren(QComboBox):bind(box,QApplication.instance(),{},result_colors=roles)

    def find(self,query):
        tokens=query.casefold().replace('ё','е').split()
        self.matches.clear()
        for key,title,_,_ in self.sections:
            for target,name,words in INDEX[key]:
                hay=' '.join((title,name,words)).casefold().replace('ё','е')
                if tokens and all(word in hay for word in tokens):
                    item=QListWidgetItem(name+'  ·  '+title);item.setToolTip(title+' · '+name);item.setSizeHint(QSize(0,36))
                    item.setData(Qt.ItemDataRole.UserRole,(key,target));self.matches.addItem(item)
        self.matches.setVisible(bool(self.matches.count()))
        self.no_matches.setVisible(bool(tokens) and not self.matches.count())
        if tokens:self.content.setCurrentWidget(self.search_page)
        elif self.groups.currentRow()>=0:self.content.setCurrentIndex(self.groups.currentRow())

    def focus_matches(self):
        if self.matches.count():
            self.matches.setCurrentRow(max(0,self.matches.currentRow()))
            self.matches.setFocus(Qt.FocusReason.ShortcutFocusReason)

    def open_first(self):
        if self.matches.count():self.open_match(self.matches.currentItem() or self.matches.item(0))

    def open_match(self,item):
        key,target=item.data(Qt.ItemDataRole.UserRole);self.search.clear();self.focus_target(key,target)

    def focus_target(self,key,target):
        self.select(key)
        if target in self.revealers:self.revealers[target]()
        widget=self.targets.get(target)
        if not widget:return
        scroll=self.content.currentWidget()
        def focus():
            if self.closed or scroll is not self.content.currentWidget():return
            scroll.ensureWidgetVisible(widget,0,18);widget.setFocus(Qt.FocusReason.ShortcutFocusReason)
            if isinstance(widget,QLineEdit):widget.selectAll()
            QTimer.singleShot(0,self,lambda:scroll.ensureWidgetVisible(widget,0,18)
                              if not self.closed and scroll is self.content.currentWidget() and widget.hasFocus() else None)
        QTimer.singleShot(0,self,focus)

    def edit(self,value,key=None):
        entry=studio.control(QLineEdit(str(value.get())))
        entry.textChanged.connect(value.set);value.changed.connect(entry.setText)
        if key:self.targets[key]=entry
        return entry

    def check(self,title,key):
        button=studio.control(QCheckBox(title));variable=self.switches[key]
        button.setChecked(variable.get());button.toggled.connect(variable.set);self.targets[key]=button
        return button

    @staticmethod
    def button(title,action):
        button=studio.control(QPushButton(title));button.setAutoDefault(False)
        button.clicked.connect(action)
        return button

    @staticmethod
    def form(box):
        layout=QFormLayout();layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);layout.setVerticalSpacing(7)
        box.addLayout(layout);return layout

    def field_row(self,form,title,widget):
        label=studio.text(title,wrap=False);label.setBuddy(widget);form.addRow(label,widget)

    @staticmethod
    def actions(box,*buttons):
        row=QHBoxLayout();row.setSpacing(7)
        for button in buttons:row.addWidget(button)
        row.addStretch(1);box.addLayout(row)

    def build_projects(self,page):
        box=studio.section(page,'Папка новых проектов')
        box.addWidget(self.edit(self.fields['projects_directory'],'projects_directory'))
        self.project_message=studio.text('','error');self.project_message.hide();box.addWidget(self.project_message)
        self.actions(box,self.button('Выбрать папку…',self.choose_directory),self.button('Открыть папку',self.open_directory))
        self.fields['projects_directory'].changed.connect(lambda value:self.project_message.hide())

    def choose_directory(self):
        folder=QFileDialog.getExistingDirectory(self,'Папка новых проектов',self.fields['projects_directory'].get())
        if folder:self.fields['projects_directory'].set(folder)

    def open_directory(self):
        raw=self.fields['projects_directory'].get().strip()
        try:
            path=Path(raw).expanduser()
            if not raw or not path.is_dir():raise ValueError('Указанная папка не существует.')
            if self.app.open_path(path.resolve()) is False:raise OSError('Не удалось открыть папку.')
            self.project_message.hide()
        except (OSError,ValueError,RuntimeError) as error:
            self.project_message.setText(str(error));self.project_message.show()

    def build_parallel(self,page):
        left,right=self.sections_row(page,'Новая задача','Локальный сервер')
        grid=QGridLayout();grid.setColumnStretch(0,1);grid.setColumnStretch(2,1)
        left.addLayout(grid)
        for row,title,key in [(0,'Ядра CPU / PAL','cores'),(1,'Память на ядро, МБ (%MaxCore)','memory_per_core_mb')]:
            label=studio.text(title);editor=self.edit(self.fields[key],key)
            editor.setMaximumWidth(120);label.setBuddy(editor);grid.addWidget(label,row,0);grid.addWidget(editor,row,1,1,2)
        reserve=QWidget();reserve.setProperty('settingBadge',True);layout=QHBoxLayout(reserve);layout.setContentsMargins(9,6,9,6)
        layout.addWidget(studio.text('Резерв задачи'),1)
        self.reserve=studio.text('','strong');layout.addWidget(self.reserve);left.addWidget(reserve)
        left.addWidget(studio.text(f'Доступно ядер: {max(1,os.cpu_count() or 1)}. Сервер может выделить меньше ядер.','muted'))
        for key in ('cores','memory_per_core_mb'):self.fields[key].changed.connect(self.update_reserve)
        self.update_reserve()
        self.server_message=studio.text('Состояние ещё не получено','muted');right.addWidget(self.server_message)
        metrics=QGridLayout();right.addLayout(metrics);self.server_values={}
        for i,(title,k) in enumerate([('Лимит ядер','cores'),('Лимит памяти','memory_gb'),
                ('Свободные ресурсы','free'),('Задачи в работе','running')]):
            r,c=divmod(i,2);metrics.addWidget(studio.text(title,'muted'),2*r,c)
            value=studio.text('—','strong');metrics.addWidget(value,2*r+1,c);self.server_values[k]=value
        actions=studio.section(page,'Параметры сервера','Лимиты очереди задаются в окне сервера.')
        self.server_refresh=self.button('Обновить статус',self.refresh_server);self.targets['server']=self.server_refresh
        self.actions(actions,self.server_refresh,self.button('Открыть FGLab-Server',self.app.show_server))
        self.refresh_server()

    def idle(self):
        return self.orca_worker.idle() and self.server_worker.idle()

    def sections_row(self,page,left,right):
        host=QWidget();split=studio.SettingsColumns();page.addWidget(split)
        left_section=studio.section(studio.column(host),left)
        split.row.addWidget(host,13)
        host=QWidget();right_section=studio.section(studio.column(host),right)
        split.row.addWidget(host,10)
        split.row.setAlignment(Qt.AlignmentFlag.AlignTop)
        for host in (split.row.itemAt(0).widget(),split.row.itemAt(1).widget()):host.layout().setContentsMargins(0,0,0,0)
        for box in (left_section,right_section):box.setAlignment(Qt.AlignmentFlag.AlignTop)
        return left_section,right_section

    def update_reserve(self):
        from fglab_core.task_resources import requested
        values={key:self.fields[key].get() for key in ('cores','memory_per_core_mb')}
        try:
            result=requested(values)
            if result['cores']>max(1,os.cpu_count() or 1):raise ValueError()
            value=f"{result['memory_gb']:.2f}".replace('.',',')+' ГиБ'
        except (ValueError,TypeError,OverflowError):value='—'
        self.reserve.setText(value)

    def refresh_server(self):
        if self.closed or not self.server_refresh.isEnabled():return
        self.server_refresh.setEnabled(False);self.server_message.setText('Получение состояния…')
        def read(cancel):
            from fglab_core.server_queue import request
            if os.environ.get('FGLAB_INTERFACE_DEMO')=='1':return None
            return request('resources',timeout=1.5)
        self.server_worker.submit(read)

    def server_ready(self,record):
        if self.closed:return
        self.server_refresh.setEnabled(True)
        self.server_message.setText('Сервер доступен' if record else 'Сервер недоступен')
        for key,label in self.server_values.items():
            value=(record or {}).get(key)
            if key=='free' and record:
                value=f"{record['free_cores']} ядер · {record['free_memory_gb']:.2f} ГиБ".replace('.',',')
            label.setText('—' if value is None else f'{value:.2f} ГиБ'.replace('.',',') if key.endswith('_gb') else str(value))

    def server_failed(self,error):self.server_ready(None)

    def build_gui(self,page):
        box=studio.section(page,'Тема оформления')
        self.gui_choice=studio.control(QComboBox())
        for key in THEME_CHOICES:self.gui_choice.addItem(THEMES[key]['name'],key)
        for name in CUSTOM_PALETTES:self.gui_choice.addItem(name,('custom',name))
        self.gui_choice.setFixedWidth(188)
        self.gui_choice.activated.connect(self.theme_selected);self.targets['theme']=self.gui_choice
        controls=QWidget();line=QHBoxLayout(controls);line.setContentsMargins(0,0,0,0)
        line.addWidget(self.gui_choice)
        self.light_panels=studio.control(QCheckBox('Светлые панели'));self.targets['gui_light_panels']=self.light_panels;self.light_panels.setToolTip('Переключить оформление рабочих панелей выбранной темы.')
        self.light_panels.toggled.connect(self.toggle_light_panels);line.addWidget(self.light_panels);line.addStretch()
        self.field_row(self.form(box),'Тема',controls)
        self.sample=studio.ThemeSample(self.choose_role_color);box.addWidget(self.sample)
        self.palette_toggle=self.button('▸  Свои палитры',lambda:self.show_palette(self.palette_body.isHidden()))
        self.palette_toggle.setCheckable(True);page.addWidget(self.palette_toggle,0,Qt.AlignmentFlag.AlignLeft)
        self.palette_body=QWidget();holder=studio.column(self.palette_body)
        self.palette_choice=studio.control(QComboBox());self.palette_choice.setMaximumWidth(258)
        self.palette_choice.setPlaceholderText('Своя палитра')
        self.palette_choice.setAccessibleName('Своя палитра')
        self.palette_choice.activated.connect(self.load_named_palette)
        row=QHBoxLayout();row.addWidget(self.palette_choice)
        row.addWidget(self.button('Сохранить палитру',self.save_named_palette));row.addStretch()
        holder.addLayout(row)
        holder.addWidget(self.button('Вернуть по умолчанию',self.reset_palette),0,Qt.AlignmentFlag.AlignLeft)
        self.gui_body=QWidget();self.gui_body.setMaximumWidth(560);holder.addWidget(self.gui_body)
        self.gui_message=studio.text('','error');holder.addWidget(self.gui_message)
        page.addWidget(self.palette_body);self.palette_body.hide()
        self.revealers['gui_colors']=lambda:self.show_palette(True)
        self.sync_palette_controls()
        box=studio.section(page,'Анимации')
        box.addWidget(self.check('Уменьшить движение','gui_reduced_motion'))
        self.apply_theme(self.draft_theme())

    def theme_fields(self):
        return {'gui_theme':self.gui_theme.get(),'gui_light_panels':self.gui_light,'gui_colors':dict(self.gui_colors)}

    def draft_theme(self):
        return {**self.original,**self.theme_fields(),'gui_palettes':deepcopy(self.gui_palettes),'gui_palette_name':self.gui_palette_name}

    def show_palette(self,on):
        if on and not hasattr(self,'gui_color_fields'):self.rebuild_gui_colors()
        self.palette_toggle.setChecked(on);self.palette_toggle.setText(('▾' if on else '▸')+'  Свои палитры')
        self.palette_body.setVisible(on)

    def sync_palette_controls(self):
        index=THEME_CHOICES.index(self.gui_theme.get()) if self.gui_theme.get() in THEME_CHOICES else 0
        if self.gui_palette_name in CUSTOM_PALETTES:index=len(THEME_CHOICES)+CUSTOM_PALETTES.index(self.gui_palette_name)
        self.gui_choice.setCurrentIndex(index)
        with QSignalBlocker(self.light_panels):
            self.light_panels.setChecked(self.gui_light);self.light_panels.setEnabled(self.gui_theme.get()!='studio')
        with QSignalBlocker(self.palette_choice):
            self.palette_choice.clear()
            for name in sorted(self.gui_palettes,key=str.casefold):self.palette_choice.addItem(name,name)
            self.palette_choice.setCurrentIndex(self.palette_choice.findData(self.gui_palette_name))

    def update_palette(self):
        self.sync_palette_controls()
        if hasattr(self,'gui_color_fields'):self.update_swatches()
        self.preview_gui()

    def theme_selected(self,index):
        if index<0 or self.closed:return
        if index>=len(THEME_CHOICES):
            self.activate_palette(CUSTOM_PALETTES[index-len(THEME_CHOICES)]);return
        theme=self.gui_choice.itemData(index);self.gui_theme.set(theme)
        self.gui_light=DEFAULT_LIGHT.get(theme,False)
        self.gui_colors={};self.gui_palette_name='';self.update_palette()

    def toggle_light_panels(self,on):
        if self.gui_theme.get()=='studio':return
        self.gui_light=bool(on);self.update_palette()

    def reset_palette(self):
        self.gui_colors={}
        if self.gui_palette_name in CUSTOM_PALETTES:self.gui_theme.set('graphite');self.gui_light=True
        else:self.gui_palette_name=''
        self.update_palette()

    def load_named_palette(self,index):
        name=self.palette_choice.itemData(index)
        if not name:self.reset_palette();return
        self.activate_palette(name)

    def activate_palette(self,name):
        selected=self.gui_palettes[name]
        theme,self.gui_light=selection(selected);self.gui_theme.set(theme);self.gui_colors=dict(selected['gui_colors'])
        self.gui_palette_name=name;self.update_palette()

    def save_named_palette(self):
        if self.gui_palette_name in CUSTOM_PALETTES:
            self.gui_palettes[self.gui_palette_name]=self.theme_fields()
            self.gui_message.setText(self.gui_palette_name+' сохранена.');return
        name,ok=QInputDialog.getText(self,'Сохранить палитру','Название палитры:',text=self.gui_palette_name)
        if not ok:return
        name=name.strip()
        if not name or len(name)>64:
            self.gui_message.setText('Укажите название длиной от 1 до 64 символов.');self.show_palette(True);return
        if name in self.gui_palettes and name!=self.gui_palette_name:
            self.gui_message.setText('Это название уже используется.');self.show_palette(True);return
        if sum(k not in CUSTOM_PALETTES for k in self.gui_palettes)>=64 and name not in self.gui_palettes:
            self.gui_message.setText('Достигнут предел: 64 палитры.');self.show_palette(True);return
        self.gui_palettes[name]=self.theme_fields();self.gui_palette_name=name;self.gui_message.clear();self.sync_palette_controls()

    def preview_gui(self):
        if not self.closed:self.theme_preview_timer.start(45)

    def flush_theme_preview(self):
        if self.closed:return
        candidate=self.draft_theme();self._theme_dirty=True
        main=self.app.main
        widgets=[w for w in (main,self) if w is not None and w.updatesEnabled()]
        for w in widgets:w.setUpdatesEnabled(False)
        try:
            if main:main.apply_theme(candidate)
            else:
                from .theme import apply
                apply(QApplication.instance(),candidate)
            self.apply_theme(candidate)
        finally:
            for w in reversed(widgets):w.setUpdatesEnabled(True)

    def rebuild_gui_colors(self):
        if self.closed or hasattr(self,'gui_color_fields'):return
        grid=QGridLayout(self.gui_body);grid.setContentsMargins(0,0,0,0);grid.setHorizontalSpacing(12);grid.setVerticalSpacing(5)
        self.gui_color_fields={}
        for i,(role,title) in enumerate(LABELS.items()):
            button=self.button('',lambda _checked=False,r=role:self.choose_role_color(r));button.setFixedSize(53,28);button.setAccessibleName(title)
            row,col=divmod(i,2);grid.addWidget(studio.text(title),row,col*2);grid.addWidget(button,row,col*2+1)
            self.gui_color_fields[role]=button
        grid.setColumnStretch(0,1);grid.setColumnStretch(2,1)
        self.targets['gui_colors']=self.gui_color_fields['shell'];self.update_swatches()

    def update_swatches(self):
        p=palette(self.draft_theme())
        for role,button in self.gui_color_fields.items():
            self.color_button(button,p[role],label=False);button.setAccessibleName(LABELS[role]);button.setToolTip(LABELS[role]+' · '+p[role])

    def choose_role_color(self,role):
        color=QColorDialog.getColor(QColor(palette(self.draft_theme())[role]),self,LABELS[role])
        if color.isValid():
            self.gui_colors[role]=color.name();self.update_palette()

    @staticmethod
    def color_button(button,color,*,label=True):
        c=QColor(color);ink='#142b35' if .2126*c.red()+.7152*c.green()+.0722*c.blue()>145 else '#ffffff'
        button.setText(color if label else '');button.setAccessibleName(color);button.setToolTip(color);button.setStyleSheet(f'QPushButton {{background:{color};color:{ink};border:1px solid {ink};}}')

    def build_graphics(self,page):
        box,colors_box=self.sections_row(page,'Рендерер и качество','Цвета 3D')
        left=box.parentWidget().parentWidget().layout()
        right=colors_box.parentWidget().parentWidget().layout()
        form=self.form(box)
        self.renderer_label=studio.text('','summary');box.insertWidget(1,self.renderer_label)
        mode=studio.control(QComboBox())
        for value,title in [('cpu','CPU · безопасный'),('gpu','GPU · OpenGL')]:mode.addItem(title,value)
        mode.setCurrentIndex(mode.findData(self.renderer_mode.get()))
        mode.currentIndexChanged.connect(lambda index:self.renderer_mode.set(mode.itemData(index)))
        self.targets['renderer_mode']=mode;self.field_row(form,'Режим запуска (после перезапуска)',mode)
        aa=studio.control(QComboBox())
        for title,value in MODES.items():aa.addItem(title,value)
        aa.setCurrentIndex(aa.findData(self.aa_mode.get()))
        aa.currentIndexChanged.connect(lambda index:self.aa_mode.set(aa.itemData(index)))
        self.targets['aa_mode']=aa
        self.field_row(form,'Сглаживание 3D',aa)
        form.addRow(self.check('Автоматически снижать при медленных кадрах','aa_adaptive'))
        self.field_row(form,'Порог кадра, мс',self.edit(self.fields['aa_frame_ms'],'aa_frame_ms'))
        self.detail_caption=studio.text();form.addRow(self.detail_caption)
        slider=QSlider(Qt.Orientation.Horizontal);slider.setAccessibleName('Детализация атомов');self.targets['atom_detail']=slider
        slider.setRange(8,48);slider.setValue(int(self.fields['atom_detail'].get()));form.addRow(slider)
        def detail(value):
            self.fields['atom_detail'].set(str(value))
            self.detail_caption.setText(f'Детализация: {value} · {4*value*(value-1):,} треугольников на атом'.replace(',',' '))
        slider.valueChanged.connect(detail);detail(slider.value())
        box=studio.section(left,'Быстрый экспорт PNG','Для кнопки PNG на 3D-холсте.')
        self.field_row(self.form(box),'Множитель разрешения',self.edit(self.fields['png_scale'],'png_scale'))
        form=self.form(colors_box)
        for values,kind,suffix in [(self.isosurface_colors,'Изоповерхность','iso'),(self.charge_colors,'Заряд','charge')]:
            for key,sign in [('positive','+'),('negative','−')]:
                name=key+'_'+suffix
                row=QWidget();line=QHBoxLayout(row);line.setContentsMargins(0,0,0,0)
                button=self.button('',lambda:None);button.setFixedWidth(32)
                edit=studio.control(QLineEdit(values[key]));edit.setMaxLength(7)
                edit.setAccessibleName(kind+' '+sign);line.addWidget(button);line.addWidget(edit,1)
                self.color_button(button,values[key],label=False)
                def choose(v=values,k=key,e=edit):
                    color=QColorDialog.getColor(QColor(v[k]),self,'Цвет')
                    if color.isValid():e.setText(color.name())
                button.clicked.connect(lambda checked=False,fn=choose:fn())
                edit.textChanged.connect(lambda color,v=values,k=key,n=name,b=button:self.edit_scientific_color(v,k,n,b,color))
                self.targets[name]=edit;self.field_row(form,kind+' '+sign,row)
        atom_section=studio.section(right,'Цвета атомов')
        self.atoms_body=QWidget();box=studio.column(self.atoms_body);atom_section.addWidget(self.atoms_body);self.atoms_body.hide()
        self.atoms_toggle=self.button('▸  Таблица элементов',lambda:self.show_atoms(self.atoms_body.isHidden()))
        self.atoms_toggle.setCheckable(True);atom_section.insertWidget(1,self.atoms_toggle)
        self.revealers['atom_colors']=lambda:self.show_atoms(True)
        self.atom_filter=studio.control(QLineEdit());self.atom_filter.setPlaceholderText('Фильтр по символу элемента')
        self.atom_filter.setAccessibleName('Цвета атомов: фильтр');self.targets['atom_colors']=self.atom_filter
        box.addWidget(self.atom_filter);self.atom_filter.textChanged.connect(self.filter_atoms)
        self.tree=studio.control(RecordTable(self,[('color','Цвет')],tree=True));self.tree.setHeaderLabels(['Элемент','Цвет'])
        self.tree.setFixedHeight(210);self.tree.setColumnWidth(0,140);box.addWidget(self.tree)
        self.tree.recordActivated.connect(lambda *a:self.pick_atom());self.atom_rows()
        self.actions(box,self.button('Изменить цвет…',self.pick_atom),self.button('Стандартные цвета',self.reset_atoms))
        self.style_combos()

    def show_atoms(self,show):
        self.atoms_body.setVisible(show);self.atoms_toggle.setChecked(show)
        self.atoms_toggle.setText(('▾' if show else '▸')+'  Таблица элементов')

    def find_viewport(self):
        main=self.app.main
        if not main:return None
        route=main.navigation.active or ''
        page=main.pages.get(route)
        candidates=[getattr(page,'viewport',None),getattr(page,'preview',None),
                    getattr(getattr(page,'panel',None),'preview',None)]
        for obj in candidates:
            for view in (obj,getattr(obj,'view',None)):
                if hasattr(view,'backend') and hasattr(view,'backendChanged'):return view
        from .molecular_viewport import MolecularViewport
        if page:
            return next((w for w in page.findChildren(MolecularViewport) if w.isVisible()),None)
        return None

    def renderer_text(self):
        v=self.viewport
        source=self.app.main.route_label.text() if v and self.app.main else ''
        text='Фактический бэкенд: не определён'
        if v and not v._released:
            if v.backend=='gpu' and v.gl and v.gl.isValid():
                text='OpenGL · GPU'
                if v.gl.memory_status:text+=' · '+v.gl.memory_status
            elif v.backend=='cpu' and (v.fallback_reason or v.frame_key is not None or (v.backend=='cpu' and v.preferences.get('renderer_mode')=='cpu')):text='CPU'
            if v.fallback_reason:text+=' · '+v.fallback_reason
        return (source+'  —  ' if source else '')+text

    def refresh_renderer(self,*args):
        if self.closed or not hasattr(self,'renderer_label'):return
        value=self.renderer_text()
        if self.renderer_label.text()!=value:self.renderer_label.setText(value)

    def edit_scientific_color(self,values,key,target,button,color):
        import re
        if re.fullmatch(r'#[0-9a-fA-F]{6}',color) is None:
            self.scientific_errors[target]='Введите цвет в формате #RRGGBB.';return
        previous=self.scientific_errors.pop(target,None)
        if previous and self.message.text()==previous:self.message.clear()
        values[key]=color;self.color_button(button,color,label=False)

    def atom_rows(self):
        self.tree.clear()
        for symbol in SYMBOLS:
            color=self.colors.get(symbol,'#b0bec5')
            self.tree.add_record(symbol,(color,),label=symbol)
            self.tree.update_record(symbol,color=color);self.atom_text_color(symbol,color)
        self.filter_atoms(self.atom_filter.text())

    def filter_atoms(self,query):
        for key,item in self.tree.records.items():
            hide=query.strip().casefold() not in key.casefold()
            if hide and item.isSelected():item.setSelected(False)
            item.setHidden(hide)

    def atom_text_color(self,key,color):
        from PySide6.QtGui import QBrush
        c=QColor(color);ink=QColor('#182330' if .2126*c.redF()+.7152*c.greenF()+.0722*c.blueF()>.52 else '#ffffff')
        for i in range(self.tree.columnCount()):self.tree.records[key].setForeground(i,QBrush(ink))

    def pick_atom(self):
        keys=self.tree.selected_keys()
        if not keys:return
        key=keys[0];color=QColorDialog.getColor(QColor(self.colors.get(key,'#b0bec5')),self,'Цвет атомов '+key)
        if color.isValid():
            self.colors[key]=color.name();self.tree.cell(key,'color',color.name())
            self.tree.update_record(key,color=color.name());self.atom_text_color(key,color.name())

    def reset_atoms(self):
        self.colors=dict(DEFAULT_COLORS);self.atom_rows()

    @staticmethod
    def read_orca():
        from fglab_core.orca_runtime import configuration
        try:
            record=json.loads(configuration().read_text(encoding='utf8'))
            return {key:record[key] for key in ('executable','version') if isinstance(record.get(key),str)}
        except (OSError,ValueError,TypeError,AttributeError):return {}

    def build_engine(self,page):
        box=studio.section(page,'Установка ORCA 6.x')
        path=self.edit(self.orca_path,'orca_path');path.setPlaceholderText('orca.exe или папка установки')
        self.field_row(self.form(box),'Исполняемый файл или каталог',path)
        self.orca_check=self.button('Проверить и запомнить',lambda:self.check_orca(False))
        self.targets['orca_check']=self.orca_check
        self.actions(box,self.button('Выбрать файл…',self.choose_orca),self.orca_check)
        self.orca_status=studio.text('','muted');box.addWidget(self.orca_status)
        self.orca_log=studio.control(QPlainTextEdit());studio.code(self.orca_log);self.orca_log.setMaximumHeight(145)
        box.addWidget(self.orca_log);self.orca_log.hide()
        box=studio.section(page,'Сохранённая установка')
        self.orca_summary=studio.text('','summary');self.orca_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.orca_summary)
        self.copy_orca=self.button('Копировать путь',self.copy_orca_path)
        self.actions(box,self.copy_orca,self.button('Диагностика среды',lambda:self.select('diagnostics')))
        self.display_orca()

    def display_orca(self):
        if not hasattr(self,'orca_summary'):return
        data=self.orca_installation
        self.orca_summary.setText('\n'.join(filter(None,(('ORCA '+data['version']) if data.get('version') else '',data.get('executable'))))
                                  if data.get('executable') else 'Установка ещё не сохранена')
        self.copy_orca.setEnabled(bool(data.get('executable')))

    def copy_orca_path(self):
        if self.orca_installation.get('executable'):QApplication.clipboard().setText(self.orca_installation['executable'])

    def choose_orca(self):
        filename=get_open_file_name(self,'Исполняемый файл ORCA',self.orca_path.get(),'ORCA (orca.exe orca);;Все файлы (*)')[0]
        if filename:self.orca_path.set(filename)

    def orca_path_changed(self,*unused):
        if self._orca_busy:
            self.orca_worker.cancel();self.set_orca_busy(False)
            self.orca_status.setText('Путь изменён. Запустите проверку нового пути.');self.orca_log.hide()

    def set_orca_busy(self,on):
        self._orca_busy=on;self.save_button.setEnabled(not on)
        if hasattr(self,'orca_check'):self.orca_check.setEnabled(not on)

    def check_orca(self,save_and_close=False):
        if self.closed or self._orca_busy:return
        self.select('engine')
        self.set_orca_busy(True);self._save_after_check=save_and_close
        selected=self.orca_path.get();self.orca_status.setText('Проверка версии ORCA…');self.orca_log.hide()
        self.message.clear()
        def identify(cancel):
            from fglab_core.orca_runtime import discover
            before={}
            installation=discover(selected.strip() or None,persist=False,cancel_event=cancel,stamps=before)
            return selected,installation,before[installation.executable]
        self.orca_worker.submit(identify)

    def orca_checked(self,packet):
        selected,installation,stamp=packet
        if self.closed or selected!=self.orca_path.get():return
        self.set_orca_busy(False)
        try:
            from fglab_core.orca_runtime import remember
            remember(installation,stamp)
        except (OSError,ValueError,RuntimeError) as error:
            self.orca_failed(error);return
        self._remembered=True
        self.orca_installation={'executable':installation.executable,'version':installation.version}
        self.orca_path.set(installation.executable);self.initial_orca_path=installation.executable
        self.display_orca();self.orca_status.setText('Версия подтверждена, путь сохранён.')
        if self._save_after_check:self.save_preferences()

    def orca_failed(self,error):
        if self.closed:return
        self.set_orca_busy(False)
        self.orca_status.setText('Проверка ORCA не прошла. Сохранённый путь не изменён.')
        self.orca_log.setPlainText(str(error));self.orca_log.show()
        self.focus_target('engine','orca_path')

    def build_updates(self,page):
        box=studio.section(page,'Расписание')
        auto=self.check('Проверять пакеты при запуске','update_check_on_startup')
        box.addWidget(auto)
        interval=self.edit(self.fields['update_check_hours'],'update_check_hours')
        self.field_row(self.form(box),'Интервал, ч (24–8760)',interval)
        auto.toggled.connect(interval.setEnabled);interval.setEnabled(auto.isChecked())
        box=studio.section(page,'Последняя попытка')
        self.update_time=studio.text('','muted');box.addWidget(self.update_time)
        self.update_summary=studio.text('','summary');box.addWidget(self.update_summary)
        self.update_button=self.button('Проверить сейчас',self.check_packages)
        self.targets['updates_now']=self.update_button;self.actions(box,self.update_button)

    @staticmethod
    def describe_update(record):
        state=record.get('state')
        if state=='checking':return 'Предыдущая попытка не завершилась'
        return {None:'Пакеты ещё не проверяли','legacy':'Ранее проверено · итог не записан','current':'Обновлений нет',
                'updates':'Есть обновления','unavailable':'Проверка недоступна для этой среды','error':'Ошибка проверки',
                'storage_error':'Не удалось сохранить отметку проверки','busy':'Проверка выполняется другим процессом'}.get(state,'Итог неизвестен')

    def refresh_updates(self):
        if self.closed or not hasattr(self,'update_summary'):return
        from package_updates import status
        record=status();result=record
        maintenance=self.maintenance
        if maintenance and maintenance.check_state and maintenance.check_state.get('state') in ('storage_error','error','busy'):
            result=maintenance.check_state if not maintenance.check_state.get('record') else record
        when=record.get('attempt_at')
        self.update_time.setText('Попытка: '+self.format_time(when) if when is not None else 'Время проверки не записано')
        active=bool(maintenance and maintenance.checking)
        detail=result.get('detail','')
        summary=self.describe_update(result)+(' · '+detail if detail else '')
        if not maintenance and not record:summary='Проверка недоступна в этом сеансе'
        self.update_summary.setText('Проверка пакетов…' if active else summary)
        self.update_button.setEnabled(bool(maintenance and maintenance.idle() and maintenance.plan is None))

    @staticmethod
    def format_time(value):
        try:return datetime.fromtimestamp(value).strftime('%d.%m.%Y %H:%M:%S')
        except (OverflowError,OSError,ValueError,TypeError):return '—'

    def check_packages(self):
        if self.maintenance:self.maintenance.check_now();self.refresh_updates()

    def build_diagnostics(self,page):
        box=studio.section(page,'Проверка среды')
        self.doctor_summary=studio.text('','summary');box.addWidget(self.doctor_summary)
        self.doctor_button=self.button('Проверить ещё раз',self.recheck)
        self.targets['doctor']=self.doctor_button
        copy_button=self.button('Копировать отчёт',lambda:QApplication.clipboard().setText(self.report()))
        self.targets['report']=copy_button
        self.actions(box,self.doctor_button,copy_button,self.button('Сохранить TXT…',self.save_report))
        box=studio.section(page,'Журнал проверки')
        self.diagnostic_log=studio.control(QPlainTextEdit());studio.code(self.diagnostic_log)
        self.diagnostic_log.setMinimumHeight(188);box.addWidget(self.diagnostic_log)

    def recheck(self):
        if not self.closed:self.app.check_environment()

    def diagnostic_record(self):
        from startup import saved_status
        return saved_status()

    def refresh_diagnostics(self):
        if self.closed or not hasattr(self,'doctor_summary'):return
        record=self.diagnostic_record();pending=self.app.doctor_pending;notice=self.app.doctor_notice
        journal=str(record.get('message',''))
        if self.diagnostic_log.toPlainText()!=journal:self.diagnostic_log.setPlainText(journal)
        if pending is not None:text='Проверка среды выполняется…'
        elif notice:text='Проверка среды: '+notice
        elif record.get('time'):text=('Проверка пройдена' if record.get('ok') else 'Проверка завершилась с ошибкой')+' · '+record['time']
        else:text='Проверка ещё не проводилась'
        self.doctor_summary.setText(text);self.doctor_button.setEnabled(pending is None)

    def report(self):
        from . import __version__
        from .settings_report import sanitize
        from package_updates import status
        data=self.diagnostic_record();updates=status()
        lines=[f'FGLab {__version__}',self.doctor_summary.text(),self.renderer_text(),
               'ORCA: '+(self.orca_installation.get('version') or 'версия не подтверждена'),
               'Пакеты: '+self.describe_update(updates),'',str(data.get('message',''))]
        roots=[(Path.home(),'<домашняя папка>'),(self.app.store.root,'<проект>'),
               (self.original['projects_directory'],'<папка проектов>'),(self.fields['projects_directory'].get(),'<папка проектов>')]
        return sanitize('\n'.join(lines)+'\n',roots)

    def save_report(self):
        path=QFileDialog.getSaveFileName(self,'Сохранить отчёт','FGLab-diagnostics.txt','Текст (*.txt)')[0]
        if not path:return
        try:Path(path).write_text(self.report(),encoding='utf8')
        except OSError as error:self.message.setText(str(error))

    def preference_values(self):
        return {**self.values,**{key:value.get() for key,value in self.fields.items()},
                **{key:value.get() for key,value in self.switches.items()},
                **self.theme_fields(),'gui_palettes':{**deepcopy(self.gui_palettes),**({self.gui_palette_name:self.theme_fields()} if self.gui_palette_name in CUSTOM_PALETTES else {})},'gui_palette_name':self.gui_palette_name,
                'renderer_mode':self.renderer_mode.get(),'aa_mode':self.aa_mode.get(),
                'atom_colors':dict(self.colors),'isosurface_colors':dict(self.isosurface_colors),'charge_colors':dict(self.charge_colors)}

    def validate_draft(self):
        if self.scientific_errors:
            target=next(iter(self.scientific_errors));self.focus_target('graphics',target)
            raise ValueError(self.scientific_errors[target])
        if self.gui_errors:
            self.show_palette(True)
            bad=next(iter(self.gui_errors))
            self.targets['gui_colors']=self.gui_color_fields[bad]
            self.focus_target('gui','gui_colors');self.targets['gui_colors']=self.gui_color_fields['shell']
            raise ValueError(self.gui_errors[bad])
        values=self.preference_values()
        for page,names in [('projects',('projects_directory',)),('parallel',('cores','memory_per_core_mb')),
                           ('graphics',('aa_frame_ms','png_scale')),('updates',('update_check_hours',))]:
            for key in names:
                try:preferences.validate({**self.original,key:values[key]})
                except (OSError,ValueError,TypeError,RuntimeError) as error:
                    self.focus_target(page,key)
                    title=next((title for field,title,_ in INDEX[page] if field==key),key)
                    if isinstance(error,(ValueError,TypeError)) and not str(error).startswith(title):
                        raise ValueError(f'{title}: {error}') from error
                    raise
        return preferences.validate(values)

    def save(self):
        if self.closed or self._orca_busy:return
        self.message.clear()
        try:self.validate_draft()
        except (OSError,ValueError,TypeError,RuntimeError) as error:self.message.setText(str(error));return
        if self.orca_path.get().strip() and self.orca_path.get()!=self.initial_orca_path:self.check_orca(True)
        else:self.save_preferences()

    def save_preferences(self):
        try:
            candidate=self.validate_draft()
            keys=('renderer_mode','aa_mode','aa_adaptive','aa_frame_ms','atom_detail','atom_colors','isosurface_colors','charge_colors')
            changed=any(candidate[key]!=self.original[key] for key in keys)
            data=preferences.save(candidate,apply_graphics=changed)
        except (OSError,ValueError,TypeError,RuntimeError) as error:
            prefix='Путь ORCA уже сохранён. Общие настройки не сохранены: ' if self._remembered else 'Настройки не сохранены: '
            self.message.setText(prefix+str(error));return False
        self.app.preferences=data;self.app.sync_default_resources()
        if self.app.main:self.app.main.apply_theme(data)
        if changed:self.app.refresh_graphics()
        self.saved=True;self.accept();return True

    def done(self,result):
        if self.closed:return
        self.closed=True;self.theme_preview_timer.stop();self._gui_rebuild.stop();self.orca_worker.cancel();self.server_worker.cancel();self.hide()
        if not self.saved and self._theme_dirty:
            if self.app.main:self.app.main.apply_theme(self.original)
            else:
                from .theme import apply
                apply(QApplication.instance(),self.original)
        self._done_result=result
        self.cleanup=QTimer(self);self.cleanup.setInterval(20);self.cleanup.timeout.connect(self.finish_close)
        self.cleanup.start();self.finish_close()

    def finish_close(self):
        if not (self.orca_worker.idle() and self.server_worker.idle()):return
        self.cleanup.stop();self.orca_worker.close();self.server_worker.close()
        super().done(self._done_result);self.deleteLater()
