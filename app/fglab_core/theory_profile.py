"""Small bounded caches and a killable structural-analysis worker."""
from pathlib import Path
from collections import OrderedDict
import hashlib, json, os, subprocess, sys, threading, time
from .theory_features import basic
CACHE = OrderedDict()
LOCK = threading.Lock()
LIMIT = 32

def packet(molecule, charge, mult):
    return {'elements': list(molecule.elements), 'xyz_a': molecule.xyz.tolist(), 'chemical_graph': getattr(molecule, 'graph', {}), 'charge': int(charge), 'multiplicity': int(mult)}

def cache_key(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()

def cached(data):
    key = cache_key(data)
    with LOCK:
        value = CACHE.get(key)
        if value is not None:
            CACHE.move_to_end(key)
    return json.loads(json.dumps(value)) if value else None

def compute(data, timeout=3.0, cancel=None, process_hook=None):
    value = cached(data)
    if value is not None:
        return value
    start = time.perf_counter()
    python = Path(sys.executable)
    if python.name.lower() == 'pythonw.exe':
        python = python.with_name('python.exe')
    env = os.environ.copy()
    for name in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS'):
        env[name] = '1'
    proc = None
    try:
        proc = subprocess.Popen([str(python), '-I', '-X', 'utf8', str(Path(__file__).resolve().parents[1] / 'theory_profile_worker.py')], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf8', env=env, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        if process_hook:
            process_hook(proc)
        if cancel is not None and cancel.is_set():
            proc.terminate()
            raise RuntimeError('Анализ отменён')
        output, error = proc.communicate(json.dumps(data), timeout=timeout)
        if proc.returncode:
            raise ValueError(error.strip() or output.strip())
        value = json.loads(output)
        if 'error' in value:
            raise ValueError(value['error'])
    except (subprocess.TimeoutExpired, ValueError, OSError, RuntimeError) as error:
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()
        value = basic(data['elements'], data['charge'], data['multiplicity'])
        value['graph_status'] = 'failed'
        value['diagnostics'] = ['Превышен бюджет быстрого анализа; процесс остановлен.' if isinstance(error, subprocess.TimeoutExpired) else str(error)]
        value['elapsed_ms'] = (time.perf_counter() - start) * 1000
    finally:
        if process_hook:
            process_hook(None)
    if cancel is not None and cancel.is_set():
        return value
    with LOCK:
        CACHE[cache_key(data)] = value
        CACHE.move_to_end(cache_key(data))
        while len(CACHE) > LIMIT:
            CACHE.popitem(last=False)
    return json.loads(json.dumps(value))
