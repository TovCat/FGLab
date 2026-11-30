"""Client-only first-order network. Unknown rates are never physical zeros."""
import math
import numpy as np
from scipy.linalg import expm,solve,eigvals
from .models import InputError
from .photophysics_model import compatible_channel
KB_CM1_K=.695034800486

def cancelled(cancel):
    if cancel is not None and cancel.is_set():
        from concurrent.futures import CancelledError
        raise CancelledError()

def triplet_average(rates,temperature=298.15,energies_cm1=None):
    rates=np.asarray(rates,float)
    if rates.shape!=(3,) or not np.isfinite(rates).all() or np.any(rates<0):raise InputError('Нужны три конечные неотрицательные скорости подуровней.')
    temperature=float(temperature)
    if not math.isfinite(temperature) or temperature<0:raise InputError('Температура ≥0 K.')
    if energies_cm1 is None:weights=np.ones(3)/3;model='equilibrated, degenerate triplet sublevels'
    else:
        energies=np.asarray(energies_cm1,float)
        if energies.shape!=(3,) or not np.isfinite(energies).all():raise InputError('Три энергии подуровней в том же порядке, что и скорости.')
        delta=energies-energies.min()
        weights=np.isclose(delta,0,atol=1e-8).astype(float) if temperature==0 else np.exp(-delta/(KB_CM1_K*temperature));weights/=weights.sum();model='Boltzmann populations of matched native SOC sublevels'
    return {'rate_s1':float(weights@rates),'weights':weights.tolist(),'rates_s1':rates.tolist(),'energies_cm1':None if energies_cm1 is None else list(map(float,energies_cm1)),'temperature_k':temperature,'model':model}

def initial_population(study,model,mode='state',state=None,values=None,wavelength_nm=400.,fwhm_ev=.15,rapid_cascade=False):
    states={k:v for k,v in study['states'].items() if v['model']==model and v['label']!='S0'};p={k:0. for k in states}
    if mode=='state':
        if state not in p:raise InputError('Выберите возбуждённое состояние.')
        p[state]=1.
    elif mode=='manual':
        for k,v in (values or {}).items():
            if k not in p:raise InputError('Начальная населённость неизвестного возбуждённого состояния.')
            p[k]=float(v)
    elif mode=='wavelength':
        if wavelength_nm<=0 or fwhm_ev<=0:raise InputError('Положительные длина волны и FWHM.')
        e=1239.841984332/wavelength_nm;sigma=fwhm_ev/(2*np.sqrt(2*np.log(2)))
        for k,s in states.items():
            v=s.get('vertical')
            if v and s['spin']=='singlet':p[k]=float(v.get('oscillator_strength',0))*math.exp(-.5*((v['energy_ev']-e)/sigma)**2)
        total=sum(p.values())
        if total<=1e-100:raise InputError('Нет разрешённого поглощения в выбранном спектральном окне.')
        p={k:v/total for k,v in p.items()}
    else:raise InputError('Неизвестная модель возбуждения.')
    if any(not math.isfinite(v) or v<0 for v in p.values()) or not math.isclose(sum(p.values()),1,abs_tol=1e-8):raise InputError('Начальные населённости должны быть ≥0 и суммироваться в 1.')
    assumptions=[]
    if rapid_cascade:
        s1=[k for k,s in states.items() if s['label']=='S1']
        if len(s1)!=1:raise InputError('Для быстрого каскада нужен однозначный S1.')
        for k,s in states.items():
            if s['spin']=='singlet' and s['root']>1:p[s1[0]]+=p[k];p[k]=0.
        assumptions.append('Initial Sn population assigned to S1 by an explicit rapid-cascade assumption; no calculated Sn→S1 rate is implied.')
    return p,assumptions

def required_processes(state):
    if state['spin']=='singlet':return ['fluorescence','ic','isc']+(['singlet_relaxation'] if state['root']>1 else [])
    return ['phosphorescence','risc','triplet_nr']+(['triplet_relaxation'] if state['root']>1 else [])

