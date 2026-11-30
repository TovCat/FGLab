"""Independent vector composition of project graphs and other panels."""
from base64 import b64decode
from copy import deepcopy
from dataclasses import dataclass,field
import json
from uuid import uuid4
from io import BytesIO
from textwrap import wrap

from PIL import Image

from .plot_codec import reconstruct
from .plot_document import PlotDocument,PlotObject
from .plot_export import PlotModel

FORMAT = 'FGLab-PublicationLayout'
MAX_PANELS = 12
MAX_IMAGE = 4*1024**2



@dataclass(frozen=True)
class SavedLayout:
    name: str
    spec_json: str
    id: str = field(default_factory=lambda:uuid4().hex)

    def __post_init__(self):
        if (not isinstance(self.id,str) or len(self.id)!=32 or
                any(c not in '0123456789abcdef' for c in self.id) or
                not isinstance(self.name,str) or not 1<=len(self.name.strip())<=128 or
                not isinstance(self.spec_json,str) or len(self.spec_json)>6*1024**2):
            raise ValueError('Некорректный макет публикации.')
        self.spec()

    def spec(self):
        try:
            value = json.loads(self.spec_json)
        except (ValueError,RecursionError) as error:
            raise ValueError('Некорректный JSON макета.') from error
        validate_layout(value)
        return value

