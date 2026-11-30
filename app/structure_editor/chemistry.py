"""Sanitization, stereo-preserving exchange, depiction and ETKDGv3 conversion."""
from pathlib import Path
import json
import numpy as np
from geometry_editor.chemistry import rdkit,from_rdkit as geometry_from_rdkit
from .model import Structure,MAX_ATOMS

OPEN_FILETYPES=[('Все поддерживаемые (*.f2d, *.mol, *.sdf, *.smi, *.smiles)',('*.f2d','*.mol','*.sdf','*.smi','*.smiles')),('FGLab 2D (*.f2d)','*.f2d'),('MDL MOL (*.mol)','*.mol'),('SDF: одна молекула (*.sdf)','*.sdf'),('SMILES (*.smi, *.smiles)',('*.smi','*.smiles'))]

def raw_molecule(s):
    Chem,_=rdkit();s.validate()
    if not s.atoms:raise ValueError('Сначала нарисуйте молекулу.')
    rw=Chem.RWMol();indices={a.id:i for i,a in enumerate(s.atoms)}
    aromatic={i for b in s.bonds if b.order==1.5 for i in (b.a,b.b)}
    for a in s.atoms:
        atom=Chem.Atom(a.element);atom.SetFormalCharge(a.charge);atom.SetNumExplicitHs(a.hydrogens)
        atom.SetNumRadicalElectrons(a.radicals)
        atom.SetIsAromatic(a.id in aromatic);rw.AddAtom(atom)
    types={1.:Chem.BondType.SINGLE,1.5:Chem.BondType.AROMATIC,2.:Chem.BondType.DOUBLE,3.:Chem.BondType.TRIPLE}
    for b in s.bonds:
        rw.AddBond(indices[b.a],indices[b.b],types[b.order]);bond=rw.GetBondBetweenAtoms(indices[b.a],indices[b.b]);bond.SetIsAromatic(b.order==1.5)
        if b.style!='plain':bond.SetBondDir(Chem.BondDir.BEGINWEDGE if b.style=='up' else Chem.BondDir.BEGINDASH)
    mol=rw.GetMol();conf=Chem.Conformer(len(s.atoms));conf.Set3D(False)
    for i,a in enumerate(s.atoms):conf.SetAtomPosition(i,(a.x,a.y,0.))
    mol.AddConformer(conf)
    return mol

def to_rdkit(s,connected=False):
    from .groups import check_labels
    check_labels(s)
    Chem,_=rdkit();mol=raw_molecule(s);indices={a.id:i for i,a in enumerate(s.atoms)}
    if connected and len(s.components())!=1:raise ValueError('Нужна одна связная молекула. Соедините или удалите отдельные фрагменты.')
    try:
        Chem.SanitizeMol(mol);Chem.DetectBondStereoChemistry(mol,mol.GetConformer());Chem.AssignChiralTypesFromBondDirs(mol,confId=0,replaceExistingTags=True)
        for b in s.bonds:
            if b.stereo=='unspecified':mol.GetBondBetweenAtoms(indices[b.a],indices[b.b]).SetStereo(Chem.BondStereo.STEREOANY)
        # A 2D molfile round-trip also assigns E/Z from the drawing's geometry.
        block=Chem.MolToMolBlock(mol,includeStereo=True,kekulize=True)
        mol=Chem.MolFromMolBlock(block,sanitize=True,removeHs=False,strictParsing=True)
        if mol is None:raise ValueError('Неверная валентность или стереосвязь.')
        Chem.AssignStereochemistry(mol,cleanIt=True,force=True)
        if any(a.radicals!=mol.GetAtomWithIdx(i).GetNumRadicalElectrons() for i,a in enumerate(s.atoms)):raise ValueError('Радикальная метка не согласуется с валентностью. Проверьте связи, H и заряд.')
    except Exception as error:raise ValueError('Проверьте валентности, ароматичность и заряды атомов. '+str(error)) from error
    mol.SetProp('_Name',s.name);return mol

