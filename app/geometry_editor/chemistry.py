"""RDKit adapter. Chemistry operations are explicit, never part of a mouse move."""
import numpy as np
from .model import Molecule, rotation, unit

TEMPLATES = {
    'Бензол':'c1ccccc1', 'Тиофен':'c1ccsc1', 'Пиридин':'c1ccncc1',
    'Нафталин':'c1ccc2ccccc2c1', 'Флуорен':'c1ccc2c(c1)Cc1ccccc1-2',
    'Карбазол':'c1ccc2c(c1)[nH]c1ccccc12', 'Бензотиадиазол':'c1ccc2nsnc2c1',
    'Этилен':'C=C', 'Этинил':'C#C', 'Метил':'C', 'Карбонил':'C=O',
    'Вода':'O', 'Этанол':'CCO', 'Бифенил':'c1ccc(-c2ccccc2)cc1'
}

def rdkit():
    try:
        from rdkit import Chem
        from rdkit.Chem import AllChem
        return Chem,AllChem
    except ImportError as e: raise ValueError('Нужен RDKit. Запустите Install_Runtime.cmd или установите requirements.txt в среду редактора.') from e

def to_rdkit(m,check_charge=True,*,radical_sites=()):
    Chem,_=rdkit(); m.validate()
    if not m.atoms: raise ValueError('Молекула пуста.')
    if check_charge and sum(a.charge for a in m.atoms)!=m.charge:
        raise ValueError('Согласуйте общий заряд с формальными зарядами атомов; при импорте XYZ можно распознать порядки связей.')
    rw=Chem.RWMol(); indices={}
    for a in m.atoms:
        atom=Chem.Atom(a.element); atom.SetFormalCharge(a.charge)
        electrons=a.radicals or (1 if a.id in radical_sites else 0)
        atom.SetNumRadicalElectrons(electrons)
        if electrons:atom.SetNoImplicit(True)
        indices[a.id]=rw.AddAtom(atom)
    types={1:Chem.BondType.SINGLE,2:Chem.BondType.DOUBLE,3:Chem.BondType.TRIPLE}
    for b in m.bonds:
        rw.AddBond(indices[b.a],indices[b.b],types[b.order])
    mol=rw.GetMol(); conf=Chem.Conformer(len(m.atoms)); conf.Set3D(True)
    for i,a in enumerate(m.atoms): conf.SetAtomPosition(i,a.xyz)
    mol.AddConformer(conf)
    try: Chem.SanitizeMol(mol)
    except Exception as e: raise ValueError('RDKit не принимает химический граф. Проверьте порядки связей, валентности и формальные заряды. '+str(e)) from e
    Chem.AssignAtomChiralTagsFromStructure(mol,replaceExistingTags=True)
    Chem.AssignStereochemistryFrom3D(mol)
    return mol

def from_rdkit(mol,name='Молекула',prior=None):
    Chem,_=rdkit(); mol=Chem.Mol(mol)
    # Preserve aromatic chemistry as an explicit Kekulé graph for editing.
    try: Chem.Kekulize(mol,clearAromaticFlags=True)
    except Exception as e: raise ValueError('Не удалось построить явные порядки ароматических связей.') from e
    m=Molecule(); m.name=name
    if mol.GetNumConformers()==0: raise ValueError('В файле нет координат.')
    conf=mol.GetConformer()
    for i,a in enumerate(mol.GetAtoms()):
        p=conf.GetAtomPosition(i)
        if prior is not None and i<len(prior.atoms):
            old=prior.atoms[i]
            m.atoms.append(type(old)(old.id,a.GetSymbol(),[p.x,p.y,p.z],a.GetFormalCharge(),old.frozen,old.label))
            m.next_id=max(m.next_id,old.id+1)
        else:
            if prior is not None:m.next_id=max(m.next_id,prior.next_id)
            m.add_atom(a.GetSymbol(),[p.x,p.y,p.z],a.GetFormalCharge())
        m.atoms[-1].radicals=a.GetNumRadicalElectrons()
    for b in mol.GetBonds(): m.set_bond(m.atoms[b.GetBeginAtomIdx()].id,m.atoms[b.GetEndAtomIdx()].id,b.GetBondTypeAsDouble())
    m.charge=sum(a.charge for a in m.atoms)
    radicals=sum(a.GetNumRadicalElectrons() for a in mol.GetAtoms())
    m.multiplicity=(prior.multiplicity if prior is not None else radicals+1)
    m.provenance=prior.provenance if prior is not None else ''
    if prior is not None:
        m.next_id=max(m.next_id,prior.next_id)
        m.auto_hydrogens=set(prior.auto_hydrogens).intersection(a.id for a in m.atoms if a.element=='H')
    return m.validate()