def solve_network(study,model,initial,*,temperature=298.15,times=None,expected=None,terminal_states=(),sensitivity=False,prompt_boundary_s=None,cancel=None):
    temperature=float(temperature)
    if not math.isfinite(temperature) or temperature<0:raise InputError('Температура должна быть конечной и ≥0 K.')
    states={k:v for k,v in study['states'].items() if v['model']==model and v['label']!='S0' and k not in terminal_states};ids=list(states);n=len(ids)
    if not n:raise InputError('Нет возбуждённых состояний.')
    index={k:i for i,k in enumerate(ids)};p0=np.array([float(initial.get(k,0)) for k in ids])
    if any(k not in states for k in initial) or not np.isfinite(p0).all() or np.any(p0<0) or not np.isclose(p0.sum(),1):raise InputError('Некорректные начальные населённости.')
    from .geometry_memory import require_memory
    require_memory((n*n*12+n*max(256,len(times) if times is not None else 0))*8,'Кинетика фотофизической сети')
    groups={}
    for row in study['transitions'].values():
        if row['model']==model and row.get('enabled',True) and compatible_channel(study,row,temperature)[0] and row.get('exclusive_group'):
            if row['exclusive_group'] in groups:raise InputError('Включены две альтернативные оценки одного канала; выберите одну, чтобы не удвоить скорость.')
            groups[row['exclusive_group']]=row['id']
    K=np.zeros((n,n));active=[];missing=[];all_rows=[r for r in study['transitions'].values() if r['model']==model and r.get('process')!='absorption'];adj={k:set() for k in ids};sinks=set()
    # Reachability uses all declared channels, including unknown ones, so an
    # uncomputed branch cannot disappear from the completeness check.
    reachable={k for k,v in initial.items() if v>0};pending=list(reachable)
    while pending:
        a=pending.pop()
        for row in all_rows:
            if row['source']!=a or not row.get('enabled',True) or row.get('rate_s1')==0:continue
            b=row['target']
            if b in states and b not in reachable:reachable.add(b);pending.append(b)
    physical=lambda r:(r['source'],r['target'],r['process'],r.get('source_geometry'),r.get('target_geometry'))
    matched={physical(r) for r in all_rows if compatible_channel(study,r,temperature)[0]}
    temperature_specific={physical(r) for r in all_rows if r.get('temperature_k') is not None and compatible_channel(study,r,temperature)[0]}
    all_rows=[r for r in all_rows if r.get('temperature_k') is None or math.isclose(float(r['temperature_k']),float(temperature),abs_tol=1e-6) or physical(r) not in matched]
    all_rows=[r for r in all_rows if not (r.get('temperature_k') is None and physical(r) in temperature_specific)]
    for row in all_rows:
        a,b=row['source'],row['target']
        if a not in states:continue
        usable,reason=compatible_channel(study,row,temperature)
        if not usable:
            if row.get('enabled',True) and a in reachable:missing.append({'channel':row['id'],'state':a,'process':row['process'],'reason':reason})
            elif not row.get('enabled',True) and not row.get('exclusion_reason') and a in reachable:missing.append({'channel':row['id'],'state':a,'process':row['process'],'reason':'исключён без обоснования'})
            continue
        k=float(row['rate_s1']);i=index[a];K[i,i]-=k
        if b in index:K[index[b],i]+=k;adj[a].add(b) if k else None
        elif k:sinks.add(a)
        active.append(row)
    expected={} if expected is None else expected
    for a in reachable:
        s=states[a];required=expected.get(a,required_processes(s))
        for process in required:
            declared=[r for r in all_rows if r['source']==a and r['process']==process]
            if not declared:missing.append({'state':a,'process':process,'reason':'канал не рассчитан и не исключён явно'})
    can_exit=set(sinks);changed=True
    while changed:
        updated=can_exit|{a for a,bs in adj.items() if bs&can_exit};changed=updated!=can_exit;can_exit=updated
    trapped=sorted(reachable-can_exit);absorbing=not trapped
    known_yields={};occupations=None;mode_lifetimes=[];complete=not missing and absorbing
    if absorbing:
        use=[index[k] for k in ids if k in reachable];Q=K[np.ix_(use,use)];scale=max(float(np.max(abs(Q))),1e-300)
        try:res=solve(-Q/scale,p0[use],assume_a='gen')/scale
        except Exception as e:raise InputError('Кинетическая матрица вырождена; нет устойчивого поглощающего решения.') from e
        if not np.isfinite(res).all() or np.any(res<-1e-12) or not np.allclose((-Q)@res,p0[use],rtol=1e-6,atol=1e-8):raise InputError('Неустойчивое матричное решение кинетики.')
        occupations=np.zeros(n);occupations[use]=np.maximum(res,0)
        for row in active:known_yields[row['id']]=float(row['rate_s1']*occupations[index[row['source']]])
        eig=eigvals(Q);mode_lifetimes=[float(-1/e.real) for e in eig if e.real<0]
    def photon(process):return sum(known_yields.get(r['id'],0) for r in active if r['process']==process)
    conditional={'fluorescence':photon('fluorescence'),'phosphorescence':photon('phosphorescence')} if occupations is not None else None
    if conditional:
        conditional['total']=sum(conditional.values())
        if conditional['total']>1+1e-7 or min(conditional.values())<-1e-8:raise InputError('PLQY вне [0,1]. Проверьте фотонные каналы и кинетическую матрицу.')
    if times is None:
        rates=[r['rate_s1'] for r in active if r['rate_s1']>0];slow=max(mode_lifetimes,default=(1/min(rates) if rates else 1.));fast=1/max(rates,default=1.)
        times=np.r_[0.,np.geomspace(max(fast*1e-3,1e-18),max(slow*20,fast*.01),255)]
    times=np.asarray(times,float)
    if times.ndim!=1 or len(times)<2 or not np.isfinite(times).all() or times[0]<0 or np.any(np.diff(times)<=0):raise InputError('Временная сетка должна строго возрастать, t ≥0 s.')
    require_memory((n*n*12+len(times)*n*2)*8,'Временные кривые фотофизики');pop=np.empty((len(times),n))
    for i,t in enumerate(times):cancelled(cancel);pop[i]=expm(K*t)@p0
    if not np.isfinite(pop).all() or np.min(pop)<-1e-7 or np.max(pop.sum(axis=1))>1+1e-7:raise InputError('Кинетическое интегрирование нарушает вероятностный баланс.')
    pop=np.maximum(pop,0);IF=np.zeros(len(times));IP=np.zeros(len(times))
    for row in active:
        if row['process']=='fluorescence':IF+=row['rate_s1']*pop[:,index[row['source']]]
        if row['process']=='phosphorescence':IP+=row['rate_s1']*pop[:,index[row['source']]]
    result={'states':ids,'labels':[states[k]['label'] for k in ids],'generator_s1':K.tolist(),'times_s':times.tolist(),'populations':pop.tolist(),'terminal_population_description':'ground state plus explicitly selected dark terminal states' if terminal_states else 'ground state','terminal_states':list(terminal_states),'ground_population':np.maximum(0,1-pop.sum(axis=1)).tolist(),'fluorescence_intensity_s1':IF.tolist(),'phosphorescence_intensity_s1':IP.tolist(),'complete':complete,'absorbing':absorbing,'trapped_states':trapped,'missing':missing,'plqy':conditional if complete else None,'conditional_known_rate_yields':conditional,'channel_integrals':known_yields,'integrated_populations_s':None if occupations is None else occupations.tolist(),'residence_lifetime_s':None if occupations is None else float(occupations.sum()),'decay_mode_lifetimes_s':mode_lifetimes,'temperature_k':temperature,'limitations':['First-order molecular population model; no automatic photochemistry, conformational dynamics, oxygen quenching or intermolecular channels.','Unknown rates are omitted only in conditional curves; they prevent a quantitative PLQY claim.']}
    if prompt_boundary_s is not None and occupations is not None:
        t=float(prompt_boundary_s)
        if t<0:raise InputError('Граница prompt/delayed ≥0 s.')
        use=[index[k] for k in ids if k in reachable];Q=K[np.ix_(use,use)];pt=expm(Q*t)@p0[use];after=solve(-Q,pt);fp=np.zeros(len(use))
        for row in active:
            if row['process']=='fluorescence' and index[row['source']] in use:fp[use.index(index[row['source']])]+=row['rate_s1']
        delayed=float(fp@after);result['time_gated_fluorescence']={'boundary_s':t,'prompt':photon('fluorescence')-delayed,'delayed':delayed,'definition':'user-defined temporal gate, not a unique mechanistic decomposition'}
    if sensitivity and complete and conditional:
        import copy
        values=[]
        for row in active:
            cancelled(cancel)
            if not row['rate_s1']:continue
            perturbed=copy.deepcopy(study);perturbed['transitions'][row['id']]['rate_s1']*=1.01
            altered=solve_network(perturbed,model,initial,temperature=temperature,times=np.array([0.,1e-15]),expected=expected,terminal_states=terminal_states,cancel=cancel)
            values.append({'channel':row['id'],'dPhi_dlnk':(altered['plqy']['total']-conditional['total'])/math.log(1.01)})
        result['sensitivity']=sorted(values,key=lambda r:abs(r['dPhi_dlnk']),reverse=True)
    return result
