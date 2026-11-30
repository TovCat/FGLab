"""Native ORCA observables and derived electronic thermodynamic cycles."""
from pathlib import Path
from dataclasses import replace
import json
import numpy as np
from .models import BOHR,HARTREE_V,InputError
from .project_store import atomic_json
from .task_messages import event


def observables(result,folder,summary,log):
    from .molecule_calc import frontier_orbitals
    from .orbital_store import save
    if 'dipole_au' in result:
        dipole=np.asarray(result['dipole_au']);summary.update(dipole_au=dipole.tolist(),dipole_debye=(dipole*2.541746473).tolist(),dipole_origin_a=[0.,0.,0.])
    save(result,folder,log=log);summary['wavefunction_snapshot']='wavefunction.json'
    summary['orbitals']=frontier_orbitals(result)
    from .electronic_analysis import collect
    collect(result,summary,folder,log)


def vibrations(result,settings,folder,log):
    from .orca_output import read_hessian,aligned_hessian
    from .normal_modes import checked
    modes=read_hessian(Path(result['folder'])/'job.hess')
    modes=aligned_hessian(modes,result['elements'],result['geometry_a'])
    from .frequency_scaling import selection
    scales=selection(settings) if settings.calculation in ('ir','gibbs') else {'spectrum':{'value':settings.frequency_scale,'match':'scenario'},'thermochemistry':{'value':settings.frequency_scale,'match':'scenario'}}
    raw=modes['frequencies_cm1']/modes['native_frequency_scale'];f=raw*scales['spectrum']['value'];thermo_f=raw*scales['thermochemistry']['value'];m=modes['masses_u'];q=modes['q'];checked(modes['elements'],modes['geometry_a'],m,f,q)
    cart=(q/np.repeat(np.sqrt(m),3)[:,None]).T.reshape(-1,len(m),3);cart/=np.maximum(np.linalg.norm(cart,axis=2).max(axis=1),1e-30)[:,None,None]
    np.savez_compressed(Path(folder)/'normal_modes.npz',schema=np.array(1),elements=np.asarray(modes['elements']),geometry_a=modes['geometry_a'],masses_u=m,frequencies_cm1=f,raw_frequencies_cm1=raw,thermochemistry_frequencies_cm1=thermo_f,q_mass_weighted=q,display_vectors=cart)
    ir={'frequencies_cm1':f.tolist(),'raw_frequencies_cm1':raw.tolist(),'thermochemistry_frequencies_cm1':thermo_f.tolist(),'frequency_scaling':scales,'native_frequency_scale':modes['native_frequency_scale'],'geometry_alignment':modes['geometry_alignment'],'intensities_kmmol':modes['intensities'].tolist() if modes['intensities'] is not None else None,'frequency_scale':scales['spectrum']['value'],'imaginary_modes':int(np.sum(f<0)),'normal_modes':'normal_modes.npz','engine':'ORCA Hessian; Cartesian -> mass-weighted orthonormal vectors'}
    if settings.ir_raman:
        from .orca_output import raman_activities
        rows=raman_activities(Path(result['folder'])/'orca.out')
        if not rows:raise InputError('ORCA не записала запрошенные рамановские активности.')
        ir['raman_activities']={'units':'angstrom^4/u','rows':rows,'kind':'scattering activities, not laser-dependent intensities'}
        import csv
        with (Path(folder)/'raman.csv').open('w',newline='',encoding='utf8') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    atomic_json(Path(folder)/'ir.json',ir)
    if modes['intensities'] is not None:np.savetxt(Path(folder)/'ir.csv',np.column_stack([f,modes['intensities']]),delimiter=',',header='wavenumber_cm-1,intensity_km_mol',comments='')
    return ir


