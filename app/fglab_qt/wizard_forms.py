"""Qt widgets for original property declarations, without a Tk interpreter."""
from .file_dialogs import get_open_file_name
from PySide6.QtCore import QObject,Signal,QTimer,Qt
from PySide6.QtWidgets import QSizePolicy,QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QGridLayout, QGroupBox, QScrollArea, QLayout, QLineEdit, QComboBox, QCheckBox, QPushButton, QLabel, QTabWidget, QFileDialog,QPlainTextEdit
from fglab_qt.message_boxes import MessageBox as QMessageBox
from fglab_core.molecule_settings import MoleculeSettings,SOLVENTS
from fglab_core.molecule_catalog import METHODS,BASES,normalized
from .original_property_builders import OriginalPropertyBuilders
from .wizard_widgets import SuggestionEntry,SegmentedChoice
from fglab_core.orca_defaults import KEYWORDS,visible,mark
from .wizard_solvents import SolventCombo,SolventPicker,OTHER
from . import wizard_studio as studio


def scroll_page(parent=None, *, compact=False):
    scroll=QScrollArea(parent);scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    host=QWidget();layout=QVBoxLayout(host);layout.setContentsMargins(12,12,12,12);layout.setSpacing(3);layout.setAlignment(Qt.AlignmentFlag.AlignTop)
    if compact:
        scroll.setProperty('wizScroll',True)
        host.setProperty('wizPage',True)
        layout.setContentsMargins(1,8,7,3);layout.setSpacing(6)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setWidget(host);return scroll,host


from .qt_state import FieldValue,fields,FormFields
from functools import lru_cache

@lru_cache(maxsize=1)
def boolean_settings():
    return frozenset(k for k,v in MoleculeSettings().to_dict().items() if isinstance(v,bool))

def variables(data):return fields(data)

# Compact captions for the Wizard grid. Original names and ORCA details
# remain in the tooltips, accessibility metadata, and field declarations.
_CAPTIONS={
    'scf_convergence_aid':'Помощь SCF',
    'scf_maxiter':'Лимит итераций SCF',
    'opt_maxiter':'Лимит шагов',
    'opt_coordsys':'Тип координат',
    'opt_cartfallback':'Переход к декартовым',
    'opt_inhess':'Модель гессиана',
    'opt_maxstep':'Макс. шаг, а.е.',
    'opt_trust':'Радиус Trust, а.е.',
    'opt_calc_hess':'Рассчитать гессиан',
    'opt_recalc_hess':'Пересчёт гессиана',
    'opt_custom_tolerances':'Свои критерии',
    'freq_project_tr':'Убрать сдвиги и вращения',
    'freq_trans_invar':'Инвариантность сдвига',
    'freq_qrrho_ref_cm1':'Частота QRRHO, см⁻¹',
    'freq_cutoff_cm1':'Отсечка частот, см⁻¹',
    'mbis_largeprint':'Вывод мультиполей',
    'mbis_origin':'Центр мультиполей',
    'td_soc':'Спин-орбитальная связь',
    'td_ewin_custom':'Своё окно энергий',
    'td_nto':'Сохранить NTO',
    'td_nto_states':'Состояния NTO',
    'td_maxdim':'Подпространство / корень',
    'td_nguessmat':'Размер матрицы Guess',
    'excited_solver_defaults':'Расширенный TD-решатель',
    'excited_keep_first':'Первая плотность как эталон',
    'frequency_scale_auto':'Автомасштаб частот',
    'ir_thermochemistry':'ΔG° образования',
    'pes_steps':'Число шагов',
    'pes_relaxed':'Релаксация прочих координат',
    'pes_custom_start':'Своя начальная точка',
    'pes_use_end':'Задать конечную точку',
    'pes_reuse_previous':'Поза с прошлого шага',
    'nmr_frequency_mhz':'Частота ¹H, МГц',
    'nmr_equivalent_atoms':'Группы эквивалентных атомов',
    'nmr_j_basis':'Базис J',
    'nmr_equiv_tolerance_ppm':'Допуск автоэквив., ppm',
    'symmetry_number':'Число симметрии σ',
    'electronic_degeneracy':'Электронное вырождение',
    'esd_gs_optimize':'Оптимизировать S₀',
    'esd_reuse':'Повторно использовать кэш',
    'esd_single_modes':'Спектры отдельных мод',
    'esd_convder':'Сходимость производных',
    'esd_printvib':'Вывод HT-производных',
    'esd_allow_gs_imaginary':'Разрешить мнимые моды GS',
    'epr_atom_isotopes':'Изотопы атомов, JSON',
}


