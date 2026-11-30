"""Versioned recipe state, independent of the loaded result."""
from copy import deepcopy
from pathlib import Path
from PySide6.QtWidgets import QInputDialog
from .post_state import DOMAINS, DOMAIN_ALIASES, TOOLS, REACTIVITY, geometry_only, tool_for
from fglab_core.density_properties import FIELDS
from fglab_core.population_matrix import LABELS,CHARGES,BONDS,AROMATIC

def capture_draft(self):
    return {'field':self.field.get(),'overlay':self.overlay.get(),'decorate':self.decorate.get(),
        'both_signs':self.both.get(),'render_mode':self.render_mode.get(),'plane_orientation':self.plane_orientation.get(),
        'points':[v.get() for v in self.points],'settings':{k:v.get() for k,v in self.values.items()},
        'atomic_analysis':{k:v.get() for k,v in self.analysis_vars.items() if k!='threshold'},
        'ring_mode':self.ring_mode.get(),'atomic_refine':self.population_refine.get(),'atomic_parameters':deepcopy(self.population_parameters)}

def apply_draft(self,d):
    previous=self._binding;self._binding=True
    try:
        for key,var in [('field',self.field),('overlay',self.overlay),('decorate',self.decorate),
                        ('both_signs',self.both),('render_mode',self.render_mode),('plane_orientation',self.plane_orientation),
                        ('atomic_refine',self.population_refine),('ring_mode',self.ring_mode)]:
            if key in d:var.set(d[key])
        for v,text in zip(self.points,d.get('points',[])):v.set(text)
        for k,value in d.get('settings',{}).items():
            if k in self.values:self.values[k].set(str(value))
        for k,value in d.get('atomic_analysis',{}).items():
            if k in self.analysis_vars and k!='threshold':self.analysis_vars[k].set(value)
        if 'atomic_parameters' in d:self.population_parameters=deepcopy(d['atomic_parameters'])
    finally:self._binding=previous

def default_for(self,tool):
    d=deepcopy(self._defaults)
    key={'fields':'density','interactions':'rdg','reactivity':'alie'}.get(tool)
    if key:
        d['field']=FIELDS[key][0];d['settings']['isovalue']=str(FIELDS[key][2])
    else:d['field']={'topology':'Топология','population':LABELS['charges'],'aromatic':LABELS['aromaticity']}[tool]
    if tool=='interactions':d.update(decorate=True,overlay=FIELDS['signed'][0],render_mode='Изоповерхность')
    return d

def save_draft(self):
    if self.source_key is not None and self.source_stamp:
        self.drafts[(self.source_key,self.tool)]=self.capture_draft()

def _restore_draft_for_tool(self):
    self.apply_draft(self.drafts.get((self.source_key,self.tool),default_for(self,self.tool)))

def select_tool(self,key,preview=True):
    if key not in TOOLS:return
    if key!=self.tool:
        self.save_draft();self.tool=key;self._restore_draft_for_tool()
    self.update_recipe();self.update_viewer();self.render_results()
    if preview:self.enable_sampling_if_needed();self.queue_draft_changed()

def queue_draft_changed(self,*unused):
    if self._binding or not self.ready:return
    self.update_gate()
    if self._draft_timer is not None:self.scheduler.cancel(self._draft_timer)
    def commit():
        self._draft_timer=None
        if self.app._restoring_project:return
        self.save_draft();self.app.autosave_project()
    self._draft_timer=self.scheduler.call_later(170,commit)

def reset_recipe(self):
    self.apply_draft(default_for(self,self.tool))
    self.update_recipe();self.enable_sampling_if_needed();self.queue_draft_changed()

METHODS={'charges':CHARGES,'bond-orders':BONDS,'aromaticity':AROMATIC,
         'fukui-condensed':{'lowdin':'Löwdin','mulliken':'Mulliken','hirshfeld':'Hirshfeld · Thakkar','becke':'Becke · modified CSD'}}
ATOMIC={'population_radial':'radial','population_polar':'polar','population_tolerance':'tolerance','rings':'rings'}

