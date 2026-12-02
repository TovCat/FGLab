"""Interface-only palettes transcribed from the user's theme gallery."""
import re
from functools import lru_cache
THEMES={
'nord':dict(name='Arctic Nord',shell='#2E3440',sidebar='#3B4252',panel='#3B4252',raised='#434C5E',ink='#ECEFF4',muted='#D8DEE9',outline='#4C566A',accent='#88C0D0',selected='#4C566A',good='#A3BE8C',accentInk='#20303C'),
'graphite':dict(name='Graphite Blue',shell='#151A22',sidebar='#19212E',panel='#1D2430',raised='#242E3B',ink='#EBF1F9',muted='#9DACC0',outline='#354252',accent='#709FF8',selected='#2C415B',good='#67C7A3',accentInk='#111A28'),
'studio':dict(name='Light Studio',shell='#EEF3F8',sidebar='#F9FBFE',panel='#F9FBFE',raised='#FFFFFF',ink='#243449',muted='#6E8094',outline='#D5E0EC',accent='#3775D6',selected='#E1ECFD',good='#13876F',accentInk='#FFFFFF'),
 'teal':dict(name='Paper & Teal',shell='#F4F6F3',sidebar='#FBFCF9',panel='#FAFCFA',raised='#FFFFFF',ink='#283840',muted='#738184',outline='#DCE5E1',accent='#118B80',selected='#E0F0EC',good='#169D6F',accentInk='#FFFFFF'),
'mocha':dict(name='Catppuccin Mocha',shell='#1E1E2E',sidebar='#181825',panel='#242438',raised='#313244',ink='#CDD6F4',muted='#A6ADC8',outline='#45475A',accent='#CBA6F7',selected='#393452',good='#A6E3A1',accentInk='#1E1E2E'),
'copper':dict(name='Carbon Copper',shell='#1C2228',sidebar='#252C33',panel='#252C33',raised='#333C45',ink='#F0EEE7',muted='#B0BEC4',outline='#46535C',accent='#EBA56A',selected='#3E3A36',good='#85CBAF',accentInk='#2A1D16')}
# Presets describe both the outer shell and the workbench. Graphite retains
# the approved mixed appearance; the dark variant uses the shell throughout.
THEMES['graphite_dark']=dict(THEMES['graphite'],name='Graphite Blue · тёмные панели')
THEMES['nord_paper']=dict(THEMES['nord'],name='Arctic Nord · светлые панели')
PAPER_WORKBENCH={'graphite','nord_paper'}
def workbench_tone(p,reference,role):
    return reference if p['paperWorkbench'] else p[role]

def theme_caption(key):
    return 'Graphite Blue · светлые панели' if key=='graphite' else THEMES[key]['name']

LABELS={'shell':'Фон приложения','sidebar':'Навигация / шапка','panel':'Панели','raised':'Поля и кнопки','ink':'Основной текст','muted':'Вторичный текст','outline':'Границы','accent':'Акцент','selected':'Выделение','good':'Готовность','accentInk':'Текст акцента'}

CUSTOM_PALETTES=('Своя 1','Своя 2','Своя 3')
def custom_default():
    return dict(gui_theme='graphite',gui_light_panels=True,gui_colors={})

def contrast(a,b):
    def lum(color):
        v=[int(color[i:i+2],16)/255 for i in (1,3,5)]
        return sum(w*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4) for w,x in zip((.2126,.7152,.0722),v))
    a,b=sorted((lum(a),lum(b)))
    return (b+.05)/(a+.05)

def readable(ink,fill):
    if contrast(ink,fill)>=4.5:return ink
    return max(('#000000','#ffffff'),key=lambda color:contrast(color,fill))

def validate(theme,colors):
    if theme not in THEMES and theme!='custom':raise ValueError('Неизвестная тема GUI.')
    if not isinstance(colors,dict) or any(k not in LABELS or not isinstance(v,str) or re.fullmatch(r'#[0-9a-fA-F]{6}',v) is None for k,v in colors.items()):raise ValueError('Цвет интерфейса: #RRGGBB.')
    return theme,dict(colors)

