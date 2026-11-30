"""Optional atom-mapped chemical graph; never changes calculation coordinates."""
import numpy as np

def from_rdkit(mol,source='input_bond_table'):
    from rdkit import Chem
    return {'schema':1,'source':source,'elements':[a.GetSymbol() for a in mol.GetAtoms()],
            'formal_charges':[a.GetFormalCharge() for a in mol.GetAtoms()],'radical_electrons':[a.GetNumRadicalElectrons() for a in mol.GetAtoms()],'isotopes':[a.GetIsotope() for a in mol.GetAtoms()],
            'molblock':Chem.MolToMolBlock(mol,kekulize=False),'atom_mapping':list(range(mol.GetNumAtoms()))}

def to_rdkit(graph,elements,xyz):
    from rdkit import Chem
    if graph.get('elements')!=list(elements) or graph.get('atom_mapping')!=list(range(len(elements))):raise ValueError('Таблица связей не соответствует порядку атомов.')
    mol=Chem.MolFromMolBlock(graph['molblock'],sanitize=False,removeHs=False,strictParsing=True)
    if mol is None or [a.GetSymbol() for a in mol.GetAtoms()]!=list(elements):raise ValueError('Повреждена таблица связей.')
    conf=Chem.Conformer(len(elements))
    for i,p in enumerate(xyz):conf.SetAtomPosition(i,list(map(float,p)))
    mol.RemoveAllConformers();mol.AddConformer(conf);return mol

def from_editor(mol):
    from rdkit import Chem
    rw=Chem.RWMol();indices={a.id:i for i,a in enumerate(mol.atoms)}
    for row in mol.atoms:
        a=Chem.Atom(row.element);a.SetFormalCharge(row.charge);a.SetNumRadicalElectrons(row.radicals);a.SetNoImplicit(True);rw.AddAtom(a)
    for row in mol.bonds:rw.AddBond(indices[row.a],indices[row.b],{1:Chem.BondType.SINGLE,2:Chem.BondType.DOUBLE,3:Chem.BondType.TRIPLE}.get(row.order,Chem.BondType.SINGLE))
    result=rw.GetMol();conf=Chem.Conformer(len(mol.atoms))
    for i,p in enumerate(mol.xyz):conf.SetAtomPosition(i,list(map(float,p)))
    result.AddConformer(conf);return from_rdkit(result,'editor_bond_table')

def attach_imported(molecules,path):
    """Read authoritative bond tables in the same atom order as the importer."""
    from pathlib import Path
    from rdkit import Chem,rdBase
    try:
        with rdBase.BlockLogs():
            suffix=Path(path).suffix.lower()
            if suffix=='.sdf':rows=list(Chem.SDMolSupplier(str(path),sanitize=False,removeHs=False,strictParsing=True))
            elif suffix=='.mol':rows=[Chem.MolFromMolFile(str(path),sanitize=False,removeHs=False)]
            elif suffix=='.mol2':rows=[Chem.MolFromMol2File(str(path),sanitize=False,removeHs=False,cleanupSubstructures=False)]
            else:return
            if len(rows)!=len(molecules):return
            for molecule,mol in zip(molecules,rows):
                if mol is not None and [a.GetSymbol() for a in mol.GetAtoms()]==molecule.elements and np.allclose(mol.GetConformer().GetPositions(),molecule.xyz,atol=1e-4,rtol=0):molecule.graph=from_rdkit(mol,'input_'+suffix[1:]+'_bond_table')
    except (ValueError,RuntimeError,ImportError):return # Coordinates remain usable; advisor records absent graph.
