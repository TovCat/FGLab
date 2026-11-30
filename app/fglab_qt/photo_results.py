"""Qt native SOC and excited-optimization result presentations."""
import csv,json
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QTabWidget,QTextBrowser,
    QLabel,QPushButton,QComboBox,QSplitter,QFileDialog,QAbstractItemView)
from matplotlib.figure import Figure
from .atom_table import ClearableTable
from .table import SnapshotTable
from .plots import ScientificCanvas
from .molecular_viewport import MolecularViewport


class ResultTable(SnapshotTable):
    def data(self,index,role=Qt.ItemDataRole.DisplayRole):
        if role==Qt.ItemDataRole.BackgroundRole and index.row() in getattr(self,'highlight_rows',set()):return QColor('#dcefed')
        return super().data(index,role)

def table(parent,headers,rows):
    view=ClearableTable();model=ResultTable(headers,parent=view);view.setModel(model);view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows);view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection);model.bind_snapshot(list(range(len(rows))),rows);parent.layout().addWidget(view,1);view.resizeColumnsToContents();return view,model

def save_plot(parent,figure,name):
    path=QFileDialog.getSaveFileName(parent,'Экспорт графика',name+'.png','PNG (*.png);;SVG (*.svg)')[0]
    if path:figure.savefig(path,dpi=200,bbox_inches='tight')

from . import molecule_result_studio as studio

class SOCPanel(QWidget):
    def __init__(self,owner,summary,*,molecule_studio=False):
        super().__init__(owner);self.data=summary['soc'];root=QVBoxLayout(self);book=QTabWidget();root.addWidget(book,1);matrix=QWidget();QVBoxLayout(matrix);states=QTextBrowser();book.addTab(matrix,'S–T взаимодействия');book.addTab(states,'SOC-переходы / состав');self.figure=Figure(figsize=(6,4));ax=self.figure.add_subplot();rows=self.data['couplings']
        if rows:
            ss=sorted({r['singlet'] for r in rows});ts=sorted({r['triplet'] for r in rows});a=np.full((len(ts),len(ss)),np.nan)
            for r in rows:a[ts.index(r['triplet']),ss.index(r['singlet'])]=r['norm_cm1']
            image=ax.imshow(a,aspect='auto',origin='lower',cmap='viridis');self.figure.colorbar(image,ax=ax,label='|SOCME|, cm⁻¹');ax.set(xticks=range(len(ss)),xticklabels=['S'+str(i) for i in ss],yticks=range(len(ts)),yticklabels=['T'+str(i) for i in ts])
        else:ax.text(.5,.5,'Матрица не напечатана в исходном ORCA output',ha='center',transform=ax.transAxes)
        self.canvas=ScientificCanvas(self.figure,self);matrix.layout().addWidget(self.canvas,1);text='Native SOC transitions (энергии eV, fosc length)\n'
        for r in self.data['transitions']:text+=f"{r['index']:4d}  {r['energy_ev']:.8f}  {r['oscillator_strength']:.10g}  <mult> {r['average_multiplicity'] if r['average_multiplicity'] is not None else '—'}\n"
        text+='\nСостав состояний из ORCA:\n'+'\n'.join(r['native_line'] for r in self.data['composition_native']) if self.data['composition_native'] else '\nСостав не напечатан ORCA; коэффициенты не восстанавливаются из интенсивностей.';states.setPlainText(text);bar=QHBoxLayout()
        note=QLabel('SOCME — матричный элемент; не константа ISC.')
        if not molecule_studio:bar.addWidget(note,1)
        exports=[('PNG / SVG',lambda:save_plot(self,self.figure,'soc')),('JSON',self.export)]
        if molecule_studio:
            bar.addStretch();bar.addWidget(studio.export_commands(self,exports))
            root.insertWidget(0,studio.wrap(bar));root.addWidget(note)
            note.setWordWrap(True);note.setProperty('resultWarning',True)
            studio.format_readonly(states);studio.root_layout(self,root);studio.apply(self,owner.preferences)
        else:
            for title,call in exports:
                b=QPushButton(title);b.clicked.connect(call);bar.addWidget(b)
            root.addLayout(bar)
    def export(self):
        path=QFileDialog.getSaveFileName(self,'SOC JSON','soc.json','JSON (*.json)')[0]
        if path:Path(path).write_text(json.dumps(self.data,ensure_ascii=False,indent=2),encoding='utf8')
    def idle(self):return True
    def shutdown(self):pass

