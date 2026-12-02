"""Qt IR analysis using the existing broadening, conversion and limit rules."""
import copy
from pathlib import Path
import numpy as np
from PySide6.QtCore import Signal,QTimer,Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QBoxLayout,QLabel,QLineEdit,QComboBox,QCheckBox,QPushButton,QFileDialog,QScrollArea
from matplotlib.figure import Figure
from .plots import ScientificCanvas
from .table import SnapshotTable
from .atom_table import ClearableTable
from .workers import LatestWorker

def ir_data(ir,values):
    from fglab_core.spectra import ir_curve,convert_axis
    for low,high in (('xmin','xmax'),('ymin','ymax')):
        a=float(values[low]) if values[low].strip() else None
        b=float(values[high]) if values[high].strip() else None
        if any(v is not None and not np.isfinite(v) for v in (a,b)) or a is not None and b is not None and a>=b:
            raise ValueError('Пределы осей должны быть конечными и возрастать.')
    frequencies=np.asarray(ir['frequencies_cm1'],float)
    intensities=ir.get('intensities_kmmol')
    if intensities is None or not np.any(frequencies>0):
        return {'curve':None,'sticks':[],'values':values}
    x,y=ir_curve(frequencies,intensities,float(values['width']))
    return ir_plot(frequencies,convert_axis(x,y,'cm⁻¹',values['unit']),values)


def ir_plot(frequencies,curve,values):
    from fglab_core.uv_spectrum import coordinates
    sticks=[]
    if curve is not None:
        frequencies=np.asarray(frequencies,float)
        poles=coordinates(frequencies[frequencies>0],'cm⁻¹',values['unit'])
        heights=np.interp(poles,*curve,left=0,right=0)
        sticks=[[(a,0),(a,b)] for a,b in zip(poles,heights)]
    return {'curve':curve,'sticks':sticks,'values':values}



