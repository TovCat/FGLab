"""Queued ORCA EPR tensors with independently editable client experiment."""
from pathlib import Path
from dataclasses import replace
import csv,shutil
from .models import InputError
from .project_store import atomic_json
from .spectroscopy_cache import StageRunner
from .orca_epr import nuclei,parse,separate_hfc

def run(molecule,s,folder,log):
    folder=Path(folder);runner=StageRunner(folder,log);own=separate_hfc(s)
    base=runner.calculate(molecule.elements,molecule.xyz,s.charge,s.multiplicity,s,folder/'epr-native',epr={'g':s.epr_gtensor,'hfc':s.epr_hfc and not own,'zfs':s.epr_zfs})
    payload=parse(Path(base['folder'])/'orca.out',molecule.elements,want_g=s.epr_gtensor,expected=nuclei(s,molecule.elements) if s.epr_hfc and not own else (),want_zfs=s.epr_zfs)
    if own:
        hs=replace(s,functional=s.epr_hfc_functional,basis=s.epr_hfc_basis)
        hf=runner.calculate(molecule.elements,molecule.xyz,s.charge,s.multiplicity,hs,folder/'hfc-native',epr={'g':False,'hfc':True,'zfs':False})
        payload['hfc']=parse(Path(hf['folder'])/'orca.out',molecule.elements,expected=nuclei(s,molecule.elements))['hfc'];payload['hfc_method_identity']=hf['method_identity']
    spin=(s.multiplicity-1)/2;warnings=[];s2=base.get('spin_s2');deviation=s2-spin*(spin+1) if s2 is not None else None
    if deviation is not None and abs(deviation)>s.epr_spin_contamination_tol:warnings.append(f'Спиновая контаминация: <S²>={s2:g}, ожидается {spin*(spin+1):g}.')
    if s2 is None:warnings.append('<S²> не найдено в нативном выводе; контаминация не оценена.')
    if s.multiplicity!=2:warnings.append('Высокоспиновая система: клиентская изотропная CW-модель S=1/2 отключена.')
    if s.epr_hfc and not s.epr_aiso:warnings.append('AISO не запрошен: изотропный симулятор использует только рассчитанные компоненты A, а не полный физический Aiso.')
    if s.epr_aorb:warnings.append('AORB включает дополнительные response-поправки и увеличивает стоимость расчёта; модель AISO+ADIP без AORB сохраняется отдельно в настройках.')
    if s.epr_hfc and not s.epr_adip:warnings.append('ADIP не рассчитан: отсутствует полный анизотропный HFC-тензор.')
    payload.update(format='FGLab-EPR',schema=1,elements=molecule.elements,geometry_a=molecule.xyz.tolist(),charge=s.charge,multiplicity=s.multiplicity,spin=spin,spin_s2=s2,spin_s2_deviation=deviation,energy_hartree=base['energy_hartree'],scf_converged=True,method_identity=base['method_identity'],settings=s.to_dict(),experiment={k:v for k,v in s.to_dict().items() if k.startswith('epr_')},warnings=warnings,isotope_convention='QC nominal magnetic isotope does not determine experimental sample abundance',simulation_domain='S=1/2; fast tumbling; isotropic high-field first-order; arbitrary intensity',stages='spectroscopy-stages.json')
    if s.epr_spin_density:
        from .orbital_store import native_plots,cube_workspace
        cube_workspace(molecule.xyz,s.epr_spin_spacing_a)
        native_plots(base,s,folder/'spin-native',s.epr_spin_spacing_a,[' SpinDens("Ds.cube");'])
        source=folder/'spin-native/Ds.cube'
        if not source.is_file():raise InputError('ORCA не создала запрошенную спиновую плотность Ds.cube.')
        shutil.copy2(source,folder/'spin-density.cube');payload['spin_density_cube']='spin-density.cube'
    with (folder/'hyperfine.csv').open('w',encoding='utf8',newline='') as f:
        writer=csv.writer(f);writer.writerow(['atom_1based','element','isotope','I','Aiso_MHz','A1_MHz','A2_MHz','A3_MHz'])
        for row in payload['hfc']:writer.writerow([row['atom_index']+1,row['element'],row['isotope'],row['spin'],row['isotropic'],*row['principal_values']])
    atomic_json(folder/'epr.json',payload);return base,payload
