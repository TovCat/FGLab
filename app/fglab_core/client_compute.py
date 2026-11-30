"""Bounded cancellable local computation; never submits a server job.

Scientific work runs in a disposable Python process. The application service freezes small
requests, polls completion and atomically publishes results. Superseded work
is terminated, including BLAS/native allocations, rather than just ignored.
"""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import json,os,shutil,subprocess,sys,threading,time,uuid
from .project_store import atomic_json,paths

class Cancelled(Exception):pass

class ClientComputeExecutor:
    def __init__(self,app):
        self.app=app;self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='FGLab-client');self.tasks={};self.lock=threading.RLock();self.closed=False
        from .local_compute_control import register
        register(self,lambda obj:bool(obj.tasks),lambda obj:obj.cancel(),app=app)
    def cancel(self,scope=None):
        with self.lock:
            for key,task in list(self.tasks.items()):
                if scope is not None and key!=scope:continue
                task['cancel'].set();proc=task.get('process')
                if proc and proc.poll() is None:
                    try:proc.terminate()
                    except OSError:pass
                queued=task['future'].cancel();self.tasks.pop(key,None)
                if queued:shutil.rmtree(task['directory'],ignore_errors=True)
    def submit(self,scope,operation,data,apply,*,silent=False,publish_artifact=None,on_error=None,on_cancelled=None):
        self.cancel(scope)
        if self.closed:return
        health=self.app.local_computations.begin()
        app=self.app;project=app.store.root;identity=app.store.identity;directory=app.store.job();stage=directory/'local';stage.mkdir();(stage/'results').mkdir()
        request=json.loads(json.dumps(data));request.setdefault('settings',{})
        request['settings']['memory_per_core_mb']=float(app.vars['memory_per_core_mb'].get())
        request['settings']['cores']=int(app.vars['cores'].get());request['settings']['memory_gb']=float(app.vars['memory_gb'].get())
        # Immutable owned source file, irrespective of subsequent external edits.
        source=request.get('cif')
        if source:
            snapshot=stage/'source.cif';shutil.copy2(source,snapshot);request['cif']=str(snapshot)
        request['settings']['output']=str(stage/'results');atomic_json(directory/'request.json',{'operation':operation,'data':request})
        links=app.store.links_from_document(data);task={'id':uuid.uuid4().hex,'cancel':threading.Event(),'process':None,'directory':directory,'operation':operation,'project':project,'project_id':identity}
        def work():
            if task['cancel'].is_set():raise Cancelled()
            remap={}
            for key in ('source_folder','reference_folder'):
                if not request.get(key):continue
                origin=Path(request[key]);snapshot=stage/'references'/key;snapshot.mkdir(parents=True)
                for name in ('summary.json','input.json','states.json','interaction-energies.json','pair-cache.json','quantum-network.json','atomic-references.json','atomic-references.npz','source.cif'):
                    if task['cancel'].is_set():raise Cancelled()
                    if (origin/name).is_file():shutil.copy2(origin/name,snapshot/name)
                if operation in ('bfdh','rugosity','ae-postprocess'):
                    from .crystal_cache import snapshot_assets
                    if not (snapshot/'summary.json').is_file():request[key]=None;continue
                    snapshot_assets(origin,snapshot,task['cancel'])
                remap[str(snapshot)]=str(origin);request[key]=str(snapshot)
            if operation=='density-postprocessing':
                from .density_postprocessing import snapshot as density_snapshot
                density_snapshot(request,stage,task['cancel'])
            if operation=='orbital-field':
                from .client_fields import snapshot
                task['field_snapshot']=snapshot(request,stage,task['cancel'])
                if task['field_snapshot'].get('cached'):
                    cached_folder=stage/'results'/'cached';cached_folder.mkdir();return {'ok':True,'folder':str(cached_folder)}
            task['reference_map']=remap;atomic_json(directory/'request.json',{'operation':operation,'data':request})
            if task['cancel'].is_set():raise Cancelled()
            python=Path(sys.executable)
            if python.name.lower()=='pythonw.exe':python=python.with_name('python.exe')
            env=os.environ.copy();env.update(FGLAB_CLIENT_COMPUTE='1',FGLAB_MEMORY_TASK=task['id'],FGLAB_MEMORY_PRESSURE=str(directory/'memory-pressure.json'))
            for key in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','NUMEXPR_NUM_THREADS'):env[key]=str(max(1,int(request['settings']['cores'])))
            command=[str(python),'-I','-X','utf8','-u',str(app.root_path/'app/client_compute_worker.py'),str(directory/'request.json')]
            with (directory/'client.log').open('w',encoding='utf8',buffering=1) as stream:
                proc=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,env=env,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                with self.lock:task['process']=proc
                from .worker_guard import MemoryGuard
                reason=None
                try:
                    import psutil
                    try:guard=MemoryGuard(proc.pid,float(request['settings']['memory_gb']),pressure_path=directory/'memory-pressure.json')
                    except psutil.Error:guard=None # short-lived child or restricted proc namespace
                    while proc.poll() is None:
                        if task['cancel'].is_set():proc.terminate()
                        elif guard is not None:reason=guard.check()
                        if reason:proc.terminate()
                        try:proc.wait(timeout=.08)
                        except subprocess.TimeoutExpired:pass
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        try:proc.wait(timeout=2)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait()
                    if task['cancel'].is_set():shutil.rmtree(directory,ignore_errors=True)
                if task['cancel'].is_set():raise Cancelled()
                if reason:raise MemoryError(reason)
            reply=json.loads((directory/'reply.json').read_text(encoding='utf8')) if (directory/'reply.json').exists() else {}
            if proc.returncode or not reply.get('ok'):raise RuntimeError(reply.get('error') or 'Клиентский процесс завершился с ошибкой; журнал '+str(directory/'client.log'))
            return reply
        with self.lock:
            self.tasks[scope]=task;task['future']=self.pool.submit(work)
        def cleanup_cancelled(future):
            if task['cancel'].is_set():shutil.rmtree(directory,ignore_errors=True)
        task['future'].add_done_callback(cleanup_cancelled)
        app.status.set('Локально: '+operation+'…')
        def poll():
            if self.closed:return
            if task['cancel'].is_set() or app.store.identity!=identity:
                if task.get('process') and task['process'].poll() is None:task['process'].terminate()
                if on_cancelled and app.store.identity==identity:on_cancelled()
                return
            if not task['future'].done():app.scheduler.call_later(60,poll);return
            with self.lock:
                if self.tasks.get(scope) is not task:return
                self.tasks.pop(scope,None)
            try:
                reply=task['future'].result();folder=Path(reply['folder']);root=(stage/'results').resolve()
                if not folder.resolve().is_relative_to(root) or not folder.is_dir():raise ValueError('Некорректный путь локального результата.')
                if publish_artifact is not None:
                    destination=publish_artifact(folder,request,task);apply(destination);app.local_computations.success(health);app.autosave_project();app.status.set('Готово');shutil.rmtree(directory,ignore_errors=True);return
                from .projects import create_result_folder
                destination=create_result_folder(project/'results',folder.name);destination.rmdir()
                mapping={**task.get('reference_map',{}),str(folder):str(destination),str(stage/'source.cif'):str(destination/'source.cif'),str(stage):str(project)}
                for p in folder.rglob('*.json'):
                    obj=json.loads(p.read_text(encoding='utf8'))
                    for old,new in sorted(mapping.items(),key=lambda item:-len(item[0])):obj=paths(obj,Path(old),Path(new))
                    atomic_json(p,obj)
                if not (folder/'source.cif').is_file() and (stage/'source.cif').is_file():shutil.copy2(stage/'source.cif',folder/'source.cif')
                shutil.copy2(directory/'client.log',folder/'client.log');folder.replace(destination);app.store.bind_result(destination,links)
                app.refresh_project_catalogs();apply(destination);app.local_computations.success(health);app.autosave_project();app.status.set('Локально завершено: '+operation)
                shutil.rmtree(directory,ignore_errors=True)
            except Cancelled:
                if on_cancelled:on_cancelled()
            except Exception as error:
                app.local_computations.failed(error,health)
                app.status.set('Локальный расчёт: '+str(error));app.log('Локальный расчёт: '+str(error))
                if on_error:on_error(str(error))
                if not silent:
                    app.notify_error('Клиентский расчёт',str(error))
        app.scheduler.call_later(60,poll);return task['id']
    def shutdown(self):
        self.closed=True;self.cancel();self.pool.shutdown(wait=False,cancel_futures=True)

def executor(app):
    if not hasattr(app,'client_compute'):app.client_compute=ClientComputeExecutor(app)
    return app.client_compute
