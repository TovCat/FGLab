"""Versioned, non-destructive numerical operations on Worksheet XY columns."""
from dataclasses import dataclass, field
import math

import numpy as np

from .plot_experiments import LABELS, OPTIONS, calculate_experiment, settings as method_settings
from . import plot_fit_advanced as advanced, plot_signal
from .plot_workbook import MAX_ROWS, new_id, valid_id

METHODS = {
    'moving_average': 'Скользящее среднее',
    'savgol': 'Савицкий — Голей',
    'derivative': 'Первая производная',
    'integral': 'Интеграл трапециями',
    'fit': 'Аппроксимация МНК',
    'wfit': 'Взвешенная аппроксимация и калибровка',
    'area': 'Площадь с фоном',
    'interp': 'Ресэмплинг и сравнение',
    'median': 'Медианное сглаживание',
    'gaussian': 'Гауссово сглаживание',
    'derivative2': 'Вторая производная',
    'baseline': 'Коррекция фона',
    'peaks': 'Поиск пиков',
    'stats': 'Описательная статистика',
    'replicates': 'Среднее и разброс реплик',
    'nonlinear': 'Нелинейная подгонка',
    'bands': 'Разложение перекрывающихся полос',
    'joint': 'Совместная подгонка серий',
    'spectrum': 'FFT / спектральная плотность',
    'filter_signal': 'Фильтрация Баттерворта',
    'correlation': 'Взаимная корреляция',
    'convolution': 'Дискретная свёртка',
    'spectral_axis':'Перевод спектральной оси',
    'anchor_background':'Фон по опорным участкам',
}
SMOOTHING = ('moving_average', 'savgol', 'median', 'gaussian')
REGRESSION = ('fit', 'wfit')
NONLINEAR = advanced.FITS
GENERATED_AXES = (*plot_signal.LABELS,'spectral_axis')
POLYNOMIAL = (*REGRESSION, 'baseline','anchor_background')


def method_version(method):
    if method in (*NONLINEAR,'convolution'):
        return 4
    if method in plot_signal.OPTIONS:
        return 3
    return 2 if method in OPTIONS else 1


def output_labels(method, options=()):
    if method in NONLINEAR:
        return advanced.labels(method,dict(options))
    return LABELS.get(method, ('Y_fit', 'Residual') if method == 'fit' else (METHODS[method],))
MAX_WINDOW = 1001
MAX_SG_DEGREE = 20
MAX_OPERATIONS = 1024
CACHE_RTOL = 5e-11


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


@dataclass(frozen=True)
class AnalysisSummary:
    n: int
    warnings: tuple = ()
    area: float | None = None
    coefficients: tuple = ()
    scaled: tuple = ()
    center: float | None = None
    scale: float | None = None
    r2: float | None = None
    rmse: float | None = None
    condition: float | None = None
    metrics: tuple = ()

    def __post_init__(self):
        if type(self.n) is not int or not 1 <= self.n <= MAX_ROWS:
            raise ValueError('Некорректное число точек анализа.')
        if (not isinstance(self.warnings, (tuple, list)) or len(self.warnings) > 8 or
                any(not isinstance(w, str) or len(w) > 400 for w in self.warnings)):
            raise ValueError('Некорректные предупреждения анализа.')
        object.__setattr__(self, 'warnings', tuple(self.warnings))
        pairs = tuple(self.metrics.items()) if isinstance(self.metrics, dict) else tuple(self.metrics)
        if len(pairs) > 320 or any(not isinstance(k, str) or len(k) > 48 or
                                  isinstance(v, bool) or not isinstance(v, (int, float, np.number)) or
                                  not math.isfinite(float(v)) for k,v in pairs) or len(dict(pairs)) != len(pairs):
            raise ValueError('Некорректные расширенные метрики анализа.')
        object.__setattr__(self, 'metrics', tuple((k,float(v)) for k,v in pairs))
        for key in ('coefficients', 'scaled'):
            values = getattr(self, key)
            if not isinstance(values, (list, tuple)) or len(values) > 4 or not all(map(finite, values)):
                raise ValueError('Некорректные коэффициенты.')
            object.__setattr__(self, key, tuple(values))
        if any(value is not None and not finite(value) for value in
               (self.area, self.center, self.scale, self.r2, self.rmse, self.condition)):
            raise ValueError('Некорректные метрики анализа.')
        if ((self.scale is not None and self.scale <= 0) or (self.rmse is not None and self.rmse < 0)
                or (self.condition is not None and self.condition < 1) or
                (self.r2 is not None and self.r2 > 1 + 1e-12)):
            raise ValueError('Метрики анализа вне допустимых границ.')


