"""CrystalExplorer pair model and explicit two-dimensional periodic sums.

Quantum kernels and SCF are supplied by OCC, never a charge/LJ replacement.
All public coordinates are surface Cartesian angstrom, energies kJ/mol.
"""
from dataclasses import dataclass,asdict,field
from pathlib import Path
import math,os
import numpy as np
import gemmi
from .models import InputError,integer_value
from .docking import Pose,build_surface
from .theory import MODELS,calibrated_theory

COMPONENTS=('electrostatic','polarization','dispersion','exchange_repulsion')

@dataclass
class InteractionSettings:
    mode:str='point'
    model:str='Custom'
    engine:str='occ'
    memory_gb:float=2.
    memory_per_core_mb:float=512
    orca_acceleration:str='rijcosx'
    orca_grid:int=2
    solvation_model:str='cpcm'
    charge_method:str='chelpg'
    fft_size:int=64
    max_fft:int=512
    density_grid:str='fine'
    chelpg_step_a:float=.3
    chelpg_overage_a:float=2.8
    functional:str=None
    basis:str=None
    cores:int=2
    periodic:bool=True
    boundary_mode:str='pbc'
    boundary_cells:int=1
    nx:int=10
    ny:int=10
    tolerance_kjmol:float=.5
    max_shell:int=8
    guest_charge:int=0
    guest_multiplicity:int=1
    surface_states:list=None
    reuse_scf:bool=True
    output:str=''
    project_name:str=''
    components:list=field(default_factory=lambda:list(COMPONENTS))
    def validate(self):
        from .interaction_boundary import normalize
        normalize(self)
        # OCC always computes the complete component model.
        self.components=list(COMPONENTS) if self.engine=='occ' else ['electrostatic']
        if self.engine not in ('occ','charges'):raise InputError('Выберите OCC или взаимодействие атомных зарядов.')
        from .task_resources import requested
        resources=requested({'cores':self.cores,'memory_per_core_mb':self.memory_per_core_mb});self.memory_per_core_mb=resources['memory_per_core_mb'];self.memory_gb=resources['memory_gb']
        if self.engine=='charges':
            if self.charge_method not in ('chelpg','mbis','mulliken','lowdin'):raise InputError('Выберите метод атомных зарядов.')
            if self.periodic:
                self.fft_size=integer_value(self.fft_size,'FFT');self.max_fft=integer_value(self.max_fft,'Максимум FFT')
                if self.fft_size not in (64,128,256) or self.max_fft not in (128,256,512,1024) or self.max_fft<2*self.fft_size:raise InputError('FFT: 64/128/256; максимум 128/256/512/1024, не меньше удвоенного начального.')
            if self.density_grid not in ('fine','ultrafine'):raise InputError('Выберите DFT-сетку.')
            for key,lo,hi in [('chelpg_step_a',.1,.6),('chelpg_overage_a',2.,6.)]:
                value=float(getattr(self,key));setattr(self,key,value)
                if not math.isfinite(value) or not lo<=value<=hi:raise InputError('Некорректная CHELPG-сетка.')
        if self.mode not in ('point','scan') or self.model not in MODELS:raise InputError('Выберите режим и модель взаимодействия.')
        for key,label in [('cores','Ядра'),('nx','Точки скана 1'),('ny','Точки скана 2'),('guest_charge','Заряд гостя'),('guest_multiplicity','Мультиплетность гостя')]:
            setattr(self,key,integer_value(getattr(self,key),label))
        if not 1<=self.cores<=max(1,os.cpu_count() or 1):raise InputError(f'Ядра: 1…{os.cpu_count() or 1}.')
        if self.nx<1 or self.ny<1:raise InputError('Число точек скана должно быть положительным.')
        if self.periodic:
            self.max_shell=integer_value(self.max_shell,'Максимальный радиус ячеек')
            if self.max_shell not in (4,8,16,32,64):raise InputError('Максимальный радиус PBC: 4, 8, 16, 32 или 64 ячейки.')
            try:self.tolerance_kjmol=float(self.tolerance_kjmol)
            except (TypeError,ValueError) as error:raise InputError('Допуск PBC должен быть числом.') from error
            if not math.isfinite(self.tolerance_kjmol) or not .0001<=self.tolerance_kjmol<=100:raise InputError('Допуск PBC: 0.0001…100 кДж/моль.')
        for key in ('periodic','reuse_scf'):
            value=getattr(self,key)
            if not isinstance(value,bool):raise InputError(f'{key}: требуется true / false.')
        preset_method,preset_basis,_=MODELS[self.model]
        if self.functional is None:self.functional=preset_method or 'b3lyp'
        if self.basis is None:self.basis=preset_basis or 'def2-tzvp'
        for key in ('functional','basis'):
            value=str(getattr(self,key)).strip().lower()
            if not value or len(value)>100 or any(ord(c)<32 for c in value):raise InputError('Введите функционал и базис.')
            setattr(self,key,value)
        from .catalog import basis_name
        self.basis=basis_name(self.basis)
        # Never silently overwrite a level explicitly entered in a project or
        # CLI document, or apply CE fitting coefficients at another level.
        if not calibrated_theory(self.model,self.functional,self.basis):self.model='Custom'
        self.output=str(Path(self.output or Path.home()/'FGLab Results').expanduser().resolve())
        return self
    @property
    def scales(self):return np.asarray(MODELS[self.model][2])
    def to_dict(self):return asdict(self)

