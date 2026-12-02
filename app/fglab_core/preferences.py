"""Machine preferences are independent of project/calculation snapshots."""
from pathlib import Path
import json,math,os,re,tempfile
from .colors import SYMBOLS,DEFAULT_COLORS,set_colors
from .models import InputError,integer_value
from . import surface_colors
from .task_resources import total_gb

def config_path():
    if os.environ.get('FGLAB_CONFIG_FILE'):return Path(os.environ['FGLAB_CONFIG_FILE']).expanduser()
    base=Path(os.environ.get('APPDATA',Path.home()/'AppData/Roaming')) if os.name=='nt' else Path(os.environ.get('XDG_CONFIG_HOME',Path.home()/'.config'))
    return base/'FGLab'/'preferences.json'
def default_project_directory():return str(Path.home()/'Documents'/'FGLab'/'Projects')
DEFAULT_QUICK_ELEMENTS=('C','N','O','S','P','F','Cl','Br')
MAX_QUICK_ELEMENTS=15
def defaults():return {'gui_theme':'graphite','gui_colors':{},'quick_elements':list(DEFAULT_QUICK_ELEMENTS),'solvent_recent':[],'gui_light_panels':None,'gui_palettes':{},'gui_palette_name':'','gui_sidebar':True,'gui_reduced_motion':False,'update_check_on_startup':True,'orca_acceleration':'rijcosx','orca_grid':2,'solvation_model':'cpcm','renderer_mode':'gpu','aa_mode':'auto','aa_adaptive':True,'aa_frame_ms':40.,'update_check_hours':24.,'projects_directory':default_project_directory(),'png_scale':2.,'charge_colors':dict(surface_colors.DEFAULT_COLORS),'isosurface_colors':dict(surface_colors.DEFAULT_COLORS),'atom_detail':24,'schema_version':1,'cores':min(4,os.cpu_count() or 1),'memory_gb':total_gb(min(4,os.cpu_count() or 1),512),'memory_per_core_mb':512,'atom_colors':dict(DEFAULT_COLORS)}
def validate(data):
    result=defaults();result.update({k:v for k,v in data.items() if k in result})
    from .gui_themes import validate as validate_gui
    result['gui_theme'],result['gui_colors']=validate_gui(result['gui_theme'],result['gui_colors'])
    from .gui_themes import selection
    if result['gui_light_panels'] is not None and not isinstance(result['gui_light_panels'],bool):raise InputError('Светлые панели: логическое значение.')
    result['gui_theme'],result['gui_light_panels']=selection(result)
    presets=result['gui_palettes']
    if not isinstance(presets,dict) or len(presets)>67:raise InputError('Некорректный список палитр.')
    for name,preset in presets.items():
        if not isinstance(name,str) or not 0<len(name)<=64 or not isinstance(preset,dict) or not isinstance(preset.get('gui_light_panels'),bool):raise InputError('Некорректная пользовательская палитра.')
        validate_gui(preset.get('gui_theme'),preset.get('gui_colors'))
    if result['gui_palette_name'] not in presets:result['gui_palette_name']=''

    for key,label in [('gui_sidebar','Панель режимов'),('gui_reduced_motion','Уменьшить движение'),('update_check_on_startup','Проверка обновлений при запуске')]:
        if not isinstance(result[key],bool):raise InputError(label+': логическое значение.')
    items=result['quick_elements']
    if not isinstance(items,list) or any(not isinstance(x,str) or x not in SYMBOLS for x in items):raise InputError('Панель элементов: неизвестный атом.')
    result['quick_elements']=list(dict.fromkeys(items))[:MAX_QUICK_ELEMENTS]
    from .orca_solvents import resolve
    solvent_recent=result['solvent_recent']
    if not isinstance(solvent_recent,list):raise InputError('Некорректный список недавних растворителей.')
    recent=[]
    for name in solvent_recent[:12]:
        try:
            value=resolve(name)[0]
            if value!='gas' and value not in recent:recent.append(value)
        except ValueError:pass
    result['solvent_recent']=recent
    from .orca_input import identity
    result['orca_grid']=integer_value(result['orca_grid'],'ORCA DEFGRID')
    identity(result)
    if result['solvation_model'] not in ('cpcm','smd','cosmo'):raise InputError('Неизвестная модель среды.')
    if result['schema_version']!=1:raise InputError('Неизвестная версия настроек.')
    result['update_check_hours']=float(result['update_check_hours'])
    if not math.isfinite(result['update_check_hours']) or not 24<=result['update_check_hours']<=8760:raise InputError('Интервал проверки обновлений: 24…8760 часов.')
    from .task_resources import requested
    resources=requested(result);result.update(resources)
    if result['cores']>max(1,os.cpu_count() or 1):raise InputError('Число ядер CPU превышает доступное.')
    result['png_scale']=float(result['png_scale'])
    if not math.isfinite(result['png_scale']) or not 1<=result['png_scale']<=8:raise InputError('Множитель PNG: 1…8.')
    result['atom_detail']=integer_value(result['atom_detail'],'Детализация атомов')
    if not 8<=result['atom_detail']<=48:raise InputError('Детализация атомов: 8…48.')
    if result['renderer_mode'] not in ('cpu','gpu'):raise InputError('Неизвестный 3D-рендерер.')
    if result['aa_mode'] not in ('auto','off','2','4','8'):raise InputError('Неизвестный режим сглаживания.')
    if not isinstance(result['aa_adaptive'],bool):raise InputError('Автоматическое сглаживание: логическое значение.')
    result['aa_frame_ms']=float(result['aa_frame_ms'])
    if not math.isfinite(result['aa_frame_ms']) or not 16<=result['aa_frame_ms']<=200:raise InputError('Порог кадра: 16…200 мс.')
    directory=result['projects_directory']
    if not isinstance(directory,str) or not directory.strip():raise InputError('Укажите папку проектов по умолчанию.')
    result['projects_directory']=str(Path(directory).expanduser().resolve())
    iso=result['isosurface_colors']
    if not isinstance(iso,dict) or set(iso)!=set(surface_colors.DEFAULT_COLORS) or any(not isinstance(c,str) or re.fullmatch(r'#[0-9a-fA-F]{6}',c) is None for c in iso.values()):raise InputError('Некорректные цвета изоповерхностей.')
    result['isosurface_colors']=dict(iso)
    charge=result['charge_colors']
    if not isinstance(charge,dict) or set(charge)!=set(surface_colors.DEFAULT_COLORS) or any(not isinstance(c,str) or re.fullmatch(r'#[0-9a-fA-F]{6}',c) is None for c in charge.values()):raise InputError('Некорректные цвета зарядов.')
    result['charge_colors']=dict(charge)
    colors=result['atom_colors']
    if not isinstance(colors,dict) or any(k not in SYMBOLS or not isinstance(v,str) or re.fullmatch(r'#[0-9a-fA-F]{6}',v) is None for k,v in colors.items()):raise InputError('Некорректные цвета атомов.')
    result['atom_colors']={**DEFAULT_COLORS,**colors};return result
def load():
    try:
        data=json.loads(config_path().read_text(encoding='utf8'))
        hours=float(data.get('update_check_hours',24))
        if 1<=hours<24:data['update_check_hours']=24.
        return validate(data),None
    except FileNotFoundError:return defaults(),None
    except (OSError,ValueError,TypeError,AttributeError) as error:return defaults(),'Настройки сброшены: '+str(error)
def save(data,apply_graphics=True):
    data=validate(data);path=config_path();path.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix='.preferences-',suffix='.json',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf8') as stream:json.dump(data,stream,ensure_ascii=False,indent=2,allow_nan=False)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)
    if apply_graphics:
        set_colors(data['atom_colors']);surface_colors.set_colors(data['isosurface_colors'])
        from .antialias import configure_all
        configure_all(data)
    return data
