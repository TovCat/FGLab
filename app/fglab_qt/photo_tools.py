"""Qt adapters for native state identity and explicit kinetic channel editors."""
import copy,json,math
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QPushButton,QComboBox,
    QLabel,QLineEdit,QCheckBox,QTextBrowser,QInputDialog,QAbstractItemView)
from .atom_table import ClearableTable
from .table import SnapshotTable
from fglab_core.photophysics_model import transition,PROCESSES,verified_minimum

class PhotoToolDialog(QDialog):
    pending=None
    def __init__(self,owner,title,size,*,bind_study=True):
        super().__init__(owner);self.owner=owner;self.study_id=owner.current if bind_study else None;self.setWindowTitle(title);self.resize(*size);self.root=QVBoxLayout(self);self.message=QLabel();self.message.setWordWrap(True)
    def study(self):
        if self.owner.current!=self.study_id or self.owner.study is None:raise ValueError('Исследование изменилось. Откройте окно заново.')
        return self.owner.study
    def safe(self,call):
        try:call()
        except (ValueError,KeyError,TypeError) as error:self.message.setText(str(error))
    def idle(self):return True
    def shutdown(self):self.close()
    def notify(self):self.owner.revision+=1;self.owner.refresh();self.owner.changed.emit()

class StateDialog(PhotoToolDialog):
    def __init__(self,owner,key):
        super().__init__(owner,owner.state_label(key),(900,660));self.key=key;self.manual=False
        row=QHBoxLayout();self.choice=QComboBox();row.addWidget(self.choice,1)
        for title,call in [('3D / моды',self.show_geometry),('На диаграмму',self.activate),('Сопоставить root',self.map_root)]:
            b=QPushButton(title);b.clicked.connect(lambda checked=False,f=call:self.safe(f));row.addWidget(b)
        self.root.addLayout(row);self.choice.activated.connect(lambda index:setattr(self,'manual',True))
        self.table=ClearableTable();self.model=SnapshotTable(('Геометрия','E, Eh','ΔE S₀ в той же геометрии, eV','Минимум ✓'),parent=self.table);self.table.setModel(self.model);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.root.addWidget(self.table,1)
        self.text=QTextBrowser();self.root.addWidget(self.text,1);self.root.addWidget(self.message);owner.changed.connect(self.refresh);self.refresh()
    def refresh(self):
        if self.owner.current!=self.study_id or self.key not in (self.owner.study or {}).get('states',{}):self.setEnabled(False);return
        s=self.study();state=s['states'][self.key];old=self.choice.currentData();self.choice.clear()
        for gid in state['energies']:self.choice.addItem(s['geometries'][gid]['label']+' · '+gid[-6:],gid)
        target=old if self.manual and old in state['energies'] else state['active_geometry'];self.choice.setCurrentIndex(self.choice.findData(target))
        gs=s['states'].get(s['models'][state['model']].get('ground_state'),{});rows=[]
        for gid,energy in state['energies'].items():
            other=gs.get('energies',{}).get(gid);vertical=(energy['hartree']-other['hartree'])*27.211386245988 if other else None
            rows.append((gid,(s['geometries'][gid]['label'],f"{energy['hartree']:.10f}",'—' if vertical is None else f'{vertical:.6f}',verified_minimum(s,state,gid))))
        self.model.bind_snapshot([k for k,row in rows],[row for k,row in rows]);self.text.setPlainText(json.dumps({'identity':state['identity_status'],'character':state.get('character'),'root_mappings':state['root_mappings'],'minimum_properties':state.get('minimum_properties',{}),'tracking':state.get('tracking',{})},ensure_ascii=False,indent=2))
    def show_geometry(self):
        gid=self.choice.currentData()
        if gid:self.owner.geometry_window(gid)
    def activate(self):
        gid=self.choice.currentData()
        if gid:self.study()['states'][self.key]['active_geometry']=gid;self.notify()
    def apply_mapping(self,gid,root,reason):
        s=self.study();state=s['states'][self.key]
        if gid not in s['geometries']:raise ValueError('Неизвестная геометрия.')
        if root<(0 if state['label']=='S0' else 1):raise ValueError('Некорректный номер root.')
        if not reason.strip():raise ValueError('Укажите основание сопоставления.')
        state['root_mappings'][gid]={'root':int(root),'confidence':'user-confirmed','description':reason,'node':None};state['identity_revision']=state.get('identity_revision',0)+1;self.notify()
    def map_root(self):
        gid=self.choice.currentData()
        if not gid:return
        state=self.study()['states'][self.key];root,ok=QInputDialog.getInt(self,'Root mapping','Нативный root на выбранной геометрии:',state['root_mappings'].get(gid,{}).get('root',state['root']),0 if state['label']=='S0' else 1)
        if not ok:return
        reason,ok=QInputDialog.getText(self,'Идентификация','Основание сопоставления (NTO / характер / native overlap):')
        if ok:self.apply_mapping(gid,root,reason)

