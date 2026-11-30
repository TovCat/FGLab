"""UI-independent boundary from editor snapshots to the existing molecule worker.

No project format or server protocol is changed. Call from a preparation worker;
RDKit graph serialization can be expensive for large documents.
"""
import json
from geometry_editor.model import Molecule as EditorMolecule

def make_request(geometry,settings=None,geometry_reference=None,source=''):
    from fglab_core.docking import Molecule
    from fglab_core.molecule_graph import from_editor
    from fglab_core.molecule_settings import MoleculeSettings
    m=EditorMolecule.from_data(geometry)
    values=dict(settings or {});values.update(charge=m.charge,multiplicity=m.multiplicity)
    rows=json.loads(values.get('geometry_constraints','[]'))
    # The core uses zero-based array indices; editor IDs can be sparse.
    existing={row['atoms'][0] for row in rows if row.get('type')=='C' and len(row.get('atoms',[]))==1}
    rows.extend({'type':'C','atoms':[i]} for i,a in enumerate(m.atoms) if a.frozen and i not in existing)
    values['geometry_constraints']=json.dumps(rows,ensure_ascii=False)
    molecule=Molecule(m.elements,m.xyz.copy(),m.name,source,graph=from_editor(m))
    calculation=MoleculeSettings(**values);calculation.validate(molecule)
    return {'format':'FGLab-molecule','schema_version':1,'molecule':molecule.to_dict(),'settings':calculation.to_dict(),'geometry_reference':geometry_reference}
