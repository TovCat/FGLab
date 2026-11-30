"""Detached worker bootstrap: discover/build the quantum environment once needed."""
from pathlib import Path
import json,os,subprocess,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))

def main():
    kind,source,exit_path=sys.argv[1:];code=1
    os.environ['FGLAB_WORKER']='1';os.environ['FGLAB_WORKER_ERROR']=str(Path(exit_path).with_name('worker-error.json'))
    try:
        from ensure_runtime import ensure,check
        if kind=='intermol' and json.loads(Path(source).read_text()).get('mode')=='hirshfeld':
            # Thakkar surfaces need no quantum engine unless ESP/HF is requested.
            data=json.loads(Path(source).read_text());s=data.get('settings',{})
            simple=s.get('hirshfeld_density','thakkar')=='thakkar' and not s.get('hirshfeld_esp',False)
        elif kind=='intermol' and json.loads(Path(source).read_text()).get('mode')=='nfhsa':
            data=json.loads(Path(source).read_text());s=data.get('settings',{});simple=s.get('hirshfeld_density','thakkar')=='thakkar' and (s.get('nf_stage')=='screen' or s.get('nf_density_mode') in ('cube','reuse'))
        elif kind in {'crystal-analysis','exciton','atomic-density'}:simple=True
        else:simple=False
        if simple:python=sys.executable
        else:
            ok,_=check(sys.executable)
            python=sys.executable if ok else ensure(lambda line:print(line,flush=True))[0]
        data=json.loads(Path(source).read_text());settings=data.get('settings',data)
        if kind in {'run','interaction','intermol','doctor'} and not (kind=='intermol' and data.get('mode')=='nfhsa'):
            from runtime_maintenance import prepare_occ
            os.environ['FGLAB_OCC']=str(prepare_occ(lambda line:print(line,flush=True)))
        from fglab_core.memory_budget import current
        budget=current();available=budget.available()
        print('Memory Budget: общий реестр процессов; резерв ОС/интерфейса; поля от 16 МиБ — дисковое хранилище с постраничным доступом; доступно '+(f'{available/1024**3:.3f} ГиБ' if available is not None else 'не определено')+'.',flush=True)
        flag='--'+kind
        args=[python,'-I','-X','utf8','-X','faulthandler','-u',str(Path(__file__).with_name('main.py')),flag]
        if kind!='doctor':args.append(source)
        code=subprocess.call(args,stdout=sys.stdout,stderr=subprocess.STDOUT)
    except Exception:
        from bootstrap import report_exception
        report_exception()
    finally:
        from fglab_core.project_store import atomic_json
        atomic_json(exit_path,{'returncode':code})
    return code
if __name__=='__main__':sys.exit(main())
