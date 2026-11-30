"""Scientific kernels used by interactive analysis and batch recipes."""
import math

import numpy as np

from . import plot_fit_advanced as advanced, plot_signal

# Field, label, default, allowed choices. None means an optional number or column.
OPTIONS = {
    **advanced.OPTIONS, **plot_signal.OPTIONS,
    'anchor_background':(('regions','Опорные участки X','', 'intervals'),),
    'spectral_axis':(('source_unit','Исходная X','nm',('nm','eV','cm-1')),
                     ('target_unit','Новая X','eV',('nm','eV','cm-1')),
                     ('ordinate','Ордината','sample',('sample','density'))),
    'wfit': (
        ('aux_id', 'Столбец весов или σ', None, 'column'),
        ('weight', 'Тип весов', 'weight', ('weight', 'sigma', 'inverse_variance')),
        ('intercept', 'Фиксированный свободный член', None, 'number'),
        ('confidence', 'Доверительная вероятность', .95, 'number'),
        ('predict_x', 'X для прямого прогноза', None, 'number'),
        ('predict_y', 'Y для обратного прогноза (линейная модель)', None, 'number')),
    'area': (
        ('boundary', 'Границы', 'interpolate', ('interpolate', 'samples')),
        ('level', 'Постоянный фон', 0., 'number')),
    'interp': (
        ('aux_id', 'Целевая сетка X', None, 'column'),
        ('ref_id', 'Y на целевой сетке', None, 'column'),
        ('algorithm', 'Интерполяция', 'linear', ('linear', 'pchip')),
        ('compare', 'Результат', 'value', ('value', 'difference', 'ratio'))),
    'median': (('edge', 'Края', 'reflect', ('reflect', 'nearest', 'mirror')),),
    'gaussian': (
        ('edge', 'Края', 'reflect', ('reflect', 'nearest', 'mirror')),
        ('sigma', 'σ (точки)', 1., 'number')),
    'derivative2': (),
    'baseline': (
        ('algorithm', 'Фон', 'line', ('constant', 'line', 'polynomial')),
        ('level', 'Постоянный фон', 0., 'number'),
        ('edge_points', 'Опорных точек с каждого края сегмента', 3, 'integer')),
    'peaks': (
        ('polarity', 'Направление', 'maxima', ('maxima', 'minima')),
        ('prominence', 'Мин. выраженность', 0., 'number'),
        ('height', 'Мин. высота в выбранном направлении', None, 'number'),
        ('distance', 'Мин. расстояние (точки)', 1, 'integer')),
    'stats': (('confidence', 'Доверительная вероятность', .95, 'number'),),
    'replicates': (
        ('aux_id', 'Вторая реплика Y', None, 'column'),
        ('ref_id', 'Третья реплика Y', None, 'column'),
        ('confidence', 'Доверительная вероятность', .95, 'number')),
}

LABELS = {
    **plot_signal.LABELS,
    'anchor_background':('После коррекции','Опорный фон'),
    'spectral_axis':('Сигнал','Спектральная координата'),
    'wfit': ('Y_fit', 'Residual', 'ДИ −', 'ДИ +', 'ПИ −', 'ПИ +'),
    'baseline': ('После коррекции', 'Фон'),
    'replicates': ('Среднее', 'SD', 'SEM', 'ДИ −', 'ДИ +', 'Число реплик'),
    'peaks': ('Пики Y', 'Выраженность', 'Ширина на полууровне выраженности', 'Площадь на полууровне'),
}

CHOICES = {
    **advanced.CHOICES, **plot_signal.CHOICES,
    'nm':'нм', 'eV':'эВ','cm-1':'см⁻¹','sample':'Отсчёт или интенсивность линии','density':'Спектральная плотность на единицу X',
    'weight': 'Относительный вес', 'sigma': 'Стандартное отклонение σ', 'inverse_variance': 'Обратная дисперсия',
    'interpolate': 'Интерполировать границы', 'samples': 'По имеющимся точкам',
    'linear': 'Линейная', 'pchip': 'Монотонная PCHIP', 'value': 'Интерполированное Y',
    'difference': 'Y − опорное Y', 'ratio': 'Y / опорное Y', 'constant': 'Константа',
    'line': 'Прямая через крайние точки', 'polynomial': 'Полином по краям',
    'reflect': 'Отражение с краевой точкой', 'nearest': 'Продолжение краевого значения',
    'mirror': 'Отражение без краевой точки', 'maxima': 'Максимумы', 'minima': 'Минимумы',
}


