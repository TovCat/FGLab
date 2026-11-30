"""Start ES optimizations with a larger Davidson space, never looser tolerances."""
from dataclasses import replace
from .models import InputError
BASE={'td_maxdim':5,'td_maxiter':100}
RECOMMENDED={'td_maxdim':10,'td_maxiter':200}


def prepare(data):
    values=dict(data);mode=values.get('excited_solver_defaults')
    if mode is None:
        # Preserve identifiable custom solver settings in pre-option projects.
        mode=all(int(values.get(k,v))==v for k,v in BASE.items())
    if not isinstance(mode,bool):raise InputError('Режим параметров TD-решателя должен быть true/false.')
    values['excited_solver_defaults']=mode
    if mode:
        for key,value in RECOMMENDED.items():values[key]=max(int(values.get(key,BASE[key])),value)
    return values


def configure(settings):
    data=prepare(settings.to_dict())
    return replace(settings,**{k:data[k] for k in (*RECOMMENDED,'excited_solver_defaults')})
