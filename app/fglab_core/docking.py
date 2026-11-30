"""Surface geometry, independent molecular species and rigid poses."""
from dataclasses import dataclass,field,asdict
from pathlib import Path
import numpy as np
import gemmi
from scipy.spatial import cKDTree
from .models import Settings,InputError,integer_value,BOHR
from .crystal import read_crystal
from .electrostatics import make_slab

MAX_SCENE_ATOMS=50000

def checked_xyz(elements,xyz):
    xyz=np.asarray(xyz,dtype=float)
    if not elements or len(elements)>MAX_SCENE_ATOMS or xyz.shape!=(len(elements),3) or not np.isfinite(xyz).all():
        raise InputError('Геометрия должна содержать атомы и конечные координаты X/Y/Z.')
    if any(gemmi.Element(e).atomic_number<1 for e in elements):raise InputError('Неизвестный химический элемент в геометрии.')
    return xyz

def find_bonds(elements,xyz,scale=1.18):
    radii=np.array([gemmi.Element(e).covalent_r for e in elements])
    pairs=np.array(sorted(cKDTree(xyz).query_pairs(2*max(radii)*scale)),dtype=int).reshape(-1,2)
    if not len(pairs):return pairs
    distance=np.linalg.norm(xyz[pairs[:,0]]-xyz[pairs[:,1]],axis=1)
    return pairs[(distance>.25)&(distance<=scale*(radii[pairs[:,0]]+radii[pairs[:,1]]))]

@dataclass
class Molecule:
    elements:list
    xyz:np.ndarray
    name:str='Молекула'
    source:str=''
    warnings:list=field(default_factory=list)
    disorder_info:dict=field(default_factory=dict)
    graph:dict=field(default_factory=dict)
    def __post_init__(self):self.xyz=checked_xyz(self.elements,self.xyz)
    def to_dict(self):return {'elements':self.elements,'xyz_a':self.xyz.tolist(),'name':self.name,'source':self.source,
                             'warnings':self.warnings,'cif_disorder':self.disorder_info,'chemical_graph':self.graph}
    @classmethod
    def from_dict(cls,data):return cls(list(data['elements']),data['xyz_a'],data.get('name','Молекула'),data.get('source',''),
                                     data.get('warnings',[]),data.get('cif_disorder',{}),data.get('chemical_graph',{}))

def load_molecules(filename):
    from .molecule_io import load_molecules as read_molecules
    return read_molecules(filename)

@dataclass
class SurfaceGeometry:
    elements:list
    xyz:np.ndarray
    bonds:np.ndarray
    lattice:np.ndarray
    frame:np.ndarray
    origin:np.ndarray
    source:str=''
    face:str='ab'
    side:int=1
    layers:int=1
    species:list=field(default_factory=list)
    instances:list=field(default_factory=list)
    hkl:list=field(default_factory=lambda:[0,0,1])
    termination:float=0
    cut_plane_z_a:float=0
    surface_info:dict=field(default_factory=dict)
    def __post_init__(self):
        self.xyz=checked_xyz(self.elements,self.xyz)
        self.lattice=np.asarray(self.lattice,float);self.frame=np.asarray(self.frame,float);self.origin=np.asarray(self.origin,float)
        if self.lattice.shape!=(2,2) or not np.isfinite(self.lattice).all() or abs(np.linalg.det(self.lattice))<1e-8:
            raise InputError('Некорректная ячейка поверхности.')
        if self.frame.shape!=(3,3) or not np.allclose(self.frame.T@self.frame,np.eye(3),atol=1e-7) or np.linalg.det(self.frame)<.99:
            raise InputError('Некорректная декартова система координат поверхности.')
        if self.origin.shape!=(3,) or not np.isfinite(self.origin).all():raise InputError('Некорректное начало координат поверхности.')
        if not np.isfinite(self.cut_plane_z_a):raise InputError('Некорректная плоскость среза.')
        self.bonds=np.asarray(self.bonds,int).reshape(-1,2)
        if len(self.bonds) and (self.bonds.min()<0 or self.bonds.max()>=len(self.xyz)):raise InputError('Некорректные связи поверхности.')
    def check_tile_size(self,repeats_1,repeats_2):
        m=integer_value(repeats_1,'Повторы поверхности 1');n=integer_value(repeats_2,'Повторы поверхности 2')
        if m<1 or n<1 or len(self.xyz)*m*n>MAX_SCENE_ATOMS:raise InputError('Предпросмотр: не более 50000 атомов; уменьшите число повторов или слоёв.')
        return m,n
    def tiled(self,repeats_1=3,repeats_2=3):
        m,n=self.check_tile_size(repeats_1,repeats_2)
        shifts=np.array([i*self.lattice[0]+j*self.lattice[1] for i in range(m) for j in range(n)])
        xyz=(self.xyz[None,:,:]+np.column_stack([shifts,np.zeros(len(shifts))])[:,None,:]).reshape(-1,3)
        bonds=np.concatenate([self.bonds+i*len(self.xyz) for i in range(m*n)]) if len(self.bonds) else np.empty((0,2),int)
        return self.elements*(m*n),xyz,bonds
    def to_dict(self):
        return {'elements':self.elements,'xyz_a':self.xyz.tolist(),'bonds':self.bonds.tolist(),'lattice_a':self.lattice.tolist(),
                'frame_columns':self.frame.tolist(),'origin_lab_a':self.origin.tolist(),'source':self.source,
                'face':self.face,'side':self.side,'layers':self.layers,
                'species':self.species,'instances':self.instances,'hkl':self.hkl,'termination':self.termination,
                'cut_plane_z_a':self.cut_plane_z_a,'surface_info':self.surface_info}
    @classmethod
    def from_dict(cls,d):
        return cls(d['elements'],d['xyz_a'],d['bonds'],d['lattice_a'],d['frame_columns'],d['origin_lab_a'],
                   d.get('source',''),d.get('face','ab'),d.get('side',1),d.get('layers',1),d.get('species',[]),d.get('instances',[]),
                   d.get('hkl',[0,0,1]),d.get('termination',0),d.get('cut_plane_z_a',0),d.get('surface_info',{}))

