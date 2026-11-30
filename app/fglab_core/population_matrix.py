"""AO population and bond indices of the saved real SCF/KS state.

No SCF, guessed bond orders or conversion of Löwdin WBI into NAO WBI.
Spin factors follow Multiwfn 3.8 §§3.9 / 3.11, including ROHF occupations.
"""
import numpy as np
from .models import InputError

CHARGES={'mulliken':'Mulliken','lowdin':'Löwdin','scpa':'SCPA','bickelhaupt':'Bickelhaupt','stout':'Stout–Politzer','hirshfeld':'Hirshfeld · Thakkar','becke':'Becke · modified CSD','native':'Сохранённые ORCA','ao_all':'Сравнение AO-схем'}
BONDS={'mayer':'Mayer','wiberg':'Wiberg–Löwdin','mulliken':'Mulliken overlap population','fuzzy':'Fuzzy DI','ao_all':'Сравнение AO-индексов'}
AROMATIC={'homa':'HOMA93','mcbo':'Циклический MCBO','av1245':'AV1245 / AVmin','pdi':'PDI','flu':'FLU'}
LABELS={'charges':'Атомные заряды','bond-orders':'Порядки связей','aromaticity':'Ароматичность','fukui-condensed':'Fukui · атомные индексы'}
REFERENCES={
 'mulliken':'10.1063/1.1740588','lowdin':'10.1063/1.1747632','mayer':'10.1016/0009-2614(83)80005-0',
 'wiberg':'10.1016/0040-4020(68)88057-3','hirshfeld':'10.1007/BF00549096','becke':'10.1063/1.454033',
 'homa':'10.1021/ci00011a011','flu':'10.1063/1.1824895','pdi':'10.1002/chem.200390041',
 'manual':'Multiwfn 3.8 dev (2023-08-26), §§3.9, 3.11, 3.18, 3.28.6; 10.1002/jcc.22885'}

