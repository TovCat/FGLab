"""Conservative OCC process admission; CPU and process-tree memory are budgets."""
import math,os
GIB=1024**3

def plan(cores,count,memory_gb,*,wavefunction_bytes=0,psutil_module=None):
    cores=max(1,int(cores));count=max(1,int(count));memory=float(memory_gb)*GIB
    # Native matrix and integral allocations are not represented by JSON size.
    # This is an admission estimate, not an OCC heap limit; the guard remains on.
    per_worker=max(.5*GIB,float(wavefunction_bytes)*24)
    available=memory;rss=0.;limit=(1.5*float(memory_gb)+1)*GIB
    try:
        if psutil_module is None:import psutil as psutil_module
        p=psutil_module.Process(os.getpid());vm=psutil_module.virtual_memory()
        limit=min(limit,.85*vm.total)
        for child in [p,*p.children(recursive=True)]:
            try:rss+=child.memory_info().rss
            except psutil_module.NoSuchProcess:pass
        available=min(available,.75*vm.available,.8*max(0.,limit-rss))
    except (ImportError,OSError):pass
    if psutil_module is None or getattr(psutil_module,'__name__','')=='psutil':
        from .memory_budget import current
        central=current().available()
        if central is not None:available=min(available,central)
    if available<per_worker:
        from .models import InputError
        raise InputError(f'Недостаточно свободной памяти для одного процесса OCC: доступно {available/GIB:.2f} ГБ, оценка {per_worker/GIB:.2f} ГБ. Увеличьте память в Настройках или освободите RAM.')
    workers=min(cores,count,max(1,math.floor(available/per_worker)))
    return {'workers':workers,'threads':max(1,cores//workers),'memory_budget_gb':available/GIB,
            'estimated_worker_gb':per_worker/GIB,'guard_limit_gb':limit/GIB,'current_rss_gb':rss/GIB}
