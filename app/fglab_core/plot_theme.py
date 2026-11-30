"""Data-free style exchange for the active graph."""
from math import isfinite

from .plot_fields import SCHEMA

FORMAT = 'FGLab-GraphTheme'
GROUPS = {
    'page': ('background',),
    'layer': ('titlesize','background'),
    'axis': ('color','linewidth','ticklength','direction','labelsize','fontfamily','fontweight','fontstyle',
             'ticksize','tickfamily','tickweight','tickstyle','rotation','pad','grid','minor_grid',
             'grid_color','grid_width','grid_style'),
    'line': ('color','linewidth','linestyle','alpha','marker','markersize','marker_alpha','markerfacecolor',
             'markeredgecolor','markeredgewidth','fill','fill_alpha'),
    'errorbar': ('color','linewidth','linestyle','alpha','marker','markersize','error_color','error_width','capsize'),
    'scatter': ('color','edgecolor','linewidth','markersize','marker','alpha'),
    'bar': ('color','edgecolor','linewidth','alpha','hatch'),
}
THEME_FIELDS = {kind:{name:control for _,name,control in SCHEMA[kind] if name in keys}
                for kind,keys in GROUPS.items()}


def style_groups(document):
    result = {}
    for obj in document.objects.values():
        if obj.kind in GROUPS and not obj.data.get('render_only'):
            kind = obj.kind
            if kind=='axis':
                kind += ':'+obj.data['coordinate']
            result.setdefault(kind,[]).append({key:obj.properties[key] for key in GROUPS[obj.kind]
                                              if key in obj.properties})
    return result


def graph_theme(document):
    return dict(format=FORMAT,version=1,styles=style_groups(document))


def style_value(value,control):
    if control=='bool':
        return type(value) is bool
    if control in ('float','width'):
        return type(value) in (float,int) and isfinite(value) and abs(value)<=10000
    if control=='color':
        from matplotlib.colors import is_color_like
        return isinstance(value,str) and len(value)<=80 and (value=='' or is_color_like(value))
    if isinstance(control,list):
        return isinstance(value,str) and len(value)<=100 and (value in control or
               control[0] in ('DejaVu Sans',))
    return False


def apply_theme(document,theme,*,axes=True,series=True):
    if (not isinstance(theme,dict) or set(theme)!={'format','version','styles'} or theme['format']!=FORMAT
            or type(theme['version']) is not int or theme['version']!=1 or not isinstance(theme['styles'],dict)):
        raise ValueError('Некорректный файл темы.')
    styles = theme['styles']
    for kind,items in styles.items():
        if kind not in (*GROUPS.keys()-{'axis'},'axis:x','axis:y') or not isinstance(items,list) or len(items)>1024:
            raise ValueError('Некорректная группа темы.')
        fields = THEME_FIELDS[kind.split(':')[0]]
        if any(not isinstance(props,dict) or any(k not in fields or not style_value(v,fields[k]) for k,v in props.items())
               for props in items):
            raise ValueError('Некорректные свойства темы.')
    positions = {}
    patches = {}
    for obj in document.objects.values():
        if obj.kind not in GROUPS or obj.data.get('render_only'):
            continue
        kind = obj.kind+(':'+obj.data['coordinate'] if obj.kind=='axis' else '')
        index = positions.get(kind,0)
        positions[kind] = index+1
        group = styles.get(kind,())
        if index<len(group) and (axes if obj.kind in ('page','layer','axis') else series):
            patches[obj.id] = {'properties':{k:v for k,v in group[index].items() if k in obj.properties}}
    document.changes(patches,'Применение темы графика')
    return len(patches)


def graph_template(adapter):
    """Keep page, axes and text, with no scientific or raster arrays."""
    from .plot_codec import freeze
    from .plot_document import PlotDocument
    manifest,_=freeze(adapter)
    allowed={'page','layer','axis','text'}
    objects=[obj for obj in manifest['objects'] if obj['kind'] in allowed and
             not obj['data'].get('render_only') and not obj['data'].get('linked')]
    keys={obj['id'] for obj in objects}
    objects=[obj for obj in objects if obj['parent'] is None or obj['parent'] in keys]
    references=set()
    PlotDocument.array_refs(objects,references)
    if references:
        raise ValueError('В макете остались встроенные массивы. Используйте обычные оси и текст.')
    import json
    document=json.loads(json.dumps(dict(format='FGLab-PlotDocument',version=1,objects=objects,
                                        provenance={},warnings=[]),allow_nan=False,default=lambda value:value.item()))
    return dict(format='FGLab-GraphTemplate',version=1,document=document)


def template_adapter(value):
    import json
    from io import BytesIO
    from zipfile import ZipFile,ZIP_DEFLATED
    from .plot_codec import read_document,reconstruct
    from .plot_document import PlotDocument

    if (not isinstance(value,dict) or set(value)!={'format','version','document'} or
            value['format']!='FGLab-GraphTemplate' or type(value['version']) is not int or value['version']!=1 or
            not isinstance(value['document'],dict)):
        raise ValueError('Некорректный шаблон графика.')
    records=value['document'].get('objects')
    if not isinstance(records,list) or len(records)>2000 or any(not isinstance(obj,dict) or obj.get('kind') not in
            ('page','layer','axis','text') for obj in records):
        raise ValueError('Некорректные объекты шаблона.')
    references=set()
    PlotDocument.array_refs(records,references)
    if references:
        raise ValueError('Шаблон содержит массивы данных.')
    raw=BytesIO()
    with ZipFile(raw,'w',compression=ZIP_DEFLATED) as z:
        z.writestr('document.json',json.dumps({**value['document'],'arrays':{}},allow_nan=False))
    with ZipFile(BytesIO(raw.getvalue())) as z:
        document,_=read_document(z)
    return reconstruct(document)
