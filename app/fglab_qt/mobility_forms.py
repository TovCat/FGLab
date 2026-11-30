"""Transactional Mobility forms; execution and scientific validation stay in owners."""
import copy
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,QLineEdit,QComboBox,QCheckBox,QPushButton,QScrollArea,QTableWidget,QTableWidgetItem,QHeaderView
from .nci_dialogs import FormDialog,finite,integer
from fglab_core.catalog import FUNCTIONALS,BASES,method_name,basis_name

TRANSPORT=[('Электронная структура',[('functional','Функционал',FUNCTIONALS),('basis','Базис',BASES)]),('Транспорт и реорганизация',[('cutoff_a','Радиус контактов, Å',None),('central','Центральная молекула (с 1)',None),('plane','Плоскость',['ab','ac','bc']),('temperature_k','Температура, K',None),('reorganization_method','Метод авто-λ',['four_point','four_point_crystal','huang_rhys']),('lambda_hole_ev','λ дырки, eV (0 = авто)',None),('lambda_electron_ev','λ электрона, eV (0 = авто)',None),('embedding_cutoff_a','Радиус окружения, Å',None),('embedding_charge_method','Заряды окружения',['chelpg','mbis','mulliken','lowdin'])]),('Site energies',[('site_energies','Учитывать site energies',True),('site_charge_method','Атомные заряды',['CHELPG','MBIS','Mulliken','Löwdin']),('ewald_real_cut_a','Сфера Эвальда, Å',None),('ewald_kmax','Предел k Эвальда',None),('site_tolerance_ev','Допуск ΔG, eV',None)])]
EXCITON={
 'states':[('Локальные состояния ORCA',[('functional','Функционал',FUNCTIONALS),('basis','Базис',BASES),('tda','Приближение',['TDA','TDDFT']),('nroots','Число корней',None),('root','Корень по умолчанию',None)])],
 'spectrum':[('Агрегат и взаимодействия J',[('central','Центральная молекула (с 1)',None),('cluster_radius_a','Радиус агрегата COM, Å',None),('neighbor_radius_a','Радиус взаимодействий, Å',None),('coupling','Модель J',['point','extended','auto','transition_charges']),('epsilon_opt','Оптическое ε',None),('dipole_length_a','Длина extended dipole, Å',None),('extended_cutoff_a','Auto: extended до, Å',None),('seed','Seed',None)]),('Поглощение Френкеля',[('line_shape','Уширение',['gaussian','lorentzian']),('linewidth_ev','FWHM, eV',None),('polarization','Поляризация',['isotropic','x','y','z']),('spectral_unit','Спектральная ось',['eV','cm-1','nm']),('disorder_mev','σ беспорядка, meV',None),('disorder_samples','Реализации беспорядка',None),('disorder_equivalent','Эквивалентные молекулы',['independent','same_type'])])],
 'transport':[('Скорости переноса',[('rate_model','Скорости',['marcus','forster']),('temperature_k','Температура, K',None),('lambda_exciton_ev','λ нейтрального возбуждения, eV',None),('overlap_sigma_ev','σ каждой линии, eV',None),('stokes_shift_ev','Стоксов сдвиг, eV',None)]),('Периодический KMC',[('trajectories','Траектории',None),('time_ps','Конечное время, ps',None),('max_events','Предел событий / траекторию',None),('start_site','Начальный сайт ячейки (с 1)',None),('initial','Начальное распределение',['site','uniform']),('transport_disorder_mev','σ беспорядка KMC, meV',None),('transport_supercell','Период беспорядка: a b c',None),('kr_s1','kr, s⁻¹',None),('knr_s1','knr, s⁻¹',None),('kq_s1','kq, s⁻¹',None)])]}

def exciton_settings(d):
    s=copy.deepcopy(d)
    for k in ('nroots','root','central','disorder_samples','seed','trajectories','max_events','start_site'):s[k]=integer(s[k],k,0 if k=='seed' else 1)
    for k in ('cluster_radius_a','neighbor_radius_a','epsilon_opt','dipole_length_a','extended_cutoff_a','linewidth_ev','disorder_mev','temperature_k','lambda_exciton_ev','overlap_sigma_ev','stokes_shift_ev','time_ps','kr_s1','knr_s1','kq_s1','transport_disorder_mev'):s[k]=finite(s[k],k)
    s['transport_supercell']=[integer(x,'Период беспорядка',1) for x in str(s['transport_supercell']).split()]
    if len(s['transport_supercell'])!=3:raise ValueError('Период беспорядка: нужны три целых числа.')
    s['central']-=1;s['start_site']-=1;s['tda']=s['tda']=='TDA';s['disorder_equivalent']=s['disorder_equivalent']=='same_type'
    from fglab_core.exciton import validate
    validate(s);method_name(s['functional']);basis_name(s['basis']);return s

