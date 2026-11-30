"""Per-user singleton local PBS: durable resource queue, immutable inputs, concurrent workers.

The client owns neither the worker process nor the server's input snapshot.
JSON RPC is bound to loopback, authenticated by a per-user random token.
"""
from pathlib import Path
import contextlib,hashlib,hmac,json,os,secrets,shutil,socket,socketserver,sqlite3,subprocess,sys,tempfile,threading,time,uuid
from .project_store import atomic_json,paths
from . import __version__ as VERSION
PROTOCOL=1
KINDS={'polymer','fukui','prepare-fields','photophysics','run','molecule','molecule-properties','interaction','intermol','transport','crystal-analysis','exciton','atomic-density','orbital-cube','field-cube','doctor'}
TERMINAL={'completed','failed','cancelled','interrupted','publish_failed'}
ACTIVE={'starting','running','recovering'}
AGE_PRIORITY_SECONDS=1800
HISTORY_DAYS=(7,30,90)

def home():
    return Path(os.environ.get('FGLAB_SERVER_HOME') or (Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local/share'))/'FGLab'/'Server')).resolve()

class Singleton:
    def __init__(self,path):
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);self.stream=path.open('a+b');self.stream.seek(0);self.stream.write(b'0');self.stream.flush();self.stream.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:self.stream.close();raise RuntimeError('FGLab-Server уже работает.')
    def close(self):self.stream.close()

def detached():
    if os.name=='nt':return {'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.DETACHED_PROCESS|subprocess.CREATE_BREAKAWAY_FROM_JOB}
    return {'start_new_session':True}

def request(command,timeout=5,root=None,**payload):
    root=Path(root or home());descriptor=json.loads((root/'endpoint.json').read_text())
    packet={'protocol':PROTOCOL,'token':descriptor['token'],'command':command,**payload}
    with socket.create_connection(('127.0.0.1',int(descriptor['port'])),timeout=timeout) as connection:
        connection.settimeout(timeout);connection.sendall(json.dumps(packet,ensure_ascii=False,allow_nan=False).encode()+b'\n')
        with connection.makefile('rb') as stream:raw=stream.readline(32*1024**2+1)
    if not raw or len(raw)>32*1024**2:raise RuntimeError('Неверный ответ FGLab-Server.')
    result=json.loads(raw)
    if not result.get('ok'):raise RuntimeError(result.get('error','Ошибка сервера'))
    return result.get('result')

def ensure_server(app_root,timeout=20,root=None):
    root=Path(root or home())
    try:
        info=request('ping',root=root)
        if info['version']!=VERSION:
            try:request('show',root=root)
            except (OSError,ValueError,RuntimeError):pass
            raise RuntimeError('Уже работает FGLab-Server '+str(info['version'])+'. Его окно вызвано на экран: дождитесь задач и нажмите «Завершить сервер», затем повторите запуск '+VERSION+'.')
        return info
    except (OSError,ValueError):pass
    root.mkdir(parents=True,exist_ok=True)
    env=os.environ.copy();env['FGLAB_SERVER_HOME']=str(root)
    # The Qt launcher isolates its DLL search PATH. Scientific children retain
    # the original environment, including MPI; never mutate the client's PATH.
    if env.get('FGLAB_SCIENTIFIC_PATH'):env['PATH']=env['FGLAB_SCIENTIFIC_PATH']
    for key in ('QT_PLUGIN_PATH','QT_QPA_PLATFORM_PLUGIN_PATH','QML_IMPORT_PATH','QML2_IMPORT_PATH'):env.pop(key,None)
    for key in ('FGLAB_STARTUP_LOG','FGLAB_STARTUP_PROGRESS','FGLAB_CAPTURED_STDIO'):env.pop(key,None)
    python=Path(sys.executable)
    if os.name=='nt' and python.with_name('pythonw.exe').is_file():python=python.with_name('pythonw.exe')
    with (root/'startup.log').open('ab') as output:
        subprocess.Popen([str(python),'-I','-X','utf8',str(Path(app_root)/'app/main.py'),'--server'],stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,env=env,close_fds=True,**detached())
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:return request('ping',timeout=.5,root=root)
        except (OSError,ValueError):time.sleep(.1)
    raise RuntimeError('FGLab-Server не запустился. Журнал: '+str(root/'startup.log'))

def copy_tree(source,target):
    def ignore(folder,names):return [n for n in names if n in {'scratch','.deleted','__pycache__','.runtime'} or (Path(folder)/n).is_symlink()]
    shutil.copytree(source,target,dirs_exist_ok=True,ignore=ignore)

class Queue:
    def __init__(self,root=None):
        self.root=Path(root or home());self.root.mkdir(parents=True,exist_ok=True);self.lock=threading.RLock();self.pending_submissions={};self.accepting=True
        self.db=sqlite3.connect(self.root/'queue.sqlite',check_same_thread=False);self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL');self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, state TEXT, submitted REAL, payload TEXT)');self.db.commit()
        self.db.create_function('fold',1,lambda value:str(value or '').casefold())
        if 'archived' not in {row[1] for row in self.db.execute('PRAGMA table_info(jobs)')}:
            self.db.execute('ALTER TABLE jobs ADD COLUMN archived REAL')
        self.db.execute("UPDATE jobs SET archived=coalesce(nullif(json_extract(payload,'$.ended'),0),submitted)"
                        " WHERE archived IS NULL AND state IN (?,?,?,?,?)",tuple(TERMINAL))
        self.db.execute('CREATE INDEX IF NOT EXISTS jobs_active ON jobs(submitted,id) WHERE archived IS NULL')
        self.db.execute('CREATE INDEX IF NOT EXISTS jobs_archive ON jobs(archived DESC,id)')
        self.db.commit()
    def put(self,job):
        with self.lock:
            self.db.execute('INSERT INTO jobs(id,state,submitted,payload,archived) VALUES (?,?,?,?,?)',(job['id'],job['state'],job['submitted'],json.dumps(job,ensure_ascii=False,allow_nan=False),self.archive_time(job)));self.db.commit()
    def update(self,job):
        with self.lock:
            self.db.execute('UPDATE jobs SET state=?,payload=?,archived=? WHERE id=?',(job['state'],json.dumps(job,ensure_ascii=False,allow_nan=False),self.archive_time(job),job['id']));self.db.commit()
    def get(self,ident):
        with self.lock:row=self.db.execute('SELECT payload FROM jobs WHERE id=?',(ident,)).fetchone()
        if row is None:raise ValueError('Задача не найдена.')
        return json.loads(row[0])
    def list(self):
        with self.lock:rows=self.db.execute('SELECT payload FROM jobs ORDER BY submitted,id').fetchall()
        return [json.loads(r[0]) for r in rows]
    def receipt(self,job):
        atomic_json(Path(job['base'])/'completion.json',self.public(job))
    @staticmethod
    def archive_time(job):
        return (job.get('ended') or job['submitted']) if job['state'] in TERMINAL else None
    def active(self):
        with self.lock:
            rows=self.db.execute('SELECT payload FROM jobs WHERE archived IS NULL ORDER BY submitted,id').fetchall()
        return [json.loads(r[0]) for r in rows]
    def recent(self,days=30,query='',status='',limit=100,before=None):
        days=int(days)
        if days not in HISTORY_DAYS:raise ValueError('Срок истории: 7, 30 или 90 дней.')
        limit=max(1,min(250,int(limit)));query=str(query).casefold().strip()[:300]
        conditions=['archived>=?'];args=[time.time()-days*86400]
        if before:
            conditions.append('(archived,id)<(?,?)');args.extend((float(before[0]),str(before[1])))
        terms={'completed':('completed',),'errors':('failed','publish_failed','interrupted'),'cancelled':('cancelled',)}.get(status)
        if terms:conditions.append('state IN ('+','.join('?' for _ in terms)+')');args.extend(terms)
        if query:
            conditions.append("""instr(fold(id||' '||json_extract(payload,'$.title')||' '||json_extract(payload,'$.project')||' '||json_extract(payload,'$.kind')),?)>0""")
            args.append(query)
        with self.lock:
            rows=self.db.execute('SELECT payload,archived,id FROM jobs WHERE '+' AND '.join(conditions)+' ORDER BY archived DESC,id DESC LIMIT ?',(*args,limit+1)).fetchall()
        more=len(rows)>limit;rows=rows[:limit]
        return {'jobs':[self.public(json.loads(r[0])) for r in rows], 'next':list(rows[-1][1:]) if more else None}
    def priority(self,ident,on):
        with self.lock:
            job=self.get(ident)
            if job['state']!='queued' or job.get('cancel'):raise ValueError('Приоритет можно изменить только до запуска.')
            job['priority']=bool(on);self.update(job);return self.public(job)
    def submit(self,kind,data,project,temporary=False,document=None,links=None,title=None,allow_similar=False):
        from .queue_matching import signature
        from .orca_policy import reject_removed_backend
        reject_removed_backend(data)
        from .task_resources import requested
        requested(data.get('settings',data))
        key=signature(kind,data);reservation=uuid.uuid4().hex
        # Reserve under the queue lock, then freeze files outside it. Server Qt
        # can keep reading the queue while a large project snapshot is copied.
        with self.lock:
            if not self.accepting:raise RuntimeError('Сервер завершает работу после очереди и не принимает новые задачи.')
            candidates=self.active()+list(self.pending_submissions.values())
            if kind=='doctor' and any(j['kind']=='doctor' for j in candidates):
                raise RuntimeError('Проверка движков уже выполняется или ожидает запуска.')
            similar=[self.public(j) for j in candidates if key and j.get('similarity_key')==key and j['state'] not in TERMINAL and not j.get('cancel')]
            if similar and not allow_similar:return {'confirmation_required':True,'similar_jobs':similar}
            self.pending_submissions[reservation]={'id':reservation,'state':'preparing','kind':kind,'title':title or kind,'project':str(project),'similarity_key':key}
        try:return self._submit(kind,data,project,temporary,document,links,title,key)
        finally:
            with self.lock:self.pending_submissions.pop(reservation,None)
    def _submit(self,kind,data,project,temporary=False,document=None,links=None,title=None,similarity_key=None):
        from .task_resources import requested
        if kind not in KINDS:raise ValueError('Неподдерживаемый тип задачи.')
        project=Path(project).resolve();document=document or {}
        if not project.is_dir():raise ValueError('Папка проекта отсутствует.')
        ident=uuid.uuid4().hex;base=self.root/'jobs'/ident;stage=base/'project';stage.mkdir(parents=True);(stage/'results').mkdir();(stage/'inputs').mkdir()
        remap={};counter=0
        def freeze(value,key=''):
            nonlocal counter
            if isinstance(value,dict):return {k:freeze(v,k) for k,v in value.items()}
            if isinstance(value,list):return [freeze(v,key) for v in value]
            if not isinstance(value,str) or not value or key in {'output','project_root','project_name'}:return value
            try:p=Path(value).expanduser().resolve()
            except (OSError,ValueError):return value
            # Scientific payloads (e.g. MOL blocks) are not filenames.
            try:exists=p.exists()
            except (OSError,ValueError):return value
            if not exists or p==project:return value
            if p.is_file() or p.is_dir() and key in {'folder','source_folder','source_surface'}:
                if str(p) in remap:return remap[str(p)]
            if kind=='photophysics':
                # A node folder is one immutable snapshot. Resolve children
                # against it instead of copying each file to a separate tree.
                for origin,snapshot in remap.items():
                    if Path(origin).is_dir() and p.is_relative_to(origin):return str(Path(snapshot)/p.relative_to(origin))
            if p.is_file() or p.is_dir() and (key in {'folder','source_folder','source_surface'} or kind=='photophysics'):
                try:rel=p.relative_to(project)
                except ValueError:
                    counter+=1;rel=Path('inputs')/('external_'+str(counter))/p.name
                # References in results are read-only inputs, never new outputs.
                if rel.parts and rel.parts[0] in {'results','jobs'}:rel=Path('references')/rel
                target=stage/rel;target.parent.mkdir(parents=True,exist_ok=True)
                if p.is_file():shutil.copy2(p,target)
                else:copy_tree(p,target)
                remap[str(p)]=str(target);return str(target)
            return value
        try:
            if kind=='photophysics':
                folders=set()
                def collect_folders(value,key=''):
                    if isinstance(value,dict):
                        for name,child in value.items():collect_folders(child,name)
                    elif isinstance(value,list):
                        for child in value:collect_folders(child,key)
                    elif key in {'folder','source_folder'} and isinstance(value,str) and value:
                        try:
                            path=Path(value).expanduser().resolve()
                            if path.is_dir() and path!=project:folders.add(path)
                        except (OSError,ValueError):pass
                collect_folders(data)
                for folder in sorted(folders,key=lambda p:len(p.parts)):freeze(str(folder),'folder')
            frozen=freeze(data)
            if isinstance(frozen.get('settings'),dict):
                frozen['settings']['output']=str(stage/'results')
                if kind in {'molecule','transport'}:
                    cache=stage/'cache-project'
                    for result in (project/'results').iterdir():
                        if not result.is_dir() or result.is_symlink() or result.name.startswith('.'):continue
                        for name in ('input.json','summary.json','optimization.json','STATUS.txt','prepared_transport.json','couplings.partial.json'):
                            source=result/name
                            if source.is_file():
                                dest=cache/'results'/result.name/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,dest)
                        summary_file=result/'summary.json'
                        if summary_file.is_file():
                            try:optimized=json.loads(summary_file.read_text(encoding='utf8')).get('optimized',False)
                            except (OSError,ValueError):optimized=False
                            if optimized:
                                for name in ('wavefunction.json','optimized.xyz','optimization-history.jsonl'):
                                    if (result/name).is_file():shutil.copy2(result/name,cache/'results'/result.name/name)
                                for name in ('orca_state','native-optimization'):
                                    if (result/name).is_dir():copy_tree(result/name,cache/'results'/result.name/name)
                    frozen['settings']['project_root']=str(cache)
            elif kind=='run':frozen['output']=str(stage/'results')
            for key in ('output',):
                if key in frozen:frozen[key]=str(stage/'results')
            atomic_json(base/'input.json',frozen);atomic_json(base/'document.json',document)
            job={'id':ident,'state':'queued','submitted':time.time(),'kind':kind,'title':title or kind,'project':str(project),'project_id':document.get('project_id'),'temporary':bool(temporary),'base':str(base),'stage':str(stage),'document':document,'links':links or [],'input_remap':remap,'cancel':False,'requested_resources':requested(data.get('settings',data)),'similarity_key':similarity_key,'result_project':None,'result_paths':[]}
            self.put(job);return self.public(job)
        except BaseException:shutil.rmtree(base,ignore_errors=True);raise
    def public(self,job):return {k:v for k,v in job.items() if k not in {'document','links','input_remap'}}
    def cancel(self,ident):
        with self.lock:
            job=self.get(ident)
            if job['state'] in TERMINAL or job['state']=='publishing' or job.get('cancel'):return self.public(job)
            job['cancel']=True
            if job['state']=='queued':job.update(state='cancelled',ended=time.time(),compute_state='cancelled',delivery='none');self.receipt(job)
            self.update(job);return self.public(job)
    def relocate(self,old,new,project_id):
        with self.lock:
            ids=[r[0] for r in self.db.execute("SELECT id FROM jobs WHERE archived IS NULL OR state='publish_failed'")]
            for ident in ids:
                job=self.get(ident)
                if job['project']==str(Path(old).resolve()) and job.get('project_id')==project_id:
                    old_root=Path(old).resolve();new_root=Path(new).resolve()
                    job['project']=str(new_root);job['temporary']=False
                    job['document']=paths(job['document'],old_root,new_root);job['links']=paths(job['links'],old_root,new_root)
                    job['input_remap']={paths(key,old_root,new_root):value for key,value in job['input_remap'].items()}
                    self.update(job)
    def publish(self,job):
        from .orca_backend import recover_staged
        recover_staged(job['base'])
        from .project_store import ProjectStore
        from .temporary_projects import release
        original=Path(job['project']);stage=Path(job['stage']);target=original
        try:
            doc=json.loads((original/'project.fglab.json').read_text());valid=not job.get('project_id') or doc.get('project_id')==job['project_id']
        except (OSError,ValueError):valid=False
        recovered=not valid
        if recovered:store=ProjectStore();target=store.root
        else:store=ProjectStore(target,job['temporary']) if not job['temporary'] else None
        # A live temporary project's lease belongs to its client, not this server.
        (target/'results').mkdir(parents=True,exist_ok=True);mapping={str(stage):str(target),str(original):str(target)};published=[]
        cache=stage/'cache-project'
        if cache.is_dir():
            cache_dest=target/'references'/('cache-'+job['id']);copy_tree(cache,cache_dest);mapping[str(cache)]=str(cache_dest)
        for old,new in job.get('input_remap',{}).items():
            if Path(new).is_dir():
                dest=(target/Path(old).relative_to(original)) if Path(old).is_relative_to(original) else target/'references'/Path(old).name
                if job['kind']=='photophysics' and not Path(old).is_relative_to(original):dest=target/'references'/job['id']/Path(new).relative_to(stage)
                mapping[new]=str(dest)
                if recovered or job['kind']=='photophysics' and not Path(old).is_relative_to(original):copy_tree(new,dest)
        # Keep the exact frozen bytes portable, even if the original source was
        # edited after submission. Never overwrite a user's changed input.
        for old,new in job.get('input_remap',{}).items():
            src=Path(new)
            if not src.is_file():continue
            dest=target/src.relative_to(stage)
            if dest.exists() and hashlib.sha256(dest.read_bytes()).digest()!=hashlib.sha256(src.read_bytes()).digest():dest=target/'inputs'/('server-'+job['id'])/src.relative_to(stage)
            dest.parent.mkdir(parents=True,exist_ok=True)
            if not dest.exists():shutil.copy2(src,dest)
            mapping[new]=str(dest);mapping[old]=str(dest)
        # New server-generated FGEOM inputs are immutable and survive client closure.
        if job['kind']=='polymer' and (stage/'inputs').is_dir():
            for source in (stage/'inputs').glob('polymer-*'):
                dest=target/'inputs'/source.name;copy_tree(source,dest);mapping[str(source)]=str(dest)
        if recovered:
            for part in ('references',):
                if (stage/part).is_dir():copy_tree(stage/part,target/part)
        # Resolve all sibling destinations before rewriting any JSON: workflow
        # manifests can refer forward to a later result with a colliding name.
        destinations=[]
        try:
            from .projects import create_result_folder
            for source in sorted((stage/'results').iterdir()):
                if not source.is_dir():continue
                dest=create_result_folder(target/'results',source.name);destinations.append((source,dest));mapping[str(source)]=str(dest)
            for source,dest in destinations:
                if job['kind']=='polymer':
                    from .polymer_recovery import interrupted
                    interrupted(source,job.get('cancel',False))
                if job.get('allocation'):atomic_json(source/'execution-resources.json',{'job_id':job['id'],'requested':job.get('requested_resources'),'allocated':job['allocation'],'server_limits':job.get('server_limits_at_start'),'memory_convention':'MaxCore per rank with 25% native budget headroom and Python reserve'})
                dest.rmdir();pending=dest.with_name('.'+dest.name+'-'+job['id'])
                copy_tree(source,pending);mapping[str(source)]=str(dest)
                for p in pending.rglob('*.json'):
                    try:
                        data=json.loads(p.read_text(encoding='utf8'));updated=data
                        for old,new in sorted(mapping.items(),key=lambda kv:-len(kv[0])):updated=paths(updated,Path(old),Path(new))
                        atomic_json(p,updated)
                    except (ValueError,UnicodeError):continue
                if job['kind']=='photophysics' and (source/'study.json').is_file():
                    # Publication relocates JSON paths. Preserve integrity
                    # checks across this representation-only transformation.
                    original_study=json.loads((source/'study.json').read_text(encoding='utf8'));portable_study=json.loads((pending/'study.json').read_text(encoding='utf8'))
                    from .spectroscopy_cache import digest
                    for key,node in portable_study['nodes'].items():
                        originals=original_study['nodes'][key].get('artifacts',[])
                        for artifact,prior in zip(node.get('artifacts',[]),originals):
                            old_file=Path(prior['path']);final_file=Path(artifact['path'])
                            if old_file.suffix=='.json' and old_file.is_file() and final_file.is_relative_to(dest) and digest(old_file)==prior['sha256']:
                                transformed=pending/final_file.relative_to(dest)
                                if transformed.is_file():artifact['sha256']=digest(transformed)
                    atomic_json(pending/'study.json',portable_study)
                os.replace(pending,dest);published.append(str(dest))
                links=job.get('links',[])
                for old,new in sorted(mapping.items(),key=lambda kv:-len(kv[0])):links=paths(links,Path(old),Path(new))
                if links:atomic_json(dest/'project-geometry.json',{'schema':1,'geometries':paths(links,target,Path('.'))})
        finally:
            for source,dest in destinations:
                with contextlib.suppress(OSError):dest.rmdir() # only unused, empty reservations
        # Cube/field jobs modify a referenced wavefunction folder, not results/.
        for old,new in job.get('input_remap',{}).items():
            src=Path(new)
            if not src.is_dir():continue
            if job['kind'] in ('prepare-fields','fukui') and (src/'wavefunction.json').is_file():
                dest=(target/Path(old).relative_to(original)) if Path(old).is_relative_to(original) else target/'references'/Path(old).name
                dest.mkdir(parents=True,exist_ok=True)
                for relative in ('wavefunction.json','summary.json','orca_state/job.json','orca_state/viewer-export.json'):
                    file=src/relative
                    if file.is_file():(dest/relative).parent.mkdir(parents=True,exist_ok=True);shutil.copy2(file,dest/relative)
            for name in ('orbital_cubes','fields'):
                if (src/name).is_dir():
                    dest=(target/Path(old).relative_to(original)) if Path(old).is_relative_to(original) else target/'references'/Path(old).name
                    dest.mkdir(parents=True,exist_ok=True);copy_tree(src/name,dest/name)
        if recovered:
            document=job['document']
            for old,new in sorted(mapping.items(),key=lambda kv:-len(kv[0])):document=paths(document,Path(old),Path(new))
            document['project_id']=job.get('project_id') or uuid.uuid4().hex
            document.setdefault('format','FGLab-project');document.setdefault('schema_version',2);document.setdefault('settings',{})
            document['settings']['output']=str(target/'results');document['recovered_from_server_job']=job['id'];store.write(document);release(target)
        job['result_project_id']=store.identity if recovered else job.get('project_id')
        job['result_project']=str(target);job['result_paths']=published;job['recovered_project']=recovered
        # Translate completion markers so the originating client can open them.
        markers={}
        log=Path(job['base'])/'console.log'
        if log.is_file():
            with log.open(encoding='utf8',errors='replace') as stream:
                for line in stream:
                    for prefix in ('POLYMER_PREP_DONE ','POLYMER_DONE ','FUKUI_DONE ','PREPARE_FIELDS_DONE ','PHOTOPHYSICS_DONE ','MOLECULE_DONE ','INTERACTION_DONE ','ORBITAL_CUBE_DONE ','FIELD_CUBE_DONE ','DONE '):
                        if line.startswith(prefix):
                            value=line[len(prefix):].strip()
                            for old,new in sorted(mapping.items(),key=lambda kv:-len(kv[0])):value=paths(value,Path(old),Path(new))
                            # References for fields must point at the published destination.
                            for old,new in job.get('input_remap',{}).items():
                                if value==new or value.startswith(new+os.sep):
                                    dest=str(target/Path(old).relative_to(original)) if Path(old).is_relative_to(original) else str(target/'references'/Path(old).name)
                                    value=paths(value,Path(new),Path(dest))
                            markers[prefix.strip()]=value
        job['markers']=markers

