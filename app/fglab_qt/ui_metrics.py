"""Opt-in spans, shared by GUI and worker code. No Qt dependencies or timers."""
from contextlib import contextmanager
from functools import wraps
from time import perf_counter_ns

active = None

@contextmanager
def span(kind, name, source='perf_counter_ns'):
    recorder = active
    if recorder is None:
        yield
        return
    context = recorder.context
    start = perf_counter_ns()
    status = 'ok'
    details = {}
    try:
        yield
    except BaseException as error:
        status = getattr(error,'profile_status','error')
        details['reason']=str(error)[:1000]
        budget = getattr(error,'budget',None)
        if isinstance(budget,dict):details['memory_budget']=budget
        raise
    finally:
        recorder.duration(kind, name, start, source=source, context=context, status=status, **details)

def measured(kind, name=None, source='perf_counter_ns'):
    def decorate(function):
        @wraps(function)
        def invoke(*args, **kwargs):
            if active is None:
                return function(*args, **kwargs)
            with span(kind, name or function.__qualname__, source):
                return function(*args, **kwargs)
        return invoke
    return decorate


def job_event(name, phase, *, start=None, **details):
    """Safe scientific timing metadata; never copy input, logs or project paths."""
    recorder=active
    if recorder is None:return None
    if start is not None:
        recorder.duration('scientific_workload',name,start,source='client job lifecycle',phase=phase,**details)
    else:
        recorder.sample('scientific_workload',name,source='client job lifecycle',phase=phase,**details)
    return perf_counter_ns()
