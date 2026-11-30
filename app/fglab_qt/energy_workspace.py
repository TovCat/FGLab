"""Native Surface Energy controls/plots, executing through the existing server."""
from pathlib import Path
from dataclasses import fields
from types import SimpleNamespace
import copy,json
import numpy as np
from PySide6.QtCore import Qt,QTimer,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QGroupBox,QComboBox,
    QLineEdit,QPushButton,QLabel,QCheckBox,QDialog,QSlider,QDoubleSpinBox,QTableView,QAbstractItemView,QFileDialog)
from .workers import LatestWorker
from .detail_rows import DetailRows
from .wizard_forms import variables
from .table import SnapshotTable
from .atom_table import ClearableTable
from .original_energy import DEFAULTS,ENGINES,LABELS,OriginalEnergyPlot
from .energy_data import read_energy,energy_scene,request_data

def boundary_rows(data):
    periodic=data['boundary_mode']=='pbc';charges=data['engine']=='charges';params=[('Допуск, кДж/моль','tolerance_kjmol',None)] if periodic else [('Ячеек с каждой стороны','boundary_cells',None)]
    if periodic:params+=([('Начальная FFT','fft_size',['64','128','256']),('Максимальная FFT','max_fft',['128','256','512','1024'])] if charges else [('Макс. радиус, ячеек','max_shell',['4','8','16','32','64'])])
    if charges:
        params.append(('DFT-сетка','density_grid',['fine','ultrafine']))
        if data['charge_method']=='chelpg':params.extend([('CHELPG: шаг, Å','chelpg_step_a',None),('CHELPG: запас, Å','chelpg_overage_a',None)])
    return params

class BoundaryDialog(QDialog):
    def __init__(self,owner):
        from fglab_core.interaction_boundary import LABELS as BOUNDARIES
        super().__init__(owner.host);self.owner=owner;self.setWindowTitle('Симуляция границы');self.root=QVBoxLayout(self);form=QFormLayout();self.choice=QComboBox()
        for key,title in BOUNDARIES.items():self.choice.addItem(title,key)
        self.choice.setCurrentIndex(self.choice.findData(owner.params['boundary_mode']));self.choice.currentIndexChanged.connect(lambda i:(owner.edit('boundary_mode',self.choice.itemData(i)),self.render()));form.addRow('Метод',self.choice);self.root.addLayout(form);self.body=QWidget();self.root.addWidget(self.body);self.reuse=QCheckBox('Повторно использовать проверенный SCF');self.reuse.setChecked(owner.flags['reuse_scf']);self.reuse.toggled.connect(lambda value:owner.flags.__setitem__('reuse_scf',value));self.root.addWidget(self.reuse);done=QPushButton('Готово');done.clicked.connect(self.accept);self.root.addWidget(done);self.render()
        from .auxiliary_dialog import present
        present(self,(465,340),primary=done)
    def render(self):
        old=self.body;self.body=QWidget();form=QFormLayout(self.body);self.controls={}
        for title,key,choices in boundary_rows(self.owner.params):
            field=QComboBox() if choices else QLineEdit()
            if choices:field.addItems(choices);field.setCurrentText(str(self.owner.params[key]));field.currentTextChanged.connect(lambda value,k=key:self.owner.edit(k,value))
            else:field.setText(str(self.owner.params[key]));field.textEdited.connect(lambda value,k=key:self.owner.edit(k,value))
            form.addRow(title,field);self.controls[key]=field
        self.root.replaceWidget(old,self.body);old.deleteLater();self.adjustSize()

