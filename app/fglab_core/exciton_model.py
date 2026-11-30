"""Frenkel absorption and periodic continuous-time exciton random walks.

Energies eV, positions angstrom, dipoles e*bohr, rates s^-1. Diffusion is
converted A^2/s -> cm^2/s by 1e-16. No charge mobility or emission inference.
Frenkel, Phys. Rev. 37, 17 (1931); Forster, Ann. Phys. 437, 55 (1948);
Marcus, J. Chem. Phys. 24, 966 (1956); Gillespie, JPC 81, 2340 (1977).
"""
from dataclasses import dataclass
import math
import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from .models import BOHR,HARTREE_V,InputError
from .geometry_memory import require_memory

HBAR=6.582119569e-16
KB=8.617333262145e-5
COULOMB=14.3996454784255

@dataclass(frozen=True)
class ExcitedState:
    root:int
    energy_ev:float
    dipole_au:tuple
    oscillator_strength:float
    multiplicity:int
    label:str

@dataclass(frozen=True)
class ExcitonSite:
    instance:int
    shift:tuple
    species:int
    center_a:tuple
    energy_ev:float
    dipole_au:tuple

def point_dipole(mu_a,mu_b,displacement,epsilon=1.):
    r=np.asarray(displacement,float);distance=np.linalg.norm(r);epsilon=float(epsilon)
    if distance<1e-8 or epsilon<=0:raise InputError('Диполи: нужны различные центры и εopt>0.')
    a,b=np.asarray(mu_a)*BOHR,np.asarray(mu_b)*BOHR;n=r/distance
    return float(COULOMB*(a@b-3*(a@n)*(b@n))/(epsilon*distance**3))

def charge_coupling(xa,qa,xb,qb,epsilon=1.):
    xa,qa,xb,qb=map(lambda x:np.asarray(x,float),(xa,qa,xb,qb));value=0.
    if epsilon<=0 or xa.shape!=(len(qa),3) or xb.shape!=(len(qb),3):raise InputError('Неверные переходные заряды.')
    for start in range(0,len(xa),128):
        r=np.linalg.norm(xa[start:start+128,None]-xb[None],axis=-1)
        if np.any(r<1e-6):raise InputError('Перекрывающиеся эффективные переходные заряды.')
        value+=float(np.einsum('i,j,ij->',qa[start:start+128],qb,1/r))
    return COULOMB*value/epsilon

def extended_dipole(mu_a,mu_b,displacement,length_a,epsilon=1.):
    length_a=float(length_a)
    if length_a<=0:raise InputError('Длина протяжённого диполя должна быть >0.')
    a,b=np.asarray(mu_a,float)*BOHR,np.asarray(mu_b,float)*BOHR;na,nb=np.linalg.norm(a),np.linalg.norm(b)
    if min(na,nb)<1e-12:return 0.
    xa=np.array([-a/na,a/na])*length_a/2;xb=np.asarray(displacement)+np.array([-b/nb,b/nb])*length_a/2
    return charge_coupling(xa,[-na/length_a,na/length_a],xb,[-nb/length_a,nb/length_a],epsilon)

def validate_transition_charges(xyz,charges,dipole_au,tolerance=.05):
    xyz,charges,dipole=map(lambda x:np.asarray(x,float),(xyz,charges,dipole_au))
    if charges.shape!=(len(xyz),) or not np.isfinite(charges).all() or abs(charges.sum())>1e-6:raise InputError('Переходные заряды должны быть конечны и суммироваться в ноль.')
    residual=np.linalg.norm(charges@xyz/BOHR-dipole)
    if residual>tolerance*max(np.linalg.norm(dipole),.01):raise InputError('Диполь переходных зарядов не согласован с переходным диполем.')
    return residual

def tresp_fit(atom_xyz,points_a,transition_potential_au,dipole_au):
    """Constrained fit to a VERIFIED transition ESP, never ground-state ESP.

    Charge neutrality and transition dipole are exact linear constraints;
    solve in their null space to avoid penalty parameters or ill-conditioning.
    """
    from scipy.linalg import null_space
    xyz=np.asarray(atom_xyz,float)/BOHR;points=np.asarray(points_a,float)/BOHR;potential=np.asarray(transition_potential_au,float)
    require_memory(len(points)*len(xyz)*24,'TrESP')
    r=np.linalg.norm(points[:,None]-xyz[None],axis=-1)
    if np.any(r<1e-6) or potential.shape!=(len(points),):raise InputError('Некорректная сетка transition ESP.')
    c=np.vstack([np.ones(len(xyz)),xyz.T]);target=np.r_[0.,dipole_au];q0=np.linalg.lstsq(c,target,rcond=1e-10)[0]
    if not np.allclose(c@q0,target,atol=1e-7):raise InputError('Геометрия не позволяет воспроизвести переходный диполь.')
    z=null_space(c);a=1/r;q=q0+z@np.linalg.lstsq(a@z,potential-a@q0,rcond=1e-10)[0]
    validate_transition_charges(atom_xyz,q,dipole_au)
    return q,{'rms_esp_au':float(np.sqrt(np.mean((a@q-potential)**2))),'condition':float(np.linalg.cond(a@z)) if z.shape[1] else None}

