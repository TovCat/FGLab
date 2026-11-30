"""Original first-order photophysics network hosted by native Qt controls."""
import copy,json
from pathlib import Path
import numpy as np
from .auxiliary_dialog import present
from PySide6.QtCore import Qt,QTimer,QSignalBlocker
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QGridLayout,QTabWidget,
    QLabel,QComboBox,QLineEdit,QCheckBox,QPushButton,QTextBrowser,QDialog,QFileDialog,
    QAbstractItemView,QScrollArea,QMenu)
from matplotlib.figure import Figure
from .workers import LatestWorker
from .plots import ScientificCanvas
from .atom_table import ClearableTable
from .table import SnapshotTable
from fglab_core.photophysics_model import compatible_channel,signature,uid,PROCESSES
from fglab_core.photophysics_kinetics import initial_population,solve_network,required_processes

class KineticsPage(QWidget):
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.context=None;self.signature=None;self.result={};self.snapshot={};self.expected={};self.closure_reason='';self.saved_id=None;self.plot_windows=[];self.dialogs=[];self._sync=False;self.pending=None
        self.worker=LatestWorker(self);self.worker.ready.connect(self.computed);self.worker.failed.connect(self.failure)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(100);self.timer.timeout.connect(self.compute)
        self.root=QVBoxLayout(self);self.root.setContentsMargins(5,5,5,5);self.book=QTabWidget();self.root.addWidget(self.book,1)
        channels=QWidget();column=QVBoxLayout(channels);self.table=ClearableTable();self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.model=SnapshotTable(('Из','В','Канал','k, s⁻¹','T, K','Пригодность'),parent=self.table);self.table.setModel(self.model);self.table.selectionModel().selectionChanged.connect(self.channel_selection_changed);self.table.verticalHeader().hide();self.table.horizontalHeader().setStretchLastSection(True);column.addWidget(self.table,1)
        row=QHBoxLayout()
        for title,call in [('Новый / неизвестный канал',lambda:owner.channel_dialog()),('Изменить / подтвердить',self.edit_channel),('Обновить',self.refresh_channels)]:
            b=QPushButton(title);b.clicked.connect(call);row.addWidget(b)
        self.no_channels=QLabel();self.no_channels.setWordWrap(True);column.addWidget(self.no_channels)
        column.addLayout(row);self.book.addTab(channels,'Каналы')
        network=QWidget();column=QVBoxLayout(network);controls=QWidget();controls_layout=QVBoxLayout(controls);controls_layout.setContentsMargins(0,0,0,0);grid=QGridLayout();self.fields={};self.field_hosts={}
        for row,entries in enumerate([
            [('Начальное возбуждение','mode','state',['state','manual','wavelength']),('Состояние','state',None,[]),('Температура, K','temperature','298.15',None),('Prompt / delayed граница, s','boundary','1e-7',None)],
            [('Длина волны, nm','wavelength','400',None),('FWHM, eV','fwhm','.15',None),('Смесь: метка=доля; …','mixture','',None)]]):
            for col,(label,key,value,choices) in enumerate(entries):
                host=QWidget();form=QVBoxLayout(host);form.setContentsMargins(0,0,5,0);form.addWidget(QLabel(label))
                if choices is not None:
                    field=QComboBox()
                    if key=='mode':
                        for code,title in zip(choices,('Одно состояние','Смесь состояний','По длине волны')):field.addItem(title,code)
                    else:field.addItems(choices)
                    if value is not None:field.setCurrentIndex(field.findData(value) if key=='mode' else field.findText(value))
                else:field=QLineEdit(value)
                field.setMinimumWidth(0);form.addWidget(field);grid.addWidget(host,row,col,1,2 if key=='mixture' else 1);self.fields[key]=field;self.field_hosts[key]=host
        controls_layout.addLayout(grid);row=QHBoxLayout()
        for key,title,default in [('cascade','Быстрый Sn → S₁ при возбуждении (допущение)',False),('sink','Триплеты — необратимый sink',False),('sensitivity','Чувствительность',True)]:
            field=QCheckBox(title);field.setChecked(default);self.fields[key]=field;row.addWidget(field)
        controls_layout.addLayout(row);self.control_scroll=self.horizontal_controls(controls);column.addWidget(self.control_scroll);self.figure=Figure(figsize=(8,4));self.canvas=ScientificCanvas(self.figure,self);column.addWidget(self.canvas,1);self.output=QTextBrowser();self.output.setMaximumHeight(160);column.addWidget(self.output);self.book.addTab(network,'Кинетическая модель')
        row=QHBoxLayout()
        for title,call in [('Рассчитать локально',self.compute),('Сохранить вариант',self.save_result)]:
            b=QPushButton(title);b.clicked.connect(lambda checked=False,f=call:self.safe(f));row.addWidget(b)
        more=QPushButton('Действия…');menu=QMenu(more);more.setMenu(menu)
        for title,call in [('Каналы модели',self.model_channels),('T-зависимость',self.temperature_window),('Подробно / чувствительность',self.details),('Экспорт',self.export),('PNG / SVG',self.export_plot)]:
            menu.addAction(title,lambda checked=False,f=call:self.safe(f))
        row.addWidget(more);row.addStretch()
        actions=QWidget();actions.setLayout(row);row.setContentsMargins(0,0,0,0);self.action_scroll=self.horizontal_controls(actions);self.root.addWidget(self.action_scroll);self.message=QLabel();self.message.setWordWrap(True);self.root.addWidget(self.message)
        self.fields['mode'].currentIndexChanged.connect(self.initial_fields);self.initial_fields()
    def initial_fields(self,*_):
        mode=self.fields['mode'].currentData()
        for key,needed in [('state','state'),('mixture','manual'),('wavelength','wavelength'),('fwhm','wavelength')]:
            self.field_hosts[key].setVisible(mode==needed)
        controls=self.control_scroll.widget();controls.layout().activate()
        self.control_scroll.setFixedHeight(controls.sizeHint().height()+self.control_scroll.horizontalScrollBar().sizeHint().height()+4)
    @staticmethod
    def horizontal_controls(widget):
        scroll=QScrollArea();scroll.setFrameShape(QScrollArea.Shape.NoFrame);scroll.setWidgetResizable(True);scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);scroll.setWidget(widget);scroll.setFixedHeight(widget.sizeHint().height()+scroll.horizontalScrollBar().sizeHint().height()+4);return scroll
    def safe(self,call):
        try:call()
        except (ValueError,KeyError,IndexError,TypeError) as error:self.failure(error)
    def failure(self,error):self.pending=None;self.message.setText(str(error))
    def refresh_channels(self):
        study=self.owner.study;model=self.owner.model_id();rows=[]
        if study:
            for key,row in study['transitions'].items():
                if row['model']==model:rows.append((key,(self.owner.state_label(row['source']),self.owner.state_label(row['target']),PROCESSES.get(row['process'],row['process']),row.get('rate_s1'),row.get('temperature_k'),compatible_channel(study,row)[1] or '✓')))
        with QSignalBlocker(self.table.selectionModel()):
            self.model.bind_snapshot([key for key,row in rows],[['—' if v is None else f'{v:.6g}' if isinstance(v,float) else v for v in row] for key,row in rows])
        self.no_channels.setText('В выбранной модели пока нет каналов.' if study else 'Выберите геометрию и электронную модель.')
        self.no_channels.setVisible(not rows)
    def refresh(self):
        study=self.owner.study;context=(self.owner.current,self.owner.model_id());self.refresh_channels()
        old=self.fields['state'].currentData();excited=[k for k,s in (study or {}).get('states',{}).items() if s['model']==context[1] and s['label']!='S0']
        field=self.fields['state'];field.clear()
        for key in excited:field.addItem(self.owner.state_label(key),key)
        field.setCurrentIndex(field.findData(old) if old in excited else next((i for i,k in enumerate(excited) if study['states'][k]['label']=='S1'),0));self.book.widget(1).setEnabled(bool(excited))
        current_signature=signature({'states':study['states'],'transitions':study['transitions']}) if study else None
        if context!=self.context:
            self.worker.cancel();self.timer.stop();self.context=context;self.result={};self.snapshot={};self.expected={};self.closure_reason='';self.saved_id=None;self.pending=None;self.figure.clear();self.canvas.draw_idle();self.output.clear();self.message.clear();self.signature=current_signature
            prior=[(k,v) for k,v in (study or {}).get('kinetic_models',{}).items() if v.get('model')==context[1] and v.get('result')]
            if prior:
                key,record=prior[-1];self.saved_id=key;self.snapshot=copy.deepcopy(record.get('parameters',{}));self.snapshot['study']=copy.deepcopy(study);pars=self.snapshot
                self.fields['temperature'].setText(str(pars.get('temperature',298.15)));self.fields['boundary'].setText('' if pars.get('prompt_boundary_s') is None else str(pars['prompt_boundary_s']));self.expected=copy.deepcopy(pars.get('expected',{}));self.closure_reason=pars.get('closure_reason','');self.fields['sink'].setChecked(bool(pars.get('terminal_states')))
                initial=pars.get('initial',{});self.fields['mixture'].setText('; '.join(self.owner.state_label(k)+'='+str(v) for k,v in initial.items() if k in study['states']));mode=self.fields['mode'];mode.setCurrentIndex(mode.findData('manual' if len(initial)>1 else 'state'))
                if len(initial)==1:self.fields['state'].setCurrentIndex(self.fields['state'].findData(next(iter(initial))))
                self.result=copy.deepcopy(record['result']);self.render();self.book.setCurrentIndex(1)
                if record.get('compatibility_signature')!=current_signature:self.output.setPlainText('СОХРАНЁННЫЙ РЕЗУЛЬТАТ УСТАРЕЛ: изменены состояния или каналы. Пересчитайте модель.\n\n'+self.output.toPlainText())
        elif current_signature!=self.signature:
            self.signature=current_signature
            if self.result or self.pending:
                self.worker.cancel();self.pending=None;self.message.setText('Новые состояния / каналы: обновление кинетики…');self.timer.start()
    def focus_channel(self,key,focus=False):
        if key not in self.model.ids:return
        row=self.model.ids.index(key)
        if focus:self.book.setCurrentIndex(0)
        with QSignalBlocker(self.table.selectionModel()):self.table.selectRow(row)
        if focus:self.table.scrollTo(self.model.index(row,0))
    def channel_selection_changed(self,*unused):
        if self.owner.view!='kinetics' or not self.table.isVisible():return
        rows=self.table.selectionModel().selectedRows()
        if rows:self.owner.select_entity('transition',self.model.ids[rows[0].row()])
        elif self.owner.selected and self.owner.selected[0]=='transition':self.owner.select_entity(None,None)
    def edit_channel(self):
        selected=self.table.selectionModel().selectedRows()
        if selected:self.owner.channel_dialog(self.model.ids[selected[0].row()])
    def parameters(self):
        study=self.owner.study
        if not study or not self.fields['state'].count():raise ValueError('Сначала рассчитайте или импортируйте возбуждённые состояния.')
        if study.get('binding',{}).get('status')!='current':raise ValueError('Исходная геометрия изменилась; сохранённый результат устарел.')
        s=copy.deepcopy(study);model=self.owner.model_id();fields=self.fields;mode=fields['mode'].currentData();values={};excited=[k for k,st in s['states'].items() if st['model']==model and st['label']!='S0']
        if mode=='manual':
            bylabel={self.owner.state_label(k):k for k in excited};byshort={}
            for k in excited:byshort.setdefault(s['states'][k]['label'],[]).append(k)
            for entry in fields['mixture'].text().split(';'):
                if not entry.strip():continue
                label,v=entry.rsplit('=',1);label=label.strip();key=bylabel.get(label)
                if key is None:
                    if len(byshort.get(label,[]))!=1:raise ValueError('Неоднозначное состояние смеси: '+label)
                    key=byshort[label][0]
                values[key]=float(v)
        initial,assumptions=initial_population(s,model,mode,fields['state'].currentData(),values,float(fields['wavelength'].text()),float(fields['fwhm'].text()),fields['cascade'].isChecked());terminals=[k for k in excited if s['states'][k]['spin']=='triplet'] if fields['sink'].isChecked() else [];initial={k:v for k,v in initial.items() if k not in terminals}
        if self.closure_reason:assumptions.append('Explicit process exclusions: '+self.closure_reason)
        if terminals:assumptions.append('All triplets are explicitly treated as irreversible dark terminal sinks; no phosphorescence / TADF prediction in this reduced model.')
        return {'study':s,'model':model,'initial':initial,'temperature':float(fields['temperature'].text()),'prompt_boundary_s':float(fields['boundary'].text()) if fields['boundary'].text().strip() else None,'terminal_states':terminals,'expected':copy.deepcopy(self.expected),'assumptions':assumptions,'closure_reason':self.closure_reason},fields['sensitivity'].isChecked()
    def compute(self):self.safe(self.start_compute)
    def start_compute(self):
        self.timer.stop();snapshot,sensitivity=self.parameters();context=self.context;fingerprint=signature({'states':snapshot['study']['states'],'transitions':snapshot['study']['transitions']});self.pending=(context,fingerprint,snapshot);self.message.setText('Локальный расчёт…');self.book.setCurrentIndex(1)
        def work(cancel):
            s=snapshot['study'];r=solve_network(s,snapshot['model'],snapshot['initial'],temperature=snapshot['temperature'],prompt_boundary_s=snapshot['prompt_boundary_s'],terminal_states=snapshot['terminal_states'],expected=snapshot['expected'],sensitivity=sensitivity,cancel=cancel);r['assumptions']=snapshot['assumptions'];r['channel_provenance']={k:v.get('provenance',{}) for k,v in s['transitions'].items() if v['model']==snapshot['model'] and compatible_channel(s,v,snapshot['temperature'])[0]};return context,fingerprint,snapshot,r
        self.worker.submit(work)
    def computed(self,packet):
        context,fingerprint,snapshot,result=packet
        if context!=self.context or self.pending is None or self.pending[:2]!=(context,fingerprint):return
        current=self.owner.study
        if fingerprint!=signature({'states':current['states'],'transitions':current['transitions']}):return
        self.pending=None;self.snapshot=snapshot;self.signature=fingerprint;self.result=result;self.render();self.save_result()
    def render(self):
        r=self.result;s=self.snapshot['study'];self.figure.clear();a=self.figure.add_subplot(121);b=self.figure.add_subplot(122);times=np.asarray(r['times_s']);p=np.asarray(r['populations'])
        for i,label in enumerate(r['labels']):a.plot(times,p[:,i],label=label)
        a.set_xscale('symlog',linthresh=max(times[1],1e-18));a.set_xlabel('t / s');a.set_ylabel('Населённость');a.legend(fontsize=8)
        b.plot(times,r['fluorescence_intensity_s1'],label='F');b.plot(times,r['phosphorescence_intensity_s1'],label='P');b.set_xscale('symlog',linthresh=max(times[1],1e-18));b.set_xlabel('t / s');b.set_ylabel('I / s⁻¹');b.legend();self.figure.tight_layout();self.canvas.draw_idle()
        text=('Количественный PLQY: '+json.dumps(r['plqy'],ensure_ascii=False) if r['complete'] else 'PLQY не определён: неизвестны обязательные каналы или есть замкнутые / trap состояния.\nКривые условны и используют только известные скорости.')+'\nСреднее время пребывания, s: '+str(r['residence_lifetime_s'])+'\n'
        text+=''.join(s['states'][m['state']]['label']+' · '+m['process']+' · '+m['reason']+'\n' for m in r['missing'])
        if r['trapped_states']:text+='Trap: '+', '.join(s['states'][k]['label'] for k in r['trapped_states'])+'\n'
        if r.get('time_gated_fluorescence'):text+='Временной prompt/delayed gate: '+json.dumps(r['time_gated_fluorescence'],ensure_ascii=False)+'\n'
        manual=[k for k,v in r.get('channel_provenance',{}).items() if v.get('kind') in ('manual','assumption','external')]
        if manual:text+='Использованы заданные / внешние каналы: '+str(len(manual))+'; происхождение сохранено с моделью.\n'
        self.output.setPlainText(text+'\n'.join(self.snapshot.get('assumptions',[])))
    def save_result(self):
        if not self.result:raise ValueError('Сначала выполните локальный расчёт.')
        if self.context!=(self.owner.current,self.owner.model_id()):raise ValueError('Исследование изменилось.')
        key=self.saved_id or uid('kinetics');self.saved_id=key;self.owner.study['kinetic_models'][key]={'model':self.context[1],'parameters':{k:copy.deepcopy(v) for k,v in self.snapshot.items() if k!='study'},'result':copy.deepcopy(self.result),'compatibility_signature':self.signature,'binding_key':self.owner.study.get('binding',{}).get('key')};self.owner.changed.emit();self.message.setText('Кинетическая модель сохранена в проекте.')
    def model_channels(self):
        if not self.owner.study:return
        context=self.context;dialog=QDialog(self);dialog.setWindowTitle('Явное замыкание кинетической модели');dialog.resize(800,650);layout=QVBoxLayout(dialog);scroll=QScrollArea();scroll.setWidgetResizable(True);host=QWidget();column=QVBoxLayout(host);scroll.setWidget(host);layout.addWidget(scroll);options={}
        for key,state in self.owner.study['states'].items():
            if state['model']!=self.owner.model_id() or state['label']=='S0':continue
            column.addWidget(QLabel(self.owner.state_label(key)))
            for process in required_processes(state):
                box=QCheckBox(PROCESSES[process]);box.setChecked(process in self.expected.get(key,required_processes(state)));column.addWidget(box);options[key,process]=box
        column.addWidget(QLabel('Обоснование исключённых процессов'));reason=QLineEdit(self.closure_reason);column.addWidget(reason);message=QLabel();column.addWidget(message)
        def commit():
            if context!=self.context:message.setText('Исследование изменилось.');return
            if any(not v.isChecked() for v in options.values()) and not reason.text().strip():message.setText('Явное исключение каналов требует физического обоснования / допущения модели.');return
            self.expected={k:[p for (state,p),field in options.items() if state==k and field.isChecked()] for k,p in options};self.closure_reason=reason.text();dialog.accept()
        b=QPushButton('Применить модель каналов');b.clicked.connect(commit);column.addWidget(b);self.dialogs.append(dialog);dialog.show()
    def details(self):
        self.owner.json_window(self.result,'Кинетика / чувствительность')
    def export(self):
        if not self.result:raise ValueError('Нет рассчитанной кинетики.')
        path=QFileDialog.getSaveFileName(self,'Экспорт','kinetics.json','Кинетика JSON (*.json);;Кривые CSV (*.csv)')[0]
        if not path:return
        if Path(path).suffix.lower()=='.csv':np.savetxt(path,np.column_stack([self.result['times_s'],np.array(self.result['populations']),self.result['fluorescence_intensity_s1'],self.result['phosphorescence_intensity_s1']]),delimiter=',',header='time_s,'+','.join(self.result['labels'])+',I_F_s-1,I_P_s-1',comments='')
        else:Path(path).write_text(json.dumps(self.result,ensure_ascii=False,indent=2),encoding='utf8')
    def export_plot(self):
        if not self.result:return
        path=QFileDialog.getSaveFileName(self,'Экспорт графика','kinetics.png','PNG (*.png);;SVG (*.svg)')[0]
        if path:self.figure.savefig(path,dpi=200,bbox_inches='tight')
    def temperature_window(self):
        if not self.snapshot:raise ValueError('Сначала рассчитайте исходную кинетическую модель.')
        window=TemperatureDialog(self,copy.deepcopy(self.snapshot));self.dialogs.append(window);window.show()
    def cancel(self):
        self.timer.stop();self.worker.cancel();self.pending=None
        for d in self.dialogs:
            if hasattr(d,'worker'):d.worker.cancel()
    def idle(self):return self.worker.idle() and all(getattr(d,'idle',lambda:True)() for d in self.dialogs) and all(w.idle() for w in self.plot_windows) and not self.timer.isActive()
    def shutdown(self):
        self.cancel();self.worker.close()
        for d in self.dialogs:getattr(d,'shutdown',d.close)()
        for w in self.plot_windows:w.close()

