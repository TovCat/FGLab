"""A task budget is shared by ORCA ranks, not repeated for every rank."""
import math
GIB=1024**3
MIB=1024**2

def plan(memory_gb,cores,workers=1,available_bytes=None,python_bytes=64*MIB,per_core_mb=None):
    from .memory_budget import system_available
    requested=float(memory_gb);cores=int(cores);workers=int(workers)
    if not math.isfinite(requested) or requested<=0 or cores<1 or workers<1 or workers>cores:raise ValueError('Некорректный бюджет ORCA.')
    available=system_available() if available_bytes is None else available_bytes
    total=int(requested*GIB)
    if available is not None:total=min(total,max(0,int(available)-128*MIB))
    native=max(0,total-int(python_bytes));ranks=max(1,cores//workers)
    if per_core_mb is not None:
        desired=int(per_core_mb)
        if desired<64:raise ValueError('MaxCore на процесс должен быть не меньше 64 МБ.')
        def required(n):return math.ceil(workers*n*desired*MIB/.75)
        while ranks>1 and native<required(ranks):ranks-=1
        if native<required(ranks):raise MemoryError(f'Недостаточно ОЗУ для ORCA: доступно {native/MIB:.1f} МБ native, требуется {required(1)/MIB:.1f} МБ для {workers} × %MaxCore {desired} МБ. Уменьшите память на ядро или освободите ОЗУ.')
        maxcore=desired
    else:
        while ranks>1 and .75*native/(workers*ranks)<64*MIB:ranks-=1
        maxcore=int(.75*native/(workers*ranks*MIB))
    if maxcore<1:raise MemoryError('Недостаточно доступной памяти для ORCA и постобработки.')
    return {'engine':'ORCA','requested_gb':requested,'requested_maxcore_mb':per_core_mb,'task_bytes':total,'available_bytes':available,'python_reserve_bytes':int(python_bytes),'workers':workers,'requested_cpu':cores,'ranks_per_worker':ranks,'effective_cpu':workers*ranks,'maxcore_mb_per_rank':maxcore,'work_fraction':.75,'native_reservation_bytes':native,'maxcore_is_hard_limit':False,'units':'UI GiB; MaxCore conservative MiB per process'}