class Matrices:
    def __init__(self,folder,log=print):
        from pathlib import Path
        import json,gemmi
        from .orca_local_fields import Wavefunction,items,OVERLAP_PREFIXES,angular
        from .memory_budget import empty,current
        folder=Path(folder);self.result=json.loads((folder/'wavefunction.json').read_text(encoding='utf-8-sig'))['result'];self.wave=Wavefunction(folder/'orca_state/job.json',self.result,density=True);w=self.wave;n=w.n
        current().require(n*n*8*18,'Матрицы популяционного анализа')
        self.S=empty((n,n));found=False
        for prefix in OVERLAP_PREFIXES:
            count=0
            for i,row in enumerate(items(w.path,prefix)):
                if i>=n:raise InputError('Лишние строки S.')
                a=np.asarray(row,float)
                if a.shape!=(n,) or not np.isfinite(a).all():raise InputError('Некорректная overlap-матрица ORCA.')
                self.S[i]=a;count=i+1
            if count:
                if count!=n:raise InputError('Неполная overlap-матрица ORCA.')
                found=True;break
        if not found:
            log('Аналитическое восстановление S из сохранённого базиса; без SCF.')
            for i in range(n):
                for j in range(i+1):self.S[i,j]=self.S[j,i]=w.overlap(i,j)
        if not np.allclose(self.S,self.S.T,atol=3e-7):raise InputError('S несимметрична.')
        self.S[:]=.5*(self.S+self.S.T)
        atoms=list(items(w.path,'Molecule.Atoms.item'));self.owner=np.concatenate([np.full(sum(2*angular(s['Shell'])+1 for s in a.get('Basis',[])),i,int) for i,a in enumerate(atoms)])
        if len(self.owner)!=n:raise InputError('AO не сопоставлены атомам.')
        self.ids=[np.flatnonzero(self.owner==i) for i in range(len(atoms))];self.z=np.array([gemmi.Element(e).atomic_number for e in self.result['elements']],float)
        self.qa=np.minimum(w.occ,1) if w.restricted else w.occ*(w.spins>0);self.qb=w.occ-self.qa
        self.pa=(w.coeff*self.qa)@w.coeff.T;self.pb=(w.coeff*self.qb)@w.coeff.T;self.P=self.pa+self.pb;self.Ta=self.pa@self.S;self.Tb=self.pb@self.S;self.T=self.Ta+self.Tb
        self.electrons=float(w.occ.sum());self.all_electron=bool(abs(self.z.sum()-float(self.result.get('charge',0))-self.electrons)<1e-5)
        self.warnings=['Mulliken/Mayer/MCBO зависят от базиса; диффузные функции могут давать нестабильные индексы. Wiberg–Löwdin отличается от Wiberg в NAO/NBO.']
        if not self.all_electron:self.warnings.append('ECP / неполные core-электроны: индексы относятся к явно представленным электронам; атомные заряды без эффективных зарядов ядер недоступны.')
        self.diagnostics={'ao_functions':n,'occupied_orbitals':len(w.occ),'electrons':self.electrons,'trace_PS':float(np.trace(self.T)),'overlap_source':'native ORCA JSON' if found else 'analytic saved AO basis','spin_electrons':float((self.qa-self.qb).sum()),'all_electron':self.all_electron}
        if abs(self.diagnostics['trace_PS']-self.electrons)>1e-4:raise InputError('Tr(PS) не соответствует числу электронов.')
        self._root=None
    def aggregate(self,diagonal):return np.bincount(self.owner,weights=diagonal,minlength=len(self.ids))
    def blocks(self,array):
        out=np.empty((len(self.ids),len(self.ids)))
        for a,ia in enumerate(self.ids):
            for b,ib in enumerate(self.ids):out[a,b]=array[np.ix_(ia,ib)].sum()
        return out
    def orthogonal(self):
        if self._root is None:
            val,vec=np.linalg.eigh(self.S)
            if val.min()<-1e-7:raise InputError('S не положительно полуопределена.')
            self.diagnostics['overlap_smallest_eigenvalue']=float(val.min());self._root=(vec*np.sqrt(np.maximum(val,0)))@vec.T
        x=self._root;return x@self.pa@x,x@self.pb@x
    def charges(self,method):
        if not self.all_electron:raise InputError('Для зарядов ECP нужны эффективные заряды каждого ядра. Полный Z подставлять нельзя.')
        c=self.wave.coeff;p=self.P;s=self.S
        if method=='mulliken':d=np.diag(self.T)
        elif method=='lowdin':a,b=self.orthogonal();d=np.diag(a+b)
        elif method=='scpa':square=c*c;d=(square/np.sum(square,axis=0))*self.wave.occ;d=d.sum(1)
        elif method=='bickelhaupt':
            local=np.diag(p);den=local[:,None]+local[None,:];weight=np.divide(local[:,None],den,out=np.zeros_like(p),where=den>1e-30);cross=p*s;np.fill_diagonal(cross,0);d=local+2*np.sum(weight*cross,axis=1)
        elif method=='stout':
            d=np.zeros(len(p))
            for col,occ in zip(c.T,self.wave.occ):
                sq=col*col;den=sq[:,None]+sq[None,:];weight=np.divide(sq[:,None],den,out=np.zeros_like(p),where=den>1e-30);cross=col[:,None]*col[None,:]*s;np.fill_diagonal(cross,0);d+=occ*(sq+2*np.sum(weight*cross,axis=1))
        else:raise InputError('Неизвестная AO-схема зарядов.')
        pop=self.aggregate(d);return {'charges_e':(self.z-pop).tolist(),'populations_e':pop.tolist(),'sum_charge_e':float((self.z-pop).sum())}
    def bond_orders(self,method):
        if method=='mulliken':total=self.blocks(2*self.P*self.S);alpha=self.blocks(2*self.pa*self.S);beta=self.blocks(2*self.pb*self.S)
        else:
            a,b=self.orthogonal() if method=='wiberg' else (self.Ta,self.Tb)
            alpha=self.blocks(2*a*a.T);beta=self.blocks(2*b*b.T);total=alpha+beta
        for v in (total,alpha,beta):np.fill_diagonal(v,0)
        return {'matrix':total.tolist(),'alpha':alpha.tolist(),'beta':beta.tolist()}
    def cycle(self,ring,basis='ao'):
        aa,bb=self.orthogonal() if basis=='lowdin' else (self.Ta,self.Tb)
        def one(matrix,order):
            ids=[self.ids[i] for i in order];product=matrix[np.ix_(ids[0],ids[1])]
            for i in range(1,len(ids)-1):product=product@matrix[np.ix_(ids[i],ids[i+1])]
            return float(np.trace(product@matrix[np.ix_(ids[-1],ids[0])]))
        factor=2.**(len(ring)-1);values=[factor*.5*(one(m,ring)+one(m,list(reversed(ring)))) for m in (aa,bb)]
        return {'value':sum(values),'alpha':values[0],'beta':values[1],'normalized':float(np.sign(sum(values))*abs(sum(values))**(1/len(ring))),'direction':'average clockwise / anticlockwise','basis':'Löwdin' if basis=='lowdin' else 'original AO'}