def checked_state(elements,charge,multiplicity,label):
    charge=integer_value(charge,label+', заряд');multiplicity=integer_value(multiplicity,label+', мультиплетность')
    electrons=sum(gemmi.Element(e).atomic_number for e in elements)-charge
    unpaired=multiplicity-1
    if electrons<1 or unpaired<0 or unpaired>electrons or (electrons-unpaired)%2:raise InputError(label+': несовместимые заряд и мультиплетность.')
    return charge,multiplicity

def prepare_geometry(state,settings):
    if state.surface is None or state.molecule is None:raise InputError('Загрузите поверхность и размещаемую молекулу.')
    state.pose.validate();surface=state.surface
    if not surface.species or not surface.instances:
        if not Path(surface.source).is_file():raise InputError('В старой позиции нет независимых молекул. Повторно загрузите CIF поверхности.')
        restored=build_surface(surface.source,surface.face,surface.side,surface.layers,hkl=surface.hkl,termination=surface.termination)
        if restored.elements!=surface.elements or not np.allclose(restored.xyz,surface.xyz,atol=1e-5):raise InputError('CIF изменился. Повторно постройте поверхность.')
        surface.species,surface.instances=restored.species,restored.instances
    from .docking import checked_xyz
    monomers=[]
    states=settings.surface_states
    if states is not None and len(states)!=len(surface.species):raise InputError('Число зарядов поверхности не соответствует независимым молекулам.')
    for i,species in enumerate(surface.species):
        xyz=checked_xyz(species['elements'],species['xyz_a']);xyz-=xyz.mean(axis=0)
        pair=states[i] if states is not None else (species.get('charge',0),species.get('multiplicity',1))
        if not isinstance(pair,(tuple,list)) or len(pair)!=2:raise InputError('Для каждой молекулы нужны заряд и мультиплетность.')
        charge,spin=checked_state(species['elements'],*pair,f'Поверхность, молекула {i+1}')
        monomers.append({'elements':species['elements'],'xyz_a':xyz.tolist(),'name':species.get('name',str(i+1)),'charge':charge,'multiplicity':spin})
    reconstructed=[];elements=[]
    for instance in surface.instances:
        si=integer_value(instance['species'],'Номер независимой молекулы')
        if not 0<=si<len(monomers):raise InputError('Некорректный номер независимой молекулы поверхности.')
        rotation=np.asarray(instance['rotation_columns'],float);center=np.asarray(instance['center_a'],float)
        if rotation.shape!=(3,3) or center.shape!=(3,) or not np.isfinite(center).all() or not np.allclose(rotation.T@rotation,np.eye(3),atol=1e-6):raise InputError('Некорректное преобразование молекулы поверхности.')
        reconstructed.extend(np.asarray(monomers[si]['xyz_a'])@rotation.T+center);elements.extend(monomers[si]['elements'])
    if elements!=surface.elements or np.asarray(reconstructed).shape!=surface.xyz.shape or not np.allclose(reconstructed,surface.xyz,atol=1e-5):raise InputError('Молекулярное разбиение не соответствует геометрии поверхности. Перечитайте CIF.')
    charge,spin=checked_state(state.molecule.elements,settings.guest_charge,settings.guest_multiplicity,'Гость')
    if settings.periodic:
        cell_charge=sum(monomers[i['species']]['charge'] for i in surface.instances)
        if cell_charge or (charge and settings.engine=='occ'):raise InputError(f'Для 2D PBC нужны нейтральный гость и нейтральная ячейка slab (сейчас {charge:+d} и {cell_charge:+d} e). Заряженные системы можно считать без PBC.')
    xyz=state.molecule.xyz-state.molecule.xyz.mean(axis=0)
    monomers.append({'elements':state.molecule.elements,'xyz_a':xyz.tolist(),'name':state.molecule.name,'charge':charge,'multiplicity':spin})
    return monomers

def scan_points(state,settings):
    from .interaction_boundary import scan_lattice
    lattice=scan_lattice(state,settings)
    if settings.mode=='point':
        xy=np.array([state.pose.x_a,state.pose.y_a]);uv=xy@np.linalg.inv(lattice)
        return np.array([[*uv,*xy]])
    from .geometry_memory import require_memory
    require_memory(settings.nx*settings.ny*128,'Сетка сканирования докинга')
    u,v=np.meshgrid(np.arange(settings.nx)/settings.nx,np.arange(settings.ny)/settings.ny,indexing='xy')
    uv=np.column_stack([u.ravel(),v.ravel()]);xy=uv@lattice
    return np.column_stack([uv,xy])

def periodic_xy(xy,lattice):
    uv=np.asarray(xy)@np.linalg.inv(lattice);uv-=np.floor(uv)
    # Avoid floating-point 1-epsilon becoming a different finite shell origin.
    uv[np.isclose(uv,1,atol=1e-10,rtol=0)]=0
    uv[np.isclose(uv,0,atol=1e-10,rtol=0)]=0
    return uv@lattice
