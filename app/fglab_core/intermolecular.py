"""Cancellable inter-molecular workflows with independent process workspaces."""
from pathlib import Path
from types import SimpleNamespace
import json,os,traceback,hashlib
import numpy as np
from .models import InputError
from .projects import create_result_folder,project_name
from .project_store import atomic_json
from .task_messages import event,WRITE_LOCK

def occ_dimer(a,b,settings,folder):
    from .occ_engine import prepare_workspace,prepare_scf,write_lua,process_options
    from .interaction import InteractionSettings
    from .theory import calibrated_theory
    import subprocess
    folder=Path(folder).resolve();work=folder/'occ';binary=prepare_workspace(work)
    s=InteractionSettings(functional=settings['functional'],basis=settings['basis'],cores=int(settings['cores']),memory_gb=float(settings['memory_gb']),periodic=False,output=str(folder),model=settings.get('model','Custom')).validate()
    monomers=[{**m,'name':name,'charge':int(m.get('charge',0)),'multiplicity':int(m.get('multiplicity',1))} for m,name in ((a,'A'),(b,'B'))]
    paths,metadata=prepare_scf(binary,work,monomers,s,lambda x:None)
    script='''local cfg=dofile(arg[1])
occ.set_num_threads(cfg.threads)
occ.set_data_directory("engine_data")
local a=occ.Wavefunction.load(cfg.a)
local b=occ.Wavefunction.load(cfg.b)
local model
if cfg.model=="Custom" then model=occ.CEParameterizedModel() else model=occ.ce_model_from_string(cfg.model) end
local e=occ.CEModelInteraction(model):compute(a,b)
print(string.format("FGLAB_PAIR %.15g %.15g %.15g %.15g %.15g",e.coulomb_kjmol,e.polarization_kjmol,e.dispersion_kjmol,e.exchange_repulsion_kjmol,e.total_kjmol))
'''
    (work/'pair.lua').write_text(script,encoding='ascii');write_lua(work/'pair_input.lua',{'a':paths[0],'b':paths[1],'threads':s.cores,'model':s.model})
    with (work/'pair.log').open('w',encoding='utf8') as log:
        p=subprocess.run([str(binary),'--verbosity=0','lua','pair.lua','pair_input.lua'],cwd=work,stdout=log,stderr=subprocess.STDOUT,**process_options(s.cores))
    lines=(work/'pair.log').read_text(encoding='utf8').splitlines();marker=next((v for v in lines if v.startswith('FGLAB_PAIR ')),None)
    if p.returncode or not marker:raise InputError('OCC не завершил расчёт пары; см. pair.log.')
    values=list(map(float,marker.split()[1:]))
    if len(values)!=5 or not np.isfinite(values).all():raise InputError('OCC вернул некорректные энергии пары.')
    return dict(zip(['electrostatic','polarization','dispersion','exchange_repulsion','total_kjmol'],values),model=s.model,scf=metadata)

def pair_job(job):
    a,b,settings,folder=job
    if settings.get('engine','occ')=='occ':return occ_dimer(a,b,settings,folder)
    from .quantum_pairs import supermolecule
    return supermolecule(a,b,settings,folder,settings.get('counterpoise',False))