def from_rdkit(mol,name='Структура',keep_coordinates=False):
    Chem,_=rdkit();from rdkit.Chem import rdDepictor
    if mol is None:raise ValueError('Не удалось прочитать химическую структуру.')
    mol=Chem.RemoveHs(Chem.Mol(mol));Chem.SanitizeMol(mol)
    if mol.GetNumAtoms()>MAX_ATOMS:raise ValueError('Предел: 400 атомов в 2D-структуре.')
    if mol.GetStereoGroups():raise ValueError('Группы относительной/смешанной стереохимии пока не поддерживаются.')
    if any(a.GetIsotope() for a in mol.GetAtoms()):raise ValueError('Изотопные метки пока не поддерживаются; импорт отменён без изменения структуры.')
    if not keep_coordinates or mol.GetNumConformers()==0 or mol.GetConformer().Is3D():rdDepictor.Compute2DCoords(mol,canonOrient=True)
    Chem.WedgeMolBonds(mol,mol.GetConformer());s=Structure();s.name=name;conf=mol.GetConformer()
    before=Chem.MolToSmiles(mol,isomericSmiles=True);Chem.Kekulize(mol,clearAromaticFlags=True)
    for a in mol.GetAtoms():
        p=conf.GetAtomPosition(a.GetIdx());s.add_atom(a.GetSymbol(),[p.x,p.y],a.GetFormalCharge(),a.GetNumExplicitHs())
        s.atoms[-1].radicals=a.GetNumRadicalElectrons()
    for b in mol.GetBonds():
        style={Chem.BondDir.BEGINWEDGE:'up',Chem.BondDir.BEGINDASH:'down'}.get(b.GetBondDir(),'plain');s.set_bond(b.GetBeginAtomIdx()+1,b.GetEndAtomIdx()+1,b.GetBondTypeAsDouble(),style,'unspecified' if b.GetBondTypeAsDouble()==2 and b.GetStereo() in (Chem.BondStereo.STEREONONE,Chem.BondStereo.STEREOANY) else 'auto')
    s.validate()
    # Do not silently degrade specified stereochemistry on unsupported imports.
    after=Chem.MolToSmiles(to_rdkit(s),isomericSmiles=True)
    if before!=after:raise ValueError('Не удалось сохранить стереохимию при импорте. Структура не заменена.')
    return s

def from_smiles(text):
    Chem,_=rdkit()
    if not isinstance(text,str) or not text.strip() or len(text)>10000:raise ValueError('Введите SMILES одной молекулы (до 10000 символов).')
    return from_rdkit(Chem.MolFromSmiles(text.strip()),'SMILES')

def clean(s,selection=None):
    mol=to_rdkit(s);movable=set(s.expand_ids(selection)) if selection else set(s.ids)
    if movable!=set(s.ids):
        from rdkit.Chem import rdDepictor
        from rdkit.Geometry import Point2D
        # A partially selected cycle is an invariant core, not an elastic chain.
        for ring in mol.GetRingInfo().AtomRings():
            ids={s.atoms[i].id for i in ring}
            if not ids<=movable:movable-=ids
        if not movable:raise ValueError('В выделении нет атомов для выравнивания. Цикл следует выделить целиком.')
        fixed={i:Point2D(a.x,a.y) for i,a in enumerate(s.atoms) if a.id not in movable}
        rdDepictor.Compute2DCoords(mol,canonOrient=False,coordMap=fixed,bondLength=1.5,forceRDKit=True)
        result=from_rdkit(mol,s.name,keep_coordinates=True)
    else:result=from_rdkit(mol,s.name)
    # Depiction preserves atom order; retain stable editor IDs through cleanup.
    if len(result.atoms)!=len(s.atoms):raise ValueError('Выравнивание изменило состав атомов; операция отменена.')
    mapping={new.id:old.id for old,new in zip(s.atoms,result.atoms)}
    for atom in result.atoms:atom.id=mapping[atom.id]
    for b in result.bonds:b.a=mapping[b.a];b.b=mapping[b.b]
    result.next_id=s.next_id
    for old,new in zip(s.atoms,result.atoms):new.label=old.label;new.parent=old.parent
    from .layout import organic_layout
    if movable==set(s.ids):organic_layout(result)
    else:
        for atom in result.atoms:
            if atom.id not in movable:atom.x,atom.y=s.atom(atom.id).x,s.atom(atom.id).y
    if details(result)['smiles']!=details(s)['smiles']:raise ValueError('Выравнивание изменило стереохимию; операция отменена.')
    return result.validate()

