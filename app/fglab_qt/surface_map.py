"""QtAgg adapter of the unchanged native periodic map plot."""
from .original_surface import OriginalMapPlot
from .wizard_forms import variables
import numpy as np

class SurfaceMapPlot(OriginalMapPlot):
    def __init__(self,owner):
        self.owner=owner;self.figure=owner.figure;self.canvas=owner.plot;self.axis=owner.axis;self._grid_key=None;self.mesh=None;self.colorbar=None;self._cell_lines=None;self.color_axis=None
        # Keep the axes and canvas a consumer obtained before a result opened.
        # Remove only a colorbar left by the previous result.
        for axis in tuple(self.figure.axes):
            if axis is self.axis:continue
            previous=getattr(axis,'_colorbar',None)
            if previous is not None:previous.remove()
            else:self.figure.delaxes(axis)
        self.axis.clear();self.axis.set_aspect('equal',adjustable='box');self.selected=None
        self.marker,=self.axis.plot([],[],marker='o',linestyle='none',markerfacecolor='none',markeredgecolor='#1a2633',markeredgewidth=1.5,zorder=4)
    def ensure_plot(self):pass
    def draw(self):
        self.axis.set_axis_on()
        super().draw()
        xy=getattr(self.owner,'_pending_esp_xy',None)
        if xy is not None and self.current is not None:
            self.owner._pending_esp_xy=None;self.pick(*xy);return
        self.select(self.selected)
    def bind(self):
        o=self.owner
        if getattr(self,'current',None) is not o.current:
            self.selected=None
            if o.current is not None:
                v=np.asarray(o.current[2]);valid=np.isfinite(v)
                self.range_volts=(float(np.min(v,where=valid,initial=np.inf)),float(np.max(v,where=valid,initial=-np.inf))) if valid.any() else None
        self.data=o.data;self.directory=o.folder;self.current=o.current;self.vars=variables(o.map_values);self.cells=self.vars['cells'];self.inside=self.vars['inside_cells']
    def inside_cell(self,x,y):
        if not self.inside.get():return True
        m,n,_,_=self.parameters();u,v=np.linalg.solve(self.data.lattice.T,(x,y))
        return -1e-9<=u<=m+1e-9 and -1e-9<=v<=n+1e-9
    def pick(self,x,y):
        if x is None or y is None or not self.inside_cell(x,y):self.select(None);return
        xs,ys,_=self.current
        if not (xs.min()<=x<=xs.max() and ys.min()<=y<=ys.max()):self.select(None);return
        sample=(int(np.abs(ys-y).argmin()),int(np.abs(xs-x).argmin()))
        self.select(None if sample==self.selected else sample)
    def select(self,sample):
        from fglab_core.models import HARTREE_V
        if sample is not None:
            j,i=sample;xs,ys,values=self.current;x,y,z=xs[i],ys[j],values[j,i]
            if not np.isfinite(z) or not self.inside_cell(x,y):sample=None
        self.selected=sample
        if sample is None:
            self.marker.set_data([],[]);self.owner.esp_readout.setText('Щёлкните по карте, чтобы выбрать отсчёт.')
        else:
            unit=self.vars['units'].get();value=z if unit=='В' else z/HARTREE_V
            self.marker.set_data([x],[y]);self.owner.esp_readout.setText(f'X {x:.3f} Å · Y {y:.3f} Å\nESP {value:.3f} {unit}')
        bounds=getattr(self,'range_volts',None)
        if bounds is not None:
            unit=self.vars['units'].get();scale=1. if unit=='В' else 1/HARTREE_V
            self.owner.esp_readout.setText(self.owner.esp_readout.text()+f'\nДиапазон карты: {bounds[0]*scale:.3g} … {bounds[1]*scale:.3g} {unit}')
        self.canvas.draw_idle()
    def select_extreme(self,minimum):
        xs,ys,values=self.current;valid=np.isfinite(values)
        if self.inside.get():
            m,n,_,_=self.parameters();inverse=np.linalg.inv(self.data.lattice.T)
            u=inverse[0,0]*xs[None,:]+inverse[0,1]*ys[:,None]
            v=inverse[1,0]*xs[None,:]+inverse[1,1]*ys[:,None]
            valid&=(u>=-1e-9)&(u<=m+1e-9)&(v>=-1e-9)&(v<=n+1e-9)
        if not valid.any():self.select(None);return
        search=np.where(valid,values,np.inf if minimum else -np.inf)
        self.select(np.unravel_index(search.argmin() if minimum else search.argmax(),values.shape))
