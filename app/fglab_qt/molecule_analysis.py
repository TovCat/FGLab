"""Geometry-owned result windows. Original ORCA observables; no new calculations."""
import csv,copy
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QModelIndex,QItemSelectionModel
from PySide6.QtGui import QFont,QColor
from .color_picker import ColorPicker as QColorDialog
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QComboBox,QPushButton,
    QLineEdit,QLabel,QWidget,QFileDialog,QSplitter,QInputDialog,QAbstractItemView)
from matplotlib.figure import Figure
from .atom_table import ClearableTable
from .table import SnapshotTable
from .plots import ScientificCanvas
from .icons import icon
from . import molecule_result_studio as studio
from .molecular_viewport import MolecularViewport

class ChargesDialog(QDialog):
    def __init__(self,owner,result):
        super().__init__(owner);self.owner=owner;self.result=result;self.summary=result['summary'];self.styles={};self.updating=False
        self.setWindowTitle('Заряды / диполь');self.resize(560,555);self.setMinimumSize(460,380)
        summary=self.summary;n=len(summary['elements'])
        props={k.casefold():v for k,v in summary.get('electronic_properties',{}).items() if isinstance(v,dict) and 'charges_e' in v}
        if 'charges_e' in summary:props[summary.get('charge_method','charges').casefold()]={'charges_e':summary['charges_e']}
        self.props={k:v for k,v in props.items() if np.asarray(v['charges_e']).shape==(n,) and np.isfinite(v['charges_e']).all()}
        root=QVBoxLayout(self);studio.root_layout(self,root)
        row=QHBoxLayout();self.scheme=QComboBox();self.scheme.addItems(list(self.props));row.addWidget(self.scheme,1);self.modes={}
        p=studio.colors(owner.preferences)
        for key,title in [('charge_numbers','Числа зарядов'),('charge_colors','Цвета зарядов'),('dipole_overlay','Диполь')]:
            b=QPushButton();b.setProperty('resultIcon',True);b.setCheckable(True);b.setFixedSize(34,32);b.setIcon(icon(key,p['ink'],20,self.devicePixelRatioF()));b.setToolTip(title);b.setAccessibleName(title);b.toggled.connect(self.apply);row.addWidget(b);self.modes[key]=b
        self.modes['dipole_overlay'].setEnabled('dipole_debye' in summary);export=QPushButton('Экспорт CSV');export.clicked.connect(self.export);row.addWidget(export);root.addWidget(studio.wrap(row))
        options=QHBoxLayout();self.color_buttons={};self.bounds={}
        for key,title in [('negative','Отрицательный заряд'),('positive','Положительный заряд')]:
            host=QWidget();col=QVBoxLayout(host);col.setContentsMargins(0,0,0,0);col.setSpacing(3)
            b=QPushButton();b.setToolTip(title);b.clicked.connect(lambda checked=False,k=key:self.pick_color(k));col.addWidget(b);self.color_buttons[key]=b
            field=QLineEdit();field.setAlignment(Qt.AlignmentFlag.AlignCenter);field.setToolTip('Граница шкалы заряда, e');field.textEdited.connect(self.bounds_changed);self.bounds[key]=field;col.addWidget(field);field.setAccessibleName(title+' · граница, e');options.addWidget(host)
        host=QWidget();col=QVBoxLayout(host);col.setContentsMargins(0,0,0,0);col.addWidget(QLabel('Диполь ×, Å/D'))
        self.scale=QLineEdit('1.0');self.scale.textEdited.connect(self.apply);col.addWidget(self.scale);self.scale.setAccessibleName('Диполь ×, Å/D');options.addWidget(host);root.addWidget(studio.wrap(options))
        self.message=QLabel();self.message.setWordWrap(True);root.addWidget(self.message)
        dipole=np.asarray(summary.get('dipole_debye',[]),float)
        value=f'{np.linalg.norm(dipole):.6g}' if dipole.shape==(3,) and np.isfinite(dipole).all() else 'Нет данных'
        metric=QHBoxLayout();caption=QLabel('Дипольный момент |μ|, D');metric.addWidget(caption)
        self.dipole_value=QLineEdit(value);self.dipole_value.setReadOnly(True)
        self.dipole_value.setAccessibleName(caption.text());self.dipole_value.setToolTip('Модуль рассчитанного дипольного момента; значение можно скопировать.')
        metric.addWidget(self.dipole_value,1);root.addWidget(studio.wrap(metric))
        row=QHBoxLayout();row.addWidget(QLabel('Начало диполя'));self.origin=QComboBox()
        from fglab_core.dipole_display import ANCHORS
        for key,title in ANCHORS:
            self.origin.addItem(title,key);font=QFont(self.origin.font());font.setBold(True);self.origin.setItemData(self.origin.count()-1,font,Qt.ItemDataRole.FontRole)
        self.origin.insertSeparator(self.origin.count())
        for i,element in enumerate(summary['elements']):self.origin.addItem(f'{i+1} · {element}','atom:'+str(i))
        self.origin.currentIndexChanged.connect(self.apply);row.addWidget(self.origin,1);root.addWidget(studio.wrap(row))
        self.table=ClearableTable();self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.model=SnapshotTable(('Атом','Элемент','Заряд, e'),self);self.table.setModel(self.model);self.table.verticalHeader().hide();self.table.horizontalHeader().setStretchLastSection(True);self.table.verticalHeader().setDefaultSectionSize(24);self.table.setColumnWidth(0,60);self.table.setColumnWidth(1,75)
        self.table.selectionModel().selectionChanged.connect(self.select_atom);root.addWidget(self.table,1)
        row=QHBoxLayout();row.addStretch();close=QPushButton('Закрыть');close.clicked.connect(self.close);row.addWidget(close);root.addLayout(row);studio.apply(self,owner.preferences)
        self.scheme.currentTextChanged.connect(self.source_changed);self.source_changed()
    def charge_style(self):
        name=self.scheme.currentText()
        if name not in self.styles:
            from fglab_core.surface_colors import DEFAULT_COLORS
            colors=self.owner.preferences.get('charge_colors',DEFAULT_COLORS);q=self.props.get(name,{}).get('charges_e',[0]);limit=max(float(np.max(np.abs(q))),1e-6)
            self.styles[name]=dict(colors,minimum=-limit,maximum=limit)
        return self.styles[name]
    def source_changed(self,*args):
        self.updating=True;style=self.charge_style();self.bounds['negative'].setText(f"{style['minimum']:.6g}");self.bounds['positive'].setText(f"{style['maximum']:.6g}");self.updating=False
        from .color_swatch import set_swatch
        for key,b in self.color_buttons.items():set_swatch(b,style[key])
        self.apply()
    def pick_color(self,key):
        color=QColorDialog.getColor(QColor(self.charge_style()[key]),self,'Цвет заряда')
        if color.isValid():self.charge_style()[key]=color.name();self.source_changed()
    def bounds_changed(self,*args):
        try:
            low,high=float(self.bounds['negative'].text()),float(self.bounds['positive'].text())
            if not np.isfinite([low,high]).all() or not low<=0<=high or low>=high:raise ValueError()
        except ValueError:self.message.setText('Шкала: минимум ≤ 0 ≤ максимум; минимум < максимум.');return
        self.message.clear();self.charge_style().update(minimum=low,maximum=high);self.apply()
    def apply(self,*args):
        if self.updating:return
        preview=self.owner.viewport;summary=self.summary;scheme=self.scheme.currentText();q=np.asarray(self.props[scheme]['charges_e'],float) if scheme in self.props else None
        if q is not None:
            self.model.bind_snapshot(range(len(q)),[(i+1,e,f'{v:+.7f}') for i,(e,v) in enumerate(zip(summary['elements'],q))])
            if self.modes['charge_colors'].isChecked():
                from matplotlib.colors import LinearSegmentedColormap,to_hex
                style=self.charge_style();palette=LinearSegmentedColormap.from_list('charge_custom',[style['negative'],'#ffffff',style['positive']]);position=np.where(q<0,.5-.5*np.clip(-q/max(-style['minimum'],1e-30),0,1),.5+.5*np.clip(q/max(style['maximum'],1e-30),0,1))
                preview.atom_colors=[to_hex(c) for c in palette(position)]
            else:preview.atom_colors=None
            preview.extra_world_labels=[(tuple(point),f'{value:+.3f}','#176e79') for point,value in zip(preview.molecule.xyz,q)] if self.modes['charge_numbers'].isChecked() else []
        else:preview.atom_colors=None;preview.extra_world_labels=[]
        try:scale=float(self.scale.text())
        except ValueError:scale=None
        if self.modes['dipole_overlay'].isChecked() and 'dipole_debye' in summary and scale is not None and np.isfinite(scale) and 0<=scale<=100:
            from fglab_core.dipole_display import anchor
            start=anchor(preview.molecule.elements,preview.molecule.xyz,self.origin.currentData() or 'mass')
            preview.dipole=np.asarray([start,start+np.asarray(summary['dipole_debye'])*scale])
        else:preview.dipole=None
        preview.prepare()
    def select_atom(self,*args):
        self.owner.viewport.selected=[self.owner.viewport.molecule.ids[i.row()] for i in self.table.selectionModel().selectedRows()];self.owner.viewport.prepare()
    def export(self):
        file,_=QFileDialog.getSaveFileName(self,'CSV','charges.csv','CSV (*.csv)')
        if file:
            with open(file,'w',newline='',encoding='utf8') as stream:
                w=csv.writer(stream);w.writerow(['atom','element',self.scheme.currentText()+'_e']);w.writerows(self.model.rows)
    def cleanup(self):
        preview=self.owner.viewport;preview.atom_colors=None;preview.extra_world_labels=[];preview.dipole=None;preview.selected=[];preview.prepare()
        for b in self.modes.values():b.blockSignals(True);b.setChecked(False);b.blockSignals(False)
        self.table.clearSelection()
    def done(self,result):self.cleanup();super().done(result)
    def closeEvent(self,event):self.cleanup();super().closeEvent(event)


