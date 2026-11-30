"""One photophysics canvas per project S0 optimum; inputs only allow optimization."""
from pathlib import Path
import copy, json
from .models import InputError

def ground_variant(row):
    if not row.get('record'):
        return False
    from .molecule_context import metadata
    s = metadata(row['record']['folder'])
    return bool(s.get('optimized')) and (not s.get('excited_optimization')) and (s.get('electronic_state', 'S0') in ('', 'S0'))

def optimized(study):
    return bool(study and study.get('binding', {}).get('ground_optimized') and (study.get('binding', {}).get('variant_id') not in (None, 'input')))

def seed(study, record):
    """Adopt only a documented converged optimum; never invent its energy."""
    from .molecule_context import metadata, geometry_key
    from .photophysics_model import ground, assign_energy, signature
    from .spectroscopy_cache import digest
    folder = Path(record['folder'])
    s = metadata(folder)
    gid = study['initial_geometry']
    g = study['geometries'][gid]
    if not s.get('optimized') or s.get('excited_optimization') or s.get('energy_hartree') is None:
        return
    if geometry_key(g['elements'], g['xyz_a']) != geometry_key(s['elements'], s['geometry_a']):
        raise InputError('Геометрия S₀ не совпадает с выбранной производной геометрией.')
    key = signature({'project_optimum': str(folder), 'summary_sha256': digest(folder / 'summary.json')})[:32]
    model = study['active_model']
    state = ground(study, model, gid, key)
    state['minima'] = [gid]
    state['active_geometry'] = gid
    state['root_mappings'][gid] = {'root': 0, 'confidence': 'saved converged S0 optimization', 'node': key}
    assign_energy(study, state, gid, s['energy_hartree'], key)
    study['models'][model]['reference_geometry'] = gid
    g.update(kind='optimized', source_node=key, label='Выбранная геометрия S₀ · минимум (без проверки частот)')
    study['nodes'][key] = {'id': key, 'kind': 'imported', 'title': 'Оптимизация S₀ проекта', 'model': model, 'contract': {'source_sha256': digest(folder / 'summary.json')}, 'parameters': {}, 'dependencies': [], 'status': 'completed', 'folder': str(folder), 'orca_version': None, 'relative_cost': 0, 'outputs': {'geometry': gid, 'states': {'S0': state['id']}, 'analysis_folder': str(folder)}, 'artifacts': [{'path': str(folder / 'summary.json'), 'sha256': digest(folder / 'summary.json')}]}
