"""Persistent ORCA optimization trajectories, with no engine monkey patches."""
from pathlib import Path
from contextlib import contextmanager
import importlib,inspect,json,os,uuid
import numpy as np
from .models import BOHR
from .project_store import atomic_json

class Recorder:
    def __init__(self,folder,stage,settings,attempt=1,state=None):
        self.folder=Path(folder).resolve();self.folder.mkdir(parents=True,exist_ok=True);self.stage=stage;self.ident=uuid.uuid4().hex
        self.path=self.folder/'optimization-history.jsonl';self.previous=None;self.count=0
        self.metadata={'event':'attempt','id':self.ident,'stage':stage,'attempt':attempt,'method':settings.functional,'basis':settings.basis,'charge':(state or {}).get('charge',settings.charge),'multiplicity':(state or {}).get('multiplicity',settings.multiplicity),'solvent':'gas' if settings.calculation=='gibbs' else settings.solvent,'convergence':settings.opt_convergence,'geometry_units':'angstrom','gradient_units':'Eh/bohr','status':'running'}
        self.write(self.metadata)
    def write(self,row):
        with self.path.open('a',encoding='utf8') as stream:stream.write(json.dumps(row,allow_nan=False)+'\n');stream.flush();os.fsync(stream.fileno())
    def point(self,xyz_bohr,energy,gradient,iteration=None):
        xyz=np.array(xyz_bohr,float,copy=True)*BOHR;g=np.asarray(gradient,float)
        if xyz.shape!=g.shape or xyz.ndim!=2 or xyz.shape[1]!=3 or not np.isfinite([xyz,g]).all() or not np.isfinite(energy):raise ValueError('Некорректный шаг оптимизации.')
        displacement=None if self.previous is None else (xyz-self.previous)/BOHR
        self.count+=1
        self.write({'event':'point','attempt_id':self.ident,'stage':self.stage,'step':int(iteration or self.count),'evaluation':self.count,'geometry_a':xyz.tolist(),'energy_hartree':float(energy),'gradient_au':g.tolist(),'max_gradient_au':float(abs(g).max()),'rms_gradient_au':float(np.sqrt(np.mean(g*g))),'max_displacement_bohr':None if displacement is None else float(abs(displacement).max()),'rms_displacement_bohr':None if displacement is None else float(np.sqrt(np.mean(displacement*displacement)))})
        self.previous=xyz
    def finish(self,status,error=None):self.write({'event':'end','attempt_id':self.ident,'status':status,'evaluations':self.count,'error':error})


def import_orca(native_folder,folder,stage,settings,result):
    from .orca_trajectory import steps
    recorder=Recorder(folder,stage,settings)
    relative=Path(native_folder).resolve().relative_to(Path(folder).resolve()).as_posix()
    recorder.write({'event':'native_source','attempt_id':recorder.ident,'folder':relative})
    for row in steps(native_folder,result['elements']):
        recorder.count+=1
        recorder.write({'event':'point','attempt_id':recorder.ident,'stage':stage,'evaluation':recorder.count,'gradient_au':None,**row})
    recorder.finish('converged' if result.get('optimized') else 'failed')


def load(folder):
    attempts={};rows=[];path=Path(folder)/'optimization-history.jsonl'
    if path.is_file():
        with path.open(encoding='utf8') as stream:
            for line in stream:
                try:row=json.loads(line)
                except ValueError:continue  # a torn final append never loses earlier steps
                if row.get('event')=='attempt':attempts[row['id']]=row
                elif row.get('event')=='end' and row.get('attempt_id') in attempts:attempts[row['attempt_id']].update(status=row['status'],error=row.get('error'))
                elif row.get('event')=='native_source' and row.get('attempt_id') in attempts:attempts[row['attempt_id']]['native_folder']=row['folder']
                elif row.get('event')=='gradient_policy' and row.get('attempt_id') in attempts:attempts[row['attempt_id']]['gradient_policy']=row
                elif row.get('event')=='point':rows.append(row)
    try:status=(Path(folder)/'STATUS.txt').read_text().strip()
    except OSError:status='UNKNOWN'
    for attempt in attempts.values():
        if attempt.get('status')=='running' and status!='RUNNING':attempt['status']='interrupted'
    # Read native output when opening an existing ORCA result too. No SCF and
    # no writeback; metrics are associated by the explicit ORCA cycle index.
    from .orca_trajectory import steps,METRIC_KEYS
    for attempt in attempts.values():
        relative=attempt.get('native_folder') or ('quantum' if attempt.get('stage')=='neutral' else None)
        if not relative:continue
        native=(Path(folder)/relative).resolve()
        if not native.is_relative_to(Path(folder).resolve()):continue
        parsed={p['step']:p for p in steps(native)}
        for row in rows:
            if row.get('attempt_id')!=attempt['id'] or row.get('step') not in parsed:continue
            point=parsed[row['step']]
            row.update({k:point.get(k) for k in (*METRIC_KEYS,'tolerances','criteria_converged')})
            if row.get('geometry_a') is None and point.get('geometry_a') is not None:row['geometry_a']=point['geometry_a']
    return {'attempts':list(attempts.values()),'points':rows,'kind':'native ORCA cycle data; convergence metrics and step sizes use the native optimizer convention in atomic units'}
