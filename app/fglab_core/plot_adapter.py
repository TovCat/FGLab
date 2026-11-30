"""Matplotlib adapter: import once, apply object deltas in place, retain unknowns."""
from copy import copy, deepcopy
import numpy as np
from matplotlib.colors import to_hex,to_rgba,Normalize,LogNorm,SymLogNorm,TwoSlopeNorm
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.transforms import IdentityTransform
from matplotlib.collections import PathCollection,LineCollection,QuadMesh,PolyCollection
from matplotlib.container import BarContainer,ErrorbarContainer
from .plot_document import PlotDocument
from .plot_fields import DASHES
from .plot_objects import DECORATIONS, create_decoration, style_decoration
from .plot_text import AXIS_STYLE, caption_id, styled_text, validate_scripts

PLOTS=('line','scatter','bar','errorbar','map','contour','collection')
def color(x):
    try:return to_hex(x,keep_alpha=True)
    except (ValueError,TypeError):return '#333333'
def number(x,default=1.):return default if x is None else float(x)
def line_style(a):
    return dict(color=color(a.get_color()),linewidth=float(a.get_linewidth()),linestyle=a.get_linestyle(),alpha=number(a.get_alpha()),marker=(a.get_marker() or 'None') if isinstance(a.get_marker(),(str,int)) else 'Исходный',markersize=float(a.get_markersize()),markerfacecolor=color(a.get_markerfacecolor()),markeredgecolor=color(a.get_markeredgecolor()),markeredgewidth=float(a.get_markeredgewidth()),marker_alpha=number(a.get_alpha()),fill=False,fill_alpha=.18,fill_baseline=0.,zorder=float(a.get_zorder()),visible=a.get_visible())
def axis_style(a,c):
    axis=getattr(a,c+'axis');label=axis.label;tick=axis.get_major_ticks()[0];loc=axis.get_major_locator();fmt=axis.get_major_formatter();grid=tick.gridline
    return dict(minimum=float(getattr(a,'get_'+c+'lim')()[0]),maximum=float(getattr(a,'get_'+c+'lim')()[1]),scale=getattr(a,'get_'+c+'scale')(),auto=False,inverted=getattr(a,c+'axis_inverted')(),label=label.get_text(),labelsize=label.get_fontsize(),fontfamily=label.get_fontfamily()[0],fontweight=label.get_fontweight(),fontstyle=label.get_fontstyle(),ticksize=tick.label1.get_fontsize(),tickfamily=tick.label1.get_fontfamily()[0],tickweight=tick.label1.get_fontweight(),tickstyle=tick.label1.get_fontstyle(),rotation=tick.label1.get_rotation(),pad=tick.get_pad(),ticklength=tick.tick1line.get_markersize(),direction=tick._tickdir,step=0.,minor=0,original_ticks=True,format='Исходный',grid=any(t.gridline.get_visible() for t in axis.get_major_ticks()),minor_grid=any(t.gridline.get_visible() for t in axis.get_minor_ticks()),grid_color=color(grid.get_color()),grid_width=grid.get_linewidth(),grid_style=grid.get_linestyle(),color=color(a.spines['bottom' if c=='x' else 'left'].get_edgecolor()),linewidth=a.spines['bottom' if c=='x' else 'left'].get_linewidth(),spine_position='исходное',opposite=a.spines['top' if c=='x' else 'right'].get_visible(),visible=axis.get_visible())

class StudioLine(Line2D):
    """A linked Line2D keeps full scientific values and an optional screen envelope."""
    studio_display=None

    def draw(self,renderer):
        display=self.studio_display
        axes=self.axes
        if (display is None or axes is None or not getattr(axes.figure,'_studio_screen',False)
                or axes.get_xscale()!='linear' or axes.get_yscale()!='linear'):
            return super().draw(renderer)
        x,y=display
        low,high=sorted(axes.get_xlim())
        if high-low < abs(x[-1]-x[0])*.2:
            return super().draw(renderer)
        sampled=copy(self)
        sampled.set_data(x,y)
        return Line2D.draw(sampled,renderer)

    def set_data(self,*args):
        if len(args)==2 and all(type(a) is np.ndarray and not a.flags.writeable for a in args):
            # Only the internally owned immutable buffers can be reused.
            self._xorig,self._yorig=args
            self._invalidx=self._invalidy=self.stale=True
        else:
            super().set_data(*args)


class TextFrame(Rectangle):
    """Selection overlay anchored to the current rendered glyph bounds."""
    def __init__(self,target):
        super().__init__((0,0),0,0,transform=IdentityTransform(),fill=False,
                         edgecolor='#12a6ab',linewidth=1.2,zorder=1000)
        self.target=target
        self._studio_overlay=True

    def draw(self,renderer):
        if self.get_visible() and self.target.get_visible() and self.target.get_text():
            bounds=self.target.get_window_extent(renderer).padded(renderer.points_to_pixels(2.5))
            if np.isfinite(bounds.bounds).all():
                self.set_bounds(*bounds.bounds)
                super().draw(renderer)


class DecorationFrame(Rectangle):
    def __init__(self,target):
        super().__init__((0,0),0,0,transform=IdentityTransform(),fill=False,
                         edgecolor='#12a6ab',linewidth=1.2,zorder=1000)
        self.target=target
        self._studio_overlay=True

    def draw(self,renderer):
        if self.get_visible() and self.target.get_visible():
            bounds=self.target.get_window_extent(renderer)
            if np.isfinite(bounds.bounds).all():
                self.set_bounds(*bounds.padded(3).bounds)
                super().draw(renderer)
                handle=Rectangle((bounds.x1-3,bounds.y1-3),6,6,transform=IdentityTransform(),
                                 facecolor='white',edgecolor='#12a6ab',linewidth=1.2)
                handle.set_figure(self.figure)
                handle.draw(renderer)