def settings(method, entries):
    from .plot_analysis import finite
    from .plot_workbook import valid_id

    if not isinstance(entries, (list, tuple, dict)):
        raise ValueError('Некорректные параметры метода.')
    entries = tuple(entries.items()) if isinstance(entries, dict) else tuple(entries)
    values = dict(entries)
    fields = OPTIONS.get(method, ())
    if len(values) != len(entries) or values.keys() - {key for key, *_ in fields}:
        raise ValueError('Лишний или повторяющийся параметр метода.')
    result = {}
    for key, label, default, kind in fields:
        value = values.get(key, default)
        if kind == 'column':
            valid = value is None or valid_id(value)
        elif kind=='intervals':
            from .plot_spectroscopy import windows
            valid=bool(windows(value))
        elif kind == 'number':
            valid = (value is None and default is None) or finite(value)
        elif kind == 'fit_parameters':
            valid = isinstance(value,str) and len(value)<=8192
        elif kind == 'integer':
            valid = type(value) is int and 1 <= value <= 10000
        else:
            valid = value in kind
        if not valid:
            raise ValueError(f'Некорректный параметр: {label}.')
        result[key] = value
    if 'confidence' in result and not .5 <= result['confidence'] <= .999:
        raise ValueError('Доверительная вероятность: 0.5–0.999.')
    if method == 'gaussian' and not .01 <= result['sigma'] <= 500:
        raise ValueError('σ гауссова сглаживания: 0.01–500 точек.')
    if method == 'peaks' and result['prominence'] < 0:
        raise ValueError('Выраженность пика должна быть неотрицательной.')
    if method == 'replicates' and not result['aux_id']:
        raise ValueError('Выберите второй столбец реплик.')
    if method == 'interp' and (not result['aux_id'] or result['compare'] != 'value' and not result['ref_id']):
        raise ValueError('Укажите целевую сетку X и опорное Y для сравнения.')
    if method in advanced.FITS:
        result['parameters'] = advanced.validate(method,result)
    if method in plot_signal.OPTIONS:
        plot_signal.validate(method,result)
    return tuple(result.items())


def segments(valid):
    return np.flatnonzero(np.diff(np.r_[False, valid, False])).reshape(-1, 2)


def monotone(x):
    step = np.diff(x)
    if not np.isfinite(step).all() or not (np.all(step > 0) or np.all(step < 0)):
        raise ValueError('X должен строго возрастать или убывать без повторов.')


