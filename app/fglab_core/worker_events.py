"""Bounded GUI events; completion and result markers cannot be starved by logs."""
from collections import deque
import queue, threading
from .task_messages import PREFIXES,event_payload

class EventBuffer:
    def __init__(self,capacity=256):
        self.raw=deque(maxlen=capacity);self.important=deque();self.lock=threading.Lock();self.counter=0
    def put(self,item):
        kind,value=item
        important=kind!='log' or str(value).startswith((*PREFIXES,'MOLECULE_DONE ','PREPARE_FIELDS_DONE ','ORBITAL_CUBE_DONE ','FIELD_CUBE_DONE ','INTERACTION_DONE ','DONE ','Результаты'))
        with self.lock:
            self.counter+=1
            # Coalesce repeat telemetry by source, preserving all phase/finish markers.
            if important and kind=='log' and len(self.important)>128:
                import json
                try:
                    d=json.loads(event_payload(str(value)) or '{}');coalescible=d.get('kind') in ('progress','detail') or d.get('kind')=='native' and d.get('native',{}).get('event') in ('iteration','detail')
                    key=(d.get('kind'),d.get('phase'),d.get('native',{}).get('source'),d.get('native',{}).get('metric'))
                    if coalescible:
                        for i,(_,entry) in enumerate(self.important):
                            if entry[0]!='log':continue
                            try:old=json.loads(event_payload(str(entry[1])) or '{}')
                            except ValueError:continue
                            oldkey=(old.get('kind'),old.get('phase'),old.get('native',{}).get('source'),old.get('native',{}).get('metric'))
                            if oldkey==key:del self.important[i];break
                except (TypeError,ValueError):pass
            (self.important if important else self.raw).append((self.counter,item))
    def get_nowait(self):
        with self.lock:
            if not self.raw and not self.important:raise queue.Empty
            group=self.important if not self.raw or self.important and self.important[0][0]<self.raw[0][0] else self.raw
            return group.popleft()[1]
    def empty(self):
        with self.lock:return not self.raw and not self.important

class SimpleLog:
    """Timestamped milestones plus throttled live progress, independent of raw volume."""
    def __init__(self,clock=None):
        import time
        self.clock=clock or time.time;self.started=self.clock();self.seen={};self.previous=None
    def parse(self,line):
        import json,time
        from .task_timing import LABELS
        now=self.clock();payload=event_payload(line);key=None;milestone=True;message=None;stamp=now
        if payload is not None:
            try:d=json.loads(payload)
            except ValueError:return None
            if not isinstance(d,dict):return None
            stamp=d.get('timestamp',now)
            if not isinstance(stamp,(int,float)) or not 0<stamp<1e12:stamp=now
            kind=d.get('kind');message=d.get('message');key=(kind,d.get('phase'))
            if kind=='native':
                n=d.get('native',{});key=('native',n.get('source'),n.get('metric'),n.get('serial'),n.get('segment'));milestone=bool(n.get('milestone')) or n.get('event') in ('complete','warning','start','step','result')
                message=str(message or '')
            elif kind=='progress':
                done,total=d.get('completed'),d.get('total');milestone=done is not None and done==total
                count=f'{done}/{total}' if total is not None else str(done) if done is not None else ''
                message=message or (LABELS.get(d.get('phase'),d.get('phase','Расчёт'))+': '+count+' '+d.get('unit',''))
            elif kind not in ('phase','finish','detail','plan'):return None
            elif kind in ('detail','plan'):milestone=False
        elif line.startswith(('ORCA ','CHELPG:','Фотофизика:','Спектроскопия:','Ошибка','ВНИМАНИЕ','Результаты','DIPRO завершился','Расчёт завершился','Сеть ','Повторно используется','Оптимизация:','Оптимизация не сошлась','Монитор памяти')):message=line;key=('text',line)
        if not message:return None
        old=self.seen.get(key)
        if old and ((not milestone and now-old[0]<2) or message==old[1]):return None
        self.seen[key]=(now,message)
        if len(self.seen)>500:self.seen=dict(list(self.seen.items())[-250:])
        elapsed=max(0,int(stamp-self.started));prefix=time.strftime('%H:%M:%S',time.localtime(stamp));return f'[{prefix}] '+str(message)
