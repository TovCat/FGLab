from dataclasses import dataclass, field, asdict
from pathlib import Path
import math
from numbers import Integral
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    import numpy as np

BOHR = 0.529177210903
HARTREE_V = 27.211386245988
HARTREE_KJMOL = 2625.4996394799
class InputError(ValueError): pass

def integer_value(value,name):
    if isinstance(value,bool):raise InputError(f'{name}: требуется целое число, не флаг.')
    if isinstance(value,Integral):return int(value)
    try:
        numeric=float(value)
        if not math.isfinite(numeric) or not numeric.is_integer():raise ValueError
    except (TypeError,ValueError,OverflowError) as err:
        raise InputError(f'{name}: требуется конечное целое число.') from err
    return int(numeric)

@dataclass
class Species:
    elements: list
    labels: list
    xyz: 'np.ndarray'
    charge: int = 0
    multiplicity: int = 1
    @property
    def formula(self):
        from collections import Counter
        c = Counter(self.elements)
        return ''.join(e+(str(c[e]) if c[e]>1 else '') for e in sorted(c,key=lambda e:(0 if e=='C' else 1 if e=='H' else 2,e)))
@dataclass
class Instance:
    species: int
    xyz: 'np.ndarray'
    rotation: 'np.ndarray'
@dataclass
class Crystal:
    cell: 'np.ndarray'
    species: list
    instances: list
    block: str
    spacegroup: str
    warnings: list = field(default_factory=list)
    disorder_info: dict = field(default_factory=dict)
    symmetry_operations: list = field(default_factory=list)
@dataclass
class Settings:
    project_name: str = ''
    cif: str = ''
    block: str = ''
    output: str = ''
    functional: str = 'B3LYP/G'
    basis: str = 'Def2TZVP'
    cores: int = 2
    memory_gb: float = 2
    memory_per_core_mb: float = 512
    orca_acceleration:str='rijcosx'
    orca_grid:int=2
    solvation_model:str='cpcm'
    surface: str = 'ab'
    h: int = 0
    k: int = 0
    l: int = 1
    side: int = 1
    layers: int = 1
    termination: float = 0
    termination_mode: str = 'auto'
    distance_a: float = 2
    nx: int = 100
    ny: int = 100
    repeats_x: int = 1
    repeats_y: int = 1
    mode: str = 'chelpg'
    fft_size: int = 128
    max_fft: int = 512
    density_dz_a: float = 0.08
    accuracy_v: float = 0.001
    density_grid: str = 'fine'
    chelpg_step_a: float = 0.3
    chelpg_overage_a: float = 2.8
    mbis_d_convergence: float = 1e-8
    cube_step_a: float = 0.15
    cube_overage_a: float = 3.5
    bond_scale: float = 1.18
    molecular_states: list = field(default_factory=list)
    def to_dict(self): return asdict(self)
    def validate(self):
        from .sources import normalize_source,inactive_parameters
        try:self.mode=normalize_source(self.mode)
        except ValueError as error:raise InputError(str(error)) from error
        for k in ('cores','layers','nx','ny','repeats_x','repeats_y','fft_size','max_fft','side','h','k','l'):
            setattr(self,k,integer_value(getattr(self,k),k))
        if not Path(self.cif).is_file(): raise InputError('Выберите существующий CIF.')
        if not self.output: raise InputError('Укажите папку результатов.')
        from .projects import project_name
        self.project_name=project_name(self.cif,self.project_name)
        if self.surface not in ('ab','ac','bc','hkl') or self.side not in (-1,1): raise InputError('Некорректная поверхность.')
        if self.surface=='hkl':
            from .surfaces import normalized_hkl
            self.h,self.k,self.l=normalized_hkl(self.h,self.k,self.l)
        if self.density_grid not in ('fine','ultrafine'): raise InputError('Некорректная DFT-сетка.')
        for k in ('functional','basis'):
            v=getattr(self,k).strip()
            if not v or len(v)>100 or any(ch in v for ch in '\r\n{};'): raise InputError('Некорректный функционал/базис.')
            setattr(self,k,v)
        from .catalog import method_name,basis_name
        self.functional=method_name(self.functional);self.basis=basis_name(self.basis)
        self.orca_grid=integer_value(self.orca_grid,'ORCA DEFGRID')
        from .orca_input import identity
        identity(self)
        if self.termination_mode not in ('auto','manual'):raise InputError('Выберите auto или manual для среза поверхности.')
        from .task_resources import requested
        resource=requested({'cores':self.cores,'memory_per_core_mb':self.memory_per_core_mb});self.memory_per_core_mb=resource['memory_per_core_mb'];self.memory_gb=resource['memory_gb']
        limits={'cores':(1,256),'memory_gb':(.5,float('inf')),'layers':(1,100),'termination':(0,.999999999999),
                'distance_a':(.2,100),'nx':(2,2001),'ny':(2,2001),'repeats_x':(1,20),'repeats_y':(1,20),
                'density_dz_a':(.01,.5),'accuracy_v':(1e-6,1),'chelpg_step_a':(.1,.6),
                'chelpg_overage_a':(2,6),'cube_step_a':(.05,.4),'cube_overage_a':(2,8),'bond_scale':(1.05,1.35)}
        if self.mode=='mbis':limits.update(mbis_d_convergence=(1e-12,1e-4))
        inactive=inactive_parameters(self.mode)
        for k,(lo,hi) in limits.items():
            if k in inactive:continue
            v=getattr(self,k)
            if not math.isfinite(v) or not lo<=v<=hi: raise InputError(f'{k}: диапазон {lo}…{hi}.')
        if self.nx*self.ny>2_000_000: raise InputError('Слишком много точек карты.')
        if self.fft_size not in (64,128,256) or self.max_fft not in (128,256,512,1024) or self.max_fft<2*self.fft_size:
            raise InputError('FFT: начальная 64/128/256, максимальная ≥ удвоенной начальной.')
        return self
