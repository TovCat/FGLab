"""Transactional native Qt forms over the existing Intermol settings."""
from .file_dialogs import get_open_file_name
import copy,json,math
from pathlib import Path
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QFormLayout,QTabWidget,QScrollArea,QLabel,QLineEdit,QComboBox,QCheckBox,QPushButton,QFileDialog,QTableWidget,QTableWidgetItem,QHeaderView)
from shiboken6 import isValid
from fglab_core.catalog import FUNCTIONALS,BASES,method_name,basis_name

def finite(value,title,lo=None,hi=None):
    try:x=float(str(value).replace(',','.'))
    except (ValueError,TypeError):raise ValueError(title+': требуется число.')
    if not math.isfinite(x) or lo is not None and x<lo or hi is not None and x>hi:raise ValueError(title+': недопустимое значение.')
    return x

def integer(value,title,lo=0):
    from fglab_core.models import integer_value
    x=integer_value(value,title)
    if x<lo:raise ValueError(title+': значение меньше '+str(lo))
    return x

def indicators(colors):
    assets=Path(__file__).with_name('assets')
    return f"""QCheckBox,QRadioButton {{spacing:7px;}} QCheckBox::indicator,QRadioButton::indicator {{width:12px;height:12px;border:1px solid {colors['muted']};background:{colors['panel']};}} QCheckBox::indicator {{border-radius:2px;}} QRadioButton::indicator {{border-radius:7px;}} QCheckBox::indicator:checked {{background:{colors['action']};image:url("{(assets/'nci-check.svg').as_posix()}");}} QRadioButton::indicator:checked {{background:{colors['accent']};image:url("{(assets/'nci-dot.svg').as_posix()}");}} QCheckBox::indicator:hover,QRadioButton::indicator:hover {{border-color:{colors['accent']};}} QCheckBox::indicator:disabled,QRadioButton::indicator:disabled {{border-color:{colors['outline']};background:{colors['raised']};}} QCheckBox:focus,QRadioButton:focus {{color:{colors['accent']};}}"""

