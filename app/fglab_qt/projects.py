"""Ordered project operations. Only detached snapshots cross the GUI boundary."""
from .ui_metrics import measured, span
from collections import deque
from copy import deepcopy
from pathlib import Path
from PySide6.QtCore import QObject,QRunnable,QThreadPool,Signal,Qt

class _Result(QObject):
    done=Signal(object,object,object)
class _Operation(QRunnable):
    def __init__(self,ticket,operation):
        super().__init__();self.ticket=ticket;self.operation=operation;self.signals=_Result()
    def run(self):
        value=error=None
        try:value=self.operation()
        except Exception as exc:error=exc
        self.signals.done.emit(self.ticket,value,error)

class ProjectSession(QObject):
    completed=Signal(str,object)
    failed=Signal(str,object)
    def __init__(self,parent=None):
        super().__init__(parent);self.pool=QThreadPool(self);self.pool.setMaxThreadCount(1)
        self.pending=deque();self.running=None;self.closed=False;self.serial=0
    def submit(self,kind,operation,coalesce=None):
        if self.closed:return
        self.serial+=1;ticket=(self.serial,kind,coalesce)
        # Only adjacent autosaves coalesce. Never jump over an explicit save,
        # project switch or relocation barrier.
        if coalesce and self.pending and self.pending[-1][0][2]==coalesce:self.pending[-1]=(ticket,operation)
        else:self.pending.append((ticket,operation))
        self._next()
    @measured('project_gui','ProjectSession.save')
    def save(self,store,document,explicit=False,*,kind=None,recovery=False,project_key=None):
        with span('project_gui','ProjectSession.deepcopy'):
            snapshot=deepcopy(document)
        def write():
            import hashlib,json
            with span('project_worker','project.write'):
                if recovery:
                    write_recovery(store,snapshot)
                else:
                    store.write(snapshot)
                    clear_recovery(store)
            geometry=snapshot.get('geometry_editor');structure=(snapshot.get('structure_2d') or {}).get('structure')
            g=json.dumps(geometry,sort_keys=True,allow_nan=False) if geometry else None
            s=hashlib.sha256(json.dumps(structure,sort_keys=True,allow_nan=False).encode()).hexdigest() if structure else None
            return {'geometry_signature':g,'structure_signature':s,'project_key':project_key,'project_id':store.identity}
        self.submit(kind or ('save' if explicit else 'autosave'),write,None if explicit else store.identity)
    def _next(self):
        if self.running is not None or not self.pending:return
        ticket,operation=self.pending.popleft();self.running=_Operation(ticket,operation)
        self.running.signals.done.connect(self._receive,Qt.ConnectionType.QueuedConnection)
        self.pool.start(self.running)
    def _receive(self,ticket,value,error):
        self.running=None
        if error is None:self.completed.emit(ticket[1],value)
        else:self.failed.emit(ticket[1],error)
        self._next()
    def idle(self):return self.running is None and not self.pending and self.pool.activeThreadCount()==0
    def close(self):self.closed=True

def recovery_file(store):
    return store.root/'.work'/'qt-recovery.json'

def write_recovery(store,document):
    from fglab_core.project_store import atomic_json
    path=recovery_file(store);path.parent.mkdir(exist_ok=True)
    atomic_json(path,store.prepare_write(document))

def recovery_available(root):
    root=Path(root)
    if root.is_file():root=root.parent
    try:return (root/'.work/qt-recovery.json').stat().st_mtime_ns>(root/'project.fglab.json').stat().st_mtime_ns
    except OSError:return False

def clear_recovery(store):
    # Failure to remove a recovery copy must not fail a committed save.
    try:recovery_file(store).unlink(missing_ok=True)
    except OSError:pass

def project_fingerprint(document):
    import hashlib,json
    passive={'qt_view','camera','geometry_camera','active_group','editor_tab',
             'saved_at','project_id','project_layout','geometry_catalog','active_tab'}
    def content(value,path=()):
        if isinstance(value,dict):
            return {k:content(v,(*path,k)) for k,v in value.items()
                    if not (k in passive or k=='qt_session' or
                            k=='view' and path==('structure_2d',))}
        # The spin editor formats ".002" as "0.002" on its first sync.
        # Compare its numeric value only; keep the saved document untouched.
        if path in (('settings','isovalue'),('density_postprocessing','settings','isovalue')) and isinstance(value,str):
            from decimal import Decimal, InvalidOperation
            try:
                number=Decimal(value)
                if number.is_finite():
                    if not number:return '0'
                    sign,digits,exponent=number.as_tuple()
                    tail=len(digits)
                    while digits[tail-1]==0:tail-=1
                    return str(Decimal((sign,digits[:tail],exponent+len(digits)-tail)))
            except (InvalidOperation,ValueError):pass
        if isinstance(value,(tuple,list)):return [content(x,path) for x in value]
        return value
    encoded=json.dumps(content(document),sort_keys=True,ensure_ascii=False,allow_nan=False)
    return hashlib.sha256(encoded.encode('utf8')).hexdigest()

@measured('project_worker','project.read')
def load_project(root,recover=False):
    from fglab_core.project_store import ProjectStore
    from fglab_core.projects import unpack_project
    from structure_editor.model import Structure
    from structure_editor.chemistry import details
    from geometry_editor.model import Molecule
    root=Path(root);root=root.parent if root.is_file() else root
    if not (root/'project.fglab.json').is_file():raise ValueError('В папке нет project.fglab.json.')
    store=ProjectStore(root,False)
    if recover:
        import json
        from fglab_core.project_store import paths
        document=paths(json.loads(recovery_file(store).read_text(encoding='utf8')),Path('.'),store.root)
        if document.get('project_id')!=store.identity:raise ValueError('Автосохранение относится к другому проекту.')
    else:document=store.read()
    unpack_project(document)
    drawing=document.get('structure_2d') or {}
    structure=Structure.from_data(drawing['structure']) if drawing.get('structure') else Structure()
    geometry=Molecule.from_data(document['geometry_editor']) if document.get('geometry_editor') else Molecule()
    return {'store':store,'document':document,'recovered':recover,'structure':structure,'geometry':geometry,'details':details(structure) if structure.atoms else None}
