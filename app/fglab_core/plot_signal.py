"""Uniform-grid spectral and linear signal operations."""
import math
import numpy as np

OPTIONS = {
    'spectrum': (('spectrum_kind','Выход','amplitude',('amplitude','psd')),
                 ('window_kind','Окно','hann',('hann','boxcar','blackman')),
                 ('detrend','Тренд','constant',('none','constant','line'))),
    'filter_signal': (('filter_kind','Фильтр','lowpass',('lowpass','highpass','bandpass','bandstop')),
                      ('cutoff','Частота среза (1 / X)',1.,'number'),
                      ('upper_cutoff','Верхний срез (1 / X)',None,'number'),
                      ('order','Порядок',4,'integer')),
    'correlation': (('ref_id','Опорный сигнал',None,'column'),),
    'convolution': (('ref_id','Ядро на той же сетке',None,'column'),),
}
LABELS = {'spectrum':('Спектр','Частота'),'correlation':('Корреляция','Лаг')}
CHOICES = {'amplitude':'Амплитуда','psd':'Спектральная плотность мощности','hann':'Ханн',
           'boxcar':'Прямоугольное','blackman':'Блэкман','lowpass':'Низких частот',
           'highpass':'Высоких частот','bandpass':'Полосовой','bandstop':'Режекторный'}


def validate(method,opt):
    if method in ('correlation','convolution') and not opt['ref_id']:
        raise ValueError('Выберите опорный столбец.')
    if method=='filter_signal':
        band = opt['filter_kind'] in ('bandpass','bandstop')
        if opt['order']>10 or opt['cutoff']<=0 or band and (
                opt['upper_cutoff'] is None or opt['upper_cutoff']<=opt['cutoff']):
            raise ValueError('Задайте положительные возрастающие срезы и порядок 1–10.')


def calculate(op,x,y,valid,out,inputs,cancel):
    from scipy import signal
    from .plot_analysis import AnalysisSummary,checkpoint

    opt = dict(op.options)
    ref = inputs.get(opt.get('ref_id'))
    rows = np.flatnonzero(valid if ref is None else valid & np.isfinite(ref))
    if len(rows)<4 or np.any(np.diff(rows)!=1):
        raise ValueError('Выберите непрерывный участок из четырёх и более точек.')
    dx = np.diff(x[rows])
    step = float(dx[0])
    if not math.isfinite(step) or step<=0 or not np.allclose(dx,step,rtol=1e-6,atol=0):
        raise ValueError('Требуется равномерная возрастающая сетка X.')
    n,fs = len(rows),1/step
    if not math.isfinite(fs):
        raise ValueError('Недопустимая частота дискретизации.')
    metrics = {'step':step,'sampling_frequency':fs,'Nyquist':fs/2}
    y = y[rows]
    if op.method=='spectrum':
        detrend = False if opt['detrend']=='none' else 'linear' if opt['detrend']=='line' else 'constant'
        win = signal.get_window(opt['window_kind'],n)
        if opt['spectrum_kind']=='psd':
            freq,values = signal.periodogram(y,fs=fs,window=win,detrend=detrend,scaling='density')
        else:
            values = abs(np.fft.rfft(win*(signal.detrend(y,type=detrend) if detrend else y)))/win.sum()
            values[1:(-1 if n%2==0 else None)] *= 2
            freq = np.fft.rfftfreq(n,d=step)
        rows = rows[:len(freq)]
        out[0][rows],out[1][rows] = values,freq
        metrics['bin_width']=fs/n
    elif op.method=='filter_signal':
        cut = (opt['cutoff'],opt['upper_cutoff']) if opt['filter_kind'] in ('bandpass','bandstop') else (opt['cutoff'],)
        if max(cut)>=fs/2:
            raise ValueError('Частота среза должна быть ниже частоты Найквиста.')
        sos = signal.butter(opt['order'],cut if len(cut)>1 else cut[0],btype=opt['filter_kind'],fs=fs,output='sos')
        try:
            out[0][rows] = signal.sosfiltfilt(sos,y)
        except ValueError as error:
            raise ValueError('Сигнал слишком короткий для дополнения краёв фильтра.') from error
    elif op.method=='correlation':
        vectors = []
        for a in (y,ref[rows]):
            scale = float(np.max(np.abs(a)))
            if not scale or np.all(a==a[0]):
                raise ValueError('Корреляция постоянного сигнала не определена.')
            b = a/scale
            b -= b.mean()
            vectors.append(b/np.linalg.norm(b))
        out[0][rows] = signal.correlate(*vectors,mode='same')
        out[1][rows] = signal.correlation_lags(n,n,mode='same')*step
    else:
        out[0][rows] = signal.convolve(y,ref[rows],mode='same')
    checkpoint(cancel)
    if any(not np.isfinite(a[rows]).all() for a in out):
        raise ValueError('Результат выходит за численный диапазон.')
    return AnalysisSummary(n,metrics=metrics)