def build_surface(filename,face='ab',side=1,layers=1,bond_scale=1.18,block='',hkl=(0,0,1),termination=0,termination_mode='auto',*,crystal=None):
    layers=integer_value(layers,'Слои');side=integer_value(side,'Сторона')
    if face not in ('ab','ac','bc','hkl') or side not in (-1,1) or not 1<=layers<=100:raise InputError('Проверьте поверхность, сторону и число слоёв.')
    try:termination=float(termination)
    except (TypeError,ValueError) as error:raise InputError('Сдвиг среза должен быть числом.') from error
    if not np.isfinite(termination) or not 0<=termination<1:raise InputError('Сдвиг среза: 0 ≤ t < 1.')
    if crystal is None:crystal=read_crystal(filename,block,bond_scale)
    atom_count=sum(len(crystal.species[i.species].elements) for i in crystal.instances)*layers
    if atom_count>MAX_SCENE_ATOMS:raise InputError('Слишком много атомов поверхности для предпросмотра.')
    settings=Settings(surface=face,side=side,layers=layers,nx=2,ny=2,h=hkl[0],k=hkl[1],l=hkl[2],termination=termination,termination_mode=termination_mode)
    slab=make_slab(crystal,[{'charges':np.zeros(len(s.elements))} for s in crystal.species],settings)
    slab.surface_info={**slab.surface_info,'warnings':crystal.warnings[:],'cif_disorder':crystal.disorder_info}
    frame=slab.frame.copy()
    # Keep docking's XYZ triad right-handed on either side of any face.
    if np.linalg.det(frame)<0:frame[:,1]*=-1
    if face=='hkl':
        lattice=slab.lattice*BOHR
    else:
        axes={'ab':(0,1),'ac':(0,2),'bc':(1,2)}[face]
        lattice=(crystal.cell[list(axes)]@frame)[:,:2]
    elements=[];geometries=[];bonds=[];instances=[];offset=0
    for index,(species,global_xyz) in enumerate(slab.molecules):
        local=global_xyz@frame
        if face=='hkl':
            from .surfaces import center_of_mass
            center=center_of_mass(crystal.species[species].elements,local)
        else:center=local.mean(axis=0)
        fractional=center[:2]@np.linalg.inv(lattice)
        local[:,:2]-=np.floor(fractional)@lattice
        es=crystal.species[species].elements
        bonds.append(find_bonds(es,local,bond_scale)+offset);offset+=len(es)
        elements.extend(es);geometries.append(local)
        instances.append({'species':species,'rotation_columns':(crystal.instances[index%len(crystal.instances)].rotation@frame).T.tolist(),
                          'center_a':local.mean(axis=0).tolist()})
    xyz=np.concatenate(geometries);top=max(float(xyz[:,2].max()),slab.surface_info.get('cut_height_lab_a',-np.inf));xyz[:,2]-=top
    origin=frame[:,2]*top
    for instance in instances:instance['center_a'][2]-=top
    species=[{'elements':s.elements[:],'xyz_a':s.xyz.tolist(),'name':s.formula,'charge':s.charge,'multiplicity':s.multiplicity} for s in crystal.species]
    cut_z=slab.surface_info.get('cut_height_lab_a',top)-top
    return SurfaceGeometry(elements,xyz,np.concatenate(bonds),lattice,frame,origin,str(filename),face,side,layers,species,instances,
                           slab.surface_info.get('hkl',list(hkl)),float(termination),cut_z,slab.surface_info)

