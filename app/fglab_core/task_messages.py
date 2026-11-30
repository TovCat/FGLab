"""Versioned stdout events and live native logs; only the standard library."""
from pathlib import Path
import codecs,json,re,threading,time
PREFIX='FGLAB_EVENT '
PREFIXES=(PREFIX,)
def event_payload(line):
    return next((line[len(prefix):] for prefix in PREFIXES if line.startswith(prefix)),None)
WRITE_LOCK=threading.RLock()

def event(log,kind='progress',**fields):
    message={'schema':1,'kind':kind,'timestamp':time.time(),**fields}
    with WRITE_LOCK:log(PREFIX+json.dumps(message,ensure_ascii=False,allow_nan=False))

class LiveOutput:
    def __init__(self,path,log,label):
        self.path=Path(path);self.log=log;self.label=label;self.stop=threading.Event();self.offset=0;self.pending=''
        self.decoder=codecs.getincrementaldecoder('utf8')(errors='replace');self.read_lock=threading.Lock()
    def read(self):
        with self.read_lock:self._read()
    def _read(self):
        try:
            with self.path.open('rb') as stream:stream.seek(self.offset);data=stream.read(262144);self.offset=stream.tell()
        except OSError:return
        self.pending+=self.decoder.decode(data)
        lines=self.pending.split('\n');self.pending=lines.pop()
        if len(self.pending)>16384:
            lines.append(self.pending[:16384]);self.pending=self.pending[16384:]
        for line in lines:
            with WRITE_LOCK:self.log('['+self.label+'] '+line.rstrip('\r'))
    def work(self):
        while not self.stop.wait(.2):self.read()
    def __enter__(self):
        self.thread=threading.Thread(target=self.work,daemon=True);self.thread.start();return self
    def __exit__(self,*args):
        self.stop.set();self.thread.join(timeout=2)
        while True:
            before=self.offset;self.read()
            if self.offset==before:break
        self.pending+=self.decoder.decode(b'',final=True)
        if self.pending:
            with WRITE_LOCK:self.log('['+self.label+'] '+self.pending)
            self.pending=''

class TaskState:
    PHASES={'photophysics':'Фотофизика · зависимости ORCA','sites-lattice':'Кристаллическое окружение сайтов','density':'Электронная плотность: квадратура','network':'Транспортная сеть','reorganization':'Энергия реорганизации','esp':'Электростатический потенциал','surface-refine':'Уточнение поверхности','scf-complete':'Электронная плотность готова','prepare':'Подготовка','scf':'SCF молекул','map':'Карта потенциала',
            'interaction':'Взаимодействия','export':'Сохранение результатов','checks':'Тест работы',
            'pes':'Скан PES','workflow':'Группа расчётов','cube':'Орбитальный Cube','optimize':'Оптимизация геометрии','charges':'Атомные заряды','excited':'Возбуждённые состояния',
            'frequencies':'Частоты и термохимия','atoms':'Свободные атомы','solvation':'Растворитель PCM','polarizability':'Поляризуемость','charge-cycle':'Заряженные состояния','hirshfeld':'Поверхность Хиршфельда','sites':'Энергии сайтов','coupling':'Электронные связи DIPRO'}
    PHASES.update({'morphology':'Морфология BFDH','rugosity':'Шероховатость поверхности','excited_states':'Локальные возбуждения ORCA','spectrum':'Спектр Френкеля','transport':'Диффузия экситонов'})
    def __init__(self):self.reset('Нет текущей задачи')
    def reset(self,title):
        self.title=title;self.phase='prepare';self.message='';self.completed=0;self.total=None;self.unit='';self.counts={};self.status='running'
    def accept(self,line):
        payload=event_payload(line)
        if payload is None:return False
        try:
            data=json.loads(payload)
            if not isinstance(data,dict) or data.get('schema')!=1:return False
            kind=data.get('kind')
            if kind not in ('plan','phase','progress','detail','finish','native'):return False
            if kind=='native':return False
            completed=data.get('completed');total=data.get('total')
            for value in (completed,total):
                if value is not None and (isinstance(value,bool) or not isinstance(value,int) or value<0):return False
            if total is not None and completed is not None and completed>total:return False
            if 'counts' in data:
                if not isinstance(data['counts'],dict) or any(isinstance(v,bool) or not isinstance(v,int) or v<0 for v in data['counts'].values()):return False
                self.counts.update(data['counts'])
            if kind in ('phase','progress'):
                if data.get('phase')!=self.phase:
                    self.completed=0;self.total=None;self.unit=''
                self.phase=str(data.get('phase',self.phase))
                if self.status!='stopping':self.status='running'
                if completed is not None:self.completed=completed
                if total is not None:self.total=total
                if 'unit' in data:self.unit=str(data['unit'])
            if 'message' in data:self.message=str(data['message'])
            if kind=='finish':
                # Nested molecule completions (transport/ESP) are not process completion.
                if data.get('status') in ('failed','preliminary'):self.status=data['status']
            return True
        except (TypeError,ValueError):return False
    @property
    def counter(self):return f'{self.completed} / {self.total} {self.unit}' if self.total is not None else 'Объём уточняется'
    @property
    def summary(self):
        c=self.counts;parts=[]
        if 'scf_total' in c:parts.append(f'SCF: {c.get("scf_done",0)} / {c["scf_total"]}')
        if 'point_total' in c:parts.append(f'Точки: {c.get("point_done",0)} / {c["point_total"]}')
        if 'checks_total' in c:parts.append(f'Проверки: {c.get("checks_done",0)} / {c["checks_total"]}')
        if 'state_total' in c:parts.append(f'Состояния: {c.get("state_done",0)} / {c["state_total"]}')
        if c.get('failed_points'):parts.append(f'Ошибок в точках: {c["failed_points"]}')
        return ' · '.join(parts)
