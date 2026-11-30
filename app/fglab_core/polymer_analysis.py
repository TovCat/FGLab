"""Scalar oligomer extrapolation; numerical stability is not DFT accuracy."""
import numpy as np

PROPERTIES={'homo_ev':'HOMO, эВ','lumo_ev':'LUMO, эВ','ks_gap_ev':'Щель Кона—Шэма, эВ','ip_ev':'Вертикальный IP, эВ','ea_ev':'Вертикальное EA, эВ','fundamental_gap_ev':'Фундаментальная щель IP−EA, эВ','optical_ev':'Энергия выбранного возбуждения, эВ','alpha_per_unit':'Поляризуемость / n, a.u.','alpha_parallel_per_unit':'α вдоль цепи / n, a.u.','lambda_hole_ev':'Реорганизация дырки, эВ','lambda_electron_ev':'Реорганизация электрона, эВ'}


def extrapolate(rows,key,*,absolute=.03,relative=.01,min_points=6,cancel_event=None):
    from scipy.optimize import curve_fit
    good=[r for r in rows if r.get('status')=='completed' and np.isfinite(r.get('values',{}).get(key,np.nan))]
    good.sort(key=lambda r:r['n']);result={'property':key,'status':'insufficient','reason':'Недостаточно успешных точек.','models':[],'n':[r['n'] for r in good],'values':[r['values'][key] for r in good],'numerical_uncertainty_only':True}
    if len(good)<min_points:return result
    branches={(r.get('branch','controlled'),r.get('state_rule',''),r.get('theory_hash','')) for r in good}
    if len(branches)>1 or any(r.get('incomparable') or key in r.get('incomparable_properties',[]) for r in good):result.update(status='incomparable',reason='Разные конформационные ветви, протоколы или неоднозначная идентичность состояния.');return result
    n=np.asarray(result['n'],float);y=np.asarray(result['values'],float)
    if len(np.unique(n))!=len(n):result.update(status='incomparable',reason='Выберите один конформер/результат для каждого n.');return result
    tolerance=max(float(absolute),float(relative)*max(abs(float(y[-1])),1e-8));models=[]
    definitions=[('1/n',lambda x,p,a:p+a/x,2),('1/n + 1/n²',lambda x,p,a,b:p+a/x+b/x**2,3),('exp',lambda x,p,a,t:p+a*np.exp(-x/t),3)]
    for name,fn,k in definitions:
        if len(n)<k+3:continue
        for cut in range(min(3,len(n)-k-2)):
            if cancel_event is not None and cancel_event.is_set():
                from concurrent.futures import CancelledError
                raise CancelledError()
            x,z=n[cut:],y[cut:]
            try:
                if name=='exp':params,cov=curve_fit(fn,x,z,p0=(z[-1],z[0]-z[-1],max(1.,np.ptp(x)/2)),bounds=([-np.inf,-np.inf,.05],[np.inf,np.inf,1e5]),maxfev=15000)
                else:
                    matrix=np.column_stack([np.ones(len(x)),1/x]+([1/x**2] if k==3 else []));params=np.linalg.lstsq(matrix,z,rcond=None)[0];variance=np.sum((matrix@params-z)**2)/(len(x)-k);cov=variance*np.linalg.inv(matrix.T@matrix)
                residual=z-fn(x,*params);rmse=float(np.sqrt(np.mean(residual**2)));uncertainty=float(np.sqrt(max(0,cov[0,0])))
                # Covariance correlations detect the nearly unidentifiable
                # exponential offset/amplitude limit, independent of units.
                sd=np.sqrt(np.maximum(np.diag(cov),1e-30));corr=cov/np.outer(sd,sd);condition=float(np.linalg.cond(corr));identifiable=np.isfinite(cov).all() and condition<1e9 and (name!='exp' or .051<params[2]<1e4)
                aicc=len(x)*np.log(max(float(np.mean(residual**2)),1e-30))+2*k+2*k*(k+1)/(len(x)-k-1)
                models.append({'model':name,'cut':cut,'parameters':params.tolist(),'limit':float(params[0]),'rmse':rmse,'limit_se':uncertainty,'aicc':float(aicc),'identifiable':bool(identifiable),'residuals':residual.tolist(),'fit_n':x.tolist()})
            except (ValueError,RuntimeError,np.linalg.LinAlgError,FloatingPointError):continue
    result['models']=models;usable=[m for m in models if m['identifiable'] and m['rmse']<=tolerance and 2*m['limit_se']<=2*tolerance]
    if not usable:result.update(status='not-converged',reason='Экстраполяция неустойчива или её предел не идентифицируется.');return result
    best=min(usable,key=lambda m:m['aicc']);close=[m for m in usable if m['cut'] or m['aicc']<=best['aicc']+6]
    spread=max(m['limit'] for m in close)-min(m['limit'] for m in close);increments=np.abs(np.diff(y[-4:]));tail=float(np.max(increments));parity=[]
    for odd in (0,1):
        mask=(n.astype(int)%2)==odd
        if mask.sum()>=3:
            x=n[mask][-4:];z=y[mask][-4:];p=np.linalg.lstsq(np.column_stack([np.ones(len(x)),1/x]),z,rcond=None)[0];parity.append(float(p[0]))
    missing=[r['n'] for r in rows if r.get('status')!='completed' and min(n)<=r['n']<=max(n)]
    result.update(limit=best['limit'],limit_se=best['limit_se'],model_spread=float(spread),best=best,tail_increment=tail,tolerance=tolerance,parity_limits=parity,missing=missing)
    reason=[]
    if len(parity)<2:reason.append('нет трёх точек каждой чётности')
    elif abs(parity[0]-parity[1])>2*tolerance:reason.append('чётная и нечётная ветви расходятся')
    residual=np.asarray(best['residuals']);correlation=float(np.corrcoef(residual[:-1],residual[1:])[0,1]) if len(residual)>3 and np.std(residual)>1e-10 else 0.
    if best['rmse']>tolerance*.2 and correlation>.6:reason.append('систематическая структура остатков')
    if missing:reason.append('внутри ряда есть неуспешные точки')
    if tail>tolerance:reason.append('последние приращения выше допуска')
    if spread>2*tolerance:reason.append('предел зависит от модели/отсечения коротких цепей')
    if abs(y[-1]-best['limit'])>2*tolerance:reason.append('последняя точка ещё далека от предела')
    # Require a larger confirming length after an apparent short plateau.
    if n[-1]<1.25*n[-4]:reason.append('нужна дополнительная точка большей длины')
    result.update(status='not-converged' if reason else 'converged',reason='; '.join(reason) if reason else 'Подтверждены приращения, чётность и устойчивость предела по моделям/окнам.')
    return result


