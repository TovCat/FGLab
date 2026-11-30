"""Pure postprocessing of persisted transport tensors and directed dimer rates."""
import csv
from pathlib import Path
import numpy as np
from .models import InputError

def angular_curve(summary,carrier,plane):
    from .transport import plane_basis
    data=summary['carriers'][carrier];basis=plane_basis(summary['cell_a'],plane)
    angles=np.asarray(data['angles_deg'],float);tensor=data.get('mobility_tensor_cm2_vs')
    if tensor is None:
        if plane!=summary.get('settings',{}).get('plane','ab'):raise InputError('В старом результате отсутствует 3D-тензор для новой проекции.')
        curve=np.asarray(data['mobility_curve_cm2_vs'],float)
    else:
        tensor=np.asarray(tensor,float)
        if tensor.shape!=(3,3) or not np.isfinite(tensor).all():raise InputError('Повреждён тензор подвижности.')
        projected=basis@tensor@basis.T;theta=np.deg2rad(angles);u=np.column_stack([np.cos(theta),np.sin(theta)])
        curve=np.maximum(np.einsum('ni,ij,nj->n',u,projected,u),0)
    if angles.ndim!=1 or curve.shape!=angles.shape or not np.isfinite([angles,curve]).all():raise InputError('Повреждён угловой график.')
    return angles,curve

TABLE_HEADERS=('Переход','Перенос ячейки','E_i, eV','E_j, eV','V, meV','ΔG, eV','λ, eV','k, с⁻¹')
def transitions(summary,carrier):
    data=summary['carriers'][carrier];energies=data['site_energies_ev'];pairs=summary.get('pairs',[]);rows=[]
    # Current results store the two directions in the same order as pairs.
    # Coordinate matching also supports old reordered directed-edge lists.
    lookup={}
    for index,p in enumerate(pairs):
        d=np.asarray(p['displacement_a'],float)
        for reverse in (False,True):
            i,j=(p['j'],p['i']) if reverse else (p['i'],p['j'])
            key=(int(i),int(j),tuple(np.round(d*(-1 if reverse else 1),8)))
            lookup[key]=(index,reverse)
    for e in data['edges']:
        i,j=int(e['i']),int(e['j']);key=(i,j,tuple(np.round(e['displacement_a'],8)));pair=lookup.get(key)
        shift=[int(v)*(-1 if pair[1] else 1) for v in pairs[pair[0]]['shift']] if pair else None
        rows.append({'pair_index':pair[0] if pair else None,'reverse':pair[1] if pair else False,
                     'values':(f'{i+1} → {j+1}',str(shift) if shift is not None else '—',float(energies[i]),float(energies[j]),float(e['V_ev'])*1000,float(e['delta_g_ev']),float(e['lambda_ev']) if 'lambda_ev' in e else '',float(e['rate']))})
    return rows

def write_curve(path,summary,carrier,plane):
    angles,curve=angular_curve(summary,carrier,plane)
    with Path(path).open('w',encoding='utf-8-sig',newline='') as out:
        writer=csv.writer(out,delimiter=';');writer.writerow(['carrier','plane','temperature_K','angle_deg','mobility_cm2_Vs'])
        writer.writerows((carrier,plane,summary.get('settings',{}).get('temperature_k',''),float(a),float(mu)) for a,mu in zip(angles,curve))

def write_table(path,summary,carrier):
    with Path(path).open('w',encoding='utf-8-sig',newline='') as out:
        writer=csv.writer(out,delimiter=';');writer.writerow(['carrier','temperature_K',*TABLE_HEADERS])
        writer.writerows((carrier,summary.get('settings',{}).get('temperature_k',''),*r['values']) for r in transitions(summary,carrier))