def explicit_bonds(s):
    """Read old aromatic diagrams without retaining 1.5 editor bonds."""
    if not any(b.order==1.5 for b in s.bonds):return s
    result=from_rdkit(to_rdkit(s),s.name,keep_coordinates=True)
    mapping={new.id:old.id for old,new in zip(s.atoms,result.atoms)}
    for old,new in zip(s.atoms,result.atoms):new.id=old.id;new.label=old.label;new.parent=old.parent
    for b in result.bonds:b.a=mapping[b.a];b.b=mapping[b.b]
    result.next_id=s.next_id;return result.validate()

def details(s):
    Chem,_=rdkit();from rdkit.Chem import rdMolDescriptors
    mol=to_rdkit(s);return {'smiles':Chem.MolToSmiles(mol,isomericSmiles=True),'formula':rdMolDescriptors.CalcMolFormula(mol),'charge':sum(a.GetFormalCharge() for a in mol.GetAtoms()),'radicals':sum(a.GetNumRadicalElectrons() for a in mol.GetAtoms()),'hydrogens':{a.id:mol.GetAtomWithIdx(i).GetTotalNumHs() for i,a in enumerate(s.atoms)}}

def build_3d(data):
    s=Structure.from_data(data);Chem,AllChem=rdkit();source=to_rdkit(s);mol=Chem.AddHs(source)
    expected_atoms={a.GetIdx():a.GetProp('_CIPCode') for a in source.GetAtoms() if a.HasProp('_CIPCode')}
    expected_bonds={b.GetIdx():b.GetStereo() for b in source.GetBonds() if b.GetStereo() in (Chem.BondStereo.STEREOE,Chem.BondStereo.STEREOZ)}
    params=AllChem.ETKDGv3();params.randomSeed=20261020;params.numThreads=1;params.enforceChirality=True
    if AllChem.EmbedMolecule(mol,params)!=0:raise ValueError('ETKDGv3 не смог построить 3D-конформер. 2D и прежняя 3D-геометрия сохранены.')
    info={'kind':'structure2d','method':'ETKDGv3','source_smiles':Chem.MolToSmiles(source,isomericSmiles=True),'source_signature':s.signature(),'messages':[]}
    fragments=Chem.GetMolFrags(source);info['fragments']=len(fragments)
    if len(fragments)>1:info['messages'].append(f'Построено отдельных фрагментов: {len(fragments)}. Их взаимное расположение условное; межмолекулярный комплекс не оптимизировался.')
    forcefield=None
    radicals=sum(a.GetNumRadicalElectrons() for a in source.GetAtoms())
    if radicals:
        info['radical_electrons']=radicals;info['messages'].append('Радикальная структура: только начальный конформер ETKDGv3, без MM-оптимизации. Мультиплетность задана как число неспаренных электронов + 1; для нескольких центров проверьте спиновое состояние в 3D.')
    elif AllChem.MMFFHasAllMoleculeParams(mol):
        props=AllChem.MMFFGetMoleculeProperties(mol,mmffVariant='MMFF94s');forcefield=AllChem.MMFFGetMoleculeForceField(mol,props);info['method']='ETKDGv3 + MMFF94s'
    elif AllChem.UFFHasAllMoleculeParams(mol):forcefield=AllChem.UFFGetMoleculeForceField(mol);info['method']='ETKDGv3 + UFF'
    if forcefield is not None:
        forcefield.Initialize();info['initial_kcal_mol']=float(forcefield.CalcEnergy());status=forcefield.Minimize(maxIts=500);info['final_kcal_mol']=float(forcefield.CalcEnergy());info['converged']=status==0
        if status:info['messages'].append('Предварительная MM-оптимизация достигла лимита; сходимость не заявляется.')
    elif not radicals:info['messages'].append('Нет полного набора MMFF/UFF-параметров: сохранён конформер ETKDGv3 без MM-оптимизации.')
    # Independent fragments embed around the origin. Place them apart without
    # pretending their relative position is a minimized intermolecular complex.
    if len(fragments)>1:
        conf=mol.GetConformer();cursor=0.
        for indices in Chem.GetMolFrags(mol):
            xyz=np.array([list(conf.GetAtomPosition(i)) for i in indices]);offset=np.array([cursor-xyz[:,0].min(),-xyz[:,1].mean(),-xyz[:,2].mean()])
            for i,point in zip(indices,xyz+offset):conf.SetAtomPosition(i,point)
            cursor+=np.ptp(xyz[:,0])+3.
    Chem.AssignStereochemistryFrom3D(mol,replaceExistingTags=True);Chem.AssignStereochemistry(mol,cleanIt=True,force=True)
    for i,code in expected_atoms.items():
        a=mol.GetAtomWithIdx(i)
        if not a.HasProp('_CIPCode') or a.GetProp('_CIPCode')!=code:raise ValueError('3D-конформер не сохранил заданный стереоцентр; результат отклонён.')
    for i,stereo in expected_bonds.items():
        if mol.GetBondWithIdx(i).GetStereo()!=stereo:raise ValueError('3D-конформер не сохранил E/Z; результат отклонён.')
    unspecified=[p for p in Chem.FindPotentialStereo(source) if p.specified!=Chem.StereoSpecified.Specified]
    if unspecified:info['messages'].append('Есть неуказанная стереохимия: построен один из допустимых конформеров. Для конкретного стереоизомера задайте клиновидные связи/E-Z в рисунке.')
    geometry=geometry_from_rdkit(mol,s.name);geometry.provenance='2D → 3D; '+info['method']+'; SMILES '+info['source_smiles']+'; source '+s.signature()
    if any(a.radicals!=geometry.atoms[i].radicals for i,a in enumerate(s.atoms)):raise ValueError('3D не сохранила радикальные центры; результат отклонён.')
    return geometry,info

