"""Shared allocation admission and reclaimable array storage.

Reservations are atomic across processes; mapped arrays retain their file until
all views disappear. Native engine heaps cannot be transparently paged by Python.
The server's process-tree guard remains the last line of defence for those heaps.
"""
import atexit,contextlib,json,math,mmap,os,shutil,sqlite3,tempfile,threading,time,uuid,weakref
from pathlib import Path
import numpy as np
from .models import InputError

MIB=1024**2
GIB=1024**3

class MemoryBudgetExceeded(InputError):
    """A denied admission, with the numeric components used in that decision."""
    def __init__(self, message, budget):
        super().__init__(message)
        self.budget = budget


def system_available():
    try:
        import psutil
        available=int(psutil.virtual_memory().available)
    except (ImportError,OSError):
        try:available=int(os.sysconf('SC_AVPHYS_PAGES'))*int(os.sysconf('SC_PAGE_SIZE'))
        except (ValueError,OSError,AttributeError):return None
    try:
        maximum=Path('/sys/fs/cgroup/memory.max').read_text().strip()
        if maximum!='max':
            current=int(Path('/sys/fs/cgroup/memory.current').read_text())
            reclaimable=0
            try:
                stats=dict(line.split() for line in Path('/sys/fs/cgroup/memory.stat').read_text().splitlines())
                reclaimable=max(0,int(stats.get('inactive_file',0))-int(stats.get('file_dirty',0))-int(stats.get('file_writeback',0)))
            except (OSError,ValueError):pass
            available=min(available,max(0,int(maximum)-current+reclaimable))
    except (OSError,ValueError):pass
    return available

def identity(pid=None):
    pid=os.getpid() if pid is None else pid
    try:
        import psutil
        return str(psutil.Process(pid).create_time())
    except Exception:
        if pid==os.getpid():
            try:return Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()[19]
            except OSError:pass
        return 'unknown'

def alive(pid,birth):
    try:
        import psutil
        process=psutil.Process(pid)
        if process.status()==psutil.STATUS_ZOMBIE:return False
        return birth=='unknown' or str(process.create_time())==birth
    except ImportError:pass
    except Exception as error:
        # NoSuchProcess is authoritative. AccessDenied is not proof of death.
        import psutil
        if isinstance(error,psutil.NoSuchProcess):return False
        return True
    if os.name=='nt':
        # os.kill(pid, 0) is not a Windows liveness probe (can terminate).
        import ctypes
        kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.restype=ctypes.c_void_p
        handle=kernel.OpenProcess(0x1000,False,int(pid))
        if not handle:return ctypes.get_last_error()!=87
        code=ctypes.c_ulong();kernel.GetExitCodeProcess.argtypes=[ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)];kernel.CloseHandle.argtypes=[ctypes.c_void_p]
        try:return not kernel.GetExitCodeProcess(handle,ctypes.byref(code)) or code.value==259
        finally:kernel.CloseHandle(handle)
    try:os.kill(pid,0);return True
    except ProcessLookupError:return False
    except OSError:return True