class LocalServer:
    def __init__(self,app_root,root=None,command=None):
        self.root=Path(root or home())
        from .memory_budget import default_root
        self.memory_root=default_root() if self.root.resolve()==home().resolve() else self.root/'memory'
        self.lease=Singleton(self.root/'server.lock');self.queue=Queue(self.root);self.app_root=Path(app_root);self.stop=threading.Event();self.show_event=threading.Event();self.token=secrets.token_hex(32);self.command=command
        self.paused=False;self.draining=False;self.sealed=False;self.ready_to_exit=threading.Event();self.retries={}
        self.recover_starting();self.delivery_backoff={}
        with self.queue.lock:
            self.pending_retries={ident for ident, in self.queue.db.execute(
                "SELECT id FROM jobs WHERE state='publish_failed' AND json_extract(payload,'$.delivery')='retrying'")}
        from .server_settings import load
        self.limits=load(self.root);self.executions={};self.publish_lock=threading.RLock()
        owner=self
        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                self.request.settimeout(60)
                try:
                    raw=self.rfile.readline(16*1024**2+1)
                    if len(raw)>16*1024**2:raise ValueError('Слишком большой запрос сервера.')
                    packet=json.loads(raw)
                    if not hmac.compare_digest(str(packet.get('token','')),owner.token):raise ValueError('Неверный ключ локального сервера.')
                    if packet.get('protocol')!=PROTOCOL:raise ValueError('Несовместимый протокол сервера.')
                    result=owner.dispatch(packet);reply={'ok':True,'result':result}
                except Exception as error:reply={'ok':False,'error':str(error)}
                self.wfile.write(json.dumps(reply,ensure_ascii=False,allow_nan=False).encode()+b'\n')
        class TCP(socketserver.ThreadingTCPServer):allow_reuse_address=True;daemon_threads=True
        self.rpc=TCP(('127.0.0.1',0),Handler)
        atomic_json(self.root/'endpoint.json',{'protocol':PROTOCOL,'version':VERSION,'pid':os.getpid(),'port':self.rpc.server_address[1],'token':self.token})
        try:os.chmod(self.root/'endpoint.json',0o600)
        except OSError:pass
        self.rpc_thread=threading.Thread(target=self.rpc.serve_forever,daemon=True);self.rpc_thread.start()
        self.thread=threading.Thread(target=self.schedule,daemon=True);self.thread.start()
    def recover_starting(self):
        """A crash between reservation and Popen must not hold resources forever."""
        import psutil
        for job in self.queue.active():
            if job['state']!='starting':continue
            source=str(Path(job['base'])/'input.json');owned=None
            for process in psutil.process_iter(['pid','cmdline','create_time']):
                try:
                    args=process.info['cmdline'] or []
                    if source in args:owned=process;break
                except (psutil.NoSuchProcess,psutil.AccessDenied):continue
            if owned is not None:
                job.update(state='recovering',pid=owned.pid,birth=owned.info['create_time'])
            elif (Path(job['base'])/'worker-exit.json').is_file():
                job.update(state='recovering',pid=0,birth=None)
            else:
                job.update(state='interrupted',compute_state='interrupted',delivery='none',ended=time.time(),error='Сервер остановился во время запуска; процесс задачи не найден. Отправьте задачу повторно.')
                self.queue.receipt(job)
            self.queue.update(job)
    def dispatch(self,p):
        cmd=p['command']
        if cmd=='resources':return self.resource_status()
        if cmd=='settings':
            with self.queue.lock:
                if 'settings' in p:
                    from .server_settings import save
                    self.limits=save(self.root,{**self.limits,**p['settings']})
                return dict(self.limits)
        if cmd=='snapshot':return self.snapshot()
        if cmd=='history':return self.queue.recent(p.get('days',self.limits.get('history_days',30)),p.get('query',''),p.get('filter',''),p.get('limit',100),p.get('before'))
        if cmd=='priority':return self.queue.priority(p['id'],p['on'])
        if cmd in ('pause','drain','close-idle'):
            with self.queue.lock:
                if self.sealed:
                    if cmd=='close-idle':return True
                    raise RuntimeError('Сервер уже завершает работу.')
                if cmd=='pause':
                    if self.draining:raise ValueError('Сначала отмените завершение после очереди.')
                    self.paused=bool(p['on'])
                elif cmd=='drain':
                    self.draining=bool(p['on']);self.queue.accepting=not self.draining
                    if self.draining:self.paused=False
                else:
                    if not self.empty():return False
                    self.seal();return True
                return self.mode()
        if cmd=='retry-publish':return self.retry_publish(p['id'])
        if cmd=='ping':return {'version':VERSION,'protocol':PROTOCOL,'pid':os.getpid()}
        if cmd=='submit':return self.queue.submit(**p['job'])
        if cmd=='list':
            if 'ids' in p:
                rows=[]
                for ident in p['ids'][:1000]:
                    try:rows.append(self.queue.public(self.queue.get(ident)))
                    except ValueError:pass
                return rows
            with self.queue.lock:
                return [self.queue.public(j) for j in self.queue.active()]+self.queue.recent(limit=100)['jobs']
        if cmd=='get':return self.queue.public(self.queue.get(p['id']))
        if cmd=='cancel':return self.queue.cancel(p['id'])
        if cmd=='relocate':
            with self.publish_lock:self.queue.relocate(p['old'],p['new'],p.get('project_id'))
            return True
        if cmd=='show':self.show_event.set();return True
        if cmd=='log':
            from .server_monitor import read_log
            return read_log(self.queue.get(p['id']),p.get('offset',0),p.get('stream'))
        if cmd=='inspect':
            from .server_monitor import inspect_job
            return inspect_job(self.queue.public(self.queue.get(p['id'])),p)
        raise ValueError('Неизвестная команда сервера.')
    def mode(self):
        return 'draining' if self.draining else 'paused' if self.paused else 'running'
    def empty(self):
        return not (self.queue.pending_submissions or self.pending_retries or self.queue.active() or any(t.is_alive() for t in (*self.executions.values(),*self.retries.values())))
    def seal(self):
        self.sealed=True;self.queue.accepting=False;self.ready_to_exit.set()
    def snapshot(self):
        with self.queue.lock:
            rows=self.queue.active();status=self.resource_status(rows)
            for row in rows:
                if row['state']=='queued':row['resource_wait']=self.wait_reason(row.get('requested_resources'),status)
            return {'jobs':[self.queue.public(j) for j in rows],'resources':status,'mode':self.mode(),
                    'preparing':len(self.queue.pending_submissions),'ready':self.sealed}
    def wait_reason(self,spec,status):
        from .task_resources import allocate
        if self.paused:return 'Запуск новых задач на паузе.'
        if not spec:return None
        if not allocate(spec,status['cores'],max(0,status['memory_gb']-status['server_memory_gb'])):
            return 'Не помещается даже на одном ядре при текущем лимите ОЗУ.'
        if status['free_cores']<1:return 'Все ядра заняты.'
        if not allocate(spec,status['free_cores'],status['free_memory_gb']):return 'Недостаточно свободной ОЗУ.'
        return None
    def resource_status(self,rows=None):
        if rows is None:
            with self.queue.lock:return self.resource_status(self.queue.active())
        jobs=[j for j in rows if j['state'] in ACTIVE]
        used_cores=sum(j.get('allocation',j.get('requested_resources',{})).get('cores',1) for j in jobs)
        used_memory=sum(j.get('allocation',j.get('requested_resources',{})).get('memory_gb',.5) for j in jobs)
        try:
            import psutil
            info=psutil.Process().memory_info();server_memory=getattr(info,'private',info.rss)/1024**3
        except Exception:server_memory=.125
        return {**self.limits,'used_cores':used_cores,'reserved_memory_gb':used_memory,'server_memory_gb':server_memory,'free_cores':max(0,self.limits['cores']-used_cores),'free_memory_gb':max(0,self.limits['memory_gb']-used_memory-server_memory),'running':len(jobs)}
    def start_execution(self,job,recover=False):
        def work():
            try:self.execute(job,recover)
            except Exception as error:
                with self.queue.lock:
                    latest=self.queue.get(job['id'])
                    if latest['state']!='publishing':
                        latest.update(state='failed',compute_state='failed',delivery='none',error=str(error),ended=time.time())
                        self.queue.receipt(latest);self.queue.update(latest)
                    else:
                        # The publishing row is a durable checkpoint. Do not
                        # turn a receipt-write error into a calculation failure.
                        with (self.root/'scheduler.log').open('a',encoding='utf8') as log:log.write(str(error)+'\n')
        thread=threading.Thread(target=work,name='FGLab-job-'+job['id'][:8],daemon=True)
        self.executions[job['id']]=thread;thread.start()
    def schedule_once(self):
        from .task_resources import requested,allocate
        with self.queue.lock:
            if self.sealed:return
            self.executions={key:thread for key,thread in self.executions.items() if thread.is_alive()}
            self.retries={key:thread for key,thread in self.retries.items() if thread.is_alive()}
            for ident in tuple(self.pending_retries):
                if ident not in self.retries and time.monotonic()>=self.delivery_backoff.get(ident,0):
                    self.start_delivery(self.queue.get(ident),retry=True);self.pending_retries.discard(ident)
            rows=self.queue.active()
            for job in rows:
                if job['state'] in {'running','recovering','publishing'} and job['id'] not in self.executions:
                    if job['state']=='publishing':
                        if time.monotonic()>=self.delivery_backoff.get(job['id'],0):self.start_delivery(job)
                    else:self.start_execution(job,True)
            if self.draining and self.empty():self.seal();return
        now=time.time()
        def priority(row):
            return (-(int(bool(row.get('priority'))) + max(0,int((now-row['submitted'])//AGE_PRIORITY_SECONDS))),
                    row['submitted'],row['id'])
        for row in sorted((j for j in rows if j['state']=='queued'),key=priority):
            if self.stop.is_set():return
            try:
                with self.queue.lock:
                    job=self.queue.get(row['id'])
                    if self.paused or self.sealed or job['state']!='queued' or job.get('cancel'):continue
                    base=Path(job['base']);data=json.loads((base/'input.json').read_text(encoding='utf8'));settings=data.get('settings',data)
                    spec=job.get('requested_resources') or requested(settings);status=self.resource_status()
                    assignment=allocate(spec,status['free_cores'],status['free_memory_gb'])
                    if assignment is None:
                        message=self.wait_reason(spec,status)
                        if job.get('resource_wait')!=message:job.update(requested_resources=spec,resource_wait=message);self.queue.update(job)
                        continue
                    if not (base/'requested-input.json').exists():atomic_json(base/'requested-input.json',data)
                    settings.update({k:assignment[k] for k in ('cores','memory_per_core_mb','memory_gb')})
                    atomic_json(base/'input.json',data);job.update(state='starting',requested_resources=spec,allocation=assignment,server_limits_at_start=dict(self.limits),resource_wait=None);self.queue.update(job)
                    self.start_execution(job)
            except Exception as error:
                latest=self.queue.get(row['id']);latest.update(state='failed',error='Параметры ресурсов/запуска: '+str(error),ended=time.time());self.queue.receipt(latest);self.queue.update(latest)
    def schedule(self):
        while not self.stop.is_set():
            try:self.schedule_once()
            except Exception as error:
                # A malformed request is failed individually by admission below;
                # unexpected scheduler failures are logged without losing workers.
                with (self.root/'scheduler.log').open('a',encoding='utf8') as stream:stream.write(str(error)+'\n')
            self.stop.wait(.15)
    def execute(self,job,recover=False):
        import psutil
        base=Path(job['base']);capture=base/'console.log';process=None
        if not recover:
            with self.queue.lock:
                job=self.queue.get(job['id'])
                if job['state'] in TERMINAL or job.get('cancel'):
                    if job.get('cancel') and job['state'] not in TERMINAL:job.update(state='cancelled',compute_state='cancelled',delivery='none',ended=time.time());self.queue.receipt(job);self.queue.update(job)
                    return
                python=Path(sys.executable)
                if python.name.lower()=='pythonw.exe' and python.with_name('python.exe').is_file():python=python.with_name('python.exe')
                command=self.command(job) if self.command else [str(python),'-I','-X','utf8','-u',str(self.app_root/'app/server_worker.py'),job['kind'],str(base/'input.json'),str(base/'worker-exit.json')]
                env=os.environ.copy();env['FGLAB_MEMORY_ROOT']=str(self.memory_root);env['FGLAB_MEMORY_TASK']=job['id'];env['FGLAB_MEMORY_PRESSURE']=str(base/'memory-pressure.json');env['FGLAB_TASK_MEMORY_BYTES']=str(int(job.get('allocation',{}).get('memory_gb',2)*1024**3));env['FGLAB_ALLOCATED_CORES']=str(job.get('allocation',{}).get('cores',1));env['FGLAB_ALLOCATED_MAXCORE_MB']=str(job.get('allocation',{}).get('memory_per_core_mb',512))
                for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):env[key]=str(job.get('allocation',{}).get('cores',1))
                with capture.open('ab',buffering=0) as output:process=subprocess.Popen(command,env=env,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,start_new_session=os.name!='nt',creationflags=subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW|subprocess.CREATE_BREAKAWAY_FROM_JOB if os.name=='nt' else 0)
                try:
                    owned=psutil.Process(process.pid)
                    birth=owned.create_time() if owned.cmdline()[1:]==list(map(str,command))[1:] else None
                except psutil.Error:birth=None
                job.update(state='running',started=time.time(),pid=process.pid,birth=birth);self.queue.update(job)
        else:
            with self.queue.lock:
                latest=self.queue.get(job['id']);latest['state']='recovering';job=latest;self.queue.update(job)
        guard=None
        try:
            from .worker_guard import MemoryGuard
            data=json.loads((base/'input.json').read_text());settings=data.get('settings',data);memory=float(settings.get('memory_gb',2.))
            available_only=job['kind'] in {'orbital-cube','field-cube'} or job['kind']=='intermol' and data.get('mode') in {'hirshfeld','nfhsa'}
            if job.get('birth') is not None:guard=MemoryGuard(job['pid'],memory,available_only=available_only,pressure_path=base/'memory-pressure.json',memory_root=self.memory_root)
        except Exception:pass
        cancelled=False;reason=None
        while True:
            row=self.queue.get(job['id']);cancelled=bool(row.get('cancel'))
            proc=None
            if process is not None:alive=process.poll() is None
            elif job.get('birth') is not None:
                try:
                    proc=psutil.Process(job['pid']);alive=proc.is_running() and proc.status()!=psutil.STATUS_ZOMBIE and abs(proc.create_time()-job['birth'])<.01
                except psutil.Error:alive=False
            elif (base/'worker-exit.json').is_file():alive=False
            else:
                # Restricted /proc namespaces can hide a process while kill(0)
                # still sees it. Wait conservatively, never signal an unverified
                # recovered PID; ordinary Windows processes use birth identity.
                try:os.kill(job['pid'],0);alive=True
                except OSError:alive=False
            reason=reason or (guard.check() if alive and guard is not None and not cancelled else None)
            if (cancelled or reason) and alive:
                if process is not None:
                    if os.name=='nt':
                        subprocess.run([str(Path(os.environ.get('SystemRoot','C:/Windows'))/'System32/taskkill.exe'),'/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW,timeout=15)
                    else:
                        import signal
                        try:os.killpg(process.pid,signal.SIGKILL)
                        except ProcessLookupError:pass
                elif proc is not None:
                    for child in reversed(proc.children(recursive=True)):
                        try:child.kill()
                        except psutil.Error:pass
                    try:proc.kill()
                    except psutil.Error:pass
            if not alive:break
            if self.stop.wait(.15):return # restart can attach to the still-running worker
        if process is not None:process.wait()
        from .memory_budget import cleanup_task
        cleanup_task(self.memory_root,job['id'])
        (base/'memory-pressure.json').unlink(missing_ok=True)
        try:exit_record=json.loads((base/'worker-exit.json').read_text());code=int(exit_record['returncode'])
        except (OSError,ValueError,KeyError):code=process.returncode if process is not None else 1
        from .worker_diagnostics import record_exit
        record_exit(capture,code,guard,reason,cancelled)
        try:diagnostic=json.loads((base/'worker-exit.json').read_text())
        except (OSError,ValueError):diagnostic={}
        with self.queue.lock:
            job=self.queue.get(job['id']);cancelled=cancelled or bool(job.get('cancel'))
            outcome='cancelled' if cancelled else 'failed' if code else 'completed'
            job.update(state='publishing',compute_state=outcome,returncode=code,computed_at=time.time(),delivery='publishing')
            if diagnostic.get('error'):job['error']=diagnostic['error']
            self.queue.update(job)
        self.finish_publication(job)

    def start_delivery(self,job,retry=False):
        ident=job['id']
        def run():
            try:
                if retry or self.restartable(job):self.finish_publication(job,retry)
                else:self.mark_unconfirmed_publication(job)
                with self.queue.lock:self.delivery_backoff.pop(ident,None)
            except Exception as error:
                # E.g. the receipt directory is temporarily unwritable.
                # Preserve the durable checkpoint and try it again later.
                with self.queue.lock:
                    self.delivery_backoff[ident]=time.monotonic()+10
                    if retry:self.pending_retries.add(ident)
                with (self.root/'scheduler.log').open('a',encoding='utf8') as log:log.write(str(error)+'\n')
        thread=threading.Thread(target=run,name='FGLab-delivery-'+ident[:8],daemon=True)
        (self.retries if retry else self.executions)[ident]=thread;thread.start()

    def restartable(self,job):
        from .server_publication import supported,plan_path
        return plan_path(job).is_file() or supported(job)

    def mark_unconfirmed_publication(self,job):
        self.terminal_delivery(job,'Ошибка переноса: состояние записи в проект не удалось подтвердить после перезапуска.')

    def finish_publication(self,job,retry=False):
        error=None
        with self.publish_lock:
            latest=self.queue.get(job['id'])
            # Read the latest consistent destination and relocation data.
            job.update({k:latest[k] for k in ('project','temporary','links','document','input_remap')})
            try:self.publish_locked(job)
            except Exception as exc:error=str(exc)
            self.terminal_delivery(job,error,retry)

    def terminal_delivery(self,job,error=None,retry=False):
        with self.queue.lock:
            job['ended']=job.get('ended') or time.time()
            if error is not None:
                job.update(state='publish_failed',delivery='failed',delivery_error=error)
                # An old client still expects a readable user-facing error.
                job['compute_error']=job.get('compute_error',job.get('error'))
                job['error']='Ошибка переноса: '+error
            else:
                job.update(state=job['compute_state'],delivery='delivered',delivery_error=None)
                if retry:
                    job['delivery_revision']=job.get('delivery_revision',0)+1
                    if job.get('compute_error'):job['error']=job['compute_error']
                    else:job.pop('error',None)
            if job['kind']=='doctor':
                from startup import save_status
                try:
                    with (Path(job['base'])/'console.log').open('rb') as log:
                        log.seek(max(0,os.fstat(log.fileno()).st_size-25000))
                        report=log.read().decode('utf8',errors='replace')
                    save_status(job['compute_state']=='completed',report,job['id'])
                except OSError:pass
            self.queue.receipt(job);self.queue.update(job)

    def retry_publish(self,ident):
        from .server_publication import retry_reason
        with self.queue.lock:
            if self.sealed:raise RuntimeError('Сервер завершает работу.')
            job=self.queue.get(ident)
            reason=retry_reason(job)
            if reason:raise ValueError(reason)
            job['delivery']='retrying';self.queue.update(job)
            self.start_delivery(job,retry=True)
            return self.queue.public(job)

    def publish_locked(self,job):
        from .server_publication import publish
        from .server_publication import plan_path
        if plan_path(job).is_file() or self.restartable(job):
            from .orca_backend import recover_staged
            if not plan_path(job).is_file():recover_staged(job['base'])
            return publish(job)
        return self.queue.publish(job)
    def close(self):
        self.stop.set();self.thread.join(timeout=2)
        for thread in [*self.executions.values(),*self.retries.values()]:thread.join(timeout=2)
        self.rpc.shutdown();self.rpc.server_close();self.rpc_thread.join(timeout=2)
        # The endpoint belongs to this lease; remove before releasing the lock.
        try:
            if not self.thread.is_alive() and not any(t.is_alive() for t in (*self.executions.values(),*self.retries.values())) and not self.queue.pending_submissions:self.queue.db.close()
        finally:(self.root/'endpoint.json').unlink(missing_ok=True);self.lease.close()
