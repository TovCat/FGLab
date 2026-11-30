"""Individual operations over explicit state identities; reuse the native DAG."""
import copy
from .models import InputError
from .photophysics_model import minimum
from .photophysics_workflow import Planner

OPERATIONS={
 'vertical':('photo_states','Вертикальные S/T'),
 'gs_opt':('photo_gs','Оптимизация S₀'),
 'opt':('photo_es','Оптимизировать состояние'),
 'freq':('result_ir','Частоты состояния'),
 'abs':('result_uv','Поглощение · ESD'),
 'fluor':('photo_fluor','Флуоресценция / kᵣ'),
 'soc':('photo_soc','SOC · матрица'),
 'isc':('photo_isc','Скорость ISC'),
 'risc':('photo_risc','Скорость RISC'),
 'ic':('photo_ic','Скорость IC → S₀'),
 'phosp':('photo_phosp','Фосфоресценция / kᵣ'),
 'ci':('photo_ci','Коническое пересечение'),
 'mecp':('photo_mecp','MECP · S₀/T₁'),
}
PAIR={'soc','isc','risc','ic','phosp','ci','mecp'}
RATES={'isc','risc','ic','phosp'}


def targets(study,state,kind):
 if not state:return []
 def accepts(other):
  if other['id']==state['id'] or other['model']!=state['model']:return False
  if kind in ('soc','isc','risc'):return other['spin']!=state['spin']
  if kind=='ic':return state['spin']=='singlet' and state['label']!='S0' and other['label']=='S0'
  if kind=='phosp':return state['spin']=='triplet' and other['label']=='S0'
  if kind=='ci':return other['spin']==state['spin']
  if kind=='mecp':return {other['label'],state['label']}=={'S0','T1'}
  return False
 return [k for k,v in study['states'].items() if accepts(v)]


def availability(study,model,state_id,kind):
 if not study:return False,'Выберите геометрию проекта.'
 if study.get('binding',{}).get('status') in ('stale','unbound'):return False,study['binding'].get('reason','Геометрия исследования не привязана к текущему проекту.')
 if kind=='gs_opt':return True,''
 from .photophysics_geometry import optimized
 if not optimized(study):return False,'Сначала оптимизируйте S₀ и выберите эту производную геометрию.'
 if kind=='vertical':return True,''
 state=study['states'].get(state_id)
 if not state:return False,'Выберите состояние текущей электронной модели.'
 if state['model']!=model:return False,'Изменён уровень теории состояния. Сначала рассчитайте вертикальные S/T на новом уровне и выберите нужное состояние.'
 if kind in ('abs','fluor') and (state['spin']!='singlet' or state['label']=='S0'):return False,'Нужно возбуждённое синглетное состояние.'
 if kind=='opt' or kind=='freq':
  mapping=state.get('root_mappings',{}).get(state['active_geometry'])
  if not mapping or 'review' in mapping.get('confidence',''):return False,'На этой геометрии требуется подтверждённое сопоставление root.'
 if kind in PAIR and not targets(study,state,kind):return False,'Нет совместимого конечного состояния для '+kind.upper()+'.'
 if kind in RATES:
  gs=study['states'].get(study['models'][model].get('ground_state'))
  ref=study['models'][model].get('reference_geometry')
  if not gs or ref not in gs.get('minima',[]):return False,'Для скорости нужен минимум S₀ и вертикальные состояния на нём. Сначала оптимизируйте S₀ и рассчитайте вертикальные S/T.'
 return True,''