class ChannelDialog(PhotoToolDialog):
    def __init__(self,owner,key=None):
        super().__init__(owner,'Канал / происхождение',(760,620));self.key=key;self.fields={};s=self.study();self.old=copy.deepcopy(s['transitions'].get(key,{}));old=self.old
        states=[k for k,st in s['states'].items() if st['model']==owner.model_id()]
        if len(states)<2:raise ValueError('Нужны как минимум два электронных состояния.')
        default=owner.selected[1] if owner.selected and owner.selected[0]=='state' else next((k for k in states if s['states'][k]['label']=='S1'),states[0])
        for title,name,value,options in [
            ('Из состояния','source',old.get('source',default),[(k,owner.state_label(k)) for k in states]),
            ('В состояние','target',old.get('target',next((k for k in states if s['states'][k]['label']=='S0'),states[-1])),[(k,owner.state_label(k)) for k in states]),
            ('Процесс','process',old.get('process','fluorescence'),[(k,k) for k in PROCESSES]),
            ('k, s⁻¹ (пусто: неизвестна)','rate','' if old.get('rate_s1') is None else str(old['rate_s1']),None),
            ('T, K (пусто: модель T-независима)','temperature','' if old.get('temperature_k') is None else str(old['temperature_k']),None),
            ('Происхождение','origin',old.get('provenance',{}).get('kind','manual'),[(k,k) for k in ['manual','experiment','external','assumption','ORCA_ESD']]),
            ('Источник / обоснование нуля','description',old.get('provenance',{}).get('description',''),None)]:
            row=QHBoxLayout();row.addWidget(QLabel(title),1)
            if options:
                field=QComboBox()
                for k,text in options:field.addItem(text,k)
                field.setCurrentIndex(field.findData(value))
            else:field=QLineEdit(value)
            row.addWidget(field,1);self.root.addLayout(row);self.fields[name]=field
        for key,title in [('identity','Соответствие состояний и геометрий подтверждено'),('enabled','Использовать канал')]:
            field=QCheckBox(title);field.setChecked(old.get('identity_confirmed' if key=='identity' else key,True));self.fields[key]=field;self.root.addWidget(field)
        self.root.addStretch();self.root.addWidget(self.message);b=QPushButton('Сохранить вариант канала');b.clicked.connect(lambda:self.safe(self.commit));self.root.addWidget(b)
    def commit(self):
        fields=self.fields;source=fields['source'].currentData();target=fields['target'].currentData()
        if source==target:raise ValueError('Начальное и конечное состояние должны различаться.')
        rate=None if not fields['rate'].text().strip() else float(fields['rate'].text());temp=None if not fields['temperature'].text().strip() else float(fields['temperature'].text())
        if temp is not None and (not math.isfinite(temp) or temp<=0):raise ValueError('Температура >0 K.')
        description=fields['description'].text()
        if not description.strip():raise ValueError('Укажите источник, допущение либо обоснование неизвестного / нулевого канала.')
        study=self.study();row=transition(study,source,target,fields['process'].currentData(),rate,{'kind':fields['origin'].currentData(),'description':description,'prior_channel':self.key,'prior_native_provenance':self.old.get('provenance',{})},temperature_k=temp,identity_confirmed=fields['identity'].isChecked(),enabled=fields['enabled'].isChecked())
        if self.key:study['transitions'][self.key].update(enabled=False,exclusion_reason='заменён явной моделью '+row['id'])
        if not fields['enabled'].isChecked():row['exclusion_reason']=description
        self.notify();self.accept()

