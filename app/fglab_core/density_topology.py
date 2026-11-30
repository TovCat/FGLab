"""Finite-seed QTAIM search and gradient-ascent paths; no completeness claim."""
import math
import numpy as np
from .models import BOHR,InputError


def density_derivatives(wave,points):
    from .orca_derivatives import orbitals
    mo,g,h=orbitals(wave,points);occ=wave.occ
    rho=mo**2@occ;grad=2*np.einsum('pm,pmi,m->pi',mo,g,occ)
    hess=2*(np.einsum('pmi,pmj,m->pij',g,g,occ)+np.einsum('pm,pmij,m->pij',mo,h,occ))
    return rho,grad,hess


def search(evaluator,settings,log=print):
    from scipy.spatial import cKDTree
    from .nci_fields import points
    if evaluator.has_ecp:raise InputError('Поиск ядерной топологии требует all-electron плотность; ECP core не восстановлен.')
    wave=evaluator.wave;xyz=np.asarray(evaluator.result['geometry_a']);step=float(settings.get('seed_spacing_a',1.));tol=float(settings.get('gradient_tolerance',1e-8));iterations=int(settings.get('cp_maxiter',100));floor=float(settings.get('cp_rho_floor',1e-6));padding=float(settings.get('padding_a',3))
    if not np.isfinite([step,tol,floor,padding]).all() or min(step,tol,floor,padding)<=0 or iterations<1:raise InputError('Проверьте параметры поиска критических точек.')
    low=xyz.min(0)-padding;high=xyz.max(0)+padding;shape=tuple(np.ceil((high-low)/step).astype(int)+1);count=math.prod(shape);axes=np.eye(3)*step;accepted=[];attempted=0
    pairs=cKDTree(xyz).query_pairs(4.,output_type='ndarray');seeds=[xyz]
    if len(pairs):
        a,b=xyz[pairs[:,0]],xyz[pairs[:,1]]
        seeds.extend([(1-f)*a+f*b for f in (.25,.5,.75)])
    def batches():
        for arr in seeds:
            for start in range(0,len(arr),evaluator.block):yield arr[start:start+evaluator.block]
        for offset in (0.,.5):
            for first in range(0,count,evaluator.block):yield points(low+offset*step,axes,shape,first,min(first+evaluator.block,count))
    for initial in batches():
        p=initial.copy();active=np.ones(len(p),bool);attempted+=len(p)
        for iteration in range(iterations):
            ids=np.flatnonzero(active)
            if not len(ids):break
            r,g,h=density_derivatives(wave,p[ids]);norm=np.linalg.norm(g,axis=1);eig=np.linalg.eigvalsh(h)
            nondeg=np.min(abs(eig),axis=1)>max(1e-12,tol*.01)
            converged=(norm<tol)&(norm/np.maximum(r,1e-300)<1e-5)&(r>floor)&nondeg
            for local in np.flatnonzero(converged):
                point=p[ids[local]];old=next((q for q in accepted if np.linalg.norm(q['xyz_a']-point)<1e-3),None)
                if old is None:
                    negative=int(np.count_nonzero(eig[local]<0));kind={3:'NCP',2:'BCP',1:'RCP',0:'CCP'}[negative]
                    accepted.append({'xyz_a':point.copy(),'kind':kind,'signature':3-2*negative,'rho':float(r[local]),'gradient_norm':float(norm[local]),'eigenvalues':eig[local].tolist(),'laplacian':float(np.trace(h[local]))})
            active[ids[converged]]=False
            good=(~converged)&nondeg&(r>floor*.01)
            active[ids[~good]]=False
            rows=np.flatnonzero(good)
            if not len(rows):break
            eigenvectors_values,vectors=np.linalg.eigh(h[rows]);projection=np.einsum('pji,pj->pi',vectors,g[rows]);delta=np.einsum('pij,pj->pi',vectors,projection/eigenvectors_values)*BOHR;length=np.linalg.norm(delta,axis=1);delta*=np.minimum(1,.25/np.maximum(length,1e-30))[:,None]
            update=ids[rows];p[update]-=delta;active[update]&=np.all((p[update]>=low)&(p[update]<=high),axis=1)
        log(f'Поиск CP: стартов {attempted}; найдено {len(accepted)}')
    accepted.sort(key=lambda q:({'NCP':0,'BCP':1,'RCP':2,'CCP':3}[q['kind']],*q['xyz_a']))
    for i,q in enumerate(accepted,1):q['id']=i;q['xyz_a']=q['xyz_a'].tolist()
    paths=[];attractors=[q for q in accepted if q['kind']=='NCP'];step_path=float(settings.get('path_step_a',.03));max_length=float(settings.get('path_length_a',25))
    if not np.isfinite([step_path,max_length]).all() or min(step_path,max_length)<=0:raise InputError('Шаг и длина пути должны быть положительными.')
    for cp in accepted:
        if cp['kind']!='BCP':continue
        center=np.array(cp['xyz_a']);_,_,h=density_derivatives(wave,center[None]);_,vec=np.linalg.eigh(h[0]);direction=vec[:,-1]
        for sign in (-1,1):
            p=center+sign*min(.005,step_path/3)*direction;trajectory=[center.tolist(),p.tolist()];target=None;reason='Достигнута предельная длина пути.'
            for _ in range(math.ceil(max_length/step_path)):
                nearest=min(attractors,key=lambda q:np.linalg.norm(np.asarray(q['xyz_a'])-p),default=None)
                if nearest and np.linalg.norm(np.asarray(nearest['xyz_a'])-p)<max(.05,step_path*1.5):target=nearest['id'];trajectory.append(nearest['xyz_a']);reason='';break
                _,g,_=density_derivatives(wave,p[None]);length=np.linalg.norm(g[0])
                if length<1e-14:reason='Градиент слишком мал; путь не подтверждён.';break
                midpoint=p+.5*step_path*g[0]/length;_,g,_=density_derivatives(wave,midpoint[None]);length=np.linalg.norm(g[0])
                if length<1e-14:reason='Градиент слишком мал; путь не подтверждён.';break
                p=p+step_path*g[0]/length
                if np.any(p<low) or np.any(p>high):reason='Путь покинул область поиска.';break
                trajectory.append(p.tolist())
            paths.append({'bcp_id':cp['id'],'attractor_id':target,'complete':target is not None,'reason':reason,'points_a':trajectory})
        log('Градиентные пути BCP '+str(cp['id']))
    counts={k:sum(q['kind']==k for q in accepted) for k in ('NCP','BCP','RCP','CCP')};euler=counts['NCP']-counts['BCP']+counts['RCP']-counts['CCP'];warnings=list(evaluator.warnings)
    warnings.append('Конечный поиск по двум сдвинутым сеткам: полнота не гарантируется. Проверьте сходимость при уменьшении шага стартов.')
    if euler!=1:warnings.append(f'N−B+R−C = {euler}, а не 1: возможны пропущенные/вырожденные CP или влияние границ.')
    if any(not q['complete'] for q in paths):warnings.append('Есть незавершённые градиентные пути; они не считаются подтверждёнными связями.')
    return {'critical_points':accepted,'paths':paths,'counts':counts,'poincare_hopf':euler,'seeds_attempted':attempted,'search_complete':False,'warnings':warnings}