@dataclass(frozen=True)
class AnalysisOperation:
    method: str
    sheet_id: str
    x_id: str
    y_id: str
    outputs: tuple
    id: str = field(default_factory=new_id)
    version: int = 1
    low: float | None = None
    high: float | None = None
    window: int | None = None
    degree: int | None = None
    missing: str = 'segments'
    units: tuple = ('', '')
    summary: AnalysisSummary | None = None
    start: int | None = None
    stop: int | None = None
    options: tuple = ()

    def __post_init__(self):
        if not isinstance(self.method, str) or self.method not in METHODS or type(self.version) is not int or self.version not in ({3,4} if self.method in (*NONLINEAR,'convolution') else {method_version(self.method)}):
            raise ValueError('Неизвестный алгоритм или версия анализа.')
        object.__setattr__(self, 'options', method_settings(self.method, self.options))
        if (not isinstance(self.outputs, (list, tuple)) or len(self.outputs) != len(output_labels(self.method,self.options))
                or not all(valid_id(k) for k in (self.id, self.sheet_id, self.x_id, self.y_id, *self.outputs))
                or len(set((self.x_id, self.y_id, *self.outputs))) != 2 + len(self.outputs)):
            raise ValueError('Некорректные UUID входов или выходов анализа.')
        object.__setattr__(self, 'outputs', tuple(self.outputs))
        if self.method in ('replicates','joint') and len(set(self.inputs)) != len(self.inputs):
            raise ValueError('X и столбцы реплик должны различаться.')
        if set(self.outputs) & set(self.inputs):
            raise ValueError('Выход анализа совпадает с входом.')
        if self.missing != 'segments' or any(v is not None and not finite(v) for v in (self.low, self.high)):
            raise ValueError('Некорректный диапазон или политика пропусков.')
        if self.low is not None and self.high is not None and self.low > self.high:
            raise ValueError('Нижняя граница X должна быть меньше или равна верхней.')
        if (any(v is not None and (type(v) is not int or not 0 <= v <= MAX_ROWS)
                for v in (self.start, self.stop)) or
                (self.stop is not None and self.stop <= (self.start or 0))):
            raise ValueError('Некорректный диапазон строк анализа.')
        if self.method in SMOOTHING:
            if type(self.window) is not int or not 3 <= self.window <= MAX_WINDOW or not self.window % 2:
                raise ValueError(f'Окно должно быть нечётным числом от 3 до {MAX_WINDOW}.')
        elif self.window is not None:
            raise ValueError('Для выбранного метода окно не используется.')
        if self.method == 'savgol':
            if type(self.degree) is not int or not 0 <= self.degree < self.window or self.degree > MAX_SG_DEGREE:
                raise ValueError(f'Степень SG должна быть 0–{MAX_SG_DEGREE} и меньше окна.')
        elif self.method in POLYNOMIAL:
            if type(self.degree) is not int or not 1 <= self.degree <= 3:
                raise ValueError('Степень МНК должна быть от 1 до 3.')
        elif self.degree is not None:
            raise ValueError('Для выбранного метода степень не используется.')
        if not isinstance(self.units, (tuple, list)) or len(self.units) not in ((2,3) if self.method=='convolution' and self.version>=4 else (2,)) or any(
                not isinstance(unit, str) or len(unit) > 1024 for unit in self.units):
            raise ValueError('Некорректные единицы анализа.')
        object.__setattr__(self, 'units', tuple(self.units))
        if isinstance(self.summary, dict):
            object.__setattr__(self, 'summary', AnalysisSummary(**self.summary))
        if self.summary is not None and not isinstance(self.summary, AnalysisSummary):
            raise ValueError('Некорректный результат анализа.')

    @property
    def status(self):
        return 'pending' if self.summary is None else 'warning' if self.summary.warnings else 'ok'

    @property
    def inputs(self):
        return (self.x_id, self.y_id, *(value for key,value in self.options if key.endswith('_id') and value))

    @property
    def output_x(self):
        if self.method in GENERATED_AXES:
            return self.outputs[1]
        return dict(self.options)['aux_id'] if self.method == 'interp' else self.x_id

    def validate_units(self, columns):
        if self.method=='spectral_axis':
            from .plot_spectroscopy import unit_key
            unit=columns[self.x_id].units
            if unit and unit_key(unit)!=dict(self.options)['source_unit']:
                raise ValueError('Исходная единица не совпадает с единицей столбца X.')
        opt = dict(self.options)
        if self.method=='joint' and any(columns[opt[k]].units!=columns[self.y_id].units
                for k in ('ref_id','third_id') if opt[k]):
            raise ValueError('Единицы совместно подгоняемых серий различаются.')
        if self.method=='replicates' and any(columns[k].units!=columns[self.y_id].units for k in self.inputs[2:]):
            raise ValueError('Единицы столбцов реплик различаются.')
        if self.method=='interp':
            opt = dict(self.options)
            if columns[self.x_id].units!=columns[opt['aux_id']].units:
                raise ValueError('Единицы исходной и целевой сеток X различаются.')
            if opt['compare']!='value' and columns[self.y_id].units!=columns[opt['ref_id']].units:
                raise ValueError('Единицы сравниваемых столбцов Y различаются.')

    def source_units(self,columns):
        keys=(self.x_id,self.y_id)
        if self.method=='convolution' and self.version>=4:
            keys+= (dict(self.options)['ref_id'],)
        return tuple(columns[key].units for key in keys)

    def output_units(self, index=0):
        x, y = self.units[:2]
        if self.method=='spectral_axis':
            from .plot_spectroscopy import UNITS
            opts=dict(self.options);src,dst=(UNITS[opts[k]] for k in ('source_unit','target_unit'))
            if index==1:return dst
            return (y+'·'+src+'/'+dst if y else '') if opts['ordinate']=='density' else y
        if self.method=='spectrum':
            if index==1:
                return f'1/{x}' if x else ''
            if dict(self.options)['spectrum_kind']=='psd':
                return f'{y}²·{x}' if x and y else ''
        if self.method=='correlation':
            return x if index==1 else '1'
        if self.method=='convolution':
            return '·'.join(self.units[1:]) if self.version>=4 and len(self.units)==3 and all(self.units[1:]) else ''
        if self.method == 'derivative':
            return f'{y}/{x}' if x and y else ''
        if self.method == 'derivative2':
            return f'{y}/{x}²' if x and y else ''
        if self.method == 'interp' and dict(self.options)['compare']=='ratio':
            return '1'
        if self.method == 'replicates' and index == 5:
            return '1'
        if self.method == 'peaks':
            if index==2: return x
            if index==3: return f'{y}·{x}' if x and y else ''
        if self.method in ('integral','area'):
            return f'{y}·{x}' if x and y else ''
        return y

    def settings(self):
        return self.method, self.x_id, self.y_id, self.low, self.high, self.window, self.degree, self.start, self.stop, self.version, self.options