class PlotAdapter:
    def __init__(self,figure,document=None,*,copy=True):
        from .geometry_memory import require_memory
        if copy:
            from .plot_memory import figure_bytes
            require_memory(figure_bytes(figure)*6,'Plot Studio document')
        self.figure=deepcopy(figure) if copy else figure;self.document=document or PlotDocument();self.artists={};self.reverse={};self.fills={};self.markers={};self.axis_original={};self.label_layout={};self.title_layout={};self.title_fonts={};self.text_math={};self.selection=[];self.selection_artists=[];self.loading=True
        if copy:
            # Python deepcopy retains builtin list.remove bound to the source
            # list. Colorbar redraws then try to remove a clone from that list.
            # Rebind ownership only on the independent document figure.
            lists=[a._children for a in self.figure.axes]
            lists.extend(getattr(self.figure,k) for k in ('artists','lines','patches','texts','images','legends'))
            for children in lists:
                for artist in children:artist._remove_method=children.remove
        if document is None:self.import_figure();self.document.checkpoint();self.figure.set_layout_engine(None)
        self.document.listeners.append(self.update);self.loading=False
    @staticmethod
    def detached_figure(figure):
        from .geometry_memory import require_memory
        from .plot_memory import figure_bytes
        require_memory(figure_bytes(figure)*6,'Plot Studio document')
        detached=deepcopy(figure)
        # deepcopy can keep list.remove bound to the source artist lists.
        lists=[axes._children for axes in detached.axes]
        lists.extend(getattr(detached,key) for key in ('artists','lines','patches','texts','images','legends'))
        for children in lists:
            for artist in children:artist._remove_method=children.remove
        return detached
    def bind(self,obj,artist):
        self.artists[obj.id]=artist;self.reverse[id(artist)]=obj.id
        if obj.kind=='axis' and not obj.data.get('render_only'):
            axes, coord=artist
            axis=getattr(axes,coord+'axis')
            self.label_layout[obj.id]=(axis.label.get_transform(),axis.label.get_position(),axis._autolabelpos)
            if not axis._autolabelpos and 'label_xy' not in obj.data:
                point=axes.transAxes.inverted().transform(axis.label.get_transform().transform(axis.label.get_position()))
                if np.isfinite(point).all():
                    obj.data['label_xy']=point.tolist()
            self.bind_caption(obj,axis)
        elif obj.kind=='text':
            self.text_math[obj.id]=(artist.get_usetex(),artist.get_parse_math())
        elif obj.kind=='layer':
            self.title_fonts[obj.id]=artist.title.get_fontfamily()
            self.text_math[obj.id]=(artist.title.get_usetex(),artist.title.get_parse_math())
            self.title_layout[obj.id]=(artist.title.get_transform(),artist.title.get_position(),artist._autotitlepos)
            if artist._autotitlepos is False and 'title_xy' not in obj.data:
                point=artist.transAxes.inverted().transform(artist.title.get_transform().transform(artist.title.get_position()))
                if np.isfinite(point).all():
                    obj.data['title_xy']=point.tolist()
        if isinstance(artist,(list,tuple)):
            for a in artist:self.reverse[id(a)]=obj.id
        else:self.reverse[id(artist)]=obj.id
        return obj
    def bind_caption(self, obj, axis):
        label = axis.label
        point = obj.data.get('label_xy')
        coords = point if point is not None else label.get_position()
        props = dict(visible=label.get_visible(), x=float(coords[0]), y=float(coords[1]),
                     color=color(label.get_color()), rotation=label.get_rotation(),
                     ha=label.get_ha(), va=label.get_va(), zorder=label.get_zorder())
        props.update({text:obj.properties[prop] for prop,text in AXIS_STYLE.items()})
        data = {'transform':'axis-label', 'automatic':point is None}
        saved = obj.data.pop('caption', None)
        if saved is not None:
            props.update(saved['properties'])
            source=saved['data']
            if type(source.get('automatic')) is not bool:
                raise ValueError('Некорректный режим положения подписи оси.')
            data['automatic']=source['automatic']
            if 'scripts' in source:
                data['scripts']=source['scripts']
            obj.properties.update({prop:props[text] for prop,text in AXIS_STYLE.items()})
        key=caption_id(obj.id)
        caption=self.document.objects.get(key)
        if caption is None:
            caption=self.document.add('text',obj.id,f"Подпись оси {obj.name}",props,data,key)
        elif saved is not None or caption.parent!=obj.id or caption.data.get('transform')!='axis-label':
            raise ValueError('Повторный ID подписи оси.')
        self.bind(caption,label)

    def apply_text(self, obj, artist):
        p, data = obj.properties, obj.data
        scripts = data.get('scripts', [])
        validate_scripts(p['text'],scripts)
        content = styled_text(p['text'],scripts)
        tex, parse_math = self.text_math[obj.id]
        if scripts or parse_math and not tex:
            self.validate_math(content,artist)
        artist.set_text(content)
        artist.set_usetex(False if scripts else tex)
        artist.set_parse_math(True if scripts else parse_math)
        artist.set(fontsize=p['fontsize'], fontfamily=p['fontfamily'], fontweight=p['fontweight'],
                   fontstyle=p.get('fontstyle','normal'), rotation=p['rotation'],
                   color=p['color'], ha=p.get('ha','left'), va=p.get('va','baseline'))
        if data.get('transform') == 'axis-label':
            axes, coordinate = self.artists[obj.parent]
            axis = getattr(axes,coordinate+'axis')
            if data.get('automatic',True):
                transform,point,axis._autolabelpos=self.label_layout[obj.parent]
                artist.set_transform(transform)
                artist.set_position(point)
            else:
                axis.set_label_coords(p['x'],p['y'],transform=axes.transAxes)
        else:
            artist.set_position((p['x'],p['y']))

    @staticmethod
    def validate_math(content,artist):
        from matplotlib.cbook import is_math_text
        from matplotlib.mathtext import MathTextParser
        for line in content.splitlines():
            if is_math_text(line):
                MathTextParser('path').parse(line,prop=artist.get_fontproperties())

    def import_figure(self):
        d=self.document;f=self.figure;norm_groups={};page=d.add('page',None,'Page',{'width':f.get_figwidth(),'height':f.get_figheight(),'dpi':f.dpi,'background':color(f.get_facecolor()),'visible':True});self.bind(page,f)
        for a in f.axes:
            if hasattr(a,'_colorbar'):continue
            layer=d.add('layer',page.id,a.get_title() or 'Layer '+str(len([o for o in d.objects.values() if o.kind=='layer'])+1),{'visible':a.get_visible(),'background':color(a.get_facecolor()),'title':a.get_title(),'titlesize':a.title.get_fontsize(),'position':list(a.get_position().bounds),'projection':a.name,'patch_visible':a.patch.get_visible()});self.bind(layer,a)
            for coord in ('x','y'):
                siblings=getattr(a,'get_shared_'+coord+'_axes')().get_siblings(a)
                shared=next((o.id for o in d.objects.values() if o.kind=='layer' and o.id!=layer.id and self.artists.get(o.id) in siblings),None)
                if shared:layer.data['share'+coord]=shared
            for coord in ('x','y'):
                node=d.add('axis',layer.id,coord.upper(),axis_style(a,coord),{'coordinate':coord,'linked':False});self.bind(node,(a,coord));axis=getattr(a,coord+'axis');self.axis_original[node.id]=deepcopy((axis.get_major_locator(),axis.get_minor_locator(),axis.get_major_formatter(),axis.get_minor_formatter()))
            used=set()
            for container in a.containers:
                if isinstance(container,ErrorbarContainer):
                    main,caps,bars=container.lines;props=line_style(main) if main is not None else dict(color='#333333',linewidth=1.,alpha=1.,visible=True,zorder=2.)
                    props.update(error_color=color(bars[0].get_colors()[0]) if bars and len(bars[0].get_colors()) else '#333333',error_width=float(bars[0].get_linewidths()[0]) if bars else 1.,capsize=float(caps[0].get_markersize()/2) if caps else 0.)
                    node=d.add('errorbar',layer.id,container.get_label() if not str(container.get_label()).startswith('_') else 'Error bars',props,self.line_data(main) if main is not None else {});self.bind(node,container);used.update(id(x) for x in [main,*caps,*bars]);node.data['errors']=[{'segments':d.array(x.get_segments()),'colors':x.get_colors().tolist(),'linewidths':x.get_linewidths().tolist()} for x in bars];node.data['caps']=[{'x':d.array(x.get_xdata(orig=False)),'y':d.array(x.get_ydata(orig=False)),'marker':x.get_marker()} for x in caps]
                elif isinstance(container,BarContainer):
                    patches=list(container.patches);node=d.add('bar',layer.id,container.get_label() if not str(container.get_label()).startswith('_') else 'Столбцы',{'visible':True,'color':'','edgecolor':'','linewidth':number(patches[0].get_linewidth()),'alpha':1.,'zorder':number(patches[0].get_zorder()),'hatch':''},{'rectangles':[{'bounds':[p.get_x(),p.get_y(),p.get_width(),p.get_height()],'facecolor':color(p.get_facecolor()),'edgecolor':color(p.get_edgecolor()),'linewidth':p.get_linewidth(),'hatch':p.get_hatch()} for p in patches]});self.bind(node,container);used.update(id(x) for x in patches)
            for artist in a.lines:
                if id(artist) in used:continue
                node=d.add('line',layer.id,artist.get_label() if not artist.get_label().startswith('_') else 'Кривая '+str(len(a.lines)),line_style(artist),self.line_data(artist));self.bind(node,artist);used.add(id(artist))
            for artist in list(a.collections)+list(a.images):
                if id(artist) in used:continue
                kind='scatter' if isinstance(artist,PathCollection) else 'map' if artist in a.images or isinstance(artist,QuadMesh) else 'contour' if type(artist).__name__.endswith('ContourSet') else 'collection'
                props={'visible':artist.get_visible(),'alpha':number(artist.get_alpha()),'zorder':float(artist.get_zorder())};data={}
                if kind=='scatter':
                    props.update(color='',edgecolor='',linewidth=float(artist.get_linewidths()[0]) if len(artist.get_linewidths()) else 1.,markersize=float(np.sqrt(artist.get_sizes()[0])) if len(artist.get_sizes()) else 6.,marker='Исходный');data.update(offsets=d.array(artist.get_offsets()),sizes=d.array(artist.get_sizes()),facecolors=d.array(artist.get_facecolors()),edgecolors=d.array(artist.get_edgecolors()),paths=[{'vertices':d.array(p.vertices),'codes':d.array(p.codes) if p.codes is not None else None} for p in artist.get_paths()])
                if kind!='scatter' and hasattr(artist,'get_facecolors'):data.update(facecolors=artist.get_facecolors().tolist(),edgecolors=artist.get_edgecolors().tolist(),linewidths=artist.get_linewidths().tolist())
                if hasattr(artist,'norm'):
                    from .plot_codec import norm_record
                    data['norm_group']=norm_groups.setdefault(id(artist.norm),str(len(norm_groups)));data['norm']=norm_record(artist.norm);data['colormap']={'name':artist.get_cmap().name,'colors':artist.get_cmap()(np.linspace(0,1,artist.get_cmap().N)).tolist()};artist._studio_original_cmap=artist.get_cmap()
                if hasattr(artist,'get_array') and artist.get_array() is not None:
                    data['values']=d.array(artist.get_array());props.update(cmap=artist.get_cmap().name,vmin=number(artist.norm.vmin,0),vmax=number(artist.norm.vmax,1),normalization='Исходное',color_auto=False)
                if artist in a.images:data.update(extent=list(artist.get_extent()),origin=artist.origin,interpolation=artist.get_interpolation(),aspect=a.get_aspect());kind='map'
                elif isinstance(artist,QuadMesh):data['coordinates']=d.array(artist.get_coordinates())
                elif hasattr(artist,'get_paths'):data['paths']=[{'vertices':d.array(p.vertices),'codes':d.array(p.codes) if p.codes is not None else None} for p in artist.get_paths()]
                if kind=='scatter':artist._studio_marker_size=props['markersize']
                node=d.add(kind,layer.id,artist.get_label() if artist.get_label() and not str(artist.get_label()).startswith('_') else {'map':'Карта','scatter':'Точки','contour':'Изолинии','collection':'Коллекция'}[kind],props,data);self.bind(node,artist);used.add(id(artist))
                scales=[ax._colorbar for ax in f.axes if hasattr(ax,'_colorbar') and ax._colorbar.mappable is artist]
                for cb in scales:
                    cbnode=d.add('colorbar',layer.id,'Colorbar',{'visible':cb.ax.get_visible(),'label':cb.ax.get_ylabel() or cb.ax.get_xlabel(),'labelsize':cb.ax.yaxis.label.get_fontsize(),'ticksize':10.,'orientation':cb.orientation,'position':list(cb.ax.get_position().bounds),'step':0.,'format':'Исходный','ticks':'','cmap':props.get('cmap','viridis'),'vmin':props.get('vmin',0),'vmax':props.get('vmax',1),'normalization':'Исходное','color_auto':False},{'mappable':node.id});self.bind(cbnode,cb)
            for text in a.texts:
                if getattr(text,'arrow_patch',None) is not None:
                    self.bind(d.add('unsupported',layer.id,'Annotation',{'visible':text.get_visible(),'zorder':text.get_zorder()},{'class':'Annotation'}),text);continue
                mode='axes' if text.get_transform()==a.transAxes else 'data' if text.get_transform()==a.transData else 'limited'
                node=d.add('text',layer.id,text.get_text() or 'Подпись',{'visible':text.get_visible(),'text':text.get_text(),'x':text.get_position()[0],'y':text.get_position()[1],'fontsize':text.get_fontsize(),'fontfamily':text.get_fontfamily()[0],'fontweight':text.get_fontweight(),'color':color(text.get_color()),'ha':text.get_ha(),'va':text.get_va(),'rotation':text.get_rotation(),'zorder':text.get_zorder()},{'transform':mode});self.bind(node,text);used.add(id(text))
            legend=a.get_legend();legend_labels=[t.get_text() for t in legend.get_texts()] if legend else [];props={'visible':legend is not None,'fontsize':legend.get_texts()[0].get_fontsize() if legend and legend.get_texts() else 10.,'fontfamily':'DejaVu Sans','fontweight':'normal','location':legend._loc if legend else 0,'columns':legend._ncols if legend else 1,'frame':legend.get_frame_on() if legend else True,'facecolor':color(legend.get_frame().get_facecolor()) if legend else '#ffffff','edgecolor':color(legend.get_frame().get_edgecolor()) if legend else '#cccccc','alpha':number(legend.get_frame().get_alpha(),.8) if legend else .8,'borderpad':legend.borderpad if legend else .4,'selected':' '.join(n.id for n in d.objects.values() if n.parent==layer.id and n.kind in PLOTS and n.name in legend_labels) if legend else '','order':'','anchor':''}
            metadata,selected=self.legend_metadata(a,legend);props['selected']=selected
            if legend is not None:
                if metadata.get('anchor_original'):props['anchor']=' '.join(map(str,metadata['anchor_original']))
                if legend.get_texts():props['fontfamily']=legend.get_texts()[0].get_fontfamily()[0];props['fontweight']=legend.get_texts()[0].get_fontweight()
            self.bind(d.add('legend',layer.id,'Легенда',props,metadata),legend)
            for child in a.child_axes:
                coord=getattr(child,'_orientation','x');node=d.add('axis',layer.id,'Связанная '+coord.upper(),axis_style(child,coord),{'coordinate':coord,'linked':True,'transform':self.transform_description(child)});self.bind(node,(child,coord));used.add(id(child))
                transform=node.data['transform']
                if transform['kind']=='reciprocal':
                    factor=transform['factor']
                    def reciprocal(x,k=factor):
                        x=np.asarray(x,float);return np.divide(k,x,out=np.full_like(x,np.inf),where=x!=0)
                    child.set_functions((reciprocal,reciprocal))
                elif transform['kind']=='linear':
                    s,b=transform['slope'],transform['offset'];child.set_functions((lambda x,s=s,b=b:np.asarray(x)*s+b,lambda x,s=s,b=b:(np.asarray(x)-b)/s))
            standard={a.patch,a.title,a._left_title,a._right_title,a.xaxis,a.yaxis,*a.spines.values(),legend,*a.lines,*a.collections,*a.images,*a.texts,*a.child_axes,*[p for c in a.containers if isinstance(c,BarContainer) for p in c.patches]}
            for artist in a.get_children():
                if artist in standard or id(artist) in used:continue
                node=d.add('unsupported',layer.id,type(artist).__name__,{'visible':artist.get_visible(),'zorder':artist.get_zorder()},{'class':type(artist).__name__});self.bind(node,artist);d.warnings.append('Ограниченное редактирование: '+type(artist).__name__)
        for text in f.texts:
            node=d.add('text',page.id,text.get_text() or 'Подпись страницы',{'visible':text.get_visible(),'text':text.get_text(),'x':text.get_position()[0],'y':text.get_position()[1],'fontsize':text.get_fontsize(),'fontfamily':text.get_fontfamily()[0],'fontweight':text.get_fontweight(),'color':color(text.get_color()),'ha':text.get_ha(),'va':text.get_va(),'rotation':text.get_rotation(),'zorder':text.get_zorder()},{'transform':'figure'});self.bind(node,text)
        for legend in f.legends:
            labels=[t.get_text() for t in legend.get_texts()];node=d.add('legend',page.id,'Легенда страницы',{'visible':legend.get_visible(),'fontsize':legend.get_texts()[0].get_fontsize() if labels else 10.,'fontfamily':'DejaVu Sans','fontweight':'normal','location':legend._loc,'columns':legend._ncols,'frame':legend.get_frame_on(),'facecolor':color(legend.get_frame().get_facecolor()),'edgecolor':color(legend.get_frame().get_edgecolor()),'alpha':number(legend.get_frame().get_alpha(),.8),'borderpad':legend.borderpad,'selected':' '.join(o.id for o in d.objects.values() if o.kind in PLOTS and o.name in labels),'order':'','anchor':''});metadata,selected=self.legend_metadata(f,legend);node.data.update(metadata);node.properties['selected']=selected
            if metadata.get('anchor_original'):node.properties['anchor']=' '.join(map(str,metadata['anchor_original']))
            if legend.get_texts():node.properties['fontfamily']=legend.get_texts()[0].get_fontfamily()[0];node.properties['fontweight']=legend.get_texts()[0].get_fontweight()
            self.bind(node,legend)
        for artist in f.artists:self.bind(d.add('unsupported',page.id,type(artist).__name__,{'visible':artist.get_visible(),'zorder':artist.get_zorder()},{'class':type(artist).__name__}),artist)
    def legend_metadata(self,owner,legend):
        if legend is None:return {},''
        texts=[t.get_text() for t in legend.get_texts()]
        if hasattr(owner,'get_legend_handles_labels'):handles,labels=owner.get_legend_handles_labels()
        else:
            entries=[a.get_legend_handles_labels() for a in owner.axes if not hasattr(a,'_colorbar')];handles=[h for hs,ls in entries for h in hs];labels=[l for hs,ls in entries for l in ls]
        ids=[];custom=[]
        for i,text in enumerate(texts):
            h=next((h for h,label in zip(handles,labels) if label==text),handles[i] if len(handles)==len(texts) else None);key=self.reverse.get(id(h))
            if key in self.document.objects and self.document.objects[key].kind in PLOTS:
                node=self.document.objects[key];node.data.setdefault('source_label',node.name);node.name=text;ids.append(key)
            else:
                proxy=legend.legend_handles[i];custom.append({'label':text,'kind':'line' if isinstance(proxy,Line2D) else 'patch','color':color(proxy.get_color()) if isinstance(proxy,Line2D) else color(proxy.get_facecolor()),'linewidth':proxy.get_linewidth(),'linestyle':proxy.get_linestyle(),'marker':proxy.get_marker() if isinstance(proxy,Line2D) else None})
        return {'custom_handles':custom,'anchor_original':list(legend.get_bbox_to_anchor().transformed((owner.transAxes if hasattr(owner,'transAxes') else owner.transFigure).inverted()).bounds) if legend._bbox_to_anchor is not None else None},' '.join(ids+(['__custom__'] if custom else []))
    def line_data(self,line):
        if line is None:return {}
        from matplotlib.markers import MarkerStyle
        marker=MarkerStyle(line.get_marker());path=marker.get_path().transformed(marker.get_transform())
        return {'x':self.document.array(line.get_xdata(orig=False)),'y':self.document.array(line.get_ydata(orig=False)),'original_marker':{'vertices':self.document.array(path.vertices),'codes':self.document.array(path.codes) if path.codes is not None else None},'linestyle':line.get_linestyle(),'dashes':deepcopy(line._unscaled_dash_pattern)}
    def transform_description(self,axis):
        f,g=axis._functions;parent=axis._parent;coord=axis._orientation;bounds=getattr(parent,'get_'+coord+'lim')();x=np.linspace(min(bounds),max(bounds),31);x=x[abs(x)>1e-12]
        try:
            with np.errstate(all='ignore'):y=np.asarray(f(x),float)
            good=np.isfinite(y);x=x[good];y=y[good]
            if len(x)<3:return {'kind':'unsupported'}
            k=float(np.median(x*y))
            if np.allclose(y,k/x,rtol=1e-9,atol=1e-10):return {'kind':'reciprocal','factor':k,'location':axis._loc}
            slope=(y[-1]-y[0])/(x[-1]-x[0]);offset=y[0]-slope*x[0]
            if np.allclose(y,slope*x+offset,rtol=1e-9,atol=1e-10):return {'kind':'linear','slope':float(slope),'offset':float(offset),'location':axis._loc}
        except Exception:pass
        return {'kind':'unsupported','location':axis._loc}
    def make_xy_artist(self,o):
        """Bind a restored/inserted XY object without rebuilding the axes."""
        from matplotlib.path import Path
        d=self.document;v=o.data
        axes=self.artists[d.parent_layer(o)]
        if o.kind=='line':
            artist=StudioLine([],[],label=o.name)
            self.set_linked_line(artist,o)
            axes.add_line(artist)
        else:
            paths=[Path(d.values(q['vertices']),d.values(q['codes']) if q['codes'] else None) for q in v['paths']]
            artist=PathCollection(paths,sizes=d.values(v['sizes']),offsets=d.values(v['offsets']),
                                  offset_transform=axes.transData,facecolors=d.values(v['facecolors']),
                                  edgecolors=d.values(v['edgecolors']))
            from matplotlib.transforms import IdentityTransform
            artist.set_transform(IdentityTransform());axes.add_collection(artist,autolim=False)
            artist._studio_marker_size=float(np.sqrt(artist.get_sizes()[0])) if len(artist.get_sizes()) else 6.
        self.bind(o,artist)

    def set_linked_line(self,artist,o):
        d=self.document
        x,y=(o.data[k] for k in ('x','y'))
        if isinstance(artist,StudioLine) and 'mask' not in x and 'mask' not in y:
            artist.set_data(d.values(x),d.values(y))
            artist.studio_display=d.display_arrays.get((x['array'],y['array']))
        else:
            artist.set_data(d.values(x),d.values(y))

    def update_xy_data(self,o):
        a=self.artists[o.id];d=self.document
        if o.kind=='line':
            x,y=(d.values(o.data[k]) for k in ('x','y'))
            self.set_linked_line(a,o)
            if o.id in self.markers:self.markers[o.id].set_data(x,y)
            if o.id in self.fills:
                fill=self.fills[o.id];baseline=o.properties['fill_baseline']
                if hasattr(fill,'set_data'):fill.set_data(x,y,baseline)
                else:self.apply_line(a,o.properties,o)
        else:
            a.set_offsets(d.values(o.data['offsets']))

    def make_object(self,obj):
        if obj.kind=='layer':
            self.bind(obj,self.figure.add_axes(obj.properties['position']))
        elif obj.kind=='axis':
            self.bind(obj,(self.artists[obj.parent],obj.data['coordinate']))
        elif obj.kind=='text':
            layer=self.artists[self.document.parent_layer(obj)]
            transform=layer.transFigure if obj.data['transform']=='figure' else (
                layer.transAxes if obj.data['transform']=='axes' else layer.transData)
            self.bind(obj,layer.text(0,0,'',transform=transform))
        elif obj.kind in DECORATIONS:
            create_decoration(self,obj)
        elif obj.kind=='legend':
            self.bind(obj,None)
        elif obj.kind in ('line','scatter'):
            self.make_xy_artist(obj)

    def update(self,keys):
        from matplotlib.axes import Axes
        d=self.document
        removed=keys-d.objects.keys()
        legend_changed=False
        for key in sorted(removed,key=lambda k:isinstance(self.artists.get(k),Axes)):
            old=self.artists.pop(key,None)
            if old is not None:
                self.reverse.pop(id(old),None)
                if getattr(old,'_remove_method',None) is not None:
                    old.remove()
                for overlay in (self.markers.pop(key,None),self.fills.pop(key,None)):
                    if overlay is not None:overlay.remove()
                legend_changed |= isinstance(old,(Line2D,PathCollection))
            self.label_layout.pop(key,None)
            self.axis_original.pop(key,None)
            self.title_layout.pop(key,None)
            self.title_fonts.pop(key,None)
            self.text_math.pop(key,None)
        priority={'layer':-3,'axis':-2,'text':-1,'colorbar':1,'legend':2}
        for key in sorted(keys-removed,key=lambda k:(priority.get(d.objects[k].kind,0),k)):
            obj=d.objects[key]
            if key in d.data_only and key in self.artists:
                self.update_xy_data(obj)
                continue
            legend_changed |= obj.kind in PLOTS+('group',)
            if key not in self.artists:self.make_object(obj)
            if key in self.artists:self.apply(obj)
        if legend_changed:
            for obj in d.objects.values():
                if obj.kind=='legend' and obj.id not in keys:self.apply(obj)
        if keys-d.data_only or keys.intersection(d.members(self.selection)):self.highlight(self.selection)

    def apply(self,o):
        a=self.artists[o.id];p=o.properties;d=self.document;kind=o.kind
        if kind=='page':
            a.set_visible(p.get('visible',True))
            if p['width']<=0 or p['height']<=0 or p['dpi']<=0:raise ValueError('Размер страницы и DPI должны быть положительными.')
            a.set_size_inches(p['width'],p['height'],forward=False);a.set_dpi(p['dpi']);a.set_facecolor(p['background']);return
        if kind=='axis':self.apply_axis(o);return
        if kind=='legend':self.apply_legend(o);return
        if kind=='colorbar':self.apply_colorbar(o);return
        if kind=='bar':
            a.set_label(o.name)
            for item in a.patches:
                item.set_visible(p['visible']);item.set_zorder(p['zorder']);item.set_alpha(p['alpha']);item.set_linewidth(p['linewidth']);item.set_hatch(p['hatch'])
                if p['color']:item.set_facecolor(p['color'])
                if p['edgecolor']:item.set_edgecolor(p['edgecolor'])
            return
        if kind=='errorbar':
            main,caps,bars=a.lines
            if main is not None:self.apply_line(main,p,o)
            for item in (*caps,*bars):item.set_visible(p['visible']);item.set_alpha(p['alpha']);item.set_zorder(p['zorder']);item.set_color(p['error_color']);item.set_linewidth(p['error_width'])
            for item in caps:item.set_markersize(2*p['capsize'])
            return
        if kind=='line':self.apply_line(a,p,o);return
        if kind=='layer':
            a.set_visible(p['visible'])
            for child in d.objects.values():
                if d.parent_layer(child)==o.id and (child.kind=='unsupported' or child.data.get('render_only')):
                    target=self.artists.get(child.id)
                    if child.kind=='axis' and target:target=target[0]
                    if target is not None:target.set_visible(p['visible'] and child.properties.get('visible',True))
            a.patch.set_visible(p.get('patch_visible',True));a.set_facecolor(p['background']);a.set_title(p['title'],fontsize=p['titlesize']);a.set_position(p['position'])
            scripts=o.data.get('title_scripts',[])
            if 'title_font' in o.data:a.title.set_fontfamily(o.data['title_font'])
            else:a.title.set_fontfamily(self.title_fonts[o.id])
            tex,parse_math=self.text_math[o.id]
            a.title.set_usetex(False if scripts else tex)
            a.title.set_parse_math(True if scripts else parse_math)
            if scripts:
                validate_scripts(p['title'],scripts)
                content=styled_text(p['title'],scripts)
                self.validate_math(content,a.title)
                a.title.set_text(content)
            elif parse_math and not tex:
                self.validate_math(p['title'],a.title)
            if 'title_xy' in o.data:
                a._autotitlepos=False
                a.title.set_transform(a.transAxes)
                a.title.set_position(o.data['title_xy'])
            else:
                transform,point,a._autotitlepos=self.title_layout[o.id]
                a.title.set_transform(transform)
                a.title.set_position(point)
            return
        a.set_visible(p.get('visible',True));a.set_zorder(p.get('zorder',a.get_zorder()))
        if 'alpha' in p:a.set_alpha(p['alpha'])
        if kind=='text':self.apply_text(o,a)
        if kind in DECORATIONS:style_decoration(a,o)
        if kind=='scatter':
            a.set_label(o.name)
            if p.get('color'):a.set_facecolor(p['color'])
            if p.get('edgecolor'):a.set_edgecolor(p['edgecolor'])
            if p['marker']!='Исходный':
                from matplotlib.markers import MarkerStyle
                marker=MarkerStyle(p['marker']);a.set_paths([marker.get_path().transformed(marker.get_transform())])
            # Original varying sizes are kept until this parameter is edited.
            if getattr(a,'_studio_marker_size',p['markersize'])!=p['markersize']:a.set_sizes([p['markersize']**2]);a._studio_marker_size=p['markersize']
            a.set_linewidth(p['linewidth'])
        if 'cmap' in p:self.apply_map(a,p,o.data.get('norm',{}))
    def apply_line(self,a,p,o):
        d=self.document
        for key in ('color','linewidth','linestyle','alpha','marker','markersize','markerfacecolor','markeredgecolor','markeredgewidth','zorder','visible'):
            if key in p and not (key=='marker' and p[key]=='Исходный'):
                value=(0,DASHES[p[key]]) if key=='linestyle' and p[key] in DASHES else p[key]
                getattr(a,'set_'+key)(value)
        if o.data.get('dashes') and o.data.get('linestyle')==p.get('linestyle'):a.set_linestyle(tuple(o.data['dashes']))
        if p.get('marker')=='Исходный' and o.data.get('original_marker'):
            from matplotlib.path import Path
            m=o.data['original_marker'];a.set_marker(Path(d.values(m['vertices']),d.values(m['codes']) if m['codes'] else None))
        a.set_label(o.name)
        old_marker=self.markers.pop(o.id,None)
        if old_marker is not None:old_marker.remove()
        if p.get('marker') not in (None,'None','none','',' ','Исходный') and p.get('marker_alpha',p['alpha'])!=p['alpha']:
            marker=Line2D(a.get_xdata(orig=False),a.get_ydata(orig=False),transform=a.get_transform(),linestyle='None',marker=p['marker'],markersize=p['markersize'],markerfacecolor=p['markerfacecolor'],markeredgecolor=p['markeredgecolor'],markeredgewidth=p['markeredgewidth'],alpha=p['marker_alpha'],visible=p['visible'],zorder=p['zorder']);a.axes.add_line(marker);a.set_marker('None');self.markers[o.id]=marker
        old=self.fills.pop(o.id,None)
        if old is not None:old.remove()
        if p.get('fill') and 'x' in o.data:
            self.fills[o.id]=a.axes.fill_between(self.document.values(o.data['x']),self.document.values(o.data['y']),p['fill_baseline'],color=p['color'],alpha=p['fill_alpha'],zorder=p['zorder']-.01,visible=p['visible'])
    def apply_map(self,a,p,original_norm=None):
        from matplotlib import colormaps
        from .plot_color_state import make_norm
        original=getattr(a,'_studio_original_cmap',None)
        palette=original if original is not None and original.name==p['cmap'] else colormaps[p['cmap']]
        norm=make_norm(p,original_norm or {})
        # Set the complete norm atomically, before colorbar callbacks can run.
        a.set_norm(norm);a.set_cmap(palette)
    def fit_limits(self):
        """Compute explicit view limits; leave Artists intact until commit."""
        from matplotlib.transforms import Bbox

        axes = [a for a in self.figure.axes if a.name == 'rectilinear']
        old = {a: (a.dataLim.frozen(), a.viewLim.frozen(), a.get_autoscalex_on(),
                   a.get_autoscaley_on(), a.ignore_existing_data_limits) for a in axes}
        excluded = [*self.selection_artists, *self.markers.values(), *self.fills.values()]
        excluded.extend(self.artists[o.id] for o in self.document.objects.values() if o.kind in DECORATIONS)
        excluded.extend(artist for a in axes for artist in a.patches if getattr(artist,'_studio_overlay',False))
        visible = [(artist, artist.get_visible()) for artist in excluded]
        patches = {}
        try:
            for artist, _ in visible:
                artist.set_visible(False)
            for a in axes:
                if not a.get_visible():
                    a.dataLim.set(Bbox.null())
                    continue
                a.relim(visible_only=True)
                for artist in a.collections:
                    if artist.get_visible():
                        bounds = artist.get_datalim(a.transData)
                        a.update_datalim(np.vstack((bounds.get_points(), bounds.minpos)))
            for o in self.document.objects.values():
                if o.kind != 'axis' or o.data.get('linked') or o.data.get('render_only'):
                    continue
                a, c = self.artists[o.id]
                if a not in old or not a.get_visible():
                    continue
                group = getattr(a, 'get_shared_' + c + '_axes')().get_siblings(a)
                coordinate = 0 if c == 'x' else 1
                if not any(np.isfinite(b.dataLim.minpos[coordinate] if o.properties['scale'] == 'log'
                                           else b.dataLim.intervalx[0] if c == 'x'
                                           else b.dataLim.intervaly[0]) for b in group):
                    continue
                getattr(a, 'set_autoscale' + c + '_on')(True)
                a.autoscale_view(scalex=c == 'x', scaley=c == 'y')
                low, high = getattr(a, 'get_' + c + 'lim')()
                patches[o.id] = {'properties': dict(minimum=low, maximum=high, auto=False)}
        finally:
            for a, (data, view, xauto, yauto, ignore) in old.items():
                a.dataLim.set(data)
                a.dataLim._minpos = data.minpos.copy()
                a.viewLim.set(view)
                a.set_autoscalex_on(xauto)
                a.set_autoscaley_on(yauto)
                a.ignore_existing_data_limits = ignore
            for artist, was_visible in visible:
                artist.set_visible(was_visible)
        return patches

    def apply_axis(self,o):
        from matplotlib.ticker import MultipleLocator,AutoLocator,AutoMinorLocator,NullLocator,LogLocator,StrMethodFormatter
        a,c=self.artists[o.id];p=o.properties
        if o.data.get('render_only'):a.set_visible(p['visible'] and self.artists[self.document.parent_layer(o)].get_visible());return
        axis=getattr(a,c+'axis');axis.set_visible(p['visible'])
        if not o.data.get('linked') and a.name=='rectilinear':
            lo,hi=p['minimum'],p['maximum'];scale=p['scale']
            if not np.isfinite([lo,hi]).all() or lo==hi or scale=='log' and min(lo,hi)<=0:raise ValueError('Недопустимые пределы оси.')
            if getattr(a,'get_'+c+'scale')()!=scale:getattr(a,'set_'+c+'scale')(scale)
            if p['auto'] and not o.data.get('stored_auto_limits'):
                a.relim(visible_only=True)
                for artist in a.collections:
                    if isinstance(artist,PathCollection) and artist.get_visible():
                        bounds=artist.get_datalim(a.transData)
                        a.update_datalim(np.vstack((bounds.get_points(),bounds.minpos)))
                getattr(a,'set_autoscale'+c+'_on')(True)
                a.autoscale_view(scalex=c=='x',scaley=c=='y')
                p['minimum'],p['maximum']=getattr(a,'get_'+c+'lim')()
                o.data['stored_auto_limits']=True
            else:
                getattr(a,'set_'+c+'lim')(*sorted((lo,hi),reverse=p['inverted']),auto=p['auto'])
        if p['original_ticks'] and o.id in self.axis_original:
            major,minor,fmt,mfmt=deepcopy(self.axis_original[o.id]);axis.set_major_locator(major);axis.set_minor_locator(minor);axis.set_major_formatter(fmt);axis.set_minor_formatter(mfmt)
        if not p['original_ticks']:
            if p['step']<0 or p['minor']<0 or p['minor']>30:raise ValueError('Некорректный шаг или промежуточные деления (0–30).')
            bounds=getattr(a,'get_'+c+'lim')()
            if p['step'] and abs(bounds[1]-bounds[0])/p['step']>2000:raise ValueError('Слишком много делений: увеличьте шаг.')
            if p['scale']=='log':
                if p['step'] and p['step']<=1:raise ValueError('Для log-шкалы шаг задаёт базу >1; 0 — авто.')
                axis.set_major_locator(LogLocator(base=p['step'] or 10));axis.set_minor_locator(LogLocator(subs=np.arange(2,10)) if p['minor'] else NullLocator())
            else:
                axis.set_major_locator(MultipleLocator(p['step']) if p['step'] else AutoLocator())
                axis.set_minor_locator(AutoMinorLocator(int(p['minor'])+1) if p['minor'] else NullLocator())
        if p['format']!='Исходный':format(1.2345,p['format']);axis.set_major_formatter(StrMethodFormatter('{x:'+p['format']+'}'))
        a.tick_params(axis=c,labelsize=p['ticksize'],rotation=p['rotation'],pad=p['pad'],length=p['ticklength'],direction=p['direction'],color=p['color']);axis.grid(True,which='major',color=p['grid_color'],linewidth=p['grid_width'],linestyle=p['grid_style']) if p['grid'] else axis.grid(False,which='major');axis.grid(True,which='minor',color=p['grid_color'],linewidth=p['grid_width']*.65,linestyle=p['grid_style']) if p['minor_grid'] else axis.grid(False,which='minor')
        for ticklabel in axis.get_ticklabels():ticklabel.set_fontfamily(p.get('tickfamily','DejaVu Sans'));ticklabel.set_fontweight(p.get('tickweight','normal'));ticklabel.set_fontstyle(p.get('tickstyle','normal'))
        for name in (('bottom','top') if c=='x' else ('left','right')):
            a.spines[name].set_color(p['color']);a.spines[name].set_linewidth(p['linewidth'])
        a.spines['top' if c=='x' else 'right'].set_visible(p['opposite'])
        if p['spine_position']!='исходное':a.spines['bottom' if c=='x' else 'left'].set_position('zero' if p['spine_position']=='ноль' else ('axes',0. if p['spine_position']=='край' else .5))
    def apply_legend(self,o):
        p=o.properties;layer=self.artists[self.document.parent_layer(o)];old=self.artists.get(o.id)
        if not p['visible']:
            if old is not None:old.set_visible(False)
            return
        plots=[n for n in self.document.objects.values() if n.kind in ('line','scatter','bar','errorbar') and (o.parent==next(k for k,v in self.document.objects.items() if v.kind=='page') or self.document.parent_layer(n)==self.document.parent_layer(o))]
        if p['selected']:plots=[n for n in plots if n.id in p['selected'].split()]
        if p['order']:
            rank=p['order'].split();plots.sort(key=lambda n:rank.index(n.id) if n.id in rank else len(rank))
        handles=[self.artists[n.id] for n in plots if n.id in self.artists and n.properties.get('visible',True)];labels=[n.name for n in plots if n.id in self.artists and n.properties.get('visible',True)]
        if not p['selected'] or '__custom__' in p['selected'].split():
            from matplotlib.patches import Patch
            for q in o.data.get('custom_handles',[]):
                handles.append(Line2D([],[],color=q['color'],linewidth=q['linewidth'],linestyle=q['linestyle'],marker=q['marker']) if q['kind']=='line' else Patch(facecolor=q['color'],linewidth=q['linewidth'],linestyle=q['linestyle']));labels.append(q['label'])
        if old is not None:old.remove();self.reverse.pop(id(old),None)
        kwargs={}
        if p['anchor']:
            point=[float(x) for x in p['anchor'].replace(',',' ').split()]
            if len(point) not in (2,4):raise ValueError('Позиция легенды: x y [ширина высота] в долях слоя.')
            kwargs['bbox_to_anchor']=point
        legend=layer.legend(handles,labels,loc=tuple(p['location']) if isinstance(p['location'],list) else p['location'],ncols=int(p['columns']),prop={'size':p['fontsize'],'family':p['fontfamily'],'weight':p['fontweight']},frameon=p['frame'],facecolor=p['facecolor'],edgecolor=p['edgecolor'],framealpha=p['alpha'],borderpad=p['borderpad'],**kwargs);self.artists[o.id]=legend;self.reverse[id(legend)]=o.id
    def apply_colorbar(self,o):
        cb=self.artists[o.id];p=o.properties;target=self.document.objects[o.data['mappable']];cb.update_normal(self.artists[target.id]);cb.ax.set_visible(p['visible']);cb.set_label(p['label'],size=p['labelsize']);cb.ax.tick_params(labelsize=p['ticksize']);cb.ax.set_position(p['position'])
        if p['orientation']!=cb.orientation:
            position=cb.ax.get_position().bounds;cb.remove();ax=self.figure.add_axes(position);cb=self.figure.colorbar(self.artists[target.id],cax=ax,orientation=p['orientation']);self.artists[o.id]=cb
        cb.ax.set_visible(p['visible']);cb.set_label(p['label'],size=p['labelsize']);cb.ax.tick_params(labelsize=p['ticksize'])
        from matplotlib.ticker import MultipleLocator,StrMethodFormatter
        if p['ticks']:cb.set_ticks([float(x) for x in p['ticks'].split()])
        elif p['step']:
            if p['step']<=0 or (p['vmax']-p['vmin'])/p['step']>2000:raise ValueError('Некорректный шаг colorbar.')
            cb.locator=MultipleLocator(p['step'])
        if p['format']!='Исходный':format(1.234,p['format']);cb.formatter=StrMethodFormatter('{x:'+p['format']+'}')
        cb.update_ticks()
    def highlight(self,ids):
        for artist in self.selection_artists:
            try:artist.remove()
            except ValueError:pass
        self.selection_artists=[];self.selection=list(ids)
        # Overlay contours; never modify the selected curve's style/data.
        from matplotlib.patches import Rectangle
        for key in self.document.members(ids):
            o=self.document.objects.get(key);a=self.artists.get(key)
            if o is None or a is None:continue
            if o.kind in ('line','errorbar'):
                line=a.lines[0] if o.kind=='errorbar' else a
                if line is None or not line.get_visible():continue
                if isinstance(line,StudioLine) and line.studio_display is not None:
                    overlay=StudioLine([],[],transform=line.get_transform(),color='#12a6ab',
                                       alpha=.32,linewidth=line.get_linewidth()+5,zorder=line.get_zorder()-.001)
                    overlay.set_data(line.get_xdata(),line.get_ydata())
                    overlay.studio_display=line.studio_display
                else:
                    overlay=Line2D(line.get_xdata(orig=False),line.get_ydata(orig=False),transform=line.get_transform(),
                                   color='#12a6ab',alpha=.32,linewidth=line.get_linewidth()+5,zorder=line.get_zorder()-.001)
                line.axes.add_artist(overlay);self.selection_artists.append(overlay)
            elif o.kind=='text':
                layer=self.document.objects[self.document.parent_layer(o)]
                if not layer.properties.get('visible',True) or (
                        o.data.get('transform')=='axis-label' and not self.document.objects[o.parent].properties['visible']):
                    continue
                frame=TextFrame(a)
                self.figure.add_artist(frame)
                self.selection_artists.append(frame)
            elif o.kind in ('shape','picture'):
                frame=DecorationFrame(a)
                self.figure.add_artist(frame)
                self.selection_artists.append(frame)
            elif o.kind in ('layer','axis','legend','colorbar','scatter','bar','map','contour','unsupported'):
                try:
                    artist=a[0] if o.kind=='axis' else a.ax if o.kind=='colorbar' else a
                    if o.kind=='bar':artist=a.patches[0]
                    box=artist.get_window_extent(self.figure.canvas.get_renderer()).transformed(self.figure.transFigure.inverted());rect=Rectangle((box.x0,box.y0),box.width,box.height,transform=self.figure.transFigure,fill=False,edgecolor='#12a6ab',linewidth=1.5,zorder=1000);self.figure.add_artist(rect);self.selection_artists.append(rect)
                except (ValueError,AttributeError,TypeError):pass
    def detach_selection(self):
        ids=list(self.selection);self.highlight([]);return ids
    def close(self):
        if self.update in self.document.listeners:self.document.listeners.remove(self.update)
        self.highlight([]);self.artists.clear();self.reverse.clear();self.figure.clear()
