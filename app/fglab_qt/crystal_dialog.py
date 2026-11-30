"""Transactional Studio A forms using the original Crystal launch contract."""
import copy,json,math
from pathlib import Path
from .auxiliary_dialog import present
from PySide6.QtCore import Qt,QItemSelectionModel
from PySide6.QtWidgets import (QScrollArea,QDialog,QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,
 QLabel,QPushButton,QComboBox,QLineEdit,QCheckBox,QTabWidget,QGroupBox,QRadioButton,
 QSpinBox,QAbstractItemView,QHeaderView,QApplication)
from .wizard_forms import TheoryEditor,scroll_page
from .workers import LatestWorker
from .table import SnapshotTable
from .atom_table import ClearableTable
from .original_crystal import DEFAULTS,TITLES,NATIVE_KEYS,NATIVE_DEFAULTS,MORPH_KEYS,parse_settings,prepare_operation,canonical,hkl_key
from fglab_core.molecule_settings import MoleculeSettings


class FacetOffsets(QWidget):
    def __init__(self,owner,offsets,default):
        super().__init__(owner);self.offsets=dict(offsets);self.default=default;self.samples={};self.rows=[];self.changed=lambda:None
        root=QHBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(14)
        self.table=ClearableTable();self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.model=SnapshotTable(('Грань (hkl)','Offset [0,1)'),self);self.table.setModel(self.model);self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);self.table.verticalHeader().hide();self.table.selectionModel().selectionChanged.connect(self.select);root.addWidget(self.table,1)
        right=QWidget();col=QVBoxLayout(right);col.setContentsMargins(0,0,0,0);col.setSpacing(10);col.addWidget(QLabel('Offset'));self.entry=QComboBox();self.entry.setEditable(True);self.entry.setFixedHeight(35);col.addWidget(self.entry)
        row=QHBoxLayout();self.set_button=QPushButton('Задать');self.set_button.clicked.connect(self.commit);self.reset_button=QPushButton('Общий offset');self.reset_button.clicked.connect(self.reset);row.addWidget(self.set_button);row.addWidget(self.reset_button);col.addLayout(row);self.message=QLabel();self.message.setWordWrap(True);col.addWidget(self.message);col.addStretch();root.addWidget(right,1);self.setMinimumHeight(155);root.setSpacing(9);col.setSpacing(6);present(self);self.select()
    def fill(self,hkls,samples=None,selection=None):
        key=self.selected() if selection is None else selection;self.samples=samples or {};self.rows=list(dict.fromkeys([hkl_key(h) for h in hkls]+list(self.offsets)));self.model.bind_snapshot(self.rows,[(k,f'{self.offsets[k]:.5f}' if k in self.offsets else 'общий') for k in self.rows])
        if key in self.rows:self.table.selectionModel().select(self.model.index(self.rows.index(key),0),QItemSelectionModel.SelectionFlag.ClearAndSelect|QItemSelectionModel.SelectionFlag.Rows)
        self.select()
    def selected(self):
        rows=self.table.selectionModel().selectedRows();return self.model.ids[rows[0].row()] if rows else None
    def select(self,*args):
        key=self.selected();self.entry.clear();self.entry.setEnabled(key is not None);self.set_button.setEnabled(key is not None);self.reset_button.setEnabled(key is not None)
        if key:self.entry.addItems([str(r['offset']) for r in self.samples.get(key,{}).get('samples',[])]);self.entry.setCurrentText(str(self.offsets.get(key,self.default())))
    def commit(self):
        key=self.selected()
        if key is None:return
        try:
            value=float(self.entry.currentText().replace(',','.'))
            if not math.isfinite(value) or not 0<=value<1:raise ValueError()
        except ValueError:self.message.setText('Offset должен быть в диапазоне [0,1).');return
        self.offsets[key]=value;self.fill(self.rows_as_hkl(),self.samples,selection=key);self.changed();self.message.clear()
    def rows_as_hkl(self):return [list(map(int,k.split())) for k in self.rows]
    def reset(self):
        key=self.selected()
        if key:self.offsets.pop(key,None);self.fill(self.rows_as_hkl(),self.samples,selection=key);self.changed();self.message.clear()


