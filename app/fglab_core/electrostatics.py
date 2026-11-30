"""Planar Fourier Green function; 2D PBC, no normal images, vacuum=0."""
from dataclasses import dataclass,field
import numpy as np
from scipy.ndimage import map_coordinates
from .models import BOHR,HARTREE_V,InputError
from .task_messages import event

@dataclass
class Slab:
    frame: np.ndarray
    lattice: np.ndarray
    atoms: np.ndarray
    atom_q: np.ndarray
    electrons: list
    probe_z: float
    x: np.ndarray
    y: np.ndarray
    molecules: list
    surface_info: dict = field(default_factory=dict)

def make_slab(c,results,s):
    from dataclasses import replace
    from .surface_cut import best_cut,indices
    automatic=best_cut(c,indices(s)) if getattr(s,'termination_mode','manual')=='auto' else None
    active=replace(s,termination=automatic['termination'],termination_mode='manual') if automatic else s
    slab=_make_slab(c,results,active)
    if automatic:slab.surface_info['automatic_cut']=automatic
    return slab

def _make_slab(c,results,s):
    if s.surface=='hkl':return make_miller_slab(c,results,s)
    a,b,k={'ab':(0,1,2),'ac':(0,2,1),'bc':(1,2,0)}[s.surface]
    va,vb,vn=c.cell[[a,b,k]];ex=va/np.linalg.norm(va);ey=vb-vb@ex*ex;ey/=np.linalg.norm(ey)
    ez=np.cross(ex,ey);ez*=np.sign(ez@vn)*s.side;frame=np.column_stack([ex,ey,ez])
    lattice=np.array([va@frame,vb@frame])[:,:2]/BOHR
    inv=np.linalg.inv(c.cell);atoms=[];charges=[];electrons=[];molecules=[]
    for layer in range(s.layers):
        for inst in c.instances:
            com=inst.xyz.mean(axis=0);f=com@inv
            shift=(layer-np.floor(f[k]-s.termination)-s.termination)*vn
            xyz=inst.xyz+shift;r=results[inst.species]
            atoms.append(xyz@frame/BOHR);charges.append(r['charges'] if s.mode!='density' else r['nuclear_charges'])
            if s.mode=='density':
                electrons.append(((r['density_points_a']@inst.rotation+com+shift)@frame/BOHR,-r['electron_weights']))
            molecules.append((inst.species,xyz))
    atoms=np.concatenate(atoms);charges=np.concatenate(charges)
    v1=lattice[0]*BOHR*s.repeats_x;v2=lattice[1]*BOHR*s.repeats_y;corners=np.array([[0,0],v1,v2,v1+v2])
    x=np.linspace(corners[:,0].min(),corners[:,0].max(),s.nx);y=np.linspace(corners[:,1].min(),corners[:,1].max(),s.ny)
    return Slab(frame,lattice,atoms,charges,electrons,float(atoms[:,2].max()+s.distance_a/BOHR),x,y,molecules)

def make_miller_slab(c,results,s):
    from .surfaces import miller_slab
    from .maps import map_axes
    cut=miller_slab(c,(s.h,s.k,s.l),s.side,s.layers,s.termination)
    atoms=[];charges=[];electrons=[];molecules=[]
    for index,xyz in cut.molecules:
        instance=c.instances[index];result=results[instance.species]
        atoms.append(xyz@cut.frame/BOHR)
        charges.append(result['charges'] if s.mode!='density' else result['nuclear_charges'])
        if s.mode=='density':
            shift=xyz[0]-instance.xyz[0]
            pts=result['density_points_a']@instance.rotation+instance.xyz.mean(axis=0)+shift
            electrons.append((pts@cut.frame/BOHR,-result['electron_weights']))
        molecules.append((instance.species,xyz))
    atoms=np.concatenate(atoms);charges=np.concatenate(charges)
    reference=max(float(atoms[:,2].max())*BOHR,cut.cut_height_a)
    metadata=cut.metadata();metadata['reference_height_lab_a']=reference
    metadata['cut_plane_z_a']=cut.cut_height_a-reference
    x,y=map_axes(cut.lattice,s.repeats_x,s.repeats_y,s.nx,s.ny)
    return Slab(cut.frame,cut.lattice/BOHR,atoms,charges,electrons,
                (reference+s.distance_a)/BOHR,x,y,molecules,metadata)

