"""Guest atomic charges in a slab's vacuum-referenced planar Green potential."""
from dataclasses import asdict
from pathlib import Path
import json,time,traceback
import numpy as np
from scipy.ndimage import map_coordinates
from .models import BOHR,HARTREE_KJMOL,Settings,Species,InputError
from .electrostatics import point_coefficients,mode_grid
from .interaction import prepare_geometry,scan_points,COMPONENTS
from .projects import create_result_folder,project_name
from .task_messages import event,WRITE_LOCK
from .interaction_boundary import cell_ranges,scan_lattice,describe,label

def periodic_energy(lattice_a,host_a,host_q,guest_a,guest_q,xy_a,size):
    lattice=np.asarray(lattice_a)/BOHR;host=np.asarray(host_a)/BOHR;guest=np.asarray(guest_a)/BOHR
    if abs(np.sum(host_q))>1e-6:raise InputError('2D PBC требует нейтральной ячейки поверхности.')
    reference=float(host[:,2].max())
    if guest[:,2].min()<=reference:raise InputError('Гость должен находиться над всеми атомами поверхности.')
    coeff=point_coefficients(lattice,host,host_q,reference,size);g,k,keep=mode_grid(lattice,size)
    values=np.zeros(int(keep.sum()),complex);gg=g[keep];kk=k[keep]
    for first in range(0,len(gg),512):
        last=first+512
        values[first:last]=np.exp(-kk[first:last,None]*(guest[:,2]-reference)[None,:]+1j*gg[first:last]@guest[:,:2].T)@guest_q
    coeff[keep]*=values
    # Neutral slab: potential on the upper vacuum side tends to zero.
    coeff[0,0]=0
    field=np.fft.ifft2(coeff).real*size**2
    uv=(np.asarray(xy_a)/BOHR)@np.linalg.inv(lattice)
    return map_coordinates(field,np.mod(uv,1).T*size,order=3,mode='grid-wrap',prefilter=True)*HARTREE_KJMOL

