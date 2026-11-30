"""Qt polymer recipe, torsion, preparation and series forms."""
import copy
from .auxiliary_dialog import present
from .polymer_controls import PREPARATIONS
from .detail_rows import DetailRows
from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QListWidget,QPushButton,QComboBox,QSpinBox,QDoubleSpinBox,QSlider,QCheckBox,QDialogButtonBox,QWidget,QLineEdit
from .nci_dialogs import FormDialog
from fglab_core.polymer_geometry import identity
RULE_FIELDS=[('Head · ID','head','1'),('Tail · ID','tail','2'),('Уходящие ID Head (пусто = один H)','head_leaving',''),('Уходящие ID Tail (пусто = один H)','tail_leaving',''),('Кратность межзвенной связи','bond_order','1'),('Длина межзвенной связи, Å','length_a','1.47'),('Торсион, °','torsion_deg','180'),('Конец Head','head_cap','source'),('Конец Tail','tail_cap','source'),('Конформационная ветвь','branch','controlled')]
class ProjectRepeat(QDialog):
    def __init__(self,p):
        super().__init__(p);self.p=p;self.identity=p.app.store.identity;self.setWindowTitle('Повторяющееся звено · проект');self.resize(520,360);col=QVBoxLayout(self);self.rows=p.app.store.geometries();self.list=QListWidget();self.list.addItems([row['name'] for row in self.rows]);col.addWidget(self.list);button=QPushButton('Импортировать');button.clicked.connect(lambda:p.safe(self.choose));self.list.itemDoubleClicked.connect(lambda item:p.safe(self.choose));col.addWidget(button)
        present(self,(435,270),primary=button)
    def choose(self):
        if self.identity!=self.p.app.store.identity or self.list.currentRow()<0:return
        from fglab_core.molecule_io import load_molecules
        path=self.rows[self.list.currentRow()]['path'];mol=load_molecules(path)[0];self.p.import_repeat(self.p.editor_geometry(mol,path));self.accept()
class PolymerRules(FormDialog):
    def __init__(self,p):
        values={}
        for title,key,default in RULE_FIELDS:
            value=p.rule.get(key,default);values[key]=' '.join(map(str,value)) if isinstance(value,list) else '' if value is None else str(value)
        super().__init__(p,'Правила линейного гомополимера',values,640,650);self.source_repeat=copy.deepcopy(p.repeat);self.tabs.tabBar().hide();self.page('Правила')
        for title,key,default in RULE_FIELDS:self.field('Правила',title,key,['source','H'] if key.endswith('_cap') else ['controlled','free'] if key=='branch' else None)
        reverse=QPushButton('Обратить направление');reverse.clicked.connect(self.reverse);self.footer.insertWidget(0,reverse)
    def reverse(self):
        for a,b in [('head','tail'),('head_leaving','tail_leaving'),('head_cap','tail_cap')]:
            av,bv=self.value(a),self.value(b)
            for key,value in ((a,bv),(b,av)):
                w=self.fields[key];w.setCurrentIndex(w.findData(value)) if isinstance(w,QComboBox) else w.setText(value)
    def commit(self):
        try:
            self.check_context();p=self.owner
            if self.source_repeat!=p.repeat:raise ValueError('Повторяющееся звено изменено.')
            rule=self.values()
            for key in ('head','tail','bond_order'):rule[key]=int(rule[key])
            for key in ('head_leaving','tail_leaving'):rule[key]=list(map(int,rule[key].replace(',',' ').split())) if rule[key].strip() else None
            for key in ('length_a','torsion_deg'):rule[key]=float(rule[key].replace(',','.'))
            from fglab_core.polymer_geometry import prepare
            prepare(p.repeat,rule)
            p.apply_rule(rule);self.accept()
        except Exception as error:self.fail(error)