class EnergyDisplayDialog(QDialog):
    def __init__(self,owner):
        from . import compact_dialog as compact
        super().__init__(owner.host);self.owner=owner;self.setWindowTitle('Настройки отрисовки · Энергия');root,column=compact.body(self);group=compact.group('Поверхность энергии');column.addWidget(group);form=compact.form();group.layout().addLayout(form)
        self.choice=QComboBox();self.choice.addItems(owner.result_titles());self.choice.setCurrentText(owner.component.get());form.addRow('Компонента',self.choice)
        self.alpha=QSlider(Qt.Orientation.Horizontal);self.alpha.setRange(5,100);self.alpha.setValue(round(owner.alpha*100));row=QHBoxLayout();row.addWidget(self.alpha,1);self.alpha_label=QLabel(f'{self.alpha.value()}%');row.addWidget(self.alpha_label);form.addRow('Непрозрачность',row);self.alpha.valueChanged.connect(lambda v:self.alpha_label.setText(f'{v}%'))
        self.relief=QCheckBox('Рельеф энергии');self.relief.setChecked(owner.relief);form.addRow(self.relief);self.gain=QDoubleSpinBox();self.gain.setRange(0,100);self.gain.setDecimals(3);self.gain.setSingleStep(.01);self.gain.setValue(owner.gain);self.gain.setEnabled(owner.relief);self.relief.toggled.connect(self.gain.setEnabled);form.addRow('Множитель, Å/(кДж/моль)',self.gain);done,cancel=compact.footer(self,root,apply=self.commit,apply_text='Готово');cancel.hide();compact.fit(self,460)
        self.source=owner.data
        self.preview_timer=QTimer(self);self.preview_timer.setSingleShot(True);self.preview_timer.setInterval(35);self.preview_timer.timeout.connect(self.preview)
        for signal in (self.choice.currentIndexChanged,self.alpha.valueChanged,self.relief.toggled,self.gain.valueChanged):
            signal.connect(lambda *_:self.preview_timer.start())
    def preview(self):
        self.preview_timer.stop();owner=self.owner
        if owner.data is not self.source:return
        owner.alpha=self.alpha.value()/100;owner.relief=self.relief.isChecked();owner.gain=self.gain.value()
        if owner.component.get()!=self.choice.currentText():owner.set_component(self.choice.currentText())
        else:owner.schedule();owner.host.changed.emit()
    def commit(self):
        if self.preview_timer.isActive():self.preview()
        self.accept()

