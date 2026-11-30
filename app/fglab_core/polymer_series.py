"""Bounded, resumable server coordinator; QC remains in molecule_workflow.

The client's lifetime is irrelevant. A task owns its repeat/rules, ordinary
molecular child results and a checkpoint after every stage and failure.
"""
from pathlib import Path
import copy,json,time,uuid,shutil,os,math
from .project_store import atomic_json
from .polymer_geometry import build,identity,as_calculation
from .polymer_analysis import extract,extrapolate
from .polymer_protocol import series_schedule,validate_target


def run(data,log=print):
    names=('FGLAB_QC_MAX_TASKS','FGLAB_QC_TASKS_STARTED','FGLAB_QC_DEADLINE')
    before={name:os.environ.get(name) for name in names}
    try:return _run(data,log)
    finally:
        for name,value in before.items():
            if value is None:os.environ.pop(name,None)
            else:os.environ[name]=value

def _run(data,log):
    if data.get('operation')=='prepare':
        from .polymer_native import run as prepare
        return prepare(data,log)
    from geometry_editor.io import save_project
    from .molecule_workflow import run as molecular_run
    from .orca_runtime import discover
    s=data['settings'];options=data['series'];start=int(options.get('start',1));maximum=int(options.get('maximum',16));max_atoms=int(options.get('max_atoms',3000));max_tasks=int(options.get('max_tasks',30));hours=float(options.get('max_hours',24))
    if start<1 or maximum<start or max_atoms<1 or max_tasks<1 or hours<=0:raise ValueError('Проверьте конечные бюджеты серии.')
    validate_target(data['template'],options);schedule=iter(series_schedule(options))
    engine=discover();stamp=Path(engine.executable).stat();backend={'version':engine.version,'executable_size':stamp.st_size,'executable_mtime_ns':stamp.st_mtime_ns}
    clean=copy.deepcopy(data['template']);clean.pop('geometry_reference',None);clean.pop('molecule',None)
    for block in [clean.get('settings',{})]+[p.get('settings',{}) for p in clean.get('properties',[])]:
        for key in ('output','project_root','project_name','geometry_constraints'):block.pop(key,None)
    clean={k:v for k,v in clean.items() if k in ('settings','properties','optimize','single_point')}
    protocol=identity({'repeat':data['repeat'],'rule':data['rule'],'template':clean,'mm':options.get('mm','none'),'mm_steps':int(options.get('mm_steps',1000)),'charge_mode':options.get('charge_mode','fixed'),'state':options.get('state_selection',{}),'backend':backend})
    ident=uuid.uuid4().hex[:12];output=Path(s['output']);folder=output/('polymer-'+ident);folder.mkdir(parents=True);inputs=folder/'geometries';inputs.mkdir(parents=True)
    manifest={'format':'FGLab-polymer-series','schema':1,'id':ident,'root':str(folder),'protocol':protocol,'backend':backend,'repeat':data['repeat'],'rule':data['rule'],'series':options,'template':clean,'points':[],'status':'running','started':time.time(),'execution_location':'server','normalization':'finite isolated oligomer; energies eV, alpha/n a.u.; no periodic band structure','references':[{'doi':'10.1021/ct4009975','purpose':'oligothiophene chain-length dependence; method dependence must be assessed'}]}
    def checkpoint(status=None):
        if status:manifest['status']=status
        manifest['orca_tasks_started']=int(os.environ.get('FGLAB_QC_TASKS_STARTED','0'))
        manifest['elapsed_s']=time.time()-manifest['started'];atomic_json(folder/'polymer-series.json',manifest);atomic_json(folder/'summary.json',{**manifest,'mode':'polymer','settings':s});(folder/'STATUS.txt').write_text('COMPLETE\n' if manifest['status']!='running' else 'RUNNING\n',encoding='ascii')
    os.environ.update(FGLAB_QC_MAX_TASKS=str(max_tasks),FGLAB_QC_TASKS_STARTED='0',FGLAB_QC_DEADLINE=str(manifest['started']+hours*3600))
    checkpoint();cached={}
    source=data.get('source_folder')
    if source:
        try:old=json.loads((Path(source)/'polymer-series.json').read_text(encoding='utf8'))
        except (ValueError,OSError):old={}
        if old.get('protocol')==protocol:
            cached={p['n']:p for p in old['points'] if p.get('status')=='completed'}
            if options.get('selected_lengths'):
                scheduled=set(options['selected_lengths'])
                schedule=iter(sorted(scheduled|{n for n in cached if start<=n<=maximum}))
        else:log('Старый ряд не совпадает по звену/конформации/полному протоколу/ORCA; результаты сохранены, повторное использование отключено.')
    retry=set(options.get('selected_lengths') or []);manifest['orca_tasks_started']=0
    while True:
        if time.time()-manifest['started']>=hours*3600:checkpoint('budget-time');break
        n=next(schedule,None)
        if n is None:
            if manifest.get('analysis',{}).get('status')=='converged' and not manifest.get('convergence_confirmed'):manifest['analysis'].update(status='preliminary',reason='Не выполнена дополнительная проверка на существенно большей длине; увеличьте nmax.')
            checkpoint('maximum-length');break
        reuse_only=bool(retry and n not in retry)
        point={'n':n,'status':'running','branch':data['rule'].get('branch','controlled'),'state_rule':json.dumps(options.get('state_selection',{}),sort_keys=True),'theory_hash':protocol,'folders':[]};manifest['points'].append(point);checkpoint()
        try:
            log('Полимер · n='+str(n));m,meta=build(data['repeat'],data['rule'],n,max_atoms=max_atoms)
            saved=data.get('geometries',{}).get(str(n))
            if saved:
                from geometry_editor.model import Molecule
                from geometry_editor.io import load_file
                m=load_file(saved['file'])[0][0];meta=saved['metadata'];point['branch']=meta.get('branch','controlled')
                if len(m.atoms)>max_atoms:raise ValueError('Подготовленная версия превышает заданный бюджет атомов.')
            if not saved and len(m.atoms)>max_atoms:raise ValueError('Достигнут заданный бюджет атомов серии.')
            if meta.get('clashes') and options.get('mm','none')=='none':raise ValueError('Начальная геометрия имеет межзвенные наложения. Подготовьте конформацию/MM явно.')
            file=inputs/('n-'+str(n)+'.fgeom');save_project(m,file);atomic_json(file.with_suffix('.polymer.json'),meta);point.update(geometry_file=str(file),geometry_hash=identity(m.data()),metadata=meta)
            prior=cached.get(n)
            def usable(prior):
                if not prior or prior.get('input_geometry_hash',prior.get('geometry_hash'))!=point['geometry_hash']:return False
                entry=data.get('cache_geometries',{}).get(str(n))
                if not entry or not Path(entry).is_file() or not prior.get('folders'):return False
                try:
                    root=Path(source).resolve()
                    for name in prior['folders']:
                        origin=(root/name).resolve()
                        if not origin.is_relative_to(root) or (origin/'STATUS.txt').read_text().strip()!='COMPLETE':return False
                        if not isinstance(json.loads((origin/'summary.json').read_text(encoding='utf8')),dict):return False
                except (ValueError,OSError):return False
                if prior.get('prepared_geometry_hash'):
                    from geometry_editor.io import load_file
                    return prior['prepared_geometry_hash']==identity(load_file(entry)[0][0].data())
                return options.get('mm','none')=='none'

            point['input_geometry_hash']=point['geometry_hash'];point['input_metadata']=copy.deepcopy(meta)
            if saved:
                input_file=inputs/f'n-{n}-source.fgeom';shutil.copyfile(file,input_file)
                point['input_geometry_file']=str(input_file)
            if usable(prior) and not (retry and n in retry):
                prior_geometry=data.get('cache_geometries',{}).get(str(n))
                if not prior_geometry or not Path(prior_geometry).is_file():raise ValueError('Нет канонического FGEOM кэшированной точки.')
                from geometry_editor.io import load_file
                m=load_file(prior_geometry)[0][0];save_project(m,file)
                atomic_json(file.with_suffix('.polymer.json'),prior['metadata']);point['metadata']=prior['metadata']
                destination=folder/('cached-n-'+str(n));destination.mkdir()
                local_mapping={};original_root=Path(old.get('root',source));new_sources={}
                for j,value in enumerate(prior['folders']):
                    origin=Path(source)/value
                    if not (origin/'STATUS.txt').is_file() or (origin/'STATUS.txt').read_text().strip()!='COMPLETE':raise ValueError('Кэш точки неполон.')
                    dest=destination/str(j);shutil.copytree(origin,dest);local_mapping[str(original_root/value)]=str(dest);new_sources[value]=str(dest.relative_to(folder))
                    point['folders'].append(str(dest.relative_to(folder)))
                from .project_store import paths
                for f in destination.rglob('*.json'):
                    try:
                        content=json.loads(f.read_text(encoding='utf8'))
                        for old_path,new_path in sorted(local_mapping.items(),key=lambda p:-len(p[0])):content=paths(content,Path(old_path),Path(new_path))
                        content=paths(content,Path(prior['geometry_file']),file);atomic_json(f,content)
                    except (OSError,ValueError):pass
                point['value_sources']={k:new_sources[v] for k,v in prior.get('value_sources',{}).items() if v in new_sources}
                point.update(status='completed',values=prior['values'],reused=True,prepared_geometry_hash=identity(m.data()));checkpoint()
            else:
                if reuse_only:
                    manifest['points'].pop();continue
                if int(os.environ['FGLAB_QC_TASKS_STARTED'])>=max_tasks:
                    manifest['points'].pop();checkpoint('budget-tasks');break
                if options.get('mm','none')!='none':
                    if options['mm'] in ('gfn-ff','native-gfn2-xtb','native-spgfn2-xtb'):
                        from .polymer_native import optimize as native_prepare
                        m,meta=native_prepare(m,meta,options['mm'],s,folder/('prepare-n-'+str(n)),log)
                    else:
                        from .polymer_tasks import minimize
                        m,meta=minimize(m,meta,options['mm'],int(options.get('mm_steps',1000)))
                    save_project(m,file);atomic_json(file.with_suffix('.polymer.json'),meta)
                from geometry_editor.io import load_file
                point.update(prepared_geometry_hash=identity(load_file(file)[0][0].data()),metadata=meta)
                template=copy.deepcopy(data['template']);settings=template['settings'];settings.update({k:s[k] for k in ('cores','memory_per_core_mb','memory_gb') if k in s});settings.update(output=str(folder/('n-'+str(n))),project_root=str(output.parent),project_name='polymer-n-'+str(n))
                if options.get('charge_mode','fixed')=='graph':settings.update(charge=m.charge,multiplicity=m.multiplicity)
                from .geometry_constraints import polymer as constraints
                restrictions=json.dumps(constraints(m,meta));settings['geometry_constraints']=restrictions
                for property_row in template.get('properties',[]):property_row['settings']['geometry_constraints']=restrictions
                template.update(molecule=as_calculation(m,file).to_dict(),settings=settings,single_point=not template.get('optimize'))
                template['geometry_reference']=None
                folders=molecular_run(template,log)
                point['folders']=[str(Path(f).relative_to(folder)) for f in folders];point['values']={};point['value_sources']={}
                selected_state=copy.deepcopy(options.get('state_selection',{}));unit_of={r['id']:r['unit'] for r in meta['atom_map']};selected_state['chain_ends']=[[i for i,a in enumerate(m.atoms) if a.element!='H' and unit_of[a.id]==u] for u in (1,n)]
                if n==1:selected_state['chain_ends']=[[m.ids.index(meta['atom_map'][next(i for i,r in enumerate(meta['atom_map']) if r['source_id']==data['rule'][side])]['id'])] for side in ('head','tail')]
                for f in folders:
                    summary=json.loads((Path(f)/'summary.json').read_text(encoding='utf8'));values=extract(summary,n,selected_state)
                    if 'dipole_debye' in summary and 'dipole_debye' not in point:point['dipole_debye']=summary['dipole_debye']
                    for key,value in values.items():
                        if key not in point['values'] and math.isfinite(value):point['values'][key]=value;point['value_sources'][key]=str(Path(f).relative_to(folder))
                point.update(status='completed',reused=False);checkpoint()
            key=options.get('property','ks_gap_ev');manifest['analysis']=extrapolate(manifest['points'],key,absolute=float(options.get('absolute',.03)),relative=float(options.get('relative',.01)),min_points=int(options.get('min_points',6)))
            analysis=manifest['analysis']
            if analysis['status']=='converged':
                candidate=manifest.get('convergence_candidate')
                has_value=point['status']=='completed' and key in point.get('values',{})
                if candidate and has_value and n>=candidate['confirm_at'] and abs(analysis['limit']-candidate['limit'])<=2*analysis['tolerance']:
                    manifest['convergence_confirmed']=True
                    manifest['convergence_confirmation']={'property':key,'protocol':protocol,'state_selection':options.get('state_selection',{}),'charge_mode':options.get('charge_mode','fixed'),'absolute':float(options.get('absolute',.03)),'relative':float(options.get('relative',.01)),'min_points':int(options.get('min_points',6)),'verification_n':n}
                    if options.get('adaptive',True) and options.get('length_policy')!='fixed' and not retry:checkpoint('converged');break
                elif has_value and (candidate is None or n>=candidate['confirm_at']):manifest['convergence_candidate']={'n':n,'confirm_at':max(n+2,math.ceil(1.5*n)),'limit':analysis['limit']};manifest['convergence_confirmed']=False
            else:
                manifest['convergence_candidate']=None;manifest['convergence_confirmed']=False;manifest.pop('convergence_confirmation',None)
        except Exception as error:
            point['folders']=list(dict.fromkeys(point['folders']+[str(f.parent.relative_to(folder)) for f in (folder/('n-'+str(n))).rglob('summary.json') if (f.parent/'STATUS.txt').is_file() and (f.parent/'STATUS.txt').read_text().strip()=='COMPLETE']))
            point.update(status='failed',error=str(error));log('n='+str(n)+': '+str(error));checkpoint()
            if options.get('stop_on_error',True):checkpoint('budget-tasks' if 'бюджет ORCA' in str(error) else 'budget-time' if 'бюджет времени' in str(error) else 'error');break
        checkpoint()
    checkpoint();log('POLYMER_DONE '+str(folder));return folder
