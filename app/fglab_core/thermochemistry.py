"""Molecular Born-Haber (atomization/Hess) cycle, ideal gas, 298.15 K, 1 bar.

Elements(std) -> gaseous ground-state atoms (JANAF) -> molecule (QC + RRHO).
Atomic thermal functions and spin-orbit centroids are tabulated independently
of molecular frequencies; the molecule and every atom use the SAME method.
"""
from collections import Counter
from pathlib import Path
import copy,csv,json,math
import numpy as np
from .models import InputError,BOHR
from .task_messages import event
from .thermo_data import ATOMS,DATASET,TEMPERATURE_K,PRESSURE_PA

def formation_cycle(elements,atomic_energies,molecular_h_kjmol,molecular_s_jmolk,hartree_kjmol):
    """All energies are molar; positive atomization breaks a molecule apart."""
    counts=Counter(elements);rows=[]
    for element,n in counts.items():
        ref=ATOMS[element];energy=float(atomic_energies[element])
        if not math.isfinite(energy):raise InputError('Неконечная энергия атома '+element)
        atom_h=energy*hartree_kjmol+ref.soc_kjmol+ref.h_increment_kjmol
        rows.append({'element':element,'count':n,'energy_hartree':energy,'atom_h_kjmol':atom_h,**ref.to_dict()})
    atomization_h=sum(r['count']*r['atom_h_kjmol'] for r in rows)-molecular_h_kjmol
    formation_h=sum(r['count']*r['formation_h_kjmol'] for r in rows)-atomization_h
    element_s=sum(r['count']*r['element_entropy_jmolk'] for r in rows)
    formation_s=molecular_s_jmolk-element_s
    formation_g=formation_h-TEMPERATURE_K*formation_s/1000
    atomization_g=sum(r['count']*(r['atom_h_kjmol']-TEMPERATURE_K*r['entropy_jmolk']/1000) for r in rows)-(molecular_h_kjmol-TEMPERATURE_K*molecular_s_jmolk/1000)
    values=[molecular_h_kjmol,molecular_s_jmolk,atomization_h,formation_h,formation_s,formation_g,atomization_g]
    if not all(math.isfinite(v) for v in values):raise InputError('Неконечный термохимический результат.')
    return {'temperature_k':TEMPERATURE_K,'pressure_pa':PRESSURE_PA,'phase':'ideal gas',
            'standard_state':'298.15 K, 1 bar; JANAF elemental reference states',
            'cycle':'elements(std) -> atoms(g) -> molecule(g); Born-Haber / atomization Hess cycle',
            'formation_g_kjmol':formation_g,'formation_h_kjmol':formation_h,'formation_s_jmolk':formation_s,
            'atomization_h_kjmol':atomization_h,'atomization_g_kjmol':atomization_g,
            'molecular_h_kjmol':molecular_h_kjmol,'molecular_s_jmolk':molecular_s_jmolk,
            'element_entropy_sum_jmolk':element_s,'atomic_references':rows,'reference_dataset':DATASET,
            'approximations':['SCF atomization with experimental JANAF elemental references, not experimental formation energy',
                            'RRHO with selected frequency scale; one conformer; no hindered rotors',
                            'Atomic SOC term-centroid corrections; no molecular SOC or scalar-relativistic corrections',
                            'Electronic partition function is a constant selected degeneracy; no thermally excited electronic states']}

def rotational_symmetry(mol):
    """Count distinct proper rotations that permute equivalent atoms.

    Two non-collinear atom vectors determine a proper rotation. Enumerate
    their equivalent images, then require a bijective element/isotope-preserving
    match for EVERY atom. No point-group or inertia-degeneracy tolerance is
    involved: Legacy symmetry analysis couples those tolerances in different units and loses
    e.g. D6h for a rounded benzene. Coordinates use a recorded 1e-3 bohr match
    tolerance; the original molecule and its geometry are never modified.
    """
    from scipy.spatial import cKDTree
    tolerance=1e-3
    xyz=np.asarray(mol.geometry(),float).copy();masses=np.array([mol.mass(i) for i in range(mol.natom())])
    xyz-=np.average(xyz,axis=0,weights=masses)
    radii=np.linalg.norm(xyz,axis=1);groups={}
    for i in range(mol.natom()):groups.setdefault((mol.symbol(i),round(float(masses[i]),8)),[]).append(i)
    trees=[(np.asarray(ids),cKDTree(xyz[ids])) for ids in groups.values()]
    def permutation(points):
        p=np.empty(len(xyz),int)
        for ids,tree in trees:
            distances,matches=tree.query(points[ids])
            if np.any(distances>tolerance) or len(set(matches))!=len(ids):return None
            p[ids]=ids[matches]
        return tuple(p.tolist())
    if permutation(xyz) is None:raise InputError('Не удалось сопоставить атомы при анализе симметрии; задайте σ вручную.')
    def candidates(index):
        ids=groups[(mol.symbol(index),round(float(masses[index]),8))]
        return [j for j in ids if abs(radii[j]-radii[index])<=tolerance]
    noncentral=np.where(radii>10*tolerance)[0]
    if not len(noncentral):raise InputError('Слишком малая геометрия для вращательной симметрии.')
    first=min(noncentral,key=lambda i:(len(candidates(i)),-radii[i]))
    a=xyz[first];unit=a/radii[first]
    perpendicular=xyz-np.outer(xyz@unit,unit);lengths=np.linalg.norm(perpendicular,axis=1)
    second=int(np.argmax(lengths))
    if lengths[second]<=tolerance:
        sigma=2 if permutation(-xyz) is not None else 1
    else:
        def frame(v,w):
            x=v/np.linalg.norm(v);y=w-np.dot(w,x)*x;norm=np.linalg.norm(y)
            if norm<=tolerance:return None
            y/=norm;return np.column_stack([x,y,np.cross(x,y)])
        original=frame(a,xyz[second]);separation=np.linalg.norm(a-xyz[second]);matches=set()
        for i in candidates(first):
            for j in candidates(second):
                if i==j or abs(np.linalg.norm(xyz[i]-xyz[j])-separation)>2*tolerance:continue
                target=frame(xyz[i],xyz[j])
                if target is None:continue
                rotation=target@original.T
                p=permutation(xyz@rotation.T)
                if p is not None:matches.add(p)
        sigma=len(matches)
    if not 1<=sigma<=120:raise InputError('Не удалось определить σ; задайте вращательное число симметрии вручную.')
    return sigma,'собственные вращения',tolerance

