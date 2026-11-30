"""Source readiness and dispatch through the existing client/server services."""
from copy import deepcopy
from pathlib import Path
import math
import numpy as np
from .post_state import sample_geometry
from fglab_core.population_matrix import LABELS
from fglab_core.client_fields import ready

INTS={'line_points','plane_points','cp_maxiter','orbital_index'}
TOPO=('seed_spacing_a','gradient_tolerance','cp_rho_floor','path_step_a','path_length_a','padding_a')

def source_status(p):
    root=p.wave_folder
    p.preflight.cancel()
    p.wave_ready=bool(root and ready(root))
    p.wave_can_prepare=bool(root and (root/'orca_state/job.gbw').is_file())
    p.source_health=('Данные готовы' if p.wave_ready else 'Требуется подготовка' if p.wave_can_prepare else
                     'Волновая функция недоступна' if root else 'Только геометрия' if p.source_molecule else 'Выберите геометрию')
    p.source_state.setText(('●  ' if p.source_molecule else '')+p.source_health)
    p.source_state.setToolTip(p.source_health)
    p.source_state.setProperty('waveStatus','ready' if p.wave_ready else 'prepare' if p.wave_can_prepare else 'idle')
    if not p.wave_ready:return
    doc=p.wave_doc;stamp=p.wave_stamp
    def profile(cancel):
        from fglab_core.orca_mo_layout import inventory
        from gemmi import Element
        result=inventory(root/'orca_state/job.json',doc)
        occ=np.asarray(result['effective_occupancies'])
        channels=result['orbitals']
        return stamp,dict(count={k:len(v['energies_hartree']) for k,v in channels.items() if k in ('alpha','beta')},
            all_electron=abs(occ.sum()-(sum(Element(e).atomic_number for e in doc['elements'])-int(doc.get('charge',0))))<1e-5,
            closed=result['restricted'] and bool(np.all((abs(occ)<1e-6)|(abs(occ-2)<1e-6))),
            fractional=result['restricted'] and bool(np.any(abs(occ-np.rint(occ))>1e-6)))
    p.preflight.submit(profile)

def scalar_request(p):
    domain=p.domain();k=p.field_key()
    overlay=p.field_key(p.overlay.get()) if p.decorate.get() and domain in ('plane','isosurface') else None
    numeric={}
    for key,value in p.values.items():
        try:
            raw=str(value.get()).replace(',','.')
            numeric[key]=raw if key=='spin' else int(raw) if key in INTS else float(raw)
            if key!='spin' and not math.isfinite(numeric[key]):raise ValueError
        except ValueError:
            # Hidden entries do not prevent a different sampling geometry.
            needed={'rho_floor','rho_max','iri_exponent','elf_regularizer'}
            needed|={'line':{'line_points'},'plane':{'plane_points','plane_width_a','sample_gradient'},
                      'isosurface':{'spacing_a','padding_a','isovalue'},'topology':set(TOPO)|{'cp_maxiter'}}[domain]
            if 'orbital' in (k,overlay):needed.add('orbital_index')
            if 'iri' in (k,overlay):needed.add('iri_rho_floor')
            if key in needed:raise ValueError(f'Проверьте числовой параметр: {p.parameter_labels.get(key,key)}.') from None
            raw=str(p._defaults['settings'][key]);numeric[key]=int(raw) if key in INTS else float(raw)
    numeric['both_signs']=p.both.get()
    if numeric['rho_floor']<=0 or numeric['rho_max']<=numeric['rho_floor'] or numeric['elf_regularizer']<0 or numeric['iri_exponent']<=0 or numeric['iri_rho_floor']<=0:
        raise ValueError('Проверьте пороги плотности, показатель IRI и регуляризатор ELF.')
    coords=[]
    if domain in ('line','plane'):
        coords=sample_geometry(domain,p.coordinates(),numeric['plane_width_a'])[0].tolist()
        if numeric[domain+'_points']<2:raise ValueError('Число точек должно быть не меньше двух.')
    if domain=='isosurface' and (numeric['spacing_a']<=0 or numeric['padding_a']<=0 or numeric['isovalue']==0):
        raise ValueError('Шаг и отступ должны быть положительными, а изозначение — ненулевым.')
    if domain=='topology' and (numeric['cp_maxiter']<1 or any(numeric[key]<=0 for key in TOPO)):
        raise ValueError('Параметры поиска и длины путей должны быть положительными.')
    profile=p.wave_profile or {}
    if 'orbital' in (k,overlay):
        if numeric['orbital_index']<1:raise ValueError('Нумерация МО начинается с 1.')
        if profile and numeric['orbital_index']>profile['count'].get(numeric['spin'],0):
            raise ValueError('Номер МО вне диапазона для выбранного спина.')
    if profile.get('fractional') and {'elf','lol','spin'} & {k,overlay}:
        raise ValueError('Для этого поля нужны однозначные α/β-заселённости.')
    if profile.get('all_electron') is False and (domain=='topology' or 'deformation' in (k,overlay)):
        raise ValueError('Для этого анализа нужна полноэлектронная плотность; ECP не поддерживается.')
    return {'folder':str(p.wave_folder),'field':k,'domain':domain,'overlay':overlay,'points_a':coords,
            'plane_orientation':p.plane_orientation.get(),'settings':numeric}

def numeric_request(p):
    data=p.population_request() if p.domain() in LABELS else scalar_request(p)
    mol=p.source_molecule
    data['molecule']={'source':p.source.get(),'elements':list(mol.elements),'xyz_a':mol.xyz.tolist(),
                      'bonds':p.source_bonds.tolist()}
    data['geometry_reference']=deepcopy(p.context_ref)
    if p.needs_fukui():data['fukui_states']=p.fukui_settings()
    return data

