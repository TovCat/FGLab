"""Shared, typed spectroscopy contract used by wizard, worker and native input."""
import math,re
from .orca_defaults import omitted
from pathlib import Path
from .models import InputError,integer_value
DEFAULTS={
 'td_soc':False,'soc_printlevel':3,
 'excited_spin':'singlet','excited_root':1,'excited_roots':5,'excited_follow':True,'excited_keep_first':False,'excited_min_overlap':.5,'excited_energy_window_ev':1.,
 'nmr_nuclei':'HC','nmr_shifts':True,'nmr_j':False,'nmr_frequency_mhz':400.,'nmr_linewidth_hz':1.,'nmr_equivalence':'auto','nmr_equivalent_atoms':'','nmr_equiv_tolerance_ppm':.2,
 'nmr_reference':'auto','nmr_reference_file':'','nmr_ref_h':0.,'nmr_ref_c':0.,
 'nmr_j_own_theory':True,'nmr_j_functional':'b3lyp','nmr_j_basis':'pcJ-1','nmr_j_pairs':'auto','nmr_j_radius_a':5.,'nmr_carbon_decoupled':True,'nmr_coalescence_hz':.01,'nmr_printlevel':2,'nmr_tau':'Dobson',
}

def get(s,key):return s.get(key,DEFAULTS[key]) if isinstance(s,dict) else getattr(s,key,DEFAULTS[key])
def true(s,key):return str(bool(get(s,key))).lower()
def double_hybrid(method):return any(v in method.lower().replace('-','') for v in ('b2plyp','b2gpplyp','b2kplyp','b2tplyp','pwpb95','pbe0dh','pbeqidh','dsd','dhdf','wb97x2','wb97m2','scan0dh','mp2','ccsd','adc','steom'))
def validate(s,molecule):
    active={'td_soc','soc_printlevel'} if s.calculation=='uv' else {k for k in DEFAULTS if k.startswith('excited_')} if s.calculation in ('excited_opt','vibronic','photophysics') else {k for k in DEFAULTS if k.startswith('nmr_')} if s.calculation=='nmr' else set()
    if s.calculation=='uv' and not get(s,'td_soc'):active.discard('soc_printlevel')
    if s.calculation=='nmr':
        if get(s,'nmr_reference')!='manual':active.difference_update(('nmr_ref_h','nmr_ref_c'))
        if get(s,'nmr_reference')!='saved':active.discard('nmr_reference_file')
        if not get(s,'nmr_j') or not get(s,'nmr_j_own_theory'):active.difference_update(('nmr_j_functional','nmr_j_basis'))
        if get(s,'nmr_equivalence')!='manual':active.discard('nmr_equivalent_atoms')
    for key,default in DEFAULTS.items():
        value=get(s,key) if key in active else default
        if isinstance(default,bool):
            if not isinstance(value,bool):raise InputError(key+': требуется true/false.')
        elif isinstance(default,int):value=integer_value(value,key)
        elif isinstance(default,float):
            value=float(value)
            if not math.isfinite(value):raise InputError(key+': требуется конечное число.')
        else:value=str(value).strip()
        setattr(s,key,value)
    if s.calculation not in ('uv','nmr','excited_opt'):return
    if s.multiplicity!=1:raise InputError('Этот сценарий требует замкнутооболочечного синглетного референса. Парамагнитный ЯМР / U-TDDFT здесь не подменяются закрытой оболочкой.')
    if s.calculation in ('nmr','excited_opt') and double_hybrid(s.functional):raise InputError('Выберите HF или DFT без double-hybrid / корреляционных поправок для этого response-сценария.')
    if s.calculation=='uv' and s.td_soc:
        if double_hybrid(s.functional):raise InputError('ORCA TDDFT SOC не поддерживает double-hybrid / коррелированные методы.')
        if s.singlets<1 or s.triplets<1:raise InputError('SOC требует хотя бы один синглет и один триплет; добавьте оба набора корней.')
        if s.soc_printlevel not in (3,4):raise InputError('SOC PrintLevel: 3 или 4.')
        import gemmi
        basis=s.basis.lower()
        if any(w in basis for w in ('ecp','lanl','sdd','cren','stuttgart','-pp','pp-')) or ('def2-' in basis and not any(k in basis for k in ('zora','dkh','x2c')) and any(gemmi.Element(e).atomic_number>36 for e in molecule.elements)):
            raise InputError('SOC: в выбранном базисе используется ECP. ORCA не имеет SOC-интегралов для ECP; выберите подходящий all-electron базис. ForceECP не применяется.')
    if s.calculation=='excited_opt':
        if s.excited_spin not in ('singlet','triplet'):raise InputError('Выберите Sₙ или Tₙ.')
        if not 1<=s.excited_root<=s.excited_roots:raise InputError('Число корней должно быть не меньше номера целевого состояния (от 1).')
        if not 0<s.excited_min_overlap<=1 or s.excited_energy_window_ev<=0:raise InputError('Root following: overlap 0…1, положительное энергетическое окно.')
        s.singlets=s.excited_roots;s.triplets=s.excited_roots if s.excited_spin=='triplet' else 0
    if s.calculation=='nmr':
        if s.nmr_nuclei not in ('H','C','HC') or not any(e in s.nmr_nuclei for e in molecule.elements):raise InputError('В геометрии нет выбранных ядер ¹H / ¹³C.')
        if not s.nmr_shifts and not s.nmr_j:raise InputError('Выберите экранирования или J-константы.')
        if s.nmr_reference not in ('auto','manual','saved'):raise InputError('Референс ЯМР: auto, manual или saved.')
        if s.nmr_shifts and s.nmr_reference=='saved' and not Path(s.nmr_reference_file).is_file():raise InputError('Выберите сохранённый tms-reference.json.')
        if s.nmr_equivalence not in ('none','auto','manual'):raise InputError('Эквивалентность ЯМР: none, auto или manual.')
        if s.nmr_tau not in ('Dobson','GI','MS','0'):raise InputError('Выберите корректную GIAO Tau-модель ORCA.')
        if s.nmr_j_pairs not in ('auto','HH','CH','CC','HH,CH','HH,CH,CC'):raise InputError('Выберите набор J-пар.')
        for key in ('nmr_frequency_mhz','nmr_linewidth_hz','nmr_j_radius_a','nmr_equiv_tolerance_ppm'):
            if getattr(s,key)<=0:raise InputError(key+': положительное число.')
        if s.nmr_coalescence_hz<0 or s.nmr_printlevel<1:raise InputError('ЯМР: неотрицательное слияние линий; PrintLevel ≥1.')
        if s.nmr_j and s.nmr_j_own_theory:
            from .orca_input import identity
            identity(dict(s.to_dict(),functional=s.nmr_j_functional,basis=s.nmr_j_basis))
            if double_hybrid(s.nmr_j_functional):raise InputError('J-константы требуют HF / DFT без double-hybrid.')
        if s.nmr_equivalence=='manual':equivalence(s.nmr_equivalent_atoms,molecule.elements,s.nmr_nuclei)

