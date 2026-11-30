"""GUI-independent dimer provenance and geometry identity."""
from pathlib import Path
import json

def result_kind(summary,folder=None):
    kind=summary.get('dimer_kind')
    if kind not in ('crystal','independent') and folder:
        try:kind=json.loads((Path(folder)/'input.json').read_text(encoding='utf8')).get('dimer_kind')
        except (OSError,ValueError):pass
    if kind in ('crystal','independent'):return kind
    a=summary.get('a',{}).get('source','');b=summary.get('b',{}).get('source','')
    return 'crystal' if a and a==b and Path(a).suffix.lower()=='.cif' else 'independent'

def same_geometry(a,b):
    import numpy as np
    try:
        for slot in ('a','b'):
            x,y=a[slot],b[slot]
            if x['elements']!=y['elements'] or any(int(x.get(k,d))!=int(y.get(k,d)) for k,d in [('charge',0),('multiplicity',1)]):return False
            p,q=np.asarray(x['xyz_a']),np.asarray(y['xyz_a'])
            if p.shape!=q.shape or not np.allclose(p,q,atol=1e-7,rtol=0):return False
        return True
    except (ValueError,KeyError,TypeError):return False