class PolymerTorsions(QDialog):
    def __init__(self,p):
        super().__init__(p);self.p=p;self.identity=p.app.store.identity;self.base=p.current.copy();self.info=copy.deepcopy(p.meta);self.result_geometry=None;self.committed=False;self.setWindowTitle('Межзвенные торсионы');self.resize(390,200);self.setMinimumWidth(330);col=QVBoxLayout(self);form=QFormLayout();self.which=QSpinBox();self.which.setRange(1,len(self.info['links']));form.addRow('Связь между звеньями',self.which);col.addLayout(form);self.slider=QSlider(Qt.Orientation.Horizontal);self.slider.setRange(-180000,180000);col.addWidget(self.slider);self.angle=QDoubleSpinBox();self.angle.setRange(-180,180);self.angle.setDecimals(6);self.angle.setValue(self.info['torsions_deg'][0]);col.addWidget(self.angle);self.all=QCheckBox('Все межзвенные связи');col.addWidget(self.all);self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.preview);self.slider.setValue(round(self.angle.value()*1000));self.slider.valueChanged.connect(lambda n:self.angle.setValue(n/1000));self.angle.valueChanged.connect(self.angle_changed);self.which.valueChanged.connect(lambda n:self.angle.setValue(self.info['torsions_deg'][n-1]));self.all.toggled.connect(self.schedule);buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Apply|QDialogButtonBox.StandardButton.Cancel|QDialogButtonBox.StandardButton.RestoreDefaults);buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.commit);buttons.rejected.connect(self.reject);buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(lambda:self.angle.setValue(float(p.rule.get('torsion_deg',180))));col.addWidget(buttons);present(self,primary=buttons.button(QDialogButtonBox.StandardButton.Apply))
    def angle_changed(self,value):
        blocked=self.slider.blockSignals(True);self.slider.setValue(round(value*1000));self.slider.blockSignals(blocked);self.schedule()
    def schedule(self,*unused):
        if not self.timer.isActive():self.timer.start(16)
    def preview(self):
        if self.identity!=self.p.app.store.identity:return
        try:
            from fglab_core.polymer_geometry import twist
            m=self.base.copy();meta=copy.deepcopy(self.info)
            for index in range(len(meta['links'])) if self.all.isChecked() else [self.which.value()-1]:m,meta=twist(m,meta,index,self.angle.value())
            self.p.show_geometry(m);self.result_geometry=m,meta
        except ValueError as error:self.p.status.set(str(error))
    def commit(self):
        self.timer.stop();self.preview()
        if self.result_geometry and self.identity==self.p.app.store.identity:self.p.current=self.base;self.p.persist_edit(*self.result_geometry);self.committed=True;self.accept()
    def done(self,result):
        self.timer.stop()
        if not self.committed and self.identity==self.p.app.store.identity:self.p.show_geometry(self.base)
        super().done(result)
class PolymerMM(FormDialog):
    def __init__(self,p):
        super().__init__(p,'Геометрическая подготовка',{'method':'MMFF94s','steps':'1000'},550,340);self.tabs.tabBar().hide();self.page('Подготовка');self.field('Подготовка','Метод','method',{v:k for k,v in PREPARATIONS.items() if k!='none'});self.field('Подготовка','Итерации','steps');self.geometry=identity(p.current.data());self.apply.setText('Оптимизировать')
        from .auxiliary_dialog import compact_form
        compact_form(self,(440,190))
    def commit(self):
        try:
            self.check_context();p=self.owner
            if self.geometry!=identity(p.current.data()):raise ValueError('Геометрия изменена.')
            method=self.value('method')
            if method.startswith(('gfn-','native-')):p.prepare_orca(method)
            else:p.local({'operation':'minimize','geometry':p.current.data(),'metadata':p.meta,'method':method,'steps':int(self.value('steps'))},int(p.n.get()))
            self.accept()
        except Exception as error:self.fail(error)