class PropertyForm(QObject,OriginalPropertyBuilders):
    changed=Signal()
    rebuildRequested=Signal()
    def __init__(self,owner,instance,data,basic,advanced,*,book=None):
        super().__init__(owner);self.owner=owner;self.instance=instance;self.key=instance.split('__')[0]
        self.vars=FormFields(data,self);self.data=data;self.basic=basic;self.advanced=advanced
        self.widgets=[];self.fields={};self.declarations=[];self.traces=[];self._refreshing=True
        self.book=book;self.grids={};self.compact_groups=self.key in ('vibronic','epr');self.section_pages={};self.sections={}
        if book is not None:
            if self.key not in ('vibronic','epr'):basic.layout().addWidget(studio.text('Основное','section'))
            self.grids[basic]=studio.FieldGrid(basic,layout=basic.layout())
            self.grids[advanced]=studio.FieldGrid(advanced,layout=advanced.layout())
            basic.setProperty('wizPropertyGroup','basic');advanced.setProperty('wizPropertyGroup','advanced')
        getattr(self,'build_'+self.key)()
        self._refreshing=False;self.refresh()
    def add_control(self,parent,widget,*,wide=False):
        grid=self.grids.get(parent)
        if grid:grid.add(widget,wide=wide)
        else:parent.layout().addWidget(widget)
    def new_section_page(self,title,group):
        scroll,host=scroll_page(compact=True)
        host.setProperty('wizPropertyGroup',group)
        self.grids[host]=studio.FieldGrid(host,layout=host.layout())
        self.book.addTab(scroll,title)
        self.sections[title]=scroll
        return host
    def group(self,parent,title):
        if self.book is not None:
            # Top-level advanced groups are tabs. Related subgroups remain
            # together, and ESD/EPR keep their explicit scientific pages.
            if parent is self.advanced and self.key not in ('vibronic','epr'):
                names={
                    'excited_opt':{'Davidson / TDDFT':'TD-решатель','Орбитальное окно':'Окно / NTO / растворитель','NTO':'Окно / NTO / растворитель','Отклик растворителя':'Окно / NTO / растворитель'},
                    'uv':dict.fromkeys(('Орбитальное окно','NTO','Отклик растворителя'),'Дополнительные опции'),
                    'ir':dict.fromkeys(('Численный гессиан','Анализ гессиана','Термохимия ORCA','Дополнительный отклик'),'Дополнительные опции'),
                    'nmr':{**dict.fromkeys(('Референс TMS','J-константы · ORCA SSALL','GIAO / спектральная модель'),'Дополнительные опции'),'Магнитный CP-SCF · eprnmr':'Магнитный CP-SCF'},
                    'reorganization':{'Численный гессиан':'Huang–Rhys','Анализ гессиана':'Huang–Rhys','CP-SCF':'Huang–Rhys'},
                }.get(self.key,{})
                section=names.get(title,title)
                if section not in self.section_pages:
                    self.section_pages[section]=self.new_section_page(section,'advanced')
                parent=self.section_pages[section]
            frame,layout=studio.panel(role='section',margins=(9,6,9,7) if self.compact_groups else (11,10,11,12))
            if self.compact_groups:layout.setSpacing(4)
            layout.addWidget(studio.text(title,'section'))
            body=QWidget();body.section_frame=frame;layout.addWidget(body);self.grids[body]=studio.FieldGrid(body)
            self.add_control(parent,frame,wide=True)
            return body
        box=QGroupBox(title);layout=QVBoxLayout(box);layout.setContentsMargins(8,12,8,8);layout.setSpacing(3)
        parent.layout().addWidget(box);return box
    def row(self,parent):
        row=QWidget();layout=QHBoxLayout(row);layout.setContentsMargins(0,0,0,0)
        self.add_control(parent,row,wide=True);return row
    def field(self,parent,title,key,options=None,when=None,tip=None,changed=None):
        if self.book is not None and self.key=='uv' and key=='soc_printlevel':parent=self.basic
        variable=self.vars[key]
        value=visible(self.data,key,variable.get())
        if self.book is None:
            row=QWidget();layout=QHBoxLayout(row);layout.setContentsMargins(0,3,0,3);label=QLabel(title);layout.addWidget(label,1)
        if self.book is not None and key.endswith(('functional','basis')):
            w=SuggestionEntry(METHODS if key.endswith('functional') else BASES,studio=True)
            w.set_value(variable.get());w.edited.connect(lambda value:self.edit(variable,value,changed))
        elif key in boolean_settings():
            w=QCheckBox();w.setChecked(bool(variable.get()));w.toggled.connect(lambda v:self.edit(variable,v,changed))
        elif options:
            if not isinstance(options,dict):options={str(v):str(v) for v in options}
            w=QComboBox()
            if key in KEYWORDS:w.addItem('По умолчанию','')
            for choice,text in options.items():
                if key not in KEYWORDS or choice!='default':w.addItem(str(text),choice)
            w.setCurrentIndex(next((i for i in range(w.count()) if str(w.itemData(i))==str(value)),0))
            w.currentIndexChanged.connect(lambda i:self.edit(variable,w.itemData(i),changed))
        else:
            w=QLineEdit(str(value));w.textEdited.connect(lambda value:self.edit(variable,value,changed))
        if key in KEYWORDS and isinstance(w,QLineEdit):w.setPlaceholderText('По умолчанию')
        w.setMinimumWidth(0);w.setToolTip(tip or title);w.setObjectName('setting_'+key)
        if self.book is None:
            w.setMaximumWidth(315);layout.addWidget(w,1);parent.layout().addWidget(row)
        else:
            flexible=isinstance(w,SuggestionEntry)
            wide=flexible or key=='esd_method' or any(x in key for x in ('isotopes','enrichment','reference_file','embedding_cif'))
            label=self.grids[parent].add_field(title,w,caption=_CAPTIONS.get(key),tip=tip,
                                              toggle=isinstance(w,QCheckBox),wide=wide,flexible=flexible)
            if flexible:w.entry.setAccessibleName(title)
        self.fields[key]=w
        scope=parent
        while scope is not None and not scope.property('wizPropertyGroup'):scope=scope.parentWidget()
        group=scope.property('wizPropertyGroup') if scope is not None else 'advanced' if self.is_below(parent,self.advanced) else 'basic'
        self.widgets.append((w,when,label,variable));self.declarations.append({'key':key,'title':title,'options':options,'enabled':when is None or bool(when()),'page':group})
        return w
    @staticmethod
    def is_below(widget,parent):
        while widget:
            if widget is parent:return True
            widget=widget.parentWidget()
        return False
    def edit(self,variable,value,changed=None):
        if self._refreshing:return
        key=variable.key
        if key in KEYWORDS:mark(self.data,key,str(value).strip()=='')
        if key not in KEYWORDS or str(value).strip()!='':variable.set(value)
        if key in ('td_maxiter','td_maxdim') and self.key=='excited_opt' and value=='':self.vars['excited_solver_defaults'].set(False)
        if changed:changed()
        self.refresh();self.changed.emit()
    def refresh(self):
        if self._refreshing:return
        self._refreshing=True
        try:
            if hasattr(self,'scale_caption'):
                from fglab_core.frequency_scaling import selection
                mode=self.vars['frequency_scale_mode'].get()
                if mode=='auto' or not mode and self.vars['frequency_scale_auto'].get():
                    result=selection(self.data)
                    for key,section in [('frequency_scale','spectrum'),('thermochemistry_scale','thermochemistry')]:self.vars[key].set(f"{result[section]['value']:.6g}")
                    statuses={'tabulated':'табличный','estimated_transfer':'оценка по близкому уровню','estimated_ratio':'оценка по отношению F/ZPE','uncalibrated_identity':'нет калибровки, без поправки'}
                    f,z=result['spectrum'],result['thermochemistry'];self.scale_caption.setText(f"ИК {f['value']:.6g} · {statuses[f['match']]}; термохимия {z['value']:.6g} · {statuses[z['match']]}")
                else:self.scale_caption.setText('Без масштабирования · коэффициент 1' if mode=='off' else 'Ручной выбор')
            for w,condition,label,var in self.widgets:
                enabled=condition is None or bool(condition());w.setEnabled(enabled);label.setEnabled(enabled)
                value=visible(self.data,var.key,var.get())
                blocked=w.blockSignals(True)
                if isinstance(w,SuggestionEntry):
                    if not w.entry.hasFocus():w.set_value(value)
                elif isinstance(w,QCheckBox):w.setChecked(bool(value))
                elif isinstance(w,QComboBox):w.setCurrentIndex(next((i for i in range(w.count()) if str(w.itemData(i))==str(value)),0))
                elif not w.hasFocus():w.setText(str(value))
                if var.key.endswith('basis'):
                    functional=var.key[:-5]+'functional'
                    owned=functional in self.vars and normalized(self.vars[functional].get()) in ('r2scan3c','gfnff','nativegfn2xtb','nativespgfn2xtb')
                    if isinstance(w,SuggestionEntry):w.set_owned(owned)
                    if owned:
                        if not isinstance(w,SuggestionEntry):w.setText('(задано методом)')
                        w.setEnabled(False)
                w.blockSignals(blocked)
                if self.book is not None and isinstance(w,QCheckBox):w.setText('Включено' if value else 'Выключено')
            if hasattr(self,'charge_groups'):
                for name,group in self.charge_groups.items():
                    active=name==self.vars['charge_method'].get()
                    getattr(group,'section_frame',group).setVisible(active)
            if hasattr(self,'pes_preview'):self.refresh_pes()
            if hasattr(self,'preset_segments'):
                presets={'VG','AHAS','AH'}
                method=self.data['esd_method'] if self.data['esd_method'] in presets else None
                if method!=self.preset_segments.value:self.preset_segments.set_value(method)
            if hasattr(self,'hydrogen_groups_button'):
                self.hydrogen_groups_button.setEnabled(self.vars['nmr_equivalence'].get()=='manual' and 'H' in self.vars['nmr_nuclei'].get() and self.owner.model.snapshot is not None)
            self.owner.refresh_property_optimizer(self.key)
        finally:self._refreshing=False
    def scan_preview(self,parent):
        self.pes_summary=studio.text(wrap=True);self.add_control(parent,self.pes_summary,wide=True)
        from .wizard_pes_list import ScanPoints
        self.pes_preview=ScanPoints();self.add_control(parent,self.pes_preview,wide=True)
        self.pes_preview_key=None
    def refresh_pes(self):
        from fglab_core.pes import validate_scan,coordinate,KINDS
        from fglab_core.models import InputError
        from types import SimpleNamespace
        keys=tuple(k for k in self.data if k.startswith('pes_'))
        target=self.owner.model.targets.get(self.instance)
        cache=(id(self.owner.model.snapshot),target,tuple(str(self.data[k]) for k in keys))
        if cache==self.pes_preview_key:return
        self.pes_preview_key=cache
        try:
            mol=self.owner.molecule; settings=SimpleNamespace(**{k:self.data[k] for k in keys})
            atoms=validate_scan(mol,settings)
            start=float(settings.pes_start_value) if settings.pes_custom_start else coordinate(mol.xyz,atoms,settings.pes_coordinate)
            unit=KINDS[settings.pes_coordinate][2];last=start+settings.pes_steps*settings.pes_step
            note='Оценка по исходной геометрии: ' if target=='optimized' and not settings.pes_custom_start else ''
            self.pes_summary.setText(f'{note}{start:.6g} → {last:.6g} {unit} · {settings.pes_steps+1} точек, включая начальную')
            self.pes_preview.configure(start,settings.pes_step,settings.pes_steps+1,unit)
            self.pes_preview.show()
        except (InputError,ValueError,TypeError,AttributeError) as error:
            self.pes_summary.setText(str(error) if self.data.get('pes_atoms') else 'Выберите атомы, чтобы увидеть диапазон и все точки.')
            self.pes_preview.hide()
    def action(self,parent,title,callback):
        button=studio.button(title) if self.book is not None else QPushButton(title)
        button.clicked.connect(lambda checked=False:callback())
        if title=='Выбор атомов' and self.book is not None:
            button.setProperty('wizButton','primary');button.setSizePolicy(QSizePolicy.Policy.Maximum,QSizePolicy.Policy.Fixed)
            self.grids[parent].add_field('',button)
        else:self.add_control(parent,button,wide=True)
        return button
    def readonly(self,parent,title,value):
        field=QLineEdit(value);field.setReadOnly(True)
        if self.book is not None:
            self.grids[parent].add_field(title,field)
        else:
            row=QWidget();form=QFormLayout(row);form.addRow(title,field);parent.layout().addWidget(row)
    def pages(self,parent,names):
        if self.book is not None:
            group=parent.property('wizPropertyGroup')
            return [self.new_section_page(title,group) for title in names]
        book=QTabWidget();parent.layout().addWidget(book,1);pages=[]
        for title in names:
            scroll,host=scroll_page();book.addTab(scroll,title);pages.append(host)
        return pages
    def scaling_caption(self,parent):
        self.scale_caption=studio.text(wrap=True);self.add_control(parent,self.scale_caption,wide=True)
    def rebuild(self):self.rebuildRequested.emit()
    def pick_callback(self,key):return lambda:self.owner.pick_atoms(key)
    def file_choice(self,parent,title,key,file_filter):
        field=self.field(parent,title,key);self.action(parent,'Выбрать CIF…',lambda:self.browse(key,file_filter))
    def browse(self,key,file_filter,reference=False):
        path,_=get_open_file_name(self.owner,'Выбрать файл','',file_filter)
        if path:
            self.vars[key].set(path)
            if reference:self.vars['nmr_reference'].set('saved')
            self.refresh();self.changed.emit()
    def enable_soc(self):
        if not self.vars['td_soc'].get():return
        try:missing=int(self.vars['triplets'].get())<1 or int(self.vars['singlets'].get())<1
        except ValueError:missing=True
        if missing:
            if QMessageBox.question(self.owner,'SOC','Добавить синглетные и триплетные корни для SOC?')==QMessageBox.StandardButton.Yes:
                n=max(1,int(self.vars['singlets'].get() or 1));self.vars['singlets'].set(n);self.vars['triplets'].set(n)
            else:self.vars['td_soc'].set(False)