class FormDialog(QDialog):
    def __init__(self,owner,title,values=None,width=970,height=654):
        super().__init__(owner);self.owner=owner;self.app=owner.app;self.identity=self.app.store.identity;self.draft=copy.deepcopy(values or {});self.fields={};self.rows={};self.forms={};self.parameter_controls=self.fields;self.closed=False;self.setWindowTitle(title);self.resize(width,height);self.setMinimumSize(500,320);self.setWindowModality(Qt.WindowModality.WindowModal)
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(0);head=QLabel(title);head.setObjectName('nciDialogHead');head.setFixedHeight(52);root.addWidget(head);self.tabs=QTabWidget();self.parameter_notebook=self.tabs;root.addWidget(self.tabs,1);self.error_label=QLabel();self.error_label.setWordWrap(True);self.error_label.setStyleSheet('color:#e59b9f');self.error_label.hide();root.addWidget(self.error_label)
        foot=QWidget();foot.setObjectName('nciDialogFoot');foot.setFixedHeight(66);self.footer=QHBoxLayout(foot);self.footer.setContentsMargins(18,10,18,10);self.footer.addStretch();self.cancel=QPushButton('Отмена');self.cancel.clicked.connect(self.reject);self.apply=QPushButton('Применить');self.apply.setProperty('transferRole','primary');self.apply.clicked.connect(self.commit);self.footer.addWidget(self.cancel);self.footer.addWidget(self.apply);root.addWidget(foot);self.set_theme()
    def set_theme(self):
        if self.property('auxiliaryStudio'):
            if self.isVisible():
                from .molecule_result_studio import apply
                apply(self,self.app.preferences)
            return
        from fglab_core.gui_themes import palette
        p=palette(self.app.preferences)
        if getattr(self,'_colors',None)==p:return
        self._colors=dict(p);self.setStyleSheet(f'''QDialog {{background:{p['toolbar']};color:{p['ink']};}} QLabel#nciDialogHead {{padding:0 18px;font-size:13px;font-weight:650;border-bottom:1px solid {p['outline']};}} QWidget#nciDialogFoot {{border-top:1px solid {p['outline']};}} QTabWidget::pane {{border:0;}} QTabBar::tab {{height:34px;margin:12px 0 6px 10px;padding:0 13px;font-size:12px;background:transparent;}} QTabBar::tab:selected {{background:{p['selected']};border-top-left-radius:7px;border-top-right-radius:7px;}} QWidget#nciFormCard {{background:{p['raised']};border:1px solid {p['outline']};border-radius:10px;}} QWidget#nciFormCard QLabel {{font-size:12px;color:{p['muted']};background:transparent;border:0;}} QComboBox,QLineEdit {{background:{p['panel']};border:1px solid {p['outline']};border-radius:7px;font-size:12px;padding:0 9px;min-height:0;}} QPushButton {{min-height:32px;padding:0 12px;font-size:12px;}}'''+indicators(p))
    def page(self,name):
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame);body=QWidget();layout=QVBoxLayout(body);layout.setContentsMargins(18,16,18,24);card=QWidget();card.setObjectName('nciFormCard');col=QVBoxLayout(card);col.setContentsMargins(17,16,17,16);col.setSpacing(15);heading=QLabel(name);heading.setStyleSheet('font-weight:650');col.addWidget(heading);fields=QWidget();form=QFormLayout(fields);form.setContentsMargins(0,0,0,0);form.setSpacing(12);form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow);col.addWidget(fields);layout.addWidget(card);layout.addStretch();scroll.setWidget(body);self.tabs.addTab(scroll,name);self.forms[name]=form
    def field(self,page,title,key,choices=None,boolean=False):
        row=QWidget();line=QHBoxLayout(row);line.setContentsMargins(0,0,0,0)
        if boolean:
            w=QCheckBox(title);w.setChecked(bool(self.draft.get(key)));line.addWidget(w);self.forms[page].addRow(row)
        else:
            w=QComboBox() if choices else QLineEdit();w.setFixedSize(250,34);row.setFixedHeight(34);line.addStretch();line.addWidget(w)
            if choices:
                for label,value in (choices.items() if isinstance(choices,dict) else ((str(x),x) for x in choices)):w.addItem(label,value)
                editable=key in ('functional','basis','atomic_basis','esp_functional','esp_basis');w.setEditable(editable);value=self.draft.get(key,'');i=w.findData(value)
                if i<0:i=w.findText(str(value))
                if i>=0:w.setCurrentIndex(i)
                elif editable:w.setEditText(str(value))
                else:w.setCurrentIndex(-1)
            else:w.setText(str(self.draft.get(key,'')))
            self.forms[page].addRow(title,row)
        self.fields[key]=w;self.rows[key]=row;return w
    def value(self,key):
        w=self.fields[key]
        if isinstance(w,QCheckBox):return w.isChecked()
        if isinstance(w,QComboBox):
            if not w.isEnabled() and hasattr(w,'_basis'):return w._basis
            return w.currentData() if not w.isEditable() or w.currentText()==w.itemText(w.currentIndex()) else w.currentText()
        return w.text().strip()
    def values(self):
        for key,w in self.fields.items():
            if isinstance(w,QComboBox) and not w.isEditable() and w.currentIndex()<0:raise ValueError('Выберите допустимое значение: '+key)
        return {**self.draft,**{key:self.value(key) for key in self.fields}}
    def composite(self,method='functional',basis='basis'):
        a,b=self.fields[method],self.fields[basis];b._basis=b.currentText()
        def update(*args):
            from fglab_core.molecule_catalog import normalized
            fixed=normalized(a.currentText()) in ('r2scan3c','gfnff','nativegfn2xtb','nativespgfn2xtb')
            if fixed and b.isEnabled():b._basis=b.currentText();b.setEditText('(задано методом)')
            elif not fixed and not b.isEnabled():b.setEditText(b._basis)
            b.setEnabled(not fixed)
        a.currentTextChanged.connect(update);update()
    def check_context(self):
        if self.identity!=self.app.store.identity:raise ValueError('Проект изменён. Откройте параметры заново.')
        if hasattr(self,'source_token') and self.source_token!=self.context():raise ValueError('Геометрия изменена. Откройте параметры заново.')
    def fail(self,error):self.error_label.setText(str(error));self.error_label.show()
    def commit(self):raise NotImplementedError
    def done(self,result):
        self.closed=True;reader=getattr(self,'reader',None)
        if reader and not reader.idle():
            reader.cancel();self.hide();self._result=result;self._finish=QTimer(self);self._finish.setInterval(30);self._finish.timeout.connect(self.finish_reader);self._finish.start();return
        super().done(result);self.deleteLater()
    def finish_reader(self):
        if self.reader.idle():self._finish.stop();super().done(self._result);self.deleteLater()