def default_root():
    return Path(os.environ.get('FGLAB_MEMORY_ROOT') or (Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local/share'))/'FGLab'/'Memory'))

class Reservation:
    def __init__(self,budget,key,size):self.budget=budget;self.key=key;self.size=size
    def close(self):
        if self.key:
            with self.budget.connection() as db:db.execute('DELETE FROM leases WHERE token=?',(self.key,))
            self.key=None
    def __enter__(self):return self
    def __exit__(self,*args):self.close()
    def __del__(self):
        try:self.close()
        except Exception:pass

class MemoryBudget:
    def __init__(self,root=None,available=None,reserve_bytes=None,map_threshold=16*MIB):
        self.root=Path(root or default_root());self.root.mkdir(parents=True,exist_ok=True)
        self.pid=os.getpid();self.birth=identity();self.task=os.environ.get('FGLAB_MEMORY_TASK','local')
        self.provider=available or system_available;self.reserve_bytes=reserve_bytes;self.map_threshold=int(map_threshold)
        self.lock=threading.RLock();self.maps=[];self._stop=threading.Event();self._watcher=None;self.directory=None;self.native=None;self._last_reclaim=0.
        with self.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS leases(token TEXT PRIMARY KEY,pid INTEGER,birth TEXT,task TEXT,bytes INTEGER,operation TEXT)')
        self.reap()
        if os.environ.get('FGLAB_WORKER')=='1' and os.environ.get('FGLAB_MEMORY_PRESSURE'):
            self._watcher=threading.Thread(target=self._watch,name='FGLab-memory',daemon=True);self._watcher.start()
    @contextlib.contextmanager
    def connection(self):
        db=sqlite3.connect(self.root/'budget.sqlite',timeout=15)
        try:
            db.execute('PRAGMA busy_timeout=15000');db.execute('BEGIN IMMEDIATE');yield db;db.commit()
        except BaseException:db.rollback();raise
        finally:db.close()
    def pressure(self):
        path=os.environ.get('FGLAB_MEMORY_PRESSURE')
        if not path:return {}
        try:return json.loads(Path(path).read_text())
        except (OSError,ValueError):return {}
    def checkpoint(self):
        pressure=self.pressure()
        if pressure:
            self.reclaim()
            if pressure.get('critical'):raise InputError('Недостаточно ОЗУ даже после выгрузки полей на диск. Расчёт остановлен; сохранённые результаты доступны в проекте.')
    def _watch(self):
        while not self._stop.wait(.5):
            try:
                if self.pressure():self.reclaim()
            except (OSError,ValueError):pass
    def reserve(self,available):
        if self.reserve_bytes is not None:return int(self.reserve_bytes)
        # Proportional reserve on constrained systems; normal machines keep 5%
        # of physical capacity, bounded by 256 MiB…2 GiB.
        try:
            import psutil
            total=psutil.virtual_memory().total
            maximum=Path('/sys/fs/cgroup/memory.max')
            if maximum.exists() and maximum.read_text().strip()!='max':total=min(total,int(maximum.read_text()))
        except Exception:total=available if available is not None else 4*GIB
        return int(min(2*GIB,max(256*MIB,total*.05),total*.2))
    def reap(self):
        with self.connection() as db:
            rows=db.execute('SELECT DISTINCT pid,birth FROM leases').fetchall()
            for pid,birth in rows:
                if not alive(pid,birth):db.execute('DELETE FROM leases WHERE pid=? AND birth=?',(pid,birth))
        for folder in self.root.glob('arrays-*'):
            try:
                owner=json.loads((folder/'owner.json').read_text())
                if not alive(owner['pid'],owner['birth']):shutil.rmtree(folder)
            except (OSError,ValueError,KeyError):pass
    def budget_state(self,db=None):
        physical=self.provider()
        if physical is None:
            return {'available_bytes':None}
        def planned(conn,can_reap):
            # Physical availability already counts resident native engine ranks.
            rows=conn.execute('SELECT pid,birth,bytes,operation FROM leases WHERE NOT(pid=? AND birth=?)',(self.pid,self.birth)).fetchall()
            own=int(conn.execute('SELECT COALESCE(SUM(bytes),0) FROM leases WHERE pid=? AND birth=?',(self.pid,self.birth)).fetchone()[0])
            total=0;owners={}
            for pid,birth,size,operation in rows:
                owner_key=(pid,birth)
                if owner_key not in owners:owners[owner_key]=alive(pid,birth)
                if not owners[owner_key]:
                    if can_reap:conn.execute('DELETE FROM leases WHERE pid=? AND birth=?',(pid,birth))
                    continue
                resident=0
                if operation=='Квантовый движок':
                    try:
                        import psutil
                        owner=psutil.Process(pid)
                        if birth=='unknown' or str(owner.create_time())==birth:
                            for process in owner.children(recursive=True):
                                try:
                                    info=process.memory_info();resident+=getattr(info,'private',info.rss)
                                except psutil.Error:pass
                    except Exception:pass
                total+=max(0,int(size)-resident)
            return own,total
        started=time.perf_counter_ns()
        if db is None:
            # Ordinary preflight checks need only a snapshot, not a writer lock.
            # Reaping and admission remain in the transactional claim path.
            conn=sqlite3.connect(self.root/'budget.sqlite',timeout=15)
            try:
                conn.execute('PRAGMA query_only=ON')
                conn.execute('BEGIN')
                own,other=planned(conn,False)
            finally:conn.close()
        else:own,other=planned(db,True)
        reserve=self.reserve(physical)
        return {'available_bytes':max(0,int(physical)-reserve-other),
                'system_available_bytes':int(physical),'reserve_bytes':reserve,
                'other_unallocated_bytes':other,'own_claimed_bytes':own,
                'registry_elapsed_ms':(time.perf_counter_ns()-started)/1e6}

    def available(self,db=None):
        return self.budget_state(db)['available_bytes']

    def require(self,size,operation):
        self.checkpoint()
        size=max(0,int(size))
        if not size:return
        budget=self.budget_state();available=budget['available_bytes']
        if available is not None and size>available:
            self.reclaim();budget=self.budget_state();available=budget['available_bytes']
        if available is not None and size>available:
            raise MemoryBudgetExceeded(f'{operation}: недостаточно ОЗУ для неделимого рабочего блока ({size/GIB:.6f} ГиБ / {size:,} байт; бюджет {available/GIB:.6f} ГиБ). Дисковое хранение полей уже учтено. Промежуточные результаты сохранены.',
                                       {**budget,'operation':operation,'requested_bytes':size})
    def claim(self,size,operation):
        size=max(0,int(size))
        with self.connection() as db:
            available=self.available(db)
            # Include same-process simultaneous claims (threads). Their lifetime
            # must cover allocation/use; ordinary preflight checks do not reserve.
            own=int(db.execute('SELECT COALESCE(SUM(bytes),0) FROM leases WHERE pid=? AND birth=?',(self.pid,self.birth)).fetchone()[0])
            if available is not None and size+own>available:raise InputError(f'{operation}: общий бюджет ОЗУ занят другими рабочими блоками.')
            key=uuid.uuid4().hex;db.execute('INSERT INTO leases VALUES(?,?,?,?,?,?)',(key,self.pid,self.birth,self.task,size,operation))
        return Reservation(self,key,size)
    def native_claim(self,size):
        if self.native:self.native.close();self.native=None
        if size:self.native=self.claim(size,'Квантовый движок')
    def storage(self):
        with self.lock:
            if self.directory is None or not self.directory.exists():
                self.directory=Path(tempfile.mkdtemp(prefix='arrays-',dir=self.root))
                (self.directory/'owner.json').write_text(json.dumps({'pid':self.pid,'birth':self.birth,'task':self.task}))
            return self.directory
    def array(self,shape,dtype=float,fill=None,operation='Массив расчёта',disk=None):
        with self.lock:return self._array(shape,dtype,fill,operation,disk)
    def _array(self,shape,dtype,fill,operation,disk):
        shape=(shape,) if isinstance(shape,int) else tuple(int(x) for x in shape);dtype=np.dtype(dtype)
        if dtype.hasobject:raise TypeError('Дисковое хранение массивов object не поддерживается.')
        size=math.prod(shape)*dtype.itemsize
        self.checkpoint();available=self.available()
        use_disk=(size>=self.map_threshold or (available is not None and size>available//4)) if disk is None else bool(disk)
        if not size:use_disk=False
        if not use_disk:
            if available is not None and size>available:self.require(size,operation)
            try:out=np.empty(shape,dtype)
            except MemoryError:use_disk=True
        if use_disk:
            path=self.storage()/(uuid.uuid4().hex+'.bin')
            # Reserve real blocks before mapping. A sparse file can SIGBUS the
            # worker later on a full disk; ftruncate alone is not sufficient.
            try:
                free=shutil.disk_usage(path.parent).free
                if size+64*MIB>free:raise OSError('Недостаточно места для временных данных')
                with path.open('wb') as stream:
                    if hasattr(os,'posix_fallocate'):os.posix_fallocate(stream.fileno(),0,size)
                    else:
                        block=b'\0'*min(4*MIB,size)
                        for start in range(0,size,len(block)):stream.write(block[:min(len(block),size-start)])
                out=np.memmap(path,dtype=dtype,mode='r+',shape=shape)
            except (OSError,MemoryError) as error:
                path.unlink(missing_ok=True);raise InputError(f'{operation}: не удалось создать дисковое хранилище: {error}') from error
            with self.lock:
                if len(self.maps)>128:self.maps=[ref for ref in self.maps if ref() is not None]
                self.maps.append(weakref.ref(out))
            weakref.finalize(out,_release_mapping,out._mmap,path,self.lock)
        if fill is not None:
            flat=out.reshape(-1)
            for start in range(0,flat.size,65536):flat[start:start+65536]=fill
        return out
    def reclaim(self,force=False):
        now=time.monotonic()
        if not force and now-self._last_reclaim<.5:return
        self._last_reclaim=now
        with self.lock:
            refs=[]
            for ref in self.maps:
                array=ref()
                if array is None:continue
                refs.append(ref);array.flush()
                if hasattr(array._mmap,'madvise'):
                    array._mmap.madvise(mmap.MADV_DONTNEED)
            self.maps=refs
        if os.name=='nt' and refs:
            import ctypes
            kernel=ctypes.WinDLL('kernel32',use_last_error=True);kernel.GetCurrentProcess.restype=ctypes.c_void_p
            psapi=ctypes.WinDLL('psapi',use_last_error=True);psapi.EmptyWorkingSet.argtypes=[ctypes.c_void_p]
            psapi.EmptyWorkingSet(kernel.GetCurrentProcess())
    def close(self):
        self._stop.set()
        if self._watcher and self._watcher is not threading.current_thread():self._watcher.join(timeout=1)
        if self.native:self.native.close();self.native=None
        # Live views must stay usable: never forcibly close their mappings.
        self.reclaim(force=True)
        if self.directory:
            try:
                if not any(p.name!='owner.json' for p in self.directory.iterdir()):
                    (self.directory/'owner.json').unlink(missing_ok=True);self.directory.rmdir()
            except OSError:pass

def _release_mapping(mapping,path,lock):
    with lock:_release_mapping_locked(mapping,path)

def _release_mapping_locked(mapping,path):
    try:mapping.flush();mapping.close()
    except (OSError,BufferError):pass
    try:
        path.unlink(missing_ok=True)
        remaining=[p for p in path.parent.iterdir() if p.name!='owner.json']
        if not remaining:(path.parent/'owner.json').unlink(missing_ok=True);path.parent.rmdir()
    except OSError:pass

_current=None
_current_lock=threading.Lock()
def current():
    global _current
    with _current_lock:
        if _current is None or _current.pid!=os.getpid():_current=MemoryBudget();atexit.register(_current.close)
        return _current

def empty(shape,dtype=float,**kwargs):return current().array(shape,dtype,**kwargs)
def full(shape,value,dtype=float,**kwargs):return current().array(shape,dtype,fill=value,**kwargs)
def preflight(size,operation,spillable=0):
    # Only RAM scratch is non-spillable; no geometry/grid count ceiling.
    current().require(max(0,int(size)-int(spillable)),operation)

def cleanup_task(root,task):
    """Server calls only after the entire worker tree exited/cancelled."""
    budget=MemoryBudget(root)
    with budget.connection() as db:
        rows=db.execute('SELECT DISTINCT pid,birth FROM leases WHERE task=?',(task,)).fetchall()
        for pid,birth in rows:
            if not alive(pid,birth):db.execute('DELETE FROM leases WHERE pid=? AND birth=?',(pid,birth))
    for folder in Path(root).glob('arrays-*'):
        try:
            owner=json.loads((folder/'owner.json').read_text())
            if owner['task']==task and not alive(owner['pid'],owner['birth']):shutil.rmtree(folder)
        except (OSError,ValueError,KeyError):pass

def load_npz_array(path,key):
    """Decompress one NPY member into managed storage, never a full RAM copy."""
    import zipfile
    with zipfile.ZipFile(path) as archive,archive.open(key+'.npy') as stream:
        version=np.lib.format.read_magic(stream)
        if version==(1,0):shape,fortran,dtype=np.lib.format.read_array_header_1_0(stream)
        else:shape,fortran,dtype=np.lib.format.read_array_header_2_0(stream)
        if dtype.hasobject:raise InputError('Объектный массив в вычислительном кэше запрещён.')
        # Saved FGLab scalar fields are C order. F-order legacy members are read
        # as flat bytes, then viewed in the declared order without copying.
        out=empty(math.prod(shape),dtype);raw=memoryview(out).cast('B')
        for first in range(0,len(raw),4*MIB):
            target=raw[first:first+4*MIB];offset=0
            while offset<len(target):
                part=stream.read(len(target)-offset)
                if not part:raise InputError('Оборванный массив вычислительного кэша.')
                target[offset:offset+len(part)]=part;offset+=len(part)
        if stream.read(1):raise InputError('Лишние данные в вычислительном массиве.')
        return out.reshape(shape,order='F' if fortran else 'C')

def copy_array(values,disk=None):
    values=np.asarray(values);out=empty(values.shape,values.dtype,disk=disk)
    for start in range(0,values.size,65536):out.flat[start:start+65536]=values.flat[start:start+65536]
    return out
