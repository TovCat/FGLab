"""Bounded native-file tailing for every CLI calculation, including child jobs."""
from pathlib import Path
from contextlib import nullcontext
import codecs,hashlib,json,os,threading,time
from .native_progress import NativeParser
from .task_messages import event

NAMES={'orca.out','scf.out','sites.out','dipro.out','dimer.out','esp.out','fields.out','cube.out','atom.out','properties.out','pair.log','chelpg.out','gradient.out','hessian.out','nmrspectrum.out'}
EXCLUDE={'scratch','_scf_cache','private_cache','engine_data','.git','__pycache__'}

def native_files(root):
    if not root.is_dir():return
    for folder,dirs,files in os.walk(root):
        dirs[:]=[d for d in dirs if d not in EXCLUDE]
        for name in files:
            if name in NAMES or name in {'export-json.out','export-wfx.out','vpot.out'} or name.startswith(('scf_','worker_')) and name.endswith('.log'):yield Path(folder)/name
            elif name=='.orca-stage.json':
                try:
                    record=json.loads((Path(folder)/name).read_text(encoding='utf8'));native=Path(record['source'])
                    if native.name.startswith('orca-') and native.parent.name.startswith('fglab-'):
                        for filename in NAMES|{'export-json.out','export-wfx.out','vpot.out'}:
                            if (native/filename).is_file():yield native/filename
                except (OSError,ValueError,KeyError):pass

