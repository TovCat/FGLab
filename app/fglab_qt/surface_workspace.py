from .workbench_splitter import WorkbenchSplitter
from .file_dialogs import get_open_file_name
from .geometry_imports import GeometryCombo,command_row
"""Qt host for the original Surface / Guest / Potential workflows."""
from dataclasses import fields,asdict
from pathlib import Path
from types import SimpleNamespace
import copy
import numpy as np
from PySide6.QtCore import Qt,QTimer,Signal,QFileSystemWatcher
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QBoxLayout, QFormLayout, QGroupBox, QLabel, QLineEdit, QComboBox, QPushButton, QToolButton, QSplitter, QStackedWidget, QFileDialog, QCheckBox, QDialog
from fglab_qt.message_boxes import MessageBox as QMessageBox
from fglab_core.models import Settings,integer_value,HARTREE_V
from fglab_core.docking import DockingState,Pose,find_bonds,write_xyz
from fglab_core.sources import SOURCE_LABELS
from .workers import LatestWorker
from .wizard_forms import variables,scroll_page
from .surface_viewport import SurfaceViewport
from .surface_compute import SurfaceCache,docking_scene,cell_outlines,potential_scene,read_potential,check
from .original_surface import DOCK_DEFAULTS,GEOMETRY,OriginalGuestGestures
from .server_jobs import ServerJobs
from .icons import icon
from .surface_studio import SurfaceScenarios,TITLES,energy_kind