def regression(op, x, y, valid, out, inputs):
    from scipy.stats import t
    from .plot_analysis import AnalysisSummary

    opt = dict(op.options)
    sigma = None
    raw_weight = inputs.get(opt['aux_id'])
    if raw_weight is not None:
        values = raw_weight[valid]
        if not np.all(np.isfinite(values) & (values > 0)):
            raise ValueError('Веса и σ должны быть конечными и положительными во всех выбранных строках.')
        if opt['weight'] == 'sigma':
            sigma = values
            root = np.min(values) / values
        else:
            root = np.sqrt(values) / np.sqrt(np.max(values))
            if opt['weight'] == 'inverse_variance':
                sigma = 1 / np.sqrt(values)
    else:
        root = np.ones(len(x))
    fixed = opt['intercept']
    center = 0. if fixed is not None else float(np.min(x)*.5 + np.max(x)*.5)
    scale = float(np.max(np.abs(x-center)))
    if not scale or np.any(root == 0):
        raise ValueError('Вырожденный X или чрезмерный диапазон весов.')
    degree = op.degree
    design = np.polynomial.polynomial.polyvander((x-center)/scale, degree)
    if fixed is not None:
        design = design[:, 1:]
    offset = fixed if fixed is not None else 0.
    yscale = max(float(np.max(np.abs(y))), abs(offset)) or 1.
    target = y/yscale - offset/yscale
    weighted = design * root[:, None]
    u, singular, vt = np.linalg.svd(weighted, full_matrices=False)
    p = design.shape[1]
    n = len(x)
    if n < p or singular[-1] <= singular[0]*max(n,p)*np.finfo(float).eps:
        raise ValueError('Вырожденная аппроксимация. Проверьте X, веса и степень.')
    basis = vt.T / singular
    coeff = basis @ (u.T @ (target*root))
    prediction = (design @ coeff + offset/yscale)*yscale
    residual = y - prediction
    out[0][valid], out[1][valid] = prediction, residual
    parameters = np.r_[offset, coeff*yscale] if fixed is not None else coeff*yscale
    poly = np.polynomial.Polynomial(parameters)
    power = poly(np.polynomial.Polynomial([-center/scale, 1/scale])).coef
    condition = float(singular[0]/singular[-1])
    df = n-p
    metrics = {'df': df, 'confidence': opt['confidence'], 'X_min': min(x), 'X_max': max(x)}
    warnings = []
    if condition >= 1e6:
        warnings.append('Плохая обусловленность матрицы МНК.')
    if opt['predict_x'] is not None:
        query = opt['predict_x']
        metrics['Y(X)'] = poly((query-center)/scale)
        if not min(x) <= query <= max(x):
            warnings.append('Прямой прогноз вне диапазона стандартов.')
    if opt['predict_y'] is not None:
        if degree != 1 or not parameters[1]:
            raise ValueError('Обратный прогноз требует линейной модели с ненулевым наклоном.')
        query = (opt['predict_y']-parameters[0])/parameters[1]*scale+center
        metrics['X(Y)'] = query
        if not min(x) <= query <= max(x):
            warnings.append('Обратный прогноз вне диапазона стандартов.')
    sse = np.sum((root * (residual/yscale))**2)
    weights = root**2
    centered = y/yscale - np.average(y/yscale, weights=weights)
    sst = np.sum(weights*centered**2)
    if df:
        # Relative weights normalize the uncertainty scale. Known σ or inverse
        # variance use their supplied noise scale, even for a perfect fit.
        noise = float(np.sqrt(sse/df) * yscale) if sigma is None else float(np.min(sigma))
        factor = float(t.ppf((1+opt['confidence'])/2, df))
        if sigma is not None:
            from scipy.stats import norm
            factor = float(norm.ppf((1+opt['confidence'])/2))
        covariance_factor = basis * noise
        cov = covariance_factor @ covariance_factor.T
        for i in range(p):
            index = i + (fixed is not None)
            metrics[f'SE(t^{index})'] = np.sqrt(cov[i, i])
            for j in range(i, p):
                metrics[f'Cov(t^{index},t^{j+(fixed is not None)})'] = cov[i,j]
        se = np.linalg.norm(design @ covariance_factor, axis=1)
        out[2][valid], out[3][valid] = prediction-factor*se, prediction+factor*se
        # Relative-weight prediction applies the row's own weight to new noise.
        obs = sigma if sigma is not None else noise/root
        pe = np.hypot(se, obs)
        out[4][valid], out[5][valid] = prediction-factor*pe, prediction+factor*pe
    else:
        warnings.append('Нет остаточных степеней свободы. Интервалы оставлены пустыми.')
    return AnalysisSummary(n, tuple(warnings), coefficients=tuple(map(float,power)) if np.isfinite(power).all() else (),
        scaled=tuple(map(float, parameters)), center=center, scale=scale,
        r2=float(1-sse/sst) if sst else None,
        rmse=float(np.sqrt(sse/weights.sum())*yscale), condition=max(1.,condition),
        metrics=metrics)


def areas(x, y):
    dx = np.diff(x)
    a, b = y[:-1], y[1:]
    increments = (a*.5+b*.5)*dx
    absolute = (np.abs(a)*.5+np.abs(b)*.5)*np.abs(dx)
    crossing = (a < 0) & (b > 0) | (a > 0) & (b < 0)
    if np.any(crossing):
        aa, bb = np.abs(a[crossing]), np.abs(b[crossing])
        factor = np.maximum(aa, bb)
        pa, pb = aa/factor, bb/factor
        absolute[crossing] *= (pa**2+pb**2)/(pa+pb)**2
    signed, total = math.fsum(increments), math.fsum(absolute)
    return signed, total, (total*.5+signed*.5*(1 if x[-1]>x[0] else -1)), increments