class StatesDialog(FormDialog):
    def __init__(self,n,states=None,on_commit=None):
        super().__init__(n,'Электронные состояния',width=570,height=350);self.crystal=n.crystal;self.states=copy.deepcopy(n.states if states is None else states);self.on_commit=on_commit;self.page('Молекулы');self.table=QTableWidget(len(self.crystal.species),3);self.table.setHorizontalHeaderLabels(['Молекула','Заряд','2S+1']);self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch);self.table.verticalHeader().hide();self.forms['Молекулы'].addRow(self.table)
        for i,sp in enumerate(self.crystal.species):
            item=QTableWidgetItem(f'{i+1} · {sp.formula}');item.setFlags(item.flags()&~Qt.ItemFlag.ItemIsEditable);self.table.setItem(i,0,item);state=self.states.get(str(i),{})
            for j,key,default in ((1,'charge',0),(2,'multiplicity',1)):self.table.setItem(i,j,QTableWidgetItem(str(state.get(key,default))))
    def commit(self):
        try:
            self.check_context()
            if self.crystal is not self.owner.crystal:raise ValueError('Кристалл изменён.')
            from fglab_core.interaction import checked_state
            data={}
            for i,sp in enumerate(self.crystal.species):
                q,m=checked_state(sp.elements,self.table.item(i,1).text(),self.table.item(i,2).text(),str(i+1));data[str(i)]={'charge':q,'multiplicity':m}
            if self.on_commit:self.on_commit(data)
            else:self.owner.states=data;self.app.autosave_project()
            self.accept()
        except Exception as e:self.fail(e)

