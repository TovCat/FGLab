"""Weighted nonlinear analysis with bounded, optional fixed parameters."""
import json
import math

import numpy as np

FITS = ('nonlinear','bands','joint')
PROFILES = ('gaussian','lorentzian','voigt')
COMMON = (
    ('baseline','Фон','constant',('none','constant','line')),
    ('aux_id','Столбец весов или σ',None,'column'),
    ('weight','Тип весов','weight',('weight','sigma','inverse_variance')),
    ('confidence','Доверительная вероятность',.95,'number'),
    ('starts','Число стартов',3,'integer'),
    ('parameters','Старт, границы и фиксация','','fit_parameters'),
)
OPTIONS = {
    'nonlinear':(('model','Модель','exponential',('exponential',*PROFILES)),*COMMON),
    'bands':(('model','Профиль полос','gaussian',PROFILES),
             ('components','Число полос',2,'integer'),*COMMON),
    'joint':(('model','Модель','gaussian',('exponential',*PROFILES)),
             ('ref_id','Вторая серия',None,'column'),('third_id','Третья серия',None,'column'),
             ('sharing','Параметры формы','shared',('shared','independent')),*COMMON),
}
CHOICES = {'gaussian':'Гаусс','lorentzian':'Лоренц','voigt':'Фойгт',
           'exponential':'Экспоненциальный спад','none':'Нет','line':'Прямая',
           'shared':'Общие','independent':'Индивидуальные'}


def layout(method,opt):
    """Each series refers to physical parameter names, optionally shared."""
    model = opt['model']
    shape = ('tau',) if model=='exponential' else ('center','width','gamma') if model=='voigt' else ('center','width')
    count = (3 if opt['third_id'] else 2) if method=='joint' else 1
    series = []
    for i in range(count):
        suffix = str(i+1) if method=='joint' else ''
        widths = '' if method=='joint' and opt['sharing']=='shared' else suffix
        if method=='bands':
            components = tuple(('A'+str(j),*(p+str(j) for p in shape)) for j in range(1,opt['components']+1))
        else:
            components = (('A'+suffix,*(p+widths for p in shape)),)
        baseline = () if opt['baseline']=='none' else ('b0_'+suffix,) if opt['baseline']=='constant' else ('b0_'+suffix,'b1_'+suffix)
        series.append((components,baseline))
    return tuple(series)


def names(method,opt):
    return tuple(dict.fromkeys(k for components,background in layout(method,opt)
                               for k in (*(k for part in components for k in part),*background)))


def validate(method,opt):
    if opt['starts']>6 or opt.get('components',1)>4 or method=='joint' and not opt['ref_id']:
        raise ValueError('Допустимо 1–6 стартов, 1–4 полосы. Для совместной подгонки выберите вторую серию.')
    return normalize_parameters(method,opt)


def normalize_parameters(method,opt):
    try:
        data = json.loads(opt['parameters'] or '{}')
    except (ValueError,RecursionError) as error:
        raise ValueError('Некорректные параметры подгонки.') from error
    if not isinstance(data,dict) or data.keys()-set(names(method,opt)):
        raise ValueError('Параметры не соответствуют модели. Откройте таблицу параметров.')
    cleaned = {}
    for key,values in data.items():
        if (not isinstance(values,list) or len(values)!=4 or type(values[3]) is not bool or
                any(v is not None and (type(v) not in (int,float) or not math.isfinite(v)) for v in values[:3])):
            raise ValueError(f'Некорректный параметр {key}.')
        v,lo,hi,fixed = values
        if (lo is not None and hi is not None and lo>=hi or
                v is not None and (lo is not None and v<lo or hi is not None and v>hi) or fixed and v is None):
            raise ValueError(f'Проверьте старт, границы и фиксацию: {key}.')
        if key.startswith(('width','gamma','tau')) and any(p is not None and p<=0 for p in values[:3]):
            raise ValueError(f'Ширина и τ должны быть положительными: {key}.')
        if values!=[None,None,None,False]:
            cleaned[key]=values
    return json.dumps(cleaned,sort_keys=True,separators=(',',':'),allow_nan=False) if cleaned else ''