class CrystalOperationDialog(QDialog):
    def __init__(self,owner,kind):
        super().__init__(owner);self.owner=owner;self.kind=kind;self.project_id=owner.store.identity;self.source=owner.cif.get();self.source_stamp=Path(self.source).stat().st_mtime_ns;self.data=copy.deepcopy(DEFAULTS|owner.settings_data|owner._native_settings);self.fields={};self.resources={};self.pending=None;self.busy=False;self.theory=None;self.selected=owner.selected_hkl;self._offset_context=None;self.setWindowModality(Qt.WindowModality.WindowModal)
        defaults=MoleculeSettings().to_dict()
        for key in NATIVE_KEYS:self.data.setdefault(key,owner.preferences.get(key,NATIVE_DEFAULTS[key]))
        self.setWindowTitle('Кристалл · '+TITLES[kind]);self.setMinimumSize(560,320);root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(0)
        self.heading=QLabel(self.windowTitle());self.heading.setObjectName('crDialogHeading');self.heading.setFixedHeight(60);root.addWidget(self.heading);source=QLabel(Path(self.source).name+('   ·   Грань ('+owner.selected_hkl+')' if owner.face() else ''));source.setObjectName('crDialogSource');source.setFixedHeight(35);root.addWidget(source)
        self.book=QTabWidget();self.book.setObjectName('crDialogTabs');root.addWidget(self.book,1);scroll,self.main=scroll_page();self.book.addTab(scroll,'Параметры');self.scope='selected' if owner.face() else 'all'
        if kind=='ae':self.ae()
        elif kind=='rugosity':self.rugosity()
        else:self.bfdh()
        if kind in ('ae','rugosity'):
            group=QWidget();group.setObjectName('crResources');row=QHBoxLayout(group);row.setContentsMargins(18,12,18,12);row.setSpacing(14)
            for key,title in [('cores','Ядра CPU'),('memory_per_core_mb','МБ на ядро (%MaxCore)')]:
                box=QWidget();col=QVBoxLayout(box);col.setContentsMargins(0,0,0,0);col.setSpacing(6);col.addWidget(QLabel(title));f=QSpinBox();f.setRange(1,1048576);f.setFixedHeight(35);f.setValue(int(self.data.get(key,owner.preferences.get(key,defaults[key]))));f.valueChanged.connect(self.invalidate);self.resources[key]=f;col.addWidget(f);row.addWidget(box,1)
            root.addWidget(group)
        foot=QWidget();foot.setObjectName('crDialogFooter');row=QHBoxLayout(foot);row.setContentsMargins(18,12,18,12);self.message=QLabel();self.message.setWordWrap(True);row.addWidget(self.message,1);self.close_button=QPushButton('Отмена');self.close_button.clicked.connect(self.reject);row.addWidget(self.close_button);self.launch_button=QPushButton('Запустить');self.launch_button.setProperty('transferRole','primary');self.launch_button.clicked.connect(self.launch);row.addWidget(self.launch_button);root.addWidget(foot)
        self.worker=LatestWorker(self);self.worker.ready.connect(self.prepared);self.worker.failed.connect(self.failure);self.offset_worker=LatestWorker(self);self.offset_worker.ready.connect(self.offsets_ready);self.offset_worker.failed.connect(self.offsets_failed)
        self.book.currentChanged.connect(self.resize_for_page)
        if self.theory:self.theory.book.currentChanged.connect(self.resize_for_page)
        self.set_theme(getattr(owner,'_studio_palette',None));self.resize_for_page()
    def set_theme(self,p=None):
        if p is None:
            from fglab_core.gui_themes import palette
            p=palette(self.owner.preferences)
        from .crystal_studio import style
        for scroll in self.findChildren(QScrollArea):
            if scroll.widget():scroll.widget().setObjectName('crDialogPage')
        self.setStyleSheet(style(p)+f'''QDialog,QWidget#crDialogPage {{background:{p['toolbar']};}} QLabel#crDialogHeading {{padding:0 19px;font-size:16px;font-weight:650;border-bottom:1px solid {p['outline']};}} QLabel#crDialogSource {{padding:0 18px;font-size:12px;background:{p['raised']};border-bottom:1px solid {p['outline']};color:{p['muted']};}} QTabWidget::pane {{border:0;}} QTabBar::tab {{height:36px;margin:12px 0 0 6px;padding:0 13px;border:1px solid {p['outline']};border-top-left-radius:8px;border-top-right-radius:8px;background:{p['raised']};font-size:12px;}} QTabBar::tab:selected {{background:{p['selected']};border-color:{p['accent']};}} QWidget#crResources,QWidget#crDialogFooter {{background:{p['toolbar']};border-top:1px solid {p['outline']};}} QWidget#crField QLabel {{font-size:11px;font-weight:600;color:{p['muted']};}} QLineEdit,QComboBox,QSpinBox {{background:{p['raised']};font-size:12px;min-height:0;}} QPushButton {{min-height:32px;font-size:12px;padding:0 12px;}} QPushButton[suggestionChip="true"] {{min-height:0;max-height:25px;padding:0 10px;}} QGroupBox {{border:1px solid {p['outline']};border-radius:9px;margin-top:14px;padding-top:15px;background:{p['raised']};}} QGroupBox::title {{subcontrol-origin:margin;left:13px;top:0;font-size:11px;}}''')
    def resize_for_page(self,*args):
        if self.kind=='bfdh':width,height=850,560 if self.advanced_open.isChecked() else 334
        elif self.kind=='rugosity':width,height=850,610 if self.book.currentIndex()==1 else 495
        else:
            width=980;index=self.book.currentIndex();height=680 if index>=2 or index==0 and self.theory.book.currentIndex()==1 else 610
        screen=self.screen().availableGeometry();self.resize(min(width,screen.width()-40),min(height,screen.height()-60))
    def grid(self,parent):
        box=QWidget();box._field_count=0;grid=QGridLayout(box);grid.setContentsMargins(0,0,0,0);grid.setHorizontalSpacing(16);grid.setVerticalSpacing(12);grid.setColumnStretch(0,1);grid.setColumnStretch(1,1);parent.layout().addWidget(box);return box
    def field(self,parent,key,title,options=None,wide=False):
        box=QWidget();box.setObjectName('crField');col=QVBoxLayout(box);col.setContentsMargins(0,0,0,0);col.setSpacing(6);cap=QLabel(title);cap.setWordWrap(True);col.addWidget(cap);value=self.data[key]
        if options:
            f=QComboBox()
            for k,t in (options.items() if isinstance(options,dict) else [(v,v) for v in options]):f.addItem(str(t),k)
            f.setCurrentIndex(next((i for i in range(f.count()) if str(f.itemData(i))==str(value)),-1));f.currentIndexChanged.connect(lambda i,k=key,w=f:self.edit(k,w.itemData(i)))
        else:f=QLineEdit(str(value));f.textChanged.connect(lambda value,k=key:self.edit(k,value))
        f.setFixedHeight(35);f.setMinimumWidth(0);col.addWidget(f);f.setAccessibleName(title)
        if isinstance(parent.layout(),QGridLayout):
            n=parent._field_count
            if wide and n%2:n+=1
            parent.layout().addWidget(box,n//2,n%2,1,2 if wide else 1);parent._field_count=n+(2 if wide else 1)
        else:parent.layout().addWidget(box)
        self.fields[key]=f;return f
    def edit(self,key,value):self.data[key]=value;self.invalidate()
    def group(self,parent,title):box=QGroupBox(title);QVBoxLayout(box);parent.layout().addWidget(box);return box
    def facet_controls(self,parent):
        grid=self.grid(parent)
        for key,title in [('max_index','Максимальный |h,k,l|'),('max_families','Число семейств'),('min_spacing_a','Минимальный d, Å')]:self.field(grid,key,title)
        self.field(grid,'symmetry','Симметрия',{'spacegroup':'Пространственная группа','bravais_friedel':'Bravais–Friedel (явно без погасаний)'})
        for key,title in [('include_hkl','Добавить h k l; …'),('exclude_hkl','Исключить h k l; …')]:self.field(grid,key,title)
    def bfdh(self):
        self.field(self.grid(self.main),'volume','Нормированный объём');self.advanced_open=QCheckBox('Расширенные параметры граней');self.main.layout().addWidget(self.advanced_open);self.advanced=QWidget();QVBoxLayout(self.advanced);self.main.layout().addWidget(self.advanced);self.facet_controls(self.advanced);self.advanced.hide();self.advanced_open.toggled.connect(self.advanced.setVisible);self.advanced_open.toggled.connect(self.resize_for_page);self.main.layout().addStretch()
    def rugosity(self):
        row=QHBoxLayout();self.scope_buttons={}
        for value,title in [('selected','Выбранная грань'),('all','Все грани BFDH')]:
            b=QRadioButton(title);b.setChecked(self.scope==value);b.setEnabled(value!='selected' or bool(self.owner.face()));b.toggled.connect(lambda on,v=value:self.set_scope(v) if on else None);row.addWidget(b);self.scope_buttons[value]=b
        self.main.layout().addLayout(row);grid=self.grid(self.main);mode=self.field(grid,'termination_mode','Завершения',{'scan':'Перебор срезов','manual':'Заданный offset'},wide=True);self.field(grid,'offset','Offset [0,1)');self.field(grid,'offset_samples','Число срезов');mode.currentIndexChanged.connect(self.rugosity_dependencies);self.rugosity_dependencies();self.main.layout().addStretch();scroll,body=scroll_page();self.book.addTab(scroll,'Сетка / грани');grid=self.grid(body)
        for key,title in [('probe_radius_a','Радиус пробы, Å'),('grid_step_a','Шаг сетки, Å')]:self.field(grid,key,title)
        self.facet_controls(self.group(body,'Морфология для анализа всех граней'));body.layout().addStretch()
    def rugosity_dependencies(self,*args):self.fields['offset'].setEnabled(self.data['termination_mode']=='manual');self.fields['offset_samples'].setEnabled(self.data['termination_mode']=='scan')
    def set_scope(self,value):self.scope=value;self.invalidate()
    def ae(self):
        data=MoleculeSettings().to_dict();data.update({k:self.data[k] for k in NATIVE_KEYS});data.update(functional=self.data['ae_functional'],basis=self.data['ae_basis'],solvent='gas');self.theory_data=data;self.theory=TheoryEditor(data,shared=data);self.theory.set_optimization_enabled(False)
        self.theory.controls['functional'].entry.setFixedHeight(35);self.theory.controls['basis'].entry.setFixedHeight(35);self.theory.controls['charge'].parentWidget().hide();self.theory.controls['solvent'].parentWidget().hide()
        for key,row in self.theory.rows.items():
            if key.startswith('opt_'):row.hide()
        self.book.insertTab(0,self.theory,'Уровень теории');self.theory.changed.connect(self.invalidate);grid=self.grid(self.main)
        for key,title in [('ae_radius_a','Максимальный COM-радиус, Å'),('ae_layer_periods','Толщина слоя, число d_hkl')]:self.field(grid,key,title)
        self.field(grid,'ae_counterpoise','Дополнительный CP',{'нет':'Нет','да':'Да'});self.main.layout().addStretch();scroll,body=scroll_page();self.book.addTab(scroll,'Сходимость / грани');grid=self.grid(body)
        for key,title in [('ae_min_radius_a','Первый радиус проверки, Å'),('ae_radius_step_a','Шаг радиуса, Å'),('ae_tolerance_kjmol','Допуск последней оболочки, кДж/моль'),('volume','Нормированный объём')]:self.field(grid,key,title)
        self.facet_controls(self.group(body,'Исследуемые семейства граней'));scroll,endings=scroll_page();self.book.addTab(scroll,'Слои / завершения');grid=self.grid(endings)
        for key,title,options in [('ae_termination_mode','Завершения',{'selected':'Выбранные offsets','scan':'Перебор завершений'}),('ae_offset','Общий offset [0,1)',None),('ae_offset_samples','Число срезов scan',None),('ae_termination_policy','Выбор в scan',{'slowest':'Медленное присоединение','fastest':'Быстрое присоединение'})]:self.field(grid,key,title,options)
        value=self.data['ae_selected_offsets'];offsets=json.loads(value) if isinstance(value,str) else value;self.offset_editor=FacetOffsets(self,offsets,lambda:self.data['ae_offset']);self.offset_editor.changed=self.invalidate;endings.layout().addWidget(self.offset_editor,1);self.offset_editor.fill([f['hkl'] for f in self.owner.active_morphology()['facets']],(self.owner.summary or {}).get('rugosity',{}));self.refresh_button=QPushButton('Обновить список граней');self.refresh_button.clicked.connect(self.refresh_offsets);endings.layout().addWidget(self.refresh_button);self.book.setCurrentIndex(0)
    def source_current(self):
        return self.owner.store.identity==self.project_id and self.owner.cif.get()==self.source and Path(self.source).is_file() and Path(self.source).stat().st_mtime_ns==self.source_stamp
    def offset_context(self):return self.owner.store.identity,self.owner.cif.get(),Path(self.source).stat().st_mtime_ns,canonical({k:self.data[k] for k in MORPH_KEYS})
    def refresh_offsets(self):
        try:
            if not self.source_current():raise ValueError('Источник изменён. Откройте параметры заново.')
            settings=self.settings();source=self.source;ctx=self.offset_context();self._offset_context=ctx;self.refresh_button.setEnabled(False)
        except (ValueError,TypeError,OSError) as error:self.failure(error);return
        def work(cancel):
            from fglab_core.crystal import read_crystal
            from fglab_core.crystal_analysis import facets
            return ctx,[list(f.hkl) for f in facets(read_crystal(source,allow_p1=settings['symmetry']=='bravais_friedel'),settings)]
        self.offset_worker.submit(work)
    def offsets_ready(self,packet):
        self.refresh_button.setEnabled(True);ctx,rows=packet
        if not self.source_current() or ctx!=self._offset_context or ctx!=self.offset_context():return
        self.offset_editor.fill(rows,(self.owner.summary or {}).get('rugosity',{}))
    def offsets_failed(self,error):self.refresh_button.setEnabled(True);self.failure(error)
    def settings(self):
        data=copy.deepcopy(self.data)
        if self.theory:data.update({k:self.theory_data[k] for k in NATIVE_KEYS});data.update(ae_functional=self.theory_data['functional'],ae_basis=self.theory_data['basis'],ae_selected_offsets=dict(self.offset_editor.offsets))
        s=parse_settings(data);defaults=MoleculeSettings().to_dict()
        if not 0<=s['offset']<1 or not 0<=s['ae_offset']<1 or any(not math.isfinite(v) or not 0<=v<1 for v in s['ae_selected_offsets'].values()):raise ValueError('Offset должен быть в диапазоне [0,1).')
        for key in ('cores','memory_per_core_mb'):s[key]=self.resources[key].value() if key in self.resources else self.owner.preferences.get(key,defaults[key])
        from fglab_core.task_resources import apply
        apply(s)
        if self.kind=='ae':s['scf_maxiter']=int(s['scf_maxiter']);s['orca_grid']=int(s['orca_grid']);s['solvent']='gas'
        return s
    def invalidate(self,*args):
        self.pending=None;self._offset_context=None
        if hasattr(self,'message') and not self.busy:self.message.clear()
    def launch(self):
        if self.busy:return
        try:
            if not self.source_current():raise ValueError('Источник изменён. Откройте параметры заново.')
            settings=self.settings();source=self.source;selected=self.owner.selected_hkl;scope=self.scope;store=self.owner.store;reference=str(self.owner.folder) if self.owner.folder else None;self.pending=(source,canonical(settings),scope,selected);self.busy=True;self.launch_button.setEnabled(False);self.message.setText('Подготовка расчёта…');kind=self.kind
            self.worker.submit(lambda cancel:prepare_operation(store,source,settings,kind,scope,selected,reference,True))
        except (ValueError,TypeError,OSError) as error:self.failure(error)
    def prepared(self,operation):
        try:
            current=(self.owner.cif.get(),canonical(self.settings()),self.scope,self.owner.selected_hkl)
            if not self.source_current() or self.pending!=current or Path(operation['source']).stat().st_mtime_ns!=operation['source_stamp']:raise ValueError('Параметры изменились. Нажмите «Запустить» снова.')
            self.pending=None;self.busy=False;self.owner.launch_operation(operation,self)
        except (ValueError,TypeError,OSError) as error:self.failure(error)
    def failure(self,error):self.pending=None;self.busy=False;self.launch_button.setEnabled(True);self.message.setText(str(error))
    def idle(self):return self.worker.idle() and self.offset_worker.idle()
    def shutdown(self):self.worker.close();self.offset_worker.close();self.close()
    def done(self,result):self.pending=None;self._offset_context=None;self.worker.cancel();self.offset_worker.cancel();super().done(result)