class NFParameters(FormDialog):
    def __init__(self,n):
        super().__init__(n,'NF-HSA · параметры',{k:v.get() for k,v in n.values.items()});self.states=copy.deepcopy(n.states);self.manifest=copy.deepcopy(n.density_manifest);self.source_token=self.context()
        for name in ('Расчёт','Хиршфельд и сфера','RDG','Проекция NVI','Источники'):self.page(name)
        for label,key,choices in [('Метод плотности','functional',FUNCTIONALS),('Базис плотности / атомов','basis',BASES),('Интегралы ORCA','orca_acceleration',{'Авто RIJCOSX':'rijcosx','Без ускорения':'none','RI-J':'rij','RI-JK':'rijk'}),('Сетка DEFGRID','orca_grid',{'DEFGRID1':'1','DEFGRID2':'2','DEFGRID3':'3'})]:self.field('Расчёт',label,key,choices)
        for label,key in [('2S+1 димера (0 = минимальное)','nf_dimer_multiplicity'),('Процессорных ядер','cores'),('Память, ГиБ','memory_gb')]:self.field('Расчёт',label,key)
        states=QPushButton('Электронные состояния молекул…');states.clicked.connect(self.edit_states);self.forms['Расчёт'].addRow(states);self.composite()
        self.field('Хиршфельд и сфера','Атомные плотности HS','hirshfeld_density',{'Thakkar':'thakkar','HF':'hf'})
        for label,key in [('Радиус центров масс, Å','nf_radius_a'),('Шаг поверхности, Å','hirshfeld_step_a'),('Хвост окружения HS, Å','nf_environment_tail_a'),('Внутренняя отсечка w','nf_inner_weight')]:self.field('Хиршфельд и сфера',label,key)
        self.field('Хиршфельд и сфера','Нормировать X–H','hirshfeld_normalize_h',boolean=True)
        mode=self.field('RDG','Оптимизация RDG','nf_rdg_optimization',{'Полный расчёт':'full','Box':'box'});self.field('RDG','Толерантность box, Å','nf_box_tolerance_a');self.box_tolerance_row=self.rows['nf_box_tolerance_a'];mode.currentIndexChanged.connect(self.toggle_box);self.toggle_box()
        for label,key in [('Шаг плотности / RDG, Å','nf_grid_step_a'),('Отступ полной сетки, Å','nf_grid_padding_a'),('RDG ≤','nf_rdg_level'),('ρ минимум, e/bohr³','nf_rho_min'),('ρ максимум, e/bohr³','nf_rho_max'),('sign(λ₂)ρ минимум','nf_signed_min'),('sign(λ₂)ρ максимум','nf_signed_max')]:self.field('RDG',label,key)
        self.field('Проекция NVI','Весовая функция','nf_weight_function',{'Нет':'none','Local projection':'local_projection'})
        for label,key in [('Отрезок нормали ±δ, Å','nf_delta_a'),('Шаг вдоль нормали, Å','nf_normal_step_a'),('Подразделение треугольника n','nf_subdivisions')]:self.field('Проекция NVI',label,key)
        self.field('Проекция NVI','Проверить сходимость δ и интегрирования','nf_convergence',boolean=True)
        density=self.field('Источники','Источник плотности','nf_density_mode',{'ORCA':'orca','CUBE':'cube','Сохранённые поля':'reuse'});self.manifest_button=QPushButton('Загрузить манифест CUBE…');self.manifest_button.clicked.connect(self.load_manifest);self.forms['Источники'].addRow(self.manifest_button);density.currentIndexChanged.connect(lambda *a:self.manifest_button.setEnabled(self.value('nf_density_mode')=='cube'));self.manifest_button.setEnabled(self.value('nf_density_mode')=='cube');self.forms['Источники'].addRow(QLabel('Сольватация: '+str(self.app.preferences.get('solvation_model','cpcm'))+' · настройки приложения'))
    def context(self):return self.owner.cif.get(),self.owner.central.get()
    def toggle_box(self,*args):self.forms['RDG'].setRowVisible(self.box_tolerance_row,self.value('nf_rdg_optimization')=='box')
    def edit_states(self):
        if self.owner.crystal is None:self.fail('Выберите CIF.');return
        d=StatesDialog(self.owner,self.states,lambda data:setattr(self,'states',data));d.setParent(self,d.windowFlags());d.show();self.state_dialog=d
    def load_manifest(self):
        file=get_open_file_name(self,'Манифест полных плотностей CUBE','','JSON (*.json)')[0]
        if not file:return
        from .workers import LatestWorker
        if not hasattr(self,'reader'):self.reader=LatestWorker(self);self.reader.ready.connect(self.manifest_ready);self.reader.failed.connect(lambda e:(self.manifest_button.setEnabled(True),self.fail(e)))
        def read(cancel):
            data=json.loads(Path(file).read_text(encoding='utf-8-sig'))
            if data.get('density_kind')!='total_electron_density' or data.get('units')!='e/bohr^3' or not isinstance(data.get('pairs'),dict) or not data['pairs']:raise ValueError('Нужны полная плотность, units=e/bohr^3 и пары димеров.')
            from fglab_core.cube import read_cube
            for key,value in data['pairs'].items():
                if cancel.is_set():return None
                p=Path(value);p=p if p.is_absolute() else Path(file).parent/p;cube=read_cube(p)
                if not cube.elements:raise ValueError('CUBE без атомов: '+str(key))
                data['pairs'][key]=str(p.resolve());del cube
            return data,Path(file).name
        self.manifest_button.setEnabled(False);self.reader.submit(read)
    def manifest_ready(self,packet):
        if self.closed or packet is None:return
        self.manifest,name=packet;self.manifest_button.setText(name);self.manifest_button.setEnabled(True)
    def commit(self):
        try:
            self.check_context();v=self.values();v['solvation_model']=self.app.preferences.get('solvation_model','cpcm');from fglab_core.nfhsa_settings import validate
            v=validate(v)
            if v['nf_density_mode']=='cube' and not self.manifest:raise ValueError('Загрузите манифест CUBE.')
            if v['nf_density_mode']=='reuse' and (not self.owner.folder or not self.owner.summary or not self.owner.summary.get('pairs')):raise ValueError('Откройте результат с рассчитанными полями.')
            manifest=copy.deepcopy(self.manifest)
            if manifest:
                for key,path in manifest['pairs'].items():manifest['pairs'][key]=self.app.own_input(path)
            for key,var in self.owner.values.items():var.set(v[key])
            self.owner.states=copy.deepcopy(self.states);self.owner.density_manifest=manifest;self.app.autosave_project();self.accept()
        except Exception as e:self.fail(e)

def model_presets(dialog):
    a,b,m=(dialog.fields[k] for k in ('functional','basis','model'));dialog._model_sync=False
    def preset(*args):
        values={'CE-B3LYP':('b3lyp','6-31g(d,p)'),'CE-HF':('hf','3-21g')}.get(m.currentText())
        if values:
            dialog._model_sync=True
            try:a.setEditText(values[0]);b.setEditText(values[1])
            finally:dialog._model_sync=False
    def custom(*args):
        if not dialog._model_sync:m.setCurrentIndex(m.findText('Custom'))
    m.currentIndexChanged.connect(preset);a.currentTextChanged.connect(custom);b.currentTextChanged.connect(custom)

