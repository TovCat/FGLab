"""ORCA own-basis DIPRO and supermolecular/CP workflows."""
from pathlib import Path
import json
import numpy as np
from .models import HARTREE_V,HARTREE_KJMOL,InputError
from .project_store import atomic_json

def lowdin_coupling(h,overlap):
    h=np.asarray(h,float);s=float(overlap)
    if h.shape!=(2,2) or not np.isfinite(h).all() or not np.allclose(h,h.T,atol=1e-10) or not np.isfinite(s) or abs(s)>1-1e-7:raise InputError('Вырожденная или несимметричная двухсайтовая проекция DIPRO.')
    # Analytic S^(-1/2) for S=[[1,s],[s,1]], avoiding LAPACK/BLAS in the
    # postprocessing process without changing Lowdin's definition.
    plus,minus=(1+s)**-.5,(1-s)**-.5
    x=np.array([[(plus+minus)/2,(plus-minus)/2],[(plus-minus)/2,(plus+minus)/2]])
    return np.einsum('ij,jk,kl->il',x,h,x,optimize=False)

def dipro_projection(ca,cb,cd,eps,overlap,occupied_a,occupied_b):
    """Embedding is checked against the dimer AO metric before projection."""
    ca,cb,cd,eps,overlap=(np.asarray(a,dtype=float) for a in (ca,cb,cd,eps,overlap))
    if any(a.ndim!=2 for a in (ca,cb,cd,overlap)) or eps.ndim!=1 or not all(np.isfinite(a).all() for a in (ca,cb,cd,eps,overlap)):
        raise InputError('Некорректные матрицы/энергии орбиталей DIPRO.')
    na,nb=ca.shape[0],cb.shape[0]
    if overlap.shape!=(na+nb,na+nb) or cd.shape!=(na+nb,len(eps)):raise InputError('AO-размерности мономеров и димера не совпадают.')
    result={}
    for carrier,ia,ib in [('hole',occupied_a-1,occupied_b-1),('electron',occupied_a,occupied_b)]:
        if not 0<=ia<ca.shape[1] or not 0<=ib<cb.shape[1]:raise InputError('Нет HOMO/LUMO в базисе мономера.')
        q=np.zeros((na+nb,2));q[:na,0]=ca[:,ia];q[na:,1]=cb[:,ib]
        sq=np.einsum('ij,jk->ik',overlap,q,optimize=False)
        g=np.einsum('ki,kj->ij',q,sq,optimize=False)
        if not np.allclose(np.diag(g),1,atol=1e-6):raise InputError('Нормировка собственных AO-базисов не совпала при DIPRO.')
        projection=np.einsum('ki,kj->ij',cd,sq,optimize=False)
        error=float(np.max(abs(np.einsum('ki,kj->ij',projection,projection,optimize=False)-g)))
        if error>2e-6:raise InputError('Неполная проекция DIPRO: проверьте линейную зависимость базиса.')
        h=np.einsum('ki,k,kj->ij',projection,eps,projection,optimize=False)*HARTREE_V
        effective=lowdin_coupling((h+h.T)/2,float(g[0,1]));v=float(effective[0,1])
        result[carrier]={'V_signed_ev':v,'V_abs_ev':abs(v),'overlap':float(g[0,1]),'H_ev':h.tolist(),'orthogonal_H_ev':effective.tolist(),'projection_error':error}
    return result


def dipro(job):
    from .orca_backend import calculate,export_wavefunction
    from .orca_output import matrices
    a,b,settings,folder=job;folder=Path(folder).resolve();folder.mkdir(parents=True,exist_ok=True)
    if a.get('charge',0) or b.get('charge',0) or a.get('multiplicity',1)!=1 or b.get('multiplicity',1)!=1:raise InputError('DIPRO: нужны нейтральные замкнутооболочечные мономеры.')
    wf=[]
    for i,m in enumerate((a,b,{'elements':a['elements']+b['elements'],'xyz_a':a['xyz_a']+b['xyz_a']})):
        result=calculate(m['elements'],m['xyz_a'],0,1,settings,folder/str(i));export_wavefunction(result,matrices=True);wf.append(matrices(Path(result['folder'])/'job.json'))
    (ca,ea,sa,na,ma),(cb,eb,sb,nb,mb),(cd,ed,s,nd,md)=wf
    n=ca.shape[0]
    if not np.allclose(s[:n,:n],sa,atol=1e-7) or not np.allclose(s[n:,n:],sb,atol=1e-7):raise InputError('ORCA: порядок/нормировка AO мономеров и димера не согласованы.')
    if [x['Basis'] for x in ma['Atoms']]+[x['Basis'] for x in mb['Atoms']]!=[x['Basis'] for x in md['Atoms']]:raise InputError('ORCA: базисы мономеров и димера отличаются; DIPRO не определена.')
    result=dipro_projection(ca,cb,cd,ed,s,na,nb)
    for carrier,ia,ib in [('hole',na-1,nb-1),('electron',na,nb)]:
        gaps=[]
        for eps,index,occupied in [(ea,ia,na),(eb,ib,nb)]:
            family=np.arange(occupied) if carrier=='hole' else np.arange(occupied,len(eps));others=family[family!=index];gaps.append(float(np.min(abs(eps[others]-eps[index]))*HARTREE_V) if len(others) else None)
        result[carrier]['nearest_orbital_gaps_ev']=gaps;result[carrier]['warnings']=['Близкие орбитали: проверьте двухсостоянийную модель.'] if any(g is not None and g<.05 for g in gaps) else []
    atomic_json(folder/'dipro-projection.json',{'stage':'projection_complete','engine':'ORCA','definition':'C_dimer^T S_dimer q; own monomer bases; two-state symmetric Lowdin; no misuse of two-electron FockMatrix export'})
    atomic_json(folder/'couplings.json',result);return result


def supermolecule(a,b,settings,folder,counterpoise=False):
    from .orca_backend import calculate
    folder=Path(folder).resolve();qa,qb=int(a.get('charge',0)),int(b.get('charge',0));md=int(settings.get('dimer_multiplicity',1));elements=a['elements']+b['elements'];xyz=a['xyz_a']+b['xyz_a']
    eab=calculate(elements,xyz,qa+qb,md,settings,folder/'dimer')['energy_hartree'];energies=[]
    for i,(current,other) in enumerate(((a,b),(b,a))):
        el=current['elements']+(other['elements'] if counterpoise else []);points=current['xyz_a']+(other['xyz_a'] if counterpoise else [])
        ghost=list(range(len(current['elements']),len(el))) if counterpoise else []
        result=calculate(el,points,int(current.get('charge',0)),int(current.get('multiplicity',1)),settings,folder/f'monomer_{i}',ghosts=ghost);energies.append(result['energy_hartree'])
    return {'total_kjmol':(eab-sum(energies))*HARTREE_KJMOL,'dimer_hartree':eab,'monomers_hartree':energies,'counterpoise':bool(counterpoise),'method':'ORCA supermolecular electronic energy at fixed geometry; ghost basis for Boys-Bernardi CP'}