class MobilityParameters(FormDialog):
    def __init__(self,studio,stage=None):
        self.studio=studio;p=studio.p;self.transport=studio.kind=='transport';self.stage=stage
        title='Параметры расчёта транспорта' if self.transport else {'states':'Состояния ORCA · параметры','spectrum':'Агрегат и спектр · параметры','transport':'Диффузия KMC · параметры'}[stage]
        values={k:v.get() for k,v in p.values.items()}
        if self.transport:values.update(site_energies=p.site.get(),site_charge_method=p.site_charge.get())
        super().__init__(p,title,values,780,760);self.source_token=self.context();self.tabs.tabBar().hide();self.cancel.hide();self.save=QPushButton('Сохранить параметры');self.save.clicked.connect(lambda:self.commit(False));self.footer.insertWidget(self.footer.count()-1,self.save);self.apply.setText('Сохранить и рассчитать');self.apply.clicked.disconnect();self.apply.clicked.connect(lambda:self.commit(True))
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame);body=QWidget();body.setObjectName('mobilityFormBody');col=QVBoxLayout(body);col.setContentsMargins(18,16,18,18);col.setSpacing(12)
        for title,fields in (TRANSPORT if self.transport else EXCITON[stage]):
            box=QWidget();box.setObjectName('mobilityFormCard');grid=QGridLayout(box);grid.setContentsMargins(13,12,13,13);grid.setSpacing(12);grid.setColumnStretch(0,1);grid.setColumnStretch(1,1);heading=QLabel(title);heading.setObjectName('mobilityFormHeading');grid.addWidget(heading,0,0,1,2)
            for i,(key,text,choices) in enumerate(fields):
                host=QWidget();line=QVBoxLayout(host);line.setContentsMargins(0,0,0,0);line.setSpacing(6)
                if choices is True:w=QCheckBox(text);w.setChecked(bool(values[key]))
                else:
                    lab=QLabel(text);lab.setWordWrap(True);line.addWidget(lab);w=QComboBox() if choices else QLineEdit(str(values[key]));w.setFixedHeight(33)
                    if choices:
                        for t,v in (choices.items() if isinstance(choices,dict) else ((x,x) for x in choices)):w.addItem(str(t),v)
                        w.setEditable(key in ('functional','basis'));index=w.findData(values[key]);index=w.findText(str(values[key])) if index<0 else index;w.setCurrentIndex(index)
                        if index<0 and w.isEditable():w.setEditText(str(values[key]))
                line.addWidget(w);grid.addWidget(host,1+i//2,i%2);self.fields[key]=w;self.rows[key]=host;w.setAccessibleName(text)
            col.addWidget(box)
        col.addStretch();scroll.setWidget(body);self.tabs.addTab(scroll,'Параметры')
        if 'functional' in self.fields:self.composite()
        if self.transport:self.fields['site_energies'].toggled.connect(self.dependencies);self.fields['reorganization_method'].currentIndexChanged.connect(self.dependencies)
        elif stage=='transport':self.fields['rate_model'].currentIndexChanged.connect(self.dependencies)
        self.dependencies();self.set_theme();screen=self.screen().availableGeometry();self.resize(min(780,screen.width()-30),min(760,screen.height()-45))
    def set_theme(self):
        from fglab_core.gui_themes import palette
        p=palette(self.app.preferences)
        if getattr(self,'_mobility_palette',None)==p:return
        self._mobility_palette=dict(p);super().set_theme();self.setStyleSheet(self.styleSheet()+f"QLineEdit,QComboBox {{min-height:31px;}} QWidget#mobilityFormBody {{background:{p['toolbar']};}} QWidget#mobilityFormCard {{background:{p['raised']};border:1px solid {p['outline']};border-radius:9px;}} QWidget#mobilityFormCard QLabel {{background:transparent;border:0;color:{p['muted']};font-size:11px;}} QLabel#mobilityFormHeading {{font-weight:650;color:{p['ink']};font-size:12px;}}")
    def context(self):return self.owner.cif.get()
    def dependencies(self,*a):
        if self.transport:
            site=self.value('site_energies');embedded=self.value('reorganization_method')=='four_point_crystal'
            for key in ('site_charge_method','ewald_real_cut_a','ewald_kmax','site_tolerance_ev'):self.fields[key].setEnabled(site)
            for key in ('embedding_cutoff_a','embedding_charge_method'):self.fields[key].setEnabled(embedded)
        elif self.stage=='transport':
            marcus=self.value('rate_model')=='marcus';self.fields['lambda_exciton_ev'].setEnabled(marcus)
            for key in ('overlap_sigma_ev','stokes_shift_ev'):self.fields[key].setEnabled(not marcus)
    def commit(self,run=True):
        try:
            self.check_context();values=self.values();p=self.owner
            if self.app.busy:raise ValueError('Дождитесь передачи предыдущего расчёта.')
            if self.transport:
                for key,default in p.defaults.items():
                    if key in ('central','ewald_kmax'):values[key]=integer(values[key],key,1 if key=='central' else 0)
                    elif isinstance(default,(int,float)):values[key]=finite(values[key],key)
                method_name(values['functional']);basis_name(values['basis'])
                if values['cutoff_a']<=0 or not 1<=values['temperature_k']<=2000 or min(values['lambda_hole_ev'],values['lambda_electron_ev'])<0:raise ValueError('Проверьте радиус, температуру и λ.')
                if values['reorganization_method']=='four_point_crystal' and not 2<=values['embedding_cutoff_a']<=30:raise ValueError('Радиус окружения: 2…30 Å.')
                if values['site_energies'] and (not 1<=values['ewald_kmax']<=18 or values['ewald_real_cut_a']<=0 or values['site_tolerance_ev']<=0):raise ValueError('Проверьте параметры Эвальда и допуск.')
            else:exciton_settings(values)
            flag='_transport_loading' if self.transport else '_ae_restoring';old=getattr(p,flag,False);setattr(p,flag,True)
            try:
                for key,var in p.values.items():
                    if key in self.fields:var.set(str(values[key]))
                if self.transport:p.site.set(values['site_energies']);p.site_charge.set(values['site_charge_method'])
            finally:setattr(p,flag,old)
            if run:
                if not self.studio.calculate(self.stage):return
            else:self.studio.settings_changed(self.stage)
            self.app.autosave_project();self.studio.refresh();self.accept()
        except Exception as e:self.fail(e)

class MolecularStates(FormDialog):
    def __init__(self,studio):
        self.studio=studio;p=studio.p;super().__init__(p,'Независимые молекулы',width=720,height=410);self.crystal=p.crystal;self.source_token=self.context();self.tabs.tabBar().hide();self.page('Молекулы');self.table=QTableWidget(len(self.crystal.species),5);self.table.setHorizontalHeaderLabels(['Молекула','Q','2S+1','Локальный корень','ΔE, eV']);self.table.verticalHeader().hide();self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);self.forms['Молекулы'].addRow(self.table)
        for i,s in enumerate(self.crystal.species):
            item=QTableWidgetItem(f'{i+1} · {s.formula}');item.setFlags(item.flags()&~Qt.ItemFlag.ItemIsEditable);self.table.setItem(i,0,item);key=str(i);state=p.type_states.get(key,{});values=[state.get('charge',0),state.get('multiplicity',1),p.selected_roots.get(key,p.values['root'].get()),p.site_shifts.get(key,0)]
            for col,v in enumerate(values,1):self.table.setItem(i,col,QTableWidgetItem(str(v)))
    def context(self):return self.owner.cif.get()
    def commit(self):
        try:
            self.check_context();p=self.owner
            if self.crystal is not p.crystal:raise ValueError('Кристалл изменён.')
            from fglab_core.interaction import checked_state
            states={};roots={};shifts={}
            for i,s in enumerate(self.crystal.species):
                q,m=checked_state(s.elements,self.table.item(i,1).text(),self.table.item(i,2).text(),'Экситоны');key=str(i);states[key]={'charge':q,'multiplicity':m};roots[key]=integer(self.table.item(i,3).text(),'Локальный корень',1);shifts[key]=finite(self.table.item(i,4).text(),'ΔE')
            p.type_states=states;p.selected_roots=roots;p.site_shifts=shifts;self.app.autosave_project();self.studio.settings_changed('spectrum');self.accept()
        except Exception as e:self.fail(e)
