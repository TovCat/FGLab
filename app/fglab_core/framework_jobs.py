"""Bounded, dynamically refilled process queue for independent pair calculations."""
import math,multiprocessing,os
from concurrent.futures import ProcessPoolExecutor,wait,FIRST_COMPLETED


def plan(settings,count):
    cores=int(settings['cores']);memory=float(settings['memory_gb']);requested=int(settings.get('framework_workers',settings.get('workers',0)))
    if cores<1 or not math.isfinite(memory) or memory<.5 or requested<0:raise ValueError('Ресурсы сетки: ядра ≥ 1, память ≥ 0.5 ГБ, число димеров ≥ 0.')
    cores=min(cores,os.cpu_count() or 1)
    from .memory_budget import current
    available=current().available()
    if available is not None:memory=min(memory,available/1024**3)
    if memory<.5:raise MemoryError('Недостаточно общего бюджета ОЗУ для одного димера.')
    workers=max(1,min(cores,max(1,count),requested or cores,max(1,int(memory/.5)),61 if os.name=='nt' else cores))
    # OCC pairs use separate single-thread native workspaces. Do not silently
    # redistribute spare cores into nested monomer/BLAS threads.
    threads=1 if settings.get('engine','occ')=='occ' else max(1,cores//workers)
    return {'workers':workers,'threads_per_pair':threads,'memory_gb_per_pair':memory/workers,'unique_pairs':count,'queue_limit':workers,'start_method':'spawn','schedule':'largest atom count first; dynamic refill'}


def initialize_worker():
    for name in ('OMP_NUM_THREADS','MKL_NUM_THREADS','OPENBLAS_NUM_THREADS','NUMEXPR_NUM_THREADS','VECLIB_MAXIMUM_THREADS'):os.environ[name]='1'


def cost(job):
    # Ordering only: does not approximate energies or omit jobs.
    a,b,_,_=job;return (len(a['elements'])+len(b['elements']))**3


def completed(jobs,execution,worker=None):
    """Yield original job indices and results; at most workers live futures.

    A top-level callable can be supplied by focused process-isolation probes.
    Production always executes intermolecular.pair_job.
    """
    if worker is None:
        from .intermolecular import pair_job
        worker=pair_job
    ordered=iter(sorted(enumerate(jobs),key=lambda item:(-cost(item[1]),item[0])))
    with ProcessPoolExecutor(max_workers=execution['workers'],mp_context=multiprocessing.get_context('spawn'),initializer=initialize_worker) as pool:
        pending={}
        def submit():
            item=next(ordered,None)
            if item is None:return
            index,job=item;pending[pool.submit(worker,job)]=index
        for _ in range(execution['workers']):submit()
        try:
            while pending:
                ready,_=wait(pending,return_when=FIRST_COMPLETED)
                for future in ready:
                    index=pending.pop(future);result=future.result();yield index,result;submit()
        except BaseException:
            for future in pending:future.cancel()
            raise
