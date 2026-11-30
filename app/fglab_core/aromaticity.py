"""Geometry HOMA93 and precisely labelled cyclic / real-space indices."""
import itertools
import numpy as np
from .models import InputError

HOMA={'C-C':(1.388,257.7),'C-N':(1.334,93.52),'C-O':(1.265,157.38),'C-P':(1.698,118.91),'C-S':(1.677,94.09),'N-N':(1.309,130.33),'N-O':(1.248,57.21)}
FLU={'C-C':1.468,'C-N':1.566,'B-N':1.260}

def pair(a,b):return '-'.join(sorted((a,b)))
def ring_indices(text,count,bonds=None):
    result=[];known={tuple(sorted(map(int,p))) for p in bonds} if bonds is not None else None
    for line in text.replace(';','\n').splitlines():
        if not line.strip():continue
        ids=[int(i)-1 for i in line.replace(',',' ').split()]
        if len(ids)>3 and ids[-1]==ids[0]:ids.pop()
        if len(ids)<3 or len(ids)!=len(set(ids)) or min(ids)<0 or max(ids)>=count:raise InputError('Цикл: ≥3 различных индексов атомов, начиная с 1.')
        if known is not None and any(tuple(sorted((ids[i],ids[(i+1)%len(ids)]))) not in known for i in range(len(ids))):raise InputError('Индексы цикла должны следовать по связям; проверьте порядок и замыкающую связь.')
        result.append(ids)
    if not result:raise InputError('Выберите или введите замкнутый цикл атомов.')
    return result

def homa(elements,xyz,ring,parameters=None):
    params={**HOMA,**(parameters or {})};n=len(ring);parts=[]
    for a,b in zip(ring,ring[1:]+ring[:1]):
        key=pair(elements[a],elements[b])
        if key not in params:raise InputError('Нет параметров HOMA для '+key+'. Задайте Ropt и α явно.')
        opt,alpha=map(float,params[key]);distance=float(np.linalg.norm(xyz[a]-xyz[b]))
        if alpha<=0 or opt<=0:raise InputError('Параметры HOMA должны быть положительными.')
        parts.append({'atoms':[a+1,b+1],'bond':key,'length_a':distance,'reference_a':opt,'alpha_a_minus2':alpha,'penalty':alpha/n*(distance-opt)**2})
    points=xyz[ring];centered=points-points.mean(0);normal=np.linalg.svd(centered,full_matrices=False)[2][-1];planarity=float(np.sqrt(np.mean((centered@normal)**2)))
    return {'value':1-sum(p['penalty'] for p in parts),'bonds':parts,'planarity_rms_a':planarity,'parameters':params,'reference':'10.1021/ci00011a011','interpretation':'Геометрический индекс. Отрицательное значение само по себе не доказывает антиароматичность.'}

def electronic(matrices,ring,method,settings,space=None):
    if method=='mcbo':return matrices.cycle(ring,settings.get('mcbo_basis','ao'))
    if method=='av1245':
        if len(ring)<5:raise InputError('AV1245 требует ≥5 центров.')
        values=[];cache={}
        for i in range(len(ring)):
            four=tuple(ring[(i+j)%len(ring)] for j in (0,1,3,4));key=tuple(sorted(four))
            if key not in cache:cache[key]=float(np.mean([matrices.cycle(list(order),settings.get('mcbo_basis','ao'))['value'] for order in itertools.permutations(four)]))
            values.append(cache[key])
        return {'value':float(np.mean(values)),'AVmin':float(min(abs(v) for v in values)),'four_center_ESI':values,'definition':'4c ESI = mean over 24 ordered cyclic MCBO terms; AV1245 mean, AVmin min |ESI|','basis':settings.get('mcbo_basis','ao')}
    if not matrices.wave.restricted or np.any(abs(matrices.qa-matrices.qb)>1e-8):raise InputError('PDI / FLU здесь определены для замкнутой оболочки; для радикала используйте явно spin-resolved MCBO.')
    di=np.asarray(space['matrix'])
    if method=='pdi':
        if len(ring)!=6:raise InputError('PDI определён для шестичленного цикла.')
        return {'value':float(np.mean([di[ring[i],ring[i+3]] for i in range(3)])),'partition':space['partition'],'definition':'mean DI(1,4), DI(2,5), DI(3,6)'}
    if space['partition']!='becke':raise InputError('Стандартные эталоны FLU относятся к Becke modified CSD; для другого разбиения нужны совместимые эталоны.')
    refs={**FLU,**settings.get('flu_references',{})};valence=di.sum(1);parts=[]
    for a,b in zip(ring,ring[1:]+ring[:1]):
        key=pair(matrices.result['elements'][a],matrices.result['elements'][b]);reference=refs.get(key)
        if reference is None or reference<=0:raise InputError('Нет эталона DI для FLU '+key+'. Задайте его для своего разбиения и уровня теории.')
        if min(valence[a],valence[b])<=1e-12:raise InputError('Нулевая делокализованная валентность в FLU.')
        parts.append((max(valence[a],valence[b])/min(valence[a],valence[b])*(di[a,b]-reference)/reference)**2)
    return {'value':float(np.mean(parts)),'contributions':parts,'references_DI':refs,'partition':'Becke modified CSD, k=3','reference_level':'HF/6-31G* (Multiwfn defaults); other methods require checking reference compatibility'}