def finite_energy(host_a,host_q,guest_a,guest_q,xy_a):
    """Same Coulomb sum, batched scan points; scratch stays bounded."""
    host_a,host_q,guest_a,guest_q,xy_a=map(np.asarray,(host_a,host_q,guest_a,guest_q,xy_a))
    result=np.zeros(len(xy_a));budget=4*1024**2
    host_block=min(1024,max(1,budget//max(24*len(guest_q),1)))
    batch=max(1,min(32,budget//max(24*len(guest_q)*min(host_block,len(host_q)),1)))
    for first in range(0,len(xy_a),batch):
        xy=xy_a[first:first+batch];offset=np.column_stack([xy,np.zeros(len(xy))]);guest=guest_a[None,:,:]+offset[:,None,:]
        values=np.zeros(len(xy))
        for i in range(0,len(host_q),host_block):
            distance=np.linalg.norm(guest[:,:,None,:]-host_a[None,None,i:i+host_block,:],axis=3)
            if distance.min()<1e-6:raise InputError('Совпадающие заряды гостя и поверхности.')
            values+=np.sum(guest_q[None,:,None]*host_q[None,None,i:i+host_block]/distance,axis=(1,2))
        result[first:first+len(xy)]=values*BOHR*HARTREE_KJMOL
    return result

def finite_slab_energy(state,settings,host,host_q,guest,guest_q,points,log):
    from concurrent.futures import ThreadPoolExecutor
    from collections import deque
    a,b=cell_ranges(state,settings);count=len(a)*len(b);energy=np.zeros(len(points))
    # NumPy distance work releases the GIL. Keep one bounded queue and reduce
    # in cell-index order: worker completion order cannot change the sum.
    workers=max(1,min(int(settings.cores),count,int(float(settings.memory_gb)*1024**3*.25)//(32*1024**2)))
    event(log,'phase',phase='interaction',completed=0,total=count,unit='ячеек',message=label(state,settings)+f'; потоков {workers}')
    def calculate(cell):
        shift=np.r_[np.asarray(cell)@state.surface.lattice,0.]
        return finite_energy(host+shift,host_q,guest,guest_q,points[:,2:4])
    cells=((i,j) for i in a for j in b)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending=deque()
        for _ in range(workers):
            cell=next(cells,None)
            if cell is not None:pending.append(pool.submit(calculate,cell))
        done=0
        while pending:
            energy+=pending.popleft().result();done+=1
            event(log,phase='interaction',completed=done,total=count,unit='ячеек',message=f'Электростатика: окружение {done}/{count} ячеек; {len(points)} точек')
            cell=next(cells,None)
            if cell is not None:pending.append(pool.submit(calculate,cell))
    return energy

def run(state,settings,log=print):
    monomers=prepare_geometry(state,settings);folder=create_result_folder(settings.output,project_name(state.surface.source,settings.project_name)+'_electrostatic').resolve()
    status=folder/'STATUS.txt';status.write_text('RUNNING\n');started=time.time();original=log
    with (folder/'run.log').open('w',encoding='utf8',buffering=1) as journal:
        def log(text):
            with WRITE_LOCK:journal.write(str(text)+'\n');original(str(text))
        log('Результаты взаимодействия: '+str(folder))
        log('Электростатика атомных зарядов: ORCA '+settings.functional+'/'+settings.basis+'; '+settings.charge_method+'. Поляризация, дисперсия, обмен и перенос заряда отсутствуют.')
        (folder/'input.json').write_text(json.dumps({'format':'FGLab-interaction','schema_version':1,'settings':settings.to_dict(),'docking':state.to_dict()},ensure_ascii=False,indent=2),encoding='utf8')
        try:
            from .qc import run_scf
            quantum=Settings(orca_acceleration=settings.orca_acceleration,orca_grid=settings.orca_grid,solvation_model=settings.solvation_model,functional=settings.functional,basis=settings.basis,cores=settings.cores,memory_gb=settings.memory_gb,mode=settings.charge_method,density_grid=settings.density_grid,chelpg_step_a=settings.chelpg_step_a,chelpg_overage_a=settings.chelpg_overage_a)
            quantum.charges_only=True
            cache=Path(settings.output)/'_scf_cache' if settings.reuse_scf else folder/'private_cache'
            results=[];event(log,'plan',counts={'scf_total':len(monomers),'scf_done':0})
            for i,m in enumerate(monomers):
                species=Species(m['elements'],[f'{e}{j+1}' for j,e in enumerate(m['elements'])],np.asarray(m['xyz_a']),m['charge'],m['multiplicity'])
                result=run_scf(species,quantum,folder/'quantum'/f'molecule_{i+1}',cache,log);results.append(result)
                event(log,phase='scf',completed=i+1,total=len(monomers),unit='молекул',counts={'scf_done':i+1})
            qhost=np.concatenate([results[v['species']]['charges'] for v in state.surface.instances]);qguest=results[-1]['charges']
            host=state.surface.xyz.copy();guest=np.asarray(monomers[-1]['xyz_a'])@state.pose.rotation().T;guest[:,2]+=state.pose.gap_a-guest[:,2].min()
            points=scan_points(state,settings);history=[];error=None;converged=True
            lattice=scan_lattice(state,settings);boundary=describe(state,settings)
            log(label(state,settings))
            if settings.periodic:
                previous=None;size=settings.fft_size
                sizes=[];candidate=size
                while candidate<=settings.max_fft:sizes.append(candidate);candidate*=2
                cost=lambda n:int(n*n*np.log2(n));work_total=sum(map(cost,sizes));work_done=0
                event(log,'phase',phase='interaction',completed=0,total=len(sizes),unit='шагов FFT',work_completed=0,work_total=work_total,estimate_bound=True,message='Периодическая электростатика атомных зарядов')
                while size<=settings.max_fft:
                    energy=periodic_energy(state.surface.lattice,host,qhost,guest,qguest,points[:,2:4],size)
                    error=float(np.max(abs(energy-previous))) if previous is not None else None
                    history.append({'fft':size,'max_delta_kjmol':error});log(f'PBC FFT {size}×{size}: '+(f'ΔE={error:.8g} кДж/моль' if error is not None else 'начальная сетка'))
                    work_done+=cost(size)
                    event(log,phase='interaction',completed=len(history),total=len(sizes),unit='шагов FFT',work_completed=work_done,work_total=work_total,estimate_bound=True,message=f'Электростатика: FFT {size}×{size}')
                    if error is not None and error<=settings.tolerance_kjmol:break
                    previous=energy;size*=2
                converged=error is not None and error<=settings.tolerance_kjmol
            else:
                energy=finite_slab_energy(state,settings,host,qhost,guest,qguest,points,log)
            count=len(points);raw=np.full((count,4),np.nan);raw[:,0]=energy;tail=np.full(count,error if error is not None else 0.)
            final='COMPLETE' if converged else 'PRELIMINARY_PBC_NOT_CONVERGED'
            from . import __version__
            summary={'format':'FGLab-interaction-result','schema_version':1,'version':__version__,'engine':'ORCA / atomic charges','engine_type':'charges','model':'Атомные заряды · '+settings.charge_method.upper(),'settings':settings.to_dict(),'scf':[r['info'] for r in results],'status':final,'points':count,'successful_points':count,'converged_points':count if converged else 0,'elapsed_seconds':time.time()-started,'selected_components':['electrostatic'],'components':list(COMPONENTS),'scales':[1.,1.,1.,1.],'errors':{},'lattice_a':lattice.tolist(),'boundary':boundary,'pose':asdict(state.pose),'fft_history':history,'total_definition':'sum of guest q times surface potential; no factor 1/2','model_scope':('2D periodic substrate; ' if settings.periodic else 'Fixed finite substrate; ')+ 'Rigid isolated-monomer charges, no polarization, dispersion, exchange or charge transfer. One guest; open normal. Periodic mode only: neutral slab, upper vacuum potential = 0.','pbc_convergence':None if not settings.periodic else 'Maximum change in sampled energies after doubling planar Fourier grid. This is a numerical indicator, not a rigorous bound.','scan_coordinates':'u=i/nx, v=j/ny; X,Y=(u,v) @ lattice; far edges excluded.'}
            np.savez_compressed(folder/'interaction.npz',points=points,raw_kjmol=raw,scaled_kjmol=raw,total_kjmol=energy,tail_kjmol=tail,shells=np.zeros(count,int),pairs=np.zeros(count,int),converged=np.full(count,converged),lattice_a=lattice)
            (folder/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
            for key in ('total','electrostatic'):np.savetxt(folder/f'energy_{key}.dat',np.column_stack([points[:,2:4],energy]),header='X_A Y_A E_kJ_mol; '+final+'; '+label(state,settings)+'; boundary convergence assessed='+str(settings.periodic))
            np.savetxt(folder/'interaction.dat',np.column_stack([points,energy]),header='u v X_A Y_A electrostatic_kJ_mol; '+label(state,settings)+'; boundary convergence assessed='+str(settings.periodic))
            if settings.mode=='scan':
                from .interaction_pipeline import render_scan
                render_scan(folder,points,raw,energy,settings,lattice)
            log(f'Энергия: {energy[0]:.8f} кДж/моль' if count==1 else f'Скан: {count} точек; минимум {energy.min():.8f} кДж/моль; максимум {energy.max():.8f} кДж/моль')
            status.write_text(final+'\n');log('INTERACTION_DONE '+str(folder));event(log,'finish',status='completed' if converged else 'preliminary',message=final);return folder
        except BaseException:
            status.write_text('FAILED\n');(folder/'error.txt').write_text(traceback.format_exc(),encoding='utf8');raise