def labels(method,options):
    if method=='joint':
        return tuple(label for i in range(1,4 if options.get('third_id') else 3)
                     for label in (f'Модель {i}',f'Остатки {i}'))
    tail = tuple(f'Полоса {i+1}' for i in range(options.get('components',2))) if method=='bands' else ()
    return 'Модель','Остатки','Фон',*tail


def profile(model,x,p,origin):
    if model=='exponential':
        return p[0]*np.exp(-(x-origin)/p[1])
    a,center,width,*other = p
    z = (x-center)/width
    if model=='gaussian':
        return a*np.exp(-.5*z*z)
    if model=='lorentzian':
        return a/(1+z*z)
    from scipy.special import voigt_profile
    gamma = other[0]/width
    return a*voigt_profile(z,1,gamma)/voigt_profile(0,1,gamma)


def calculate(op,x,y,valid,out,inputs,cancel):
    from scipy.optimize import least_squares
    from scipy.signal import find_peaks
    from scipy.stats import norm,t
    from .plot_analysis import AnalysisSummary,checkpoint

    opt = dict(op.options)
    series = layout(op.method,opt)
    other = (opt[k] for k in ('ref_id','third_id') if opt.get(k))
    ys = (y,*(inputs[k] for k in other))
    masks = tuple(valid & np.isfinite(v) for v in ys)
    if any(np.count_nonzero(m)<3 for m in masks):
        raise ValueError('Для каждой серии нужны хотя бы три измерения.')
    xys = tuple((x[m],v[m]) for m,v in zip(masks,ys))
    n = sum(len(a) for a,_ in xys)
    if n>120_000:
        raise ValueError('Выберите не более 120 000 наблюдений для одного расчёта.')
    origin = min(float(a.min()) for a,_ in xys)
    top = max(float(a.max()) for a,_ in xys)
    span = top-origin
    if not math.isfinite(span*100) or span*1e-8<=0:
        raise ValueError('Нужен ненулевой численно устойчивый диапазон X.')
    amplitude = max(max(float(np.max(np.abs(v))) for _,v in xys),np.finfo(float).tiny)
    raw = inputs.get(opt['aux_id'])
    known = raw is not None and opt['weight']!='weight'
    precision = 1.
    if raw is None:
        weights = tuple(np.ones(len(a)) for a,_ in xys)
    else:
        sample = tuple(raw[m] for m in masks)
        if any(not np.all(np.isfinite(a)&(a>0)) for a in sample):
            raise ValueError('Веса или σ должны быть положительны на всех выбранных строках.')
        if opt['weight']=='sigma':
            precision = min(float(w.min()) for w in sample)
            weights = tuple(precision/w for w in sample)
        else:
            high = math.sqrt(max(float(w.max()) for w in sample))
            precision = 1/high
            weights = tuple(np.sqrt(w)/high for w in sample)
        if any(np.any(w==0) for w in weights):
            raise ValueError('Слишком широкий диапазон весов.')

    guesses, scales, bounds = {}, {}, {}
    def add(key,value,scale,lo=-np.inf,hi=np.inf):
        if key not in guesses:
            guesses[key],scales[key],bounds[key]=float(value),scale,(lo,hi)

    model = opt['model']
    for (xx,yy),(parts,base) in zip(xys,series):
        order = np.argsort(xx,kind='stable')
        xs,z = xx[order],yy[order]
        edge = max(1,len(z)//12)
        b0,bend = float(np.median(z[:edge])),float(np.median(z[-edge:]))
        feature = z-(b0+(bend-b0)*(xs-origin)/span if len(base)==2 else (b0+bend)/2 if base else 0)
        peaks,_ = find_peaks(abs(feature),distance=max(1,len(z)//20),
                            prominence=float(np.max(abs(feature))*.04))
        peaks = sorted(peaks,key=lambda i:-abs(feature[i])) or [int(np.argmax(abs(feature)))]
        centers = [float(xs[i]) for i in peaks[:len(parts)]]
        centers += list(np.linspace(origin,top,len(parts)+2)[1:1+len(parts)-len(centers)])
        for part,center in zip(parts,sorted(centers)):
            if model=='exponential':
                add(part[0],z[0]-z[-1] or amplitude*.1,amplitude)
                add(part[1],span*.3,span,span*1e-8,span*100)
                continue
            add(part[0],feature[np.argmin(abs(xs-center))] or amplitude*.1,amplitude)
            add(part[1],center,span,origin,top)
            add(part[2],span/(5*len(parts)),span,span*1e-8,span*100)
            if len(part)==4:
                add(part[3],span/(10*len(parts)),span,span*1e-8,span*100)
        if base:
            add(base[0],b0 if len(base)==2 else (b0+bend)/2,amplitude)
        if len(base)==2:
            add(base[1],bend-b0,amplitude)

    overrides = json.loads(opt['parameters'] or '{}')
    fixed = set()
    for key,(v,lo,hi,lock) in overrides.items():
        default_lo,default_hi = bounds[key]
        low,high = (default_lo if lo is None else lo),(default_hi if hi is None else hi)
        if low>=high or v is not None and not low<=v<=high:
            raise ValueError(f'Недопустимые границы {key}.')
        bounds[key]=(low,high)
        guesses[key] = v if v is not None else float(np.clip(guesses[key],low,high))
        if lock:
            fixed.add(key)
    free = tuple(k for k in guesses if k not in fixed)
    k = len(free)
    if n<=k:
        raise ValueError('Число наблюдений должно превышать число свободных параметров.')
    start = np.array([guesses[key] for key in free])
    scale = np.array([scales[key] for key in free])
    lo = (np.array([bounds[key][0] for key in free])-start)/scale
    hi = (np.array([bounds[key][1] for key in free])-start)/scale

    def params(d):
        return {**guesses,**dict(zip(free,start+d*scale))}

    def model_parts(par,xx,spec):
        components,base = spec
        background = np.full(len(xx),par[base[0]] if base else 0.)
        if len(base)==2:
            background += par[base[1]]*((xx-origin)/span)
        parts = tuple(profile(model,xx,[par[key] for key in part],origin) for part in components)
        return background+np.sum(parts,axis=0),background,parts

    def residual(delta):
        checkpoint(cancel)
        p = params(delta)
        result = np.concatenate([(model_parts(p,xx,spec)[0]/amplitude-yy/amplitude)*weight
                                 for (xx,yy),spec,weight in zip(xys,series,weights)])
        if not np.isfinite(result).all():
            raise ValueError('Модель выходит за численный диапазон. Проверьте границы.')
        return result

    warnings = []
    best = None
    for attempt in range(opt['starts'] if k else 0):
        delta = np.zeros(k)
        if attempt:
            for i,key in enumerate(free):
                if op.version<4 and overrides.get(key,[None])[0] is not None:
                    continue
                sign = -1 if attempt%2 else 1
                shift = .55/(1+attempt//2)
                if key.startswith(('width','gamma','tau')):
                    delta[i] = sign*shift*start[i]/scale[i]
                elif key.startswith('center'):
                    delta[i] = sign*shift*.1*(1 if i%2 else -1)
        result = least_squares(residual,np.clip(delta,lo,hi),bounds=(lo,hi),
                               max_nfev=400,ftol=1e-10,xtol=1e-10,gtol=1e-10)
        if best is None or (not result.success,result.cost)<(not best.success,best.cost):
            best=result
    if best is not None and not best.success:
        warnings.append('Сходимость не подтверждена. Результат предварительный.')
    delta = best.x if best is not None else np.empty(0)
    par = params(delta)
    r = best.fun if best is not None else residual(delta)
    rss = float(r@r)
    df = n-k
    metrics = {'df':df,'parameters':k,'X_origin':origin,'X_span':span,
               'converged':int(best is None or best.success),**par}
    if (rss>0 or known and op.version>=4) and (best is None or best.success):
        if known:
            normalized = math.sqrt(rss)*(amplitude/precision)
            deviance = normalized*normalized
            if not math.isfinite(deviance):
                raise ValueError('Слишком большой масштаб χ². Проверьте единицы весов.')
            metrics['chi2']=deviance
        else:
            deviance = n*(math.log(rss/n)+2*math.log(amplitude))
        p = k+int(not known)
        metrics.update(AIC=deviance+2*p,BIC=deviance+math.log(n)*p)
    for key in guesses:
        if key in fixed:
            metrics[f'fixed[{key}]']=1
    crowded=False
    if op.version>=4 and op.method=='bands':
        parts=sorted(series[0][0],key=lambda p:par[p[1]])
        crowded=any(abs(par[a[1]]-par[b[1]])<.45*min(par[a[2]],par[b[2]]) for a,b in zip(parts,parts[1:]))
    if op.version>=4:
        metrics.update(solver_status=best.status if best is not None else 0,
                       evaluations=best.nfev if best is not None else 0,
                       residual_mean=float(np.concatenate([yy-model_parts(par,xx,spec)[0]
                                           for (xx,yy),spec in zip(xys,series)]).mean()))
        if known:
            metrics['reduced_chi2']=metrics.get('chi2',0.)/df
    condition = None
    if best is not None:
        _,singular,vh = np.linalg.svd(best.jac,full_matrices=False)
        rank = int(np.count_nonzero(singular>max(best.jac.shape)*np.finfo(float).eps*singular[0]))
        if rank==k:
            condition = max(1.,float(singular[0]/singular[-1]))
        active = int(np.count_nonzero(best.active_mask))
        metrics.update(rank=rank,active_bounds=active)
        ambiguous = condition is None or condition>1e8
        if ambiguous:
            warnings.append('Параметры не идентифицируются надёжно: якобиан вырожден или плохо обусловлен.')
        if crowded:
            warnings.append('Интервалы подавлены: центры полос близки относительно их ширины.')
        if active:
            warnings.append('Достигнуты границы параметров. Симметричные интервалы подавлены.')
        if not ambiguous and not active and not crowded and best.success:
            noise = precision/amplitude if known else math.sqrt(rss/df)
            covariance_factor = (vh.T/singular)*scale[:,None]*noise
            errors = np.linalg.norm(covariance_factor,axis=1)
            rows = np.divide(covariance_factor,errors[:,None],out=np.zeros_like(covariance_factor),where=errors[:,None]>0)
            corr = np.clip(rows@rows.T,-1,1)
            if k>1 and np.max(abs(np.tril(corr,-1)))>.985:
                warnings.append('Сильная корреляция параметров: результат может быть неоднозначен.')
            q = float(norm.ppf((1+opt['confidence'])/2) if known else t.ppf((1+opt['confidence'])/2,df))
            metrics['confidence']=opt['confidence']
            for i,key in enumerate(free):
                se = errors[i]
                metrics.update({f'SE[{key}]':se,f'CI_low[{key}]':par[key]-q*se,f'CI_high[{key}]':par[key]+q*se})
                for j in range(i):
                    if errors[i]>0 and errors[j]>0:
                        metrics[f'corr[{free[j]},{key}]']=corr[i,j]
    if op.method=='bands':
        sorted_parts = sorted(series[0][0],key=lambda p:par[p[1]])
        if any(abs(par[a[1]]-par[b[1]])<.45*min(par[a[2]],par[b[2]]) for a,b in zip(sorted_parts,sorted_parts[1:])):
            warnings.append('Положения полос почти совпадают. Разложение неоднозначно.')
    errors = []
    for i,((xx,yy),mask,spec) in enumerate(zip(xys,masks,series)):
        prediction,base,parts = model_parts(par,xx,spec)
        out[2*i][mask],out[2*i+1][mask] = prediction,yy-prediction
        errors.append(yy/amplitude-prediction/amplitude)
        if op.method!='joint':
            out[2][mask] = base
            for dest,part in zip(out[3:],parts):
                dest[mask] = part
    rmse = float(np.linalg.norm(np.concatenate(errors))/math.sqrt(n)*amplitude)
    return AnalysisSummary(n,tuple(warnings),rmse=rmse,condition=condition,metrics=metrics)
