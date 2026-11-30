"""Retain an unchanged absorption layer in a compatible rates-only child.

No numerical arrays are recomputed or mixed. A rates/KMC result can contain the
exact already-calculated aggregate spectrum only when all of its inputs match.
"""
import hashlib,json,shutil
from pathlib import Path

SPECTRUM_KEYS=('functional','basis','tda','nroots','root','molecular_states','selected_roots','site_shifts_ev','transition_data','central','cluster_radius_a','neighbor_radius_a','coupling','epsilon_opt','dipole_length_a','extended_cutoff_a','line_shape','linewidth_ev','polarization','disorder_mev','disorder_samples','disorder_equivalent','seed')

def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.digest()

def retain_spectrum(source,target,summary):
    if not source:return False
    source,target=Path(source),Path(target)
    if not all((source/f).is_file() and (target/f).is_file() for f in ('source.cif','states.json')) or not (source/'spectrum.npz').is_file() or not (source/'summary.json').is_file():return False
    from .geometry_memory import require_memory
    require_memory((source/'summary.json').stat().st_size*4,'Сохранение рассчитанного спектрального слоя')
    old=json.loads((source/'summary.json').read_text(encoding='utf8'))
    if old.get('format')!='FGLab-exciton' or json.dumps(old.get('sites'),sort_keys=True)!=json.dumps(summary.get('sites'),sort_keys=True) or 'pairs' not in old:return False
    if any(old.get('settings',{}).get(k)!=summary['settings'].get(k) for k in SPECTRUM_KEYS):return False
    if any(digest(source/f)!=digest(target/f) for f in ('source.cif','states.json')):return False
    shutil.copy2(source/'spectrum.npz',target/'spectrum.npz');summary['pairs']=old['pairs']
    if 'spectroscopy' in old:summary['spectroscopy']=old['spectroscopy']
    return True
