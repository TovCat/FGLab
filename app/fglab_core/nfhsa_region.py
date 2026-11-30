"""Conservative geometric bridge boxes on the original density lattice.

Per Cartesian axis take the overlap of the two atom extents, or the gap if
those extents are disjoint; expand by the requested tolerance. This contains
the facing overlap/gap rather than the full molecular lengths. It is a
geometric heuristic, not a proof that all NCI lies inside. Retained components
reaching a cut face trigger expansion, eventually to the full grid.
"""
import itertools,math
import numpy as np
from .models import InputError
from .geometry_memory import require_memory


def bridge_bounds(a,b,tolerance):
    a=np.asarray(a,float);b=np.asarray(b,float);tolerance=float(tolerance)
    if any(x.ndim!=2 or x.shape[1]!=3 or not len(x) or not np.isfinite(x).all() for x in (a,b)) or not np.isfinite(tolerance) or tolerance<=0:raise InputError('Некорректная геометрия или допуск box.')
    inner_low=np.maximum(a.min(0),b.min(0));inner_high=np.minimum(a.max(0),b.max(0))
    return np.minimum(inner_low,inner_high)-tolerance,np.maximum(inner_low,inner_high)+tolerance


def plans(origin,axes,shape,a,b,settings,halo=0):
    origin=np.asarray(origin,float);axes=np.asarray(axes,float);shape=np.asarray(shape,np.int64);inverse=np.linalg.inv(axes)
    mode=settings.get('nf_rdg_optimization','full');tolerance=float(settings.get('nf_box_tolerance_a',2.5));previous=None;attempt=0
    while True:
        attempt+=1
        if mode=='full':lo=np.zeros(3,np.int64);hi=shape.copy();world_bounds=None
        else:
            low,high=bridge_bounds(a,b,tolerance);corners=np.array(list(itertools.product(*zip(low,high))));coordinates=np.einsum('pi,ij->pj',corners-origin,inverse,optimize=False)
            lo=np.maximum(0,np.floor(coordinates.min(0)).astype(np.int64)-halo);hi=np.minimum(shape,np.ceil(coordinates.max(0)).astype(np.int64)+1+halo)
            # At least five nodes for either density derivative path.
            for i in range(3):
                if hi[i]-lo[i]<5:
                    mid=int((hi[i]+lo[i])//2);lo[i]=max(0,min(int(shape[i])-5,mid-2));hi[i]=lo[i]+5
            world_bounds=[low.tolist(),high.tolist()]
        key=tuple(lo)+tuple(hi)
        if previous!=key:
            selected=tuple(int(x) for x in hi-lo);require_memory(min(math.prod(selected),65536)*40,'Рабочий блок полей NCI')
            full=bool(np.all(lo==0) and np.all(hi==shape));offset=np.einsum('i,ij->j',lo,axes,optimize=False)
            meta={'mode':mode,'tolerance_a':float(settings.get('nf_box_tolerance_a',2.5)),'actual_tolerance_a':tolerance if mode=='box' else None,'attempt':attempt,'shape':list(selected),'nodes':math.prod(selected),'full_shape':shape.tolist(),'full_nodes':math.prod(int(x) for x in shape),'full_origin_a':origin.tolist(),'full_axes_a':axes.tolist(),'slice_start':lo.tolist(),'slice_stop':hi.tolist(),'is_full':full,'requested_world_bounds_a':world_bounds,'criterion':'Cartesian overlap-or-gap of molecular atom extents, expanded by tolerance; original lattice retained','automatic_expansion':'retained NCI boundary/invalid halo check; increase tolerance up to full grid'}
            yield origin+offset,axes,selected,tuple(slice(int(x),int(y)) for x,y in zip(lo,hi)),meta
            if full:return
            previous=key
        tolerance=max(tolerance*1.5,tolerance+min(np.linalg.norm(axes,axis=1)))


def crop(source_origin,axes,source_shape,target_origin,target_shape):
    offset=np.einsum('i,ij->j',np.asarray(target_origin)-source_origin,np.linalg.inv(axes),optimize=False);lower=np.rint(offset).astype(np.int64)
    if not np.allclose(offset,lower,atol=1e-6) or np.any(lower<0) or np.any(lower+target_shape>source_shape):raise InputError('Сохранённая плотность не покрывает запрошенную область RDG. Для расширения box или полного расчёта нужны новые поля/SCF.')
    return tuple(slice(int(x),int(x+n)) for x,n in zip(lower,target_shape))


def evaluate(evaluator,origin,axes,shape,a,b,settings,log,check=None,halo=0):
    from .nfhsa_nvi import TruncatedNCIError
    history=[]
    for current_origin,current_axes,current_shape,selection,meta in plans(origin,axes,shape,a,b,settings,halo):
        log(f"RDG {meta['mode']}: {meta['nodes']} / {meta['full_nodes']} узлов; попытка {meta['attempt']}.")
        fields=evaluator(current_origin,current_axes,current_shape,selection)
        try:
            if check is not None:check(current_origin,current_axes,fields)
        except TruncatedNCIError:
            if meta['is_full']:raise
            history.append({'shape':meta['shape'],'nodes':meta['nodes'],'reason':'retained NCI reaches cut face or invalid halo'})
            log('RDG box: NCI достигает границы; расширение области без нового SCF.')
            fields=None
            continue
        meta['expansions']=history
        return current_origin,current_axes,fields,meta
    raise InputError('Не удалось построить область RDG.')
