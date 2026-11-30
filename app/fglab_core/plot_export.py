"""Independent Matplotlib figure editing; SVG is rendered from original artists."""
from copy import deepcopy
import threading
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from PIL import Image

RENDER_LOCK=threading.RLock()

def axes(figure):return [a for a in figure.axes if not hasattr(a,'_colorbar')]
def mappables(figure):
    result=[]
    for a in axes(figure):
        for obj in list(a.images)+list(a.collections):
            if hasattr(obj,'get_array') and obj.get_array() is not None and np.size(obj.get_array()):result.append(obj)
    return result

def axis_options(a):
    legend=a.get_legend();texts=legend.get_texts() if legend else []
    return {'xlabel':a.xaxis.label.get_size(),'ylabel':a.yaxis.label.get_size(),'ticks':a.xaxis.get_ticklabels()[0].get_size() if a.xaxis.get_ticklabels() else 10.,'title':a.title.get_size(),'legend':texts[0].get_size() if texts else 10.,'linewidth':next(iter(a.spines.values())).get_linewidth(),'xmin':a.get_xlim()[0],'xmax':a.get_xlim()[1],'ymin':a.get_ylim()[0],'ymax':a.get_ylim()[1],'xscale':a.get_xscale(),'yscale':a.get_yscale(),'auto':False,'original_ticks':True,'xstep':0.,'ystep':0.,'minor':0,'format':'Исходный'}

def map_options(m):
    return {'minimum':m.norm.vmin,'maximum':m.norm.vmax,'normalization':'Исходное','auto':False,'step':0.,'format':'Исходный'}

def valid_number(value,name):
    number=float(str(value).replace(',','.'))
    if not np.isfinite(number):raise ValueError(name+': требуется конечное число.')
    return number


@dataclass(frozen=True)
class Publication:
    width_mm: float
    height_mm: float
    dpi: int
    crop: bool = False
    margin_mm: float = 0.
    transparent: bool = False

    def __post_init__(self):
        if (not 5 <= self.width_mm <= 1000 or not 5 <= self.height_mm <= 1000 or
                not 36 <= self.dpi <= 1200 or not 0 <= self.margin_mm <= 50):
            raise ValueError('Допустимо 5–1000 мм, 36–1200 DPI и поле 0–50 мм.')
        if np.prod(self.pixels, dtype=np.int64) > 64_000_000:
            raise ValueError('Размер изображения превышает 64 млн пикселей.')

    @property
    def pixels(self):
        margin = 2*self.margin_mm if self.crop else 0
        return tuple(round((value+margin)*self.dpi/25.4) for value in (self.width_mm,self.height_mm))