@dataclass
class Pose:
    x_a:float=0
    y_a:float=0
    gap_a:float=2
    rx_deg:float=0
    ry_deg:float=0
    rz_deg:float=0
    def validate(self):
        labels={'x_a':'Координата X','y_a':'Координата Y','gap_a':'Зазор Z','rx_deg':'Угол X','ry_deg':'Угол Y','rz_deg':'Угол Z'}
        for key,value in asdict(self).items():
            try:value=float(value)
            except (TypeError,ValueError) as error:raise InputError(f'{labels[key]}: требуется число.') from error
            if not np.isfinite(value):raise InputError(f'{labels[key]}: требуется конечное число.')
            setattr(self,key,value)
        if not 0<=self.gap_a<=100:raise InputError('Зазор над поверхностью: 0…100 Å.')
        return self
    def rotation(self):
        x,y,z=np.deg2rad([self.rx_deg,self.ry_deg,self.rz_deg]);cx,sx=np.cos(x),np.sin(x);cy,sy=np.cos(y),np.sin(y);cz,sz=np.cos(z),np.sin(z)
        rx=np.array([[1,0,0],[0,cx,-sx],[0,sx,cx]])
        ry=np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]])
        rz=np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]])
        return rz@ry@rx
    def transformed(self,molecule):
        self.validate()
        rotated=(molecule.xyz-molecule.xyz.mean(axis=0))@self.rotation().T
        return rotated+np.array([self.x_a,self.y_a,self.gap_a-rotated[:,2].min()])

@dataclass
class DockingState:
    surface:SurfaceGeometry=None
    molecule:Molecule=None
    pose:Pose=field(default_factory=Pose)
    repeats_1:int=3
    repeats_2:int=3
    def center(self):
        if self.surface is None:return
        xy=(self.surface.lattice[0]*self.repeats_1+self.surface.lattice[1]*self.repeats_2)/2
        self.pose.x_a,self.pose.y_a=map(float,xy)
    def to_dict(self):
        return {'format':'FGLab-docking','schema_version':1,'surface':self.surface.to_dict() if self.surface else None,
                'molecule':self.molecule.to_dict() if self.molecule else None,'pose':asdict(self.pose),
                'repeats_1':self.repeats_1,'repeats_2':self.repeats_2,
                'coordinates':'right-handed surface Cartesian Å; Z=outer boundary (max cut plane/outermost nucleus for HKL); R=Rz Ry Rx; rotate about geometric center'}
    @classmethod
    def from_dict(cls,data):
        if data.get('format')!='FGLab-docking' or data.get('schema_version')!=1:raise InputError('Некорректный файл позиции молекулы.')
        state=cls(SurfaceGeometry.from_dict(data['surface']) if data.get('surface') else None,
                  Molecule.from_dict(data['molecule']) if data.get('molecule') else None,
                  Pose(**data.get('pose',{})).validate(),integer_value(data.get('repeats_1',3),'Повторы 1'),integer_value(data.get('repeats_2',3),'Повторы 2'))
        if state.surface is not None:state.surface.check_tile_size(state.repeats_1,state.repeats_2)
        return state

def write_xyz(filename,elements,xyz,comment):
    xyz=checked_xyz(elements,xyz)
    with Path(filename).open('w',encoding='utf8') as stream:
        stream.write(f'{len(elements)}\n{comment}\n')
        for element,point in zip(elements,xyz):stream.write(f'{element} {point[0]:.10f} {point[1]:.10f} {point[2]:.10f}\n')
