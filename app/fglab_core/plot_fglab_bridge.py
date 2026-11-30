"""Bind independent copies of measured XY series without recreating their styling."""
import re
import numpy as np
from .plot_workbook import Column,Worksheet,Workbook,DataBinding,MAX_SHEETS,MAX_ROWS,MAX_WORKBOOK_CELLS
from .plot_worksheet_session import GraphDocument,ProjectData,PreparedXY

def axis_field(label, fallback):
    label=str(label or fallback).strip()
    m=re.fullmatch(r'(.+?)\s*[\[(]([^()\[\]]{1,32})[\])]',label)
    if m:return m[1].strip(),m[2].strip()
    if ',' in label:
        name,unit=label.rsplit(',',1)
        if unit.strip() in ('нм','nm','эВ','eV','см⁻¹','см-1','cm⁻¹','cm-1','отн. ед.','а.е.','Å','Гц'):return name.strip(),unit.strip()
    return label,''

def result_project(adapter,name,origin='',cancel=None):
    graph=GraphDocument(name.strip()[:128] or 'График',adapter)
    d=graph.document; sheets=[];links=[];cells=0;unbound=0
    for obj in d.objects.values():
        if cancel is not None and cancel.is_set():raise InterruptedError('Отменено.')
        if obj.kind not in ('line','scatter'):continue
        art=adapter.artists[obj.id];axes=art.axes
        # Axis decorations and blended-coordinate guides are not measurements.
        transform=art.get_transform() if obj.kind=='line' else art.get_offset_transform()
        if axes is None or transform!=axes.transData:continue
        if obj.kind=='line':x,y=(d.values(obj.data[k]) for k in ('x','y'))
        else:
            offsets=d.values(obj.data['offsets'])
            x,y=offsets[:,0],offsets[:,1]
        if x.dtype.kind not in 'iuf' or y.dtype.kind not in 'iuf' or not len(x):continue
        if (len(x)>MAX_ROWS or len(sheets)>=MAX_SHEETS or cells+2*len(x)>MAX_WORKBOOK_CELLS or
                any(np.isinf(v).any() or np.ma.isMaskedArray(v) and np.ma.getmaskarray(v).any() for v in (x,y))):
            unbound+=1;continue
        # Per-point colors, marker sizes and source masks are owned by the artist.
        # Do not create an editable binding if table masking changes their alignment.
        if obj.kind=='scatter' and (art.get_array() is not None or len(art.get_sizes())>1 or len(art.get_facecolors())>1):
            unbound+=1;continue
        xn,xu=axis_field(axes.get_xlabel(),'X');yn,yu=axis_field(axes.get_ylabel(),'Y')
        colx=Column(xn[:256],x,role='X',units=xu,source_file=origin)
        coly=Column(yn[:256],y,role='Y',units=yu,source_file=origin)
        title=art.get_label()
        if not title or str(title).startswith('_'):title=f'Серия {len(sheets)+1}'
        sheet=Worksheet(str(title)[:200],(colx,coly));sheets.append(sheet);cells+=sheet.rows*2
        binding=DataBinding(graph.id,obj.id,sheet.id,colx.id,coly.id);links.append(binding)
        data=PreparedXY.create(*binding.xy(sheet),obj.kind).register(d,obj.kind)
        obj.data.update(data);adapter.update_xy_data(obj)
    d.checkpoint()
    book=Workbook(name=name[:220],worksheets=tuple(sheets),bindings=tuple(links),origin=origin)
    return ProjectData((graph,),book,graph.id,sheet=sheets[0].id if sheets else None),unbound
