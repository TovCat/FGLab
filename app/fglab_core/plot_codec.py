"""Safe Plot Studio ZIP/JSON/NPY persistence; never unpickle user documents."""
from pathlib import Path
from copy import deepcopy
import hashlib,json,zipfile
import numpy as np
from .plot_document import PlotDocument,PlotObject
from .plot_text import AXIS_STYLE, caption_id, styled_text
from .geometry_memory import require_memory

MAX_MANIFEST = 8 * 1024**2
MAX_ARCHIVE = 512 * 1024**2
MAX_MEMBERS = 12_000
MAX_GRAPH_PIXELS = 64_000_000


def members(archive):
    infos = archive.infolist()
    names = set()
    total = 0
    if len(infos) > MAX_MEMBERS:
        raise ValueError('Слишком много файлов в проекте.')
    for item in infos:
        name = item.filename
        if (name != item.orig_filename or name in names or '\\' in name or ':' in name or
                any(part in ('', '.', '..') for part in name.split('/'))):
            raise ValueError('Некорректный путь или дубликат в ZIP.')
        names.add(name)
        total += item.file_size
    if total > MAX_ARCHIVE:
        raise ValueError('Содержимое ZIP превышает 512 МиБ.')
    require_memory(total * 3, 'Открытие проекта')
    return names


