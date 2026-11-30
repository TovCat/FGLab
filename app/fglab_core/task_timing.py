"""Measured stage ETA, convergence hints and bounded machine-local timing history."""
from collections import deque
from pathlib import Path
import hashlib,json,math,statistics,time
from .task_messages import event_payload
from . import __version__

LABELS={'workflow':'Группа молекулярных расчётов','prepare':'Подготовка','scf':'Электронная плотность','optimize':'Оптимизация геометрии','charges':'Атомные заряды','excited':'Возбуждённые состояния','frequencies':'Частоты и термохимия','charge-cycle':'Заряженные состояния','polarizability':'Поляризуемость','atoms':'Свободные атомы','solvation':'Растворитель','pes':'Скан геометрий','cube':'Изоповерхность','esp':'Электростатический потенциал','hirshfeld':'Поверхность Хиршфельда','surface-refine':'Уточнение поверхности','sites-lattice':'Кристаллическое окружение сайтов','sites':'Энергии сайтов','reorganization':'Энергия реорганизации','coupling':'DIPRO','network':'Транспортная сеть','map':'Карта потенциала','interaction':'Взаимодействия','export':'Сохранение результатов','checks':'Проверка движка'}

LABELS.update({'morphology':'Морфология BFDH','rugosity':'Шероховатость поверхности','excited_states':'Локальные возбуждения ORCA','spectrum':'Спектр Френкеля','transport':'Диффузия экситонов'})

def plan_for(action,data):
    s=data.get('settings',data);mode=data.get('mode','');calc=s.get('calculation','orbitals');plan=[]
    def add(*phases):plan.extend(phases)
    if data.get('format')=='FGLab-molecule-workflow':
        return ['workflow','export']
    if action=='crystal-analysis':
        add('morphology')
        if s.get('calculate_rugosity'):add('rugosity')
        add('export')
    elif action=='exciton':
        if not data.get('source_folder'):add('excited_states')
        if data.get('stage')!='states':add('spectrum')
        if data.get('stage','all') in ('all','transport'):add('transport')
        add('export')
    elif action=='transport':
        if s.get('site_energies'):add('sites','sites-lattice')
        if min(float(s.get('lambda_hole_ev',0)),float(s.get('lambda_electron_ev',0)))<=0:add('reorganization')
        add('coupling','network','export')
    elif action=='molecule':
        if s.get('optimize'):add('optimize')
        add('pes' if calc=='pes' else 'scf')
        extra={'charges':['charges'],'uv':['excited'],'ir':['frequencies'],'gibbs':['frequencies','atoms'],'ip_ea':['charge-cycle'],'reorganization':['charge-cycle'],'polarizability':['polarizability']}.get(calc,[]);add(*extra)
        if calc=='gibbs' and s.get('solvent','gas')!='gas':add('solvation')
        add('export')
    elif action=='intermol':
        if mode=='hirshfeld':
            add('hirshfeld','surface-refine')
            if s.get('hirshfeld_esp'):add('esp')
        elif mode=='hirshfeld_esp':add('esp')
        elif mode=='framework':add('interaction')
        else:add('interaction')
        add('export')
    elif action=='interaction':add('scf','interaction','export')
    elif action=='run':add('scf','map','export')
    elif action in ('orbital-cube','field-cube'):add('cube',*(['esp'] if action=='field-cube' else []))
    else:add('checks' if action=='doctor' else 'prepare')
    return plan