def run(data,log=print):
    if data.get('mode')=='nfhsa':
        from .nfhsa import run as nf_run
        return nf_run(data,log)
    if data.get('mode')=='hirshfeld_esp':
        from .hirshfeld_esp import run as esp
        return esp(data,log)
    from .crystal import read_crystal
    from .contacts import all_contacts
    from .catalog import basis_name,method_name
    settings={**data['settings'],'basis':basis_name(data['settings']['basis']),'functional':method_name(data['settings']['functional'])};data={**data,'settings':settings};mode=data['mode']
    if mode=='hirshfeld':
        from .hirshfeld_cache import find_latest
        cached=find_latest(data)
        if cached:
            log('Повторно используется поверхность Хиршфельда: '+str(cached))
            if settings.get('hirshfeld_esp',False):
                from .hirshfeld_esp import run as esp
                return esp({'mode':'hirshfeld_esp','source_surface':str(cached),'settings':settings},log)
            event(log,'finish',status='completed',message='Повторно использована готовая поверхность Хиршфельда.');return cached
    folder=create_result_folder(settings['output'],project_name('',settings.get('project_name',''))+'_'+mode).resolve();status=folder/'STATUS.txt';status.write_text('RUNNING\n')
    with (folder/'run.log').open('w',encoding='utf8',buffering=1) as journal:
        original=log
        def log(message):
            with WRITE_LOCK:journal.write(str(message)+'\n');original(str(message))
        log('Результаты: '+str(folder));atomic_json(folder/'input.json',data)
        try:
            summary={'format':'FGLab-intermolecular','schema_version':1,'mode':mode,'settings':settings}
            if mode=='dimer':
                event(log,'phase',phase='interaction',message='Расчёт димера: электронная плотность мономеров и энергия пары')
                from .docking import write_xyz
                a,b=data['a'],data['b']
                distance=np.linalg.norm(np.asarray(a['xyz_a'])[:,None]-np.asarray(b['xyz_a'])[None,:],axis=-1).min()
                if distance<.35:raise InputError('Атомы разных молекул ближе 0.35 Å.')
                summary.update(a=a,b=b,result=pair_job((a,b,settings,folder)))
                for key in ('dimer_kind','dimer_entry_id'):
                    if key in data:summary[key]=data[key]
                write_xyz(folder/'dimer.xyz',a['elements']+b['elements'],np.array(a['xyz_a']+b['xyz_a']),'FGLab dimer')
            else:
                crystal=read_crystal(data['cif'],data.get('block',''));summary['cell_a']=crystal.cell.tolist();summary['source_cif']=data['cif'];summary['source_cif_sha256']=hashlib.sha256(Path(data['cif']).read_bytes()).hexdigest();summary['central']=int(data.get('central',0))
                if mode=='hirshfeld':
                    from .hirshfeld import run as surface
                    from .hirshfeld_cache import identity
                    atomic_json(folder/'hirshfeld-request.json',identity(data,crystal))
                    summary['hirshfeld']=surface(crystal,int(data.get('central',0)),settings,folder,log)
                elif mode=='framework':
                    pairs=all_contacts(crystal,float(settings.get('cutoff_a',4.)));summary['pairs']=[]
                    if not pairs:raise InputError('Нет межмолекулярных контактов в заданном радиусе.')
                    from .pair_symmetry import pair_orbits
                    groups=pair_orbits(crystal,pairs)
                    summary['centers_a']=[m.xyz.mean(axis=0).tolist() for m in crystal.instances]
                    summary['symmetry_reduction']={'method':'verified CIF space-group operations; unordered periodic pairs','tolerance_a':1e-4,'pairs_total':len(pairs),'pairs_unique':len(groups),'operations':crystal.symmetry_operations,'groups':[{'representative_key':pairs[g['representative']]['key'],'member_keys':[pairs[i]['key'] for i in g['members']],'multiplicity':len(g['members'])} for g in groups]}
                    log(f'Симметрия сетки: {len(pairs)} связей, {len(groups)} независимых димеров для расчёта.')
                    from .framework_jobs import plan,completed
                    execution=plan(settings,len(groups));summary['execution']=execution
                    workers=execution['workers'];threads=execution['threads_per_pair']
                    event(log,'phase',phase='interaction',completed=0,total=len(groups),unit='независимых димеров',message=f'Параллельно димеров: {workers}; потоков на димер: {threads}; память на димер: {execution["memory_gb_per_pair"]:.3g} ГБ')
                    jobs=[]
                    for i,group in enumerate(groups):
                        pair=pairs[group['representative']]
                        a={'elements':crystal.species[pair['species_i']].elements,'xyz_a':pair['xyz_a'],'charge':0,'multiplicity':1};b={'elements':crystal.species[pair['species_j']].elements,'xyz_a':pair['xyz_b'],'charge':0,'multiplicity':1}
                        resources={**settings,'cores':threads,'memory_gb':execution['memory_gb_per_pair']};jobs.append((a,b,resources,folder/f'pair_{i:04d}'))
                    done=0
                    for i,energy in completed(jobs,execution):
                        group=groups[i]
                        for member in group['members']:summary['pairs'].append({**pairs[member],'energy':energy,'symmetry_group':i,'representative_key':pairs[group['representative']]['key'],'symmetry_multiplicity':len(group['members'])})
                        summary['pairs'].sort(key=lambda p:tuple(p['key']));atomic_json(folder/'framework.partial.json',summary);done+=1
                        event(log,'progress',phase='interaction',completed=done,total=len(groups),unit='независимых димеров',message=f"Сетка: {done}/{len(groups)} независимых димеров; восстановлено {len(summary['pairs'])}/{len(pairs)} связей")
                    summary['centers_a']=[m.xyz.mean(axis=0).tolist() for m in crystal.instances]
                else:raise InputError('Неизвестный межмолекулярный режим.')
            atomic_json(folder/'summary.json',summary);status.write_text('COMPLETE\n')
            if mode=='hirshfeld' and settings.get('hirshfeld_esp',False):
                from .hirshfeld_esp import run as esp
                return esp({'mode':'hirshfeld_esp','source_surface':str(folder),'settings':settings},log)
            event(log,'finish',status='completed',message='Межмолекулярный расчёт завершён.');return folder
        except BaseException:
            complete=status.read_text().strip()=='COMPLETE'
            if not complete:status.write_text('FAILED\n')
            (folder/('esp-error.txt' if complete else 'error.txt')).write_text(traceback.format_exc(),encoding='utf8');raise
