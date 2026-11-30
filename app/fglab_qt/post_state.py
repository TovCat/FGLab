"""Postprocessing workflow identity and data validation; independent of widgets."""
from pathlib import Path
import json
import numpy as np

from fglab_core.density_properties import FIELDS
from fglab_core.molecule_context import geometry_key
from fglab_core.population_matrix import LABELS

TOOLS = {
    'fields': ('Поля и орбитали', 'atom_C'),
    'interactions': ('Взаимодействия', 'from3d'),
    'topology': ('Топология ρ', 'join'),
    'population': ('Заряды и связи', 'single'),
    'aromatic': ('Ароматичность', 'benzene'),
    'reactivity': ('Реактивность', 'radical'),
}
INTERACTIONS = ('rdg', 'iri', 'dori')
REACTIVITY = ('alie', *(k for k in FIELDS if k.startswith('fukui_')))
SCALARS = {'fields': tuple(k for k in FIELDS if k not in (*INTERACTIONS, *REACTIVITY, 'signed')),
           'interactions': INTERACTIONS, 'reactivity': REACTIVITY}
SIGNED = frozenset(('orbital','spin','laplacian','lagrangian','kinetic_k','esp','signed','deformation',*REACTIVITY[1:]))
DOMAINS = {'Линия':'line','Плоскость':'plane','Изоповерхность':'isosurface'}
# Preserve old document and automation values as aliases.
DOMAIN_ALIASES = {'2D':'plane', '3D':'isosurface', **DOMAINS}

def tool_for(mode, key='density'):
    if mode in ('charges','bond-orders'):return 'population'
    if mode == 'aromaticity':return 'aromatic'
    if mode == 'topology':return 'topology'
    if mode == 'fukui-condensed' or key in REACTIVITY:return 'reactivity'
    return 'interactions' if key in INTERACTIONS else 'fields'

def geometry_only(summary):
    return summary.get('mode')=='aromaticity' and summary.get('settings',{}).get('analysis_method')=='homa'

def source_matches(summary, wave, reference, fingerprint, root=None):
    src=summary.get('source_wavefunction')
    if src and root:src=str((Path(root)/src).resolve())
    if not geometry_only(summary) and src:
        return bool(wave and str(Path(wave).resolve())==src and
                    geometry_key(summary.get('elements'),summary.get('geometry_a'))==fingerprint)
    # An old geometry-linked record with no wave can be read, but cannot
    # supply repeatable electronic parameters.
    if not geometry_only(summary) and wave:return False
    saved=summary.get('geometry_reference') or {}
    if not saved.get('geometry_ids') or not reference.get('geometry_ids'):return False
    return bool(set(saved['geometry_ids']) & set(reference['geometry_ids']) and
                (saved.get('molecule_index') is None or reference.get('molecule_index') is None or saved['molecule_index']==reference['molecule_index']) and
                saved.get('variant_id')==reference.get('variant_id') and
                geometry_key(summary.get('elements'),summary.get('geometry_a'))==fingerprint)

def read_result(folder):
    return json.loads((Path(folder)/'summary.json').read_text(encoding='utf-8-sig'))

def result_name(s):
    mode=s['mode'];key=s.get('field','density')
    if mode in LABELS:return LABELS[mode]+' · '+str(s.get('settings',{}).get('analysis_method',''))
    if mode=='topology':return TOOLS['topology'][0]
    names={'line':'Линия','plane':'Плоскость','isosurface':'Изоповерхность'}
    name=FIELDS.get(key,(key,))[0]
    if key=='orbital':
        settings=s.get('settings',{});name+=f" {settings.get('spin','alpha')} №{settings.get('orbital_index',1)}"
    return name+' · '+names.get(mode,mode)

def sample_geometry(domain, points, width):
    """Geometry in Å with the same tolerances and basis as the evaluator."""
    count=2 if domain=='line' else 3
    msg='Введите три конечные координаты для каждой точки.'
    try:p=np.asarray([[float(x) for x in str(text).replace(',','.').split()] for text in points[:count]])
    except (ValueError,TypeError):raise ValueError(msg) from None
    if p.shape!=(count,3) or not np.isfinite(p).all():raise ValueError(msg)
    if np.linalg.norm(p[1]-p[0])<1e-8:raise ValueError('Точки A и B должны различаться.')
    if domain=='line':return p,p
    u=p[1]-p[0];v=p[2]-p[0]
    if np.linalg.norm(np.cross(u,v))<1e-8:raise ValueError('Точки A, B и C не должны лежать на одной прямой.')
    try:w=float(str(width).replace(',','.'))
    except ValueError:w=0
    if not np.isfinite(w) or w<=0:raise ValueError('Ширина плоскости должна быть больше нуля.')
    u/=np.linalg.norm(u);v-=np.dot(v,u)*u;v/=np.linalg.norm(v)
    return p,p[0]+w/2*np.array([-u-v,u-v,u+v,-u+v])

def validate_fukui_pair(source, states, *, occupations=False):
    """Apply the existing Fukui definitions before dispatching a calculation."""
    from fglab_core.client_fields import ready
    from fglab_core.fukui import alignment
    source=Path(source)
    base=json.loads((source/'wavefunction.json').read_text(encoding='utf-8-sig'))['result']
    if not base.get('method_identity'):raise ValueError('Не сохранён точный уровень теории исходной плотности.')
    folders={key:Path(states[key]) for key in ('added','removed') if states.get(key)}
    if len(folders)!=2:raise ValueError('Выберите или подготовьте состояния N−1 и N+1.')
    if (source/'orca_state/environment.pc').is_file():raise ValueError('Fukui с внешними точечными зарядами недоступен.')
    for key,p in folders.items():
        title='N+1' if key=='added' else 'N−1'
        if not ready(p):raise ValueError(f'{title}: отсутствует подготовленная волновая функция.')
        if (p/'orca_state/environment.pc').is_file():raise ValueError(f'{title}: внешние точечные заряды не поддерживаются.')
        doc=json.loads((p/'wavefunction.json').read_text(encoding='utf-8-sig'))['result']
        if doc['elements']!=base['elements']:raise ValueError(f'{title}: различаются состав или порядок атомов.')
        if int(doc['charge'])!=int(base['charge'])+(-1 if key=='added' else 1):raise ValueError(f'{title}: неверный заряд.')
        if doc.get('method_identity')!=base['method_identity']:raise ValueError(f'{title}: отличаются метод, базис, сетка или среда.')
        try:alignment(base['geometry_a'],doc['geometry_a'])
        except ValueError as error:raise ValueError(f'{title}: {error}') from error
    if occupations:
        from fglab_core.orca_mo_layout import inventory
        counts={}
        for key,p in {'neutral':source,**folders}.items():
            doc=base if key=='neutral' else json.loads((p/'wavefunction.json').read_text(encoding='utf-8-sig'))['result']
            counts[key]=sum(inventory(p/'orca_state/job.json',doc)['effective_occupancies'])
        if abs(counts['added']-counts['neutral']-1)>1e-5 or abs(counts['removed']-counts['neutral']+1)>1e-5:
            raise ValueError('Для Fukui число явно представленных электронов должно отличаться на единицу.')
    return {key:str(p) for key,p in folders.items()}