class OptimizationDialog(QDialog):
    def __init__(self,owner,result):
        super().__init__(owner);self.owner=owner;self.result=result;self.summary=result['summary'];self.selected=None;self.rows=[]
        self._fit_on_show=True
        self.setWindowTitle('История оптимизации ORCA');self.resize(1120,700);self.setMinimumSize(610,430)
        layout=QVBoxLayout(self);studio.root_layout(self,layout)
        self.history=self.summary.get('optimization_history',{})
        split=QSplitter();split.setHandleWidth(6);left=QWidget();col=QVBoxLayout(left);col.setContentsMargins(0,0,0,0)
        self.figure=Figure(figsize=(6,5),layout='constrained');self.figure._fglab_result_folder=str(result.get('folder',''));self.energy_ax,self.ratio_ax=self.figure.subplots(2,1,sharex=True);from .optimization_plot import OptimizationCanvas
        self.canvas=OptimizationCanvas(self.figure,self.energy_ax,self.ratio_ax);col.addWidget(self.canvas,1)
        self.table=ClearableTable();self.table.setMaximumHeight(210);self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.model=SnapshotTable(('Шаг','E / Eh','MAX g','RMS g','MAX step','RMS step'),self);self.table.setModel(self.model);self.table.verticalHeader().hide();self.table.horizontalHeader().setStretchLastSection(True);self.table.verticalHeader().setDefaultSectionSize(24)
        self.table.selectionModel().selectionChanged.connect(self.table_selected);col.addWidget(self.table);split.addWidget(left)
        right=QWidget();col=QVBoxLayout(right);col.setContentsMargins(0,0,0,0);self.preview=MolecularViewport(preferences=owner.preferences);self.preview.mode='orbit';col.addWidget(self.preview,1)
        self.save_geometry_button=studio.primary(QPushButton('Сохранить в проект…'));self.save_geometry_button.clicked.connect(self.save_geometry);footer=QHBoxLayout();footer.addStretch();footer.addWidget(self.save_geometry_button);footer.addWidget(studio.export_commands(self,[('PNG',self.export_png),('CSV',self.export_csv),('XYZ шага',self.export_xyz)]));col.addLayout(footer);split.addWidget(right);split.setSizes([640,460]);layout.addWidget(split,1)
        studio.apply(self,owner.preferences)
        self.canvas.mpl_connect('button_press_event',self.plot_click);self.draw()
    def showEvent(self,event):
        super().showEvent(event)
        if self._fit_on_show:
            self._fit_on_show=False
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0,self,self.preview.fit_scene)
    def draw(self):
        from .plot_markers import MarkerLayer
        old=getattr(self,'_marker_layer',None)
        if old:old.disconnect()
        self.rows=list(self.history.get('points',[]));multi=len({r.get('attempt_id') for r in self.rows})>1
        self.cycles=list(range(1,len(self.rows)+1)) if multi else [r['step'] for r in self.rows]
        fmt=lambda v,style:'—' if v is None else format(v,style)
        self.model.bind_snapshot(range(len(self.rows)),[(f"{r.get('attempt_id')} · {r['step']}" if multi else r['step'],fmt(r.get('energy_hartree'),'.9f'),*[fmt(r.get(k),'.3g') for k in ('max_gradient_au','rms_gradient_au','max_displacement_bohr','rms_displacement_bohr')]) for r in self.rows])
        self.selected=None;self.energy_ax.clear();self.ratio_ax.clear();x=self.cycles
        self.energy_ax.plot(x,[r.get('energy_hartree',np.nan) for r in self.rows],'o-',color='#176e79',markersize=3);self.energy_ax.set_ylabel('E / Eh');self.energy_marker=self.energy_ax.scatter([],[],s=75,c='#d74747',zorder=6)
        self.ratios={}
        for key,label in {'energy_change_hartree':'ΔE','max_gradient_au':'MAX g','rms_gradient_au':'RMS g','max_displacement_bohr':'MAX step','rms_displacement_bohr':'RMS step'}.items():
            values=[abs(r[key])/r['tolerances'][key] if r.get(key) is not None and r.get('tolerances',{}).get(key,0)>0 else np.nan for r in self.rows]
            if np.isfinite(values).any():self.ratio_ax.plot(x,np.maximum(values,1e-12),'o-',label=label,markersize=2);self.ratios[key]=values
        self.ratio_ax.axhline(1,color='#888888',ls='--',lw=1);self.ratio_ax.set_yscale('log');self.ratio_ax.set_ylabel('|значение| / допуск');self.ratio_ax.set_xlabel('Цикл ORCA')
        if self.ratios:self.ratio_ax.legend(fontsize=7,ncol=3)
        self.ratio_marker=self.ratio_ax.scatter([],[],s=50,facecolors='none',edgecolors='#d74747',zorder=6)
        from matplotlib.ticker import LogFormatterMathtext,LogLocator,NullFormatter
        self.ratio_ax.yaxis.set_major_locator(LogLocator(base=10,subs=(1,)))
        self.ratio_ax.yaxis.set_major_formatter(LogFormatterMathtext(base=10,labelOnlyBase=True))
        self.ratio_ax.yaxis.set_minor_formatter(NullFormatter())
        self._marker_layer=MarkerLayer(self.canvas,(self.energy_marker,self.ratio_marker))
        self._marker_layer.update()
        self.preview.bind(self.result['molecule'],fit=self.isVisible())
        if self.rows:self.select(0)
    def table_selected(self,*args):
        rows=self.table.selectionModel().selectedRows()
        if rows:self.select(rows[0].row())
        else:self.selected=None;self.energy_marker.set_offsets(np.empty((0,2)));self.ratio_marker.set_offsets(np.empty((0,2)));self._marker_layer.update()
    def select(self,index):
        if self.selected==index:return
        self.selected=index;row=self.rows[index];self.table.selectionModel().select(self.model.index(index,0),QItemSelectionModel.SelectionFlag.ClearAndSelect|QItemSelectionModel.SelectionFlag.Rows)
        if row.get('geometry_a') is not None:
            molecule=self.result['molecule'].copy()
            for atom,point in zip(molecule.atoms,row['geometry_a']):atom.xyz=list(point)
            self.preview.vector_endpoints=[];self.preview.bind(molecule)
        self.save_geometry_button.setEnabled(row.get('geometry_a') is not None)
        value=row.get('energy_hartree');self.energy_marker.set_offsets(np.asarray([[self.cycles[index],value]]) if value is not None else np.empty((0,2)))
        self.ratio_marker.set_offsets(np.asarray([[self.cycles[index],max(v[index],1e-12)] for v in self.ratios.values() if np.isfinite(v[index])]).reshape(-1,2));self._marker_layer.update()
    def plot_click(self,event):
        if event.inaxes not in (self.energy_ax,self.ratio_ax) or event.xdata is None or not self.rows:self.table.clearSelection();return
        self.select(min(range(len(self.rows)),key=lambda i:abs(self.cycles[i]-event.xdata)))
    def save_geometry(self):
        row=self.rows[self.selected] if self.selected is not None else None
        if row and row.get('geometry_a') is None:return
        step=row['step'] if row else None;name,ok=QInputDialog.getText(self,'Сохранить геометрию в проект','Название геометрии:',text=self.summary.get('molecule','Молекула')+(' · шаг '+str(step) if step is not None else ' · оптимизация'))
        if not ok or not name.strip():return
        from fglab_core.molecule_context import transfer_geometry
        store=self.owner.store;folder=self.result['folder'];summary=copy.deepcopy(self.summary);xyz=self.preview.molecule.xyz.copy()
        def save():return transfer_geometry(store,folder,summary,xyz,name.strip(),step=step)
        if hasattr(self.owner,'project_session'):self.owner.project_session.submit('geometry-input',save)
        else:save();self.owner.refresh()
    def export_csv(self):
        path,_=QFileDialog.getSaveFileName(self,'CSV','optimization.csv','CSV (*.csv)')
        if path:
            keys=['step','energy_hartree','energy_change_hartree','max_gradient_au','rms_gradient_au','max_displacement_bohr','rms_displacement_bohr']
            with open(path,'w',newline='',encoding='utf8') as stream:w=csv.DictWriter(stream,keys,extrasaction='ignore');w.writeheader();w.writerows(self.rows)
    def export_png(self):
        path,_=QFileDialog.getSaveFileName(self,'PNG','optimization.png','PNG (*.png)')
        if path:self.canvas.draw();self.figure.savefig(path,dpi=200,bbox_inches='tight')
    def export_xyz(self):
        if self.selected is None or self.rows[self.selected].get('geometry_a') is None:return
        path,_=QFileDialog.getSaveFileName(self,'XYZ шага','step.xyz','XYZ (*.xyz)')
        if path:
            from fglab_core.docking import write_xyz
            write_xyz(path,self.summary['elements'],self.rows[self.selected]['geometry_a'],'ORCA evaluated optimization step')
    def closeEvent(self,event):self.preview.selected=[];super().closeEvent(event)
    def dispose(self):self.preview.release_renderer();self.preview.worker.close();self.preview.timer.stop()


