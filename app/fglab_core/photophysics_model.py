"""Versioned research registry: electronic identities never alias geometries."""
from pathlib import Path
import copy,hashlib,json,math,time,uuid
import numpy as np
from .models import InputError,HARTREE_V
from .spectra import EV_CM
FORMAT='FGLab-photophysics';SCHEMA=1
PROCESSES={'absorption':'Поглощение','fluorescence':'Флуоресценция','phosphorescence':'Фосфоресценция','ic':'IC','isc':'ISC','risc':'RISC','triplet_nr':'T → S₀ без излучения','singlet_relaxation':'Sn → Sm (заданная модель)','triplet_relaxation':'Tn → Tm (заданная модель)','custom':'Другой канал'}

def uid(prefix):return prefix+'_'+uuid.uuid4().hex

def signature(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def energy(value,source,target):
    factors={'Hartree':HARTREE_V,'eV':1.,'cm-1':1/EV_CM}
    if source not in factors or target not in factors:raise InputError('Единицы энергии: Hartree, eV, cm-1.')
    return float(value)*factors[source]/factors[target]

def family(settings):
    from .molecule_workflow import THEORY_KEYS
    keys=tuple(dict.fromkeys((*(k for k in THEORY_KEYS if not k.startswith('opt_')),'charge','multiplicity','tda','td_lrcpcm','td_cpcmeq')))
    values={k:settings[k] for k in keys}
    if settings.get('solvent')=='gas':values.update(td_lrcpcm=False,td_cpcmeq=False)
    return signature(values)[:24]

def create(molecule,settings,name='Фотофизика'):
    from .docking import checked_xyz
    checked_xyz(molecule.elements,molecule.xyz)
    result={'format':FORMAT,'schema':SCHEMA,'id':uid('photo'),'name':name,'created':time.time(),'revision':0,'molecule':molecule.to_dict(),'models':{},'states':{},'geometries':{},'nodes':{},'transitions':{},'crossings':{},'kinetic_models':{},'warnings':[],'sources':[]}
    geometry=add_geometry(result,molecule.elements,molecule.xyz,'input','Исходная геометрия',None)
    result['initial_geometry']=geometry;ensure_model(result,settings);return result

def check(study):
    if study.get('format')!=FORMAT or study.get('schema')!=SCHEMA:raise InputError('Неизвестный формат фотофизического исследования.')
    for key in ('models','states','geometries','nodes','transitions','crossings'):
        if not isinstance(study.get(key),dict):raise InputError('Повреждён реестр '+key)
    for state in study['states'].values():
        if state['model'] not in study['models']:raise InputError('Состояние ссылается на неизвестную модель.')
        for g in state.get('energies',{}):
            if g not in study['geometries']:raise InputError('Энергия ссылается на неизвестную геометрию.')
    return study

def ensure_model(study,settings):
    key=family(settings)
    if key not in study['models']:
        # Existing project IDs stay immutable. Reuse their electronic family,
        # without treating a different optimizer tolerance as a new state model.
        matches=[k for k,m in study['models'].items() if family(m['settings'])==key]
        active=study.get('active_model')
        if active in matches:key=active
        elif len(matches)==1:key=matches[0]
    if key not in study['models']:
        from .orca_input import identity
        m=identity(settings);medium='gas' if settings['solvent']=='gas' else settings['solvent']+' / '+settings['solvation_model']
        study['models'][key]={'id':key,'settings':copy.deepcopy(settings),'identity':m,'label':m['method']+' / '+m['basis']+' · '+medium+(' · TDA' if settings['tda'] else ' · TDDFT'),'ground_state':None,'reference_geometry':None,'orca_versions':[]}
    study['models'][key]['settings']=copy.deepcopy(settings)
    study['active_model']=key;return key

def add_geometry(study,elements,xyz,kind,label,source,state=None,verified=False):
    from .docking import checked_xyz
    xyz=np.asarray(xyz,float);checked_xyz(elements,xyz);key=uid('geo')
    study['geometries'][key]={'id':key,'elements':list(elements),'xyz_a':xyz.tolist(),'structure_hash':signature({'elements':elements,'xyz_a':np.round(xyz,10).tolist()}),'kind':kind,'label':label,'source_node':source,'state_id':state,'minimum_verified':bool(verified)}
    return key

def add_state(study,model,label,root,spin,geometry,source,character=None):
    key=uid('state');study['states'][key]={'id':key,'model':model,'label':label,'root':int(root),'multiplicity':1 if spin=='singlet' else 3,'spin':spin,'lineage_node':source,'reference_geometry':geometry,'energies':{},'root_mappings':{geometry:{'root':int(root),'confidence':'same-reference calculation','node':source}},'minima':[],'active_geometry':geometry,'frequencies':{},'character':character or {},'identity_status':'native root at specified reference geometry'}
    return key

def ground(study,model,geometry,source):
    m=study['models'][model]
    if not m['ground_state']:m['ground_state']=add_state(study,model,'S0',0,'singlet',geometry,source)
    return study['states'][m['ground_state']]

def assign_energy(study,state,geometry,value,source,kind='electronic'):
    if not math.isfinite(float(value)):raise InputError('Неконечная энергия состояния.')
    state['energies'][geometry]={'hartree':float(value),'kind':kind,'source_node':source}

def level(study,state,geometry=None):
    geometry=geometry or state['active_geometry'];m=study['models'][state['model']];gs=study['states'].get(m['ground_state']);reference=m['reference_geometry']
    if not gs or geometry not in state['energies'] or reference not in gs['energies']:return None
    return (state['energies'][geometry]['hartree']-gs['energies'][reference]['hartree'])*HARTREE_V

def verified_minimum(study,state,geometry=None):
    geometry=geometry or state['active_geometry']
    return geometry in state.get('minima',[]) and bool(state.get('frequencies',{}).get(geometry,{}).get('minimum_verified'))


def minimum(study,state):
    geometry=state.get('active_geometry')
    return geometry if geometry in state.get('minima',[]) else (state.get('minima') or [None])[-1]

def state_at(study,ref):
    if 'state_id' in ref:
        if ref['state_id'] not in study['states']:raise InputError('Состояние больше не существует.')
        return study['states'][ref['state_id']]
    node=study['nodes'].get(ref.get('node'),{});key=node.get('outputs',{}).get('states',{}).get(ref.get('label'))
    if key is None:raise InputError('Зависимая ветвь не создала состояние '+str(ref))
    return study['states'][key]

def geometry_at(study,ref):
    if isinstance(ref,str):key=ref
    else:key=study['nodes'].get(ref['node'],{}).get('outputs',{}).get('geometry')
    if key not in study['geometries']:raise InputError('Зависимая геометрия недоступна.')
    return study['geometries'][key]

def transition(study,source,target,process,rate=None,provenance=None,**options):
    if source not in study['states'] or target not in study['states']:raise InputError('Неизвестный конец перехода.')
    a,b=study['states'][source],study['states'][target]
    if a['model']!=b['model']:raise InputError('Нельзя смешивать состояния разных электронных моделей.')
    if process not in PROCESSES:raise InputError('Неизвестный тип перехода.')
    if rate is not None and (not math.isfinite(float(rate)) or rate<0):raise InputError('Скорость должна быть конечной и ≥0 s⁻¹; неизвестное значение оставьте пустым.')
    if rate is not None and (not isinstance(provenance,dict) or not provenance.get('kind') or not provenance.get('description')):raise InputError('Укажите происхождение константы, включая обоснование явного нуля.')
    key=uid('channel')
    group=signature([source,target,process,options.get('source_geometry',a['active_geometry']),options.get('target_geometry',b['active_geometry']),options.get('temperature_k')])
    for old in study['transitions'].values():
        if old.get('exclusive_group')==group and old.get('enabled',True):old.update(enabled=False,exclusion_reason='superseded alternative estimate; '+key)
    row={'id':key,'model':a['model'],'source':source,'target':target,'process':process,'rate_s1':float(rate) if rate is not None else None,'provenance':copy.deepcopy(provenance or {}),'enabled':True,'identity_confirmed':True,'source_geometry':a['active_geometry'],'target_geometry':b['active_geometry'],'created':time.time(),'exclusive_group':group,**options};row['state_identity_revisions']={k:study['states'][k].get('identity_revision',0) for k in (source,target)};study['transitions'][key]=row;return row

def compatible_channel(study,row,temperature=None):
    if not row.get('enabled',True):return False,'исключён из выбранной модели'
    if row.get('rate_s1') is None:return False,'скорость неизвестна'
    if not row.get('identity_confirmed',False):return False,'соответствие физических состояний не подтверждено'
    for side in ('source','target'):
        state=study['states'].get(row[side])
        if not state or state['model']!=row['model']:return False,'несовместимая электронная модель'
        if state.get('identity_revision',0)!=row.get('state_identity_revisions',{}).get(state['id'],0):return False,'изменено сопоставление root физического состояния'
        if row.get(side+'_geometry') and state['active_geometry']!=row[side+'_geometry']:return False,'скорость относится к другой геометрии'
    if temperature is not None and row.get('temperature_k') is not None and not math.isclose(float(row['temperature_k']),float(temperature),abs_tol=1e-6):return False,'константа рассчитана при другой температуре'
    return True,''

def merge(base,incoming):
    check(base);check(incoming)
    if base['id']!=incoming['id']:raise InputError('Результат относится к другому исследованию.')
    merged=copy.deepcopy(base)
    for key in ('models','states','geometries','transitions','crossings'):
        for ident,row in incoming[key].items():
            old=merged[key].get(ident)
            if key=='transitions' and old:
                merged[key][ident]={**old,**row,'enabled':old.get('enabled',True)}
                if 'exclusion_reason' in old:merged[key][ident]['exclusion_reason']=old['exclusion_reason']
                continue
            if key=='states' and old and ident not in incoming.get('_delta',{}).get('states',incoming['states']):continue
            if key=='models' and old and ident not in incoming.get('_delta',{}).get('models',incoming['models']):continue
            if key=='states' and old:
                # Independent branches extend state properties, not overwrite
                # another completed branch with an older submission snapshot.
                updated={**old,**row};updated['energies']={**old['energies'],**row['energies']};updated['root_mappings']={**old['root_mappings'],**row['root_mappings']};updated['frequencies']={**old['frequencies'],**row['frequencies']};updated['minima']=list(dict.fromkeys(old['minima']+row['minima']));merged[key][ident]=updated
            elif key=='models' and old:merged[key][ident]={**old,**row,'orca_versions':list(dict.fromkeys(old.get('orca_versions',[])+row.get('orca_versions',[])))}
            else:merged[key][ident]=row
    merged['kinetic_models']={**incoming.get('kinetic_models',{}),**base.get('kinetic_models',{})}
    groups={}
    for row in merged['transitions'].values():
        group=row.get('exclusive_group')
        if group and row.get('enabled',True):
            previous=groups.get(group)
            if previous:
                older,newer=sorted([previous,row],key=lambda v:v.get('created',0))
                older.update(enabled=False,exclusion_reason='superseded alternative estimate; '+newer['id']);groups[group]=newer
            else:groups[group]=row
    for ident,row in incoming['nodes'].items():
        old=merged['nodes'].get(ident)
        if old and old.get('status')=='completed' and row.get('status')!='completed':continue
        merged['nodes'][ident]=row
    merged['warnings']=list(dict.fromkeys(base.get('warnings',[])+incoming.get('warnings',[])));merged['revision']=max(base['revision'],incoming['revision'])+1
    return merged

def save(path,study):
    from .project_store import atomic_json
    check(study);atomic_json(path,study)

def load(path):return check(json.loads(Path(path).read_text(encoding='utf8')))