def history_key(action,data):
    def clean(value):
        if isinstance(value,dict):return {k:clean(v) for k,v in value.items() if k not in ('output','project_name','project_root','result','interaction_settings','view')}
        if isinstance(value,list):return [clean(v) for v in value]
        if isinstance(value,str):
            p=Path(value)
            try:
                if p.is_file():return {'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
            except (OSError,ValueError):pass
        return value
    return hashlib.sha256(json.dumps([__version__,action,clean(data)],sort_keys=True,ensure_ascii=False,default=str).encode()).hexdigest()

def duration(seconds):
    seconds=max(0,int(round(seconds)))
    if seconds<60:return str(seconds)+' с'
    if seconds<3600:return f'{seconds//60} мин {seconds%60:02d} с'
    return f'{seconds//3600} ч {seconds%3600//60:02d} мин'

def span(estimate):
    low,high=estimate;return duration(low)+' – '+duration(high)

class TimingHistory:
    def __init__(self,path=None):
        if path is None:
            from .preferences import config_path
            path=config_path().with_name('timing-history.json')
        self.path=Path(path)
    def read(self):
        try:
            d=json.loads(self.path.read_text());return d['runs'][-100:] if isinstance(d,dict) and d.get('schema')==1 and isinstance(d.get('runs'),list) else []
        except (OSError,ValueError,TypeError,KeyError):return []
    def save(self,key,phases,total):
        runs=self.read();runs.append({'key':key,'at':time.time(),'phases':phases,'total':total})
        try:
            from .project_store import atomic_json
            atomic_json(self.path,{'schema':1,'runs':runs[-100:]})
        except OSError:pass

class TaskTiming:
    def __init__(self,action='',data=None,clock=time.monotonic,history=None):
        self.clock=clock;self.start=clock();self.wall_start=time.time();self.last_activity=self.start;self.action=action;self.data=data or {};self.plan=plan_for(action,self.data);self.key=history_key(action,self.data);self.history=history or TimingHistory();self.previous=[r for r in self.history.read() if r.get('key')==self.key][-8:]
        self.phase='prepare';self.phase_start=self.start;self.completed=0;self.total=None;self.points=deque(maxlen=8);self.points.append((self.start,0));self.accumulated={};self.native={};self.native_message='';self.bound=False;self.ended=None;self.finished=False;self._saved=False
    def stage(self,phase):
        if self.action=='transport' and phase not in ('sites','sites-lattice','reorganization','coupling','network','export'):
            return 'reorganization' if self.phase=='reorganization' or phase in ('optimize','charge-cycle','frequencies') else self.phase
        if self.action in ('run','interaction') and self.phase=='scf' and phase in ('charges','cube','density'):return 'scf'
        if phase in ('scf-complete','properties'):return self.phase
        return phase
    def accept(self,line):
        payload=event_payload(line)
        if payload is None:return
        try:d=json.loads(payload)
        except (TypeError,ValueError):return
        if not isinstance(d,dict) or d.get('schema')!=1:return
        now=self.clock();stamp=d.get('timestamp')
        if isinstance(stamp,(int,float)) and math.isfinite(stamp):now=max(self.start,min(now,self.start+stamp-self.wall_start))
        self.last_activity=max(self.last_activity,now)
        if d.get('kind')=='native':
            n=d.get('native',{})
            if not isinstance(n,dict):return
            key=(n.get('source'),n.get('metric'),n.get('serial'),n.get('segment'))
            row=self.native.setdefault(key,{'samples':deque(maxlen=7),'at':now,'done':False});row['at']=now;row['done']=n.get('event')=='complete';row['value']=n
            if n.get('event')=='iteration':row['samples'].append((now,n))
            if len(self.native)>256:
                keep=sorted(self.native,key=lambda k:self.native[k]['at'])[-128:];self.native={k:self.native[k] for k in keep}
            self.native_message=n.get('message',d.get('message',''));return
        if d.get('kind') not in ('phase','progress','detail','plan'):return
        if d.get('kind') in ('phase','progress'):
            phase=self.stage(d.get('phase',self.phase));done=d.get('work_completed',d.get('completed'));total=d.get('work_total',d.get('total'))
            # Subordinate molecular phases must not reset outer reorganization timing.
            subordinate=d.get('phase')!=phase
            if phase!=self.phase:
                self.accumulated[self.phase]=self.accumulated.get(self.phase,0)+now-self.phase_start
                self.phase=phase;self.phase_start=now;self.completed=0;self.total=None;self.points.clear();self.points.append((now,0));self.bound=False
            if not subordinate:
                if isinstance(done,int) and done>=0:
                    if done<self.completed or total is not None and total!=self.total and done==0:
                        self.accumulated[self.phase]=self.accumulated.get(self.phase,0)+now-self.phase_start
                        self.points.clear();self.points.append((now,0));self.phase_start=now
                    if done!=self.completed:self.points.append((now,done))
                    self.completed=done
                if isinstance(total,int) and total>0:self.total=total
                self.bound=bool(d.get('estimate_bound',self.bound))
    def native_estimate(self):
        now=self.clock();hints=[]
        for row in self.native.values():
            if row['done'] or now-row['at']>1800:continue
            samples=list(row['samples']);last=row.get('value',{})
            if last.get('metric') in ('displacements','pbc','finite-pairs') and len(samples)>=2:
                a,b=samples[0],samples[-1];n=b[1].get('completed',0)-a[1].get('completed',0)
                if n>0 and b[0]>a[0]:
                    left=(last.get('total',0)-last.get('completed',0))*(b[0]-a[0])/n;hints.append((left,{'displacements':'численных производных','pbc':'текущей оболочки OCC (дальше проверка сходимости)','finite-pairs':'пар фиксированного окружения в текущей точке'}[last.get('metric')]))
            elif last.get('metric') in ('scf','optimize','response') and len(samples)>=4:
                a,b=samples[0],samples[-1];iters=b[1].get('iteration',0)-a[1].get('iteration',0)
                if iters<=0 or b[0]-a[0]<.2:continue
                estimates=[]
                targets=[('residual','residual_goal')]+([('energy_change','energy_goal')] if last.get('metric')=='scf' else [])
                for field,goal in targets:
                    values=[s[1].get(field) for s in samples];target=last.get(goal)
                    if target and all(v is not None and v>0 and math.isfinite(v) for v in values) and values[-1]<values[0]:
                        slope=math.log(values[-1]/values[0])/iters
                        # Oscillatory/non-decreasing SCF gives no promised convergence time.
                        falls=sum(y<x for x,y in zip(values,values[1:]))
                        if slope<-.02 and falls>=len(values)-2:estimates.append(max(1.,math.log(target/values[-1])/slope))
                if len(estimates)==len(targets) and max(estimates)<100:
                    raw=max(estimates)*(b[0]-a[0])/iters;age=now-b[0]
                    if age<max(300,raw*3):hints.append((max(raw-age,(b[0]-a[0])/iters*.5,age*.5),{'scf':'текущего SCF по тренду сходимости','optimize':'оптимизации по тренду сил/смещений (грубая оценка)','response':'решателя возбуждённых состояний по невязкам'}[last.get('metric')]))
        if not hints:return None
        value,label=max(hints);return (max(1.,value*.5),max(2.,value*2.5)),label
    def stage_estimate(self):
        now=self.clock()
        if self.total is not None and self.completed>0 and self.completed<self.total:
            samples=list(self.points);first=samples[0];last=samples[-1];n=last[1]-first[1]
            if n>0 and last[0]-first[0]>.1:
                rate=(last[0]-first[0])/n;expected=(self.total-self.completed)*rate;age=now-last[0]
                # An overdue work unit expands the estimate instead of reaching zero.
                expected=max(expected-age,rate*.5,age*.5)
                return (max(1.,expected*.6),max(2.,expected*1.8))
        old=[r.get('phases',{}).get(self.phase) for r in self.previous];old=[v for v in old if isinstance(v,(float,int)) and v>0]
        if old:
            elapsed=now-self.phase_start;remaining=max(statistics.median(old)-elapsed,elapsed*.15,1.);return (max(1.,remaining*.5),max(2.,remaining*2))
        return None
    def text(self):
        if self.finished:return 'Затрачено '+duration((self.ended or self.clock())-self.start)
        now=self.clock();current=self.stage_estimate();parts=[]
        if current:parts.append(('До предела текущего этапа ≈ ' if self.bound else 'Этап: осталось ≈ ')+span(current))
        elif (native:=self.native_estimate()):parts.append('Оценка '+native[1]+': ≈ '+span(native[0]))
        else:parts.append('Время этапа уточняется по выполненной работе / сходимости')
        index=self.plan.index(self.phase) if self.phase in self.plan else -1;future=self.plan[index+1:] if index>=0 else self.plan
        future_est=[];unknown=[]
        for phase in future:
            old=[r.get('phases',{}).get(phase) for r in self.previous];old=[v for v in old if isinstance(v,(int,float)) and v>0]
            if old:future_est.append(statistics.median(old))
            else:unknown.append(LABELS.get(phase,phase))
        if current and not unknown:
            rest=sum(future_est);parts.append('До конца ≈ '+span((current[0]+rest*.6,current[1]+rest*1.8))+' (по этапам и истории)')
        elif unknown:parts.append('Ещё: '+', '.join(unknown)+'; общее время пока неизвестно')
        if now-self.last_activity>5:parts.append('Новых сообщений '+duration(now-self.last_activity)+'; процесс выполняется, сходимость не подтверждена')
        return ' · '.join(parts)
    def finish(self,success):
        if self.finished:return
        self.ended=self.clock();self.finished=True;self.accumulated[self.phase]=self.accumulated.get(self.phase,0)+self.ended-self.phase_start
        if success and not self._saved:self.history.save(self.key,self.accumulated,self.ended-self.start);self._saved=True