def checkpoint(cancel):
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Анализ отменён.')


def cache_close(a, b, *, scale=None):
    a, b = np.asarray(a), np.asarray(b)
    if a.shape != b.shape or not np.array_equal(np.isnan(a), np.isnan(b)):
        return False
    if scale is None:
        scale = float(np.max(np.abs(b[np.isfinite(b)]), initial=0))
    return bool(np.allclose(a, b, rtol=CACHE_RTOL, atol=5e-13 * scale, equal_nan=True))


def same_summary(old, new, y_scale, *, legacy_fit=False):
    def close(a,b,scale=None):
        if legacy_fit:return bool(np.allclose(a,b,rtol=1e-7,atol=1e-12*(scale if scale is not None else 1)))
        return cache_close(a,b,scale=scale)
    if old is None or old.n != new.n or old.warnings != new.warnings:
        return False
    if tuple(dict(old.metrics)) != tuple(dict(new.metrics)) or any(
            not close(a,b) for (_,a),(_,b) in zip(old.metrics,new.metrics)):
        return False
    for key in ('area', 'coefficients', 'scaled', 'center', 'scale', 'r2', 'rmse', 'condition'):
        a, b = getattr(old, key), getattr(new, key)
        if a is None or b is None:
            if a is not b:
                return False
        elif not close(a, b, scale=y_scale if key == 'rmse' else 1 if key == 'r2' else None):
            return False
    return True