class DimerStates(FormDialog):
    def __init__(self,p):
        data={k:v.get() for k,v in p.charges.items()};data['dimer_multiplicity']=p.values['dimer_multiplicity'].get();super().__init__(p,'Электронные состояния димера',data,570,350);self.source_token=self.context();self.page('Молекулы')
        for title,key in [('Заряд A','charge_a'),('2S+1 A','mult_a'),('Заряд B','charge_b'),('2S+1 B','mult_b'),('2S+1 димера','dimer_multiplicity')]:self.field('Молекулы',title,key)
    def context(self):return id(self.owner.a),id(self.owner.b),self.owner._dimer_kind
    def commit(self):
        try:
            self.check_context();v=self.values();p=self.owner;from fglab_core.interaction import checked_state
            for slot in ('a','b'):
                m=getattr(p,slot)
                if m is None:raise ValueError('Выберите молекулы A и B.')
                q,mult=checked_state(m.elements,v['charge_'+slot],v['mult_'+slot],slot.upper());v['charge_'+slot]=str(q);v['mult_'+slot]=str(mult)
            _,dm=checked_state(p.a.elements+p.b.elements,int(v['charge_a'])+int(v['charge_b']),v['dimer_multiplicity'],'Димер');v['dimer_multiplicity']=str(dm)
            for key,var in p.charges.items():var.set(v[key])
            p.values['dimer_multiplicity'].set(v['dimer_multiplicity']);p.studio.changed();self.app.autosave_project();self.accept()
        except Exception as e:self.fail(e)

class DimerMethod(FormDialog):
    def __init__(self,p):
        data={k:v.get() for k,v in p.values.items()};data['counterpoise']=p.cp.get();super().__init__(p,'Метод расчёта димера',data,620,420);self.page('Расчёт')
        for title,key,choices in [('Движок','engine',{'OCC':'occ','Супермолекула':'supermolecule'}),('Метод','functional',FUNCTIONALS),('Базис','basis',BASES),('Модель OCC','model',['Custom','CE-B3LYP','CE-HF'])]:self.field('Расчёт',title,key,choices)
        self.field('Расчёт','Counterpoise','counterpoise',boolean=True)
        def toggle(*a):self.fields['model'].setEnabled(self.value('engine')=='occ');self.fields['counterpoise'].setEnabled(self.value('engine')=='supermolecule')
        self.fields['engine'].currentIndexChanged.connect(toggle);toggle();self.composite();model_presets(self)
    def commit(self):
        try:
            self.check_context();v=self.values();method_name(v['functional']);basis_name(v['basis']);p=self.owner;p.restoring=True
            try:
                for key in ('functional','basis','engine','model'):p.values[key].set(v[key])
            finally:p.restoring=False
            p.cp.set(v['counterpoise'] and v['engine']=='supermolecule');self.app.autosave_project();self.accept()
        except Exception as e:self.fail(e)

