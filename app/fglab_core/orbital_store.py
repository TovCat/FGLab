"""ORCA state files, portable WFX and offline native field exports."""
from pathlib import Path
import json,math,shutil
import numpy as np
from .models import InputError,BOHR,integer_value
from .project_store import atomic_json


def save(result,folder,log=print,prepare_viewer=True):
    if prepare_viewer and result.get('orbitals'):
        try:
            from .orbital_export import prepare
            result['viewer_export']=prepare(result,log)
        except (OSError,ValueError,RuntimeError,ImportError) as error:
            result['viewer_export']={'available':False,'error':str(error)};log('Предупреждение: локальный экспорт волновой функции недоступен: '+str(error))
    folder=Path(folder);state=folder/'orca_state';source=Path(result['folder']);state.mkdir(parents=True,exist_ok=True)
    if state.resolve()!=source.resolve():
        for name in ('job.gbw','job.scfp','job.scfr','job.densities','job.densitiesinfo','job.wfx','job.json','job.hess','job.inp','orca.out','result.json','request.json','job.property.json','job.property.txt','environment.pc','viewer-export.json'):
            if (source/name).is_file():shutil.copy2(source/name,state/name)
    atomic_json(folder/'wavefunction.json',{'format':'FGLab-ORCA-state','schema_version':2,'engine':'ORCA','directory':'orca_state','result':{k:v for k,v in result.items() if k!='folder'}})
    return state

def load(folder):
    folder=Path(folder).resolve()
    if not (folder/'wavefunction.json').is_file() and (folder/'quantum/result.json').is_file() and (folder/'quantum/job.gbw').is_file():
        result=json.loads((folder/'quantum/result.json').read_text(encoding='utf8'));result['folder']=str(folder/'quantum');return result
    doc=json.loads((folder/'wavefunction.json').read_text(encoding='utf8'))
    if doc.get('format')!='FGLab-ORCA-state' or doc.get('schema_version')!=2 or doc.get('engine')!='ORCA':raise InputError('Поддерживается только сохранённое состояние ORCA. Старые результаты Psi4 не поддерживаются; выполните новый расчёт ORCA.')
    state=(folder/doc['directory']).resolve()
    if state.parent!=folder:raise InputError('Недопустимый путь ORCA state.')
    result=dict(doc['result']);result['folder']=str(state)
    if not (state/'job.gbw').is_file():raise InputError('Не найден сохранённый ORCA GBW.')
    return result

def cube_workspace(xyz,spacing):
    from .geometry_memory import require_memory
    require_memory(math.prod(math.ceil(float(v)/spacing)+1 for v in np.ptp(xyz,axis=0)+6)*8,'Рабочая сетка CUBE ORCA')

def plot_block(xyz,spacing,commands):
    origin=(np.min(xyz,axis=0)-3)/BOHR;upper=(np.max(xyz,axis=0)+3)/BOHR;shape=np.ceil((upper-origin)/(spacing/BOHR)).astype(int)+1
    return ['%plots',' Format Gaussian_Cube']+[f' dim{i+1} {int(shape[i])}\n min{i+1} {origin[i]:.12f}\n max{i+1} {upper[i]:.12f}' for i in range(3)]+commands+['end']

def native_plots(result,settings,folder,spacing,commands):
    from .orca_backend import calculate
    return calculate(result['elements'],result['geometry_a'],result['charge'],result['multiplicity'],settings,folder,restart=Path(result['folder'])/'job.gbw',plots=plot_block(np.array(result['geometry_a']),spacing,commands),point_charges=stored_field(result))

def stored_field(result):
    path=Path(result['folder'])/'environment.pc'
    if not path.is_file():return None
    field=np.loadtxt(path,skiprows=1,ndmin=2);field[:,1:]/=BOHR
    return field

def settings_for(result,cores,memory_gb,memory_per_core_mb=None):
    request=json.loads(Path(result['folder'],'request.json').read_text());settings=request.get('settings')
    if not isinstance(settings,dict) or not settings.get('functional') or not settings.get('basis'):raise InputError('Не сохранён точный уровень теории ORCA; автоматический SCF/выбор другого метода запрещён.')
    settings=dict(settings);settings.update(cores=integer_value(cores,'Ядра'),memory_gb=float(memory_gb))
    if memory_per_core_mb is not None:settings['memory_per_core_mb']=float(memory_per_core_mb)
    from .task_resources import apply
    apply(settings);return settings

def make_cube(folder,spin,index,spacing_a=.18,cores=1,memory_gb=2,memory_per_core_mb=None):
    from .field_cache import request,cached,complete
    folder=Path(folder).resolve();result=load(folder);index=integer_value(index,'Орбиталь')
    if spin not in ('alpha','beta') or index<1 or index>len(result['orbitals'][spin]['energies_hartree']):raise InputError('Неизвестная орбиталь.')
    target,stamp=request(folder,spacing_a,'orbital',spin,index)
    if cached(target,stamp):return target
    target.parent.mkdir(parents=True,exist_ok=True);settings=settings_for(result,cores,memory_gb,memory_per_core_mb)
    work=target.parent/(target.stem+'_native');native_plots(result,settings,work,spacing_a,[f' MO("orbital.cube",{index-1},{0 if spin=="alpha" or result["orbitals"].get("restricted") else 1});'])
    shutil.copy2(work/'orbital.cube',target);complete(target,stamp);return target

def make_fields(folder,spacing_a=.18,cores=1,memory_gb=2,memory_per_core_mb=None,include_esp=True):
    from .field_cache import request,cached,complete
    from .orca_backend import esp
    from .cube import read_cube
    from .nci_fields import points,write_cube
    from .memory_budget import empty
    folder=Path(folder).resolve();result=load(folder);target,stamp=request(folder,spacing_a,'density_esp' if include_esp else 'density-native')
    if cached(target,stamp):return target
    target.mkdir(parents=True,exist_ok=True);settings=settings_for(result,cores,memory_gb,memory_per_core_mb)
    restricted=result.get('orbitals',{}).get('restricted',False) and not result.get('orbitals',{}).get('open_shell',False) and result.get('multiplicity',1)==1
    commands=[' ElDens("Dt.cube");']+([] if restricted else [' SpinDens("Ds.cube");'])
    plotted=native_plots(result,settings,target/'native',spacing_a,commands)
    # Use the fresh, matching GBW/density/index bundle produced by NoIter plots,
    # never an incomplete earlier orca_state copy when calculating exact ESP.
    for n in ('Dt.cube',) if restricted else ('Dt.cube','Ds.cube'):shutil.copy2(target/'native'/n,target/n)
    cube=read_cube(target/'Dt.cube');total=math.prod(cube.values.shape)
    if include_esp:values=empty(cube.values.shape);flat=values.reshape(-1)
    if restricted:
        from .memory_budget import full
        zero=full(cube.values.shape,0.)
        write_cube(target/'Ds.cube',result['elements'],result['geometry_a'],cube.origin,cube.axes,zero,'Restricted ORCA spin density = 0');del zero
    if include_esp:
        for start in range(0,total,4096):flat[start:start+4096]=esp(plotted,points(cube.origin,cube.axes,cube.values.shape,start,min(total,start+4096)))
        write_cube(target/'ESP.cube',result['elements'],result['geometry_a'],cube.origin,cube.axes,values,'ORCA exact ESP; Eh/e')
    complete(target,stamp);return target