def gate(p):
    if p._local_pending:return 'cancel','Выполняется локальный расчёт.'
    if p.preparation and p.preparation[1]==p.source_key:return 'blocked','Подготовка данных передана серверу.'
    if p.app.busy and p.wave_folder and not getattr(p,'wave_ready',False):return 'blocked','Дождитесь передачи предыдущей заявки.'
    if p.source_molecule is None:return 'blocked','Выберите молекулу.'
    geo=p.domain()=='aromaticity' and p.analysis_method()=='homa'
    if not geo:
        if not p.wave_folder:return 'blocked','Выберите сохранённую волновую функцию.'
        if not getattr(p,'wave_ready',False):
            return ('prepare','Нужно подготовить MO, базис и матрицу перекрывания из GBW.') if getattr(p,'wave_can_prepare',False) else ('blocked','Файлы волновой функции недоступны.')
        if p.wave_error:return 'blocked',p.wave_error
        if p.wave_profile is None:return 'blocked','Проверяются данные волновой функции…'
    try:
        if p.domain() in LABELS:p.population_request()
        else:scalar_request(p)
    except (ValueError,KeyError,TypeError,RuntimeError) as error:return 'blocked',str(error)
    if p.needs_fukui():
        p.refresh_fukui_status()
        if p._pair_error is None:return 'blocked','Проверяются состояния N±1…'
        if p._pair_error:return 'ions',p._pair_error
    return 'run','Локальный расчёт.'

def update_gate(p):
    if p._binding or not p.ready or not hasattr(p,'analysis_vars'):return
    mode,label=gate(p);p.gate_mode=mode
    p.gate_label.setText(label);p.gate_label.setToolTip(label)
    p.build_button.setText({'cancel':'Отменить','blocked':'Рассчитать','prepare':'Подготовить данные','ions':'Подобрать N±1','run':'Рассчитать'}[mode])
    p.build_button.setEnabled(mode!='blocked')

def queue_preparation(p,kind,data,accept=None):
    from fglab_core.project_store import atomic_json
    target=p.app.store.job()/'input.json';atomic_json(target,data)
    key=p.source_key;identity=p.app.store.identity
    p.preparation=(None,key,kind)
    def submitted(job):
        if p.app.store.identity!=identity:return
        p.preparation=(job['id'],key,kind);p.update_gate()
        if accept and p.source_key==key:accept()
    try:p.app.launch(['--'+kind,str(target)],target,on_submitted=submitted)
    except BaseException:p.preparation=None;raise
    p.status.set('Подготовка передана серверу.');p.update_gate()

def finish_preparation(p,job):
    if not p.preparation or job.get('id')!=p.preparation[0] or job.get('project_id') not in (None,p.app.store.identity):return
    _,key,kind=p.preparation;p.preparation=None
    if key==p.source_key:
        if kind=='fukui' and job.get('state')=='completed':
            p.fukui_sources.pop(str(p.wave_folder),None)
            p._pair_signature=None;p._pair_error=None
        p.refresh_catalog()
        p.status.set('Данные подготовлены.' if job.get('state')=='completed' else (job.get('error') or 'Подготовка не завершена.'))
        p.update_gate()

def grid_source(p,data):
    from fglab_core.density_grid_cache import candidate,identity,KEYS
    choices=list(reversed(list(p.all_results.values())))
    hint=getattr(p,'_grid_hint',None);choices.sort(key=lambda x:x[0]!=hint)
    for path,s in choices:
        if s.get('mode')!='isosurface' or not p.result_matches(s) or s.get('field')!=data['field'] or s.get('overlay')!=data['overlay']:continue
        if not candidate(path,s):continue
        try:
            new=dict(s,settings={**s['settings'],**{k:data['settings'][k] for k in KEYS}})
            if identity(new)==identity(s):return str(path)
        except (ValueError,KeyError,TypeError):continue
    return None

def launch(p):
    mode,reason=gate(p)
    if mode=='blocked':return
    if mode=='cancel':p.cancel();return
    if mode=='ions':return p.fukui_window()
    if mode=='prepare':
        return queue_preparation(p,'prepare-fields',{'folder':str(p.wave_folder),'cores':1,
             'memory_per_core_mb':float(p.app.vars['memory_per_core_mb'].get()),'memory_gb':float(p.app.vars['memory_gb'].get())})
    data=numeric_request(p)
    if data['domain']=='isosurface':
        grid=grid_source(p,data)
        if grid:data['grid_source']=grid
    p.cancel()
    epoch=p.epoch;owner=p.app.store.identity;source=p.source_key;stamp=p.wave_stamp
    generation=p._result_generation
    p._local_pending=True
    def current():return epoch==p.epoch and owner==p.app.store.identity and source==p.source_key and stamp==p.wave_stamp
    def finish(folder):
        if not current():return
        p._local_pending=False;p.update_gate()
        if p._result_generation==generation:p.load_result(folder,adopt=False)
        else:p.refresh_results()
    def stopped(message):
        if current():
            p._local_pending=False;p.status.set(str(message));p.update_gate()
            p.gate_label.setText(str(message))
    from fglab_core.client_compute import executor
    p.status.set('Выполняется локальный расчёт.');p.update_gate()
    try:
        executor(p.app).submit('density-postprocessing','density-postprocessing',deepcopy(data),finish,
              on_error=stopped,on_cancelled=lambda:stopped('Локальный расчёт отменён.'))
        p.app.local_computations.update()
    except BaseException:
        p._local_pending=False;p.update_gate();raise
