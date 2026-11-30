"""Separate monomer SCF and ESP on the exact saved Hirshfeld vertices."""
from pathlib import Path,PureWindowsPath
from types import SimpleNamespace
import hashlib,json,math,time,traceback
import numpy as np
from .models import InputError
from .project_store import atomic_json
from .task_messages import event


def digest(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for part in iter(lambda:stream.read(1024*1024),b''):value.update(part)
    return value.hexdigest()


def vertex_digest(vertices):return hashlib.sha256(np.ascontiguousarray(vertices,dtype='<f8').tobytes()).hexdigest()


def find_surface(folder,summary):
    """Resolve a sibling first so a copied project does not use its old root."""
    stored=str(summary.get('source_surface',''));name=PureWindowsPath(stored).name if '\\' in stored else Path(stored).name
    for source in (Path(folder).resolve().parent/name,Path(stored)):
        if (source/'summary.json').is_file() and (source/'hirshfeld.npz').is_file() and digest(source/'hirshfeld.npz')==summary.get('hirshfeld_esp',{}).get('surface_sha256'):return source.resolve()
    raise InputError('Исходная поверхность ESP недоступна или её сетка изменилась.')


def surface_mesh(folder):
    folder=Path(folder);summary=json.loads((folder/'summary.json').read_text(encoding='utf8'))
    if summary.get('mode')!='hirshfeld':raise InputError('Для ESP выберите готовую поверхность Хиршфельда.')
    status=folder/'STATUS.txt'
    if status.exists() and status.read_text().strip()!='COMPLETE':raise InputError('Для ESP нужна успешно рассчитанная поверхность.')
    with np.load(folder/'hirshfeld.npz',allow_pickle=False) as data:
        if 'vertices_a' in data:vertices=data['vertices_a'].copy()
        else:
            from .surface_mesh import prepare_mesh
            vertices=prepare_mesh(data['triangles_a'])[0]
    if vertices.ndim!=2 or vertices.shape[1]!=3 or not len(vertices) or not np.isfinite(vertices).all():raise InputError('Некорректные вершины поверхности.')
    return summary,vertices


def evaluate(result,vertices_a,log=print,block=2048):
    from .orca_backend import esp
    return esp(result,vertices_a,block)

def compute(elements,xyz,vertices,settings,folder,log):
    from .orca_backend import calculate
    from .orbital_store import save
    result=calculate(elements,xyz,settings['charge'],settings['multiplicity'],settings,Path(folder)/'quantum',log,export=True)
    values=evaluate(result,vertices,log);save(result,folder);return values,result['energy_hartree']


def run(data,log=print):
    from .catalog import basis_name,method_name
    from .interaction import checked_state
    from .projects import create_result_folder,project_name
    source=Path(data['source_surface']).resolve();parent,vertices=surface_mesh(source);h=parent['hirshfeld'];raw=data['settings'];q,m=checked_state(h['elements'],raw.get('esp_charge',0),raw.get('esp_multiplicity',1),'ESP')
    settings={'functional':method_name(raw.get('esp_functional','hf')),'basis':basis_name(raw.get('esp_basis','def2-svp')),'charge':q,'multiplicity':m,'cores':int(raw['cores']),'memory_gb':float(raw['memory_gb']),'output':raw['output'],'project_name':raw.get('project_name','')}
    if settings['cores']<1 or not math.isfinite(settings['memory_gb']) or settings['memory_gb']<.5:raise InputError('Некорректные ресурсы ESP.')
    folder=create_result_folder(settings['output'],project_name('',settings['project_name'])+'_hirshfeld_esp').resolve();status=folder/'STATUS.txt';status.write_text('RUNNING\n');started=time.monotonic();outer=log
    with (folder/'run.log').open('w',encoding='utf8',buffering=1) as journal:
        def log(text):journal.write(str(text)+'\n');outer(str(text))
        log('Результаты: '+str(folder));atomic_json(folder/'input.json',{**data,'source_surface':str(source)})
        try:
            values,energy=compute(h['elements'],np.asarray(h['geometry_a']),vertices,settings,folder,log)
            values=np.asarray(values,float)
            if values.shape!=(len(vertices),) or not np.isfinite(values).all() or not math.isfinite(energy):raise InputError('Некорректный результат ESP.')
            np.savez_compressed(folder/'surface_esp.npz',vertex_esp_au=values)
            summary={'format':'FGLab-intermolecular','schema_version':1,'mode':'hirshfeld_esp','source_surface':str(source),'source_cif':parent.get('source_cif',''),'source_cif_sha256':parent.get('source_cif_sha256'),'central':parent.get('central',0),'settings':settings,'energy_hartree':energy,'hirshfeld_esp':{'surface_sha256':digest(source/'hirshfeld.npz'),'vertex_sha256':vertex_digest(vertices),'vertices':len(vertices),'units':'atomic units (Eh/e)','grid_input_units':'angstrom, same as molecule input','min_au':float(values.min()),'max_au':float(values.max()),'model':'isolated monomer nuclear + electronic SCF potential; no point-charge approximation','elapsed_seconds':time.monotonic()-started}}
            atomic_json(folder/'summary.json',summary);status.write_text('COMPLETE\n');event(log,'finish',status='completed',message='Отдельный ESP на поверхности Хиршфельда сохранён.');return folder
        except BaseException:
            status.write_text('FAILED\n');(folder/'error.txt').write_text(traceback.format_exc(),encoding='utf8');raise


def load_values(folder,source,vertices):
    folder=Path(folder);summary=json.loads((folder/'summary.json').read_text(encoding='utf8'));h=summary.get('hirshfeld_esp',{})
    if summary.get('mode')!='hirshfeld_esp' or (folder/'STATUS.txt').read_text().strip()!='COMPLETE':raise InputError('ESP не завершён.')
    if h.get('surface_sha256')!=digest(Path(source)/'hirshfeld.npz') or h.get('vertex_sha256')!=vertex_digest(vertices):raise InputError('ESP относится к другой сетке поверхности.')
    with np.load(folder/'surface_esp.npz',allow_pickle=False) as archive:values=archive['vertex_esp_au'].copy()
    if values.shape!=(len(vertices),) or not np.isfinite(values).all():raise InputError('Повреждены значения ESP.')
    return values,summary
