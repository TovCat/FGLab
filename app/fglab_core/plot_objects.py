"""Serializable graph overlays in layer coordinates."""
from uuid import uuid4
import math

from .plot_document import PlotObject

DECORATIONS = ('shape','picture')
NAMES={'text':'Надпись','line':'Отрезок','rect':'Прямоугольник','ellipse':'Эллипс','picture':'Изображение','arrow':'Стрелка'}


def create_overlay(document,layer,kind,point,end=None,*,image=None,transform='axes'):
    owner = 'page' if kind=='text' and transform=='figure' else 'layer'
    if document.objects.get(layer) is None or document.objects[layer].kind!=owner:
        raise ValueError('Выберите слой.')
    x,y=map(float,point)
    common=dict(x=x,y=y,visible=True,zorder=8.)
    if kind=='text':
        props=dict(common,text='Надпись',fontsize=14.,fontfamily='DejaVu Sans',fontweight='normal',
                   rotation=0.,color='#1b304d',ha='left',va='center')
        data={'transform':transform}
    elif kind=='picture':
        page=document.objects[document.parent_layer(document.objects[layer])]
        while page.kind!='page':
            page=document.objects[page.parent]
        position=document.objects[layer].properties['position']
        physical_ratio=(page.properties['width']*position[2])/(page.properties['height']*position[3])
        props=dict(common,width=.28,height=.28*image.shape[0]/image.shape[1]*physical_ratio,
                   alpha=1.,lock_aspect=True)
        data={'pixels':document.array(image)}
    else:
        end=end if end is not None else (x+.2,y+.15)
        dx,dy=(float(end[0])-x,float(end[1])-y)
        if kind not in ('line','arrow'):
            x,y=min(x,x+dx),min(y,y+dy)
            dx,dy=max(abs(dx),.005),max(abs(dy),.005)
        props=dict(common,x=x,y=y,width=dx,height=dy,color='#2367a4',linewidth=1.8,alpha=.88)
        if kind not in ('line','arrow'):props['fill_color']='#83b4e3'
        data={'primitive':'line' if kind=='arrow' else kind}
        if kind=='arrow':
            data['arrow']=True
            props['headsize']=12.
    obj=PlotObject(uuid4().hex,kind if kind in ('text','picture') else 'shape',layer,NAMES[kind],props,data)
    document.changes({obj.id:obj.record()},'Добавление объекта')
    return obj.id


def create_decoration(adapter,obj):
    from matplotlib.lines import Line2D
    from matplotlib.patches import Ellipse, Rectangle, FancyArrowPatch
    from matplotlib.image import AxesImage
    axes=adapter.artists[adapter.document.parent_layer(obj)]
    if obj.kind=='picture':
        artist=AxesImage(axes,transform=axes.transAxes,interpolation='antialiased',origin='upper')
        axes.add_artist(artist)
        pixels=adapter.document.values(obj.data['pixels'])
        if pixels.dtype.name!='uint8' or pixels.ndim!=3 or pixels.shape[-1]!=4 or pixels.size>4*16_000_000:
            raise ValueError('Повреждённое вложенное изображение.')
        artist.set_data(pixels)
    else:
        kind=obj.data['primitive']
        if kind=='line':
            artist=(FancyArrowPatch((0,0),(1,1),arrowstyle='-|>',transform=axes.transAxes)
                    if obj.data.get('arrow') else Line2D([],[],transform=axes.transAxes))
        elif kind=='rect':
            artist=Rectangle((0,0),1,1,transform=axes.transAxes)
        elif kind=='ellipse':
            artist=Ellipse((0,0),1,1,transform=axes.transAxes)
        else:
            raise ValueError('Неизвестная фигура.')
        axes.add_artist(artist)
    adapter.bind(obj,artist)


def style_decoration(artist,obj):
    p=obj.properties
    x,y,w,h=(p[k] for k in ('x','y','width','height'))
    line=obj.data.get('primitive')=='line'
    if not all(math.isfinite(v) for v in (x,y,w,h)) or (not line and min(w,h)<=0):
        raise ValueError('Некорректные положение или размер объекта.')
    if obj.kind=='picture':
        # Set the draw extent without updating the scientific axis limits.
        artist._extent=(x,x+w,y,y+h)
        artist.stale=True
    elif line:
        if obj.data.get('arrow'):
            artist.set_positions((x,y),(x+w,y+h))
            artist.set_mutation_scale(p.get('headsize',12))
        else:
            artist.set_data((x,x+w),(y,y+h))
        artist.set(color=p['color'],linewidth=p['linewidth'])
    else:
        if obj.data['primitive']=='rect':
            artist.set_bounds(x,y,w,h)
        else:
            artist.set(center=(x+w/2,y+h/2),width=w,height=h)
        artist.set(edgecolor=p['color'],facecolor=p['fill_color'],linewidth=p['linewidth'])
