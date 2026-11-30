"""Stdlib-only project catalogue, including older result layouts."""
from pathlib import Path
import json

MODE_NAMES={'vibronic':'Вибронные спектры','epr':'ЭПР','nmr':'ЯМР-спектр','excited_opt':'Оптимизация возбуждённого состояния','hirshfeld_esp':'ESP на поверхности Хиршфельда','hirshfeld':'Поверхность Хиршфельда','framework':'Сетка взаимодействий','dimer':'Энергия димера',
            'energy':'Энергия молекулы','optimize':'Оптимизация геометрии','orbitals':'Молекулярные орбитали',
            'uv':'УФ-спектр','pes':'Скан потенциальной энергии','frequencies':'Частоты и термохимия',
            'reorganization':'Энергия реорганизации','properties':'Свойства молекулы','ir':'ИК-спектр и частоты','gibbs':'Энергия Гиббса образования','polarizability':'Поляризуемость','ip_ea':'Потенциалы ионизации и сродство к электрону','charges':'Анализ зарядов','transport':'Подвижность зарядов'}
FILE_NAMES={'.fplotproj':'Книга Plot Studio: листы, графики, обработка и макеты.','.fplot':'Редактируемая научная иллюстрация FGLab Plot Studio.','.f2d':'Редактируемая 2D-химическая структура FGLab.','.cif':'Кристаллическая структура: параметры ячейки, симметрия и атомные координаты.',
            '.xyz':'Молекулярные геометрии в декартовых координатах (Å).',
            '.cube':'Объёмная скалярная сетка, например орбиталь или электронная плотность.',
            '.cub':'Объёмная скалярная сетка, например орбиталь или электронная плотность.',
            '.sdf':'Молекулярные структуры и связи (SDF).','.mol':'Молекулярная структура и связи (MOL).',
            '.mol2':'Молекулярная структура и связи (MOL2).','.pdb':'Атомные координаты (PDB).'}


def calculation_record(folder):
    folder=Path(folder);data={};errors=[];metadata=None
    for name in ('summary.json','summary.partial.json','framework.partial.json','input.json','settings.json'):
        p=folder/name
        if not p.is_file():continue
        try:
            value=json.loads(p.read_text(encoding='utf8'))
            if not isinstance(value,dict):raise ValueError('ожидался объект JSON')
            data=value;metadata=name;break
        except (ValueError,OSError) as error:errors.append(name+': '+str(error))
    try:status=(folder/'STATUS.txt').read_text().strip()
    except OSError:status='UNKNOWN'
    unsupported=False
    from .orca_policy import reject_removed_backend,require_molecular_result
    try:
        reject_removed_backend(data)
        if data.get('format')=='FGLab-molecule-result':require_molecular_result(data)
    except ValueError as error:unsupported=True;errors.append(str(error))
    settings=data.get('settings',{});settings=settings if isinstance(settings,dict) else {}
    fmt=data.get('format','');mode=data.get('calculation') or settings.get('calculation') or data.get('mode','')
    mode=str(mode)
    if (folder/'potential.npz').is_file():kind='potential';label='Карта потенциала'
    elif fmt in ('FGLab-interaction-result','FGLab-interaction') or (folder/'interaction.npz').is_file():kind='interaction';label='Взаимодействие с поверхностью'
    elif fmt in ('FGLab-molecule-result','FGLab-molecule'):kind='molecule';label=MODE_NAMES.get(mode,mode or 'Расчёт молекулы')
    elif fmt=='FGLab-polymer-preparation':kind='polymer-preparation';label='Полимер · геометрическая подготовка ORCA'
    elif fmt=='FGLab-polymer-series':kind='polymer';label='Полимер · ряд и экстраполяция'
    elif fmt=='FGLab-fukui-states':kind='fukui';label='Функции Фукуи · зарядовые состояния'
    elif fmt=='FGLab-density-postprocessing':kind='density-postprocessing';label='Постпроцессинг · '+mode
    elif fmt=='FGLab-atomic-references':kind='atomic-density';label='Атомные HF-плотности для поверхности Хиршфельда'
    elif fmt=='FGLab-crystal-analysis':kind='crystal-analysis';label='Кристалл: BFDH / Rugosity'
    elif fmt=='FGLab-photophysics':kind='photophysics';label='Фотофизика · '+data.get('name','исследование')
    elif fmt=='FGLab-exciton':kind='exciton';label='Экситоны: состояния / спектр / диффузия'
    elif fmt=='FGLab-transport':kind='transport';label=MODE_NAMES['transport']
    elif fmt=='FGLab-intermolecular' or mode in ('hirshfeld','framework','dimer'):kind='intermolecular';label=MODE_NAMES.get(mode,'Межмолекулярный расчёт')
    else:kind='unknown';label='Расчёт / рабочая папка'
    if kind=='molecule' and data.get('optimized') and mode=='orbitals':mode='optimize';label=MODE_NAMES['optimize']
    instance=data.get('workflow_instance')
    if instance and instance.get('ordinal',1)>1:label+=' №'+str(instance['ordinal'])
    from .calculation_description import parameters
    try:details=parameters(folder,data,kind,mode)
    except (ValueError,TypeError,KeyError,AttributeError) as error:details='Часть параметров не прочитана из метаданных: '+str(error)+'\n'
    description=f'{label}.\nСостояние: {status}.\n'+details+'\n'
    from .provenance import source_description
    description+=source_description(folder,data)
    description+='Папка: '+str(folder)
    if errors:description+='\nПовреждённые метаданные: '+'; '.join(errors)
    return {'folder':str(folder),'name':folder.name,'mode':mode,'status':status,'format':fmt,'kind':kind,'label':label,'description':description,'metadata':metadata,'unsupported':unsupported}


def without_references(document,removed):
    """Clear live selections of removed objects; retain other stored results."""
    removed=Path(removed).resolve()
    def matches(value):
        if not isinstance(value,str) or not value:return False
        try:return Path(value).resolve().is_relative_to(removed)
        except (OSError,ValueError):return False
    def prune(value):
        if isinstance(value,dict):
            # Embedded structures must not silently resurrect a deleted input.
            if matches(value.get('source')) and ('elements' in value or 'molecules' in value):return None
            return {k:prune(v) for k,v in value.items()}
        if isinstance(value,list):return [new for v in value if (new:=prune(v)) is not None]
        return '' if matches(value) else value
    return prune(document)


def successful_record(record):
    if record.get('unsupported'):return False
    if record.get('kind')=='polymer':return True # Includes resumable, interrupted series; status remains explicit.
    status=str(record['status']).upper()
    if record.get('kind')=='interaction' and status=='PARTIAL_FAILED_POINTS':return (Path(record['folder'])/'interaction.npz').is_file()
    if any(word in status for word in ('FAIL','STOP','RUNNING','CANCEL','INCOMPLETE','ERROR')):return False
    return status in ('COMPLETE','COMPLETED','CONVERGED','PRELIMINARY_NOT_CONVERGED','PRELIMINARY_PBC_NOT_CONVERGED')