def take_parameters(self,preview=True):
    s=self.summary
    if not self.parameters_available():raise ValueError('Выберите исходную геометрию и волновую функцию результата.')
    mode=s['mode'];key=s.get('field','density')
    tool=tool_for(mode,key)
    self.select_tool(tool,preview=False)
    # For a legacy record, leave unknown fields untouched and report them.
    d=self.capture_draft();req=s.get('request') or {};settings={**req.get('settings',{}),**s.get('settings',{})}
    for k in self.values:
        if k in settings:d['settings'][k]=('1' if str(settings[k]).lower() in ('1','1.0','true') else '0') if k=='sample_gradient' else str(settings[k])
    if mode in LABELS:
        d['field']=LABELS[mode]
        method=settings.get('analysis_method')
        if method in METHODS[mode]:d['atomic_analysis'][mode]=METHODS[mode][method]
        for a,b in ATOMIC.items():
            if a in settings:d['atomic_analysis'][b]=str(settings[a])
        if settings.get('rings'):d['ring_mode']='Вручную'
        if settings.get('ring_mode') in ('Авто','Вручную'):d['ring_mode']=settings['ring_mode']
        if 'mcbo_basis' in settings:d['atomic_analysis']['mcbo_basis']='Löwdin' if settings['mcbo_basis']=='lowdin' else 'original AO'
        if 'atomic_partition' in settings:d['atomic_analysis']['partition']='Hirshfeld · Thakkar' if settings['atomic_partition']=='hirshfeld' else 'Becke · modified CSD'
        if 'population_refine' in settings:d['atomic_refine']=bool(settings['population_refine'])
        for k in ('homa_parameters','flu_references'):
            if k in settings:d['atomic_parameters'][k]=settings[k]
    elif mode=='topology':d['field']='Топология'
    elif key in FIELDS:
        d['field']=FIELDS[key][0]
        d['render_mode']=next((k for k,v in DOMAINS.items() if v==mode),d['render_mode'])
        if 'overlay' in s:
            overlay=s['overlay'];d['decorate']=bool(overlay)
            if overlay in FIELDS:d['overlay']=FIELDS[overlay][0]
        if 'both_signs' in settings:d['both_signs']=bool(settings['both_signs'])
        if mode=='isosurface' and 'isovalue' in s:d['settings']['isovalue']=str(s['isovalue'])
        if mode in ('line','plane') and req.get('points_a'):
            d['points']=[' '.join(map(str,p)) for p in req['points_a']]
            d['plane_orientation']=req.get('plane_orientation','По трём точкам')
    stored_states=s.get('source_fukui_states') or req.get('source_fukui_states')
    if stored_states and self.wave_folder:
        self.fukui_sources[str(self.wave_folder)]={k:str(self.app.store.root/v) if not Path(v).is_absolute() else v for k,v in stored_states.items()}
    self.apply_draft(d);self.update_recipe();self.refresh_fukui_status()
    self.queue_draft_changed()
    if preview:self.enable_sampling_if_needed()
    self.status.set('Параметры добавлены в черновик.'+(' Часть параметров отсутствует в записи.' if len(parameter_notes(self,s))>1 else ''))

def parameter_notes(self,s):
    req=s.get('request') or {};settings={**req.get('settings',{}),**s.get('settings',{})}
    mode=s['mode']
    expected={'line':('line_points',),'plane':('plane_points','plane_width_a','sample_gradient'),
              'topology':('padding_a','seed_spacing_a','cp_rho_floor','cp_maxiter','gradient_tolerance','path_step_a','path_length_a'),
              'isosurface':('spacing_a','padding_a','isovalue','both_signs')}.get(mode,('analysis_method',))
    known=[f'{self.parameter_labels.get(k,k)}: {settings[k]}' for k in expected if k in settings]
    missing=[k for k in expected if k not in settings]
    if mode in ('line','plane') and not req.get('points_a'):missing.append('A/B/C')
    return ['Параметры: '+(' · '.join(known) or 'не сохранены')]+(['Не сохранено: '+', '.join(missing)] if missing else [])

def new_contour(self):
    from fglab_core.density_grid_cache import candidate
    if not self.summary or not candidate(self.folder,self.summary):raise ValueError('Сохранённая объёмная сетка недоступна.')
    value,accepted=QInputDialog.getText(self,'Новое изозначение','Изозначение',text=str(self.summary.get('isovalue','')))
    if not accepted:return
    import math
    iso=float(value.replace(',','.'))
    if not math.isfinite(iso) or not iso:raise ValueError('Изозначение должно быть конечным и ненулевым.')
    self.take_parameters(preview=False);self.values['isovalue'].set(str(iso));self._grid_hint=Path(self.folder)
    self.update_gate();self.status.set('Введите параметры контура и нажмите «Рассчитать». Совместимость сетки проверяется при запуске.')