def next_length(done,start,maximum):
    """Small lengths first; each sparse even probe gets an odd companion."""
    start=int(start);maximum=int(maximum);seen=set(map(int,done))
    schedule=list(range(start,min(maximum,6)+1));n=max(8,start)
    while n<=maximum:
        schedule.extend([n,n+1]);n=max(n+2,int(np.ceil(n*1.25)))
    schedule.append(maximum)
    return next((n for n in schedule if start<=n<=maximum and n not in seen),None)


def extract(summary,n,selection=None):
    """Only explicitly identified physical quantities enter scalar fits."""
    result={};front=summary.get('orbitals',{})
    channels=[front.get(spin,{}) for spin in ('alpha','beta')]
    homo=[q['homo_ev'] for q in channels if isinstance(q.get('homo_ev'),(int,float))];lumo=[q['lumo_ev'] for q in channels if isinstance(q.get('lumo_ev'),(int,float))]
    if homo:result['homo_ev']=float(max(homo))
    if lumo:result['lumo_ev']=float(min(lumo))
    if homo and lumo:result['ks_gap_ev']=result['lumo_ev']-result['homo_ev']
    # Property-specific parsers supply the normalized keys; retain raw results
    # in their standard folders rather than interpreting energies by position.
    from .polymer_results import scalar_properties
    result.update(scalar_properties(summary,n,selection or {}));return result
