"""Three explicit exciton operations around one persistent scientific preview."""
import json
from pathlib import Path
from .auxiliary_dialog import present
from PySide6.QtCore import Qt,QItemSelectionModel
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QDialog,QAbstractItemView,QHeaderView,QStackedWidget
from matplotlib.figure import Figure
from .plots import ScientificCanvas
from .workers import LatestWorker
from .atom_table import ClearableTable
from .table import SnapshotTable
from .mobility_studio import Studio,card,side,source_widget,command,label
from .mobility_forms import MolecularStates

class MiniSpectrumFigure(Figure):
    def tight_layout(self,*args,**kwargs):
        # Fixed margins for the permanent 260px miniature; numerical artists
        # are still produced by the original spectrum handler.
        self.subplots_adjust(left=.20,right=.78,bottom=.25,top=.90)

def site_key(site):return (site.get('instance'),tuple(site.get('shift',[])),site.get('species'))
def edge_key(edge):return (edge['i'],edge['j'],tuple(edge.get('shift',[])))

class ExcitonStudio(Studio):
    def __init__(self,p):
        super().__init__(p,'exciton');self.layer='J';self.selected_site_key=None;self.selected_edge_key=None;self._rendering=False;self._have_result_scene=False;self._plots={};self._plot_context='spectrum';self._source_context=None;self._source_hash=None;self._input_stamp=None;self.result_reader=LatestWorker(p);self.result_reader.ready.connect(self.result_validated);self.result_reader.failed.connect(lambda e:p.status.set(str(e)));self.geometry_reader=LatestWorker(p);self.geometry_reader.ready.connect(self.geometry_ready);self.geometry_reader.failed.connect(lambda e:p.status.set(str(e)));self.shell();self.preview=p.preview
        self.top.addWidget(label('CIF','mobilityCaption'));self.top.addWidget(source_widget(p.source_choice,220));self.top.addWidget(command('Независимые молекулы…',self.states));self.top.addWidget(command('Переходные заряды…',p.import_transition));self.top.addStretch();self.result_box(178)
        left,col=side(251,'Расчёты');self.left=left;self.row.addWidget(left);self.stage_buttons={};self.stage_notes={}
        for i,(stage,title) in enumerate([('states','Состояния ORCA'),('spectrum','Агрегат и спектр'),('transport','Диффузия KMC')],1):
            box,c=card('');head=QHBoxLayout();step=label(str(i),'mobilityStep');step.setFixedSize(22,22);step.setAlignment(Qt.AlignmentFlag.AlignCenter);head.addWidget(step);head.addWidget(label(title,'mobilityStageTitle'),1);led=QLabel('●');led.setObjectName('mobilityStageLed');head.addWidget(led);c.addLayout(head);self.stage_leds=getattr(self,'stage_leds',{});self.stage_leds[stage]=led;note=QLabel();note.setWordWrap(True);c.addWidget(note);line=QHBoxLayout();b=command('Рассчитать',lambda st=stage:self.calculate(st),'i-play',True);line.addWidget(b,1);gear=command('',lambda st=stage:self.parameters(st),'i-gear');gear.setFixedWidth(34);line.addWidget(gear);c.addLayout(line);col.addWidget(box);self.stage_buttons[stage]=b;self.stage_notes[stage]=note
        col.addWidget(command('Локальные состояния',lambda:self.details('states')));self.state=QLabel();self.state.setWordWrap(True);col.addWidget(self.state);col.addStretch();center=QWidget();cc=QVBoxLayout(center);cc.setContentsMargins(0,0,0,0);cc.setSpacing(0);bar=QWidget();bar.setObjectName('mobilityLayers');bar.setFixedHeight(41);tools=QHBoxLayout(bar);tools.setContentsMargins(10,6,10,6);tools.setSpacing(6);tools.addWidget(QLabel('3D'));self.layer_buttons={}
        for key,text in [('J','Связи J'),('weights','Веса |C|²'),('axes','Оси D'),('trajectory','Траектория')]:
            b=command(text,lambda k=key:self.choose_layer(k));b.setCheckable(True);b.setFixedHeight(27);tools.addWidget(b);self.layer_buttons[key]=b
        tools.addStretch();cc.addWidget(bar);cc.addWidget(p.preview);self.row.addWidget(center,1);right,body=side(309,'Результаты');self.right=right;self.row.addWidget(right);body.setSpacing(7);body.setContentsMargins(10,8,10,8)
        box,c=card('ВЫБРАННЫЙ САЙТ');self.site_choice=QComboBox();self.site_choice.setFixedHeight(28);self.site_choice.activated.connect(self.select_site);c.addWidget(self.site_choice);self.root_label=QLabel('—');self.root_label.setWordWrap(True);c.addWidget(self.root_label);body.addWidget(box)
        box,c=card('ВЗАИМОДЕЙСТВИЯ J');self.edge_table=ClearableTable();self.edge_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.edge_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.edge_table.setFixedHeight(92);self.edge_table.verticalHeader().hide();self.edges_model=SnapshotTable(('Сайты','J, meV','R, Å'),self.edge_table);self.edge_table.setModel(self.edges_model);self.edge_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch);self.edge_table.selectionModel().selectionChanged.connect(self.edge_selected);c.addWidget(self.edge_table);body.addWidget(box)
        box,c=card('');spectral_head=QHBoxLayout();spectral_head.addWidget(label('ПОГЛОЩЕНИЕ','mobilityCaption'),1);self.unit=self.simple(p.values['spectral_unit'],['eV','cm-1','nm'],on_edit=self.show_spectrum);self.unit.setFixedSize(59,26);spectral_head.addWidget(self.unit);c.addLayout(spectral_head);self.absorption=QStackedWidget();self.absorption.setFixedHeight(130);self.absence=label('Спектр не рассчитан','mobilityEmpty');self.absence.setAlignment(Qt.AlignmentFlag.AlignCenter);self.absorption.addWidget(self.absence);c.addWidget(self.absorption);collective_row=QHBoxLayout();collective_row.addWidget(QLabel('Коллективное состояние'),1);self.collective=QComboBox();self.collective.setFixedSize(78,29);self.collective.activated.connect(p.show_collective);collective_row.addWidget(self.collective);c.addLayout(collective_row);body.addWidget(box)
        box,c=card('ДИФФУЗИЯ');line=QHBoxLayout();self.diffusion=label('—','mobilityMetric');self.pr=label('—','mobilityMetric');
        for value,title in [(self.diffusion,'D₁, см²/с'),(self.pr,'PR')]:
            metric=QWidget();metric.setObjectName('mobilityMetricBox');mc=QVBoxLayout(metric);mc.setContentsMargins(9,7,9,7);mc.setSpacing(3);mc.addWidget(value);mc.addWidget(QLabel(title));line.addWidget(metric,1)
        c.addLayout(line);c.addWidget(command('Полные результаты / MSD',self.details));body.addWidget(box);body.addStretch()
        self.full=QDialog(p);self.full.setWindowTitle('Экситоны · полные результаты');self.full.resize(1050,680);fc=QVBoxLayout(self.full);self.detail_choice=QComboBox()
        for text,key in [('Взаимодействия J','pairs'),('Локальные состояния ORCA','states'),('Коллективные состояния','collective'),('Скорости и MSD','rates')]:self.detail_choice.addItem(text,key)
        self.detail_choice.activated.connect(lambda i:self.details(self.detail_choice.itemData(i)));fc.addWidget(self.detail_choice);p.build_details(self.full,fc);self.msd=QWidget();QVBoxLayout(self.msd);self.msd.setMinimumHeight(180);fc.addWidget(self.msd);self.msd.hide();exports=QHBoxLayout();exports.addWidget(command('Экспорт данных',p.export_data));exports.addWidget(command('График PNG/SVG',p.export_plot));exports.addWidget(command('Обновить скорости локально',lambda:self.calculate('rates')));exports.addStretch();fc.addLayout(exports)
        present(self.full,(890,530))
        p.preview.on_pick=self.atom_pick
        p.preview.view.sceneClicked.connect(self.scene_clicked)
        for v in p.values.values():
            v.changed.connect(self.changed)
        self.refresh()

    def before_inspect(self):
        p=self.p
        file=Path(p.cif.get())
        stat=file.stat() if file.is_file() else None
        stamp=(str(file),stat.st_size,stat.st_mtime_ns) if stat else None
        if self._input_stamp is not None and stamp!=self._input_stamp:
            self.stop_animation()
            p.summary=p.folder=None
            p._states=p._spectrum=p._transport=None
            p.type_states={}
            p.selected_roots={}
            p.site_shifts={}
            p.transition_data={}
            p.preview.clear()
            p.table.clear()
            self.cleared()
        self._input_stamp=stamp

    def document(self):
        return {'layer':self.layer,'site_key':self.selected_site_key,
                'edge_key':self.selected_edge_key,'collective_state':self.p.selected_state}

    def apply_document(self,ui):
        self.layer=ui.get('layer','J')
        self.selected_site_key=self.unpack_key(ui.get('site_key'))
        self.selected_edge_key=self.unpack_key(ui.get('edge_key'))
        self.p.selected_state=max(0,int(ui.get('collective_state',0)))
        self.changed()

    def load_result(self,folder):
        folder=Path(folder);context=(self.p.app.store.identity,self.p.cif.get(),str(folder))
        def read(cancel):
            from fglab_core.geometry_memory import require_memory
            file=folder/'summary.json';require_memory(file.stat().st_size*4,'Чтение экситонного результата');data=json.loads(file.read_text(encoding='utf8'))
            if data.get('format')!='FGLab-exciton':raise ValueError('Выбран результат другого режима.')
            if not isinstance(data.get('settings'),dict):raise ValueError('В результате отсутствуют параметры расчёта.')
            return context,data
        self.result_reader.submit(read);return True
    def result_validated(self,packet):
        context,data=packet;p=self.p
        if context[:2]!=(p.app.store.identity,p.cif.get()):return
        self.stop_animation();p._states=p._spectrum=p._transport=None;self.absorption.setCurrentIndex(0)
        p.load_validated(context[2],data)
    @staticmethod
    def unpack_key(value):
        if not value:return None
        return tuple(tuple(x) if isinstance(x,list) else x for x in value)
    def ensure_geometry(self):
        p=self.p;file=Path(p.cif.get())
        if not file.is_file():return
        context=(p.app.store.identity,str(file),file.stat().st_mtime_ns)
        if context==self._source_context:return
        self._source_context=context
        def read(cancel):
            from fglab_core.crystal import read_crystal
            from fglab_core.exciton_result_layers import digest
            return context,read_crystal(file),digest(file).hex()
        self.geometry_reader.submit(read)
    def geometry_ready(self,packet):
        context,crystal,digest=packet;p=self.p
        if context!=self._source_context or context[:2]!=(p.app.store.identity,p.cif.get()):return
        if self._source_hash is not None and digest!=self._source_hash:self.selected_site_key=self.selected_edge_key=None;p.preview.fit_view()
        p.crystal=crystal;self._source_hash=digest;stat=Path(p.cif.get()).stat();self._input_stamp=(p.cif.get(),stat.st_size,stat.st_mtime_ns)
        import gemmi
        for i,sp in enumerate(crystal.species):p.type_states.setdefault(str(i),{'charge':0,'multiplicity':2 if sum(gemmi.Element(e).atomic_number for e in sp.elements)%2 else 1})
        p.source_choice.refresh();self.apply_selection();self.changed()
    def plot(self):
        key=self._plot_context
        if key not in self._plots:
            fig=(MiniSpectrumFigure if key=='spectrum' else Figure)(figsize=(3,2));canvas=ScientificCanvas(fig,self.p)
            if key=='spectrum':self.absorption.addWidget(canvas)
            else:self.msd.layout().addWidget(canvas)
            canvas.mpl_connect('button_press_event',self.p.plot_pick if key=='spectrum' else lambda e:None);self._plots[key]=(fig,canvas)
        self.p.figure,self.p.plot_canvas=self._plots[key];self.p.figure.clear();return self.p.figure.add_subplot(111)
    def show_spectrum(self):
        self._plot_context='spectrum';self.p.draw_spectrum();self.absorption.setCurrentIndex(1 if self.p._spectrum is not None else 0)
        if self.p._spectrum is not None:
            for ax in self.p.figure.axes:ax.tick_params(labelsize=6);ax.xaxis.label.set_size(7);ax.yaxis.label.set_size(7)
            axes=self.p.figure.axes;axes[0].set_ylabel('f / '+self.p.values['spectral_unit'].get()+' / мол.');axes[0].legend(fontsize=5.5,loc='upper right',frameon=False,handlelength=1.2)
            if len(axes)>1:axes[1].set_ylabel('Stick f / мол.')
            self.p.figure.tight_layout(pad=.6)
        self.changed()
    def show_transport(self):self._plot_context='transport';self.p.draw_transport();self.changed()
    def sites(self):return (self.p.summary or {}).get('periodic_sites' if self.layer in ('axes','trajectory') else 'sites',[])
    def render_all(self):
        p=self.p
        if self._rendering or not p.summary:return
        self.ensure_geometry();self._rendering=True;camera=p.preview.view_state() if self._have_result_scene else None
        try:
            self.stop_animation();self.p.show_model()
            if p._spectrum is not None:self.show_spectrum()
            if p._transport is not None:self.show_transport()
            self.draw_layer(camera)
            if not self._have_result_scene:
                p.preview.fit_view()
                from PySide6.QtCore import QTimer
                saved=p.preview.camera.snapshot()
                def fit_after_layout():
                    if p.preview.isVisible() and p.preview.camera.snapshot()==saved:p.preview.fit_view()
                QTimer.singleShot(0,p.preview,fit_after_layout)
            self._have_result_scene=True;self.refresh()
        finally:self._rendering=False
    def layer_ready(self,key):
        p=self.p
        if key=='J':return bool((p.summary or {}).get('sites'))
        if key=='weights':return p._spectrum is not None
        if key=='trajectory':return p._transport is not None and 'trajectory_0' in p._transport
        return p._transport is not None
    def stop_animation(self):
        if self.p._animation is not None:self.p.scheduler.cancel(self.p._animation);self.p._animation=None
    def choose_layer(self,key):
        if not self.layer_ready(key):return
        camera=self.preview.view_state();self.stop_animation();self.layer=key;self.draw_layer(camera);self.refresh();self.p.app.autosave_project()
    def draw_layer(self,camera=None):
        p=self.p
        if not p.summary:return
        if not self.layer_ready(self.layer):self.layer='J'
        if self.layer=='weights':p.draw_collective(p.selected_state)
        elif self.layer=='axes':p.show_diffusion_axes()
        elif self.layer=='trajectory':p.animate()
        else:p.show_model(update_details=False)
        if camera:p.preview.restore_view(camera)
        self.apply_selection()
    def show_collective(self,index):
        if self.p._spectrum is None:return
        camera=self.preview.view_state();self.stop_animation();self.layer='weights'
        self.p.draw_collective(index)
        if camera:self.preview.restore_view(camera)
        self.apply_selection();self.refresh();self.p.app.autosave_project()
    @property
    def selected_site(self):return next((i for i,s in enumerate(self.sites()) if site_key(s)==self.selected_site_key),None)
    def select_site(self,index):
        sites=self.sites();self.selected_site_key=site_key(sites[index]) if index is not None and 0<=index<len(sites) else None;self.selected_edge_key=None;self._sync=True;self.edge_table.clearSelection();self._sync=False;self.apply_selection();self.refresh();self.p.app.autosave_project()
    def apply_selection(self):
        groups=self.preview.groups;i=self.selected_site;selected=groups.get(f'Молекула {i+1}',[]) if i is not None else []
        if self.selected_edge_key is not None and self.layer=='J':
            e=next((e for e in (self.p.summary or {}).get('pairs',[]) if edge_key(e)==self.selected_edge_key),None)
            if e is not None:selected=list(groups.get(f"Молекула {e['i']+1}",[]))+list(groups.get(f"Молекула {e['j']+1}",[]))
        self.preview.set_selection(selected)
    def atom_pick(self,index):
        for key,indices in self.preview.groups.items():
            if index in indices:
                site=int(key.rsplit(' ',1)[1])-1;self.select_site(None if site==self.selected_site else site);break
    def scene_clicked(self,point):
        if self.preview.atom_at(*point) is None:self.select_site(None)
    def edge_selected(self,*a):
        if self._sync:return
        rows=self.edge_table.selectionModel().selectedRows();pairs=(self.p.summary or {}).get('pairs',[]);i=rows[0].row() if rows else -1;self.selected_edge_key=edge_key(pairs[i]) if 0<=i<len(pairs) else None;self.selected_site_key=None
        if self.selected_edge_key is not None:camera=self.preview.view_state();self.stop_animation();self.layer='J';self.draw_layer(camera)
        self.apply_selection();self.refresh()
    def states(self):
        if self.p.crystal is None:
            if self.p.cif.get():self.p.inspect()
            return
        return self.dialog('molecular_states',lambda:MolecularStates(self))
    def calculate(self,stage='spectrum'):
        if self.p.app.busy:return False
        self.p.values['mode'].set('Транспорт' if stage=='transport' else 'Модель');return bool(self.p.start(stage))
    def settings_changed(self,stage=None):
        self.p.values['mode'].set('Транспорт' if stage=='transport' else 'Модель')
        from fglab_core.client_routes import schedule_exciton
        schedule_exciton(self.p);self.changed()
    def details(self,kind=None):
        kind=kind or self.detail_choice.currentData();camera=self.preview.view_state()
        if kind=='states':self.p.show_states()
        elif kind=='collective':self.show_spectrum()
        elif kind=='rates':self.show_transport()
        else:self.p.show_model()
        self.msd.setVisible(kind=='rates' and self.p._transport is not None);self.draw_layer(camera);self.detail_choice.setCurrentIndex(self.detail_choice.findData(kind));self.full.show();self.full.raise_()
    def cleared(self):
        self.stop_animation();self._have_result_scene=False;self.selected_site_key=self.selected_edge_key=None;self.layer='J';self._source_context=self._source_hash=self._input_stamp=None;self.result_reader.cancel();self.geometry_reader.cancel();self.absorption.setCurrentIndex(0)
        for fig,canvas in self._plots.values():fig.clear();canvas.draw_idle()
        self.refresh()
    def refresh(self):
        if not hasattr(self,'stage_buttons'):return
        p=self.p;s=p.summary or {};valid=bool(p.cif.get() and Path(p.cif.get()).is_file());states=bool(p.folder and (p.folder/'states.json').is_file());self.stage_buttons['states'].setEnabled(valid and not p.app.busy)
        for key in ('spectrum','transport'):self.stage_buttons[key].setEnabled(valid and states and not p.app.busy)
        self.stage_notes['states'].setText(f"{p.values['tda'].get()} · {p.values['nroots'].get()} корней · {p.values['functional'].get()}");self.stage_notes['spectrum'].setText(f"J: {p.values['coupling'].get()} · R ≤ {p.values['neighbor_radius_a'].get()} Å");self.stage_notes['transport'].setText(f"{p.values['rate_model'].get()} · {p.values['temperature_k'].get()} K · {p.values['trajectories'].get()} траекторий")
        for key,led in self.stage_leds.items():led.setStyleSheet('color:'+('#6cc5a4' if (bool(p._states) if key=='states' else p._spectrum is not None if key=='spectrum' else p._transport is not None) else '#c0787d'))
        changed=False
        if p.summary:
            try:
                current=p.settings();saved=p.summary.get('settings',{});changed=any(current.get(k)!=saved.get(k) for k in current if k not in ('mode','spectral_unit') and k in saved)
            except (ValueError,TypeError):changed=True
        self.state.setText('Параметры изменены · результат не обновлён' if changed else '');
        if s.get('transport',{}).get('negative_eigenvalue_warning'):self.state.setText('KMC: недостаточная статистика для тензора D')
        self.state.setVisible(bool(self.state.text()))
        for key,b in self.layer_buttons.items():b.setEnabled(self.layer_ready(key));b.setChecked(key==self.layer)
        self._sync=True
        try:
            pairs=s.get('pairs',[]);keys=[edge_key(e) for e in pairs];rows=[(f"{e['i']+1}–{e['j']+1}",f"{1000*e['coupling_ev']:+.4f}",f"{e['distance_a']:.3f}") for e in pairs];self.edges_model.bind_snapshot(keys,rows);self.edge_table.clearSelection()
            if self.selected_edge_key in keys:self.edge_table.selectionModel().select(self.edges_model.index(keys.index(self.selected_edge_key),0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
            sites=self.sites();stamp=tuple(site_key(site) for site in sites)
            if stamp!=getattr(self,'_site_stamp',None):
                self._site_stamp=stamp;self.site_choice.clear()
                for i,site in enumerate(sites):self.site_choice.addItem(f"Сайт {i+1} · тип {site['species']+1}",i)
            selected=self.selected_site;self.site_choice.setCurrentIndex(selected if selected is not None else -1);self.root_label.setText('Корень ORCA: '+str(sites[selected].get('root','—')) if selected is not None else '—');n=len(p._spectrum['energies_ev']) if p._spectrum is not None else 0
            if self.collective.count()!=n:self.collective.clear();[self.collective.addItem(str(i+1),i) for i in range(n)]
            self.collective.setEnabled(n>0);self.collective.setCurrentIndex(min(p.selected_state,n-1) if n else -1);self.pr.setText(f"{p._spectrum['participation_ratio'][min(p.selected_state,n-1)]:.3f}" if n else '—');principal=s.get('transport',{}).get('principal_cm2_s');self.diffusion.setText(f'{principal[0]:.4g}' if principal else '—');self.result_catalog()
        finally:self._sync=False
    def show_view(self,key):
        if key=='transport' and self.layer_ready('axes'):self.choose_layer('axes')
        else:self.refresh()
    def suspend(self):super().suspend();self.full.hide();self.stop_animation()
