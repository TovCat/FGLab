"""Geometry origins from immutable calculation snapshots, never current UI state."""
from pathlib import Path,PureWindowsPath
import json


def geometry_sources(data):
    result=[]
    def add(role,value,detail=''):
        if isinstance(value,str) and value.strip() and not any(r['role']==role and r['file']==value for r in result):result.append({'role':role,'file':value,'detail':detail})
    if not isinstance(data,dict):return result
    settings=data.get('settings',{});settings=settings if isinstance(settings,dict) else {}
    cif=data.get('source_cif') or data.get('cif') or settings.get('cif')
    if data.get('mode')=='dimer':cif=None # only explicit A/B sources establish dimer provenance
    central=data.get('central');detail=''
    if central is not None:
        try:detail='молекула ячейки '+str(int(central)+1)
        except (ValueError,TypeError):pass
    block=data.get('block') or settings.get('block')
    if block:detail+=('; ' if detail else '')+'блок '+str(block)
    add('Кристалл',cif,detail)
    photo=data.get('study')
    if isinstance(photo,dict) and photo.get('format')=='FGLab-photophysics':
        obj=photo.get('molecule',{});add('Молекула',obj.get('source'),obj.get('name',''))
    molecule=data.get('molecule')
    if isinstance(molecule,dict):add('Молекула',molecule.get('source'),molecule.get('name',''))
    else:add('Молекула',data.get('source'),str(molecule or ''))
    for key in ('a','b'):
        value=data.get(key)
        if isinstance(value,dict):add('Молекула '+key.upper(),value.get('source'),str(value.get('name') or '')+'; расчётные координаты сохранены в input.json')
    docking=data.get('docking')
    if isinstance(docking,dict):
        for key,role in (('surface','Подложка'),('molecule','Гость')):
            obj=docking.get(key)
            if isinstance(obj,dict):add(role,obj.get('source'),'применены параметры построения / позы из input.json')
    for key in ('source_scf','source_folder','source_surface'):add('Исходная поверхность' if key=='source_surface' else 'Исходный SCF',data.get(key),'геометрия сохранённого расчёта')
    sources=data.get('geometry_sources',[])
    for item in sources if isinstance(sources,list) else []:
        if isinstance(item,dict):add(str(item.get('role','Геометрия')),item.get('file'),str(item.get('detail','')))
    return result


def source_description(folder,summary):
    records=geometry_sources(summary)
    for name in ('input.json','settings.json'):
        try:
            data=json.loads((Path(folder)/name).read_text(encoding='utf8'))
            if name=='settings.json':data={'settings':data}
            for record in geometry_sources(data):
                if not any(r['role']==record['role'] and r['file']==record['file'] for r in records):records.append(record)
        except (OSError,ValueError,TypeError):continue
    if not records:return 'Источник геометрии: сохранённые координаты в папке расчёта; исходный файл в этой версии не зафиксирован.\n'
    lines=['Источники геометрии:']
    for r in records:
        file=r['file'];name=PureWindowsPath(file).name if '\\' in file else Path(file).name
        lines.append(r['role']+': '+name+(' — '+r['detail'] if r['detail'] else '')+'\n  '+file)
    if summary.get('optimized'):lines.append('Итоговая геометрия оптимизирована; источник выше — исходная структура.')
    return '\n'.join(lines)+'\n'