class ExcitedOptimizationPanel(QWidget):
    def __init__(self,owner,folder,summary,*,molecule_studio=False):
        super().__init__(owner);self.owner=owner;self.folder=Path(folder);self.summary=summary;self.data=summary['excited_optimization'];self.rows=self.data.get('history',[]);self.selected=None;self.marker=None;self.model_geometry=None
        root=QVBoxLayout(self);book=QTabWidget();root.addWidget(book,1);pages=[]
        for title in ('Геометрия / ход','Энергии / состояния','Координаты'):
            page=QWidget();QVBoxLayout(page);book.addTab(page,title);pages.append(page)
        scene,energies,changes=pages;bar=QHBoxLayout();self.mode=QComboBox();self.mode.addItems(['Исходная']+(['Итоговая','Совмещение'] if 'final_geometry_a' in self.data else []));self.mode.setCurrentText('Итоговая' if 'final_geometry_a' in self.data else 'Исходная');self.mode.currentTextChanged.connect(lambda text:self.geometry());bar.addWidget(self.mode)
        self.transfer_button=QPushButton('Перенести в проект');self.transfer_button.setEnabled(bool(self.data.get('validated_stationary_state')));self.transfer_button.clicked.connect(lambda:self.safe(self.transfer));bar.addWidget(self.transfer_button);bar.addStretch()
        exports=[('XYZ',self.export_xyz),('JSON',self.export_json),('График PNG/SVG',lambda:save_plot(self,self.figure,'excited-history')),('CSV шагов',self.export_history)]
        if molecule_studio:
            self.mode.setAccessibleName('Вариант геометрии');studio.primary(self.transfer_button)
            bar.addWidget(studio.export_commands(self,[(title,lambda f=call:self.safe(f)) for title,call in exports]))
            scene.layout().addWidget(studio.wrap(bar))
        else:
            for title,call in exports:
                b=QPushButton(title);b.clicked.connect(lambda checked=False,f=call:self.safe(f));bar.addWidget(b)
            scene.layout().addLayout(bar)
        split=QSplitter();left=QWidget();QVBoxLayout(left);self.figure=Figure(figsize=(4,3));self.energy_ax,self.gradient_ax=self.figure.subplots(2,1,sharex=True);self.canvas=ScientificCanvas(self.figure,self);left.layout().addWidget(self.canvas,1);self.table,self.model=table(left,('Шаг','Корень','E*, Eh','RMS g'),[(r['step'],r.get('selected_root','—'),self.fmt(r.get('energy_hartree')),self.fmt(r.get('rms_gradient_au'))) for r in self.rows]);self.table.setMaximumHeight(200);self.table.selectionModel().selectionChanged.connect(self.select_step);split.addWidget(left);self.preview=MolecularViewport(preferences=owner.preferences);split.addWidget(self.preview);scene.layout().addWidget(split,1)
        if molecule_studio:
            split.setSizes([580,420]);split.setChildrenCollapsible(False)
            left.layout().setContentsMargins(0,0,0,0)
        x=[r['step'] for r in self.rows];self.energy_ax.plot(x,[r.get('energy_hartree') if r.get('energy_hartree') is not None else np.nan for r in self.rows],'o-',ms=3);self.gradient_ax.plot(x,[r.get('rms_gradient_au') if r.get('rms_gradient_au') is not None else np.nan for r in self.rows],'o-',ms=3);self.energy_ax.set_ylabel('E* / Eh');self.gradient_ax.set(ylabel='RMS g / au',xlabel='Цикл ORCA');self.figure.tight_layout();self.canvas.mpl_connect('button_press_event',self.plot_pick)
        d=self.data;text=[d.get('electronic_state',('S' if d['spin']=='singlet' else 'T')+str(d['requested_root']))+' · '+d.get('status','не завершён'),'Частотная проверка минимума не выполнялась.'];titles={'vertical_absorption_ev':'Вертикальный зазор на исходной геометрии','vertical_reverse_gap_ev':'Вертикальный обратный зазор на итоговой геометрии','adiabatic_electronic_gap_ev':'Адиабатический электронный зазор (без ZPE)','initial_to_final_electronic_difference_ev':'Разность E*(итог) − E₀(исходная); S₀-минимум не подтверждён','excited_relaxation_ev':'Релаксация возбуждённого состояния','stokes_shift_ev':'Сдвиг Стокса'}
        for k,title in titles.items():
            if k in d.get('energies',{}):text.append(f'{title}: {d["energies"][k]:.6f} eV')
        if d['spin']=='triplet':text.append('Spin-free T→S зазор не задаёт интенсивность фосфоресценции.')
        text+=d.get('warnings',[]);text+=['Root following: '+json.dumps(d.get('tracking',{}),ensure_ascii=False)];textview=QTextBrowser();textview.setPlainText('\n'.join(text));energies.layout().addWidget(textview)
        rows=[];highlight=set()
        for key,title in [('initial_states','Исходная'),('final_states','Итоговая')]:
            for r in d.get(key,[]):
                if r['spin']==d['spin'] and r['index']==(d['requested_root'] if key=='initial_states' else d.get('tracking',{}).get('final_root')):highlight.add(len(rows))
                rows.append((title,('S' if r['spin']=='singlet' else 'T')+str(r['index']),f"{r['energy_ev']:.6f}",f"{r['oscillator_strength']:.6g}"))
        self.states_table,state_model=table(energies,('Геометрия','Состояние','Зазор, eV','f (spin-free)'),rows);state_model.highlight_rows=highlight
        table(changes,('Координата','Атомы','Начало','Итог','Изменение','Единицы'),[(r['kind'],str(r['atoms']),f"{r['initial']:.5f}",f"{r['final']:.5f}",f"{r['change']:+.5f}",r['unit']) for r in d.get('coordinate_changes',[])]);self.message=QLabel();root.addWidget(self.message);self.geometry()
        if molecule_studio:
            studio.root_layout(self,root);studio.format_readonly(textview);studio.apply(self,owner.preferences)
    @staticmethod
    def fmt(value):return '—' if value is None else f'{value:.8g}'
    def safe(self,call):
        try:call()
        except (ValueError,KeyError,OSError) as error:self.message.setText(str(error))
    def geometry(self,xyz=None):
        from fglab_core.docking import find_bonds
        from geometry_editor.model import Molecule
        d=self.data;elements=d['elements'];initial=np.asarray(d['initial_geometry_a']);final=np.asarray(d.get('final_geometry_a',initial));self.preview.atom_colors=None
        if xyz is not None:points=np.asarray(xyz);bonds=find_bonds(elements,points)
        elif self.mode.currentText()=='Совмещение':
            ac=final-final.mean(0);bc=initial-initial.mean(0);u,_,v=np.linalg.svd(ac.T@bc);rotation=u@np.diag([1,1,np.linalg.det(u@v)])@v;aligned=ac@rotation+initial.mean(0);n=len(elements);bonds=np.vstack([find_bonds(elements,initial),find_bonds(elements,aligned)+n]);points=np.vstack([initial,aligned]);elements=elements*2;self.preview.atom_colors=['#4485b85c']*n+['#d77c34d9']*n
        else:points=initial if self.mode.currentText()=='Исходная' else final;bonds=find_bonds(elements,points)
        m=Molecule()
        for e,p in zip(elements,points):m.add_atom(e,p)
        ids=m.ids
        for a,b in bonds:m.set_bond(ids[int(a)],ids[int(b)],1)
        self.model_geometry=m;self.preview.bind(m,fit=self.preview.frame_revision==0)
    def select_step(self,*args):
        rows=self.table.selectionModel().selectedRows();self.selected=rows[0].row() if rows else None
        if self.marker is not None:self.marker.remove();self.marker=None
        if self.selected is not None:
            row=self.rows[self.selected]
            if row.get('geometry_a') is not None:self.geometry(row['geometry_a'])
            self.marker=self.energy_ax.axvline(row['step'],color='#d25c43')
        self.canvas.draw_idle()
    def plot_pick(self,event):
        if self.table.selectionModel().hasSelection():self.table.clearSelection();return
        if event.xdata is None or not self.rows or event.inaxes not in (self.energy_ax,self.gradient_ax):self.table.clearSelection();return
        self.table.selectRow(min(range(len(self.rows)),key=lambda i:abs(self.rows[i]['step']-event.xdata)))
    def transfer(self):
        from fglab_core.molecule_context import transfer_optimized
        file=transfer_optimized(self.owner.store,self.folder,self.summary);self.owner.refresh_catalog();self.owner.changed.emit();self.message.setText(file.name)
    def export_xyz(self):
        path=QFileDialog.getSaveFileName(self,'XYZ',self.data.get('electronic_state','excited')+'.xyz','XYZ (*.xyz)')[0]
        if path:
            from fglab_core.docking import write_xyz
            write_xyz(path,self.model_geometry.elements,self.model_geometry.xyz,'FGLab excited-state geometry display')
    def export_json(self):
        path=QFileDialog.getSaveFileName(self,'JSON','excited-optimization.json','JSON (*.json)')[0]
        if path:Path(path).write_text(json.dumps(self.data,ensure_ascii=False,indent=2),encoding='utf8')
    def export_history(self):
        path=QFileDialog.getSaveFileName(self,'CSV шагов','excited-history.csv','CSV (*.csv)')[0]
        if path:
            keys=['step','selected_root','energy_hartree','ground_energy_hartree','max_gradient_au','rms_gradient_au','max_displacement_bohr','rms_displacement_bohr']
            with open(path,'w',newline='',encoding='utf8') as file:writer=csv.DictWriter(file,fieldnames=keys,extrasaction='ignore');writer.writeheader();writer.writerows(self.rows)
    def view_state(self):return {'mode':self.mode.currentText(),'limits':[(ax.get_xlim(),ax.get_ylim()) for ax in self.figure.axes]}
    def restore_view_state(self,state):
        self.mode.setCurrentText(state.get('mode',self.mode.currentText()))
        for ax,(xlim,ylim) in zip(self.figure.axes,state.get('limits',[])):ax.set_xlim(xlim);ax.set_ylim(ylim)
        self.canvas.draw_idle()
    def idle(self):return self.preview.idle()
    def shutdown(self):self.preview.worker.close();self.preview.release_renderer()
