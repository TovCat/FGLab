"""Native operation dialogs for the original photophysics planner and forms."""
import copy
from types import SimpleNamespace
from PySide6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QTabWidget,QLabel,
    QPushButton,QGroupBox,QSpinBox,QComboBox,QCheckBox,QLineEdit)
from .wizard_forms import TheoryEditor,PropertyForm,scroll_page
from .workers import LatestWorker
from .wizard_advisor import RecommendationDialog
from .original_photo_builders import OriginalPhotoBuilders
from fglab_core.photophysics_operations import OPERATIONS,PAIR,RATES,targets,build_operation

class PhotoForm(PropertyForm,OriginalPhotoBuilders):
    def field(self,parent,title,key,*args,**kwargs):
        if key in self.owner.hidden_parameters:return None
        return super().field(parent,title,key,*args,**kwargs)

class PhotoRecommendation(RecommendationDialog):
    def refresh(self):
        settings=copy.deepcopy(self.owner.data);study=copy.deepcopy(self.owner.snapshot);kind=self.owner.kind;state=copy.deepcopy(self.owner.state);preference=self.preference;self.apply.setEnabled(False)
        gid=self.owner.geometry_choice.currentData() if self.owner.geometry_choice else state['active_geometry'] if state else study['initial_geometry']
        def advise(cancel):
            import numpy as np
            from fglab_core.docking import Molecule
            from fglab_core.theory_profile import compute,packet
            from fglab_core.theory_recommendations import recommend
            g=study['geometries'][gid];m=Molecule(g['elements'],np.asarray(g['xyz_a']),study['name'])
            profile=compute(packet(m,int(settings['charge']),int(settings['multiplicity'])),cancel=cancel)
            requested='geometry' if kind=='gs_opt' or kind=='opt' and state and state['label']=='S0' else 'ir' if kind=='freq' and state and state['label']=='S0' else 'excited_opt' if kind=='opt' else 'photophysics'
            rec=recommend(requested,m,int(settings['charge']),int(settings['multiplicity']),geometry=settings if requested=='ir' else None,profile=profile,options=settings,budget=settings,preference=preference)
            if state:
                from fglab_core.molecule_workflow import THEORY_KEYS
                saved=study['models'][state['model']]['settings'];rec['settings'].update({k:copy.deepcopy(saved[k]) for k in THEORY_KEYS if k in saved});rec['settings']['tda']=saved.get('tda',False);rec['inherit_optimization']=True
                rec['reasons'].insert(0,'Использовать уровень выбранного состояния: сохраняется единый гамильтониан S/T.')
                rec['notes'].append('Для смены уровня теории сначала рассчитайте вертикальные состояния с новым уровнем и выберите соответствующее состояние.')
                rec['selected_protocol']='state_model_consistency'
                from fglab_core.theory_cost import estimate
                rec['cost']=estimate(requested,profile,rec['settings'],settings)
            rec['settings'].setdefault('solvent',settings['solvent']);rec['settings'].setdefault('solvation_model',settings['solvation_model']);return rec
        self.worker.submit(advise)
    def commit(self):
        if not self.current or not self.apply.isEnabled():return
        self.owner.data.update(self.current['settings']);self.owner.theory.refresh();self.owner.forms.refresh();self.accept()

