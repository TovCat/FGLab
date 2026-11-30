from .geometry_imports import command_row
"""Project-bound Qt photophysics. Original model, layout and server planner."""
import copy,json
from pathlib import Path
from PySide6.QtCore import Qt,QTimer,Signal,QRectF
from PySide6.QtGui import QPainter,QImage
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QSplitter, QPushButton, QScrollArea, QTextBrowser, QCheckBox, QStackedWidget, QTabWidget, QFileDialog, QDialog, QAbstractItemView, QMenu, QHeaderView
from fglab_qt.message_boxes import MessageBox as QMessageBox
from .workers import LatestWorker
from .server_jobs import ServerJobs
from .photo_diagram import PhotoDiagram
from .photo_annotations import entity_caption
from .table import SnapshotTable
from .atom_table import ClearableTable
from .wizard_forms import variables
from .icons import icon
from . import photo_data
from fglab_core.molecule_settings import MoleculeSettings
from fglab_core.photophysics_model import PROCESSES,merge,check,level
from fglab_core.photophysics_operations import OPERATIONS,availability

class PhotophysicsWorkspace(QWidget):
    changed=Signal()
    framePrepared=Signal()
    entity_caption=entity_caption
    def __init__(self,parent=None,preferences=None):
        super().__init__(parent);self.preferences=dict(preferences or {});self.store=None;self.project_document=lambda:{}
        self.studies={};self.current=None;self.selected=None;self.jobs={};self.revision=0;self.view_revision=0;self.result_revision='';self.render_backend='qpainter';self.source_id='';self.variant_id='';self.view='diagram'
        self._sync=False;self._seen={};self._catalog_token=None;self._binding=None;self.dialogs=[];self._submit_dialog=None
        self.settings=MoleculeSettings().to_dict();self.settings.update(calculation='photophysics',functional='PBE0',basis='def2-SVP',singlets=5,triplets=5,tda=False,td_nto=True,td_cpcmeq=True,esd_method='AH',esd_doht=False,esd_temp_k=298.15,esd_usej=True,esd_samefreq=False)
        self.controls={'unit':'eV','filter':'Все','singlets':True,'triplets':True};v=variables(self.controls);self.unit=v['unit'];self.transition_filter=v['filter'];self.show_singlets=v['singlets'];self.show_triplets=v['triplets']
        self.catalog_worker=LatestWorker(self);self.binding_worker=LatestWorker(self);self.reader=LatestWorker(self)
        self.catalog_worker.ready.connect(self.catalog_ready);self.binding_worker.ready.connect(self.context_ready);self.reader.ready.connect(self.checkpoints_ready)
        for worker in self.workers:worker.failed.connect(self.failure)
        self.server=ServerJobs(self);self.server.submitted.connect(self.submitted);self.server.similar.connect(self.duplicate);self.server.failed.connect(self.submit_failed);self.server.finished.connect(lambda job:self.refresh_catalog())
        from .photo_ui import build
        build(self,PhotoDiagram)
        from fglab_core.gui_themes import palette
        self.set_theme(palette(self.preferences));self.refresh()
        self.poll_timer=QTimer(self);self.poll_timer.setInterval(1500);self.poll_timer.timeout.connect(self.poll);self.poll_timer.start()
    @property
    def workers(self):return (self.catalog_worker,self.binding_worker,self.reader)
    @property
    def study(self):return self.studies.get(self.current)
    def model_id(self):return self.study.get('active_model') if self.study else None
    def set_theme(self,p):
        from .photo_ui import theme
        theme(self,p)
    def eventFilter(self,widget,event):
        from PySide6.QtCore import QEvent
        if widget is getattr(self,'work',None) and event.type()==QEvent.Type.Resize:
            self.rail.animation.stop();self.rail.setGeometry(1,1,224 if self.rail.opened else 62,max(1,self.work.height()-2));self.rail.widget().resize(224,max(522,self.work.height()-2))
        return super().eventFilter(widget,event)
    def choose_model(self,index):
        if self._sync or not self.study:return
        key=self.model_choice.itemData(index)
        if key not in self.study['models'] or key==self.model_id():return
        self.study['active_model']=key;self.settings.update(self.study['models'][key]['settings']);self.selected=None;self.revision+=1;self.refresh();self.changed.emit()
    def refresh_model_choice(self):
        rows=(self.study or {}).get('models',{});current=self.model_id();self.model_choice.blockSignals(True);self.model_choice.clear()
        for key,row in rows.items():
            st=row['settings'];identity=row.get('identity',{});method=identity.get('method',st['functional']);basis='(задано методом)' if identity.get('composite') else identity.get('basis',st['basis']);self.model_choice.addItem(f"{method} / {basis} · q{st.get('charge','?')} · 2S+1={st.get('multiplicity','?')}",key)
        self.model_choice.setCurrentIndex(self.model_choice.findData(current));self.model_choice.setEnabled(bool(rows));self.model_choice.blockSignals(False)
    def set_control(self,key,value):self.controls[key]=value;self.diagram.redraw();self.changed.emit()
    def prepare(self):
        if self.store and self._catalog_token is None:
            if not (getattr(self,'startup_owner',None) and self.startup_owner.defer_startup_data('photophysics.resume',lambda:self.restore_runtime(restore_only=True))):
                self.refresh_catalog()
        if self.view=='diagram':self.stage.allocate_diagram();self.diagram.redraw()
        else:self.stage.deck.layout().activate()
    def focus_view(self):
        if self.view=='diagram':self.diagram.setFocus()
        else:self.stage.dock_buttons[self.view].setFocus()
    def refresh_catalog(self, *, restore_only=False):
        if self.store is None:return
        store=self.store;self.catalog_worker.submit(lambda cancel:(store.identity,photo_data.catalog(store,cancel),restore_only))
    def catalog_ready(self,packet):
        identity,rows,*flags=packet
        restore_only=bool(flags and flags[0])
        if self.store.identity!=identity:return
        old=self.source.currentData();old_variants={self.derived.itemData(i)['id'] for i in range(self.derived.count())}
        token=[(r['id'],r['index'],r['sha256']) for r in rows]
        self._sync=True;self.source.clear()
        for row in rows:self.source.addItem(row['caption'],row)
        binding=self.study.get('binding',{}) if self.study else {};preferred=(binding.get('geometry_id'),binding.get('molecule_index',0))
        index=next((i for i,r in enumerate(rows) if (r['id'],r['index'])==(old['id'],old['index']) if old),-1) if old else -1
        if index<0:index=next((i for i,r in enumerate(rows) if (r['id'],r['index'])==preferred),-1 if restore_only else 0)
        imported=getattr(self,'_imported_source_path',None)
        if imported:index=next((i for i,row in enumerate(rows) if str(row.get('path'))==imported),index);self._imported_source_path=None
        self.source.setCurrentIndex(index);self._sync=False;self._catalog_token=token
        if 0<=index<len(rows):
            row=rows[index];same=bool(old and self.study and (old['id'],old['index'],old['sha256'])==(row['id'],row['index'],row['sha256']))
            if same:
                store=self.store;source_id=self.source_id;current=self.variant_id
                self.binding_worker.submit(lambda cancel:('variants',store.identity,source_id,row,photo_data.variants(store,row)[0],current,old_variants,True))
            else:self.source_changed(index,old_variants)
        elif not restore_only:self.current=None;self.selected=None;self.refresh()
    def source_changed(self,index,old_variants=None):
        if command_row(self.source,index):return
        if self._sync or index<0:return
        row=self.source.itemData(index);self.source_id=row['id']+':'+str(row['index']);self.selected=None
        store=self.store;current=self.variant_id;self._binding=None;source_id=self.source_id
        self.current=None;self.selected=None;self.preview.hide();self.refresh()
        def read(cancel):
            variants,_=photo_data.variants(store,row);return ('variants',store.identity,source_id,row,variants,current,old_variants)
        self.binding_worker.submit(read)
    def bind_context(self,*args):
        if self._sync or self.derived.currentIndex()<0:return
        row=self.source.currentData();variant=self.derived.currentData();store=self.store;studies=copy.deepcopy(self.studies);settings=copy.deepcopy(self.settings)
        key=(store.identity,row['id'],row['index'],variant['id']);self._binding=key;self.variant_id=variant['id']
        self.current=None;self.selected=None;self.preview.hide();self.refresh()
        self.binding_worker.submit(lambda cancel:('context',key,*photo_data.context(store,row,variant,studies,settings,cancel)))
    def context_ready(self,packet):
        if packet[0]=='variants':
            _,identity,source_id,row,variants,current,previous,*keep=packet
            if self.store.identity!=identity or self.source_id!=source_id:return
            if keep and keep[0] and previous=={r['id'] for r in variants} and self.study:return
            self._sync=True;self.derived.clear()
            for variant in variants:self.derived.addItem(variant['label'],variant)
            added=[r['id'] for r in variants if r['id']!='input' and (previous is None or r['id'] not in previous)]
            restored=getattr(self,'_restoring_variant',None);target=restored if restored and any(r['id']==restored for r in variants) else added[-1] if added else current if any(r['id']==current for r in variants) else variants[-1]['id'];self._restoring_variant=None
            self.derived.setCurrentIndex(next(i for i,r in enumerate(variants) if r['id']==target));self._sync=False;self.bind_context();return
        _,key,study,errors=packet
        if key!=self._binding:return
        existing=self.studies.get(study['id']);value=merge(existing,study) if existing else study;value['active_model']=study['active_model'];value['binding']=study['binding'];value.setdefault('auto_project_imports',{}).update(study.get('auto_project_imports',{}));self.studies[study['id']]=value;self.current=study['id'];self.selected=None
        self.settings.update(study['models'][study['active_model']]['settings']);self.revision+=1;self.refresh();self.changed.emit()
        if errors:self.status.setText('Импорт свойств: '+errors[0])
    def select_entity(self,kind,key):
        self.selected=(kind,key) if kind else None
        if not self.selected or kind=='transition':self.preview.hide()
        self.refresh();self.sync_dock_selection(focus=True)
    def update_diagram_scrollbars(self):
        policy=Qt.ScrollBarPolicy.ScrollBarAsNeeded if self.diagram.zoom>1 or self.diagram.scene_size[0]>self.diagram.viewport().width()+2 else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        self.diagram.setHorizontalScrollBarPolicy(policy);self.diagram.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded if self.diagram.zoom>1 else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    def refresh(self):
        if self.selected:
            kind,key=self.selected
            if key not in (self.study or {}).get({'state':'states','geometry':'geometries','transition':'transitions','crossing':'crossings'}[kind],{}):self.selected=None
        selected_state=self.selected[1] if self.selected and self.selected[0]=='state' else None
        for kind,b in self.operation_buttons.items():
            ok,reason=availability(self.study,self.model_id(),selected_state,kind)
            b.setEnabled(ok);b.setToolTip(reason or OPERATIONS[kind][1])
        self.export_button.setEnabled(bool(self.study));self.preview_button.setEnabled(bool(self.selected and self.selected[0]!='transition'))
        self.import_button.setEnabled(bool(self.study));self.compare_button.setEnabled(bool(self.study))
        self.refresh_model_choice();self.update_inspector()
        self.preview_button.setText('Скрыть геометрию' if self.preview.isVisible() else 'Показать геометрию')
        self.preview_button.setVisible(bool(self.selected and self.selected[0]!='transition'))
        for kind,b in self.context_buttons.items():b.setVisible(bool(selected_state and availability(self.study,self.model_id(),selected_state,kind)[0]))
        self.detail_button.setVisible(bool(self.selected and self.selected[0]=='state'));self.channel_button.setVisible(bool(self.selected and self.selected[0]=='transition'))
        if self.view=='diagram':self.diagram.redraw()
        from fglab_core.photophysics_model import signature
        stamp=(self.current,self.model_id(),signature(self.study) if self.study else None)
        if stamp!=getattr(self,'_auxiliary_stamp',None):
            self._auxiliary_stamp=stamp;self.refresh_tables();self.kinetics.refresh();self.spectra.refresh()
    def inspect_selected(self):
        if self.selected and self.selected[0]!='transition':self.show_geometry()
    def toggle_geometry(self):
        if self.preview.isVisible():self.preview.hide();self.refresh()
        else:self.show_geometry()
    def show_geometry(self):
        if not self.study or not self.selected:return
        kind,key=self.selected
        gid=self.study['states'][key]['active_geometry'] if kind=='state' else self.study['crossings'][key]['geometry'] if kind=='crossing' else key
        if kind=='transition':return
        from geometry_editor.model import Molecule
        g=self.study['geometries'][gid];m=Molecule()
        for element,xyz in zip(g['elements'],g['xyz_a']):m.add_atom(element,xyz)
        m.perceive_connectivity();self.preview.show();self.preview.bind(m,True);self.refresh()
    def context_menu(self,entity,position):
        kind,key=entity;menu=QMenu(self);menu.addAction('Свойства / 3D',self.inspect_selected)
        if kind=='state':
            for op,(_,title) in OPERATIONS.items():
                if op in ('vertical','gs_opt'):continue
                ok,why=availability(self.study,self.model_id(),key,op);action=menu.addAction(title+(' · '+why if not ok else ''),lambda checked=False,k=op:self.launch_operation(k,key));action.setEnabled(ok)
            menu.addSeparator();menu.addAction('Подробно / root mapping',lambda:self.state_window(key))
        elif kind=='transition':menu.addAction('Канал / происхождение',lambda:self.channel_dialog(key))
        self._context_menu=menu;menu.popup(position)
    def state_label(self,key):return self.study['states'][key]['label']+' · '+key[-6:]
    def import_results(self):
        if not self.study:return
        from .photo_tools import ImportDialog
        window=ImportDialog(self);self.dialogs.append(window);window.show()
    def compare_states(self):
        if not self.study:return
        from .photo_compare import CompareDialog
        window=CompareDialog(self);self.dialogs.append(window);window.show()
    def state_window(self,key):
        from .photo_tools import StateDialog
        old=next((d for d in self.dialogs if isinstance(d,StateDialog) and d.study_id==self.current and d.key==key and d.isVisible()),None)
        if old:old.raise_();return old
        window=StateDialog(self,key);self.dialogs.append(window);window.show();return window
    def channel_dialog(self,key=None):
        from .photo_tools import ChannelDialog
        try:window=ChannelDialog(self,key)
        except ValueError as error:self.failure(error);return
        self.dialogs.append(window);window.show();return window
    def json_window(self,data,title):
        from .photo_tools import PhotoToolDialog
        window=PhotoToolDialog(self,title,(850,620));text=QTextBrowser();text.setPlainText(json.dumps(data,ensure_ascii=False,indent=2));window.root.addWidget(text);self.dialogs.append(window);window.show();return window
    def geometry_window(self,gid):
        from .photo_tools import GeometryDialog
        window=GeometryDialog(self,gid);self.dialogs.append(window);window.show();return window
    def launch_operation(self,kind,state_id=None,action=None):
        state_id=state_id or (self.selected[1] if self.selected and self.selected[0]=='state' else None)
        ok,why=availability(self.study,self.model_id(),state_id,kind)
        if not ok:self.failure(ValueError(why));return
        from .photo_launch import PhotoOperationDialog
        window=PhotoOperationDialog(self,kind,state_id,action);self.dialogs.append(window);window.show()
    def submit_operation(self,data,dialog):
        self._submit_dialog=dialog;self._submitted_data=copy.deepcopy(data)
        self.server.submit_data('photophysics',data,self.store,self.project_document(),'Фотофизика · '+OPERATIONS.get(dialog.kind,('','Возобновить расчёт'))[1])
    def duplicate(self,rows):
        answer=QMessageBox.question(self,'Похожий расчёт','В очереди уже есть похожий расчёт. Запустить ещё один?')
        self.server.confirm_duplicate(answer==QMessageBox.StandardButton.Yes)
    def submitted(self,job):
        data=self._submitted_data;ident=data['study']['id'];self.studies[ident]=merge(self.studies[ident],data['study']);self.studies[ident]['active_model']=data['model'];self.settings.update(data['settings'])
        self.jobs[job['id']]={'study':ident,'job':job,'request':{k:copy.deepcopy(v) for k,v in data.items() if k!='study'}}
        if self._submit_dialog:self._submit_dialog.accept()
        self._submit_dialog=None;self.refresh();self.show_view('tasks');self.changed.emit();self.status.setText('Операция принята сервером.')
    def submit_failed(self,error):
        if self._submit_dialog:self._submit_dialog.failure(error)
        self._submit_dialog=None;self.failure(error)
    def poll(self):
        if self.store is None or not self.reader.idle() or not self.studies:return
        store=self.store;studies=copy.deepcopy(self.studies);seen=dict(self._seen)
        self.reader.submit(lambda cancel:(store.identity,*photo_data.checkpoints(store,studies,seen,cancel)))
    def checkpoints_ready(self,packet):
        identity,studies,seen=packet
        if identity!=self.store.identity:return
        changed=seen!=self._seen;self._seen=seen
        if not changed:return
        for key,study in studies.items():self.studies[key]=merge(self.studies[key],study) if key in self.studies else study
        self.revision+=1;self.refresh();self.changed.emit();self.refresh_catalog()
    def failure(self,error):self.status.setText(str(error))
    def show_view(self,key,*,address=False):
        if key not in self.pages:return
        if self.view!=key:
            if self.view=='diagram':
                self._diagram_scroll=(self.diagram.horizontalScrollBar().value(),self.diagram.verticalScrollBar().value())
            self.view_revision+=1;self.view=key;self.stage.open(key)
            if key=='diagram':
                self.diagram.redraw()
                x,y=getattr(self,'_diagram_scroll',(0,0))
                self.diagram.horizontalScrollBar().setValue(x);self.diagram.verticalScrollBar().setValue(y)
        if address:self.sync_dock_selection(focus=True)
    def sync_dock_selection(self,focus=False):
        if not self.selected:
            from PySide6.QtCore import QSignalBlocker
            if self.view=='results':
                table=self.result_book.currentWidget()
                with QSignalBlocker(table.selectionModel()):table.clearSelection()
            elif self.view=='kinetics':
                table=self.kinetics.table
                with QSignalBlocker(table.selectionModel()):table.clearSelection()
            return
        kind,key=self.selected
        if self.view=='results' and kind in ('state','geometry','crossing'):
            table=self.tables[kind];model=self.models[kind]
            if key not in model.ids:return
            if focus:self.result_book.setCurrentWidget(table)
            self._table_sync=True
            try:
                table.selectRow(model.ids.index(key))
                if focus:table.scrollTo(model.index(model.ids.index(key),0))
            finally:self._table_sync=False
        elif self.view=='kinetics' and kind=='transition':
            self.kinetics.focus_channel(key,focus=focus)
    def update_inspector(self):
        import html
        from fglab_core.photophysics_model import verified_minimum,compatible_channel
        from .photo_layout import state_text
        if not self.selected:
            self.inspector_title.clear();self.minimum_chip.hide();self.inspector.clear();self.inspector.setFixedHeight(0);return
        kind,key=self.selected;row=self.study[{'state':'states','geometry':'geometries','transition':'transitions','crossing':'crossings'}[kind]][key]
        if kind=='state':
            gid=row['active_geometry'];geo=self.study['geometries'][gid];verified=verified_minimum(self.study,row,gid);ev=level(self.study,row)
            self.inspector_title.setText(state_text(row['label'])+(' · min ✓' if verified else ' · min ?' if gid in row.get('minima',[]) else ' · vert'))
            chip='Минимум подтверждён' if verified else 'Минимум не подтверждён' if gid in row.get('minima',[]) else 'Вертикальное состояние'
            fields=[('Состояние','Синглет' if row['spin']=='singlet' else 'Триплет'),('Энергия','—' if ev is None else f'{ev:.4g} эВ'),('Геометрия',geo['label']),('Сопоставление root','Подтверждено' if row.get('root_mappings',{}).get(gid) and 'review' not in row['root_mappings'][gid].get('confidence','') else 'Требует проверки'),('Источник',str(self.study['nodes'].get(geo.get('source_node'),{}).get('title') or row.get('energies',{}).get(gid,{}).get('source_node') or '—'))]
            self.minimum_chip.setText(chip);self.minimum_chip.setProperty('verified',verified);self.minimum_chip.style().unpolish(self.minimum_chip);self.minimum_chip.style().polish(self.minimum_chip);self.minimum_chip.show()
            text='<table width="100%" cellspacing="4" style="font-size:11px;">'+''.join('<tr><td style="color:#9cacc1">'+html.escape(a)+'</td><td align="right">'+html.escape(str(b))+'</td></tr>' for a,b in fields)+'</table>'
        else:self.minimum_chip.hide();self.inspector_title.setText({'transition':'Переход','geometry':'Геометрия','crossing':'Пересечение'}[kind]);text='<p>'+html.escape(self.entity_caption(kind,key)).replace('\n','<br>')+'</p>'
        self.inspector.setHtml(text);self.inspector.document().setTextWidth(max(120,self.right.width()-24));self.inspector.setFixedHeight(min(250,round(self.inspector.document().size().height())+8))
    def _make_tables(self):
        self.pages={'diagram':self.diagram};registry=QWidget();column=QVBoxLayout(registry);book=self.result_book=QTabWidget();column.addWidget(book,1);self.pages['results']=registry;self.content.addWidget(registry)
        footer=QHBoxLayout();self.result_details=QPushButton('Подробно…');self.result_details.clicked.connect(self.selected_result_details);footer.addWidget(self.result_details);self.compare_button=QPushButton('Сравнить геометрии / моды');self.compare_button.clicked.connect(self.compare_states);footer.addWidget(self.compare_button);footer.addStretch();column.addLayout(footer)
        headers={'state':('Состояние','Root','E относительно S₀, eV','Геометрия','Источник'),'geometry':('Геометрия','Тип','Минимум проверен'),'crossing':('Тип','Метод','Зазор, Eh','Источник'),'tasks':('Этап','Статус','Зависимости','Ошибка')}
        widths={'state':(100,52,164,150,128),'geometry':(191,130,145),
                'crossing':(127,164,96,120),'tasks':(188,94,170,160)}
        for kind,columns in headers.items():
            table=ClearableTable();model=SnapshotTable(columns,parent=table);table.setModel(model);table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.tables[kind]=table;self.models[kind]=model
            if kind=='tasks':
                page=QWidget();column=QVBoxLayout(page);column.addWidget(table,1);bar=QHBoxLayout()
                for title,call in [('Контракт / артефакты',self.inspect_task),('Возобновить последнюю ветвь',self.resume_branch)]:
                    button=QPushButton(title);button.clicked.connect(call);bar.addWidget(button)
                column.addLayout(bar);self.content.addWidget(page);self.pages['tasks']=page
            else:
                book.addTab(table,{'state':'Состояния','geometry':'Геометрии','crossing':'Пересечения'}[kind])
                table.doubleClicked.connect(lambda index,k=kind:self.selected_result_details(k,index.row()))
            header=table.horizontalHeader();header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            for i,width in enumerate(widths[kind]):table.setColumnWidth(i,width)
            header.setStretchLastSection(True)
            table.verticalHeader().hide()
            table.selectionModel().selectionChanged.connect(lambda *args,k=kind:self.table_selected(k))
        from .photo_kinetics import KineticsPage
        from .ui_metrics import span
        with span('qt_startup_detail','A06.photo.kinetics'):
            self.kinetics=KineticsPage(self)
        self.pages['kinetics']=self.kinetics;self.content.addWidget(self.kinetics)
        from .photo_spectra import SpectraPage
        with span('qt_startup_detail','A06.photo.spectra'):
            self.spectra=SpectraPage(self)
        self.pages['spectra']=self.spectra;self.content.addWidget(self.spectra)
    def selected_result_details(self,kind=None,row=None):
        if kind is False:kind=None
        if kind is None:
            table=self.result_book.currentWidget()
            kind=next((k for k,t in self.tables.items() if t is table),None)
        if not kind or not self.study:return
        if row is None:
            rows=self.tables[kind].selectionModel().selectedRows()
            if not rows:return
            row=rows[0].row()
        if not 0<=row<len(self.models[kind].ids):return
        key=self.models[kind].ids[row]
        if kind=='state':return self.state_window(key)
        if kind=='geometry':return self.geometry_window(key)
        if kind=='crossing':return self.json_window(self.study['crossings'][key],'Пересечение')
    def rerun_spectrum(self,summary,settings):
        from fglab_core.photophysics_model import state_at
        info=summary['photophysics'];ident=info['study_id']
        if ident not in self.studies:self.failure(ValueError('Сначала откройте исходное фотофизическое исследование из проекта.'));return
        self.current=ident;node=self.study['nodes'][info['node_id']];self.study['active_model']=node['model'];self.settings.update(settings);self.selected=None;p=node['parameters']
        if node['kind']=='phosp':action={'kind':'phosp','state':state_at(self.study,p['source'])['id'],'target':state_at(self.study,p['target'])['id'],'options':p.get('options',{})}
        else:action={'kind':p['mode'],'state':state_at(self.study,p['state'])['id'],'mode':p['mode']}
        action['settings']=settings;self.refresh();self.launch_operation(action['kind'],action['state'],action)
    def inspect_task(self):
        rows=self.tables['tasks'].selectionModel().selectedRows()
        if rows and self.study:self.json_window(self.study['nodes'][self.models['tasks'].ids[rows[0].row()]],'Контракт / артефакты')
    def resume_branch(self):
        requests=[r['request'] for r in self.jobs.values() if r['study']==self.current]
        if not requests:self.failure(ValueError('Нет сохранённого запроса. Выберите операцию повторно: совместимые этапы будут переиспользованы.'));return
        from .photo_resume import ResumeDialog
        window=ResumeDialog(self,requests[-1]);self.dialogs.append(window);window.show()
    def refresh_tables(self):
        s=self.study;rows={key:[] for key in self.tables}
        if s:
            for k,st in s['states'].items():
                if st['model']==self.model_id():rows['state'].append((k,(st['label'],st['root'],level(s,st),s['geometries'][st['active_geometry']]['label'],s['nodes'].get(st.get('lineage_node'),{}).get('title') or '—')))
            rows['geometry']=[(k,(g['label'],g['kind'],g['minimum_verified'])) for k,g in s['geometries'].items()]
            rows['crossing']=[(k,(g['kind'],g.get('method'),g.get('gap_hartree'),g['source_node'][:8])) for k,g in s['crossings'].items() if g['model']==self.model_id()]
            rows['tasks']=[(k,(n['title'],n['status'],', '.join(s['nodes'].get(d,{}).get('title') or d[:8] for d in n['dependencies']) or '—',n.get('error',''))) for k,n in s['nodes'].items()]
        self._table_sync=True
        try:
            for kind,model in self.models.items():model.bind_snapshot([k for k,row in rows[kind]],[['—' if v is None else f'{v:.6g}' if isinstance(v,float) else v for v in row] for k,row in rows[kind]])
        finally:self._table_sync=False
        self.sync_dock_selection()
    def table_selected(self,kind):
        if self._table_sync or kind=='tasks':return
        rows=self.tables[kind].selectionModel().selectedRows();self.select_entity(kind,self.models[kind].ids[rows[0].row()]) if rows else self.select_entity(None,None)
    def export_diagram(self,path=None):
        path=path or QFileDialog.getSaveFileName(self,'Экспорт диаграммы','photophysics.svg','SVG (*.svg);;PNG (*.png)')[0]
        if not path:return
        self.diagram.redraw();scene=self.diagram.scene();rect=self.diagram.sceneRect()
        if Path(path).suffix.lower()=='.svg':
            from PySide6.QtSvg import QSvgGenerator
            from PySide6.QtCore import QSize
            device=QSvgGenerator();device.setFileName(path);device.setSize(QSize(round(rect.width()),round(rect.height())));device.setViewBox(rect)
        else:device=QImage(max(1,round(rect.width())),max(1,round(rect.height())),QImage.Format.Format_ARGB32);device.fill(Qt.GlobalColor.white)
        painter=QPainter(device);scene.render(painter,QRectF(0,0,rect.width(),rect.height()),rect);painter.end()
        if isinstance(device,QImage):device.save(path)
    def document(self):return copy.deepcopy({'project_binding_schema':1,'studies':self.studies,'current':self.current,'settings':self.settings,'jobs':self.jobs,'unit':self.unit.get()})
    def restore(self,data,store):
        for w in self.workers:w.switch_project()
        for d in self.dialogs:d.shutdown()
        self.kinetics.cancel();self.kinetics.context=None
        self.spectra.cancel();self.spectra.context=None
        self.dialogs=[];self.store=store;self.studies={k:check(v) for k,v in (data or {}).get('studies',{}).items() if v};self.current=(data or {}).get('current');self.jobs=copy.deepcopy((data or {}).get('jobs',{}));self.settings.update((data or {}).get('settings',{}));self.selected=None;self._binding=None;self._seen={};self._catalog_token=None;self._auxiliary_stamp=None
        self.server.known={key:row['job'] for key,row in self.jobs.items() if row['job'].get('project_id')==store.identity}
        self._restoring_variant=self.study.get('binding',{}).get('variant_id') if self.study else None
        unit=(data or {}).get('unit','eV');self.unit_combo.setCurrentText(unit);self.controls['unit']=unit;self.refresh()
        if not (getattr(self,'startup_owner',None) and self.startup_owner.defer_startup_data('photophysics.resume',lambda:self.restore_runtime(restore_only=True))):self.restore_runtime()
    def restore_runtime(self, *, restore_only=False):
        if any(j['state'] not in {'finished','failed','cancelled'} for j in self.server.known.values()):self.server.timer.start()
        self.refresh_catalog(restore_only=restore_only);self.poll_timer.start()
    def suspend_project(self):
        self.poll_timer.stop();self.server.timer.stop();self.server.poller.cancel()
        for worker in self.workers:worker.switch_project()
        self.kinetics.cancel()
        self.spectra.cancel()
        for dialog in self.dialogs:dialog.shutdown()
    def resume_project(self):self.poll_timer.start();self.server.timer.start();self.refresh_catalog()
    def busy(self):return self.server.submission_pending or any(getattr(d,'pending',None) is not None for d in self.dialogs)
    def idle(self):return all(w.idle() for w in self.workers) and self.server.idle() and self.preview.idle() and self.kinetics.idle() and self.spectra.idle() and all(d.idle() for d in self.dialogs)
    def shutdown(self):
        self.poll_timer.stop();self.server.close()
        for w in self.workers:w.close()
        for d in self.dialogs:d.shutdown()
        self.kinetics.shutdown()
        self.spectra.shutdown()
        self.preview.worker.close()