def document(self):
    if not self.ready:return self.saved
    d=self.capture_draft()
    d['atomic_analysis']['threshold']=self.analysis_vars['threshold'].get()
    d.update({'fukui_sources':deepcopy(self.fukui_sources),'source':self.source.get(),'source_index':self.source_index.get(),
              'variant':self.source_key[3] if self.source_key else 'input',
              'wave_folder':str(self.wave_folder) if self.wave_folder else None,
              'result':str(self.folder) if self.folder else None,'domain':self.domain(),
              'post_workflow':{'version':1,'tool':self.tool,
                               'view':self.view_key(self.return_page if self._sampling_preview else self.views.currentWidget()),
                               'result_filter':bool(self.result_filter.currentData()),
                               'fukui_sources':[{'source':p,'states':deepcopy(s)} for p,s in self.fukui_sources.items()],
                               'plot':deepcopy(getattr(self,'plot_options',{})) if self.summary else {},
                               'active_preview':bool(self._sampling_preview)}})
    return d

def restore(self,document):
    self.saved=document or {}
    if not self.ready:return
    d=self.saved
    self.fukui_sources=deepcopy(d.get('fukui_sources') or {})
    # Store paths also as values because ProjectStore only relocates values.
    for pair in (d.get('post_workflow') or {}).get('fukui_sources',[]):
        if isinstance(pair,dict) and pair.get('source') and isinstance(pair.get('states'),dict):
            self.fukui_sources[str(pair['source'])]=deepcopy(pair['states'])
    if not self.app.defer_startup_data('saved-source',lambda:self.restore_source(d)):
        self.restore_source(d)

def restore_source(self,d):
    old_binding=self._binding;self._binding=True
    try:
        if d.get('source') and Path(d['source']).is_file():
            self.source.set(d['source']);self.source_index.set(d.get('source_index',0));self.catalog.refresh()
            self.select_source(preserve=True)
            i=next((i for i,r in enumerate(self.variant_rows) if r['id']==d.get('variant')),self.variant.currentIndex())
            self.variant.setCurrentIndex(i);self.select_variant(preserve=True)
            i=next((i+1 for i,r in enumerate(self.wave_rows) if str(r['folder'])==d.get('wave_folder')),0 if 'wave_folder' in d and not d['wave_folder'] else self.wave.currentIndex())
            self.wave.setCurrentIndex(i);self.select_wave()
        state=d.get('post_workflow') or {}
        self.result_filter.setCurrentIndex(1 if state.get('result_filter') else 0)
        mode=d.get('domain','line')
        field=d.get('field',FIELDS['density'][0])
        key=next((k for k,v in FIELDS.items() if v[0]==field),'density')
        tool=state.get('tool')
        if tool not in TOOLS:tool=tool_for(mode,key)
        self.tool=tool;draft=default_for(self,tool)
        draft.update({k:v for k,v in d.items() if k in draft and k not in ('settings','atomic_analysis')})
        draft['settings'].update(d.get('settings') or {})
        draft['atomic_analysis'].update(d.get('atomic_analysis') or {})
        if 'ring_mode' not in d and draft['atomic_analysis'].get('rings'):draft['ring_mode']='Вручную'
        if mode in LABELS:draft['field']=LABELS[mode]
        elif mode=='topology':draft['field']='Топология'
        if mode in DOMAINS.values():draft['render_mode']=next(k for k,v in DOMAINS.items() if v==mode)
        elif draft.get('render_mode') not in DOMAIN_ALIASES:draft['render_mode']='Изоповерхность'
        if draft.get('field') not in [v[0] for v in FIELDS.values()]+list(LABELS.values())+['Топология']:
            draft['field']=default_for(self,tool)['field']
        self.apply_draft(draft);self.save_draft()
        if 'threshold' in (d.get('atomic_analysis') or {}):self.analysis_vars['threshold'].set(d['atomic_analysis']['threshold'])
        result=d.get('result') or d.get('qt_result_folder')
        if result and (Path(result)/'summary.json').is_file():
            self.load_result(result,adopt=False,view=state.get('view') or d.get('qt_view'),restore_state=state)
        elif state.get('active_preview'):self.scheduler.call_later(0,self.schedule_sampling_preview)
    finally:self._binding=old_binding
    self.update_recipe();self.update_viewer();self.render_results()