class NativeMonitor:
    def __init__(self,root,log,clock=time.time):
        self.root=Path(root).resolve();self.log=log;self.clock=clock;self.files={};self.stop=threading.Event();self.last_scan=0.;self.started=clock();self.diagnostics=set();self.baseline={};self.aliases={};self.poll_lock=threading.RLock()
        for path in native_files(self.root):self.baseline[path]=path.stat()
    def new(self,path,offset=0):
        label=path.relative_to(self.root).as_posix() if path.is_relative_to(self.root) else 'ORCA scratch/'+path.parent.name+'/'+path.name
        return {'offset':offset,'pending':'','decoder':codecs.getincrementaldecoder('utf8')(errors='replace'),'parser':NativeParser(label),'stamp':path.stat().st_mtime_ns,'digest':hashlib.sha256(),'inode':path.stat().st_ino}
    def scan_aliases(self):
        # An ASCII scratch and its published copy are one logical output.
        for folder,dirs,files in os.walk(self.root):
            dirs[:]=[d for d in dirs if d not in EXCLUDE]
            if '.orca-stage.json' not in files:continue
            try:
                record=json.loads((Path(folder)/'.orca-stage.json').read_text(encoding='utf8'));native=Path(record['source']);target=Path(folder)
                if native.name.startswith('orca-') and native.parent.name.startswith('fglab-'):
                    for name in NAMES|{'export-json.out','export-wfx.out','vpot.out'}:self.aliases[native/name]=target/name
            except (OSError,ValueError,KeyError):continue
    def discover(self):
        self.scan_aliases();candidates={}
        for path in native_files(self.root):
            canonical=self.aliases.get(path,path)
            # Prefer the live scratch while the native process owns it.
            if canonical not in candidates or path in self.aliases:candidates[canonical]=path
        for canonical,path in candidates.items():
            if path in self.files:continue
            previous=next((p for p,r in self.files.items() if r.get('canonical',p)==canonical),None)
            try:
                stat=path.stat();old=self.baseline.get(path)
                if previous is not None:
                    row=self.files[previous];remaining=row['offset'];digest=hashlib.sha256()
                    with path.open('rb') as stream:
                        while remaining:
                            block=stream.read(min(262144,remaining))
                            if not block:break
                            digest.update(block);remaining-=len(block)
                    if not remaining and digest.digest()==row['digest'].digest():
                        del self.files[previous];self.files[path]=row;row.update(stamp=stat.st_mtime_ns,inode=stat.st_ino);continue
                    del self.files[previous]
                elif old is not None and stat.st_mtime_ns==old.st_mtime_ns and stat.st_size==old.st_size:continue
                elif old is None and stat.st_mtime<self.started:self.baseline[path]=stat;continue
                row=self.new(path);row['canonical']=canonical
                row['parser']=NativeParser(canonical.relative_to(self.root).as_posix() if canonical.is_relative_to(self.root) else str(canonical));self.files[path]=row
            except OSError:continue
    def emit(self,row,line):
        from .task_messages import WRITE_LOCK
        parser=row['parser']
        with WRITE_LOCK:
            # Disk console is complete; the GUI deliberately retains a tail.
            self.log('['+parser.engine+' · '+parser.source+'] '+line.rstrip('\r\n'))
            parsed=parser.parse(line)
            if parsed:event(self.log,'native',native=parsed,message=parsed['message'])
    def poll(self,final=False):
        with self.poll_lock:self._poll(final)
    def _poll(self,final=False):
        now=self.clock()
        if final or now-self.last_scan>=1:self.discover();self.last_scan=now
        for path,row in list(self.files.items()):
            try:
                st=path.stat()
                if st.st_size<row['offset'] or st.st_ino!=row['inode'] or st.st_size==row['offset'] and st.st_mtime_ns!=row['stamp']:
                    canonical=row.get('canonical',path);row=self.files[path]=self.new(path);row['canonical']=canonical;row['parser']=NativeParser(canonical.relative_to(self.root).as_posix() if canonical.is_relative_to(self.root) else str(canonical))
                if st.st_size>row['offset']:
                    with path.open('rb') as src:src.seek(row['offset']);data=src.read(4*1024*1024 if final else 262144);row['offset']=src.tell()
                    row['digest'].update(data);row['stamp']=st.st_mtime_ns;row['pending']+=row['decoder'].decode(data)
                    lines=row['pending'].splitlines(keepends=True);row['pending']=''
                    if lines and not lines[-1].endswith(('\n','\r')):row['pending']=lines.pop()
                    for line in lines:self.emit(row,line)
                    # Unusual single-line utility output must not grow RAM forever.
                    while len(row['pending'])>65536:
                        self.emit(row,row['pending'][:65536]);row['pending']=row['pending'][65536:]
                if final and row['offset']>=st.st_size:
                    row['pending']+=row['decoder'].decode(b'',final=True)
                    row['decoder']=codecs.getincrementaldecoder('utf8')(errors='replace')
                    if row['pending']:self.emit(row,row['pending']);row['pending']=''
            except (OSError,ValueError,OverflowError):continue
    def work(self):
        while not self.stop.wait(.2):
            try:self.poll()
            except Exception as error:
                # Monitoring failure must not abort a scientific calculation.
                key=type(error).__name__
                if key not in self.diagnostics:self.diagnostics.add(key);event(self.log,'detail',message='Нативный журнал временно недоступен: '+key)
    def __enter__(self):self.thread=threading.Thread(target=self.work,daemon=True);self.thread.start();return self
    def __exit__(self,*args):
        self.stop.set();self.thread.join(timeout=3)
        try:
            while True:
                self.poll(final=True)
                if all(not p.is_file() or p.stat().st_size<=r['offset'] for p,r in self.files.items()):break
        except Exception:pass # Monitoring cannot turn a completed calculation into failure.

def for_request(args):
    keys=('polymer','fukui','prepare_fields','photophysics','atomic_density','crystal_analysis','exciton','transport','intermol','interaction','molecule','molecule_properties','run','orbital_cube','field_cube')
    source=next((getattr(args,k,None) for k in keys if getattr(args,k,None)),None)
    if not source:return nullcontext()
    try:
        data=json.loads(Path(source).read_text(encoding='utf8'));settings=data.get('settings',data)
        root=settings.get('output') or data.get('folder') or data.get('source_folder')
        if not root:return nullcontext()
        root=Path(root)
        if not root.is_absolute():root=Path(source).resolve().parent/root
        return NativeMonitor(root,lambda message:print(message,flush=True))
    except (OSError,ValueError,TypeError):return nullcontext()