def validate_layout(spec):
    base={'format','version','columns','title','panels'}
    version=spec.get('version') if isinstance(spec,dict) else None
    fields=base|{'share_x','share_y'} if version==2 else base
    if (not isinstance(spec,dict) or set(spec)!=fields or
            spec['format']!=FORMAT or type(spec['version']) is not int or spec['version'] not in (1,2) or
            type(spec['columns']) is not int or not 1<=spec['columns']<=4 or
            not isinstance(spec['title'],str) or len(spec['title'])>160 or
            not isinstance(spec['panels'],list) or not 1<=len(spec['panels'])<=MAX_PANELS):
        raise ValueError('Проверьте формат и число панелей (1–12).')
    if version==2 and any(type(spec[k]) is not bool for k in ('share_x','share_y')):
        raise ValueError('Некорректное согласование осей панелей.')
    images = 0
    for p in spec['panels']:
        if (not isinstance(p,dict) or set(p)!={'kind','source','caption'} or
                p['kind'] not in ('graph','table','text','image') or not isinstance(p['source'],str) or
                not p['source'] or len(p['source'])>(MAX_IMAGE*4//3+8 if p['kind']=='image' else 1200) or
                not isinstance(p['caption'],str) or len(p['caption'])>160):
            raise ValueError('Некорректное описание панели.')
        if p['kind']=='image':
            try:
                load_image(b64decode(p['source'],validate=True))
            except (ValueError,TypeError) as error:
                raise ValueError('Изображение в макете не читается.') from error
            images += len(p['source'])
    if images>24*1024**2:
        raise ValueError('Изображения превышают общий лимит макета.')


def load_image(raw):
    if len(raw)>MAX_IMAGE:
        raise ValueError('Изображение превышает 4 МиБ.')
    try:
        with Image.open(BytesIO(raw)) as im:
            if im.width*im.height>4_000_000:
                raise ValueError('Изображение превышает 4 млн пикселей.')
            return im.convert('RGBA')
    except (OSError,Image.DecompressionBombError) as error:
        raise ValueError('Изображение панели не читается.') from error


def detached(snapshot,figure=None):
    manifest,arrays = snapshot
    doc = PlotDocument()
    doc.arrays = dict(arrays)
    doc.objects = {r['id']:PlotObject(**deepcopy(r)) for r in manifest['objects']}
    return reconstruct(doc,figure=figure)


def worksheet_panel(sheet):
    return (tuple(c.name+(' ['+c.units+']' if c.units else '') for c in sheet.columns[:5]),
            tuple(tuple(f'{v:.4g}' if v==v else '—' for v in row)
                  for row in zip(*(c.values[:10] for c in sheet.columns[:5]))),
            sheet.rows>10 or len(sheet.columns)>5)


class LayoutModel(PlotModel):
    def __init__(self,columns,title,panels,*,share_x=False,share_y=False):
        if not panels:
            raise ValueError('Добавьте хотя бы одну панель.')
        self.share_x,self.share_y=share_x,share_y
        self.columns = min(columns,len(panels))
        self.rows = (len(panels)+self.columns-1)//self.columns
        self.title,self.panels = title,tuple(panels)
        self.dpi,self.size,self.state = 100.,(500*self.columns,370*self.rows),{}

    def figure(self,state=None):
        from matplotlib.figure import Figure
        root = Figure(figsize=tuple(px/self.dpi for px in self.size),dpi=self.dpi)
        body=root
        if self.title:
            heading,body=root.subfigures(2,1,height_ratios=(.12,.88),hspace=0)
            heading.text(.5,.55,self.title,ha='center',va='center',fontsize=12,parse_math=False)
        subfigures=body.subfigures(self.rows,self.columns,squeeze=False,wspace=.04,hspace=.1).flat
        graph_axes=[]
        for i,sub in enumerate(subfigures):
            if i>=len(self.panels):
                sub.set_visible(False)
                continue
            kind,payload,caption = self.panels[i]
            if kind=='graph':
                adapter = detached(payload,sub)
                adapter.document.listeners.remove(adapter.update)
                graph_axes.append([a for a in sub.axes if not hasattr(a,'_colorbar')])
            else:
                ax = sub.add_axes((.08,.15,.84,.72))
                ax.set_axis_off()
                if kind=='image':
                    ax.imshow(load_image(payload),interpolation='antialiased')
                elif kind=='text':
                    lines = '\n'.join(line for part in payload.splitlines() for line in wrap(part,44) or [''])
                    ax.text(0,1,lines,ha='left',va='top',wrap=True,transform=ax.transAxes,parse_math=False)
                else:
                    headers,rows,truncated = payload
                    labels = []
                    for header in headers:
                        lines = wrap(header,11)
                        labels.append('\n'.join(lines[:2]+[lines[2][:9]+'…'] if len(lines)>3 else lines))
                    table = ax.table(cellText=rows or (('—',)*len(headers),),colLabels=labels,
                                     cellLoc='right',bbox=(0,.09 if truncated else 0,1,.91 if truncated else 1))
                    table.auto_set_font_size(False)
                    table.set_fontsize(7)
                    for (row,_),cell in table.get_celld().items():
                        cell.PAD=.03
                        if row==0:
                            cell.set_height(cell.get_height()*max(label.count('\n')+1 for label in labels))
                            cell.set_facecolor('#e8edf3')
                    if truncated:
                        ax.text(0,0,'Первые 10 строк и 5 столбцов',fontsize=8,transform=ax.transAxes)
            sub.text(.023,.97,chr(65+i),
                     fontsize=12,weight='bold',va='top',parse_math=False)
            if caption:
                sub.text(.5,.023,caption,ha='center',va='bottom',fontsize=8,parse_math=False)
        for coord,enabled in (('x',self.share_x),('y',self.share_y)):
            if not enabled or not graph_axes:
                continue
            reference=graph_axes[0]
            for axes in graph_axes[1:]:
                if len(axes)!=len(reference):
                    raise ValueError('Число слоёв в панелях различается.')
                for first,other in zip(reference,axes):
                    if (first.name!='rectilinear' or other.name!='rectilinear' or
                            getattr(first,'get_'+coord+'scale')()!=getattr(other,'get_'+coord+'scale')() or
                            getattr(first,'get_'+coord+'label')()!=getattr(other,'get_'+coord+'label')()):
                        raise ValueError('Для общих осей требуются одинаковые шкалы и подписи.')
                    getattr(other,'set_'+coord+'lim')(getattr(first,'get_'+coord+'lim')())
        return root