def run_cycle(result,settings,folder,log,ir):
    from dataclasses import replace
    from .orca_backend import calculate
    from .orca_output import N,num
    from .models import HARTREE_KJMOL
    from .wfx_density import Density
    import re
    Density(Path(result['folder'])/'job.wfx')  # Explicit all-electron guard.
    frequencies=np.asarray(ir.get('thermochemistry_frequencies_cm1',ir['frequencies_cm1']))
    if not len(frequencies) or np.any(frequencies<=0):raise InputError('ΔG образования требует минимум без мнимых/нулевых колебательных частот.')
    output=Path(result['folder'],'orca.out').read_text(encoding='utf8',errors='replace')
    def value(label):
        matches=re.findall(re.escape(label)+r'\s*\.\.\.\s*('+N+r')\s*Eh',output)
        if not matches:raise InputError('ORCA не записала термохимию: '+label)
        return num(matches[-1])
    enthalpy=value('Total Enthalpy');ts=value('Final entropy term');entropy=ts*HARTREE_KJMOL*1000/TEMPERATURE_K
    energy=result['energy_hartree'];atomic={};elements=result['elements']
    # ORCA's native rotational symmetry and electronic multiplicity are used
    # unless the user supplies explicit partition-function overrides.
    sigma=re.findall(r'Symmetry Number:\s*(\d+)',output);native_sigma=int(sigma[-1]) if sigma else 1
    wanted=settings.symmetry_number or native_sigma;deg=settings.electronic_degeneracy or settings.multiplicity
    entropy+=8.314462618*math.log(native_sigma/wanted)+8.314462618*math.log(deg/settings.multiplicity)
    for element in dict.fromkeys(elements):
        ref=ATOMS[element];state=replace(settings,solvent='gas',multiplicity=ref.multiplicity,charge=0)
        atom=calculate([element],[[0.,0.,0.]],0,ref.multiplicity,state,Path(folder)/'atomic_references'/element,log)
        atomic[element]=atom['energy_hartree']
    cycle=formation_cycle(elements,atomic,enthalpy*HARTREE_KJMOL,entropy,HARTREE_KJMOL)
    cycle.update(ir=ir,frequencies_cm1=frequencies.tolist(),frequency_scale=ir.get('frequency_scaling',{}).get('thermochemistry',{}).get('value',settings.frequency_scale),frequency_scaling=ir.get('frequency_scaling'),symmetry_number=wanted,electronic_degeneracy=deg,symmetry_description='ORCA native symmetry; optional explicit partition-function correction',zpe_kjmol=value('Zero point energy')*HARTREE_KJMOL,enthalpy_correction_kjmol=(enthalpy-energy)*HARTREE_KJMOL,gibbs_correction_kjmol=(enthalpy-energy)*HARTREE_KJMOL-TEMPERATURE_K*entropy/1000,engine=('ORCA Quasi-RRHO entropy' if settings.freq_quasirrho else 'ORCA RRHO')+'; 298.15 K, 1 bar',quasirrho=settings.freq_quasirrho,qrrho_reference_cm1=settings.freq_qrrho_ref_cm1,temperature_k=TEMPERATURE_K,pressure_pa=PRESSURE_PA)
    if settings.freq_quasirrho:cycle['approximations']=[v.replace('RRHO','Quasi-RRHO') for v in cycle.get('approximations',[])]
    if settings.solvent!='gas':
        solv=calculate(elements,result['geometry_a'],settings.charge,settings.multiplicity,settings,Path(folder)/'solution',log)
        delta=(solv['energy_hartree']-energy)*HARTREE_KJMOL;correction=8.314462618*TEMPERATURE_K*math.log(1000*8.314462618*TEMPERATURE_K/PRESSURE_PA)/1000
        cycle['solution_estimate']={'formation_g_kjmol':cycle['formation_g_kjmol']+delta+correction,'pcm_delta_e_kjmol':delta,'standard_state_correction_kjmol':correction,'solvent':settings.solvent,'solvation_model':settings.solvation_model,'approximation':'gas RRHO + native ORCA solvation SP correction + 1 bar to 1 M'}
    from .project_store import atomic_json
    with Path(folder,'atomic_references.tsv').open('w',encoding='utf8',newline='') as stream:
        columns=['element','count','multiplicity','energy_hartree','soc_kjmol','h_increment_kjmol','formation_h_kjmol','formation_g_kjmol','entropy_jmolk','standard_state','source','spectrum_source'];writer=csv.DictWriter(stream,fieldnames=columns,delimiter='\t',extrasaction='ignore');writer.writeheader();writer.writerows(cycle['atomic_references'])
    np.savetxt(Path(folder)/'frequencies.tsv',np.column_stack([np.arange(1,len(frequencies)+1),frequencies]),delimiter='\t',header='mode scaled_cm-1')
    atomic_json(Path(folder)/'thermochemistry.json',cycle);return cycle