def build_smiles(smiles,name='SMILES'):
    Chem,AllChem=rdkit()
    if len(smiles)>10000: raise ValueError('Слишком длинная строка SMILES.')
    mol=Chem.MolFromSmiles(smiles.strip())
    if mol is None or mol.GetNumAtoms()==0: raise ValueError('Не удалось прочитать SMILES.')
    if mol.GetNumAtoms()>400: raise ValueError('В 0.1 генерация SMILES ограничена 400 тяжёлыми атомами.')
    mol=Chem.AddHs(mol); params=AllChem.ETKDGv3(); params.randomSeed=20261018
    params.enforceChirality=True; params.numThreads=1
    if AllChem.EmbedMolecule(mol,params)!=0: raise ValueError('ETKDGv3 не смог построить 3D-конформер.')
    if AllChem.MMFFHasAllMoleculeParams(mol): AllChem.MMFFOptimizeMolecule(mol,mmffVariant='MMFF94s',maxIters=300)
    m=from_rdkit(mol,name); m.provenance='SMILES: '+smiles.strip()+'; RDKit ETKDGv3'
    return m

def add_hydrogens(m):
    Chem,_=rdkit(); mol=to_rdkit(m)
    return from_rdkit(Chem.AddHs(mol,addCoords=True),m.name,m)

def infer_orders(m):
    Chem,_=rdkit()
    from rdkit.Chem import rdDetermineBonds
    rw=Chem.RWMol()
    for a in m.atoms: rw.AddAtom(Chem.Atom(a.element))
    for b in m.bonds: rw.AddBond(m.ids.index(b.a),m.ids.index(b.b),Chem.BondType.SINGLE)
    mol=rw.GetMol(); conf=Chem.Conformer(len(m.atoms))
    for i,a in enumerate(m.atoms): conf.SetAtomPosition(i,a.xyz)
    mol.AddConformer(conf)
    try: rdDetermineBonds.DetermineBondOrders(mol,charge=m.charge,allowChargedFragments=True,embedChiral=True)
    except Exception as e: raise ValueError('Порядки не распознаны. Нужны полный набор H, верная связность и общий заряд. '+str(e)) from e
    result=from_rdkit(mol,m.name,m)
    if result.charge!=m.charge: raise ValueError('Распознанный заряд не совпал с заданным.')
    return result

def optimize(m,method='MMFF94s',steps=1000,*,strict=False,torsions=None):
    Chem,AllChem=rdkit()
    mol=to_rdkit(m)
    ne=sum(atom.GetAtomicNum() for atom in mol.GetAtoms())-m.charge
    spin=m.multiplicity-1
    if ne<max(1,spin) or (ne-spin)%2:
        raise ValueError('Число электронов несовместимо с зарядом и мультиплетностью. Проверьте состав, заряд и атомы H.')
    implicit=[(a.GetIdx(),a.GetNumImplicitHs()) for a in mol.GetAtoms() if a.GetNumImplicitHs()]
    if spin==1 and not any(a.radicals for a in m.atoms) and len(implicit)==1 and implicit[0][1]==1:
        # With exactly one single valence vacancy in an otherwise explicit
        # doublet graph, RDKit can try that site without adding an atom.
        candidate=to_rdkit(m,radical_sites=(m.atoms[implicit[0][0]].id,))
        if sum(a.GetNumRadicalElectrons() for a in candidate.GetAtoms())==1:mol=candidate
    radical=m.multiplicity!=1 or any(a.GetNumRadicalElectrons() for a in mol.GetAtoms());requested_method=method
    if radical and strict and method!='UFF':raise ValueError('MMFF для этого радикального состояния не подтверждён. Выберите UFF явно или используйте ORCA.')
    if radical and not strict:method='UFF'
    if any(a.GetNumImplicitHs() for a in mol.GetAtoms()):
        if radical:raise ValueError('RDKit не может однозначно восстановить открытооболочечный граф. Проверьте явные H, формальные заряды и порядки связей; для спинового состояния используйте ORCA.')
        raise ValueError('Сначала достройте явные атомы H.')
    if any(a.radicals and a.radicals!=b.GetNumRadicalElectrons() for a,b in zip(m.atoms,mol.GetAtoms())):
        raise ValueError('Заданные радикальные центры несовместимы с валентностями в RDKit. Проверьте атомы, связи и заряды.')
    if method in ('MMFF94s','MMFF94'):
        if not AllChem.MMFFHasAllMoleculeParams(mol): raise ValueError('Для части атомов нет параметров MMFF94s. Оптимизация этой структуры недоступна.')
        props=AllChem.MMFFGetMoleculeProperties(mol,mmffVariant=method)
        ff=AllChem.MMFFGetMoleculeForceField(mol,props,ignoreInterfragInteractions=False)
    elif method=='UFF':
        if not AllChem.UFFHasAllMoleculeParams(mol): raise ValueError('Для части атомов нет параметров UFF.')
        ff=AllChem.UFFGetMoleculeForceField(mol,ignoreInterfragInteractions=False)
    else: raise ValueError('Неизвестный метод оптимизации.')
    if ff is None:raise ValueError('Не удалось создать силовое поле; исходная геометрия сохранена.')
    for i,a in enumerate(m.atoms):
        if a.frozen: ff.AddFixedPoint(i)
    for ids,target in torsions or []:
        indices=[m.ids.index(i) for i in ids]
        add=ff.UFFAddTorsionConstraint if method=='UFF' else ff.MMFFAddTorsionConstraint
        add(*indices,False,float(target)-.5,float(target)+.5,100.)
    ff.Initialize(); before=ff.CalcEnergy(); status=ff.Minimize(maxIts=steps,forceTol=1e-4,energyTol=1e-6); after=ff.CalcEnergy()
    if not np.isfinite([before,after]).all(): raise ValueError('Оптимизация дала неконечную энергию.')
    result=from_rdkit(mol,m.name,m)
    for old,new in zip(m.atoms,result.atoms):
        if old.frozen: new.xyz=old.xyz[:]
    return result,dict(method=method,requested_method=requested_method,warning='Радикал: геометрическая подготовка UFF; спиновая энергетика не моделируется. Для точной оптимизации используйте ORCA.' if radical else '',initial_kcal_mol=before,final_kcal_mol=after,converged=status==0,steps_limit=steps)

