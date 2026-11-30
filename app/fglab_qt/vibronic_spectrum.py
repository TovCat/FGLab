"""Native ESD analysis controls and source-extracted scientific plot."""
from .file_dialogs import get_open_file_name
import copy,csv,json
from pathlib import Path
import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QComboBox,QCheckBox,
    QPushButton,QMenu,QLabel,QFileDialog,QAbstractItemView,QDialog,QLineEdit,QGridLayout,QHeaderView)
from matplotlib.figure import Figure
from .wizard_forms import variables
from .workers import LatestWorker
from .wrap_layout import WrapLayout
from .plots import ScientificCanvas
from .table import SnapshotTable
from .atom_table import ClearableTable
from . import molecule_result_studio as studio
from .original_photo_analysis import OriginalPhotoAnalysis
from fglab_core.orca_esd import read_spectrum

class VibronicPanel(QWidget,OriginalPhotoAnalysis):
    def __init__(self,owner,folder,summary,*,molecule_studio=False):
        super().__init__(owner);self.owner=owner;self.molecule_studio=molecule_studio;self.folder=Path(folder);self.summary=summary;self.data=summary['vibronic'];self.closed=False;self.overlays=[];self.curves=[];self.visible=[];self.windows=[];self.worker=LatestWorker(self);self.modes_worker=LatestWorker(self);self.io=LatestWorker(self)
        self.available_kinds=list(dict.fromkeys(r['kind'] for r in self.data.get('spectra',[]))) or ['abs','fluor'];self.values={'kind':'both' if len(self.available_kinds)>1 else self.available_kinds[0],'component':'total','unit':self.data['settings'].get('esd_unit','WN'),'normalize':False,'roots':False,'vertical':False};v=variables(self.values)
        for k,var in v.items():setattr(self,k,var)
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);bar=WrapLayout();self.controls={}
        kinds={'abs':'Поглощение','fluor':'Флуоресценция','phosp':'Фосфоресценция'}
        choices={
            'kind': [('both','Все кривые')]+[(k,kinds.get(k,k)) for k in self.available_kinds],
            'component': [('total','Полный спектр'),('FC','Франк–Кондон (FC)'),('HT','Герцберг–Теллер (HT)')],
            'unit': [('WN','см⁻¹'),('EV','эВ'),('NM','нм')],
        }
        for key,options in choices.items():
            box=QComboBox()
            for value,label in options:box.addItem(label,value)
            box.setCurrentIndex(max(0,box.findData(self.values[key])));self.values[key]=box.currentData()
            box.currentIndexChanged.connect(lambda _,k=key,b=box:self.edit(k,b.currentData()))
            bar.addWidget(box);self.controls[key]=box
        for key,title in [('normalize','Нормировать'),('roots','Отдельные корни'),('vertical','Вертикальные TD')]:
            box=QCheckBox(title);box.toggled.connect(lambda value,k=key:self.edit(k,value));bar.addWidget(box);self.controls[key]=box
        menu=QMenu(self)
        for title,call in [('Эксперимент CSV…',self.import_spectrum),('Сохранённый ESD…',self.saved_overlay),('Убрать наложения',self.clear_overlays),('Кривые CSV',self.export_csv),('Результат JSON',self.export_json),('PNG / SVG',self.export_plot),('Энергии и диагностика…',self.details),('Пересчитать с выбранными модами…',self.rerun)]:menu.addAction(title,lambda checked=False,f=call:self.safe(f))
        button=QPushButton('Данные / экспорт');button.setMenu(menu);bar.addWidget(button)
        if molecule_studio:
            self.controls['kind'].setAccessibleName('Кривые');self.controls['component'].setAccessibleName('Компонента');self.controls['unit'].setAccessibleName('Ось X')
            root.addWidget(studio.wrap(bar))
        else:root.addLayout(bar)
        self.figure=Figure(figsize=(7,4));self.canvas=ScientificCanvas(self.figure,self);self.canvas.setMinimumHeight(188 if len(self.available_kinds)<=2 else 255);root.addWidget(self.canvas,1)
        row=WrapLayout();self.selected_state=QComboBox();self.selected_state.addItems(list(self.data.get('states',{})));self.selected_state.currentIndexChanged.connect(self.fill_modes);row.addWidget(self.selected_state);self.mode_source=QComboBox();self.mode_source.addItems([r['label'] for r in self.data.get('modes',[])]);self.mode_source.currentIndexChanged.connect(self.fill_modes);row.addWidget(self.mode_source)
        for title,call in [('Анимировать моды…',self.animate),('Пересчитать выбранные моды…',self.rerun)]:
            b=QPushButton(title);b.clicked.connect(lambda checked=False,f=call:self.safe(f));row.addWidget(b)
        if molecule_studio:
            self.selected_state.setAccessibleName('Состояние');self.mode_source.setAccessibleName('Источник мод')
            root.addWidget(studio.wrap(row))
        else:root.addLayout(row)
        self.table=ClearableTable();self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection);self.model=SnapshotTable(('Мода','Частота / см⁻¹','ΔQ GS / √u Å','Фактор Huang–Rhys','Тип гессиана'),parent=self.table);self.table.setModel(self.model);self.table.verticalHeader().hide()
        header=self.table.horizontalHeader();header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);header.setStretchLastSection(True)
        self.table.setMaximumHeight(135);root.addWidget(self.table,0);self.status=QLabel();self.status.setWordWrap(True);root.addWidget(self.status)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(15);self.timer.timeout.connect(self.draw);self.worker.ready.connect(self.loaded);self.modes_worker.ready.connect(self.modes_loaded);self.io.ready.connect(self.io_ready)
        for worker in (self.worker,self.modes_worker,self.io):worker.failed.connect(lambda error:self.status.setText(str(error)))
        if molecule_studio:studio.root_layout(self,root);studio.apply(self,owner.preferences)
        self.fill_modes();self.load()
    def safe(self,call):
        try:call()
        except (ValueError,KeyError,OSError,TypeError) as error:self.status.setText(str(error))
    def edit(self,key,value):self.values[key]=value;self.timer.start()
    def draw(self):self.draw_vibronic()
    def load(self):
        root=self.folder;records=copy.deepcopy(self.data.get('spectra',[]));self.status.setText('Чтение сохранённых спектров…')
        def work(cancel):
            out=[]
            for record in records:
                if cancel.is_set():return []
                out.append((record,read_spectrum(root/record['file'])[0]))
            return out
        self.worker.submit(work)
    def loaded(self,curves):self.curves=curves;self.draw();self.status.setText('; '.join(self.data.get('warnings',[])) or self.data.get('method_description',''))
    def fill_modes(self,*args):
        if not hasattr(self,'model'):return
        self.modes_worker.cancel();self.model.bind_snapshot([],[]);label=self.mode_source.currentText();record=next((r for r in self.data.get('modes',[]) if r['label']==label),None)
        if not record:return
        state=copy.deepcopy(self.data.get('states',{}).get(self.selected_state.currentText(),{}));root=self.folder
        def work(cancel):
            from fglab_core.normal_modes import load
            modes=load(root/record['folder']/'normal_modes.npz');hr={}
            for native in ('abs_native','fluor_native'):
                for row in state.get(native,{}).get('native_huang_rhys',[]):hr[row['mode']]=row['huang_rhys']
            deltas=state.get('gs_normal_displacements_sqrt_u_a',[]) if label=='GS' else []
            return [(i,f'{f:.3f}',f'{deltas[i-1]:.5g}' if i<=len(deltas) else '—',f'{hr[i]:.6g}' if i in hr else '—',record['kind']) for i,f in enumerate(modes['frequencies_cm1'],1)]
        self.modes_worker.submit(work)
    def modes_loaded(self,rows):self.model.bind_snapshot([r[0] for r in rows],rows)
    def animate(self):
        record=next((r for r in self.data.get('modes',[]) if r['label']==self.mode_source.currentText()),None)
        if not record:return
        from .vibrations_view import VibrationsDialog
        window=VibrationsDialog(self.owner,self.folder/record['folder'],molecule_studio=self.molecule_studio);selected=self.table.selectionModel().selectedRows()
        if selected:window.worker.ready.connect(lambda value:window.choice.setCurrentIndex(int(self.model.ids[selected[0].row()])-1))
        self.windows.append(window);window.show()
    def rerun(self):
        settings=copy.deepcopy(self.data['settings']);rows=self.table.selectionModel().selectedRows()
        if rows:settings.update(esd_modes=' '.join(str(self.model.ids[r.row()]) for r in rows),esd_single_modes='',esd_mode_action='LEAVE')
        self.owner.rerun_spectrum(self.summary,settings)
    def details(self):self.owner.json_window({k:self.data.get(k) for k in ('method_description','ground_minimum_confirmed','maxima','states','native_runs','sampling','warnings','intensity_convention','assignments')},'ESD · энергии, стадии и диагностика')
    def clear_overlays(self):self.overlays=[];self.draw()
    def saved_overlay(self):
        path=get_open_file_name(self,'Сохранённый ESD','','Вибронный результат (vibronic.json summary.json)')[0]
        if not path:return
        def work(cancel):
            data=json.loads(Path(path).read_text());data=data.get('vibronic',data)
            if data.get('format')!='FGLab-vibronic':raise ValueError('Выберите vibronic.json или summary.json с вибронными данными.')
            out=[]
            for r in data['spectra']:
                if not r.get('total'):continue
                if cancel.is_set():return ('overlays',[])
                a=read_spectrum(Path(path).parent/r['file'])[0];out.append({'x':a[:,0],'y':a[:,1],'kind':r['kind'],'density':r['kind'] in ('fluor','phosp'),'normalized':False,'label':Path(path).parent.name+' '+r['label']})
            return 'overlays',out
        self.io.submit(work)
    def io_ready(self,packet):
        kind,value=packet
        if kind=='overlays':self.overlays.extend(value);self.draw()
        elif kind=='table':
            window=SpectrumImportDialog(self,*value);self.windows.append(window);window.show()
        else:self.status.setText('Сохранено: '+str(value))
    def import_spectrum(self):
        path=get_open_file_name(self,'Импорт спектра','','CSV / TSV / DAT (*.csv *.tsv *.dat *.txt);;Все файлы (*)')[0]
        if not path:return
        def work(cancel):
            with open(path,encoding='utf-8-sig') as file:
                sample=file.read(8192);file.seek(0)
                try:dialect=csv.Sniffer().sniff(sample,delimiters=',;\t ')
                except csv.Error:dialect=csv.excel
                rows=[r for r in csv.reader(file,dialect) if r and not r[0].startswith('#')]
            numeric=[];header=[]
            for row in rows:
                try:values=[float(v) for v in row if v.strip()]
                except ValueError:header=row;continue
                if len(values)>=2:numeric.append(values)
            if not numeric or len({len(r) for r in numeric})!=1:raise ValueError('Не найдена прямоугольная таблица из ≥2 числовых столбцов.')
            a=np.array(numeric)
            if not np.isfinite(a).all():raise ValueError('CSV содержит NaN / Inf.')
            return 'table',(path,a,header)
        self.io.submit(work)
    def add_overlay(self,overlay):self.overlays.append(overlay);self.draw();self.status.setText('Нормированные наложения видны только при нормировке всех кривых. Сдвиг и единицы экспериментальной кривой сохранены.')
    def export_csv(self):
        if not self.visible:return
        path=QFileDialog.getSaveFileName(self,'Кривые CSV','vibronic-plot.csv','CSV (*.csv)')[0]
        if not path:return
        curves=list(self.visible);unit=self.unit.get();normal=self.normalize.get()
        def write(cancel):
            with open(path,'w',newline='',encoding='utf8') as file:
                writer=csv.writer(file);writer.writerow(['kind','curve','x_'+unit,'intensity','normalized'])
                for kind,label,x,y in curves:
                    if cancel.is_set():return 'saved',path
                    writer.writerows((kind,label,float(a),float(b),normal) for a,b in zip(x,y))
            return 'saved',path
        self.io.submit(write)
    def export_json(self):
        path=QFileDialog.getSaveFileName(self,'Результат JSON','vibronic.json','JSON (*.json)')[0]
        if not path:return
        from fglab_core.project_store import atomic_json
        data=copy.deepcopy(self.data);data['spectral_data']=[{'metadata':r,'values':a.tolist()} for r,a in self.curves];self.io.submit(lambda cancel:(atomic_json(path,data),'saved',path)[1:])
    def export_plot(self):
        path=QFileDialog.getSaveFileName(self,'Экспорт графика','vibronic.png','PNG (*.png);;SVG (*.svg)')[0]
        if path:self.figure.savefig(path,dpi=200,bbox_inches='tight')
    def view_state(self):return {'values':dict(self.values),'state':self.selected_state.currentText(),'mode_source':self.mode_source.currentText(),'limits':[(ax.get_xlim(),ax.get_ylim()) for ax in self.figure.axes]}
    def restore_view_state(self,state):
        self.values.update(state.get('values',{}))
        for key,field in self.controls.items():
            if isinstance(field,QCheckBox):field.setChecked(self.values[key])
            else:field.setCurrentText(str(self.values[key]))
        self.selected_state.setCurrentText(state.get('state',''));self.mode_source.setCurrentText(state.get('mode_source',''));self._saved_limits=state.get('limits',[])
        def restore(curves):
            for axis,(xlim,ylim) in zip(self.figure.axes,self._saved_limits):axis.set_xlim(xlim);axis.set_ylim(ylim)
            self.canvas.draw_idle()
        if self.curves:self.draw();restore(self.curves)
        else:self.worker.ready.connect(restore)
    def idle(self):return all(w.idle() for w in (self.worker,self.modes_worker,self.io)) and all(getattr(w,'idle',lambda:True)() for w in self.windows) and not self.timer.isActive()
    def shutdown(self):
        self.closed=True;self.timer.stop()
        for w in (self.worker,self.modes_worker,self.io):w.close()
        for window in self.windows:getattr(window,'shutdown',window.close)()

