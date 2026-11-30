"""Decadic molar absorption, Gaussian FWHM in eV, coordinate-only X changes."""
import numpy as np
from scipy.constants import Avogadro,h,e,epsilon_0,m_e,c
from .models import InputError
from .spectra import EV_CM,EV_NM

# n=1, L mol^-1 cm^-1, per oscillator-strength density in eV.
# Equivalent to ORCA prefactor_opa after f=(2/3)*E_au*|mu_au|^2.
MOLAR_EV=10*Avogadro*h*e/(4*epsilon_0*m_e*c*np.log(10))


def coordinates(x,source,target):
    x=np.asarray(x,float)
    if source not in ('eV','cm⁻¹','nm') or target not in ('eV','cm⁻¹','nm'):raise InputError('Ось X: эВ, см⁻¹ или нм.')
    if np.any(x<=0) or not np.isfinite(x).all():raise InputError('Для смены размерности X нужны положительные пределы.')
    energy=x if source=='eV' else x/EV_CM if source=='cm⁻¹' else EV_NM/x
    return energy if target=='eV' else energy*EV_CM if target=='cm⁻¹' else EV_NM/energy


def curve(states,width=.15,unit='eV',normalized=False):
    width=float(width)
    if not np.isfinite(width) or not .001<=width<=2:raise InputError('FWHM: 0.001…2 эВ.')
    if not states:raise InputError('Нет возбуждённых состояний.')
    energies=np.array([s['energy_ev'] for s in states],float);strength=np.array([s['oscillator_strength'] if s['spin'] in ('singlet','soc') or s.get('printed_oscillator_strength') else 0. for s in states],float)
    if not np.isfinite(energies).all() or np.any(energies<=0) or not np.isfinite(strength).all() or np.any(strength<0):raise InputError('Некорректные энергии или силы осциллятора.')
    sigma=width/(2*np.sqrt(2*np.log(2)));low=max(1e-9,float(energies.min()-8*sigma));high=float(energies.max()+8*sigma)
    # Local sampling keeps narrow peaks resolved across a broad spectral range.
    points=[np.linspace(low,high,6000)]
    points.extend(np.linspace(max(low,p-8*sigma),min(high,p+8*sigma),257) for p,f in zip(energies,strength) if f>0)
    energy=np.unique(np.concatenate(points));intensity=np.zeros_like(energy)
    for pole,f in zip(energies,strength):
        if f:intensity+=MOLAR_EV*f*(energy/pole)*np.exp(-.5*((energy-pole)/sigma)**2)/(sigma*np.sqrt(2*np.pi))
    if normalized:
        maximum=float(intensity.max())
        if maximum>0:intensity/=maximum
    x=coordinates(energy,'eV',unit);order=np.argsort(x)
    return x[order],intensity[order]