def charge_cycles(result,settings,folder,log,point_charges=None):
    from .orca_backend import calculate
    from .normal_modes import load,huang_rhys
    from .optimization_history import import_orca
    from .docking import write_xyz
    elements=result['elements'];r0=np.asarray(result['geometry_a']);e0=result['energy_hartree'];records={};output={}
    hr=settings.calculation=='reorganization' and settings.reorganization_method=='huang_rhys'
    if hr:
        neutral_folder=Path(folder)/'huang_rhys'/'neutral';neutral_folder.mkdir(parents=True)
        nr=calculate(elements,r0,settings.charge,settings.multiplicity,replace(settings,frequency_scale=1.),neutral_folder/'quantum',log,frequency=True)
        vibrations(nr,replace(settings,frequency_scale=1.),neutral_folder,log);neutral_modes=load(neutral_folder/'normal_modes.npz')
    states=[('hole',1,settings.cation_multiplicity),('electron',-1,settings.anion_multiplicity)]
    states=[row for row in states if settings.cycle_carriers=='both' or row[0]==settings.cycle_carriers]
    for name,delta,mult in states:
        state_settings=replace(settings,charge=settings.charge+delta,multiplicity=mult)
        vertical=calculate(elements,r0,state_settings.charge,mult,state_settings,Path(folder)/'cycles'/name/'vertical',log,point_charges=point_charges);ev=vertical['energy_hartree']
        item={'E0_R0_hartree':e0,'Eion_R0_hartree':ev,'ion_charge':state_settings.charge,'ion_multiplicity':mult}
        if settings.calculation=='ip_ea':output['IP_vertical_ev' if delta==1 else 'EA_vertical_ev']=(ev-e0 if delta==1 else e0-ev)*HARTREE_V
        if settings.calculation=='reorganization' or settings.adiabatic:
            optimized=calculate(elements,r0,state_settings.charge,mult,state_settings,Path(folder)/'cycles'/name/'optimized',log,optimize=True,point_charges=point_charges)
            ri=np.asarray(optimized['geometry_a']);ei=optimized['energy_hartree'];import_orca(optimized['folder'],folder,name,state_settings,optimized)
            if settings.calculation=='ip_ea':item['optimized_result']=str(publish_ion_minimum(optimized,state_settings,folder,name,log,r0))
            write_xyz(Path(folder)/(name+'_optimized.xyz'),elements,ri,'ORCA charged minimum');item.update(Eion_Rion_hartree=ei,ion_geometry_a=ri.tolist())
            if settings.calculation=='reorganization':
                if hr:
                    mode_folder=Path(folder)/'huang_rhys'/name;mode_folder.mkdir(parents=True)
                    freq=calculate(elements,ri,state_settings.charge,mult,replace(state_settings,frequency_scale=1.),mode_folder/'quantum',log,frequency=True)
                    vibrations(freq,replace(state_settings,frequency_scale=1.),mode_folder,log);ion_modes=load(mode_folder/'normal_modes.npz')
                    nh=huang_rhys(neutral_modes,ri,settings.hr_soft_mode_cm1);ih=huang_rhys(ion_modes,r0,settings.hr_soft_mode_cm1);terms=np.array([ih['lambda_ev'],nh['lambda_ev']]);item['huang_rhys']={'neutral':nh,'ion':ih};atomic_json(mode_folder/'huang_rhys.json',item['huang_rhys'])
                else:
                    neutral=calculate(elements,ri,settings.charge,settings.multiplicity,settings,Path(folder)/'cycles'/name/'neutral_at_ion',log,point_charges=point_charges);en=neutral['energy_hartree'];item['E0_Rion_hartree']=en;terms=np.array([ev-ei,en-e0])*HARTREE_V
                    if min(terms)<-1e-4:raise InputError('Отрицательный вклад λ; проверьте оптимизацию/состояния ORCA.')
                output['lambda_'+name+'_ev']=float(terms.sum());item['lambda_terms_ev']=terms.tolist()
            else:output['IP_adiabatic_ev' if delta==1 else 'EA_adiabatic_ev']=(ei-e0 if delta==1 else e0-ei)*HARTREE_V
        records[name]=item;atomic_json(Path(folder)/'charge_cycles.partial.json',{'results':output,'states':records})
    return {**output,'states':records,'method':settings.reorganization_method,'model':'native ORCA electronic cycles; harmonic two-well Huang-Rhys when requested; fixed identical environment for embedded four-point'}

def finite_field_tensor(energy,step):
    """Symmetric -d²E/dF² from an energy callback, field and energy in a.u."""
    step=float(step);zero=np.zeros(3);e0=float(energy(zero));result=np.zeros((3,3))
    for i in range(3):
        a=np.eye(3)[i]*step;result[i,i]=-(energy(a)-2*e0+energy(-a))/step**2
        for j in range(i):
            b=np.eye(3)[j]*step
            result[i,j]=result[j,i]=-(energy(a+b)-energy(a-b)-energy(-a+b)+energy(-a-b))/(4*step**2)
    if not np.isfinite(result).all():raise InputError('Неконечная поляризуемость.')
    return result


def polarizability(result,folder):
    tensor=np.asarray(result['polarizability_au'],float)
    if tensor.shape!=(3,3) or not np.isfinite(tensor).all():raise InputError('Некорректный тензор поляризуемости ORCA.')
    output={'tensor_au':tensor.tolist(),'tensor_a3':(tensor*BOHR**3).tolist(),'isotropic_au':float(np.trace(tensor)/3),'principal_au':np.linalg.eigvalsh(tensor).tolist(),'method':'ORCA native analytic static CPHF/CPKS'}
    atomic_json(Path(folder)/'polarizability.json',output);return output


def publish_ion_minimum(result,settings,parent,name,log,initial_xyz):
    from .molecule_checkpoint import publish
    label='Катион' if settings.charge>0 else 'Анион' if settings.charge<0 else 'Нейтральное состояние'
    folder=publish(result,settings,parent,log,initial_xyz,electronic_state=label)
    data=json.loads((folder/'summary.json').read_text());data['electronic_state']=label;data['molecule']=data['molecule'].removesuffix(' · '+label.lower())+' · '+label.lower();atomic_json(folder/'summary.json',data)
    from .molecule_calc import write_results
    write_results(folder,data);return folder