class HSParameters(FormDialog):
    def __init__(self,w,mode='hirshfeld'):
        self.w=w;self.panel=w.panel;self.mode=mode;p=w.panel;v={k:x.get() for k,x in p.values.items()};v.update(density_model=w.density_model.get(),atomic_basis=p.atomic_basis.get(),normalize_h=w.normalize_h.get(),compute_esp=w.compute_esp.get(),counterpoise=p.cp.get(),network_radius_scale=w.preview.network_radius_scale,network_component=w.preview.network_component)
        super().__init__(w,{'hirshfeld':'Построение поверхности Хиршфельда','esp':'ESP на поверхности','framework':'Сетка взаимодействий'}[mode],v);self.source_token=self.context()
        if mode=='hirshfeld':
            self.page('Поверхность HS');self.page('ESP');self.field('Поверхность HS','Атомные плотности','density_model',{'Thakkar':'thakkar','HF':'hf'});self.field('Поверхность HS','Базис атомных плотностей','atomic_basis',BASES)
            density=self.fields['density_model'];density.currentIndexChanged.connect(lambda *a:self.forms['Поверхность HS'].setRowVisible(self.rows['atomic_basis'],self.value('density_model')=='hf'));self.forms['Поверхность HS'].setRowVisible(self.rows['atomic_basis'],self.value('density_model')=='hf')
            from fglab_core.render_mesh import CE_RESOLUTIONS
            presets={f'{n} · {step:g} Å':str(step) for n,step in CE_RESOLUTIONS.items()};presets['Свой шаг']='custom';self.draft['preset']=next((x for x in presets.values() if x!='custom' and abs(float(x)-float(v['hirshfeld_step_a']))<1e-9),'custom');preset=self.field('Поверхность HS','Плотность сетки · CrystalExplorer','preset',presets);self.field('Поверхность HS','Шаг построения, Å','hirshfeld_step_a');preset.currentIndexChanged.connect(lambda *a:self.fields['hirshfeld_step_a'].setText(str(self.value('preset'))) if self.value('preset')!='custom' else None);self.field('Поверхность HS','Нормализовать X–H','normalize_h',boolean=True);self.field('ESP','Вычислить ESP вместе с HS','compute_esp',boolean=True)
        elif mode=='esp':self.page('ESP')
        else:
            self.page('Расчёт сетки');self.page('Отрисовка')
            for title,key,choices in [('Метод','functional',FUNCTIONALS),('Базис','basis',BASES),('Движок','engine',{'OCC':'occ','Супермолекула':'supermolecule'}),('Модель OCC','model',['Custom','CE-B3LYP','CE-HF'])]:self.field('Расчёт сетки',title,key,choices)
            for title,key in [('Радиус контакта, Å','cutoff_a'),('2S+1 димера','dimer_multiplicity'),('Параллельно димеров (0 = авто)','framework_workers')]:self.field('Расчёт сетки',title,key)
            cp=self.field('Расчёт сетки','Counterpoise','counterpoise',boolean=True);self.fields['engine'].currentIndexChanged.connect(lambda *a:cp.setEnabled(self.value('engine')=='supermolecule'));cp.setEnabled(self.value('engine')=='supermolecule');self.composite();model_presets(self);self.field('Отрисовка','Размер цилиндров','network_radius_scale');self.field('Отрисовка','Энергетическая компонента','network_component',energy_components())
        if mode in ('hirshfeld','esp'):
            for title,key,choices in [('Метод ESP','esp_functional',FUNCTIONALS),('Базис ESP','esp_basis',BASES),('Заряд','esp_charge',None),('2S+1','esp_multiplicity',None)]:self.field('ESP',title,key,choices)
            self.composite('esp_functional','esp_basis')
        self.apply.setText('Рассчитать HS' if mode=='hirshfeld' else 'Рассчитать')
    def context(self):return self.panel.cif.get(),self.w.calculation_species.get()
    def commit(self):
        try:
            self.check_context();v=self.values();p=self.panel;w=self.w
            if p.crystal is None:raise ValueError('Выберите CIF.')
            if self.mode=='hirshfeld':v['hirshfeld_step_a']=finite(v['hirshfeld_step_a'],'Шаг поверхности',1e-12);basis_name(v['atomic_basis'])
            if self.mode in ('hirshfeld','esp'):
                method_name(v['esp_functional']);basis_name(v['esp_basis']);from fglab_core.interaction import checked_state
                checked_state(p.crystal.species[w.calculation_species.get()].elements,v['esp_charge'],v['esp_multiplicity'],'ESP')
            if self.mode=='esp' and w.selected_surface_record() is None:raise ValueError('Сначала рассчитайте поверхность выбранной молекулы.')
            if self.mode=='framework':v['cutoff_a']=finite(v['cutoff_a'],'Радиус',1e-12);v['framework_workers']=integer(v['framework_workers'],'Параллельно димеров');v['dimer_multiplicity']=integer(v['dimer_multiplicity'],'2S+1',1);method_name(v['functional']);basis_name(v['basis']);v['network_radius_scale']=finite(v['network_radius_scale'],'Размер цилиндров',.1,25)
            old={k:x.get() for k,x in p.values.items()};other=(w.density_model.get(),p.atomic_basis.get(),w.normalize_h.get(),w.compute_esp.get(),p.cp.get(),w.preview.network_radius_scale,w.preview.network_component)
            try:
                for key,var in p.values.items():
                    if key in self.fields:var.set(str(v[key]))
                if self.mode=='hirshfeld':w.density_model.set(v['density_model']);p.atomic_basis.set(v['atomic_basis']);w.normalize_h.set(v['normalize_h']);w.compute_esp.set(v['compute_esp'])
                if self.mode=='framework':p.cp.set(v['counterpoise'] and v['engine']=='supermolecule');w.framework_model_initialized=True;w.preview.network_radius_scale=float(v['network_radius_scale']);w.preview.network_component=v['network_component']
                if self.mode=='esp':
                    data={'mode':'hirshfeld_esp','source_surface':w.selected_surface_record()['folder'],'settings':p.settings()};file=self.app.store.job()/'input.json';file.write_text(json.dumps(data,ensure_ascii=False,indent=2));self.app.launch(['--intermol',str(file)],file);ok=True
                else:ok=p.start(self.mode)
                if not ok:raise ValueError('Расчёт не запущен.')
            except Exception:
                p.restoring=True
                try:
                    for key,value in old.items():p.values[key].set(value)
                    w.density_model.set(other[0]);p.atomic_basis.set(other[1]);w.normalize_h.set(other[2]);w.compute_esp.set(other[3]);p.cp.set(other[4]);w.preview.network_radius_scale=other[5];w.preview.network_component=other[6]
                finally:p.restoring=False
                raise
            self.app.autosave_project();self.accept()
        except Exception as e:self.fail(e)