def coupling(a,b,settings,charges=None):
    r=np.asarray(b['center_a'])-a['center_a'];method=settings.get('coupling','point');epsilon=float(settings.get('epsilon_opt',1))
    actual=method
    if method=='auto':actual='extended' if np.linalg.norm(r)<float(settings.get('extended_cutoff_a',12)) else 'point'
    if actual=='point':value=point_dipole(a['dipole_au'],b['dipole_au'],r,epsilon)
    elif actual=='extended':value=extended_dipole(a['dipole_au'],b['dipole_au'],r,float(settings.get('dipole_length_a',3)),epsilon)
    elif actual=='transition_charges':
        if not charges:raise InputError('Нет проверенных переходных зарядов. Заряды CHELPG/Mulliken основного состояния не подходят.')
        value=charge_coupling(a['xyz_a'],charges[a['species']],b['xyz_a'],charges[b['species']],epsilon)
    else:raise InputError('Недоступная модель экситонного взаимодействия: '+method)
    return value,actual

def spectrum(energies,strengths,grid,width,kind='gaussian'):
    energies,strengths,grid=map(lambda x:np.asarray(x,float),(energies,strengths,grid));width=float(width)
    if width<=0:raise InputError('Ширина FWHM должна быть положительной.')
    y=np.zeros(len(grid))
    for e,f in zip(energies,strengths):
        x=grid-e
        if kind=='gaussian':sigma=width/(2*np.sqrt(2*np.log(2)));line=np.exp(-.5*(x/sigma)**2)/(sigma*np.sqrt(2*np.pi))
        elif kind=='lorentzian':gamma=width/2;line=gamma/np.pi/(x*x+gamma*gamma)
        else:raise InputError('Уширение: gaussian или lorentzian.')
        y+=f*line
    return y

def spectral_axis(grid,y,unit):
    """Density f per eV transformed WITH Jacobian, sticks retain f."""
    grid,y=np.asarray(grid),np.asarray(y)
    if unit=='nm':x=1239.841984332/grid;return x[::-1],(y*grid**2/1239.841984332)[::-1]
    if unit=='cm-1':return grid*8065.543937,y/8065.543937
    return grid,y

def aggregate(sites,settings,charges=None,log=print):
    n=len(sites);require_memory(n*n*64,'Полный спектр Френкеля')
    centers=np.array([s['center_a'] for s in sites]);energies=np.array([s['energy_ev'] for s in sites]);mu=np.array([s['dipole_au'] for s in sites])
    h=np.diag(energies);pairs=[]
    for i,j in sorted(cKDTree(centers).query_pairs(float(settings.get('neighbor_radius_a',15)))):
        value,method=coupling(sites[i],sites[j],settings,charges);h[i,j]=h[j,i]=value
        pairs.append({'i':int(i),'j':int(j),'shift':np.subtract(sites[j]['shift'],sites[i]['shift']).tolist(),'distance_a':float(np.linalg.norm(centers[j]-centers[i])),'coupling_ev':value,'method':method})
    e,c=np.linalg.eigh(h)
    if np.any(e<=0):raise InputError('Неположительные энергии Френкеля: модель coupling неприменима или неверны входные данные.')
    collective=c.T@mu;strengths=(2/3)*(e/HARTREE_V)*np.sum(collective**2,axis=1);pr=1/np.sum(abs(c)**4,axis=0)
    direction=settings.get('polarization','isotropic')
    if direction!='isotropic':
        axis=np.asarray({'x':[1,0,0],'y':[0,1,0],'z':[0,0,1]}[direction]);strengths=2*e/HARTREE_V*(collective@axis)**2
    width=float(settings.get('linewidth_ev',.1));grid=np.linspace(max(.001,min(energies.min(),e.min())-5*width),max(energies.max(),e.max())+5*width,1600)
    line=settings.get('line_shape','gaussian');base=spectrum(e,strengths,grid,width,line)
    monomer=(2/3)*energies/HARTREE_V*np.sum(mu**2,axis=1)
    if direction!='isotropic':monomer=2*energies/HARTREE_V*(mu@axis)**2
    ensemble=int(settings.get('disorder_samples',1));sigma=float(settings.get('disorder_mev',0))/1000
    if ensemble<1 or sigma<0:raise InputError('Беспорядок: σ≥0, число реализаций≥1.')
    rng=np.random.default_rng(int(settings.get('seed',2026)));mean=np.zeros(len(grid));m2=np.zeros(len(grid));prs=[]
    for sample in range(ensemble):
        hh=h.copy();delta=rng.normal(0,sigma,n)
        if settings.get('disorder_equivalent',False):
            per_type={s['species']:rng.normal(0,sigma) for s in sites};delta=np.array([per_type[s['species']] for s in sites])
        hh[np.diag_indices(n)]+=delta;ee,cc=np.linalg.eigh(hh)
        if np.any(ee<=0):raise InputError('Беспорядок дал неположительную энергию возбуждения; уменьшите σ.')
        mm=cc.T@mu;ff=2/3*ee/HARTREE_V*np.sum(mm**2,axis=1) if direction=='isotropic' else 2*ee/HARTREE_V*(mm@axis)**2
        yy=spectrum(ee,ff,grid,width,line);d=yy-mean;mean+=d/(sample+1);m2+=d*(yy-mean);prs.append(float(np.mean(1/np.sum(abs(cc)**4,axis=0))))
        if sample%10==0:log(f'Спектр: реализация {sample+1}/{ensemble}')
        from .task_messages import event
        event(log,'progress',phase='spectrum',completed=sample+1,total=ensemble,unit='реализаций',message='Диагональный беспорядок / поглощение')
    return {'hamiltonian_ev':h,'energies_ev':e,'eigenvectors':c,'oscillator_strengths':strengths,'participation_ratio':pr,'grid_ev':grid,
            'absorption':mean,'absorption_std':np.sqrt(m2/max(1,ensemble-1)),'absorption_no_disorder':base,
            'monomer_absorption':spectrum(energies,monomer,grid,width,line)/n,'ensemble_mean_pr':np.asarray(prs),'pairs':pairs}