class PolymerSeries(FormDialog):
    def __init__(self,p,*,embedded=False,source=None,retry=()):
        from fglab_core.polymer_analysis import PROPERTIES
        self.embedded=embedded;self.source=source;self.retry=list(retry)
        defaults={'start':1,'maximum':16,'max_atoms':3000,'max_tasks':30,'max_hours':24,'absolute':.03,'relative':.01,'min_points':6,'mm':'none','property':'ks_gap_ev','charge_mode':'fixed','rule':'lowest','bright_threshold':.01,'index':1,'window_min_ev':0,'window_max_ev':10,'stop_on_error':True,'length_policy':'adaptive'}
        previous=source[1].get('series',{}) if source else getattr(p,'series_settings',{})
        defaults.update({k:v for k,v in previous.items() if k in defaults});defaults.update(previous.get('state_selection',{}))
        if source and not retry:defaults['maximum']=max(int(defaults['maximum'])+2,int(1.5*int(defaults['maximum'])))
        super().__init__(p,'Повторить точки' if retry else 'Продолжить ряд' if source else 'Полимерный ряд',defaults,720,650)
        if embedded:
            self.setWindowFlags(Qt.WindowType.Widget);self.setWindowModality(Qt.WindowModality.NonModal);self.setMinimumSize(0,0)
            self.layout().itemAt(0).widget().hide();self.cancel.hide()
            self.setStyleSheet('');self.tabs.hide()
            from .polymer_studio import StudioColumns,card,caption
            self.columns=StudioColumns()
            self.layout().insertWidget(1,self.columns,1)
            summary,area=card('Неуспешные точки' if retry else 'Продолжить ряд' if source else 'Новый ряд')
            if source:
                title=caption(source[0].name,bold=True);area.addWidget(title)
                back=QPushButton('Вернуться к черновику');back.clicked.connect(p.series_window);area.addWidget(back,0,Qt.AlignmentFlag.AlignRight)
            self.geometry_link=QPushButton('Геометрия');self.geometry_link.clicked.connect(lambda:p.show_view('geometry'));area.addWidget(self.geometry_link,0,Qt.AlignmentFlag.AlignRight)
            from PySide6.QtWidgets import QHBoxLayout
            from .icons import icon
            def step(symbol):
                line=QHBoxLayout();glyph=caption();glyph.setPixmap(icon('work:'+symbol,'#58807b',17,self.devicePixelRatioF()).pixmap(17,17));line.addWidget(glyph,0,Qt.AlignmentFlag.AlignTop)
                stack=QVBoxLayout();stack.setSpacing(1);line.addLayout(stack,1);area.addLayout(line);a,b=caption('',bold=True),caption();stack.addWidget(a);stack.addWidget(b);return a,b
            self.series_source,self.series_source_note=step('link')
            self.sequence,self.series_goal=step('layers')
            self.length_heading,self.length_summary=step('list')
            self.length_heading.setText('Длины к рассмотрению')
            self.columns.center.addWidget(summary)
            gate,area=card('Проверка перед запуском')
            self.plan=DetailRows(('Блок ORCA','Подготовка','Следующая длина','Проверочная длина','Операция','Бюджет','Готовность'))
            area.addWidget(self.plan)
            self.columns.center.addWidget(gate);self.columns.center.addStretch(1)
        labels={'property':'Целевое свойство','start':'Начальное n','maximum':'Максимальное n','length_policy':'Политика длин','mm':'MM-подготовка','max_atoms':'Бюджет атомов','max_tasks':'Бюджет запусков ORCA','max_hours':'Бюджет времени, ч','absolute':'Абсолютный допуск','relative':'Относительный допуск, %','min_points':'Успешных точек, минимум','charge_mode':'Заряд и мультиплетность','rule':'Выбор возбуждения','bright_threshold':'Порог f для яркого состояния','index':'Номер состояния','window_min_ev':'Окно, эВ · от','window_max_ev':'до'}
        mappings={'property':PROPERTIES,'length_policy':{'adaptive':'Адаптивный ряд','fixed':'Все целые n'},'charge_mode':{'fixed':'Состояние из мастера','graph':'По графу цепи'},'rule':{'lowest':'Низшее синглетное','bright':'Первое яркое','strongest':'Максимум f в окне','index':'По номеру'},'mm':PREPARATIONS}
        if embedded:
            from .polymer_studio import card
            panel,body=card('Расчёт ряда');self.columns.side.addWidget(panel)
            form=QFormLayout();form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            body.addLayout(form);self.forms['Ряд и ресурсы']=form
            self.theory_button=QPushButton('Настроить протокол ORCA');body.addWidget(self.theory_button)
            self.theory_button.clicked.connect(lambda:self.commit(settings_only=True))
            for title in ('Сходимость','Ресурсы','Электронное состояние','Поведение при ошибках'):
                more=QPushButton(title);more.setCheckable(True);body.addWidget(more)
                advanced=QWidget();body.addWidget(advanced);advanced.hide();more.toggled.connect(advanced.setVisible)
                form=QFormLayout(advanced);form.setContentsMargins(0,0,0,0);form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
                self.forms[title]=form
            self.optical_widget=QWidget();body.addWidget(self.optical_widget);optical=QFormLayout(self.optical_widget);optical.setContentsMargins(0,0,0,0);optical.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);self.forms['Выбор возбуждения']=optical
            self.footer.removeWidget(self.apply);body.addWidget(self.apply);self.apply.setProperty('transferRole',None);self.apply.setProperty('polyPrimary',True)
            self.layout().itemAt(self.layout().count()-1).widget().hide()
            self.columns.side.addStretch(1)
        else:self.page('Ряд и ресурсы');self.page('Сходимость и состояния')
        for i,(key,title) in enumerate(labels.items()):
            page='Выбор возбуждения' if embedded and key in ('rule','bright_threshold','index','window_min_ev','window_max_ev') else 'Ряд и ресурсы' if i<(5 if embedded else 8) else 'Сходимость и состояния'
            if embedded:
                if key in ('max_hours','max_atoms','max_tasks'):page='Ресурсы'
                elif key in ('relative','absolute','min_points'):page='Сходимость'
                elif key=='charge_mode':page='Электронное состояние'
            self.field(page,title,key,{label:value for value,label in mappings[key].items()} if key in mappings else None)
        self.fields['relative'].setText(f"{float(self.draft['relative'])*100:g}")
        self.fields['relative'].setToolTip('Процент относительного изменения целевого свойства.')
        self.fields['rule'].currentIndexChanged.connect(self.plan_changed)
        self.field('Поведение при ошибках' if embedded else 'Сходимость и состояния','Остановиться при ошибке точки','stop_on_error',boolean=True)
        from PySide6.QtWidgets import QLabel,QLineEdit
        self.retry_lengths=QLineEdit(', '.join(map(str,self.retry))) if self.retry else None
        if self.retry_lengths:
            self.forms['Ряд и ресурсы'].addRow('Пересчитать n',self.retry_lengths);self.retry_lengths.textChanged.connect(self.plan_changed)
        if not embedded:self.plan=QLabel();self.plan.setWordWrap(True);self.forms['Ряд и ресурсы'].addRow(self.plan)
        for key in ('property','length_policy','mm','start','maximum','max_tasks','max_atoms','max_hours'):
            field=self.fields[key];field.currentIndexChanged.connect(self.plan_changed) if isinstance(field,QComboBox) else field.textChanged.connect(self.plan_changed)
        if embedded:
            for control in self.fields.values():
                signal=(control.currentIndexChanged if isinstance(control,QComboBox) else control.toggled if isinstance(control,QCheckBox) else control.textEdited)
                signal.connect(self.save_draft)
        self.plan_changed();self.apply.setText('Запустить ряд…' if embedded else 'Уровень теории и свойства →')

    def field(self,page,title,key,choices=None,boolean=False):
        if not self.embedded:return super().field(page,title,key,choices,boolean)
        if boolean:
            w=QCheckBox(title);w.setChecked(bool(self.draft.get(key)));self.forms[page].addRow(w)
        else:
            w=QComboBox() if choices else QLineEdit()
            w.setAccessibleName(title)
            if choices:
                for label,value in (choices.items() if isinstance(choices,dict) else ((str(x),x) for x in choices)):
                    w.addItem(label,value)
                w.setCurrentIndex(w.findData(self.draft[key]))
                w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                w.setMinimumContentsLength(10)
                w.currentTextChanged.connect(w.setToolTip);w.setToolTip(w.currentText())
            else:
                w.setText(str(self.draft[key]));w.setMinimumWidth(46)
            self.forms[page].addRow(title,w)
        self.fields[key]=w
        return w
    def save_draft(self,*_):
        # Preserve in-progress edits (including incomplete numbers) without submitting a job.
        if self.source:return
        values={}
        for k,w in self.fields.items():
            try:values[k]=self.value(k)
            except (ValueError,TypeError):continue
        values['relative']=float(values.get('relative',self.draft['relative']))
        self.owner.series_settings=values
        self.owner.app.autosave_project()

    def value(self,key):
        raw=super().value(key)
        return str(float(str(raw).replace(',','.'))/100) if key=='relative' else raw
    def load_settings(self,values):
        from PySide6.QtCore import QSignalBlocker
        values=self.draft|values|values.get('state_selection',{})
        for key,field in self.fields.items():
            value=values.get(key)
            with QSignalBlocker(field):
                if isinstance(field,QComboBox):
                    field.setCurrentIndex(field.findData(value));field.setToolTip(field.currentText())
                elif isinstance(field,QCheckBox):field.setChecked(bool(value))
                else:field.setText(f'{float(value)*100:g}' if key=='relative' else str(value))
        self.plan_changed()
    def selected_lengths(self):
        lengths=sorted({int(n.strip()) for n in self.retry_lengths.text().split(',') if n.strip()})
        if not lengths or not set(lengths)<=set(self.retry):raise ValueError('Укажите n из списка неуспешных точек.')
        return lengths
    def plan_changed(self,*args):
        from fglab_core.polymer_protocol import plan_labels,required_block
        try:
            opts={k:self.value(k) for k in ('property','start','maximum','length_policy','max_tasks','max_hours','max_atoms')}
            if self.retry:opts['selected_lengths']=self.selected_lengths()
            shown,count=plan_labels(opts)
            if self.embedded:
                self.optical_widget.setVisible(opts['property']=='optical_ev')
                rule=self.value('rule');optical=self.forms['Выбор возбуждения']
                for key,condition in [('bright_threshold',rule=='bright'),('index',rule=='index'),('window_min_ev',rule=='strongest'),('window_max_ev',rule=='strongest')]:optical.setRowVisible(self.fields[key],condition)
                from fglab_core.polymer_analysis import PROPERTIES
                label=self.forms['Сходимость'].labelForField(self.fields['absolute'])
                if label is not None:label.setText('Абс. допуск, '+('а. е.' if opts['property'].startswith('alpha') else 'эВ'))
                record=self.source[1] if self.source else {}
                repeat=record.get("repeat",self.owner.repeat);recipe=record.get("rule",self.owner.rule)
                self.series_source.setText((repeat.get('name','Звено')+f" · A {recipe.get('head','—')} / B {recipe.get('tail','—')}") if repeat else 'Звено не выбрано')
                template=record.get('template',{}) if self.source else getattr(self.owner,'series_template',{});settings=template.get('settings',{})
                theory=' / '.join(str(settings.get(k,'')) for k in ('functional','basis')).strip(' /')
                self.series_source_note.setText(('Свободные торсионы' if recipe.get('branch')=='free' else 'Фиксированные торсионы') if repeat else '')
                self.sequence.setText(theory or 'Уровень теории не выбран')
                self.series_goal.setText(PROPERTIES[opts['property']]+(' · с оптимизацией ORCA' if template.get('optimize') else ' · на подготовленной геометрии') if template else PROPERTIES[opts['property']])
                self.length_summary.setText(f'{shown} · всего {count}')
                from fglab_core.polymer_protocol import series_schedule
                recorded={pt.get('n') for pt in record.get('points',()) if pt.get('status')=='completed' and opts['property'] in pt.get('values',{})}
                schedule=series_schedule(opts);candidate=next((n for n in schedule if n not in recorded),None)
                confirm=(record.get('convergence_candidate') or {}).get('confirm_at') if opts['property']==record.get('series',{}).get('property') else None
                readiness='Не выбрано повторяющееся звено' if not repeat else 'Настройте протокол ORCA' if not template else 'Протокол выбран'
                if template:
                    from fglab_core.polymer_protocol import validate_target
                    try:validate_target(template,dict(opts,state_selection={k:self.value(k) for k in ("rule","bright_threshold","index","window_min_ev","window_max_ev")}))
                    except ValueError as error:readiness=str(error)
                self.plan.update_values({'Блок ORCA':required_block(opts['property']),
                    'Подготовка':self.fields['mm'].currentText(),
                    'Следующая длина':f'n = {candidate}' if candidate is not None else '—',
                    'Проверочная длина':f'n ≥ {confirm}' if confirm else '',
                    'Операция':'Серверный ряд',
                    'Бюджет':f"{opts['max_atoms']} атомов · до {opts['max_tasks']} запусков ORCA · {opts['max_hours']} ч",
                    'Готовность':readiness})
                self.apply.setEnabled(bool(repeat))
                self.theory_button.setEnabled(bool(repeat))
                return
            self.plan.setText(f"Длины ({count}): {shown}\nРасчётный блок: {required_block(opts['property'])}\nБюджет: {opts['max_atoms']} атомов, {opts['max_tasks']} запусков ORCA, {opts['max_hours']} ч.")
        except (ValueError,TypeError,KeyError):
            if self.embedded:self.plan.update_values({'Готовность':'Укажите допустимый диапазон.'});self.length_summary.clear();self.apply.setEnabled(False)
            else:self.plan.setText('Укажите допустимый диапазон.')
    def commit(self,*,settings_only=False):
        try:
            if not self.embedded:self.check_context()
            p=self.owner;opts=self.values()
            for key in ('start','maximum','max_atoms','max_tasks','min_points','index'):opts[key]=int(opts[key])
            for key in ('absolute','relative','max_hours','bright_threshold','window_min_ev','window_max_ev'):opts[key]=float(str(opts[key]).replace(',','.'))
            if not self.source:p.series_settings=opts.copy();p.app.autosave_project()
            opts['adaptive']=opts['length_policy']=='adaptive'
            opts['state_selection']={key:opts.pop(key) for key in ('rule','bright_threshold','index','window_min_ev','window_max_ev')}
            if self.retry:opts.update(selected_lengths=self.selected_lengths(),adaptive=False)
            p.configure_series(opts,self.source,settings_only=settings_only);self.error_label.hide()
            if not self.embedded:self.accept()
        except Exception as error:self.fail(error)
