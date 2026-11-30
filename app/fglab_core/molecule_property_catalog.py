"""Conservative content identity for reusable properties, not whole job records."""
import copy,json
from pathlib import Path
import numpy as np
from .molecule_context import metadata,geometry_key,read
SCF_KEYS=('functional','basis','charge','multiplicity','solvent','solvation_model','orca_acceleration','orca_grid','scf_convergence','scf_solver','scf_maxiter','scf_convergence_aid')

def signature(row):
    d=metadata(row['folder']);s=d.get('settings',{});return (geometry_key(d.get('elements',[]),d.get('geometry_a',[])),json.dumps({k:s.get(k) for k in SCF_KEYS},sort_keys=True),d.get('observables_state','ground SCF'),json.dumps(d.get('embedding'),sort_keys=True))
def charge_data(d,folder):
    props=copy.deepcopy(d.get('electronic_properties',{}));extra=read(Path(folder)/'electronic-properties.json');props.update(extra.get('properties',extra))
    if d.get('charges_e') is not None:props[d.get('charge_method','charges')]={'charges_e':d['charges_e']}
    return {k.casefold():v for k,v in props.items() if isinstance(v,dict) and isinstance(v.get('charges_e'),list)}
def consistent(a,b,atol=3e-5):
    try:return np.shape(a)==np.shape(b) and np.allclose(a,b,atol=atol,rtol=0)
    except (TypeError,ValueError):return False

def charge_state(d):
    s=d.get('settings',{});identity=d.get('method_identity') or {}
    def val(key,default=None):return str(s.get(key,default)).strip().casefold()
    state=str(d.get('observables_state') or d.get('electronic_state') or 'ground').strip().casefold()
    if state in ('s0','ground reference','ground scf','ground state','основное состояние'):state='ground'
    solvent=str(d.get('wavefunction_environment') or identity.get('solvent') or s.get('solvent','gas')).casefold()
    return (state,solvent,'gas' if solvent=='gas' else str(identity.get('solvation_model') or val('solvation_model')).casefold(),
            *(str(identity.get(actual) or val(key)).casefold() for actual,key in [('method','functional'),('basis','basis'),('acceleration','orca_acceleration'),('grid','orca_grid')]),
            val('charge'),val('multiplicity'),val('scf_convergence'),d.get('embedding'))
def same_charge_result(a,ap,b,bp,props=None):
    if not a.get('elements') or a['elements']!=b.get('elements') or not a.get('geometry_a') or not consistent(a['geometry_a'],b.get('geometry_a'),1e-6):return False
    if charge_state(a)!=charge_state(b):return False
    if not ((a.get('method_identity') or {}).get('method') or a.get('settings',{}).get('functional')):return False
    x,y=props if props is not None else (charge_data(a,ap),charge_data(b,bp));common=x.keys()&y.keys()
    ea=a.get('observables_energy_hartree',a.get('energy_hartree'));eb=b.get('observables_energy_hartree',b.get('energy_hartree'))
    if ea is None or eb is None or not consistent(ea,eb,1e-6 if common else 2e-7):return False
    if a.get('dipole_debye') is not None and b.get('dipole_debye') is not None and not consistent(a['dipole_debye'],b['dipole_debye']):return False
    for scheme in common:
        if not consistent(x[scheme]['charges_e'],y[scheme]['charges_e']):return False
        if scheme in ('chelpg','mbis'):
            sa,sb=a.get('settings',{}),b.get('settings',{})
            if any(sa.get(k)!=sb.get(k) for k in sa.keys()|sb.keys() if k.startswith(scheme+'_')):return False
    return True