def load_file(path):
    path=Path(path)
    if path.stat().st_size>5_000_000:raise ValueError('Файл 2D-структуры превышает 5 МБ.')
    text=path.read_text(encoding='utf-8-sig');suffix=path.suffix.lower()
    if suffix=='.f2d':return explicit_bonds(Structure.from_data(json.loads(text)))
    if suffix in ('.smi','.smiles'):return from_smiles(text.strip())
    Chem,_=rdkit()
    if suffix=='.sdf':
        records=[chunk for chunk in text.split('$$$$') if chunk.strip()]
        if len(records)!=1:raise ValueError('В SDF должна быть ровно одна молекула.')
        text=records[0]
    if suffix not in ('.mol','.sdf'):raise ValueError('Форматы 2D: .f2d, MOL, SDF, SMILES.')
    mol=Chem.MolFromMolBlock(text,sanitize=True,removeHs=False,strictParsing=True)
    return from_rdkit(mol,mol.GetProp('_Name') if mol is not None and mol.HasProp('_Name') else path.stem,keep_coordinates=True)

def save_file(s,path):
    from geometry_editor.io import atomic_text
    path=Path(path);suffix=path.suffix.lower()
    if suffix=='.f2d':s.validate();text=json.dumps(s.data(),ensure_ascii=False,indent=2,allow_nan=False)+'\n'
    else:
        Chem,_=rdkit();mol=to_rdkit(s)
        if suffix in ('.mol','.sdf'):text=Chem.MolToMolBlock(mol,includeStereo=True)+('\n$$$$\n' if suffix=='.sdf' else '')
        elif suffix in ('.smi','.smiles'):text=Chem.MolToSmiles(mol,isomericSmiles=True)+'\n'
        else:raise ValueError('Сохраняйте в .f2d, MOL/SDF или SMILES.')
    atomic_text(path,text)

def export_picture(s,path):
    from geometry_editor.io import atomic_text
    from .render import picture
    path=Path(path);svg=picture(s,details=details(s))
    if path.suffix.lower()=='.svg':atomic_text(path,svg)
    elif path.suffix.lower()=='.png':
        import cairosvg
        temporary=path.with_suffix('.png.tmp')
        try:cairosvg.svg2png(bytestring=svg.encode(),write_to=str(temporary));temporary.replace(path)
        finally:temporary.unlink(missing_ok=True)
    else:raise ValueError('Изображение: SVG или PNG.')
