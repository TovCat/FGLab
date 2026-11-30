"""Streaming ORCA 6 telemetry. Unrecognized output remains in the full log.

These observations never determine scientific success or change engine inputs.
Only explicit convergence markers confirm convergence; a normal process exit
is a different event. Units are copied from the native text.
"""
import re
N=r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[EeDd][-+]?\d+)?'
def num(value):return float(value.replace('D','e').replace('d','e'))

class OrcaLog:
    def __init__(self):
        self.context='';self.scf_serial=0;self.scf_iteration=0;self.scf_done=False;self.opt=0;self.criteria={};self.response_iteration=0;self.spin='';self.modes=0;self.imaginary=0;self.lowest=None;self.charges=0;self.charge_kind='';self.warning=False;self.fatal=False;self.segment=0
    def item(self,metric,message,event='detail',**data):
        return {'metric':metric,'event':event,'message':message,'segment':self.segment,**data}
    def parse(self,line):
        text=re.sub(r'\x1b\[[0-9;]*m','',line).strip();upper=text.upper()
        if not text:return None
        # Echoed input (| n> ...) must not be read as an executed operation.
        if re.match(r'^\|\s*\d+>',text):return None
        if m:=re.search(r'Program Version\s+(\S+)',text,re.I):return self.item('engine','ORCA '+m[1]+' · начало нативного вывода','start')
        if m:=re.match(r'(?:JOB NUMBER|COMPOUND JOB)\s*[:#]?\s*(\d+)',text,re.I):
            self.segment+=1;self.context='';self.scf_done=False;return self.item('engine','ORCA: подзадача '+m[1]+'.','start')
        if 'ORCA TERMINATED NORMALLY' in upper:
            self.context='';return self.item('engine','ORCA завершила программу нормально; сходимость оптимизации проверяется отдельно.','complete')
        if re.search(r'SCF NOT CONVERGED|SCF.*DID NOT CONVERGE|SCF FAILED',upper):
            self.context='';return self.item('scf','ORCA: SCF не сошёлся. '+text,'warning',serial=self.scf_serial)
        if re.search(r'(?:OPTIMIZATION|TD-?DFT|RPA|DAVIDSON).*(?:NOT CONVERGED|DID NOT CONVERGE|FAILED)|MAXIMUM (?:NUMBER OF )?(?:OPTIMIZATION )?(?:CYCLES|ITERATIONS).*(?:REACHED|EXCEEDED)',upper):
            return self.item('warning','ORCA: '+text,'warning')
        if re.search(r'FATAL ERROR|ERROR TERMINATION|UNKNOWN IDENTIFIER|UNRECOGNIZED (?:SYMBOL|OR DUPLICATED)|CANNOT OPEN FILE|NOT ENOUGH MEMORY|OUT OF MEMORY|NO SPACE LEFT|DISK FULL|ACCESS VIOLATION',upper):
            self.fatal=True;self.context='';return self.item('warning','ORCA: '+text,'warning')
        if self.fatal and re.match(r'(?:FILENAME|LAST TOKEN|FILE|ERROR|PLEASE)\b',upper):return self.item('warning','ORCA: '+text,'warning')
        if re.match(r'^WARNINGS?\b',upper):
            self.warning=not bool(re.search(r'\w',text.split(':',1)[-1] if ':' in text else ''))
            return self.item('warning','ORCA: '+text,'warning')
        if self.warning:
            if re.fullmatch(r'[-=*\s]+',text):return None
            self.warning=False;return self.item('warning','ORCA: '+text,'warning')
        if re.search(r'GEOMETRY OPTIMIZATION CYCLE\s+(\d+)',text,re.I):
            self.opt=int(re.search(r'CYCLE\s+(\d+)',text,re.I)[1]);self.criteria={};self.context=''
            return self.item('optimize',f'ORCA: шаг оптимизации {self.opt}.','step',iteration=self.opt,serial=0)
        if 'THE OPTIMIZATION HAS CONVERGED' in upper:
            return self.item('optimize','ORCA: оптимизация геометрии сошлась.','complete',iteration=self.opt,serial=0)
        if m:=re.match(r'(Energy change|RMS gradient|MAX gradient|RMS step|MAX step)\s+('+N+r')\s+('+N+r')\s+(YES|NO)\b',text,re.I):
            name=m[1].lower();value=num(m[2]);goal=abs(num(m[3]));self.criteria[name]={'value':value,'tolerance':goal,'converged':m[4].upper()=='YES'}
            if len(self.criteria)==5 or name=='max step':
                labels={'energy change':'ΔE','rms gradient':'RMS∇','max gradient':'max∇','rms step':'RMS шага','max step':'max шага'}
                body='; '.join(labels[k]+f'={v["value"]:.3g} / {v["tolerance"]:.3g} '+('✓' if v['converged'] else 'нет') for k,v in self.criteria.items())
                ratio=max((abs(v['value'])/v['tolerance'] for v in self.criteria.values() if v['tolerance']),default=0)
                return self.item('optimize',f'ORCA: критерии шага {self.opt}: '+body,'iteration',milestone=True,iteration=self.opt,serial=0,residual=ratio,residual_goal=1.,criteria=dict(self.criteria))
            return None
        if 'SCF ITERATIONS' in upper or re.search(r'ITER\s+ENERGY\s+DELTA-E',upper):
            if self.context!='scf':self.scf_serial+=1;self.scf_iteration=0;self.scf_done=False
            self.context='scf';return None
        if re.search(r'SCF CONVERGED AFTER|SCF.*CONVERGENCE ACHIEVED',upper):
            if self.scf_done:return None
            m=re.search(r'AFTER\s+(\d+)',upper);self.scf_iteration=int(m[1]) if m else self.scf_iteration
            self.scf_done=True;self.context=''
            return self.item('scf',f'ORCA: SCF сошёлся'+(f' за {self.scf_iteration} итераций.' if self.scf_iteration else '.'),'complete',iteration=self.scf_iteration,serial=self.scf_serial)
        if self.context=='scf' and (m:=re.match(r'^(\d+)\s+('+N+r')\s+('+N+r')\s+('+N+r')\s+('+N+r')(?:\s|$)',text)):
            i=int(m[1]);self.scf_iteration=i;e,de,maxdp,rmsdp=map(num,m.groups()[1:])
            return self.item('scf',f'ORCA SCF {i}: E={e:.10f} Eh; ΔE={de:.3g} Eh; maxΔP={maxdp:.3g}, RMSΔP={rmsdp:.3g}.','iteration',iteration=i,serial=self.scf_serial,energy_hartree=e,energy_change=abs(de),density_max=abs(maxdp),density_rms=abs(rmsdp),residual=abs(rmsdp))
        if m:=re.search(r'FINAL SINGLE POINT ENERGY\s+('+N+')',text):
            self.context='';return self.item('energy',f'ORCA: итоговая энергия {num(m[1]):.12f} Eh.','result',energy_hartree=num(m[1]),serial=self.scf_serial)
        if re.search(r'SWITCHING.*(?:TRAH|SOSCF)|STARTING.*(?:TRAH|SOSCF)|TRAH-SCF|SOSCF.*START',upper):return self.item('scf','ORCA: '+text,'step',serial=self.scf_serial)
        if re.search(r'ORCA (?:TD-DFT|CIS)|TD-DFT/TDA EXCITED STATES|DAVIDSON.*(?:DIAGONALIZATION|ITERATION)',upper):
            self.context='response';self.spin='триплет' if 'TRIPLET' in upper else 'синглет' if 'SINGLET' in upper else ''
            return self.item('response','ORCA: '+text,'start')
        if self.context=='response' and (m:=re.match(r'ITERATION\s*[:#]?\s*(\d+)',text,re.I)):
            self.response_iteration=int(m[1]);return self.item('response',f'ORCA: итерация решателя возбуждений {m[1]}.','iteration',iteration=self.response_iteration)
        if self.context=='response' and (m:=re.search(r'(?:MAX(?:IMUM)?|RMS)\s+RESIDUAL(?: NORM)?\s*[:=]?\s*('+N+')',text,re.I)):
            return self.item('response','ORCA: '+text,'iteration',iteration=self.response_iteration,residual=abs(num(m[1])))
        if m:=re.match(r'STATE\s+(\d+)\s*:\s*E=\s*('+N+r')\s+(?:au|Eh)\s+('+N+r')\s+eV',text,re.I):
            return self.item('excited',f'ORCA: состояние {m[1]}'+(' · '+self.spin if self.spin else '')+f', {num(m[3]):.6g} eV.','result',root=int(m[1]),energy_ev=num(m[3]))
        if m:=re.search(r'(?:DISPLACEMENT|DISPLACED GEOMETRY)\s*[:#]?\s*(\d+)\s*(?:OF|/)\s*(\d+)',upper):
            done,total=map(int,m.groups());return self.item('displacements',f'ORCA: численные производные, смещение {done}/{total}.','iteration',completed=done,total=total)
        if re.search(r'VIBRATIONAL FREQUENCIES',upper):
            self.context='frequencies';self.modes=self.imaginary=0;self.lowest=None;return self.item('frequencies','ORCA: частоты нормальных колебаний.','start')
        if self.context=='frequencies':
            if m:=re.match(r'\d+\s*:\s*('+N+r')\s+cm(?:\*\*|\^)?-1',text,re.I):
                value=num(m[1]);self.modes+=1;self.imaginary+=value<0;self.lowest=value if self.lowest is None else min(self.lowest,value)
                return self.item('frequencies',f'ORCA: напечатано мод {self.modes}; отрицательных частот {self.imaginary}; min {self.lowest:.2f} см⁻¹.','iteration',completed=self.modes,negative_frequencies=self.imaginary)
            if 'NORMAL MODES' in upper or 'IR SPECTRUM' in upper or 'THERMOCHEMISTRY' in upper:
                self.context='';return self.item('frequencies',f'ORCA: таблица частот готова, {self.modes} мод; отрицательных {self.imaginary}.','result',negative_frequencies=self.imaginary)
        if m:=re.match(r'(MULLIKEN ATOMIC CHARGES|LOEWDIN ATOMIC CHARGES|CHELPG CHARGES|MBIS ANALYSIS|HIRSHFELD ANALYSIS)(?:\s+AND SPIN POPULATIONS)?\s*:?$',upper):
            self.context='charges';self.charges=0;self.charge_kind=m[1];return self.item('charges','ORCA: '+text+'.','start')
        if self.context=='charges':
            if re.match(r'^\d+\s+[A-Za-z]+\s*:?\s+'+N,text):self.charges+=1
            if re.search(r'SUM OF ATOMIC CHARGES|TOTAL CHARGE',upper):
                self.context='';return self.item('charges',f'ORCA: {self.charge_kind}, атомов {self.charges}; '+text,'result')
        if re.match(r'TOTAL DIPOLE MOMENT\s*:',upper):return self.item('dipole','ORCA: '+text,'result')
        if m:=re.search(r'MAGNITUDE\s*\(DEBYE\)\s*:\s*('+N+')',text,re.I):return self.item('dipole',f'ORCA: диполь {num(m[1]):.6g} D.','result')
        if re.search(r'ZERO POINT ENERGY|FINAL GIBBS FREE ENERGY|TOTAL THERMAL ENERGY|TOTAL ENTHALPY',upper):return self.item('thermochemistry','ORCA: '+text,'result')
        if 'ESD FINISHED WITHOUT ERROR' in upper:return self.item('esd','ORCA ESD: '+text,'complete')
        if re.search(r'ORCA.*ESD|EXCITED STATE DYNAMICS|COMPUTING THE CORRELATION FUNCTION',upper):
            self.context='esd';return self.item('esd','ORCA ESD: '+text,'start')
        if re.search(r'CALCULATED .*(?:RATE CONSTANT|FLUORESCENCE RATE)|SPECTRUM WAS SAVED|ESD FINISHED WITHOUT ERROR',upper):return self.item('esd','ORCA ESD: '+text,'result')
        if self.context=='esd' and re.search(r'CORRELATION FUNCTION|FOURIER TRANSFORM|(?:0-0|ADIABATIC) ENERGY DIFFERENCE|NUMBER OF POINTS|TEMPERATURE USED',upper):return self.item('esd','ORCA ESD: '+text,'step' if 'DONE' in upper else 'detail')
        for pattern,metric,title in [(r'CHEMICAL SHIELDING SUMMARY|NMR CHEMICAL SHIFTS|SPIN-SPIN COUPLING','nmr','ЯМР'),(r'ELECTRONIC G-MATRIX|ELECTRONIC G-TENSOR|HYPERFINE COUPLING|ZERO.FIELD SPLITTING','epr','ЭПР'),(r'SPIN.ORBIT COUPLING|CALCULATED SOCME','soc','спин-орбитальная связь'),(r'STATIC POLARIZABILITY|CP-SCF|CPHF|CPKS','response','отклик / поляризуемость'),(r'RELAXED SURFACE SCAN STEP|SURFACE SCAN STEP','pes','скан PES')]:
            if re.search(pattern,upper):self.context=metric;return self.item(metric,'ORCA · '+title+': '+text,'start')
        if re.search(r'(?:FORMING|COMPUTING|BUILDING|CALCULATING).*(?:HESSIAN|GRADIENT|INTEGRALS|DENSITY|CUBE)',upper):return self.item('prepare','ORCA: '+text)
        if re.search(r'TOTAL RUN TIME\s*:',upper):return self.item('engine','ORCA: '+text,'result')
        return None
