"""UI contracts and provenance; the crystal science remains in its engines."""
from pathlib import Path
import hashlib,json

MORPH_KEYS=('max_index','max_families','min_spacing_a','symmetry','volume','include_hkl','exclude_hkl')
RUG_KEYS=('probe_radius_a','grid_step_a','termination_mode','offset_samples','offset')
AE_KEYS=('ae_functional','ae_basis','ae_radius_a','ae_min_radius_a','ae_radius_step_a','ae_tolerance_kjmol','ae_layer_periods','ae_termination_mode','ae_offset','ae_offset_samples','ae_termination_policy','ae_selected_offsets','ae_counterpoise','orca_grid','orca_acceleration','scf_convergence','scf_solver','scf_convergence_aid','scf_maxiter','ae_molecular_states','dimer_multiplicity')
STATUS={'queued':'ожидает запуска','starting':'ожидает запуска','running':'выполняется','completed':'завершено','failed':'ошибка','cancelled':'завершено частично / отменено','cancelling':'отмена','error':'ошибка'}


def canonical(value):return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'))

def context(store,path):
    p=Path(path);rows=store.geometries(include_missing=True);row=next((r for r in rows if Path(r['path']).resolve()==p.resolve()),None)
    return {'source':str(p),'geometry_id':row['id'] if row else None,'source_sha256':hashlib.sha256(p.read_bytes()).hexdigest()}

def source_status(store,binding):
    if not binding:return 'unbound','Источник старого результата не привязан к файлу проекта; отображается сохранённая копия.'
    rows=store.geometries(include_missing=True);row=next((r for r in rows if r['id']==binding.get('geometry_id')),None)
    if binding.get('geometry_id') and row is None:return 'stale','Исходная структура удалена из проекта.'
    p=Path(row['path'] if row else binding.get('source',''))
    if not p.is_file():return 'stale','Исходный CIF недоступен.'
    if hashlib.sha256(p.read_bytes()).hexdigest()!=binding.get('source_sha256'):return 'stale','Исходный CIF изменён; результат требует пересчёта.'
    return 'current','Источник и вариант структуры совпадают.'

def read_result(folder):
    folder=Path(folder);summary=None
    for name in ('summary.json','summary.partial.json'):
        try:summary=json.loads((folder/name).read_text(encoding='utf8'));break
        except (OSError,ValueError):continue
    if not isinstance(summary,dict) or summary.get('format')!='FGLab-crystal-analysis':raise ValueError('В папке нет читаемого результата «Кристалл».')
    try:state=(folder/'STATUS.txt').read_text().strip()
    except OSError:state='UNKNOWN'
    try:request=json.loads((folder/'input.json').read_text(encoding='utf8'))
    except (OSError,ValueError):request={}
    return summary,state,request.get('crystal_context')

def result_status(summary,state):
    if state in ('RUNNING','QUEUED'):return STATUS.get(state.lower(),'выполняется')
    if 'morphology' not in summary:return 'ошибка' if state not in ('RUNNING','QUEUED') else 'выполняется'
    if state not in ('COMPLETE','COMPLETED'):return 'завершено частично'
    if summary.get('attachment_energy') and not summary['attachment_energy'].get('all_converged',False):return 'завершено частично · AE не сошлась'
    if summary.get('settings',{}).get('calculate_rugosity') and summary.get('particle',{}).get('covered_fraction',0)<1-1e-8:return 'завершено · поверхности рассчитаны частично'
    return 'завершено'

def same_settings(a,b,kind):
    from .attachment_defaults import AE_DEFAULTS
    defaults={'max_index':2,'max_families':32,'min_spacing_a':0,'symmetry':'spacegroup','volume':1,'include_hkl':[],'exclude_hkl':[],
              'probe_radius_a':1.2,'grid_step_a':.3,'termination_mode':'scan','offset_samples':8,'offset':0,
              'orca_grid':2,'orca_acceleration':'rijcosx','scf_convergence':'verytight','scf_solver':'auto','scf_convergence_aid':'normal','scf_maxiter':300,'ae_molecular_states':{},'dimer_multiplicity':1,**AE_DEFAULTS}
    defaults['ae_counterpoise']=False;defaults['ae_selected_offsets']={}
    keys=list(MORPH_KEYS)+(list(AE_KEYS) if kind=='ae' else list(RUG_KEYS) if kind=='rugosity' else [])
    if kind=='rugosity' and b.get('termination_mode','scan')=='scan':keys.remove('offset')
    return all(a.get(k,defaults.get(k))==b.get(k,defaults.get(k)) for k in keys)

def morphology(summary,model):
    if not summary:return None
    if model=='ae':return summary.get('attachment_energy',{}).get('morphology')
    return summary.get('bfdh_morphology') or (summary.get('morphology') if not summary.get('attachment_energy') else None)

def hkl_key(hkl):return ' '.join(map(str,hkl))