def energy_components():
    from fglab_core.energy_exports import COMPONENTS
    return {**COMPONENTS,'Все компоненты':'all'}

class HSDrawing(FormDialog):
    def __init__(self,w):
        self.w=w;view=w.preview;scope=view.crystal_scope;v={key:getattr(w,key).get() for key in ('display_quality','contacts_visible','render_mode','opacity','blur','color_auto','color_low','color_high')};v.update(molecule_style=view.molecule_style,atom_scale=view.atom_scale,hide_hydrogens=view.hide_hydrogens,network_radius_scale=view.network_radius_scale,network_component=view.network_component,scope=scope['scope'],repeats=' '.join(map(str,scope['repeats'])),radius=scope['radius'],radius_mode=scope.get('radius_mode','com'),axes=view.show_crystal_axes,central=w.calculation_species.get(),field='d_norm');super().__init__(w,'Визуализация поверхности',v);self.source_token=self.context()
        for name in ('Молекулы','Поверхность','Поле и шкала','Сетка взаимодействий','Кристалл'):self.page(name)
        self.field('Молекулы','Модель','molecule_style',{'Шары и связи':'ball_stick','Каркас':'wire','Сферы':'spacefill'});self.field('Молекулы','Масштаб атомов','atom_scale');self.field('Молекулы','Скрыть водороды','hide_hydrogens',boolean=True);self.fields['molecule_style'].currentIndexChanged.connect(lambda *a:self.fields['atom_scale'].setEnabled(self.value('molecule_style')=='ball_stick'));self.fields['atom_scale'].setEnabled(self.value('molecule_style')=='ball_stick');self.field('Сетка взаимодействий','Радиусы цилиндров ×','network_radius_scale');self.field('Сетка взаимодействий','Компонента','network_component',energy_components())
        from fglab_core.render_mesh import CE_RESOLUTIONS
        self.field('Поверхность','Качество отображения','display_quality',['Полная сетка',*[f'{n} · {x:g} Å' for n,x in CE_RESOLUTIONS.items()]]);self.field('Поверхность','Показывать атомы контактов','contacts_visible',boolean=True);mode=self.field('Поверхность','Режим','render_mode',{'Непрозрачная':'opaque','Прозрачная':'transparent','Сетка':'wireframe'});alpha=self.field('Поверхность','Непрозрачность α','opacity');mode.currentIndexChanged.connect(lambda *a:alpha.setEnabled(self.value('render_mode')=='transparent'));alpha.setEnabled(self.value('render_mode')=='transparent');self.field('Поверхность','Сглаживание свойства, Å','blur')
        record=w.selected_surface_record();fields={'d_norm':'d_norm'}
        if record:
            for r in w.esp_versions(record['folder']):fields['ESP · '+Path(r['folder']).name]=str(r['folder'])
            if record.get('esp_folder'):self.draft['field']=str(record['esp_folder'])
        self.field('Поле и шкала','Поле на поверхности','field',fields);auto=self.field('Поле и шкала','Автоматическая шкала','color_auto',boolean=True);low=self.field('Поле и шкала','Минимум','color_low');high=self.field('Поле и шкала','Максимум','color_high');auto.toggled.connect(lambda on:(low.setEnabled(not on),high.setEnabled(not on)));low.setEnabled(not auto.isChecked());high.setEnabled(not auto.isChecked())
        self.field('Кристалл','Область','scope',{'Независимые молекулы':'molecule','Ячейки':'cells','Радиус':'radius'});c=w.panel.crystal;self.field('Кристалл','Независимая молекула','central',{f'{i+1} · {sp.formula}':i for i,sp in enumerate(c.species)} if c else {'—':0});self.field('Кристалл','Повторы a b c','repeats');self.field('Кристалл','Радиус, Å','radius');self.field('Кристалл','Критерий радиуса','radius_mode',{'Центры масс':'com','Атомы':'atom','Контакт':'contact'});self.field('Кристалл','Показывать оси a/b/c','axes',boolean=True)
        def toggle(*a):
            for key in ('repeats','radius','radius_mode'):self.forms['Кристалл'].setRowVisible(self.rows[key],self.value('scope')==('cells' if key=='repeats' else 'radius'))
        self.fields['scope'].currentIndexChanged.connect(toggle);toggle()
        from .compact_dialog import compact_form_dialog
        compact_form_dialog(self)
        self.install_opacity_slider()
        from PySide6.QtCore import QTimer
        self.setWindowModality(Qt.WindowModality.NonModal)
        self.apply.setText('Готово');self.cancel.hide()
        self.preview_timer=QTimer(self);self.preview_timer.setInterval(85);self.preview_timer.setSingleShot(True);self.preview_timer.timeout.connect(self.preview)
        for control in self.fields.values():
            signal=control.toggled if isinstance(control,QCheckBox) else control.currentIndexChanged if isinstance(control,QComboBox) else control.textChanged
            signal.connect(lambda *_:self.preview_timer.start())
    def install_opacity_slider(self):
        from PySide6.QtCore import QSignalBlocker
        from PySide6.QtWidgets import QSlider
        field=self.fields['opacity'];row=self.rows['opacity'].layout();slider=QSlider(Qt.Orientation.Horizontal)
        slider.setRange(5,95);slider.setValue(round(float(field.text())*100));slider.setEnabled(field.isEnabled());slider.setToolTip('Изменить непрозрачность поверхности.');row.insertWidget(0,slider,1);field.setFixedWidth(58)
        slider.valueChanged.connect(lambda v:field.setText(f'{v/100:g}'))
        def typed(text):
            try:value=finite(text,'Непрозрачность',.05,.95)
            except ValueError:return
            with QSignalBlocker(slider):slider.setValue(round(value*100))
        field.textChanged.connect(typed);self.fields['render_mode'].currentIndexChanged.connect(lambda:slider.setEnabled(field.isEnabled()));self.opacity_slider=slider
    def set_theme(self):
        if getattr(self,'_compact_ready',False):
            from .compact_dialog import skin
            skin(self)
        else:super().set_theme()
    def context(self):
        record=self.w.selected_surface_record();return self.w.panel.cif.get(),self.w.calculation_species.get(),str(record.get('folder')) if record else None
    def commit(self):
        if self.preview():self.accept()
    def preview(self):
        self.preview_timer.stop()
        try:
            self.check_context();v=self.values();w=self.w;v['atom_scale']=finite(v['atom_scale'],'Масштаб атомов',.05,5);v['network_radius_scale']=finite(v['network_radius_scale'],'Размер цилиндров',.1,25);v['opacity']=finite(v['opacity'],'Непрозрачность',.05,.95)
            from fglab_core.render_mesh import MAX_BLUR_A
            v['blur']=finite(v['blur'],'Сглаживание',0,MAX_BLUR_A);lo=v['color_low']=finite(v['color_low'],'Минимум');hi=v['color_high']=finite(v['color_high'],'Максимум')
            if not v['color_auto'] and lo>=hi:raise ValueError('Минимум шкалы должен быть меньше максимума.')
            repeats=[integer(x,'Повторы',1) for x in str(v['repeats']).split()]
            if len(repeats)!=3:raise ValueError('Укажите три повтора a b c.')
            radius=finite(v['radius'],'Радиус',1e-12)
            if w.panel.crystal is not None and int(v['central'])!=w.calculation_species.get():w.select_species(int(v['central']))
            for key in ('display_quality','contacts_visible','render_mode','opacity','blur','color_auto','color_low','color_high'):getattr(w,key).set(v[key])
            for key in ('molecule_style','hide_hydrogens','network_component'):setattr(w.preview,key,v[key])
            w.preview.atom_scale=float(v['atom_scale']);w.preview.network_radius_scale=float(v['network_radius_scale']);w.preview.show_crystal_axes=v['axes'];w.preview.crystal_scope={'scope':v['scope'],'repeats':repeats,'radius':radius,'radius_mode':v['radius_mode']};record=w.layers.records.get(w.calculation_species.get())
            if record:
                if v['field']=='d_norm':record.pop('esp_folder',None)
                else:record['esp_folder']=v['field']
            w.manual_field_kind='d_norm' if v['field']=='d_norm' else 'esp';w._surface_geometry_key=None;w.render_scene();self.app.autosave_project();self.source_token=self.context();self.error_label.hide();return True
        except Exception as e:self.fail(e)
