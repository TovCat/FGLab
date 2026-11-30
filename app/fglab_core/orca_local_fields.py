"""Offline SCF orbital/density grids from native ORCA 6.1 JSON.

Only spatial postprocessing. ORCA real-solid-harmonic order is 0,+1,-1,...;
its m=3,4,7,8,... phases differ from conventional real harmonics. Radial
contractions are normalized separately. Native overlap samples and MO norms
are checked before evaluating any grid. No SCF, GBW reader or fitted-charge ESP surrogate.
"""
from pathlib import Path
from functools import lru_cache
import math,json
import numpy as np
from .models import BOHR,InputError

OVERLAP_PREFIXES=('Molecule.S-Matrix.item','Molecule.1elIntegrals.S.item','1elIntegrals.S.item','Molecule.S.item','S-Matrix.item','S.item','Molecule.OverlapMatrix.item','Molecule.Integrals.S.item','Molecule.1elIntegrals.S-Matrix.item')

def items(path,prefix):
    import ijson
    try:
        with Path(path).open('rb') as f:yield from ijson.items(f,prefix,use_float=True)
    except ijson.JSONError as error:raise InputError('Повреждённый / неполный JSON ORCA: '+str(error)) from error
def first(path,prefix,default=None):return next(items(path,prefix),default)

