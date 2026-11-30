"""Bounded shared-memory workers for NumPy/SciPy kernels (no nested processes)."""
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from .geometry_memory import available_bytes, require_memory


def worker_count(cores, scratch_bytes, jobs=None, memory_gb=None,reserve_bytes=0):
    limit=available_bytes()
    if memory_gb is not None:
        # Account for already-live Python, fields and native allocations.
        try:
            import psutil
            try:
                info=psutil.Process().memory_info()
                used=getattr(info, 'private', info.rss)
            except psutil.Error:used=0
        except (ImportError, OSError):used=0
        remaining=max(0, int(float(memory_gb)*1024**3)-used)
        limit=remaining if limit is None else min(limit, remaining)
    if limit is not None:limit=max(0,limit-int(reserve_bytes))
    workers=max(1, min(int(cores), os.cpu_count() or 1))
    if jobs is not None:workers=min(workers, max(1, int(jobs)))
    if limit is not None:workers=min(workers, max(1, limit//max(1, int(scratch_bytes))))
    require_memory(int(reserve_bytes)+workers*int(scratch_bytes), 'Рабочие блоки расчёта')
    return workers


def bounded_map(function, items, workers, scratch_bytes=0):
    """At most workers live tasks/results, including an ordered slow head."""
    from .memory_budget import current
    reservation=current().claim(workers*int(scratch_bytes),'Параллельные рабочие блоки') if scratch_bytes else None
    try:
        yield from _bounded_map(function,items,workers)
    finally:
        if reservation:reservation.close()

def _bounded_map(function,items,workers):
    if workers==1:
        for item in items:
            from .memory_budget import current
            current().checkpoint();yield function(item)
        return
    items=iter(items)
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='FGLab-field') as pool:
        pending=deque()
        try:
            for _ in range(workers):
                try:item=next(items)
                except StopIteration:break
                pending.append(pool.submit(function,item))
            while pending:
                future=pending.popleft()
                from .memory_budget import current
                current().checkpoint();result=future.result()
                del future
                yield result
                del result
                try:item=next(items)
                except StopIteration:continue
                pending.append(pool.submit(function,item))
        finally:
            for future in pending:future.cancel()
