"""Frozen finite crystal charge shell, excluding the complete central molecule.

All four energies see the same charge positions and magnitudes. No environment
polarization, periodic Ewald boundary, repulsion or dispersion is implied.
"""
from pathlib import Path
from types import SimpleNamespace
import hashlib,itertools,json
import numpy as np
from scipy.spatial import cKDTree
from .models import BOHR,InputError
from .project_store import atomic_json

def shell(crystal,central,charges,cutoff):
    central=int(central);cutoff=float(cutoff)
    if not 0<=central<len(crystal.instances) or not np.isfinite(cutoff) or cutoff<=0:raise InputError('Окружение: молекула 1…N; радиус >0 Å.')
    if len(charges)!=len(crystal.species):raise InputError('Заряды окружения не соответствуют видам молекул.')
    for species,q in zip(crystal.species,charges):
        if np.shape(q)!=(len(species.elements),) or not np.isfinite(q).all() or abs(np.sum(q))>1e-5:raise InputError('Окружение требует конечных зарядов нейтральных молекул.')
    from .crystal_contacts import periodic_sphere
    from .geometry_memory import require_memory
    _,candidates=periodic_sphere(crystal,central,cutoff,'contact');rows=[];members=[]
    for member in candidates:
        index=member['instance'];instance=crystal.instances[index];distance=member['distance_a']
        if distance<.5:raise InputError('Слишком близкие атомы центральной молекулы и окружения; проверьте CIF.')
        xyz=instance.xyz+member['translation_a']
        require_memory(len(xyz)*256,'Зарядное окружение')
        rows.extend([[float(q),*(r/BOHR).tolist()] for q,r in zip(charges[instance.species],xyz)])
        members.append({'instance':index,'shift':member['shift'],'distance_a':distance})
    require_memory(len(rows)*4*8,'Сборка зарядного окружения')
    if not rows:raise InputError('В выбранном радиусе нет молекул окружения.')
    return np.asarray(rows),members

def prepare(molecule,settings,folder,log):
    from .crystal import read_crystal
    from .docking import Molecule
    from .orca_backend import calculate
    from .qc import charges_from_result
    from .normal_modes import align

    import gemmi
    crystal=read_crystal(settings.embedding_cif,settings.embedding_block);index=settings.embedding_central
    if not 0<=index<len(crystal.instances):raise InputError('Номер центральной молекулы вне ячейки.')
    instance=crystal.instances[index];elements=crystal.species[instance.species].elements
    if elements!=molecule.elements:raise InputError('Центральная молекула CIF должна иметь те же атомы в том же порядке. Загрузите её из этого CIF.')
    masses=np.array([gemmi.Element(e).weight for e in elements]);aligned=align(molecule.xyz,instance.xyz,masses)
    if np.linalg.norm(aligned-instance.xyz,axis=1).max()>1e-4:raise InputError('Исходная геометрия не совпадает с выбранной молекулой CIF. Загрузите соответствующую молекулу CIF.')
    charges=[];diagnostics=[]
    from .interaction import checked_state
    for i,species in enumerate(crystal.species):
        checked_state(species.elements,0,1,'Нейтральное окружение '+str(i+1))
        log(f'Заряды фиксированного окружения: вид {i+1}, {settings.embedding_charge_method}, газовый SCF на геометрии CIF.')
        from dataclasses import replace
        active=replace(settings,solvent='gas')
        result=calculate(species.elements,species.xyz,0,1,active,Path(folder)/'embedding_scf'/str(i),log,charges=settings.embedding_charge_method)
        q,info=charges_from_result(result,settings.embedding_charge_method,0)
        charges.append(np.asarray(q));diagnostics.append(info)
    field,members=shell(crystal,index,charges,settings.embedding_cutoff_a)
    record={'model':'finite whole-molecule charge shell; fixed gas-phase neutral monomer charges; no environment response/Pauli/dispersion','central':index,'cutoff_a':settings.embedding_cutoff_a,'selection':'minimum atom-atom distance <= cutoff; include whole molecules','charge_method':settings.embedding_charge_method,'charges_q_xyz_bohr':field.tolist(),'members':members,'species_charges_e':[q.tolist() for q in charges],'charge_diagnostics':diagnostics,'cif_sha256':hashlib.sha256(Path(settings.embedding_cif).read_bytes()).hexdigest()}
    record['field_sha256']=hashlib.sha256(np.ascontiguousarray(field).tobytes()).hexdigest();atomic_json(Path(folder)/'embedding.json',record)
    log(f'Замороженное окружение: {len(members)} молекул, {len(field)} зарядов, радиус {settings.embedding_cutoff_a:g} Å. Заряды и координаты едины для всех четырёх точек; проверьте сходимость по радиусу.')
    return Molecule(elements,instance.xyz.copy(),molecule.name,molecule.source),record