def mode_grid(lattice,size):
    freq=np.fft.fftfreq(size)*size;p,q=np.meshgrid(freq,freq,indexing='ij')
    g=np.stack([p,q],axis=-1)@(2*np.pi*np.linalg.inv(lattice).T);length=np.linalg.norm(g,axis=-1)
    keep=(length>1e-14)&(abs(p)<size//2)&(abs(q)<size//2)
    return g,length,keep

def point_coefficients(lattice,xyz,q,z,size):
    area=abs(np.linalg.det(lattice));g,k,keep=mode_grid(lattice,size);gv,kv=g[keep],k[keep]
    values=np.zeros(len(kv),complex)
    for i in range(0,len(kv),512):
        gg=gv[i:i+512];kk=kv[i:i+512];v=np.zeros(len(kk),complex)
        for j in range(0,len(q),1024):
            r=xyz[j:j+1024];v+=np.exp(-kk[:,None]*abs(z-r[:,2])[None,:]-1j*gg@r[:,:2].T)@q[j:j+1024]
        values[i:i+512]=2*np.pi/area*v/kk
    coeff=np.zeros((size,size),complex);coeff[keep]=values
    coeff[0,0]=-2*np.pi/area*np.dot(q,abs(z-xyz[:,2])+xyz[:,2])
    return coeff

def electronic_coefficients(lattice,sources,z,size,dz):
    area=abs(np.linalg.det(lattice));inv=np.linalg.inv(lattice);g,k,keep=mode_grid(lattice,size)
    zlo=min(r[:,2].min() for r,_ in sources);zhi=max(r[:,2].max() for r,_ in sources);z0=np.floor(zlo/dz)*dz
    nz=int(np.ceil((zhi-z0)/dz))+2
    if nz>15000:raise InputError('Более 15000 слоёв плотностной сетки; увеличьте шаг Z/уменьшите толщину.')
    zero=sum(np.dot(w,abs(z-r[:,2])+r[:,2]) for r,w in sources)
    coeff=np.zeros((size,size),complex)
    # Stream 32 z layers at a time: memory independent of slab thickness.
    for first in range(0,nz,32):
        last=min(first+32,nz);grid=np.zeros((last-first,size,size));flat=grid.ravel()
        for points,weights in sources:
            mask=(points[:,2]>=z0+(first-1)*dz)&(points[:,2]<z0+last*dz)
            selected=points[mask];selected_weights=weights[mask]
            for start in range(0,len(selected_weights),100_000):
                r=selected[start:start+100_000];w=selected_weights[start:start+100_000]
                uv=np.mod(r[:,:2]@inv,1)*size;zf=(r[:,2]-z0)/dz
                u0,v0=np.floor(uv).astype(int).T;k0=np.floor(zf).astype(int);du,dv=(uv-np.floor(uv)).T;dk=zf-k0
                for a in (0,1):
                    inblock=(k0+a>=first)&(k0+a<last)
                    for b in (0,1):
                        for c in (0,1):
                            ids=((k0+a-first)*size+(u0+b)%size)*size+(v0+c)%size
                            ww=w*(dk if a else 1-dk)*(du if b else 1-du)*(dv if c else 1-dv)
                            np.add.at(flat,ids[inblock],ww[inblock])
        for i in range(last-first):
            if np.any(grid[i]):coeff+=np.fft.fft2(grid[i])*np.exp(-k*abs(z-z0-(first+i)*dz))
    freq=np.fft.fftfreq(size);correction=np.sinc(freq)[:,None]**2*np.sinc(freq)[None,:]**2
    coeff[keep]*=2*np.pi/area/k[keep]/correction[keep];coeff[~keep]=0;coeff[0,0]=-2*np.pi/area*zero
    return coeff

def sample_coefficients(coeff,lattice,x,y):
    size=len(coeff);field=np.fft.ifft2(coeff).real*size**2;xx,yy=np.meshgrid(x/BOHR,y/BOHR)
    uv=np.stack([xx,yy],axis=-1)@np.linalg.inv(lattice);coords=np.mod(uv.reshape(-1,2),1).T*size
    return map_coordinates(field,coords,order=3,mode='grid-wrap',prefilter=True).reshape(len(y),len(x))*HARTREE_V

def solve(slab,s,log=print,return_coefficients=False):
    charge=slab.atom_q.sum()+sum(w.sum() for _,w in slab.electrons)
    if abs(charge)>1e-6:raise InputError(f'Пластинка заряжена ({charge:g} e).')
    size=s.fft_size;dz=s.density_dz_a/BOHR;prev=None;history=[]
    maximum=int(np.log2(s.max_fft/s.fft_size))+1
    cost=lambda n:int(n*n*max(1,np.log2(n))*(n/s.fft_size if s.mode=='density' else 1))
    work_total=sum(cost(s.fft_size*2**i) for i in range(maximum));work_done=0
    event(log,'phase',phase='map',completed=0,total=maximum,unit='шагов FFT',work_completed=0,work_total=work_total,estimate_bound=True,message=f'Карта {s.nx} × {s.ny}; проверка сходимости')
    while size<=s.max_fft:
        log(f'Потенциал: FFT {size}×{size}'+(f', Z={dz*BOHR:.4f} Å' if s.mode=='density' else '')+'.')
        coeff=point_coefficients(slab.lattice,slab.atoms,slab.atom_q,slab.probe_z,size)
        if s.mode=='density':coeff+=electronic_coefficients(slab.lattice,slab.electrons,slab.probe_z,size,dz)
        values=sample_coefficients(coeff,slab.lattice,slab.x,slab.y);delta=None if prev is None else float(np.max(abs(values-prev)))
        history.append({'fft':size,'dz_a':dz*BOHR,'difference_v':delta})
        work_done+=cost(size)
        event(log,phase='map',work_completed=work_done,work_total=work_total,estimate_bound=True,completed=len(history),total=maximum,unit='шагов FFT',message=f'FFT {size}×{size}; '+('первый шаг' if delta is None else f'ΔV = {delta:.6g} В; допуск {s.accuracy_v:g} В'))
        if delta is not None:
            log(f'Изменение карты {delta:.6g} В; допуск {s.accuracy_v:g} В.')
            if delta<=s.accuracy_v:
                result=(values,{'converged':True,'history':history,'net_charge_e':float(charge)})
                return (*result,coeff) if return_coefficients else result
        prev=values;size*=2;dz/=2
    log('ВНИМАНИЕ: целевая сходимость не достигнута; карта предварительная.')
    result=(prev,{'converged':False,'history':history,'net_charge_e':float(charge)})
    return (*result,coeff) if return_coefficients else result