def append_fragment(m,fragment,anchor=None):
    """Attach at a selected H (replace it) or an open heavy-atom valence.

    The first heavy atom of the template is its connection point. A template H
    is removed there. Alignment is rigid; relaxation remains explicit.
    """
    f=fragment.copy(); root=next((a.id for a in f.atoms if a.element!='H'),None)
    if root is None: raise ValueError('У фрагмента нет тяжёлого атома.')
    if anchor is None:
        offset=np.array([m.xyz[:,0].max()+3,0,0]) if m.atoms else np.zeros(3)
        f.translate(f.ids,offset-f.xyz.mean(axis=0))
    else:
        a=m.atom(anchor)
        if a.element=='H':
            ns=m.neighbours(anchor)
            if len(ns)!=1: raise ValueError('Для присоединения выберите терминальный H или тяжёлый атом со свободной валентностью.')
            target=ns[0]; direction=unit(m.pos(anchor)-m.pos(target)); m.delete([anchor])
        else:
            target=anchor
            limits={'C':4,'N':3,'O':2,'S':2,'P':3,'B':3,'Si':4}
            valence=sum(b.order for b in m.bonds if anchor in (b.a,b.b))
            if valence>=limits.get(a.element,0)+max(0,a.charge):
                raise ValueError('Выберите атом H для замещения или тяжёлый атом со свободной валентностью.')
            ns=m.neighbours(target)
            direction=-sum((unit(m.pos(n)-m.pos(target)) for n in ns),np.zeros(3))
            if np.linalg.norm(direction)<1e-6: direction=np.array([0.,0.,1.])
            direction=unit(direction)
        hs=[i for i in f.neighbours(root) if f.atom(i).element=='H']
        if not hs: raise ValueError('У точки присоединения шаблона нет замещаемого H.')
        h=hs[0]; outgoing=unit(f.pos(h)-f.pos(root)); desired=-direction; axis=np.cross(outgoing,desired)
        if np.linalg.norm(axis)<1e-8:
            axis=np.cross(outgoing,np.eye(3)[np.argmin(abs(outgoing))])
        angle=np.degrees(np.arccos(np.clip(outgoing@desired,-1,1)))
        f.rotate(f.ids,f.pos(root),axis,angle); f.delete([h])
        import gemmi
        length=gemmi.Element(m.atom(target).element).covalent_r+gemmi.Element(f.atom(root).element).covalent_r
        f.translate(f.ids,m.pos(target)+direction*length-f.pos(root))
    mapping={}
    for a in f.atoms: mapping[a.id]=m.add_atom(a.element,a.xyz,a.charge)
    for b in f.bonds: m.set_bond(mapping[b.a],mapping[b.b],b.order)
    if anchor is not None: m.set_bond(target,mapping[root])
    m.charge=sum(a.charge for a in m.atoms)
    return list(mapping.values())

