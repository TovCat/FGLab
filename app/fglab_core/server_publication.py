"""Durable, resumable publication of isolated result folders and frozen inputs."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

from .project_store import ProjectStore, atomic_json, paths

KINDS = {'molecule', 'molecule-properties', 'run', 'interaction'}
ORIGIN = '.fglab-publication.json'
MARKERS = ('POLYMER_PREP_DONE', 'POLYMER_DONE', 'FUKUI_DONE', 'PREPARE_FIELDS_DONE',
           'PHOTOPHYSICS_DONE', 'MOLECULE_DONE', 'INTERACTION_DONE',
           'ORBITAL_CUBE_DONE', 'FIELD_CUBE_DONE', 'DONE')


def plan_path(job):
    return Path(job['base']) / 'publication.json'


def supported(job):
    if job['kind'] not in KINDS or not job.get('project_id'):
        return False
    stage = Path(job['stage'])
    return (stage / 'results').is_dir() and all(
        Path(p).is_file() and Path(p).is_relative_to(stage) for p in job.get('input_remap', {}).values())


def retry_reason(job):
    if job.get('delivery') == 'retrying':
        return 'Перенос уже выполняется.'
    if job['state'] != 'publish_failed':
        return 'У задачи нет ошибки переноса.'
    if not plan_path(job).is_file():
        return 'Нет подтверждённого плана переноса для этой записи.'
    if not supported(job):
        return 'Рабочие файлы отсутствуют или задача изменяет общую папку.'
    try:
        plan=read_json(plan_path(job))
        if (plan.get('schema')!=1 or plan.get('job')!=job['id'] or plan.get('project_id')!=job.get('project_id')
                or any(not (Path(job['stage'])/a['source']).exists() for a in plan['artifacts'])):
            return 'План не соответствует задаче или отсутствуют рабочие файлы.'
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        return 'Не удалось прочитать план переноса.'
    return ''


def read_json(path):
    return json.loads(path.read_text(encoding='utf8'))


def file_hash(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def inventory(folder,portable_root=None):
    def digest(item):
        if portable_root is not None and item.suffix.lower()=='.json':
            try:
                data=paths(read_json(item),portable_root,Path('__FGLAB_PROJECT__'))
                return hashlib.sha256(json.dumps(data,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            except (ValueError,UnicodeError):pass
        return file_hash(item)
    entries={}
    for root,dirs,files in os.walk(folder):
        ignore={'scratch','.deleted','__pycache__','.runtime'} if portable_root is None else set()
        dirs[:]=sorted(d for d in dirs if d not in ignore and not (Path(root)/d).is_symlink())
        for name in sorted(files):
            p=Path(root)/name
            if name not in ignore and p!=folder/ORIGIN and not p.is_symlink() and p.is_file():
                entries[p.relative_to(folder).as_posix()]=digest(p)
    return entries


def owned_project(path, ident):
    if not ident:
        return False
    try:
        return read_json(path/'project.fglab.json').get('project_id') == ident
    except (OSError, ValueError, AttributeError):
        return False


def initial_plan(job):
    stage = Path(job['stage'])
    artifacts = []
    # Hashes bind the plan to the staged bytes, before touching the project.
    for src in sorted((stage/'results').iterdir()):
        if src.is_dir() and not src.is_symlink() and not src.name.startswith('.'):
            artifacts.append({'kind':'result','source':src.relative_to(stage).as_posix(),
                'dest':'results/'+src.name,'proof':inventory(src)})
    cache=stage/'cache-project'
    if cache.is_dir():
        artifacts.append({'kind':'cache','source':'cache-project','dest':'references/cache-'+job['id'],
                          'proof':inventory(cache)})
    for old,staged in job.get('input_remap',{}).items():
        src=Path(staged);rel=src.relative_to(stage)
        artifacts.append({'kind':'input','source':rel.as_posix(),'original':old,
                          'dest':rel.as_posix(),'proof':file_hash(src)})
    original=Path(job['project'])
    recovered=str(Path(tempfile.gettempdir()).resolve()/('fglab-project-server-'+job['id']))
    return {'schema':1,'job':job['id'],'project_id':job.get('project_id'),'original':str(original),
            'target':None,'recovery':recovered,'recovery_id':job.get('project_id') or uuid.uuid4().hex,
            'artifacts':artifacts,'finished':[], 'compute_state':job.get('compute_state'),
            'returncode':job.get('returncode')}


def available_destination(target, artifact, ident):
    rel=Path(artifact['dest']);dest=target/rel
    if not dest.exists() and not dest.is_symlink():
        return rel.as_posix()
    if artifact['kind']=='input':
        if dest.is_file() and not dest.is_symlink() and file_hash(dest)==artifact['proof']:
            return rel.as_posix()
        return (Path('inputs')/('server-'+ident)/rel).as_posix()
    # Keep the familiar name if free; otherwise select one stable sibling.
    return rel.with_name(rel.name+'-server-'+ident[:12]).as_posix()


def confined(root, rel):
    path=root/rel
    if not path.resolve().is_relative_to(root.resolve()) or any(
            p.is_symlink() for p in (path,*[p for p in path.parents if p.is_relative_to(root)])):
        raise ValueError('Путь артефакта выходит за границы проекта.')
    return path


def install_directory(source,dest):
    """Publish one whole directory, refusing to overwrite any destination."""
    if os.name=='nt':
        os.rename(source,dest)
    elif sys.platform.startswith('linux'):
        import ctypes,errno
        libc=ctypes.CDLL(None,use_errno=True)
        rename=getattr(libc,'renameat2',None)
        if rename is None:
            raise OSError(errno.ENOSYS,'Атомарный перенос без замены не поддерживается.')
        rename.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
        if rename(-100,os.fsencode(source),-100,os.fsencode(dest),1):
            error=ctypes.get_errno()
            raise OSError(error,os.strerror(error),str(dest))
    else:
        raise OSError('Атомарный перенос без замены не поддерживается на этой платформе.')


def publish(job, checkpoint=None):
    """Restartable by job ID. No invocation of a scientific child."""
    from .server_queue import copy_tree
    checkpoint=checkpoint or (lambda step,artifact:None)
    journal=plan_path(job)
    stage=Path(job['stage']).resolve()
    if journal.is_file():
        plan=read_json(journal)
        if plan.get('job')!=job['id'] or plan.get('project_id')!=job.get('project_id'):
            raise ValueError('План относится к другой задаче или проекту.')
    else:
        plan=initial_plan(job)
        atomic_json(journal,plan)
    original=Path(job['project']).resolve()
    has_project=not plan.get('recovered',False) and owned_project(original,job.get('project_id'))
    target=original if has_project else Path(plan['recovery'])
    recovered=not has_project
    existing=plan.get('target')
    if existing is None:
        plan['target']=str(target);plan['recovered']=recovered
        for a in plan['artifacts']:a['dest']=available_destination(target,a,job['id'])
        atomic_json(journal,plan)
    elif str(target)!=existing:
        if recovered!=plan['recovered']:
            # The old location no longer belongs to the project. Start at the
            # single recovery destination; never write into the replacement.
            plan['recovered']=recovered;plan['finished']=[]
        plan['target']=str(target);atomic_json(journal,plan)
    checkpoint('planned',None)
    if recovered:
        owner=target/'.fglab-recovery.json'
        claim={'job':job['id'],'project_id':plan['recovery_id']}
        if not target.exists():
            with tempfile.TemporaryDirectory(dir=target.parent,prefix='.fglab-recovery-') as tmp:
                pending=Path(tmp)/'project';pending.mkdir()
                atomic_json(pending/owner.name,claim)
                install_directory(pending,target)
        if not owner.is_file() or read_json(owner)!=claim or (
                (target/'project.fglab.json').exists() and not owned_project(target,plan['recovery_id'])):
            raise ValueError('Назначение восстановленного проекта занято чужими файлами.')
    mapping={str(stage):str(target),plan['original']:str(target),str(original):str(target)}
    current_inputs={str(Path(staged).resolve()):name for name,staged in job.get('input_remap',{}).items()}
    for a in plan['artifacts']:
        dest=confined(target,a['dest']);source=confined(stage,a['source'])
        mapping[str(source)]=str(dest)
        if a.get('original'):mapping[a['original']]=str(dest)
        if str(source) in current_inputs:mapping[current_inputs[str(source)]]=str(dest)
    def rewrite(data):
        for old,new in sorted(mapping.items(),key=lambda x:-len(x[0])):
            data=paths(data,Path(old),Path(new))
        return data
    published=[]
    for a in plan['artifacts']:
        if not recovered and not owned_project(target,job.get('project_id')):
            raise ValueError('Проект изменился во время переноса.')
        source=confined(stage,a['source']);dest=confined(target,a['dest'])
        if a['kind']=='input':
            if file_hash(source)!=a['proof']:raise ValueError('Рабочая копия входного файла изменилась.')
            if dest.exists() and (not dest.is_file() or file_hash(dest)!=a['proof']):
                raise ValueError('Входной файл назначения изменён пользователем: '+str(dest))
            if not dest.exists():
                dest.parent.mkdir(parents=True,exist_ok=True)
                with tempfile.TemporaryDirectory(dir=dest.parent,prefix='.fglab-input-') as tmp:
                    temp=Path(tmp)/'input';shutil.copy2(source,temp)
                    if os.name=='nt':os.rename(temp,dest)
                    else:os.link(temp,dest)
        else:
            if dest.exists():
                provenance=read_json(dest/ORIGIN) if (dest/ORIGIN).is_file() else {}
                if (provenance.get('job')!=job['id'] or provenance.get('source')!=a['source']
                        or provenance.get('proof')!=a['proof'] or provenance.get('files')!=inventory(dest,target)):
                    raise ValueError('Папка назначения не принадлежит задаче или была изменена: '+str(dest))
            else:
                if inventory(source)!=a['proof']:raise ValueError('Состав рабочих файлов изменился.')
                dest.parent.mkdir(parents=True,exist_ok=True)
                with tempfile.TemporaryDirectory(dir=dest.parent,prefix='.fglab-publish-') as tmp:
                    pending=Path(tmp)/'payload';copy_tree(source,pending)
                    for item in pending.rglob('*.json'):
                        try:atomic_json(item,rewrite(read_json(item)))
                        except (ValueError,UnicodeError):continue
                    if a['kind']=='result':
                        if job.get('allocation'):
                            atomic_json(pending/'execution-resources.json',{'job_id':job['id'],
                                'requested':job.get('requested_resources'),'allocated':job['allocation'],
                                'server_limits':job.get('server_limits_at_start'),
                                'memory_convention':'MaxCore per rank with 25% native budget headroom and Python reserve'})
                        if job.get('links'):
                            atomic_json(pending/'project-geometry.json',{'schema':1,
                                'geometries':paths(rewrite(job['links']),target,Path('.'))})
                    atomic_json(pending/ORIGIN,{'job':job['id'],'source':a['source'],'proof':a['proof'],
                                                  'files':inventory(pending,target)})
                    install_directory(pending,dest)
            if a['kind']=='result':published.append(str(dest))
        checkpoint('installed',a)
        if a['source'] not in plan['finished']:
            plan['finished'].append(a['source']);atomic_json(journal,plan)
        checkpoint('recorded',a)
    if recovered:
        store=ProjectStore(target,False);store.identity=plan['recovery_id']
        doc=rewrite(job.get('document',{}))
        doc.setdefault('format','FGLab-project');doc.setdefault('schema_version',2);doc.setdefault('settings',{})
        doc['settings']['output']=str(target/'results');doc['recovered_from_server_job']=job['id']
        if not store.manifest.exists():
            # Isolate the manifest until the recovery project is complete.
            pending=target/'.fglab-project-pending.json'
            atomic_json(pending,store.prepare_write(doc))
            if os.name=='nt':os.rename(pending,store.manifest)
            else:os.link(pending,store.manifest);pending.unlink(missing_ok=True)
    markers={}
    capture=Path(job['base'])/'console.log'
    if capture.is_file():
        with capture.open(encoding='utf8',errors='replace') as stream:
            for line in stream:
                key,sep,value=line.partition(' ')
                if sep and key in MARKERS:markers[key]=rewrite(value.strip())
    job.update(result_project_id=plan['recovery_id'] if recovered else job.get('project_id'),
               result_project=str(target),result_paths=published,recovered_project=recovered,markers=markers)