# Same choices/order as molecule_wizard_controls.TheoryEditor.
THEORY=[('Точность SCF','scf_convergence',{'normal':'NormalSCF','strong':'StrongSCF','tight':'TightSCF','verytight':'VeryTightSCF'}),
('Решатель SCF','scf_solver',{'auto':'Авто · DIIS / AutoTRAH','diis':'DIIS','soscf':'DIIS → SOSCF','trah':'TRAH'}),
('Помощь сходимости SCF','scf_convergence_aid',{'normal':'NormalConv','slow':'SlowConv','veryslow':'VerySlowConv'}),
('Максимум итераций SCF','scf_maxiter',None),('Интегралы / RI','orca_acceleration',{'none':'Без RI / COSX','rijcosx':'RIJCOSX (чистый DFT: RI-J)','rij':'RI-J','rijk':'RIJK'}),
('Численная сетка','orca_grid',{'1':'DEFGRID1','2':'DEFGRID2','3':'DEFGRID3'}),
('Критерии сходимости','opt_convergence',{'normal':'Opt','tight':'TightOpt','verytight':'VeryTightOpt'}),
('Максимум шагов геометрии','opt_maxiter',None),('Координаты оптимизации','opt_coordsys',{'redundant':'Внутренние · redundant','cartesian':'Декартовы · cartesian'}),
('Шаг оптимизатора','opt_step',{'rfo':'RFO','qn':'Quasi-Newton'}),('Cartesian fallback','opt_cartfallback',None),
('Начальный модельный гессиан','opt_inhess',{'default':'По умолчанию ORCA','unit':'Unit','Lindh':'Lindh','Almloef':'Almlöf','Swart':'Swart','Schlegel':'Schlegel'}),
('Максимальный шаг, а.е.','opt_maxstep',None),('Trust, а.е. (−: фиксированный)','opt_trust',None),('Обновление гессиана','opt_hessian_update',{'BFGS':'BFGS','Powell':'Powell'}),
('Вычислить начальный гессиан','opt_calc_hess',None),('Пересчёт гессиана (0 — не задавать)','opt_recalc_hess',None),('Свои численные критерии','opt_custom_tolerances',None),
('TolE, Eh','opt_tol_e',None),('TolMaxG, Eh/bohr','opt_tol_maxg',None),('TolRMSG, Eh/bohr','opt_tol_rmsg',None),('TolMaxD, а.е.','opt_tol_maxd',None),('TolRMSD, а.е.','opt_tol_rmsd',None)]


