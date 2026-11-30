"""Server-native GIAO/J/TMS/nmrspectrum workflow, using the shared ORCA boundary."""
from pathlib import Path
from dataclasses import replace
from contextlib import contextmanager
import hashlib,json,os,shutil,time
import numpy as np
from .models import InputError
from .project_store import atomic_json
from .molecule_workflow import THEORY_KEYS
from .molecule_advanced import CP_KEYS
from .molecule_spectroscopy import equivalence

@contextmanager
def reference_lock(path):
    """OS-owned lock releases after worker termination; no stale .lock sentinel."""
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('a+b') as stream:
        stream.seek(0);stream.write(b'0');stream.flush()
        while True:
            try:
                if os.name=='nt':
                    import msvcrt
                    stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except (BlockingIOError,OSError):time.sleep(.2)
        try:yield
        finally:
            if os.name=='nt':
                import msvcrt
                stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
            else:
                import fcntl
                fcntl.flock(stream,fcntl.LOCK_UN)

def tms_geometry():
    elements=['Si'];xyz=[np.zeros(3)]
    for axis in np.array([[1,1,1],[1,-1,-1],[-1,1,-1],[-1,-1,1]],float)/np.sqrt(3):
        c=1.88*axis;elements.append('C');xyz.append(c)
        u=np.cross(axis,[0,0,1]);u/=np.linalg.norm(u);v=np.cross(axis,u)
        for phase in np.arange(3)*2*np.pi/3:
            elements.append('H');xyz.append(c+1.09*(axis/3+np.sqrt(8/9)*(u*np.cos(phase)+v*np.sin(phase))))
    return elements,np.asarray(xyz)

def reference_contract(settings,version):
    keys=tuple(dict.fromkeys((*THEORY_KEYS,*CP_KEYS,'nmr_tau')))
    return {'format':'FGLab-TMS-contract','schema':1,'orca_version':version,'settings':{k:getattr(settings,k) for k in keys},'geometry_protocol':'tetrahedral-TMS-v1 / ORCA Opt same electronic theory and solvent / GIAO HC'}

