"""Reversible periodic transport, with an independent gauge for each component."""
import numpy as np
from scipy.sparse.csgraph import connected_components
from .models import InputError
KB_EV=8.617333262145e-5

def solve(nsites,edges,energies,temperature):
    energies=np.asarray(energies,float);temperature=float(temperature)
    if nsites<1 or energies.shape!=(nsites,) or not np.isfinite(energies).all() or not np.isfinite(temperature) or temperature<=0:raise InputError('Некорректные энергии сайтов или температура.')
    adjacency=np.zeros((nsites,nsites),bool);generator=np.zeros((nsites,nsites));drift=np.zeros((nsites,3))
    for e in edges:
        i,j,k=int(e['i']),int(e['j']),float(e['rate']);d=np.asarray(e['displacement_a'],float)
        if not (0<=i<nsites and 0<=j<nsites) or not np.isfinite(k) or k<0 or d.shape!=(3,) or not np.isfinite(d).all():raise InputError('Некорректное ребро транспортной сети.')
        if k>0 and i!=j:
            adjacency[i,j]=adjacency[j,i]=True;generator[i,j]+=k;generator[i,i]-=k
        drift[i]+=k*d
    count,labels=connected_components(adjacency,directed=False)
    logits=-(energies-energies.min())/(KB_EV*temperature);weights=np.exp(logits);weights/=weights.sum()
    tensor=np.zeros((3,3));corrector=np.zeros((nsites,3));components=[]
    for group in range(count):
        ids=np.flatnonzero(labels==group);g=generator[np.ix_(ids,ids)];b=drift[ids]
        p=np.exp(logits[ids]-logits[ids].max());p/=p.sum();mass=float(weights[ids].sum())
        own=[e for e in edges if labels[int(e['i'])]==group];scale=max(float(np.max(abs(g))),max((e['rate'] for e in own),default=0),1e-300)
        if np.max(abs(p@g))/scale>1e-7:raise InputError('Скорости не согласованы с равновесными site energies в подсети '+str(group+1)+'.')
        if np.linalg.norm(p@b)/scale>1e-6:raise InputError('Ненулевой равновесный дрейф в подсети '+str(group+1)+': проверьте обратные переходы и контактную сферу.')
        lhs=np.vstack([g/scale,p[None,:]]);rhs=np.vstack([-b/scale,np.zeros((1,3))]);x=np.linalg.lstsq(lhs,rhs,rcond=1e-12)[0]
        if np.max(abs(g@x+b))/scale>1e-6:raise InputError('Не сошёлся корректор транспортной сети; проверьте диапазон скоростей.')
        corrector[ids]=x;conditional=np.zeros((3,3));local={int(v):i for i,v in enumerate(ids)}
        for e in own:
            i,j=int(e['i']),int(e['j'])
            if e['rate']==0:continue
            d=np.asarray(e['displacement_a'])+corrector[j]-corrector[i];conditional+=.5*p[local[i]]*e['rate']*np.outer(d,d)
        tensor+=mass*conditional
        components.append({'sites':[int(i) for i in ids],'population_weight':mass,'conditional_weights':p.tolist(),'diffusion_tensor_a2_s':conditional.tolist()})
    zero=[e for e in edges if e['rate']==0];positive=[e['rate'] for e in edges if e['rate']>0]
    diagnostics={'component_count':int(count),'site_component':labels.tolist(),'components':components,'zero_rate_directed_edges':len(zero),'zero_coupling_directed_edges':sum(float(e.get('V_ev',0))==0 for e in zero),'positive_rate_range_s1':[min(positive),max(positive)] if positive else None,
                 'ensemble':'Boltzmann initial populations across disconnected components; components do not exchange carriers. Conditional tensors are reported separately.' if count>1 else 'Connected periodic network, Boltzmann equilibrium.',
                 'warning':'Подсети не обмениваются носителями. Общая подвижность — среднее для начальных больцмановских заселённостей; это не единственное равновесие всей сети.' if count>1 else ''}
    return tensor,weights,corrector,diagnostics
