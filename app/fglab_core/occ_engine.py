"""Safe stdlib subprocess bridge to the bundled, LGPL OCC 0.9.5 executable."""
from pathlib import Path
import hashlib,json,math,os,shutil,subprocess,threading
from concurrent.futures import ThreadPoolExecutor,as_completed
from .models import InputError
from .theory import occ_functional,occ_basis
from .task_messages import event,LiveOutput

OCC_VERSION='0.9.5'
APP=Path(__file__).resolve().parents[2]

def file_digest(stream,algorithm='sha256'):
    digest=hashlib.new(algorithm)
    for block in iter(lambda:stream.read(1024*1024),b''):digest.update(block)
    return digest

def engine_path():
    # Override is for reproducible Linux tests/developer builds only.
    override=os.environ.get('FGLAB_OCC')
    from ensure_runtime import data_root
    path=Path(override).resolve() if override else data_root()/'occ-0.9.5'/'bin'/('occ.exe' if os.name=='nt' else 'occ')
    if not path.is_file() and (APP/'engines'/'occ'/'bin'/('occ.exe' if os.name=='nt' else 'occ')).is_file():path=APP/'engines'/'occ'/'bin'/('occ.exe' if os.name=='nt' else 'occ')
    if not path.is_file() and os.environ.get('FGLAB_WORKER')=='1':
        from runtime_maintenance import prepare_occ
        path=prepare_occ()
    if not path.is_file():raise InputError('OCC не установлен: повторите проверку в Настройки → Работоспособность.')
    return path

def lua_literal(value):
    """No user text is executed: UTF-8 bytes use fixed-width Lua escapes."""
    if isinstance(value,bool):return 'true' if value else 'false'
    if value is None:return 'nil'
    if isinstance(value,(int,float)):
        if not math.isfinite(value):raise InputError('Неконечное значение во входных данных OCC.')
        return repr(value)
    if isinstance(value,str):return '"'+''.join('\\%03d'%b for b in value.encode('utf8'))+'"'
    if isinstance(value,(list,tuple)):return '{'+','.join(lua_literal(v) for v in value)+'}'
    if isinstance(value,dict):return '{'+','.join('['+lua_literal(k)+']='+lua_literal(v) for k,v in value.items())+'}'
    raise TypeError(type(value).__name__)

def write_lua(path,data):Path(path).write_text('return '+lua_literal(data)+'\n',encoding='ascii')

def prepare_workspace(work):
    work=Path(work);work.mkdir(parents=True,exist_ok=True)
    binary=engine_path();data=binary.parent.parent/'share'/'occ'
    if not (data/'basis').is_dir():raise InputError('Не найден комплект базисов OCC.')
    shutil.copytree(data,work/'engine_data',dirs_exist_ok=True)
    for script in ('occ_scf.lua','occ_pairs.lua'):shutil.copy2(Path(__file__).with_name(script),work/script)
    return binary

def process_options(cores):
    env=os.environ.copy()
    for key in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS'):env[key]=str(cores)
    return {'env':env,'creationflags':subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0}

def valid_wfn(path,monomer=None):
    try:
        data=json.loads(Path(path).read_text(encoding='utf8'))
        if data.get('converged') is not True or not math.isfinite(data['energy']['total']):return None
        if monomer:
            import numpy as np
            atoms=data['atoms'];expected=monomer['xyz_a']
            import gemmi
            if [a['n'] for a in atoms]!=[gemmi.Element(e).atomic_number for e in monomer['elements']]:return None
            if not np.allclose(np.array([a['pos'] for a in atoms])/1.8897261254578281,expected,atol=1e-8,rtol=0):return None
            ecp=sum(data.get('orbital basis',{}).get('ecp electrons',[]))
            if data['electrons']!=sum(a['n'] for a in atoms)-ecp-monomer['charge']:return None
            mo=data.get('molecular orbitals',{})
            if abs(mo.get('alpha electrons',0)-mo.get('beta electrons',0))!=monomer['multiplicity']-1:return None
        return data
    except (OSError,ValueError,KeyError,TypeError):return None