@lru_cache(None)
def harmonic(l,m):
    """Cartesian polynomial of ORCA's normalized real solid harmonic."""
    from numpy.polynomial import Legendre,Polynomial
    import itertools
    order=abs(m);d=Legendre.basis(l).convert(kind=Polynomial).deriv(order).coef;out={};phase=(-1)**((order-1)//2) if order else 1
    norm=math.sqrt((2*l+1)/(4*math.pi)*math.factorial(l-order)/math.factorial(l+order))*(math.sqrt(2)*phase if order else 1)
    for k,c in enumerate(d):
        power=l-order-k
        if abs(c)<1e-14:continue
        if power<0 or power%2:raise InputError('Несогласованный полином гармоники.')
        n=power//2
        for j in range(order+1):
            factor=(1j**j).real if m>=0 else (1j**j).imag
            if not factor:continue
            for x in range(n+1):
                for y in range(n-x+1):
                    z=n-x-y;key=(order-j+2*x,j+2*y,k+2*z);mult=math.factorial(n)/(math.factorial(x)*math.factorial(y)*math.factorial(z));out[key]=out.get(key,0)+norm*c*math.comb(order,j)*factor*mult
    return tuple((p,float(c)) for p,c in out.items() if abs(c)>1e-14)

def angular(shell):
    name=str(shell).lower().strip();letters={'s':0,'p':1,'d':2,'f':3,'g':4,'h':5,'i':6,'k':7,'m':9,'n':10}
    l=int(name) if name.isdigit() else letters.get(name)
    if l is None or not 0<=l<=10:raise InputError('Локальный просмотр не поддерживает эту оболочку: '+name+'. Используйте резервный ORCA CUBE.')
    return l

def primitive_overlap(a,b,A,B,la,lb):
    p=a[:,None]+b[None,:];P=(a[:,None,None]*A+b[None,:,None]*B)/p[:,:,None];value=np.exp(-a[:,None]*b[None,:]/p*np.sum((A-B)**2))
    for axis in range(3):
        v=np.zeros_like(p)
        for i in range(la[axis]+1):
            for j in range(lb[axis]+1):
                k=i+j
                if k%2:continue
                moment=math.prod(range(1,k,2))*np.sqrt(np.pi)/(2**(k//2)*p**((k+1)/2));v+=math.comb(la[axis],i)*math.comb(lb[axis],j)*(P[:,:,axis]-A[axis])**(la[axis]-i)*(P[:,:,axis]-B[axis])**(lb[axis]-j)*moment
        value*=v
    return value

class Wavefunction:
    def __init__(self,path,result,*,spin=None,index=None,density=False):
        self.path=Path(path);unit=first(path,'Molecule.CoordinateUnits');factor={'Angs':1.,'Angstrom':1.,'Angstroms':1.,'Bohrs':BOHR,'Bohr':BOHR,'AU':BOHR,'a.u.':BOHR}.get(unit)
        if factor is None:raise InputError('Неизвестные координатные единицы ORCA JSON: '+str(unit))
        atoms=list(items(path,'Molecule.Atoms.item'));xyz=np.array([a['Coords'] for a in atoms],float)*factor
        import gemmi
        if [gemmi.Element(int(a['ElementNumber'])).name for a in atoms]!=result['elements'] or not np.allclose(xyz,result['geometry_a'],atol=2e-5):raise InputError('JSON не соответствует геометрии / атомному порядку сохранённой волновой функции.')
        if first(path,'Molecule.MolecularOrbitals.EnergyUnit') not in ('Eh','Hartree','a.u.'):raise InputError('Неизвестные единицы MO ORCA JSON.')
        self.xyz=xyz;self.basis=[];self.shells=[]
        for atom in atoms:
            center=np.array(atom['Coords'],float)*factor/BOHR
            for shell in atom.get('Basis',[]):
                l=angular(shell['Shell']);a=np.array(shell['Exponents'],float);c=np.array(shell['Coefficients'],float)
                if a.ndim!=1 or c.shape!=a.shape or not len(a) or not np.isfinite([a,c]).all() or np.any(a<=0):raise InputError('Некорректная контракция ORCA JSON.')
                power=l+1.5;overlap=(2*np.sqrt(a[:,None]*a[None,:])/(a[:,None]+a[None,:]))**power;norm=float(c@overlap@c)
                if norm<=0:raise InputError('Нулевая норма контракции.')
                radial=c/np.sqrt(norm)*np.sqrt(2*(2*a)**power/math.gamma(power));entry=(center,l,a,radial);start=len(self.basis);self.shells.append((start,entry))
                for m in [0]+[v for n in range(1,l+1) for v in (n,-n)]:self.basis.append((entry,harmonic(l,m)))
        if not self.basis:raise InputError('JSON не содержит базис. Подготовьте данные для локальной визуализации через ORCA.')
        from .orca_mo_layout import inventory
        layout=inventory(path,result);self.n=len(self.basis);orb=layout['orbitals'];self.restricted=layout['restricted']
        if not density and (spin not in ('alpha','beta') or index is None or not 1<=int(index)<=len(orb[spin]['energies_hartree'])):raise InputError('Недопустимая орбиталь.')
        from .memory_budget import empty
        maximum=sum(q>1e-8 and entry[0] is not None for q,entry in zip(layout['effective_occupancies'],layout['entries'])) if density else 1
        self.coeff=empty((self.n,max(1,maximum)));occupancies=[];spins=[];energies=[];selected=0;seen=0
        for i,mo in enumerate(items(path,'Molecule.MolecularOrbitals.MOs.item')):
            if i>=len(layout['entries']):raise InputError('JSON изменился при чтении.')
            channel,local=layout['entries'][i];seen=i+1;occ=layout['effective_occupancies'][i]
            if channel is None:continue
            keep=occ>1e-8 if density else local==int(index)-1 and (self.restricted or channel==spin)
            if not keep:continue
            column=np.asarray(mo.get('MOCoefficients',[]),float)
            if column.shape!=(self.n,) or not np.isfinite(column).all():raise InputError('Размер / тип коэффициентов MO не согласован с пространственным базисом.')
            self.coeff[:,selected]=column;occupancies.append(occ);energies.append(float(mo['OrbitalEnergy']));spins.append(1 if channel=='alpha' else -1);selected+=1
            if not density:break # inventory already verified the entire JSON
        if (density and seen!=len(layout['entries'])) or not selected:raise InputError('MO JSON неполон.')
        self.coeff=self.coeff[:,:selected];self.occ=np.asarray(occupancies);self.spins=np.asarray(spins);self.density=density;self.energies=np.asarray(energies)
        self.validate_overlap()
    def overlap(self,i,j):
        (ea,pa),(eb,pb)=self.basis[i],self.basis[j];A,la,a,ca=ea;B,lb,b,cb=eb;value=0.
        for p,x in pa:
            for q,y in pb:value+=x*y*float(ca@primitive_overlap(a,b,A,B,p,q)@cb)
        return value
    def validate_overlap(self):
        # Samples exercise each angular shell and interatomic angular phases.
        probes=set(np.linspace(0,self.n-1,min(self.n,18),dtype=int).tolist());probes.update(start for start,shell in self.shells);probes=sorted(probes)
        if len(probes)>64:probes=sorted(set(np.linspace(0,self.n-1,64,dtype=int)))
        pairs={(i,i) for i in probes}
        for i in probes:
            for j in probes[:min(8,len(probes))]:pairs.add((i,j))
        wanted={}
        for i,j in sorted(pairs):wanted.setdefault(i,[]).append(j)
        present=False;norms=np.zeros(self.coeff.shape[1]);rows=0
        for prefix in OVERLAP_PREFIXES:
            rows=0
            for i,row in enumerate(items(self.path,prefix)):
                array=np.asarray(row,float)
                if i>=self.n or array.shape!=(self.n,) or not np.isfinite(array).all():raise InputError('Неполный AO overlap ORCA JSON.')
                norms+=self.coeff[i]*(array@self.coeff)
                for j in wanted.get(i,()):
                    if not np.isclose(self.overlap(i,j),array[j],atol=3e-6,rtol=2e-5):raise InputError('Конвенции базиса / нормировка не согласованы с native AO overlap. Используйте ORCA CUBE.')
                rows=i+1
            if rows:present=True;break
        self.overlap_validation='native S samples / MO norms'
        if present and rows!=self.n:raise InputError('Неполный AO overlap ORCA JSON.')
        if not present:
            # Some orca_2json builds omit S or use a different output key.
            # MO+basis suffice: integrate the very same normalized AO functions
            # analytically. S is symmetric; integrate each pair once and
            # retain just one triangular row.
            norms[:]=0
            for i in range(self.n):
                row=np.fromiter((self.overlap(i,j) for j in range(i+1)),float,count=i+1)
                c=self.coeff[i]
                norms+=c*(2*(row[:i]@self.coeff[:i])+row[i]*c)
            self.overlap_validation='analytic AO S / MO norms (native S absent)'
        if not np.allclose(norms,1,atol=4e-5):raise InputError('Норма выбранных MO JSON не согласована с S.')
    def values(self,points_a):
        points=np.asarray(points_a,float)/BOHR;out=np.zeros((len(points),self.coeff.shape[1]))
        for start,(center,l,exponents,radial) in self.shells:
            d=points-center;r2=np.einsum('pi,pi->p',d,d)
            rad=np.einsum('pi,i->p',np.exp(-r2[:,None]*exponents),radial)
            count=2*l+1
            if not l:
                weight=self.basis[start][1][0][1]
                out+=rad[:,None]*(weight*self.coeff[start])
                continue
            powers=[]
            for axis in d.T:
                values=[1.,axis]
                for _ in range(2,l+1):values.append(values[-1]*axis)
                powers.append(values)
            ao=np.empty((len(points),count))
            for offset in range(count):
                poly=self.basis[start+offset][1];v=np.zeros(len(points))
                for (i,j,k),c in poly:v+=c*powers[0][i]*powers[1][j]*powers[2][k]
                ao[:,offset]=v*rad
            out+=ao@self.coeff[start:start+count]
        return out
    def densities(self,points):
        values=self.values(points);squared=values*values;rho=squared@self.occ
        if self.restricted:
            # ROHF/ROKS singly occupied orbitals carry one alpha electron.
            spin=squared@(2*np.minimum(self.occ,1)-self.occ)
        else:spin=squared@(self.occ*self.spins)
        return rho,spin
    def block_size(self,memory_gb=1.):
        from .memory_budget import system_available
        available=min(int(float(memory_gb)*1024**3),system_available() or 512*1024**2);per_point=8*(self.coeff.shape[1]*3+max(len(s[1][2]) for s in self.shells)*3+self.n+3*max(s[1][1] for s in self.shells)+40)
        return max(1,min(4096,int(available*.08/max(per_point,1))))

def run(data,log=print):
    from .nci_fields import grid,points,write_cube
    from .memory_budget import empty
    from .project_store import atomic_json
    source=Path(data['folder'])
    if data['mode'] not in ('orbital','density','alpha_density','beta_density','esp'):raise InputError('Неизвестное локальное поле.')
    doc=json.loads((source/'wavefunction.json').read_text());result=doc['result'];mode=data['mode'];wave=Wavefunction(source/'orca_state/job.json',result,spin=data.get('spin'),index=data.get('index'),density=mode!='orbital');origin,axes,shape=grid(result['geometry_a'],data['spacing_a'],3);folder=Path(data['settings']['output'])/'field-output';folder.mkdir(parents=True,exist_ok=True);count=math.prod(shape);rho=empty(shape);spinfield=empty(shape) if mode=='density' else None;block=wave.block_size(data['settings']['memory_gb'])
    potential=None
    if mode=='esp':
        from .local_esp import ElectrostaticPotential
        potential=ElectrostaticPotential(wave,result,log);block=min(block,512)
    for start in range(0,count,block):
        stop=min(start+block,count);p=points(origin,axes,shape,start,stop)
        if mode=='esp':rho.reshape(-1)[start:stop]=potential.values(p)
        elif mode!='orbital':
            a,b=wave.densities(p)
            if mode=='density':rho.reshape(-1)[start:stop]=a;spinfield.reshape(-1)[start:stop]=b
            else:rho.reshape(-1)[start:stop]=.5*(a+b if mode=='alpha_density' else a-b)
        else:rho.reshape(-1)[start:stop]=wave.values(p)[:,0]
        log(f'FGLAB_GRID {stop}/{count}')
        if start==0 or stop==count:log(f'Локальная сетка {stop}/{count} точек; ORCA не запускается.')
    if mode=='density':
        write_cube(folder/'Dt.cube',result['elements'],result['geometry_a'],origin,axes,rho,'SCF density from native ORCA JSON; client postprocessing',header='FGLab electron density')
        write_cube(folder/'Ds.cube',result['elements'],result['geometry_a'],origin,axes,spinfield,'SCF spin density from native ORCA JSON; client postprocessing',header='FGLab spin density')
    elif mode in ('alpha_density','beta_density','esp'):write_cube(folder/'scalar.cube',result['elements'],result['geometry_a'],origin,axes,rho,'SCF '+mode+' from ORCA JSON; analytic Gaussian Coulomb integrals for ESP',header='FGLab molecular scalar field')
    else:write_cube(folder/'orbital.cube',result['elements'],result['geometry_a'],origin,axes,rho,'MO from native ORCA JSON; client postprocessing',header='FGLab molecular orbital')
    from .scf_payload_cache import digest
    output_sha={p.name:digest(p) for p in folder.glob('*.cube')}
    atomic_json(folder/'local-field.json',{'output_sha256':output_sha,'algorithm':'ORCA-real-solid-harmonics-6.1-v1','mode':mode,'spacing_a':data['spacing_a'],'spin':data.get('spin'),'index':data.get('index'),'execution_location':'client','source_request':data['cache_stamp'],'validation':'native energies, geometry; '+wave.overlap_validation,'density_model':'saved SCF molecular orbitals; ECP core electrons are not reconstructed'});return folder
