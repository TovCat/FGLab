"""CPU/file-only result snapshots; one bounded reader, immutable cache ownership."""
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from pathlib import Path
from threading import Lock,Event
import copy,csv,json

NAMES=('summary.json','summary.partial.json','electronic-properties.json','ir.json','nmr.json','epr.json','vibronic.json','thermochemistry.json','optimization-history.jsonl','optimization-history.json','excited_states.csv','STATUS.txt','pes.npz','vibronic.partial.json','excited-optimization.json','excited-optimization.partial.json','charge_cycles.partial.json','soc.json','polarizability.json','input.json','quantum/result.json')
def stamp(folder):
    result=[]
    for name in NAMES:
        try:s=(Path(folder)/name).stat();result.append((name,s.st_mtime_ns,s.st_size))
        except OSError:result.append((name,None,None))
    return tuple(result)
def read_summary(folder):
    from .result_discovery import discover
    summary=discover(folder)
    from .orca_policy import require_molecular_result
    require_molecular_result(summary)
    if (folder/'ir.json').is_file():summary['ir']=json.loads((folder/'ir.json').read_text(encoding='utf8'))
    elif summary.get('thermochemistry',{}).get('ir'):summary['ir']=summary['thermochemistry']['ir']
    if 'excited_states' not in summary and (folder/'excited_states.csv').is_file():
        with (folder/'excited_states.csv').open(encoding='utf8') as f:summary['excited_states']=[{k:v if k=='spin' else float(v) for k,v in row.items()} for row in csv.DictReader(f)]
    return summary
class ResultModelStore:
    def __init__(self):
        self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='FGLab-result-read');self.cache=OrderedDict();self.revisions=OrderedDict();self.lock=Lock();self.bytes=0;self.closed=False;self.watch_future=None;self.events={}
    def revision(self,folder):
        with self.lock:return self.revisions.get(str(Path(folder)))
    def read(self,store,folder,cancel=None):
        # Copy/relocate and parse using a captured project store, never Tk.
        from .result_import import import_atomic
        source=Path(folder);folder=import_atomic(store,source,cancel or Event());revision=stamp(folder);key=(store.identity,str(folder),revision)
        with self.lock:cached=self.cache.get(key)
        if cached is not None:
            with self.lock:self.cache.move_to_end(key);self.revisions[str(folder)]=revision
            return folder,copy.deepcopy(cached[0]),revision,cached[2]
        summary=read_summary(folder)
        from .molecule_summary import format_summary
        text=format_summary(summary);cost=len(json.dumps(summary,ensure_ascii=False).encode('utf8'))+len(text.encode('utf8'))
        snapshot=copy.deepcopy(summary) if cost<=64*1024*1024 else None
        with self.lock:
            self.revisions[str(folder)]=revision;self.revisions.move_to_end(str(folder))
            while len(self.revisions)>32:self.revisions.popitem(last=False)
            if cost<=64*1024*1024:
                while self.cache and (len(self.cache)>=16 or self.bytes+cost>64*1024*1024):
                    _,(_,old,_)=self.cache.popitem(last=False);self.bytes-=old
                self.cache[key]=(snapshot,cost,text);self.bytes+=cost
        return folder,summary,revision,text
    def submit(self,store,folder):
        event=Event();future=self.pool.submit(self.read,store,folder,event)
        with self.lock:self.events[future]=event
        def done(f):
            with self.lock:self.events.pop(f,None)
        future.add_done_callback(done);return future
    def cancel(self,future):
        with self.lock:event=self.events.get(future)
        if event:event.set()
        future.cancel()
    def watch(self):
        if self.closed or (self.watch_future is not None and not self.watch_future.done()):return
        with self.lock:folders=list(self.revisions)
        def update():
            values={f:stamp(f) for f in folders}
            with self.lock:self.revisions.update(values)
        self.watch_future=self.pool.submit(update)
    def flush(self):self.pool.submit(lambda:None).result()
    def close(self):
        self.closed=True
        with self.lock:events=list(self.events.values())
        for event in events:event.set()
        self.pool.shutdown(wait=True,cancel_futures=True)