class SpectrumImportDialog(QDialog):
    def __init__(self,owner,path,data,header):
        super().__init__(owner);self.owner=owner;self.path=path;self.data=data;self.setWindowTitle('Столбцы и единицы спектра');self.fields={};self.resize(530,320);root=QVBoxLayout(self);grid=QGridLayout()
        for row,(key,title,value,options) in enumerate([('x','Столбец X, от 1','1',[str(i+1) for i in range(data.shape[1])]),('y','Столбец Y, от 1','2',[str(i+1) for i in range(data.shape[1])]),('unit','Единица X','WN',['WN','EV','NM']),('shift','Сдвиг X в выбранной единице','0',None)]):
            grid.addWidget(QLabel(title),row,0)
            if options:field=QComboBox();field.addItems(options);field.setCurrentText(value)
            else:field=QLineEdit(value)
            grid.addWidget(field,row,1);self.fields[key]=field
        root.addLayout(grid);self.normal=QCheckBox('Нормировать на максимум |Y|');self.normal.setChecked(True);root.addWidget(self.normal);self.density=QCheckBox('Y — спектральная плотность (якобиан)');root.addWidget(self.density);root.addWidget(QLabel('; '.join(header)));self.message=QLabel();root.addWidget(self.message);button=QPushButton('Импортировать');button.clicked.connect(self.commit);root.addWidget(button)
        if owner.molecule_studio:
            studio.primary(button);studio.root_layout(self,root);studio.apply(self)
    def commit(self):
        try:
            f=self.fields;axis=self.data[:,int(f['x'].currentText())-1]+float(f['shift'].text());intensity=self.data[:,int(f['y'].currentText())-1].copy();unit=f['unit'].currentText()
            if np.any(axis<=0):raise ValueError('Спектральная энергия/длина волны должна быть положительной.')
            if unit=='EV':
                if self.density.isChecked():intensity/=8065.544005
                axis*=8065.544005
            elif unit=='NM':
                if self.density.isChecked():intensity*=axis*axis/1e7
                axis=1e7/axis
            if self.normal.isChecked() and np.max(abs(intensity)):intensity/=np.max(abs(intensity))
            order=np.argsort(axis);self.owner.add_overlay({'x':axis[order],'y':intensity[order],'label':Path(self.path).name,'normalized':self.normal.isChecked(),'density':self.density.isChecked(),'source_unit':unit,'shift':float(f['shift'].text())});self.accept()
        except (ValueError,IndexError) as error:self.message.setText(str(error))
