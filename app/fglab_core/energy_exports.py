"""GUI-independent typed energy-table serialization and OOXML export."""
from pathlib import Path
import math,zipfile
from xml.etree.ElementTree import Element,SubElement,tostring
COMPONENTS={'Всего': 'total_kjmol', 'Электростатика': 'electrostatic', 'Поляризация': 'polarization', 'Дисперсия': 'dispersion', 'Обмен / отталкивание': 'exchange_repulsion'}
PAIR_COLORS=['#D65353', '#3D9C59', '#467BC4', '#B576C5', '#E6A437', '#39A9AC', '#C87946', '#8B8CC9', '#B3A533', '#CF6EA4', '#597F73', '#916C52']

def tsv(headers,rows):
    def cell(value):
        if value is None:return ''
        if isinstance(value,float):return format(value,'.10g').replace('.',',')
        return str(value).replace('\t',' ').replace('\r',' ').replace('\n',' ')
    return '\r\n'.join('\t'.join(cell(v) for v in row) for row in [headers,*rows])

def save_xlsx(path,headers,rows,colors=None):
    """Inline strings never become Excel formulas; energies are numeric cells."""
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main';rel='http://schemas.openxmlformats.org/package/2006/relationships';docrel='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    def xml(root):return b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'+tostring(root,encoding='utf-8')
    colors=colors or [None]*len(rows);palette=list(dict.fromkeys(c for c in colors if c));styles=Element('styleSheet',xmlns=ns)
    formats=SubElement(styles,'numFmts',count='1');SubElement(formats,'numFmt',numFmtId='164',formatCode='0.000000')
    fonts=SubElement(styles,'fonts',count='2');SubElement(SubElement(fonts,'font'),'sz',val='11');font=SubElement(fonts,'font');SubElement(font,'b');SubElement(font,'sz',val='11')
    fills=SubElement(styles,'fills',count=str(2+len(palette)))
    for kind in ('none','gray125'):SubElement(SubElement(fills,'fill'),'patternFill',patternType=kind)
    for color in palette:
        pattern=SubElement(SubElement(fills,'fill'),'patternFill',patternType='solid');SubElement(pattern,'fgColor',rgb='FF'+color.lstrip('#'));SubElement(pattern,'bgColor',indexed='64')
    borders=SubElement(styles,'borders',count='1');border=SubElement(borders,'border')
    for side in ('left','right','top','bottom','diagonal'):SubElement(border,side)
    master=SubElement(styles,'cellStyleXfs',count='1');SubElement(master,'xf',numFmtId='0',fontId='0',fillId='0',borderId='0')
    xfs=SubElement(styles,'cellXfs',count=str(3+len(palette)))
    for font,fill,fmt in [(0,0,0),(1,0,0),(0,0,164)]+[(0,i+2,0) for i in range(len(palette))]:SubElement(xfs,'xf',numFmtId=str(fmt),fontId=str(font),fillId=str(fill),borderId='0',xfId='0')
    cellstyles=SubElement(styles,'cellStyles',count='1');SubElement(cellstyles,'cellStyle',name='Normal',xfId='0',builtinId='0')
    sheet=Element('worksheet',xmlns=ns);views=SubElement(sheet,'sheetViews');view=SubElement(views,'sheetView',workbookViewId='0');SubElement(view,'pane',ySplit='1',topLeftCell='A2',activePane='bottomLeft',state='frozen')
    cols=SubElement(sheet,'cols')
    for i,title in enumerate(headers):SubElement(cols,'col',min=str(i+1),max=str(i+1),width=str(max(13,min(28,len(title)+4))),customWidth='1')
    data=SubElement(sheet,'sheetData')
    def column(i):
        name=''
        while i:i,n=divmod(i-1,26);name=chr(65+n)+name
        return name
    for index,values in enumerate([headers,*rows],1):
        row=SubElement(data,'row',r=str(index))
        for j,value in enumerate(values,1):
            style=1 if index==1 else 2 if isinstance(value,(float,int)) else 0
            if index>1 and j==1 and colors[index-2] in palette:style=3+palette.index(colors[index-2])
            c=SubElement(row,'c',r=column(j)+str(index),s=str(style))
            if isinstance(value,(float,int)) and not isinstance(value,bool) and math.isfinite(value):SubElement(c,'v').text=repr(value)
            elif value is not None:
                c.set('t','inlineStr');SubElement(SubElement(c,'is'),'t').text=str(value)
    SubElement(sheet,'autoFilter',ref='A1:'+column(len(headers))+str(len(rows)+1))
    workbook=Element('workbook',xmlns=ns,attrib={'xmlns:r':docrel});sheets=SubElement(workbook,'sheets');SubElement(sheets,'sheet',name='Энергии',sheetId='1',attrib={'r:id':'rId1'})
    relationships=Element('Relationships',xmlns=rel);SubElement(relationships,'Relationship',Id='rId1',Type=docrel+'/worksheet',Target='worksheets/sheet1.xml');SubElement(relationships,'Relationship',Id='rId2',Type=docrel+'/styles',Target='styles.xml')
    package=Element('Relationships',xmlns=rel);SubElement(package,'Relationship',Id='rId1',Type=docrel+'/officeDocument',Target='xl/workbook.xml')
    content=Element('Types',xmlns='http://schemas.openxmlformats.org/package/2006/content-types');SubElement(content,'Default',Extension='rels',ContentType='application/vnd.openxmlformats-package.relationships+xml');SubElement(content,'Default',Extension='xml',ContentType='application/xml')
    for name,kind in [('workbook','spreadsheetml.sheet.main'),('worksheets/sheet1','spreadsheetml.worksheet'),('styles','spreadsheetml.styles')]:SubElement(content,'Override',PartName='/xl/'+name+'.xml',ContentType='application/vnd.openxmlformats-officedocument.'+kind+'+xml')
    path=Path(path);temporary=path.with_suffix(path.suffix+'.tmp')
    try:
        with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for name,node in [('[Content_Types].xml',content),('_rels/.rels',package),('xl/workbook.xml',workbook),('xl/_rels/workbook.xml.rels',relationships),('xl/styles.xml',styles),('xl/worksheets/sheet1.xml',sheet)]:z.writestr(name,xml(node))
        temporary.replace(path)
    finally:temporary.unlink(missing_ok=True)
    return path