def equivalence(text,elements,nuclei):
    groups=[];seen=set()
    for part in str(text).split(';'):
        if not part.strip():continue
        try:ids=[int(v)-1 for v in re.split(r'[\s,]+',part.strip())]
        except ValueError:raise InputError('Эквивалентные ядра: номера от 1, группы разделяются «;».')
        if len(ids)<2 or len(set(ids))!=len(ids) or seen.intersection(ids) or any(i<0 or i>=len(elements) for i in ids):raise InputError('Некорректная или повторная группа эквивалентных ядер.')
        if len({elements[i] for i in ids})!=1 or elements[ids[0]] not in nuclei:raise InputError('Группа должна содержать выбранные ядра одного элемента.')
        groups.append(ids);seen.update(ids)
    return groups

def td_extra(s):
    if get(s,'td_soc'):return [' DoSOC true']+([] if omitted(s,'soc_printlevel') else [f' PrintLevel {int(get(s,"soc_printlevel"))}'])
    if (s.get('calculation') if isinstance(s,dict) else s.calculation)=='excited_opt':
        return [f' IRoot {int(get(s,"excited_root"))}',' IRootMult '+get(s,'excited_spin'), ' FollowIRoot '+true(s,'excited_follow'),' FIRKeepFirstRef '+true(s,'excited_keep_first')]+[f' {native} {float(get(s,key)):.9g}' for key,native in [('excited_min_overlap','FIRMinOverlap'),('excited_energy_window_ev','FIRENThresh')] if not omitted(s,key)]
    return []

def nmr_lines(s,mode='shield',pairs=None,nuclei=None):
    nuclei=nuclei or get(s,'nmr_nuclei');out=['%eprnmr',' Ori GIAO']
    if not omitted(s,'nmr_tau'):out.append(' Tau '+get(s,'nmr_tau'))
    if not omitted(s,'nmr_printlevel'):out.append(f' PrintLevel {int(get(s,"nmr_printlevel"))}')
    for element,isotope in [('H',1),('C',13)]:
        if element in nuclei:out.append(f' Nuclei = all {element} {{ '+('shift' if mode=='shield' else 'ssall')+f', ist = {isotope} }}')
    if mode=='coupling':
        selection=pairs or get(s,'nmr_j_pairs')
        if selection=='auto':selection='HH,CH' if get(s,'nmr_nuclei')=='HC' else 'HH' if get(s,'nmr_nuclei')=='H' else 'CH'
        if not omitted(s,'nmr_j_radius_a'):out.append(f' SpinSpinRThresh {float(get(s,"nmr_j_radius_a")):.9g}')
        out += [' SpinSpinElemPairs '+' '.join('{'+p[0]+' '+p[1]+'}' for p in selection.split(','))]
    custom=s.get('cp_custom',False) if isinstance(s,dict) else s.cp_custom
    if custom:
        for key,native in [('cp_solver','Solver'),('cp_tolerance','Tol'),('cp_maxiter','MaxIter'),('cp_maxdiis','MaxDIIS'),('cp_shift','LevelShift')]:
            if not omitted(s,key):out.append(' '+native+' '+str(s.get(key) if isinstance(s,dict) else getattr(s,key)))
    return out+['end']