def calculate(operation, x, y, cancel=None, *, excluded=(), auxiliary=None):
    """Return row-aligned arrays and summary; all intervals are closed, sampled ROIs."""
    checkpoint(cancel)
    x, y = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    if x.ndim != 1 or x.shape != y.shape or len(x) > MAX_ROWS or np.isinf(x).any() or np.isinf(y).any():
        raise ValueError('X и Y должны быть одномерными рядами равной длины без Inf.')
    scope = np.ones(len(x),dtype=bool)
    if operation.start is not None:scope[:operation.start] = False
    if operation.stop is not None:scope[operation.stop:] = False
    if len(excluded):scope[excluded] = False
    valid = np.isfinite(x) & scope
    if operation.method not in ('replicates','joint'):
        valid &= np.isfinite(y)
    if operation.method not in ('area','interp'):
        if operation.low is not None:valid &= x >= operation.low
        if operation.high is not None:valid &= x <= operation.high
    count = int(valid.sum())
    if not count:
        raise ValueError('В диапазоне X нет допустимых пар X/Y.')
    outputs = tuple(np.full(x.shape, np.nan) for _ in operation.outputs)
    if operation.method == 'fit':
        summary = fit(operation.degree, x[valid], y[valid], outputs, valid, cancel)
    elif operation.version >= 2:
        auxiliary = {} if auxiliary is None else auxiliary
        if any(key not in auxiliary or np.shape(auxiliary[key]) != x.shape for key in operation.inputs[2:]):
            raise ValueError('Отсутствует дополнительный числовой столбец анализа.')
        try:
            with np.errstate(over='ignore',invalid='ignore',divide='ignore'):
                if operation.method in NONLINEAR:
                    summary = advanced.calculate(operation,x,y,valid,outputs,auxiliary,cancel)
                elif operation.method in plot_signal.OPTIONS:
                    summary = plot_signal.calculate(operation,x,y,valid,outputs,auxiliary,cancel)
                else:
                    summary = calculate_experiment(operation,x,y,valid,scope,outputs,auxiliary,cancel)
        except (OverflowError, FloatingPointError, np.linalg.LinAlgError) as exc:
            raise ValueError('Численно неустойчивый результат. Проверьте масштаб данных.') from exc
    else:
        summary = segmented(operation, x, y, valid, outputs[0], cancel)
    checkpoint(cancel)
    if any(np.isinf(a).any() for a in outputs):
        raise ValueError('Переполнение при вычислении. Проверьте масштаб X и Y.')
    for array in outputs:
        array.setflags(write=False)
    return outputs, summary