def read_json(archive, name):
    info = archive.getinfo(name)
    if info.file_size > MAX_MANIFEST:
        raise ValueError('Метаданные проекта превышают лимит.')
    def checked_pairs(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('Дубликат поля в метаданных.')
        return result

    def reject_constant(value):
        raise ValueError(f'Недопустимая константа в метаданных: {value}.')

    return json.loads(archive.read(info), object_pairs_hook=checked_pairs, parse_constant=reject_constant)


def check_npy(archive, name, shape, dtype):
    from math import prod
    if not isinstance(shape, list) or any(type(n) is not int or n < 0 for n in shape):
        raise ValueError('Некорректные размеры массива NPY.')
    item = archive.getinfo(name)
    with archive.open(item) as stream:
        version = np.lib.format.read_magic(stream)
        if version == (1, 0):
            read_header = np.lib.format.read_array_header_1_0
        elif version == (2, 0):
            read_header = np.lib.format.read_array_header_2_0
        else:
            raise ValueError('Неподдерживаемый заголовок NPY.')
        actual, _, encoding = read_header(stream)
        if (encoding.hasobject or encoding.fields is not None or encoding.itemsize < 1 or
                len(actual)>8 or encoding.str != dtype or
                list(actual) != shape or prod(actual) * encoding.itemsize != item.file_size - stream.tell()):
            raise ValueError('Некорректный размер или тип массива NPY.')


def norm_record(norm):
    from matplotlib.colors import BoundaryNorm,LogNorm,SymLogNorm,TwoSlopeNorm,PowerNorm,AsinhNorm
    out={'kind':type(norm).__name__,'vmin':norm.vmin,'vmax':norm.vmax,'clip':norm.clip}
    if isinstance(norm,BoundaryNorm):out.update(boundaries=norm.boundaries.tolist(),ncolors=norm.Ncmap,extend=norm.extend)
    if isinstance(norm,TwoSlopeNorm):out['center']=norm.vcenter
    if isinstance(norm,SymLogNorm):out.update(linthresh=norm.linthresh,linscale=norm._scale.linscale,base=norm._scale.base)
    if isinstance(norm,PowerNorm):out['gamma']=norm.gamma
    if isinstance(norm,AsinhNorm):out['linear_width']=norm.linear_width
    return out

def restore_cmap(record,name):
    from matplotlib import colormaps
    from matplotlib.colors import ListedColormap
    if name in colormaps:return colormaps[name]
    if record and record['name']==name:return ListedColormap(record['colors'],name=name)
    raise ValueError('Недоступная палитра: '+name)

def restore_norm(record):
    from matplotlib.colors import Normalize,LogNorm,SymLogNorm,TwoSlopeNorm,BoundaryNorm,PowerNorm,AsinhNorm
    lo,hi=record.get('vmin'),record.get('vmax');kind=record.get('kind')
    if kind=='LogNorm':return LogNorm(lo,hi,clip=record.get('clip',False))
    if kind=='SymLogNorm':return SymLogNorm(record['linthresh'],linscale=record.get('linscale',1),base=record.get('base',10),vmin=lo,vmax=hi)
    if kind=='PowerNorm':return PowerNorm(record['gamma'],vmin=lo,vmax=hi)
    if kind=='AsinhNorm':return AsinhNorm(record['linear_width'],vmin=lo,vmax=hi)
    if kind=='TwoSlopeNorm':return TwoSlopeNorm(record['center'],lo,hi)
    if kind=='BoundaryNorm':return BoundaryNorm(record['boundaries'],record['ncolors'],extend=record.get('extend','neither'))
    return Normalize(lo,hi,clip=record.get('clip',False))

def snapshot_fallback(adapter,node,artist):
    """Only the unsupported artist is rasterized; editable curves stay vectors."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    figure=adapter.figure;original_canvas=figure.canvas;visibility=[(a,a.get_visible()) for axis in figure.axes for a in axis.get_children()]+[(a,a.get_visible()) for a in [*figure.artists,*figure.texts,*figure.legends]];patch=figure.patch.get_alpha();axes=[(a,a.axison,a.patch.get_alpha()) for a in figure.axes]
    try:
        for a,on in visibility:
            if a is not artist:a.set_visible(False)
        for a,on,alpha in axes:a.set_axis_off();a.patch.set_alpha(0)
        artist.set_visible(True);figure.patch.set_alpha(0);canvas=FigureCanvasAgg(figure);canvas.draw();rgba=np.asarray(canvas.buffer_rgba()).copy()
        node.data['fallback_rgba']=adapter.document.array(rgba);node.data['fallback_size']=list(rgba.shape[:2][::-1])
    finally:
        for a,on in visibility:a.set_visible(on)
        for a,on,alpha in axes:a.set_axis_on() if on else a.set_axis_off();a.patch.set_alpha(alpha)
        figure.patch.set_alpha(patch);figure.set_canvas(original_canvas)

def freeze(adapter):
    """Take small object records on Tk; immutable numerical arrays are shared."""
    d=adapter.document;selection=adapter.detach_selection()
    try:
        for node in d.objects.values():
            artist=adapter.artists.get(node.id)
            if node.kind=='unsupported' and artist is not None and 'fallback_rgba' not in node.data:snapshot_fallback(adapter,node,artist)
            if node.kind=='axis' and node.data.get('linked') and node.data['transform']['kind']=='unsupported' and 'fallback_rgba' not in node.data:
                snapshot_fallback(adapter,node,artist[0]);node.data['render_only']=True
            if node.kind=='axis' and not node.data.get('render_only'):
                a,c=artist;node.data['major_ticks']=getattr(a,'get_'+c+'ticks')().tolist();node.data['major_labels']=[t.get_text() for t in getattr(a,'get_'+c+'ticklabels')()]
        records=[]
        for obj in d.objects.values():
            if obj.data.get('transform')=='axis-label':
                continue
            record=obj.record()
            if obj.kind=='axis' and not obj.data.get('render_only'):
                caption=d.objects.get(caption_id(obj.id))
                if caption is not None:
                    p=caption.properties
                    record['data']['caption']={'properties':deepcopy(p),'data':deepcopy(caption.data)}
                    record['properties'].update({axis:p[text] for axis,text in AXIS_STYLE.items()})
                    record['properties']['label']=styled_text(p['text'],caption.data.get('scripts',[])) if p['visible'] else ''
                    if caption.data['automatic']:
                        record['data'].pop('label_xy',None)
                    else:
                        record['data']['label_xy']=[p['x'],p['y']]
            records.append(record)
        refs=set()
        PlotDocument.array_refs(records,refs)
        arrays={key:value for key,value in d.arrays.items() if key in refs}
        return {'format':'FGLab-PlotDocument','version':1,'objects':records,
                'provenance':deepcopy(d.provenance),'warnings':list(d.warnings)},arrays
    finally:adapter.highlight(selection)

def write_snapshot(snapshot,path,cancel=None):
    from .export_render import atomic_image
    import threading
    event=cancel or threading.Event();source,arrays=snapshot;manifest=deepcopy(source)
    manifest['arrays']={k:{'shape':list(a.shape),'dtype':a.dtype.str,'sha256':hashlib.sha256(memoryview(np.ascontiguousarray(a).reshape(-1)).cast('B')).hexdigest()} for k,a in arrays.items()}
    def write(temporary):
        with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as z:
            z.writestr('document.json',json.dumps(manifest,ensure_ascii=False,allow_nan=False,default=lambda value:value.item() if isinstance(value,np.generic) else (_ for _ in ()).throw(TypeError(type(value).__name__))))
            for key,a in arrays.items():
                if event.is_set():return
                with z.open('arrays/'+key+'.npy','w') as stream:np.save(stream,a,allow_pickle=False)
    atomic_image(path,write,event)

def save(adapter,path,cancel=None):write_snapshot(freeze(adapter),path,cancel)

def read_document(archive, budget=MAX_ARCHIVE):
    names = members(archive)
    size = sum(info.file_size for info in archive.infolist())
    if size > budget:
        raise ValueError('Графики превышают лимит проекта.')
    manifest = read_json(archive, 'document.json')
    if manifest['format'] != 'FGLab-PlotDocument' or type(manifest['version']) is not int or manifest['version'] != 1:
        raise ValueError('Поддерживается PlotDocument v1.')
    pages = [o['properties'] for o in manifest['objects'] if o['kind'] == 'page']
    if len(pages) != 1:
        raise ValueError('Ожидается одна графическая страница.')
    page = pages[0]
    dimensions = [page[axis] * page['dpi'] for axis in ('width', 'height')]
    if not all(1 <= pixels <= 32_768 for pixels in dimensions) or dimensions[0] * dimensions[1] > MAX_GRAPH_PIXELS:
        raise ValueError('Недопустимый размер графической страницы.')
    arrays = manifest['arrays']
    expected = {'document.json'}
    for key, info in arrays.items():
        if len(key) != 32 or any(c not in '0123456789abcdef' for c in key):
            raise ValueError('Некорректный ID массива.')
        name = f'arrays/{key}.npy'
        check_npy(archive, name, info['shape'], info['dtype'])
        expected.add(name)
    if expected != names:
        raise ValueError('Лишние файлы в контейнере графика.')
    d = PlotDocument()
    d.provenance = manifest.get('provenance', {})
    d.warnings = manifest.get('warnings', [])
    for row in manifest['objects']:
        o = PlotObject(**row)
        if o.id in d.objects:
            raise ValueError('Повторный ID объекта.')
        d.objects[o.id] = o

    def check_refs(value):
        if isinstance(value, dict):
            if 'array' in value and (not isinstance(value['array'],str) or value['array'] not in arrays):
                raise ValueError('Неизвестная ссылка на массив PlotDocument.')
            for child in value.values():
                check_refs(child)
        elif isinstance(value, list):
            for child in value:
                check_refs(child)

    for o in d.objects.values():
        coordinate_key = {'axis':'label_xy','layer':'title_xy'}.get(o.kind)
        if coordinate_key in o.data:
            point = o.data[coordinate_key]
            if not isinstance(point,list) or len(point)!=2 or any(
                    type(v) not in (float,int) or not np.isfinite(v) for v in point):
                raise ValueError('Некорректное положение подписи PlotDocument.')
        check_refs(o.data)
        for ref in ('sharex', 'sharey', 'mappable'):
            if ref in o.data and o.data[ref] not in d.objects:
                raise ValueError('Неизвестная ссылка на объект PlotDocument.')
        visited = {o.id}
        parent = o.parent
        while parent is not None:
            if parent not in d.objects or parent in visited:
                raise ValueError('Некорректная иерархия объектов PlotDocument.')
            visited.add(parent)
            parent = d.objects[parent].parent
    for key, info in arrays.items():
        with archive.open(f'arrays/{key}.npy') as stream:
            a = np.load(stream, allow_pickle=False)
        digest=hashlib.sha256(memoryview(np.ascontiguousarray(a).reshape(-1)).cast('B'))
        if digest.hexdigest() != info['sha256']:
            raise ValueError('Повреждённые научные данные PlotDocument.')
        a.setflags(write=False)
        d.arrays[key] = a
        d._array_hashes[(a.dtype.str,a.shape,digest.digest())]=key
    return d, size


def load(path):
    try:
        with zipfile.ZipFile(path) as archive:
            document, _ = read_document(archive)
        return reconstruct(document)
    except (KeyError, TypeError, IndexError, zipfile.BadZipFile, EOFError) as error:
        raise ValueError(f'Некорректный файл PlotDocument: {error}') from error

def reconstruct(d, *, figure=None):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.path import Path as MPath
    from matplotlib.collections import PathCollection,LineCollection,QuadMesh
    from matplotlib.lines import Line2D
    from matplotlib.container import ErrorbarContainer
    from .plot_adapter import PlotAdapter,PLOTS,StudioLine
    from .plot_objects import DECORATIONS,create_decoration
    page = next(o for o in d.objects.values() if o.kind=='page')
    p = page.properties
    if figure is None:
        f = Figure(figsize=(p['width'],p['height']),dpi=p['dpi'],facecolor=p['background'])
        FigureCanvasAgg(f)
    else:
        f = figure
        f.set_facecolor(p['background'])
        f.set_visible(p.get('visible',True))
    adapter=PlotAdapter(f,d,copy=False)
    adapter.bind(page,f)
    def paths(o):return [MPath(d.values(q['vertices']),d.values(q['codes']) if q['codes'] else None) for q in o.data.get('paths',[])]
    for o in d.objects.values():
        if o.kind=='layer':adapter.bind(o,f.add_axes(o.properties['position'],projection=o.properties['projection'],**{key:adapter.artists[value] for key,value in o.data.items() if key in ('sharex','sharey')}))
    for o in list(d.objects.values()):
        if o.kind in ('page','layer','group','legend','colorbar'):continue
        a=adapter.artists[d.parent_layer(o)];p=o.properties;v=o.data;kind=o.kind
        if kind=='axis' and v.get('render_only'):
            from matplotlib.image import BboxImage
            image=BboxImage(lambda renderer,figure=f:figure.bbox,origin='upper',interpolation='bilinear',zorder=10);image.set_data(d.values(v['fallback_rgba']));f.add_artist(image);adapter.bind(o,(image,v['coordinate']));continue
        if kind=='axis':
            if not v.get('linked'):adapter.bind(o,(a,v['coordinate']))
            else:
                t=v['transform'];k=t['kind']
                if k=='reciprocal':
                    factor=t['factor']
                    def forward(x,factor=factor):
                        x=np.asarray(x,float);return np.divide(factor,x,out=np.full_like(x,np.inf),where=x!=0)
                    functions=(forward,forward)
                elif k=='linear':
                    slope,offset=t['slope'],t['offset'];functions=(lambda x,s=slope,b=offset:np.asarray(x)*s+b,lambda x,s=slope,b=offset:(np.asarray(x)-b)/s)
                else:
                    # Unknown functions are not executed or falsely approximated.
                    functions=(lambda x:np.asarray(x),lambda x:np.asarray(x));d.warnings.append('Нестандартное преобразование связанной оси сохранено только как статичные отметки.')
                child=getattr(a,'secondary_'+v['coordinate']+'axis')(t.get('location','top' if v['coordinate']=='x' else 'right'),functions=functions);adapter.bind(o,(child,v['coordinate']))
                if k=='unsupported':getattr(child,'set_'+v['coordinate']+'ticks')(v.get('major_ticks',[]),v.get('major_labels',[]))
            continue
        if kind in ('line','errorbar'):
            main=None
            if 'x' in v:
                if kind=='line':
                    main=StudioLine([],[],label=o.name)
                    adapter.set_linked_line(main,o)
                    a.add_line(main)
                else:
                    main=a.plot(d.values(v['x']),d.values(v['y']),label=o.name)[0]
            if main is not None and p.get('marker')=='Исходный' and v.get('original_marker'):
                marker=v['original_marker'];main.set_marker(MPath(d.values(marker['vertices']),d.values(marker['codes']) if marker['codes'] else None))
            if kind=='line':adapter.bind(o,main)
            else:
                bars=[];caps=[]
                for b in v['errors']:col=LineCollection(d.values(b['segments']),colors=b['colors'],linewidths=b['linewidths']);a.add_collection(col);bars.append(col)
                for c in v['caps']:caps.append(a.plot(d.values(c['x']),d.values(c['y']),marker=c['marker'],linestyle='None')[0])
                container=ErrorbarContainer((main,tuple(caps),tuple(bars)),has_xerr=True,has_yerr=True,label=o.name);a.add_container(container);adapter.bind(o,container)
        elif kind=='bar':
            rectangles=v['rectangles'];container=a.bar([q['bounds'][0] for q in rectangles],[q['bounds'][3] for q in rectangles],width=[q['bounds'][2] for q in rectangles],bottom=[q['bounds'][1] for q in rectangles],align='edge',label=o.name)
            for patch,q in zip(container.patches,rectangles):patch.set_facecolor(q['facecolor']);patch.set_edgecolor(q['edgecolor']);patch.set_linewidth(q['linewidth']);patch.set_hatch(q['hatch'])
            adapter.bind(o,container)
        elif kind=='scatter':
            offsets=d.values(v['offsets']);artist=a.scatter(offsets[:,0],offsets[:,1],s=d.values(v['sizes']),facecolors=d.values(v['facecolors']),edgecolors=d.values(v['edgecolors']));artist.set_paths(paths(o));artist._studio_marker_size=float(np.sqrt(artist.get_sizes()[0])) if len(artist.get_sizes()) else 6.
            if 'values' in v:artist.set_array(d.values(v['values']));artist.set_cmap(restore_cmap(v.get('colormap'),p['cmap']));artist.set_norm(restore_norm(v.get('norm',{})))
            adapter.bind(o,artist)
        elif kind=='map':
            values=d.values(v['values']);norm=restore_norm(v.get('norm',{}))
            # Agg requests a writable coordinate buffer. Keep the immutable
            # document array intact and give the renderer its own geometry.
            if 'coordinates' in v:artist=QuadMesh(np.array(d.values(v['coordinates']),copy=True),array=values,cmap=restore_cmap(v.get('colormap'),p['cmap']),norm=norm);a.add_collection(artist)
            else:artist=a.imshow(values,extent=v['extent'],origin=v['origin'],interpolation=v['interpolation'],aspect=v.get('aspect','auto'),cmap=restore_cmap(v.get('colormap'),p['cmap']),norm=norm)
            artist._studio_original_cmap=artist.get_cmap();adapter.bind(o,artist)
        elif kind in ('contour','collection'):
            artist=PathCollection(paths(o),facecolors=v.get('facecolors',[]),edgecolors=v.get('edgecolors',[]),linewidths=v.get('linewidths',[1.]),transform=a.transData);a.add_collection(artist)
            if 'values' in v:artist.set_array(d.values(v['values']));artist.set_cmap(restore_cmap(v.get('colormap'),p['cmap']));artist.set_norm(restore_norm(v.get('norm',{})))
            artist._studio_original_cmap=artist.get_cmap();adapter.bind(o,artist)
        elif kind=='text':adapter.bind(o,f.text(p['x'],p['y'],p['text']) if v['transform']=='figure' else a.text(p['x'],p['y'],p['text'],transform=a.transAxes if v['transform']=='axes' else a.transData))
        elif kind in DECORATIONS:create_decoration(adapter,o)
        elif kind=='unsupported' and 'fallback_rgba' in v:
            # Full-page transparent fallback remains a separate visibility object.
            from matplotlib.image import BboxImage
            artist=BboxImage(lambda renderer,figure=f:figure.bbox,origin='upper',interpolation='bilinear',zorder=p['zorder']);artist.set_data(d.values(v['fallback_rgba']));f.add_artist(artist);adapter.bind(o,artist)
    for o in list(d.objects.values()):
        if o.kind=='legend':adapter.bind(o,None)
        elif o.kind=='colorbar':
            p=o.properties;cax=f.add_axes(p['position']);adapter.bind(o,f.colorbar(adapter.artists[o.data['mappable']],cax=cax,orientation=p['orientation']))
    for o in list(d.objects.values()):
        if o.kind!='group' and (figure is None or o.kind!='page') and o.id in adapter.artists:adapter.apply(o)
    d.checkpoint();return adapter