def calculate_experiment(op, x, y, valid, scope, out, inputs, cancel):
    from .plot_analysis import AnalysisSummary, checkpoint

    opt = dict(op.options)
    method = op.method
    if method=='spectral_axis':
        from .plot_spectroscopy import spectral
        out[0][valid],out[1][valid]=spectral(x[valid],y[valid],opt['source_unit'],opt['target_unit'],opt['ordinate']=='density')
        u=out[1][valid]
        return AnalysisSummary(int(valid.sum()),metrics={'x_min':float(u.min()),'x_max':float(u.max())})
    if method=='anchor_background':
        from .plot_spectroscopy import anchor_baseline
        return anchor_baseline(op,x,y,valid,out,cancel)
    if method == 'wfit':
        return regression(op, x[valid], y[valid], valid, out, inputs)
    if method == 'replicates':
        from scipy.stats import t
        data = np.vstack((y[valid],*(inputs[key][valid] for key in op.inputs[2:])))
        finite = np.isfinite(data)
        n = finite.sum(axis=0)
        scale = np.max(np.where(finite,np.abs(data),0),axis=0)
        scale[scale==0] = 1.
        scaled = np.where(finite,data/scale,0)
        mean = np.divide(scaled.sum(axis=0),n,out=np.full(n.shape,np.nan),where=n>0)
        error = np.where(finite,scaled-mean,0)
        variance = np.divide(np.sum(error**2,axis=0),n-1,out=np.full(n.shape,np.nan),where=n>1)
        sd = np.sqrt(variance)*scale
        sem = sd/np.sqrt(n)
        margin = t.ppf((1+opt['confidence'])/2,n-1)*sem
        mean *= scale
        for column,values in zip(out,(mean,sd,sem,mean-margin,mean+margin,n)):
            column[valid] = np.where(n>0,values,np.nan)
        if not np.any(n):
            raise ValueError('В выбранных строках нет реплик.')
        return AnalysisSummary(int(np.count_nonzero(n)),metrics={
            'N_2plus':int(np.count_nonzero(n>=2)),'confidence':opt['confidence']})
    if method == 'stats':
        from scipy.stats import t
        yi = y[valid]
        scale = float(np.max(np.abs(yi))) or 1.
        z = yi/scale
        n = len(z)
        lo, med, hi = np.quantile(z, [.25,.5,.75])*scale
        mean = float(z.mean()*scale)
        metrics = dict(mean=mean, median=med, Q1=lo, Q3=hi, min=min(yi), max=max(yi))
        if n>1:
            sd = float(np.std(z,ddof=1)*scale)
            sem = sd/math.sqrt(n)
            margin = float(t.ppf((1+opt['confidence'])/2, n-1))*sem
            metrics.update(SD=sd, SEM=sem, CI_low=mean-margin, CI_high=mean+margin,
                           confidence=opt['confidence'])
        out[0][valid] = yi
        return AnalysisSummary(n, metrics=metrics)

    from scipy import interpolate, ndimage, signal
    minimum = {'derivative2':3, 'peaks':3, 'area':2, 'interp':2}.get(method, op.window or 1)
    if method in ('derivative2','peaks','area','interp'):
        monotone(x[valid])
    metrics, signed, absolute, positive = {}, [], [], []
    n = skipped = peaks = samples = 0
    if method == 'interp':
        grid = inputs[opt['aux_id']]
        target = np.flatnonzero(scope & np.isfinite(grid))
        if op.low is not None: target = target[grid[target]>=op.low]
        if op.high is not None: target = target[grid[target]<=op.high]
        target = target[np.argsort(grid[target],kind='stable')]
        sorted_grid = grid[target]
    for lo, hi in segments(valid):
        checkpoint(cancel)
        if hi-lo < minimum:
            skipped += 1
            continue
        xi, yi = x[lo:hi], y[lo:hi]
        n += hi-lo
        if method == 'interp':
            if xi[-1]<xi[0]:
                xi, yi = xi[::-1], yi[::-1]
            start = np.searchsorted(sorted_grid,xi[0])
            end = np.searchsorted(sorted_grid,xi[-1],side='right')
            use = target[start:end]
            if opt['algorithm']=='pchip':
                values = interpolate.PchipInterpolator(xi, yi, extrapolate=False)(grid[use])
            else:
                values = np.interp(grid[use], xi, yi)
            if opt['compare'] != 'value':
                ref = inputs[opt['ref_id']][use]
                if opt['compare']=='ratio':
                    values = np.divide(values, ref, out=np.full_like(values,np.nan),
                                       where=np.isfinite(ref)&(ref!=0))
                else:
                    values -= ref
            out[0][use] = values
        elif method == 'area':
            yi = yi-opt['level']
            xa, ya = (xi,yi) if xi[-1]>xi[0] else (xi[::-1],yi[::-1])
            low = max(float(xa[0]), op.low) if op.low is not None else xa[0]
            high = min(float(xa[-1]), op.high) if op.high is not None else xa[-1]
            if high <= low:
                n -= hi-lo
                continue
            inside = (xa>=low)&(xa<=high)
            xx, yy = xa[inside], ya[inside]
            if opt['boundary']=='interpolate':
                interior = (xa>low)&(xa<high)
                xx = np.r_[low, xa[interior], high]
                yy = np.r_[np.interp(low,xa,ya),ya[interior],np.interp(high,xa,ya)]
            if len(xx)<2:
                n -= hi-lo
                continue
            if xi[-1]<xi[0]:
                xx, yy = xx[::-1], yy[::-1]
            s,a,p,inc = areas(xx,yy)
            signed.append(s);absolute.append(a);positive.append(p)
            matches = np.flatnonzero((xi>=low)&(xi<=high))+lo
            samples += len(matches)
            # N counts original samples needed for the integral, including
            # the brackets used to interpolate between measured points.
            if opt['boundary']=='interpolate':
                first = max(0,np.searchsorted(xa,low,side='right')-1)
                last = min(len(xa)-1,np.searchsorted(xa,high))
                n += last-first+1-(hi-lo)
            else:
                n += len(matches)-(hi-lo)
            xx2, cumulative = (xx,np.r_[0.,np.cumsum(inc)]) if xi[-1]>xi[0] else (
                xx[::-1],np.r_[0.,np.cumsum(inc)][::-1])
            out[0][matches] = np.interp(x[matches],xx2,cumulative)
        elif method == 'median':
            out[0][lo:hi] = ndimage.median_filter(yi,size=op.window,mode=opt['edge'])
        elif method == 'gaussian':
            out[0][lo:hi] = ndimage.gaussian_filter1d(yi,opt['sigma'],radius=op.window//2,mode=opt['edge'])
        elif method == 'derivative2':
            dx = np.diff(xi)
            interior = 2*np.diff(np.diff(yi)/dx)/(dx[1:]+dx[:-1])
            out[0][lo:hi] = np.r_[interior[0],interior,interior[-1]]
        elif method == 'baseline':
            if opt['algorithm']=='constant':
                base = np.full(len(xi),opt['level'])
            else:
                monotone(xi)
                if opt['algorithm']=='line':
                    base = yi[0] + (yi[-1]-yi[0])*(xi-xi[0])/(xi[-1]-xi[0])
                else:
                    count = min(opt['edge_points'], len(xi)//2)
                    if count*2 <= op.degree:
                        raise ValueError('Недостаточно краевых точек для полинома фона.')
                    idx = np.r_[0:count, len(xi)-count:len(xi)]
                    base = np.polynomial.Polynomial.fit(xi[idx],yi[idx],op.degree)(xi)
            out[0][lo:hi],out[1][lo:hi] = yi-base,base
        elif method == 'peaks':
            sign = 1 if opt['polarity']=='maxima' else -1
            indexes, props = signal.find_peaks(sign*yi, prominence=opt['prominence'],
                                               height=opt['height'],distance=opt['distance'])
            widths, heights, left, right = signal.peak_widths(sign*yi,indexes,.5)
            row_x = np.arange(len(xi))
            lxs, rxs = np.interp(left,row_x,xi), np.interp(right,row_x,xi)
            out[0][lo+indexes],out[1][lo+indexes],out[2][lo+indexes] = yi[indexes],props['prominences'],abs(rxs-lxs)
            for index, a, b, h, lx, rx in zip(indexes,left,right,heights,lxs,rxs):
                checkpoint(cancel)
                sub = slice(math.floor(a)+1, math.ceil(b))
                out[3][lo+index] = areas(np.r_[lx,xi[sub],rx],np.r_[0.,sign*yi[sub]-h,0.])[2]
            peaks += len(indexes)

    if not n and not signed:
        raise ValueError('Нет непрерывного сегмента или интервала достаточной длины.')
    if method == 'interp':
        metrics['output_n'] = int(np.isfinite(out[0]).sum())
        if not metrics['output_n']:
            raise ValueError('Целевая сетка не пересекается с пригодными данными.')
    if method == 'peaks': metrics['peaks'] = peaks
    if signed:
        metrics.update(absolute_area=math.fsum(absolute),positive_area=math.fsum(positive),segments=len(signed),samples_in_interval=samples)
    warnings = (f'Пропущено коротких сегментов: {skipped}.',) if skipped else ()
    return AnalysisSummary(int(n),warnings,area=math.fsum(signed) if signed else None,metrics=metrics)
