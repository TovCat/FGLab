"""Independent Qt development entry with persistent workspace hosts."""
from .file_dialogs import get_open_file_name
from shiboken6 import isValid
from .ui_metrics import measured, span
from pathlib import Path
from dataclasses import replace
import os
from PySide6.QtCore import Qt,QTimer,QSize,Signal,QSignalBlocker
from PySide6.QtWidgets import QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QToolButton, QStackedWidget, QStackedLayout, QTreeWidget, QTreeWidgetItem, QMenu, QDialog, QComboBox, QDialogButtonBox, QFormLayout, QPushButton
from fglab_qt.message_boxes import MessageBox as QMessageBox
from PySide6.QtGui import QIcon,QShortcut,QKeySequence
from PySide6.QtSvgWidgets import QSvgWidget
from .drawing_workspace import DrawingWorkspace
from .geometry_workspace import GeometryWorkspace
from .molecule_workspace import MoleculeWorkspace
from .pages import Navigation
from .state import Readiness,ViewKey
from .theme import apply,StatusDot
from .icons import icon
from .projects import ProjectSession,load_project,project_fingerprint,clear_recovery,recovery_available,write_recovery
from .studio_components import ElidedLabel
from fglab_core.gui_themes import THEMES

class MainWindow(QMainWindow):
    shutdownCompleted=Signal()
    def __init__(self,root_path,preferences=None,*,defer_startup=False):
        super().__init__();self.root_path=Path(root_path);self.preferences=dict(preferences or {'gui_theme':'graphite'})
        # Install the application-wide proxy style and QSS before building the widget tree.
        from PySide6.QtWidgets import QApplication
        apply(QApplication.instance(),self.preferences)
        self._startup_pending=defer_startup
        self._startup_route='structure'
        self._startup_recovered=False
        self.startup=None
        self._construct_steps=self.construct_steps()
        if not defer_startup:
            for _ in self._construct_steps:pass
            self._construct_steps=None

    def construct_steps(self):
        self.theme_revision=0;self._closing=False;self._build_revision=0;self.plot_windows=[]
        self.setWindowTitle('FGLab · Редактор геометрий');self.resize(1440,900)
        self.setWindowIcon(QIcon(str(self.root_path/'app/assets/fglab-icon.svg')))
        central=QWidget();outer=QVBoxLayout(central);outer.setContentsMargins(0,0,0,0);outer.setSpacing(0);self.setCentralWidget(central)
        self.header=QWidget();self.header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True);self.header.setFixedHeight(66);row=QHBoxLayout(self.header);row.setContentsMargins(16,0,16,0);row.setSpacing(14)
        logo=self.root_path/'app/assets/fglab-wordmark.svg'
        if logo.is_file():
            from .studio_components import Wordmark
            self.brand=Wordmark();row.addWidget(self.brand)
        self.nav_toggle=QToolButton();self.nav_toggle.setFixedSize(32,32);self.nav_toggle.clicked.connect(self.toggle_navigation);row.addWidget(self.nav_toggle)
        self.route_label=ElidedLabel('Редактор геометрий / 2D-структура');self.route_label.setStyleSheet('font-weight:600;');row.addWidget(self.route_label,1)
        self.local_dot=StatusDot('#A3BE8C');row.addWidget(self.local_dot);self.local_label=QPushButton('Локальный расчёт');self.local_label.setFlat(True);self.local_label.clicked.connect(self.stop_local);row.addWidget(self.local_label)
        self.server_dot=StatusDot('#BF616A');row.addWidget(self.server_dot);self.server_label=QPushButton('Сервер: отключён');self.server_label.setFlat(True);self.server_label.clicked.connect(lambda:self.molecule.show_server());row.addWidget(self.server_label)
        # The existing server owns accepted quantum jobs; the local indicator
        # concerns the supported client operations only.
        self.local_label.setToolTip('Остановить расчёт');self.server_label.setToolTip('FGLab-Server')
        self.menu_button=QToolButton();self.menu_button.setObjectName('appMenu');self.menu_button.setFixedSize(34,34);self.menu_button.setToolTip('Проект и приложение');row.addWidget(self.menu_button)
        from .interaction import ProjectMenu
        menu=ProjectMenu(self,self.menu_button);self.project_menu=menu
        menu.addAction('Новый проект',self.new_project);menu.addAction('Открыть проект…',self.open_project)
        menu.addAction('Содержимое проекта',self.show_contents);menu.addAction('Сохранить проект',self.save_project);menu.addAction('Сохранить проект как…',self.save_project_as);menu.addAction('Переименовать проект…',self.rename_project);menu.addSeparator()
        menu.addAction('Руководство',self.show_manual);menu.addAction('Настройки',self.settings);self.interface_test_action=menu.addAction('Тест интерфейса…',self.test_interface);self.performance_action=menu.addAction('Тест производительности…',self.test_performance);menu.addAction('О программе',self.about);menu.addSeparator();menu.addAction('Выход',self.close)
        self.manual_shortcut=QShortcut(QKeySequence('F1'),self);self.manual_shortcut.activated.connect(self.show_manual)
        self.menu_button.clicked.connect(self.toggle_project_menu)
        outer.addWidget(self.header)
        from .interaction import ShellBody
        self.shell_body=body=ShellBody(central);outer.addWidget(body,1)
        self.sidebar=QWidget(body);self.sidebar.setFixedWidth(270)
        nav_layout=QVBoxLayout(self.sidebar);nav_layout.setContentsMargins(16,15,19,12);nav_layout.setSpacing(11)
        line=QHBoxLayout();titles=QVBoxLayout();titles.setSpacing(2)
        self.nav_kicker=QLabel('НАВИГАЦИЯ');self.nav_caption=QLabel('Рабочие режимы')
        titles.addWidget(self.nav_kicker);titles.addWidget(self.nav_caption);line.addLayout(titles,1)
        nav_layout.addLayout(line)
        from .navigation_style import NavigationDelegate,NavigationTree
        self.tree=NavigationTree();self.tree.setHeaderHidden(True);self.tree.setAnimated(False)
        self.nav_delegate=NavigationDelegate(self.tree);self.tree.setItemDelegate(self.nav_delegate);nav_layout.addWidget(self.tree)
        parent=QTreeWidgetItem(self.tree,['Редактор геометрий']);parent.setExpanded(True)
        self.items={}
        for route,title in [('structure','2D-структура'),('geometry','3D-геометрия')]:
            item=QTreeWidgetItem(parent,[title]);item.setData(0,Qt.ItemDataRole.UserRole,route);self.items[route]=item
        polymer_item=QTreeWidgetItem(self.tree,['Полимер']);polymer_item.setData(0,Qt.ItemDataRole.UserRole,'polymer');self.items['polymer']=polymer_item
        item=QTreeWidgetItem(self.tree,['Молекула']);item.setData(0,Qt.ItemDataRole.UserRole,'molecule');self.items['molecule']=item
        self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(polymer_item));self.tree.addTopLevelItem(polymer_item)
        photo_parent=QTreeWidgetItem(self.tree,['Фотофизика']);photo_parent.setData(0,Qt.ItemDataRole.UserRole,'photophysics');photo_parent.setExpanded(True);self.items['photophysics']=photo_parent
        for key,title in [('diagram','Диаграмма'),('spectra','Спектры'),('kinetics','Кинетика'),('results','Результаты'),('tasks','Задачи')]:
            item=QTreeWidgetItem(photo_parent,[title]);item.setData(0,Qt.ItemDataRole.UserRole,'photophysics.'+key);item.setHidden(True);self.items['photophysics.'+key]=item
        crystal_parent=QTreeWidgetItem(self.tree,['Кристалл']);crystal_parent.setData(0,Qt.ItemDataRole.UserRole,'crystal');crystal_parent.setExpanded(True);self.items['crystal']=crystal_parent
        crystal_analysis_item=QTreeWidgetItem(crystal_parent,['Анализ']);crystal_analysis_item.setData(0,Qt.ItemDataRole.UserRole,'crystal');crystal_analysis_item.setExpanded(False);self.items['crystal.analysis']=crystal_analysis_item
        for key,title in [('morphology','Морфология'),('surface','Поверхность'),('comparison','Сравнение')]:
            item=QTreeWidgetItem(crystal_analysis_item,[title]);item.setData(0,Qt.ItemDataRole.UserRole,'crystal.'+key);item.setHidden(True);self.items['crystal.'+key]=item
        intermol_item=QTreeWidgetItem(self.tree,['NCI']);intermol_item.setData(0,Qt.ItemDataRole.UserRole,'intermol');intermol_item.setExpanded(True);self.items['intermol']=intermol_item
        for key,title in [('dimer','Димер'),('hirshfeld','Хиршфельд'),('nfhsa','NF-HSA')]:
            item=QTreeWidgetItem(intermol_item,[title]);item.setData(0,Qt.ItemDataRole.UserRole,'intermol.'+key);self.items['intermol.'+key]=item
        surface_item=QTreeWidgetItem(crystal_parent,['Поверхность']);surface_item.setData(0,Qt.ItemDataRole.UserRole,'surface');surface_item.setExpanded(False);self.items['surface']=surface_item
        for key,title in [('surface','Поверхность'),('potential','Потенциал'),('position','Гость')]:
            item=QTreeWidgetItem(surface_item,[title]);item.setData(0,Qt.ItemDataRole.UserRole,'surface.'+key);self.items['surface.'+key]=item;item.setHidden(True)
        item=QTreeWidgetItem(surface_item,['Энергия']);item.setData(0,Qt.ItemDataRole.UserRole,'surface.energy');self.items['surface.energy']=item;item.setHidden(True)

        mobility=QTreeWidgetItem(self.tree,['Подвижность']);mobility.setExpanded(True)
        transport_item=QTreeWidgetItem(mobility,['Подвижность зарядов']);transport_item.setData(0,Qt.ItemDataRole.UserRole,'transport');transport_item.setExpanded(False);self.items['transport']=transport_item
        for key,title in [('calculation','Расчёт'),('analysis','Анализ')]:
            item=QTreeWidgetItem(transport_item,[title]);item.setData(0,Qt.ItemDataRole.UserRole,'transport.'+key);self.items['transport.'+key]=item;item.setHidden(True)
        exciton_item=QTreeWidgetItem(mobility,['Экситоны']);exciton_item.setData(0,Qt.ItemDataRole.UserRole,'exciton');exciton_item.setExpanded(False);self.items['exciton']=exciton_item
        for key,title in [('model','Модель'),('spectra','Спектры'),('transport','Транспорт')]:
            item=QTreeWidgetItem(exciton_item,[title]);item.setData(0,Qt.ItemDataRole.UserRole,'exciton.'+key);self.items['exciton.'+key]=item;item.setHidden(True)
        item=QTreeWidgetItem(self.tree,['Постпроцессинг']);item.setData(0,Qt.ItemDataRole.UserRole,'postprocessing');self.items['postprocessing']=item;post_item=item;post_item.setExpanded(False)
        self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(post_item));self.tree.insertTopLevelItem(4,post_item)
        item=QTreeWidgetItem(self.tree,['Plot Studio']);item.setData(0,Qt.ItemDataRole.UserRole,'plot');self.items['plot']=item
        self.tree.prepare_items()
        self._active_nav_item=self.items['structure']
        self.tree.itemCollapsed.connect(self.sync_navigation_highlight)
        self.tree.itemExpanded.connect(self.sync_navigation_highlight)

        self.tree.itemClicked.connect(self.navigation_clicked)
        self.tree.itemActivated.connect(self.navigation_activated)
        self.stack=QStackedWidget(body);self.stack.layout().setStackingMode(QStackedLayout.StackingMode.StackAll)
        yield 'A05'
        yield 'structure'
        self.drawing=DrawingWorkspace()
        yield 'geometry'
        self.geometry=GeometryWorkspace(preferences=self.preferences)
        yield 'molecule'
        self.molecule=MoleculeWorkspace(preferences=self.preferences);self.molecule.main=self
        self.molecule.project_document=self.project_snapshot
        from .polymer_workspace import PolymerWorkspace
        self.polymer=PolymerWorkspace(preferences=self.preferences,main=self);self.polymer.store=self.molecule.store
        yield 'photophysics'
        from .photophysics_workspace import PhotophysicsWorkspace
        self.photophysics=PhotophysicsWorkspace(preferences=self.preferences);self.photophysics.store=self.molecule.store;self.photophysics.project_document=self.project_snapshot
        self.photophysics.changed.connect(self.schedule_autosave);self.photophysics.framePrepared.connect(lambda:self.render_ready('photophysics'))
        self.molecule.job.finished.connect(lambda job:self.photophysics.refresh_catalog())
        if self._startup_pending:self.photophysics.poll_timer.stop()
        yield 'crystal'
        from .crystal_workspace import CrystalWorkspace
        self.crystal=CrystalWorkspace(preferences=self.preferences);self.crystal_analysis=self.crystal;self.crystal.store=self.molecule.store;self.crystal.project_document=self.project_snapshot;self.crystal.changed.connect(self.schedule_autosave);self.crystal.changed.connect(lambda:self.invalidate('crystal'));self.crystal.framePrepared.connect(lambda:self.render_ready('crystal'));self.crystal.routeRequested.connect(lambda key:self.select_route('crystal.'+key));self.crystal.statusChanged.connect(lambda text:self.footer.setText(text) if self.navigation.active=='crystal' else None)
        if self._startup_pending:self.crystal.poll_timer.stop()
        yield 'surface'
        from .surface_workspace import SurfaceWorkspace
        self.surface=SurfaceWorkspace(preferences=self.preferences);self.surface_workspace=self.surface;self.docking=self.surface;self.map_panel=self.surface;self.surface.store=self.molecule.store;self.surface.project_document=self.project_snapshot;self.surface.changed.connect(self.schedule_autosave);self.surface.changed.connect(lambda:self.invalidate('surface'));self.surface.framePrepared.connect(lambda:self.render_ready('surface'));self.surface.routeRequested.connect(lambda key:self.select_route('surface.'+key));self.surface.statusChanged.connect(lambda text:self.footer.setText(text) if self.navigation.active=='surface' else None)
        self.crystal.surfaceRequested.connect(lambda packet:self.surface.import_crystal_facet(*packet))
        self.polymer.editor_source=lambda:self.geometry.m.data()
        self.polymer.molecule_source=lambda:self.molecule.viewport.molecule.data()
        self.polymer.editorRequested.connect(self.accept_polymer_geometry);self.polymer.calculationRequested.connect(self.accept_calculation)
        yield 'shells'
        from .transport_workspace import TransportWorkspace
        from .exciton_workspace import ExcitonWorkspace
        from .nci_workspace import NCIWorkspace
        from .post_workspace import PostprocessingWorkspace
        self.native_modes={'polymer':self.polymer}
        self.polymer.framePrepared.connect(lambda:self.render_ready('polymer'))
        for route,cls in [('transport',TransportWorkspace),('exciton',ExcitonWorkspace),('intermol',NCIWorkspace),('postprocessing',PostprocessingWorkspace)]:
            page=cls(main=self,preferences=self.preferences,store=self.molecule.store);self.native_modes[route]=page;setattr(self,route,page)
            page.routeStatesChanged.connect(lambda states,r=route:self.native_route_states(r,states));page.changed.connect(self.schedule_autosave);page.changed.connect(lambda r=route:self.invalidate(r));page.framePrepared.connect(lambda r=route:self.render_ready(r));page.routeRequested.connect(lambda key,r=route:self.native_view_changed(r,key));page.statusChanged.connect(lambda text,r=route:self.footer.setText(text) if self.navigation.active==r else None)
        self.navigation=Navigation(self.stack,stage_occluded=True)
        for page in (self.crystal,self.surface,self.photophysics):page.startup_owner=self
        yield 'A06'
        self.project_session=ProjectSession(self);self.project_session.completed.connect(self.project_done);self.project_session.failed.connect(self.project_failed)
        self.molecule.project_session=self.project_session
        from .plot_workspace import PlotWorkspace
        with span("qt_startup_detail","A07.plot_workspace"):
            self.plot_workspace=PlotWorkspace(self)
        from .geometry_imports import configure_roots
        configure_roots(self)
        self._base_document={};self._project_switching=False;self._close_after_project=False;self._applying_project=False;self._exit_saving=False;self._exit_save_as=False;self._skip_project_prompt=False
        self.autosave_timer=QTimer(self);self.autosave_timer.setSingleShot(True);self.autosave_timer.timeout.connect(self.autosave)
        self.pages={'structure':self.drawing,'geometry':self.geometry,'molecule':self.molecule,'polymer':self.polymer,'photophysics':self.photophysics,'crystal':self.crystal,'surface':self.surface,'plot':self.plot_workspace,**self.native_modes}
        self.readiness={route:Readiness() for route in self.pages}
        with span("qt_startup_detail","A07.register_pages"):
            for route,page in self.pages.items():
                page.setProperty('fglabWorkspace',route);page.setAutoFillBackground(True)
                self.navigation.register(route,page,self.readiness[route])
        self._route_probe=QTimer(self);self._route_probe.setInterval(80);self._route_probe.timeout.connect(self.probe_route)
        self.navigation.preparationRequested.connect(self.prepare_route);self.navigation.committed.connect(self.committed)
        self.tree.currentItemChanged.connect(self.navigation_key_selected)
        self.geometry.viewport.framePrepared.connect(self.render_ready)
        self.polymer.changed.connect(lambda:self.invalidate('polymer'));self.polymer.changed.connect(self.schedule_autosave)
        self.polymer.statusChanged.connect(lambda text:self.footer.setText(text) if self.navigation.active=='polymer' else None)
        self.geometry.viewport.preparationStarted.connect(lambda:setattr(self.readiness['geometry'],'frame_key',None))
        self.molecule.framePrepared.connect(lambda:self.render_ready('molecule'))
        self.molecule.viewport.preparationStarted.connect(lambda:setattr(self.readiness['molecule'],'frame_key',None))
        self.molecule.changed.connect(lambda:self.invalidate('molecule'))
        self._restore_route=None
        self.molecule.resultsReady.connect(self.molecule_result_ready)
        self.molecule.worker.failed.connect(lambda error:setattr(self,'_restore_route',None))
        self.molecule.statusChanged.connect(lambda text:self.footer.setText(text) if self.navigation.active=='molecule' else None)
        self.molecule.plot.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.molecule.plot.customContextMenuRequested.connect(self.plot_menu)
        self.molecule.uv_spectrum.plot.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.molecule.uv_spectrum.plot.customContextMenuRequested.connect(lambda point:self.plot_menu(point,self.molecule.uv_spectrum))
        self.geometry.calculationRequested.connect(self.accept_calculation)
        self.geometry.projectRequested.connect(self.save_geometry_to_project)
        with span('qt_startup_detail','A07.mount_shell'):
            body.set_content(self.sidebar,self.stack)
        self.footer=QLabel('');self.footer.setFixedHeight(28);outer.addWidget(self.footer)
        self.geometry.statusChanged.connect(lambda text:self.footer.setText(text or self.project_status()) if self.navigation.active=='geometry' else None)
        self.drawing.geometryBuilt.connect(self.accept_geometry)
        self.drawing.geometryBuildStarted.connect(self.build_started)
        self.drawing.import3d.clicked.connect(self.import_3d)
        self.drawing.changed.connect(lambda:self.invalidate('structure'));self.geometry.changed.connect(lambda:self.invalidate('geometry'))
        self.drawing.changed.connect(self.schedule_autosave);self.geometry.changed.connect(self.schedule_autosave)
        self.molecule.resultsReady.connect(self.schedule_autosave)
        self.close_timer=QTimer(self);self.close_timer.setInterval(20);self.close_timer.timeout.connect(self.finish_close)
        self._local_error=False;self._blink=False
        self.status_timer=QTimer(self);self.status_timer.setInterval(450);self.status_timer.timeout.connect(self.update_local_status);self.status_timer.start()
        from .workers import LatestWorker
        self.server_probe=LatestWorker(self);self.server_probe.ready.connect(self.server_status)
        self.server_probe.failed.connect(lambda error:self.server_status(False))
        self.server_timer=QTimer(self);self.server_timer.setInterval(2500);self.server_timer.timeout.connect(self.probe_server)
        for worker in (self.drawing.worker,self.drawing.canvas.analysis_worker,self.geometry.worker,self.polymer.worker,self.photophysics.kinetics.worker):
            worker.failed.connect(lambda error:setattr(self,'_local_error',True));worker.ready.connect(lambda value:setattr(self,'_local_error',False))
        self.crystal.client.failed.connect(lambda error:setattr(self,'_local_error',True));self.crystal.client.completed.connect(lambda value:setattr(self,'_local_error',False))
        for worker in (self.surface.map_worker,self.surface.geometry_worker,self.surface.potential_worker,self.surface.guest_worker,*self.surface.energy.workers):worker.failed.connect(lambda error:setattr(self,'_local_error',True));worker.ready.connect(lambda value:setattr(self,'_local_error',False))
        with span("qt_startup_detail","A07.shell_theme"):
            self.apply_theme(self.preferences)
        self.shell_body.set_open(self.preferences.get('gui_sidebar',True),animate=False);self.update_nav_toggle()
        self.tree.setCurrentItem(self.items['structure'])
        self._remember_project()
        if not self._startup_pending:
            self.start_background_services(maintenance=False)
            QTimer.singleShot(0,self,lambda:self.select_route('structure') if self.navigation.active is None and self.navigation.pending is None else None)

    def start_background_services(self, *, maintenance=True):
        self.server_timer.start()
        QTimer.singleShot(0,self,self.probe_server)
        if maintenance:
            from .orca_status import check_startup
            from .maintenance import Maintenance
            QTimer.singleShot(0,self,lambda:check_startup(self.transport.app) if not self._closing else None)
            self.maintenance=Maintenance(self);self.maintenance.start()

    def defer_startup_data(self,key,operation):
        if self._startup_pending and self.startup is None:
            # Forms initialize against a placeholder store. The real project
            # restore schedules its own reads with its own generation token.
            return True
        return bool(self.startup and self.startup.defer(key,operation))

    def resume_startup_data(self,identity,operations):
        pending=iter(operations)
        def step():
            if self._closing or self._project_switching or self.molecule.store.identity!=identity:return
            operation=next(pending,None)
            if operation is None:return
            try:operation()
            except Exception as error:
                import traceback
                traceback.print_exc()
                self.footer.setText('Не удалось восстановить сохранённый вид: '+str(error))
            QTimer.singleShot(0,self,step)
        QTimer.singleShot(0,self,step)

    def finish_startup_project_baseline(self):
        self._remember_project()
        if self._startup_recovered:self._saved_project_key=None
    def apply_theme(self,preferences):
        from .theme_binding import style,style_roles
        from PySide6.QtWidgets import QApplication
        from fglab_core.gui_themes import palette
        self.preferences=dict(preferences);signature=tuple(sorted(palette(self.preferences).items()))
        if signature==getattr(self,'_theme_signature',None):return
        self._theme_signature=signature;self.theme_revision+=1;p=apply(QApplication.instance(),self.preferences)
        edits=self.preferences.get('gui_colors') or {}
        for target,role in (('headerButton','raised'),('headerBorder','outline'),('headerButtonBorder','outline')):
            if role in edits:p[target]=p[role]
        from fglab_core.gui_themes import readable
        from PySide6.QtGui import QPalette,QColor
        # A styled QWidget can briefly expose the inherited light Window brush
        # during palette propagation. Keep both its base fill and CSS explicit.
        header=p['header']
        header_ink=readable(p['wordmark'],header)
        surface=QPalette(self.header.palette())
        surface.setColor(QPalette.ColorRole.Window,QColor(header))
        self.header.setPalette(surface);self.header.setAutoFillBackground(True)
        self.header.setObjectName('appHeader');style(self.header,f"QWidget#appHeader {{background:{header};border-bottom:1px solid {p['headerBorder']};}}")
        style(self.route_label,f"color:{header_ink};background:transparent;font-weight:600;")
        self._header_ink=readable(p['ink'],p['headerButton']);self.update_nav_toggle()
        self.sidebar.setObjectName('appSidebar')
        nav=p
        style(self.sidebar,f"QWidget#appSidebar {{background:{nav['sidebar']};border-right:1px solid {nav['navBorder']};}}")
        style(self.footer,f"background:{p['footer']};color:{p['footerInk']};padding-left:18px;border-top:1px solid {p['footerBorder']};font-size:11px;")
        self.nav_delegate.colors=self.tree.colors=nav;self.tree.viewport().update()
        style(self.nav_kicker,f"color:{nav['navCaption']};font-size:10px;font-weight:600;letter-spacing:1px;")
        style(self.nav_caption,f"color:{nav['ink']};font-size:16px;font-weight:600;")
        style(self.tree,f"QTreeWidget {{background:{nav['sidebar']};border:0;outline:0;}} QTreeWidget::branch:selected {{background:{nav['sidebar']};}}")
        style(self.menu_button,f"QToolButton {{background:{p['headerButton']};color:{p['ink']};border:1px solid {p['headerButtonBorder']};border-radius:8px;font-size:16px;}} QToolButton:hover {{background:{p['hover']};}} QToolButton:pressed {{background:{p['selected']};}} QToolButton:focus {{border:2px solid {p['accent']};}}")
        style(self.nav_toggle,f"QToolButton {{background:{p['headerButton']};border:0;outline:0;border-radius:7px;padding:0;}} QToolButton:hover,QToolButton:focus {{background:{p['hover']};}} QToolButton:pressed {{background:{p['selected']};}}")
        style(self.project_menu,f"QMenu {{background:{p['panel']};color:{p['ink']};border:1px solid {p['outline']};border-radius:9px;padding:6px;}} QMenu::item {{color:{p['ink']};padding:7px 24px 7px 14px;}} QMenu::item:selected {{color:{p['ink']};background:{p['selected']};}} QMenu::item:disabled {{color:{p['disabled']};}}")
        self.menu_button.setIcon(icon('app_menu',p['ink'],20,self.devicePixelRatioF()))
        active=self.navigation.active or 'structure'
        for route,page in self.pages.items():
            if route==active:page.set_theme(p);page._deferred_theme=None
            else:page._deferred_theme=p
        from .view_toolbar import FloatingViewToolbar
        for toolbar in self.findChildren(FloatingViewToolbar):
            if toolbar.parentWidget().isVisible():toolbar.set_theme(p)
        for studio in self.plot_windows:
            if not studio.closed:studio.set_theme(p)
        if hasattr(self,'brand'):
            self.brand.set_colors(header_ink,readable(p['wordmarkAccent'],header))
        for state in self.readiness.values():state.key=state.layout_key=state.frame_key=None
        style(self.local_label,f"border:0;background:transparent;color:{p['indicatorInk']};padding:0px;font-size:12px;");style(self.server_label,f"border:0;background:transparent;color:{p['indicatorInk']};padding:0px;font-size:12px;")
        self.caption_colors(p)
    def local_busy(self):
        return self.molecule.local_busy() or any(page.local_busy() for page in self.native_modes.values()) or not self.drawing.worker.idle() or not self.geometry.worker.idle() or not self.geometry.job.idle() or not self.polymer.worker.idle() or not self.crystal.client.idle() or self.surface.local_busy() or not self.photophysics.kinetics.worker.idle() or any(not d.worker.idle() for d in self.photophysics.kinetics.dialogs if hasattr(d,'worker'))
    def update_local_status(self):
        from PySide6.QtGui import QColor
        from fglab_core.gui_themes import palette
        p=palette(self.preferences);self._blink=not self._blink
        controls=[page.local_computations for page in self.native_modes.values()]
        if getattr(self.molecule,'native_analysis',None):controls.append(self.molecule.native_analysis.local_computations)
        source_error=any(c.error for c in controls)
        self.local_dot.color=QColor(p['bad'] if self._local_error or source_error or self.local_busy() and self._blink else p['good']);self.local_dot.update()
    def stop_local(self):
        if not self.local_busy():return
        if QMessageBox.question(self,'Остановить расчёт','Остановить локальный расчёт?')!=QMessageBox.StandardButton.Yes:return
        self.geometry.job.cancel()
        self.photophysics.kinetics.cancel()
        self.crystal.cancel_local();self.surface.cancel_local();self.molecule.cancel_local()
        for page in self.native_modes.values():page.cancel_local()
        for worker in (self.drawing.worker,self.drawing.canvas.analysis_worker,self.geometry.worker,self.polymer.worker):worker.cancel()
    def probe_server(self):
        if self._closing or not self.server_probe.idle():return
        def ping(cancel):
            from fglab_core.server_queue import request
            request('ping',timeout=.5);return True
        self.server_probe.submit(ping)
    def server_status(self,online):
        from PySide6.QtGui import QColor
        from fglab_core.gui_themes import palette
        p=palette(self.preferences);self.server_label.setText('Сервер: подключён' if online else 'Сервер: отключён');self.server_dot.color=QColor(p['good'] if online else p['bad']);self.server_dot.update()
    def caption_colors(self,p):
        from .window_chrome import apply
        apply(self,p)
    def update_nav_toggle(self):
        opened=self.shell_body.target
        self.nav_toggle.setIconSize(QSize(18,18));self.nav_toggle.setIcon(icon('nav_collapse' if opened else 'nav_expand',self._header_ink,18,self.devicePixelRatioF()))
        title='Свернуть рабочие режимы' if opened else 'Показать рабочие режимы'
        self.nav_toggle.setToolTip(title);self.nav_toggle.setAccessibleName(title)
    def toggle_navigation(self):
        self.project_menu.hide();visible=not self.shell_body.target;self.shell_body.set_open(visible);self.preferences['gui_sidebar']=visible;self.update_nav_toggle()
        from fglab_core.preferences import save,load
        try:save({**load()[0],'gui_sidebar':visible},apply_graphics=False)
        except (OSError,ValueError):pass
    def toggle_project_menu(self):
        busy=self._project_switching or self._closing
        for action in self.project_menu.actions():
            action.setEnabled(not busy)
        self.project_menu.toggle()
    def navigation_key_selected(self,item,previous):
        route=item.data(0,Qt.ItemDataRole.UserRole) if item else None
        if route and item is not previous and not self.tree.has_visible_children(item):self.select_route(route)
    def navigation_clicked(self,item,column):
        route=item.data(0,Qt.ItemDataRole.UserRole)
        if route and not self.tree.has_visible_children(item) and self.navigation.pending is None and (self.navigation.active!=route.partition('.')[0]
                or getattr(self,'_failed_route',None)==route.partition('.')[0]):
            self.select_route(route)
    def navigation_activated(self,item,column):
        route=item.data(0,Qt.ItemDataRole.UserRole)
        if self.tree.has_visible_children(item):
            item.setExpanded(not item.isExpanded())
        elif route and self.navigation.pending is None and self.navigation.active!=route.partition('.')[0]:
            self.select_route(route)
    def sync_navigation_highlight(self,*args):
        item=self._active_nav_item
        ancestor=item.parent()
        while ancestor is not None:
            if not ancestor.isExpanded():item=ancestor
            ancestor=ancestor.parent()
        if self.tree.currentItem() is not item:
            with QSignalBlocker(self.tree):self.tree.setCurrentItem(item)
    def invalidate(self,route):
        state=self.readiness[route];state.key=state.layout_key=state.frame_key=None
    def build_started(self):self._build_revision=self.geometry.revision
    def view_key(self,route):
        page=self.pages[route]
        return ViewKey(self.molecule.store.identity,route,page.revision,getattr(page,'result_revision',''),
            (round(page.width()*page.devicePixelRatioF()),round(page.height()*page.devicePixelRatioF())),
            page.devicePixelRatioF(),self.theme_revision,page.render_backend if route in ('crystal','surface','plot',*self.native_modes) else 'qpainter' if route in ('structure','photophysics') else page.viewport.backend,
            0 if route=='structure' else page.view_revision if route in ('photophysics','crystal','surface','plot',*self.native_modes) else page.viewport.view_revision,
            getattr(page,'source_id',''),getattr(page,'variant_id',''))
    def select_route(self,route):
        self.project_menu.hide()
        if not route or (self._startup_pending and (not self.startup or not self.startup.handing_off)):return
        route={'density-postprocessing':'postprocessing','charge-transport':'transport','intermolecular':'intermol','nci':'intermol','crystal.nci':'intermol','crystal.intermol':'intermol','plot-studio':'plot'}.get(route,route)
        for prefix in ('nci.','crystal.intermol.','crystal.nci.'):
            if route.startswith(prefix):route='intermol.'+route[len(prefix):];break
        base,sep,key=route.partition('.')
        if base in self.native_modes:
            page=self.native_modes[base]
            try:
                page.ensure_ui()
                if key:page.show_view(key)
                elif not page.view and base in ('transport','intermol','exciton'):page.show_view({'transport':'calculation','intermol':'dimer','exciton':'model'}[base])
            except Exception as error:
                QMessageBox.warning(self,page.title,'Не удалось подготовить интерфейс: '+str(error));return
            route=base
        if route in ('potential','docking'):route='surface.'+('potential' if route=='potential' else 'position')
        if route.startswith('surface.'):
            self.surface.show_view(route.split('.',1)[1]);route='surface'
        elif route=='surface':pass
        elif route.startswith('photophysics.'):
            self.photophysics.show_view(route.split('.',1)[1]);route='photophysics'
        elif route=='photophysics':self.photophysics.show_view(self.photophysics.view)
        elif route.startswith('crystal.'):
            self.crystal.show_view(route.split('.',1)[1]);route='crystal'
        elif route=='crystal':self.crystal.show_view(self.crystal.view)
        import time
        self._failed_route=None;self._route_started=time.monotonic()
        self._route_probe.start()
        self.navigation.request(route,self.view_key(route))
        if self.navigation.pending is not None:
            self.footer.setText('Подготовка режима: '+self.items[route].text(0)+'…')
    def probe_route(self):
        import time
        pending=self.navigation.pending
        if pending is None or self._closing:self._route_probe.stop();return
        serial,route,key=pending
        fresh=self.view_key(route)
        if time.monotonic()-self._route_started>10:
            self.navigation.cancel_pending();self._failed_route=route
            self._route_probe.stop()
            self.footer.setText('Режим «'+self.items[route].text(0)+'» не успел подготовить холст. Выберите его повторно.')
            return
        if min(fresh.viewport_px)>0 and (self.readiness[route].layout_key is None or fresh.viewport_px!=key.viewport_px):
            self.navigation.request(route,fresh)
    @measured('qt_route_prepare','workspace.prepare')
    def prepare_route(self,route,key,serial):
        state=self.readiness[route];state.bind(key)
        page=self.pages[route]
        deferred=getattr(page,'_deferred_theme',None)
        if deferred is not None:page.set_theme(deferred);page._deferred_theme=None
        from PySide6.QtWidgets import QApplication
        skin=getattr(QApplication.instance(),'_fglab_control_skin',None)
        if skin:skin.prepare_page(page)
        if deferred is not None:
            from .view_toolbar import FloatingViewToolbar
            for toolbar in page.findChildren(FloatingViewToolbar):toolbar.set_theme(deferred)
        page.ensurePolished();page.layout().activate()
        actual=(round(page.width()*page.devicePixelRatioF()),round(page.height()*page.devicePixelRatioF()))
        if not state.layout(key,actual):return
        if route in ('structure','photophysics','plot'):
            if route=='structure':self.drawing.canvas.prepare_picture()
            elif route=='photophysics':self.photophysics.prepare()
            state.frame(key);self.navigation.complete(serial,route,key)
        elif route in ('crystal','surface',*self.native_modes):self.pages[route].prepare()
        else:
            page.prepare() if route=='molecule' else page.viewport.prepare()
    def render_ready(self,expected='geometry'):
        navigation=getattr(self,'navigation',None)
        if navigation is None:return
        pending=navigation.pending
        if pending is None or pending[1]!=expected:return
        serial,route,key=pending
        fresh=self.view_key(route)
        state=self.readiness[route]
        if fresh!=key or state.layout_key!=key:
            # A resize or a result revision may invalidate the staged key.
            # Reissue at the next event turn; a newer request always wins.
            QTimer.singleShot(0,self,lambda:self.retry_route(pending))
            return
        state.frame(key);self.navigation.complete(serial,route,key)
    def retry_route(self,pending):
        if self.navigation.pending!=pending or self._closing:return
        route=pending[1];key=self.view_key(route)
        if min(key.viewport_px)>0:self.navigation.request(route,key)
    def committed(self,route,key):
        self._route_probe.stop()
        item=self.items['photophysics'] if route=='photophysics' else self.items['crystal.analysis'] if route=='crystal' else self.items['surface'] if route=='surface' else self.items[route]
        if route in self.native_modes and route not in ('transport','exciton'):item=self.items.get(route+'.'+self.native_modes[route].view,self.items[route])
        visible_item=self.items[route] if item.isHidden() else item
        # Keep user-collapsed groups collapsed on a background frame commit.
        self._active_nav_item=visible_item
        self.sync_navigation_highlight()
        self.update_mode_caption(item)
        self.setWindowTitle('FGLab · '+self.items[route].text(0))
        self.footer.setText(self.molecule.status.text().replace('\n',' · ') if route=='molecule' and self.molecule.status.text() else self.project_status())
        if route in self.native_modes:self.native_modes[route].focus_view();return
        if route=='photophysics':self.photophysics.focus_view();return
        if route=='surface':self.surface.focus_view();return
        if route=='plot':self.plot_workspace.focus_editor();return
        (self.drawing.canvas if route=='structure' else self.pages[route].viewport).setFocus()
    def project_status(self):
        name=str(self.surface.values.get('project_name','')).strip()
        return 'Проект: '+(name if name and not self.molecule.store.temporary else 'Без проекта')+' · '+self.route_label.text()
    def update_mode_caption(self,item):
        labels=[];node=item
        while node is not None:labels.append(node.text(0));node=node.parent()
        self.route_label.setText(' / '.join(reversed(labels)))
    def native_route_states(self,route,states):
        for key,state in states.items():
            item=self.items.get(route+'.'+key)
            if item is not None:item.setHidden(state=='hidden');item.setDisabled(state!='normal')
    def native_view_changed(self,route,key):
        page=self.native_modes[route];page.view=key
        item=self.items.get(route+'.'+key)
        if item and self.navigation.active==route and not item.isHidden():
            self._active_nav_item=item;self.sync_navigation_highlight()
            self.update_mode_caption(item)
        self.invalidate(route);self.schedule_autosave()
    def refresh_project_catalogs(self,*,exclude=None):
        with self.molecule.store.catalog_snapshot():
            self.molecule.refresh();self.photophysics.refresh_catalog();self.crystal.refresh_catalog();self.surface.refresh_catalog()
            for page in self.native_modes.values():
                if page is not exclude:page.refresh_catalog()
    def refresh_graphics(self):
        for page in self.native_modes.values():
            for preview in page.previews():preview.refresh_appearance()
        for viewport in (self.geometry.viewport,self.molecule.viewport,self.polymer.viewport,self.photophysics.preview):
            viewport.preferences=dict(self.preferences);viewport.prepare()
    def accept_polymer_geometry(self,snapshot):
        from geometry_editor.model import Molecule
        self.geometry.replace(Molecule.from_data(snapshot));self.select_route('geometry')

    def save_geometry_to_project(self,snapshot,handoff=False):
        from copy import deepcopy
        from geometry_editor.model import Molecule
        from geometry_editor.io import save_project
        from fglab_core.project_geometry import file_link
        from fglab_core.projects import project_name
        from PySide6.QtWidgets import QInputDialog
        if not snapshot.get('atoms'):return
        name,ok=QInputDialog.getText(self,'Сохранить геометрию в проект','Название геометрии:',text=snapshot['name'])
        if not ok or not name.strip():return
        value=deepcopy(snapshot);value['name']=name.strip();store=self.molecule.store
        def save():
            job=store.job();source=job/(project_name('',name)+'.fgeom')
            save_project(Molecule.from_data(value),source)
            owned=store.import_input(source);link=file_link(store,owned,'Геометрия')
            source.unlink();job.rmdir();return (link,value) if handoff else link
        self.project_session.submit('geometry-calculation' if handoff else 'geometry-input',save)

    def accept_calculation(self,snapshot):
        self.save_geometry_to_project(snapshot,handoff=True)
    def molecule_result_ready(self):
        route=self._restore_route;self._restore_route=None
        if route is None:self.select_route('molecule')
    def accept_geometry(self,molecule,info):
        if self._build_revision!=self.geometry.revision:
            QMessageBox.warning(self,'3D-геометрия','3D-геометрия была изменена во время подготовки; результат не применён.');return
        self.geometry.replace(molecule);self.select_route('geometry')
    def import_3d(self):
        if not self.drawing.confirm_discard():return
        from structure_editor import chemistry as sketch
        from geometry_editor.chemistry import to_rdkit
        snapshot=self.geometry.m.copy()
        self.drawing.request('import',lambda:sketch.from_rdkit(to_rdkit(snapshot),snapshot.name))
        self.select_route('structure')
    def test_interface(self):
        from .interface_capture import start
        return start(self)
    def settings(self):
        old=getattr(self,'settings_dialog',None)
        if old is not None and isValid(old) and not old.closed:old.show();old.raise_();return old
        from .settings_dialog import SettingsDialog
        from fglab_core.preferences import validate
        app=self.transport.app;app._preferences_override=validate(self.preferences)
        dialog=SettingsDialog(app);self.settings_dialog=dialog
        def finished(*args):
            if self.settings_dialog is dialog:app._preferences_override=None
        dialog.finished.connect(finished);dialog.show();return dialog
    def show_contents(self):
        old=getattr(self,'contents_dialog',None)
        if old is not None and isValid(old):old.refresh();old.show();old.raise_();return old
        from .project_contents import ProjectContents
        dialog=ProjectContents(self.transport.app);self.contents_dialog=self.contents_window=dialog;dialog.show();return dialog
    def load_project_input(self,path):
        from .input_routing import chooser
        if Path(path).suffix.lower() in ('.fplot','.fplotproj'):
            accepted=self.plot_workspace.open_path(path)
            return accepted and self.plot_workspace.request is None
        chooser(self,path);return False
    def load_project_calculation(self,record):
        folder=record['folder'];kind=record['kind']
        if kind=='molecule':self.molecule._auto_folder=str(folder);self.molecule.refresh();self.select_route('molecule')
        elif kind in ('density-postprocessing','intermolecular','transport','exciton'):
            route={'density-postprocessing':'postprocessing','intermolecular':'intermol'}.get(kind,kind);self.native_modes[route].load(folder);self.select_route(route)
        elif kind=='polymer':self.polymer.load(folder);self.select_route('polymer')
        elif kind=='polymer-preparation':
            import json
            self.polymer.accept_preparation(Path(json.loads((Path(folder)/'summary.json').read_text())['geometry_file']));self.select_route('polymer')
        elif kind=='crystal-analysis':self.crystal.load(folder);self.select_route('crystal')
        elif kind=='potential':self.surface.load_result(folder)
        elif kind=='interaction':self.surface.energy.load(folder)
        elif kind=='photophysics':self.photophysics.poll();self.photophysics.refresh_catalog();self.select_route('photophysics')
        else:self.transport.app.open_path(folder)
        self.refresh_project_catalogs();self.schedule_autosave();return True
    def remove_project_entry(self,path,kind):
        store=self.molecule.store;snapshot=self.project_snapshot()
        def remove():
            store.write(snapshot);store.remove(path,kind,snapshot);return load_project(store.root)|{'store':store}
        self._project_operation('remove',remove)
    @measured('project_gui','project.snapshot')
    def project_snapshot(self):
        from copy import deepcopy
        from fglab_core.models import Settings
        from fglab_core.projects import project_document
        store=self.molecule.store
        with span('project_gui','snapshot.base_deepcopy'):
            document=deepcopy(self._base_document) if self._base_document else project_document(Settings(project_name='FGLab',output=str(store.root/'results')))
        c=self.drawing.canvas
        document['structure_2d']={'structure':deepcopy(c._before) if c._before is not None else c.structure.data(),'view':{'scale':c.scale,'offset':c.offset.tolist()}}
        for route,page in self.native_modes.items():
            with span('project_gui','snapshot.'+route):
                document[{'intermol':'intermolecular','postprocessing':'density_postprocessing'}.get(route,route)]=page.document()
        document['polymer']=self.polymer.document()
        document['photophysics']=self.photophysics.document()
        document['crystal_analysis']={**document.get('crystal_analysis',{}),**self.crystal.document()}
        surface=self.surface.document();surface['settings']={**document.get('settings',{}),**surface['settings']};document.update(surface)
        document['geometry_editor']=self.geometry.m.data();document['active_group']='crystal-analysis' if self.navigation.active=='crystal' else self.navigation.active if self.navigation.active in ('molecule','photophysics') else 'editor'
        if self.navigation.active=='surface':document['active_group']='potential' if self.surface.view=='potential' else 'docking'
        document['editor_tab']='2d' if self.navigation.active=='structure' else '3d'
        document['molecule']=self.molecule.dialog.document();document.pop('qt_parameter_drafts',None)
        document['qt_session']={'schema':1,'route':self.navigation.active or 'structure','geometry_camera':self.geometry.viewport.camera.snapshot(),
            'source_snapshot':deepcopy(self.molecule.snapshot),'source_id':self.molecule.source_id,'variant':self.molecule.variant_id}
        if self.molecule.result:
            document.setdefault('analysis_results',{})['molecule']=self.molecule.result['folder']
        if self._startup_pending and self.navigation.active is None:
            document['qt_session']['route']=self._startup_route
        if self.crystal.folder:document.setdefault('analysis_results',{})['crystal-analysis']=str(self.crystal.folder)
        return document
    def schedule_autosave(self):
        if not self._startup_pending and not getattr(self,'_interface_capture',None) and not self._applying_project and not self._project_switching and not self._closing:self.autosave_timer.start(400)
    def project_change_key(self,document):
        data=dict(document)
        # Merely opening a lazily constructed workspace is not a project edit.
        for route,page in self.native_modes.items():
            name={'intermol':'intermolecular','postprocessing':'density_postprocessing'}.get(route,route)
            initial=getattr(page,'_default_project_key',None)
            if not self._base_document.get(name) and initial and project_fingerprint(data.get(name,{}))==initial:
                data[name]={}
        return project_fingerprint(data)
    def _remember_project(self):
        self._saved_project_key=self.project_change_key(self.project_snapshot())
    def autosave(self):
        if self._startup_pending or self._exit_saving or self._closing:return
        store=self.molecule.store;doc=self.project_snapshot()
        if self.project_change_key(doc)!=self._saved_project_key:
            self.project_session.save(store,doc,recovery=not store.temporary)
    def save_project(self):
        if self._project_switching or self._exit_saving:return
        self.autosave_timer.stop()
        store=self.molecule.store
        if store.temporary:
            from .file_dialogs import project_name
            from PySide6.QtWidgets import QInputDialog
            name=''
            while True:
                name,ok=QInputDialog.getText(self,'Сохранить проект','Название проекта',text=name)
                if not ok:return False
                try:
                    name=project_name(name);target=self.projects_directory()/name
                    if target.exists() or target.is_symlink():raise ValueError('Проект с таким названием уже существует.')
                except ValueError as error:
                    QMessageBox.warning(self,'Сохранить проект',str(error));continue
                return self.relocate_project(target,name)
        if not self.plot_workspace.flush_before(self.save_project):return False
        doc=self.project_snapshot()
        self.project_session.save(store,doc,True,project_key=self.project_change_key(doc))
        return True
    def projects_directory(self):
        from fglab_core.preferences import default_project_directory
        return Path(self.preferences.get('projects_directory') or default_project_directory()).expanduser()
    def rename_project(self):
        if self._project_switching:return
        from PySide6.QtWidgets import QInputDialog
        current=str(self.surface.values['project_name']);value,accepted=QInputDialog.getText(self,'Название проекта','Название',text=current)
        if accepted and value.strip():self.surface.values['project_name']=value.strip();self.schedule_autosave()
    def show_manual(self):
        from fglab_core.manual import open_manual
        try:open_manual(self.root_path)
        except (OSError,RuntimeError) as error:QMessageBox.warning(self,'Руководство',str(error))
    def _project_operation(self,kind,operation):
        if self._project_switching:return
        if kind in ('new','open') and not self.plot_workspace.allow_leave(lambda:self._project_operation(kind,operation)):return
        if kind in ('relocate','remove') and not self.plot_workspace.flush_before(lambda:self._project_operation(kind,operation)):return
        if any(page.busy() for page in self.native_modes.values()) or self.molecule.busy() or self.photophysics.busy() or self.crystal.busy() or self.surface.busy():self.footer.setText('Дождитесь передачи расчёта перед сменой проекта.');return
        self.molecule.cancel_local();self.geometry.job.cancel();self.photophysics.suspend_project();self.crystal.suspend_project();self.surface.suspend_project()
        for page in self.native_modes.values():page.suspend_project()
        self._project_switching=True;self.autosave_timer.stop();self.centralWidget().setEnabled(False)
        self.footer.setText('Сохранение и подготовка проекта…')
        for worker in (self.drawing.worker,self.drawing.canvas.analysis_worker,self.geometry.worker,self.molecule.worker,self.molecule.writer,self.molecule.dialog.worker,self.molecule.dialog.advisor_worker,self.polymer.worker):worker.switch_project()
        self.molecule.dialog.reject()
        def submit_when_idle():
            if any(not page.idle() for page in self.native_modes.values()) or not self.drawing.worker.idle() or not self.drawing.canvas.analysis_worker.idle() or not self.geometry.idle() or not self.molecule.idle() or not self.polymer.idle() or not self.photophysics.idle() or not self.crystal.idle() or not self.surface.idle():QTimer.singleShot(20,submit_when_idle);return
            self.project_session.submit(kind,operation)
        submit_when_idle()
    def new_project(self):
        if self._project_switching:return
        from .startup_dialogs import show
        return show(self)
    def create_project(self,temporary=True,name='',directory=None):
        if self._project_switching:return
        from fglab_core.project_store import ProjectStore
        from fglab_core.projects import project_document,create_result_folder,project_name
        from fglab_core.models import Settings
        store=self.molecule.store;snapshot=self.project_snapshot()
        dirty=not self._startup_pending and self.project_change_key(snapshot)!=self._saved_project_key
        def create():
            if dirty:(store.write if store.temporary else lambda data:write_recovery(store,data))(snapshot)
            new=ProjectStore() if temporary else ProjectStore(create_result_folder(Path(directory).expanduser(),project_name('',name)),False)
            new.write(project_document(Settings(project_name=project_name('',name) if name and not temporary else '',output=str(new.root/'results'))))
            return load_project(new.root)|{'store':new}
        self._project_operation('new',create)
    def open_project(self,path=None):
        if self._project_switching:return
        from PySide6.QtWidgets import QFileDialog
        path=path or get_open_file_name(self,'Открыть проект',str(self.molecule.store.root),'FGLab project (project.fglab.json)')[0]
        if not path:return
        recover=False
        if recovery_available(path):
            owner=getattr(self,'project_choice',None)
            if owner is None or not isValid(owner) or not owner.isVisible():owner=self
            b=QMessageBox.StandardButton
            answer=QMessageBox.question(owner,'Автосохранение проекта',
                'Найдена более свежая копия проекта. Восстановить несохранённые изменения?',
                b.Yes|b.No|b.Cancel,b.Yes)
            if answer==b.Cancel:return
            recover=answer==b.Yes
        store=self.molecule.store;snapshot=self.project_snapshot()
        dirty=not self._startup_pending and self.project_change_key(snapshot)!=self._saved_project_key
        def read():
            if dirty:(store.write if store.temporary else lambda data:write_recovery(store,data))(snapshot)
            return load_project(path,recover=recover)
        self._project_operation('open',read)
    def save_project_as(self,path=None):
        if self._project_switching:return
        if path is not None:return self.relocate_project(path)
        from .file_dialogs import get_project_destination
        store=self.molecule.store
        directory=self.projects_directory() if store.temporary else store.root.parent
        target=get_project_destination(self,directory)
        if target is not None:return self.relocate_project(target,target.name)
    def relocate_project(self,path,name=None):
        store=self.molecule.store;snapshot=self.project_snapshot();target=Path(path).resolve()
        if name is not None:snapshot.setdefault('settings',{})['project_name']=name
        def relocate():
            if name is not None:
                if target==store.root or target.is_relative_to(store.root) or store.root.is_relative_to(target):
                    raise ValueError('Новая папка проекта должна быть вне текущей папки проекта.')
                target.mkdir(parents=True,exist_ok=False)
            store.relocate(target,snapshot);clear_recovery(store);return load_project(store.root)
        self._project_operation('relocate',relocate)
        return self._project_switching
    def project_done(self,kind,value):
        if kind.startswith("geometry-import:"):
            from .geometry_imports import completed
            completed(self,value);return
        if self._closing:return
        if kind=='exit-save':
            self._exit_saving=False;self.centralWidget().setEnabled(True)
            self._skip_project_prompt=True;self.close();return
        if kind=='geometry-input':self.footer.setText('Геометрия добавлена в проект');self.molecule.refresh()
        elif kind=='geometry-calculation':
            link,snapshot=value;self.molecule.bind_project_geometry(snapshot,link);self.select_route('molecule');self.schedule_autosave()
        elif kind=='molecule-job':self.molecule.launch(value)
        elif kind in ('new','open','relocate','remove'):
            if self._startup_pending and self.startup and self.startup.active:
                self.startup.open_done(value['store'])
                generation=self.startup.generation
                def bind():
                    if not self.startup.active or not self.startup.valid(generation):return
                    try:self.apply_project(value)
                    except Exception as error:self.startup.fail(error);return
                    self.startup.applied()
                QTimer.singleShot(0,self,bind)
                return
            self.apply_project(value,relocate=kind=='relocate');self._project_switching=False;self.centralWidget().setEnabled(True)
            contents=getattr(self,'contents_dialog',None)
            if contents is not None and isValid(contents) and contents.isVisible():contents.refresh()
            if kind=='relocate' and self._exit_save_as:
                self._exit_save_as=False;self._skip_project_prompt=True;self.close()
            elif self._close_after_project:self._close_after_project=False;self.close()
        elif kind=='save':
            if value.get('project_key') is not None and value.get('project_id')==self.molecule.store.identity:
                self._saved_project_key=value['project_key']
            if value['geometry_signature']:self.geometry.saved_signature=value['geometry_signature']
            if value['structure_signature']:self.drawing.saved_signature=value['structure_signature']
            self.footer.setText('Проект сохранён: '+str(self.molecule.store.manifest))
    def project_failed(self,kind,error):
        if kind=='exit-save':
            self._exit_saving=False;self.centralWidget().setEnabled(True)
            self.footer.setText(str(error));QMessageBox.warning(self,'Сохранение проекта',str(error));return
        if kind=='relocate' and self._exit_save_as:
            self._exit_save_as=False
            QMessageBox.warning(self,'Сохранение проекта',str(error))
        if kind.startswith("geometry-import:"):
            getattr(self,"_geometry_imports",{}).pop(kind.split(":",1)[1],None);self.footer.setText(str(error));QMessageBox.warning(self,"Загрузка геометрии",str(error));return
        if kind=='molecule-job':self.molecule.write_failed(error);return
        self.footer.setText('Проект не сохранён / не открыт: '+str(error))
        if kind in ('new','open','relocate','remove'):
            if self._startup_pending and self.startup and self.startup.active:
                self.startup.fail(error);return
            self._project_switching=False;self.centralWidget().setEnabled(True);self.photophysics.resume_project();self.crystal.resume_project();self.surface.resume_project()
            for page in self.native_modes.values():page.resume_project()
            if self._close_after_project:self._close_after_project=False;self.close()
    @measured('project_gui','project.apply')
    def apply_project(self,value,*,relocate=False):
        import numpy as np
        from structure_editor.model import History as DrawingHistory
        from geometry_editor.model import History as GeometryHistory
        self._applying_project=True
        try:
            self.plot_workspace.bind_project(value['store'],relocate=relocate)
            self._base_document=value['document'];self.molecule.store=value['store']
            self.photophysics.restore(value['document'].get('photophysics',{}),value['store'])
            self.crystal.restore(value['document'].get('crystal_analysis',{}),value['store'])
            self.surface.restore(value['document'],value['store'])
            for route,page in self.native_modes.items():page.restore(value['document'].get({'intermol':'intermolecular','postprocessing':'density_postprocessing'}.get(route,route),{}),value['store'])
            self.navigation.invalidate_project()
            c=self.drawing.canvas;c.history=DrawingHistory(value['structure']);c.details=value['details'];c._pictures.clear();c.select([])
            view=(value['document'].get('structure_2d') or {}).get('view') or {}
            scale=float(view.get('scale',36));offset=np.asarray(view.get('offset',[120,120]),float)
            if not 8<=scale<=140 or offset.shape!=(2,) or not np.isfinite(offset).all():scale=36.;offset=np.array([120.,120.])
            c.scale=scale;c.offset=offset;c.update();self.drawing.path=None;self.drawing.saved_signature=c.structure.signature();self.drawing.model_changed()
            self.geometry.history=GeometryHistory(value['geometry']);self.geometry.path=None;self.geometry.saved_signature=self.geometry.m.signature();self.geometry.publish(fit=True)
            drafts=value['document'].get('molecule') or {}
            self.molecule.dialog.restore(drafts)
            state=value['document'].get('qt_session') or {}
            if state.get('geometry_camera'):
                try:self.geometry.viewport.camera.restore(state['geometry_camera']);self.geometry.viewport.prepare()
                except (TypeError,ValueError,KeyError):self.geometry.fit()
            self.molecule.worker.switch_project();self.molecule._sources={};self.molecule.records=[];self.molecule.source.clear();self.molecule.snapshot=None;self.molecule.clear_result()
            snapshot=state.get('source_snapshot')
            if snapshot:self.molecule.bind_editor(snapshot)
            self.molecule._restore_source_id=state.get('source_id') if snapshot else None
            folder=(value['document'].get('analysis_results') or {}).get('molecule')
            route=state.get('route') or 'structure'
            if route.split('.')[0] not in self.pages:route='structure'
            self._restore_route=route if folder else None
            self.molecule._auto_folder=folder if folder else None
            if not self.defer_startup_data('molecule.catalog',self.molecule.refresh):self.molecule.refresh()
            if self._startup_pending:
                self._startup_route=route
                self._startup_recovered=bool(value.get('recovered'))
            else:self.select_route(route)
            self.footer.setText(self.project_status())
        finally:self._applying_project=False
        if not self._startup_pending:
            self._remember_project()
            if value.get('recovered'):self._saved_project_key=None
    def plot_menu(self,point,panel=None):
        panel=panel or self.molecule.spectrum
        menu=QMenu(self);menu.addAction('Открыть в Plot Studio',lambda:self.open_plot(panel.figure));menu.exec(panel.plot.mapToGlobal(point))
    def open_plot(self,figure):
        return self.plot_workspace.import_figure(figure)
    def prune_plot_windows(self):
        if self._closing:return
        for studio in self.plot_windows[:]:
            if studio.closed and studio.idle():self.plot_windows.remove(studio);studio.deleteLater()
        if any(studio.closed for studio in self.plot_windows):QTimer.singleShot(25,self.prune_plot_windows)
    def about(self):
        from .startup_dialogs import show_about
        return show_about(self)
    def test_performance(self):
        from .performance_session import choose
        return choose(self)

    def closeEvent(self,event):
        capture=getattr(self,'_interface_capture',None)
        if capture is not None and capture.active:
            capture.cancel();event.ignore();return
        if capture is not None and capture._saving:event.ignore();return
        if self._startup_pending and self.startup:
            self.startup.cancel();self._startup_pending=False;self._skip_project_prompt=True
            self._project_switching=False
            # A pending initial read can finish, but can no longer publish its project.
        if self._project_switching:self._close_after_project=True;event.ignore();return
        if self._closing:
            if self.idle():self.release_renderers();event.accept();self.shutdownCompleted.emit()
            else:event.ignore()
            return
        if self._exit_saving:event.ignore();return
        performance=getattr(self,'_live_performance',None)
        if performance is not None and performance.is_recording():
            performance.stop()
        if performance is not None and performance.saving:
            self.footer.setText('Сохраняется профиль производительности.');event.ignore();return
        if any(page.busy() for page in self.native_modes.values()) or self.molecule.busy() or self.photophysics.busy() or self.crystal.busy() or self.surface.busy():
            self.footer.setText('Дождитесь передачи группы серверу перед закрытием приложения.');event.ignore();return
        if not self._skip_project_prompt and not self.plot_workspace.allow_leave(self.close):event.ignore();return
        if not self._skip_project_prompt:
            doc=self.project_snapshot()
            if (self.project_change_key(doc)!=self._saved_project_key or
                self.molecule.store.temporary and any(editor.path and Path(editor.path).is_relative_to(self.molecule.store.root) for editor in self.plot_workspace.editors)):
                buttons=QMessageBox.StandardButton
                box=QMessageBox(self);box.setWindowTitle('Несохранённый проект');box.setIcon(QMessageBox.Icon.Question)
                box.setText('Сохранить изменения в проекте перед выходом?')
                box.setStandardButtons(buttons.Save|buttons.Discard|buttons.Cancel);box.setDefaultButton(buttons.Save)
                for role,label in ((buttons.Save,'Сохранить'),(buttons.Discard,'Не сохранять'),(buttons.Cancel,'Отмена')):
                    box.button(role).setText(label)
                choice=box.exec()
                if choice==buttons.Save:
                    event.ignore()
                    if self.molecule.store.temporary:
                        self._exit_save_as=True
                        if not self.save_project():self._exit_save_as=False
                    else:
                        self.autosave_timer.stop();self._exit_saving=True;self.centralWidget().setEnabled(False)
                        self.project_session.save(self.molecule.store,self.project_snapshot(),True,kind='exit-save')
                    return
                if choice!=buttons.Discard:event.ignore();return
        choice=getattr(self,'project_choice',None)
        if choice and isValid(choice):choice.finish()
        settings=getattr(self,'settings_dialog',None)
        if settings is not None and isValid(settings) and not settings.closed:settings.reject()
        self.project_menu.hide();self._closing=True;self.status_timer.stop();self.server_timer.stop();self.server_probe.close()
        if getattr(self,'maintenance',None):self.maintenance.close()
        self.autosave_timer.stop()
        store=self.molecule.store
        self.project_session.submit('exit-cleanup',lambda:clear_recovery(store))
        self.project_session.close()
        self.plot_workspace.shutdown()
        for studio in self.plot_windows:studio.close()
        for page in self.native_modes.values():page.shutdown()
        self.molecule.shutdown();self.polymer.shutdown();self.photophysics.shutdown();self.crystal.shutdown();self.surface.shutdown();self.geometry.job.close()
        for worker in (self.drawing.worker,self.drawing.canvas.analysis_worker,self.geometry.worker,self.geometry.viewport.worker):worker.close()
        if self.idle():self.release_renderers();event.accept();self.shutdownCompleted.emit()
        else:event.ignore();self.close_timer.start()
    def release_renderers(self):
        self.geometry.viewport.release_renderer();self.molecule.viewport.release_renderer();self.polymer.viewport.release_renderer();self.photophysics.preview.release_renderer()
    def startup_idle(self):
        from shiboken6 import isValid
        choice=getattr(self,'project_choice',None)
        return choice is None or not isValid(choice) or choice.worker.idle()
    def idle(self):
        settings=getattr(self,'settings_dialog',None)
        return (settings is None or not isValid(settings) or settings.idle()) and self.startup_idle() and (not getattr(self,'maintenance',None) or self.maintenance.idle()) and all(page.idle() for page in self.native_modes.values()) and self.server_probe.idle() and self.drawing.worker.idle() and self.drawing.canvas.analysis_worker.idle() and self.geometry.idle() and self.molecule.idle() and self.polymer.idle() and self.photophysics.idle() and self.crystal.idle() and self.surface.idle() and self.project_session.idle() and self.plot_workspace.idle() and all(studio.idle() for studio in self.plot_windows)
    def finish_close(self):
        if self.idle():self.close_timer.stop();self.close()
