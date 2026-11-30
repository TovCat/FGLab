"""Qt adapter of the existing singleton FGLab-Server protocol.

The server owns quantum processes, resource scheduling and result publication.
Closing this QObject never cancels an accepted job. Only RPC/IO runs in workers.
"""
import copy,json,os
from pathlib import Path
from PySide6.QtCore import QObject,QTimer,Signal
from .workers import LatestWorker
from fglab_core import server_queue as rpc

class ServerJobs(QObject):
    submitted=Signal(object)
    similar=Signal(object)
    failed=Signal(object)
    finished=Signal(object)
    delivered=Signal(object)
    statusChanged=Signal(object)
    def __init__(self,parent=None,app_root=None,backend=None):
        super().__init__(parent);self.app_root=Path(app_root or Path(__file__).resolve().parents[2]);self.backend=backend or __import__('fglab_qt.server_api',fromlist=['request'])
        self.sender=LatestWorker(self);self.poller=LatestWorker(self);self.sender.ready.connect(self.reply);self.sender.failed.connect(self.error)
        self.poller.ready.connect(self.updated);self.poller.failed.connect(lambda error:None)
        self.timer=QTimer(self);self.timer.setInterval(900);self.timer.timeout.connect(self.poll)
        self.known={};self.ticket=None;self.submission_pending=False;self.closed=False
    @staticmethod
    def require_submission():
        if os.environ.get('FGLAB_INTERFACE_DEMO')=='1':
            raise RuntimeError('Научные задания отключены в тесте интерфейса.')
    def submit(self,files,store,document):
        self.require_submission()
        if self.submission_pending:raise RuntimeError('Дождитесь передачи текущей группы серверу.')
        self.ticket={'files':copy.deepcopy(files),'store':store,'document':copy.deepcopy(document)}
        self.send(False)
    def submit_data(self,kind,data,store,document,title):
        self.require_submission()
        if kind not in rpc.KINDS:raise ValueError('Неизвестный тип задачи сервера.')
        if self.submission_pending:raise RuntimeError('Дождитесь передачи текущей задачи серверу.')
        self.ticket={'kind':kind,'data':copy.deepcopy(data),'files':{},'store':store,'document':copy.deepcopy(document),'title':title}
        self.send(False)
    def send(self,confirmed=False):
        self.require_submission()
        ticket=self.ticket
        if ticket is None or self.closed:return
        self.submission_pending=True
        backend,root=self.backend,self.app_root
        def submit(cancel):
            # Accepted jobs must be delivered even if the client changes view.
            data=copy.deepcopy(ticket['data']) if 'data' in ticket else json.loads(Path(ticket['files']['request']).read_text(encoding='utf8'))
            from fglab_core.task_resources import apply
            apply(data.get('settings',data))
            store=ticket['store'];links=store.links_from_document(data)
            job={'kind':ticket.get('kind','molecule'),'data':data,'project':str(store.root),'temporary':store.temporary,
                 'document':ticket['document'],'links':links,
                 'title':ticket.get('title') or 'Молекула · группа '+str(len(data['properties']))+' свойств · '+data['settings']['project_name'],
                 'allow_similar':confirmed}
            backend.ensure_server(root)
            return backend.request('submit',timeout=180,job=job)
        self.sender.submit(submit)
    def reply(self,reply):
        from .ui_metrics import job_event
        self.submission_pending=False
        if reply.get('confirmation_required'):self.similar.emit(reply['similar_jobs']);return
        job_event('server_job','accepted',task_id=str(reply.get('id',''))[:12],task_kind=reply.get('kind'))
        self.known[reply['id']]=copy.deepcopy(reply);self.cleanup_ticket();self.ticket=None;self.timer.start();self.submitted.emit(reply)
        # Showing the server is best effort after acceptance, as in ClientJobs.
        backend=self.backend
        self.poller.submit(lambda cancel:self.show_after_submit(backend))
    @staticmethod
    def show_after_submit(backend):
        try:backend.request('show')
        except (OSError,ValueError,RuntimeError):pass
        return None
    def confirm_duplicate(self,confirmed):
        if confirmed:self.send(True)
        else:self.cleanup_ticket();self.ticket=None;self.submission_pending=False;self.failed.emit(InterruptedError('Повторный расчёт не отправлен.'))
    def cleanup_ticket(self):
        if not self.ticket or not self.ticket['files'].get('request'):return
        path=Path(self.ticket['files']['request'])
        try:
            if path.resolve().is_relative_to((self.ticket['store'].root/'jobs').resolve()):
                path.unlink(missing_ok=True);path.parent.rmdir()
        except OSError:pass
    def error(self,error):self.cleanup_ticket();self.ticket=None;self.submission_pending=False;self.failed.emit(error)
    def poll(self):
        if self.closed or not self.poller.idle():return
        known=copy.deepcopy(self.known);backend=self.backend
        def read(cancel):
            wanted=[k for k,r in known.items() if r['state'] not in rpc.TERMINAL or r['state']=='publish_failed']
            try:rows=[r for i in range(0,len(wanted),200) for r in backend.request('list',ids=wanted[i:i+200]) if r['id'] in known]
            except (OSError,ValueError,RuntimeError):rows=[]
            present={r['id'] for r in rows}
            for ident,old in known.items():
                if ident in present or ident not in wanted:continue
                try:
                    result=json.loads((Path(old['base'])/'completion.json').read_text(encoding='utf8'))
                    if result['id']==ident and result.get('project_id')==old.get('project_id') and result['state'] in rpc.TERMINAL:rows.append(result)
                except (OSError,ValueError,KeyError,TypeError):pass
            return rows
        self.poller.submit(read)
    def updated(self,rows):
        from .ui_metrics import job_event
        if rows is None:return
        for job in rows:
            previous=self.known.get(job['id']);self.known[job['id']]=copy.deepcopy(job)
            if previous is None or previous['state']!=job['state'] or previous.get('delivery_revision')!=job.get('delivery_revision'):
                job_event('server_job','observed',task_id=str(job['id'])[:12],state=job['state'],task_kind=job.get('kind'),delivery_revision=job.get('delivery_revision'))
            if previous and previous['state'] not in rpc.TERMINAL and job['state'] in rpc.TERMINAL:self.finished.emit(job)
            elif previous and (job.get('delivery_revision') or 0)>(previous.get('delivery_revision') or 0):
                self.delivered.emit(job)
        self.statusChanged.emit(rows)
        if not any(r['state'] not in rpc.TERMINAL or r['state']=='publish_failed' for r in self.known.values()):self.timer.stop()
    def idle(self):return self.sender.idle() and self.poller.idle()
    def close(self):
        self.closed=True;self.timer.stop();self.poller.close()
        # Do not drop a submit in flight. The window's shutdown waits for idle.
        self.sender.close()
