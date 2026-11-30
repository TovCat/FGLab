"""Native UV analysis: original molar-absorption kernel, coordinate-only axes."""
import copy
import numpy as np
from PySide6.QtWidgets import QLabel,QCheckBox,QScrollArea
from .spectrum import SpectrumPanel
from .table import SnapshotTable

def uv_data(states,values):
    from fglab_core.uv_spectrum import curve,coordinates
    for lo,hi in [('xmin','xmax'),('ymin','ymax')]:
        a=float(values[lo]) if values[lo].strip() else None;b=float(values[hi]) if values[hi].strip() else None
        if any(v is not None and not np.isfinite(v) for v in (a,b)) or a is not None and b is not None and a>=b:raise ValueError('Пределы осей должны быть конечными и возрастать.')
    x,y=curve(states,float(values['width']),values['unit'],values['normalized'])
    poles=coordinates([s['energy_ev'] for s in states],'eV',values['unit'])
    strength=[s['oscillator_strength'] if s['spin'] in ('singlet','soc') or s.get('printed_oscillator_strength') else 0. for s in states]
    return {'curve':(x,y),'sticks':[[(a,0),(a,b)] for a,b in zip(poles,strength)],'values':values,'fmax':max(strength,default=0)}

class UVSpectrumPanel(SpectrumPanel):
    def __init__(self,parent=None):
        self.manual_bounds=set()
        super().__init__(parent,group_bounds=True)
        for key,field in self.bounds.items():
            field.textEdited.connect(lambda value,k=key:self.manual_bounds.add(k) if value.strip() else self.manual_bounds.discard(k))
        for label in self.findChildren(QLabel):
            if label.text()=='FWHM, см⁻¹':label.setText('FWHM, эВ')
        self.show_sticks.setText('Переходы');self.show_sticks.setToolTip('Показать силы осцилляторов на отдельной правой шкале.')
        self.unit.setToolTip('Изменить координату X без пересчёта молярного коэффициента поглощения.')
        self.normalized=QCheckBox('Нормировать');self.normalized.setToolTip('Разделить интенсивность на максимальное значение.')
        self.findChild(QScrollArea).widget().layout().itemAt(0).layout().insertWidget(4,self.normalized)
        self.normalized.toggled.connect(self.schedule)
        self.plot.mpl_connect('draw_event',self.sync_visible_bounds)
        self.model=SnapshotTable(('№','Энергия · эВ','Сила осциллятора','Спин'),self.table);self.table.setModel(self.model);self.table.selectionModel().selectionChanged.connect(self.mode_selected)
        self.sticks.remove();self.stick_axis=self.axis.twinx();self.stick_axis.set_ylabel('f');self.sticks=self.stick_axis.vlines([],[],[],color='#c95f48',alpha=.6,linewidth=.8);self.stick_axis.set_visible(False)
        self._sync=True;self.fwhm.setText('.15');self.unit.setCurrentText('eV');self.invert_x.setChecked(False);self.invert_y.setChecked(False);self._sync=False
    def values(self):
        return {**super().values(),**{k:'' for k in self.bounds if k not in self.manual_bounds},'normalized':self.normalized.isChecked() if hasattr(self,'normalized') else False}
    def reset_bounds(self):
        self.manual_bounds.clear();super().reset_bounds()
    def bind(self,states,curve=None,identity=None):
        self.manual_bounds.clear()
        self.worker.switch_project();self.timer.stop();self._sync=True;self.source=copy.deepcopy(states) if states else None;self.identity=identity;self.current=None
        self.fwhm.setText('.15');self.unit.setCurrentText('eV');self.invert_x.setChecked(False);self.invert_y.setChecked(False);self.normalized.setChecked(False);self.show_sticks.setChecked(False)
        for field in self.bounds.values():field.clear()
        rows=tuple((i+1,f"{s['energy_ev']:.4f}",f"{s['oscillator_strength']:.6g}",s['spin']) for i,s in enumerate(states or []));self.model.bind_snapshot(tuple(range(len(rows))),rows);self._sync=False
        self.line.set_data([],[]);self.sticks.set_segments([]);self.marker.set_visible(False);self.plot.invalidate_frame();self._enable_exports(False)
        if states:self.schedule()
    def clear(self):
        super().clear()
        if hasattr(self,'stick_axis'):self.stick_axis.set_visible(False)

    def request(self):
        if not self.source:return
        states=copy.deepcopy(self.source);values=self.values();identity=self.identity
        self.worker.submit(lambda cancel:dict(uv_data(states,values),identity=identity))
    def apply(self,data):
        super().apply(data)
        if data['identity']!=self.identity:return
        self.axis.set(title='УФ-спектр',ylabel='Нормированная интенсивность' if data['values']['normalized'] else 'ε, л моль⁻¹ см⁻¹')
        self.sync_visible_bounds()
        self.stick_axis.set_ylim(0,max(data.get('fmax',0)*1.1,1e-6));self.stick_axis.set_visible(data['values']['sticks']);self.plot.invalidate_frame();self.plot.draw_idle()
    def sync_visible_bounds(self,event=None):
        if not self.current or self._sync:return
        for k,v in zip(('xmin','xmax','ymin','ymax'),[*sorted(self.axis.get_xlim()),*sorted(self.axis.get_ylim())]):
            field=self.bounds[k]
            if not field.hasFocus() or k not in self.manual_bounds:
                text=format(v,'.10g')
                if field.text()!=text:field.setText(text)
    def mode_selected(self,*args):
        if self._sync:return
        rows=self.table.selectionModel().selectedRows();index=rows[0].row() if len(rows)==1 else None
        visible=index is not None and self.current is not None and self.source is not None
        self.marker.set_visible(visible)
        if visible:
            from fglab_core.uv_spectrum import coordinates
            x=float(coordinates([self.source[index]['energy_ev']],'eV',self.current['values']['unit'])[0]);self.marker.set_xdata([x,x])
        self.plot.invalidate_frame();self.plot.draw_idle()
    def pick_mode(self,event):
        if self.table.selectionModel().hasSelection():self.table.clearSelection();return
        if event.inaxes not in (self.axis,self.stick_axis) or event.xdata is None or not self.source or not self.current:return
        from fglab_core.uv_spectrum import coordinates
        x=coordinates([s['energy_ev'] for s in self.source],'eV',self.current['values']['unit']);index=int(np.argmin(abs(x-event.xdata)))
        if abs(x[index]-event.xdata)<=abs(np.diff(self.axis.get_xlim())[0])*.03:self.table.selectRow(index)
    def export(self,kind):
        from PySide6.QtWidgets import QFileDialog
        if self.current is None:return
        path,_=QFileDialog.getSaveFileName(self,'Сохранить УФ-спектр','uv-spectrum.'+kind,kind.upper()+' (*.'+kind+')')
        if path:self.export_to(path,kind)
