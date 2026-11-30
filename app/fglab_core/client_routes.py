"""UI routing to the local executor; only explicit quantum/KMC prep is queued."""
from pathlib import Path
import json,uuid
from .client_compute import executor

def start_hirshfeld(panel,data):
    app=panel.app;panel._density_token=None
    def local(request):
        def loaded(folder):
            panel.load_result(folder)
            if data['settings'].get('hirshfeld_esp'):
                # ESP is an existing heavy workflow; never hidden in local surface construction.
                job={'mode':'hirshfeld_esp','source_surface':str(folder),'settings':data['settings']};directory=app.store.job();file=directory/'input.json';file.write_text(json.dumps(job,ensure_ascii=False,indent=2),encoding='utf8');app.launch(['--intermol',str(file)],file)
        executor(app).submit('hirshfeld','hirshfeld',request,loaded)
    if data['settings'].get('hirshfeld_density','thakkar')=='hf':
        from .client_science import find_atomic_references
        reference=find_atomic_references(app,data)
        if reference:data['reference_folder']=reference
        else:
            token=uuid.uuid4().hex;panel._density_token=token;identity=app.store.identity
            def completed(job):
                if app.store.identity!=identity or panel._density_token!=token:return
                frozen=json.loads((Path(job['base'])/'input.json').read_text(encoding='utf8'))
                if frozen.get('client_token')!=token:return
                reference=job.get('markers',{}).get('DONE')
                if reference:panel._density_token=None;local({**data,'reference_folder':reference})
            app.atomic_density_finished=completed
            request={'cif':data['cif'],'settings':data['settings'],'client_token':token};directory=app.store.job();file=directory/'input.json';file.write_text(json.dumps(request,ensure_ascii=False,indent=2),encoding='utf8');app.launch(['--atomic-density',str(file)],file);return
    local(data)

def start_exciton(panel,stage,interactive=False):
    app=panel.app
    if getattr(panel,'_local_timer',None):panel.scheduler.cancel(panel._local_timer);panel._local_timer=None
    try:
        if not Path(panel.cif.get()).is_file():raise ValueError('Выберите CIF.')
        data={'stage':stage,'cif':panel.cif.get(),'settings':panel.settings()}
        if stage=='states':panel.submit(data);return True
        data['settings']={**(panel.summary or {}).get('settings',{}),**data['settings']}
        if not panel.folder or not (panel.folder/'states.json').is_file():raise ValueError('Сначала рассчитайте TDDFT/TDA на сервере или откройте сохранённые состояния.')
        data['source_folder']=str(panel.folder);data['stage']='rates' if stage in ('rates','transport') else 'spectrum'
        if stage in ('rates','transport'):data['settings']['mode']='Транспорт'
        def loaded(folder):
            if stage=='transport':
                request={**data,'stage':'kmc','source_folder':str(folder)};panel.submit(request)
            else:panel.load(folder)
        executor(app).submit(panel.kind,'exciton',data,loaded,silent=interactive);return True
    except Exception as error:
        if interactive:app.status.set(str(error))
        else:panel.guarded('Экситоны',lambda:(_ for _ in ()).throw(error))

def schedule_exciton(panel):
    if getattr(panel,'_ae_restoring',False) or getattr(panel.app,'_restoring_project',False) or not panel.folder:return
    timer=getattr(panel,'_local_timer',None)
    if timer:panel.scheduler.cancel(timer)
    stage='rates' if panel.values['mode'].get()=='Транспорт' else 'spectrum'
    panel._local_timer=panel.scheduler.call_later(650,lambda:start_exciton(panel,stage,True))

def reprocess_transport(panel,interactive=False):
    app=panel.app
    if getattr(panel,'_local_timer',None):panel.scheduler.cancel(panel._local_timer);panel._local_timer=None
    try:
        if not panel.folder or not panel.summary:raise ValueError('Откройте рассчитанную электронную сеть транспорта.')
        settings={**panel.summary['settings'],**{k:v.get() for k,v in panel.values.items()}};settings['site_energies']=panel.site.get();settings['site_charge_method']={'MBIS':'mbis','CHELPG':'chelpg','Mulliken':'mulliken','Löwdin':'lowdin'}[panel.site_charge.get()]
        settings['central']=int(settings['central'])-1
        for key in ('temperature_k','lambda_hole_ev','lambda_electron_ev','cutoff_a','embedding_cutoff_a','ewald_real_cut_a','site_tolerance_ev'):settings[key]=float(settings[key])
        settings['ewald_kmax']=int(settings['ewald_kmax'])
        if panel.contact_rows:settings['selected_contact_keys']=[p['key'] for i,p in enumerate(panel.contact_rows) if i in panel.contact_enabled]
        source=panel.cif.get() or panel.summary.get('source_cif')
        executor(app).submit('charge-transport','charge-transport',{'cif':source,'source_folder':str(panel.folder),'settings':settings},panel.load,silent=interactive)
    except (ValueError,TypeError,KeyError) as error:
        if not interactive:
            panel.guarded('Подвижность',lambda:(_ for _ in ()).throw(error))

def schedule_transport(panel):
    if getattr(panel,'_transport_loading',False) or getattr(panel.app,'_restoring_project',False) or not panel.summary:return
    timer=getattr(panel,'_local_timer',None)
    if timer:panel.scheduler.cancel(timer)
    panel._local_timer=panel.scheduler.call_later(650,lambda:reprocess_transport(panel,True))