def reference(settings,folder,log):
    from .orca_runtime import discover,configuration
    from .orca_backend import calculate
    from .orca_nmr import shieldings
    installation=discover();contract=reference_contract(settings,installation.version);key=hashlib.sha256(json.dumps(contract,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    if settings.nmr_reference=='manual':return {'format':'FGLab-TMS-reference','source':'manual','shieldings_ppm':{'H':settings.nmr_ref_h,'C':settings.nmr_ref_c}}
    target=Path(folder)/'tms-reference'
    if settings.nmr_reference=='saved':
        file=Path(settings.nmr_reference_file);record=json.loads(file.read_text(encoding='utf8'))
        if record.get('format')!='FGLab-TMS-reference' or record.get('cache_key')!=key or record.get('contract')!=contract:raise InputError('Сохранённый TMS несовместим с текущими версией ORCA, теорией, средой или численными параметрами.')
        for e in ('H','C'):
            if not np.isfinite(record.get('shieldings_ppm',{}).get(e,float('nan'))):raise InputError('В референсе TMS отсутствует экранирование '+e)
        target.mkdir();atomic_json(target/'tms-reference.json',record);return record
    cache=configuration().parent/'nmr-tms'/key
    with reference_lock(cache.parent/(key+'.lock')):
        file=cache/'tms-reference.json'
        if file.is_file():
            try:
                record=json.loads(file.read_text(encoding='utf8'))
                valid=record.get('cache_key')==key and record.get('contract')==contract and all(np.isfinite(record['shieldings_ppm'][e]) for e in ('H','C'))
            except (ValueError,KeyError,TypeError):valid=False
            if not valid:file.unlink()
        if not file.is_file():
            log('TMS: оптимизация и GIAO на согласованном уровне; создание референса '+key[:12])
            cache.mkdir(parents=True,exist_ok=True);target.mkdir(parents=True,exist_ok=True);elements,xyz=tms_geometry()
            s=replace(settings,calculation='nmr',charge=0,multiplicity=1,optimize_geometry=False,nmr_nuclei='HC')
            optimized=calculate(elements,xyz,0,1,s,target/'optimization',log,optimize=True)
            result=calculate(elements,optimized['geometry_a'],0,1,s,target/'shielding',log,nmr={'mode':'shield','nuclei':'HC'})
            rows=shieldings(Path(result['folder'])/'orca.out',elements,'HC')
            record={'format':'FGLab-TMS-reference','schema':1,'cache_key':key,'contract':contract,'source':'ORCA optimized TMS / GIAO','shieldings_ppm':{e:float(np.mean([r['shielding_ppm'] for r in rows if r['element']==e])) for e in ('H','C')},'atomic_shieldings':rows,'elements':elements,'geometry_a':optimized['geometry_a']}
            atomic_json(target/'tms-reference.json',record)
            for child in target.iterdir():
                if child.name=='tms-reference.json':continue
                if child.is_dir():shutil.copytree(child,cache/child.name,dirs_exist_ok=True)
                else:shutil.copy2(child,cache/child.name)
            atomic_json(file,record)
        else:log('TMS: использован совместимый референс '+key[:12])
        shutil.copytree(cache,target,dirs_exist_ok=True)
    return record

def groups_for(molecule,settings,signals):
    if settings.nmr_equivalence=='none':return [],[]
    if settings.nmr_equivalence=='manual':return equivalence(settings.nmr_equivalent_atoms,molecule.elements,settings.nmr_nuclei),[]
    from .docking import find_bonds
    neighbors=[[] for _ in molecule.elements]
    for a,b in find_bonds(molecule.elements,molecule.xyz):neighbors[a].append(b);neighbors[b].append(a)
    shifts={r['atom_index']:r['shielding_ppm'] for r in signals};groups=[];warnings=[]
    for i,e in enumerate(molecule.elements):
        hydrogens=[j for j in neighbors[i] if molecule.elements[j]=='H' and j in shifts]
        if e=='C' and len(hydrogens)==3 and len(neighbors[i])==4:
            if np.ptp([shifts[j] for j in hydrogens])<=settings.nmr_equiv_tolerance_ppm:groups.append(hydrogens)
            else:warnings.append(f'CH₃ при атоме {i+1}: экранирования различаются; автоматическое усреднение не выполнено.')
    warnings.append('Автоэквивалентность ограничена очевидными CH₃ с близкими экранированиями; CH₂ и совпадающие химические окружения не объединяются. Проверьте заторможенное вращение и ручные группы.')
    return groups,warnings

def eligible_pairs(elements,xyz,settings,pairs,nuclei):
    if pairs=='auto':pairs='HH,CH' if settings.nmr_nuclei=='HC' else 'HH' if settings.nmr_nuclei=='H' else 'CH'
    allowed={tuple(sorted(p)) for p in pairs.split(',')}
    return [(i,j) for i,e in enumerate(elements) for j in range(i+1,len(elements)) if e in nuclei and elements[j] in nuclei and tuple(sorted((e,elements[j]))) in allowed and np.linalg.norm(xyz[i]-xyz[j])<=settings.nmr_j_radius_a]

def j_selection(settings,elements):
    selection=settings.nmr_j_pairs
    if selection=='auto':selection='HH,CH' if settings.nmr_nuclei=='HC' else 'HH' if settings.nmr_nuclei=='H' else 'CH'
    nuclei=''.join(e for e in 'HC' if e in selection and e in elements)
    return selection,nuclei

def run(molecule,settings,folder,log):
    from .orca_backend import calculate,execute_portable
    from .orca_runtime import discover
    from .orca_nmr import shieldings,couplings,lines
    from .docking import write_xyz
    folder=Path(folder);installation=discover();utility=installation.utility('orca_nmrspectrum') if settings.nmr_shifts else None
    nuclei=''.join(e for e in settings.nmr_nuclei if e in molecule.elements);s=replace(settings,optimize_geometry=False,nmr_nuclei=nuclei)
    warnings=[]
    if 'pcsseg' not in settings.basis.lower():warnings.append('Для экранирований рекомендуется pcSseg-n; выбранный общий базис требует проверки сходимости.')
    if settings.nmr_j and 'pcj' not in (settings.nmr_j_basis if settings.nmr_j_own_theory else settings.basis).lower():warnings.append('Для J рекомендуется pcJ-n с tight s-функциями.')
    selection,j_nuclei=j_selection(s,molecule.elements);shield_nuclei=''.join(e for e in 'HC' if e in nuclei or s.nmr_j and e in j_nuclei)
    reference_data=reference(s,folder,log) if s.nmr_shifts else None
    result=calculate(molecule.elements,molecule.xyz,s.charge,1,s,folder/'quantum',log,nmr={'mode':'shield','nuclei':shield_nuclei} if s.nmr_shifts else None)
    all_signals=shieldings(Path(result['folder'])/'orca.out',molecule.elements,shield_nuclei) if s.nmr_shifts else []
    signals=[r for r in all_signals if r['element'] in nuclei]
    for row in signals:row.update(reference_ppm=reference_data['shieldings_ppm'][row['element']],shift_ppm=reference_data['shieldings_ppm'][row['element']]-row['shielding_ppm'])
    groups,group_warnings=groups_for(molecule,s,signals);warnings+=group_warnings
    js=replace(s,functional=s.nmr_j_functional,basis=s.nmr_j_basis) if s.nmr_j_own_theory else s
    jrecords=[];native_j=None;expected=eligible_pairs(molecule.elements,molecule.xyz,s,selection,j_nuclei)
    if s.nmr_j and expected:
        native_j=calculate(molecule.elements,molecule.xyz,s.charge,1,js,folder/'nmr-j',log,nmr={'mode':'coupling','nuclei':j_nuclei,'pairs':selection})
        jrecords=couplings(Path(native_j['folder'])/'orca.out',molecule.elements)
        found={(r['atom_i'],r['atom_j']) for r in jrecords}
        if not set(expected)<=found:raise InputError('Не прочитан полный набор запрошенных J-констант. Исходные файлы сохранены в nmr-j; результаты не заменяются нулями.')
    line_records=[];simulations=[]
    for element,z in [('H',1),('C',6)]:
        if element not in nuclei or not s.nmr_shifts:continue
        # Native coupling jobs produce spectrum-specific property files. This
        # avoids modifying undocumented property.txt formats to decouple 13C.
        pairs=('HH' if 'HH' in selection else '') if element=='H' else ('CC' if 'CC' in selection else '') if s.nmr_carbon_decoupled else selection
        coupling_source=Path(result['folder'])
        selected=eligible_pairs(molecule.elements,molecule.xyz,s,pairs,shield_nuclei) if pairs else []
        if s.nmr_j and selected:
            if set(selected)==set(expected) and native_j:coupling_source=Path(native_j['folder'])
            else:
                r=calculate(molecule.elements,molecule.xyz,s.charge,1,js,folder/('nmr-j-spectrum-'+element),log,nmr={'mode':'coupling','pairs':pairs,'nuclei':shield_nuclei})
                coupling_source=Path(r['folder'])
        sim=folder/('nmr-spectrum-'+element);sim.mkdir()
        for source,stem in [(Path(result['folder']),'shielding'),(coupling_source,'coupling')]:
            property_file=source/'job.property.txt'
            if not property_file.is_file():raise InputError('ORCA не сохранила '+str(property_file))
            shutil.copy2(property_file,sim/(stem+'.property.txt'))
        shutil.copy2(Path(result['folder'])/'job.gbw',sim/'shielding.gbw')
        text=['NMRShieldingFile = "shielding"','NMRCouplingFile = "coupling"',f'NMRSpecFreq = {s.nmr_frequency_mhz:.12g}',f'NMRCoal = {s.nmr_coalescence_hz:.12g}','PrintLevel = 0']
        for e,atomic_number in [('H',1),('C',6)]:
            if e in shield_nuclei:text.append(f'NMRREF[{atomic_number}] {reference_data["shieldings_ppm"][e]:.12g}')
        if groups:
            text+=['NMREquiv']+[str(i+1)+' {'+' '.join(map(str,g))+'} end' for i,g in enumerate(groups)]+['end']
        text+=['END'];(sim/'spectrum.nmrspec').write_text('\n'.join(text)+'\n',encoding='ascii')
        if s.nmr_j and selected:
            from .geometry_memory import require_memory
            degree=max(sum(i in pair for pair in selected) for i in range(len(molecule.elements)))
            require_memory(3*8*4**(degree+1),'Нативный spin-Hamiltonian ЯМР; уменьшите SpinSpinRThresh / набор J-пар при нехватке памяти')
        execute_portable([utility,'shielding.gbw','spectrum.nmrspec'],sim,'nmrspectrum.out',installation)
        parsed=[r for r in lines(sim/'nmrspectrum.out',molecule.elements,reference_data['shieldings_ppm']) if r['element']==element]
        if not parsed:raise InputError('orca_nmrspectrum не записала линии '+element+'; проверьте '+str(sim/'nmrspectrum.out'))
        for row in parsed:row['atom_indices']=next((g for g in groups if row['atom_index'] in g),[row['atom_index']])
        line_records+=parsed;simulations.append({'element':element,'folder':sim.name,'coupling_pairs':pairs if s.nmr_j and selected else '', 'frequency_mhz':s.nmr_frequency_mhz})
    payload={'format':'FGLab-NMR','schema':1,'signals':signals,'couplings':jrecords,'lines':line_records,'reference':reference_data,'equivalent_groups':groups,'simulations':simulations,'warnings':warnings,'native_engine':'ORCA GIAO / SSALL / orca_nmrspectrum','settings':s.to_dict(),'elements':molecule.elements,'geometry_a':molecule.xyz.tolist()}
    atomic_json(folder/'nmr.json',payload)
    import csv
    for name,rows in [('nmr-signals',signals),('nmr-couplings',jrecords),('nmr-lines',line_records)]:
        with (folder/(name+'.csv')).open('w',newline='',encoding='utf8') as f:
            if rows:w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    write_xyz(folder/'geometry.xyz',molecule.elements,molecule.xyz,'FGLab NMR geometry')
    return result,payload