def prepare_scf(binary,work,monomers,settings,log):
    work=Path(work);cache=Path(settings.output)/'_occ_scf_cache';cache.mkdir(parents=True,exist_ok=True)
    with Path(binary).open('rb') as stream:engine_digest=file_digest(stream,'sha256').hexdigest()
    keys=[];jobs={};paths=[];method=occ_functional(settings.functional);basis=occ_basis(settings.basis)
    for i,monomer in enumerate(monomers):
        record={'engine':'OCC-'+OCC_VERSION,'engine_binary_sha256':engine_digest,'algorithm':'FGLab-CE-SCF-1','elements':monomer['elements'],
                'xyz_a':monomer['xyz_a'],'charge':monomer['charge'],'multiplicity':monomer['multiplicity'],
                'method':settings.functional,'basis':settings.basis,'energy_threshold':1e-9,'commutator_threshold':1e-7}
        if method!=settings.functional:record['method_native']=method
        if basis!=settings.basis:record['basis_native']=basis
        key=hashlib.sha256(json.dumps(record,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        keys.append(key);paths.append(f'monomer_{i}.owf.json')
        if key not in jobs:jobs[key]=(i,monomer,record)
    from .occ_resources import plan
    resources=plan(settings.cores,len(jobs),settings.memory_gb)
    workers,threads=resources['workers'],resources['threads']
    log(f'SCF: {len(monomers)} молекулярных ролей, {len(jobs)} уникальных геометрий; {workers} процессов × {threads} потоков OCC.')
    event(log,'plan',counts={'scf_total':len(jobs),'scf_done':0})
    event(log,'phase',phase='scf',completed=0,total=len(jobs),unit='расчётов',message=f'{len(monomers)} молекулярных ролей; {workers} процессов × {threads} потоков')
    completed={}
    def calculate(key,job):
        from .memory_budget import current
        with current().claim(int(resources['estimated_worker_gb']*1024**3),'OCC SCF'):
            return calculate_reserved(key,job)
    def calculate_reserved(key,job):
        i,monomer,record=job;destination=work/paths[i];cached=cache/(key+'.owf.json')
        cache_ok=False;marker=cache/(key+'.complete.json')
        if settings.reuse_scf and cached.is_file() and marker.is_file():
            try:
                stamp=json.loads(marker.read_text(encoding='utf8'))
                with cached.open('rb') as stream:digest=file_digest(stream,'sha256').hexdigest()
                cache_ok=stamp.get('input')==record and stamp.get('sha256')==digest and valid_wfn(cached,monomer) is not None
            except (OSError,ValueError):pass
        if cache_ok:
            log(f'OCC SCF: {monomer["name"]} — проверенный кэш');shutil.copy2(cached,destination);return key,{'index':i,'key':key,'cached':True,'energy_hartree':valid_wfn(destination)['energy']['total']}
        xyz=str(len(monomer['elements']))+'\nFGLab SCF\n'+''.join(e+' '+' '.join(f'{v:.12f}' for v in p)+'\n' for e,p in zip(monomer['elements'],monomer['xyz_a']))
        config=f'scf_{i}.lua';write_lua(work/config,{'xyz':xyz,'natoms':len(monomer['elements']),'method':method,
                       'basis':basis,'charge':monomer['charge'],'multiplicity':monomer['multiplicity'],
                       'threads':threads,'output':paths[i]})
        log(f'OCC SCF: {monomer["name"]}; {method}/{basis}; Q={monomer["charge"]}, M={monomer["multiplicity"]}; {threads} потоков')
        with (work/f'scf_{i}.log').open('w',encoding='utf8') as stream,LiveOutput(work/f'scf_{i}.log',log,'OCC · '+monomer['name']):
            result=subprocess.run([str(binary),'--verbosity=0','lua','occ_scf.lua',config],cwd=work,
                                  stdout=stream,stderr=subprocess.STDOUT,**process_options(threads))
        data=valid_wfn(destination,monomer)
        if result.returncode or data is None:raise RuntimeError(f'SCF молекулы {i+1} не завершён или не сошёлся. Журнал: {work/f"scf_{i}.log"}')
        # Use a new inode and atomic replace; partial cache writes are invisible.
        import tempfile
        fd,temporary=tempfile.mkstemp(prefix=key+'-',suffix='.tmp',dir=cache);os.close(fd)
        try:shutil.copy2(destination,temporary);os.replace(temporary,cached)
        finally:Path(temporary).unlink(missing_ok=True)
        with cached.open('rb') as stream:digest=file_digest(stream,'sha256').hexdigest()
        stamp={'input':record,'sha256':digest}
        fd,temporary=tempfile.mkstemp(prefix=key+'-',suffix='.json.tmp',dir=cache);os.close(fd)
        try:Path(temporary).write_text(json.dumps(stamp,sort_keys=True),encoding='utf8');os.replace(temporary,marker)
        finally:Path(temporary).unlink(missing_ok=True)
        return key,{'index':i,'key':key,'cached':False,'energy_hartree':data['energy']['total']}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        futures=[executor.submit(calculate,key,job) for key,job in jobs.items()]
        for future in as_completed(futures):
            key,metadata=future.result();completed[key]=metadata
            log(f'SCF {len(completed)}/{len(jobs)}: E = {metadata["energy_hartree"]:.10f} Eh'+(' (проверенный кэш)' if metadata['cached'] else ''))
            event(log,phase='scf',completed=len(completed),total=len(jobs),unit='расчётов',counts={'scf_done':len(completed)},message=f'SCF готово {len(completed)}/{len(jobs)}; E={metadata["energy_hartree"]:.10f} Eh')
    metadata=[]
    for i,key in enumerate(keys):
        source=work/paths[jobs[key][0]]
        if source!=work/paths[i]:shutil.copy2(source,work/paths[i])
        metadata.append({**completed[key],'index':i,'name':monomers[i]['name'],
                         'functional':settings.functional,'basis':settings.basis,
                         'native_functional':method,'native_basis':basis,
                         'charge':monomers[i]['charge'],'multiplicity':monomers[i]['multiplicity']})
    return paths,metadata

class OCCSession:
    def __init__(self,binary,work,config,index,threads,log=None):
        self.notify=log;self.point_count=config.get('point_count',1);self.periodic=config['periodic']
        self.enabled=config.get('enabled',[True]*4)
        self.log=(Path(work)/f'worker_{index}.log').open('w',encoding='utf8');self.closed=False
        name=f'worker_{index}_config.lua';write_lua(Path(work)/name,config)
        self.process=subprocess.Popen([str(binary),'--verbosity=0','lua','occ_pairs.lua',name],cwd=work,
                     stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                     text=True,encoding='utf8',errors='replace',bufsize=1,**process_options(threads))
        try:self.read_until('SL_READY')
        except Exception:self.close();raise
    def read_until(self,prefix):
        for line in self.process.stdout:
            self.log.write(line);self.log.flush()
            if line.startswith(('SL_PROGRESS ','SL_FIXED_PROGRESS ')) and self.notify:
                fields=line.split();message=f'Точка {int(fields[1])+1}: '+(f'PBC радиус {fields[2]}' if self.periodic else 'конечный фрагмент')+f'; пар {fields[3]}/{fields[4]}; '
                if len(fields)>5:
                    token=fields[5]
                    if token=='NA' or not math.isfinite(float(token)):
                        message+='оценка хвоста ещё не определена; нужны следующие оболочки'
                    else:
                        value=float(token)
                        if value<0:raise RuntimeError('OCC вернул отрицательную оценку хвоста PBC.')
                        message+=f'оценка хвоста {value:.6g} кДж/моль'
                else:message+='вычисление компонент'
                if len(fields)>6:
                    energy=float(fields[6])
                    if not math.isfinite(energy):raise RuntimeError('OCC вернул неконечную промежуточную энергию.')
                    message+=f'; E суммы на этом радиусе {energy:.6f} кДж/моль (предварительно)'
                if self.point_count==1:event(self.notify,'detail',message=message)
                else:event(self.notify,'detail',message=message)
            elif self.notify and not line.startswith(('SL_READY','SL_POINT')):self.notify('[OCC worker] '+line.rstrip())
            if line.startswith(prefix):return line.strip()
            if line.startswith('SL_ERROR'):raise RuntimeError(line.strip())
        raise RuntimeError(f'OCC worker завершился с кодом {self.process.wait()}. См. журнал worker.')
    def evaluate(self,index,xy):
        self.process.stdin.write(f'{index} {xy[0]:.15g} {xy[1]:.15g}\n');self.process.stdin.flush()
        fields=self.read_until('SL_POINT').split()
        if len(fields)<11 or int(fields[1])!=index:raise RuntimeError('OCC вернул некорректный результат или индекс точки.')
        raw=[float(v) for v in fields[2:6]];total=float(fields[6]);tail=float(fields[7])
        for name,value in zip(('электростатика','поляризация','дисперсия','обменное отталкивание','полная энергия'),[*raw,total]):
            if not math.isfinite(value):raise RuntimeError(f'Точка {index+1}: OCC вернул неконечную энергию ({name}). Точка не принята.')
        if not math.isfinite(tail) or tail<0:raise RuntimeError(f'Точка {index+1}: некорректная оценка хвоста PBC.')
        if fields[10] not in ('0','1') or int(fields[8])<0 or int(fields[9])<1:
            raise RuntimeError(f'Точка {index+1}: некорректные признаки сходимости OCC.')
        return {'raw':[v if enabled else None for v,enabled in zip(raw,getattr(self,'enabled',[True]*4))],'total':total,'tail':tail,
                'shell':int(fields[8]),'pairs':int(fields[9]),'converged':fields[10]=='1',
                'history':fields[11] if len(fields)>11 else ''}
    def close(self):
        if self.closed:return
        self.closed=True
        if self.process.poll() is None:
            try:self.process.stdin.write('quit\n');self.process.stdin.flush();self.process.wait(timeout=15)
            except (OSError,subprocess.TimeoutExpired):self.process.kill();self.process.wait()
        self.process.stdin.close();self.process.stdout.close();self.log.close()

def probe(directory):
    """Run both the native SCF and the CE kernel, keeping a real log file."""
    work=Path(directory);binary=prepare_workspace(work)
    script='''occ.set_num_threads(1)
occ.set_data_directory("engine_data")
local mol=occ.molecule_from_xyz_string([[2
H2
H 0.000000 0.000000 0.000000
H 0.000000 0.000000 0.740000
]])
local hf=occ.HartreeFock(occ.AOBasis.load(mol:atoms(),"sto-3g"))
local scf=hf:scf();scf:set_charge_multiplicity(0,1)
local energy=scf:run();local a=scf:wavefunction();a:save("probe.owf.json")
local b=a:copy();b:translate({0,6,0})
local pair=occ.CEModelInteraction(occ.CEParameterizedModel())
local e=pair:compute(a,b)
print(string.format("SL_PROBE %.12g %.12g %.12g %.12g %.12g %.12g",energy,e.coulomb_kjmol,e.polarization_kjmol,e.dispersion_kjmol,e.exchange_repulsion_kjmol,e.total_kjmol))
'''
    (work/'probe.lua').write_text(script,encoding='ascii')
    with (work/'occ.log').open('w',encoding='utf8') as stream:
        result=subprocess.run([str(binary),'--verbosity=0','lua','probe.lua'],cwd=work,
                              stdout=stream,stderr=subprocess.STDOUT,timeout=150,**process_options(1))
    lines=(work/'occ.log').read_text(encoding='utf8',errors='replace').splitlines()
    marker=next((line for line in lines if line.startswith('SL_PROBE ')),None)
    if result.returncode or not marker or not valid_wfn(work/'probe.owf.json'):raise RuntimeError(f'OCC SCF / CE probe failed. Log: {work/"occ.log"}')
    values=[float(v) for v in marker.split()[1:]]
    if len(values)!=6 or not all(math.isfinite(v) for v in values) or not -1.5<values[0]<-.5 or abs(sum(values[1:5])-values[5])>1e-7:raise RuntimeError('OCC probe returned invalid energies')
    return f'OCC {OCC_VERSION}; H2 HF/STO-3G SCF {values[0]:.10f} Eh; four CE components OK; log: {work/"occ.log"}'