def transfer_rate(j,delta,settings):
    from .transport import marcus_rate
    model=settings.get('rate_model','marcus')
    if model=='marcus':return marcus_rate(j,float(settings.get('lambda_exciton_ev',.2)),float(settings.get('temperature_k',300)),delta)
    if model!='forster':raise InputError('Скорости: marcus или forster.')
    # Explicit normalized phenomenological emission/absorption Gaussian lines.
    width=float(settings.get('overlap_sigma_ev',.1));stokes=float(settings.get('stokes_shift_ev',.2))
    if width<=0 or stokes<0:raise InputError('Förster: σ>0 и стоксов сдвиг≥0.')
    overlap=np.exp(-(delta+stokes)**2/(4*width**2))/(2*np.sqrt(np.pi)*width)
    return float(2*np.pi/HBAR*j*j*overlap)

def kmc(nsites,edges,settings,folder,log=print):
    """Exact exponential waits sampled at fixed times (no jump-count bias).

    Periodic edge displacements are unwrapped Cartesian vectors. Free
    diffusion and loss-channel kinetics are separate ensembles. The tensor
    fits late-time CENTRAL covariance, not the wrapped path or total MSD/6t.
    """
    count=int(settings.get('trajectories',128));end=float(settings.get('time_ps',100))*1e-12;max_events=int(settings.get('max_events',1000000))
    if count<2 or end<=0 or max_events<1:raise InputError('KMC: минимум 2 траектории, время>0, лимит событий>0.')
    times=np.linspace(0,end,41);rng=np.random.default_rng(int(settings.get('seed',2026)));adj=[[] for _ in range(nsites)]
    for edge in edges:
        if edge['rate']>0:adj[edge['i']].append(edge)
    starts=int(settings.get('start_site',0))
    if starts<0 or starts>=nsites:raise InputError('Неизвестный начальный сайт.')
    require_memory(count*len(times)*3*8*2,'Ансамбль KMC')
    block=np.zeros((count,len(times),3))
    from pathlib import Path
    import shutil
    paths_dir=Path(folder)/'_kmc_paths';paths_dir.mkdir(exist_ok=True)
    saved=[];saved_count=min(count,int(settings.get('saved_trajectories',8)));losses=np.array([float(settings.get(k,0)) for k in ('kr_s1','knr_s1','kq_s1')])
    if not np.isfinite(losses).all() or np.any(losses<0):raise InputError('Скорости распада должны быть конечными и ≥0.')
    channels=np.zeros(4,int)
    for trajectory in range(count):
        site=starts if settings.get('initial','site')=='site' else int(rng.integers(nsites));t=0.;pos=np.zeros(3);sample=1;events=0
        pathfile=(paths_dir/f'path-{trajectory}.bin').open('wb') if trajectory<saved_count else None
        def record():
            if pathfile:pathfile.write(np.array([t,*pos,site],dtype=np.float64).tobytes())
        record()
        while sample<len(times):
            choices=adj[site];rates=np.array([e['rate'] for e in choices]);total=float(rates.sum())
            if total==0:block[trajectory,sample:]=pos;break
            next_time=t+rng.exponential(1/total)
            while sample<len(times) and times[sample]<next_time:block[trajectory,sample]=pos;sample+=1
            if next_time>end:break
            pick=choices[min(int(np.searchsorted(np.cumsum(rates),rng.random()*total)),len(choices)-1)]
            pos+=pick['displacement_a'];site=pick['j'];t=next_time;events+=1
            record()
            if events>=max_events and t<end:raise InputError('KMC достиг заданного предела событий до конечного времени: увеличьте max_events или уменьшите время; неполные траектории не включены в D.')
        if pathfile:
            t=end;record();name=pathfile.name;pathfile.close();saved.append(name)
        if losses.sum()>0:
            # Homogeneous loss hazards independent of hopping; sampling this
            # competing exponential clock is exactly equivalent to extra KMC events.
            lifetime=float(rng.exponential(1/losses.sum()));channel=int(rng.choice(3,p=losses/losses.sum())) if lifetime<=end else 3
            channels[channel]+=1
        if trajectory%16==0:log(f'KMC: {trajectory+1}/{count} траекторий')
        if trajectory%16==0 or trajectory+1==count:
            from .task_messages import event
            event(log,'progress',phase='transport',completed=trajectory+1,total=count,unit='траекторий',message='Периодический KMC')
    sums=block.mean(0);cov=(np.einsum('nti,ntj->tij',block,block)/count-np.einsum('ti,tj->tij',sums,sums))*count/(count-1)
    fit=slice(len(times)//2,None);weights=times[fit]-times[fit].mean();den=float(weights@weights)
    tensor=np.einsum('t,tij->ij',weights,cov[fit])/(2*den)*1e-16;tensor=(tensor+tensor.T)/2
    # Independent batch estimates give a reproducible uncertainty/convergence diagnostic.
    estimates=[]
    for group in np.array_split(block,min(8,count//2)):
        c=(np.einsum('nti,ntj->tij',group,group)/len(group)-np.einsum('ti,tj->tij',group.mean(0),group.mean(0)))*len(group)/(len(group)-1)
        estimates.append(np.einsum('t,tij->ij',weights,c[fit])/(2*den)*1e-16)
    stderr=np.std(estimates,axis=0,ddof=1)/np.sqrt(len(estimates)) if len(estimates)>1 else np.full((3,3),np.nan)
    principal,axes=np.linalg.eigh(tensor)
    arrays={'times_s':times,'mean_displacement_a':sums,'covariance_a2':cov,'msd_a2':np.trace(cov,axis1=1,axis2=2),'tensor_cm2_s':tensor,'stderr_cm2_s':stderr,'batch_tensors_cm2_s':np.asarray(estimates)}
    maps=[]
    for i,name in enumerate(saved):
        path=np.memmap(name,dtype=np.float64,mode='r').reshape(-1,5);maps.append(path)
        arrays[f'trajectory_{i}']=path[:,:4];arrays[f'trajectory_sites_{i}']=path[:,4]
    np.savez_compressed(Path(folder)/'transport.npz',**arrays)
    arrays.clear()
    for mapped in maps:mapped._mmap.close()
    shutil.rmtree(paths_dir)
    return {'tensor_cm2_s':tensor.tolist(),'stderr_cm2_s':stderr.tolist() if np.isfinite(stderr).all() else None,'principal_cm2_s':principal.tolist(),'axes_columns':axes.tolist(),
            'anisotropy':float(principal.max()/principal.min()) if principal.min()>0 else None,
            'fit_start_s':float(times[len(times)//2]),'fit_end_s':end,'trajectories':count,'saved_trajectories':saved_count,
            'negative_eigenvalue_warning':bool(np.any(principal<0)),
            'loss_channels':dict(zip(('radiative','nonradiative','quenching','survived'),channels.tolist())) if losses.sum()>0 else None,
            'loss_probabilities':dict(zip(('radiative','nonradiative','quenching','survived'),(channels/count).tolist())) if losses.sum()>0 else None,
            'lifetime_s':float(1/losses.sum()) if losses.sum()>0 else None,
            'diffusion_length_nm':float(np.sqrt(2*np.trace(tensor)/losses.sum())*1e7) if losses.sum()>0 and np.all(principal>=0) else None,
            'length_definition':'sqrt(2 trace(D) / (kr+knr+kq)); homogeneous rates; D from separate no-decay ensemble',
            'uncertainty':'standard error of independent trajectory-batch tensors; inspect late-time MSD and convergence'}

def velocity_operators(hamiltonian_ev,positions_a):
    """Infrastructure for future HSR: v=(i/hbar)[H,R], no public HSR claim."""
    h=np.asarray(hamiltonian_ev);r=np.asarray(positions_a)
    return [1j/HBAR*h*(r[None,:,axis]-r[:,None,axis]) for axis in range(3)]
