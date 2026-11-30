"""SCF preparation, parallel native pair kernels and durable scan results."""
from pathlib import Path
from . import __version__
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
from dataclasses import asdict
import json,threading,time,traceback
import numpy as np
from .docking import DockingState
from .interaction import InteractionSettings,COMPONENTS,prepare_geometry,scan_points,periodic_xy
from .occ_engine import OCCSession,OCC_VERSION,prepare_workspace,prepare_scf
from .projects import create_result_folder,project_name
from .task_messages import event,WRITE_LOCK
from .interaction_boundary import cell_ranges,scan_lattice,describe,label as boundary_label

def run(state,settings,log=print):
    settings.validate()
    if settings.engine=='charges':
        from .charge_interaction import run as run_charges
        return run_charges(state,settings,log)
    monomers=prepare_geometry(state,settings)
    folder=create_result_folder(settings.output,project_name(state.surface.source,settings.project_name)+'_interaction')
    status=folder/'STATUS.txt';status.write_text('RUNNING\n')
    original_log=log;journal=(folder/'run.log').open('w',encoding='utf8',buffering=1)
    def log(message):
        with WRITE_LOCK:journal.write(str(message)+'\n');original_log(str(message))
    log('Результаты взаимодействия: '+str(folder))
    log('OCC: полный расчёт электростатики, поляризации, дисперсии и обменного отталкивания.')
    for label,warnings in (('Хозяин',state.surface.surface_info.get('warnings',[])),('Гость',state.molecule.warnings)):
        for warning in warnings:log(f'ВНИМАНИЕ · {label}: {warning}')
    (folder/'input.json').write_text(json.dumps({'format':'FGLab-interaction','schema_version':1,
        'settings':settings.to_dict(),'docking':state.to_dict()},ensure_ascii=False,indent=2),encoding='utf8')
    work=folder/'quantum';sessions=[];lock=threading.Lock();local=threading.local();started=time.time()
    try:
        event(log,'plan',counts={'scf_total':len(monomers),'scf_done':0,'point_total':1 if settings.mode=='point' else settings.nx*settings.ny,'point_done':0})
        binary=prepare_workspace(work)
        paths,scf_metadata=prepare_scf(binary,work,monomers,settings,log)
        points=scan_points(state,settings);count=len(points)
        lattice=scan_lattice(state,settings);boundary=describe(state,settings);ranges=cell_ranges(state,settings)
        from .occ_resources import plan
        resources=plan(settings.cores,count,settings.memory_gb,wavefunction_bytes=sum((work/p).stat().st_size for p in paths))
        workers,threads=resources['workers'],resources['threads']
        log(f"План памяти OCC: бюджет {resources['memory_budget_gb']:.2f} ГБ; оценка на процесс {resources['estimated_worker_gb']:.2f} ГБ. Число процессов ограничено CPU и памятью.")
        rotation=state.pose.rotation();rotated=np.asarray(monomers[-1]['xyz_a'])@rotation.T
        config={'model':settings.model,'wavefunctions':paths,'instances':state.surface.instances,
                'point_count':count,
                'rotation':rotation.tolist(),'z_a':state.pose.gap_a-float(rotated[:,2].min()),
                'lattice':state.surface.lattice.tolist(),'periodic':settings.periodic,
                'repeats_1':state.repeats_1,'repeats_2':state.repeats_2,
                'cell_bounds':[[r.start,r.stop-1] for r in ranges],'max_shell':settings.max_shell,
                'tolerance':settings.tolerance_kjmol,'scales':settings.scales.tolist(),'threads':threads,
                'enabled':[True]*4}
        raw=np.full((count,4),np.nan);total=np.full(count,np.nan);tail=np.full(count,np.nan)
        shells=np.zeros(count,int);pairs=np.zeros(count,int);converged=np.zeros(count,bool);errors={};histories={}
        log(f'Взаимодействие: {count} точек; {workers} процессов × {threads} потоков OCC; '+boundary_label(state,settings))
        event(log,'phase',phase='interaction',completed=0,total=count,unit='точек',message=f'{workers} процессов × {threads} потоков; '+boundary_label(state,settings))
        def calculate(index):
            try:
                if not hasattr(local,'session'):
                    with lock:
                        worker_id=len(sessions)
                        session=OCCSession(binary,work,config,worker_id,threads,log);sessions.append(session);local.session=session
                xy=periodic_xy(points[index,2:4],state.surface.lattice) if settings.periodic else points[index,2:4]
                return index,local.session.evaluate(index,xy),None
            except Exception as error:return index,None,str(error)
        with (folder/'completed_points.jsonl').open('w',encoding='utf8',buffering=1) as checkpoint:
            with ThreadPoolExecutor(max_workers=workers) as executor:
                pending=iter(range(min(workers,count),count));futures={executor.submit(calculate,index) for index in range(min(workers,count))}
                done=0
                while futures:
                    ready,_=wait(futures,return_when=FIRST_COMPLETED)
                    future=next(iter(ready));futures.remove(future)
                    index,result,error=future.result();done+=1
                    if error:errors[str(index)]=error
                    else:
                        raw[index]=result['raw'];total[index]=result['total'];tail[index]=result['tail']
                        shells[index]=result['shell'];pairs[index]=result['pairs'];converged[index]=result['converged'];histories[str(index)]=result['history']
                    checkpoint.write(json.dumps({'index':index,'u_v_x_y':points[index].tolist(),'result':result,'error':error},ensure_ascii=False,allow_nan=False)+'\n')
                    log(f'Точка {done}/{count}: '+('ошибка: '+error if error else f'E = {result["total"]:.6f} кДж/моль; '+('PBC оценка сошлась' if result['converged'] and settings.periodic else 'PBC не сошлась' if settings.periodic else 'конечный фрагмент')))
                    if result:
                        components=np.asarray(result['raw'],float)*settings.scales
                        labels=('электростатика','поляризация','дисперсия','обменное отталкивание')
                        log(f'Точка {index+1}, компоненты кДж/моль: '+ '; '.join(f'{labels[k]} {components[k]:.6f}' for k,key in enumerate(COMPONENTS) if key in settings.components))
                    event(log,phase='interaction',completed=done,total=count,unit='точек',counts={'point_done':done,'failed_points':len(errors)},
                          message=f'Точка {index+1}: '+('ошибка: '+error if error else f'E={result["total"]:.6f} кДж/моль; пар {result["pairs"]}'+(f'; оболочка {result["shell"]}' if settings.periodic else '')))
                    next_index=next(pending,None)
                    if next_index is not None:futures.add(executor.submit(calculate,next_index))
        event(log,'phase',phase='export',completed=0,total=1,unit='экспорт',message='Сохранение энергий, компонент и карт')
        # Omitted contributions are absent, never physical zero energies.
        raw[:,[k for k,key in enumerate(COMPONENTS) if key not in settings.components]]=np.nan
        scaled=raw*settings.scales;good=np.isfinite(total)
        final_status='COMPLETE' if good.all() and converged.all() else 'PARTIAL_FAILED_POINTS' if errors else 'PRELIMINARY_PBC_NOT_CONVERGED'
        summary={'format':'FGLab-interaction-result','schema_version':1,'version':__version__,'engine':'OCC '+OCC_VERSION,
                 'model':settings.model,'settings':settings.to_dict(),'scf':scf_metadata,'status':final_status,
                 'points':count,'successful_points':int(good.sum()),'converged_points':int((good&converged).sum()),
                 'workers':workers,'resource_plan':resources,'threads_per_worker':threads,'elapsed_seconds':time.time()-started,
                 'components':list(COMPONENTS),'selected_components':settings.components,
                 'total_definition':'sum of all four scaled components',
                 'kernel_scope':'OCC 0.9.5 complete four-component pair kernel',
                 'scales':settings.scales.tolist(),'errors':errors,
                 'lattice_a':lattice.tolist(),'boundary':boundary,'pose':asdict(state.pose),'periodic_shell_history':histories,
                 'cif_disorder':{'surface':state.surface.surface_info.get('cif_disorder',{}),'guest':state.molecule.disorder_info},
                 'model_scope':('2D periodic substrate; ' if settings.periodic else 'Fixed finite substrate; ')+ 'Rigid isolated-monomer SCF; pairwise CE energies summed guest vs substrate, no factor 1/2; pairwise polarization (no collective field cross terms); open normal, one guest, no repeated guest layer.',
                 'pbc_convergence':None if not settings.periodic else 'Neutral cells and guest; symmetric complete-cell shells 0,1,2,4,...; L1 scaled-component change at doubled radius below tolerance twice. Asymptotic tail indicator, not a rigorous error bound. Reported energies are direct finite-shell sums, no extrapolation.',
                 'scan_coordinates':'u=i/nx,v=j/ny; X,Y=(u,v) @ lattice, cell origin included, far edges excluded; pose X,Y ignored in scan; gap and Rz Ry Rx retained.'}
        (folder/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
        np.savez_compressed(folder/'interaction.npz',points=points,raw_kjmol=raw,scaled_kjmol=scaled,total_kjmol=total,
                            tail_kjmol=tail,shells=shells,pairs=pairs,converged=converged,lattice_a=lattice)
        header='X_A Y_A E_total_kJ_mol E_electrostatic_kJ_mol E_polarization_kJ_mol E_dispersion_kJ_mol E_exchange_repulsion_kJ_mol u v gap_A PBC_tail_indicator_kJ_mol shell pair_count converged'
        table=np.column_stack([points[:,2:4],total,scaled,points[:,:2],np.full(count,state.pose.gap_a),tail,shells,pairs,converged.astype(int)])
        np.savetxt(folder/'interaction.dat',table,fmt='%.12e',header='FGLab '+settings.model+'; '+final_status+'; '+boundary_label(state,settings)+'; boundary convergence assessed='+str(settings.periodic)+'\n'+header)
        np.savetxt(folder/'interaction_raw.dat',np.column_stack([points[:,2:4],raw]),fmt='%.12e',header='Unscaled kJ/mol: X_A Y_A electrostatic polarization dispersion exchange_repulsion')
        for index,key in enumerate(('total',*COMPONENTS)):
            if key!='total' and key not in settings.components:continue
            values=total if index==0 else scaled[:,index-1]
            np.savetxt(folder/f'energy_{key}.dat',np.column_stack([points[:,2:4],values]),fmt='%.12e',header=f'X_A Y_A E_{key}_kJ_mol; {final_status}')
        if settings.mode=='scan':render_scan(folder,points,scaled,total,settings,lattice)
        status.write_text(final_status+'\n');log('INTERACTION_DONE '+str(folder))
        event(log,phase='export',completed=1,total=1,unit='экспорт',message='Результаты и журнал сохранены')
        event(log,'finish',status='failed' if errors else 'completed' if final_status=='COMPLETE' else 'preliminary',
              message=f'Готовых точек {int(good.sum())}/{count}; '+('оценка PBC не сошлась' if final_status=='PRELIMINARY_PBC_NOT_CONVERGED' else final_status))
        if errors:raise RuntimeError(f'{len(errors)} точек завершились с ошибкой. Остальные результаты сохранены: {folder}')
        return folder
    except BaseException:
        if status.read_text().strip()=='RUNNING':status.write_text('FAILED\n')
        (folder/'error.txt').write_text(traceback.format_exc(),encoding='utf8');raise
    finally:
        for session in sessions:session.close()
        journal.close()

def render_scan(folder,points,scaled,total,settings,lattice):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from .interaction_plot import energy_map
    for index,key in enumerate(('total',*COMPONENTS)):
        if key!='total' and key not in settings.components:continue
        values=total if index==0 else scaled[:,index-1]
        if not np.isfinite(values).any():continue
        figure=Figure(figsize=(7,5.5));FigureCanvasAgg(figure);ax=figure.add_subplot(111)
        plot=energy_map(ax,points,values,settings.nx,settings.ny,settings.periodic,lattice)
        figure.colorbar(plot,ax=ax,label='kJ/mol');ax.set(xlabel='X / angstrom',ylabel='Y / angstrom',title=settings.model+' · '+key)
        ax.set_aspect('equal',adjustable='box');figure.tight_layout();figure.savefig(folder/f'energy_{key}.png',dpi=150)