THEME_CHOICES=('graphite','nord','mocha','copper','teal','studio')
DEFAULT_LIGHT={'graphite':True,'teal':True,'studio':True}

def selection(p):
    key=p.get('gui_theme','graphite')
    legacy={'graphite_dark':('graphite',False),'nord_paper':('nord',True),'custom':('nord',False)}
    theme,light=legacy.get(key,(key,DEFAULT_LIGHT.get(key,False)))
    return theme,theme=='studio' or bool(p.get('gui_light_panels',light) if p.get('gui_light_panels') is not None else light)

def mix(a,b,t):
    return '#'+''.join(f'{round((1-t)*int(a[i:i+2],16)+t*int(b[i:i+2],16)):02x}' for i in (1,3,5))

def palette(preferences=None):
    p=preferences or {};theme,light=selection(p)
    return _cached_palette(theme,light,tuple(sorted((p.get('gui_colors') or {}).items()))).copy()

@lru_cache(maxsize=64)
def _cached_palette(theme,light,overrides):
    p={'gui_colors':dict(overrides)}
    key=('graphite' if light else 'graphite_dark') if theme=='graphite' else 'nord_paper' if theme=='nord' and light else theme
    base=dict(THEMES.get(key,THEMES['graphite']))
    mixed=light and theme in ('graphite','nord','mocha','copper')
    if theme=='teal' and not light:
        base.update(shell='#182323',sidebar='#1b2929',panel='#223332',raised='#2a403e',ink='#eaf4f1',muted='#b3cfca',outline='#41605c',accent='#54b8a9',selected='#30504c',accentInk='#132e2a')
    base.update(p.get('gui_colors',{}))
    panel_accent=base['accent'] if theme in ('graphite','nord') else mix('#243c40',base['accent'],.65)
    base.update(paperWorkbench=mixed, workPaper='#edf2ef' if mixed else base['shell'],
                workCard='#ffffff' if mixed else base['raised'],workInk='#23363d' if mixed else base['ink'],
                workAccent=('#176e72' if theme in ('graphite','nord') else panel_accent) if mixed else base['accent'],workRule='#d6e1dc' if mixed else base['outline'],
                workSelected='#e5f2ed' if mixed else base['selected'])
    a=[int(base['ink'][i:i+2],16) for i in (1,3,5)];b=[int(base['panel'][i:i+2],16) for i in (1,3,5)]
    base['disabled']='#'+''.join(f'{round(x*.48+y*.52):02x}' for x,y in zip(a,b))
    base['bad']='#BF616A' if key not in ('studio','teal') else '#B43B48'
    # Studio Rail roles. Exact reference values belong to Graphite; other themes
    # derive them from their own palette, including every custom color role.
    base.update(indicatorInk=base['muted'],navParentInk=base['ink'],hoverInk=base['ink'],toolHoverBorder=base['accent'],footerBorder=base['outline'],transferRule=base['outline'],captionBorder=base['outline'],header=base['sidebar'],headerButton=base['raised'],headerBorder=base['outline'],navBorder=base['outline'],headerButtonBorder=base['outline'],transferBorder=base['outline'],actionBorder=base['accent'],
                toolbar=base['panel'],tool=base['raised'],toolHover=base['selected'],toolBorder=base['outline'],
                toolActive=base['selected'],toolActiveBorder=base['accent'],toolInk=base['ink'],toolActiveInk=base['ink'],
                hover=base['selected'],navHover=base['raised'],navInk=base['muted'],navActiveInk=base['ink'],navCaption=base['muted'],
                footer=base['shell'],footerInk=base['muted'],editorBorder=base['outline'],toolbarBorder=base['outline'],groupBorder=base['outline'],
                groupInk=base['muted'],transfer=base['raised'],transferHover=base['selected'],transferInk=base['ink'],
                action=base['accent'],actionHover=base['selected'],actionInk=base['accentInk'],formula=base['ink'],instruction=base['muted'],
                wordmark=base['ink'],wordmarkAccent=base['accent'],caption=base['sidebar'],captionInk=base['muted'])
    base.update({role:base[source] for role,source in {'studioBar': 'panel', 'studioBarBorder': 'outline', 'studioPanel': 'panel', 'studioPanelBorder': 'outline', 'studioControl': 'raised', 'studioSegment': 'raised', 'studioElement': 'raised', 'studioControlBorder': 'outline', 'studioHover': 'selected', 'studioPressed': 'selected', 'studioInk': 'ink', 'studioSelectedInk': 'ink', 'studioElementSelectedInk': 'ink', 'studioField': 'shell', 'studioFieldBorder': 'outline', 'studioFieldInk': 'ink', 'studioCoordinateField': 'shell', 'studioCoordinateInk': 'ink', 'studioHeading': 'muted', 'studioSection': 'muted', 'studioLabel': 'muted', 'studioCoordinateLabel': 'muted', 'studioFormula': 'ink', 'studioChip': 'raised', 'studioChipBorder': 'outline', 'studioChipInk': 'ink', 'studioPrimary': 'accent', 'studioPrimaryHover': 'selected', 'studioPrimaryBorder': 'accent', 'studioPrimaryInk': 'accentInk', 'studioPill': 'raised', 'studioPillBorder': 'outline', 'studioPillInk': 'muted', 'studioGood': 'panel', 'studioGoodBorder': 'good', 'studioGoodInk': 'good'}.items()})
    base.update(studioHintInk=base['muted'],studioGroupInk=base['muted'],studioDivider=base['outline'],studioSeparator=base['outline'],studioSummaryInk=base['ink'],studioMoreField=base['raised'],studioMoreInk=base['muted'])
    base.update(moleculeCaption=base['muted'],moleculeLabel=base['muted'],moleculeRule=base['outline'],moleculeResultInk=base['ink'],moleculeActiveInk=base['ink'],moleculeGood=base['good'],moleculeBad=base['bad'])
    if key=='graphite':
        base.update(moleculeCaption='#95A7BB',moleculeLabel='#90A2B6',moleculeRule='#334252',moleculeResultInk='#C0CCDA',moleculeActiveInk='#D6E5FF',moleculeGood='#67C7A3',moleculeBad='#D97878')
        base.update(indicatorInk='#B2BFD0',navParentInk='#ECF2FF',hoverInk='#FFFFFF',toolHoverBorder='#5D738D',footerBorder='#2E3C4D',transferRule='#2C3849',captionBorder='#273443',header='#1A2230',headerButton='#273344',headerBorder='#2C3949',navBorder='#2D3948',headerButtonBorder='#3C4A5D',transferBorder='#3A495A',actionBorder='#447C86',toolbar='#202937',tool='#293544',
                    toolHover='#394A5E',toolBorder='#3A4758',toolActive='#344D6C',toolActiveBorder='#659AF2',
                    toolInk='#B9C7D8',toolActiveInk='#B9D3FF',hover='#303D50',navHover='#273547',navInk='#ADB9CA',
                    navActiveInk='#E6F0FF',navCaption='#8497AC',footer='#151C26',footerInk='#8E9EB0',editorBorder='#324052',
                    toolbarBorder='#3C4857',groupBorder='#374453',groupInk='#98A8BC',transfer='#263341',transferHover='#37485C',
                    transferInk='#D4DEEB',action='#346C76',actionHover='#42818A',actionInk='#ECFFFB',formula='#CBD7E4',
                    instruction='#8297AB',wordmark='#F2F7FF',wordmarkAccent='#83A9F7',caption='#111721',captionInk='#A5B3C4',bad='#DC7B7B')
        base.update({'studioBar': '#1C2532', 'studioBarBorder': '#303E4E', 'studioPanel': '#202A37', 'studioPanelBorder': '#344252', 'studioControl': '#263341', 'studioSegment': '#25313F', 'studioElement': '#293644', 'studioControlBorder': '#39485A', 'studioHover': '#35465A', 'studioPressed': '#3C4D61', 'studioInk': '#C5D2E2', 'studioSelectedInk': '#C8DCFF', 'studioElementSelectedInk': '#E8F1FF', 'studioField': '#141C26', 'studioFieldBorder': '#3A4959', 'studioFieldInk': '#E7EDF5', 'studioCoordinateField': '#151E29', 'studioCoordinateInk': '#DFEAF6', 'studioHeading': '#9AADC3', 'studioSection': '#8B9FB6', 'studioLabel': '#9DAEC1', 'studioCoordinateLabel': '#8194A9', 'studioFormula': '#EAF2FF', 'studioChip': '#293748', 'studioChipBorder': '#3A4A5E', 'studioChipInk': '#B8C9DD', 'studioPrimary': '#2F526F', 'studioPrimaryHover': '#3B6385', 'studioPrimaryBorder': '#4C7198', 'studioPrimaryInk': '#EAF3FF', 'studioPill': '#202B38', 'studioPillBorder': '#354558', 'studioPillInk': '#9FB0C3', 'studioGood': '#1C332D', 'studioGoodBorder': '#2E5C4C', 'studioGoodInk': '#90D9B8'})
        base.update(studioHintInk='#7C8B91',studioGroupInk='#7F93AA',studioDivider='#354353',studioSeparator='#3A4859',studioSummaryInk='#C1CEDD',studioMoreField='#25313F',studioMoreInk='#AEBED0')
    if mixed:
        paper='#edf2ef';tint=paper if theme in ('graphite','nord') else mix(paper,base['accent'],.07)
        base.update(workPaper=tint,workCard='#ffffff',workRule=mix('#d6e1dc',base['accent'],.12),
                    workSelected=mix('#e5f2ed',base['accent'],.16))
        if theme in ('mocha','copper'):
            base.update(studioPanel=tint,studioPanelBorder=base['workRule'],studioBar=tint,
                        studioBarBorder=base['workRule'],studioInk='#263d45',studioSelectedInk='#263d45',
                        studioField='#ffffff',studioFieldBorder=base['workRule'],studioFieldInk='#263d45',
                        studioCoordinateField='#ffffff',studioCoordinateInk='#263d45',studioFormula='#263d45',
                        studioLabel='#466066',studioCoordinateLabel='#466066',studioHeading='#466066',
                        studioChip='#ffffff',studioChipInk='#466066',studioChipBorder=base['workRule'])
    if p.get('gui_colors'):
        # Semantic derived roles must reflect the editable base colors too.
        for role,source in {'header':'sidebar','caption':'sidebar','wordmark':'ink','wordmarkAccent':'accent',
            'navInk':'muted','navActiveInk':'ink','navCaption':'muted','navBorder':'outline','action':'accent',
            'actionInk':'accentInk','indicatorInk':'muted','footer':'shell','footerInk':'muted'}.items():
            if source in p['gui_colors']:base[role]=base[source]
    # Match ink to the surface used by the actual checked/primary controls.
    # Some derived roles share a palette with the controls' icons.
    for ink,fill in (('selectionInk','selected'),('studioSelectedInk','toolActive'),
                     ('toolActiveInk','toolActive'),('actionInk','action'),
                     ('studioPrimaryInk','studioPrimary'),('navActiveInk','selected'),
                     ('studioInk','studioControl'),('workInk','workPaper')):
        base[ink]=readable(base.get(ink,base['ink']),base[fill])
    # Keep both the application rail and native caption dark even for a
    # white workspace; derive their hue from the selected theme.
    for role,ink in [('header','wordmark'),('caption','captionInk')]:
        if contrast('#ffffff',base[role])<4.5:base[role]=mix('#151a22',base[role],.24)
        base[ink]=readable(base[ink],base[role])
    base['wordmarkAccent']=readable(base['wordmarkAccent'],base['header'])
    return base
