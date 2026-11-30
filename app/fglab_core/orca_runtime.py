"""Discovery of the user's ORCA installation. No QC imports or installers."""
from dataclasses import dataclass,asdict
from pathlib import Path
import json,os,re,shutil,subprocess,tempfile,sys,time

class OrcaUnavailable(RuntimeError):pass
class OrcaProbeCancelled(OrcaUnavailable):pass
PROBE_VERSION=2

def configuration():
    return Path(os.environ.get('FGLAB_CONFIG_HOME') or Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local/share'))/'FGLab')/'orca.json'

@dataclass(frozen=True)
class Installation:
    executable:str
    version:str
    def utility(self,name):
        p=Path(self.executable).with_name(name+('.exe' if os.name=='nt' else ''))
        if not p.is_file():raise OrcaUnavailable('В установленной ORCA отсутствует '+name+': '+str(p))
        return str(p)

def candidates(explicit=None):
    if explicit is not None:
        yield explicit
        return # An explicitly selected file must never resolve to another installation.
    yield os.environ.get('FGLAB_ORCA')
    for key in ('ORCADIR','ORCA_DIR','ORCA_ROOT'):
        yield os.environ.get(key)
    yield saved_configuration().get('executable')
    yield shutil.which('orca')
    root=Path(__file__).resolve().parents[2]
    yield root/'orca'
    if os.name=='nt':
        try:
            import winreg
            for hive in (winreg.HKEY_CURRENT_USER,winreg.HKEY_LOCAL_MACHINE):
                for key in (r'Software\Microsoft\Windows\CurrentVersion\App Paths\orca.exe',r'Software\ORCA'):
                    try:
                        with winreg.OpenKey(hive,key) as k:yield winreg.QueryValue(k,None)
                    except OSError:pass
        except ImportError:pass
        for base in (Path(os.environ.get('ProgramFiles','C:/Program Files')),Path('C:/'),Path.home()/'AppData/Local/Programs'):
            for pattern in ('ORCA*','Orca*'):
                if base.is_dir():yield from sorted(base.glob(pattern),reverse=True)
    else:
        for base in ('/opt','/usr/local'):
            yield from sorted(Path(base).glob('orca*'),reverse=True)

def windows_mpi_bin(env):
    """Resolve an installed runtime, without installing or executing anything."""
    candidates=[env.get('MSMPI_BIN')]
    candidates += [str(Path(base)/'Microsoft MPI'/'Bin') for base in (env.get('ProgramFiles','C:/Program Files'),env.get('ProgramW6432','C:/Program Files'))]
    return next((p for p in candidates if p and (Path(p)/'mpiexec.exe').is_file()),None)

def child_environment(installation):
    env=os.environ.copy()
    for key in ('PSIDATADIR','PSI_SCRATCH','PYTHONHOME','PYTHONPATH'):
        env.pop(key,None)
    paths=[]
    for value in env.get('PATH','').split(os.pathsep):
        try:
            if Path(value).resolve().is_relative_to(Path(sys.prefix).resolve()):continue
        except (OSError,ValueError):pass
        if value:paths.append(value)
    mpi=windows_mpi_bin(env) if os.name=='nt' else env.get('MSMPI_BIN')
    env['PATH']=os.pathsep.join([str(Path(installation.executable).parent),*([mpi] if mpi else []),*paths])
    # PAL processes own their CPU allocation; BLAS/OMP inside each rank must
    # not independently consume the entire machine.
    env.update(OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    return env

def terminate_tree(process):
    try:
        import psutil
        parent=psutil.Process(process.pid);children=parent.children(recursive=True)
        for p in reversed(children):
            try:p.kill()
            except psutil.Error:pass
        parent.kill();psutil.wait_procs(children+[parent],timeout=5)
    except Exception:
        if process.poll() is None:process.kill()
    process.wait()

def saved_configuration():
    try:
        value=json.loads(configuration().read_text(encoding='utf8'))
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):return {}

def executable_stamp(path):
    stat=Path(path).stat()
    return {'size':stat.st_size,'mtime_ns':stat.st_mtime_ns}

def remember(installation,expected_stamp=None):
    """Commit only a successfully identified executable, outside discovery/UI close."""
    if not re.fullmatch(r'6\.\d+(?:\.\d+)?',installation.version):
        raise OrcaUnavailable('Для FGLab требуется ORCA 6.x.')
    stamp=executable_stamp(installation.executable)
    if expected_stamp is not None and stamp!=expected_stamp:
        raise OrcaUnavailable('Файл ORCA изменился во время проверки. Повторите проверку.')
    from .project_store import atomic_json
    configuration().parent.mkdir(parents=True,exist_ok=True)
    atomic_json(configuration(),{**asdict(installation),'stamp':stamp,'probe_version':PROBE_VERSION,'validation':'executable identity, not a quantum/MPI calculation'})

def banner_version(text):
    # Native output is normally ASCII; tolerate UTF BOMs, colons and equals.
    text=text.replace('\x00','').replace('\ufeff','')
    match=re.search(r'(?:Program\s+Version|\bORCA\s+(?:Version\s*)?)\s*[:=]?\s*([0-9]+\.[0-9]+(?:\.[0-9]+)?)\b',text,re.I)
    return match[1] if match else None

def probe(executable,cancel_event=None,timeout=15.):
    """Identify the native driver without performing an SCF or testing MPI.

    Some builds print only usage without a filename. An intentionally incomplete
    input asks the documented driver to emit its banner, then fail on the absent
    geometry. That nonzero parser exit is expected and does not mean broken ORCA.
    """
    inst=Installation(str(executable),'unknown');deadline=time.monotonic()+timeout;diagnostics=[]
    with tempfile.TemporaryDirectory(prefix='fglab-orca-probe-') as directory:
        directory=Path(directory);input_file=directory/'identify.inp'
        input_file.write_text('# FGLab identification only: deliberately no molecular geometry.\n',encoding='ascii')
        for arguments in ([],['--version'],[str(input_file)]):
            if cancel_event is not None and cancel_event.is_set():raise OrcaProbeCancelled('Проверка ORCA отменена.')
            remaining=deadline-time.monotonic()
            if remaining<=0:raise OrcaUnavailable('Превышено время проверки ORCA.')
            with (directory/'probe.out').open('wb') as output:
                process=subprocess.Popen([str(executable),*arguments],cwd=directory,stdin=subprocess.DEVNULL,stdout=output,stderr=subprocess.STDOUT,env=child_environment(inst),creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
                try:
                    while process.poll() is None:
                        if cancel_event is not None and cancel_event.is_set():raise OrcaProbeCancelled('Проверка ORCA отменена.')
                        if time.monotonic()>=deadline:raise OrcaUnavailable('Превышено время проверки ORCA.')
                        try:process.wait(timeout=min(.08,max(.001,deadline-time.monotonic())))
                        except subprocess.TimeoutExpired:pass
                finally:
                    if process.poll() is None:terminate_tree(process)
            with (directory/'probe.out').open('rb') as output:text=output.read(256*1024).decode('utf-8',errors='replace')
            code=process.returncode;version=banner_version(text)
            if version:
                if int(version.split('.')[0])!=6:raise OrcaUnavailable('Для FGLab требуется ORCA 6.x; найдена '+version)
                # A negative parser/usage exit is allowed; native loader errors are not.
                if code is not None and code & 0xffffffff in (0xc0000135,0xc000007b,0xc0000142,0xc0000005):
                    raise OrcaUnavailable(f'ORCA сообщила версию {version}, но запуск завершился аварийно (0x{code & 0xffffffff:08X}).')
                return Installation(str(executable),version)
            if code & 0xffffffff in (0xc0000135,0xc000007b,0xc0000142):
                raise OrcaUnavailable(f'Windows не смогла загрузить ORCA (0x{code & 0xffffffff:08X}). Проверьте библиотеки и соответствие установленного пакета ORCA/MPI.')
            tail=text.strip()[-1500:];diagnostics.append(f'{" ".join(arguments) or "без аргументов"}: код {code} (0x{code & 0xffffffff:08X})'+('\n'+tail if tail else '; вывод пуст'))
    raise OrcaUnavailable('Не удалось определить версию вычислительной ORCA: '+str(executable)+'\n'+'\n'.join(diagnostics))

def discover(explicit=None,persist=True,*,cancel_event=None,timeout=15.,stamps=None):
    seen=set();failures=[]
    for value in candidates(explicit):
        if cancel_event is not None and cancel_event.is_set():raise OrcaProbeCancelled('Проверка ORCA отменена.')
        if not value:continue
        try:
            p=Path(str(value).strip().strip('"').strip()).expanduser()
            if p.is_dir():p=p/('orca.exe' if os.name=='nt' else 'orca')
            if not p.is_file():
                if explicit is not None:raise OrcaUnavailable('Файл ORCA не существует: '+str(p))
                continue
            p=p.resolve()
            if str(p) in seen:continue
            seen.add(str(p));stamp=executable_stamp(p);old=saved_configuration()
            if stamps is not None:stamps[str(p)]=stamp
            if old.get('executable')==str(p) and old.get('stamp')==stamp and old.get('probe_version')==PROBE_VERSION and re.fullmatch(r'6\.\d+(?:\.\d+)?',str(old.get('version',''))):
                return Installation(str(p),old['version'])
            inst=probe(p,cancel_event,timeout)
            if cancel_event is not None and cancel_event.is_set():raise OrcaProbeCancelled('Проверка ORCA отменена.')
            if persist:remember(inst,stamp)
            return inst
        except OrcaProbeCancelled:raise
        except (OSError,ValueError,OrcaUnavailable) as error:failures.append(str(error))
    lead='Не удалось проверить выбранную ORCA.' if explicit is not None else 'ORCA 6.x не найдена.'
    raise OrcaUnavailable(lead+' Укажите orca.exe в Настройках → ORCA, либо задайте FGLAB_ORCA/ORCADIR.'+ ('\n'+'\n'.join(failures) if failures else ''))
