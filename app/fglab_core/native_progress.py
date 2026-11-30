"""Strict per-engine streaming telemetry adapters; no calculation decisions."""
import re
from .orca_log import OrcaLog,N as NUMBER,num as number

class NativeParser:
    def __init__(self,source):
        self.source=source.replace('\\','/');name=self.source.rsplit('/',1)[-1]
        self.engine='OCC' if re.fullmatch(r'(?i)(?:occ[^/]*|scf_\d+\.log|worker_\d+\.log)',name) else 'ORCA'
        self.orca=OrcaLog() if self.engine=='ORCA' else None;self.context='';self.serial=0
    @property
    def label(self):return self.engine+' · '+self.source
    def parse(self,line):
        data=self.orca.parse(line) if self.orca is not None else self.occ(line)
        return {'source':self.source,'label':self.label,**data} if data else None
    def occ(self,line):
        line=re.sub(r'\x1b\[[0-9;]*m','',line).strip();low=line.lower()
        if line.startswith(('SL_FIXED_PROGRESS ','SL_PROGRESS ')):
            fields=line.split()
            if len(fields)<5:return None
            fixed=fields[0]=='SL_FIXED_PROGRESS';done,total=int(fields[3]),int(fields[4]);point=int(fields[1])+1
            return {'metric':'finite-pairs' if fixed else 'pbc','event':'iteration','completed':done,'total':total,'segment':fields[1] if fixed else fields[1]+':'+fields[2],'message':f'OCC: точка {point}, '+('фиксированное окружение' if fixed else 'оболочка '+fields[2])+f', пар {done}/{total}.'}
        if re.search(r'fail(?:ed|ure)?|not converged|did not converge|fatal exception|SL_ERROR',line,re.I):return {'metric':'warning','event':'warning','message':'OCC: '+line[:500]}
        if re.search(r'SCF.*converged|convergence achieved',line,re.I):
            self.context='';data={'metric':'scf','event':'complete','serial':self.serial,'message':'OCC: SCF сошёлся.'};self.serial+=1;return data
        if 'iter' in low and 'energy' in low and ('rms' in low or 'delta' in low or 'de' in low):self.context='scf'
        elif self.context=='scf' and (m:=re.match(r'^(\d+)\s+('+NUMBER+r')\s+('+NUMBER+r')\s+('+NUMBER+r')',line)):
            return {'metric':'scf','event':'iteration','iteration':int(m[1]),'energy_hartree':number(m[2]),'energy_change':abs(number(m[3])),'residual':abs(number(m[4])),'serial':self.serial,'message':f'OCC SCF {m[1]}: E={number(m[2]):.10f} Eh; ΔE={number(m[3]):.3g} Eh.'}
        return None
