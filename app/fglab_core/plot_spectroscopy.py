"""Spectral-coordinate transforms and backgrounds from measured anchor windows."""
import re
import numpy as np
from scipy.constants import h,c,e
HC=h*c/e*1e9  # eV nm, vacuum wavelength
UNITS={'nm':'нм','eV':'эВ','cm-1':'см⁻¹'}
ALIASES={'nm':'nm','нм':'nm','ev':'eV','эв':'eV','cm-1':'cm-1','см-1':'cm-1',
         'cm^-1':'cm-1','см^-1':'cm-1','cm⁻¹':'cm-1','см⁻¹':'cm-1','1/cm':'cm-1','1/см':'cm-1'}
def unit_key(unit):
    return ALIASES.get(unit.strip().lower().replace('−','-').replace(' ',''))
def spectral(x,y,src,dst,density):
    if np.any(x<=0):raise ValueError('Спектральные координаты должны быть положительными.')
    if src==dst:raise ValueError('Исходная и конечная единицы X совпадают.')
    if src=='nm':nm=x
    elif src=='eV':nm=HC/x
    else:nm=1e7/x
    u={'nm':lambda:nm,'eV':lambda:HC/nm,'cm-1':lambda:1e7/nm}[dst]()
    return (y*(x/u) if density else y),u
def windows(text):
    if not isinstance(text,str) or len(text)>2048:raise ValueError('Слишком длинный список участков фона.')
    pieces=text.strip().split(';')
    if len(pieces)>64:raise ValueError('Допускается до 64 опорных участков.')
    out=[]
    for piece in pieces:
        try:lo,hi=(float(v.strip().replace(',','.')) for v in piece.split('..'))
        except ValueError:raise ValueError('Задайте участки X в виде 410..430; 610..640.') from None
        if not np.isfinite((lo,hi)).all() or lo>=hi:raise ValueError('Нужны конечные возрастающие границы каждого участка.')
        out.append((lo,hi))
    return out
def anchor_baseline(op,x,y,valid,out,cancel):
    from .plot_experiments import segments
    from .plot_analysis import AnalysisSummary,checkpoint
    opt=dict(op.options);anchors=np.zeros(len(x),bool)
    for lo,hi in windows(opt['regions']):anchors|=(x>=lo)&(x<=hi)
    total=used=skipped=0
    for a,b in segments(valid):
        checkpoint(cancel);xx=x[a:b];yy=y[a:b];inside=anchors[a:b]
        knots=xx[inside]; degree=op.degree
        if len(knots)<=degree or np.unique(knots).size<=degree:
            skipped+=1;continue
        poly,diagnosis=np.polynomial.Polynomial.fit(knots,yy[inside],degree,full=True)
        if diagnosis[1]!=degree+1:raise ValueError('Опорные участки не определяют полином выбранной степени.')
        use=(xx>=knots.min())&(xx<=knots.max())
        base=poly(xx[use]);out[0][a:b][use]=yy[use]-base;out[1][a:b][use]=base
        used+=len(knots);total+=int(use.sum())
    if not total:raise ValueError('В непрерывном сегменте недостаточно различных опорных X для такой степени.')
    warnings=[]
    if skipped:warnings.append(f'Сегментов без достаточных опор: {skipped}.')
    if total<valid.sum():warnings.append('Вне опорного диапазона коррекция не вычислена.')
    return AnalysisSummary(total,metrics={'anchor_points':used},warnings=tuple(warnings))