class SurfaceWorkspace(SurfaceScenarios,OriginalGuestGestures,QWidget):
    changed=Signal()
    framePrepared=Signal()
    statusChanged=Signal(str)
    routeRequested=Signal(str)
    def __init__(self,parent=None,preferences=None):
        super().__init__(parent);self.preferences=dict(preferences or {});self.store=None;self.project_document=lambda:{};self.app=SimpleNamespace(busy=False);self.values=Settings().to_dict();self.dock_values=copy.deepcopy(DOCK_DEFAULTS);self.state=DockingState(repeats_1=1,repeats_2=1);self.selected=[];self.crystal=None;self.molecules=[];self.guest_index=0;self.guest_bonds=np.empty((0,2),int);self.view='surface';self.cache=SurfaceCache();self.tiled=None;self.tree=None;self.ready=True;self.source_id='';self.variant_id='';self.result_revision='';self.view_revision=0;self.revision=0;self._sync=False;self._closed=False;self._suspended=False;self._signature=None;self._potential_signature=None;self._loaded_dock=None;self._cameras={};self._seen={};self.dialogs=[];self.folder=None;self.data=None;self.stored_identity=None;self.potential_relief=False;self.potential_gain=1.;self.potential_alpha=.65;self.map_values={'m':'1','n':'1','nx':'100','ny':'100','units':'В','cells':True,'inside_cells':False};self._restored={};self._source_record=None
        self.map_worker=LatestWorker(self);self.geometry_worker=LatestWorker(self);self.guest_worker=LatestWorker(self);self.potential_worker=LatestWorker(self);self.loader=LatestWorker(self);self.catalog_worker=LatestWorker(self);self.writer=LatestWorker(self);self.launcher=LatestWorker(self);self.dock_worker=LatestWorker(self);self.history_worker=LatestWorker(self);self.history_worker.ready.connect(self.history_ready);self._dock_pending=None;self._scene_failure=None;self.workers=(self.map_worker,self.geometry_worker,self.guest_worker,self.potential_worker,self.loader,self.catalog_worker,self.writer,self.launcher,self.dock_worker,self.history_worker)
        self.dock_worker.ready.connect(self.dock_ready);self.dock_worker.failed.connect(self.dock_failed)
        for worker in self.workers:
            if worker is not self.dock_worker:worker.failed.connect(self.failure)
        self.map_worker.ready.connect(self.map_ready);self.geometry_worker.ready.connect(self.surface_ready);self.guest_worker.ready.connect(self.guest_ready);self.potential_worker.ready.connect(self.potential_ready);self.loader.ready.connect(self.loaded);self.catalog_worker.ready.connect(self.catalog_ready);self.launcher.ready.connect(self.launch_ready)
        self.server=ServerJobs(self);self.server.submitted.connect(self.submitted);self.server.delivered.connect(lambda job:self.refresh_catalog());self.server.failed.connect(self.failure);self.server.similar.connect(self.confirm_similar);self.server.statusChanged.connect(self.server_updated)
        self.geometry_timer=QTimer(self);self.geometry_timer.setSingleShot(True);self.geometry_timer.setInterval(65);self.geometry_timer.timeout.connect(self.load_surface);self.draw_timer=QTimer(self);self.draw_timer.setSingleShot(True);self.draw_timer.setInterval(16);self.draw_timer.timeout.connect(self.update_pose);self.potential_timer=QTimer(self);self.potential_timer.setSingleShot(True);self.potential_timer.setInterval(120);self.potential_timer.timeout.connect(self.refresh_potential)
        self.watcher=QFileSystemWatcher(self);self.watcher.fileChanged.connect(lambda _:self.schedule_surface())
        root=QVBoxLayout(self);root.setContentsMargins(6,0,6,0);root.setSpacing(4);self.context=QLabel();self.context.setWordWrap(True);root.addWidget(self.context)
        self.surface_row=QBoxLayout(QBoxLayout.Direction.LeftToRight);self.surface_row.setSpacing(5);root.addLayout(self.surface_row,1)
        self.left=QWidget();left=QVBoxLayout(self.left);left.setContentsMargins(0,0,0,0);self.scroll,self.controls=scroll_page();left.addWidget(self.scroll,1);self.controls.layout().setContentsMargins(6,6,6,6);self.controls.layout().setSpacing(7);self.left.setMinimumWidth(0)
        self.build_controls();self.right=QWidget();self.right.setObjectName("surfaceWorkCard");right=QVBoxLayout(self.right);right.setContentsMargins(1,1,1,1);right.setSpacing(3);self.map_header=QWidget();self.build_map_header();self.panes=WorkbenchSplitter((580,420));self.view3d=SurfaceViewport(self);self.viewport=self.view3d;self.preview=self.view3d;self._default_fit=self.view3d.fit_scene;self.view3d.fit_scene=lambda:self._default_fit() if self.view in ('potential','energy') else self.fit_view();self.view3d.framePrepared.connect(self.frame_ready);self.view3d.cameraChanged.connect(self.camera_changed);self.view3d.failed.connect(self.failure);self.view3d.input.on_drag=self.move_guest_pixels;self.view3d.input.on_rotate=self.rotate_guest_pixels;self.view3d.input.on_roll=self.roll_guest_pixels;self.view3d.drawing_requested=self.display_options;self.view3d.export_requested=self.export_png;self.view3d.exporter.failed.connect(self.failure);self.view3d.contextRequested.connect(self.context_menu);self.panes.addWidget(self.view3d)
        from matplotlib.figure import Figure
        from .plots import ScientificCanvas
        self.plot_stack=QStackedWidget();self.plot_views={}
        for key in ('docking','potential'):
            figure=Figure(figsize=(5,6),dpi=100,facecolor='white',layout='constrained');plot=ScientificCanvas(figure,self);axis=figure.add_subplot(111);axis.set_axis_off();plot.mpl_connect('draw_event',self.plot_prepared);self.plot_stack.addWidget(plot);self.plot_views[key]=(figure,plot,axis)
        self.plot_pages={k:v[1] for k,v in self.plot_views.items()};self.figure,self.plot,self.axis=self.plot_views['docking'];self.dock_canvas=self.plot;self.dock_axis=self.axis;self._plot_pending=False;self.panes.addWidget(self.plot_stack);self.build_result_actions();self.init_surface_work(right);self.surface_row.addWidget(self.right,1);self.surface_row.addWidget(self.inspector);self.panes.setChildrenCollapsible(False);self.panes.setSizes([580,420])
        self.plot.mpl_connect('button_press_event',self.on_press);self.plot.mpl_connect('motion_notify_event',self.on_motion);self.plot.mpl_connect('button_release_event',self.on_release);self.plot.mpl_connect('scroll_event',self.on_scroll);self.drag=None;self.pan_origin=None;self._guest_background=None;self._guest_artists=[];self.guest_box=None;self.map_plot=None
        self.plot_views['potential'][1].mpl_connect('button_press_event',self.pick_esp_point)
        status_row=QHBoxLayout();self.status=QLabel();self.status.setTextFormat(Qt.TextFormat.PlainText);self.status.setWordWrap(True);status_row.addWidget(self.status,1)
        self._status_error=None;self.status_details=QPushButton('Подробности…');self.status_details.hide();self.status_details.clicked.connect(self.show_status_details)
        status_row.addWidget(self.status_details);root.addLayout(status_row)
        from .energy_workspace import EnergyWorkspace
        self.energy=EnergyWorkspace(self);self.plot_views['energy']=(self.energy.figure,self.energy.canvas,self.energy.axis);self.plot_pages['energy']=self.energy.result_page;self.plot_stack.addWidget(self.energy.result_page);self.controls.layout().insertWidget(self.controls.layout().count()-1,self.energy.controls);self.left.layout().addWidget(self.energy.actions)
        self.init_scenarios(root);self.build_surface_inspector()
        for worker in (self.launcher,self.energy.submitter,self.server.sender):
            worker.settled.connect(self.update_launch_state)
        for worker in (self.guest_worker,self.dock_worker,self.potential_worker,self.map_worker,self.energy.loader,self.energy.renderer):worker.settled.connect(lambda:QTimer.singleShot(0,self,self.frame_ready))
        self.set_theme(__import__('fglab_core.gui_themes',fromlist=['palette']).palette(self.preferences));self._show_view('surface');self.sync_scenario_controls();self.sync_pose()
    @property
    def camera(self):return self.view3d.camera
    @property
    def surface_xyz(self):return self.tiled[1] if self.tiled is not None else np.empty((0,3))
    @property
    def guest_xyz(self):return self.state.pose.transformed(self.state.molecule) if self.visible_guest() else np.empty((0,3))
    @property
    def outlines(self):return cell_outlines(self.state.surface,self.repeats()) if self.state.surface is not None else []
    @property
    def render_backend(self):return self.view3d.backend
    def viewport_size(self):return self.view3d.width(),self.view3d.height()
    def redraw(self):self.view3d.prepare()
    def focus_view(self):
        (self.view3d if self.view3d.isVisible() else self.plot).setFocus()
    def update_repeat_labels(self):
        face=self.values['surface'];axes=face if face in ('ab','ac','bc') else ('t₁','t₂')
        for label,axis in zip(self.repeat_labels,axes):label.setText(axis)
        saved=self.data.summary.get('settings',{}).get('surface',face) if self.data is not None else face;axes=saved if saved in ('ab','ac','bc') else ('t₁','t₂')
        for label,axis in zip(self.map_repeat_labels,axes):label.setText('Повторы '+axis)
    def set_status(self,text,*,error=None):
        self._status_error=error
        self.status_details.setVisible(error is not None)
        self.status.setText(str(text));self.statusChanged.emit(str(text))
    def show_status_details(self):
        if self._status_error is None:return
        box=QMessageBox(self)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        box.setWindowTitle('Поверхность · Ошибка')
        box.setIcon(QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(self.status.text())
        box.setDetailedText(str(self._status_error))
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.open()
    def clear_scene_failure(self):
        if self._scene_failure and (self._status_error is self._scene_failure or self.status.text()==str(self._scene_failure)):self.set_status('')
        self._scene_failure=None
    def failure(self,error):
        if not self.server.submission_pending:self._submitting_scenario=None
        if getattr(error,'budget',None):self._scene_failure=error
        if isinstance(error,PermissionError) or getattr(error,'winerror',None)==5:
            self.set_status('Нет доступа к файлу проекта. Проверьте, открыт ли он в другой программе, и доступ к папке.',error=error)
        elif isinstance(error,OSError):
            self.set_status('Не удалось прочитать или записать файл проекта.',error=error)
        else:self.set_status(str(error))
        self.update_launch_state()
    def group(self,title):
        widget=QGroupBox(title);self.controls.layout().addWidget(widget);form=QFormLayout(widget);form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);return widget,form
    def entry(self,form,label,key,choices=None,dock=False):
        values=self.dock_values if dock else self.values;field=QComboBox() if choices else QLineEdit()
        if choices:
            for value,title in choices.items() if isinstance(choices,dict) else ((v,v) for v in choices):field.addItem(str(title),str(value))
            field.setProperty('surfaceChoice',True)
            field.setCurrentIndex(field.findData(str(values[key])))
            field.currentIndexChanged.connect(lambda i:self.set_value(key,field.itemData(i),dock) if i>=0 else None)
            field.currentTextChanged.connect(field.setToolTip)
        else:field.setText(str(values[key]));field.textEdited.connect(lambda v:self.set_value(key,v,dock))
        form.addRow(label,field);self.fields[key]=field;return field
    def build_controls(self):
        self.fields={};self.source_group,form=self.group('Геометрия подложки');self.source=GeometryCombo();self.source.setMinimumContentsLength(10);self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.source.activated.connect(self.choose_source);host=QWidget();row=QHBoxLayout(host);row.setContentsMargins(0,0,0,0);row.addWidget(self.source,1);self.import_button=QToolButton();self.import_button.clicked.connect(self.import_cif);row.addWidget(self.import_button);self.host_label=QLabel('Кристалл');form.addRow(self.host_label,host);self.host_row=host;self.guest=GeometryCombo();self.guest.setMinimumContentsLength(8);self.guest.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.guest.activated.connect(self.choose_guest);g=QWidget();row=QHBoxLayout(g);row.setContentsMargins(0,0,0,0);row.addWidget(self.guest,1);self.import_guest_button=QToolButton();self.import_guest_button.clicked.connect(self.import_guest);row.addWidget(self.import_guest_button);self.guest_label=QLabel('Гость');self.guest_row=g
        self.surface_group=self.source_group;self.entry(form,'Плоскость','surface',{'ab':'ab · (001)','ac':'ac · (010)','bc':'bc · (100)','hkl':'По индексам Миллера'});self.miller=QWidget();m=QHBoxLayout(self.miller);m.setContentsMargins(0,0,0,0)
        for key in ('h','k','l'):
            m.addWidget(QLabel(key));field=QLineEdit(str(self.values[key]));field.setMinimumWidth(28);m.addWidget(field,1);field.textEdited.connect(lambda value,k=key:self.set_value(k,value));self.fields[key]=field
        form.addRow(self.miller);self.entry(form,'Нормаль','side',{'1':'+n','-1':'−n'});self.entry(form,'Слоёв','layers');self.cut_form=form;self.cut_more=QPushButton('Срез и CIF');self.cut_more.setCheckable(True);form.addRow(self.cut_more);self.cut_more.toggled.connect(lambda _:self.update_termination());self.entry(form,'Блок CIF','block');self.entry(form,'Срез','termination_mode',{'auto':'Автоматически','manual':'Ручное смещение'});self.entry(form,'Смещение среза','termination');self.fields['termination_mode'].currentTextChanged.connect(lambda _:self.update_termination());r=QWidget();row=QHBoxLayout(r);row.setContentsMargins(0,0,0,0);self.repeat_labels=[]
        for key,title in [('m','a'),('n','b')]:
            label=QLabel(title);self.repeat_labels.append(label);row.addWidget(label);entry=QLineEdit(self.dock_values[key]);entry.setMinimumWidth(40);row.addWidget(entry,1);entry.textEdited.connect(lambda v,k=key:self.set_value(k,v,True));self.fields[key]=entry
        form.addRow('Повторы',r);states=QPushButton('Заряд и спин молекул…');states.clicked.connect(self.edit_states);form.addRow(states)
        self.guest_group,guest_form=self.group('Гость и положение');guest_form.addRow(self.guest_label,self.guest_row)
        self.pose_group=QGroupBox('Положение гостя');guest_form.addRow(self.pose_group)
        form=QFormLayout(self.pose_group);form.setContentsMargins(6,8,6,5);form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.pose_fields={}
        for label,key in [('X, Å','x_a'),('Y, Å','y_a'),('Зазор, Å','gap_a')]:
            row=QHBoxLayout();entry=QLineEdit();row.addWidget(entry,1);self.pose_fields[key]=entry;entry.editingFinished.connect(lambda k=key:self.change_pose(k,self.pose_fields[k].text()))
            for direction,title in [(-1,'−'),(1,'+')]:
                b=QPushButton(title);b.setFixedWidth(29);b.clicked.connect(lambda checked=False,k=key,d=direction:self.nudge(k,d));row.addWidget(b)
            form.addRow(label,row)
        row=QHBoxLayout();step=QLineEdit(self.dock_values['move_step']);self.fields['move_step']=step;step.textEdited.connect(lambda value:self.set_value('move_step',value,True));self.rotation_button=QPushButton('Ползунки…');self.rotation_button.clicked.connect(self.rotation_options);row.addWidget(step,1);row.addWidget(self.rotation_button);form.addRow('Шаг, Å',row);row=QHBoxLayout()
        for title,callback in [('В центр',self.center),('К (0,0)',self.to_origin)]:button=QPushButton(title);button.clicked.connect(callback);row.addWidget(button)
        form.addRow(row)
        self.orientation_toggle=QPushButton('Ориентация и шаг');self.orientation_toggle.setCheckable(True);form.addRow(self.orientation_toggle)
        self.orientation=QWidget();angle_form=QFormLayout(self.orientation);angle_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        angle_form.setContentsMargins(0,0,0,0);form.addRow(self.orientation);self.orientation.hide()
        self.orientation_toggle.toggled.connect(self.orientation.setVisible)
        for axis,key in zip('XYZ',('rx_deg','ry_deg','rz_deg')):
            entry=QLineEdit();entry.setMinimumWidth(0);self.pose_fields[key]=entry
            entry.editingFinished.connect(lambda k=key:self.change_pose(k,self.pose_fields[k].text()))
            line=QHBoxLayout();line.addWidget(entry,1)
            for direction,title in [(-1,'−'),(1,'+')]:
                button=QPushButton(title);button.setFixedWidth(29)
                button.clicked.connect(lambda checked=False,k=key,d=direction:self.nudge(k,d));line.addWidget(button)
            angle_form.addRow(axis+', °',line)
        self.entry(angle_form,'Шаг, °','angle_step',dock=True)
        reset=QPushButton('Сбросить углы');reset.clicked.connect(self.reset_rotation);angle_form.addRow(reset)
        self.theory_group,form=self.group('Расчёт ESP');from fglab_core.catalog import FUNCTIONALS,BASES
        for title,key,choices in [('Функционал','functional',FUNCTIONALS),('Базис','basis',BASES)]:
            field=QComboBox();field.setEditable(True);field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);field.setMinimumContentsLength(10);field.addItems(list(choices));field.setCurrentText(str(self.values[key]));field.currentTextChanged.connect(lambda v,k=key:self.set_value(k,v));form.addRow(title,field);self.fields[key]=field
        self.source_type=QComboBox()
        for key,label in SOURCE_LABELS.items():self.source_type.addItem(label,key)
        self.source_type.currentIndexChanged.connect(lambda index:self.set_value('mode',self.source_type.itemData(index)));form.addRow('Источник ESP',self.source_type);self.source_type.currentTextChanged.connect(self.source_type.setToolTip);self.states_button=QPushButton('Заряд и спин молекул');self.states_button.clicked.connect(self.edit_states);form.addRow(self.states_button)
        self.plane_group=self.theory_group
        for label,key in [('Высота ESP, Å','distance_a'),('Точек по X','nx'),('Точек по Y','ny')]:self.entry(form,label,key)
        self.geometry_button=QPushButton('Геометрия поверхности…');self.geometry_button.clicked.connect(lambda:self.routeRequested.emit('surface'));self.controls.layout().insertWidget(0,self.geometry_button);self.controls.layout().addStretch();self.actions=QWidget();row=QHBoxLayout(self.actions);row.setContentsMargins(4,4,4,4);self.precision_button=QPushButton('Точность и SCF…');self.precision_button.clicked.connect(self.precision_options);self.calculate_button=QPushButton('Рассчитать ESP');self.calculate_button.setProperty('transferRole','primary');self.calculate_button.clicked.connect(self.start);row.addWidget(self.precision_button);row.addWidget(self.calculate_button,1);self.left.layout().addWidget(self.actions)
    def build_map_header(self):
        from .wrap_layout import WrapLayout
        row=WrapLayout(self.map_header);self.map_fields={};self.map_repeat_labels=[];self.map_open=QToolButton();self.map_open.clicked.connect(self.choose_result);row.addWidget(self.map_open)
        for key,title in [('m','Повторы a'),('n','Повторы b')]:
            group=QWidget();fields_row=QHBoxLayout(group);fields_row.setContentsMargins(0,0,0,0);row.addWidget(group);label=QLabel(title);self.map_repeat_labels.append(label);fields_row.addWidget(label);field=QLineEdit('1');field.setFixedWidth(52);field.editingFinished.connect(lambda k=key:self.set_map_repeat(k,self.map_fields[k].text()));fields_row.addWidget(field);self.map_fields[key]=field
        self.units=QComboBox();self.units.addItems(['В','а.е.']);self.units.currentTextChanged.connect(lambda v:self.set_map('units',v));row.addWidget(self.units);self.cells=QCheckBox('Границы ячеек');self.cells.setChecked(True);self.cells.toggled.connect(lambda v:self.set_map('cells',v));row.addWidget(self.cells);self.inside=QCheckBox('Только внутри ячеек');self.inside.toggled.connect(lambda v:self.set_map('inside_cells',v));row.addWidget(self.inside)
    def set_theme(self,p):
        self.context.setStyleSheet(f"font-weight:650; background:{p['toolbar']};color:{p['ink']};")
        self.style_surface_work(p);self.panes.set_theme(p)
        ink=self.inspector._studio_combo_colors['ink']
        for button,title in [(self.import_button,'Импортировать CIF'),(self.import_guest_button,'Импортировать гостя'),(self.map_open,'Открыть сохранённую карту ESP')]:
            button.setIcon(icon('open',ink,20,self.devicePixelRatioF()));button.setToolTip(title);button.setAccessibleName(title)
        if hasattr(self,'view3d'):self.view3d.toolbar.set_theme(p)
    def update_termination(self):
        expanded=self.cut_more.isChecked();hkl=self.values['surface']=='hkl'
        self.cut_form.setRowVisible(self.fields['block'],expanded)
        for k in ('termination_mode','termination'):self.cut_form.setRowVisible(self.fields[k],expanded and hkl)
        self.fields['termination'].setEnabled(hkl and self.values['termination_mode']=='manual')
    def set_value(self,key,value,dock=False):
        if self._sync:return
        (self.dock_values if dock else self.values)[key]=value
        if key in ('cif','block'):self.clear_guest()
        if key=='surface':self.update_termination()
        if key=='mode':
            for dialog in self.dialogs:
                if hasattr(dialog,'rebuild') and dialog.isVisible():dialog.rebuild()
        if key in ('functional','basis'):self.sync_method_basis()
        if dock and key not in ('m','n'):self.changed.emit();return
        if key in set(GEOMETRY.values())|{'block','bond_scale','termination_mode'} or dock:self.schedule_surface()
        elif key=='distance_a':
            self.schedule_potential()
            if self.scenario=='esp' and self.section!='result':self.schedule_draw()
        self.changed.emit();self.update_context();self.update_plan()
    def sync_method_basis(self):
        from fglab_core.orca_input import identity
        try:composite=bool(identity(self.values).get('composite'))
        except ValueError:composite=False
        field=self.fields['basis'];self._sync=True;field.setEnabled(not composite);field.setCurrentText('(задано методом)' if composite else str(self.values['basis']));self._sync=False
    def settings(self,geometry_only=False,overrides=None):
        values=Settings().to_dict();keys=set(GEOMETRY.values())|{'block','bond_scale','termination_mode'} if geometry_only else set(values)
        source=self.values if overrides is None else overrides
        for f in fields(Settings):
            if f.name not in keys:continue
            raw=source.get(f.name,values[f.name])
            if f.type is int:values[f.name]=integer_value(raw,f.name)
            elif f.type is float:values[f.name]=float(str(raw).replace(',','.'))
            else:values[f.name]=copy.deepcopy(raw)
        values['output']=str(self.store.root/'results') if self.store else values['output'];return Settings(**values)
    def repeats(self):return tuple(integer_value(self.dock_values[k],k) for k in ('m','n'))
    def schedule_surface(self):
        if self._sync or self._suspended or self._closed:return
        if hasattr(self,'_scenario_runtime'):self._scenario_runtime.pop(self.scenario,None)
        if getattr(self,'startup_owner',None) and self.startup_owner.defer_startup_data('surface.geometry',self.schedule_surface):return
        self.geometry_worker.cancel();self._signature=None;self._surface_valid=False;self.update_launch_state();self.geometry_timer.start();self.schedule_potential();self.miller.setVisible(self.values['surface']=='hkl');self.update_repeat_labels();self.view3d.toolbar.buttons['render'].setEnabled(self.view in ('potential','energy'))
    def ensure_surface(self):
        if self.geometry_timer.isActive() or not self.geometry_worker.idle() or not getattr(self,'_surface_valid',False) or self.state.surface is None:raise ValueError('Поверхность перестраивается либо параметры ещё не заполнены. Дождитесь готовой геометрии.')
    def load_surface(self):
        if self._suspended or not self.store:return
        try:
            if not self.values['cif']:
                self.state.surface=None;self.crystal=None;self.tiled=None;self.tree=None;self.selected=[]
                self.build_docking();self.update_context();self.update_launch_state();return
            settings=self.settings(True);repeats=self.repeats()
            if settings.surface=='hkl' and not any((settings.h,settings.k,settings.l)):raise ValueError('Индексы hkl не могут быть все нулевыми.')
            source=Path(settings.cif)
            if not source.is_file() and self.state.surface is not None:
                saved=self.state.surface
                expected=(settings.cif,settings.surface,settings.side,settings.layers,settings.termination,tuple((settings.h,settings.k,settings.l)) if settings.surface=='hkl' else tuple(saved.hkl))
                actual=(saved.source,saved.face,saved.side,saved.layers,saved.termination,tuple(saved.hkl))
                if expected!=actual:raise ValueError('Исходный CIF недоступен; сохранённая поверхность не соответствует новым параметрам.')
                key=(self.store.identity,'snapshot',repr(expected),repeats);self._signature=key;snapshot=copy.deepcopy(saved)
                def work(cancel):
                    from scipy.spatial import cKDTree
                    check(cancel);tiled=snapshot.tiled(*repeats);check(cancel);return key,(snapshot,None,tiled,cKDTree(tiled[1]))
            else:
                stamp=source.stat();key=(self.store.identity,settings.cif,stamp.st_mtime_ns,stamp.st_size,settings.surface,settings.h,settings.k,settings.l,settings.side,settings.layers,settings.termination,settings.termination_mode,settings.bond_scale,settings.block,repeats);self._signature=key;cache=self.cache
                def work(cancel):return key,cache.docking(settings,repeats,cancel)
            self.geometry_worker.submit(work)
        except Exception as error:self.failure(error)
    def surface_ready(self,packet):
        key,data=packet
        if self._closed or self._suspended or key!=self._signature or not self.store or key[0]!=self.store.identity:return
        self.clear_scene_failure()
        surface,crystal,tiled,tree=data;old=self.state.surface;self.selected=getattr(self,'_restored_selection',[]) if getattr(self,'_restore_dock',False) else [];self.state.surface=surface;self._surface_valid=True;self.crystal=crystal;self.tiled=tiled;self.tree=tree;self.state.repeats_1,self.state.repeats_2=self.repeats();self.view3d.crystal_cell=crystal.cell@surface.frame if crystal is not None else None
        if old is None and self.state.molecule is not None and not self._restore_dock:self.state.center();self.sync_pose()
        if self.values['cif'] and self.values['cif'] not in self.watcher.files():self.watcher.addPath(self.values['cif'])
        if self.view in ('surface','position'):
            restoring=getattr(self,'_restore_dock',False)
            if restoring and 'docking' in self._cameras:self.camera.restore(self._cameras['docking'])
            self.build_docking(not restoring);self._restore_dock=False
        self.states_button.setEnabled(crystal is not None);self.update_launch_state();self.update_context();self.changed.emit()
    def visible_guest(self):return self.view=='position' and self.state is not None and self.state.molecule is not None
    def dock_key(self):
        return (self._signature,id(self.tiled),id(self.state.molecule) if self.visible_guest() else None,self.repeats())

    def build_docking(self,fit=False):
        if self.view in ('potential','energy'):return
        if not getattr(self,'_surface_valid',False) or self.state.surface is None or self.tiled is None:
            self.dock_worker.cancel();self._dock_pending=None;self._dock_document_key=None;self._dock_document=None
            self._plot_pending=True;self._dock_plot_key=None;self._guest_artists=[];self.guest_box=None;self._guest_background=None
            self.clear_plot('docking');self.view3d.clear();return
        signature=self.dock_key()
        if signature==getattr(self,'_dock_document_key',None):
            self.apply_dock_document(fit)
            return
        if signature==self._dock_pending:
            self._dock_fit|=fit
            return
        self._plot_pending=True;self._dock_pending=signature;self._dock_fit=fit
        surface,tiled,guest=self.state.surface,self.tiled,self.state.molecule if self.visible_guest() else None
        pose=Pose(**asdict(self.state.pose));bonds=self.guest_bonds;repeats=self.repeats()
        def build(cancel):
            from .ui_metrics import span
            with span('qt_data_operation','surface.docking_document'):
                check(cancel)
                document=docking_scene(surface,tiled,guest,pose,bonds);document['outlines']=cell_outlines(surface,repeats)
                check(cancel)
            return signature,document
        self.dock_worker.submit(build)

    def dock_ready(self,packet):
        signature,document=packet
        if self._closed or self._suspended or signature!=self._dock_pending:return
        self._dock_pending=None
        if self.view not in ('surface','position') or signature!=self.dock_key():return
        self._dock_document_key=signature;self._dock_document=document;self.clear_scene_failure()
        self.apply_dock_document(self._dock_fit)

    def dock_failed(self,error):
        self._dock_pending=None
        if self.view not in ('surface','position'):return
        self._scene_failure=error;self.failure(error);self._plot_pending=True
        self.view3d.clear();self.clear_plot('docking')

    def apply_dock_document(self,fit):
        self._plot_pending=True
        document=dict(self._dock_document)
        if self.scenario=='esp' and self.section!='result' and document.get('outlines'):
            try:height=float(str(self.values['distance_a']).replace(',','.'))
            except ValueError:height=None
            if height is not None and np.isfinite(height) and height>0:
                # In this coordinate frame the physical outer reference is z=0 for all cuts.
                border=document['outlines'][0][0].copy();border[:,2]=height
                document['outlines']=[*document['outlines'],(border,'#946b23')]
        if self.visible_guest():document['guest']=(self.state.molecule.elements,self.state.pose.transformed(self.state.molecule),self.guest_bonds)
        nh=len(self.tiled[0]);document.update(host_selected=[i for i in self.selected if i<nh],selected=[i-nh for i in self.selected if self.visible_guest() and nh<=i<nh+len(document['guest'][0])])
        self.view3d.bind_document(document,False);self.draw_docking(fit)
        if fit:self.fit_view()
        self.view_revision+=1
    def schedule_draw(self):
        if not self.draw_timer.isActive():self.draw_timer.start()
    def update_pose(self):
        if self.view in ('position','surface'):self.build_docking(False)
        self.changed.emit();self.update_context()
    def sync_pose(self):
        self._sync=True
        for key,field in self.pose_fields.items():field.setText(f'{getattr(self.state.pose,key):.15g}')
        self._sync=False
        for dialog in self.dialogs:
            if hasattr(dialog,'sync') and dialog.isVisible():dialog.sync()
    def change_pose(self,key,value):
        if self._sync:return
        try:
            from fglab_core.pose_rotation import keep_center
            previous=self.state.pose;values=asdict(previous);values[key]=float(str(value).replace(',','.'));proposed=Pose(**values).validate()
            if self.state.molecule is not None and key.endswith('_deg'):proposed=keep_center(previous,proposed,self.state.molecule)
            self.state.pose=proposed;self.sync_pose();self.schedule_draw()
        except Exception as error:self.failure(error);self.sync_pose()
    def nudge(self,key,direction):
        try:self.change_pose(key,getattr(self.state.pose,key)+direction*float(str(self.dock_values['angle_step' if key.endswith('_deg') else 'move_step']).replace(',','.')))
        except Exception as error:self.failure(error)
    def center(self):self.state.center();self.sync_pose();self.schedule_draw()
    def to_origin(self):self.state.pose.x_a=self.state.pose.y_a=0.;self.sync_pose();self.schedule_draw()
    def reset_rotation(self):
        from fglab_core.pose_rotation import keep_center
        p=self.state.pose;new=Pose(p.x_a,p.y_a,p.gap_a)
        self.state.pose=keep_center(p,new,self.state.molecule) if self.state.molecule else new;self.sync_pose();self.schedule_draw()
    def camera_changed(self):self.changed.emit()
    def show_view(self,key):
        if key=='position':self.open_scenario('point','prepare')
        elif key=='potential':self.open_scenario('esp','result')
        elif key=='energy':self.open_scenario(self.scenario if self.scenario!='esp' else 'scan','result')
        elif key=='surface':self.open_scenario(self.scenario,'substrate')
        elif key in TITLES:self.open_scenario(key)
    def _show_view(self,key):
        if key not in ('surface','position','potential','energy'):return
        if key==getattr(self,'_shown_view',None):return
        initial=self._shown_view is None if hasattr(self,'_shown_view') else True
        self._shown_view=key
        previous=self.view
        if hasattr(self,'view3d'):
            oldgroup=previous if previous in ('potential','energy') else 'docking';newgroup=key if key in ('potential','energy') else 'docking'
            if not initial:self._cameras[oldgroup]=self.camera.snapshot()
            if oldgroup!=newgroup and newgroup in self._cameras:self.camera.restore(self._cameras[newgroup])
        self.view=key;self.clear_scene_failure()
        if key in ('energy','potential'):self.dock_worker.cancel();self._dock_pending=None
        if previous!=key:
            self.selected=[]
            if key=='potential' and self.data is None:self.view3d.clear()
        group=key if key in ('potential','energy') else 'docking'
        self.figure,self.plot,self.axis=self.plot_views[group];self.plot_stack.setCurrentWidget(self.plot_pages[group])
        self.miller.setVisible(self.values['surface']=='hkl');self.update_repeat_labels()
        self.energy.timer.stop()
        if key=='energy':self.potential_worker.cancel();self.potential_timer.stop();self.energy._displayed_key=None;self.energy.prepare()
        elif key=='potential':self.draw_potential();self.schedule_potential()
        else:self.potential_worker.cancel();self.potential_timer.stop();self.build_docking(False)
        self.update_context();self.view_revision+=1;self.changed.emit()
    def update_context(self):
        if self.section=='result':
            snapshot=self.substrate_snapshot();name=Path(str(snapshot.get('cif',''))).name
            summary=(self.data.summary if self.data is not None else {}) if self.scenario=='esp' else self.energy.summary
            if not summary:self.context.setText(TITLES[self.scenario]+' · Нет открытого результата');return
            facet=snapshot.get('surface','—')
            if facet=='hkl':facet=f"({snapshot.get('h','?')} {snapshot.get('k','?')} {snapshot.get('l','?')})"
            options=self.result_settings();height=options.get('distance_a')
            context=f"{name or 'Снимок подложки'} · {facet} · нормаль {snapshot.get('side','—')} · слоёв {snapshot.get('layers','—')}"
            if height is not None:context+=f" · высота ESP {height} Å"
            if summary.get('format')=='FGLab-interaction-result' and energy_kind(summary) is None:context+=' · в старой записи режим расчёта не указан'
            guest=(self.energy.result_snapshot.get('molecule') or {}).get('name') if self.scenario!='esp' else None
            self.context.setText(context+(' · '+guest if guest else ''));return
        name=Path(str(self.values['cif'])).name if self.values['cif'] else 'CIF не выбран';caption=f"{name} · {self.values['surface']} · нормаль {self.values['side']} · слоёв {self.values['layers']}"
        if self.view in ('position','energy') and self.energy.result_folder:
            saved=self.energy.result_snapshot;state=self.state
            if not saved.get('surface') or state.surface is None or saved['surface']!=state.surface.to_dict() or not getattr(self,'_surface_valid',False):caption+=' · энергия относится к другой геометрии'
            elif state.molecule is not None and saved.get('molecule')!=state.molecule.to_dict():caption+=' · энергия относится к другому гостю'
            elif any(abs(float(saved.get('pose',{}).get(k,getattr(state.pose,k)))-getattr(state.pose,k))>1e-9 for k in ('gap_a','rx_deg','ry_deg','rz_deg')):caption+=' · энергия относится к другому зазору / ориентации'
        if self.scenario!='esp' and self.state.molecule:caption+=' · '+self.state.molecule.name
        self.context.setText(caption)
    def refresh_catalog(self):
        if getattr(self,'startup_owner',None) and self.startup_owner.defer_startup_data('surface.catalog',self.refresh_catalog):return
        if not self.store:return
        store=self.store
        # Source selectors only consume input geometries. Enumerating results
        # here can rewrite lineage sidecars concurrently with other workspaces.
        def read(cancel):return store.identity,store.geometries()
        self.catalog_worker.submit(read)
    def catalog_ready(self,packet):
        identity,geometries=packet
        if not self.store or identity!=self.store.identity:return
        self.catalog=geometries;self._sync=True;self.source.clear();self.source.addItem('Выберите CIF',None);self.guest.clear();self.guest.addItem('(нет)',None)
        for row in geometries:
            if Path(row['path']).suffix.lower()=='.cif':self.source.addItem(row.get('label',Path(row['path']).name),row['path'])
            if Path(row['path']).suffix.lower() in ('.xyz','.cif','.fgeom','.mol','.mol2','.sdf'):
                if row['path']==self.dock_values['guest'] and self.molecules:
                    for i,molecule in enumerate(self.molecules):self.guest.addItem(Path(row['path']).stem+' · '+str(i+1)+' · '+molecule.name,(row['path'],i))
                else:self.guest.addItem(row.get('label',Path(row['path']).name),(row['path'],0))
        if self.dock_values['guest'] and self.guest_option_index(self.dock_values['guest'],self.guest_index)<0:
            for i,molecule in enumerate(self.molecules):self.guest.addItem(Path(self.dock_values['guest']).stem+' · '+str(i+1)+' · '+molecule.name,(self.dock_values['guest'],i))
        if self.values['cif'] and self.source.findData(self.values['cif'])<0:self.source.addItem(Path(self.values['cif']).name,self.values['cif'])
        self.source.setCurrentIndex(max(0,self.source.findData(self.values['cif'])));self.guest.setCurrentIndex(max(0,self.guest_option_index(self.dock_values['guest'],self.guest_index)));self._sync=False
    def choose_source(self,index):
        if command_row(self.source,index):return
        path=self.source.itemData(index)
        if not path:return
        self.values['cif']=path;self.values['block']='';self.values['molecular_states']=[];self.clear_guest();self.schedule_surface();self.changed.emit()
    def import_cif(self):
        path=get_open_file_name(self,'Кристалл','','CIF (*.cif)')[0]
        if path:self.import_file(path,'cif')
    def import_guest(self):
        path=get_open_file_name(self,'Молекула','','Геометрии (*.xyz *.cif *.fgeom *.mol *.mol2 *.sdf)')[0]
        if path:self.import_file(path,'guest')
    def import_file(self,path,kind):
        if not self.store:return
        store=self.store;scenario=self.scenario;self.loader.submit(lambda cancel:('import',store.identity,kind,str(store.import_input(path)),scenario))
    def guest_option_index(self,path,index):
        # QVariant stores tuples as Python objects; findData compares identity.
        return next((i for i in range(self.guest.count()) if self.guest.itemData(i)==(str(path),index)),-1)
    def choose_guest(self,index):
        if command_row(self.guest,index):return
        item=self.guest.itemData(index)
        if item is None:self.clear_guest();return
        path,number=item;self.load_guest(path,number)
    def load_guest(self,path,index=0,preserve=False):
        if not self.store:return
        identity=self.store.identity;snapshot=copy.deepcopy(self.state.molecule) if preserve else None
        def read(cancel):
            from fglab_core.docking import load_molecules
            try:molecules=load_molecules(path)
            except (OSError,ValueError,RuntimeError):
                if snapshot is None:raise
                molecules=[snapshot]
            check(cancel);return identity,str(path),index,molecules,preserve
        self.guest_worker.submit(read)
    def guest_ready(self,packet):
        identity,path,index,molecules=packet[:4];preserve=packet[4] if len(packet)>4 else False
        if not self.store or self.store.identity!=identity:return
        if not 0<=index<len(molecules):index=0
        self.molecules=molecules;self.guest_index=index;self.dock_values['guest']=path
        if not preserve:self.state.molecule=molecules[index];self.state.center()
        self.guest_bonds=find_bonds(self.state.molecule.elements,self.state.molecule.xyz);self.sync_pose();self._sync=True
        for i in reversed(range(self.guest.count())):
            data=self.guest.itemData(i)
            if data and data[0]==path:self.guest.removeItem(i)
        for i,molecule in enumerate(molecules):self.guest.addItem(Path(path).stem+' · '+str(i+1)+' · '+molecule.name,(path,i))
        self.guest.setCurrentIndex(self.guest_option_index(path,index));self._sync=False;self.build_docking(False);self.update_launch_state();self.update_context();self.changed.emit()
        if not preserve and self.section=='substrate' and self.scenario!='esp':self.open_scenario(self.scenario,'prepare')
    def clear_guest(self):
        self.guest_worker.cancel();self.state.molecule=None;self.molecules=[];self.guest_index=0;self.dock_values['guest']='';self.guest_bonds=np.empty((0,2),int);self.guest.setCurrentIndex(0);self.build_docking(False);self.update_launch_state();self.update_context();self.changed.emit()
    def rotation_options(self):return self.open_dialog('rotation',__import__('fglab_qt.surface_dialogs',fromlist=['RotationDialog']).RotationDialog)
    def precision_options(self):return self.open_dialog('precision',__import__('fglab_qt.surface_dialogs',fromlist=['PrecisionDialog']).PrecisionDialog)
    def edit_states(self):
        if self.crystal is not None:return self.open_dialog('states',__import__('fglab_qt.surface_dialogs',fromlist=['MolecularStatesDialog']).MolecularStatesDialog)
    def display_options(self):
        if self.view=='energy' and self.scenario!='point':return self.energy.display_options()
        if self.view=='potential':return self.open_dialog('potential-display',__import__('fglab_qt.surface_dialogs',fromlist=['PotentialDisplayDialog']).PotentialDisplayDialog)
        return self.view3d.show_drawing()
    def open_dialog(self,key,cls):
        old=next((d for d in self.dialogs if d.property('surfaceDialog')==key and d.isVisible()),None)
        if old:old.raise_();old.activateWindow();return old
        from .surface_dialogs import own_dialog
        dialog=cls(self);dialog.setProperty('surfaceDialog',key);return own_dialog(dialog,self.dialogs)
    def draw_docking(self,fit=False):
        if self.tiled is None:return
        from matplotlib.collections import LineCollection
        from matplotlib.patches import Rectangle
        from fglab_core.maps import draw_cell_grid
        from fglab_core.scene import PALETTE
        signature=(id(self.tiled),id(self.state.molecule) if self.visible_guest() else None,self.view)
        if signature==getattr(self,'_dock_plot_key',None) and self._guest_artists and self.visible_guest() and not fit:
            xyz=self.state.pose.transformed(self.state.molecule);points,lines,center=self._guest_artists;points.set_offsets(xyz[:,:2]);lines.set_segments(xyz[self.guest_bonds][...,:2]);center.set_data([self.state.pose.x_a],[self.state.pose.y_a]);low=xyz[:,:2].min(0)-.4;high=xyz[:,:2].max(0)+.4;self.guest_box.set_bounds(*low,*(high-low));self.guest_box.set_visible(self.drag is not None);self.draw_guest_overlay()
            if self._guest_background is not None:self._plot_pending=False;self.frame_ready()
            return
        self._dock_plot_key=signature;old=(self.axis.get_xlim(),self.axis.get_ylim()) if self._guest_artists and not fit else None
        self.axis.clear();self.axis.set_axis_on();self._guest_artists=[];self.guest_box=None;self._guest_background=None;elements,xyz,bonds=self.tiled;self.axis.scatter(xyz[:,0],xyz[:,1],c=[PALETTE.get(e,'#a174c2') for e in elements],s=[4 if e=='H' else 10 for e in elements],alpha=.85,edgecolors='#607e89',linewidths=.2)
        if len(bonds):self.axis.add_collection(LineCollection(xyz[bonds][...,:2],colors='#a5b6bd',linewidths=.7,alpha=.5))
        draw_cell_grid(self.axis,self.state.surface.lattice,*self.repeats(),color='#176e79',linewidth=.8,alpha=.6);self.axis.set(xlabel='X (Å)',ylabel='Y (Å)');self.axis.set_aspect('equal')
        if self.visible_guest():
            xyz=self.state.pose.transformed(self.state.molecule);palette={'C':'#253f54','H':'#f0f0eb','N':'#337ac5','O':'#d95d52','S':'#ddb740','F':'#54a368','Cl':'#54a368','Br':'#b17a56'};points=self.axis.scatter(xyz[:,0],xyz[:,1],c=[palette.get(e,'#a174c2') for e in self.state.molecule.elements],s=[45 if e=='H' else 110 for e in self.state.molecule.elements],edgecolors='#203c4b',linewidths=.7,zorder=5);lines=LineCollection(xyz[self.guest_bonds][...,:2],colors='#374e5b',linewidths=2.2,zorder=4);self.axis.add_collection(lines);center=self.axis.plot([self.state.pose.x_a],[self.state.pose.y_a],marker='+',color='#e4a63b',markersize=14,zorder=6)[0];self._guest_artists=[points,lines,center]
            for artist in self._guest_artists:artist.set_animated(True)
            low=xyz[:,:2].min(0)-.4;high=xyz[:,:2].max(0)+.4;self.guest_box=Rectangle(low,*(high-low),linewidth=1.2,edgecolor='#417f99',facecolor=(.3,.65,.8,.08),linestyle=(0,(3,3)),visible=self.drag is not None,zorder=7,animated=True);self.axis.add_patch(self.guest_box)
        if old:self.axis.set_xlim(old[0]);self.axis.set_ylim(old[1])
        self.plot.draw_idle()
    def prepare(self):
        self._plot_pending=self.plot.isVisibleTo(self)
        if self.view=='energy':self.energy.prepare()
        if self.view3d.isVisibleTo(self):
            if self.view3d.document is None:self.view3d.clear()
            else:self.view3d.prepare()
        need_background = self.view in ('surface','position') and self.guest_box is not None and self._guest_background is None
        if self._plot_pending and (need_background or not self.plot.has_current_raster()):self.plot.draw_idle()
        else:self._plot_pending=False;self.frame_ready()
    def plot_prepared(self,event):
        if event.canvas is self.plot:
            self._plot_pending=False
            if self.view in ('surface','position') and self.guest_box is not None:
                self._inside_plot_draw=True
                try:self.capture_guest_background(event)
                finally:self._inside_plot_draw=False
            self.frame_ready()
    def draw_guest_overlay(self):
        if self.guest_box is None or self.view not in ('surface','position'):return
        background=getattr(self,'_guest_background',None)
        if background is None:self.dock_canvas.draw_idle();return
        self.dock_canvas.restore_region(background)
        for artist in sorted(self._guest_artists+[self.guest_box],key=lambda a:a.get_zorder()):
            if artist.get_visible():self.dock_axis.draw_artist(artist)
        # QtAgg can emit draw_event inside paintEvent. Its pending paint will
        # read this buffer; a nested repaint here would corrupt the painter.
        if not getattr(self,'_inside_plot_draw',False):self.dock_canvas.blit(self.dock_axis.bbox)
    def frame_ready(self):
        if self._dock_pending is None and (not self.view3d.isVisibleTo(self) or self.view3d.document is not None and self.view3d.frame_key is not None and self.view3d.frame_key==self.view3d.pending) and (not self._plot_pending or not self.plot.isVisibleTo(self)) and (not self.plot.isVisibleTo(self) or self.map_worker.idle()) and (self.view!='energy' or not self.view3d.isVisibleTo(self) or self.energy.renderer.idle() and not self.energy.timer.isActive()):self.framePrepared.emit()
    def on_press(self,event):
        if self.control_down(event):return
        if event.button==1 and event.inaxes is self.axis and self.visible_guest() and self.guest_box is not None and event.xdata is not None:
            if self.guest_box.get_bbox().contains(event.xdata,event.ydata):self.drag=(event.xdata,event.ydata,self.state.pose.x_a,self.state.pose.y_a);self.guest_box.set_visible(True);self.draw_guest_overlay()
    def on_motion(self,event):
        if self.view=='position' and self.control_down(event) and event.inaxes is self.axis:
            if self.pan_origin is not None:
                for getter,setter,delta,span in ((self.axis.get_xlim,self.axis.set_xlim,event.x-self.pan_origin[0],self.axis.bbox.width),(self.axis.get_ylim,self.axis.set_ylim,event.y-self.pan_origin[1],self.axis.bbox.height)):
                    low,high=getter();offset=-delta*(high-low)/max(span,1);setter(low+offset,high+offset)
                self._guest_background=None;self.plot.draw_idle()
            self.pan_origin=(event.x,event.y);self.drag=None;return
        self.pan_origin=None
        if self.drag is None or event.inaxes is not self.axis or event.xdata is None:return
        x,y,px,py=self.drag;self.state.pose.x_a=px+event.xdata-x;self.state.pose.y_a=py+event.ydata-y;self.sync_pose();self.schedule_draw()
    def on_release(self,event):
        self.drag=None
        if self.guest_box is not None:self.guest_box.set_visible(False);self.draw_guest_overlay()
    @staticmethod
    def control_down(event):return any(key in str(getattr(event,'key','')).lower() for key in ('ctrl','control'))
    def on_scroll(self,event):
        if event.inaxes is not self.axis:return
        factor=.85 if event.button=='up' else 1/.85
        for getter,setter in [(self.axis.get_xlim,self.axis.set_xlim),(self.axis.get_ylim,self.axis.set_ylim)]:low,high=getter();center=(low+high)/2;half=(high-low)*factor/2;setter(center-half,center+half)
        self.plot.draw_idle()
    def schedule_potential(self):
        if getattr(self,'startup_owner',None) and self.startup_owner.defer_startup_data('surface.potential',self.schedule_potential):return
        if self._suspended or self._closed:return
        self.potential_worker.cancel();self._potential_signature=None
        if self.view=='potential' and self.view3d.isVisibleTo(self):self.potential_timer.start()
    def refresh_potential(self):
        if not self.store or self.view!='potential' or not self.view3d.isVisibleTo(self):return
        values=self._result_values if self.data is not None else self.values
        if not values.get('cif'):return
        try:
            settings=self.settings(overrides=values);repeats=tuple(integer_value(self.map_values[k],k) for k in ('m','n'));key=(self.store.identity,self.view_revision,object());self._potential_signature=key;data=self.data;stored=self.stored_identity;gain=self.potential_gain if self.potential_relief else 0.;alpha=self.potential_alpha;cache=self.cache
            self.potential_worker.submit(lambda cancel:(key,potential_scene(cache,settings,repeats,data,stored,gain,alpha,cancel)))
        except Exception as error:self.failure(error)
    def potential_ready(self,packet):
        key,result=packet
        if key!=self._potential_signature or self.view!='potential' or not self.store or self.store.identity!=key[0]:return
        document,crystal,slab,live,matches=result;self.live_identity=live;geometry_key=tuple(live['parameters'].get(k) for k in ('source_sha256','surface','h','k','l','side','layers','termination','distance_a'));fit=geometry_key!=getattr(self,'_potential_geometry',None);self._potential_geometry=geometry_key;self.view3d.crystal_cell=crystal.cell;restoring=getattr(self,'_restore_potential',False)
        if restoring and 'potential' in self._cameras:self.camera.restore(self._cameras['potential'])
        self.view3d.bind_document(document,fit and not restoring);self._restore_potential=False;self.states_button.setEnabled(True)
        if self.data is not None and not matches:self.set_status('Геометрические параметры поверхности изменены; для них пока нет показанного потенциала.')
        self.view_revision+=1
    def set_map(self,key,value):
        if self._sync:return
        self.map_values[key]=value;self.draw_potential();self.sync_result_summary(self.section=='result' and self.data is not None,True);self.changed.emit()
    def set_map_repeat(self,key,value):
        try:
            self.map_values[key]=str(integer_value(value,key))
            if self.data is not None:
                nx,ny=self.data.preserving_step(*(integer_value(self.map_values[k],k) for k in ('m','n')));self.map_values.update(nx=str(nx),ny=str(ny));parameters=tuple(integer_value(self.map_values[k],k) for k in ('m','n','nx','ny'));data=self.data;request=(self.store.identity,id(data),parameters);self._map_key=request
                self.map_worker.submit(lambda cancel:(request,data.expanded(*parameters)))
            self.schedule_potential();self.changed.emit()
        except Exception as error:self.failure(error)
    def map_ready(self,packet):
        key,current=packet
        if key!=getattr(self,'_map_key',None) or not self.store or key[0]!=self.store.identity:return
        self.current=current;self.draw_potential();self.changed.emit()
    def draw_potential(self):
        if self.view!='potential':return
        self._plot_pending=True
        if self.data is None:self.clear_plot('potential');return
        from .surface_map import SurfaceMapPlot
        if self.map_plot is None:self.map_plot=SurfaceMapPlot(self)
        self.map_plot.bind();self.map_plot.draw()
    def pick_esp_point(self,event):
        if self.view=='potential' and self.map_plot is not None and event.button==1:
            self.map_plot.pick(event.xdata,event.ydata) if event.inaxes is self.axis else self.map_plot.select(None)
    def clear_plot(self,key):
        figure,canvas,axis=self.plot_views[key]
        if key=='potential' and self.map_plot is not None:
            if self.map_plot.colorbar is not None:self.map_plot.colorbar.remove()
            self.map_plot=None
        axis.clear();axis.set_axis_off()
        for other in figure.axes:
            if other is not axis:other.set_visible(False)
        canvas.invalidate_frame();canvas.draw_idle()
    def choose_result(self):
        path=QFileDialog.getExistingDirectory(self,'Папка с potential.npz и summary.json')
        if path:self.load_result(path)
    def load_result(self,path,view=None,*,activate=True):
        if not self.store:return
        store=self.store
        view=copy.deepcopy(view);epoch=self._presentation_epoch;self.loader.submit(lambda cancel:('potential',store.identity,read_potential(store,path,cancel,view),view,epoch,activate))
    def loaded(self,packet):
        kind,identity,*rest=packet
        if not self.store or identity!=self.store.identity:return
        if kind=='import':
            target,path,*scenarios=rest;self.refresh_catalog()
            if scenarios and scenarios[0]!=self.scenario:return
            if target=='cif':self.values['cif']=path;self.values['block']='';self.values['molecular_states']=[];self.clear_guest();self.schedule_surface()
            else:self.load_guest(path)
            return
        (folder,data,stored,values,current),view,epoch,activate=rest
        if epoch!=self._presentation_epoch:return
        if activate:self.open_scenario('esp','result',load_saved=False)
        elif self.scenario!='esp':return
        self.map_worker.cancel();self._map_key=None;self.folder=folder;self.data=data;self.stored_identity=stored;self._result_values=values;self._saved_result=(str(folder),None)
        self.map_values.update(m=str(values.get('repeats_x',1)),n=str(values.get('repeats_y',1)),nx=str(len(data.x)),ny=str(len(data.y)));self.current=current
        self._pending_esp_xy=None
        if view:self.restore_map_view(view)
        self.clear_plot('potential');self.sync_fields();self.result_revision=str((folder/'potential.npz').stat().st_mtime_ns);self.variant_id=str(folder)
        self.refresh_catalog()
        if self.view=='potential':self.draw_potential();self.schedule_potential()
        if activate:self.routeRequested.emit('potential')
        self.sync_scenario_controls();self.update_context();self.changed.emit()
    def start(self):
        if not self.store or self.busy():return
        try:
            self.ensure_surface();settings=self.settings();settings.cores=int(self.preferences.get('cores',settings.cores));settings.memory_per_core_mb=float(self.preferences.get('memory_per_core_mb',settings.memory_per_core_mb));settings.validate();store=self.store;document=self.project_document();epoch=self._presentation_epoch;self.calculate_button.setEnabled(False)
            def prepare(cancel):
                from fglab_core.potential_cache import find_latest
                previous=find_latest(store,settings);check(cancel);return store.identity,settings.to_dict(),document,previous,epoch
            self.launcher.submit(prepare)
        except Exception as error:self.failure(error)
    def launch_ready(self,packet):
        identity,settings,document,previous,*epochs=packet
        if not self.store or identity!=self.store.identity:return
        if previous is not None and epochs and epochs[0]!=self._presentation_epoch:
            self.calculate_button.setEnabled(True);self.set_status('Совпадающий ESP доступен в истории.');return
        if previous is not None:
            answer=QMessageBox.question(self,'Совпадающий ESP','Открыть сохранённую сошедшуюся карту? Выберите «Нет» для повторного расчёта.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No|QMessageBox.StandardButton.Cancel)
            self.calculate_button.setEnabled(True)
            if answer==QMessageBox.StandardButton.Yes:self.load_result(previous);return
            if answer!=QMessageBox.StandardButton.No:return
        self._submitting_scenario='esp';self.server.submit_data('run',settings,self.store,document,'Потенциал · '+settings['project_name'])
    def submitted(self,job):
        key=getattr(self,'_submitting_scenario',None)
        if key:self._scenario_jobs[job['id']]={'scenario':key,'state':job.get('state','queued')};self._submitting_scenario=None
        self.update_launch_state();self.set_status('Задача '+job['id'][:8]+' в очереди FGLab-Server.');self.changed.emit()
    def confirm_similar(self,rows):
        answer=QMessageBox.question(self,'Похожий расчёт уже в очереди','На сервере уже есть похожий расчёт с той же геометрией и параметрами. Запустить ещё один?');self.server.confirm_duplicate(answer==QMessageBox.StandardButton.Yes)
    def server_updated(self,rows):
        for job in rows:
            marker=(job['state'],str(job.get('results',[])),str(job.get('markers',{})))
            if marker==self._seen.get(job['id']):continue
            self._seen[job['id']]=marker
            if job.get('project_id') and self.store and job['project_id']!=self.store.identity:continue
            if job.get('kind') not in ('run','interaction'):continue
            record=self._scenario_jobs.setdefault(job['id'],{'scenario':'esp' if job.get('kind')=='run' else None})
            record['state']=job['state']
            markers=job.get('markers',{});folder=markers.get('DONE') if job.get('kind')=='run' else markers.get('INTERACTION_DONE')
            if folder:record['folder']=folder
            if record['scenario']==self.scenario and job['state'] in ('completed','failed','cancelled'):
                self.set_status(f"Задача {job['id'][:8]}: "+{'completed':'результат доступен в истории.','failed':'ошибка; подробности на сервере.','cancelled':'прервана.'}[job['state']])
            self.refresh_catalog();self.changed.emit()
    def restore_map_view(self,view):
        xy=np.asarray(view.get('selected_xy'),dtype=float);self._pending_esp_xy=xy.tolist() if xy.shape==(2,) and np.isfinite(xy).all() else None
        for key in self.map_values:
            if key in view:self.map_values[key]=view[key]
        p=view.get('potential_3d',{});self.potential_relief=bool(p.get('relief',False));self.potential_gain=float(p.get('gain',1));self.potential_alpha=float(p.get('alpha',.65));saved=p.get('view')
        if saved and 'camera' in saved:
            camera=copy.deepcopy(saved['camera']);origin=np.asarray(saved.get('origin_a',[0,0,0]),float)
            for key in ('center','pivot'):
                if key in camera:camera[key]=(np.asarray(camera[key])+origin).tolist()
            self._cameras['potential']=camera;self._restore_potential=True
    def sync_fields(self):
        self._sync=True
        for key,field in self.fields.items():
            value=str(self.dock_values[key] if key in ('m','n','move_step','angle_step') else self.values[key])
            if isinstance(field,QComboBox):
                if field.property('surfaceChoice'):field.setCurrentIndex(field.findData(value))
                else:field.setCurrentText(value)
            else:field.setText(value)
        self.source_type.setCurrentIndex(max(0,self.source_type.findData(self.values['mode'])))
        for key,field in self.map_fields.items():field.setText(str(self.map_values[key]))
        self.units.setCurrentText(self.map_values['units']);self.cells.setChecked(bool(self.map_values['cells']));self.inside.setChecked(bool(self.map_values['inside_cells']));self._sync=False;self.sync_method_basis();self.sync_pose();self.update_termination()
    def context_menu(self,point):
        from PySide6.QtWidgets import QMenu
        menu=QMenu(self);menu.addAction('Центрировать',self.view3d.fit_scene);menu.addAction('Отрисовка',self.display_options);menu.addAction('Сохранить в PNG',self.export_png);menu.addSeparator();export=self.export_result_xyz if self.section=='result' else self.export_xyz;guest=bool(self.energy.result_snapshot.get('molecule') and self.energy.point_selected) if self.section=='result' and self.scenario!='esp' else self.visible_guest();menu.addAction('Только гость → XYZ',lambda:export(False)).setEnabled(guest);menu.addAction('Сцена → XYZ',lambda:export(True)).setEnabled(guest or (self.scenario=='esp' and self.data is not None) or (self.section!='result' and self.state.surface is not None));self._context_menu=menu;menu.popup(self.view3d.mapToGlobal(point))
    def export_png(self):
        if self.view3d.document is None:return
        path=QFileDialog.getSaveFileName(self,'Сохранить в PNG','surface.png','PNG (*.png)')[0]
        if path:self.view3d.exporter.start(path)
    def export_map(self):
        if self.data is None:return
        path=QFileDialog.getSaveFileName(self,'Экспорт графика','potential.png','PNG (*.png);;SVG (*.svg)')[0]
        if path:self.figure.savefig(path,dpi=220,bbox_inches='tight')
    def export_ascii(self):
        if self.data is None:return
        path=QFileDialog.getSaveFileName(self,'Экспорт ASCII','potential.dat','ASCII (*.dat)')[0]
        if not path:return
        x,y,v=self.current;xx,yy=np.meshgrid(x,y);values=v if self.map_values['units']=='В' else v/HARTREE_V;out=np.column_stack([xx.ravel(),yy.ravel(),values.ravel()]);self.writer.submit(lambda cancel:np.savetxt(path,out,fmt='%.12e',header='X_angstrom Y_angstrom '+('ESP_volt' if self.map_values['units']=='В' else 'ESP_Eh_per_e')))
    def export_xyz(self,include_surface):
        if self.state.molecule is None:return
        path=QFileDialog.getSaveFileName(self,'Экспорт геометрии','surface-guest.xyz','XYZ (*.xyz)')[0]
        if not path:return
        elements=self.state.molecule.elements[:];xyz=self.state.pose.transformed(self.state.molecule)
        if include_surface and self.tiled:elements=self.tiled[0]+elements;xyz=np.vstack([self.tiled[1],xyz])
        self.writer.submit(lambda cancel:write_xyz(path,elements,xyz,'FGLab surface Cartesian angstrom'))
    def document(self):
        values=copy.deepcopy(self.values)
        if self.store:values['output']=str(self.store.root/'results')
        for field in fields(Settings):
            try:
                if field.type is int:values[field.name]=integer_value(values[field.name],field.name)
                elif field.type is float:values[field.name]=float(str(values[field.name]).replace(',','.'))
            except (ValueError,TypeError):pass
        docking=copy.deepcopy(self._restored.get('docking') or {});docking.update(self.state.to_dict());docking['interaction_settings']=self.energy.document();docking.update(guest_index=self.guest_index,active_view='surface3d' if self.view=='energy' else 'position',view={'camera':self._cameras.get('docking',self.camera.snapshot()) if self.view in ('potential','energy') else self.camera.snapshot(),'selected':list(self.selected)});view=copy.deepcopy(self.map_values);view['tab']='3d';view['potential_3d']={'relief':self.potential_relief,'gain':self.potential_gain,'alpha':self.potential_alpha,'view':{'camera':self.camera.snapshot() if self.view=='potential' else self._cameras.get('potential',self.camera.snapshot()),'origin_a':[0,0,0],'hide_hydrogens':False,'selected':[]}}
        return {'surface_scenarios':{'schema':1,'active':self.scenario,'drafts':{**copy.deepcopy(self._scenarios),self.scenario:self.scenario_document()},'jobs':copy.deepcopy(self._scenario_jobs)},'settings':values,'docking':docking,'map_view':view,'result':str(self.folder) if self.folder else self._restored.get('result'),'surface_workspace':{'schema':1,'geometry':{k:values[k] for k in set(GEOMETRY.values())|{'block','bond_scale','termination_mode'}},'tool':self.view,'dimension':'3D'},'qt_surface_jobs':copy.deepcopy(self.server.known)}
    def restore(self,document,store):
        self.suspend_project();self.set_status('');self._presentation_epoch+=1;self._scenarios={};self._scenario_runtime={};self._scenario_jobs={};self._result_values={};self._saved_result=(None,None);self.energy.clear();self.store=store;self._restored=copy.deepcopy(document or {});self.values=Settings().to_dict();self.values.update({k:v for k,v in document.get('settings',{}).items() if k in self.values});self.values['output']=str(store.root/'results');self.dock_values=copy.deepcopy(DOCK_DEFAULTS);self.state=DockingState(repeats_1=1,repeats_2=1);self.selected=[];self.molecules=[];self.guest_index=0;self.guest_bonds=np.empty((0,2),int);self._dock_document_key=None;self._dock_document=None;self._dock_pending=None;self._scene_failure=None;self._dock_plot_key=None;self._guest_artists=[];self.guest_box=None;self._guest_background=None;self._restore_dock=False;self._restore_potential=False;self._shown_view=None;self.view='surface';saved=document.get('docking');self.tiled=None;self.crystal=None;self.data=None;self.folder=None;self.stored_identity=None;self._signature=None;self._potential_geometry=None;self._cameras={};self._seen={};self.map_values.update(m='1',n='1',nx='100',ny='100',units='В',cells=True,inside_cells=False)
        if saved:
            try:
                self.state=DockingState.from_dict(saved);self.dock_values.update(m=str(self.state.repeats_1),n=str(self.state.repeats_2));self.guest_index=int(saved.get('guest_index',0));self._restore_dock=True;self._restored_selection=list(saved.get('view',{}).get('selected',[]));self._cameras['docking']=saved.get('view',{}).get('camera',self.camera.snapshot())
                if self.state.molecule:self.dock_values['guest']=self.state.molecule.source;self.molecules=[self.state.molecule];
            except (ValueError,KeyError,TypeError) as error:self.failure(error)
        from fglab_core.camera import Camera
        self.values.update(document.get('surface_workspace',{}).get('geometry',{}));self.restore_map_view(document.get('map_view',{}))
        self.camera.restore(self._cameras.get('docking',Camera().snapshot()));self.sync_fields()
        self._suspended=False;self.view3d.clear();self.clear_plot('docking');self.clear_plot('potential')
        old_energy=copy.deepcopy((saved or {}).get('interaction_settings') or {})
        studio=document.get('surface_scenarios',{})
        self._scenario_jobs=copy.deepcopy(studio.get('jobs',{}))
        self._scenarios=copy.deepcopy(studio.get('drafts',{}))
        legacy=document.get('surface_workspace',{}).get('tool','surface')
        self.scenario=studio.get('active') or ('esp' if legacy=='potential' else 'point' if legacy=='position' or legacy=='energy' and old_energy.get('mode')=='point' else 'scan')
        if self.scenario not in TITLES:self.scenario='scan'
        self.section='substrate' if (document.get('surface_workspace') or {}).get('tool')=='surface' else 'prepare'
        legacy_draft=self.scenario_document()
        legacy_draft.update(energy=old_energy,esp_result=document.get('result'))
        if not self._scenarios:
            for key in (TITLES if self.values['cif'] else (self.scenario,)):
                draft=copy.deepcopy(legacy_draft)
                if key!='esp':draft['esp_result']=None
                if key=='esp' or key!=old_energy.get('mode','point'):draft['energy'].pop('result',None)
                draft['section']='result' if (key=='esp' and document.get('result') or legacy=='energy' and key==self.scenario) else 'substrate' if key==self.scenario and self.section=='substrate' else 'prepare'
                self._scenarios[key]=draft
        active=self._scenarios.get(self.scenario,legacy_draft);self.apply_scenario(active);self.section=active.get('section','substrate')
        self.camera.restore(active.get('active_camera',Camera().snapshot()))
        self.open_scenario(self.scenario,self.section,load_saved=False)
        self.refresh_catalog();self.schedule_surface();self.server.known=copy.deepcopy(document.get('qt_surface_jobs',{}));self.server.closed=False
        if not (getattr(self,'startup_owner',None) and self.startup_owner.defer_startup_data('surface.restore',lambda:self.restore_runtime(document))):self.restore_runtime(document)
    def restore_runtime(self,document):
        if self.state.molecule and self.dock_values['guest']:self.load_guest(self.dock_values['guest'],self.guest_index,preserve=True)
        if self.server.known:self.server.timer.start()
        esp,energy=self._saved_result
        draft=self._scenarios.get(self.scenario,{})
        if self.scenario=='esp' and esp:self.load_result(esp,draft.get('esp_view'),activate=False)
        elif energy:self.energy.load(energy,draft.get('energy',{}).get('result_view'),restore=True)
    def import_crystal_facet(self,source,hkl,termination=0):
        self.values.update(cif=str(source),surface='hkl',h=int(hkl[0]),k=int(hkl[1]),l=int(hkl[2]),termination=float(termination),termination_mode='manual');self.clear_guest();self.sync_fields();self.schedule_surface();self.open_scenario(self.scenario,'substrate');self.routeRequested.emit('surface');self.changed.emit()
    def suspend_project(self):
        self._suspended=True;self._dock_pending=None;self.geometry_timer.stop();self.draw_timer.stop();self.potential_timer.stop()
        for worker in self.workers:worker.cancel()
        self.server.timer.stop();self.server.poller.cancel()
        for dialog in tuple(self.dialogs):dialog.reject()
        self.energy.cancel()
    def resume_project(self):self._suspended=False;self.schedule_surface();self.schedule_potential();self.server.timer.start() if self.server.known else None
    def busy(self):return self.server.submission_pending or not self.launcher.idle() or self.energy.busy()
    def local_busy(self):return not self.energy.renderer.idle() or not self.energy.submitter.idle() or any(not w.idle() for w in (self.map_worker,self.geometry_worker,self.potential_worker,self.guest_worker,self.launcher,self.dock_worker))
    def cancel_local(self):
        self.geometry_timer.stop();self.draw_timer.stop();self.potential_timer.stop()
        self._dock_pending=None
        for worker in (self.map_worker,self.geometry_worker,self.potential_worker,self.guest_worker,self.launcher,self.dock_worker):worker.cancel()
        self.energy.cancel()
    def idle(self):return all(w.idle() for w in self.workers) and self.server.idle() and self.energy.idle() and self.view3d.idle() and not any(t.isActive() for t in (self.geometry_timer,self.draw_timer,self.potential_timer))
    def shutdown(self):
        self._closed=True;self.suspend_project();self.energy.shutdown();self.server.close()
        for worker in self.workers:worker.close()
        self.view3d.worker.close();self.view3d.release_renderer()