def compatible(group,row,key):
    d=metadata(row['folder']);base=metadata(group['folder'])
    if key=='charges':
        return all(same_charge_result(metadata(p),p,d,row['folder']) for p in group.get('equivalent_folders',[group['folder']]))
    if signature(group)!=signature(row):return False
    a=base.get('observables_energy_hartree',base.get('energy_hartree'));b=d.get('observables_energy_hartree',d.get('energy_hartree'))
    if a is None or b is None or not np.isfinite([a,b]).all() or abs(a-b)>2e-7:return False
    if key in ('fields','orbitals'):
        a,b=base.get('orbitals',{}),d.get('orbitals',{})
        for spin in ('alpha','beta'):
            x,y=a.get(spin,{}),b.get(spin,{})
            # A printed window is not assumed to identify a full native state.
            if not x.get('energies_hartree') or not y.get('energies_hartree') or x.get('occupied')!=y.get('occupied') or not consistent(x['energies_hartree'],y['energies_hartree'],3e-6):return False
        return True
    payload={'uv':('excited_states','excited_optimization','vibronic'),'ir':('ir','thermochemistry'),'pes':('pes',),'nmr':('nmr',),'epr':('epr',)}.get(key,())
    return bool(payload) and all(base.get(k)==d.get(k) for k in payload)

def unique(rows,key):
    out=[]
    # Rich snapshots are more useful than an earlier thin text-only result.
    rows=list(rows);snapshots={}
    for r in rows:
        p=r['folder'];d=metadata(p);snapshots[p]=(d,charge_data(d,p))
    rows=sorted(rows,key=lambda r:((Path(r['folder'])/'orca_state/job.json').is_file(),len(snapshots[r['folder']][1])),reverse=True)
    def match(group,row):
        if key!='charges':return compatible(group,row,key)
        rp=row['folder'];d,props=snapshots[rp]
        return all(same_charge_result(snapshots[p][0],p,d,rp,(snapshots[p][1],props)) for p in group['equivalent_folders'])
    for row in rows:
        group=next((r for r in out if match(r,row)),None)
        if group is not None:group['equivalent_folders'].append(row['folder'])
        else:out.append({**row,'equivalent_folders':[row['folder']]})
    return out

def merged_charges(row):
    out={}
    for folder in row.get('equivalent_folders',[row['folder']]):out.update(charge_data(metadata(folder),folder))
    return out

def numeric_rows(records):
    rows=[];seen=set()
    for record in records:
        d=metadata(record['folder']);s=d.get('settings',{});theory=f"{s.get('functional','')} / {s.get('basis','')} · {s.get('solvent','gas')}";values=[]
        names={'IP_vertical_ev':'IP вертикальный','EA_vertical_ev':'EA вертикальное','IP_adiabatic_ev':'IP адиабатический','EA_adiabatic_ev':'EA адиабатическое','lambda_hole_ev':'λ · дырка','lambda_electron_ev':'λ · электрон'}
        for key,value in d.get('charge_cycles',{}).items():
            if key in names and isinstance(value,(int,float)):values.append((names[key],value,'эВ'))
        p=d.get('polarizability',{})
        if 'isotropic_au' in p:values.append(('Поляризуемость · изотропная',p['isotropic_au'],'а.е.'))
        if d.get('calculation')=='orca_import':
            if isinstance(d.get('energy_hartree'),(int,float)):values.append(('Энергия ORCA',d['energy_hartree'],'Eh'))
            for row in d.get('printed_shielding',[]):
                values.append((f"Экранирование · {row['element']}{row['atom_index']+1}",row['shielding_ppm'],'ppm'))
        t=d.get('thermochemistry',{})
        for key,title,unit in [('formation_g_kjmol','ΔG° образования','кДж/моль'),('formation_h_kjmol','ΔH° образования','кДж/моль'),('formation_s_jmolk','ΔS° образования','Дж/(моль·K)'),('gibbs_hartree','Энергия Гиббса (ORCA)','Eh'),('enthalpy_hartree','Энтальпия (ORCA)','Eh'),('zpe_hartree','Нулевая колебательная энергия','Eh')]:
            if key in t:values.append((title,t[key],unit))
        for title,value,unit in values:
            identity=(signature(record),title,round(float(value),8))
            if identity not in seen:rows.append((title,f'{value:.8g}',unit,theory,record['name']));seen.add(identity)
    return rows