class GeometryDialog(PhotoToolDialog):
    def __init__(self,owner,gid):
        from .molecular_viewport import MolecularViewport
        from geometry_editor.model import Molecule
        super().__init__(owner,owner.study['geometries'][gid]['label'],(800,650));self.gid=gid;self.geometry=copy.deepcopy(owner.study['geometries'][gid]);self.windows=[];row=QHBoxLayout()
        for title,call in [('Колебательные моды',self.modes),('Геометрия в проект',self.promote)]:
            button=QPushButton(title);button.clicked.connect(lambda checked=False,f=call:self.safe(f));row.addWidget(button)
        self.root.addLayout(row);self.preview=MolecularViewport(preferences=owner.preferences);self.root.addWidget(self.preview,1);self.root.addWidget(self.message);m=Molecule()
        for element,xyz in zip(self.geometry['elements'],self.geometry['xyz_a']):m.add_atom(element,xyz)
        m.perceive_connectivity();self.preview.bind(m,True)
    def modes(self):
        from pathlib import Path
        from .vibrations_view import VibrationsDialog
        s=self.study();g=s['geometries'][self.gid];state=s['states'].get(g.get('state_id'));state=state or next((st for st in s['states'].values() if self.gid in st.get('frequencies',{})),None)
        if not state or self.gid not in state['frequencies']:raise ValueError('Для этой геометрии частоты ещё не рассчитаны.')
        freq=state['frequencies'][self.gid];node=s['nodes'][freq['node']];path=Path(freq.get('normal_modes') or Path(node['folder'])/'normal_modes.npz');window=VibrationsDialog(self.owner,path.parent);self.windows.append(window);window.show()
    def promote(self):
        self.study();store=self.owner.store;file=store.job()/('photo_'+self.gid+'.xyz');g=self.geometry;file.write_text(str(len(g['elements']))+'\n'+g['label']+'\n'+'\n'.join(f'{e} {p[0]:.10f} {p[1]:.10f} {p[2]:.10f}' for e,p in zip(g['elements'],g['xyz_a']))+'\n',encoding='utf8');store.import_input(file);self.owner.refresh_catalog();self.owner.changed.emit()
    def idle(self):return self.preview.idle() and all(w.idle() for w in self.windows)
    def shutdown(self):
        self.preview.worker.close()
        for w in self.windows:w.shutdown()
        self.close()
    def closeEvent(self,event):self.preview.worker.cancel();self.preview.release_renderer();super().closeEvent(event)

class ImportDialog(PhotoToolDialog):
    def __init__(self,owner):
        from .workers import LatestWorker
        super().__init__(owner,'Импорт ORCA',(820,480));self.identity=owner.store.identity;self.snapshot=copy.deepcopy(self.study());self.store=owner.store;self.rows=[];self.table=ClearableTable();self.model=SnapshotTable(('Расчёт','Состояние'),parent=self.table);self.table.setModel(self.model);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);self.root.addWidget(self.table,1);self.button=QPushButton('Импортировать выбранный');self.button.clicked.connect(lambda:self.safe(self.run));self.root.addWidget(self.button);self.root.addWidget(self.message);self.worker=LatestWorker(self);self.worker.ready.connect(self.ready);self.worker.failed.connect(self.failed)
        store=self.store;binding=copy.deepcopy(self.snapshot.get('binding',{}))
        def read(cancel):
            from pathlib import Path
            rows=[r for r in store.calculations() if r['kind']=='molecule' and binding.get('geometry_id') in r.get('geometry_context',{}).get('geometry_ids',[])]
            if Path(binding.get('source','')).suffix.lower()=='.cif':
                rootkey=binding.get('geometry_reference',{}).get('input_geometry_key') or binding.get('geometry_key');rows=[r for r in rows if not r.get('geometry_context',{}).get('input_geometry_key') or r['geometry_context']['input_geometry_key']==rootkey]
            return 'catalog',rows
        self.worker.submit(read)
    def failed(self,error):self.button.setEnabled(True);self.message.setText(str(error))
    def ready(self,packet):
        kind,value=packet
        if self.identity!=self.owner.store.identity or self.study_id!=self.owner.current:return
        if kind=='catalog':self.rows=value;self.model.bind_snapshot(list(range(len(value))),[(r['label'],r['status']) for r in value])
        else:
            from fglab_core.photophysics_model import merge
            study=self.owner.studies[self.study_id];self.owner.studies[self.study_id]=merge(study,value);self.owner.study['active_model']=value['active_model'];self.owner.settings.update(value['models'][value['active_model']]['settings']);self.notify();self.accept()
    def run(self):
        from fglab_core.photophysics_import import import_result
        selected=self.table.selectionModel().selectedRows()
        if not selected:return
        snapshot=copy.deepcopy(self.study());folder=self.rows[selected[0].row()]['folder'];self.button.setEnabled(False);self.message.setText('Проверка совместимости и импорт native артефактов…');self.worker.submit(lambda cancel:('import',import_result(snapshot,folder,cancel)))
    def idle(self):return self.worker.idle()
    def shutdown(self):self.worker.close();self.close()
    def closeEvent(self,event):self.worker.cancel();super().closeEvent(event)
