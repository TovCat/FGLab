"""One resource contract: CPU ranks, ORCA MaxCore per rank, total reservation."""
import math
from .models import integer_value,InputError
MIB=1024**2;GIB=1024**3
PYTHON_MB=192
WORK_FRACTION=.75

def total_gb(cores,per_core_mb):
    # MaxCore is a work-array allowance, not a process RSS ceiling. Treat its
    # MB as MiB conservatively, then add MPI/module and Python headroom.
    return max(.5,(PYTHON_MB*MIB+math.ceil(int(cores)*float(per_core_mb)*MIB/WORK_FRACTION))/GIB)

def requested(settings):
    cores=integer_value(settings.get('cores',1),'Ядра CPU')
    per_core=float(settings.get('memory_per_core_mb',512))
    if cores<1 or not math.isfinite(per_core) or per_core<64:raise InputError('Ресурсы: ядра ≥1, память на ядро ≥64 МБ (%MaxCore).')
    per_core=int(per_core)
    return {'cores':cores,'memory_per_core_mb':per_core,'memory_gb':total_gb(cores,per_core)}

def allocate(request,free_cores,free_memory_gb):
    ranks=min(int(request['cores']),max(0,int(free_cores)))
    while ranks>0:
        memory=total_gb(ranks,request['memory_per_core_mb'])
        if memory<=free_memory_gb+1e-9:
            return {'cores':ranks,'memory_per_core_mb':request['memory_per_core_mb'],'memory_gb':memory,'cores_reduced':ranks<request['cores']}
        ranks-=1
    return None

def apply(settings):
    value=requested(settings);settings.update(value);return settings