def build_operation(study,settings,action):
 """One requested result plus only its missing prerequisites; no scenarios."""
 kind=action['kind'];planner=Planner(study,settings);s=planner.study;model=planner.model
 if kind not in OPERATIONS:raise InputError('Неизвестная фотофизическая операция.')
 ok,reason=availability(s,model,action.get('state'),kind)
 if not ok:raise InputError(reason)
 state=s['states'].get(action.get('state'));p=copy.deepcopy(action.get('options',{}))
 if state and kind in ('opt','freq'):
  seed=action.get('geometry') or state['active_geometry'];mapping=state['root_mappings'].get(seed)
  root=p.get('seed_root')
  if root is not None and p.get('seed_confirmed') and p.get('seed_reason','').strip():
   root=int(root)
   if root<(0 if state['label']=='S0' else 1):raise InputError('Некорректный номер root.')
   state['root_mappings'][seed]={'root':root,'confidence':'user-confirmed seed','description':p['seed_reason'],'node':None};state['identity_revision']=state.get('identity_revision',0)+1
  elif not mapping or 'review' in mapping.get('confidence',''):raise InputError('На выбранной геометрии нет подтверждённого root. Задайте номер и обоснование сопоставления.')
 if kind in ('ci','mecp'):
  import math
  if not math.isfinite(float(p.get('etol_hartree',1e-4))) or float(p.get('etol_hartree',1e-4))<=0:raise InputError('Допуск зазора должен быть положительным.')
 def deps(st,g=None):
  keys=[st.get('energies',{}).get(g,{}).get('source_node') or st.get('lineage_node')]
  if g:keys.append(s['geometries'][g].get('source_node'))
  return list(dict.fromkeys(k for k in keys if k in s['nodes']))
 def state_ref(st):return {'state_id':st['id']}
 def opt(st):
  g=st['active_geometry']
  if g in st['minima']:return g,deps(st,g)
  key=planner.minimum(state_ref(st),g,deps(st,g));return {'node':key},[key]
 def freq(st,require_min=False,geometry=None):
  if geometry is not None:g,need=geometry,deps(st,geometry)
  elif require_min:g,need=opt(st)
  else:g,need=st['active_geometry'],deps(st,st['active_geometry'])
  return planner.node('freq',{'state':state_ref(st),'geometry':g},need)
 if kind in ('vertical','gs_opt'):
  if kind=='vertical' and action.get('geometry') not in (None,s['initial_geometry']):raise InputError('Вертикальные состояния рассчитываются только на текущей производной геометрии S₀.')
  geometry=s['initial_geometry'] if kind=='vertical' else action.get('geometry') or s['initial_geometry']
  if geometry not in s['geometries']:raise InputError('Выберите исходную геометрию.')
  origin=s['geometries'][geometry].get('source_node');need=[origin] if origin in s['nodes'] else []
  terminal=planner.node(kind,{'geometry':geometry},need)
 elif kind=='opt':terminal=planner.minimum(state_ref(state),action.get('geometry') or state['active_geometry'],deps(state,action.get('geometry') or state['active_geometry']))
 elif kind=='freq':terminal=freq(state,geometry=action.get('geometry') or state['active_geometry'])
 elif kind in ('abs','fluor'):
  gs=s['states'].get(s['models'][model].get('ground_state'));g=s['models'][model].get('reference_geometry')
  if not gs or not g:raise InputError('Сначала нужны вертикальные состояния на известной геометрии S₀.')
  mapping=state['root_mappings'].get(g,{})
  if 'root' not in mapping or 'review' in mapping.get('confidence',''):raise InputError('Нет подтверждённого root выбранного состояния на референсной геометрии S₀.')
  gf=freq(gs,geometry=g);ef=freq(state,True) if planner.s.esd_method=='AH' else None
  need=[gf]+([ef] if ef else [])
  terminal=planner.node('spectrum',{'state':state_ref(state),'mode':kind,'gs_frequency':gf,'es_frequency':ef,'minimum':None},need)
 else:
  other=s['states'].get(action.get('target'))
  if not other or other['id'] not in targets(s,state,kind):raise InputError('Выберите совместимое конечное состояние.')
  if kind in ('ci','mecp'):
   if kind=='ci' and 'S0' in (state['label'],other['label']) and not p.get('sf_roots_confirmed'):raise InputError('S₀/Sₙ CI требует двух подтверждённых singlet-like SF-TDA roots.')
   terminal=planner.node(kind,{'source':state_ref(state),'target':state_ref(other),'geometry':action.get('geometry') or state['active_geometry'],'options':p},deps(state))
  elif kind=='soc':
   g=action.get('geometry') or state['reference_geometry']
   terminal=planner.node('soc',{'geometry':g,'states':[state_ref(state),state_ref(other)],'options':p},deps(state,g)+deps(other))
  else:
   if planner.s.esd_method!='AH':raise InputError('Расчёт скоростей требует приближения AH.')
   gs=s['states'][s['models'][model]['ground_state']];g=s['models'][model]['reference_geometry']
   if kind=='ic' or p.get('soc_geometry','reference')=='reference' or kind=='phosp':
    for st in (state,other):
     mapping=st['root_mappings'].get(g,{})
     if ('root' not in mapping or 'review' in mapping.get('confidence','')) and not (kind!='ic' and p.get('mapping_confirmed') and p.get('sroot_override' if st['spin']=='singlet' else 'troot_override') is not None):raise InputError(st['label']+': подтвердите root на референсной геометрии S₀ до запуска скоростей.')
   gf=freq(gs,geometry=g)
   af=gf if state['label']=='S0' else freq(state,True);bf=gf if other['label']=='S0' else freq(other,True)
   need=list(dict.fromkeys([gf,af,bf]));soc=None
   options={'soc_geometry':'reference','mapping_confirmed':False,'etf':True,'sublevel_mode':'equal','soc_roots':[],'soc_roots_confirmed':False,'doht':bool(planner.s.esd_doht and not (kind in ('isc','risc') and 'S0' in (state['label'],other['label']))),**p}
   if kind in ('isc','risc','phosp'):
    socg=g if options['soc_geometry']=='reference' or kind=='phosp' else {'node':bf}
    # The Hessian node owns a geometry, so a final SOC stage follows the exact
    # selected final surface, never a newly invented root of another TD job.
    soc=planner.node('soc',{'geometry':socg,'states':[state_ref(state),state_ref(other)],'options':options},need);need.append(soc)
   terminal=planner.node(kind,{'source':state_ref(state),'target':state_ref(other),'gs_frequency':gf,'initial_frequency':af,'final_frequency':bf,'soc_node':soc,'options':options},need)
 planner.requested=[terminal]
 return planner.finish({'operation':kind,'actions':[copy.deepcopy(action)]})