class PhotoOperationDialog(QDialog):
    def __init__(self,owner,kind,state_id=None,action=None):
        super().__init__(owner);self.owner=owner;self.kind=kind;self.snapshot=copy.deepcopy(owner.study);self.study_id=owner.current;self.state=self.snapshot['states'].get(state_id);self.state_id=state_id;self.pending=None
        self.model=SimpleNamespace(preferences={});self.profile=None;self.advisors=[];self.pickers=[];self.form=None
        self.initial_action=copy.deepcopy(action or {});self.initial_action.pop('settings',None)
        from fglab_core.docking import Molecule
        self.molecule=Molecule.from_dict(self.snapshot['molecule'])
        self.data=copy.deepcopy(owner.settings)
        if self.state:
            saved=self.snapshot['models'][self.state['model']]['settings'];self.data.update(copy.deepcopy(saved))
            if 'excited_solver_defaults' not in saved:
                from fglab_core.excited_solver import prepare
                self.data['excited_solver_defaults']=prepare(saved)['excited_solver_defaults']
        self.data.update(copy.deepcopy((action or {}).get('settings',{})))
        for key in ('cores','memory_per_core_mb'):self.data[key]=owner.preferences.get(key,self.data[key])
        if kind in RATES:self.data.update(esd_method='AH',esd_usej=True,esd_samefreq=False)
        self.data['output']=str(owner.store.root/'results');self.hidden_parameters={'esd_spectrum','esd_states','esd_fluor_root','esd_gs_optimize','esd_writehess'}
        self.setWindowTitle(OPERATIONS[kind][1]);self.resize(960,800);root=QVBoxLayout(self);root.addWidget(QLabel((self.state['label'] if self.state else self.snapshot['name'])+' · '+OPERATIONS[kind][1]))
        self.book=QTabWidget();root.addWidget(self.book,1);self.theory=TheoryEditor(self.data,shared=self.data)
        optimize=kind in {'opt','gs_opt','abs','fluor'}|RATES|{'ci','mecp'};self.theory.set_optimization_enabled(optimize);self.theory.set_state_locked(bool(self.state))
        for key,row in self.theory.rows.items():
            if key.startswith('opt_'):row.setVisible(optimize)
        self.book.addTab(self.theory,'Уровень теории')
        self.basic_scroll,self.basic=scroll_page();self.advanced_scroll,self.advanced=scroll_page();self.book.addTab(self.basic_scroll,'Параметры');self.book.addTab(self.advanced_scroll,'Продвинутые параметры')
        self.geometry_keys=list(self.snapshot['geometries']);self.geometry_choice=None;self.target_choice=None;self.target_keys=targets(self.snapshot,self.state,kind) if kind in PAIR else []
        if kind in ('gs_opt','opt','freq','soc','ci','mecp'):
            self.geometry_choice=QComboBox()
            for gid in self.geometry_keys:self.geometry_choice.addItem(self.snapshot['geometries'][gid]['label']+' · '+gid[-6:],gid)
            selected=self.initial_action.get('geometry') or (self.state['active_geometry'] if self.state else self.snapshot['initial_geometry']);self.geometry_choice.setCurrentIndex(self.geometry_keys.index(selected));self.choice_row('Геометрия',self.geometry_choice)
        if self.target_keys:
            self.target_choice=QComboBox()
            for key in self.target_keys:self.target_choice.addItem(owner.state_label(key),key)
            if self.initial_action.get('target') in self.target_keys:self.target_choice.setCurrentIndex(self.target_keys.index(self.initial_action['target']))
            self.choice_row('Конечное состояние',self.target_choice)
        self.form_basic=QWidget();QVBoxLayout(self.form_basic).setContentsMargins(0,0,0,0);self.basic.layout().addWidget(self.form_basic)
        self.form_advanced=QWidget();QVBoxLayout(self.form_advanced).setContentsMargins(0,0,0,0);self.advanced.layout().addWidget(self.form_advanced)
        self.form_kind='photo_vertical' if kind=='vertical' else 'photo_ground' if kind=='gs_opt' else 'photo_opt' if kind=='opt' else 'photo_freq' if kind=='freq' else 'photo_soc' if kind=='soc' else 'photo_cross' if kind in ('ci','mecp') else 'photo_esd'
        self.options={};self.option_widgets={};self.render();self.build_options()
        self.book.setCurrentIndex(0 if kind=='gs_opt' else 1)
        box=QGroupBox('Запрашиваемые ресурсы');row=QHBoxLayout(box);self.resources={}
        for label,key in [('Ядра CPU','cores'),('МБ на ядро (%MaxCore)','memory_per_core_mb')]:
            row.addWidget(QLabel(label));spin=QSpinBox();spin.setRange(1,1048576);spin.setValue(int(self.data[key]));spin.valueChanged.connect(lambda value,k=key:self.data.__setitem__(k,value));row.addWidget(spin);self.resources[key]=spin
        root.addWidget(box);self.message=QLabel();self.message.setWordWrap(True);root.addWidget(self.message)
        row=QHBoxLayout();advise=QPushButton('Посоветовать уровень теории');advise.clicked.connect(self.advise);row.addWidget(advise);row.addStretch();close=QPushButton('Закрыть');close.clicked.connect(self.reject);row.addWidget(close);self.launch=QPushButton('Запустить');self.launch.setProperty('transferRole','primary');self.launch.clicked.connect(self.prepare_submit);row.addWidget(self.launch);root.addLayout(row)
        self.worker=LatestWorker(self);self.worker.ready.connect(self.prepared);self.worker.failed.connect(self.failure)
    def choice_row(self,title,choice):
        row=QHBoxLayout();row.addWidget(QLabel(title));row.addWidget(choice,1);self.basic.layout().addLayout(row)
    def render(self):
        for host in (self.form_basic,self.form_advanced):
            while host.layout().count():
                item=host.layout().takeAt(0)
                if item.widget():item.widget().deleteLater()
        if self.form:self.form.deleteLater()
        self.forms=self.form=PhotoForm(self,self.form_kind,self.data,self.form_basic,self.form_advanced);self.forms.rebuildRequested.connect(self.render)
    def build_options(self):
        kind=self.kind
        if kind in ('opt','freq') and self.state:
            box=self.option_group('Root на другой исходной геометрии');self.option(box,'Номер root (для нового seed)','seed_root',str(self.state['root']));self.option(box,'Обоснование сопоставления','seed_reason','');self.option(box,'Соответствие состояния подтверждено','seed_confirmed',False)
        if kind in ('isc','risc','phosp'):
            box=self.option_group('SOC / сопоставление')
            for title,key,value,choices in [('Геометрия SOC','soc_geometry','reference',['reference','final']),('SROOT (пусто — подтверждённый mapping)','sroot_override','',None),('TROOT (пусто — подтверждённый mapping)','troot_override','',None),('Подтверждаю SROOT/TROOT','mapping_confirmed',False,None),('ETF','etf',True,None)]:self.option(box,title,key,value,choices)
            if kind=='phosp':self.option(box,'Усреднение триплетных подуровней','sublevel_mode','equal',['equal','boltzmann']);self.option(box,'Три SOC eigenstate roots','soc_roots','');self.option(box,'Подуровни идентифицированы','soc_roots_confirmed',False)
        if kind=='ic':self.option(self.option_group('NACME'),'ETF','etf',True)
        if kind in ('ci','mecp'):
            box=self.option_group('Пересечение')
            if kind=='ci':self.option(box,'Метод','method','UBP',['UBP','GRADIENT_PROJECTION','GP_NONACME']);self.option(box,'SF roots (S₀/Sₙ)','sf_roots','1 3');self.option(box,'Singlet-like SF roots подтверждены','sf_roots_confirmed',False)
            else:self.option(box,'Специальный Hessian SurfCrossNumFreq','effective_hessian',False)
            self.option(box,'Допуск зазора, Eh','etol_hartree','0.0001')
    def option_group(self,title):
        box=QGroupBox(title);QVBoxLayout(box);self.basic.layout().addWidget(box);return box
    def option(self,parent,title,key,value,choices=None):
        self.options[key]=value;row=QHBoxLayout();row.addWidget(QLabel(title),1)
        if isinstance(value,bool):
            field=QCheckBox();field.setChecked(value);field.toggled.connect(lambda v,k=key:self.options.__setitem__(k,v))
        elif choices:
            field=QComboBox();field.addItems(choices);field.setCurrentText(value);field.currentTextChanged.connect(lambda v,k=key:self.options.__setitem__(k,v))
        else:field=QLineEdit(str(value));field.textEdited.connect(lambda v,k=key:self.options.__setitem__(k,v))
        row.addWidget(field,1);parent.layout().addLayout(row);self.option_widgets[key]=field
    def refresh_property_optimizer(self,key):pass
    def invalidate(self):pass
    def state_snapshot(self):
        from geometry_editor.model import Molecule
        gid=self.geometry_choice.currentData() if self.geometry_choice else self.state['active_geometry'] if self.state else self.snapshot['initial_geometry'];g=self.snapshot['geometries'][gid];m=Molecule()
        for element,xyz in zip(g['elements'],g['xyz_a']):m.add_atom(element,xyz)
        m.charge=int(self.data['charge']);m.multiplicity=int(self.data['multiplicity']);m.perceive_connectivity();return m.data()
    def pick_atoms(self,key):
        from .wizard_pickers import AtomPicker
        self.model.properties={'photo':self.data};self.model.state_snapshot=self.state_snapshot
        picker=AtomPicker(self,'photo',key);self.pickers.append(picker);picker.show()
    def advise(self):
        window=PhotoRecommendation(self);self.advisors.append(window);window.show()
    def action_values(self):
        action={**copy.deepcopy(self.initial_action),'kind':self.kind,'state':self.state_id}
        if self.kind=='vertical':action['geometry']=self.snapshot['initial_geometry']
        if self.geometry_choice:action['geometry']=self.geometry_choice.currentData()
        if self.target_choice:action['target']=self.target_choice.currentData()
        options=copy.deepcopy(self.options)
        for key in ('sroot_override','troot_override','seed_root'):options[key]=int(options[key]) if options.get(key) else None
        if 'soc_roots' in options:options['soc_roots']=[int(x) for x in options['soc_roots'].split()]
        if 'sf_roots' in options:
            roots=[int(x) for x in options['sf_roots'].split()]
            if len(roots)!=2:raise ValueError('Нужны два SF root.')
            options.update(sf_iroot=roots[0],sf_jroot=roots[1],sf_roots=roots)
        if 'etol_hartree' in options:options['etol_hartree']=float(options['etol_hartree'])
        action['options']={**self.initial_action.get('options',{}),**options};return action
    def prepare_submit(self):
        if not self.worker.idle() or self.owner.server.submission_pending:return
        try:
            if self.owner.current!=self.study_id:raise ValueError('Выбранная геометрия изменилась. Откройте расчёт заново.')
            action=self.action_values()
        except (ValueError,TypeError) as error:self.failure(error);return
        settings=copy.deepcopy(self.data);study=copy.deepcopy(self.owner.study);store=self.owner.store;self.pending=(copy.deepcopy(settings),copy.deepcopy(study),copy.deepcopy(action));self.launch.setEnabled(False);self.message.setText('Проверка параметров…')
        def build(cancel):
            from fglab_core.photophysics_project import validate_binding
            from fglab_core.task_resources import apply
            study['binding'].update(validate_binding(study,store));apply(settings);return build_operation(study,settings,action)
        self.worker.submit(build)
    def prepared(self,data):
        if self.pending is None:return
        settings,study,action=self.pending
        try:current_action=self.action_values()
        except (ValueError,TypeError) as error:self.failure(error);return
        if self.owner.current!=self.study_id or self.data!=settings or self.owner.study!=study or current_action!=action:self.failure(ValueError('Геометрия или параметры изменились. Нажмите «Запустить» ещё раз.'));return
        self.owner.submit_operation(data,self)
    def failure(self,error):self.pending=None;self.launch.setEnabled(True);self.message.setText(str(error))
    def done(self,result):
        self.pending=None;self.worker.cancel()
        for picker in self.pickers:picker.close()
        super().done(result)
    def idle(self):return self.worker.idle() and all(w.worker.idle() for w in self.advisors) and all(p.preview.idle() for p in self.pickers)
    def shutdown(self):
        self.worker.close()
        for w in self.advisors:w.worker.close();w.close()
        self.close()