def worker(queue,operation,data,options):
    """Spawn-safe boundary: no Tk and no live document crosses this process."""
    try:
        if operation=='sketch2d':
            from structure_editor.chemistry import build_3d
            result,info=build_3d(options['structure'])
        elif operation=='smiles': result=build_smiles(options['smiles'],options.get('name','SMILES')); info={}
        else:
            m=Molecule.from_data(data)
            if operation=='optimize': result,info=optimize(m,**options)
            elif operation=='hydrogens': result=add_hydrogens(m); info={}
            elif operation=='orders': result=infer_orders(m); info={}
            else: raise ValueError('Неизвестная операция.')
        queue.put({'ok':True,'data':result.data(),'info':info})
    except Exception as e: queue.put({'ok':False,'error':str(e)})


def saturate_drawn_atoms(m, ids):
    """Add only missing implicit H to changed, supported main-group atoms."""
    Chem,_=rdkit()
    supported={'B','C','N','O','Si','P','S','Se'}
    ids=set(ids)
    if not ids:return
    atoms={a.id:a for a in m.atoms}
    targets=ids.intersection(atoms)
    if not targets:return
    # Replace only editor-generated terminal H; imported/explicit H are kept.
    adjacent={i:[] for i in atoms}
    for b in m.bonds:adjacent[b.a].append(b.b);adjacent[b.b].append(b.a)
    m.delete([i for i in m.auto_hydrogens if i not in ids and i in atoms and
             atoms[i].element=='H' and not atoms[i].frozen and not atoms[i].label and
             len(adjacent[i])==1 and adjacent[i][0] in targets])
    # Build in a translated local frame. RDKit can leave an unplaced H at
    # (0,0,0); keep this sentinel well outside the molecule even when the
    # user is drawing near the world origin.
    shift=m.xyz.min(axis=0)-10.
    rw=Chem.RWMol();indices={};conf=Chem.Conformer(len(m.atoms));conf.Set3D(True)
    for a in m.atoms:
        ra=Chem.Atom(a.element);ra.SetFormalCharge(a.charge);ra.SetNumRadicalElectrons(a.radicals)
        ra.SetNoImplicit(a.id not in targets or a.element not in supported or bool(a.radicals))
        i=indices[a.id]=rw.AddAtom(ra);conf.SetAtomPosition(i,np.asarray(a.xyz)-shift)
    kinds={1:Chem.BondType.SINGLE,2:Chem.BondType.DOUBLE,3:Chem.BondType.TRIPLE}
    for b in m.bonds:rw.AddBond(indices[b.a],indices[b.b],kinds[b.order])
    mol=rw.GetMol();mol.AddConformer(conf);mol.UpdatePropertyCache(strict=False)
    eligible=[a.GetIdx() for a in mol.GetAtoms() if not a.GetNoImplicit() and a.GetNumImplicitHs()>0]
    if not eligible:return
    hydrogenated=Chem.AddHs(mol,addCoords=True,onlyOnAtoms=eligible)
    parents=m.ids;conf=hydrogenated.GetConformer()
    pending={}
    for i in range(len(parents),hydrogenated.GetNumAtoms()):
        a=hydrogenated.GetAtomWithIdx(i);parent=parents[a.GetNeighbors()[0].GetIdx()]
        p=conf.GetAtomPosition(i);pending.setdefault(parent,[]).append(np.asarray([p.x,p.y,p.z])+shift)
    radii=Chem.GetPeriodicTable()
    for parent,points in pending.items():
        center=np.asarray(atoms[parent].xyz)
        vectors=[np.asarray(atoms[i].xyz)-center for i in adjacent[parent] if i in indices]
        directions=[v/np.linalg.norm(v) for v in vectors if np.linalg.norm(v)>.1]
        distance=radii.GetRcovalent(atoms[parent].element)+radii.GetRcovalent('H')
        proposed=[p-center for p in points]
        valid=all(.68*distance<np.linalg.norm(v)<1.4*distance for v in proposed)
        lengths=[np.linalg.norm(a-b) for i,a in enumerate(points) for b in points[:i]]
        if not valid or not directions or any(v<.3 for v in lengths):
            # RDKit does not assign every H coordinate on an isolated drawn
            # atom. Use a deterministic seed geometry rather than coincident atoms.
            if not directions and len(points)<=4:
                tetra=np.asarray([[1,1,1],[-1,-1,1],[-1,1,-1],[1,-1,-1]])/np.sqrt(3)
                points=[center+distance*v for v in tetra[:len(points)]]
            else:
                z=np.linspace(-.99,.99,96);phase=np.arange(len(z))*2.399963229728653
                radial=np.sqrt(1-z*z);grid=np.column_stack((radial*np.cos(phase),radial*np.sin(phase),z))
                points=[]
                for _ in proposed:
                    v=grid[np.argmin(np.max(grid@np.asarray(directions).T,axis=1))] if directions else grid[0]
                    points.append(center+distance*v);directions.append(v)
        for p in points:
            hid=m.add_atom('H',p);m.auto_hydrogens.add(hid);m.set_bond(parent,hid)