class TheoryEditor(QWidget):
    changed=Signal(str)
    def __init__(self,data,parent=None,*,book=None,shared=None,studio_layout=False):
        super().__init__(parent);self.data=data;self.shared=shared;self._sync=False;self.optimization_enabled=True;self.editing=True;self.state_locked=False
        self.book=book or QTabWidget(self);self.controls={};self.rows={};self.studio_layout=studio_layout
        if studio_layout:
            self.init_studio(book)
            self.refresh()
            return
        if book is None:
            layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.addWidget(self.book)
        self.basic=QWidget();layout=QVBoxLayout(self.basic);layout.setContentsMargins(12,12,12,12);layout.setSpacing(5)
        self.advanced_scroll,self.advanced=scroll_page()
        self.book.addTab(self.basic,'Базовые настройки');self.book.addTab(self.advanced_scroll,'Продвинутые настройки')
        levels=QWidget();columns=QGridLayout(levels);columns.setContentsMargins(0,0,0,0);columns.setHorizontalSpacing(12);columns.setVerticalSpacing(5)
        for col,(title,key,choices) in enumerate([('Метод / функционал','functional',METHODS),('Базисный набор','basis',BASES)]):
            label=QLabel(title);label.setStyleSheet('font-weight:600;');columns.addWidget(label,0,col)
            w=SuggestionEntry(choices);w.set_value(data[key]);w.edited.connect(lambda value,k=key:self.edit(k,value));self.controls[key]=w;columns.addWidget(w,1,col)
            columns.setColumnStretch(col,1)
        layout.addWidget(levels)
        compact=QWidget();form=QFormLayout(compact);form.setContentsMargins(0,0,0,0)
        state=QWidget();row=QHBoxLayout(state);row.setContentsMargins(0,0,0,0)
        for title,key in [('Заряд, e','charge'),('Спин 2S+1','multiplicity')]:
            row.addWidget(QLabel(title));w=QLineEdit(str((shared or data)[key]));w.setFixedWidth(62)
            w.textEdited.connect(lambda value,k=key:self.edit_state(k,value));w.setEnabled(shared is not None);self.controls[key]=w;row.addWidget(w)
        row.addStretch();form.addRow(state)
        medium=QWidget();row=QHBoxLayout(medium);row.setContentsMargins(0,0,0,0)
        for title,key,options in [('Растворитель','solvent',SOLVENTS),('Модель','solvation_model',{'cpcm':'CPCM','smd':'SMD','cosmo':'COSMO'})]:
            row.addWidget(QLabel(title));w=self.combo(key,options);row.addWidget(w,1)
        form.addRow(medium);layout.addWidget(compact);layout.addStretch(1)
        for title,key,options in THEORY:
            host=QWidget();form=QHBoxLayout(host);form.setContentsMargins(0,3,0,3);form.addWidget(QLabel(title),1)
            if key in boolean_settings():
                w=QCheckBox();w.setChecked(bool(data[key]));w.toggled.connect(lambda value,k=key:self.edit(k,value))
            elif options:w=self.combo(key,options)
            else:
                w=QLineEdit(str(data[key]));w.setMaximumWidth(290);w.textEdited.connect(lambda value,k=key:self.edit(k,value))
            if key in KEYWORDS and isinstance(w,QLineEdit):w.setPlaceholderText('По умолчанию')
            self.controls[key]=w;self.rows[key]=host;form.addWidget(w,1);self.advanced.layout().addWidget(host)
        self.advanced.layout().addStretch(1);self.refresh()
    def init_studio(self,book):
        if book is None:
            studio.style_tabs(self.book)
            layout=studio.column(self,spacing=0);layout.addWidget(self.book)
        base_scroll,self.basic=scroll_page(compact=True)
        self.book.addTab(base_scroll,'Теория' if book is not None else 'Основные')
        self.basic_scroll=base_scroll
        levels=QWidget();self.basic.layout().addWidget(levels)
        grid=studio.FieldGrid(levels,count=2,min_column_width=135)
        for title,key,choices in [('Метод / функционал','functional',METHODS),('Базисный набор','basis',BASES)]:
            widget=SuggestionEntry(choices,studio=True)
            widget.set_value(self.data[key]);widget.entry.setAccessibleName(title)
            widget.edited.connect(lambda value,k=key:self.edit(k,value));self.controls[key]=widget
            grid.add_field(title,widget,flexible=True)
        environment=QWidget();self.basic.layout().addWidget(environment)
        grid=studio.FieldGrid(environment,count=2)
        for title,key in [('Заряд','charge'),('Мультиплетность (2S+1)','multiplicity')]:
            widget=QLineEdit(str((self.shared or self.data)[key]))
            widget.textEdited.connect(lambda value,k=key:self.edit_state(k,value))
            self.controls[key]=widget;grid.add_field(title,widget)
        for title,key,options in [('Растворитель','solvent',SOLVENTS),
                ('Модель сольватации','solvation_model',{'cpcm':'CPCM','smd':'SMD','cosmo':'COSMO'})]:
            grid.add_field(title,self.combo(key,options))
        self.advanced_tabs=[]
        for n,(title,definitions) in enumerate(zip(
            ('SCF и интегралы','Оптимизация геометрии','Критерии оптимизации'),
            (THEORY[:6],THEORY[6:17],THEORY[17:]))):
            if not n or book is None:
                scroll,host=scroll_page(compact=True)
                label='ORCA / SCF' if book is not None else ('SCF и интегралы','Оптимизация','Критерии')[n]
                index=self.book.addTab(scroll,label)
                if label!=title and book is None:self.book.setTabToolTip(index,title)
                self.advanced_tabs.append(scroll)
                if not n:self.advanced_scroll,self.advanced=scroll,host
            frame,layout=studio.panel(role='section',margins=(11,10,11,12))
            layout.addWidget(studio.text(title,'section'));host.layout().addWidget(frame)
            area=QWidget();layout.addWidget(area)
            grid=studio.FieldGrid(area,count=3 if book is not None else 2,
                                  min_column_width=171 if book is not None else 145)
            for caption,key,options in definitions:
                default=self.data[key]
                if key in boolean_settings():
                    w=QCheckBox();w.setChecked(bool(default));w.toggled.connect(lambda value,k=key:self.edit(k,value))
                elif options:w=self.combo(key,options)
                else:
                    w=QLineEdit(str(default));w.textEdited.connect(lambda value,k=key:self.edit(k,value))
                if key in KEYWORDS and isinstance(w,QLineEdit):w.setPlaceholderText('По умолчанию')
                self.controls[key]=w
                self.rows[key]=grid.add_field(caption,w,caption=_CAPTIONS.get(key),toggle=isinstance(w,QCheckBox))

    def combo(self,key,options):
        if key=='solvent':
            w=SolventCombo()
            w.fill(self.data[key],self.data['solvation_model']);self.controls[key]=w
            w.activated.connect(lambda i:self.select_solvent(w,w.itemData(i)))
            return w
        w=QComboBox()
        if key in KEYWORDS:w.addItem('По умолчанию','')
        for value,text in options.items():
            if key not in KEYWORDS or value!='default':w.addItem(text,value)
        w.setCurrentIndex(next((i for i in range(w.count()) if str(w.itemData(i))==str(visible(self.data,key,self.data[key]))),0));self.controls[key]=w
        w.currentIndexChanged.connect(lambda i:self.edit(key,w.itemData(i)));return w
    def select_solvent(self,combo,value):
        if value==OTHER:
            dialog=SolventPicker(self,self.data['solvation_model'],self.data['solvent'])
            value=dialog.value if dialog.exec() else None;dialog.deleteLater()
            combo._filled=None
        if value is not None:self.edit('solvent',value)
        self.refresh()
    def edit_state(self,key,value):
        if self._sync:return
        if self.shared is not None:self.shared[key]=value
        self.data[key]=value;self.changed.emit(key)
    def edit(self,key,value):
        if self._sync:return
        if key in KEYWORDS:mark(self.data,key,str(value).strip()=='')
        if key not in KEYWORDS or str(value).strip()!='':self.data[key]=value
        self.refresh();self.changed.emit(key)
    def refresh(self,*,force_values=False):
        self._sync=True
        try:
            composite=normalized(self.data['functional'])=='r2scan3c'
            for key,w in self.controls.items():
                value=(self.shared or self.data)[key] if key in ('charge','multiplicity') else visible(self.data,key,self.data[key])
                blocked=w.blockSignals(True)
                if isinstance(w,SuggestionEntry):
                    if force_values or not w.entry.hasFocus():w.set_value(value)
                    if key=='basis':w.set_owned(normalized(self.data['functional']) in ('r2scan3c','gfnff','nativegfn2xtb','nativespgfn2xtb'))
                elif isinstance(w,QCheckBox):w.setChecked(bool(value))
                elif isinstance(w,SolventCombo):
                    if w.currentData()==OTHER:w._filled=None
                    w.fill(self.data[key],self.data['solvation_model'])
                elif isinstance(w,QComboBox):w.setCurrentIndex(next((i for i in range(w.count()) if str(w.itemData(i))==str(value)),0))
                elif force_values or not w.hasFocus():w.setText(str(value))
                w.blockSignals(blocked)
                enabled=self.editing
                if key=='solvation_model' and str(self.data.get('solvent','gas')).casefold()=='gas':enabled=False
                if key.startswith('opt_') and not self.optimization_enabled:enabled=False
                if key.startswith('opt_tol_') and not self.data['opt_custom_tolerances']:enabled=False
                if key in ('orca_acceleration','orca_grid','basis') and composite:enabled=False
                if key in ('charge','multiplicity') and self.shared is None:enabled=False
                if key in ('charge','multiplicity') and self.state_locked:enabled=False
                w.setEnabled(enabled)
                if self.studio_layout and key in self.rows:
                    self.rows[key].setEnabled(enabled)
                    if isinstance(w,QCheckBox):w.setText('Включено' if value else 'Выключено')
        finally:self._sync=False
    def set_editing(self,enabled):self.editing=bool(enabled);self.refresh()
    def set_optimization_enabled(self,enabled):
        if self.optimization_enabled!=enabled:
            self.optimization_enabled=enabled;self.refresh()
    def set_state_locked(self,locked):self.state_locked=bool(locked);self.refresh()