class SpectrumPanel(QWidget):
    changed=Signal()
    failed=Signal(object)
    modeChanged=Signal(object)
    def __init__(self,parent=None,*,group_bounds=False,peak_markers=True):
        super().__init__(parent);self.source=None;self.identity=None;self.current=None;self.revision=0;self._sync=False;self.manual_bounds=set();self._selected_mode=None
        self.worker=LatestWorker(self);self.worker.ready.connect(self.apply);self.worker.failed.connect(self.error)
        self.io=LatestWorker(self);self.io.ready.connect(lambda value:self.status.setText('Сохранено: '+str(value)));self.io.failed.connect(self.error)
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.timeout.connect(self.request)
        root=QVBoxLayout(self);root.setContentsMargins(0,0,0,0);root.setSpacing(4)
        controls=QWidget();top=QVBoxLayout(controls);top.setContentsMargins(0,0,0,0);top.setSpacing(4)
        scroll=QScrollArea();self.control_scroll=scroll;scroll.setWidgetResizable(True);scroll.setFrameShape(QScrollArea.Shape.NoFrame);scroll.setFixedHeight(82)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded);scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);scroll.setWidget(controls);root.addWidget(scroll)
        row=QHBoxLayout();row.addWidget(QLabel('FWHM, см⁻¹'));self.fwhm=QLineEdit('15');self.fwhm.setFixedWidth(60);self.fwhm.setToolTip('Ширина гауссовой линии на половине высоты.');row.addWidget(self.fwhm)
        self.unit=QComboBox();self.unit.addItems(['cm⁻¹','eV','nm']);self.unit.setToolTip('Единицы оси X с сохранением интегральной интенсивности.');row.addWidget(self.unit)
        self.show_sticks=QCheckBox('Линии частот');self.show_sticks.setToolTip('Провести линии от нуля до кривой в точках колебательных частот.');row.addWidget(self.show_sticks);row.addStretch()
        self.exports=[]
        for title,kind in [('PNG','png'),('SVG','svg'),('CSV','csv')]:
            b=QPushButton(title);b.setToolTip('Сохранить текущий спектр: '+title+'.');b.clicked.connect(lambda checked=False,k=kind:self.export(k));row.addWidget(b);self.exports.append(b)
        top.addLayout(row)
        row=QHBoxLayout();self.bounds={};groups={};self.bounds_grouped=group_bounds
        inverted=row
        if group_bounds:
            from PySide6.QtWidgets import QGroupBox
            self.axes_controls=QBoxLayout(QBoxLayout.Direction.LeftToRight)
            self.axes_controls.setSpacing(6)
            boxes=QWidget();row=QHBoxLayout(boxes);row.setContentsMargins(0,0,0,0)
            self.axes_boxes=boxes
            self.axes_tools=QWidget();inverted=QHBoxLayout(self.axes_tools);inverted.setContentsMargins(0,0,0,0)
            self.axes_controls.addWidget(boxes,1);self.axes_controls.addWidget(self.axes_tools)
            for axis_name in ('x','y'):
                box=QGroupBox('Ось '+axis_name.upper());line=QHBoxLayout(box);line.setContentsMargins(6,10,6,3)
                groups[axis_name]=line;row.addWidget(box,1)
        for key,title in [('xmin','X от'),('xmax','до'),('ymin','Y от'),('ymax','до')]:
            line=groups.get(key[0],row)
            line.addWidget(QLabel(('от' if key.endswith('min') else 'до') if groups else title))
            field=QLineEdit();field.setMaximumWidth(89)
            if group_bounds:field.setMinimumWidth(74)
            field.setToolTip('Пустое поле оставляет автоматический предел оси.');self.bounds[key]=field;line.addWidget(field)
            field.textEdited.connect(lambda text,k=key:self.edit_bound(k,text))
            field.editingFinished.connect(self.sync_visible_bounds)
        self.invert_x=QCheckBox('Обратить X');self.invert_x.setChecked(True);self.invert_x.setToolTip('Отобразить ось X в обратном направлении.')
        self.invert_y=QCheckBox('Обратить Y');self.invert_y.setChecked(True);self.invert_y.setToolTip('Отобразить ось Y в обратном направлении.')
        inverted.addWidget(self.invert_x);inverted.addWidget(self.invert_y)
        reset=QPushButton('Авто');reset.setToolTip('Сбросить пределы обеих осей.');reset.clicked.connect(self.reset_bounds);inverted.addWidget(reset)
        top.addLayout(self.axes_controls if group_bounds else row)
        self._studio=False
        self.figure=Figure(figsize=(8,4),dpi=100,layout='constrained' if group_bounds else None);self.axis=self.figure.add_subplot()
        self.line,=self.axis.plot([],[],color='#176e79')
        if peak_markers:self.marker,=self.axis.plot([],[],color='#a84836',alpha=.78,visible=False)
        else:self.marker=self.axis.axvline(0,color='#c95f48',alpha=.6,visible=False)
        self.sticks=self.axis.vlines([],[],[],color='#c95f48',alpha=.6,linewidth=.8)
        self.plot=ScientificCanvas(self.figure);root.addWidget(self.plot,1)
        self.table=ClearableTable();self.table.setMaximumHeight(140);self.table.setToolTip('Частоты колебаний; повторный клик снимает выбор моды.')
        self.model=SnapshotTable(('№','Частота · см⁻¹','Интенсивность · км/моль','Мода'),self.table);self.table.setModel(self.model)
        self.table.setSelectionBehavior(self.table.SelectionBehavior.SelectRows);self.table.setSelectionMode(self.table.SelectionMode.SingleSelection)
        self.table.verticalHeader().hide();self.table.setColumnWidth(0,40);self.table.setColumnWidth(1,130);self.table.setColumnWidth(2,204)
        self.table.horizontalHeader().setStretchLastSection(True);root.addWidget(self.table)
        self.status=QLabel('');root.addWidget(self.status)
        self.table.selectionModel().selectionChanged.connect(self.mode_selected)
        self.cid=self.plot.mpl_connect('button_press_event',self.pick_mode)
        if group_bounds:self.plot.mpl_connect('draw_event',self.sync_visible_bounds)
        self.fwhm.textEdited.connect(self.schedule);self.unit.currentTextChanged.connect(self.unit_changed)
        for control in (self.show_sticks,self.invert_x,self.invert_y):control.toggled.connect(self.schedule)
        self._enable_exports(False)

    def use_molecule_result_studio(self):
        """Called only when the original panel is placed in Molecule's dialog."""
        from . import molecule_result_studio as studio
        self._studio=True
        root=self.layout();scroll=root.itemAt(0).widget()
        rows=scroll.widget().layout()
        toolbar=rows.itemAt(0).layout()
        studio.remove_exports(toolbar,self.exports)
        toolbar.addWidget(studio.export_menu(self,self.exports))
        # Keep both existing rows and their keyboard order, with a local card.
        scroll.setFixedHeight(123 if self.bounds_grouped else 96)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.viewport().setProperty('resultViewport',True)
        scroll.widget().setProperty('resultCard',True)
        rows.setContentsMargins(8,6,8,6);rows.setSpacing(6)
        root.setSpacing(8)
        self.table.setAlternatingRowColors(True)
        self.table.setMaximumHeight(180)
        self.arrange_axes()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.arrange_axes()

    def arrange_axes(self):
        if not hasattr(self,'axes_controls'):return
        width=self.width()
        required=self.axes_boxes.minimumSizeHint().width()+self.axes_tools.minimumSizeHint().width()+30
        compact=width<required
        direction=QBoxLayout.Direction.TopToBottom if compact else QBoxLayout.Direction.LeftToRight
        if self.axes_controls.direction()!=direction:self.axes_controls.setDirection(direction)
        height=(123 if self._studio else 111)+(38 if compact else 0)
        if self.control_scroll.height()!=height:self.control_scroll.setFixedHeight(height)

    def edit_bound(self,key,text):
        if text.strip():self.manual_bounds.add(key)
        else:self.manual_bounds.discard(key)
        self.schedule()

    def sync_visible_bounds(self,event=None):
        if not self.bounds_grouped or not self.current or self._sync:return
        visible=(*sorted(self.axis.get_xlim()),*sorted(self.axis.get_ylim()))
        for (key,field),value in zip(self.bounds.items(),visible):
            if key not in self.manual_bounds:
                if not field.hasFocus():
                    fmt=field.fontMetrics();room=max(27,field.width()-19)
                    for precision in range(9,2,-1):
                        text=format(value,f'.{precision}g')
                        if fmt.horizontalAdvance(text)<=room:break
                    if field.text()!=text:
                        field.setText(text);field.setCursorPosition(0)

    def values(self):
        return {'width':self.fwhm.text(),'unit':self.unit.currentText(),'invert_x':self.invert_x.isChecked(),
            'invert_y':self.invert_y.isChecked(),'sticks':self.show_sticks.isChecked(),**{k:v.text() if not self.bounds_grouped or k in self.manual_bounds else '' for k,v in self.bounds.items()}}
    def _enable_exports(self,state):
        for b in self.exports:b.setEnabled(state)
    def bind(self,ir,curve,identity):
        self.worker.switch_project();self.timer.stop();self.identity=identity;self.source=copy.deepcopy(ir);self.current=None;self._sync=True;self.manual_bounds.clear();self._selected_mode=None
        self.table.clearSelection();self.fwhm.setText('15');self.unit.setCurrentText('cm⁻¹');self.show_sticks.setChecked(False)
        self.invert_x.setChecked(True);self.invert_y.setChecked(True)
        for field in self.bounds.values():field.clear()
        frequencies=ir.get('frequencies_cm1',[]) if ir else [];intensities=ir.get('intensities_kmmol') if ir else None
        rows=tuple((i+1,f'{f:.3f}','—' if intensities is None else f'{intensities[i]:.4f}','мнимая' if f<0 else 'вещественная') for i,f in enumerate(frequencies))
        self.model.bind_snapshot(tuple(range(len(rows))),rows);self._sync=False
        self.apply(dict(ir_plot(frequencies,curve,self.values()),identity=identity))
    def clear(self):
        self.worker.switch_project();self.timer.stop();self.source=None;self.identity=None;self.current=None;self.manual_bounds.clear();self._selected_mode=None
        self.line.set_data([],[]);self.sticks.set_segments([]);self.marker.set_visible(False);self.table.clearSelection();self.model.bind_snapshot((),())
        self.plot.invalidate_frame();self._enable_exports(False)
    def reset_bounds(self):
        self.manual_bounds.clear();self._sync=True
        for field in self.bounds.values():field.clear()
        self._sync=False;self.schedule()
    def unit_changed(self,*args):
        if not self._sync:self.reset_bounds()
    def schedule(self,*args):
        if self._sync or not self.source:return
        self.worker.cancel();self.current=None;self._enable_exports(False);self.status.setText('Подготовка спектра…');self.timer.start(120)
    def request(self):
        if not self.source:return
        ir=copy.deepcopy(self.source);values=self.values();identity=self.identity
        self.worker.submit(lambda cancel:dict(ir_data(ir,values),identity=identity))
    def apply(self,data):
        if data['identity']!=self.identity:return
        from fglab_core.spectra import limits
        self.current=data;curve=data['curve'];values=data['values']
        self.line.set_data(*(curve if curve is not None else ([],[])))
        self.sticks.set_segments(data['sticks']);self.sticks.set_visible(values['sticks']);self.marker.set_visible(False)
        self.axis.set(xlabel=values['unit'],ylabel='Плотность интенсивности',title='ИК-спектр')
        self.axis.relim(visible_only=True);self.axis.autoscale(enable=True);self.axis.set_xlim(sorted(self.axis.get_xlim()));self.axis.set_ylim(sorted(self.axis.get_ylim()))
        limits(self.axis,**{k:values[k] for k in ('xmin','xmax','ymin','ymax','invert_x','invert_y')})
        self.mode_selected();self.sync_visible_bounds();self.revision+=1;self.plot.invalidate_frame();self.plot.draw_idle();self.changed.emit()
        self.status.setText('' if curve is not None else 'В результате нет интенсивностей ИК.')
        self._enable_exports(curve is not None)
    def mode_selected(self,*args):
        if self._sync:return
        rows=self.table.selectionModel().selectedRows()
        selected=rows[0].row() if len(rows)==1 else None
        frequencies=(self.source or {}).get('frequencies_cm1',[])
        curve=self.current['curve'] if self.current else None
        visible=selected is not None and selected<len(frequencies) and frequencies[selected]>0 and curve is not None
        self.marker.set_visible(visible)
        if visible:
            from fglab_core.uv_spectrum import coordinates
            x=float(coordinates([frequencies[selected]],'cm⁻¹',self.current['values']['unit'])[0])
            self.marker.set_data([x,x],[0,float(np.interp(x,*curve,left=0,right=0))])
        self.plot.invalidate_frame();self.plot.draw_idle()
        if self._selected_mode!=selected:
            self._selected_mode=selected;self.modeChanged.emit(selected)
    def pick_mode(self,event):
        if self.table.selectionModel().hasSelection():self.table.clearSelection();return
        if event.inaxes is not self.axis or event.xdata is None or not self.source or not self.current:return
        from fglab_core.uv_spectrum import coordinates
        f=np.asarray(self.source['frequencies_cm1'],float);ids=np.flatnonzero(f>0)
        if not len(ids):return
        x=coordinates(f[ids],'cm⁻¹',self.current['values']['unit']);index=int(np.argmin(abs(x-event.xdata)))
        if abs(x[index]-event.xdata)<=abs(np.diff(self.axis.get_xlim())[0])*.03:self.table.selectRow(int(ids[index]))
    def error(self,error):self.status.setText(str(error));self.failed.emit(error)
    def export(self,kind):
        if not self.current or self.current['curve'] is None:return
        path,_=QFileDialog.getSaveFileName(self,'Сохранить спектр','ir-spectrum.'+kind,kind.upper()+' (*.'+kind+')')
        if path:self.export_to(path,kind)
    def export_to(self,path,kind):
        if not self.current or self.current['curve'] is None:return
        from fglab_core.export_render import atomic_image
        path=Path(path)
        if not path.suffix:path=path.with_suffix('.'+kind)
        if kind=='csv':
            data=np.column_stack(self.current['curve']);header=self.current['values']['unit']+',intensity_density'
            render=lambda p:np.savetxt(p,data,delimiter=',',header=header,comments='',encoding='utf8')
        else:
            from fglab_core.plot_export import PlotModel
            model=PlotModel(self.figure);render=lambda p:model.save(p,model.state,1)
        def write(cancel):atomic_image(path,render,cancel);return str(path)
        self.io.submit(write)
    def idle(self):return self.worker.idle() and self.io.idle() and not self.timer.isActive()
    def shutdown(self):self.timer.stop();self.worker.close();self.io.close()
