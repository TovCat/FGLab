"""Single ORCA subprocess boundary for all fundamental quantum calculations."""
from pathlib import Path
import json,os,shutil,subprocess,time,tempfile,hashlib
import numpy as np
from . import orca_input as inputs
from .orca_runtime import discover,child_environment,terminate_tree
from .orca_resources import plan
from .orca_output import parse,properties,failure,read_xyz,OrcaError
from .project_store import atomic_json
from .models import InputError,BOHR

def execute(args,folder,output,installation,*,timeout=None,stdin=None):
    if os.environ.get('FGLAB_QC_DEADLINE'):
        remaining=float(os.environ['FGLAB_QC_DEADLINE'])-time.time()
        if remaining<=0:raise InputError('Исчерпан бюджет времени полимерного ряда.')
        timeout=min(timeout,remaining) if timeout is not None else remaining
    if Path(args[0]).resolve()==Path(installation.executable).resolve() and os.environ.get('FGLAB_QC_MAX_TASKS'):
        count=int(os.environ.get('FGLAB_QC_TASKS_STARTED','0'))
        if count>=int(os.environ['FGLAB_QC_MAX_TASKS']):raise InputError('Исчерпан бюджет ORCA-задач полимерного ряда.')
        os.environ['FGLAB_QC_TASKS_STARTED']=str(count+1)
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True);output=Path(output)
    if not output.is_absolute():output=folder/output
    # Output streams directly to disk; SCF histories do not accumulate in RAM.
    with output.open('wb') as stream:
        proc=subprocess.Popen(list(map(str,args)),cwd=folder,env=child_environment(installation),stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        try:
            if stdin is not None:proc.stdin.write(stdin.encode('ascii'));proc.stdin.close()
            code=proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            terminate_tree(proc)
            if os.environ.get('FGLAB_QC_DEADLINE'):raise InputError('Исчерпан бюджет времени полимерного ряда; текущая ORCA остановлена.')
            raise
        except BaseException:terminate_tree(proc);raise
    if code:
        with output.open('rb') as f:f.seek(max(0,output.stat().st_size-16000));tail=f.read().decode('utf8','replace')
        raise failure(tail,code,output)
    return output

def execute_portable(args,folder,output,installation,**options):
    """Utility commands use the same ASCII Windows scratch policy as ORCA."""
    target=Path(folder).resolve()
    if os.name!='nt' or str(target).isascii():return execute(args,target,output,installation,**options)
    candidates=[os.environ.get('FGLAB_ORCA_SCRATCH'),tempfile.gettempdir(),str(Path(os.environ.get('PUBLIC','C:/Users/Public'))/'FGLabScratch')]
    native=None
    for base in candidates:
        if not base or not str(base).isascii():continue
        try:
            root=Path(base)/('fglab-'+hashlib.sha256(str(Path.home()).encode()).hexdigest()[:12]);root.mkdir(parents=True,exist_ok=True);native=Path(tempfile.mkdtemp(prefix='orca-',dir=root));break
        except OSError:continue
    if native is None:raise InputError('Укажите доступный ASCII FGLAB_ORCA_SCRATCH для утилит ORCA.')
    shutil.copytree(target,native,dirs_exist_ok=True)
    from .memory_budget import identity
    atomic_json(target/'.orca-stage.json',{'source':str(native),'target':str(target),'owner_pid':os.getpid(),'owner_birth':identity(),'published':False})
    try:execute(args,native,output,installation,**options)
    finally:
        shutil.copytree(native,target,dirs_exist_ok=True);(target/'.orca-stage.json').unlink(missing_ok=True);shutil.rmtree(native)
    return target/output

def calculate(elements,xyz_a,charge,multiplicity,settings,folder,log=print,**options):
    """Use an ASCII native scratch if a project has a Unicode Windows path."""
    if os.environ.get('FGLAB_CLIENT_COMPUTE')=='1':raise InputError('Квантовые расчёты ORCA разрешены только на сервере; подготовьте данные перед локальной постобработкой.')
    from .orca_policy import reject_removed_backend
    reject_removed_backend(settings if isinstance(settings,dict) else settings.to_dict())
    if os.environ.get('FGLAB_ALLOCATED_CORES'):
        settings=dict(settings) if isinstance(settings,dict) else settings.to_dict()
        settings['cores']=min(int(settings.get('cores',1)),int(os.environ['FGLAB_ALLOCATED_CORES']))
        settings['memory_per_core_mb']=int(os.environ['FGLAB_ALLOCATED_MAXCORE_MB'])
        settings['memory_gb']=min(float(settings.get('memory_gb',2)),int(os.environ['FGLAB_TASK_MEMORY_BYTES'])/1024**3)
    target=Path(folder).resolve()
    if os.name!='nt' or str(target).isascii():return _calculate(elements,xyz_a,charge,multiplicity,settings,target,log,**options)
    candidates=[os.environ.get('FGLAB_ORCA_SCRATCH'),tempfile.gettempdir(),str(Path(os.environ.get('PUBLIC','C:/Users/Public'))/'FGLabScratch')]
    native=None
    for base in candidates:
        if not base or not str(base).isascii():continue
        try:
            root=Path(base)/('fglab-'+hashlib.sha256(str(Path.home()).encode()).hexdigest()[:12]);root.mkdir(parents=True,exist_ok=True)
            native=Path(tempfile.mkdtemp(prefix='orca-',dir=root));break
        except OSError:continue
    if native is None:raise InputError('Не найден доступный ASCII scratch ORCA. Задайте FGLAB_ORCA_SCRATCH (например D:/FGLabScratch).')
    target.mkdir(parents=True,exist_ok=True)
    from .memory_budget import identity
    atomic_json(target/'.orca-stage.json',{'source':str(native),'target':str(target),'owner_pid':os.getpid(),'owner_birth':identity(),'published':False})
    try:
        result=_calculate(elements,xyz_a,charge,multiplicity,settings,native,log,**options)
        result['folder']=str(target);result['native_scratch_used']=True
        return result
    finally:
        # Partial native output is published even on a failed SCF/cancellation.
        try:
            shutil.copytree(native,target,dirs_exist_ok=True)
            path=target/'result.json'
            if path.is_file():
                record=json.loads(path.read_text(encoding='utf8'));record['folder']=str(target);atomic_json(path,record)
        except Exception as error:
            raise InputError('Не удалось перенести файлы ORCA из '+str(native)+': '+str(error)) from error
        else:
            (target/'.orca-stage.json').unlink(missing_ok=True);shutil.rmtree(native)

def recover_staged(root):
    """Server-side publication after a native worker was terminated."""
    from .memory_budget import alive
    for receipt in Path(root).rglob('.orca-stage.json'):
        data=json.loads(receipt.read_text(encoding='utf8'));source=Path(data['source']);target=Path(data['target'])
        if target.resolve()!=receipt.parent.resolve() or not source.name.startswith('orca-') or not source.parent.name.startswith('fglab-'):raise InputError('Некорректная запись native scratch ORCA.')
        if alive(data['owner_pid'],data['owner_birth']):continue
        if source.is_dir():shutil.copytree(source,target,dirs_exist_ok=True);shutil.rmtree(source)
        receipt.unlink(missing_ok=True)

def _calculate(elements,xyz_a,charge,multiplicity,settings,folder,log=print,*,optimize=False,frequency=False,charges=None,polarizability=False,uv=None,point_charges=None,ghosts=(),constraint=None,export=False,plots=None,restart=None,nmr=None,epr=None,esd=None,extra_files=None,frequency_extra=None,photo=None):
    folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    from .memory_budget import current
    inst=discover()
    if frequency and inputs.get(settings,'ir_raman',False) and inputs.get(settings,'frequency_method','analytic')=='analytic':
        import re
        version=re.match(r'(\d+)\.(\d+)',inst.version)
        if version and tuple(map(int,version.groups()))<(6,1):raise InputError('Аналитические рамановские активности требуют ORCA 6.1; выберите NumFreq для ORCA 6.0.')
    if photo is not None or nmr is not None or epr is not None or esd is not None or inputs.get(settings,'td_soc',False) or inputs.get(settings,'calculation')=='excited_opt':
        import re
        version=re.match(r'(\d+)\.(\d+)',inst.version)
        if not version or tuple(map(int,version.groups()))<(6,1):raise InputError('Этот сценарий FGLab требует ORCA 6.1 или новее.')
    budget=current();resources=plan(inputs.get(settings,'memory_gb',2),inputs.get(settings,'cores',1),available_bytes=budget.available(),per_core_mb=inputs.get(settings,'memory_per_core_mb'))
    if export:
        inst.utility('orca_2aim');inst.utility('orca_2json')
    if os.name=='nt' and resources['ranks_per_worker']>1 and not shutil.which('mpiexec.exe',path=child_environment(inst).get('PATH')):
        raise InputError('Для параллельной ORCA не найден mpiexec.exe. Установите Microsoft MPI Runtime либо выберите 1 ядро. Если MS-MPI установлен, задайте MSMPI_BIN или добавьте его Bin в PATH и перезапустите сервер.')
    atomic_json(folder/'resource-plan.json',resources)
    atomic_json(folder/'request.json',{'engine':'ORCA','version':inst.version,'executable':inst.executable,'settings':settings if isinstance(settings,dict) else settings.to_dict(),'method_identity':inputs.identity(settings),'elements':list(elements),'geometry_a':np.asarray(xyz_a).tolist(),'charge':int(charge),'multiplicity':int(multiplicity),'optimize':optimize,'frequency':frequency,'charges':charges,'ghost_indices':list(ghosts),'uv':uv})
    if point_charges is not None:
        field=np.asarray(point_charges,float)
        if field.ndim!=2 or field.shape[1]!=4 or not np.isfinite(field).all():raise InputError('Неверные точечные заряды ORCA.')
        # API q,x,y,z uses bohr; ORCA .pc files use angstrom.
        with (folder/'environment.pc').open('w',encoding='ascii') as f:
            f.write(str(len(field))+'\n');np.savetxt(f,np.column_stack([field[:,0],field[:,1:]*BOHR]),fmt='%.12f')
    for name,source in (extra_files or {}).items():
        if Path(name).name!=name or not name.isascii():raise InputError('Native dependency must have a safe ASCII basename.')
        shutil.copy2(source,folder/name)
    if restart:shutil.copy2(restart,folder/'state.gbw')
    deferred_chelpg=charges=='chelpg' and resources['ranks_per_worker']>1
    text=inputs.render(elements,xyz_a,charge,multiplicity,settings,resources,optimize=optimize,frequency=frequency,charges=None if deferred_chelpg else charges,polarizability=polarizability,uv=uv,point_charges=point_charges is not None,ghosts=ghosts,constraint=constraint,plots=plots,restart=bool(restart),nmr=nmr,epr=epr,esd=esd,frequency_extra=frequency_extra,photo=photo)
    (folder/'job.inp').write_text(text,encoding='ascii')
    log(f'ORCA {inst.version}: {resources["ranks_per_worker"]} процессов; общий бюджет {resources["task_bytes"]/1024**3:.3f} ГиБ, MaxCore {resources["maxcore_mb_per_rank"]} МБ/процесс. Журнал: {folder/"orca.out"}')
    budget.native_claim(resources['native_reservation_bytes'])
    try:
        output=execute([inst.executable,'job.inp'],folder,'orca.out',inst)
        if photo and photo.get('rate_only'):
            from .photophysics_orca import no_scf_result
            result=no_scf_result(output,inst.version)
        else:
            result=parse(output,len(elements),require_opt=optimize,noiter=bool(restart))
            result=properties(folder/'job.property.json',result,target_geometry=(elements,xyz_a) if esd else None)
    finally:budget.native_claim(0)
    xyz=np.asarray(xyz_a,float)
    if optimize:
        final_elements,xyz=read_xyz(folder/'job.xyz')
        if final_elements!=list(elements):raise InputError('ORCA изменила порядок атомов.')
    native=result.pop('native_geometry',None)
    if native and not ghosts:
        if native['elements']!=list(elements) or not np.allclose(native['geometry_a'],xyz,atol=2e-5):raise InputError('ORCA property JSON и координаты расчёта не согласованы; ориентация/порядок атомов изменились.')
    result.update(elements=list(elements),geometry_a=xyz.tolist(),charge=int(charge),multiplicity=int(multiplicity),folder=str(folder),resources=resources,method_identity=inputs.identity(settings))
    if deferred_chelpg:
        # ORCA 6.1 Windows LEANSCF/MPI can race on job.pc_chelpg even after
        # fitting completed. Keep the converged parallel state and do only the
        # native CHELPG property stage serially, using MORead/NoIter.
        serial=dict(settings) if isinstance(settings,dict) else settings.to_dict()
        serial['cores']=1
        log('CHELPG: отдельная последовательная ORCA-стадия из сохранённого GBW, MORead/NoIter; без повторной оптимизации/SCF.')
        charge_result=_calculate(elements,xyz,charge,multiplicity,serial,folder/'chelpg',log,charges='chelpg',point_charges=point_charges,ghosts=ghosts,restart=folder/'job.gbw')
        result['charges']['chelpg']=charge_result['charges']['chelpg']
        result['chelpg_provenance']={'engine':'ORCA','execution':'serial MORead/NoIter from converged parallel GBW','folder':str(folder/'chelpg'),'ranks':1,'input_file':'chelpg/job.inp','output_file':'chelpg/orca.out','settings':{k:serial.get(k,d) for k,d in [('chelpg_step_a',.3),('chelpg_overage_a',2.8),('chelpg_radii','BW'),('chelpg_dipole',False)]}}
    if charges and charges not in result['charges']:raise OrcaError('ORCA не записала запрошенные заряды '+charges+': '+str(output),'missing_property',output)
    if polarizability and 'polarizability_au' not in result:raise OrcaError('ORCA не записала поляризуемость: '+str(output),'missing_property',output)
    atomic_json(folder/'result.json',result)
    if export and result.get('wavefunction_frame_verified') is False:raise InputError('Внутренний ESD GBW не подтверждён для исходной геометрии; используйте сохранённый GS/ES результат.')
    if export:export_wavefunction(result,log)
    return result

def export_wavefunction(result,log=print,matrices=False):
    folder=Path(result['folder']);inst=discover()
    if not (folder/'job.gbw').is_file():raise InputError('Не сохранён ORCA GBW: '+str(folder))
    if not (folder/'job.wfx').is_file():execute([inst.utility('orca_2aim'),'job'],folder,'export-wfx.out',inst)
    if matrices or not (folder/'job.json').is_file():
        conf={'MOCoefficients':bool(matrices),'Basisset':bool(matrices),'JSONFormats':['json']}
        if matrices:conf['1elIntegrals']=['S']
        atomic_json(folder/'job.json.conf',conf)
        execute([inst.utility('orca_2json'),'job.gbw'],folder,'export-json.out',inst)
    if not (folder/'job.wfx').is_file():raise InputError('orca_2aim не создала WFX.')
    return folder/'job.wfx'

def esp(result,points_a,block=4096):
    folder=Path(result['folder']);inst=discover();points=np.asarray(points_a,float);out=np.empty(len(points))
    if points.shape!=(len(points),3) or not np.isfinite(points).all():raise InputError('Некорректные точки ESP.')
    # KeepDens preserves job.scfp. Never substitute partial atomic charges.
    if (folder/'job.densities').is_file() and not (folder/'job.densitiesinfo').is_file():raise InputError('Для ESP отсутствует job.densitiesinfo рядом с job.densities: '+str(folder)+'. Постройте резервное поле из GBW заново; FGLab создаст согласованный контейнер NoIter.')
    if not any((folder/name).is_file() for name in ('job.scfp','job.densities')):raise InputError('Не сохранён контейнер плотности ORCA job.densities; пересчитайте результат с KeepDens.')
    for start in range(0,len(points),block):
        part=points[start:start+block]/BOHR
        with (folder/'vpot.xyz').open('w',encoding='ascii') as f:f.write(str(len(part))+'\n');np.savetxt(f,part,fmt='%.12f')
        (folder/'vpot.values').unlink(missing_ok=True)
        execute([inst.utility('orca_vpot'),'job.gbw','job.scfp','vpot.xyz','vpot.values'],folder,'vpot.out',inst)
        with (folder/'vpot.values').open() as f:
            first=f.readline().split()
            if len(first)==1 and first[0].isdigit():data=np.loadtxt(f,ndmin=2)
            else:f.seek(0);data=np.loadtxt(f,ndmin=2)
        if data.shape!=(len(part),4) or not np.isfinite(data).all() or not np.allclose(data[:,:3],part,atol=2e-6):raise InputError('orca_vpot вернула несогласованные точки/потенциал.')
        out[start:start+len(part)]=data[:,3]
    return out