class PlotModel:
    def __init__(self,figure):
        from .geometry_memory import require_memory
        from .plot_memory import figure_bytes
        size=figure_bytes(figure)
        require_memory(size*4,'Копия научного графика')
        self.original=deepcopy(figure);self.size=tuple(np.rint(figure.get_size_inches()*figure.dpi).astype(int));self.dpi=float(figure.dpi);self.axis_defaults=[axis_options(a) for a in axes(self.original)];self.map_defaults=[map_options(m) for m in mappables(self.original)]
        self.state={'axes':deepcopy(self.axis_defaults),'maps':deepcopy(self.map_defaults)}
    def figure(self,state=None):
        from matplotlib.ticker import AutoLocator,AutoMinorLocator,MultipleLocator,LogLocator,ScalarFormatter,StrMethodFormatter
        from matplotlib.colors import Normalize,LogNorm,SymLogNorm,TwoSlopeNorm
        state=state or self.state;f=deepcopy(self.original);f.set_size_inches(self.size[0]/self.dpi,self.size[1]/self.dpi,forward=False)
        for a,base,opts in zip(axes(f),self.axis_defaults,state['axes']):
            for key,obj in [('xlabel',a.xaxis.label),('ylabel',a.yaxis.label),('title',a.title)]:
                if opts[key]!=base[key]:obj.set_fontsize(valid_number(opts[key],key))
            if opts['ticks']!=base['ticks']:a.tick_params(axis='both',labelsize=valid_number(opts['ticks'],'Размер отметок'))
            legend=a.get_legend()
            if legend is not None and opts['legend']!=base['legend']:
                for text in legend.get_texts():text.set_fontsize(valid_number(opts['legend'],'Размер легенды'))
            if opts['linewidth']!=base['linewidth']:
                for spine in a.spines.values():spine.set_linewidth(valid_number(opts['linewidth'],'Толщина осей'))
            if a.name!='rectilinear':continue
            for coord in ('x','y'):
                axis=getattr(a,coord+'axis');scale=opts[coord+'scale']
                if scale!=base[coord+'scale']:getattr(a,'set_'+coord+'scale')(scale)
                if opts['auto']:a.relim();a.autoscale(enable=True,axis=coord)
                else:
                    lo=valid_number(opts[coord+'min'],'Минимум');hi=valid_number(opts[coord+'max'],'Максимум')
                    if lo==hi:raise ValueError('Границы оси должны различаться.')
                    if scale=='log' and min(lo,hi)<=0:raise ValueError('Логарифмическая ось требует положительных границ.')
                    getattr(a,'set_'+coord+'lim')(lo,hi)
                if not opts['original_ticks']:
                    step=valid_number(opts[coord+'step'],'Шаг делений');minor=int(opts['minor'])
                    if not 0<=minor<=30:raise ValueError('Промежуточных делений: 0–30.')
                    if scale=='log':
                        if step not in (0.,) and step<=1:raise ValueError('База логарифма >1.')
                        axis.set_major_locator(LogLocator(base=step or 10))
                        if minor:axis.set_minor_locator(LogLocator(base=step or 10,subs=np.linspace(1,step or 10,minor+2)[1:-1]))
                    else:
                        bounds=getattr(a,'get_'+coord+'lim')()
                        if step<0 or step and abs(bounds[1]-bounds[0])/step>2000:raise ValueError('Слишком много делений оси; увеличьте шаг.')
                        axis.set_major_locator(MultipleLocator(step) if step else AutoLocator());axis.set_minor_locator(AutoMinorLocator(minor+1) if minor else __import__('matplotlib.ticker',fromlist=['NullLocator']).NullLocator())
                if opts['format']!='Исходный':
                    fmt=opts['format'];format(1.2345,fmt);axis.set_major_formatter(StrMethodFormatter('{x:'+fmt+'}'))
        for m,base,opts in zip(mappables(f),self.map_defaults,state['maps']):
            if opts==base:continue
            a=np.ma.asarray(m.get_array());values=a.compressed() if np.ma.isMaskedArray(a) else a.ravel();values=values[np.isfinite(values)]
            lo=float(np.min(values)) if opts['auto'] and values.size else valid_number(opts['minimum'],'Минимум шкалы');hi=float(np.max(values)) if opts['auto'] and values.size else valid_number(opts['maximum'],'Максимум шкалы')
            if not lo<hi:raise ValueError('Минимум цветовой шкалы должен быть меньше максимума.')
            kind=opts['normalization']
            if kind=='Логарифм':
                if lo<=0:raise ValueError('Логарифмическая цветовая шкала требует минимум >0.')
                m.set_norm(LogNorm(lo,hi))
            elif kind=='SymLog':m.set_norm(SymLogNorm(max(abs(lo),abs(hi))*1e-3,vmin=lo,vmax=hi))
            elif kind=='Двухсторонняя':
                if not lo<0<hi:raise ValueError('Двухсторонняя шкала должна содержать ноль.')
                m.set_norm(TwoSlopeNorm(0,lo,hi))
            elif kind=='Линейное':m.set_norm(Normalize(lo,hi))
            else:m.set_clim(lo,hi)
            cb=getattr(m,'colorbar',None)
            if cb is not None:
                step=valid_number(opts['step'],'Шаг цветовой шкалы')
                if step:
                    if step<0 or (hi-lo)/step>2000:raise ValueError('Слишком много отметок цветовой шкалы.')
                    cb.locator=MultipleLocator(step)
                if opts['format']!='Исходный':format(1.234,opts['format']);cb.formatter=StrMethodFormatter('{x:'+opts['format']+'}')
                cb.update_ticks()
        return f
    def preview(self,state):
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        with RENDER_LOCK:
            f=self.figure(state);canvas=FigureCanvasAgg(f);canvas.draw();return Image.fromarray(np.asarray(canvas.buffer_rgba()).copy())
    def save(self,path,state,scale=1,*,publication=None,format=None):
        from matplotlib import rc_context
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from .geometry_memory import require_memory
        pixels = publication.pixels if publication else tuple(i*int(scale) for i in self.size)
        require_memory(pixels[0]*pixels[1]*12,'Экспорт научного графика')
        ext = format or Path(path).suffix.lower().lstrip('.')
        if ext not in ('png','svg','pdf','tif','tiff'):
            raise ValueError('Поддерживаются PNG, SVG, PDF и TIFF.')
        with RENDER_LOCK:
            f=self.figure(state)
            FigureCanvasAgg(f)
            # Figure deepcopy restores _original_dpi. The copied transform
            # can still contain the on-screen DPI from the Qt layout.
            f.dpi_scale_trans.clear().scale(f.dpi)
            dpi = self.dpi*int(scale)
            output = {}
            if publication is not None:
                f.set_size_inches(publication.width_mm/25.4,publication.height_mm/25.4,forward=False)
                dpi = publication.dpi
                output['transparent'] = publication.transparent
                if publication.crop:
                    output.update(bbox_inches='tight',pad_inches=publication.margin_mm/25.4)
            if ext in ('svg','pdf'):
                # Scalar images have original numeric arrays; render cells as
                # vector quadrilaterals. Never reverse-engineer PNG pixels.
                for a in axes(f):
                    for image in list(a.images):
                        array=np.ma.asarray(image.get_array())
                        if array.ndim!=2:continue
                        x0,x1,y0,y1=image.get_extent();data=array[::-1] if image.origin=='upper' else array
                        mesh=a.pcolormesh(np.linspace(x0,x1,array.shape[1]+1),np.linspace(y0,y1,array.shape[0]+1),data,cmap=image.cmap,norm=image.norm,alpha=image.get_alpha(),shading='flat',zorder=image.get_zorder());mesh.set_rasterized(False);image.set_visible(False)
                    for artist in a.get_children():
                        if hasattr(artist,'set_rasterized'):artist.set_rasterized(False)
                for a in f.axes:
                    for artist in a.collections:artist.set_rasterized(False)
                with rc_context({'svg.fonttype':'none','pdf.fonttype':42}):
                    f.savefig(path,format=ext,dpi=dpi,**output)
            else:
                if not output.get('transparent'):
                    output['facecolor'] = f.get_facecolor()
                f.savefig(path,format='tiff' if ext in ('tif','tiff') else 'png',dpi=dpi,**output)