def segmented(op, x, y, valid, out, cancel):
    minimum = op.window if op.method in SMOOTHING else 2
    if op.method in ('derivative', 'integral', 'savgol'):
        with np.errstate(over='ignore', invalid='ignore'):
            step = np.diff(x[valid])
        if not np.isfinite(step).all() or not (np.all(step > 0) or np.all(step < 0)):
            raise ValueError('X должен строго возрастать или убывать без повторов. Подготовьте упорядоченный набор.')
    boundaries = np.flatnonzero(np.diff(np.r_[False, valid, False]))
    count = skipped = segments = 0
    reference = None
    segment_areas = []
    for lo, hi in boundaries.reshape(-1, 2):
        checkpoint(cancel)
        if hi - lo < minimum:
            skipped += 1
            continue
        xi, yi = x[lo:hi], y[lo:hi]
        with np.errstate(over='ignore', invalid='ignore', divide='ignore'):
            if op.method == 'moving_average':
                padded = np.pad(yi, op.window // 2, mode='reflect')
                result = np.convolve(padded, np.full(op.window, 1 / op.window), mode='valid')
            elif op.method == 'savgol':
                from scipy.signal import savgol_coeffs, savgol_filter
                spacing = np.diff(xi)
                if reference is None:
                    reference = float(np.median(spacing))
                    # High-degree/long-window combinations can lose rank in SciPy's
                    # unscaled Vandermonde system. Check polynomial reproduction.
                    weights = savgol_coeffs(op.window, op.degree)
                    basis = np.polynomial.polynomial.polyvander(np.linspace(-1, 1, op.window), op.degree)
                    expected = np.zeros(op.degree + 1)
                    expected[0] = 1
                    if not np.allclose(weights @ basis, expected, rtol=0, atol=1e-7):
                        raise ValueError('Окно и степень SG численно неустойчивы. Уменьшите степень или окно.')
                if not np.allclose(spacing, reference, rtol=1e-6, atol=0):
                    raise ValueError('Савицкий — Голей требует равномерной сетки X. Подготовьте равномерную сетку отдельно.')
                result = savgol_filter(yi, op.window, op.degree, mode='interp')
            elif op.method == 'derivative':
                result = np.gradient(yi, xi, edge_order=2 if len(xi) >= 3 else 1)
            else:
                increments = (yi[:-1] * .5 + yi[1:] * .5) * np.diff(xi)
                result = np.r_[0., np.cumsum(increments)]
                segment_areas.append(float(result[-1]))
        if not np.isfinite(result).all():
            raise ValueError('Численно неустойчивый результат. Проверьте масштаб X и Y.')
        out[lo:hi] = result
        count += int(hi - lo)
        segments += 1
    if not count:
        raise ValueError(f'Нужен хотя бы один непрерывный сегмент из {minimum} точек.')
    warnings = []
    if skipped:
        warnings.append(f'Короткие сегменты оставлены пустыми: {skipped}.')
    if segments > 1:
        warnings.append(f'Обработаны отдельные сегменты: {segments}.')
    try:
        area = math.fsum(segment_areas) if segment_areas else None
    except OverflowError as exc:
        raise ValueError('Переполнение при суммировании площадей.') from exc
    return AnalysisSummary(count, tuple(warnings), area=area)


def fit(degree, x, y, outputs, valid, cancel):
    n = len(x)
    if n < degree + 1:
        raise ValueError(f'Для степени {degree} нужно не менее {degree + 1} точек.')
    center = float(np.min(x) * .5 + np.max(x) * .5)
    scale = float(np.max(np.abs(x - center)))
    if not scale:
        raise ValueError('Матрица МНК вырождена: все X одинаковы.')
    t = (x - center) / scale
    design = np.polynomial.polynomial.polyvander(t, degree)
    y_scale = float(np.max(np.abs(y))) or 1.
    scaled_y = y / y_scale
    constant = bool(np.all(y == y[0]))
    try:
        coefficients, _, rank, singular = np.linalg.lstsq(design, scaled_y, rcond=None)
    except np.linalg.LinAlgError as exc:
        raise ValueError('Не удалось решить задачу МНК.') from exc
    checkpoint(cancel)
    if rank != degree + 1:
        raise ValueError('Матрица МНК вырождена: недостаточно независимых X.')
    if constant:
        coefficients[:] = 0
        coefficients[0] = scaled_y[0]
    fitted_scaled = design @ coefficients
    error = scaled_y - fitted_scaled
    condition = float(singular[0] / singular[-1])
    warnings = []
    if condition >= 1e6:
        warnings.append('Плохая обусловленность матрицы МНК.')
    if constant:
        warnings.append('R² не определён для постоянного Y.')
    if n == degree + 1:
        warnings.append('Число точек равно числу коэффициентов.')
    sst = float(np.sum((scaled_y - scaled_y.mean())**2))
    with np.errstate(over='ignore', invalid='ignore', divide='ignore'):
        fitted = fitted_scaled * y_scale
        residual = y - fitted
        coeff = coefficients * y_scale
        polynomial = np.polynomial.Polynomial(coeff, domain=[-1, 1])
        raw = polynomial(np.polynomial.Polynomial([-center / scale, 1 / scale])).coef
        raw = np.pad(raw, (0, degree + 1 - len(raw)))
    if not all(np.isfinite(a).all() for a in (fitted, residual, coeff)):
        raise ValueError('Переполнение при аппроксимации.')
    if not np.isfinite(raw).all():
        warnings.append('Коэффициенты в исходном X выходят за пределы float64. Используйте масштабированную форму.')
        raw = ()
    elif condition >= 1e6 or abs(center / scale) >= 1e4:
        warnings.append('Для вычисления Y_fit используйте масштабированную форму.')
    outputs[0][valid] = fitted
    outputs[1][valid] = residual
    return AnalysisSummary(n, tuple(warnings), coefficients=tuple(map(float, raw)),
                           scaled=tuple(map(float, coeff)), center=center, scale=scale,
                           r2=None if constant or not sst else 1 - float(np.sum(error**2)) / sst,
                           rmse=float(np.sqrt(np.mean(error**2))) * y_scale, condition=condition)
