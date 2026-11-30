"""Select and validate fixed-geometry Fukui states without starting a calculation."""
from pathlib import Path
import json
from .auxiliary_dialog import present
from PySide6.QtWidgets import QWidget,QDialog,QComboBox,QLineEdit,QFormLayout
from .post_studio import caption,column,row,section,button
from .post_state import validate_fukui_pair

class FukuiControls:
    def install_fukui(self,parent):
        self.fukui_sources={}
        self.fukui_box,b=section('Волновые функции Фукуи');self.fukui_note=caption('','subtle');b.addWidget(self.fukui_note)
        self.fukui_choices={}
        for key,title in [('removed','N−1'),('added','N+1')]:
            line=row();line.addWidget(caption(title));combo=QComboBox();combo.setAccessibleName(title)
            line.addWidget(combo,1);b.addLayout(line);self.fukui_choices[key]=combo
            combo.activated.connect(lambda *args,k=key:self.set_ion(k))
            combo.currentTextChanged.connect(combo.setToolTip)
        b.addWidget(button('Подбор и подготовка',lambda:self.safe(self.fukui_window)))
        parent.layout().addWidget(self.fukui_box);self._fukui_rows=[];self._ion_catalog=None

    def needs_fukui(self):
        return self.domain()=='fukui-condensed' or self.field_key().startswith('fukui_') or (
            self.domain() in ('plane','isosurface') and self.decorate.get() and self.field_key(self.overlay.get()).startswith('fukui_'))

    def fukui_control_state(self):
        if self._binding:return
        self.fukui_box.setVisible(self.needs_fukui())
        self.refresh_fukui_status()

    def ion_paths(self):
        source=str(self.wave_folder)
        states=self.fukui_sources.get(source)
        if states is not None:return states
        base=self.app.store.root
        for record in reversed(self.app.store.calculations()):
            if record['kind']!='fukui':continue
            try:states=json.loads((Path(record['folder'])/'summary.json').read_text(encoding='utf-8-sig')).get('states',{})
            except (OSError,ValueError):continue
            if states.get('neutral') and str((base/states['neutral']).resolve())==source:
                self.fukui_sources[source]={k:str((base/v).resolve()) for k,v in states.items() if k in ('added','removed')}
                return self.fukui_sources[source]
        return {}

    def choices_for_ions(self):
        root=self.wave_folder
        if not root:return []
        key=(root,self.wave_stamp,tuple((r['folder'],r.get('kind')) for r in getattr(self,'all_ion_records',[])))
        if self._ion_catalog==key:return self._fukui_rows
        states=[]
        for r in getattr(self,'all_ion_records',[]):
            if r['kind']!='molecule':continue
            from fglab_core.molecule_context import read
            doc=read(Path(r['folder'])/'wavefunction.json').get('result',{})
            if doc.get('elements')==self.wave_doc.get('elements') and doc.get('charge') in (
                    int(self.wave_doc.get('charge',0))-1,int(self.wave_doc.get('charge',0))+1):
                states.append((r['folder'],int(doc['charge']),self.wave_label(r)))
        self._ion_catalog=key;self._fukui_rows=states
        return states

    def bind_ion(self,combo,key,selected):
        from PySide6.QtCore import QSignalBlocker
        delta=-1 if key=='added' else 1
        with QSignalBlocker(combo):
            combo.clear();combo.addItem('Выбрать…',None)
            for path,charge,label in self.choices_for_ions():
                if charge==int(self.wave_doc.get('charge',0))+delta:combo.addItem(label,path)
            if selected and combo.findData(selected)<0:combo.addItem(Path(selected).name,selected)
            combo.setCurrentIndex(max(0,combo.findData(selected)))

    def set_ion(self,key):
        if not self.wave_folder:return
        path=self.fukui_choices[key].currentData()
        states=dict(self.ion_paths())
        if path:states[key]=str(path)
        else:states.pop(key,None)
        self.fukui_sources[str(self.wave_folder)]=states
        self.refresh_fukui_status();self.update_gate();self.queue_draft_changed()

    def refresh_fukui_status(self):
        if self._binding or not self.ready or not self.needs_fukui():return
        if not self.wave_folder:
            self.fukui_note.setText('Выберите исходную волновую функцию N.')
            for combo in self.fukui_choices.values():combo.clear();combo.setEnabled(False)
            return
        for combo in self.fukui_choices.values():combo.setEnabled(True)
        source=self.wave_folder
        try:states=self.ion_paths()
        except (OSError,ValueError):states={}
        stamps=[]
        for name,path in sorted(states.items()):
            for file in ('wavefunction.json','orca_state/job.json','orca_state/environment.pc'):
                try:s=(Path(path)/file).stat();stamps.append((name,path,file,s.st_size,s.st_mtime_ns))
                except OSError:stamps.append((name,path,file))
        signature=(self.source_key,self.wave_stamp,tuple(stamps))
        if signature==self._pair_signature:return
        self._pair_signature=signature
        for k,combo in self.fukui_choices.items():self.bind_ion(combo,k,states.get(k))
        self._fukui_probe.cancel();self._pair_error=None
        if not all(k in states for k in ('added','removed')):
            self._pair_error='Выберите или подготовьте состояния N−1 и N+1.';self.fukui_note.setText(self._pair_error);return
        self.fukui_note.setText('Проверяются зарядовые состояния…')
        def work(cancel):
            try:validate_fukui_pair(source,states,occupations=True);return signature,''
            except (OSError,ValueError,TypeError,KeyError,RuntimeError) as error:return signature,str(error)
        self._fukui_probe.submit(work)

    def fukui_profile_ready(self,packet):
        sig,reason=packet
        if sig!=self._pair_signature:return
        self._pair_error=reason
        self.fukui_note.setText(reason or 'Оба состояния совместимы.');self.update_gate()

    def fukui_profile_failed(self,error):
        self._pair_error=str(error);self.fukui_note.setText(self._pair_error);self.update_gate()

    def fukui_settings(self):
        self.refresh_fukui_status()
        if self._pair_error is None:raise ValueError('Дождитесь проверки состояний N±1.')
        if self._pair_error:raise ValueError(self._pair_error)
        return dict(self.ion_paths())

    def fukui_window(self):
        if self.wave_folder is None:raise ValueError('Выберите исходную волновую функцию N.')
        source=self.wave_folder;identity=self.app.store.identity;key=self.source_key
        base=self.wave_doc;win=QDialog(self);win.setWindowTitle('Fukui · фиксированная геометрия');win.resize(550,345)
        layout=column(win,(10,10,10,10));lists={};spins={};states=self.ion_paths()
        for name,title in [('removed','N−1 · заряд Q+1'),('added','N+1 · заряд Q−1')]:
            block,col=section(title);layout.addWidget(block)
            c=QComboBox();lists[name]=c;self.bind_ion(c,name,states.get(name));c.setToolTip(c.currentText())
            c.currentTextChanged.connect(c.setToolTip);col.addWidget(c)
            form=QFormLayout();col.addLayout(form)
            value=QLineEdit(str(2 if int(base.get('multiplicity',1))%2 else 1));spins[name]=value;form.addRow('Мультиплетность для нового SCF',value)
        note=caption('Те же фиксированные ядра, порядок атомов, метод, базис и среда.');layout.addWidget(note)
        def check():
            if self.app.store.identity!=identity or self.source_key!=key:raise ValueError('Источник изменился. Откройте окно для текущей волновой функции.')
        def selected():return {n:c.currentData() for n,c in lists.items() if c.currentData()}
        def apply():
            check();values=validate_fukui_pair(source,selected())
            self.fukui_sources[str(source)]=values;self.refresh_fukui_status();self.update_gate()
            self.app.autosave_project();win.accept()
        def prepare():
            check()
            request=json.loads((source/'orca_state/request.json').read_text(encoding='utf-8-sig'))
            settings=dict(request['settings']);settings.update(output=str(self.app.store.root/'results'),project_root=str(self.app.store.root),
                project_name=self.app.vars['project_name'].get(),cores=int(self.app.vars['cores'].get()),
                memory_per_core_mb=float(self.app.vars['memory_per_core_mb'].get()))
            mult={n+'_multiplicity':int(v.text()) for n,v in spins.items()}
            if min(mult.values())<1:raise ValueError('Мультиплетность должна быть положительным целым числом.')
            from gemmi import Element
            count=sum(Element(e).atomic_number for e in base['elements'])-int(base['charge'])
            if any(abs(count+delta-value+1)%2 or value>count+delta+1 for value,delta in
                   ((mult['added_multiplicity'],1),(mult['removed_multiplicity'],-1))):
                raise ValueError('Мультиплетность не согласована с числом электронов N±1.')
            from .post_launch import queue_preparation
            queue_preparation(self,'fukui',dict(source_folder=str(source),source=self.source.get(),
                 settings=settings,geometry_reference=self.context_ref,**mult),win.accept)
        buttons=row();layout.addLayout(buttons)
        buttons.addWidget(button('Рассчитать N±1 через ORCA',lambda:self.safe(prepare)))
        buttons.addWidget(button('Использовать выбранные',lambda:self.safe(apply)))
        present(win,(515,330));return self.open_dialog(win)
