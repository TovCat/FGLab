"""Local-process geometry work, using the editor's chemistry service."""
from pathlib import Path
import copy
from .project_store import atomic_json


def minimize(m,meta,method,steps):
    from geometry_editor.chemistry import optimize
    from .geometry_constraints import polymer as native_constraints
    constraints=[([m.ids[i] for i in row['atoms']],row['value']) for row in native_constraints(m,meta) if row['type']=='D']
    out,record=optimize(m,method,steps,strict=True,torsions=constraints)
    info=copy.deepcopy(meta);info.update(state='MM',mm=record,mm_torsion_constraints=[{'ids':ids,'target_deg':target,'halfwidth_deg':.5,'force_constant':100.} for ids,target in constraints])
    if not record['converged']:raise ValueError('MM не сошлась за выбранное число шагов; исходная версия сохранена.')
    return out,info


def run(data,log=print):
    from geometry_editor.model import Molecule
    from geometry_editor.io import save_project
    from .polymer_geometry import build
    settings=data['settings'];out=Path(settings['output'])/'polymer-geometry';out.mkdir(parents=True,exist_ok=True)
    if data['operation']=='build':m,meta=build(data['repeat'],data['rule'],data['n'],max_atoms=data.get('max_atoms'))
    else:m,meta=minimize(Molecule.from_data(data['geometry']),data['metadata'],data.get('method','MMFF94s'),int(data.get('steps',1000)))
    save_project(m,out/'geometry.fgeom');atomic_json(out/'polymer.json',meta);log('Геометрия готова: '+str(len(m.atoms))+' атомов.');return out