class NumericDialog(QDialog):
    def __init__(self,owner,rows):
        super().__init__(owner);self.setWindowTitle('Прочие свойства');self.resize(850,420);layout=QVBoxLayout(self)
        from .table import CopyableCellTable
        self.table=CopyableCellTable();self.model=SnapshotTable(('Свойство','Значение','Единица','Уровень теории','Расчёт'),self);self.model.bind_snapshot(range(len(rows)),rows);self.table.setModel(self.model);self.table.horizontalHeader().setStretchLastSection(True);self.table.resizeColumnsToContents();layout.addWidget(self.table)
        export=QPushButton('CSV');export.clicked.connect(self.export);layout.insertWidget(0,export,0,Qt.AlignmentFlag.AlignRight)
        self.table.setAlternatingRowColors(True);self.table.verticalHeader().hide()
        self.table.setToolTip('Выделите ячейки; Ctrl+C копирует выделенные значения.')
        studio.root_layout(self,layout);studio.apply(self,owner.preferences)
    def export(self):
        file,_=QFileDialog.getSaveFileName(self,'CSV','properties.csv','CSV (*.csv)')
        if file:
            with open(file,'w',newline='',encoding='utf-8-sig') as stream:
                w=csv.writer(stream);w.writerow(['property','value','unit','theory','calculation']);w.writerows(self.model.rows)