class TemperatureDialog(QDialog):
    def __init__(self,parent,snapshot):
        super().__init__(parent);self.snapshot=snapshot;self.result=[];self.worker=LatestWorker(self);self.worker.ready.connect(self.ready);self.worker.failed.connect(lambda error:self.message.setText(str(error)));self.setWindowTitle('Температурная серия');self.resize(850,620);root=QVBoxLayout(self);row=QHBoxLayout();row.addWidget(QLabel('T, K'));self.temps=QLineEdit('200 250 298.15 350 400');row.addWidget(self.temps,1);b=QPushButton('Пересчитать');b.clicked.connect(self.run);row.addWidget(b);root.addLayout(row);self.table=ClearableTable();self.model=SnapshotTable(('T, K','Φ F','Φ P','Φ total','Полнота'),parent=self.table);self.table.setModel(self.model);root.addWidget(self.table,1);b=QPushButton('Экспорт / provenance');b.clicked.connect(lambda:parent.owner.json_window(self.result,'Температурная серия'));root.addWidget(b);self.message=QLabel();root.addWidget(self.message)
        self.table.verticalHeader().hide();self.table.horizontalHeader().setStretchLastSection(True);self.message.setWordWrap(True);present(self,(650,360))
    def run(self):
        try:
            temps=[float(v) for v in self.temps.text().split()]
            if not temps or any(not np.isfinite(v) or v<=0 for v in temps):raise ValueError('Температуры >0 K.')
        except ValueError as error:self.message.setText(str(error));return
        s=copy.deepcopy(self.snapshot)
        def work(cancel):return [solve_network(s['study'],s['model'],s['initial'],temperature=t,times=[0,1e-15],terminal_states=s.get('terminal_states',[]),expected=s.get('expected'),cancel=cancel) for t in temps]
        self.worker.submit(work)
    def ready(self,rows):
        self.result=rows;self.model.bind_snapshot(list(range(len(rows))),[(r['temperature_k'],*(list(r['plqy'].values()) if r['plqy'] else ['—']*3),'✓' if r['complete'] else 'нет совместимых k(T) / сеть неполна') for r in rows]);self.message.clear()
    def idle(self):return self.worker.idle()
    def shutdown(self):self.worker.close();self.close()
    def closeEvent(self,event):self.worker.cancel();super().closeEvent(event)