class EnergyWorkspace(OriginalEnergyPlot):
    def __init__(self,host):
        self.host=host;self.params=copy.deepcopy(DEFAULTS);self.vars=variables(self.params);self.flags={'periodic':False,'reuse_scf':True};self.view_values={'m':'1','n':'1','cells':True,'component':LABELS['total']};self.display_vars=variables(self.view_values);self.cells=self.display_vars['cells'];self.component=self.display_vars['component'];self.alpha=.65;self.relief=False;self.gain=.02;self.result_folder=None;self.summary={};self.data=None;self.result_snapshot={};self.display_field=None;self.index=0;self._sync=False;self._submitting=False;self._load_view=None;self._render_key=None;self._signature=None;self.dialogs=[];self.saved={};self._plot_key=None;self.marker=None;self.marker_xy=None;self._mesh=None;self._cell_lines=None;self._colorbar=None;self.point_tree=None
        self.loader=LatestWorker(host);self.submitter=LatestWorker(host);self.renderer=LatestWorker(host);self.workers=(self.loader,self.submitter,self.renderer);self.loader.ready.connect(self.loaded);self.submitter.ready.connect(self.prepared);self.renderer.ready.connect(self.rendered)
        for worker in self.workers:worker.failed.connect(self.failure)
        self.timer=QTimer(host);self.timer.setSingleShot(True);self.timer.setInterval(100);self.timer.timeout.connect(self.render_scene);self.surface_view=SimpleNamespace(schedule=self.schedule);self.controls=QWidget();root=QVBoxLayout(self.controls);root.setContentsMargins(0,0,0,0);root.setSpacing(7);self.fields={};self.labels={}
        theory=QGroupBox('Уровень теории');form=QFormLayout(theory);form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);root.addWidget(theory);self.engine_choice=self.field(form,'Движок','engine',ENGINES);self.charge_choice=self.field(form,'Заряды','charge_method',{'chelpg':'CHELPG','mbis':'MBIS','mulliken':'Mulliken','lowdin':'Löwdin'})
        from fglab_core.catalog import FUNCTIONALS,BASES
        for title,key,choices in [('Функционал','functional',FUNCTIONALS),('Базис','basis',BASES),('Модель CE','model',['CE-B3LYP','CE-HF','Custom'])]:self.field(form,title,key,choices,key!='model')
        button=QPushButton('Заряд и спин…');button.clicked.connect(self.electronic_states);form.addRow(button);scan=QGroupBox('Параметры расчёта');form=QFormLayout(scan);form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);root.addWidget(scan);self.grid_controls=QWidget();grid_form=QFormLayout(self.grid_controls);grid_form.setContentsMargins(0,0,0,0);row=QHBoxLayout()
        for key in ('nx','ny'):
            if key=='ny':row.addWidget(QLabel('×'))
            field=QLineEdit(str(self.params[key]));field.setMinimumWidth(0);field.textEdited.connect(lambda value,k=key:self.edit(k,value));row.addWidget(field,1);self.fields[key]=field
        grid_form.addRow('Сетка t₁ × t₂',row);self.grid_hint=QLabel();self.grid_hint.setWordWrap(True);grid_form.addRow(self.grid_hint);form.addRow(self.grid_controls)
        limits=QGroupBox('Граница, точность и SCF');root.addWidget(limits)
        settings=QFormLayout(limits);settings.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        from fglab_core.interaction_boundary import LABELS as BOUNDARIES
        self.field(settings,'Модель границы','boundary_mode',BOUNDARIES)
        button=QPushButton('Параметры границы и SCF…');button.clicked.connect(self.boundary_dialog);settings.addRow(button)
        self.actions=QWidget();row=QVBoxLayout(self.actions);row.setContentsMargins(4,4,4,4);self.start_button=QPushButton('Рассчитать взаимодействие');self.start_button.setProperty('transferRole','primary');self.start_button.clicked.connect(self.start);row.addWidget(self.start_button)
        self.result_page=QWidget();result=QHBoxLayout(self.result_page);result.setContentsMargins(0,0,0,0);result.setSpacing(6)
        from matplotlib.figure import Figure
        from .plots import ScientificCanvas
        self.figure=Figure(figsize=(7,5),facecolor='white');self.figure.subplots_adjust(left=.14,right=.85,bottom=.13,top=.90,wspace=.24)
        grid=self.figure.add_gridspec(1,2,width_ratios=[1,.045]);self.axis=self.figure.add_subplot(grid[0,0]);self.axis.set_aspect('equal');self.axis.set_axis_off();self.color_axis=self.figure.add_subplot(grid[0,1]);self.color_axis.set_visible(False)
        self._canvas=ScientificCanvas(self.figure,host);self.canvas=self._canvas;self.canvas.mpl_connect('button_press_event',self.pick_point);self.canvas.mpl_connect('draw_event',host.plot_prepared);result.addWidget(self.canvas,1)
        self.result_info=QWidget();cards=QVBoxLayout(self.result_info);cards.setContentsMargins(0,0,0,0);cards.setSpacing(7)
        pose_card=QGroupBox('Выбранная поза');cards.addWidget(pose_card)
        info=QVBoxLayout(pose_card);info.setContentsMargins(8,8,8,8)
        self.point_selected=True;self.successful_points=0
        self.point_caption=DetailRows(('Точка','Энергия','X / Y','Зазор','Rx / Ry / Rz','Статус'));info.addWidget(self.point_caption)
        self.table=ClearableTable();self.table_model=SnapshotTable(('Компонента','кДж/моль'),parent=self.table);self.table.setModel(self.table_model);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.verticalHeader().setDefaultSectionSize(23);self.table.verticalHeader().hide();from PySide6.QtWidgets import QHeaderView
        header=self.table.horizontalHeader();header.setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);header.setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents)
        self.table.setWordWrap(True);self.table.setTextElideMode(Qt.TextElideMode.ElideNone);info.addWidget(self.table)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._table_layout_timer=QTimer(host);self._table_layout_timer.setSingleShot(True)
        self._table_layout_timer.timeout.connect(self.fit_component_table)
        header.sectionResized.connect(lambda *args:self._table_layout_timer.start(0))
        self.minimum_button=QPushButton('К минимуму');self.minimum_button.clicked.connect(self.select_minimum);info.addWidget(self.minimum_button)
        self.pose_button=QPushButton('Открыть позу в докинге');self.pose_button.clicked.connect(lambda:self.host.transfer_pose());info.addWidget(self.pose_button)
        self.copy_row=QGroupBox('Отображение');copies=QFormLayout(self.copy_row);copies.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);copies.setContentsMargins(8,8,8,8);self.copy_fields={}
        self.result_choice=QComboBox();self.result_choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.result_choice.setMinimumContentsLength(9);self.result_choice.addItems(LABELS.values());self.result_choice.currentTextChanged.connect(self.set_component);copies.addRow('Компонента',self.result_choice)
        for key,title in [('m','Копии t₁'),('n','Копии t₂')]:
            field=QLineEdit('1');field.setFixedWidth(52);field.editingFinished.connect(lambda k=key:self.set_copies(k,self.copy_fields[k].text()));copies.addRow(title,field);self.copy_fields[key]=field
        self.cells_widget=QCheckBox('Границы ячеек');self.cells_widget.setChecked(True);self.cells_widget.toggled.connect(self.set_cells);copies.addRow(self.cells_widget)
        layer=QPushButton('Слой в 3D…');layer.clicked.connect(self.display_options);copies.addRow(layer);cards.addWidget(self.copy_row)
        self.change_model();self.refresh_controls();host.server.submitted.connect(self.submitted);host.server.failed.connect(self.failure)
    def field(self,form,title,key,choices,editable=False):
        field=QComboBox();field.setMinimumWidth(0);field.setEditable(editable);field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);field.setMinimumContentsLength(8)
        for value,label in choices.items() if isinstance(choices,dict) else [(v,v) for v in choices]:field.addItem(str(label),value)
        index=field.findData(self.params[key]);field.setCurrentIndex(index)
        if index<0:field.setCurrentText(str(self.params[key]))
        field.currentTextChanged.connect(lambda value,k=key,w=field:self.edit(k,value if w.isEditable() else w.currentData()));form.addRow(title,field);self.fields[key]=field;self.labels[key]=form.labelForField(field);return field
    def edit(self,key,value):
        if self._sync or value is None:return
        self.params[key]=value
        if key=='model':self.change_model()
        elif key in ('functional','basis'):
            from fglab_core.theory import calibrated_theory
            if self.params['model']!='Custom' and not calibrated_theory(self.params['model'],self.params['functional'],self.params['basis']):self.params['model']='Custom'
        self.refresh_controls();self.host.update_plan();self.host.changed.emit()
        if key in ('engine','charge_method','boundary_mode'):
            for dialog in self.dialogs:
                if isinstance(dialog,BoundaryDialog) and dialog.isVisible():dialog.render()
    def change_model(self):
        from fglab_core.theory import MODELS
        if self.params['model'] in ('CE-B3LYP','CE-HF'):self.params['functional'],self.params['basis'],_=MODELS[self.params['model']]
    def refresh_controls(self):
        self._sync=True
        for key,field in self.fields.items():
            value=self.params[key]
            if isinstance(field,QComboBox):field.setCurrentText(str(value)) if field.isEditable() else field.setCurrentIndex(field.findData(value))
            else:field.setText(str(value))
        charges=self.params['engine']=='charges'
        for key,visible in [('charge_method',charges),('model',not charges)]:self.fields[key].setVisible(visible);self.labels[key].setVisible(visible)
        from fglab_core.orca_input import identity
        try:composite=identity(self.params).get('composite',False)
        except ValueError:composite=False
        self.fields['basis'].setEnabled(not composite)
        if composite:self.fields['basis'].setCurrentText('(задано методом)')
        scan=self.params['mode']=='scan'
        for key in ('nx','ny'):self.fields[key].setEnabled(scan)
        try:text=f"Всего {int(self.params['nx'])*int(self.params['ny'])} точек скана" if scan else ''
        except ValueError:text='Введите N₁ и N₂'
        self.grid_hint.setText(text);self._sync=False
    def boundary_dialog(self):
        old=next((d for d in self.dialogs if isinstance(d,BoundaryDialog) and d.isVisible()),None)
        if old:old.raise_();return old
        from .surface_dialogs import own_dialog
        return own_dialog(BoundaryDialog(self),self.dialogs)
    def advanced(self):return self.boundary_dialog()
    def electronic_states(self):
        dialog=QDialog(self.host);dialog.setWindowTitle('Заряд и спин');form=QFormLayout(dialog)
        for label,key in [('Заряд гостя','guest_charge'),('Мультиплетность гостя','guest_multiplicity')]:field=QLineEdit(str(self.params[key]));field.textEdited.connect(lambda value,k=key:self.edit(k,value));form.addRow(label,field)
        done=QPushButton('Готово');done.clicked.connect(dialog.accept);form.addRow(done)
        from .surface_dialogs import own_dialog
        from .auxiliary_dialog import present
        present(dialog,(425,170),primary=done)
        return own_dialog(dialog,self.dialogs)
    def display_options(self):
        from .surface_dialogs import own_dialog
        return own_dialog(EnergyDisplayDialog(self),self.dialogs)
    def display_change(self,key,value):setattr(self,key,value);self.schedule();self.host.changed.emit()
    def collect(self):
        from fglab_core.interaction import InteractionSettings
        values=copy.deepcopy(self.params)
        for key in ('cores','memory_gb','memory_per_core_mb','orca_acceleration','orca_grid','solvation_model'):values[key]=self.host.preferences.get(key,self.host.values.get(key,getattr(InteractionSettings(),key)))
        return InteractionSettings(**values,periodic=self.params['boundary_mode']=='pbc',reuse_scf=bool(self.flags['reuse_scf']),surface_states=copy.deepcopy(self.host.values.get('molecular_states')) or None,output=str(self.host.store.root/'results'),project_name=str(self.host.values['project_name'])).validate()
    def start(self):
        if not self.host.store or self.host.server.submission_pending or not self.submitter.idle():return
        try:
            self.host.ensure_surface();settings=self.collect();scenario=self.host.scenario;state=copy.deepcopy(self.host.state);store=self.host.store;document=self.host.project_document();self.start_button.setEnabled(False)
            self.submitter.submit(lambda cancel:(store.identity,request_data(settings,state),document,scenario))
        except Exception as error:self.failure(error)
    def prepared(self,packet):
        identity,data,document,*scenario=packet
        if not self.host.store or identity!=self.host.store.identity:return
        self._submitting=True;self.host._submitting_scenario=scenario[0] if scenario else data['settings']['mode']
        try:self.host.server.submit_data('interaction',data,self.host.store,document,'Взаимодействие · '+data['settings']['project_name'])
        except Exception as error:self.failure(error)
    def submitted(self,job):
        if self._submitting:self._submitting=False;self.host.update_launch_state()
    def failure(self,error):self._submitting=False;self.start_button.setEnabled(True);self.host.failure(error)
    def load(self,folder,view=None,restore=False):
        store=self.host.store
        if store is None:return
        epoch=self.host._presentation_epoch;self.loader.submit(lambda cancel:(store.identity,read_energy(store,folder,cancel),copy.deepcopy(view),restore,epoch))
    def open_result(self):
        folder=QFileDialog.getExistingDirectory(self.host,'Результат взаимодействия')
        if folder:self.load(folder)
    def loaded(self,packet):
        identity,payload,view,restore,*epochs=packet
        if self.host.store is None or identity!=self.host.store.identity or epochs and epochs[0]!=self.host._presentation_epoch:return
        from .surface_studio import energy_kind
        kind=energy_kind(payload[1]) or (self.host.scenario if self.host.scenario!='esp' else 'scan')
        if not restore:self.host.open_scenario(kind,'result',load_saved=False)
        elif kind!=self.host.scenario:return
        self.clear();self.result_folder,self.summary,self.data,self.display_field,self.result_snapshot=payload;self.index=0;self.component.set(self.total_label());good=np.flatnonzero(np.isfinite(self.data['total_kjmol']));self.successful_points=len(good)
        self.view_values.update(m='1',n='1')
        for field in self.copy_fields.values():field.setText('1')
        if len(good):self.index=int(good[np.argmin(self.data['total_kjmol'][good])])
        self._sync=True;self.result_choice.clear();self.result_choice.addItems(self.result_titles());self.result_choice.setCurrentText(self.component.get());self._sync=False
        if view:self.restore_result_view(view)
        self.host._saved_result=(None,str(self.result_folder))
        if self.host.view=='energy':self.draw()
        if not restore:self.host.routeRequested.emit('energy')
        self.host.sync_scenario_controls();self.host.update_context();self.host.changed.emit()
    def result_titles(self):return [self.total_label()] if self.summary.get('engine_type')=='charges' else [self.total_label()]+[LABELS[k] for k in self.summary.get('selected_components',list(LABELS)[1:])]
    def set_component(self,value):
        if self._sync or not value:return
        self.component.set(value);self._sync=True;self.result_choice.setCurrentText(value);self._sync=False
        if self.data is not None:self.draw()
        self.host.sync_result_summary(self.host.section=='result' and self.data is not None,False);self.host.changed.emit()
    def set_copies(self,key,value):
        from fglab_core.models import integer_value
        try:self.view_values[key]=str(integer_value(value,'Число копий'));self.draw() if self.data is not None else None;self.host.changed.emit()
        except Exception as error:self.failure(error)
    def set_cells(self,value):
        if self._sync:return
        self.cells.set(value)
        if self._cell_lines is not None:self._cell_lines.set_visible(value);self.canvas.draw_idle()
        self.schedule();self.host.changed.emit()
    def ensure_plot(self):pass
    def draw(self):
        point=self.host.scenario=='point';self.copy_row.setVisible(not point)
        self.minimum_button.setVisible(not point);self.pose_button.setText('Поза в черновик' if point else 'Открыть позу в докинге')
        if self.data is not None and point:
            self.canvas.hide();self.show_point();self.schedule();self.host.frame_ready();return
        self.canvas.setVisible(self.host.presentation.currentData()!='3d')
        if self.data is not None and self.display_field is not None:self.axis.set_axis_on()
        return super().draw()
    def fit_component_table(self):
        self.table.resizeRowsToContents()
        h=self.table.horizontalHeader().height()+2*self.table.frameWidth()
        h+=sum(self.table.rowHeight(i) for i in range(self.table_model.rowCount()))
        self.table.setFixedHeight(max(30,h))

    def show_point(self):
        from fglab_core.interaction import COMPONENTS
        if self.data is None:return
        if not self.point_selected:
            self.table_model.bind_snapshot((),());self.point_caption.update_values({'Статус':'Выберите точку на карте.'});self._table_layout_timer.start(0)
            self.pose_button.setEnabled(False);return
        def format_energy(value):return f'{value:.6g}' if np.isfinite(value) else '—'
        selected=self.summary.get('selected_components',list(COMPONENTS))
        rows=[(LABELS[key],format_energy(self.data['scaled_kjmol'][self.index,k])) for k,key in enumerate(COMPONENTS) if key in selected]
        total=self.data['total_kjmol'][self.index];
        if self.summary.get('engine_type')!='charges' or not rows:rows.append(('Итого',format_energy(total)))
        self.table_model.bind_snapshot(tuple(range(len(rows))),rows);self._table_layout_timer.start(0)
        xy=self.marker_xy if self.marker_xy is not None else self.data['points'][self.index,2:4]
        reason=self.summary.get('errors',{}).get(str(self.index))
        pose=self.summary.get('pose') or {}
        gap=f"{pose['gap_a']:.3g} Å" if isinstance(pose.get('gap_a'),(float,int)) else ''
        angles=[pose.get(key) for key in ('rx_deg','ry_deg','rz_deg')]
        rotation=' / '.join(f'{angle:.3g}°' for angle in angles) if all(isinstance(v,(int,float)) for v in angles) else ''
        self.point_caption.update_values({'Точка':f'{self.index+1} / {len(self.data["points"])}',
            'Энергия':f'{self.component.get()} · {format_energy(self.values()[self.index])} кДж/моль',
            'X / Y':f'{xy[0]:.4f} / {xy[1]:.4f} Å','Зазор':gap,'Rx / Ry / Rz':rotation,'Статус':reason or ''})
        self.pose_button.setEnabled(bool(np.isfinite(total) and self.result_snapshot.get('surface') and self.result_snapshot.get('molecule')))
        if self.marker is not None:self.marker.set_offsets([xy]);self.canvas.draw_idle()

    def pick_point(self,event):
        if event.button!=1:return
        if event.inaxes is self.axis and event.xdata is not None:
            uv=np.linalg.solve(self.display_field.lattice.T,[event.xdata,event.ydata]) if self.display_field is not None else None
            if uv is not None and (np.any(uv< -1e-7) or np.any(uv>np.asarray(self.copies())+1e-7)):
                self.clear_marker();self.host.changed.emit();return
            position=[event.xdata,event.ydata]
            if uv is not None and getattr(self,'_sample_cells',False):
                dims=np.array([self.display_field.nx,self.display_field.ny])
                sample=np.minimum(np.maximum(np.floor(uv*dims+1e-9),0),np.asarray(self.copies())*dims-1)
                if self.display_field.periodic:sample=np.where(np.isclose(uv,self.copies(),rtol=0,atol=1e-10),np.asarray(self.copies())*dims,sample)
                position=(sample/dims)@self.display_field.lattice
            _,nearest=self.point_tree.query(position) if self.point_tree is not None else (0,None)
            if nearest is not None:
                index=int(self.display_sources[nearest]);xy=self.display_xy[nearest]
                current=self.marker_xy if self.marker_xy is not None else self.data['points'][self.index,2:4]
                if self.point_selected and self.index==index and np.allclose(current,xy,rtol=0,atol=1e-8):self.clear_marker()
                else:self.point_selected=True;self.index=index;self.marker_xy=xy;self.show_point()
        elif self.point_selected:self.clear_marker()
        self.host.changed.emit()
    def clear_marker(self):
        self.marker_xy=None;self.point_selected=False
        if self.marker is not None:self.marker.set_offsets(np.empty((0,2)));self.canvas.draw_idle()
        self.show_point()
    def select_minimum(self):
        if self.data is None:return
        values=self.values();good=np.flatnonzero(np.isfinite(values)&np.isfinite(self.data['total_kjmol']))
        if not len(good):self.host.set_status('Нет успешных точек.');return
        self.index=int(good[np.argmin(values[good])]);self.point_selected=True;self.marker_xy=None
        self.show_point();self.host.changed.emit()
    def schedule(self):
        if self.host.view=='energy' and not self.host._closed and not self.host._suspended:self.timer.start()
    def render_scene(self):
        if self.data is None or self.host.view!='energy' or not self.host.view3d.isVisibleTo(self.host):self.host.frame_ready();return
        try:
            key=(self.host.store.identity,id(self.data),self.selected_key(),self.copies(),self.relief,self.gain,self.alpha,self.cells.get())
            if key==getattr(self,'_displayed_key',None):self.host.frame_ready();return
            self._render_key=key;args=(self.summary,self.data,self.display_field,self.result_snapshot,self.values(),self.copies(),self.gain if self.relief else 0.,self.alpha,self.cells.get());self.renderer.submit(lambda cancel:(key,energy_scene(*args,cancel)))
        except Exception as error:self.failure(error)
    def rendered(self,packet):
        key,(document,count)=packet
        if key!=self._render_key or self.host.view!='energy' or not self.host.view3d.isVisibleTo(self.host) or key[0]!=self.host.store.identity:return
        geometry=(id(self.data),self.copies());fit=geometry!=self._signature;self._signature=geometry
        if self._load_view:self.host.camera.restore(self._load_view);self._load_view=None;fit=False
        self._displayed_key=key;self.host.view_revision+=1;self.host.view3d.bind_document(document,fit)
        if not count and self.host.scenario!='point':self.host.set_status('Показана подложка; для 3D-карты нужен двумерный скан с успешными точками.')
    def prepare(self):
        if self.data is not None:self.draw()
        elif self.host._plot_pending:
            self.host.view3d.clear();self.axis.set_axis_off();self.color_axis.set_visible(False)
    def clear(self):
        self.point_selected=True;self.successful_points=0
        self.renderer.cancel();self.timer.stop();self.result_folder=None;self.summary={};self.data=None;self.display_field=None;self.result_snapshot={};self._plot_key=None;self.marker=None;self.marker_xy=None;self._mesh=None;self._cell_lines=None;self._colorbar=None;self.point_tree=None;self._signature=None;self._render_key=None;self.axis.clear();self.axis.set_axis_off();self.color_axis.clear();self.color_axis.set_visible(False);self.table_model.bind_snapshot((),());self.point_caption.clear()
        self._load_view=None
        self._displayed_key=None
        if self.host.view=='energy':self.host.view3d.clear();self.canvas.draw_idle()
    def apply_minimum(self):
        return self.host.transfer_pose(True)
    def export_ascii(self):
        if self.data is None:return
        path=QFileDialog.getSaveFileName(self.host,'Экспорт ASCII','energy_'+self.selected_key()+'.dat','ASCII (*.dat)')[0]
        if path:
            if self.host.scenario=='point':
                xy=self.data['points'][:,2:4]
                np.savetxt(path,np.column_stack((xy,self.values())),fmt='%.12e',header='X_A Y_A '+self.selected_key()+'_kJ_mol')
                return
            xy,faces,source=self.display_field.geometry(*self.copies());np.savetxt(path,np.column_stack([xy,self.values()[source]]),fmt='%.12e',header='X_A Y_A '+self.selected_key()+'_kJ_mol; display copies of '+str(self.result_folder)+'; no new energy calculation')
    def export_png(self):
        if self.data is None or self.host.scenario=='point':return
        path=QFileDialog.getSaveFileName(self.host,'Экспорт графика','energy_'+self.selected_key()+'.png','PNG (*.png);;SVG (*.svg)')[0]
        if path:self.figure.savefig(path,dpi=200,bbox_inches='tight')
    def document(self):return {**copy.deepcopy(self.params),'periodic':self.params['boundary_mode']=='pbc','reuse_scf':self.flags['reuse_scf'],'surface_states':copy.deepcopy(self.host.values.get('molecular_states')) or None,'result':str(self.result_folder) if self.result_folder else None,'result_view':self.result_view_document()}
    def result_view_document(self):
        camera=self.host.camera.snapshot() if self.host.view=='energy' else self.host._cameras.get('energy',self._load_view)
        return {**{k:self.view_values[k] for k in ('m','n')},'cells':self.cells.get(),'index':self.index,'marker_xy':list(map(float,self.marker_xy)) if self.marker_xy is not None else None,'point_selected':self.point_selected,'component':self.component.get(),'relief':self.relief,'gain':str(self.gain),'alpha':self.alpha,'camera':{'camera':copy.deepcopy(camera),'origin_a':[0,0,0],'selected':[]} if camera is not None else None}
    def restore_result_view(self,view):
        self._sync=True
        for key in ('m','n'):self.view_values[key]=str(view.get(key,1));self.copy_fields[key].setText(self.view_values[key])
        self.cells.set(bool(view.get('cells',True)));self.cells_widget.setChecked(self.cells.get());self.relief=bool(view.get('relief',False));self.gain=float(view.get('gain','.02'));self.alpha=float(view.get('alpha',.65));component=view.get('component')
        if self.data is not None and view.get('index') is not None:
            self.index=max(0,min(len(self.data['points'])-1,int(view['index'])))
            self.point_selected=bool(view.get('point_selected',True)) or self.host.scenario=='point'
            xy=np.asarray(view.get('marker_xy'),dtype=float)
            self.marker_xy=xy if self.point_selected and xy.shape==(2,) and np.isfinite(xy).all() else None
        if component in self.result_titles():self.component.set(component);self.result_choice.setCurrentText(component)
        camera=view.get('camera')
        if camera:
            self._load_view=copy.deepcopy(camera.get('camera',camera));origin=np.asarray(camera.get('origin_a',[0,0,0]))
            for key in ('center','pivot'):
                if key in self._load_view:self._load_view[key]=(np.asarray(self._load_view[key])+origin).tolist()
        self._sync=False
    def restore(self,data):
        self.cancel();self.clear();self.saved=copy.deepcopy(data or {});self.params.clear();self.params.update(DEFAULTS);self.params.update({k:v for k,v in self.saved.items() if k in DEFAULTS});self.flags.update(reuse_scf=bool(self.saved.get('reuse_scf',True)));self.refresh_controls()
        if self.saved.get('result'):self.load(self.saved['result'],self.saved.get('result_view'),True)
    def busy(self):return self._submitting or not self.submitter.idle()
    def idle(self):return all(w.idle() for w in self.workers) and not self.timer.isActive()
    def cancel(self):
        self.timer.stop()
        for worker in self.workers:worker.cancel()
        for dialog in tuple(self.dialogs):dialog.reject()
    def shutdown(self):
        self.cancel()
        for worker in self.workers:worker.close()
