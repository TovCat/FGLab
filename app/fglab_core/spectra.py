"""Coordinate-aware spectral curves; conserve integrated intensity on conversion."""
import numpy as np
from .models import InputError
EV_CM=8065.54393734921
EV_NM=1239.841984332

def convert_axis(x,y,source,target):
    x=np.asarray(x,float);y=np.asarray(y,float)
    if source==target:return x,y
    if source not in ('eV','nm','cm⁻¹') or target not in ('eV','nm','cm⁻¹'):raise InputError('Ось X: eV, nm или cm⁻¹.')
    mask=x>0;x=x[mask];y=y[mask]
    if source=='eV':energy=x;density=y
    elif source=='cm⁻¹':energy=x/EV_CM;density=y*EV_CM
    else:energy=EV_NM/x;density=y*EV_NM/energy**2
    if target=='eV':new=energy;values=density
    elif target=='cm⁻¹':new=energy*EV_CM;values=density/EV_CM
    else:new=EV_NM/energy;values=density*energy**2/EV_NM
    order=np.argsort(new);return new[order],values[order]

def ir_curve(frequencies,intensities,width=15.):
    f=np.asarray(frequencies,float);a=np.asarray(intensities,float);width=float(width)
    if f.shape!=a.shape or not np.isfinite(f).all() or not np.isfinite(a).all() or not .1<=width<=500:raise InputError('Неверные частоты, интенсивности или FWHM ИК (0.1…500 см⁻¹).')
    keep=f>0;f=f[keep];a=a[keep]
    if not len(f):raise InputError('Нет положительных частот для ИК-спектра.')
    x=np.linspace(max(.1,float(f.min())-8*width),float(f.max())+8*width,8000);y=np.zeros_like(x);sigma=width/2.354820045
    for frequency,area in zip(f,a):y+=area*np.exp(-.5*((x-frequency)/sigma)**2)/(sigma*np.sqrt(2*np.pi))
    return x,y

def limits(axis,xmin='',xmax='',ymin='',ymax='',invert_x=False,invert_y=False):
    for setter,low,high in ((axis.set_xlim,xmin,xmax),(axis.set_ylim,ymin,ymax)):
        if low.strip() or high.strip():
            a=float(low) if low.strip() else None;b=float(high) if high.strip() else None
            if any(v is not None and not np.isfinite(v) for v in (a,b)) or a is not None and b is not None and a>=b:raise InputError('Пределы осей должны быть конечными и возрастать.')
            setter(a,b)
    if invert_x:axis.invert_xaxis()
    if invert_y:axis.invert_yaxis()
